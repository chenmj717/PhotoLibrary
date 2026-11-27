"""Trip API: dated travel events grouping Logical Photos, with an optional cover."""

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
from app.models.logical_photo import LogicalPhoto
from app.models.photo import Photo
from app.models.place import LogicalPhotoLocation, Place
from app.models.trip import Trip, TripPhoto
from app.schemas.logical_photo import LogicalPhotoPage
from app.schemas.trip import (
    TripCreateRequest,
    TripDeleteResponse,
    TripItem,
    TripListPage,
    TripPhotoRemoveResponse,
    TripPhotosAddRequest,
    TripPhotosAddResponse,
    TripUpdateRequest,
)
from app.services.location_assignments import (
    MissingLogicalPhotosError,
    _validate_batch_logical_photo_ids,
)


router = APIRouter(prefix="/api/trips", tags=["trips"])


def _get_trip(db: Session, trip_id: int) -> Trip:
    trip = db.get(Trip, trip_id)
    if trip is None:
        raise HTTPException(status_code=404, detail="Trip 不存在")
    return trip


def _member_ids(trip_id: int):
    """Membership scope reused by count/list/cover queries."""
    return select(TripPhoto.logical_photo_id).where(TripPhoto.trip_id == trip_id)


def _photo_count(db: Session, trip_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(TripPhoto)
            .where(TripPhoto.trip_id == trip_id)
        )
        or 0
    )


def _is_member(db: Session, trip_id: int, logical_photo_id: int) -> bool:
    return (
        db.scalar(
            select(TripPhoto.id).where(
                TripPhoto.trip_id == trip_id,
                TripPhoto.logical_photo_id == logical_photo_id,
            )
        )
        is not None
    )


def _cover_logical_photo_id(db: Session, trip: Trip) -> Optional[int]:
    """Explicit cover when still a member, otherwise the first member photo."""
    if trip.cover_logical_photo_id is not None and _is_member(
        db, trip.id, trip.cover_logical_photo_id
    ):
        return trip.cover_logical_photo_id
    return first_logical_photo_id(db, _member_ids(trip.id))


def _trip_item(
    db: Session, trip: Trip, *, photo_count: Optional[int] = None
) -> TripItem:
    count = _photo_count(db, trip.id) if photo_count is None else photo_count
    cover_id = _cover_logical_photo_id(db, trip)
    cover = logical_photo_list_item(db, cover_id) if cover_id is not None else None
    return TripItem(
        id=trip.id,
        name=trip.name,
        description=trip.description,
        start_date=trip.start_date,
        end_date=trip.end_date,
        photo_count=count,
        cover=cover,
        created_at=trip.created_at,
        updated_at=trip.updated_at,
    )


def _photo_counts(db: Session, trip_ids: list) -> dict:
    if not trip_ids:
        return {}
    rows = db.execute(
        select(TripPhoto.trip_id, func.count())
        .where(TripPhoto.trip_id.in_(trip_ids))
        .group_by(TripPhoto.trip_id)
    ).all()
    return {trip_id: count for trip_id, count in rows}


