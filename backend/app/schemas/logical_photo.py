"""Public JSON shapes for read-only logical photo queries."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.photo import PhotoDetail, PhotoListItem
from app.schemas.tag import TagItem


class LogicalPhotoListItem(BaseModel):
    id: int
    grouping_method: str
    member_count: int
    representative: PhotoListItem
    created_at: datetime
    updated_at: datetime


class LogicalPhotoMember(PhotoDetail):
    photo_id: int
    role: str
    match_method: str
    confidence: float


class LogicalPhotoDetail(BaseModel):
    id: int
    grouping_method: str
    representative_photo_id: int
    representative: PhotoListItem
    members: list[LogicalPhotoMember]
    tags: list[TagItem] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class LogicalPhotoPage(BaseModel):
    items: list[LogicalPhotoListItem]
    page: int
    page_size: int
    total: int
    pages: int


class LogicalPhotoStatus(BaseModel):
    physical_photos: int
    grouped_photos: int
    ungrouped_photos: int
    logical_photos: int
    grouping_complete: bool


class LogicalPhotoCalendarMonth(BaseModel):
    month: int
    count: int


class LogicalPhotoCalendarYear(BaseModel):
    year: int
    count: int
    months: list[LogicalPhotoCalendarMonth]


class LogicalPhotoCalendarResponse(BaseModel):
    years: list[LogicalPhotoCalendarYear]
    unknown: int
