"""Editable semantic places and their assignments to Logical Photos.

Raw location stays where it already is: physical Photo rows keep the original
EXIF GPS (`photos.latitude` / `photos.longitude`). This module only adds the
editable place layer and one effective place assignment per visual photo.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.photo import utc_now


# Documented assignment sources. Deliberately NOT enforced with a database
# CHECK constraint so later sources (for example a folder or trip import) can
# be introduced without rebuilding the SQLite table. Source validation belongs
# to the service layer.
LOCATION_SOURCES = (
    "gps",
    "reverse_geocode",
    "time_context",
    "trip",
    "visual_ai",
    "manual",
)


class Place(Base):
    """An editable semantic place shared by any number of Logical Photos.

    The four textual levels stay independent and are never collapsed into a
    single unparsable string. latitude / longitude describe the place itself,
    not the original photo GPS.
    """

    __tablename__ = "places"
    __table_args__ = (
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_places_latitude"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_places_longitude"),
        Index("ix_places_name", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    name: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[Optional[str]] = mapped_column(Text)
    region: Mapped[Optional[str]] = mapped_column(Text)
    city: Mapped[Optional[str]] = mapped_column(Text)
    district: Mapped[Optional[str]] = mapped_column(Text)
    latitude: Mapped[Optional[float]] = mapped_column(Float)
    longitude: Mapped[Optional[float]] = mapped_column(Float)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )


class PlaceMemory(Base):
    """One editable memory/story row per Place for map and place pages.

    All content is optional: a missing row or null fields simply mean the user
    has not added a memory yet. The cover points at a Logical Photo already
    assigned to the Place; both foreign keys cascade so orphan memories cannot
    survive a deleted Place or cover.
    """

    __tablename__ = "place_memories"

    place_id: Mapped[int] = mapped_column(
        ForeignKey("places.id", ondelete="CASCADE"), primary_key=True
    )
    emoji: Mapped[Optional[str]] = mapped_column(String(16))
    note: Mapped[Optional[str]] = mapped_column(String(500))
    cover_logical_photo_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("logical_photos.id", ondelete="CASCADE")
    )
    representative_photo_ids: Mapped[Optional[str]] = mapped_column(Text)
    image_filename: Mapped[Optional[str]] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )


class LogicalPhotoLocation(Base):
    """At most one effective place assignment per Logical Photo.

    The place is assigned to the visual Logical Photo, never to the individual
    JPG and RAW members, so a RAW/JPG pair is organized once.

    Human decisions are explicit: `confirmed = true` means the user accepted
    the assignment and `manual_override = true` means the user changed or
    entered the place by hand. Later automatic analysis must not overwrite or
    delete rows with either flag set; only unconfirmed, non-manual suggestions
    may be replaced.
    """

    __tablename__ = "logical_photo_locations"
    __table_args__ = (
        UniqueConstraint(
            "logical_photo_id", name="uq_logical_photo_locations_logical_photo_id"
        ),
        CheckConstraint(
            "confidence BETWEEN 0 AND 1", name="ck_logical_photo_locations_confidence"
        ),
        CheckConstraint(
            "manual_override = 0 OR confirmed = 1",
            name="ck_logical_photo_locations_manual_override_confirmed",
        ),
        Index("ix_logical_photo_locations_place_id", "place_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id"), nullable=False
    )
    place_id: Mapped[int] = mapped_column(ForeignKey("places.id"), nullable=False)

    source: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    manual_override: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )

class LogicalPhotoLocationClear(Base):
    """Explicit user decision that a Logical Photo has no location.

    The marker keeps automatic analysis from re-adding a suggestion after the
    user cleared the location. It is removed by any later manual assignment.
    """

    __tablename__ = "logical_photo_location_clears"
    __table_args__ = (
        UniqueConstraint(
            "logical_photo_id", name="uq_logical_photo_location_clears_logical_photo_id"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    logical_photo_id: Mapped[int] = mapped_column(
        ForeignKey("logical_photos.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )
