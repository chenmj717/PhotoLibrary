"""Duplicate review: exact sha256 groups plus embedding-similarity groups.

Phase 1 deliberately avoids an all-pairs scan:

* exact duplicates come from bounded lazily computed sha256 checksums;
* similar candidates come from embedding kNN (each photo keeps at most 20
  neighbours) when the embedded library is small enough (default 6000);
* above that limit it falls back to capture-date + file-size blocking and
  only compares embeddings inside those buckets, again capped to 20
  neighbours. A future phase can add an ANN index (sqlite-vec or faiss) for
  exact large-library recall; phase 1 does not depend on it.

Union-find merges exact and similar evidence, so every Logical Photo appears
in at most one group. Everything here is review-only: original files are
opened read-only and there is no delete endpoint.
"""

import hashlib
import logging
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.embedding import PhotoChecksum
from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.services import embeddings


logger = logging.getLogger(__name__)

CHECKSUM_CHUNK_BYTES = 1024 * 1024
CHECKSUM_BATCH_ENV = "PHOTOLIBRARY_DUPLICATE_CHECKSUM_BATCH"
CHECKSUM_SCAN_ENV = "PHOTOLIBRARY_DUPLICATE_SCAN_LIMIT"
KNN_MAX_ENV = "PHOTOLIBRARY_DUPLICATE_KNN_MAX"
NEIGHBOURS_ENV = "PHOTOLIBRARY_DUPLICATE_MAX_NEIGHBORS"
DEFAULT_CHECKSUM_BATCH = 200
DEFAULT_SCAN_LIMIT = 2000
DEFAULT_KNN_MAX_PHOTOS = 6000
DEFAULT_MAX_NEIGHBOURS = 20
BLOCK_BUCKET_MAX = 200


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except (TypeError, ValueError):
        return default


def checksum_batch_size() -> int:
    return _env_int(CHECKSUM_BATCH_ENV, DEFAULT_CHECKSUM_BATCH)


def checksum_scan_limit() -> int:
    return _env_int(CHECKSUM_SCAN_ENV, DEFAULT_SCAN_LIMIT)


def knn_max_photos() -> int:
    return _env_int(KNN_MAX_ENV, DEFAULT_KNN_MAX_PHOTOS)


def max_neighbours() -> int:
    return max(1, _env_int(NEIGHBOURS_ENV, DEFAULT_MAX_NEIGHBOURS))


# ---------------------------------------------------------------------------
# Checksums (lazy, bounded, resumable)
# ---------------------------------------------------------------------------


@dataclass
class ChecksumBatchResult:
    computed: int = 0
    skipped: int = 0
    total: int = 0
    remaining: int = 0


