"""Tests for On-This-Day / Seasonal Memories, advanced filters, and Smart Albums."""

from datetime import datetime
import json
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, _enable_sqlite_foreign_keys, get_db
from app.main import app
from app.models import (
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoMember,
    LogicalPhotoTag,
    Photo,
    Place,
    Tag,
)
from test_photos_api import get_json, request


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class MemoriesAndSmartAlbumsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temporary_dir.name) / "memories_smart.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(db_path))
        )
        event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self._counter = 0

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def _add_logical_photo(
        self,
        *,
        capture_time: datetime = None,
        rating: int = 0,
        favorite: bool = False,
        extension: str = ".jpg",
        raw_extension: str = None,
        grouping_method: str = "singleton",
        camera_model: str = "ILCE-6000",
        place_id: int = None,
        tag_id: int = None,
    ) -> int:
        self._counter += 1
        idx = self._counter
        with self.SessionLocal() as session:
            rep = Photo(
                file_path=f"D:/Photos/IMG_{idx:04d}{extension}",
                file_name=f"IMG_{idx:04d}{extension}",
                extension=extension,
                file_size=1024,
                file_mtime_ns=idx,
                capture_time=capture_time,
                rating=rating,
                favorite=favorite,
                camera_model=camera_model,
                thumbnail_path=f"data/thumbnails/aa/{idx:064x}.webp",
            )
            session.add(rep)
            session.flush()

            lp = LogicalPhoto(
                representative_photo_id=rep.id,
                grouping_method=grouping_method,
            )
            session.add(lp)
            session.flush()

            session.add(
                LogicalPhotoMember(
                    logical_photo_id=lp.id,
                    photo_id=rep.id,
                    role="standard_image",
                    match_method=grouping_method,
                )
            )

            if raw_extension:
                self._counter += 1
                raw_idx = self._counter
                raw_photo = Photo(
                    file_path=f"D:/Photos/IMG_{idx:04d}{raw_extension}",
                    file_name=f"IMG_{idx:04d}{raw_extension}",
                    extension=raw_extension,
                    file_size=4096,
                    file_mtime_ns=raw_idx,
                    capture_time=capture_time,
                    rating=rating,
                    favorite=favorite,
                    camera_model=camera_model,
                )
                session.add(raw_photo)
                session.flush()
                session.add(
                    LogicalPhotoMember(
                        logical_photo_id=lp.id,
                        photo_id=raw_photo.id,
                        role="raw_original",
                        match_method="raw_standard_exact",
                    )
                )

            if place_id is not None:
                session.add(
                    LogicalPhotoLocation(
                        logical_photo_id=lp.id,
                        place_id=place_id,
                        source="manual",
                        confidence=1.0,
                        confirmed=True,
                        manual_override=True,
                    )
                )

            if tag_id is not None:
                session.add(
                    LogicalPhotoTag(logical_photo_id=lp.id, tag_id=tag_id)
                )

            session.commit()
            return lp.id

    def _add_place(self, name: str, country: str, region: str, city: str) -> int:
        with self.SessionLocal() as session:
            place = Place(name=name, country=country, region=region, city=city)
            session.add(place)
            session.commit()
            return place.id

    def _add_tag(self, name: str) -> int:
        with self.SessionLocal() as session:
            tag = Tag(name=name)
            session.add(tag)
            session.commit()
            return tag.id

    def test_memories_exact_seasonal_and_highlights(self) -> None:
        status, empty_body = get_json("/api/timeline/memories?month=9&day=5")
        self.assertEqual(status, 200)
        self.assertEqual(empty_body["mode"], "empty")

        # Invalid calendar day rejected
        self.assertEqual(get_json("/api/timeline/memories?month=2&day=30")[0], 422)

        hangzhou = self._add_place("西湖", "中国", "浙江省", "杭州市")
        self._add_logical_photo(
            capture_time=datetime(2024, 9, 5, 10, 0, 0), place_id=hangzhou
        )
        self._add_logical_photo(
            capture_time=datetime(2026, 9, 5, 18, 30, 0), place_id=hangzhou
        )
        self._add_logical_photo(capture_time=datetime(2026, 9, 12, 9, 0, 0))

        # Exact match on 09-05 returns both years descending
        status, exact = get_json("/api/timeline/memories?month=9&day=5")
        self.assertEqual(status, 200)
        self.assertEqual(exact["mode"], "exact")
        self.assertEqual([g["year"] for g in exact["exact_groups"]], [2026, 2024])
        self.assertEqual(exact["exact_groups"][0]["locations"][0]["name"], "西湖")

        # Seasonal fallback on 09-10 finds 09-12 and 09-05 within window
        status, seasonal = get_json(
            "/api/timeline/memories?month=9&day=10&window_days=10"
        )
        self.assertEqual(status, 200)
        self.assertEqual(seasonal["mode"], "seasonal")
        self.assertGreaterEqual(len(seasonal["nearby_days"]), 2)

        # Highlights fallback when far outside window
        status, highlights = get_json(
            "/api/timeline/memories?month=3&day=1&window_days=5"
        )
        self.assertEqual(status, 200)
        self.assertEqual(highlights["mode"], "highlights")
        self.assertGreaterEqual(len(highlights["nearby_days"]), 1)

    def test_smart_albums_crud_preview_and_filters(self) -> None:
        kyoto = self._add_place("清水寺", "日本", "京都府", "京都市")
        wuhan = self._add_place("东湖", "中国", "湖北省", "武汉市")
        night_tag = self._add_tag("夜景")

        lp_kyoto_raw = self._add_logical_photo(
            capture_time=datetime(2026, 10, 4, 19, 20, 0),
            rating=5,
            favorite=True,
            raw_extension=".arw",
            grouping_method="raw_standard_exact",
            camera_model="ILCE-7CM2",
            place_id=kyoto,
            tag_id=night_tag,
        )
        lp_wuhan_live = self._add_logical_photo(
            capture_time=datetime(2026, 5, 2, 16, 0, 0),
            rating=3,
            favorite=False,
            grouping_method="live_photo_exact",
            camera_model="iPhone 15 Pro",
            place_id=wuhan,
        )

        # Empty rules must be rejected
        self.assertEqual(send_json("POST", "/api/smart-albums/preview", {})[0], 422)

        # Preview RAW + min_rating >= 4
        status, preview = send_json(
            "POST",
            "/api/smart-albums/preview",
            {"min_rating": 4, "media_kind": "raw", "country": "日本"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(preview["photo_count"], 1)
        self.assertEqual(preview["sample"][0]["id"], lp_kyoto_raw)

        # Create smart album
        status, created = send_json(
            "POST",
            "/api/smart-albums",
            {
                "name": "京都高分原片",
                "description": "自动聚合京都四星以上 RAW",
                "rules": {"min_rating": 4, "media_kind": "raw", "tag_id": night_tag},
            },
        )
        self.assertEqual(status, 200)
        smart_id = created["id"]
        self.assertEqual(created["photo_count"], 1)
        self.assertEqual(created["cover"]["id"], lp_kyoto_raw)

        # List photos of smart album
        status, photos_page = get_json(
            f"/api/smart-albums/{smart_id}/logical-photos"
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in photos_page["items"]], [lp_kyoto_raw])

        # Update rules to match Live Photo in Wuhan
        status, updated = send_json(
            "PATCH",
            f"/api/smart-albums/{smart_id}",
            {"name": "武汉实况", "rules": {"media_kind": "live", "city": "武汉市"}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["name"], "武汉实况")
        self.assertEqual(updated["photo_count"], 1)
        self.assertEqual(updated["cover"]["id"], lp_wuhan_live)

        # Delete smart album without touching Logical Photos
        status, deleted = send_json("DELETE", f"/api/smart-albums/{smart_id}")
        self.assertEqual(status, 200)
        self.assertTrue(deleted["deleted"])

        with self.SessionLocal() as session:
            remaining = session.scalar(select(func.count()).select_from(LogicalPhoto))
            self.assertEqual(remaining, 2)


if __name__ == "__main__":
    unittest.main()
