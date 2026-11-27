from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from stat import S_ISDIR, S_ISLNK, S_ISREG
from typing import Union

from app.services.media_types import (
    OTHER_IMAGE_CANDIDATE_EXTENSIONS,
    RAW_IMAGE_EXTENSIONS,
    STANDARD_IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    MediaType,
    classify_media,
)

# Keep Task 04 names and supported-photo counts compatible with existing callers.
SUPPORTED_EXTENSIONS = STANDARD_IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
RAW_CANDIDATE_EXTENSIONS = RAW_IMAGE_EXTENSIONS
JUNK_FILENAMES = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})


def _is_junk_file(name: str) -> bool:
    """macOS AppleDouble/resource files and OS metadata are not photos."""
    return name.startswith("._") or name in JUNK_FILENAMES


INDEXABLE_MEDIA_TYPES = frozenset(
    {
        MediaType.STANDARD_IMAGE,
        MediaType.RAW_IMAGE,
        MediaType.EDITED_MEDIA,
        MediaType.VIDEO,
    }
)


class ScanRootError(ValueError):
    """The requested scan root cannot be used as a directory."""


@dataclass(frozen=True)
class ScannedPhoto:
    file_path: str
    file_name: str
    extension: str
    file_size: int
    file_mtime_ns: int


@dataclass(frozen=True)
class ScannedMediaAsset:
    file_path: str
    file_name: str
    extension: str
    file_size: int
    file_mtime_ns: int
    media_type: MediaType


@dataclass(frozen=True)
class ScanError:
    path: str
    message: str


@dataclass
class ScanResult:
    root: Path
    photos: list[ScannedPhoto] = field(default_factory=list)
    media_assets: list[ScannedMediaAsset] = field(default_factory=list)
    total_files: int = 0
    unsupported_files: int = 0
    extension_counts: Counter[str] = field(default_factory=Counter)
    media_type_counts: Counter[MediaType] = field(default_factory=Counter)
    error_details: list[ScanError] = field(default_factory=list)

    @property
    def supported_photos(self) -> int:
        return len(self.photos)

    @property
    def errors(self) -> int:
        return len(self.error_details)


def _record_error(result: ScanResult, path: Path, error: Exception) -> None:
    result.error_details.append(
        ScanError(path=str(path), message=f"{type(error).__name__}: {error}")
    )


def scan_library(root: Union[str, Path]) -> ScanResult:
    """Discover media assets using directory entries and filesystem metadata only."""
    try:
        root_path = Path(root).expanduser().resolve(strict=False)
        root_stat = root_path.stat()
    except FileNotFoundError as error:
        raise ScanRootError(f"扫描目录不存在: {root}") from error
    except (OSError, RuntimeError) as error:
        raise ScanRootError(f"无法访问扫描目录 {root}: {error}") from error

    if not S_ISDIR(root_stat.st_mode):
        raise ScanRootError(f"扫描路径不是目录: {root_path}")

    result = ScanResult(root=root_path)
    directories = [root_path]
    visited_directories = set()

    while directories:
        directory = directories.pop()
        try:
            canonical_directory = directory.resolve(strict=False)
            if canonical_directory in visited_directories:
                continue
            if canonical_directory != root_path and root_path not in canonical_directory.parents:
                _record_error(result, directory, ValueError("目录指向扫描根目录之外，已跳过"))
                continue
            visited_directories.add(canonical_directory)

            for child in directory.iterdir():
                try:
                    entry_stat = child.lstat()
                    if S_ISLNK(entry_stat.st_mode):
                        continue
                    if S_ISDIR(entry_stat.st_mode):
                        directories.append(child)
                        continue
                    if not S_ISREG(entry_stat.st_mode):
                        continue
                    if _is_junk_file(child.name):
                        continue

                    result.total_files += 1
                    extension = child.suffix.lower()
                    media_type = classify_media(child)
                    result.extension_counts[extension] += 1
                    result.media_type_counts[media_type] += 1
                    if extension not in SUPPORTED_EXTENSIONS:
                        result.unsupported_files += 1
                    if media_type not in INDEXABLE_MEDIA_TYPES:
                        continue

                    file_stat = child.stat()
                    asset = ScannedMediaAsset(
                        file_path=str(child.resolve(strict=False)),
                        file_name=child.name,
                        extension=extension,
                        file_size=file_stat.st_size,
                        file_mtime_ns=file_stat.st_mtime_ns,
                        media_type=media_type,
                    )
                    result.media_assets.append(asset)
                    if media_type == MediaType.STANDARD_IMAGE:
                        result.photos.append(
                            ScannedPhoto(
                                file_path=asset.file_path,
                                file_name=asset.file_name,
                                extension=asset.extension,
                                file_size=asset.file_size,
                                file_mtime_ns=asset.file_mtime_ns,
                            )
                        )
                except (OSError, RuntimeError) as error:
                    _record_error(result, child, error)
        except (OSError, RuntimeError) as error:
            _record_error(result, directory, error)

    result.photos.sort(key=lambda photo: photo.file_path)
    result.media_assets.sort(key=lambda asset: asset.file_path)
    return result