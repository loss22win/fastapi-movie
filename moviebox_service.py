import asyncio
from typing import Optional

from moviebox_api.v2.requests import Session
from moviebox_api.v2.core import Search, ItemDetails
from moviebox_api.v2.download import (
    DownloadableMovieFilesDetail,
    DownloadableTVSeriesFilesDetail,
)
from moviebox_api.v2.constants import SubjectType
from moviebox_api.v2.models import SearchResultsItem


from models import CastMember, MediaItem, SourceItem


TYPE_MAP = {
    SubjectType.MOVIES: "movie",
    SubjectType.TV_SERIES: "tv",
    SubjectType.ANIME: "tv",
    SubjectType.MUSIC: "music",
    SubjectType.EDUCATION: "education",
}


def _to_type(stype: int) -> str:
    try:
        return TYPE_MAP.get(SubjectType(stype), "movie")
    except ValueError:
        return "movie"


def _to_media_item(item: SearchResultsItem) -> MediaItem:
    poster = None
    backdrop = None
    if item.cover:
        poster = str(item.cover.thumbnail or item.cover.url or "")
        backdrop = str(item.cover.url or "")
    year = None
    if item.releaseDate:
        rd = item.releaseDate
        if isinstance(rd, str):
            year = rd[:4] if len(rd) >= 4 else None
        elif hasattr(rd, "year"):
            year = str(rd.year)
        else:
            year = str(rd)[:4]
    return MediaItem(
        id=item.subjectId,
        title=item.title,
        type=_to_type(item.subjectType),
        poster=poster,
        backdrop=backdrop,
        year=year,
        rating=item.imdbRatingValue,
        genre=", ".join(item.genre) if isinstance(item.genre, list) else item.genre if item.genre else None,
        duration=str(item.duration) if item.duration else None,
        country=item.countryName,
        description=item.description,
        detailPath=item.detailPath,
    )


