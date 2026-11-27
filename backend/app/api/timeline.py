"""Read-only timeline summary based on EXIF wall-clock capture dates.

Grouping uses the naive stored datetime string slices (year / month / day), so
no timezone conversion or local-time shift is ever applied. The representative
Photo of each Logical Photo decides its bucket.
"""

from fastapi import APIRouter, Depends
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
