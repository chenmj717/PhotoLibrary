"""Public JSON shapes for the read-only Logical Photo location view."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, PositiveInt, field_validator


class LocationPlace(BaseModel):
    id: int
    name: str
    country: Optional[str]
    region: Optional[str]
    city: Optional[str]
    district: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]


class RawGps(BaseModel):
    latitude: float
    longitude: float


class LocationAssignment(BaseModel):
    place: LocationPlace
    source: str
    confidence: float
    confirmed: bool
    manual_override: bool
    layer: str
    updated_at: datetime


class LogicalPhotoLocationResponse(BaseModel):
    logical_photo_id: int
    raw: Optional[RawGps]
    auto: Optional[LocationAssignment]
    user: Optional[LocationAssignment]
    effective: Optional[LocationAssignment]
    cleared: bool = False


class PlaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None
    district: Optional[str] = None
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)

    @field_validator("name")
    @classmethod
    def _normalize_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("name 不能为空")
        return trimmed

    @field_validator("country", "region", "city", "district")
    @classmethod
    def _normalize_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class PlaceCreateResponse(BaseModel):
    place: LocationPlace
    created: bool


class PlaceCover(BaseModel):
    logical_photo_id: int
    thumbnail_url: str


class PlaceUsageItem(LocationPlace):
    photo_count: int
    covers: list[PlaceCover] = Field(default_factory=list)


class PlaceListPage(BaseModel):
    items: list[PlaceUsageItem]
    page: int
    page_size: int
    total: int
    pages: int


class LocationSetRequest(BaseModel):
    place_id: PositiveInt


class LocationBatchIdsRequest(BaseModel):
    logical_photo_ids: list[PositiveInt] = Field(min_length=1, max_length=200)


class LocationBatchRequest(LocationBatchIdsRequest):
    place_id: PositiveInt


class LocationBatchResponse(BaseModel):
    place: LocationPlace
    updated: int
    unchanged: int


class LocationBatchClearResponse(BaseModel):
    cleared: int
    unchanged: int


class LocationBatchUnconfirmResponse(BaseModel):
    unconfirmed: int
    unchanged: int
    skipped_manual: int
    skipped_no_assignment: int

class PlaceUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None
    district: Optional[str] = None
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)

    @field_validator("name")
    @classmethod
    def _validate_optional_name(cls, value: Optional[str]) -> str:
        if value is None:
            raise ValueError("name 不能为 null")
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("name 不能为空")
        return trimmed

    @field_validator("country", "region", "city", "district")
    @classmethod
    def _normalize_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class LocationCoverageResponse(BaseModel):
    logical_photos: int
    photos: int
    photos_with_gps: int
    logical_photos_with_gps: int
    located_logical_photos: int
    without_location: int
    cleared_logical_photos: int
    suggested_unconfirmed: int
    manual_locations: int
    auto_locations: int


class LocationAutoRunRequest(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)


class LocationAutoRunResponse(BaseModel):
    geocoding_enabled: bool
    geocoded: int
    geocoding_skipped: int
    suggested: int
    remaining_without_location: int
    notes: str
