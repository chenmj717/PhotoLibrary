"""Public JSON shapes for tags and Logical Photo tag assignment."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, PositiveInt, field_validator, model_validator


MAX_TAG_NAME_LENGTH = 40


def _normalize_tag_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("标签名称不能为空")
    if len(trimmed) > MAX_TAG_NAME_LENGTH:
        raise ValueError(f"标签名称不能超过 {MAX_TAG_NAME_LENGTH} 个字符")
    return trimmed


class TagItem(BaseModel):
    id: int
    name: str
    photo_count: int
    created_at: datetime


class TagSummary(BaseModel):
    id: int
    name: str
    photo_count: int


class TagListResponse(BaseModel):
    items: list[TagItem]
    total: int


class TagCreateRequest(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _normalize_tag_name(value)


class TagUpdateRequest(TagCreateRequest):
    pass


class TagCreateResponse(BaseModel):
    tag: TagSummary
    created: bool


class TagDeleteResponse(BaseModel):
    deleted: bool
    unlinked: int


class LogicalPhotoTagAssignRequest(BaseModel):
    logical_photo_ids: list[PositiveInt] = Field(min_length=1, max_length=200)
    tag_id: Optional[PositiveInt] = None
    name: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _validate_optional_name(cls, value: Optional[str]) -> str:
        if value is None:
            raise ValueError("标签名称不能为 null")
        return _normalize_tag_name(value)

    @model_validator(mode="after")
    def _require_exactly_one_target(self) -> "LogicalPhotoTagAssignRequest":
        if (self.tag_id is None) == (self.name is None):
            raise ValueError("tag_id 与 name 必须且只能提供一个")
        return self


class LogicalPhotoTagAssignResponse(BaseModel):
    tag: TagSummary
    added: int
    already: int
    missing_ids: list[int]


class LogicalPhotoTagRemoveRequest(BaseModel):
    logical_photo_ids: list[PositiveInt] = Field(min_length=1, max_length=200)
    tag_id: PositiveInt


class LogicalPhotoTagRemoveResponse(BaseModel):
    removed: int
    missing_ids: list[int]


class LogicalPhotoTagsResponse(BaseModel):
    items: list[TagItem]
