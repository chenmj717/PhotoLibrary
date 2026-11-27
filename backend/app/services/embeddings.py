"""CLIP embedding build jobs plus cached semantic similarity search (phase 1).

The database only stores one normalized float32 vector per Logical Photo. To
keep semantic search cheap at library scale the whole matrix is loaded once
into a versioned cache: a process-level numpy array or, when available, a
numpy memmap file under data/cache/embeddings. The cache version is a
fingerprint of (database, model, row count, newest created_at, dim), so a
finished build job invalidates it automatically and no request ever
deserializes thousands of rows one by one.

Memory: 100k photos x 512 dims x 4 bytes is about 200 MB for the vector
matrix plus 0.8 MB of ids. PHOTOLIBRARY_EMBEDDING_DISK_CACHE=0 disables the
on-disk memmap cache; PHOTOLIBRARY_EMBEDDING_DISK_CACHE_MAX_ROWS caps how many
rows are persisted (default 500000).

Build jobs are resumable: the missing scope skips Logical Photos that already
have a row for the current model, and every stored photo is committed
individually, so restarting a job just continues with what is still missing.
"""

import hashlib
import logging
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import PROJECT_ROOT, SessionLocal
from app.models.embedding import PhotoEmbedding
from app.models.logical_photo import LogicalPhoto
from app.models.photo import utc_now
from app.services import auto_tagging as tagger_runtime
from app.services.auto_tagging import AutoTagger, image_path_for_logical_photo


logger = logging.getLogger(__name__)

MODEL_NAME = "clip-vit-base-patch32"
EMBEDDING_DIM = 512
CACHE_DIR = Path(PROJECT_ROOT) / "data" / "cache" / "embeddings"
MAX_MEMORY_INDEXES = 2
MAX_DISK_INDEX_FILES = 4
READ_CHUNK_ROWS = 2000

CACHE_ENV = "PHOTOLIBRARY_EMBEDDING_DISK_CACHE"
CACHE_MAX_ROWS_ENV = "PHOTOLIBRARY_EMBEDDING_DISK_CACHE_MAX_ROWS"
CACHE_MIN_ROWS_ENV = "PHOTOLIBRARY_EMBEDDING_DISK_CACHE_MIN_ROWS"


class EmbeddingError(RuntimeError):
    """Base class for embedding related failures."""


class EmbeddingUnavailableError(EmbeddingError):
    """The CLIP runtime or model files are not available."""


class NoEmbeddingError(EmbeddingError):
    """A requested Logical Photo has no stored embedding."""


class EmbeddingDimensionError(EmbeddingError):
    """Stored or queried vectors disagree about their dimension."""


# ---------------------------------------------------------------------------
# Availability and the lazily created CLIP tagger
# ---------------------------------------------------------------------------


def runtime_available() -> bool:
    """Indirection so tests can simulate a missing inference runtime."""
    return tagger_runtime.runtime_available()


def model_installed() -> bool:
    """Indirection so tests can simulate a missing CLIP model."""
    return tagger_runtime.model_installed()


def model_unavailable_reason() -> Optional[str]:
    """Return a Chinese reason when inference cannot run, else None."""
    if not runtime_available():
        return (
            "推理依赖不可用：请安装 numpy、onnxruntime、tokenizers"
            "（参考 backend/requirements.txt 中的可选依赖）"
        )
    if not model_installed():
        return "嵌入模型未安装，请先在「自动标签」设置中下载 CLIP 模型"
    return None


_ORIGINAL_AUTOTAGGER = AutoTagger
_TAGGER = None
_TAGGER_KEY = None
_TAGGER_LOCK = threading.Lock()


def _create_tagger():
    """Indirection so unit tests can replace the real ONNX CLIP tagger.

    Both common monkeypatch targets are honoured: this module's AutoTagger
    symbol and app.services.auto_tagging.AutoTagger.
    """
    if AutoTagger is not _ORIGINAL_AUTOTAGGER:
        return AutoTagger()
    return tagger_runtime.AutoTagger()


def _tagger_cache_key() -> tuple:
    # Rebuild whenever a test replaces the factory or either tagger symbol.
    return (
        id(_create_tagger),
        id(AutoTagger),
        id(tagger_runtime.AutoTagger),
    )