class MovieBoxService:
    def __init__(self):
        self._session: Optional[Session] = None
        self._lock = asyncio.Lock()

    async def _get_session(self) -> Session:
        if self._session is None:
            async with self._lock:
                if self._session is None:
                    self._session = Session()
        return self._session

    async def close(self):
        if self._session:
            try:
                await self._session.client.aclose()
            except AttributeError:
                pass
            self._session = None

    async def _resolve_detail_path(self, detail_path: str, subject_type: int = SubjectType.MOVIES) -> str:
        """If detail_path is a numeric ID (not a path like /movie/123), search for it first."""
        if detail_path.startswith("/") or any(c.isalpha() for c in detail_path):
            # Already a path or slug — no resolution needed
            return detail_path
        session = await self._get_session()
        try:
            s = Search(session, detail_path, subject_type=subject_type)
            results = await s.get_content_model()
            for it in results.items:
                if it.subjectId == detail_path:
                    return it.detailPath
        except Exception:
            pass
        # Fallback: try both movie and tv types
        for stype in (SubjectType.MOVIES, SubjectType.TV_SERIES):
            try:
                s = Search(session, detail_path, subject_type=stype)
                results = await s.get_content_model()
                for it in results.items:
                    if it.subjectId == detail_path:
                        return it.detailPath
            except Exception:
                pass
        return detail_path

    def _extract_search_terms(self, detail_path: str) -> list[str]:
        """Extract candidate search terms from a slug, trying increasingly specific prefixes."""
        parts = detail_path.split("-")
        # Try 3 words, then 2, then 1
        max_words = min(3, len(parts))
        return [" ".join(parts[:n]) for n in range(max_words, 0, -1)]

    async def _find_item_by_detail_path(self, detail_path: str, stype: int = SubjectType.MOVIES) -> Optional[SearchResultsItem]:
        """Search for a SearchResultsItem matching the given detailPath slug."""
        session = await self._get_session()
        for search_term in self._extract_search_terms(detail_path):
            page = 1
            while page <= 10:
                try:
                    s = Search(session, search_term, subject_type=stype, page=page)
                    results = await s.get_content_model()
                    for it in results.items:
                        if it.detailPath == detail_path:
                            return it
                    if not results.pager or not results.pager.hasMore:
                        break
                    page += 1
                except Exception:
                    break
        return None

    async def _search_by_title_all(self, title: str, stype: int = SubjectType.MOVIES, year: Optional[str] = None) -> list[SearchResultsItem]:
        """Search moviebox-api by title and return all matching results, sorted by quality (best first).
        Tries year-filtered first; if no results, falls back to unfiltered results."""
        session = await self._get_session()
        s = Search(session, title, subject_type=stype)
        try:
            results = await s.get_content_model()
            if not results.items:
                return []

            def _score(it: SearchResultsItem) -> float:
                score = float(getattr(it, "imdbRatingValue", 0) or 0)
                if year and it.releaseDate:
                    item_year = ""
                    if isinstance(it.releaseDate, str):
                        item_year = it.releaseDate[:4]
                    elif hasattr(it.releaseDate, "year"):
                        item_year = str(it.releaseDate.year)
                    else:
                        item_year = str(it.releaseDate)[:4]
                    if item_year == year:
                        score += 50
                return score

            # Try year-filtered first
            if year:
                filtered = [it for it in results.items if _score(it) >= 50]
                if filtered:
                    filtered.sort(key=_score, reverse=True)
                    return filtered

            # Fallback: return all items sorted by score (without year bonus)
            all_scored = sorted(results.items, key=_score, reverse=True)
            return all_scored
        except Exception:
            return []

    async def find_by_title(self, title: str, stype: int = SubjectType.MOVIES, year: Optional[str] = None) -> Optional[SearchResultsItem]:
        """Search moviebox-api by title and return the best matching SearchResultsItem.
        Prefers year-matched results, but falls back to best result without year match."""
        session = await self._get_session()
        s = Search(session, title, subject_type=stype)
        try:
            results = await s.get_content_model()
            if not results.items:
                return None

            # Filter to only title-matching items
            matching = [it for it in results.items if self._title_matches(it.title, title)]
            if not matching:
                return None

            # Score each result: rating (0-10) + year match bonus (50)
            def _score(it: SearchResultsItem) -> float:
                score = float(getattr(it, "imdbRatingValue", 0) or 0)
                if year and it.releaseDate:
                    item_year = ""
                    if isinstance(it.releaseDate, str):
                        item_year = it.releaseDate[:4]
                    elif hasattr(it.releaseDate, "year"):
                        item_year = str(it.releaseDate.year)
                    else:
                        item_year = str(it.releaseDate)[:4]
                    if item_year == year:
                        score += 50
                return score

            best = max(matching, key=_score)
            if year and _score(best) < 50:
                # Year didn't match any result; return best overall anyway
                return best
            return best
        except Exception:
            pass
        return None

    async def get_detail(self, detail_path: str, title: Optional[str] = None) -> dict:
        session = await self._get_session()

        if detail_path.startswith("/"):
            # Path format: /movie/123 or /tv/123 — may be TMDB numeric ID
            try:
                det = ItemDetails(session)
                detail = await det.get_content_model(detail_path)
                return self._to_detail_dict(detail)
            except Exception:
                # Path not found in moviebox-api (e.g. TMDB ID), fall through
                pass
        if any(c.isalpha() for c in detail_path) and not detail_path.startswith("/"):
            # Slug format: anora-OJo1Wv2BZR
            item = await self._find_item_by_detail_path(detail_path, SubjectType.MOVIES)
            if item is None:
                item = await self._find_item_by_detail_path(detail_path, SubjectType.TV_SERIES)
            if item is None:
                raise ValueError(f"Search yielded empty results. Try a different keyword.")
            det = ItemDetails(session)
            detail = await det.get_content_model(item)
            return self._to_detail_dict(detail)

        # Numeric ID (e.g. TMDB ID) or unknown format — try title fallback first
        if title:
            for stype in (SubjectType.MOVIES, SubjectType.TV_SERIES):
                item = await self.find_by_title(title, stype)
                if item:
                    det = ItemDetails(session)
                    detail = await det.get_content_model(item)
                    return self._to_detail_dict(detail)

        # Fallback: try resolving the numeric ID directly
        resolved = await self._resolve_detail_path(detail_path, SubjectType.MOVIES)
        det = ItemDetails(session)
        detail = await det.get_content_model(resolved)
        return self._to_detail_dict(detail)

    def _to_detail_dict(self, detail) -> dict:
        subj = detail.subject
        media = _to_media_item(subj).model_dump()
        media["trailer"] = None  # moviebox returns non-Youtube video URLs; not compatible with current frontend
        media["cast"] = [
            CastMember(
                name=s.name,
                image=str(s.avatarUrl) if s.avatarUrl else None,
                character=s.character or None,
            )
            for s in detail.stars or []
        ]
        if detail.resource and detail.resource.seasons:
            media["seasons"] = [
                {
                    "season": s.se,
                    "episodes": s.maxEp,
                    "resolutions": [r.resolution for r in s.resolutions] if s.resolutions else [],
                }
                for s in detail.resource.seasons
            ]
        return media

    async def _get_files_for_item(self, session, item, season: int = 0, episode: int = 0):
        """Try to get downloadable files for a search result item. Returns (sources, subtitles) or None."""
        try:
            if season > 0:
                dl = DownloadableTVSeriesFilesDetail(session, item)
                files = await dl.get_content_model(season=season, episode=episode)
            else:
                dl = DownloadableMovieFilesDetail(session, item)
                files = await dl.get_content_model()
            sources = []
            subtitles = []
            for f in files.downloads:
                sources.append({
                    "url": str(f.url),
                    "resolution": f.resolution,
                    "size": str(f.size) if f.size else None,
                })
            for cap in files.captions or []:
                label = getattr(cap, "lanName", None) or getattr(cap, "label", "Unknown")
                lang = getattr(cap, "lan", "en")
                ext = getattr(cap, "ext", "srt")
                subtitles.append({
                    "url": str(cap.url) if hasattr(cap, "url") else "",
                    "label": label,
                    "language": lang,
                    "format": ext,
                })
            return sources, subtitles
        except Exception:
            return None

    def _title_matches(self, item_title: Optional[str], search_title: str) -> bool:
        if not item_title:
            return False
        ct = item_title.lower().strip()
        st = search_title.lower().strip()
        return st in ct or ct in st

    async def get_sources(
        self, detail_path: str, season: int = 0, episode: int = 0, title: Optional[str] = None, year: Optional[str] = None
    ) -> dict:
        session = await self._get_session()
        stype = SubjectType.MOVIES if season == 0 else SubjectType.TV_SERIES

        sources = []
        subtitles = []

        # Try to find the item by slug/path
        item = None
        if detail_path.startswith("/"):
            try:
                det = ItemDetails(session)
                detail = await det.get_content_model(detail_path)
                item = detail.subject
            except Exception:
                pass

        if item is not None:
            result = await self._get_files_for_item(session, item, season, episode)
            if result:
                sources, subtitles = result

        # If no sources from path lookup and we have a title, search moviebox-api by title
        if not sources and title:
            search_order = [SubjectType.TV_SERIES, SubjectType.MOVIES] if stype == SubjectType.TV_SERIES else [SubjectType.MOVIES, SubjectType.TV_SERIES]
            seen_resolutions = set()
            for st in search_order:
                candidates = await self._search_by_title_all(title, st, year=year)
                valid_candidates = [c for c in candidates if self._title_matches(c.title, title)]
                for candidate in valid_candidates:
                    result = await self._get_files_for_item(session, candidate, season, episode)
                    if result:
                        cand_sources, cand_subs = result
                        for s in cand_sources:
                            if s["resolution"] not in seen_resolutions:
                                seen_resolutions.add(s["resolution"])
                                sources.append(s)
                        for sub in cand_subs:
                            if sub not in subtitles:
                                subtitles.append(sub)
                if sources:
                    break

        # Fallback: slug-based lookup
        if not sources:
            detail_path = await self._resolve_detail_path(detail_path, stype)
            slug = detail_path.replace("/movie/", "").replace("/tv/", "")
            if not slug.strip() or slug == detail_path:
                slug = detail_path
            item = await self._find_item_by_detail_path(slug, stype)
            if item is None:
                other = SubjectType.TV_SERIES if stype == SubjectType.MOVIES else SubjectType.MOVIES
                item = await self._find_item_by_detail_path(slug, other)
            if item:
                result = await self._get_files_for_item(session, item, season, episode)
                if result:
                    sources, subtitles = result

        return {"sources": sources, "subtitles": subtitles}
