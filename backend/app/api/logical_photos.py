"""Logical photo list/detail API plus favorite, rating and location actions."""

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.api.photos import _serialize_photo
from app.api.tags import (
    get_or_create_tag,
    tag_summary,
    tags_for_logical_photo,
)
from app.core.database import get_db
from app.models.album import Album, AlbumPhoto
from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.models.place import LogicalPhotoLocation, Place
from app.models.tag import LogicalPhotoTag, Tag
from app.models.trip import Trip, TripPhoto
from app.schemas.location import LocationBatchIdsRequest
from app.schemas.logical_photo import (
    LogicalPhotoCalendarMonth,
    LogicalPhotoCalendarResponse,
    LogicalPhotoCalendarYear,
    LogicalPhotoDetail,
    LogicalPhotoListItem,
    LogicalPhotoMember as LogicalPhotoMemberSchema,
    LogicalPhotoPage,
    LogicalPhotoStatus,
)
from app.schemas.photo import PhotoDetail, PhotoListItem
from app.schemas.tag import (
    LogicalPhotoTagAssignRequest,
    LogicalPhotoTagAssignResponse,
    LogicalPhotoTagRemoveRequest,
    LogicalPhotoTagRemoveResponse,
    LogicalPhotoTagsResponse,
)
from app.services.location_assignments import (
    MissingLogicalPhotosError,
    _validate_batch_logical_photo_ids,
)
from app.services.media_types import (
    MediaType,
    RAW_IMAGE_EXTENSIONS,
    STANDARD_IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    classify_media,
)


router = APIRouter(prefix="/api/logical-photos", tags=["logical-photos"])
logger = logging.getLogger(__name__)


class FavoriteUpdateRequest(BaseModel):
    favorite: bool


class FavoriteUpdateResponse(BaseModel):
    logical_photo_id: int
    favorite: bool


class RatingUpdateRequest(BaseModel):
    rating: int = Field(ge=0, le=5)


class RatingUpdateResponse(BaseModel):
    logical_photo_id: int
    rating: int


class LocationBatchConfirmResponse(BaseModel):
    confirmed: int
    unchanged: int
    skipped_manual: int
    skipped_no_assignment: int


def _invalid_group(logical_photo_id: int) -> None:
    logger.error("Logical Photo %s has an invalid representative or member", logical_photo_id)
    raise HTTPException(status_code=500, detail="Logical Photo 数据完整性错误")


def _photo_ids_captured_on(capture_date: str):
    """Representative photo ids whose stored naive capture_date matches."""
    return select(Photo.id).where(
        func.substr(Photo.capture_time, 1, 10) == capture_date
    )


