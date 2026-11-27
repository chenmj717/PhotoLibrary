"""Read EXIF metadata from supported media without changing source files."""

import logging
import math
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import exifread

from app.services.media_types import MediaType, classify_media


logger = logging.getLogger(__name__)
# TIFF-based RAW formats share the same header magic and exifread parser.
TIFF_RAW_EXTENSIONS = frozenset({".nef", ".arw", ".cr2", ".dng", ".raf"})
EXIF_READABLE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"}) | TIFF_RAW_EXTENSIONS


class MetadataStatus(str, Enum):
    SUCCESS = "success"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass(frozen=True)
class PhotoMetadata:
    media_type: MediaType
    metadata_status: MetadataStatus
    metadata_error: Optional[str] = None
    capture_time: Optional[datetime] = None
    width: Optional[int] = None
    height: Optional[int] = None
    orientation: Optional[int] = None
    camera_make: Optional[str] = None
    camera_model: Optional[str] = None
    lens_model: Optional[str] = None
    focal_length: Optional[float] = None  # millimetres
    aperture: Optional[float] = None  # F-number
    shutter_speed: Optional[float] = None  # seconds
    iso: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


def _tag_value(tag: Any) -> Any:
    return getattr(tag, "values", tag)


def _first_value(tags: Mapping[str, Any], names: Sequence[str]) -> Any:
    for name in names:
        if name in tags:
            return _tag_value(tags[name])
    return None


def _single_value(value: Any) -> Any:
    value = _tag_value(value)
    if isinstance(value, (list, tuple)) and len(value) == 1:
        return value[0]
    return value


def _text(value: Any) -> Optional[str]:
    value = _single_value(value)
    if value is None:
        return None
    if isinstance(value, bytes):
        result = value.decode("utf-8", errors="replace").strip("\x00 ")
    elif isinstance(value, str):
        result = value.strip("\x00 ")
    else:
        result = str(value).strip("\x00 ")
    return result or None


