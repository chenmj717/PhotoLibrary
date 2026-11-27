"""Public JSON shapes for albums."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, PositiveInt, field_validator

from app.schemas.logical_photo import LogicalPhotoListItem


class AlbumItem(BaseModel):
    id: int
    name: str
    description: Optional[str]
    photo_count: int
    cover: Optional[LogicalPhotoListItem]
    created_at: datetime
    updated_at: datetime


class AlbumListPage(BaseModel):
    items: list[AlbumItem]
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


class AlbumCreateRequest(BaseModel):
    name: str
    description: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _normalize_name(value)

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_description(value)


class AlbumUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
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


class AlbumPhotosAddRequest(BaseModel):
    logical_photo_ids: list[PositiveInt] = Field(min_length=1, max_length=200)


class AlbumPhotosAddResponse(BaseModel):
    added: int
    already_present: int


class AlbumPhotoRemoveResponse(BaseModel):
    removed: bool


class AlbumDeleteResponse(BaseModel):
    deleted: bool
    id: int
