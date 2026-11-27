import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from app.core import database
from app.core.database import DATABASE_PATH, PROJECT_ROOT, SessionLocal, engine, init_db


class DatabaseSmokeTest(unittest.TestCase):
    def test_initialization_and_connection(self) -> None:
        self.assertEqual(DATABASE_PATH, PROJECT_ROOT / "data" / "photolibrary.db")

        original_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as temporary_dir:
            try:
                os.chdir(temporary_dir)
                init_db()
                init_db()
            finally:
                os.chdir(original_cwd)

        self.assertTrue(DATABASE_PATH.is_file())

        with SessionLocal() as session:
            self.assertEqual(session.execute(text("SELECT 1")).scalar_one(), 1)
        self.assertIsNone(session.get_transaction())

        with engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT 1")).scalar_one(), 1)
        self.assertTrue(connection.closed)

    def test_creates_missing_data_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            data_dir = Path(temporary_dir) / "中文 空格" / "data"
            database_path = data_dir / "photolibrary.db"
            self.assertFalse(data_dir.exists())

            isolated_engine = create_engine(
                URL.create("sqlite+pysqlite", database=str(database_path))
            )
            try:
                with patch.object(database, "DATA_DIR", data_dir), patch.object(
                    database, "engine", isolated_engine
                ):
                    database.init_db()

                self.assertTrue(database_path.is_file())
                with isolated_engine.connect() as connection:
                    self.assertEqual(connection.execute(text("SELECT 1")).scalar_one(), 1)
                self.assertTrue(connection.closed)
            finally:
                isolated_engine.dispose()


if __name__ == "__main__":
    unittest.main()
