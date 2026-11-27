"""User-curated albums that group Logical Photos by any theme.

An Album is free-form (for example "Kyoto night shots" or "best of 2026") and
deliberately different from a Trip, which is a dated travel event. Memberships
target Logical Photos so a RAW/JPG pair is added once, never twice.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.photo import utc_now


class Album(Base):
    __tablename__ = "albums"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    # Optional explicit cover; when unset (or no longer a member) the API falls
    # back to the album's first photo in the shared logical list order.
    cover_logical_photo_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("logical_photos.id")
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )


class AlbumPhoto(Base):
    __tablename__ = "album_photos"
    __table_args__ = (
        UniqueConstraint(
            "album_id", "logical_photo_id", name="uq_album_photos_album_logical_photo"
        ),
        Index("ix_album_photos_album_id", "album_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    album_id: Mapped[int] = mapped_column(ForeignKey("albums.id"), nullable=False)
    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id"), nullable=False
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)


class SmartAlbum(Base):
    """Rule-based dynamic album evaluated live against Logical Photos."""

    __tablename__ = "smart_albums"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    rules_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )
