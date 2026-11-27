"""Phase-1 auto-tagging suggestions and processed markers (additive)."""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.photo import utc_now


class PhotoTagSuggestion(Base):
    """One model label suggestion for a Logical Photo; never a real tag itself."""

    __tablename__ = "photo_tag_suggestions"
    __table_args__ = (
        UniqueConstraint(
            "logical_photo_id", "name", name="uq_photo_tag_suggestions_photo_name"
        ),
        Index("ix_photo_tag_suggestions_status", "status"),
        Index("ix_photo_tag_suggestions_name", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="suggested", server_default="suggested"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now
    )


class AutoTagProcessed(Base):
    """Marks a Logical Photo as already analyzed in a tagging batch."""

    __tablename__ = "auto_tag_processed"

    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id", ondelete="CASCADE"), primary_key=True
    )
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now
    )
