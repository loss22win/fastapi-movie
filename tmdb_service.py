import httpx
import os
import time
from typing import Optional

TMDB_BASE = "https://api.themoviedb.org/3"
IMG_BASE = "https://image.tmdb.org/t/p/w500"

_sessions: dict[str, httpx.AsyncClient] = {}

# Simple in-memory cache: {cache_key: (expiry, data)}
_cache: dict[str, tuple[float, dict | list]] = {}
CACHE_TTL = 300  # 5 minutes


def _cache_key(endpoint: str, params: frozenset) -> str:
    return f"{endpoint}:{hash(params)}"


def _cache_get(endpoint: str, params: dict) -> dict | list | None:
    key = _cache_key(endpoint, frozenset(params.items()))
    entry = _cache.get(key)
    if entry is None:
        return None
    expiry, data = entry
    if time.monotonic() > expiry:
        del _cache[key]
        return None
    return data


def _cache_set(endpoint: str, params: dict, data: dict | list):
    key = _cache_key(endpoint, frozenset(params.items()))
    _cache[key] = (time.monotonic() + CACHE_TTL, data)


def _get_client(api_key: str) -> httpx.AsyncClient:
    if api_key not in _sessions:
        _sessions[api_key] = httpx.AsyncClient(
            base_url=TMDB_BASE,
            params={"api_key": api_key},
            timeout=15,
        )
    return _sessions[api_key]


def _lang(language: Optional[str]) -> dict:
    return {"language": language or "en-US"}


async def close_all():
    for c in _sessions.values():
        await c.aclose()
    _sessions.clear()
    _cache.clear()


