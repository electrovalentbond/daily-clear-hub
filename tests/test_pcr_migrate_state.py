import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.pcr_migrate_state import migrate


class PcrMigrationTests(unittest.TestCase):
    def test_migrates_prior_state_without_overwriting_new_progress(self):
        with TemporaryDirectory() as temporary:
            tools = Path(temporary)
            previous = tools / "pcr-script-old"
            project = tools / "pcr-script-new"
            receipt = tools / "pcr-automas" / "local.json"
            journal = Path("cache/daily/revival_state/account.json")
            stadium = Path("cache/game/battle_stadium/account.json")
            log = Path("cache/daily/runs/previous/summary.json")
            for path in (previous / journal, previous / stadium, previous / log, receipt):
                path.parent.mkdir(parents=True, exist_ok=True)
            (previous / "daily_task.py").touch()
            (previous / journal).write_text('{"pending":true}', encoding="utf-8")
            (previous / stadium).write_text('{"selected":1}', encoding="utf-8")
            (previous / log).write_text("{}", encoding="utf-8")
            receipt.write_text(json.dumps({"pcr_root": str(previous)}), encoding="utf-8")

            migrate(tools, project)
            self.assertEqual((project / journal).read_bytes(), (previous / journal).read_bytes())
            self.assertEqual((project / stadium).read_bytes(), (previous / stadium).read_bytes())
            self.assertFalse((project / log).exists())

            (project / journal).write_text('{"pending":false}', encoding="utf-8")
            migrate(tools, project)
            self.assertEqual(json.loads((project / journal).read_text(encoding="utf-8")), {"pending": False})

    def test_finds_legacy_archive_layout_without_a_receipt(self):
        with TemporaryDirectory() as temporary:
            tools = Path(temporary)
            previous = tools / "pcr-script" / "pcr-script-old"
            project = tools / "pcr-script-new"
            journal = Path("cache/daily/revival_state/account.json")
            (previous / journal).parent.mkdir(parents=True)
            (previous / "daily_task.py").touch()
            (previous / journal).write_text("{}", encoding="utf-8")

            migrate(tools, project)

            self.assertTrue((project / journal).is_file())

    def test_repairs_cache_after_receipt_already_points_to_new_revision(self):
        with TemporaryDirectory() as temporary:
            tools = Path(temporary)
            previous = tools / "pcr-script" / "pcr-script-old"
            project = tools / "pcr-script-new"
            receipt = tools / "pcr-automas" / "local.json"
            database = Path("cache/redive_cn.db")
            (previous / database).parent.mkdir(parents=True)
            (previous / "daily_task.py").touch()
            receipt.parent.mkdir()
            receipt.write_text(json.dumps({"pcr_root": str(project)}), encoding="utf-8")
            with closing(sqlite3.connect(previous / database)) as connection:
                connection.execute("CREATE TABLE cache_version (value TEXT)")
                connection.execute("INSERT INTO cache_version VALUES ('old')")
                connection.commit()

            migrate(tools, project)
            with closing(sqlite3.connect(project / database)) as connection:
                self.assertEqual(connection.execute("SELECT value FROM cache_version").fetchone(), ("old",))
                connection.execute("UPDATE cache_version SET value = 'current'")
                connection.commit()

            migrate(tools, project)
            with closing(sqlite3.connect(project / database)) as connection:
                self.assertEqual(connection.execute("SELECT value FROM cache_version").fetchone(), ("current",))
