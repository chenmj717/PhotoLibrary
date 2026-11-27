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


def _normalize_optional_str(value: Optional[str], max_len: int = 120) -> Optional[str]:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > max_len:
        raise ValueError(f"不能超过 {max_len} 个字符")
    return trimmed


class SmartAlbumRules(BaseModel):
    q: Optional[str] = None
    favorite: Optional[bool] = None
    min_rating: Optional[int] = Field(None, ge=1, le=5)
    place_id: Optional[PositiveInt] = None
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None
    tag_id: Optional[PositiveInt] = None
    year: Optional[int] = Field(None, ge=1900, le=2200)
    month: Optional[int] = Field(None, ge=1, le=12)
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    camera_model: Optional[str] = None
    media_kind: Optional[str] = Field(None, pattern=r"^(raw|video|live|image)$")
    location: Optional[str] = Field(None, pattern=r"^(missing|located)$")

    @field_validator("q", "country", "region", "city", "camera_model")
    @classmethod
    def _clean_strings(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_optional_str(value, 120)

    @field_validator("date_from", "date_to")
    @classmethod
    def _validate_dates(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            return None
        datetime.strptime(trimmed, "%Y-%m-%d")
        return trimmed

    def has_any_rule(self) -> bool:
        return any(
            getattr(self, field_name) is not None
            for field_name in (
                "q",
                "favorite",
                "min_rating",
                "place_id",
                "country",
                "region",
                "city",
                "tag_id",
                "year",
                "month",
                "date_from",
                "date_to",
                "camera_model",
                "media_kind",
                "location",
            )
        )


class SmartAlbumItem(BaseModel):
    id: int
    name: str
    description: Optional[str]
    rules: SmartAlbumRules
    photo_count: int
    cover: Optional[LogicalPhotoListItem]
    created_at: datetime
    updated_at: datetime


class SmartAlbumListResponse(BaseModel):
    items: list[SmartAlbumItem]


class SmartAlbumCreateRequest(BaseModel):
    name: str
    description: Optional[str] = None
    rules: SmartAlbumRules

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _normalize_name(value)

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_description(value)


class SmartAlbumUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    rules: Optional[SmartAlbumRules] = None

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


class SmartAlbumPreviewResponse(BaseModel):
    photo_count: int
    sample: list[LogicalPhotoListItem]
