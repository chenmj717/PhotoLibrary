"""Local CLIP auto-tagging (phase 1): model management + suggestions.

Only suggestions are written; real tags are created solely through explicit
accept actions in the API. Inference uses the bundled ONNX CLIP model with
onnxruntime and the HF tokenizer, on CPU only.
"""

import json
import logging
import os
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import PROJECT_ROOT, SessionLocal
from app.models.auto_tagging import AutoTagProcessed, PhotoTagSuggestion
from app.models.logical_photo import LogicalPhoto
from app.models.photo import Photo


logger = logging.getLogger(__name__)

MODEL_DIR = Path(PROJECT_ROOT) / "data" / "models" / "clip-vit-base-patch32"
_MODEL_DIR_DEFAULT = MODEL_DIR
MODEL_DIR_RELATIVE = Path("data") / "models" / "clip-vit-base-patch32"
LABELS_FILENAME = "labels.json"
MODEL_FILES = (
    "tokenizer.json",
    "config.json",
    "preprocessor_config.json",
    "vision_model_quantized.onnx",
    "text_model_quantized.onnx",
)
DEFAULT_MODEL_MIRROR = (
    "https://hf-mirror.com/Xenova/clip-vit-base-patch32/resolve/main"
)
MIRROR_ENV = "PHOTOLIBRARY_MODEL_MIRROR"

CLIP_IMAGE_SIZE = 224
CLIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
CLIP_STD = (0.26862954, 0.26130258, 0.27577711)
CLIP_SEQUENCE_LENGTH = 77
DOWNLOAD_CHUNK_BYTES = 256 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 60

DEFAULT_LABELS = [
    {"name": "风景", "prompt": "a landscape photo"},
    {"name": "建筑", "prompt": "architecture"},
    {"name": "夜景", "prompt": "a night photo"},
    {"name": "花卉", "prompt": "flowers"},
    {"name": "动物", "prompt": "animals"},
    {"name": "食物", "prompt": "food"},
    {"name": "人物", "prompt": "people portrait"},
    {"name": "街拍", "prompt": "street photography"},
    {"name": "室内", "prompt": "indoor room"},
    {"name": "雪景", "prompt": "snow"},
    {"name": "海滩", "prompt": "beach"},
    {"name": "水面", "prompt": "water"},
    {"name": "山脉", "prompt": "mountains"},
    {"name": "城市", "prompt": "city"},
    {"name": "交通工具", "prompt": "vehicle"},
    {"name": "文档", "prompt": "document scan"},
    {"name": "日落", "prompt": "sunset"},
    {"name": "森林", "prompt": "forest"},
    {"name": "宠物", "prompt": "pet"},
]


@dataclass
class AutoTagRunResult:
    total: int
    processed: int
    suggestions: int
    errors: int
    batch_id: str


# ---------------------------------------------------------------------------
# Runtime / model state
# ---------------------------------------------------------------------------


def _model_directory() -> Path:
    """Honor a monkeypatched PROJECT_ROOT or MODEL_DIR (tests/portable data)."""
    if MODEL_DIR != _MODEL_DIR_DEFAULT:
        directory = Path(MODEL_DIR)
    else:
        directory = Path(PROJECT_ROOT) / MODEL_DIR_RELATIVE
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def runtime_available() -> bool:
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except Exception:  # noqa: BLE001 - optional inference dependencies
        return False
    return True


def model_installed() -> bool:
    directory = _model_directory()
    for file_name in MODEL_FILES:
        path = directory / file_name
        try:
            if not path.is_file() or path.stat().st_size <= 0:
                return False
        except OSError:
            return False
    return True


def model_size_bytes() -> int:
    directory = _model_directory()
    total = 0
    for file_name in MODEL_FILES:
        path = directory / file_name
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total


