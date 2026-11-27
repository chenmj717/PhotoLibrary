"""Public shapes for per-Place memories (map/place story content)."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, PositiveInt


class PlaceMemoryPhoto(BaseModel):
    logical_photo_id: int
    thumbnail_url: str


class PlaceMemoryItem(BaseModel):
    place_id: int
    emoji: Optional[str]
    note: Optional[str]
    cover_logical_photo_id: Optional[int]
    cover_thumbnail_url: Optional[str] = None
    representative_photo_ids: list[int] = []
    representative_photos: list[PlaceMemoryPhoto] = []
    custom_image_url: Optional[str] = None
    updated_at: Optional[datetime] = None


class PlaceMemoryUpdateRequest(BaseModel):
    emoji: Optional[str] = Field(None, max_length=16)
    note: Optional[str] = Field(None, max_length=500)
    cover_logical_photo_id: Optional[PositiveInt] = None
    representative_photo_ids: Optional[list[PositiveInt]] = None


class PlaceMemoryListResponse(BaseModel):
    items: list[PlaceMemoryItem]
