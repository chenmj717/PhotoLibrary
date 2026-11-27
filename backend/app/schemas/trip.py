"""Public JSON shapes for trips."""

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field, PositiveInt, field_validator, model_validator

from app.schemas.logical_photo import LogicalPhotoListItem


class TripItem(BaseModel):
    id: int
    name: str
    description: Optional[str]
    start_date: Optional[date]
    end_date: Optional[date]
    photo_count: int
    cover: Optional[LogicalPhotoListItem]
    created_at: datetime
    updated_at: datetime


class TripListPage(BaseModel):
    items: list[TripItem]
    page: int
    page_size: int
    total: int
    pages: int


def _normalize_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("name 不能为空")
    if len(trimmed) > 200:
        raise ValueError("name 不能超过 200 个字符")
    return trimmed


def _normalize_description(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


class TripCreateRequest(BaseModel):
    name: str
    description: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    # Optional auto-fill helper: Logical Photos assigned to these places and
    # captured inside [start_date, end_date] are added after creation.
    place_ids: list[PositiveInt] = Field(default_factory=list, max_length=100)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _normalize_name(value)

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_description(value)

    @model_validator(mode="after")
    def _validate_date_range(self) -> "TripCreateRequest":
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.start_date > self.end_date
        ):
            raise ValueError("start_date 不能晚于 end_date")
        return self


class TripUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    cover_logical_photo_id: Optional[PositiveInt] = None

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: Optional[str]) -> str:
        if value is None:
            raise ValueError("name 不能为 null")
        return _normalize_name(value)

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_description(value)

    @model_validator(mode="after")
    def _validate_date_range(self) -> "TripUpdateRequest":
        if (
            self.start_date is not None
            and self.end_date is not None
            and self.start_date > self.end_date
        ):
            raise ValueError("start_date 不能晚于 end_date")
        return self


class TripPhotosAddRequest(BaseModel):
    logical_photo_ids: list[PositiveInt] = Field(min_length=1, max_length=200)


class TripPhotosAddResponse(BaseModel):
    added: int
    already_present: int


class TripPhotoRemoveResponse(BaseModel):
    removed: bool


class TripDeleteResponse(BaseModel):
    deleted: bool
    id: int
