from contextlib import asynccontextmanager
from fastapi import FastAPI, Query, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from dotenv import load_dotenv
import asyncio
import os
import re
import httpx

load_dotenv()

from moviebox_service import MovieBoxService
from opensubtitles_service import OpenSubtitlesService
from tmdb_service import TMDBService
from models import MediaDetail, SourcesResponse, TMDBDetailResponse, SeasonResponse, SearchResponse, HomeResponse, PersonResponse


service = MovieBoxService()
OPENSUBTITLES_API_KEY = os.getenv("OPENSUBTITLES_API_KEY", "")
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")
tmdb_service = TMDBService(TMDB_API_KEY) if TMDB_API_KEY else None


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await service.close()


app = FastAPI(title="MovieBox API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}


@app.get("/v1/detail", response_model=MediaDetail)
async def get_detail(
    detailPath: str = Query(None),
    id: str = Query(None),
    type: str = Query(None, pattern="^(movie|tv)?$"),
    title: str = Query(None),
):
    if not detailPath:
        if id and type:
            detailPath = f"/{type}/{id}"
        elif id:
            detailPath = id
        else:
            raise HTTPException(status_code=400, detail="Provide detailPath or id+type")
    try:
        result = await service.get_detail(detailPath, title=title)
        return MediaDetail(**result)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/v1/sources", response_model=SourcesResponse)
async def get_sources(
    detailPath: str = Query(None),
    id: str = Query(None),
    type: str = Query(None, pattern="^(movie|tv)?$"),
    season: int = Query(0, ge=0),
    episode: int = Query(0, ge=0),
    title: str = Query(None),
    year: str = Query(None),
):
    if not detailPath:
        if id and type:
            detailPath = f"/{type}/{id}"
        elif id:
            detailPath = id
        else:
            raise HTTPException(status_code=400, detail="Provide detailPath or id+type")
    try:
        # Resolve non-ASCII (e.g. Arabic) titles to English via TMDB before searching moviebox-api
        resolved_title = title
        if title and tmdb_service and any(ord(c) > 127 for c in title):
            try:
                parts = detailPath.rsplit("/", 1)
                tmdb_id = None
                if len(parts) == 2 and parts[1].strip().isdigit():
                    tmdb_id = int(parts[1])
                elif detailPath.strip().isdigit():
                    tmdb_id = int(detailPath)
                if tmdb_id:
                    media_type = "tv" if season > 0 else "movie"
                    tmdb_data = await tmdb_service.get_detail(tmdb_id, media_type, language="en-US")
                    eng_title = tmdb_data.get("title", "")
                    if eng_title:
                        resolved_title = eng_title
            except Exception:
                pass

        result = await service.get_sources(detailPath, season=season, episode=episode, title=resolved_title, year=year)

        # If no sources found with English title, retry with original title
        if not result.get("sources") and resolved_title != title and title:
            result = await service.get_sources(detailPath, season=season, episode=episode, title=title, year=year)

        # Merge OpenSubtitles if API key is configured
        if OPENSUBTITLES_API_KEY and detailPath:
            try:
                await _merge_opensubtitles(result, detailPath, season, episode)
            except Exception:
                pass  # non-blocking

        return SourcesResponse(**result)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/v1/tmdb/search", response_model=SearchResponse)
async def tmdb_search(
    q: str = Query(...),
    type: str = Query("movie", regex="^(movie|tv)$"),
    page: int = Query(1, ge=1),
    year: str = Query(None),
    language: str = Query(None),
):
    if not tmdb_service:
        raise HTTPException(status_code=400, detail="TMDB API key not configured")
    result = await tmdb_service.search(q, media_type=type, page=page, year=year, language=language)
    return SearchResponse(**result)


@app.get("/v1/tmdb/home", response_model=HomeResponse)
async def tmdb_home(
    language: str = Query(None),
):
    if not tmdb_service:
        raise HTTPException(status_code=400, detail="TMDB API key not configured")
    categories = await tmdb_service.homepage(language=language)
    return HomeResponse(categories=categories)


@app.get("/v1/tmdb/detail", response_model=TMDBDetailResponse)
async def tmdb_detail(
    title: str = Query(...),
    type: str = Query("movie", regex="^(movie|tv)$"),
    year: str = Query(None),
    language: str = Query(None),
):
    if not tmdb_service:
        raise HTTPException(status_code=400, detail="TMDB API key not configured")
    try:
        result = await tmdb_service.find_and_detail(title, media_type=type, year=year, language=language)
        if not result:
            raise HTTPException(status_code=404, detail="Movie not found on TMDB")
        return TMDBDetailResponse(**result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/v1/tmdb/detail/{tmdb_id}", response_model=TMDBDetailResponse)
async def tmdb_detail_by_id(
    tmdb_id: int,
    type: str = Query("movie", pattern="^(movie|tv)$"),
    language: str = Query(None),
):
    if not tmdb_service:
        raise HTTPException(status_code=400, detail="TMDB API key not configured")
    try:
        result = await tmdb_service.get_detail(tmdb_id, media_type=type, language=language)
        if not result:
            raise HTTPException(status_code=404, detail="Movie not found on TMDB")
        return TMDBDetailResponse(**result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/v1/tmdb/season/{tmdb_id}/{season_number}", response_model=SeasonResponse)
async def tmdb_season(
    tmdb_id: int,
    season_number: int,
    language: str = Query(None),
):
    if not tmdb_service:
        raise HTTPException(status_code=400, detail="TMDB API key not configured")
    try:
        result = await tmdb_service.get_season(tmdb_id, season_number, language=language)
        return SeasonResponse(**result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/v1/tmdb/discover", response_model=SearchResponse)
async def tmdb_discover(
    type: str = Query("movie", regex="^(movie|tv)$"),
    page: int = Query(1, ge=1),
    year: str = Query(None),
    genre: str = Query(None),
    sortBy: str = Query(None),
    language: str = Query(None),
):
    if not tmdb_service:
        raise HTTPException(status_code=400, detail="TMDB API key not configured")
    result = await tmdb_service.discover(media_type=type, page=page, year=year, genre=genre, sort_by=sortBy, language=language)
    return SearchResponse(**result)


@app.get("/v1/tmdb/person/{person_id}", response_model=PersonResponse)
async def tmdb_person(
    person_id: int,
    language: str = Query(None),
):
    if not tmdb_service:
        raise HTTPException(status_code=400, detail="TMDB API key not configured")
    try:
        result = await tmdb_service.get_person(person_id, language=language)
        return PersonResponse(**result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


async def _merge_opensubtitles(result: dict, detailPath: str, season: int, episode: int):
    # Find existing CDN Arabic subtitle URL
    existing_ar_url = None
    ar_idx = -1
    for i, s in enumerate(result.get("subtitles", [])):
        if s.get("language") == "ar":
            existing_ar_url = s.get("url", "")
            ar_idx = i
            break

    # If CDN has Arabic, check if the content is actually valid
    if existing_ar_url and existing_ar_url.startswith("http"):
        try:
            client = get_httpx_client()
            req = client.build_request("GET", existing_ar_url, headers=PROXY_HEADERS)
            resp = await client.send(req)
            raw = resp.content
            qmark = raw.count(b"?")
            high = sum(1 for b in raw if b >= 0x80)
            if qmark < len(raw) * 0.5 and high > 50:
                return  # CDN subtitle is valid, keep it (correct timing)
        except Exception:
            pass

    # CDN Arabic is missing or corrupted, try OpenSubtitles
    svc = OpenSubtitlesService(OPENSUBTITLES_API_KEY)

    parts = detailPath.split("-")
    title_parts = []
    for p in parts:
        if any(c.isupper() for c in p):
            break
        title_parts.append(p)
    title = " ".join(title_parts) if title_parts else parts[0]
    media_type = "episode" if season > 0 else "movie"

    os_result = await svc.search(
        query=title,
        languages="ar",
        type=media_type,
        season=season if season > 0 else None,
        episode=episode if episode > 0 else None,
    )

    os_ar = None
    for item in (os_result.get("data") or []):
        attrs = item.get("attributes", {})
        lang_code = (attrs.get("language") or "").lower()
        if lang_code == "ar":
            file_id = attrs.get("files", [{}])[0].get("file_id")
            if file_id:
                os_ar = {
                    "url": f"/v1/os/{file_id}",
                    "label": "Arabic",
                    "language": "ar",
                    "format": "srt",
                }
                break

    if os_ar is None:
        return

    if ar_idx >= 0:
        result["subtitles"][ar_idx] = os_ar
    else:
        result["subtitles"].append(os_ar)


@app.get("/v1/os/{file_id}")
async def opensubtitles_subtitle(file_id: int):
    """Download and return an OpenSubtitles subtitle file."""
    if not OPENSUBTITLES_API_KEY:
        raise HTTPException(status_code=400, detail="OpenSubtitles API key not configured")
    try:
        svc = OpenSubtitlesService(OPENSUBTITLES_API_KEY)
        content = await svc.download(file_id)
        return StreamingResponse(
            iter([content]),
            media_type="text/plain",
            headers={"Content-Disposition": "attachment; filename=subtitle.srt"},
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


PROXY_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:137.0) Gecko/20100101 Firefox/137.0",
    "Referer": "https://videodownloader.site/",
    "Origin": "https://videodownloader.site/",
}


_client: httpx.AsyncClient | None = None


def get_httpx_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(follow_redirects=True, timeout=None)
    return _client


@app.api_route("/v1/proxy", methods=["GET", "HEAD"])
async def proxy_video(url: str = Query(...), filename: str = Query(None), request: Request = None):
    """Proxy video through backend to set the required Referer header."""
    client = get_httpx_client()
    try:
        upstream_headers = dict(PROXY_HEADERS)
        range_header = request.headers.get("range") if request else None
        if range_header:
            upstream_headers["range"] = range_header

        req = client.build_request("GET", url, headers=upstream_headers)
        resp = await client.send(req, stream=True)

        resp_headers = {}
        for key in ("content-type", "accept-ranges", "content-range", "content-length"):
            val = resp.headers.get(key)
            if val:
                resp_headers[key] = val

        if filename:
            safe_name = filename.encode("ascii", errors="replace").decode()
            resp_headers["Content-Disposition"] = f'attachment; filename="{safe_name}"'

        return StreamingResponse(
            resp.aiter_bytes(),
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type", "video/mp4"),
            headers=resp_headers,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.on_event("shutdown")
async def shutdown():
    global _client
    if _client:
        await _client.aclose()
        _client = None
    from tmdb_service import close_all as close_tmdb
    await close_tmdb()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
