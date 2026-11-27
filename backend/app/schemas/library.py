"""Public JSON shapes for the in-app library import API."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


IMPORT_NOTE = "将增量导入，不会修改原始照片"


class LibraryImportPreviewResponse(BaseModel):
    path: str
    exists: bool
    is_directory: bool
    media_files: int
    standard_images: int
    raw_images: int
    edited_media: int
    sidecars: int
    note: str = IMPORT_NOTE


class LibraryImportRequest(BaseModel):
    path: str
    generate_thumbnails: bool = True
    group: bool = True


class LibraryImportQueuedResponse(BaseModel):
    job_id: str
    status: str


class LibraryImportCounts(BaseModel):
    scanned_files: int = 0
    media_assets: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    missing_marked: int = 0
    metadata_errors: int = 0
    scan_errors: int = 0
    thumbnail_total: int = 0
    thumbnail_generated: int = 0
    thumbnail_skipped: int = 0
    thumbnail_errors: int = 0
    logical_photos: int = 0
    members: int = 0
    two_member_groups: int = 0
    singletons: int = 0


class LibraryImportJob(BaseModel):
    job_id: str
    path: str
    status: str
    stage: str
    created_at: datetime
    finished_at: Optional[datetime]
    counts: LibraryImportCounts
    error: Optional[str]


class LibraryImportJobListResponse(BaseModel):
    items: list[LibraryImportJob]

class LibrarySettingsResponse(BaseModel):
    library_root: Optional[str]
    exists: bool
    is_directory: bool
    photo_count: int


class LibrarySettingsUpdateRequest(BaseModel):
    library_root: str
    remap_existing: bool = False


class LibrarySettingsUpdateResponse(LibrarySettingsResponse):
    remapped: int = 0
    previous_root: Optional[str] = None


class OrganizeByDateItem(BaseModel):
    date: str
    count: int


class OrganizePreviewSample(BaseModel):
    source_path: str
    destination_path: str
    date: Optional[str]


class OrganizePreviewResponse(BaseModel):
    source: str
    target: str
    scope: str
    total: int
    dated: int
    undated: int
    conflicts: int
    already_in_place: int
    by_date: list[OrganizeByDateItem]
    sample: list[OrganizePreviewSample]


class OrganizePreviewRequest(BaseModel):
    source_path: Optional[str] = None
    scope: str = "loose"
    library_root: Optional[str] = None


class OrganizeRequest(BaseModel):
    source_path: Optional[str] = None
    scope: str = "loose"
    mode: str
    library_root: Optional[str] = None


class OrganizeQueuedResponse(BaseModel):
    job_id: str
    status: str


class OrganizeJobCounts(BaseModel):
    planned: int = 0
    organized: int = 0
    copied: int = 0
    moved: int = 0
    undated: int = 0
    skipped_conflict: int = 0
    already_in_place: int = 0
    errors: int = 0
    scanned_files: int = 0
    media_assets: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    missing_marked: int = 0
    metadata_errors: int = 0
    scan_errors: int = 0
    thumbnail_total: int = 0
    thumbnail_generated: int = 0
    thumbnail_skipped: int = 0
    thumbnail_errors: int = 0
    logical_photos: int = 0
    members: int = 0
    two_member_groups: int = 0
    singletons: int = 0


class OrganizeResultPayload(BaseModel):
    planned: int
    organized: int
    copied: int
    moved: int
    undated: int
    skipped_conflict: int
    already_in_place: int
    errors: int
    manifest_path: str


class OrganizeJob(BaseModel):
    job_id: str
    status: str
    stage: str
    source: str
    target: str
    mode: str
    counts: OrganizeJobCounts
    result: Optional[OrganizeResultPayload]
    error: Optional[str]
    created_at: datetime
    finished_at: Optional[datetime]


class OrganizeJobListResponse(BaseModel):
    items: list[OrganizeJob]

class LibraryBackupItem(BaseModel):
    name: str
    path: str
    size_bytes: int
    created_at: str


class LibraryBackupListResponse(BaseModel):
    items: list[LibraryBackupItem]


class LibraryBackupCreateRequest(BaseModel):
    reason: str = "manual"


class LibraryBackupRestoreResponse(BaseModel):
    restored: bool
    safety_backup: Optional[str]
