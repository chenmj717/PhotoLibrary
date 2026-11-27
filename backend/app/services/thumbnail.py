"""Generate independent WebP previews for indexed physical media."""

import logging
import os
import shutil
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field, replace
from enum import Enum
from hashlib import sha256
from io import BytesIO
from json import dumps
from pathlib import Path
from typing import Optional

import rawpy
from PIL import Image, ImageOps

try:  # Optional HEIC/HEIF support; thumbnails fail gracefully without it.
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except Exception:  # noqa: BLE001 - optional dependency
    HEIF_AVAILABLE = False
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import PROJECT_ROOT
from app.models.photo import Photo
from app.services.media_types import MediaType, classify_media


logger = logging.getLogger(__name__)
MAX_EDGE = 512
WEBP_QUALITY = 83


class ThumbnailStatus(str, Enum):
    GENERATED = "generated"
    SKIPPED = "skipped"
    MISSING = "missing"
    ERROR = "error"


@dataclass(frozen=True)
class ThumbnailResult:
    photo_id: Optional[int]
    source_path: str
    status: ThumbnailStatus
    thumbnail_path: Optional[str] = None
    method: Optional[str] = None
    error: Optional[str] = None


@dataclass
class ThumbnailBatchResult:
    total: int = 0
    generated: int = 0
    skipped: int = 0
    missing: int = 0
    errors: int = 0
    standard_images: int = 0
    raw_images: int = 0
    edited_media: int = 0
    videos: int = 0
    raw_embedded_jpeg: int = 0
    raw_embedded_bitmap: int = 0
    raw_postprocess: int = 0
    raw_failed: int = 0
    extension_totals: Counter[str] = field(default_factory=Counter)
    generated_by_extension: Counter[str] = field(default_factory=Counter)
    errors_by_extension: Counter[str] = field(default_factory=Counter)
    results: list[ThumbnailResult] = field(default_factory=list)


