"""Organize photos into a dated Library Root layout, with dry-run safety.

Destination layout is <library_root>/<YYYY>/<YYYY-MM-DD>/<filename>, using the
EXIF capture wall-clock date only. Photos without a readable capture time go to
<library_root>/未识别日期/<filename>. Execution never overwrites an existing
file, writes a JSON manifest, and can reuse the incremental indexing pipeline.
"""

import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.database import PROJECT_ROOT
from app.services.exif_reader import read_metadata
from app.services.library_sync import sync_library
from app.services.logical_grouping import (
    analyze_incremental_groups,
    apply_incremental_groups,
)
from app.services.media_types import classify_media
from app.services.scanner import INDEXABLE_MEDIA_TYPES
from app.services.thumbnail import generate_missing_thumbnails


logger = logging.getLogger(__name__)
UNDATED_DIRECTORY = "未识别日期"
MANIFEST_RELATIVE_DIRECTORY = Path("data") / "organize-manifests"

ORGANIZE_SCOPES = ("source", "loose")
ORGANIZE_MODES = ("copy", "move")
STATUS_READY = "ready"
STATUS_CONFLICT = "conflict"
STATUS_ALREADY_IN_PLACE = "already_in_place"
STATUS_UNSUPPORTED = "unsupported"

# Reuse the scanner's indexable media classification (standard/RAW/edited).
ORGANIZABLE_MEDIA_TYPES = INDEXABLE_MEDIA_TYPES


@dataclass(frozen=True)
class OrganizeEntry:
    source_path: str
    destination_path: str
    date: Optional[str]
    status: str
    reason: Optional[str] = None


@dataclass
class OrganizePlan:
    source: str
    target: str
    scope: str
    on_conflict: str
    entries: list = field(default_factory=list)

    @property
    def supported_entries(self) -> list:
        return [
            entry
            for entry in self.entries
            if entry.status != STATUS_UNSUPPORTED
        ]


@dataclass
class OrganizeResult:
    planned: int
    organized: int
    copied: int
    moved: int
    undated: int
    skipped_conflict: int
    already_in_place: int
    errors: int
    manifest_path: str
    counts: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Path validation
# ---------------------------------------------------------------------------


