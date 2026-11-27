"""Public JSON shapes for timeline, map summaries and runtime settings."""

from typing import Optional

from pydantic import BaseModel, Field


class TimelineCover(BaseModel):
    logical_photo_id: int
    thumbnail_url: str


class TimelineDayLocation(BaseModel):
    place_id: int
    name: str
    photo_count: int


class TimelineDay(BaseModel):
    key: str
    photo_count: int
    covers: list[TimelineCover]
    locations: list[TimelineDayLocation] = Field(default_factory=list)


class TimelineMonth(BaseModel):
    key: str
    photo_count: int
    days: list[TimelineDay]


class TimelineYear(BaseModel):
    key: str
    photo_count: int
    months: list[TimelineMonth]


class TimelineUnknown(BaseModel):
    photo_count: int
    covers: list[TimelineCover]


class TimelineSummaryResponse(BaseModel):
    years: list[TimelineYear]
    unknown: TimelineUnknown
    total: int


class TimelineMemoryYearGroup(BaseModel):
    year: int
    years_ago: int
    date: str
    photo_count: int
    covers: list[TimelineCover]
    locations: list[TimelineDayLocation] = Field(default_factory=list)


class TimelineMemoryHighlightDay(BaseModel):
    date: str
    year: int
    day_offset: int
    photo_count: int
    covers: list[TimelineCover]
    locations: list[TimelineDayLocation] = Field(default_factory=list)


class TimelineMemoriesResponse(BaseModel):
    month: int
    day: int
    mode: str  # "exact" | "seasonal" | "highlights" | "empty"
    exact_groups: list[TimelineMemoryYearGroup] = Field(default_factory=list)
    nearby_days: list[TimelineMemoryHighlightDay] = Field(default_factory=list)


class MapRegionCover(BaseModel):
    place_id: int
    thumbnail_url: str


class MapPlaceCover(BaseModel):
    logical_photo_id: int
    thumbnail_url: str


class MapRegionPlace(BaseModel):
    place_id: int
    name: str
    city: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]
    photo_count: int
    covers: list[MapPlaceCover]


class MapRegion(BaseModel):
    key: str
    country: Optional[str]
    region: Optional[str]
    photo_count: int
    place_count: int
    latitude: Optional[float]
    longitude: Optional[float]
    covers: list[MapRegionCover]
    places: list[MapRegionPlace]


class MapUnlocatedPlace(BaseModel):
    place_id: int
    name: str
    country: Optional[str]
    region: Optional[str]
    city: Optional[str]
    photo_count: int


class MapRegionsTotals(BaseModel):
    regions: int
    places: int
    photos: int


class MapRegionsResponse(BaseModel):
    regions: list[MapRegion]
    unlocated: list[MapUnlocatedPlace]
    totals: MapRegionsTotals


class MapPlaceSummary(BaseModel):
    place_id: int
    name: str
    country: Optional[str]
    region: Optional[str]
    city: Optional[str]
    district: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]
    photo_count: int


class MapCountrySummary(BaseModel):
    country: str
    place_count: int
    photo_count: int


class MapCitySummary(BaseModel):
    country: Optional[str]
    region: Optional[str]
    city: str
    place_count: int
    photo_count: int


class MapTotals(BaseModel):
    places: int
    photos: int


class MapSummaryResponse(BaseModel):
    places: list[MapPlaceSummary]
    countries: list[MapCountrySummary]
    cities: list[MapCitySummary]
    totals: MapTotals


class SettingsCounts(BaseModel):
    photos: int
    logical_photos: int
    logical_photo_members: int
    places: int
    logical_photo_locations: int
    logical_photo_location_clears: int
    albums: int
    smart_albums: int = 0
    trips: int


class SettingsGeocoding(BaseModel):
    enabled: bool
    endpoint: str
    min_interval_seconds: float


class SettingsResponse(BaseModel):
    version: str
    database_path: str
    database_size_bytes: int
    thumbnail_dir: str
    counts: SettingsCounts
    geocoding: SettingsGeocoding