def count_missing_checksums(session: Session) -> int:
    missing = select(PhotoChecksum.photo_id).where(
        PhotoChecksum.photo_id == Photo.id
    )
    return int(
        session.scalar(
            select(func.count())
            .select_from(Photo)
            .where(~missing.exists())
        )
        or 0
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(CHECKSUM_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def compute_checksum_for_photo(session: Session, photo_id: int) -> str:
    """Hash one original read-only; returns computed / missing / error."""
    photo = session.get(Photo, int(photo_id))
    if photo is None:
        return "error"
    path = Path(photo.file_path)
    try:
        if not path.is_file():
            return "missing"
        digest = sha256_file(path)
        size = int(path.stat().st_size)
    except OSError as error:
        logger.warning("校验和读取失败 photo_id=%s: %s", photo_id, error)
        return "error"
    row = session.get(PhotoChecksum, int(photo_id))
    if row is None:
        session.add(
            PhotoChecksum(
                photo_id=int(photo_id),
                sha256=digest,
                file_size=size,
            )
        )
    else:
        row.sha256 = digest
        row.file_size = size
    session.flush()
    return "computed"


def compute_missing_checksums(
    session: Session, limit: Optional[int] = None
) -> ChecksumBatchResult:
    """Hash at most limit unseen photos; called by GET /api/duplicates."""
    limit = checksum_batch_size() if limit is None else max(0, int(limit))
    result = ChecksumBatchResult()
    if limit <= 0:
        result.remaining = count_missing_checksums(session)
        return result
    missing = select(PhotoChecksum.photo_id).where(
        PhotoChecksum.photo_id == Photo.id
    )
    photo_ids = list(
        session.scalars(
            select(Photo.id)
            .where(~missing.exists())
            .order_by(Photo.id)
            .limit(limit)
        )
    )
    result.total = len(photo_ids)
    for photo_id in photo_ids:
        try:
            outcome = compute_checksum_for_photo(session, photo_id)
        except Exception as error:  # noqa: BLE001 - isolate one file
            session.rollback()
            result.skipped += 1
            logger.warning("校验和计算失败 photo_id=%s: %s", photo_id, error)
            continue
        if outcome == "computed":
            session.commit()
            result.computed += 1
        else:
            session.rollback()
            result.skipped += 1
    result.remaining = count_missing_checksums(session)
    return result


@dataclass
class ChecksumScanResult:
    total: int = 0
    processed: int = 0
    skipped: int = 0
    errors: int = 0
    remaining: int = 0


def run_checksum_scan(
    limit: Optional[int] = None,
    progress: Optional[Callable] = None,
    *,
    session_factory=None,
) -> ChecksumScanResult:
    """Background-friendly checksum warm-up; restart continues where it left."""
    limit = checksum_scan_limit() if limit is None else max(0, int(limit))
    factory = SessionLocal if session_factory is None else session_factory
    result = ChecksumScanResult()
    with factory() as session:
        missing = select(PhotoChecksum.photo_id).where(
            PhotoChecksum.photo_id == Photo.id
        )
        photo_ids = list(
            session.scalars(
                select(Photo.id)
                .where(~missing.exists())
                .order_by(Photo.id)
                .limit(limit)
            )
        )
        result.total = len(photo_ids)
        for index, photo_id in enumerate(photo_ids):
            try:
                outcome = compute_checksum_for_photo(session, photo_id)
            except Exception as error:  # noqa: BLE001 - isolate one file
                session.rollback()
                result.errors += 1
                logger.warning("校验和任务失败 photo_id=%s: %s", photo_id, error)
            else:
                if outcome == "computed":
                    session.commit()
                    result.processed += 1
                elif outcome == "missing":
                    session.rollback()
                    result.skipped += 1
                else:
                    session.rollback()
                    result.errors += 1
            if progress is not None:
                progress(index + 1, result.total, result)
        result.remaining = count_missing_checksums(session)
    return result


# ---------------------------------------------------------------------------
# Candidate generation
# ---------------------------------------------------------------------------


def exact_duplicate_groups(session: Session) -> list:
    """Logical Photo id lists sharing one sha256 checksum."""
    rows = session.execute(
        select(PhotoChecksum.sha256, LogicalPhotoMember.logical_photo_id)
        .join(
            LogicalPhotoMember,
            LogicalPhotoMember.photo_id == PhotoChecksum.photo_id,
        )
    ).all()
    buckets = {}
    for digest, logical_photo_id in rows:
        buckets.setdefault(str(digest), set()).add(int(logical_photo_id))
    return [sorted(ids) for ids in buckets.values() if len(ids) >= 2]


def _cap_candidates(candidates: dict, neighbours: int) -> dict:
    """Keep at most N best neighbours per photo (bounded fan-out)."""
    per_photo = {}
    for (first, second), score in candidates.items():
        per_photo.setdefault(first, []).append((score, second))
        per_photo.setdefault(second, []).append((score, first))
    kept = set()
    for logical_photo_id, values in per_photo.items():
        values.sort(key=lambda item: (-item[0], item[1]))
        for _score, other in values[:neighbours]:
            kept.add(
                (logical_photo_id, other)
                if logical_photo_id < other
                else (other, logical_photo_id)
            )
    return {pair: candidates[pair] for pair in kept}


def _knn_candidates(index, threshold: float, neighbours: int) -> dict:
    """Chunked brute-force kNN with a per-photo neighbour cap."""
    np = embeddings._numpy()
    count = index.count
    if count < 2:
        return {}
    k = min(neighbours, count - 1)
    budget_bytes = 48 * 1024 * 1024
    chunk = max(1, min(1024, budget_bytes // max(1, 4 * count)))
    candidates = {}
    vectors = index.vectors
    for start in range(0, count, chunk):
        block = np.asarray(
            vectors[start:start + chunk] @ vectors.T, dtype=np.float32
        )
        for local in range(block.shape[0]):
            row = block[local]
            row[start + local] = -1.0
            if k < count - 1:
                top = np.argpartition(row, -k)[-k:]
            else:
                top = np.arange(count)
            for position in top:
                score = float(row[position])
                if score < threshold:
                    continue
                first = int(index.ids[local + start])
                second = int(index.ids[position])
                if first == second:
                    continue
                pair = (first, second) if first < second else (second, first)
                if score > candidates.get(pair, -1.0):
                    candidates[pair] = score
    return candidates


def _blocked_candidates(
    session: Session, index, threshold: float
) -> dict:
    """Large-library fallback: capture-date + file-size buckets only."""
    np = embeddings._numpy()
    positions = {
        int(logical_photo_id): position
        for position, logical_photo_id in enumerate(index.ids)
    }
    rows = session.execute(
        select(
            LogicalPhoto.id,
            Photo.capture_time,
            Photo.file_size,
        ).join(Photo, Photo.id == LogicalPhoto.representative_photo_id)
    ).all()
    buckets = {}
    for logical_photo_id, capture_time, file_size in rows:
        if int(logical_photo_id) not in positions:
            continue
        if capture_time is None:
            continue
        key = (str(capture_time)[:10], int(file_size))
        bucket = buckets.setdefault(key, [])
        if len(bucket) < BLOCK_BUCKET_MAX:
            bucket.append(int(logical_photo_id))
    candidates = {}
    for members in buckets.values():
        if len(members) < 2:
            continue
        for first_index in range(len(members)):
            first = members[first_index]
            first_position = positions[first]
            for second in members[first_index + 1:]:
                score = float(
                    np.dot(
                        index.vectors[first_position],
                        index.vectors[positions[second]],
                    )
                )
                if score < threshold:
                    continue
                pair = (first, second) if first < second else (second, first)
                if score > candidates.get(pair, -1.0):
                    candidates[pair] = score
    return candidates


_EDGE_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_EDGE_LOCK = threading.Lock()
MAX_EDGE_CACHE = 4


def invalidate_edge_cache() -> None:
    with _EDGE_LOCK:
        _EDGE_CACHE.clear()


def similar_candidate_edges(
    session: Session, threshold: float
) -> dict:
    """Embedding similarity candidate edges, capped for large libraries.

    Results are cached per (index version, threshold) so polling
    GET /api/duplicates does not recompute the neighbour graph; the cache is
    invalidated automatically as soon as the embedding index version changes.
    """
    index = embeddings.get_embedding_index(session)
    if index.count < 2:
        return {}
    key = (index.fingerprint, round(float(threshold), 6))
    with _EDGE_LOCK:
        cached = _EDGE_CACHE.get(key)
        if cached is not None:
            _EDGE_CACHE.move_to_end(key)
            return dict(cached)
    if index.count <= knn_max_photos():
        candidates = _knn_candidates(index, threshold, max_neighbours())
    else:
        candidates = _blocked_candidates(session, index, threshold)
    candidates = _cap_candidates(candidates, max_neighbours())
    with _EDGE_LOCK:
        _EDGE_CACHE[key] = dict(candidates)
        _EDGE_CACHE.move_to_end(key)
        while len(_EDGE_CACHE) > MAX_EDGE_CACHE:
            _EDGE_CACHE.popitem(last=False)
    return candidates


# ---------------------------------------------------------------------------
# Union-find grouping
# ---------------------------------------------------------------------------


class _UnionFind:
    def __init__(self) -> None:
        self.parent = {}
        self.rank = {}

    def add(self, value: int) -> None:
        if value not in self.parent:
            self.parent[value] = value
            self.rank[value] = 0

    def find(self, value: int) -> int:
        self.add(value)
        root = value
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[value] != value:
            parent = self.parent[value]
            self.parent[value] = root
            value = parent
        return root

    def union(self, first: int, second: int) -> int:
        root_first = self.find(first)
        root_second = self.find(second)
        if root_first == root_second:
            return root_first
        if self.rank[root_first] < self.rank[root_second]:
            root_first, root_second = root_second, root_first
        self.parent[root_second] = root_first
        if self.rank[root_first] == self.rank[root_second]:
            self.rank[root_first] += 1
        return root_first


@dataclass(frozen=True)
class DuplicateGroup:
    group_id: str
    kind: str
    score: float
    logical_photo_ids: list


@dataclass
class DuplicateScanResult:
    groups: list = field(default_factory=list)
    total: int = 0
    exact_groups: int = 0
    similar_groups: int = 0
    photos: int = 0
    exact_photos: int = 0
    similar_photos: int = 0
    embedded: int = 0
    checksummed: int = 0


def find_duplicate_groups(
    session: Session,
    threshold: float = 0.96,
    limit: int = 50,
    *,
    check_checksums: bool = True,
) -> DuplicateScanResult:
    """Group exact and similar Logical Photos; each photo appears at most once."""
    if not 0.0 <= float(threshold) <= 1.0:
        raise ValueError("threshold 必须在 0 到 1 之间")
    limit = max(0, int(limit))
    if check_checksums:
        compute_missing_checksums(session)
    exact_buckets = exact_duplicate_groups(session)
    try:
        similar_edges = similar_candidate_edges(session, float(threshold))
    except embeddings.EmbeddingError:
        raise
    except Exception as error:  # noqa: BLE001 - duplicate review must still work
        logger.warning("相似候选生成失败，仅返回完全相同分组: %s", error)
        similar_edges = {}

    union_find = _UnionFind()
    exact_bucket_of = {}
    for bucket_index, members in enumerate(exact_buckets):
        for logical_photo_id in members:
            union_find.add(logical_photo_id)
            exact_bucket_of[logical_photo_id] = bucket_index
        for other in members[1:]:
            union_find.union(members[0], other)
    for first, second in similar_edges:
        union_find.add(first)
        union_find.add(second)
        union_find.union(first, second)

    cross_similar = set()
    for first, second in similar_edges:
        first_bucket = exact_bucket_of.get(first)
        second_bucket = exact_bucket_of.get(second)
        if (
            first_bucket is None
            or second_bucket is None
            or first_bucket != second_bucket
        ):
            cross_similar.add((first, second))

    components = {}
    for logical_photo_id in union_find.parent:
        components.setdefault(union_find.find(logical_photo_id), []).append(
            logical_photo_id
        )
    component_scores = {}
    for first, second in cross_similar:
        root = union_find.find(first)
        component_scores[root] = max(
            component_scores.get(root, 0.0), float(similar_edges[(first, second)])
        )

    groups = []
    for root, members in components.items():
        if len(members) < 2:
            continue
        kind = "similar" if root in component_scores else "exact"
        score = (
            float(component_scores[root]) if kind == "similar" else 1.0
        )
        members = sorted(members)
        groups.append(
            DuplicateGroup(
                group_id=f"{kind}-{members[0]}",
                kind=kind,
                score=round(score, 6),
                logical_photo_ids=members,
            )
        )
    groups.sort(
        key=lambda group: (
            0 if group.kind == "exact" else 1,
            -len(group.logical_photo_ids),
            group.logical_photo_ids[0],
        )
    )

    result = DuplicateScanResult(groups=groups[:limit], total=len(groups))
    result.exact_groups = sum(1 for group in groups if group.kind == "exact")
    result.similar_groups = sum(1 for group in groups if group.kind == "similar")
    result.exact_photos = sum(
        len(group.logical_photo_ids)
        for group in groups
        if group.kind == "exact"
    )
    result.similar_photos = sum(
        len(group.logical_photo_ids)
        for group in groups
        if group.kind == "similar"
    )
    result.photos = result.exact_photos + result.similar_photos
    result.embedded = int(embeddings.get_embedding_index(session).count)
    result.checksummed = int(
        session.scalar(select(func.count()).select_from(PhotoChecksum)) or 0
    )
    return result
