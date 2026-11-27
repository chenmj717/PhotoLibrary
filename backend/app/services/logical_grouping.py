"""Conservative, database-only grouping of physical photos."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isclose, isfinite
from pathlib import PurePosixPath, PureWindowsPath

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LogicalPhoto, LogicalPhotoMember, Photo
from app.services.media_types import MediaType, classify_media


PAIR_METHOD = "raw_standard_exact"
NAME_PAIR_METHOD = "raw_standard_name"
LIVE_PHOTO_METHOD = "live_photo_exact"
SINGLETON_METHOD = "singleton"
NAME_PAIR_CONFIDENCE = 0.8

# Camera-derived floats can differ through serialization, but these tolerances
# are much smaller than a meaningful change of lens setting or shutter speed.
FLOAT_TOLERANCES = {
    "focal_length": (1e-4, 1e-3),
    "aperture": (1e-4, 1e-3),
    "shutter_speed": (5e-3, 1e-6),
}


@dataclass(frozen=True)
class MemberPlan:
    photo_id: int
    role: str
    match_method: str
    confidence: float = 1.0


@dataclass(frozen=True)
class GroupPlan:
    representative_photo_id: int
    grouping_method: str
    members: tuple[MemberPlan, ...]


@dataclass(frozen=True)
class GroupAnalysis:
    physical_assets: int
    pair_candidates: int
    strict_matches: int
    candidate_conflicts: int
    singletons: int
    expected_logical_photos: int
    conflict_reasons: dict[str, int]
    groups: tuple[GroupPlan, ...]
    live_photo_pairs: int = 0
    name_matches: int = 0


@dataclass(frozen=True)
class ApplyResult:
    logical_photos: int
    members: int
    two_member_groups: int
    singletons: int
    unchanged: bool


class ExistingGroupingConflict(RuntimeError):
    """Existing logical metadata differs from the current automatic plan."""


def _directory_and_stem(file_path: str) -> tuple[str, str]:
    windows_path = PureWindowsPath(file_path)
    if windows_path.drive or "\\" in file_path:
        return (str(windows_path.parent).casefold(), windows_path.stem.casefold())
    posix_path = PurePosixPath(file_path)
    return (str(posix_path.parent), posix_path.stem.casefold())


def _first_match_conflict(raw: Photo, standard: Photo) -> str | None:
    if raw.capture_time is None or standard.capture_time is None:
        return "missing_capture_time"
    if raw.capture_time.replace(microsecond=0) != standard.capture_time.replace(
        microsecond=0
    ):
        return "capture_time"
    if raw.camera_model and standard.camera_model and raw.camera_model != standard.camera_model:
        return "camera_model"
    if raw.iso is not None and standard.iso is not None and raw.iso != standard.iso:
        return "iso"
    for field, (relative, absolute) in FLOAT_TOLERANCES.items():
        first = getattr(raw, field)
        second = getattr(standard, field)
        if first is not None and second is not None:
            if not isfinite(first) or not isfinite(second) or not isclose(
                first, second, rel_tol=relative, abs_tol=absolute
            ):
                return field
    return None


def _singleton_role(media_type: MediaType) -> str:
    if media_type == MediaType.RAW_IMAGE:
        return "raw_original"
    if media_type == MediaType.STANDARD_IMAGE:
        return "standard_image"
    if media_type == MediaType.EDITED_MEDIA:
        return "edited_media"
    if media_type == MediaType.VIDEO:
        return "video"
    return "other_asset"


def analyze_logical_groups(session: Session) -> GroupAnalysis:
    """Return a complete plan without creating tables or writing any rows."""
    if session.new or session.dirty or session.deleted:
        raise ValueError("Analyze requires a clean, read-only session")

    photos = session.scalars(select(Photo).order_by(Photo.id)).all()
    return _build_analysis(photos)


def _build_analysis(photos: list) -> GroupAnalysis:
    """Build the conservative grouping plan for the given Photo rows."""
    photos = list(photos)
    buckets: dict[tuple[str, str], list[Photo]] = defaultdict(list)
    media_types: dict[int, MediaType] = {}
    for photo in photos:
        media_type = classify_media(photo.file_path)
        if media_type == MediaType.SIDECAR:
            raise ValueError("An indexed sidecar cannot be assigned as a Logical Photo member")
        media_types[photo.id] = media_type
        buckets[_directory_and_stem(photo.file_path)].append(photo)

    plans: list[GroupPlan] = []
    paired_ids: set[int] = set()
    pair_candidates = 0
    live_photo_pairs = 0
    name_matches = 0
    conflict_reasons: Counter[str] = Counter()
    for group in buckets.values():
        raw = [photo for photo in group if media_types[photo.id] == MediaType.RAW_IMAGE]
        standard = [
            photo for photo in group if media_types[photo.id] == MediaType.STANDARD_IMAGE
        ]
        videos = [
            photo for photo in group if media_types[photo.id] == MediaType.VIDEO
        ]
        # Apple Live Photo: exactly one standard image + one video, same stem,
        # and nothing else in the bucket. RAW/JPG pairing keeps its own branch.
        if len(group) == 2 and len(standard) == 1 and len(videos) == 1:
            plans.append(
                GroupPlan(
                    representative_photo_id=standard[0].id,
                    grouping_method=LIVE_PHOTO_METHOD,
                    members=(
                        MemberPlan(
                            standard[0].id,
                            "standard_image",
                            LIVE_PHOTO_METHOD,
                        ),
                        MemberPlan(videos[0].id, "live_video", LIVE_PHOTO_METHOD),
                    ),
                )
            )
            paired_ids.update((standard[0].id, videos[0].id))
            live_photo_pairs += 1
            continue
        if not raw or not standard:
            continue
        pair_candidates += 1
        if len(raw) != 1 or len(standard) != 1:
            conflict_reasons["ambiguous_candidates"] += 1
            continue
        conflict = _first_match_conflict(raw[0], standard[0])
        if conflict is None:
            plans.append(
                GroupPlan(
                    representative_photo_id=standard[0].id,
                    grouping_method=PAIR_METHOD,
                    members=(
                        MemberPlan(raw[0].id, "raw_original", PAIR_METHOD),
                        MemberPlan(standard[0].id, "standard_image", PAIR_METHOD),
                    ),
                )
            )
            paired_ids.update((raw[0].id, standard[0].id))
            continue
        # Metadata could not prove an exact pair, but the same directory+stem
        # with exactly one RAW and one standard image is a strong name match.
        # This keeps RAW/JPG pairs together when the RAW EXIF is unavailable.
        conflict_reasons[conflict] += 1
        plans.append(
            GroupPlan(
                representative_photo_id=standard[0].id,
                grouping_method=NAME_PAIR_METHOD,
                members=(
                    MemberPlan(
                        raw[0].id,
                        "raw_original",
                        NAME_PAIR_METHOD,
                        NAME_PAIR_CONFIDENCE,
                    ),
                    MemberPlan(
                        standard[0].id,
                        "standard_image",
                        NAME_PAIR_METHOD,
                        NAME_PAIR_CONFIDENCE,
                    ),
                ),
            )
        )
        paired_ids.update((raw[0].id, standard[0].id))
        name_matches += 1

    strict_matches = len(plans) - live_photo_pairs - name_matches
    for photo in photos:
        if photo.id not in paired_ids:
            plans.append(
                GroupPlan(
                    representative_photo_id=photo.id,
                    grouping_method=SINGLETON_METHOD,
                    members=(
                        MemberPlan(
                            photo.id, _singleton_role(media_types[photo.id]), SINGLETON_METHOD
                        ),
                    ),
                )
            )

    members = [member.photo_id for plan in plans for member in plan.members]
    if len(members) != len(photos) or len(set(members)) != len(photos):
        raise AssertionError("Grouping plan does not cover each physical Photo exactly once")
    singletons = len(photos) - 2 * (
        strict_matches + live_photo_pairs + name_matches
    )
    return GroupAnalysis(
        physical_assets=len(photos),
        pair_candidates=pair_candidates,
        strict_matches=strict_matches,
        candidate_conflicts=pair_candidates - strict_matches,
        singletons=singletons,
        expected_logical_photos=len(plans),
        conflict_reasons=dict(conflict_reasons),
        groups=tuple(plans),
        live_photo_pairs=live_photo_pairs,
        name_matches=name_matches,
    )


def _sync_member_metadata(session: Session) -> None:
    """Lazy import avoids a module cycle; sharing is best-effort by design."""
    from app.services.metadata_sync import sync_logical_member_metadata

    sync_logical_member_metadata(session)


def _signature(method: str, representative: int, members: tuple[MemberPlan, ...]) -> tuple:
    return (
        method,
        representative,
        tuple(sorted((m.photo_id, m.role, m.match_method, m.confidence) for m in members)),
    )


def apply_logical_groups(session: Session, analysis: GroupAnalysis) -> ApplyResult:
    """Apply once, or return unchanged when the exact automatic plan already exists.

    An incompatible existing plan is left untouched; there is no implicit rebuild.
    """
    if session.new or session.dirty or session.deleted:
        raise ValueError("Apply requires a clean session with no pending changes")
    planned_ids = {member.photo_id for plan in analysis.groups for member in plan.members}
    current_ids = set(session.scalars(select(Photo.id)).all())
    if current_ids != planned_ids or len(planned_ids) != analysis.physical_assets:
        raise ExistingGroupingConflict("Physical Photos changed since analysis; run dry-run again")

    existing_groups = session.scalars(select(LogicalPhoto)).all()
    existing_members = session.scalars(select(LogicalPhotoMember)).all()
    if existing_groups or existing_members:
        by_group: dict[int, list[MemberPlan]] = defaultdict(list)
        for member in existing_members:
            by_group[member.logical_photo_id].append(
                MemberPlan(member.photo_id, member.role, member.match_method, member.confidence)
            )
        if set(by_group) != {group.id for group in existing_groups}:
            raise ExistingGroupingConflict("Existing logical metadata contains an empty or orphan group")
        existing_signatures = sorted(
            _signature(
                group.grouping_method,
                group.representative_photo_id,
                tuple(by_group[group.id]),
            )
            for group in existing_groups
        )
        planned_signatures = sorted(
            _signature(plan.grouping_method, plan.representative_photo_id, plan.members)
            for plan in analysis.groups
        )
        if existing_signatures != planned_signatures:
            raise ExistingGroupingConflict(
                "Existing grouping differs from the automatic plan; no rows were changed"
            )
        _sync_member_metadata(session)
        return ApplyResult(
            logical_photos=len(existing_groups),
            members=len(existing_members),
            two_member_groups=(
                analysis.strict_matches
                + analysis.live_photo_pairs
                + analysis.name_matches
            ),
            singletons=analysis.singletons,
            unchanged=True,
        )

    try:
        for plan in analysis.groups:
            group = LogicalPhoto(
                representative_photo_id=plan.representative_photo_id,
                grouping_method=plan.grouping_method,
            )
            session.add(group)
            session.flush()
            session.add_all(
                LogicalPhotoMember(
                    logical_photo_id=group.id,
                    photo_id=member.photo_id,
                    role=member.role,
                    match_method=member.match_method,
                    confidence=member.confidence,
                )
                for member in plan.members
            )
        session.commit()
    except Exception:
        session.rollback()
        raise
    _sync_member_metadata(session)
    return ApplyResult(
        logical_photos=len(analysis.groups),
        members=analysis.physical_assets,
        two_member_groups=(
            analysis.strict_matches
            + analysis.live_photo_pairs
            + analysis.name_matches
        ),
        singletons=analysis.singletons,
        unchanged=False,
    )

# ---------------------------------------------------------------------------
# Incremental grouping (in-app imports into an existing library)
# ---------------------------------------------------------------------------


def _ungrouped_photos(session: Session) -> list:
    """Physical Photos that are not members of any existing Logical Photo."""
    photos = session.scalars(select(Photo).order_by(Photo.id)).all()
    grouped_ids = set(session.scalars(select(LogicalPhotoMember.photo_id)))
    return [photo for photo in photos if photo.id not in grouped_ids]


def analyze_incremental_groups(session: Session) -> GroupAnalysis:
    """Plan groups only for Photos not yet members of a Logical Photo.

    Existing Logical Photos and memberships are ignored and never modified, so
    this analysis can be applied to a library that already has groups.
    """
    if session.new or session.dirty or session.deleted:
        raise ValueError("Analyze requires a clean, read-only session")
    return _build_analysis(_ungrouped_photos(session))


@dataclass(frozen=True)
class IncrementalApplyResult:
    logical_photos_added: int
    members_added: int
    groups_after: int
    members_after: int


def _logical_counts(session: Session) -> tuple:
    groups = session.scalar(select(func.count()).select_from(LogicalPhoto)) or 0
    members = (
        session.scalar(select(func.count()).select_from(LogicalPhotoMember)) or 0
    )
    return groups, members


def apply_incremental_groups(session: Session) -> IncrementalApplyResult:
    """Add groups only for ungrouped Photos; existing rows stay untouched."""
    if session.new or session.dirty or session.deleted:
        raise ValueError("Apply requires a clean session with no pending changes")

    ungrouped = _ungrouped_photos(session)
    if not ungrouped:
        _sync_member_metadata(session)
        groups_after, members_after = _logical_counts(session)
        return IncrementalApplyResult(0, 0, groups_after, members_after)

    analysis = _build_analysis(ungrouped)
    planned_ids = {
        member.photo_id for plan in analysis.groups for member in plan.members
    }
    expected_ids = {photo.id for photo in ungrouped}
    if planned_ids != expected_ids or len(planned_ids) != analysis.physical_assets:
        raise AssertionError(
            "Incremental grouping plan does not cover each ungrouped Photo exactly once"
        )

    try:
        for plan in analysis.groups:
            group = LogicalPhoto(
                representative_photo_id=plan.representative_photo_id,
                grouping_method=plan.grouping_method,
            )
            session.add(group)
            session.flush()
            session.add_all(
                LogicalPhotoMember(
                    logical_photo_id=group.id,
                    photo_id=member.photo_id,
                    role=member.role,
                    match_method=member.match_method,
                    confidence=member.confidence,
                )
                for member in plan.members
            )
        session.commit()
    except Exception:
        session.rollback()
        raise

    _sync_member_metadata(session)
    groups_after, members_after = _logical_counts(session)
    return IncrementalApplyResult(
        logical_photos_added=len(analysis.groups),
        members_added=len(ungrouped),
        groups_after=groups_after,
        members_after=members_after,
    )
