"""Guarded place assignments for Logical Photos.

Automatic analysis may only replace its own unconfirmed suggestions. Rows the
user confirmed or edited by hand are never touched by the automatic path, so a
later geocoding run cannot silently overwrite a human decision.
"""

from dataclasses import dataclass, field
from typing import Callable, List, Optional

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.models.place import (
    LOCATION_SOURCES,
    LogicalPhotoLocation,
    LogicalPhotoLocationClear,
    Place,
    PlaceMemory,
)
from app.services.geocoding import GeocodedPlace

LOCATION_LAYER_USER = "user"
LOCATION_LAYER_AUTO = "auto"
AUTO_SOURCES = tuple(source for source in LOCATION_SOURCES if source != "manual")


class LocationIntegrityError(RuntimeError):
    """Stored location data violates the expected relations."""


@dataclass(frozen=True)
class GpsPosition:
    latitude: float
    longitude: float


@dataclass(frozen=True)
class EffectiveLocation:
    raw: Optional[GpsPosition]
    assignment: Optional[LogicalPhotoLocation]
    place: Optional[Place]
    layer: Optional[str]
    cleared: bool = False

    @property
    def is_user_decision(self) -> bool:
        return self.layer == LOCATION_LAYER_USER


@dataclass(frozen=True)
class GpsLocationAnalysis:
    logical_photos: int
    with_gps: int
    user_protected: int
    auto_assigned: int
    needs_geocoding: int
    missing_gps: int


@dataclass(frozen=True)
class AutoAssignmentResult:
    status: str
    logical_photo_id: int
    place_id: int


@dataclass(frozen=True)
class GeocodingErrorDetail:
    logical_photo_id: int
    message: str
    error_type: str = "error"


@dataclass
class GeocodingBatchResult:
    logical_photos: int = 0
    with_gps: int = 0
    protected_skipped: int = 0
    already_auto_skipped: int = 0
    geocoded: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    places_created: int = 0
    errors: List[GeocodingErrorDetail] = field(default_factory=list)


def is_user_decision(assignment: LogicalPhotoLocation) -> bool:
    return bool(assignment.confirmed or assignment.manual_override)


def raw_gps(session: Session, logical_photo_id: int) -> Optional[GpsPosition]:
    """Original EXIF GPS of a Logical Photo; the representative wins."""
    representative_id = session.scalar(
        select(LogicalPhoto.representative_photo_id).where(
            LogicalPhoto.id == logical_photo_id
        )
    )
    if representative_id is None:
        return None
    rows = session.execute(
        select(Photo.id, Photo.latitude, Photo.longitude)
        .join(LogicalPhotoMember, LogicalPhotoMember.photo_id == Photo.id)
        .where(LogicalPhotoMember.logical_photo_id == logical_photo_id)
    ).all()
    ordered = sorted(
        rows, key=lambda row: (row[0] != representative_id, row[0])
    )
    for _photo_id, latitude, longitude in ordered:
        if latitude is not None and longitude is not None:
            return GpsPosition(latitude=float(latitude), longitude=float(longitude))
    return None


class ManualLocationUnconfirmError(ValueError):
    """A manually chosen place cannot be unconfirmed; clear or replace it."""


def get_clear_marker(
    session: Session, logical_photo_id: int
) -> Optional[LogicalPhotoLocationClear]:
    return session.scalar(
        select(LogicalPhotoLocationClear).where(
            LogicalPhotoLocationClear.logical_photo_id == logical_photo_id
        )
    )


def get_effective_location(
    session: Session, logical_photo_id: int
) -> Optional[EffectiveLocation]:
    """Read-only view: raw GPS plus the current suggestion/user assignment."""
    logical_photo = session.get(LogicalPhoto, logical_photo_id)
    if logical_photo is None:
        return None
    raw = raw_gps(session, logical_photo_id)
    assignment = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == logical_photo_id
        )
    )
    if assignment is None:
        cleared = get_clear_marker(session, logical_photo_id) is not None
        return EffectiveLocation(
            raw=raw, assignment=None, place=None, layer=None, cleared=cleared
        )
    place = session.get(Place, assignment.place_id)
    if place is None:
        raise LocationIntegrityError(
            f"Logical Photo {logical_photo_id} references a missing Place"
        )
    layer = LOCATION_LAYER_USER if is_user_decision(assignment) else LOCATION_LAYER_AUTO
    return EffectiveLocation(
        raw=raw, assignment=assignment, place=place, layer=layer, cleared=False
    )


def find_or_create_place(
    session: Session, geocoded: GeocodedPlace
) -> tuple:
    """Reuse an identical semantic place, otherwise create one."""
    conditions = [Place.name == geocoded.name]
    for column, value in (
        (Place.country, geocoded.country),
        (Place.region, geocoded.region),
        (Place.city, geocoded.city),
        (Place.district, geocoded.district),
    ):
        conditions.append(column.is_(None) if value is None else column == value)
    existing = session.scalar(
        select(Place).where(and_(*conditions)).order_by(Place.id).limit(1)
    )
    if existing is not None:
        changed = False
        if existing.latitude is None and geocoded.latitude is not None:
            existing.latitude = geocoded.latitude
            changed = True
        if existing.longitude is None and geocoded.longitude is not None:
            existing.longitude = geocoded.longitude
            changed = True
        if changed:
            session.flush()
        return existing, False

    place = Place(
        name=geocoded.name,
        country=geocoded.country,
        region=geocoded.region,
        city=geocoded.city,
        district=geocoded.district,
        latitude=geocoded.latitude,
        longitude=geocoded.longitude,
    )
    session.add(place)
    session.flush()
    return place, True


def save_auto_location(
    session: Session,
    logical_photo_id: int,
    place: Place,
    *,
    source: str = "reverse_geocode",
    confidence: float = 0.8,
) -> AutoAssignmentResult:
    """Guarded write used by automatic analysis only."""
    if source not in AUTO_SOURCES:
        raise ValueError(f"自动地点来源不合法: {source!r}")
    if not 0 <= confidence <= 1:
        raise ValueError(f"confidence 必须在 0 到 1 之间: {confidence!r}")
    if place.id is None:
        raise ValueError("Place 必须先写入数据库")
    if session.get(LogicalPhoto, logical_photo_id) is None:
        raise ValueError(f"Logical Photo 不存在: {logical_photo_id}")
    if get_clear_marker(session, logical_photo_id) is not None:
        # The user explicitly cleared this photo; automation must not re-add.
        return AutoAssignmentResult("cleared", logical_photo_id, place.id)

    existing = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == logical_photo_id
        )
    )
    if existing is None:
        session.add(
            LogicalPhotoLocation(
                logical_photo_id=logical_photo_id,
                place_id=place.id,
                source=source,
                confidence=confidence,
            )
        )
        session.flush()
        return AutoAssignmentResult("created", logical_photo_id, place.id)

    if is_user_decision(existing):
        return AutoAssignmentResult("protected", logical_photo_id, existing.place_id)

    if (
        existing.place_id == place.id
        and existing.source == source
        and abs(existing.confidence - confidence) <= 1e-9
    ):
        return AutoAssignmentResult("unchanged", logical_photo_id, existing.place_id)

    # Re-check the human-decision guard inside the UPDATE itself so a row that
    # becomes confirmed/manual concurrently is never overwritten by automation.
    outcome = session.execute(
        update(LogicalPhotoLocation)
        .where(
            LogicalPhotoLocation.logical_photo_id == logical_photo_id,
            LogicalPhotoLocation.confirmed.is_(False),
            LogicalPhotoLocation.manual_override.is_(False),
        )
        .values(place_id=place.id, source=source, confidence=confidence)
    )
    session.flush()
    session.expire(existing)
    if outcome.rowcount == 0:
        return AutoAssignmentResult("protected", logical_photo_id, existing.place_id)
    return AutoAssignmentResult("updated", logical_photo_id, place.id)


@dataclass(frozen=True)
class LocationCoverage:
    logical_photos: int
    photos: int
    photos_with_gps: int
    logical_photos_with_gps: int
    located_logical_photos: int
    without_location: int
    cleared_logical_photos: int
    suggested_unconfirmed: int
    manual_locations: int
    auto_locations: int


def location_coverage(session: Session) -> LocationCoverage:
    """Read-only location coverage counters for the overview page."""
    photos = session.scalar(select(func.count()).select_from(Photo)) or 0
    logical_photos = (
        session.scalar(select(func.count()).select_from(LogicalPhoto)) or 0
    )
    photos_with_gps = (
        session.scalar(
            select(func.count())
            .select_from(Photo)
            .where(Photo.latitude.is_not(None), Photo.longitude.is_not(None))
        )
        or 0
    )
    logical_photos_with_gps = (
        session.scalar(
            select(func.count(func.distinct(LogicalPhotoMember.logical_photo_id)))
            .join(
                LogicalPhoto,
                LogicalPhoto.id == LogicalPhotoMember.logical_photo_id,
            )
            .join(Photo, Photo.id == LogicalPhotoMember.photo_id)
            .where(Photo.latitude.is_not(None), Photo.longitude.is_not(None))
        )
        or 0
    )
    located_logical_photos = (
        session.scalar(
            select(
                func.count(
                    func.distinct(LogicalPhotoLocation.logical_photo_id)
                )
            ).join(
                LogicalPhoto,
                LogicalPhoto.id == LogicalPhotoLocation.logical_photo_id,
            )
        )
        or 0
    )
    cleared_logical_photos = (
        session.scalar(select(func.count()).select_from(LogicalPhotoLocationClear))
        or 0
    )
    total_assignments = (
        session.scalar(select(func.count()).select_from(LogicalPhotoLocation)) or 0
    )
    suggested_unconfirmed = (
        session.scalar(
            select(func.count())
            .select_from(LogicalPhotoLocation)
            .where(
                LogicalPhotoLocation.confirmed.is_(False),
                LogicalPhotoLocation.source != "manual",
            )
        )
        or 0
    )
    manual_locations = (
        session.scalar(
            select(func.count())
            .select_from(LogicalPhotoLocation)
            .where(
                or_(
                    LogicalPhotoLocation.source == "manual",
                    LogicalPhotoLocation.manual_override.is_(True),
                )
            )
        )
        or 0
    )
    return LocationCoverage(
        logical_photos=logical_photos,
        photos=photos,
        photos_with_gps=photos_with_gps,
        logical_photos_with_gps=logical_photos_with_gps,
        located_logical_photos=located_logical_photos,
        without_location=logical_photos - located_logical_photos,
        cleared_logical_photos=cleared_logical_photos,
        suggested_unconfirmed=suggested_unconfirmed,
        manual_locations=manual_locations,
        auto_locations=max(0, total_assignments - manual_locations),
    )


def analyze_gps_locations(session: Session) -> GpsLocationAnalysis:
    """Read-only overview used by the CLI dry-run."""
    logical_ids = session.scalars(
        select(LogicalPhoto.id).order_by(LogicalPhoto.id)
    ).all()
    assignments = {
        assignment.logical_photo_id: assignment
        for assignment in session.scalars(select(LogicalPhotoLocation))
    }
    cleared_ids = set(
        session.scalars(select(LogicalPhotoLocationClear.logical_photo_id))
    )
    with_gps = 0
    protected = 0
    auto_assigned = 0
    needs = 0
    for logical_photo_id in logical_ids:
        if raw_gps(session, logical_photo_id) is None:
            continue
        with_gps += 1
        if logical_photo_id in cleared_ids:
            protected += 1
            continue
        assignment = assignments.get(logical_photo_id)
        if assignment is None:
            needs += 1
        elif is_user_decision(assignment):
            protected += 1
        else:
            auto_assigned += 1
    return GpsLocationAnalysis(
        logical_photos=len(logical_ids),
        with_gps=with_gps,
        user_protected=protected,
        auto_assigned=auto_assigned,
        needs_geocoding=needs,
        missing_gps=len(logical_ids) - with_gps,
    )


def apply_gps_geocoding(
    session: Session,
    geocode: Callable[[float, float], GeocodedPlace],
    *,
    refresh_auto: bool = False,
    limit: Optional[int] = None,
) -> GeocodingBatchResult:
    """Geocode GPS photos; per-photo errors never stop the batch."""
    result = GeocodingBatchResult()
    logical_ids = session.scalars(
        select(LogicalPhoto.id).order_by(LogicalPhoto.id)
    ).all()
    result.logical_photos = len(logical_ids)
    assignment_flags = {
        assignment.logical_photo_id: (
            is_user_decision(assignment),
            True,
        )
        for assignment in session.scalars(select(LogicalPhotoLocation))
    }
    cleared_ids = set(
        session.scalars(select(LogicalPhotoLocationClear.logical_photo_id))
    )
    processed = 0
    for logical_photo_id in logical_ids:
        position = raw_gps(session, logical_photo_id)
        if position is None:
            continue
        result.with_gps += 1
        if logical_photo_id in cleared_ids:
            result.protected_skipped += 1
            continue
        protected, has_assignment = assignment_flags.get(
            logical_photo_id, (False, False)
        )
        if protected:
            result.protected_skipped += 1
            continue
        if has_assignment and not refresh_auto:
            result.already_auto_skipped += 1
            continue
        if limit is not None and processed >= limit:
            continue
        processed += 1
        try:
            geocoded = geocode(position.latitude, position.longitude)
            place, place_created = find_or_create_place(session, geocoded)
            outcome = save_auto_location(session, logical_photo_id, place)
            if outcome.status in {"protected", "cleared"}:
                # A human decision appeared between the snapshot and the guarded
                # UPDATE: drop the candidate Place side effect and leave the row.
                session.rollback()
                result.protected_skipped += 1
                continue
            session.commit()
        except Exception as error:  # noqa: BLE001 - isolate one photo, record and continue
            session.rollback()
            result.errors.append(
                GeocodingErrorDetail(
                    logical_photo_id=logical_photo_id,
                    message=str(error),
                    error_type=type(error).__name__,
                )
            )
            continue
        result.geocoded += 1
        if place_created:
            result.places_created += 1
        if outcome.status == "created":
            result.created += 1
        elif outcome.status == "updated":
            result.updated += 1
        elif outcome.status == "unchanged":
            result.unchanged += 1
    return result

# ---------------------------------------------------------------------------
# Explicit user actions (Task 19)
# ---------------------------------------------------------------------------


class MissingLogicalPhotosError(ValueError):
    """A batch references Logical Photos that do not exist."""

    def __init__(self, missing: list) -> None:
        self.missing = list(missing)
        super().__init__(f"Logical Photo 不存在: {self.missing}")


def _validate_batch_logical_photo_ids(
    session: Session, logical_photo_ids: list
) -> list:
    """Deduplicate ids and verify every Logical Photo exists before any write.

    Shared by every batch endpoint so an unknown id always fails the whole
    request with MissingLogicalPhotosError before a single row is changed.
    """
    unique_ids = sorted(
        {int(logical_photo_id) for logical_photo_id in logical_photo_ids}
    )
    if not unique_ids:
        raise ValueError("logical_photo_ids 不能为空")
    existing_ids = set(
        session.scalars(select(LogicalPhoto.id).where(LogicalPhoto.id.in_(unique_ids)))
    )
    missing = [
        logical_photo_id
        for logical_photo_id in unique_ids
        if logical_photo_id not in existing_ids
    ]
    if missing:
        raise MissingLogicalPhotosError(missing)
    return unique_ids


@dataclass(frozen=True)
class ManualAssignmentResult:
    logical_photo_id: int
    place_id: int
    changed: bool


@dataclass(frozen=True)
class BatchManualAssignmentResult:
    place_id: int
    updated: int
    unchanged: int


@dataclass(frozen=True)
class PlaceUsage:
    place: Place
    photo_count: int


