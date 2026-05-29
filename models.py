from pydantic import BaseModel
from typing import Optional


class CastMember(BaseModel):
    id: int = 0
    name: str
    image: Optional[str] = None
    character: Optional[str] = None


class PersonCreditItem(BaseModel):
    id: int
    title: str
    type: str
    poster: Optional[str] = None
    year: Optional[str] = None
    rating: Optional[float] = None
    character: str = ""


class PersonResponse(BaseModel):
    id: int
    name: str
    biography: str = ""
    birthday: Optional[str] = None
    deathday: Optional[str] = None
    placeOfBirth: Optional[str] = None
    profilePath: Optional[str] = None
    knownForDepartment: str = ""
    credits: list[PersonCreditItem] = []


class MediaItem(BaseModel):
    id: str
    title: str
    type: str  # movie / tv
    poster: Optional[str] = None
    backdrop: Optional[str] = None
    year: Optional[str] = None
    rating: Optional[float] = None
    genre: Optional[str] = None
    duration: Optional[str] = None
    country: Optional[str] = None
    description: Optional[str] = None
    detailPath: str


class HomeCategory(BaseModel):
    title: str
    items: list[MediaItem]


class HomeResponse(BaseModel):
    categories: list[HomeCategory]


class SearchResponse(BaseModel):
    items: list[MediaItem]
    hasMore: bool = False
    total: int = 0


class MediaDetail(BaseModel):
    id: str
    title: str
    type: str
    poster: Optional[str] = None
    backdrop: Optional[str] = None
    year: Optional[str] = None
    rating: Optional[float] = None
    genre: Optional[str] = None
    duration: Optional[str] = None
    country: Optional[str] = None
    description: Optional[str] = None
    detailPath: str
    trailer: Optional[str] = None
    cast: list[CastMember] = []
    seasons: list[dict] = []  # for TV shows


class RecommendationItem(BaseModel):
    id: int
    type: str
    title: str
    posterUrl: Optional[str] = None
    backdropUrl: Optional[str] = None
    rating: float = 0
    year: str = "0"


class TMDBSeason(BaseModel):
    season: int
    episodes: int
    resolutions: list[int] = []


class TMDBDetailResponse(BaseModel):
    id: str
    title: str
    originalTitle: str = ""
    type: str
    poster: Optional[str] = None
    backdrop: Optional[str] = None
    year: Optional[str] = None
    rating: Optional[float] = None
    genre: Optional[str] = None
    duration: Optional[str] = None
    description: Optional[str] = None
    trailer: Optional[str] = None
    cast: list[CastMember] = []
    recommendations: list[RecommendationItem] = []
    seasons: list[TMDBSeason] = []


class SourceItem(BaseModel):
    url: str
    resolution: int
    size: Optional[str] = None


class EpisodeItem(BaseModel):
    episodeNumber: int
    title: str
    overview: str = ""
    stillPath: Optional[str] = None


class SeasonResponse(BaseModel):
    seasonNumber: int
    episodes: list[EpisodeItem]


class SourcesResponse(BaseModel):
    sources: list[SourceItem]
    subtitles: list[dict] = []
