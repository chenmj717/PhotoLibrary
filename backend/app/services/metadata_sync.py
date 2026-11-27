"""Logical-photo metadata sharing, RAW backfill and RAW/JPG merge helpers.

The merge/backfill functions are script-friendly: they accept a session and an
apply flag so dry-run previews and tests never write unless requested. Source
photo files are never touched.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.orm import Session

from app.models.album import Album, AlbumPhoto
from app.models.auto_tagging import AutoTagProcessed, PhotoTagSuggestion
from app.models.embedding import PhotoEmbedding
from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.models.place import LogicalPhotoLocation, LogicalPhotoLocationClear
from app.models.tag import LogicalPhotoTag
from app.models.trip import Trip, TripPhoto
from app.services.exif_reader import MetadataStatus, read_metadata
from app.services.logical_grouping import (
    NAME_PAIR_CONFIDENCE,
    NAME_PAIR_METHOD,
    PAIR_METHOD,
    _directory_and_stem,
    _first_match_conflict,
)
from app.services.media_types import MediaType, classify_media


logger = logging.getLogger(__name__)

MEMBER_METADATA_FIELDS = (
    "capture_time",
    "latitude",
    "longitude",
    "width",
    "height",
    "orientation",
    "camera_make",
    "camera_model",
    "lens_model",
    "focal_length",
    "aperture",
    "shutter_speed",
    "iso",
)


@dataclass
class MemberMetadataSyncResult:
    multi_member_groups: int = 0
    photos_updated: int = 0
    fields_filled: int = 0


@dataclass
class RawMetadataRefreshResult:
    candidates: int = 0
    updated: int = 0
    missing_files: int = 0
    errors: int = 0
    fields_updated: int = 0


@dataclass
class RawMergeResult:
    candidates: int = 0
    merged: int = 0
    skipped: int = 0
    errors: int = 0


def sync_logical_member_metadata(
    session: Session,
) -> MemberMetadataSyncResult:
    """Fill missing member metadata from another member of the same group.

    Non-null values are never overwritten; conflicting values are preserved on
    each member. Time and GPS are the primary targets, but the other EXIF fields
    are trivial to share and make detail views consistent too.
    """
    columns = [getattr(Photo, field) for field in MEMBER_METADATA_FIELDS]
    rows = session.execute(
        select(
            LogicalPhotoMember.logical_photo_id,
            Photo.id,
            *columns,
        )
        .join(Photo, Photo.id == LogicalPhotoMember.photo_id)
        .order_by(LogicalPhotoMember.logical_photo_id, Photo.id)
    ).all()

    grouped = defaultdict(list)
    for row in rows:
        grouped[row[0]].append(row)

    changes: dict = {}
    fields_filled = 0
    multi_member_groups = 0
    for member_rows in grouped.values():
        if len(member_rows) < 2:
            continue
        multi_member_groups += 1
        for field_index, field in enumerate(MEMBER_METADATA_FIELDS, start=2):
            source = None
            for row in member_rows:
                if row[field_index] is not None:
                    source = row[field_index]
                    break
            if source is None:
                continue
            for row in member_rows:
                if row[field_index] is not None:
                    continue
                photo_changes = changes.setdefault(row[1], {})
                photo_changes[field] = source
                fields_filled += 1

    if changes:
        for photo_id, values in changes.items():
            session.execute(
                update(Photo).where(Photo.id == photo_id).values(**values)
            )
        session.commit()
    return MemberMetadataSyncResult(
        multi_member_groups=multi_member_groups,
        photos_updated=len(changes),
        fields_filled=fields_filled,
    )


RAW_EXTENSIONS = frozenset(
    {".nef", ".nrw", ".arw", ".cr2", ".cr3", ".raf", ".dng", ".orf", ".rw2"}
)


def refresh_raw_photo_metadata(
    session: Session, *, apply: bool = False
) -> RawMetadataRefreshResult:
    """Re-read EXIF for RAW photos missing capture time or GPS.

    Only missing fields are filled, source files must exist, and per-file
    failures are counted without stopping the batch.
    """
    result = RawMetadataRefreshResult()
    statement = (
        select(Photo)
        .where(func.lower(Photo.extension).in_(tuple(RAW_EXTENSIONS)))
        .where(
            or_(
                Photo.capture_time.is_(None),
                Photo.latitude.is_(None),
                Photo.longitude.is_(None),
            )
        )
        .order_by(Photo.id)
    )
    photos = list(session.scalars(statement))
    result.candidates = len(photos)
    for photo in photos:
        path = Path(photo.file_path)
        if not path.is_file():
            result.missing_files += 1
            continue
        metadata = read_metadata(path)
        if metadata.metadata_status != MetadataStatus.SUCCESS:
            result.errors += 1
            continue
        filled = 0
        for field in MEMBER_METADATA_FIELDS:
            if getattr(photo, field) is not None:
                continue
            value = getattr(metadata, field)
            if value is None:
                continue
            if apply:
                setattr(photo, field, value)
            filled += 1
        if filled:
            result.updated += 1
            result.fields_updated += filled
    if apply and result.updated:
        session.commit()
    elif not apply:
        session.rollback()
    return result


def _singleton_logicals(session: Session) -> dict:
    """Map logical_photo_id -> single Photo for singleton groups."""
    rows = session.execute(
        select(LogicalPhotoMember.logical_photo_id, Photo)
        .join(Photo, Photo.id == LogicalPhotoMember.photo_id)
        .order_by(LogicalPhotoMember.logical_photo_id)
    ).all()
    grouped = defaultdict(list)
    for logical_photo_id, photo in rows:
        grouped[logical_photo_id].append(photo)
    return {
        logical_photo_id: photos[0]
        for logical_photo_id, photos in grouped.items()
        if len(photos) == 1
    }


def find_raw_standard_name_pairs(session: Session) -> list:
    """Singleton (standard logical, raw logical, photos) pairs by dir+stem."""
    buckets = defaultdict(list)
    for logical_photo_id, photo in _singleton_logicals(session).items():
        media_type = classify_media(photo.file_path)
        if media_type not in (MediaType.RAW_IMAGE, MediaType.STANDARD_IMAGE):
            continue
        buckets[_directory_and_stem(photo.file_path)].append(
            (media_type, logical_photo_id, photo)
        )
    pairs = []
    for entries in buckets.values():
        raws = [entry for entry in entries if entry[0] == MediaType.RAW_IMAGE]
        standards = [
            entry for entry in entries if entry[0] == MediaType.STANDARD_IMAGE
        ]
        if len(raws) == 1 and len(standards) == 1:
            pairs.append(
                (
                    standards[0][1],
                    raws[0][1],
                    standards[0][2],
                    raws[0][2],
                )
            )
    return pairs


def _merge_pair(
    session: Session,
    target_id: int,
    source_id: int,
    target_photo: Photo,
    raw_photo: Photo,
) -> None:
    target_group = session.get(LogicalPhoto, target_id)
    source_group = session.get(LogicalPhoto, source_id)
    target_member = session.scalar(
        select(LogicalPhotoMember).where(
            LogicalPhotoMember.logical_photo_id == target_id
        )
    )
    raw_member = session.scalar(
        select(LogicalPhotoMember).where(
            LogicalPhotoMember.logical_photo_id == source_id
        )
    )
    if (
        target_group is None
        or source_group is None
        or target_member is None
        or raw_member is None
    ):
        raise RuntimeError("RAW/standard merge target changed mid-run")

    raw_member.logical_photo_id = target_id
    raw_member.role = "raw_original"
    target_member.role = "standard_image"
    exact = _first_match_conflict(raw_photo, target_photo) is None
    method = PAIR_METHOD if exact else NAME_PAIR_METHOD
    confidence = 1.0 if exact else NAME_PAIR_CONFIDENCE
    raw_member.match_method = method
    raw_member.confidence = confidence
    target_member.match_method = method
    target_member.confidence = confidence
    target_group.grouping_method = method

    source_location = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == source_id
        )
    )
    target_location = session.scalar(
        select(LogicalPhotoLocation).where(
            LogicalPhotoLocation.logical_photo_id == target_id
        )
    )
    if source_location is not None:
        if target_location is None:
            source_location.logical_photo_id = target_id
        else:
            session.delete(source_location)

    source_clear = session.scalar(
        select(LogicalPhotoLocationClear).where(
            LogicalPhotoLocationClear.logical_photo_id == source_id
        )
    )
    target_clear = session.scalar(
        select(LogicalPhotoLocationClear).where(
            LogicalPhotoLocationClear.logical_photo_id == target_id
        )
    )
    if source_clear is not None:
        if target_clear is None:
            source_clear.logical_photo_id = target_id
        else:
            session.delete(source_clear)

    for link in list(
        session.scalars(
            select(LogicalPhotoTag).where(
                LogicalPhotoTag.logical_photo_id == source_id
            )
        )
    ):
        exists = session.get(LogicalPhotoTag, (target_id, link.tag_id))
        if exists is None:
            session.add(
                LogicalPhotoTag(logical_photo_id=target_id, tag_id=link.tag_id)
            )
        session.delete(link)

    for link in list(
        session.scalars(
            select(AlbumPhoto).where(AlbumPhoto.logical_photo_id == source_id)
        )
    ):
        exists = session.scalar(
            select(AlbumPhoto.id).where(
                AlbumPhoto.album_id == link.album_id,
                AlbumPhoto.logical_photo_id == target_id,
            )
        )
        if exists is None:
            session.add(
                AlbumPhoto(
                    album_id=link.album_id, logical_photo_id=target_id
                )
            )
        session.delete(link)
    for link in list(
        session.scalars(
            select(TripPhoto).where(TripPhoto.logical_photo_id == source_id)
        )
    ):
        exists = session.scalar(
            select(TripPhoto.id).where(
                TripPhoto.trip_id == link.trip_id,
                TripPhoto.logical_photo_id == target_id,
            )
        )
        if exists is None:
            session.add(
                TripPhoto(trip_id=link.trip_id, logical_photo_id=target_id)
            )
        session.delete(link)

    session.execute(
        update(Album)
        .where(Album.cover_logical_photo_id == source_id)
        .values(cover_logical_photo_id=target_id)
    )
    session.execute(
        update(Trip)
        .where(Trip.cover_logical_photo_id == source_id)
        .values(cover_logical_photo_id=target_id)
    )

    for model in (PhotoTagSuggestion, AutoTagProcessed, PhotoEmbedding):
        session.execute(
            delete(model).where(model.logical_photo_id == source_id)
        )
    session.execute(
        delete(LogicalPhotoMember).where(
            LogicalPhotoMember.logical_photo_id == source_id
        )
    )
    session.delete(source_group)


def merge_raw_standard_name_pairs(
    session: Session, *, apply: bool = False
) -> RawMergeResult:
    """Merge same-stem singleton RAW + standard groups into the standard group."""
    pairs = find_raw_standard_name_pairs(session)
    result = RawMergeResult(candidates=len(pairs))
    if not apply:
        return result
    for target_id, source_id, target_photo, raw_photo in pairs:
        try:
            _merge_pair(
                session, target_id, source_id, target_photo, raw_photo
            )
            session.commit()
            result.merged += 1
        except Exception as error:  # noqa: BLE001 - one bad pair must not stop
            session.rollback()
            result.errors += 1
            logger.warning(
                "合并 RAW/标准照片失败 %s/%s: %s",
                target_id,
                source_id,
                error,
            )
    return result


def foreign_key_violations(session: Session) -> list:
    """SQLite foreign_key_check rows; empty when the database is consistent."""
    return session.execute(text("PRAGMA foreign_key_check")).all()
