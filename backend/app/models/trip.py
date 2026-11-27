"""Dated trips grouping Logical Photos around one travel event.

A Trip keeps when the travel happened (start/end date) while an Album stays a
free-form collection. Memberships target Logical Photos so a RAW/JPG pair is
added once, never twice.
"""

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.photo import utc_now


class Trip(Base):
    __tablename__ = "trips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    # Optional explicit cover; when unset (or no longer a member) the API falls
    # back to the trip's first photo in the shared logical list order.
    cover_logical_photo_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("logical_photos.id")
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )


class TripPhoto(Base):
    __tablename__ = "trip_photos"
    __table_args__ = (
        UniqueConstraint(
            "trip_id", "logical_photo_id", name="uq_trip_photos_trip_logical_photo"
        ),
        Index("ix_trip_photos_trip_id", "trip_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"), nullable=False)
    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id"), nullable=False
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