@router.get("", response_model=TripListPage)
def list_trips(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> TripListPage:
    total = db.scalar(select(func.count()).select_from(Trip)) or 0
    trips = db.scalars(
        select(Trip)
        .order_by(
            Trip.start_date.is_(None), Trip.start_date.desc(), Trip.id.desc()
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    counts = _photo_counts(db, [trip.id for trip in trips])
    return TripListPage(
        items=[
            _trip_item(db, trip, photo_count=counts.get(trip.id, 0))
            for trip in trips
        ],
        page=page,
        page_size=page_size,
        total=total,
        pages=(total + page_size - 1) // page_size,
    )


def _validated_place_ids(db: Session, place_ids) -> list:
    """Dedupe place ids and reject unknown places before the Trip is created."""
    unique_ids = sorted({int(place_id) for place_id in place_ids})
    if not unique_ids:
        return []
    existing_place_ids = set(
        db.scalars(select(Place.id).where(Place.id.in_(unique_ids)))
    )
    missing = [
        place_id for place_id in unique_ids if place_id not in existing_place_ids
    ]
    if missing:
        raise HTTPException(
            status_code=422, detail=f"Place 不存在: {missing}"
        )
    return unique_ids


def _auto_fill_trip_photos(
    db: Session, trip: Trip, payload: TripCreateRequest, place_ids: list
) -> int:
    """Add in-range photos of the given places; returns the inserted count."""
    if not place_ids:
        return 0
    if payload.start_date is None or payload.end_date is None:
        return 0

    start_text = payload.start_date.isoformat()
    end_text = payload.end_date.isoformat()
    representative_date = func.substr(Photo.capture_time, 1, 10)
    assigned_ids = db.scalars(
        select(LogicalPhoto.id)
        .join(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .join(
            LogicalPhotoLocation,
            LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
        )
        .where(LogicalPhotoLocation.place_id.in_(place_ids))
        .where(representative_date >= start_text)
        .where(representative_date <= end_text)
        .order_by(LogicalPhoto.id)
    ).all()

    added = 0
    existing_ids = set()
    for logical_photo_id in assigned_ids:
        if logical_photo_id in existing_ids:
            continue
        existing_ids.add(logical_photo_id)
        db.add(
            TripPhoto(
                trip_id=trip.id, logical_photo_id=logical_photo_id
            )
        )
        added += 1
    return added


@router.post("", response_model=TripItem)
def create_trip(payload: TripCreateRequest, db: Session = Depends(get_db)) -> TripItem:
    # Validate place references before any Trip row is created.
    place_ids = _validated_place_ids(db, payload.place_ids)
    trip = Trip(
        name=payload.name,
        description=payload.description,
        start_date=payload.start_date,
        end_date=payload.end_date,
    )
    db.add(trip)
    db.flush()
    try:
        _auto_fill_trip_photos(db, trip, payload, place_ids)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(trip)
    return _trip_item(db, trip)


@router.get("/{trip_id}", response_model=TripItem)
def get_trip(trip_id: int, db: Session = Depends(get_db)) -> TripItem:
    return _trip_item(db, _get_trip(db, trip_id))


@router.patch("/{trip_id}", response_model=TripItem)
def update_trip(
    trip_id: int,
    payload: TripUpdateRequest,
    db: Session = Depends(get_db),
) -> TripItem:
    trip = _get_trip(db, trip_id)
    changes = payload.model_dump(exclude_unset=True)
    if "cover_logical_photo_id" in changes:
        cover_id = changes["cover_logical_photo_id"]
        if cover_id is not None and not _is_member(db, trip_id, cover_id):
            raise HTTPException(status_code=422, detail="封面必须是 Trip 中的照片")
        trip.cover_logical_photo_id = cover_id

    start_date = changes.get("start_date", trip.start_date)
    end_date = changes.get("end_date", trip.end_date)
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date 不能晚于 end_date")

    for field in ("name", "description", "start_date", "end_date"):
        if field in changes:
            setattr(trip, field, changes[field])
    db.commit()
    db.refresh(trip)
    return _trip_item(db, trip)


@router.delete("/{trip_id}", response_model=TripDeleteResponse)
def delete_trip(trip_id: int, db: Session = Depends(get_db)) -> TripDeleteResponse:
    trip = _get_trip(db, trip_id)
    db.execute(delete(TripPhoto).where(TripPhoto.trip_id == trip_id))
    db.delete(trip)
    db.commit()
    return TripDeleteResponse(deleted=True, id=trip_id)


@router.post("/{trip_id}/photos", response_model=TripPhotosAddResponse)
def add_trip_photos(
    trip_id: int,
    payload: TripPhotosAddRequest,
    db: Session = Depends(get_db),
) -> TripPhotosAddResponse:
    trip = _get_trip(db, trip_id)
    try:
        unique_ids = _validate_batch_logical_photo_ids(
            db, list(payload.logical_photo_ids)
        )
    except MissingLogicalPhotosError as error:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(error)) from error

    existing = set(
        db.scalars(
            select(TripPhoto.logical_photo_id).where(
                TripPhoto.trip_id == trip_id,
                TripPhoto.logical_photo_id.in_(unique_ids),
            )
        )
    )
    added = 0
    for logical_photo_id in unique_ids:
        if logical_photo_id in existing:
            continue
        db.add(TripPhoto(trip_id=trip.id, logical_photo_id=logical_photo_id))
        added += 1
    db.commit()
    return TripPhotosAddResponse(
        added=added, already_present=len(unique_ids) - added
    )


@router.delete(
    "/{trip_id}/photos/{logical_photo_id}",
    response_model=TripPhotoRemoveResponse,
)
def remove_trip_photo(
    trip_id: int,
    logical_photo_id: int,
    db: Session = Depends(get_db),
) -> TripPhotoRemoveResponse:
    trip = _get_trip(db, trip_id)
    membership = db.scalar(
        select(TripPhoto).where(
            TripPhoto.trip_id == trip.id,
            TripPhoto.logical_photo_id == logical_photo_id,
        )
    )
    if membership is None:
        return TripPhotoRemoveResponse(removed=False)
    db.delete(membership)
    db.commit()
    return TripPhotoRemoveResponse(removed=True)


@router.get("/{trip_id}/logical-photos", response_model=LogicalPhotoPage)
def list_trip_logical_photos(
    trip_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> LogicalPhotoPage:
    trip = _get_trip(db, trip_id)
    return build_logical_photo_page(
        db,
        page=page,
        page_size=page_size,
        id_subquery=_member_ids(trip.id),
    )
