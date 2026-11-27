"""Logical photos organize physical Photo rows without changing their schema."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.photo import utc_now


class LogicalPhoto(Base):
    __tablename__ = "logical_photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    representative_photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id"), nullable=False
    )
    grouping_method: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )


class LogicalPhotoMember(Base):
    __tablename__ = "logical_photo_members"
    __table_args__ = (
        UniqueConstraint("photo_id", name="uq_logical_photo_members_photo_id"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_logical_photo_members_confidence"),
        Index("ix_logical_photo_members_logical_photo_id", "logical_photo_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id"), nullable=False
    )
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    match_method: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
