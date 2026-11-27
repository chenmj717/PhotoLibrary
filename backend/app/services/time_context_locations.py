"""Suggest places for GPS-less Logical Photos by temporal proximity.

Conservative, fully offline heuristic:

- Anchors are located Logical Photos whose place was not itself inferred from
  time context, so one run can never cascade.
- Targets are unlocated Logical Photos that have a capture time and no raw
  EXIF GPS (GPS photos belong to the reverse-geocoding pipeline).
- The nearest located photo before and after within the window decide. Same
  place on both sides gives a stronger suggestion; two different places are
  treated as ambiguous and skipped.
"""

import bisect
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.models.place import (
    LogicalPhotoLocation,
    LogicalPhotoLocationClear,
    Place,
)
from app.services.location_assignments import (
    LocationIntegrityError,
    get_clear_marker,
    is_user_decision,
    raw_gps,
    save_auto_location,
)

TIME_CONTEXT_SOURCE = "time_context"
DEFAULT_WINDOW_MINUTES = 30
MIN_CONFIDENCE = 0.35
MAX_CONFIDENCE = 0.90


@dataclass(frozen=True)
class TimeContextAnchor:
    logical_photo_id: int
    capture_time: datetime
    place_id: int
    place_name: str


@dataclass(frozen=True)
class TimeContextSuggestion:
    logical_photo_id: int
    capture_time: datetime
    place_id: int
    place_name: str
    confidence: float
    nearest_seconds: int
    anchors_before: int
    anchors_after: int


@dataclass(frozen=True)
class TimeContextAnalysis:
    logical_photos: int
    targets_without_location: int
    located_anchors: int
    suggestions: List[TimeContextSuggestion]
    ambiguous: int
    no_anchor_in_window: int
    ignored_with_gps: int
    ignored_without_capture_time: int


@dataclass(frozen=True)
class TimeContextErrorDetail:
    logical_photo_id: int
    message: str
    error_type: str = "error"


@dataclass
class TimeContextApplyResult:
    suggestions: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    protected: int = 0
    skipped: int = 0
    errors: List[TimeContextErrorDetail] = field(default_factory=list)

    @property
    def applied(self) -> int:
        return self.created + self.updated + self.unchanged


def _confidence(
    distance_seconds: float, window_seconds: float, *, two_sided: bool
) -> float:
    ratio = max(0.0, 1.0 - distance_seconds / window_seconds)
    confidence = MIN_CONFIDENCE + 0.35 * ratio
    if two_sided:
        confidence += 0.15
    return round(min(confidence, MAX_CONFIDENCE), 2)


def _load_snapshot(session: Session):
    rows = session.execute(
        select(LogicalPhoto.id, Photo.capture_time).outerjoin(
            Photo, Photo.id == LogicalPhoto.representative_photo_id
        )
    ).all()
    assignments = {
        assignment.logical_photo_id: assignment
        for assignment in session.scalars(select(LogicalPhotoLocation))
    }
    places = {place.id: place for place in session.scalars(select(Place))}
    gps_ids = set(
        session.scalars(
            select(LogicalPhotoMember.logical_photo_id)
            .join(Photo, Photo.id == LogicalPhotoMember.photo_id)
            .where(Photo.latitude.is_not(None), Photo.longitude.is_not(None))
        )
    )
    return rows, assignments, places, gps_ids