def _escape_like(text: str) -> str:
    """Escape SQL LIKE wildcards so q is a literal substring search."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _search_clause(query: str):
    """Search filename, camera, place, album or trip names.

    Every relation lookup is a correlated EXISTS, so a Logical Photo is never
    duplicated even when several albums/trips/place fields match.
    """
    pattern = f"%{_escape_like(query.casefold())}%"
    place_match = (
        select(1)
        .select_from(LogicalPhotoLocation)
        .join(Place, Place.id == LogicalPhotoLocation.place_id)
        .where(
            LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
            or_(
                func.lower(Place.name).like(pattern, escape="\\"),
                func.lower(Place.city).like(pattern, escape="\\"),
                func.lower(Place.region).like(pattern, escape="\\"),
                func.lower(Place.country).like(pattern, escape="\\"),
            ),
        )
        .exists()
    )
    album_match = (
        select(1)
        .select_from(AlbumPhoto)
        .join(Album, Album.id == AlbumPhoto.album_id)
        .where(
            AlbumPhoto.logical_photo_id == LogicalPhoto.id,
            func.lower(Album.name).like(pattern, escape="\\"),
        )
        .exists()
    )
    trip_match = (
        select(1)
        .select_from(TripPhoto)
        .join(Trip, Trip.id == TripPhoto.trip_id)
        .where(
            TripPhoto.logical_photo_id == LogicalPhoto.id,
            func.lower(Trip.name).like(pattern, escape="\\"),
        )
        .exists()
    )
    tag_match = (
        select(1)
        .select_from(LogicalPhotoTag)
        .join(Tag, Tag.id == LogicalPhotoTag.tag_id)
        .where(
            LogicalPhotoTag.logical_photo_id == LogicalPhoto.id,
            func.lower(Tag.name).like(pattern, escape="\\"),
        )
        .exists()
    )
    return or_(
        func.lower(Photo.file_name).like(pattern, escape="\\"),
        func.lower(Photo.camera_model).like(pattern, escape="\\"),
        place_match,
        album_match,
        trip_match,
        tag_match,
    )


def _capture_time_clauses(
    year: Optional[int] = None, month: Optional[int] = None
) -> list:
    clauses = []
    if year is not None:
        clauses.append(
            func.strftime("%Y", Photo.capture_time) == f"{int(year):04d}"
        )
    if month is not None:
        clauses.append(
            func.strftime("%m", Photo.capture_time) == f"{int(month):02d}"
        )
    return clauses


def _advanced_filter_clauses(
    *,
    min_rating: Optional[int] = None,
    country: Optional[str] = None,
    region: Optional[str] = None,
    city: Optional[str] = None,
    camera_model: Optional[str] = None,
    media_kind: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> list:
    clauses = []
    if min_rating is not None:
        clauses.append(Photo.rating >= int(min_rating))
    if date_from is not None:
        clauses.append(
            and_(
                Photo.capture_time.is_not(None),
                func.substr(Photo.capture_time, 1, 10) >= date_from,
            )
        )
    if date_to is not None:
        clauses.append(
            and_(
                Photo.capture_time.is_not(None),
                func.substr(Photo.capture_time, 1, 10) <= date_to,
            )
        )
    if camera_model is not None and camera_model.strip():
        cam_pattern = f"%{_escape_like(camera_model.strip().casefold())}%"
        clauses.append(
            func.lower(Photo.camera_model).like(cam_pattern, escape="\\")
        )
    if country is not None and country.strip():
        target_country = country.strip().casefold()
        clauses.append(
            select(1)
            .select_from(LogicalPhotoLocation)
            .join(Place, Place.id == LogicalPhotoLocation.place_id)
            .where(
                LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
                func.lower(Place.country) == target_country,
            )
            .exists()
        )
    if region is not None and region.strip():
        target_region = region.strip().casefold()
        clauses.append(
            select(1)
            .select_from(LogicalPhotoLocation)
            .join(Place, Place.id == LogicalPhotoLocation.place_id)
            .where(
                LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
                func.lower(Place.region) == target_region,
            )
            .exists()
        )
    if city is not None and city.strip():
        target_city = city.strip().casefold()
        clauses.append(
            select(1)
            .select_from(LogicalPhotoLocation)
            .join(Place, Place.id == LogicalPhotoLocation.place_id)
            .where(
                LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
                func.lower(Place.city) == target_city,
            )
            .exists()
        )
    if media_kind == "live":
        clauses.append(LogicalPhoto.grouping_method == "live_photo_exact")
    elif media_kind == "raw":
        member_photo = aliased(Photo)
        clauses.append(
            select(1)
            .select_from(LogicalPhotoMember)
            .join(member_photo, member_photo.id == LogicalPhotoMember.photo_id)
            .where(
                LogicalPhotoMember.logical_photo_id == LogicalPhoto.id,
                func.lower(member_photo.extension).in_(list(RAW_IMAGE_EXTENSIONS)),
            )
            .exists()
        )
    elif media_kind == "video":
        clauses.append(
            and_(
                LogicalPhoto.grouping_method != "live_photo_exact",
                func.lower(Photo.extension).in_(list(VIDEO_EXTENSIONS)),
            )
        )
    elif media_kind == "image":
        clauses.append(
            and_(
                LogicalPhoto.grouping_method != "live_photo_exact",
                func.lower(Photo.extension).in_(list(STANDARD_IMAGE_EXTENSIONS)),
            )
        )
    return clauses


def count_logical_photos(
    db: Session,
    *,
    place_id: Optional[int] = None,
    id_subquery=None,
    representative_favorite: Optional[bool] = None,
    capture_date: Optional[str] = None,
    has_assignment: Optional[bool] = None,
    search: Optional[str] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    tag_id: Optional[int] = None,
    min_rating: Optional[int] = None,
    country: Optional[str] = None,
    region: Optional[str] = None,
    city: Optional[str] = None,
    camera_model: Optional[str] = None,
    media_kind: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> int:
    """Count Logical Photos for one scope, shared by every list endpoint.

    id_subquery scopes the list to a relation (Album/Trip members or one
    cover) and representative_favorite filters on the representative's
    favorite flag, so totals always match the filtered rows. capture_date is
    a YYYY-MM-DD prefix match on the stored naive wall clock.
    """
    extra_clauses = _advanced_filter_clauses(
        min_rating=min_rating,
        country=country,
        region=region,
        city=city,
        camera_model=camera_model,
        media_kind=media_kind,
        date_from=date_from,
        date_to=date_to,
    )
    if place_id is not None and not extra_clauses and search is None and year is None and month is None and tag_id is None and has_assignment is None:
        statement = (
            select(func.count())
            .select_from(LogicalPhotoLocation)
            .where(LogicalPhotoLocation.place_id == place_id)
        )
        if id_subquery is not None:
            statement = statement.where(
                LogicalPhotoLocation.logical_photo_id.in_(id_subquery)
            )
        if representative_favorite is not None:
            statement = statement.where(
                LogicalPhotoLocation.logical_photo_id.in_(
                    select(LogicalPhoto.id)
                    .join(
                        Photo,
                        Photo.id == LogicalPhoto.representative_photo_id,
                    )
                    .where(Photo.favorite == representative_favorite)
                )
            )
        if capture_date is not None:
            statement = statement.where(
                LogicalPhotoLocation.logical_photo_id.in_(
                    select(LogicalPhoto.id).where(
                        LogicalPhoto.representative_photo_id.in_(
                            _photo_ids_captured_on(capture_date)
                        )
                    )
                )
            )
        return db.scalar(statement) or 0
    statement = (
        select(func.count())
        .select_from(LogicalPhoto)
        .outerjoin(Photo, Photo.id == LogicalPhoto.representative_photo_id)
    )
    if place_id is not None:
        statement = statement.join(
            LogicalPhotoLocation,
            LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
        ).where(LogicalPhotoLocation.place_id == place_id)
    if id_subquery is not None:
        statement = statement.where(LogicalPhoto.id.in_(id_subquery))
    if representative_favorite is not None:
        statement = statement.where(Photo.favorite == representative_favorite)
    if capture_date is not None:
        statement = statement.where(
            func.substr(Photo.capture_time, 1, 10) == capture_date
        )
    if search is not None:
        statement = statement.where(_search_clause(search))
    for clause in _capture_time_clauses(year=year, month=month):
        statement = statement.where(clause)
    for clause in extra_clauses:
        statement = statement.where(clause)
    if has_assignment is not None:
        assignment_ids = select(LogicalPhotoLocation.logical_photo_id)
        statement = statement.where(
            LogicalPhoto.id.in_(assignment_ids)
            if has_assignment
            else LogicalPhoto.id.not_in(assignment_ids)
        )
    if tag_id is not None:
        statement = statement.where(
            LogicalPhoto.id.in_(
                select(LogicalPhotoTag.logical_photo_id).where(
                    LogicalPhotoTag.tag_id == tag_id
                )
            )
        )
    return db.scalar(statement) or 0


def logical_photo_rows(
    db: Session,
    *,
    page: int,
    page_size: int,
    place_id: Optional[int] = None,
    id_subquery=None,
    representative_favorite: Optional[bool] = None,
    capture_date: Optional[str] = None,
    has_assignment: Optional[bool] = None,
    search: Optional[str] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    tag_id: Optional[int] = None,
    min_rating: Optional[int] = None,
    country: Optional[str] = None,
    region: Optional[str] = None,
    city: Optional[str] = None,
    camera_model: Optional[str] = None,
    media_kind: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> list:
    """One page of joined Logical Photo rows in the shared list order.

    With a place_id the page only contains Logical Photos that have any
    assignment row for that Place (manual or automatic), so the Place photo
    stream keeps exactly the same item shape and ordering as the global list.
    Album/Trip scopes use ``id_subquery`` and keep the identical ordering.
    """
    member_counts = (
        select(
            LogicalPhotoMember.logical_photo_id.label("logical_id"),
            func.count(LogicalPhotoMember.id).label("member_count"),
        )
        .group_by(LogicalPhotoMember.logical_photo_id)
        .subquery()
    )
    representative_member = aliased(LogicalPhotoMember)
    statement = (
        select(
            LogicalPhoto,
            Photo,
            member_counts.c.member_count,
            representative_member.id,
        )
        .outerjoin(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .outerjoin(member_counts, member_counts.c.logical_id == LogicalPhoto.id)
        .outerjoin(
            representative_member,
            and_(
                representative_member.logical_photo_id == LogicalPhoto.id,
                representative_member.photo_id == LogicalPhoto.representative_photo_id,
            ),
        )
    )
    if place_id is not None:
        statement = statement.join(
            LogicalPhotoLocation,
            LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
        ).where(LogicalPhotoLocation.place_id == place_id)
    if id_subquery is not None:
        statement = statement.where(LogicalPhoto.id.in_(id_subquery))
    if representative_favorite is not None:
        statement = statement.where(Photo.favorite == representative_favorite)
    if capture_date is not None:
        statement = statement.where(
            func.substr(Photo.capture_time, 1, 10) == capture_date
        )
    if search is not None:
        statement = statement.where(_search_clause(search))
    for clause in _capture_time_clauses(year=year, month=month):
        statement = statement.where(clause)
    for clause in _advanced_filter_clauses(
        min_rating=min_rating,
        country=country,
        region=region,
        city=city,
        camera_model=camera_model,
        media_kind=media_kind,
        date_from=date_from,
        date_to=date_to,
    ):
        statement = statement.where(clause)
    if has_assignment is not None:
        assignment_ids = select(LogicalPhotoLocation.logical_photo_id)
        statement = statement.where(
            LogicalPhoto.id.in_(assignment_ids)
            if has_assignment
            else LogicalPhoto.id.not_in(assignment_ids)
        )
    if tag_id is not None:
        statement = statement.where(
            LogicalPhoto.id.in_(
                select(LogicalPhotoTag.logical_photo_id).where(
                    LogicalPhotoTag.tag_id == tag_id
                )
            )
        )
    return db.execute(
        statement.order_by(
            Photo.capture_time.is_(None),
            Photo.capture_time.desc(),
            LogicalPhoto.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()


def build_logical_photo_item(
    logical_photo: LogicalPhoto,
    representative: Optional[Photo],
    member_count: Optional[int],
    representative_member_id: Optional[int],
) -> LogicalPhotoListItem:
    """Validate one joined row and map it to the public list item."""
    if representative is None or not member_count or representative_member_id is None:
        _invalid_group(logical_photo.id)
    if classify_media(f"asset{representative.extension}") == MediaType.SIDECAR:
        _invalid_group(logical_photo.id)
    return LogicalPhotoListItem(
        id=logical_photo.id,
        grouping_method=logical_photo.grouping_method,
        member_count=member_count,
        representative=_serialize_photo(representative, PhotoListItem),
        created_at=logical_photo.created_at,
        updated_at=logical_photo.updated_at,
    )


def build_logical_photo_page(
    db: Session,
    *,
    page: int,
    page_size: int,
    place_id: Optional[int] = None,
    id_subquery=None,
    representative_favorite: Optional[bool] = None,
    capture_date: Optional[str] = None,
    has_assignment: Optional[bool] = None,
    search: Optional[str] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    tag_id: Optional[int] = None,
    min_rating: Optional[int] = None,
    country: Optional[str] = None,
    region: Optional[str] = None,
    city: Optional[str] = None,
    camera_model: Optional[str] = None,
    media_kind: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> LogicalPhotoPage:
    """Shared paginated page builder for every logical photo list endpoint."""
    total = count_logical_photos(
        db,
        place_id=place_id,
        id_subquery=id_subquery,
        representative_favorite=representative_favorite,
        capture_date=capture_date,
        has_assignment=has_assignment,
        search=search,
        year=year,
        month=month,
        tag_id=tag_id,
        min_rating=min_rating,
        country=country,
        region=region,
        city=city,
        camera_model=camera_model,
        media_kind=media_kind,
        date_from=date_from,
        date_to=date_to,
    )
    items = [
        build_logical_photo_item(*row)
        for row in logical_photo_rows(
            db,
            page=page,
            page_size=page_size,
            place_id=place_id,
            id_subquery=id_subquery,
            representative_favorite=representative_favorite,
            capture_date=capture_date,
            has_assignment=has_assignment,
            search=search,
            year=year,
            month=month,
            tag_id=tag_id,
            min_rating=min_rating,
            country=country,
            region=region,
            city=city,
            camera_model=camera_model,
            media_kind=media_kind,
            date_from=date_from,
            date_to=date_to,
        )
    ]
    return LogicalPhotoPage(
        items=items,
        page=page,
        page_size=page_size,
        total=total,
        pages=(total + page_size - 1) // page_size,
    )


def logical_photo_list_item(
    db: Session, logical_photo_id: int
) -> Optional[LogicalPhotoListItem]:
    """One Logical Photo in the shared list item shape, or None when absent."""
    rows = logical_photo_rows(
        db,
        page=1,
        page_size=1,
        id_subquery=select(LogicalPhoto.id).where(LogicalPhoto.id == logical_photo_id),
    )
    if not rows:
        return None
    return build_logical_photo_item(*rows[0])


def first_logical_photo_id(db: Session, id_subquery) -> Optional[int]:
    """First Logical Photo of a membership scope in the shared list order."""
    return db.scalar(
        select(LogicalPhoto.id)
        .outerjoin(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .where(LogicalPhoto.id.in_(id_subquery))
        .order_by(
            Photo.capture_time.is_(None),
            Photo.capture_time.desc(),
            LogicalPhoto.id.desc(),
        )
        .limit(1)
    )


@router.get("", response_model=LogicalPhotoPage)
def list_logical_photos(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    favorite: Optional[bool] = Query(None),
    min_rating: Optional[int] = Query(None, ge=1, le=5),
    date: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    location: Optional[str] = Query(None, pattern=r"^(missing|located)$"),
    country: Optional[str] = Query(None, max_length=100),
    region: Optional[str] = Query(None, max_length=100),
    city: Optional[str] = Query(None, max_length=100),
    camera_model: Optional[str] = Query(None, max_length=120),
    media_kind: Optional[str] = Query(None, pattern=r"^(raw|video|live|image)$"),
    q: Optional[str] = Query(None, max_length=100),
    year: Optional[int] = Query(None, ge=1900, le=2200),
    month: Optional[int] = Query(None, ge=1, le=12),
    tag_id: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
) -> LogicalPhotoPage:
    search = (q or "").strip() or None
    if month is not None and year is None:
        raise HTTPException(
            status_code=422, detail="按月份筛选需要同时指定年份"
        )
    for label, val in (("date", date), ("date_from", date_from), ("date_to", date_to)):
        if val is not None:
            try:
                datetime.strptime(val, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(
                    status_code=422, detail=f"{label} 必须为有效的 YYYY-MM-DD 日期"
                ) from None
    capture_date: Optional[str] = date
    has_assignment: Optional[bool] = None
    if location == "missing":
        has_assignment = False
    elif location == "located":
        has_assignment = True
    return build_logical_photo_page(
        db,
        page=page,
        page_size=page_size,
        representative_favorite=favorite,
        capture_date=capture_date,
        has_assignment=has_assignment,
        search=search,
        year=year,
        month=month,
        tag_id=tag_id,
        min_rating=min_rating,
        country=country,
        region=region,
        city=city,
        camera_model=camera_model,
        media_kind=media_kind,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/calendar", response_model=LogicalPhotoCalendarResponse)
def get_logical_photo_calendar(
    db: Session = Depends(get_db),
) -> LogicalPhotoCalendarResponse:
    """Logical Photo counts by representative capture year/month (wall clock)."""
    year_expression = func.strftime("%Y", Photo.capture_time)
    month_expression = func.strftime("%m", Photo.capture_time)
    rows = db.execute(
        select(
            year_expression.label("year"),
            month_expression.label("month"),
            func.count(LogicalPhoto.id).label("count"),
        )
        .select_from(LogicalPhoto)
        .join(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .where(Photo.capture_time.is_not(None))
        .group_by(year_expression, month_expression)
    ).all()

    grouped: dict = {}
    for year_text, month_text, count in rows:
        if year_text is None or month_text is None:
            continue
        year_number = int(year_text)
        month_number = int(month_text)
        entry = grouped.setdefault(
            year_number, {"year": year_number, "count": 0, "months": []}
        )
        entry["count"] += count
        entry["months"].append({"month": month_number, "count": count})

    years = [
        LogicalPhotoCalendarYear(
            year=entry["year"],
            count=entry["count"],
            months=[
                LogicalPhotoCalendarMonth(**month)
                for month in sorted(
                    entry["months"], key=lambda item: item["month"]
                )
            ],
        )
        for entry in sorted(grouped.values(), key=lambda item: item["year"], reverse=True)
    ]
    unknown = (
        db.scalar(
            select(func.count())
            .select_from(LogicalPhoto)
            .outerjoin(Photo, Photo.id == LogicalPhoto.representative_photo_id)
            .where(Photo.capture_time.is_(None))
        )
        or 0
    )
    return LogicalPhotoCalendarResponse(years=years, unknown=unknown)


def _logical_photo_or_404(db: Session, logical_photo_id: int) -> LogicalPhoto:
    logical_photo = db.get(LogicalPhoto, logical_photo_id)
    if logical_photo is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    return logical_photo


@router.put("/{logical_photo_id}/favorite", response_model=FavoriteUpdateResponse)
def set_logical_photo_favorite(
    logical_photo_id: int,
    payload: FavoriteUpdateRequest,
    db: Session = Depends(get_db),
) -> FavoriteUpdateResponse:
    """Set the favorite flag on every physical member of the Logical Photo."""
    _logical_photo_or_404(db, logical_photo_id)
    member_photo_ids = select(LogicalPhotoMember.photo_id).where(
        LogicalPhotoMember.logical_photo_id == logical_photo_id
    )
    db.execute(
        update(Photo)
        .where(Photo.id.in_(member_photo_ids))
        .values(favorite=payload.favorite)
    )
    db.commit()
    return FavoriteUpdateResponse(
        logical_photo_id=logical_photo_id, favorite=payload.favorite
    )


@router.put("/{logical_photo_id}/rating", response_model=RatingUpdateResponse)
def set_logical_photo_rating(
    logical_photo_id: int,
    payload: RatingUpdateRequest,
    db: Session = Depends(get_db),
) -> RatingUpdateResponse:
    """Set the rating on every physical member of the Logical Photo."""
    _logical_photo_or_404(db, logical_photo_id)
    member_photo_ids = select(LogicalPhotoMember.photo_id).where(
        LogicalPhotoMember.logical_photo_id == logical_photo_id
    )
    db.execute(
        update(Photo)
        .where(Photo.id.in_(member_photo_ids))
        .values(rating=payload.rating)
    )
    db.commit()
    return RatingUpdateResponse(
        logical_photo_id=logical_photo_id, rating=payload.rating
    )


@router.post(
    "/location-batch-confirm", response_model=LocationBatchConfirmResponse
)
def batch_confirm_logical_photo_locations(
    payload: LocationBatchIdsRequest, db: Session = Depends(get_db)
) -> LocationBatchConfirmResponse:
    """Confirm automatic suggestions in bulk; manual rows are skipped, not errors."""
    try:
        unique_ids = _validate_batch_logical_photo_ids(
            db, list(payload.logical_photo_ids)
        )
    except MissingLogicalPhotosError as error:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(error)) from error

    assignments = {
        assignment.logical_photo_id: assignment
        for assignment in db.scalars(
            select(LogicalPhotoLocation).where(
                LogicalPhotoLocation.logical_photo_id.in_(unique_ids)
            )
        )
    }
    confirmed = 0
    unchanged = 0
    skipped_manual = 0
    skipped_no_assignment = 0
    for logical_photo_id in unique_ids:
        assignment = assignments.get(logical_photo_id)
        if assignment is None:
            skipped_no_assignment += 1
        elif assignment.manual_override or assignment.source == "manual":
            skipped_manual += 1
        elif assignment.confirmed:
            unchanged += 1
        else:
            assignment.confirmed = True
            confirmed += 1
    db.commit()
    return LocationBatchConfirmResponse(
        confirmed=confirmed,
        unchanged=unchanged,
        skipped_manual=skipped_manual,
        skipped_no_assignment=skipped_no_assignment,
    )


@router.get("/status", response_model=LogicalPhotoStatus)
def get_logical_photo_status(db: Session = Depends(get_db)) -> LogicalPhotoStatus:
    physical_photos = db.scalar(select(func.count()).select_from(Photo)) or 0
    grouped_photos = db.scalar(
        select(func.count(func.distinct(LogicalPhotoMember.photo_id)))
    ) or 0
    logical_photos = db.scalar(select(func.count()).select_from(LogicalPhoto)) or 0
    ungrouped_photos = physical_photos - grouped_photos
    if ungrouped_photos < 0:
        logger.error("Logical Photo members exceed physical photos")
        raise HTTPException(status_code=500, detail="Logical Photo 数据完整性错误")
    return LogicalPhotoStatus(
        physical_photos=physical_photos,
        grouped_photos=grouped_photos,
        ungrouped_photos=ungrouped_photos,
        logical_photos=logical_photos,
        grouping_complete=ungrouped_photos == 0,
    )


@router.get("/{logical_photo_id}", response_model=LogicalPhotoDetail)
def get_logical_photo(
    logical_photo_id: int, db: Session = Depends(get_db)
) -> LogicalPhotoDetail:
    logical_photo = db.get(LogicalPhoto, logical_photo_id)
    if logical_photo is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    representative = db.get(Photo, logical_photo.representative_photo_id)
    rows = db.execute(
        select(LogicalPhotoMember, Photo)
        .outerjoin(Photo, Photo.id == LogicalPhotoMember.photo_id)
        .where(LogicalPhotoMember.logical_photo_id == logical_photo_id)
    ).all()
    if (
        representative is None
        or not rows
        or not any(member.photo_id == representative.id for member, _ in rows)
        or any(photo is None for _, photo in rows)
        or any(classify_media(f"asset{photo.extension}") == MediaType.SIDECAR
               for _, photo in rows if photo is not None)
    ):
        _invalid_group(logical_photo_id)

    media_priority = {
        MediaType.STANDARD_IMAGE: 1,
        MediaType.RAW_IMAGE: 2,
        MediaType.EDITED_MEDIA: 3,
    }

    def member_sort_key(row: tuple[LogicalPhotoMember, Photo]) -> tuple[int, int]:
        member, photo = row
        if member.photo_id == representative.id:
            return 0, photo.id
        media_type = classify_media(f"asset{photo.extension}")
        return media_priority.get(media_type, 4), photo.id

    members = []
    for member, photo in sorted(rows, key=member_sort_key):
        photo_payload = _serialize_photo(photo, PhotoDetail).model_dump()
        members.append(
            LogicalPhotoMemberSchema.model_validate(
                {
                    **photo_payload,
                    "photo_id": photo.id,
                    "role": member.role,
                    "match_method": member.match_method,
                    "confidence": member.confidence,
                }
            )
        )
    return LogicalPhotoDetail(
        id=logical_photo.id,
        grouping_method=logical_photo.grouping_method,
        representative_photo_id=logical_photo.representative_photo_id,
        representative=_serialize_photo(representative, PhotoListItem),
        members=members,
        tags=tags_for_logical_photo(db, logical_photo_id),
        created_at=logical_photo.created_at,
        updated_at=logical_photo.updated_at,
    )

# ---------------------------------------------------------------------------
# Tag assignment for Logical Photos
# ---------------------------------------------------------------------------


@router.post("/tags", response_model=LogicalPhotoTagAssignResponse)
def assign_logical_photo_tags(
    payload: LogicalPhotoTagAssignRequest,
    db: Session = Depends(get_db),
) -> LogicalPhotoTagAssignResponse:
    """Attach one tag to many Logical Photos; unknown photos are reported."""
    if payload.tag_id is not None:
        tag = db.get(Tag, payload.tag_id)
        if tag is None:
            raise HTTPException(status_code=404, detail="标签不存在")
    else:
        tag, _created = get_or_create_tag(db, payload.name)

    unique_ids = sorted({int(value) for value in payload.logical_photo_ids})
    existing_ids = set(
        db.scalars(select(LogicalPhoto.id).where(LogicalPhoto.id.in_(unique_ids)))
    )
    missing_ids = [
        logical_photo_id
        for logical_photo_id in unique_ids
        if logical_photo_id not in existing_ids
    ]
    present_ids = set()
    if existing_ids:
        present_ids = set(
            db.scalars(
                select(LogicalPhotoTag.logical_photo_id).where(
                    LogicalPhotoTag.tag_id == tag.id,
                    LogicalPhotoTag.logical_photo_id.in_(existing_ids),
                )
            )
        )
    added = 0
    for logical_photo_id in unique_ids:
        if logical_photo_id in existing_ids and logical_photo_id not in present_ids:
            db.add(
                LogicalPhotoTag(
                    logical_photo_id=logical_photo_id, tag_id=tag.id
                )
            )
            added += 1
    db.commit()
    return LogicalPhotoTagAssignResponse(
        tag=tag_summary(db, tag),
        added=added,
        already=len(present_ids),
        missing_ids=missing_ids,
    )


@router.post("/tags/remove", response_model=LogicalPhotoTagRemoveResponse)
def remove_logical_photo_tags(
    payload: LogicalPhotoTagRemoveRequest,
    db: Session = Depends(get_db),
) -> LogicalPhotoTagRemoveResponse:
    """Detach one tag from many Logical Photos; unknown photos are reported."""
    tag = db.get(Tag, payload.tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="标签不存在")
    unique_ids = sorted({int(value) for value in payload.logical_photo_ids})
    existing_ids = set(
        db.scalars(select(LogicalPhoto.id).where(LogicalPhoto.id.in_(unique_ids)))
    )
    missing_ids = [
        logical_photo_id
        for logical_photo_id in unique_ids
        if logical_photo_id not in existing_ids
    ]
    removed = 0
    if existing_ids:
        result = db.execute(
            delete(LogicalPhotoTag).where(
                LogicalPhotoTag.tag_id == tag.id,
                LogicalPhotoTag.logical_photo_id.in_(existing_ids),
            )
        )
        removed = result.rowcount or 0
    db.commit()
    return LogicalPhotoTagRemoveResponse(
        removed=removed, missing_ids=missing_ids
    )


@router.get("/{logical_photo_id}/tags", response_model=LogicalPhotoTagsResponse)
def get_logical_photo_tags(
    logical_photo_id: int, db: Session = Depends(get_db)
) -> LogicalPhotoTagsResponse:
    _logical_photo_or_404(db, logical_photo_id)
    return LogicalPhotoTagsResponse(
        items=tags_for_logical_photo(db, logical_photo_id)
    )