def thumbnail_fingerprint(photo: Photo) -> str:
    """Stable SHA256 of the indexed canonical path and filesystem identity."""
    payload = dumps(
        [photo.file_path, photo.file_size, photo.file_mtime_ns],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(payload).hexdigest()


def thumbnail_relative_path(photo: Photo) -> Path:
    fingerprint = thumbnail_fingerprint(photo)
    return Path("data") / "thumbnails" / fingerprint[:2] / f"{fingerprint}.webp"


def _valid_webp(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
        with Image.open(path) as image:
            if image.format != "WEBP" or max(image.size) > MAX_EDGE:
                return False
            image.verify()
        return True
    except (OSError, ValueError):
        return False


def _load_transposed_image(stream) -> Image.Image:
    with Image.open(stream) as image:
        if image.format == "JPEG":
            image.draft(image.mode, (MAX_EDGE * 2, MAX_EDGE * 2))
        image.load()
        corrected = ImageOps.exif_transpose(image)
        try:
            return corrected.copy()
        finally:
            corrected.close()


def _read_pillow_source(source: Path) -> Image.Image:
    with source.open("rb") as stream:
        return _load_transposed_image(stream)


def ffmpeg_executable() -> Optional[str]:
    """Path to a usable ffmpeg binary (bundled imageio-ffmpeg first)."""
    try:
        import imageio_ffmpeg

        executable = imageio_ffmpeg.get_ffmpeg_exe()
        if executable and Path(executable).is_file():
            return executable
    except Exception:  # noqa: BLE001 - fall back to PATH
        pass
    return shutil.which("ffmpeg")


def _read_video_source(source: Path) -> tuple[Image.Image, str]:
    """Extract a poster frame at ~1s, falling back to the first frame."""
    executable = ffmpeg_executable()
    if not executable:
        raise RuntimeError("ffmpeg 不可用，无法生成视频缩略图")
    with tempfile.TemporaryDirectory(prefix="photolibrary-video-") as directory:
        output = Path(directory) / "poster.jpg"
        stderr_text = ""
        for position in ("1", "0"):
            command = [
                executable,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                position,
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(output),
            ]
            try:
                completed = subprocess.run(
                    command, capture_output=True, timeout=30, check=False
                )
            except (OSError, subprocess.SubprocessError) as error:
                stderr_text = f"{type(error).__name__}: {error}"
                continue
            stderr_text = (completed.stderr or b"").decode(
                "utf-8", errors="replace"
            )[:300]
            if (
                completed.returncode == 0
                and output.is_file()
                and output.stat().st_size > 0
            ):
                return _read_pillow_source(output), "ffmpeg_poster"
        raise RuntimeError(f"ffmpeg 提取视频封面失败: {stderr_text}")


def _read_raw_source(source: Path) -> tuple[Image.Image, str]:
    with source.open("rb") as stream:
        with rawpy.imread(stream) as raw:
            try:
                embedded = raw.extract_thumb()
                if embedded.format == rawpy.ThumbFormat.JPEG:
                    return _load_transposed_image(BytesIO(embedded.data)), "raw_embedded_jpeg"
                if embedded.format == rawpy.ThumbFormat.BITMAP:
                    return Image.fromarray(embedded.data).copy(), "raw_embedded_bitmap"
                raise ValueError(f"unsupported embedded preview: {embedded.format}")
            except Exception as embedded_error:
                logger.info("RAW embedded preview unavailable for %s: %s", source, embedded_error)
                try:
                    rendered = raw.postprocess(
                        half_size=True, output_bps=8, use_camera_wb=True
                    )
                    return Image.fromarray(rendered).copy(), "raw_postprocess"
                except Exception as postprocess_error:
                    raise RuntimeError(
                        f"embedded preview failed ({type(embedded_error).__name__}: "
                        f"{embedded_error}); RAW postprocess failed "
                        f"({type(postprocess_error).__name__}: {postprocess_error})"
                    ) from postprocess_error


def _normalize_mode(image: Image.Image) -> Image.Image:
    if image.mode in ("RGB", "RGBA"):
        return image
    if "A" in image.getbands() or "transparency" in image.info:
        return image.convert("RGBA")
    return image.convert("RGB")


def _write_webp(image: Image.Image, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    preview = _normalize_mode(image)
    try:
        preview.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        with tempfile.NamedTemporaryFile(
            prefix=f".{output.stem}.", suffix=".tmp.webp", dir=output.parent, delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
        try:
            preview.save(
                temporary_path, format="WEBP", quality=WEBP_QUALITY, method=4
            )
            if not _valid_webp(temporary_path):
                raise ValueError("generated WebP is empty or invalid")
            os.replace(temporary_path, output)
        finally:
            temporary_path.unlink(missing_ok=True)
    finally:
        if preview is not image:
            preview.close()


def generate_thumbnail(photo: Photo, *, force: bool = False) -> ThumbnailResult:
    """Create one preview; only the batch function persists thumbnail_path."""
    source = Path(photo.file_path)
    media_type = classify_media(source)
    if media_type not in (
        MediaType.STANDARD_IMAGE,
        MediaType.RAW_IMAGE,
        MediaType.EDITED_MEDIA,
        MediaType.VIDEO,
    ):
        return ThumbnailResult(
            photo_id=photo.id, source_path=photo.file_path, status=ThumbnailStatus.SKIPPED
        )
    if photo.is_missing:
        return ThumbnailResult(
            photo_id=photo.id, source_path=photo.file_path, status=ThumbnailStatus.MISSING
        )

    try:
        source_stat = source.stat()
    except FileNotFoundError:
        return ThumbnailResult(
            photo_id=photo.id, source_path=photo.file_path, status=ThumbnailStatus.MISSING
        )
    except OSError as error:
        return ThumbnailResult(
            photo_id=photo.id,
            source_path=photo.file_path,
            status=ThumbnailStatus.ERROR,
            error=f"{type(error).__name__}: {error}",
        )
    if not source.is_file():
        return ThumbnailResult(
            photo_id=photo.id, source_path=photo.file_path, status=ThumbnailStatus.MISSING
        )
    if (
        source_stat.st_size != photo.file_size
        or source_stat.st_mtime_ns != photo.file_mtime_ns
    ):
        return ThumbnailResult(
            photo_id=photo.id,
            source_path=photo.file_path,
            status=ThumbnailStatus.ERROR,
            error="source changed since database sync; run sync_library.py first",
        )

    relative = thumbnail_relative_path(photo).as_posix()
    output = PROJECT_ROOT / relative
    if not force and photo.thumbnail_path == relative and _valid_webp(output):
        return ThumbnailResult(
            photo_id=photo.id,
            source_path=photo.file_path,
            status=ThumbnailStatus.SKIPPED,
            thumbnail_path=relative,
        )

    image = None
    try:
        if media_type == MediaType.RAW_IMAGE:
            image, method = _read_raw_source(source)
        elif media_type == MediaType.VIDEO:
            image, method = _read_video_source(source)
        else:
            image = _read_pillow_source(source)
            method = "pillow" if media_type == MediaType.STANDARD_IMAGE else "edited_pillow"
        _write_webp(image, output)
        return ThumbnailResult(
            photo_id=photo.id,
            source_path=photo.file_path,
            status=ThumbnailStatus.GENERATED,
            thumbnail_path=relative,
            method=method,
        )
    except Exception as error:
        logger.warning("Thumbnail failed for %s: %s", source, error)
        return ThumbnailResult(
            photo_id=photo.id,
            source_path=photo.file_path,
            status=ThumbnailStatus.ERROR,
            error=f"{type(error).__name__}: {error}",
        )
    finally:
        if image is not None:
            image.close()


def _count_result(batch: ThumbnailBatchResult, result: ThumbnailResult) -> None:
    batch.results.append(result)
    extension = Path(result.source_path).suffix.casefold()
    media_type = classify_media(result.source_path)
    batch.extension_totals[extension] += 1
    if media_type == MediaType.STANDARD_IMAGE:
        batch.standard_images += 1
    elif media_type == MediaType.RAW_IMAGE:
        batch.raw_images += 1
    elif media_type == MediaType.EDITED_MEDIA:
        batch.edited_media += 1
    elif media_type == MediaType.VIDEO:
        batch.videos += 1

    if result.status == ThumbnailStatus.GENERATED:
        batch.generated += 1
        batch.generated_by_extension[extension] += 1
        if result.method == "raw_embedded_jpeg":
            batch.raw_embedded_jpeg += 1
        elif result.method == "raw_embedded_bitmap":
            batch.raw_embedded_bitmap += 1
        elif result.method == "raw_postprocess":
            batch.raw_postprocess += 1
    elif result.status == ThumbnailStatus.SKIPPED:
        batch.skipped += 1
    elif result.status == ThumbnailStatus.MISSING:
        batch.missing += 1
    else:
        batch.errors += 1
        batch.errors_by_extension[extension] += 1
        if media_type == MediaType.RAW_IMAGE:
            batch.raw_failed += 1


def generate_missing_thumbnails(
    session: Session, *, force: bool = False
) -> ThumbnailBatchResult:
    """Generate sequentially and commit each successful path independently."""
    if session.in_transaction():
        raise ValueError("thumbnail batch requires a session without an active transaction")
    photo_ids = session.scalars(select(Photo.id).order_by(Photo.id)).all()
    session.commit()  # End the brief read transaction before per-photo work.
    batch = ThumbnailBatchResult(total=len(photo_ids))

    for photo_id in photo_ids:
        photo = session.get(Photo, photo_id)
        if photo is None:
            session.rollback()
            continue
        single = generate_thumbnail(photo, force=force)
        if single.status == ThumbnailStatus.GENERATED:
            photo.thumbnail_path = single.thumbnail_path
            try:
                session.commit()
            except SQLAlchemyError as error:
                session.rollback()
                single = replace(
                    single,
                    status=ThumbnailStatus.ERROR,
                    thumbnail_path=None,
                    error=f"database commit failed: {type(error).__name__}: {error}",
                )
                logger.warning("Thumbnail database update failed for %s: %s", photo_id, error)
        else:
            session.rollback()
        _count_result(batch, single)

    return batch