def get_tagger():
    """Process-wide CLIP tagger (loading two ONNX sessions is expensive)."""
    global _TAGGER, _TAGGER_KEY
    key = _tagger_cache_key()
    if _TAGGER is None or _TAGGER_KEY != key:
        with _TAGGER_LOCK:
            if _TAGGER is None or _TAGGER_KEY != key:
                _TAGGER = _create_tagger()
                _TAGGER_KEY = key
    return _TAGGER


def reset_tagger_cache() -> None:
    global _TAGGER, _TAGGER_KEY
    with _TAGGER_LOCK:
        _TAGGER = None
        _TAGGER_KEY = None


# ---------------------------------------------------------------------------
# Vector encoding helpers
# ---------------------------------------------------------------------------


def _numpy():
    import numpy

    return numpy


def normalize_vector(vector):
    """Return a normalized 1-D float32 copy; zero/empty input is an error."""
    np = _numpy()
    array = np.asarray(vector, dtype=np.float32).reshape(-1)
    if array.size == 0:
        raise ValueError("嵌入向量为空")
    norm = float(np.linalg.norm(array))
    if not norm > 1e-12:
        raise ValueError("嵌入向量为零向量")
    return np.asarray(array / norm, dtype=np.float32)


def encode_image(tagger, image_path):
    """Normalized image embedding via the tagger's vision encoder."""
    return normalize_vector(tagger.embed_image(Path(image_path)))


def encode_text(tagger, text: str):
    """Normalized text embedding via the tagger's text encoder."""
    np = _numpy()
    embeddings = tagger.embed_texts([str(text)])
    matrix = np.asarray(embeddings, dtype=np.float32)
    if matrix.ndim != 2 or matrix.shape[0] < 1:
        raise EmbeddingError("文本编码输出无效")
    return normalize_vector(matrix[0])


def serialize_vector(vector) -> tuple:
    """Normalized vector to (float32 little-endian bytes, dim)."""
    array = normalize_vector(vector)
    return array.tobytes(), int(array.size)


def deserialize_vector(raw: bytes, dim: int):
    """Stored bytes back to a normalized 1-D float32 array."""
    np = _numpy()
    array = np.frombuffer(raw, dtype=np.float32)
    if dim and array.size != int(dim):
        raise EmbeddingDimensionError(
            f"嵌入向量长度 {array.size} 与记录维度 {dim} 不一致"
        )
    return normalize_vector(array)


def store_embedding(
    session: Session,
    logical_photo_id: int,
    vector,
    *,
    model_name: str = MODEL_NAME,
) -> PhotoEmbedding:
    """Insert or replace the embedding row for one Logical Photo."""
    data, dim = serialize_vector(vector)
    row = session.get(PhotoEmbedding, int(logical_photo_id))
    if row is None:
        row = PhotoEmbedding(
            logical_photo_id=int(logical_photo_id),
            vector=data,
            dim=dim,
            model_name=model_name,
        )
        session.add(row)
    else:
        row.vector = data
        row.dim = dim
        row.model_name = model_name
        row.created_at = utc_now()
    session.flush()
    return row


# ---------------------------------------------------------------------------
# Build job service
# ---------------------------------------------------------------------------


@dataclass
class EmbeddingBuildResult:
    total: int = 0
    processed: int = 0
    errors: int = 0
    skipped: int = 0


def candidate_logical_photo_ids(
    session: Session,
    *,
    scope: str = "missing",
    logical_photo_ids=None,
    model_name: str = MODEL_NAME,
) -> list:
    """Logical Photos to encode; missing scope naturally resumes after restart."""
    if scope not in {"missing", "all"}:
        raise ValueError(f"scope 不受支持: {scope!r}")
    statement = select(LogicalPhoto.id).order_by(LogicalPhoto.id)
    if scope == "missing":
        embedded = select(PhotoEmbedding.logical_photo_id).where(
            PhotoEmbedding.logical_photo_id == LogicalPhoto.id,
            PhotoEmbedding.model_name == model_name,
        )
        statement = statement.where(~embedded.exists())
    selected = sorted(
        {int(value) for value in (logical_photo_ids or [])}
    )
    if selected:
        statement = statement.where(LogicalPhoto.id.in_(selected))
    return list(session.scalars(statement))


