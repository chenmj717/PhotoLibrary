import os
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


PROJECT_ROOT = Path(
    os.environ.get("PHOTOLIBRARY_PROJECT_ROOT") or Path(__file__).resolve().parents[3]
)
# Optional override (used for demo/test libraries and portable installs); the
# default keeps the documented runtime location data/photolibrary.db.
DATA_DIR = Path(os.environ.get("PHOTOLIBRARY_DATA_DIR") or (PROJECT_ROOT / "data"))
DATABASE_PATH = DATA_DIR / "photolibrary.db"
DATABASE_URL = URL.create("sqlite+pysqlite", database=str(DATABASE_PATH))

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine)


@event.listens_for(engine, "connect")
def _configure_sqlite(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA cache_size=-20000")
    finally:
        cursor.close()


# Backwards-compatible alias for tests/older callers that imported the
# original pragma hook by name.
_enable_sqlite_foreign_keys = _configure_sqlite


EXTRA_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_photos_is_missing ON photos (is_missing)",
    "CREATE INDEX IF NOT EXISTS ix_photos_camera_model ON photos (camera_model)",
    "CREATE INDEX IF NOT EXISTS ix_logical_photos_representative_photo_id ON logical_photos (representative_photo_id)",
    "CREATE INDEX IF NOT EXISTS ix_album_photos_logical_photo_id ON album_photos (logical_photo_id)",
    "CREATE INDEX IF NOT EXISTS ix_trip_photos_logical_photo_id ON trip_photos (logical_photo_id)",
)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    import app.models  # Register model tables with Base.metadata before create_all.

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with engine.begin() as connection:
        Base.metadata.create_all(bind=connection)
        for statement in EXTRA_INDEXES:
            connection.exec_driver_sql(statement)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session