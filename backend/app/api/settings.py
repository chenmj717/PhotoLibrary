"""Read-only runtime settings and library statistics."""

from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import DATABASE_PATH, PROJECT_ROOT, get_db
from app.models.album import Album, SmartAlbum
from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.models.place import LogicalPhotoLocation, LogicalPhotoLocationClear, Place
from app.models.trip import Trip
from app.schemas.system import SettingsCounts, SettingsGeocoding, SettingsResponse
from app.services.geocoding import load_geocoding_config


router = APIRouter(prefix="/api/settings", tags=["settings"])
VERSION = "0.1.0"


@router.get("", response_model=SettingsResponse)
def get_settings(db: Session = Depends(get_db)) -> SettingsResponse:
    """Local-only runtime information; never touches the network."""
    database_path = Path(DATABASE_PATH).resolve()
    try:
        database_size_bytes = (
            database_path.stat().st_size if database_path.is_file() else 0
        )
    except OSError:
        database_size_bytes = 0
    thumbnail_dir = (Path(PROJECT_ROOT) / "data" / "thumbnails").resolve()

    counts = SettingsCounts(
        photos=db.scalar(select(func.count()).select_from(Photo)) or 0,
        logical_photos=db.scalar(select(func.count()).select_from(LogicalPhoto))
        or 0,
        logical_photo_members=db.scalar(
            select(func.count()).select_from(LogicalPhotoMember)
        )
        or 0,
        places=db.scalar(select(func.count()).select_from(Place)) or 0,
        logical_photo_locations=db.scalar(
            select(func.count()).select_from(LogicalPhotoLocation)
        )
        or 0,
        logical_photo_location_clears=db.scalar(
            select(func.count()).select_from(LogicalPhotoLocationClear)
        )
        or 0,
        albums=db.scalar(select(func.count()).select_from(Album)) or 0,
        smart_albums=db.scalar(select(func.count()).select_from(SmartAlbum)) or 0,
        trips=db.scalar(select(func.count()).select_from(Trip)) or 0,
    )

    geocoding_config = load_geocoding_config()
    return SettingsResponse(
        version=VERSION,
        database_path=str(database_path),
        database_size_bytes=database_size_bytes,
        thumbnail_dir=str(thumbnail_dir),
        counts=counts,
        geocoding=SettingsGeocoding(
            enabled=geocoding_config.enabled,
            endpoint=geocoding_config.endpoint,
            min_interval_seconds=geocoding_config.min_interval_seconds,
        ),
    )