def set_manual_location(
    session: Session, logical_photo_id: int, place: Place
) -> ManualAssignmentResult:
    """Explicit user assignment; may overwrite automatic and previous manual rows."""
    if place.id is None:
        raise ValueError("Place 必须先写入数据库")
    if session.get(LogicalPhoto, logical_photo_id) is None:
        raise ValueError(f"Logical Photo 不存在: {logical_photo_id}")

    marker = get_clear_marker(session, logical_photo_id)
    if marker is not None:
        session.delete(marker)

    existing = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == logical_photo_id
        )
    )
    if existing is None:
        session.add(
            LogicalPhotoLocation(
                logical_photo_id=logical_photo_id,
                place_id=place.id,
                source="manual",
                confidence=1.0,
                confirmed=True,
                manual_override=True,
            )
        )
        session.flush()
        return ManualAssignmentResult(logical_photo_id, place.id, True)

    already_manual = (
        existing.place_id == place.id
        and existing.source == "manual"
        and existing.confirmed
        and existing.manual_override
        and existing.confidence == 1.0
    )
    if already_manual:
        session.flush()
        return ManualAssignmentResult(logical_photo_id, place.id, False)

    existing.place_id = place.id
    existing.source = "manual"
    existing.confidence = 1.0
    existing.confirmed = True
    existing.manual_override = True
    session.flush()
    return ManualAssignmentResult(logical_photo_id, place.id, True)


def confirm_location(
    session: Session, logical_photo_id: int
) -> Optional[LogicalPhotoLocation]:
    """Accept the current automatic suggestion as a user decision."""
    if session.get(LogicalPhoto, logical_photo_id) is None:
        raise ValueError(f"Logical Photo 不存在: {logical_photo_id}")
    existing = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == logical_photo_id
        )
    )
    if existing is None:
        return None
    marker = get_clear_marker(session, logical_photo_id)
    if marker is not None:
        session.delete(marker)
    if not existing.confirmed:
        existing.confirmed = True
    session.flush()
    return existing


def assign_manual_location_batch(
    session: Session, logical_photo_ids: list, place: Place
) -> BatchManualAssignmentResult:
    """Validate every Logical Photo first, then assign them all in one transaction."""
    if place.id is None:
        raise ValueError("Place 必须先写入数据库")
    unique_ids = _validate_batch_logical_photo_ids(session, logical_photo_ids)

    updated = 0
    unchanged = 0
    for logical_photo_id in unique_ids:
        result = set_manual_location(session, logical_photo_id, place)
        if result.changed:
            updated += 1
        else:
            unchanged += 1
    return BatchManualAssignmentResult(place.id, updated, unchanged)


