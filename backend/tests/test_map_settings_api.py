"""Map summary and runtime settings API behavior against an isolated database."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models import (
    Album,
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoLocationClear,
    LogicalPhotoMember,
    Photo,
    Place,
    SmartAlbum,
    Trip,
)
from app.services.geocoding import GeocodingConfig, load_geocoding_config
from test_photos_api import get_json


PLACE_SUMMARY_KEYS = {
    "place_id",
    "name",
    "country",
    "region",
    "city",
    "district",
    "latitude",
    "longitude",
    "photo_count",
}
COUNTRY_SUMMARY_KEYS = {"country", "place_count", "photo_count"}
CITY_SUMMARY_KEYS = {"country", "region", "city", "place_count", "photo_count"}
COUNTS_KEYS = {
    "photos",
    "logical_photos",
    "logical_photo_members",
    "places",
    "logical_photo_locations",
    "logical_photo_location_clears",
    "albums",
    "smart_albums",
    "trips",
}
REGION_KEYS = {
    "key",
    "country",
    "region",
    "photo_count",
    "place_count",
    "latitude",
    "longitude",
    "covers",
    "places",
}
REGION_PLACE_KEYS = {
    "place_id",
    "name",
    "city",
    "latitude",
    "longitude",
    "photo_count",
    "covers",
}
REGION_COVER_KEYS = {"place_id", "thumbnail_url"}
PLACE_COVER_KEYS = {"logical_photo_id", "thumbnail_url"}
UNLOCATED_KEYS = {
    "place_id",
    "name",
    "country",
    "region",
    "city",
    "photo_count",
}
TIMELINE_YEAR_KEYS = {"key", "photo_count", "months"}
TIMELINE_MONTH_KEYS = {"key", "photo_count", "days"}
TIMELINE_DAY_KEYS = {"key", "photo_count", "covers", "locations"}
TIMELINE_COVER_KEYS = {"logical_photo_id", "thumbnail_url"}


class MapSettingsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        database_path = self.root / "map settings api.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.serial = 0

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- fixtures ----------

    def add_photo(self, *, capture_time=None, thumbnail: bool = False) -> int:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{name}",
                file_name=name,
                extension=".jpg",
                file_size=1,
                capture_time=capture_time,
                thumbnail_path=("data/thumbnails/test.webp" if thumbnail else None),
            )
            session.add(photo)
            session.commit()
            return photo.id

    def add_group(self, representative_photo_id: int, member_photo_ids: list) -> int:
        with self.SessionLocal() as session:
            logical_photo = LogicalPhoto(
                representative_photo_id=representative_photo_id,
                grouping_method="singleton",
            )
            session.add(logical_photo)
            session.flush()
            for photo_id in member_photo_ids:
                session.add(
                    LogicalPhotoMember(
                        logical_photo_id=logical_photo.id,
                        photo_id=photo_id,
                        role="standard_image",
                        match_method="singleton",
                        confidence=1.0,
                    )
                )
            session.commit()
            return logical_photo.id

    def add_logical_photo(
        self, *, capture_time=None, thumbnail: bool = False
    ) -> int:
        photo_id = self.add_photo(capture_time=capture_time, thumbnail=thumbnail)
        return self.add_group(photo_id, [photo_id])

    def representative_photo_id(self, logical_photo_id: int) -> int:
        with self.SessionLocal() as session:
            return session.scalar(
                select(LogicalPhoto.representative_photo_id).where(
                    LogicalPhoto.id == logical_photo_id
                )
            )

    def create_place(self, name: str, **fields: object) -> int:
        with self.SessionLocal() as session:
            place = Place(name=name, **fields)
            session.add(place)
            session.commit()
            return place.id

    def assign(
        self,
        logical_photo_id: int,
        place_id: int,
        *,
        source: str = "manual",
        confidence: float = 1.0,
        confirmed: bool = True,
        manual_override: bool = True,
    ) -> None:
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=place_id,
                    source=source,
                    confidence=confidence,
                    confirmed=confirmed,
                    manual_override=manual_override,
                )
            )
            session.commit()

    def snapshot_counts(self) -> tuple:
        with self.SessionLocal() as session:
            return tuple(
                session.scalar(select(func.count()).select_from(model))
                for model in (Place, LogicalPhotoLocation, LogicalPhoto)
            )

    def test_empty_map_summary_shape(self) -> None:
        status, body = get_json("/api/map/summary")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "places": [],
                "countries": [],
                "cities": [],
                "totals": {"places": 0, "photos": 0},
            },
        )

    def test_places_include_zero_assignment_places_and_expected_order(self) -> None:
        fushimi = self.create_place(
            "Fushimi Inari",
            country="Japan",
            region="Kyoto",
            city="Kyoto",
            district="Fushimi-ku",
            latitude=34.9671,
            longitude=135.7726,
        )
        empty = self.create_place(
            "Kiyomizu-dera", country="Japan", region="Kyoto", city="Kyoto"
        )
        eiffel = self.create_place(
            "Eiffel Tower", country="France", region="Ile-de-France", city="Paris"
        )
        unknown = self.create_place("Unknown place")

        first_photo = self.add_logical_photo()
        second_photo = self.add_logical_photo()
        self.assign(first_photo, fushimi)
        self.assign(
            second_photo,
            fushimi,
            source="reverse_geocode",
            confidence=0.7,
            confirmed=False,
            manual_override=False,
        )
        self.assign(self.add_logical_photo(), eiffel)
        self.assign(self.add_logical_photo(), unknown)

        status, body = get_json("/api/map/summary")
        self.assertEqual(status, 200)
        self.assertEqual(
            [place["place_id"] for place in body["places"]],
            [fushimi, eiffel, unknown, empty],
        )
        for place in body["places"]:
            self.assertEqual(set(place), PLACE_SUMMARY_KEYS)
        by_id = {place["place_id"]: place for place in body["places"]}
        self.assertEqual(by_id[fushimi]["photo_count"], 2)
        self.assertEqual(by_id[empty]["photo_count"], 0)
        self.assertEqual(
            (
                by_id[fushimi]["country"],
                by_id[fushimi]["region"],
                by_id[fushimi]["city"],
                by_id[fushimi]["district"],
            ),
            ("Japan", "Kyoto", "Kyoto", "Fushimi-ku"),
        )
        self.assertAlmostEqual(by_id[fushimi]["latitude"], 34.9671)
        self.assertAlmostEqual(by_id[fushimi]["longitude"], 135.7726)

    def test_countries_and_cities_aggregate_manual_and_auto_assignments(self) -> None:
        fushimi = self.create_place(
            "Fushimi Inari", country="Japan", region="Kyoto", city="Kyoto"
        )
        kiyomizu = self.create_place(
            "Kiyomizu-dera", country="Japan", region="Kyoto", city="Kyoto"
        )
        eiffel = self.create_place(
            "Eiffel Tower", country="France", region="Ile-de-France", city="Paris"
        )
        self.assign(self.add_logical_photo(), fushimi)
        self.assign(
            self.add_logical_photo(),
            fushimi,
            source="reverse_geocode",
            confidence=0.6,
            confirmed=False,
            manual_override=False,
        )
        self.assign(
            self.add_logical_photo(),
            eiffel,
            source="gps",
            confidence=0.9,
            confirmed=True,
            manual_override=False,
        )

        body = get_json("/api/map/summary")[1]
        for country in body["countries"]:
            self.assertEqual(set(country), COUNTRY_SUMMARY_KEYS)
        self.assertEqual(
            body["countries"],
            [
                {"country": "Japan", "place_count": 2, "photo_count": 2},
                {"country": "France", "place_count": 1, "photo_count": 1},
            ],
        )
        for city in body["cities"]:
            self.assertEqual(set(city), CITY_SUMMARY_KEYS)
        self.assertEqual(
            body["cities"],
            [
                {
                    "country": "Japan",
                    "region": "Kyoto",
                    "city": "Kyoto",
                    "place_count": 2,
                    "photo_count": 2,
                },
                {
                    "country": "France",
                    "region": "Ile-de-France",
                    "city": "Paris",
                    "place_count": 1,
                    "photo_count": 1,
                },
            ],
        )
        self.assertIsNotNone(kiyomizu)
        self.assertEqual(
            body["totals"], {"places": 3, "photos": 3}
        )

    def test_places_without_country_are_only_in_places_list(self) -> None:
        unknown = self.create_place("Unknown place")
        japan = self.create_place("Somewhere", country="Japan", city="Tokyo")
        self.assign(self.add_logical_photo(), unknown)
        self.assign(self.add_logical_photo(), japan)

        body = get_json("/api/map/summary")[1]
        self.assertEqual(
            {place["place_id"] for place in body["places"]}, {unknown, japan}
        )
        self.assertEqual(
            body["countries"],
            [{"country": "Japan", "place_count": 1, "photo_count": 1}],
        )
        self.assertEqual(
            body["cities"],
            [
                {
                    "country": "Japan",
                    "region": None,
                    "city": "Tokyo",
                    "place_count": 1,
                    "photo_count": 1,
                }
            ],
        )
        self.assertEqual(body["totals"], {"places": 2, "photos": 2})

    def test_places_ordering_ties_by_name(self) -> None:
        beta = self.create_place("Beta place")
        alpha = self.create_place("Alpha place")
        body = get_json("/api/map/summary")[1]
        self.assertEqual(
            [place["place_id"] for place in body["places"]], [alpha, beta]
        )

    def test_map_summary_is_read_only(self) -> None:
        place = self.create_place("Place", country="Japan", city="Kyoto")
        self.assign(self.add_logical_photo(), place)
        before = self.snapshot_counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for _ in range(3):
                self.assertEqual(get_json("/api/map/summary")[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)

    # ---------- settings ----------

    def settings_get(self) -> tuple:
        return get_json("/api/settings")

    def test_settings_shape_paths_and_empty_counts(self) -> None:
        project_root = self.root / "project with space"
        database_path = self.root / "data dir" / "photolibrary.db"
        database_path.parent.mkdir(parents=True)
        database_path.write_bytes(b"0123456789")
        with patch("app.api.settings.PROJECT_ROOT", project_root), patch(
            "app.api.settings.DATABASE_PATH", database_path
        ):
            status, body = self.settings_get()
        self.assertEqual(status, 200)
        self.assertEqual(
            set(body),
            {
                "version",
                "database_path",
                "database_size_bytes",
                "thumbnail_dir",
                "counts",
                "geocoding",
            },
        )
        self.assertEqual(body["version"], "0.1.0")
        self.assertEqual(body["database_path"], str(database_path.resolve()))
        self.assertEqual(body["database_size_bytes"], 10)
        self.assertTrue(Path(body["database_path"]).is_absolute())
        self.assertEqual(
            body["thumbnail_dir"],
            str((project_root / "data" / "thumbnails").resolve()),
        )
        self.assertTrue(Path(body["thumbnail_dir"]).is_absolute())
        self.assertEqual(set(body["counts"]), COUNTS_KEYS)
        self.assertEqual(body["counts"], {key: 0 for key in COUNTS_KEYS})
        self.assertEqual(
            set(body["geocoding"]), {"enabled", "endpoint", "min_interval_seconds"}
        )

    def test_settings_counts_reflect_database(self) -> None:
        with self.SessionLocal() as session:
            photo = Photo(
                file_path="C:\\test\\counted.jpg",
                file_name="counted.jpg",
                extension=".jpg",
                file_size=1,
            )
            session.add(photo)
            session.flush()
            logical_photo = LogicalPhoto(
                representative_photo_id=photo.id, grouping_method="singleton"
            )
            session.add(logical_photo)
            session.flush()
            session.add(
                LogicalPhotoMember(
                    logical_photo_id=logical_photo.id,
                    photo_id=photo.id,
                    role="standard_image",
                    match_method="singleton",
                    confidence=1.0,
                )
            )
            place = Place(name="Kyoto", country="Japan", city="Kyoto")
            session.add(place)
            session.flush()
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo.id,
                    place_id=place.id,
                    source="manual",
                    confidence=1.0,
                    confirmed=True,
                    manual_override=True,
                )
            )
            cleared_photo = Photo(
                file_path="C:\\test\\cleared.jpg",
                file_name="cleared.jpg",
                extension=".jpg",
                file_size=1,
            )
            session.add(cleared_photo)
            session.flush()
            cleared_logical = LogicalPhoto(
                representative_photo_id=cleared_photo.id,
                grouping_method="singleton",
            )
            session.add(cleared_logical)
            session.flush()
            session.add(
                LogicalPhotoMember(
                    logical_photo_id=cleared_logical.id,
                    photo_id=cleared_photo.id,
                    role="standard_image",
                    match_method="singleton",
                    confidence=1.0,
                )
            )
            session.add(
                LogicalPhotoLocationClear(logical_photo_id=cleared_logical.id)
            )
            session.add(Album(name="Album"))
            session.add(SmartAlbum(name="Smart", rules_json='{"favorite": true}'))
            session.add(Trip(name="Trip"))
            session.commit()

        status, body = self.settings_get()
        self.assertEqual(status, 200)
        self.assertEqual(
            body["counts"],
            {
                "photos": 2,
                "logical_photos": 2,
                "logical_photo_members": 2,
                "places": 1,
                "logical_photo_locations": 1,
                "logical_photo_location_clears": 1,
                "albums": 1,
                "smart_albums": 1,
                "trips": 1,
            },
        )

    def test_settings_missing_database_file_reports_zero_bytes(self) -> None:
        missing_path = self.root / "missing" / "photolibrary.db"
        with patch("app.api.settings.DATABASE_PATH", missing_path):
            status, body = self.settings_get()
        self.assertEqual(status, 200)
        self.assertEqual(body["database_size_bytes"], 0)
        self.assertEqual(body["database_path"], str(missing_path.resolve()))

    def test_settings_geocoding_default_is_disabled_and_offline(self) -> None:
        self.assertFalse(load_geocoding_config(environ={}).enabled)
        with patch(
            "app.api.settings.load_geocoding_config",
            return_value=GeocodingConfig(),
        ):
            status, body = self.settings_get()
        self.assertEqual(status, 200)
        self.assertEqual(
            body["geocoding"],
            {
                "enabled": False,
                "endpoint": "https://nominatim.openstreetmap.org/reverse",
                "min_interval_seconds": 1.0,
            },
        )

    def test_settings_geocoding_reports_configured_values(self) -> None:
        configured = GeocodingConfig(
            enabled=True,
            endpoint="https://example.test/reverse",
            min_interval_seconds=2.5,
        )
        with patch(
            "app.api.settings.load_geocoding_config", return_value=configured
        ):
            status, body = self.settings_get()
        self.assertEqual(status, 200)
        self.assertEqual(
            body["geocoding"],
            {
                "enabled": True,
                "endpoint": "https://example.test/reverse",
                "min_interval_seconds": 2.5,
            },
        )

    def test_settings_is_read_only(self) -> None:
        place = self.create_place("Place", country="Japan", city="Kyoto")
        self.assign(self.add_logical_photo(), place)
        before = self.snapshot_counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for _ in range(3):
                self.assertEqual(self.settings_get()[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)


    # ---------- map regions ----------

    def test_empty_map_regions_shape(self) -> None:
        status, body = get_json("/api/map/regions")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "regions": [],
                "unlocated": [],
                "totals": {"regions": 0, "places": 0, "photos": 0},
            },
        )

    def test_map_regions_grouping_fallbacks_counts_and_order(self) -> None:
        fushimi = self.create_place(
            "Fushimi Inari", country="Japan", region="Kyoto", city="Kyoto"
        )
        kiyomizu = self.create_place(
            "Kiyomizu-dera", country="Japan", region="Kyoto", city="Kyoto"
        )
        osaka = self.create_place(
            "Osaka Castle", country="Japan", region="Osaka", city="Osaka"
        )
        tokyo = self.create_place("Tokyo Tower", country="Japan", city="Tokyo")
        australia = self.create_place("Sydney Opera", country="Australia")
        unknown = self.create_place("Unknown place")

        self.assign(self.add_logical_photo(), fushimi)
        self.assign(self.add_logical_photo(), fushimi)
        self.assign(self.add_logical_photo(), osaka)
        self.assign(self.add_logical_photo(), tokyo)
        self.assign(self.add_logical_photo(), australia)
        self.assign(self.add_logical_photo(), unknown)

        status, body = get_json("/api/map/regions")
        self.assertEqual(status, 200)
        self.assertEqual(
            [region["key"] for region in body["regions"]],
            ["Japan/Kyoto", "Australia", "Japan/Osaka", "Japan/Tokyo"],
        )
        kyoto = body["regions"][0]
        self.assertEqual(set(kyoto), REGION_KEYS)
        self.assertEqual((kyoto["country"], kyoto["region"]), ("Japan", "Kyoto"))
        self.assertEqual((kyoto["photo_count"], kyoto["place_count"]), (2, 2))
        self.assertEqual(
            [place["place_id"] for place in kyoto["places"]], [fushimi, kiyomizu]
        )
        for place in kyoto["places"]:
            self.assertEqual(set(place), REGION_PLACE_KEYS)
        australia_region = body["regions"][1]
        self.assertEqual(
            (australia_region["country"], australia_region["region"]),
            ("Australia", None),
        )
        tokyo_region = body["regions"][3]
        self.assertEqual(
            (tokyo_region["country"], tokyo_region["region"]), ("Japan", "Tokyo")
        )
        self.assertEqual(
            [item["place_id"] for item in body["unlocated"]], [unknown]
        )
        self.assertEqual(set(body["unlocated"][0]), UNLOCATED_KEYS)
        self.assertEqual(
            (
                body["unlocated"][0]["country"],
                body["unlocated"][0]["region"],
                body["unlocated"][0]["city"],
            ),
            (None, None, None),
        )
        self.assertEqual(
            body["totals"], {"regions": 4, "places": 6, "photos": 6}
        )

    def test_map_regions_centroid_and_place_ordering(self) -> None:
        north = self.create_place(
            "North", country="Japan", region="Kyoto",
            latitude=10.0, longitude=20.0,
        )
        south = self.create_place(
            "South", country="Japan", region="Kyoto",
            latitude=30.0, longitude=40.0,
        )
        missing = self.create_place("Missing coords", country="Japan", region="Kyoto")
        lonely = self.create_place("Lonely", country="Iceland", region="Capital")
        self.assign(self.add_logical_photo(), north)
        self.assign(self.add_logical_photo(), north)

        body = get_json("/api/map/regions")[1]
        by_key = {region["key"]: region for region in body["regions"]}
        kyoto = by_key["Japan/Kyoto"]
        self.assertAlmostEqual(kyoto["latitude"], 20.0)
        self.assertAlmostEqual(kyoto["longitude"], 30.0)
        self.assertEqual(
            [place["place_id"] for place in kyoto["places"]],
            [north, missing, south],
        )
        iceland = by_key["Iceland/Capital"]
        self.assertIsNone(iceland["latitude"])
        self.assertIsNone(iceland["longitude"])
        self.assertEqual([place["place_id"] for place in iceland["places"]], [lonely])
        self.assertEqual(iceland["photo_count"], 0)

    def test_map_regions_covers_limits_and_order(self) -> None:
        big = self.create_place("Big place", country="Japan", region="Kyoto")
        small = self.create_place("Small place", country="Japan", region="Kyoto")
        times = [
            datetime(2020, 1, 1),
            datetime(2026, 1, 1, 10, 0),
            datetime(2026, 1, 2, 10, 0),
            datetime(2026, 1, 3, 10, 0),
        ]
        big_ids = []
        for capture_time in times:
            logical_photo_id = self.add_logical_photo(
                capture_time=capture_time, thumbnail=True
            )
            self.assign(logical_photo_id, big)
            big_ids.append(logical_photo_id)
        hidden = self.add_logical_photo(capture_time=datetime(2027, 1, 1))
        self.assign(hidden, big)
        small_id = self.add_logical_photo(
            capture_time=datetime(2021, 1, 1), thumbnail=True
        )
        self.assign(small_id, small)

        body = get_json("/api/map/regions")[1]
        region = body["regions"][0]
        self.assertEqual(region["key"], "Japan/Kyoto")
        self.assertEqual(region["photo_count"], 6)

        big_place = region["places"][0]
        self.assertEqual(big_place["place_id"], big)
        self.assertEqual(big_place["photo_count"], 5)
        self.assertEqual(
            [cover["logical_photo_id"] for cover in big_place["covers"]],
            [big_ids[3], big_ids[2], big_ids[1]],
        )
        for cover in big_place["covers"]:
            self.assertEqual(set(cover), PLACE_COVER_KEYS)
            self.assertEqual(
                cover["thumbnail_url"],
                f"/api/photos/{self.representative_photo_id(cover['logical_photo_id'])}/thumbnail",
            )

        small_place = region["places"][1]
        self.assertEqual(small_place["place_id"], small)
        self.assertEqual(
            [cover["logical_photo_id"] for cover in small_place["covers"]],
            [small_id],
        )

        region_covers = region["covers"]
        self.assertEqual(len(region_covers), 3)
        self.assertEqual(
            [cover["place_id"] for cover in region_covers], [big, big, big]
        )
        for cover in region_covers:
            self.assertEqual(set(cover), REGION_COVER_KEYS)
        self.assertEqual(
            [cover["thumbnail_url"] for cover in region_covers],
            [
                f"/api/photos/{self.representative_photo_id(big_ids[3])}/thumbnail",
                f"/api/photos/{self.representative_photo_id(big_ids[2])}/thumbnail",
                f"/api/photos/{self.representative_photo_id(big_ids[1])}/thumbnail",
            ],
        )

    def test_map_regions_cover_sampling_ties_use_place_id(self) -> None:
        zeta = self.create_place("Zeta", country="Japan", region="Kyoto")
        alpha = self.create_place("Alpha", country="Japan", region="Kyoto")
        zeta_photo = self.add_logical_photo(
            capture_time=datetime(2026, 1, 1), thumbnail=True
        )
        alpha_photo = self.add_logical_photo(
            capture_time=datetime(2026, 1, 2), thumbnail=True
        )
        self.assign(zeta_photo, zeta)
        self.assign(alpha_photo, alpha)

        region = get_json("/api/map/regions")[1]["regions"][0]
        self.assertEqual(
            [place["place_id"] for place in region["places"]], [alpha, zeta]
        )
        self.assertEqual(
            [cover["place_id"] for cover in region["covers"]], [zeta, alpha]
        )

    def test_map_regions_unlocated_and_totals(self) -> None:
        unlocated_a = self.create_place("Zeta unlocated")
        unlocated_b = self.create_place("Alpha unlocated")
        kyoto = self.create_place("Kyoto place", country="Japan", region="Kyoto")
        self.assign(self.add_logical_photo(), unlocated_a)
        self.assign(self.add_logical_photo(), unlocated_a)
        self.assign(self.add_logical_photo(), kyoto)

        body = get_json("/api/map/regions")[1]
        self.assertEqual(
            [place["place_id"] for place in body["unlocated"]],
            [unlocated_a, unlocated_b],
        )
        self.assertEqual(
            [place["photo_count"] for place in body["unlocated"]], [2, 0]
        )
        self.assertEqual(
            [place["name"] for place in body["unlocated"]],
            ["Zeta unlocated", "Alpha unlocated"],
        )
        self.assertEqual(
            body["totals"], {"regions": 1, "places": 3, "photos": 3}
        )

    def test_map_regions_is_read_only(self) -> None:
        place = self.create_place("Read only", country="Japan", region="Kyoto")
        self.assign(self.add_logical_photo(thumbnail=True), place)
        before = self.snapshot_counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for _ in range(3):
                self.assertEqual(get_json("/api/map/regions")[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)

    # ---------- timeline summary ----------

    def test_empty_timeline_summary_shape(self) -> None:
        status, body = get_json("/api/timeline/summary")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "years": [],
                "unknown": {"photo_count": 0, "covers": []},
                "total": 0,
            },
        )

    def test_timeline_grouping_counts_and_order(self) -> None:
        self.add_logical_photo(capture_time=datetime(2026, 9, 5, 14, 0, 0))
        self.add_logical_photo(capture_time=datetime(2026, 9, 5, 9, 0, 0))
        self.add_logical_photo(capture_time=datetime(2026, 9, 3, 23, 59, 59))
        self.add_logical_photo(capture_time=datetime(2026, 7, 20, 0, 0, 0))
        self.add_logical_photo(capture_time=datetime(2025, 12, 31, 12, 0, 0))
        self.add_logical_photo()
        self.add_logical_photo()

        status, body = get_json("/api/timeline/summary")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"years", "unknown", "total"})
        self.assertEqual(body["total"], 7)
        self.assertEqual(
            body["unknown"], {"photo_count": 2, "covers": []}
        )
        self.assertEqual(
            [year["key"] for year in body["years"]], ["2026", "2025"]
        )
        year_2026 = body["years"][0]
        self.assertEqual(set(year_2026), TIMELINE_YEAR_KEYS)
        self.assertEqual(year_2026["photo_count"], 4)
        self.assertEqual(
            [month["key"] for month in year_2026["months"]],
            ["2026-09", "2026-07"],
        )
        september = year_2026["months"][0]
        self.assertEqual(set(september), TIMELINE_MONTH_KEYS)
        self.assertEqual(september["photo_count"], 3)
        self.assertEqual(
            [day["key"] for day in september["days"]],
            ["2026-09-05", "2026-09-03"],
        )
        first_day = september["days"][0]
        self.assertEqual(set(first_day), TIMELINE_DAY_KEYS)
        self.assertEqual(first_day["photo_count"], 2)
        self.assertEqual(september["days"][1]["photo_count"], 1)
        self.assertEqual(
            year_2026["months"][1]["days"][0]["key"], "2026-07-20"
        )
        self.assertEqual(
            body["years"][1]["months"][0]["days"][0]["key"], "2025-12-31"
        )

    def test_timeline_covers_limit_order_and_thumbnails(self) -> None:
        times = [
            datetime(2026, 9, 5, 8, 0),
            datetime(2026, 9, 5, 10, 0),
            datetime(2026, 9, 5, 12, 0),
            datetime(2026, 9, 5, 9, 0),
        ]
        logical_ids = [
            self.add_logical_photo(capture_time=capture_time, thumbnail=True)
            for capture_time in times
        ]
        self.add_logical_photo(capture_time=datetime(2026, 9, 5, 23, 0))
        self.add_logical_photo(capture_time=None, thumbnail=True)

        body = get_json("/api/timeline/summary")[1]
        day = body["years"][0]["months"][0]["days"][0]
        self.assertEqual(day["key"], "2026-09-05")
        self.assertEqual(day["photo_count"], 5)
        expected = [logical_ids[2], logical_ids[1], logical_ids[3]]
        self.assertEqual(
            [cover["logical_photo_id"] for cover in day["covers"]], expected
        )
        for cover in day["covers"]:
            self.assertEqual(set(cover), TIMELINE_COVER_KEYS)
            self.assertEqual(
                cover["thumbnail_url"],
                f"/api/photos/{self.representative_photo_id(cover['logical_photo_id'])}/thumbnail",
            )
        self.assertEqual(
            body["unknown"], {"photo_count": 1, "covers": []}
        )
        self.assertEqual(body["total"], 6)

    def test_timeline_uses_representative_capture_time(self) -> None:
        representative = self.add_photo(
            capture_time=datetime(2026, 9, 5, 10, 0, 0), thumbnail=True
        )
        member = self.add_photo(capture_time=datetime(2026, 9, 7, 10, 0, 0))
        logical_photo_id = self.add_group(representative, [representative, member])

        body = get_json("/api/timeline/summary")[1]
        self.assertEqual(body["total"], 1)
        self.assertEqual([year["key"] for year in body["years"]], ["2026"])
        months = body["years"][0]["months"]
        self.assertEqual([month["key"] for month in months], ["2026-09"])
        self.assertEqual(
            [day["key"] for day in months[0]["days"]], ["2026-09-05"]
        )
        covers = months[0]["days"][0]["covers"]
        self.assertEqual(
            covers,
            [
                {
                    "logical_photo_id": logical_photo_id,
                    "thumbnail_url": f"/api/photos/{representative}/thumbnail",
                }
            ],
        )
        self.assertEqual(body["unknown"], {"photo_count": 0, "covers": []})

    def test_timeline_is_read_only(self) -> None:
        place = self.create_place("Timeline place", country="Japan", region="Kyoto")
        self.assign(
            self.add_logical_photo(
                capture_time=datetime(2026, 9, 5, 10, 0, 0), thumbnail=True
            ),
            place,
        )
        before = self.snapshot_counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for _ in range(3):
                self.assertEqual(get_json("/api/timeline/summary")[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)

if __name__ == "__main__":
    unittest.main()