def build_embeddings(
    scope: str = "missing",
    logical_photo_ids=None,
    progress: Optional[Callable] = None,
    tagger=None,
    *,
    model_name: str = MODEL_NAME,
    session_factory=None,
) -> EmbeddingBuildResult:
    """Encode candidate Logical Photos; one bad photo never stops the batch."""
    if scope not in {"missing", "all"}:
        raise ValueError(f"scope 不受支持: {scope!r}")
    tagger = get_tagger() if tagger is None else tagger
    factory = SessionLocal if session_factory is None else session_factory
    result = EmbeddingBuildResult()
    with factory() as session:
        ids = candidate_logical_photo_ids(
            session,
            scope=scope,
            logical_photo_ids=logical_photo_ids,
            model_name=model_name,
        )
        result.total = len(ids)
        for index, logical_photo_id in enumerate(ids):
            try:
                logical_photo = session.get(LogicalPhoto, logical_photo_id)
                if logical_photo is None:
                    raise ValueError(f"Logical Photo 不存在: {logical_photo_id}")
                image_path = Path(
                    image_path_for_logical_photo(session, logical_photo)
                )
                if not image_path.is_file():
                    # Missing originals are skipped, not failed: a later run can
                    # pick them up once the drive is reconnected.
                    result.skipped += 1
                    logger.info("嵌入跳过缺失文件: %s", image_path)
                else:
                    vector = encode_image(tagger, image_path)
                    store_embedding(
                        session,
                        logical_photo_id,
                        vector,
                        model_name=model_name,
                    )
                    session.commit()
                    result.processed += 1
            except Exception as error:  # noqa: BLE001 - isolate one photo
                session.rollback()
                result.errors += 1
                logger.warning(
                    "嵌入失败 logical_photo_id=%s: %s", logical_photo_id, error
                )
            if progress is not None:
                progress(index + 1, result.total, result)
    return result


# ---------------------------------------------------------------------------
# Versioned in-memory / memmap index cache
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EmbeddingIndex:
    """Sorted ids plus normalized row matrix for brute-force cosine search."""

    ids: object
    vectors: object
    dim: int
    fingerprint: str
    source: str = "memory"

    @property
    def count(self) -> int:
        return int(self.ids.shape[0])

    @property
    def memory_bytes(self) -> int:
        return int(self.ids.nbytes + self.vectors.nbytes)


_INDEX_CACHE: "OrderedDict[str, EmbeddingIndex]" = OrderedDict()
_INDEX_LOCK = threading.Lock()


def invalidate_index_cache() -> None:
    with _INDEX_LOCK:
        _INDEX_CACHE.clear()


def _fingerprint_parts(session: Session, model_name: str) -> tuple:
    database = ""
    try:
        database = str(session.get_bind().url.database or "")
    except Exception:  # noqa: BLE001 - fingerprint stays usable without a bind
        database = ""
    count, max_created, max_dim = session.execute(
        select(
            func.count(PhotoEmbedding.logical_photo_id),
            func.max(PhotoEmbedding.created_at),
            func.max(PhotoEmbedding.dim),
        ).where(PhotoEmbedding.model_name == model_name)
    ).one()
    return (
        database,
        model_name,
        int(count or 0),
        str(max_created or ""),
        int(max_dim or 0),
    )


def embedding_version(
    session: Session, *, model_name: str = MODEL_NAME
) -> str:
    """Stable short version string that changes whenever the index changes."""
    digest = hashlib.sha1(
        repr(_fingerprint_parts(session, model_name)).encode("utf-8")
    ).hexdigest()
    return digest[:20]


def _cache_directory() -> Path:
    return Path(CACHE_DIR)


def _disk_cache_enabled() -> bool:
    value = os.environ.get(CACHE_ENV, "1")
    return str(value).strip().lower() not in {"0", "false", "off", "no"}


def _disk_cache_max_rows() -> int:
    raw = os.environ.get(CACHE_MAX_ROWS_ENV, "500000")
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 500000


def _disk_cache_min_rows() -> int:
    """Tiny test/demo indexes stay in memory; real libraries get a memmap."""
    raw = os.environ.get(CACHE_MIN_ROWS_ENV, "1000")
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 1000


def _index_paths(version: str) -> tuple:
    directory = _cache_directory()
    return (
        directory / f"index-{version}.ids.npy",
        directory / f"index-{version}.vectors.npy",
    )