def _escape_like(text: str) -> str:
    """Escape SQL LIKE wildcards so q is a literal substring search."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_places_with_usage(
    session: Session,
    *,
    query: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple:
    """Places with their assignment counts, optionally filtered by text."""
    if page < 1:
        raise ValueError(f"page 必须大于 0: {page!r}")
    if not 1 <= page_size <= 200:
        raise ValueError(f"page_size 必须在 1 到 200 之间: {page_size!r}")
    conditions = []
    text = (query or "").strip()
    if text:
        pattern = f"%{_escape_like(text)}%"
        conditions.append(
            or_(
                Place.name.ilike(pattern, escape="\\"),
                Place.city.ilike(pattern, escape="\\"),
                Place.country.ilike(pattern, escape="\\"),
            )
        )
    total = session.scalar(select(func.count()).select_from(Place).where(*conditions)) or 0
    rows = session.execute(
        select(Place, func.count(LogicalPhotoLocation.id))
        .outerjoin(LogicalPhotoLocation, LogicalPhotoLocation.place_id == Place.id)
        .where(*conditions)
        .group_by(Place.id)
        .order_by(Place.name, Place.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    pages = (total + page_size - 1) // page_size
    return [PlaceUsage(place=place, photo_count=count) for place, count in rows], total, pages

# ---------------------------------------------------------------------------
# Clearing and unconfirming (Task 20)
# ---------------------------------------------------------------------------


def clear_location(session: Session, logical_photo_id: int) -> bool:
    """Explicit user decision that this Logical Photo has no location."""
    if session.get(LogicalPhoto, logical_photo_id) is None:
        raise ValueError(f"Logical Photo 不存在: {logical_photo_id}")
    changed = False
    existing = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == logical_photo_id
        )
    )
    if existing is not None:
        session.delete(existing)
        changed = True
    marker = get_clear_marker(session, logical_photo_id)
    if marker is None:
        session.add(LogicalPhotoLocationClear(logical_photo_id=logical_photo_id))
        changed = True
    session.flush()
    return changed


def unconfirm_location(
    session: Session, logical_photo_id: int
) -> Optional[LogicalPhotoLocation]:
    """Turn a user-confirmed automatic suggestion back into an automatic one."""
    if session.get(LogicalPhoto, logical_photo_id) is None:
        raise ValueError(f"Logical Photo 不存在: {logical_photo_id}")
    existing = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == logical_photo_id
        )
    )
    if existing is None:
        return None
    if existing.manual_override or existing.source == "manual":
        raise ManualLocationUnconfirmError(
            "手工地点不能取消确认；请使用清除或重新指定地点"
        )
    if existing.confirmed:
        existing.confirmed = False
        session.flush()
    return existing


# ---------------------------------------------------------------------------
# Place detail and editing (Task 20)
# ---------------------------------------------------------------------------

PLACE_EDITABLE_FIELDS = (
    "name",
    "country",
    "region",
    "city",
    "district",
    "latitude",
    "longitude",
)


def get_place_usage(session: Session, place_id: int) -> Optional[PlaceUsage]:
    place = session.get(Place, place_id)
    if place is None:
        return None
    photo_count = (
        session.scalar(
            select(func.count())
            .select_from(LogicalPhotoLocation)
            .where(LogicalPhotoLocation.place_id == place_id)
        )
        or 0
    )
    return PlaceUsage(place=place, photo_count=photo_count)


@dataclass(frozen=True)
class PlaceCoverEntry:
    logical_photo_id: int
    thumbnail_url: str


def place_covers(
    session: Session, place_ids: list, *, limit: int = 3
) -> dict:
    """Up to limit photo covers per Place, in the shared display order.

    Covers are assigned Logical Photos (any assignment source) whose
    representative photo has a cached thumbnail, ordered capture_time DESC
    (NULL last) then Logical Photo id DESC. Values keep the derived thumbnail
    URL so list, detail and map responses stay identical.
    """
    unique_ids = sorted({int(place_id) for place_id in place_ids})
    if not unique_ids:
        return {}
    covers: dict = {}
    memory_rows = session.execute(
        select(PlaceMemory.place_id, PlaceMemory.cover_logical_photo_id)
        .where(
            PlaceMemory.place_id.in_(unique_ids),
            PlaceMemory.cover_logical_photo_id.is_not(None),
        )
    ).all()
    memory_ids = [logical_id for _place_id, logical_id in memory_rows if logical_id is not None]
    memory_photos: dict = {}
    if memory_ids:
        for logical_id, photo_id, thumbnail_path in session.execute(
            select(LogicalPhoto.id, Photo.id, Photo.thumbnail_path)
            .join(Photo, Photo.id == LogicalPhoto.representative_photo_id)
            .where(LogicalPhoto.id.in_(memory_ids), Photo.thumbnail_path.is_not(None))
        ).all():
            if thumbnail_path:
                memory_photos[logical_id] = (photo_id, thumbnail_path)
    for place_id, logical_id in memory_rows:
        if logical_id is None or logical_id not in memory_photos:
            continue
        if len(covers.setdefault(place_id, [])) >= limit:
            continue
        photo_id, _thumbnail_path = memory_photos[logical_id]
        covers[place_id].append(
            PlaceCoverEntry(
                logical_photo_id=logical_id,
                thumbnail_url=f"/api/photos/{photo_id}/thumbnail",
            )
        )
    rows = session.execute(
        select(
            LogicalPhotoLocation.place_id,
            LogicalPhoto.id,
            Photo.id,
            Photo.thumbnail_path,
        )
        .join(LogicalPhoto, LogicalPhoto.id == LogicalPhotoLocation.logical_photo_id)
        .join(Photo, Photo.id == LogicalPhoto.representative_photo_id)
        .where(
            LogicalPhotoLocation.place_id.in_(unique_ids),
            Photo.thumbnail_path.is_not(None),
        )
        .order_by(
            LogicalPhotoLocation.place_id,
            Photo.capture_time.is_(None),
            Photo.capture_time.desc(),
            LogicalPhoto.id.desc(),
        )
    )
    for place_id, logical_photo_id, photo_id, thumbnail_path in rows:
        bucket = covers.setdefault(place_id, [])
        if len(bucket) >= limit or not thumbnail_path:
            continue
        if any(entry.logical_photo_id == logical_photo_id for entry in bucket):
            continue
        bucket.append(
            PlaceCoverEntry(
                logical_photo_id=logical_photo_id,
                thumbnail_url=f"/api/photos/{photo_id}/thumbnail",
            )
        )
    return covers


def update_place_fields(session: Session, place: Place, changes: dict) -> Place:
    unknown = set(changes) - set(PLACE_EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"不支持编辑的字段: {sorted(unknown)}")
    if "name" in changes:
        name = changes["name"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name 不能为空")
        place.name = name.strip()
    for field in ("country", "region", "city", "district"):
        if field in changes:
            value = changes[field]
            if isinstance(value, str):
                value = value.strip() or None
            setattr(place, field, value)
    for field in ("latitude", "longitude"):
        if field in changes:
            setattr(place, field, changes[field])
    session.flush()
    return place


# ---------------------------------------------------------------------------
# Batch clear and unconfirm (Task 21)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BatchClearResult:
    cleared: int
    unchanged: int


@dataclass(frozen=True)
class BatchUnconfirmResult:
    unconfirmed: int
    unchanged: int
    skipped_manual: int
    skipped_no_assignment: int


def clear_location_batch(
    session: Session, logical_photo_ids: list
) -> BatchClearResult:
    """Clear many locations atomically with the single-request semantics.

    Every id is validated before the first write, then each photo gets the
    same treatment as DELETE /api/logical-photos/{id}/location: remove the
    assignment (if any) and make sure the clear marker exists.
    """
    unique_ids = _validate_batch_logical_photo_ids(session, logical_photo_ids)
    cleared = 0
    unchanged = 0
    for logical_photo_id in unique_ids:
        if clear_location(session, logical_photo_id):
            cleared += 1
        else:
            unchanged += 1
    return BatchClearResult(cleared=cleared, unchanged=unchanged)


def unconfirm_location_batch(
    session: Session, logical_photo_ids: list
) -> BatchUnconfirmResult:
    """Unconfirm automatic suggestions atomically, never touching manual rows.

    Manual rows (source manual or manual_override set) are skipped instead of
    raising; photos without an assignment are reported separately. Clear
    markers are not created and place/source/confidence stay unchanged.
    """
    unique_ids = _validate_batch_logical_photo_ids(session, logical_photo_ids)
    unconfirmed = 0
    unchanged = 0
    skipped_manual = 0
    skipped_no_assignment = 0
    for logical_photo_id in unique_ids:
        existing = session.scalar(
            select(LogicalPhotoLocation).where(
                LogicalPhotoLocation.logical_photo_id == logical_photo_id
            )
        )
        if existing is None:
            skipped_no_assignment += 1
        elif existing.manual_override or existing.source == "manual":
            skipped_manual += 1
        elif existing.confirmed:
            existing.confirmed = False
            unconfirmed += 1
        else:
            unchanged += 1
    session.flush()
    return BatchUnconfirmResult(
        unconfirmed=unconfirmed,
        unchanged=unchanged,
        skipped_manual=skipped_manual,
        skipped_no_assignment=skipped_no_assignment,
    )
