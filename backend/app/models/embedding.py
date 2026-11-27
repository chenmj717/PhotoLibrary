"""Additive tables for the CLIP embedding index and content checksums.

Both tables are optional indexes over existing rows: removing a Logical Photo
or a physical Photo cascades here, and nothing else in the library depends on
them. Stored embeddings are normalized float32 CLIP vectors.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.photo import utc_now


class PhotoEmbedding(Base):
    """One normalized CLIP vector per Logical Photo (the visual group).

    The vector is stored as little-endian float32 bytes; `dim` makes the
    encoding self-describing and lets a future model swap be detected. The
    primary-key lookup is the only per-photo access path; bulk reads for the
    in-process / memmap search index are ordered by logical_photo_id.
    """

    __tablename__ = "photo_embeddings"
    __table_args__ = (
        Index("ix_photo_embeddings_model_name", "model_name"),
        Index("ix_photo_embeddings_created_at", "created_at"),
    )

    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id", ondelete="CASCADE"), primary_key=True
    )
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    model_name: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="clip-vit-base-patch32",
        server_default="clip-vit-base-patch32",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now
    )


class PhotoChecksum(Base):
    """sha256 of the original file, computed lazily for duplicate detection.

    Only a bounded number of rows are filled per call/background batch, so a
    first duplicate scan never hashes the whole library synchronously.
    """

    __tablename__ = "photo_checksums"
    __table_args__ = (
        Index("ix_photo_checksums_sha256", "sha256"),
    )

    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), primary_key=True
    )
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now
    )
