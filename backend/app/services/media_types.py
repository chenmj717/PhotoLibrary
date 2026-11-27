"""Extension-based classification of physical media assets."""

from enum import Enum
from pathlib import Path
from typing import Union


class MediaType(str, Enum):
    STANDARD_IMAGE = "STANDARD_IMAGE"
    RAW_IMAGE = "RAW_IMAGE"
    SIDECAR = "SIDECAR"
    EDITED_MEDIA = "EDITED_MEDIA"
    VIDEO = "VIDEO"
    OTHER = "OTHER"


STANDARD_IMAGE_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".heic", ".heif"}
)
RAW_IMAGE_EXTENSIONS = frozenset(
    {".nef", ".nrw", ".arw", ".cr2", ".cr3", ".raf", ".dng", ".orf", ".rw2"}
)
SIDECAR_EXTENSIONS = frozenset({".xmp", ".acr"})
EDITED_MEDIA_EXTENSIONS = frozenset({".psd", ".psb", ".tif", ".tiff"})
VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
)
OTHER_IMAGE_CANDIDATE_EXTENSIONS = frozenset(
    {".bmp", ".gif", ".heic", ".heif", ".webp"}
) | EDITED_MEDIA_EXTENSIONS


def classify_media(path: Union[str, Path]) -> MediaType:
    """Classify a file by suffix only; this never opens the file."""
    extension = Path(path).suffix.casefold()
    if extension in STANDARD_IMAGE_EXTENSIONS:
        return MediaType.STANDARD_IMAGE
    if extension in RAW_IMAGE_EXTENSIONS:
        return MediaType.RAW_IMAGE
    if extension in SIDECAR_EXTENSIONS:
        return MediaType.SIDECAR
    if extension in EDITED_MEDIA_EXTENSIONS:
        return MediaType.EDITED_MEDIA
    if extension in VIDEO_EXTENSIONS:
        return MediaType.VIDEO
    return MediaType.OTHER