"""Read-only API for indexed photos, originals and cached WebP previews."""

import mimetypes
from pathlib import Path
from typing import Optional, Type, TypeVar
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import PROJECT_ROOT, get_db
from app.models.photo import Photo
from app.schemas.photo import PhotoDetail, PhotoListItem, PhotoPage
from app.services.media_types import classify_media


router = APIRouter(prefix="/api/photos", tags=["photos"])
SchemaT = TypeVar("SchemaT", bound=PhotoListItem)
STREAM_CHUNK_BYTES = 1024 * 1024
CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".nef": "image/x-nikon-nef",
    ".nrw": "image/x-nikon-nrw",
    ".arw": "image/x-sony-arw",
    ".cr2": "image/x-canon-cr2",
    ".cr3": "image/x-canon-cr3",
    ".raf": "image/x-fuji-raf",
    ".dng": "image/x-adobe-dng",
    ".orf": "image/x-olympus-orf",
    ".rw2": "image/x-panasonic-rw2",
    ".psd": "image/vnd.adobe.photoshop",
    ".psb": "image/vnd.adobe.photoshop",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".m4v": "video/x-m4v",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska",
}


def _content_type(extension: str) -> str:
    key = extension.casefold()
    if key in CONTENT_TYPES:
        return CONTENT_TYPES[key]
    guessed, _encoding = mimetypes.guess_type(f"file{key}")
    return guessed or "application/octet-stream"


def _parse_byte_range(header: Optional[str], file_size: int):
    """Parse a single 'bytes=start-end' range; raises ValueError otherwise."""
    if header is None or not header.strip():
        return None
    value = header.strip()
    if not value.lower().startswith("bytes="):
        raise ValueError("Range 头格式无效")
    spec = value[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        raise ValueError("Range 头格式无效")
    start_text, end_text = spec.split("-", 1)
    try:
        if start_text:
            start = int(start_text)
            end = int(end_text) if end_text else file_size - 1
        else:
            suffix = int(end_text)
            if suffix <= 0:
                raise ValueError("Range 长度无效")
            start = max(0, file_size - suffix)
            end = file_size - 1
    except (TypeError, ValueError) as error:
        raise ValueError("Range 头格式无效") from error
    if file_size <= 0 or start < 0 or start >= file_size or end < start:
        raise ValueError("Range 超出文件范围")
    return start, min(end, file_size - 1)


def _iter_file_range(path: Path, start: int, length: int):
    with path.open("rb") as handle:
        handle.seek(start)
        remaining = length
        while remaining > 0:
            chunk = handle.read(min(STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _serialize_photo(photo: Photo, schema: Type[SchemaT]) -> SchemaT:
    payload = {
        field: getattr(photo, field)
        for field in schema.model_fields
        if field not in {"thumbnail_url", "media_type"}
    }
    payload["thumbnail_url"] = (
        f"/api/photos/{photo.id}/thumbnail" if photo.thumbnail_path else None
    )
    payload["media_type"] = classify_media(f"asset{photo.extension}").value
    return schema.model_validate(payload)


def _get_photo(photo_id: int, db: Session) -> Photo:
    photo = db.get(Photo, photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="照片不存在")
    return photo


@router.get("", response_model=PhotoPage)
def list_photos(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    extension: Optional[str] = Query(None, pattern=r"^\.[A-Za-z0-9]+$"),
    db: Session = Depends(get_db),
) -> PhotoPage:
    filters = [Photo.extension == extension.casefold()] if extension else []
    total = db.scalar(select(func.count()).select_from(Photo).where(*filters)) or 0
    photos = db.scalars(
        select(Photo)
        .where(*filters)
        .order_by(Photo.capture_time.is_(None), Photo.capture_time.desc(), Photo.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return PhotoPage(
        items=[_serialize_photo(photo, PhotoListItem) for photo in photos],
        page=page,
        page_size=page_size,
        total=total,
        pages=(total + page_size - 1) // page_size,
    )


@router.get("/{photo_id}", response_model=PhotoDetail)
def get_photo(photo_id: int, db: Session = Depends(get_db)) -> PhotoDetail:
    return _serialize_photo(_get_photo(photo_id, db), PhotoDetail)


@router.get("/{photo_id}/file")
def get_photo_file(
    photo_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """Stream the original file; supports single HTTP Range requests (video)."""
    photo = _get_photo(photo_id, db)
    source = Path(photo.file_path)
    if not source.is_file():
        raise HTTPException(status_code=404, detail="原文件不存在")
    try:
        file_size = source.stat().st_size
    except OSError:
        raise HTTPException(status_code=404, detail="原文件不存在") from None
    media_type = _content_type(photo.extension)
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": (
            "inline; filename*=UTF-8''" + quote(photo.file_name)
        ),
    }
    try:
        byte_range = _parse_byte_range(
            request.headers.get("range"), file_size
        )
    except ValueError:
        raise HTTPException(
            status_code=416,
            detail="Range 无效",
            headers={"Content-Range": f"bytes */{file_size}"},
        ) from None
    if byte_range is None:
        headers["Content-Length"] = str(file_size)
        return StreamingResponse(
            _iter_file_range(source, 0, file_size),
            media_type=media_type,
            headers=headers,
        )
    start, end = byte_range
    length = end - start + 1
    headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
    headers["Content-Length"] = str(length)
    return StreamingResponse(
        _iter_file_range(source, start, length),
        status_code=206,
        media_type=media_type,
        headers=headers,
    )


@router.get("/{photo_id}/thumbnail", response_class=FileResponse)
def get_thumbnail(photo_id: int, db: Session = Depends(get_db)) -> FileResponse:
    photo = _get_photo(photo_id, db)
    if not photo.thumbnail_path:
        raise HTTPException(status_code=404, detail="预览图不存在")

    relative = Path(photo.thumbnail_path)
    if (
        relative.is_absolute()
        or relative.drive
        or relative.parts[:2] != ("data", "thumbnails")
    ):
        raise HTTPException(status_code=404, detail="预览图不存在")

    thumbnail_root = (PROJECT_ROOT / "data" / "thumbnails").resolve()
    candidate = (PROJECT_ROOT / relative).resolve()
    try:
        candidate.relative_to(thumbnail_root)
    except ValueError:
        raise HTTPException(status_code=404, detail="预览图不存在") from None

    if (
        candidate == thumbnail_root
        or candidate.suffix.casefold() != ".webp"
        or not candidate.is_file()
    ):
        raise HTTPException(status_code=404, detail="预览图不存在")
    return FileResponse(candidate, media_type="image/webp")
