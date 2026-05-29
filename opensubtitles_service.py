import httpx

BASE_URL = "https://api.opensubtitles.com/api/v1"

USER_AGENT = "MovieBoxApp v1.0"


class OpenSubtitlesService:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=BASE_URL,
                headers={
                    "Api-Key": self.api_key,
                    "User-Agent": USER_AGENT,
                    "Content-Type": "application/json",
                },
                follow_redirects=True,
                timeout=30,
            )
        return self._client

    async def search(
        self,
        query: str | None = None,
        imdb_id: str | None = None,
        languages: str = "en",
        type: str = "movie",
        season: int | None = None,
        episode: int | None = None,
        year: str | None = None,
    ) -> dict:
        client = await self._get_client()
        params: dict = {
            "languages": languages,
            "type": type,
        }
        if query:
            params["query"] = query
        if imdb_id:
            imdb_id = imdb_id.replace("tt", "").split(" ")[0]
            params["imdb_id"] = imdb_id
        if season is not None:
            params["season_number"] = season
        if episode is not None:
            params["episode_number"] = episode
        if year:
            params["year"] = year
        resp = await client.get("/subtitles", params=params)
        resp.raise_for_status()
        return resp.json()

    async def download(self, file_id: int) -> bytes:
        client = await self._get_client()
        resp = await client.post("/download", json={"file_id": file_id})
        resp.raise_for_status()
        data = resp.json()
        link = data.get("link")
        if not link:
            raise ValueError(f"No download link in response: {data}")
        sub_resp = await client.get(link)
        sub_resp.raise_for_status()
        return sub_resp.content

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None
