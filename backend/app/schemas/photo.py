"""Explicit public JSON shape for the photo API."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class PhotoListItem(BaseModel):
    id: int
    file_name: str
    extension: str
    media_type: str
    capture_time: Optional[datetime]
    width: Optional[int]
    height: Optional[int]
    camera_make: Optional[str]
    camera_model: Optional[str]
    focal_length: Optional[float]
    aperture: Optional[float]
    shutter_speed: Optional[float]
    iso: Optional[int]
    rating: int
    favorite: bool
    is_missing: bool
    thumbnail_url: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]
    country: Optional[str]
    region: Optional[str]
    city: Optional[str]
    district: Optional[str]
    place_name: Optional[str]


class PhotoDetail(PhotoListItem):
    file_path: str
    file_size: int
    file_mtime_ns: Optional[int]
    lens_model: Optional[str]
    location_source: Optional[str]
    created_at: datetime
    updated_at: datetime
    last_seen_at: Optional[datetime]


class PhotoPage(BaseModel):
    items: list[PhotoListItem]
    page: int
    page_size: int
    total: int
    pages: int