def _load_disk_index(version: str) -> Optional[EmbeddingIndex]:
    if not _disk_cache_enabled():
        return None
    np = _numpy()
    ids_path, vectors_path = _index_paths(version)
    try:
        if not ids_path.is_file() or not vectors_path.is_file():
            return None
        ids = np.load(ids_path, mmap_mode="r", allow_pickle=False)
        vectors = np.load(vectors_path, mmap_mode="r", allow_pickle=False)
    except Exception as error:  # noqa: BLE001 - a corrupt cache is a miss
        logger.warning("嵌入磁盘缓存读取失败: %s", error)
        return None
    if ids.ndim != 1 or vectors.ndim != 2:
        return None
    if int(ids.shape[0]) != int(vectors.shape[0]):
        return None
    return EmbeddingIndex(
        ids=ids,
        vectors=vectors,
        dim=int(vectors.shape[1]) if vectors.ndim == 2 else 0,
        fingerprint=version,
        source="disk",
    )


def _prune_disk_indexes() -> None:
    directory = _cache_directory()
    try:
        files = sorted(
            directory.glob("index-*.npy"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for path in files[MAX_DISK_INDEX_FILES * 2:]:
        try:
            path.unlink()
        except OSError:
            continue


def _write_disk_index(version: str, ids, vectors) -> None:
    if not _disk_cache_enabled():
        return
    if int(ids.shape[0]) < _disk_cache_min_rows():
        return
    if int(ids.shape[0]) > _disk_cache_max_rows():
        return
    np = _numpy()
    directory = _cache_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.warning("嵌入磁盘缓存目录不可用: %s", error)
        return
    for path, array in zip(_index_paths(version), (ids, vectors)):
        partial = path.with_name(path.name + ".part")
        try:
            with partial.open("wb") as handle:
                np.save(handle, array, allow_pickle=False)
            os.replace(partial, path)
        except Exception as error:  # noqa: BLE001 - cache writes are optional
            logger.warning("嵌入磁盘缓存写入失败: %s", error)
            try:
                partial.unlink()
            except OSError:
                pass
            return
    _prune_disk_indexes()


def _remember_index(index: EmbeddingIndex) -> None:
    with _INDEX_LOCK:
        _INDEX_CACHE[index.fingerprint] = index
        _INDEX_CACHE.move_to_end(index.fingerprint)
        while len(_INDEX_CACHE) > MAX_MEMORY_INDEXES:
            _INDEX_CACHE.popitem(last=False)


def _build_index(
    session: Session,
    version: str,
    count: int,
    dim: int,
    model_name: str = MODEL_NAME,
):
    np = _numpy()
    width = int(dim or EMBEDDING_DIM)
    ids = np.empty((count,), dtype=np.int64)
    vectors = np.empty((count, width), dtype=np.float32)
    used = 0
    rows = session.execute(
        select(
            PhotoEmbedding.logical_photo_id,
            PhotoEmbedding.vector,
            PhotoEmbedding.dim,
        )
        .where(PhotoEmbedding.model_name == model_name)
        .order_by(PhotoEmbedding.logical_photo_id)
        .execution_options(yield_per=READ_CHUNK_ROWS)
    )
    for logical_photo_id, raw, row_dim in rows:
        array = np.frombuffer(raw, dtype=np.float32)
        if int(row_dim) != width or array.size != width:
            continue
        norm = float(np.linalg.norm(array))
        if not norm > 1e-12:
            continue
        if used >= ids.shape[0]:
            break
        ids[used] = int(logical_photo_id)
        vectors[used] = array / norm
        used += 1
    ids = ids[:used]
    vectors = vectors[:used]
    _write_disk_index(version, ids, vectors)
    return EmbeddingIndex(
        ids=ids,
        vectors=vectors,
        dim=int(width) if used else 0,
        fingerprint=version,
        source="memory",
    )


def get_embedding_index(
    session: Session,
    *,
    model_name: str = MODEL_NAME,
    use_cache: bool = True,
) -> EmbeddingIndex:
    """Versioned normalized matrix of every embedding (cached, never per-row)."""
    np = _numpy()
    database, model, count, max_created, max_dim = _fingerprint_parts(
        session, model_name
    )
    version = hashlib.sha1(
        repr((database, model, count, max_created, max_dim)).encode("utf-8")
    ).hexdigest()[:20]
    if count <= 0:
        return EmbeddingIndex(
            ids=np.zeros((0,), dtype=np.int64),
            vectors=np.zeros((0, 0), dtype=np.float32),
            dim=0,
            fingerprint=version,
            source="empty",
        )
    if use_cache:
        with _INDEX_LOCK:
            cached = _INDEX_CACHE.get(version)
            if cached is not None:
                _INDEX_CACHE.move_to_end(version)
                return cached
        cached = _load_disk_index(version)
        if cached is not None:
            _remember_index(cached)
            return cached
    index = _build_index(
        session, version, count, max_dim, model_name=model_name
    )
    if use_cache:
        _remember_index(index)
    return index


def search_index(
    index: EmbeddingIndex,
    query_vector,
    limit: int,
    *,
    exclude_id: Optional[int] = None,
) -> list:
    """Top cosine scores from a normalized index, highest first."""
    np = _numpy()
    if index.count <= 0:
        return []
    query = normalize_vector(query_vector)
    if index.dim and int(query.size) != int(index.dim):
        raise EmbeddingDimensionError(
            f"查询嵌入维度 {int(query.size)} 与索引维度 {index.dim} 不一致，"
            "请重建嵌入索引"
        )
    scores = np.asarray(index.vectors @ query, dtype=np.float32)
    if exclude_id is not None:
        scores[index.ids == int(exclude_id)] = -1.0
    limit = max(1, min(int(limit), int(index.count)))
    if limit < index.count:
        candidates = np.argpartition(-scores, limit - 1)[:limit]
    else:
        candidates = np.arange(index.count)
    order = candidates[np.argsort(-scores[candidates])]
    results = []
    for position in order:
        logical_photo_id = int(index.ids[position])
        if exclude_id is not None and logical_photo_id == int(exclude_id):
            continue
        results.append((logical_photo_id, float(scores[position])))
    return results


def semantic_search(
    session: Session,
    query: str,
    limit: int = 50,
    *,
    tagger=None,
    model_name: str = MODEL_NAME,
) -> tuple:
    """Encode one text query and score it against the cached embedding index."""
    tagger = get_tagger() if tagger is None else tagger
    vector = encode_text(tagger, query)
    index = get_embedding_index(session, model_name=model_name)
    return search_index(index, vector, limit), index.count


def similar_logical_photos(
    session: Session,
    logical_photo_id: int,
    limit: int = 24,
    *,
    model_name: str = MODEL_NAME,
) -> tuple:
    """Cosine neighbours of one embedded Logical Photo (itself excluded)."""
    np = _numpy()
    index = get_embedding_index(session, model_name=model_name)
    if index.count <= 0:
        raise NoEmbeddingError("该 Logical Photo 尚无嵌入向量，请先建立嵌入索引")
    position = int(np.searchsorted(index.ids, int(logical_photo_id)))
    if position >= index.count or int(index.ids[position]) != int(logical_photo_id):
        raise NoEmbeddingError("该 Logical Photo 尚无嵌入向量，请先建立嵌入索引")
    vector = np.asarray(index.vectors[position], dtype=np.float32)
    results = search_index(
        index, vector, limit, exclude_id=int(logical_photo_id)
    )
    return results, max(0, int(index.count) - 1)


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------


def embedding_status(session: Session, *, model_name: str = MODEL_NAME) -> dict:
    total = (
        session.scalar(select(func.count()).select_from(LogicalPhoto)) or 0
    )
    embedded = (
        session.scalar(
            select(func.count())
            .select_from(PhotoEmbedding)
            .where(PhotoEmbedding.model_name == model_name)
        )
        or 0
    )
    dim = (
        session.scalar(
            select(func.max(PhotoEmbedding.dim)).where(
                PhotoEmbedding.model_name == model_name
            )
        )
        or 0
    )
    return {
        "model_name": model_name,
        "model_installed": model_installed(),
        "runtime_available": runtime_available(),
        "total_logical_photos": int(total),
        "embedded": int(embedded),
        "missing": max(0, int(total) - int(embedded)),
        "dim": int(dim),
        "index_version": embedding_version(session, model_name=model_name),
        "cache_dir": str(_cache_directory()),
        "estimated_memory_bytes": int(embedded) * int(dim or EMBEDDING_DIM) * 4,
    }
