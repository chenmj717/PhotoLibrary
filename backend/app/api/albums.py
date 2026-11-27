"""Album API: free-form collections of Logical Photos with an optional cover."""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.logical_photos import (
    build_logical_photo_item,
    build_logical_photo_page,
    count_logical_photos,
    first_logical_photo_id,
    logical_photo_list_item,
    logical_photo_rows,
)
from app.core.database import get_db
from app.models.album import Album, AlbumPhoto, SmartAlbum
from app.schemas.album import (
    AlbumCreateRequest,
    AlbumDeleteResponse,
    AlbumItem,
    AlbumListPage,
    AlbumPhotoRemoveResponse,
    AlbumPhotosAddRequest,
    AlbumPhotosAddResponse,
    AlbumUpdateRequest,
    SmartAlbumCreateRequest,
    SmartAlbumItem,
    SmartAlbumListResponse,
    SmartAlbumPreviewResponse,
    SmartAlbumRules,
    SmartAlbumUpdateRequest,
)
from app.schemas.logical_photo import LogicalPhotoPage
from app.services.location_assignments import (
    MissingLogicalPhotosError,
    _validate_batch_logical_photo_ids,
)


router = APIRouter(prefix="/api/albums", tags=["albums"])


def _get_album(db: Session, album_id: int) -> Album:
    album = db.get(Album, album_id)
    if album is None:
        raise HTTPException(status_code=404, detail="Album 不存在")
    return album


def _member_ids(album_id: int):
    """Membership scope reused by count/list/cover queries."""
    return select(AlbumPhoto.logical_photo_id).where(AlbumPhoto.album_id == album_id)


def _photo_count(db: Session, album_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(AlbumPhoto)
            .where(AlbumPhoto.album_id == album_id)
        )
        or 0
    )


def _is_member(db: Session, album_id: int, logical_photo_id: int) -> bool:
    return (
        db.scalar(
            select(AlbumPhoto.id).where(
                AlbumPhoto.album_id == album_id,
                AlbumPhoto.logical_photo_id == logical_photo_id,
            )
        )
        is not None
    )


def _cover_logical_photo_id(db: Session, album: Album) -> Optional[int]:
    """Explicit cover when still a member, otherwise the first member photo."""
    if album.cover_logical_photo_id is not None and _is_member(
        db, album.id, album.cover_logical_photo_id
    ):
        return album.cover_logical_photo_id
    return first_logical_photo_id(db, _member_ids(album.id))


def _album_item(
    db: Session, album: Album, *, photo_count: Optional[int] = None
) -> AlbumItem:
    count = _photo_count(db, album.id) if photo_count is None else photo_count
    cover_id = _cover_logical_photo_id(db, album)
    cover = logical_photo_list_item(db, cover_id) if cover_id is not None else None
    return AlbumItem(
        id=album.id,
        name=album.name,
        description=album.description,
        photo_count=count,
        cover=cover,
        created_at=album.created_at,
        updated_at=album.updated_at,
    )


def _photo_counts(db: Session, album_ids: list) -> dict:
    if not album_ids:
        return {}
    rows = db.execute(
        select(AlbumPhoto.album_id, func.count())
        .where(AlbumPhoto.album_id.in_(album_ids))
        .group_by(AlbumPhoto.album_id)
    ).all()
    return {album_id: count for album_id, count in rows}