def parse_exif_datetime(value: Any) -> Optional[datetime]:
    """Parse EXIF wall-clock time without assigning a timezone."""
    text = _text(value)
    if text is None:
        return None
    try:
        return datetime.strptime(text, "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def rational_to_float(value: Any) -> Optional[float]:
    """Convert ExifRead Ratio, a numeric scalar, or a simple fraction."""
    value = _single_value(value)
    if value is None or isinstance(value, bool):
        return None
    try:
        if hasattr(value, "num") and hasattr(value, "den"):
            result = float(value.num) / float(value.den)
        elif isinstance(value, tuple) and len(value) == 2:
            result = float(value[0]) / float(value[1])
        elif isinstance(value, str) and "/" in value:
            result = float(Fraction(value))
        else:
            result = float(value)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _positive_float(value: Any) -> Optional[float]:
    result = rational_to_float(value)
    return result if result is not None and result > 0 else None


def _positive_int(value: Any) -> Optional[int]:
    number = rational_to_float(value)
    if number is None or number <= 0 or not number.is_integer():
        return None
    return int(number)


def gps_dms_to_decimal(
    values: Any, reference: Any, *, max_degrees: int
) -> Optional[float]:
    """Convert EXIF degrees/minutes/seconds with N/S or E/W sign."""
    values = _tag_value(values)
    hemisphere = _text(reference)
    if not isinstance(values, (list, tuple)) or len(values) != 3 or hemisphere is None:
        return None
    hemisphere = hemisphere.upper()
    allowed = ("N", "S") if max_degrees == 90 else ("E", "W") if max_degrees == 180 else ()
    if hemisphere not in allowed:
        return None
    parts = [rational_to_float(part) for part in values]
    if any(part is None for part in parts):
        return None
    degrees, minutes, seconds = parts
    if degrees < 0 or not (0 <= minutes < 60) or not (0 <= seconds < 60):
        return None
    decimal = degrees + minutes / 60 + seconds / 3600
    if decimal > max_degrees:
        return None
    return -decimal if hemisphere in ("S", "W") else decimal


def _capture_time(tags: Mapping[str, Any]) -> Optional[datetime]:
    # DateTimeOriginal is capture time; fallbacks are weaker camera timestamps.
    for name in (
        "EXIF DateTimeOriginal",
        "Image DateTimeOriginal",
        "EXIF DateTimeDigitized",
        "Image DateTime",
    ):
        if name in tags:
            parsed = parse_exif_datetime(tags[name])
            if parsed is not None:
                return parsed
    return None


def _orientation(tags: Mapping[str, Any]) -> Optional[int]:
    value = _positive_int(_first_value(tags, ("Image Orientation", "EXIF Orientation")))
    return value if value is not None and 1 <= value <= 8 else None


def _metadata_from_tags(tags: Mapping[str, Any], media_type: MediaType) -> PhotoMetadata:
    latitude = gps_dms_to_decimal(
        _first_value(tags, ("GPS GPSLatitude",)),
        _first_value(tags, ("GPS GPSLatitudeRef",)),
        max_degrees=90,
    )
    longitude = gps_dms_to_decimal(
        _first_value(tags, ("GPS GPSLongitude",)),
        _first_value(tags, ("GPS GPSLongitudeRef",)),
        max_degrees=180,
    )
    if latitude is None or longitude is None:
        latitude = longitude = None

    return PhotoMetadata(
        media_type=media_type,
        metadata_status=MetadataStatus.SUCCESS,
        capture_time=_capture_time(tags),
        width=_positive_int(
            _first_value(tags, ("EXIF ExifImageWidth", "EXIF PixelXDimension", "Image ImageWidth"))
        ),
        height=_positive_int(
            _first_value(tags, ("EXIF ExifImageLength", "EXIF PixelYDimension", "Image ImageLength"))
        ),
        orientation=_orientation(tags),
        camera_make=_text(_first_value(tags, ("Image Make", "EXIF Make"))),
        camera_model=_text(_first_value(tags, ("Image Model", "EXIF Model"))),
        lens_model=_text(_first_value(tags, ("EXIF LensModel", "Image LensModel"))),
        focal_length=_positive_float(_first_value(tags, ("EXIF FocalLength",))),
        aperture=_positive_float(_first_value(tags, ("EXIF FNumber",))),
        shutter_speed=_positive_float(_first_value(tags, ("EXIF ExposureTime",))),
        iso=_positive_int(
            _first_value(tags, ("EXIF ISOSpeedRatings", "EXIF PhotographicSensitivity"))
        ),
        latitude=latitude,
        longitude=longitude,
    )


def _check_signature(stream: Any, extension: str) -> None:
    header = stream.read(8)
    if extension in (".jpg", ".jpeg") and not header.startswith(b"\xff\xd8\xff"):
        raise ValueError("invalid JPEG header")
    if extension in TIFF_RAW_EXTENSIONS and header[:4] not in (
        b"II*\x00",
        b"MM\x00*",
    ):
        raise ValueError("invalid TIFF-based RAW header")
    if extension == ".png" and not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG header")
    stream.seek(0)


def read_metadata(path: Path) -> PhotoMetadata:
    """Auto-select EXIF reading for JPG/PNG and TIFF-based RAW; skip others.

    Sidecars and edited media are classified without opening their contents.
    A failed file returns an error status so a caller can continue its batch.
    """
    path = Path(path)
    media_type = classify_media(path)
    extension = path.suffix.casefold()
    if extension not in EXIF_READABLE_EXTENSIONS:
        return PhotoMetadata(media_type=media_type, metadata_status=MetadataStatus.SKIPPED)

    try:
        with path.open("rb") as stream:
            _check_signature(stream, extension)
            tags = exifread.process_file(
                stream, details=False, extract_thumbnail=False, strict=True
            )
        if extension in TIFF_RAW_EXTENSIONS and not tags:
            raise ValueError("no readable TIFF-based RAW EXIF tags")
        return _metadata_from_tags(tags, media_type)
    except Exception as error:
        logger.warning("EXIF read failed for %s: %s", path, error)
        return PhotoMetadata(
            media_type=media_type,
            metadata_status=MetadataStatus.ERROR,
            metadata_error=f"{type(error).__name__}: {error}",
        )