def analyze_time_context_suggestions(
    session: Session, *, window_minutes: int = DEFAULT_WINDOW_MINUTES
) -> TimeContextAnalysis:
    """Read-only plan for time-context suggestions."""
    if window_minutes <= 0:
        raise ValueError(f"window_minutes 必须大于 0: {window_minutes!r}")
    window_seconds = float(window_minutes) * 60.0
    rows, assignments, places, gps_ids = _load_snapshot(session)
    cleared_ids = set(
        session.scalars(select(LogicalPhotoLocationClear.logical_photo_id))
    )

    anchors: List[TimeContextAnchor] = []
    targets: List[Tuple[int, datetime]] = []
    ignored_with_gps = 0
    ignored_without_capture_time = 0
    logical_photos = 0

    for logical_photo_id, capture_time in rows:
        logical_photos += 1
        if capture_time is None:
            ignored_without_capture_time += 1
            continue
        if logical_photo_id in cleared_ids:
            # The user explicitly cleared this photo; never suggest it again.
            continue
        assignment = assignments.get(logical_photo_id)
        if assignment is not None:
            if assignment.source == TIME_CONTEXT_SOURCE and not is_user_decision(
                assignment
            ):
                continue
            place = places.get(assignment.place_id)
            if place is not None:
                anchors.append(
                    TimeContextAnchor(
                        logical_photo_id=logical_photo_id,
                        capture_time=capture_time,
                        place_id=place.id,
                        place_name=place.name,
                    )
                )
            continue
        if logical_photo_id in gps_ids:
            ignored_with_gps += 1
            continue
        targets.append((logical_photo_id, capture_time))

    anchors.sort(key=lambda anchor: anchor.capture_time)
    anchor_times = [anchor.capture_time for anchor in anchors]

    suggestions: List[TimeContextSuggestion] = []
    ambiguous = 0
    no_anchor_in_window = 0

    for logical_photo_id, capture_time in targets:
        # Strictly earlier / strictly later: an anchor with the exact same
        # capture time is not used as evidence.
        before_index = bisect.bisect_left(anchor_times, capture_time) - 1
        after_index = bisect.bisect_right(anchor_times, capture_time)
        before = None
        if before_index >= 0:
            anchor = anchors[before_index]
            delta = (capture_time - anchor.capture_time).total_seconds()
            if delta <= window_seconds:
                before = (anchor, delta)
        after = None
        if after_index < len(anchors):
            anchor = anchors[after_index]
            delta = (anchor.capture_time - capture_time).total_seconds()
            if delta <= window_seconds:
                after = (anchor, delta)

        if before is not None and after is not None:
            if before[0].place_id != after[0].place_id:
                ambiguous += 1
                continue
            nearest = min(before[1], after[1])
            suggestions.append(
                TimeContextSuggestion(
                    logical_photo_id=logical_photo_id,
                    capture_time=capture_time,
                    place_id=before[0].place_id,
                    place_name=before[0].place_name,
                    confidence=_confidence(
                        nearest, window_seconds, two_sided=True
                    ),
                    nearest_seconds=int(round(nearest)),
                    anchors_before=1,
                    anchors_after=1,
                )
            )
        elif before is not None or after is not None:
            anchor, delta = before if before is not None else after
            suggestions.append(
                TimeContextSuggestion(
                    logical_photo_id=logical_photo_id,
                    capture_time=capture_time,
                    place_id=anchor.place_id,
                    place_name=anchor.place_name,
                    confidence=_confidence(
                        delta, window_seconds, two_sided=False
                    ),
                    nearest_seconds=int(round(delta)),
                    anchors_before=1 if before is not None else 0,
                    anchors_after=1 if after is not None else 0,
                )
            )
        else:
            no_anchor_in_window += 1

    return TimeContextAnalysis(
        logical_photos=logical_photos,
        targets_without_location=len(targets),
        located_anchors=len(anchors),
        suggestions=suggestions,
        ambiguous=ambiguous,
        no_anchor_in_window=no_anchor_in_window,
        ignored_with_gps=ignored_with_gps,
        ignored_without_capture_time=ignored_without_capture_time,
    )


def apply_time_context_suggestions(
    session: Session,
    analysis: TimeContextAnalysis,
    *,
    limit: Optional[int] = None,
) -> TimeContextApplyResult:
    """Write the planned suggestions through the guarded automatic path."""
    if limit is not None and limit < 1:
        raise ValueError(f"limit 必须大于 0: {limit!r}")
    result = TimeContextApplyResult(suggestions=len(analysis.suggestions))
    applied = 0
    for suggestion in analysis.suggestions:
        if limit is not None and applied >= limit:
            break
        applied += 1
        try:
            if get_clear_marker(session, suggestion.logical_photo_id) is not None:
                result.skipped += 1
                continue
            existing = session.scalar(
                select(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.logical_photo_id
                    == suggestion.logical_photo_id
                )
            )
            if existing is not None and is_user_decision(existing):
                result.protected += 1
                continue
            if existing is not None and existing.source != TIME_CONTEXT_SOURCE:
                # A stronger automatic source appeared after the analysis.
                result.skipped += 1
                continue
            if raw_gps(session, suggestion.logical_photo_id) is not None:
                # The photo gained original GPS after the analysis.
                result.skipped += 1
                continue
            place = session.get(Place, suggestion.place_id)
            if place is None:
                raise LocationIntegrityError(
                    f"Place 不存在: {suggestion.place_id}"
                )
            outcome = save_auto_location(
                session,
                suggestion.logical_photo_id,
                place,
                source=TIME_CONTEXT_SOURCE,
                confidence=suggestion.confidence,
            )
            if outcome.status == "protected":
                session.rollback()
                result.protected += 1
                continue
            session.commit()
        except Exception as error:  # noqa: BLE001 - isolate one photo, record, continue
            session.rollback()
            result.errors.append(
                TimeContextErrorDetail(
                    logical_photo_id=suggestion.logical_photo_id,
                    message=str(error),
                    error_type=type(error).__name__,
                )
            )
            continue
        if outcome.status == "created":
            result.created += 1
        elif outcome.status == "updated":
            result.updated += 1
        elif outcome.status == "unchanged":
            result.unchanged += 1
    return result