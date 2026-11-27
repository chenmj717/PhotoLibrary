"""Public JSON shapes for local auto-tagging (phase 1)."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, PositiveInt, field_validator, model_validator


class TagLabel(BaseModel):
    name: str
    prompt: str


class AutoTaggingStatusResponse(BaseModel):
    runtime_available: bool
    model_installed: bool
    model_size_bytes: int
    model_dir: str
    labels: list[TagLabel]
    pending_suggestions: int
    processed_photos: int


class ModelDownloadQueuedResponse(BaseModel):
    job_id: str
    status: str


class ModelDownloadJob(BaseModel):
    job_id: str
    status: str
    stage: str
    downloaded_bytes: int = 0
    total_bytes: int = 0
    file: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime
    finished_at: Optional[datetime]


class ModelDownloadJobListResponse(BaseModel):
    items: list[ModelDownloadJob]


class AutoTagRunRequest(BaseModel):
    scope: str = "unprocessed"
    logical_photo_ids: Optional[list[PositiveInt]] = None
    threshold: float = Field(default=0.25, ge=0.05, le=0.9)


class AutoTagRunQueuedResponse(BaseModel):
    job_id: str
    status: str


class AutoTagRunJob(BaseModel):
    job_id: str
    status: str
    stage: str
    scope: str
    threshold: float
    processed: int
    total: int
    suggestions: int
    errors: int
    error: Optional[str]
    created_at: datetime
    finished_at: Optional[datetime]


class AutoTagRunJobListResponse(BaseModel):
    items: list[AutoTagRunJob]


class SuggestionListItem(BaseModel):
    name: str
    count: int
    avg_confidence: float


class SuggestionListResponse(BaseModel):
    items: list[SuggestionListItem]
    total: int
    pending_photos: int


class SuggestionSelectionRequest(BaseModel):
    names: Optional[list[str]] = None
    ids: Optional[list[PositiveInt]] = None

    @field_validator("names")
    @classmethod
    def _normalize_names(cls, value):
        if value is None:
            return None
        cleaned = []
        for name in value:
            if not isinstance(name, str):
                raise ValueError("标签名称必须是字符串")
            trimmed = name.strip()
            if not trimmed:
                raise ValueError("标签名称不能为空")
            cleaned.append(trimmed)
        return cleaned

    @model_validator(mode="after")
    def _require_selection(self) -> "SuggestionSelectionRequest":
        has_names = bool(self.names)
        has_ids = bool(self.ids)
        if not has_names and not has_ids:
            raise ValueError("names 与 ids 至少提供一个")
        return self


class SuggestionAcceptResponse(BaseModel):
    accepted: int
    tags_created: int
    photos_linked: int


class SuggestionRejectResponse(BaseModel):
    rejected: int