def ensure_labels_file() -> Path:
    """Create the editable labels file with the default Chinese label set."""
    directory = _model_directory()
    path = directory / LABELS_FILENAME
    if not path.is_file():
        path.write_text(
            json.dumps(DEFAULT_LABELS, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return path


def load_labels() -> list:
    """Read labels each run; fall back to the defaults on broken JSON."""
    path = ensure_labels_file()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("标签文件无法读取，使用默认标签: %s", path)
        return [dict(item) for item in DEFAULT_LABELS]
    labels = []
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            prompt = item.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                prompt = name.strip()
            labels.append({"name": name.strip(), "prompt": prompt.strip()})
    return labels or [dict(item) for item in DEFAULT_LABELS]


def labels_mtime() -> float:
    try:
        return (Path(_model_directory()) / LABELS_FILENAME).stat().st_mtime
    except OSError:
        return 0.0


def _suggestion_counts(session: Session) -> dict:
    pending = (
        session.scalar(
            select(func.count())
            .select_from(PhotoTagSuggestion)
            .where(PhotoTagSuggestion.status == "suggested")
        )
        or 0
    )
    processed = (
        session.scalar(select(func.count()).select_from(AutoTagProcessed)) or 0
    )
    return {"pending_suggestions": pending, "processed_photos": processed}


def model_status(session: Optional[Session] = None) -> dict:
    labels = load_labels()
    if session is not None:
        counts = _suggestion_counts(session)
    else:
        with SessionLocal() as probe:
            counts = _suggestion_counts(probe)
    return {
        "runtime_available": runtime_available(),
        "model_installed": model_installed(),
        "model_size_bytes": model_size_bytes(),
        "model_dir": str(_model_directory()),
        "labels": labels,
        "pending_suggestions": counts["pending_suggestions"],
        "processed_photos": counts["processed_photos"],
    }


# ---------------------------------------------------------------------------
# Model download (mirror, atomic .part writes, progress callback)
# ---------------------------------------------------------------------------


def model_mirror() -> str:
    return (os.environ.get(MIRROR_ENV) or DEFAULT_MODEL_MIRROR).rstrip("/")


def _content_length(response) -> int:
    headers = getattr(response, "headers", None)
    if headers is None:
        return 0
    try:
        value = headers.get("Content-Length")
    except AttributeError:
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def download_model(
    progress_callback: Optional[Callable] = None,
    *,
    mirror: Optional[str] = None,
) -> dict:
    """Download missing model files from the mirror, atomically per file."""
    directory = _model_directory()
    base = (mirror or model_mirror()).rstrip("/")
    for file_name in MODEL_FILES:
        target = directory / file_name
        if target.is_file() and target.stat().st_size > 0:
            continue
        url = f"{base}/{file_name}"
        partial = target.with_name(target.name + ".part")
        downloaded = 0
        total = 0
        try:
            with urllib.request.urlopen(
                url, timeout=DOWNLOAD_TIMEOUT_SECONDS
            ) as response:
                total = _content_length(response)
                with partial.open("wb") as handle:
                    while True:
                        chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback is not None:
                            progress_callback(downloaded, total, file_name)
            if downloaded <= 0:
                raise RuntimeError("下载内容为空")
            os.replace(partial, target)
        except Exception as error:  # noqa: BLE001 - wrap every download failure
            try:
                partial.unlink()
            except OSError:
                pass
            raise RuntimeError(
                f"下载模型文件失败: {file_name}: {error}"
            ) from error
        logger.info("模型文件已下载: %s", file_name)
    ensure_labels_file()
    return {
        "model_dir": str(directory),
        "model_size_bytes": model_size_bytes(),
        "model_installed": model_installed(),
    }


# ---------------------------------------------------------------------------
# CLIP inference
# ---------------------------------------------------------------------------


def _normalize_rows(array):
    import numpy as np

    norms = np.linalg.norm(array, axis=1, keepdims=True)
    norms = np.maximum(norms, 1e-12)
    return array / norms


def _preprocess_image(image_path: Path):
    import numpy as np
    from PIL import Image

    with Image.open(image_path) as source:
        image = source.convert("RGB")
        width, height = image.size
        scale = CLIP_IMAGE_SIZE / max(1, min(width, height))
        resized = image.resize(
            (
                max(1, int(round(width * scale))),
                max(1, int(round(height * scale))),
            ),
            Image.Resampling.BICUBIC,
        )
        left = max(0, (resized.width - CLIP_IMAGE_SIZE) // 2)
        top = max(0, (resized.height - CLIP_IMAGE_SIZE) // 2)
        cropped = resized.crop(
            (left, top, left + CLIP_IMAGE_SIZE, top + CLIP_IMAGE_SIZE)
        )
        array = np.asarray(cropped, dtype=np.float32) / 255.0
    mean = np.asarray(CLIP_MEAN, dtype=np.float32)
    std = np.asarray(CLIP_STD, dtype=np.float32)
    array = (array - mean) / std
    return array.transpose(2, 0, 1)[None, :, :, :]


def _embedding_output_name(session) -> str:
    outputs = session.get_outputs()
    for output in outputs:
        if "embed" in output.name.lower():
            return output.name
    return outputs[0].name


def _pool_features(output, input_ids=None):
    import numpy as np

    if output.ndim == 2:
        return output
    if output.ndim == 3:
        if input_ids is not None and input_ids.shape[1] == output.shape[1]:
            # CLIP argmax trick: the EOT token id is the maximum input id.
            indices = input_ids.argmax(axis=1)
            rows = np.arange(output.shape[0])
            return output[rows, indices]
        return output.mean(axis=1)
    raise RuntimeError(f"无法处理的模型输出维度: {output.shape}")


class AutoTagger:
    """Lazy CLIP tagger: tokenizer + two ONNX sessions on CPU."""

    def __init__(
        self,
        labels: Optional[list] = None,
        *,
        model_dir: Optional[Path] = None,
        intra_op_num_threads: int = 2,
    ) -> None:
        if not runtime_available():
            raise RuntimeError("推理依赖不可用")
        if not model_installed():
            raise RuntimeError("模型未安装")
        self.directory = (
            Path(model_dir) if model_dir is not None else _model_directory()
        )
        self.labels = labels if labels is not None else load_labels()
        self.intra_op_num_threads = intra_op_num_threads
        self._tokenizer = None
        self._vision_session = None
        self._text_session = None
        self._text_embeddings = None
        self._text_embeddings_key = None

    # -- lazy resources -----------------------------------------------------

    @property
    def tokenizer(self):
        if self._tokenizer is None:
            from tokenizers import Tokenizer

            self._tokenizer = Tokenizer.from_file(
                str(self.directory / "tokenizer.json")
            )
            pad_id = self._tokenizer.token_to_id("<|endoftext|>")
            self._tokenizer.enable_truncation(
                max_length=CLIP_SEQUENCE_LENGTH
            )
            self._tokenizer.enable_padding(
                length=CLIP_SEQUENCE_LENGTH,
                pad_id=pad_id if pad_id is not None else 0,
                pad_token="<|endoftext|>",
            )
        return self._tokenizer

    def _session(self, file_name: str):
        import onnxruntime as ort

        return ort.InferenceSession(
            str(self.directory / file_name),
            providers=["CPUExecutionProvider"],
            sess_options=self._session_options(),
        )

    def _session_options(self):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = self.intra_op_num_threads
        return options

    @property
    def vision_session(self):
        if self._vision_session is None:
            self._vision_session = self._session(
                "vision_model_quantized.onnx"
            )
        return self._vision_session

    @property
    def text_session(self):
        if self._text_session is None:
            self._text_session = self._session(
                "text_model_quantized.onnx"
            )
        return self._text_session

    # -- embeddings ---------------------------------------------------------

    def _text_embedding_matrix(self):
        import numpy as np

        key = (
            labels_mtime(),
            tuple((label["name"], label["prompt"]) for label in self.labels),
        )
        if self._text_embeddings is not None and self._text_embeddings_key == key:
            return self._text_embeddings
        encodings = self.tokenizer.encode_batch(
            [label["prompt"] for label in self.labels]
        )
        input_ids = np.asarray(
            [encoding.ids for encoding in encodings], dtype=np.int64
        )
        session = self.text_session
        output_name = _embedding_output_name(session)
        feeds = {}
        input_names = {item.name for item in session.get_inputs()}
        feeds["input_ids"] = input_ids
        if "attention_mask" in input_names:
            feeds["attention_mask"] = np.asarray(
                [encoding.attention_mask for encoding in encodings],
                dtype=np.int64,
            )
        outputs = session.run([output_name], feeds)
        embeddings = _pool_features(outputs[0], input_ids)
        self._text_embeddings = _normalize_rows(
            np.asarray(embeddings, dtype=np.float32)
        )
        self._text_embeddings_key = key
        return self._text_embeddings

    def _image_embedding(self, image_path: Path):
        import numpy as np

        pixels = _preprocess_image(image_path)
        session = self.vision_session
        output_name = _embedding_output_name(session)
        outputs = session.run([output_name], {"pixel_values": pixels})
        embedding = _pool_features(outputs[0])
        if embedding.ndim == 1:
            embedding = embedding[None, :]
        return _normalize_rows(np.asarray(embedding, dtype=np.float32))[0]

    def embed_image(self, image_path):
        """Normalized CLIP image embedding (1-D float32) for one image path."""
        return self._image_embedding(Path(image_path))

    def embed_texts(self, texts) -> "np.ndarray":
        """Normalized CLIP text embeddings, one row per text (shape n x dim).

        Used by semantic search / duplicate scoring in the embeddings service;
        unlike _text_embedding_matrix this is not tied to the label set.
        """
        import numpy as np

        values = [str(text) for text in texts]
        if not values:
            return np.zeros((0, 0), dtype=np.float32)
        encodings = self.tokenizer.encode_batch(values)
        input_ids = np.asarray(
            [encoding.ids for encoding in encodings], dtype=np.int64
        )
        session = self.text_session
        output_name = _embedding_output_name(session)
        feeds = {"input_ids": input_ids}
        if "attention_mask" in {item.name for item in session.get_inputs()}:
            feeds["attention_mask"] = np.asarray(
                [encoding.attention_mask for encoding in encodings],
                dtype=np.int64,
            )
        outputs = session.run([output_name], feeds)
        embeddings = _pool_features(outputs[0], input_ids)
        return _normalize_rows(np.asarray(embeddings, dtype=np.float32))

    def classify(self, image_path) -> list:
        """Return [{name, score}] sorted by softmax score descending."""
        import numpy as np

        image_embedding = self._image_embedding(Path(image_path))
        text_embeddings = self._text_embedding_matrix()
        logits = 100.0 * (text_embeddings @ image_embedding)
        logits = logits - logits.max()
        probabilities = np.exp(logits)
        probabilities = probabilities / max(1e-12, probabilities.sum())
        scored = [
            {"name": label["name"], "score": float(score)}
            for label, score in zip(self.labels, probabilities)
        ]
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored


def _create_tagger() -> AutoTagger:
    """Indirection for tests/monkeypatching of the inference tagger."""
    return AutoTagger()


# ---------------------------------------------------------------------------
# Suggestions and batch runs
# ---------------------------------------------------------------------------


def image_path_for_logical_photo(
    session: Session, logical_photo: LogicalPhoto
) -> Path:
    """Prefer the cached thumbnail, otherwise the representative original."""
    representative = session.get(Photo, logical_photo.representative_photo_id)
    if representative is None:
        raise ValueError("Logical Photo 缺少代表照片")
    if representative.thumbnail_path:
        thumbnail = Path(PROJECT_ROOT) / representative.thumbnail_path
        if thumbnail.is_file():
            return thumbnail
    return Path(representative.file_path)


def suggest_for_photo(
    session: Session,
    logical_photo: LogicalPhoto,
    threshold: float = 0.25,
    *,
    tagger=None,
    batch_id: Optional[str] = None,
) -> int:
    """Store label suggestions above threshold; returns stored row count."""
    tagger = tagger if tagger is not None else _create_tagger()
    batch = batch_id or str(uuid4())
    image_path = image_path_for_logical_photo(session, logical_photo)
    stored = 0
    for prediction in tagger.classify(image_path):
        name = str(prediction.get("name") or "").strip()
        score = float(prediction.get("score") or 0.0)
        if not name or score < threshold:
            continue
        existing = session.scalar(
            select(PhotoTagSuggestion).where(
                PhotoTagSuggestion.logical_photo_id == logical_photo.id,
                PhotoTagSuggestion.name == name,
            )
        )
        if existing is None:
            session.add(
                PhotoTagSuggestion(
                    logical_photo_id=logical_photo.id,
                    name=name[:60],
                    confidence=score,
                    batch_id=batch,
                    status="suggested",
                )
            )
        else:
            existing.confidence = score
            existing.batch_id = batch
            existing.status = "suggested"
        stored += 1
    return stored


def _candidate_logical_photos(
    session: Session, scope: str, logical_photo_ids
) -> list:
    statement = select(LogicalPhoto).order_by(LogicalPhoto.id)
    if scope == "selected":
        ids = sorted({int(value) for value in logical_photo_ids or []})
        statement = statement.where(LogicalPhoto.id.in_(ids))
    photos = list(session.scalars(statement))
    if scope == "unprocessed":
        processed_ids = set(
            session.scalars(select(AutoTagProcessed.logical_photo_id))
        )
        photos = [photo for photo in photos if photo.id not in processed_ids]
    return photos


def run_auto_tagging(
    scope: str = "unprocessed",
    logical_photo_ids=None,
    threshold: float = 0.25,
    progress: Optional[Callable] = None,
    *,
    tagger=None,
) -> AutoTagRunResult:
    """Analyze Logical Photos and store suggestions; per-photo errors continue."""
    if scope not in {"unprocessed", "all", "selected"}:
        raise ValueError(f"scope 不受支持: {scope!r}")
    if scope == "selected" and not logical_photo_ids:
        raise ValueError("selected scope 需要 logical_photo_ids")
    if not 0.05 <= threshold <= 0.9:
        raise ValueError("threshold 必须在 0.05 到 0.9 之间")

    batch_id = str(uuid4())
    tagger = tagger if tagger is not None else _create_tagger()
    with SessionLocal() as session:
        photos = _candidate_logical_photos(
            session, scope, logical_photo_ids
        )
        total = len(photos)
        result = AutoTagRunResult(0, 0, 0, 0, batch_id)
        for index, logical_photo in enumerate(photos):
            try:
                stored = suggest_for_photo(
                    session,
                    logical_photo,
                    threshold,
                    tagger=tagger,
                    batch_id=batch_id,
                )
                processed = session.get(
                    AutoTagProcessed, logical_photo.id
                )
                if processed is None:
                    processed = AutoTagProcessed(
                        logical_photo_id=logical_photo.id,
                        batch_id=batch_id,
                    )
                    session.add(processed)
                else:
                    processed.batch_id = batch_id
                    processed.created_at = datetime.now(timezone.utc).replace(
                        tzinfo=None
                    )
                session.commit()
                result.processed += 1
                result.suggestions += stored
            except Exception as error:  # noqa: BLE001 - isolate one photo
                session.rollback()
                result.errors += 1
                logger.warning(
                    "自动标签分析失败 %s: %s", logical_photo.id, error
                )
            if progress is not None:
                progress(index + 1, total, result)
        result.total = total
        return result