@router.get("", response_model=AlbumListPage)
def list_albums(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> AlbumListPage:
    total = db.scalar(select(func.count()).select_from(Album)) or 0
    albums = db.scalars(
        select(Album)
        .order_by(Album.created_at.desc(), Album.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    counts = _photo_counts(db, [album.id for album in albums])
    return AlbumListPage(
        items=[
            _album_item(db, album, photo_count=counts.get(album.id, 0))
            for album in albums
        ],
        page=page,
        page_size=page_size,
        total=total,
        pages=(total + page_size - 1) // page_size,
    )


@router.post("", response_model=AlbumItem)
def create_album(
    payload: AlbumCreateRequest, db: Session = Depends(get_db)
) -> AlbumItem:
    album = Album(name=payload.name, description=payload.description)
    db.add(album)
    db.commit()
    db.refresh(album)
    return _album_item(db, album, photo_count=0)


@router.get("/{album_id}", response_model=AlbumItem)
def get_album(album_id: int, db: Session = Depends(get_db)) -> AlbumItem:
    return _album_item(db, _get_album(db, album_id))


@router.patch("/{album_id}", response_model=AlbumItem)
def update_album(
    album_id: int,
    payload: AlbumUpdateRequest,
    db: Session = Depends(get_db),
) -> AlbumItem:
    album = _get_album(db, album_id)
    changes = payload.model_dump(exclude_unset=True)
    if "cover_logical_photo_id" in changes:
        cover_id = changes["cover_logical_photo_id"]
        if cover_id is not None and not _is_member(db, album_id, cover_id):
            raise HTTPException(status_code=422, detail="封面必须是相册中的照片")
        album.cover_logical_photo_id = cover_id
    if "name" in changes:
        album.name = changes["name"]
    if "description" in changes:
        album.description = changes["description"]
    db.commit()
    db.refresh(album)
    return _album_item(db, album)


@router.delete("/{album_id}", response_model=AlbumDeleteResponse)
def delete_album(
    album_id: int, db: Session = Depends(get_db)
) -> AlbumDeleteResponse:
    album = _get_album(db, album_id)
    db.execute(delete(AlbumPhoto).where(AlbumPhoto.album_id == album_id))
    db.delete(album)
    db.commit()
    return AlbumDeleteResponse(deleted=True, id=album_id)


@router.post("/{album_id}/photos", response_model=AlbumPhotosAddResponse)
def add_album_photos(
    album_id: int,
    payload: AlbumPhotosAddRequest,
    db: Session = Depends(get_db),
) -> AlbumPhotosAddResponse:
    album = _get_album(db, album_id)
    try:
        unique_ids = _validate_batch_logical_photo_ids(
            db, list(payload.logical_photo_ids)
        )
    except MissingLogicalPhotosError as error:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(error)) from error

    existing = set(
        db.scalars(
            select(AlbumPhoto.logical_photo_id).where(
                AlbumPhoto.album_id == album_id,
                AlbumPhoto.logical_photo_id.in_(unique_ids),
            )
        )
    )
    added = 0
    for logical_photo_id in unique_ids:
        if logical_photo_id in existing:
            continue
        db.add(AlbumPhoto(album_id=album.id, logical_photo_id=logical_photo_id))
        added += 1
    db.commit()
    return AlbumPhotosAddResponse(
        added=added, already_present=len(unique_ids) - added
    )


@router.delete(
    "/{album_id}/photos/{logical_photo_id}",
    response_model=AlbumPhotoRemoveResponse,
)
def remove_album_photo(
    album_id: int,
    logical_photo_id: int,
    db: Session = Depends(get_db),
) -> AlbumPhotoRemoveResponse:
    album = _get_album(db, album_id)
    membership = db.scalar(
        select(AlbumPhoto).where(
            AlbumPhoto.album_id == album.id,
            AlbumPhoto.logical_photo_id == logical_photo_id,
        )
    )
    if membership is None:
        return AlbumPhotoRemoveResponse(removed=False)
    db.delete(membership)
    db.commit()
    return AlbumPhotoRemoveResponse(removed=True)


@router.get("/{album_id}/logical-photos", response_model=LogicalPhotoPage)
def list_album_logical_photos(
    album_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> LogicalPhotoPage:
    album = _get_album(db, album_id)
    return build_logical_photo_page(
        db,
        page=page,
        page_size=page_size,
        id_subquery=_member_ids(album.id),
    )


smart_router = APIRouter(prefix="/api/smart-albums", tags=["smart-albums"])


def _rules_to_filter_kwargs(rules: SmartAlbumRules) -> dict:
    has_assignment: Optional[bool] = None
    if rules.location == "located":
        has_assignment = True
    elif rules.location == "missing":
        has_assignment = False
    return {
        "place_id": rules.place_id,
        "representative_favorite": rules.favorite,
        "has_assignment": has_assignment,
        "search": rules.q,
        "year": rules.year,
        "month": rules.month,
        "tag_id": rules.tag_id,
        "min_rating": rules.min_rating,
        "country": rules.country,
        "region": rules.region,
        "city": rules.city,
        "camera_model": rules.camera_model,
        "media_kind": rules.media_kind,
        "date_from": rules.date_from,
        "date_to": rules.date_to,
    }


def _validate_smart_rules(rules: SmartAlbumRules) -> None:
    if not rules.has_any_rule():
        raise HTTPException(status_code=422, detail="智能相册至少需要设置一个筛选条件")
    if (
        rules.date_from is not None
        and rules.date_to is not None
        and rules.date_from > rules.date_to
    ):
        raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期")


def _parse_rules_json(raw: str) -> SmartAlbumRules:
    try:
        data = json.loads(raw or "{}")
        return SmartAlbumRules.model_validate(data if isinstance(data, dict) else {})
    except Exception:
        return SmartAlbumRules()


def _get_smart_album(db: Session, smart_album_id: int) -> SmartAlbum:
    smart = db.get(SmartAlbum, smart_album_id)
    if smart is None:
        raise HTTPException(status_code=404, detail="智能相册不存在")
    return smart


def _smart_album_item(db: Session, smart: SmartAlbum) -> SmartAlbumItem:
    rules = _parse_rules_json(smart.rules_json)
    kwargs = _rules_to_filter_kwargs(rules)
    count = count_logical_photos(db, **kwargs)
    cover = None
    if count > 0:
        rows = logical_photo_rows(db, page=1, page_size=1, **kwargs)
        if rows:
            cover = build_logical_photo_item(*rows[0])
    return SmartAlbumItem(
        id=smart.id,
        name=smart.name,
        description=smart.description,
        rules=rules,
        photo_count=count,
        cover=cover,
        created_at=smart.created_at,
        updated_at=smart.updated_at,
    )


@smart_router.get("", response_model=SmartAlbumListResponse)
def list_smart_albums(db: Session = Depends(get_db)) -> SmartAlbumListResponse:
    rows = db.scalars(
        select(SmartAlbum).order_by(SmartAlbum.created_at.desc(), SmartAlbum.id.desc())
    ).all()
    return SmartAlbumListResponse(items=[_smart_album_item(db, item) for item in rows])


@smart_router.post("/preview", response_model=SmartAlbumPreviewResponse)
def preview_smart_album(
    rules: SmartAlbumRules, db: Session = Depends(get_db)
) -> SmartAlbumPreviewResponse:
    _validate_smart_rules(rules)
    kwargs = _rules_to_filter_kwargs(rules)
    count = count_logical_photos(db, **kwargs)
    sample = [
        build_logical_photo_item(*row)
        for row in logical_photo_rows(db, page=1, page_size=6, **kwargs)
    ]
    return SmartAlbumPreviewResponse(photo_count=count, sample=sample)


@smart_router.post("", response_model=SmartAlbumItem)
def create_smart_album(
    payload: SmartAlbumCreateRequest, db: Session = Depends(get_db)
) -> SmartAlbumItem:
    _validate_smart_rules(payload.rules)
    smart = SmartAlbum(
        name=payload.name,
        description=payload.description,
        rules_json=json.dumps(
            payload.rules.model_dump(exclude_none=True), ensure_ascii=False
        ),
    )
    db.add(smart)
    db.commit()
    db.refresh(smart)
    return _smart_album_item(db, smart)


@smart_router.get("/{smart_album_id}", response_model=SmartAlbumItem)
def get_smart_album(
    smart_album_id: int, db: Session = Depends(get_db)
) -> SmartAlbumItem:
    return _smart_album_item(db, _get_smart_album(db, smart_album_id))


@smart_router.patch("/{smart_album_id}", response_model=SmartAlbumItem)
def update_smart_album(
    smart_album_id: int,
    payload: SmartAlbumUpdateRequest,
    db: Session = Depends(get_db),
) -> SmartAlbumItem:
    smart = _get_smart_album(db, smart_album_id)
    changes = payload.model_dump(exclude_unset=True)
    if "rules" in changes and payload.rules is not None:
        _validate_smart_rules(payload.rules)
        smart.rules_json = json.dumps(
            payload.rules.model_dump(exclude_none=True), ensure_ascii=False
        )
    if "name" in changes:
        smart.name = changes["name"]
    if "description" in changes:
        smart.description = changes["description"]
    db.commit()
    db.refresh(smart)
    return _smart_album_item(db, smart)


@smart_router.delete("/{smart_album_id}", response_model=AlbumDeleteResponse)
def delete_smart_album(
    smart_album_id: int, db: Session = Depends(get_db)
) -> AlbumDeleteResponse:
    smart = _get_smart_album(db, smart_album_id)
    db.delete(smart)
    db.commit()
    return AlbumDeleteResponse(deleted=True, id=smart_album_id)


@smart_router.get("/{smart_album_id}/logical-photos", response_model=LogicalPhotoPage)
def list_smart_album_logical_photos(
    smart_album_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> LogicalPhotoPage:
    smart = _get_smart_album(db, smart_album_id)
    rules = _parse_rules_json(smart.rules_json)
    return build_logical_photo_page(
        db,
        page=page,
        page_size=page_size,
        **_rules_to_filter_kwargs(rules),
    )