class TMDBService:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.client = _get_client(api_key)

    async def _fetch_cached(self, endpoint: str, params: dict) -> dict:
        cached = _cache_get(endpoint, params)
        if cached is not None:
            return cached
        r = await self.client.get(endpoint, params=params)
        r.raise_for_status()
        data = r.json()
        _cache_set(endpoint, params, data)
        return data

    async def search(self, query: str, media_type: str = "movie", page: int = 1, year: Optional[str] = None, language: Optional[str] = None) -> dict:
        if not query or not query.strip():
            endpoint = f"/{media_type}/popular"
            params: dict = {"page": page, **_lang(language)}
        else:
            endpoint = f"/search/{media_type}"
            params: dict = {"query": query, "page": page, **_lang(language)}
            if year:
                key = "year" if media_type == "movie" else "first_air_date_year"
                params[key] = year
        data = await self._fetch_cached(endpoint, params)
        return {
            "items": [_map_tmdb_item(item, media_type) for item in data.get("results", [])],
            "hasMore": data.get("page", 1) < data.get("total_pages", 1),
            "total": data.get("total_results", 0),
        }

    async def find_and_detail(self, query: str, media_type: str = "movie", year: Optional[str] = None, language: Optional[str] = None) -> Optional[dict]:
        """Search TMDB for a title, return full detail + credits + recommendations + videos."""
        data = await self._fetch_cached(f"/search/{media_type}", {"query": query, "page": 1, **_lang(language)})
        results = data.get("results", [])
        if not results:
            return None

        # Try to match by year if provided
        best = results[0]
        if year:
            for item in results:
                date_key = "release_date" if media_type == "movie" else "first_air_date"
                item_year = (item.get(date_key) or "")[:4]
                if item_year == year:
                    best = item
                    break

        tmdb_id = best["id"]
        return await self.get_detail(tmdb_id, media_type, best, language=language)

    async def get_detail(self, tmdb_id: int, media_type: str = "movie", item: Optional[dict] = None, language: Optional[str] = None) -> dict:
        """Get full TMDB detail with credits, recommendations, and videos."""
        endpoint = f"/{media_type}/{tmdb_id}"
        params = {"append_to_response": "credits,recommendations,videos", **_lang(language)}
        data = await self._fetch_cached(endpoint, params)

        cast = []
        credits = data.get("credits", {})
        for c in (credits.get("cast") or [])[:15]:
            cast.append({
                "id": c.get("id", 0),
                "name": c.get("name", ""),
                "image": f"{IMG_BASE}{c['profile_path']}" if c.get("profile_path") else None,
                "character": c.get("character") or "",
            })

        recs_raw = (data.get("recommendations") or {}).get("results") or []
        recommendations = []
        for r_item in recs_raw[:12]:
            recommendations.append({
                "id": r_item.get("id", 0),
                "type": media_type,
                "title": r_item.get("title") or r_item.get("name") or "",
                "posterUrl": f"{IMG_BASE}{r_item['poster_path']}" if r_item.get("poster_path") else None,
                "backdropUrl": f"{IMG_BASE}{r_item['backdrop_path']}" if r_item.get("backdrop_path") else None,
                "rating": r_item.get("vote_average", 0) or 0,
                "year": ((r_item.get("release_date") or r_item.get("first_air_date") or "")[:4] or "0"),
            })

        trailer = None
        videos = data.get("videos", {}).get("results") or []
        for v in videos:
            if v.get("site") == "YouTube" and v.get("type") == "Trailer":
                trailer = v["key"]
                break

        release_date = data.get("release_date") or data.get("first_air_date") or ""
        genres = [g.get("name", "") for g in (data.get("genres") or [])]

        # Build seasons from TMDB data for TV shows
        seasons = []
        if media_type == "tv":
            for s in (data.get("seasons") or []):
                snum = s.get("season_number", 0) or 0
                if snum > 0:
                    seasons.append({
                        "season": snum,
                        "episodes": s.get("episode_count", 0) or 0,
                        "resolutions": [],
                    })

        return {
            "id": str(tmdb_id),
            "title": data.get("title") or data.get("name") or "",
            "originalTitle": data.get("original_title") or data.get("original_name") or "",
            "type": media_type,
            "poster": f"{IMG_BASE}{data['poster_path']}" if data.get("poster_path") else None,
            "backdrop": f"{IMG_BASE}{data['backdrop_path']}" if data.get("backdrop_path") else None,
            "year": release_date[:4] if release_date else None,
            "rating": data.get("vote_average"),
            "genre": ", ".join(genres) if genres else None,
            "duration": str(data.get("runtime") or data.get("episode_run_time") or ""),
            "country": None,
            "description": data.get("overview"),
            "detailPath": str(tmdb_id),
            "trailer": trailer,
            "cast": cast,
            "recommendations": recommendations,
            "seasons": seasons,
        }


    async def get_season(self, tmdb_id: int, season_number: int, language: Optional[str] = None) -> dict:
        """Get season details with episode stills."""
        endpoint = f"/tv/{tmdb_id}/season/{season_number}"
        params = _lang(language)
        data = await self._fetch_cached(endpoint, params)
        episodes = []
        for ep in (data.get("episodes") or []):
            episodes.append({
                "episodeNumber": ep.get("episode_number", 0),
                "title": ep.get("name") or "",
                "overview": ep.get("overview") or "",
                "stillPath": f"{IMG_BASE}{ep['still_path']}" if ep.get("still_path") else None,
            })
        return {
            "seasonNumber": data.get("season_number", season_number),
            "episodes": episodes,
        }

    async def homepage(self, language: Optional[str] = None) -> list[dict]:
        """Return TMDB-based homepage categories."""
        categories = []
        seen_ids = set()
        lang = _lang(language)

        async def fetch_category(title: str, endpoint: str, media_type: str, params: Optional[dict] = None):
            try:
                merged = {**(params or {}), **lang}
                data = await self._fetch_cached(endpoint, merged)
                items = []
                for item in (data.get("results") or []):
                    tid = item.get("id")
                    if tid and tid not in seen_ids:
                        seen_ids.add(tid)
                        items.append(_map_tmdb_item(item, media_type))
                if items:
                    categories.append({"title": title, "items": items})
            except Exception:
                pass

        await fetch_category("Trending Now", "/trending/movie/week", "movie")
        await fetch_category("Popular Movies", "/movie/popular", "movie")
        await fetch_category("Top Rated Movies", "/movie/top_rated", "movie")
        await fetch_category("Now Playing", "/movie/now_playing", "movie")
        await fetch_category("Trending TV", "/trending/tv/week", "tv")
        await fetch_category("Popular TV Shows", "/tv/popular", "tv")
        await fetch_category("Top Rated TV Shows", "/tv/top_rated", "tv")
        await fetch_category("Airing Today", "/tv/airing_today", "tv")

        # Animation categories — sub-categories like Movies and TV Shows
        await fetch_category("Popular Animated Movies", "/discover/movie", "movie", {"with_genres": "16", "sort_by": "popularity.desc"})
        await fetch_category("Top Rated Animated Movies", "/discover/movie", "movie", {"with_genres": "16", "sort_by": "vote_average.desc", "vote_count.gte": "200"})
        await fetch_category("Popular Animated TV Shows", "/discover/tv", "tv", {"with_genres": "16", "sort_by": "popularity.desc"})

        return categories


    async def discover(self, media_type: str = "movie", page: int = 1, year: Optional[str] = None, genre: Optional[str] = None, sort_by: Optional[str] = None, language: Optional[str] = None) -> dict:
        params: dict = {"page": page, **_lang(language)}
        if year:
            key = "year" if media_type == "movie" else "first_air_date_year"
            params[key] = year
        if genre:
            params["with_genres"] = genre
        if sort_by:
            params["sort_by"] = sort_by
        data = await self._fetch_cached(f"/discover/{media_type}", params)
        return {
            "items": [_map_tmdb_item(item, media_type) for item in data.get("results", [])],
            "hasMore": data.get("page", 1) < data.get("total_pages", 1),
            "total": data.get("total_results", 0),
        }

    async def get_person(self, person_id: int, language: Optional[str] = None) -> dict:
        """Get person details + combined credits."""
        details = await self._fetch_cached(f"/person/{person_id}", _lang(language))
        credits = await self._fetch_cached(f"/person/{person_id}/combined_credits", _lang(language))

        cast = []
        for c in (credits.get("cast") or []):
            media_type = c.get("media_type", "movie")
            title = c.get("title") or c.get("name") or ""
            release = c.get("release_date") or c.get("first_air_date") or ""
            cast.append({
                "id": c.get("id", 0),
                "title": title,
                "type": media_type,
                "poster": f"{IMG_BASE}{c['poster_path']}" if c.get("poster_path") else None,
                "year": release[:4] if release else None,
                "rating": c.get("vote_average"),
                "character": c.get("character") or "",
            })

        # Sort by year desc, then rating desc
        cast.sort(key=lambda x: (x["year"] or "0", x["rating"] or 0), reverse=True)

        return {
            "id": person_id,
            "name": details.get("name", ""),
            "biography": details.get("biography", ""),
            "birthday": details.get("birthday"),
            "deathday": details.get("deathday"),
            "placeOfBirth": details.get("place_of_birth"),
            "profilePath": f"{IMG_BASE}{details['profile_path']}" if details.get("profile_path") else None,
            "knownForDepartment": details.get("known_for_department", ""),
            "credits": cast,
        }


def _map_tmdb_item(item: dict, media_type: str) -> dict:
    release_date = item.get("release_date") or item.get("first_air_date") or ""
    return {
        "id": str(item.get("id", 0)),
        "title": item.get("title") or item.get("name") or "",
        "type": media_type,
        "poster": f"{IMG_BASE}{item['poster_path']}" if item.get("poster_path") else None,
        "backdrop": f"{IMG_BASE}{item['backdrop_path']}" if item.get("backdrop_path") else None,
        "year": release_date[:4] if release_date else None,
        "rating": item.get("vote_average"),
        "genre": None,
        "duration": None,
        "country": None,
        "description": item.get("overview"),
        "detailPath": str(item.get("id", 0)),
        "genreIds": item.get("genre_ids", []),
    }
