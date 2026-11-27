"""Browseable tags shared by any number of Logical Photos."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.photo import utc_now


class Tag(Base):
    """A user-visible tag name; case-insensitive uniqueness is enforced by the API."""

    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now
    )


class LogicalPhotoTag(Base):
    """Many-to-many links between tags and Logical Photos."""

    __tablename__ = "logical_photo_tags"
    __table_args__ = (
        Index("ix_logical_photo_tags_tag_id", "tag_id"),
    )

    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(
        ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now
    )
