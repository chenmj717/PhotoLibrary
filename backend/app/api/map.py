"""Read-only aggregate summaries for the map / places overview."""

from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.place import LogicalPhotoLocation, Place
from app.schemas.system import (
    MapCitySummary,
    MapCountrySummary,
    MapPlaceCover,
    MapPlaceSummary,
    MapRegion,
    MapRegionCover,
    MapRegionPlace,
    MapRegionsResponse,
    MapRegionsTotals,
    MapSummaryResponse,
    MapTotals,
    MapUnlocatedPlace,
)
from app.services.location_assignments import place_covers


router = APIRouter(prefix="/api/map", tags=["map"])
MAX_REGION_COVERS = 3


@router.get("/summary", response_model=MapSummaryResponse)
def get_map_summary(db: Session = Depends(get_db)) -> MapSummaryResponse:
    """Aggregate every assignment row by place, country and city (no writes)."""
    assignment_count = func.count(LogicalPhotoLocation.id)

    place_rows = db.execute(
        select(Place, assignment_count.label("photo_count"))
        .outerjoin(LogicalPhotoLocation, LogicalPhotoLocation.place_id == Place.id)
        .group_by(Place.id)
    ).all()
    places = sorted(
        (
            MapPlaceSummary(
                place_id=place.id,
                name=place.name,
                country=place.country,
                region=place.region,
                city=place.city,
                district=place.district,
                latitude=place.latitude,
                longitude=place.longitude,
                photo_count=photo_count,
            )
            for place, photo_count in place_rows
        ),
        key=lambda item: (-item.photo_count, item.name, item.place_id),
    )

    country_rows = db.execute(
        select(
            Place.country,
            func.count(func.distinct(Place.id)),
            assignment_count,
        )
        .outerjoin(LogicalPhotoLocation, LogicalPhotoLocation.place_id == Place.id)
        .where(Place.country.is_not(None))
        .group_by(Place.country)
    ).all()
    countries = sorted(
        (
            MapCountrySummary(
                country=country,
                place_count=place_count,
                photo_count=photo_count,
            )
            for country, place_count, photo_count in country_rows
        ),
        key=lambda item: (-item.photo_count, item.country),
    )

    city_rows = db.execute(
        select(
            Place.country,
            Place.region,
            Place.city,
            func.count(func.distinct(Place.id)),
            assignment_count,
        )
        .outerjoin(LogicalPhotoLocation, LogicalPhotoLocation.place_id == Place.id)
        .where(Place.city.is_not(None))
        .group_by(Place.country, Place.region, Place.city)
    ).all()
    cities = sorted(
        (
            MapCitySummary(
                country=country,
                region=region,
                city=city,
                place_count=place_count,
                photo_count=photo_count,
            )
            for country, region, city, place_count, photo_count in city_rows
        ),
        key=lambda item: (
            -item.photo_count,
            item.country or "",
            item.region or "",
            item.city,
        ),
    )

    total_places = db.scalar(select(func.count()).select_from(Place)) or 0
    total_photos = (
        db.scalar(select(func.count()).select_from(LogicalPhotoLocation)) or 0
    )
    return MapSummaryResponse(
        places=places,
        countries=countries,
        cities=cities,
        totals=MapTotals(places=total_places, photos=total_photos),
    )


def _region_identity(place) -> Optional[tuple]:
    """Return (group key tuple, display key, country, region) for a Place.

    Places are grouped by country + region; a missing region falls back to the
    city and then to the country alone. A place with no country/region/city is
    unlocated and returns None.
    """
    country = place.country
    region = place.region or place.city
    if country is None and region is None:
        return None
    if country is not None and region is not None:
        key = f"{country}/{region}"
    elif country is not None:
        key = country
    else:
        key = region
    return (country, region), key, country, region


def _average(values) -> Optional[float]:
    numbers = [value for value in values if value is not None]
    if not numbers:
        return None
    return sum(numbers) / len(numbers)


def _sample_region_covers(ordered_places, cover_map) -> list:
    """Take up to 3 covers, sampling places in photo_count/id order."""
    sampled = []
    for place, _photo_count in ordered_places:
        for entry in cover_map.get(place.id, []):
            sampled.append(
                MapRegionCover(
                    place_id=place.id,
                    thumbnail_url=entry.thumbnail_url,
                )
            )
            if len(sampled) == MAX_REGION_COVERS:
                return sampled
    return sampled


@router.get("/regions", response_model=MapRegionsResponse)
def get_map_regions(db: Session = Depends(get_db)) -> MapRegionsResponse:
    """Read-only region grouping with place/region covers and centroids."""
    place_rows = db.execute(
        select(Place, func.count(LogicalPhotoLocation.id))
        .outerjoin(LogicalPhotoLocation, LogicalPhotoLocation.place_id == Place.id)
        .group_by(Place.id)
    ).all()
    cover_map = place_covers(db, [place.id for place, _count in place_rows])

    groups: dict = {}
    unlocated = []
    for place, photo_count in place_rows:
        identity = _region_identity(place)
        if identity is None:
            unlocated.append(
                MapUnlocatedPlace(
                    place_id=place.id,
                    name=place.name,
                    country=None,
                    region=None,
                    city=None,
                    photo_count=photo_count,
                )
            )
            continue
        group_key, key, country, region = identity
        group = groups.get(group_key)
        if group is None:
            group = groups[group_key] = {
                "key": key,
                "country": country,
                "region": region,
                "places": [],
            }
        group["places"].append((place, photo_count))

    regions = []
    for group in groups.values():
        ordered_places = sorted(
            group["places"],
            key=lambda item: (-item[1], item[0].name, item[0].id),
        )
        sampling_places = sorted(
            group["places"], key=lambda item: (-item[1], item[0].id)
        )
        regions.append(
            MapRegion(
                key=group["key"],
                country=group["country"],
                region=group["region"],
                photo_count=sum(count for _place, count in ordered_places),
                place_count=len(ordered_places),
                latitude=_average(
                    place.latitude for place, _count in ordered_places
                ),
                longitude=_average(
                    place.longitude for place, _count in ordered_places
                ),
                covers=_sample_region_covers(sampling_places, cover_map),
                places=[
                    MapRegionPlace(
                        place_id=place.id,
                        name=place.name,
                        city=place.city,
                        latitude=place.latitude,
                        longitude=place.longitude,
                        photo_count=count,
                        covers=[
                            MapPlaceCover(
                                logical_photo_id=entry.logical_photo_id,
                                thumbnail_url=entry.thumbnail_url,
                            )
                            for entry in cover_map.get(place.id, [])
                        ],
                    )
                    for place, count in ordered_places
                ],
            )
        )

    regions.sort(key=lambda item: (-item.photo_count, item.key))
    unlocated.sort(key=lambda item: (-item.photo_count, item.name, item.place_id))
    total_photos = (
        db.scalar(select(func.count()).select_from(LogicalPhotoLocation)) or 0
    )
    return MapRegionsResponse(
        regions=regions,
        unlocated=unlocated,
        totals=MapRegionsTotals(
            regions=len(regions),
            places=len(place_rows),
            photos=total_photos,
        ),
    )
