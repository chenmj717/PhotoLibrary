"""Album API: free-form collections of Logical Photos with an optional cover."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.logical_photos import (
    build_logical_photo_page,
    first_logical_photo_id,
    logical_photo_list_item,
)
from app.core.database import get_db
from app.models.album import Album, AlbumPhoto
from app.schemas.album import (
    AlbumCreateRequest,
    AlbumDeleteResponse,
    AlbumItem,
    AlbumListPage,
    AlbumPhotoRemoveResponse,
    AlbumPhotosAddRequest,
    AlbumPhotosAddResponse,
    AlbumUpdateRequest,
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
