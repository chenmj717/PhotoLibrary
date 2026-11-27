"""Synchronize physical media assets into the Photo index."""

import logging
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.photo import Photo, utc_now
from app.services.exif_reader import MetadataStatus, read_metadata
from app.services.media_types import MediaType
from app.services.scanner import ScanError, ScannedMediaAsset, scan_library


logger = logging.getLogger(__name__)
EXIF_FIELDS = (
    "capture_time",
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
    "latitude",
    "longitude",
)


@dataclass(frozen=True)
class MetadataSyncError:
    path: str
    message: str


@dataclass
class SyncResult:
    root: Path
    scanned_files: int
    media_assets: int
    standard_images: int
    raw_images: int
    edited_media: int
    sidecars: int
    other_files: int
    scan_errors: int
    missing_deferred: bool
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    missing_marked: int = 0
    metadata_errors: int = 0
    metadata_error_details: list[MetadataSyncError] = field(default_factory=list)
    scan_error_details: list[ScanError] = field(default_factory=list)


def _within_root(file_path: str, root: Path) -> bool:
    """Check path components, so sibling prefixes cannot match the root."""
    try:
        Path(file_path).relative_to(root)
    except ValueError:
        return False
    return True


def _apply_file_fields(photo: Photo, asset: ScannedMediaAsset) -> None:
    photo.file_name = asset.file_name
    photo.extension = asset.extension
    photo.file_size = asset.file_size
    photo.file_mtime_ns = asset.file_mtime_ns


def _apply_metadata(photo: Photo, asset: ScannedMediaAsset, result: SyncResult) -> None:
    if asset.media_type not in (MediaType.STANDARD_IMAGE, MediaType.RAW_IMAGE):
        return
    try:
        metadata = read_metadata(Path(asset.file_path))
    except Exception as error:
        # The reader normally returns ERROR; this also isolates unexpected failures.
        message = f"{type(error).__name__}: {error}"
        logger.warning("EXIF read failed for %s: %s", asset.file_path, message)
        result.metadata_errors += 1
        result.metadata_error_details.append(
            MetadataSyncError(path=asset.file_path, message=message)
        )
        return

    if metadata.metadata_status == MetadataStatus.ERROR:
        result.metadata_errors += 1
        result.metadata_error_details.append(
            MetadataSyncError(
                path=asset.file_path,
                message=metadata.metadata_error or "EXIF reader returned error",
            )
        )
    elif metadata.metadata_status == MetadataStatus.SUCCESS:
        # Missing individual tags become NULL; unrelated manual location data stays intact.
        for field_name in EXIF_FIELDS:
            setattr(photo, field_name, getattr(metadata, field_name))


def sync_library(root: Path, session: Session) -> SyncResult:
    """Scan once and atomically add, update, or mark missing assets under root.

    The supplied session must have no active transaction. A scan access error
    prevents missing marks, while individual metadata errors still index assets.
    """
    scan = scan_library(root)
    result = SyncResult(
        root=scan.root,
        scanned_files=scan.total_files,
        media_assets=len(scan.media_assets),
        standard_images=scan.media_type_counts[MediaType.STANDARD_IMAGE],
        raw_images=scan.media_type_counts[MediaType.RAW_IMAGE],
        edited_media=scan.media_type_counts[MediaType.EDITED_MEDIA],
        sidecars=scan.media_type_counts[MediaType.SIDECAR],
        other_files=scan.media_type_counts[MediaType.OTHER],
        scan_errors=scan.errors,
        missing_deferred=scan.errors > 0,
        scan_error_details=list(scan.error_details),
    )
    seen_paths = {asset.file_path for asset in scan.media_assets}
    seen_at = utc_now()

    with session.begin():
        indexed = session.scalars(select(Photo)).all()
        by_path = {photo.file_path: photo for photo in indexed}

        for asset in scan.media_assets:
            photo = by_path.get(asset.file_path)
            if photo is None:
                photo = Photo(file_path=asset.file_path)
                _apply_file_fields(photo, asset)
                _apply_metadata(photo, asset, result)
                session.add(photo)
                result.new += 1
            elif photo.file_size != asset.file_size or photo.file_mtime_ns != asset.file_mtime_ns:
                _apply_file_fields(photo, asset)
                _apply_metadata(photo, asset, result)
                result.updated += 1
            else:
                result.unchanged += 1

            photo.is_missing = False
            photo.last_seen_at = seen_at

        if not result.missing_deferred:
            for photo in indexed:
                if (
                    photo.file_path not in seen_paths
                    and not photo.is_missing
                    and _within_root(photo.file_path, scan.root)
                ):
                    photo.is_missing = True
                    result.missing_marked += 1

    return result
