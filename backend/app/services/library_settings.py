"""Persist and validate the configured Library Root folder."""

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import PROJECT_ROOT
from app.models.app_settings import AppSetting
from app.models.photo import Photo


logger = logging.getLogger(__name__)

LIBRARY_ROOT_KEY = "library_root"
DATA_DIR_MESSAGE = "不能使用 PhotoLibrary 数据目录作为图库文件夹"


@dataclass(frozen=True)
class LibraryRootInfo:
    library_root: Optional[Path]
    exists: bool
    is_directory: bool
    photo_count: int


@dataclass(frozen=True)
class SetLibraryRootResult:
    old_root: Optional[Path]
    new_root: Path
    remapped: int
    exists: bool
    is_directory: bool


def _data_directory() -> Path:
    return (Path(PROJECT_ROOT) / "data").resolve()


def _is_data_directory(path: Path) -> bool:
    data_directory = os.path.normcase(str(_data_directory()))
    candidate = os.path.normcase(str(path))
    return candidate == data_directory or candidate.startswith(
        data_directory + os.sep
    )


def normalize_library_root(raw: str) -> Path:
    """Resolve and validate a user supplied Library Root folder."""
    text = str(raw or "").strip()
    if not text:
        raise ValueError("图库文件夹不能为空")
    try:
        resolved = Path(text).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError(f"图库文件夹路径无效: {error}") from error
    if _is_data_directory(resolved):
        raise ValueError(DATA_DIR_MESSAGE)
    if not resolved.exists():
        raise ValueError("图库文件夹不存在")
    if not resolved.is_dir():
        raise ValueError("图库文件夹不是目录")
    return resolved


def get_library_root(session: Session) -> Optional[Path]:
    """The configured Library Root, or None when it has not been set."""
    setting = session.scalar(
        select(AppSetting).where(AppSetting.key == LIBRARY_ROOT_KEY)
    )
    if setting is None:
        return None
    text = (setting.value or "").strip()
    if not text:
        return None
    try:
        return Path(text).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        logger.warning("配置的图库文件夹路径无效: %r", setting.value)
        return None


def count_photos_under_root(
    session: Session, root: Optional[Path]
) -> int:
    """Photos whose file_path is located inside the Library Root."""
    if root is None:
        return 0
    normalized_root = os.path.normcase(str(root))
    count = 0
    for file_path in session.scalars(select(Photo.file_path)):
        candidate = os.path.normcase(os.path.abspath(str(file_path)))
        if candidate == normalized_root or candidate.startswith(
            normalized_root + os.sep
        ):
            count += 1
    return count


def describe_library_root(session: Session) -> LibraryRootInfo:
    root = get_library_root(session)
    return LibraryRootInfo(
        library_root=root,
        exists=root.exists() if root is not None else False,
        is_directory=root.is_dir() if root is not None else False,
        photo_count=count_photos_under_root(session, root),
    )


def _remap_file_path(
    file_path: str, old_root: Path, new_root: Path
) -> Optional[str]:
    """Rewrite the old root prefix, comparing case-insensitively on Windows."""
    file_text = str(file_path)
    old_text = str(old_root)
    normalized_file = os.path.normcase(file_text)
    normalized_old = os.path.normcase(old_text)
    if normalized_file == normalized_old:
        return str(new_root)
    if not normalized_file.startswith(normalized_old + os.sep):
        return None
    suffix = file_text[len(old_text):]
    if suffix and suffix[0] not in ("\\", "/"):
        return None
    return str(new_root) + suffix


def _store_library_root(session: Session, root: Path) -> None:
    setting = session.get(AppSetting, LIBRARY_ROOT_KEY)
    value = str(root)
    if setting is None:
        session.add(AppSetting(key=LIBRARY_ROOT_KEY, value=value))
    else:
        setting.value = value


def set_library_root(
    session: Session, path: str, remap_existing: bool = False
) -> SetLibraryRootResult:
    """Validate and persist the Library Root, optionally remapping photos."""
    new_root = normalize_library_root(path)
    old_root = get_library_root(session)
    remapped = 0
    if (
        remap_existing
        and old_root is not None
        and os.path.normcase(str(old_root)) != os.path.normcase(str(new_root))
    ):
        for photo in session.scalars(select(Photo)).all():
            new_path = _remap_file_path(photo.file_path, old_root, new_root)
            if new_path is None:
                continue
            photo.file_path = new_path
            # The thumbnail fingerprint includes the path; the caller regenerates.
            photo.thumbnail_path = None
            remapped += 1
    _store_library_root(session, new_root)
    session.commit()
    return SetLibraryRootResult(
        old_root=old_root,
        new_root=new_root,
        remapped=remapped,
        exists=True,
        is_directory=True,
    )
