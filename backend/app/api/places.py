"""Create and list semantic places (user-managed and automatic)."""

import json
from io import BytesIO
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.logical_photos import build_logical_photo_page
from app.core.database import PROJECT_ROOT, get_db
from app.models.logical_photo import LogicalPhoto
from app.models.photo import Photo, utc_now
from app.models.place import LogicalPhotoLocation, Place, PlaceMemory
from app.schemas.location import (
    LocationPlace,
    PlaceCover,
    PlaceCreateRequest,
    PlaceCreateResponse,
    PlaceListPage,
    PlaceUpdateRequest,
    PlaceUsageItem,
)
from app.schemas.logical_photo import LogicalPhotoPage
from app.schemas.place_memory import (
    PlaceMemoryItem,
    PlaceMemoryListResponse,
    PlaceMemoryPhoto,
    PlaceMemoryUpdateRequest,
)
from app.services.geocoding import GeocodedPlace
from app.services.location_assignments import (
    find_or_create_place,
    get_place_usage,
    list_places_with_usage,
    place_covers,
    update_place_fields,
)


router = APIRouter(prefix="/api/places", tags=["places"])
memories_router = APIRouter(prefix="/api/place-memories", tags=["places"])

MAX_MEMORY_IMAGE_BYTES = 10 * 1024 * 1024
MEMORY_IMAGE_CHUNK_BYTES = 1024 * 1024
ALLOWED_MEMORY_IMAGE_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".webp"}
)
MEMORY_IMAGE_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
# Patchable module override; by default files live under PROJECT_ROOT/data.
PLACE_MEMORY_IMAGES_ROOT: Optional[Path] = None


def place_payload(place) -> LocationPlace:
    return LocationPlace(
        id=place.id,
        name=place.name,
        country=place.country,
        region=place.region,
        city=place.city,
        district=place.district,
        latitude=place.latitude,
        longitude=place.longitude,
    )


@router.post("", response_model=PlaceCreateResponse)
def create_place(
    payload: PlaceCreateRequest, db: Session = Depends(get_db)
) -> PlaceCreateResponse:
    place, created = find_or_create_place(
        db,
        GeocodedPlace(
            name=payload.name,
            country=payload.country,
            region=payload.region,
            city=payload.city,
            district=payload.district,
            latitude=payload.latitude,
            longitude=payload.longitude,
        ),
    )
    db.commit()
    return PlaceCreateResponse(place=place_payload(place), created=created)


def _cover_payload(entries) -> list:
    return [
        PlaceCover(
            logical_photo_id=entry.logical_photo_id,
            thumbnail_url=entry.thumbnail_url,
        )
        for entry in entries
    ]


