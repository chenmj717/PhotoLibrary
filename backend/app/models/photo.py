from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utc_now() -> datetime:
    # SQLite stores DateTime without an offset; record timestamps use naive UTC.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Photo(Base):
    __tablename__ = "photos"
    __table_args__ = (
        UniqueConstraint("file_path", name="uq_photos_file_path"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="ck_photos_rating"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_photos_latitude"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_photos_longitude"),
        Index("ix_photos_capture_time", "capture_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    extension: Mapped[str] = mapped_column(String(16), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_mtime_ns: Mapped[Optional[int]] = mapped_column(BigInteger)

    # EXIF capture time often has no timezone and is kept as supplied by camera.
    capture_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=False))

    width: Mapped[Optional[int]] = mapped_column(Integer)
    height: Mapped[Optional[int]] = mapped_column(Integer)
    orientation: Mapped[Optional[int]] = mapped_column(Integer)

    camera_make: Mapped[Optional[str]] = mapped_column(Text)
    camera_model: Mapped[Optional[str]] = mapped_column(Text)
    lens_model: Mapped[Optional[str]] = mapped_column(Text)
    focal_length: Mapped[Optional[float]] = mapped_column(Float)
    aperture: Mapped[Optional[float]] = mapped_column(Float)
    shutter_speed: Mapped[Optional[float]] = mapped_column(Float)
    iso: Mapped[Optional[int]] = mapped_column(Integer)

    latitude: Mapped[Optional[float]] = mapped_column(Float)
    longitude: Mapped[Optional[float]] = mapped_column(Float)
    country: Mapped[Optional[str]] = mapped_column(Text)
    region: Mapped[Optional[str]] = mapped_column(Text)
    city: Mapped[Optional[str]] = mapped_column(Text)
    district: Mapped[Optional[str]] = mapped_column(Text)
    place_name: Mapped[Optional[str]] = mapped_column(Text)
    location_source: Mapped[Optional[str]] = mapped_column(String(32))

    rating: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    favorite: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    thumbnail_path: Mapped[Optional[str]] = mapped_column(Text)
    is_missing: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), default=utc_now, onupdate=utc_now
    )
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=False))
