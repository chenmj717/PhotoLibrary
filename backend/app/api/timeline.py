"""Read-only timeline summary based on EXIF wall-clock capture dates.

Grouping uses the naive stored datetime string slices (year / month / day), so
no timezone conversion or local-time shift is ever applied. The representative
Photo of each Logical Photo decides its bucket.
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.logical_photo import LogicalPhoto
from app.models.photo import Photo
from app.models.place import LogicalPhotoLocation, Place
from app.schemas.system import (
    TimelineCover,
    TimelineDay,
    TimelineDayLocation,
    TimelineMemoriesResponse,
    TimelineMemoryHighlightDay,
    TimelineMemoryYearGroup,
    TimelineMonth,
    TimelineSummaryResponse,
    TimelineUnknown,
    TimelineYear,
)


router = APIRouter(prefix="/api/timeline", tags=["timeline"])
MAX_DAY_COVERS = 3
MAX_DAY_LOCATIONS = 5


def _thumbnail_url(photo_id: int) -> str:
    return f"/api/photos/{photo_id}/thumbnail"


@router.get("/summary", response_model=TimelineSummaryResponse)
def get_timeline_summary(db: Session = Depends(get_db)) -> TimelineSummaryResponse:
    """Years -> months -> days in descending key order, unknown dates last."""
    rows = db.execute(
        select(
            LogicalPhoto.id,
            Photo.id,
            Photo.capture_time,
            Photo.thumbnail_path,
        )
        .outerjoin(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .order_by(
            Photo.capture_time.is_(None),
            Photo.capture_time.desc(),
            LogicalPhoto.id.desc(),
        )
    ).all()

    # One grouped query for every day/place pair (no per-day N+1 queries).
    day_expression = func.substr(Photo.capture_time, 1, 10)
    location_rows = db.execute(
        select(
            day_expression.label("day"),
            Place.id,
            Place.name,
            func.count(LogicalPhoto.id).label("photo_count"),
        )
        .select_from(LogicalPhoto)
        .join(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .join(
            LogicalPhotoLocation,
            LogicalPhotoLocation.logical_photo_id == LogicalPhoto.id,
        )
        .join(Place, Place.id == LogicalPhotoLocation.place_id)
        .where(Photo.capture_time.is_not(None))
        .group_by(day_expression, Place.id, Place.name)
    ).all()
    locations_by_day: dict = {}
    for day_key, place_id, place_name, photo_count in location_rows:
        locations_by_day.setdefault(day_key, []).append(
            (
                -photo_count,
                place_name,
                place_id,
                TimelineDayLocation(
                    place_id=place_id,
                    name=place_name,
                    photo_count=photo_count,
                ),
            )
        )
    locations_by_day = {
        day_key: [
            entry[3]
            for entry in sorted(entries, key=lambda item: (item[0], item[1], item[2]))[
                :MAX_DAY_LOCATIONS
            ]
        ]
        for day_key, entries in locations_by_day.items()
    }

    years: dict = {}
    unknown_count = 0
    total = 0
    for logical_photo_id, photo_id, capture_time, thumbnail_path in rows:
        total += 1
        if capture_time is None:
            unknown_count += 1
            continue
        year_key = f"{capture_time.year:04d}"
        month_key = f"{year_key}-{capture_time.month:02d}"
        day_key = f"{month_key}-{capture_time.day:02d}"
        year = years.setdefault(
            year_key, {"key": year_key, "photo_count": 0, "months": {}}
        )
        year["photo_count"] += 1
        month = year["months"].setdefault(
            month_key, {"key": month_key, "photo_count": 0, "days": {}}
        )
        month["photo_count"] += 1
        day = month["days"].setdefault(
            day_key,
            {
                "key": day_key,
                "photo_count": 0,
                "covers": [],
                "locations": locations_by_day.get(day_key, []),
            },
        )
        day["photo_count"] += 1
        if (
            len(day["covers"]) < MAX_DAY_COVERS
            and thumbnail_path
            and photo_id is not None
        ):
            day["covers"].append(
                TimelineCover(
                    logical_photo_id=logical_photo_id,
                    thumbnail_url=_thumbnail_url(photo_id),
                )
            )

    ordered_years = [
        TimelineYear(
            key=year["key"],
            photo_count=year["photo_count"],
            months=[
                TimelineMonth(
                    key=month["key"],
                    photo_count=month["photo_count"],
                    days=[
                        TimelineDay(
                            key=day["key"],
                            photo_count=day["photo_count"],
                            covers=day["covers"],
                            locations=day["locations"],
                        )
                        for day in month["days"].values()
                    ],
                )
                for month in year["months"].values()
            ],
        )
        for year in sorted(years.values(), key=lambda item: item["key"], reverse=True)
    ]
    return TimelineSummaryResponse(
        years=ordered_years,
        unknown=TimelineUnknown(photo_count=unknown_count, covers=[]),
        total=total,
    )


def _day_of_year(month: int, day: int) -> int:
    # Use leap year 2024 so Feb 29 is always valid (1..366).
    return datetime(2024, month, day).timetuple().tm_yday


def _circular_day_distance(month_a: int, day_a: int, month_b: int, day_b: int) -> int:
    diff = abs(_day_of_year(month_a, day_a) - _day_of_year(month_b, day_b))
    return min(diff, 366 - diff)


@router.get("/memories", response_model=TimelineMemoriesResponse)
def get_timeline_memories(
    month: Optional[int] = Query(None, ge=1, le=12),
    day: Optional[int] = Query(None, ge=1, le=31),
    window_days: int = Query(15, ge=1, le=60),
    db: Session = Depends(get_db),
) -> TimelineMemoriesResponse:
    """Return On-This-Day memories across years, falling back to seasonal/highlight days."""
    now = datetime.now()
    target_month = now.month if month is None else int(month)
    target_day = now.day if day is None else int(day)
    try:
        _day_of_year(target_month, target_day)
    except ValueError:
        raise HTTPException(status_code=422, detail="无效的月/日组合") from None

    summary = get_timeline_summary(db)
    all_days = []
    for year_entry in summary.years:
        year_num = int(year_entry.key)
        for month_entry in year_entry.months:
            for day_entry in month_entry.days:
                parts = day_entry.key.split("-")
                m_num, d_num = int(parts[1]), int(parts[2])
                all_days.append((year_num, m_num, d_num, day_entry))

    if not all_days:
        return TimelineMemoriesResponse(
            month=target_month, day=target_day, mode="empty"
        )

    current_year = now.year
    exact_groups = []
    for year_num, m_num, d_num, day_entry in all_days:
        if m_num == target_month and d_num == target_day:
            exact_groups.append(
                TimelineMemoryYearGroup(
                    year=year_num,
                    years_ago=max(0, current_year - year_num),
                    date=day_entry.key,
                    photo_count=day_entry.photo_count,
                    covers=day_entry.covers,
                    locations=day_entry.locations,
                )
            )
    exact_groups.sort(key=lambda item: item.year, reverse=True)

    seasonal_candidates = []
    for year_num, m_num, d_num, day_entry in all_days:
        if m_num == target_month and d_num == target_day:
            continue
        offset = _circular_day_distance(target_month, target_day, m_num, d_num)
        if offset <= window_days:
            seasonal_candidates.append((offset, -day_entry.photo_count, day_entry.key, year_num, day_entry))
    seasonal_candidates.sort(key=lambda item: (item[0], item[1], item[2]))

    if exact_groups:
        nearby = [
            TimelineMemoryHighlightDay(
                date=entry.key,
                year=year_num,
                day_offset=offset,
                photo_count=entry.photo_count,
                covers=entry.covers,
                locations=entry.locations,
            )
            for offset, _neg_cnt, _key, year_num, entry in seasonal_candidates[:4]
        ]
        return TimelineMemoriesResponse(
            month=target_month,
            day=target_day,
            mode="exact",
            exact_groups=exact_groups,
            nearby_days=nearby,
        )

    if seasonal_candidates:
        nearby = [
            TimelineMemoryHighlightDay(
                date=entry.key,
                year=year_num,
                day_offset=offset,
                photo_count=entry.photo_count,
                covers=entry.covers,
                locations=entry.locations,
            )
            for offset, _neg_cnt, _key, year_num, entry in seasonal_candidates[:6]
        ]
        return TimelineMemoriesResponse(
            month=target_month,
            day=target_day,
            mode="seasonal",
            exact_groups=[],
            nearby_days=nearby,
        )

    highlights = sorted(
        all_days,
        key=lambda item: (-item[3].photo_count, item[3].key),
    )[:6]
    nearby = [
        TimelineMemoryHighlightDay(
            date=entry.key,
            year=year_num,
            day_offset=_circular_day_distance(target_month, target_day, m_num, d_num),
            photo_count=entry.photo_count,
            covers=entry.covers,
            locations=entry.locations,
        )
        for year_num, m_num, d_num, entry in highlights
    ]
    return TimelineMemoriesResponse(
        month=target_month,
        day=target_day,
        mode="highlights",
        exact_groups=[],
        nearby_days=nearby,
    )