@router.get("", response_model=PlaceListPage)
def list_places(
    q: Optional[str] = Query(None, max_length=200),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> PlaceListPage:
    usages, total, pages = list_places_with_usage(
        db, query=q, page=page, page_size=page_size
    )
    covers = place_covers(db, [usage.place.id for usage in usages])
    items = [
        PlaceUsageItem(
            **place_payload(usage.place).model_dump(),
            photo_count=usage.photo_count,
            covers=_cover_payload(covers.get(usage.place.id, [])),
        )
        for usage in usages
    ]
    return PlaceListPage(
        items=items,
        page=page,
        page_size=page_size,
        total=total,
        pages=pages,
    )


def _usage_item(db: Session, usage) -> PlaceUsageItem:
    covers = place_covers(db, [usage.place.id])
    return PlaceUsageItem(
        **place_payload(usage.place).model_dump(),
        photo_count=usage.photo_count,
        covers=_cover_payload(covers.get(usage.place.id, [])),
    )


@router.get("/{place_id}", response_model=PlaceUsageItem)
def get_place(place_id: int, db: Session = Depends(get_db)) -> PlaceUsageItem:
    usage = get_place_usage(db, place_id)
    if usage is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    return _usage_item(db, usage)


@router.get("/{place_id}/logical-photos", response_model=LogicalPhotoPage)
def list_place_logical_photos(
    place_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    favorite: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
) -> LogicalPhotoPage:
    """Logical Photos assigned to this Place, in the shared logical list order."""
    if db.get(Place, place_id) is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    return build_logical_photo_page(
        db,
        page=page,
        page_size=page_size,
        place_id=place_id,
        representative_favorite=favorite,
    )


@router.patch("/{place_id}", response_model=PlaceUsageItem)
def update_place(
    place_id: int,
    payload: PlaceUpdateRequest,
    db: Session = Depends(get_db),
) -> PlaceUsageItem:
    place = db.get(Place, place_id)
    if place is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    changes = payload.model_dump(exclude_unset=True)
    try:
        update_place_fields(db, place, changes)
        db.commit()
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
    usage = get_place_usage(db, place_id)
    if usage is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    return _usage_item(db, usage)

# ---------------------------------------------------------------------------
# Place memories (map iconic image / souvenir note / emoji)
# ---------------------------------------------------------------------------


def _cover_thumbnail_urls(db: Session, cover_ids: list) -> dict:
    unique_ids = sorted({int(cover_id) for cover_id in cover_ids if cover_id})
    if not unique_ids:
        return {}
    rows = db.execute(
        select(LogicalPhoto.id, Photo.id, Photo.thumbnail_path)
        .join(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .where(LogicalPhoto.id.in_(unique_ids))
    ).all()
    return {
        logical_photo_id: f"/api/photos/{photo_id}/thumbnail"
        for logical_photo_id, photo_id, thumbnail_path in rows
        if thumbnail_path
    }


def _custom_image_url(memory: PlaceMemory) -> Optional[str]:
    if not memory.image_filename:
        return None
    return (
        f"/api/places/{memory.place_id}/memory/image"
        f"?v={quote(memory.image_filename)}"
    )


def _representative_ids(memory: PlaceMemory) -> list[int]:
    if not memory.representative_photo_ids:
        return []
    try:
        raw = json.loads(memory.representative_photo_ids)
    except (TypeError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    result: list[int] = []
    for value in raw:
        if isinstance(value, int) and value not in result:
            result.append(value)
    return result[:12]


def _memory_item(memory: PlaceMemory, thumbnails: dict) -> PlaceMemoryItem:
    cover_id = memory.cover_logical_photo_id
    representative_ids = _representative_ids(memory)
    return PlaceMemoryItem(
        place_id=memory.place_id,
        emoji=memory.emoji,
        note=memory.note,
        cover_logical_photo_id=cover_id,
        cover_thumbnail_url=(
            thumbnails.get(cover_id) if cover_id is not None else None
        ),
        representative_photo_ids=representative_ids,
        representative_photos=[
            PlaceMemoryPhoto(
                logical_photo_id=photo_id,
                thumbnail_url=thumbnails[photo_id],
            )
            for photo_id in representative_ids
            if photo_id in thumbnails
        ],
        custom_image_url=_custom_image_url(memory),
        updated_at=memory.updated_at,
    )


def _empty_memory(place_id: int) -> PlaceMemoryItem:
    return PlaceMemoryItem(
        place_id=place_id,
        emoji=None,
        note=None,
        cover_logical_photo_id=None,
        cover_thumbnail_url=None,
        representative_photo_ids=[],
        representative_photos=[],
        custom_image_url=None,
        updated_at=None,
    )


@router.get("/{place_id}/memory", response_model=PlaceMemoryItem)
def get_place_memory(
    place_id: int, db: Session = Depends(get_db)
) -> PlaceMemoryItem:
    if db.get(Place, place_id) is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    memory = db.get(PlaceMemory, place_id)
    if memory is None:
        return _empty_memory(place_id)
    cover_ids = (
        [memory.cover_logical_photo_id]
        if memory.cover_logical_photo_id is not None
        else []
    )
    cover_ids.extend(
        photo_id for photo_id in _representative_ids(memory) if photo_id not in cover_ids
    )
    return _memory_item(memory, _cover_thumbnail_urls(db, cover_ids))


@router.put("/{place_id}/memory", response_model=PlaceMemoryItem)
def update_place_memory(
    place_id: int,
    payload: PlaceMemoryUpdateRequest,
    db: Session = Depends(get_db),
) -> PlaceMemoryItem:
    if db.get(Place, place_id) is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    changes = payload.model_dump(exclude_unset=True)
    cover_id = changes.get("cover_logical_photo_id")
    if cover_id is not None:
        assigned = db.scalar(
            select(LogicalPhotoLocation.id).where(
                LogicalPhotoLocation.logical_photo_id == cover_id,
                LogicalPhotoLocation.place_id == place_id,
            )
        )
        if assigned is None:
            raise HTTPException(
                status_code=422,
                detail="封面照片不属于该地点，无法设为地点记忆封面",
            )
    representative_ids = changes.get("representative_photo_ids")
    if representative_ids is not None:
        representative_ids = list(dict.fromkeys(int(value) for value in representative_ids))[:12]
        if representative_ids:
            assigned_ids = set(
                db.scalars(
                    select(LogicalPhotoLocation.logical_photo_id).where(
                        LogicalPhotoLocation.logical_photo_id.in_(representative_ids),
                        LogicalPhotoLocation.place_id == place_id,
                    )
                ).all()
            )
            missing = [value for value in representative_ids if value not in assigned_ids]
            if missing:
                raise HTTPException(
                    status_code=422,
                    detail="代表照片不属于该地点，无法保存",
                )
    memory = db.get(PlaceMemory, place_id)
    if memory is None:
        memory = PlaceMemory(place_id=place_id)
        db.add(memory)
    for field in ("emoji", "note", "cover_logical_photo_id"):
        if field in changes:
            setattr(memory, field, changes[field])
    if representative_ids is not None:
        memory.representative_photo_ids = json.dumps(representative_ids) if representative_ids else None
    memory.updated_at = utc_now()
    db.commit()
    db.refresh(memory)
    cover_ids = (
        [memory.cover_logical_photo_id]
        if memory.cover_logical_photo_id is not None
        else []
    )
    cover_ids.extend(
        photo_id for photo_id in _representative_ids(memory) if photo_id not in cover_ids
    )
    return _memory_item(memory, _cover_thumbnail_urls(db, cover_ids))


def _memory_image_directory(place_id: int) -> Path:
    root = PLACE_MEMORY_IMAGES_ROOT or (
        PROJECT_ROOT / "data" / "place_memories"
    )
    return root / str(int(place_id))


def _stored_memory_image_path(
    place_id: int, filename: Optional[str]
) -> Optional[Path]:
    if not filename:
        return None
    name = Path(filename).name
    if name != filename or "/" in filename or "\\" in filename:
        return None
    directory = _memory_image_directory(place_id)
    candidate = directory / name
    try:
        candidate.resolve().relative_to(directory.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _remove_stored_memory_image(
    place_id: int, filename: Optional[str]
) -> None:
    path = _stored_memory_image_path(place_id, filename)
    if path is None:
        return
    try:
        path.unlink()
    except OSError:
        pass


async def _read_memory_image_upload(file: UploadFile) -> bytes:
    content = bytearray()
    while True:
        chunk = await file.read(MEMORY_IMAGE_CHUNK_BYTES)
        if not chunk:
            break
        content.extend(chunk)
        if len(content) > MAX_MEMORY_IMAGE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="图片不能超过 10MB",
            )
    return bytes(content)


@router.post("/{place_id}/memory/image", response_model=PlaceMemoryItem)
async def upload_place_memory_image(
    place_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> PlaceMemoryItem:
    if db.get(Place, place_id) is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    extension = Path(file.filename or "").suffix.casefold()
    if extension not in ALLOWED_MEMORY_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=422,
            detail="仅支持 JPG、JPEG、PNG、WEBP 图片",
        )
    content = await _read_memory_image_upload(file)
    if not content:
        raise HTTPException(status_code=422, detail="图片内容为空")
    try:
        with Image.open(BytesIO(content)) as image:
            image_format = image.format
            image.verify()
    except Exception:
        raise HTTPException(
            status_code=422,
            detail="无法识别图片内容，仅支持 JPG、JPEG、PNG、WEBP",
        ) from None
    if image_format not in ("JPEG", "PNG", "WEBP"):
        raise HTTPException(
            status_code=422,
            detail="仅支持 JPG、JPEG、PNG、WEBP 图片",
        )

    directory = _memory_image_directory(place_id)
    directory.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid4().hex}{extension}"
    path = directory / filename
    try:
        path.write_bytes(content)
    except OSError:
        raise HTTPException(
            status_code=500, detail="保存地点记忆图片失败"
        ) from None

    memory = db.get(PlaceMemory, place_id)
    old_filename = memory.image_filename if memory is not None else None
    if memory is None:
        memory = PlaceMemory(place_id=place_id)
        db.add(memory)
    memory.image_filename = filename
    memory.updated_at = utc_now()
    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            path.unlink()
        except OSError:
            pass
        raise HTTPException(
            status_code=500, detail="保存地点记忆图片失败"
        ) from None
    db.refresh(memory)
    if old_filename and old_filename != filename:
        _remove_stored_memory_image(place_id, old_filename)
    cover_ids = (
        [memory.cover_logical_photo_id]
        if memory.cover_logical_photo_id is not None
        else []
    )
    return _memory_item(memory, _cover_thumbnail_urls(db, cover_ids))


@router.get(
    "/{place_id}/memory/image", response_class=FileResponse
)
def get_place_memory_image(
    place_id: int, db: Session = Depends(get_db)
):
    if db.get(Place, place_id) is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    memory = db.get(PlaceMemory, place_id)
    path = (
        _stored_memory_image_path(place_id, memory.image_filename)
        if memory is not None
        else None
    )
    if path is None:
        raise HTTPException(status_code=404, detail="地点记忆图片不存在")
    media_type = MEMORY_IMAGE_MEDIA_TYPES.get(
        path.suffix.casefold(), "application/octet-stream"
    )
    return FileResponse(path, media_type=media_type)


@router.delete("/{place_id}/memory/image", response_model=PlaceMemoryItem)
def delete_place_memory_image(
    place_id: int, db: Session = Depends(get_db)
) -> PlaceMemoryItem:
    if db.get(Place, place_id) is None:
        raise HTTPException(status_code=404, detail="Place 不存在")
    memory = db.get(PlaceMemory, place_id)
    if memory is None:
        return _empty_memory(place_id)
    old_filename = memory.image_filename
    if old_filename:
        memory.image_filename = None
        memory.updated_at = utc_now()
        db.commit()
        db.refresh(memory)
        _remove_stored_memory_image(place_id, old_filename)
    cover_ids = (
        [memory.cover_logical_photo_id]
        if memory.cover_logical_photo_id is not None
        else []
    )
    return _memory_item(memory, _cover_thumbnail_urls(db, cover_ids))


def _parse_place_ids(raw: str) -> list:
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        raise HTTPException(status_code=422, detail="place_ids 不能为空")
    try:
        values = [int(part) for part in parts]
    except ValueError:
        raise HTTPException(
            status_code=422, detail="place_ids 必须是逗号分隔的正整数"
        ) from None
    if any(value <= 0 for value in values):
        raise HTTPException(
            status_code=422, detail="place_ids 必须是逗号分隔的正整数"
        )
    unique_ids = []
    seen = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        unique_ids.append(value)
    if len(unique_ids) > 100:
        raise HTTPException(status_code=422, detail="place_ids 不能超过 100 个")
    return unique_ids


@memories_router.get("", response_model=PlaceMemoryListResponse)
def list_place_memories(
    place_ids: str = Query(..., description="逗号分隔的 place id，最多 100 个"),
    db: Session = Depends(get_db),
) -> PlaceMemoryListResponse:
    ids = _parse_place_ids(place_ids)
    memories = {
        memory.place_id: memory
        for memory in db.scalars(
            select(PlaceMemory).where(PlaceMemory.place_id.in_(ids))
        )
    }
    thumbnails = _cover_thumbnail_urls(
        db,
        [
            memory.cover_logical_photo_id
            for memory in memories.values()
            if memory.cover_logical_photo_id is not None
        ],
    )
    return PlaceMemoryListResponse(
        items=[
            _memory_item(memories[place_id], thumbnails)
            for place_id in ids
            if place_id in memories
        ]
    )