def _normalized(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_within(path: Path, parent: Path) -> bool:
    candidate = _normalized(path)
    base = _normalized(parent)
    return candidate == base or candidate.startswith(base + os.sep)


def _data_directory() -> Path:
    return (Path(PROJECT_ROOT) / "data").resolve()


def validate_organize_paths(
    source: Path, target: Path, scope: str = "loose"
) -> tuple:
    """Validate and resolve source/target before any plan work."""
    if scope not in ORGANIZE_SCOPES:
        raise ValueError(f"scope 必须是 source 或 loose: {scope!r}")
    source_path = Path(source).expanduser().resolve(strict=False)
    target_path = Path(target).expanduser().resolve(strict=False)
    if _is_within(source_path, _data_directory()):
        raise ValueError("不能整理 PhotoLibrary 数据目录中的文件")
    if _is_within(target_path, _data_directory()):
        raise ValueError("不能把照片整理进 PhotoLibrary 数据目录")
    if not source_path.exists():
        raise ValueError(f"源文件夹不存在: {source_path}")
    if not source_path.is_dir():
        raise ValueError(f"源路径不是文件夹: {source_path}")
    same = _normalized(source_path) == _normalized(target_path)
    if same and scope != "loose":
        raise ValueError("scope=source 时源文件夹不能与图库文件夹相同")
    if not same and _is_within(target_path, source_path):
        raise ValueError("图库文件夹不能位于源文件夹内部")
    return source_path, target_path


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


def _iter_media_files(source: Path, scope: str):
    if scope == "loose":
        try:
            children = sorted(source.iterdir(), key=lambda item: item.name.casefold())
        except OSError as error:
            raise ValueError(f"无法读取源文件夹: {error}") from error
        for child in children:
            try:
                if child.is_symlink() or not child.is_file():
                    continue
            except OSError:
                continue
            yield child
        return

    for directory, directory_names, file_names in os.walk(source):
        directory_names[:] = sorted(
            name
            for name in directory_names
            if not os.path.islink(os.path.join(directory, name))
        )
        for name in sorted(file_names):
            path = Path(directory) / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
            except OSError:
                continue
            yield path


def _capture_date(path: Path) -> Optional[date]:
    try:
        metadata = read_metadata(path)
    except Exception as error:  # noqa: BLE001 - one unreadable file must not stop the plan
        logger.warning("读取拍摄时间失败 %s: %s", path, error)
        return None
    if metadata.capture_time is None:
        return None
    return metadata.capture_time.date()


def destination_for(
    target: Path, file_name: str, capture_date: Optional[date]
) -> Path:
    if capture_date is None:
        return target / UNDATED_DIRECTORY / file_name
    return (
        target
        / f"{capture_date.year:04d}"
        / capture_date.isoformat()
        / file_name
    )


def build_organize_plan(
    session=None,
    source=None,
    target=None,
    scope: str = "loose",
    on_conflict: str = "skip",
) -> OrganizePlan:
    """Read-only plan; no directories are created and no files are moved.

    The optional session may be passed explicitly, or omitted so the first two
    positional arguments are source and target.
    """
    if (
        not isinstance(session, Session)
        and isinstance(session, (str, Path))
        and isinstance(source, (str, Path))
    ):
        if target is None:
            session, source, target = None, session, source
        elif isinstance(target, str) and target in ORGANIZE_SCOPES:
            session, source, target, scope = None, session, source, target
    if source is None or target is None:
        raise ValueError("build_organize_plan 需要 source 与 target 路径")
    if on_conflict != "skip":
        raise ValueError("on_conflict 目前只支持 skip")
    source_path, target_path = validate_organize_paths(
        Path(source), Path(target), scope
    )
    plan = OrganizePlan(
        source=str(source_path),
        target=str(target_path),
        scope=scope,
        on_conflict=on_conflict,
    )
    planned_destinations = set()
    for path in _iter_media_files(source_path, scope):
        media_type = classify_media(path)
        if media_type not in ORGANIZABLE_MEDIA_TYPES:
            plan.entries.append(
                OrganizeEntry(
                    source_path=str(path),
                    destination_path="",
                    date=None,
                    status=STATUS_UNSUPPORTED,
                    reason="不支持的文件类型",
                )
            )
            continue
        capture_date = _capture_date(path)
        date_text = capture_date.isoformat() if capture_date is not None else None
        destination = destination_for(target_path, path.name, capture_date)
        destination_text = str(destination)
        normalized_destination = _normalized(destination)
        if _normalized(path) == normalized_destination:
            plan.entries.append(
                OrganizeEntry(
                    source_path=str(path),
                    destination_path=destination_text,
                    date=date_text,
                    status=STATUS_ALREADY_IN_PLACE,
                    reason="已在正确位置",
                )
            )
            continue
        if destination.exists() or normalized_destination in planned_destinations:
            plan.entries.append(
                OrganizeEntry(
                    source_path=str(path),
                    destination_path=destination_text,
                    date=date_text,
                    status=STATUS_CONFLICT,
                    reason="目标文件已存在",
                )
            )
            continue
        planned_destinations.add(normalized_destination)
        plan.entries.append(
            OrganizeEntry(
                source_path=str(path),
                destination_path=destination_text,
                date=date_text,
                status=STATUS_READY,
            )
        )
    return plan


def summarize_organize_plan(plan: OrganizePlan) -> dict:
    supported = plan.supported_entries
    dated = [entry for entry in supported if entry.date is not None]
    undated = [entry for entry in supported if entry.date is None]
    date_counts = {}
    for entry in dated:
        date_counts[entry.date] = date_counts.get(entry.date, 0) + 1
    by_date = [
        {"date": key, "count": date_counts[key]} for key in sorted(date_counts)
    ]
    sample = [
        {
            "source_path": entry.source_path,
            "destination_path": entry.destination_path,
            "date": entry.date,
        }
        for entry in supported[:10]
    ]
    return {
        "total": len(supported),
        "dated": len(dated),
        "undated": len(undated),
        "conflicts": sum(
            1 for entry in supported if entry.status == STATUS_CONFLICT
        ),
        "already_in_place": sum(
            1 for entry in supported if entry.status == STATUS_ALREADY_IN_PLACE
        ),
        "by_date": by_date,
        "sample": sample,
    }


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _write_manifest(plan: OrganizePlan, mode: str, actions: list) -> str:
    directory = Path(PROJECT_ROOT) / MANIFEST_RELATIVE_DIRECTORY
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = _utc_timestamp()
    manifest_path = directory / f"organize-{timestamp}.json"
    suffix = 1
    while manifest_path.exists():
        manifest_path = directory / f"organize-{timestamp}-{suffix}.json"
        suffix += 1
    payload = {
        "created_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        "source": plan.source,
        "target": plan.target,
        "scope": plan.scope,
        "mode": mode,
        "actions": actions,
    }
    manifest_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return str(manifest_path)


def _apply_post_organize_pipeline(session: Session, target: Path) -> dict:
    """Index the destination and reuse incremental thumbnails + grouping."""
    counts = {}
    sync_result = sync_library(target, session)
    counts.update(
        {
            "scanned_files": sync_result.scanned_files,
            "media_assets": sync_result.media_assets,
            "new": sync_result.new,
            "updated": sync_result.updated,
            "unchanged": sync_result.unchanged,
            "missing_marked": sync_result.missing_marked,
            "metadata_errors": sync_result.metadata_errors,
            "scan_errors": sync_result.scan_errors,
        }
    )
    thumbnail_result = generate_missing_thumbnails(session)
    counts.update(
        {
            "thumbnail_total": thumbnail_result.total,
            "thumbnail_generated": thumbnail_result.generated,
            "thumbnail_skipped": thumbnail_result.skipped,
            "thumbnail_errors": thumbnail_result.errors,
        }
    )
    analysis = analyze_incremental_groups(session)
    apply_result = apply_incremental_groups(session)
    counts.update(
        {
            "logical_photos": apply_result.groups_after,
            "members": apply_result.members_after,
            "two_member_groups": analysis.strict_matches,
            "singletons": analysis.singletons,
        }
    )
    return counts


def execute_organize_plan(
    plan: OrganizePlan,
    mode: str,
    session: Session,
    after_sync: bool = True,
) -> OrganizeResult:
    """Copy or move planned files without ever overwriting a destination."""
    if mode not in ORGANIZE_MODES:
        raise ValueError(f"mode 必须是 copy 或 move: {mode!r}")

    supported = plan.supported_entries
    planned = len(supported)
    copied = 0
    moved = 0
    organized = 0
    undated = 0
    skipped_conflict = 0
    already_in_place = 0
    errors = 0
    actions = []

    for entry in supported:
        if entry.status == STATUS_ALREADY_IN_PLACE:
            already_in_place += 1
            actions.append(
                {
                    "action": STATUS_ALREADY_IN_PLACE,
                    "source_path": entry.source_path,
                    "destination_path": entry.destination_path,
                    "date": entry.date,
                }
            )
            continue
        if entry.status == STATUS_CONFLICT:
            skipped_conflict += 1
            actions.append(
                {
                    "action": STATUS_CONFLICT,
                    "source_path": entry.source_path,
                    "destination_path": entry.destination_path,
                    "date": entry.date,
                    "reason": entry.reason,
                }
            )
            continue

        source = Path(entry.source_path)
        destination = Path(entry.destination_path)
        if destination.exists():
            skipped_conflict += 1
            actions.append(
                {
                    "action": STATUS_CONFLICT,
                    "source_path": entry.source_path,
                    "destination_path": entry.destination_path,
                    "date": entry.date,
                    "reason": "目标文件已存在",
                }
            )
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if mode == "copy":
                shutil.copy2(source, destination)
                copied += 1
                action = "copied"
            else:
                shutil.move(str(source), str(destination))
                moved += 1
                action = "moved"
            organized += 1
            if entry.date is None:
                undated += 1
            actions.append(
                {
                    "action": action,
                    "source_path": entry.source_path,
                    "destination_path": entry.destination_path,
                    "date": entry.date,
                }
            )
        except Exception as error:  # noqa: BLE001 - continue with the next file
            errors += 1
            logger.warning("整理文件失败 %s -> %s: %s", source, destination, error)
            actions.append(
                {
                    "action": "error",
                    "source_path": entry.source_path,
                    "destination_path": entry.destination_path,
                    "date": entry.date,
                    "error": f"{type(error).__name__}: {error}",
                }
            )

    manifest_path = _write_manifest(plan, mode, actions)
    counts = {}
    if after_sync:
        counts = _apply_post_organize_pipeline(session, Path(plan.target))
    return OrganizeResult(
        planned=planned,
        organized=organized,
        copied=copied,
        moved=moved,
        undated=undated,
        skipped_conflict=skipped_conflict,
        already_in_place=already_in_place,
        errors=errors,
        manifest_path=manifest_path,
        counts=counts,
    )
