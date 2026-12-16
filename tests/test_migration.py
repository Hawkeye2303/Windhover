"""The rename's migration (v0.62.0, the maintainer's prompt of 2026-12-10, Part 8): userdata file
names after a backup, once, the old files left until the next start; the Start with Windows
entry replaced, never doubled; the old package's alias removed (1.0.1.42)."""
import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import APP_NAME, migration
from windhover.config.startup import StartWithWindows
from tests.test_ui import FakeRunKey

OLD = migration.OLD_PACKAGE
DAY = date(2026, 12, 10)


def database(path: Path, rows: int, wal: bool = False) -> None:
    db = sqlite3.connect(path)
    if wal:
        db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, area TEXT)")
    db.executemany("INSERT INTO runs (area) VALUES (?)", [(f"Map{i}",) for i in range(rows)])
    db.commit()
    if not wal:
        db.close()
    return db


def count(path: Path) -> int:
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return db.execute("SELECT count(*) FROM runs").fetchone()[0]
    finally:
        db.close()


class UserdataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "userdata"
        (self.folder / "backups").mkdir(parents=True)

    def old_userdata(self, wal=False):
        f = self.folder
        held = database(f / f"{OLD}.db", 7, wal=wal)
        database(f / f"{OLD}.backup-2026-12-05.db", 2)
        database(f / "backups" / f"{OLD}-20261209-184600.db", 5)
        (f / "settings.json").write_text(json.dumps({"league": "Standard"}), encoding="utf-8")
        (f / "settings.full.json").write_text("{}", encoding="utf-8")
        (f / "regex.json").write_text("{}", encoding="utf-8")
        return held

    def test_copies_after_a_backup_once_and_leaves_the_old_files(self):
        held = self.old_userdata(wal=True)   # an open connection: rows still in the WAL
        self.addCleanup(held.close)
        f = self.folder
        data = migration.migrate_userdata(f, today=DAY)
        self.assertEqual(data["state"], "copied")
        self.assertEqual(count(f / "windhover.db"), 7)                     # WAL included
        self.assertEqual(count(f / "windhover.backup-2026-12-05.db"), 2)
        self.assertEqual(count(f / "backups" / "windhover-20261209-184600.db"), 5)
        backup = f / "backups" / "before-rename-2026-12-10"
        self.assertEqual(count(backup / f"{OLD}.db"), 7)
        self.assertEqual(count(backup / "backups" / f"{OLD}-20261209-184600.db"), 5)
        self.assertTrue((backup / "settings.json").is_file())
        self.assertTrue((backup / "settings.full.json").is_file())
        for old in (f / f"{OLD}.db", f / "backups" / f"{OLD}-20261209-184600.db"):
            self.assertTrue(old.is_file(), old)                           # left for now
        self.assertEqual(json.loads((f / "settings.json").read_text(encoding="utf-8")),
                         {"league": "Standard"})                          # untouched
        self.assertEqual(list(f.rglob("*.part")), [])
        self.assertIsNone(migration.migrate_userdata(f, today=DAY))      # once

    def test_the_old_files_go_only_after_the_next_start(self):
        self.old_userdata()
        f = self.folder
        migration.migrate_userdata(f, today=DAY)
        self.assertEqual(migration.after_start(f), "started")            # the migrating start
        self.assertTrue((f / f"{OLD}.db").is_file())
        self.assertEqual(migration.after_start(f), "done")               # the next one
        self.assertEqual(sorted(p.name for p in f.rglob(f"{OLD}*")
                                if "before-rename" not in str(p)), [])
        self.assertEqual(count(f / "windhover.db"), 7)
        self.assertEqual(count(f / "backups" / "before-rename-2026-12-10" / f"{OLD}.db"), 7)
        self.assertEqual(migration.after_start(f), "done")               # nothing more
        self.assertIsNone(migration.migrate_userdata(f))

    def test_nothing_to_do_for_new_or_empty_userdata(self):
        self.assertIsNone(migration.migrate_userdata(self.folder))
        self.assertFalse((self.folder / migration.MARKER).exists())
        database(self.folder / "windhover.db", 3)
        self.assertIsNone(migration.migrate_userdata(self.folder))
        self.assertEqual(migration.after_start(self.folder), "")

    def test_an_existing_new_database_is_never_overwritten(self):
        self.old_userdata()
        database(self.folder / "windhover.db", 1)
        data = migration.migrate_userdata(self.folder, today=DAY)
        self.assertEqual(count(self.folder / "windhover.db"), 1)
        self.assertNotIn("windhover.db", data["new"])

    def test_a_failed_copy_leaves_no_half_files_and_no_marker(self):
        self.old_userdata()
        real = migration._copy

        def copy(source, target):
            if target.name.startswith("windhover-"):
                raise OSError("disk full")
            real(source, target)
        with mock.patch.object(migration, "_copy", copy):
            with self.assertRaises(OSError):
                migration.migrate_userdata(self.folder, today=DAY)
        self.assertFalse((self.folder / migration.MARKER).exists())
        self.assertEqual(sorted(p.name for p in self.folder.rglob("windhover*")), [])
        self.assertTrue((self.folder / f"{OLD}.db").is_file())
        migration.migrate_userdata(self.folder, today=DAY)               # tried again
        self.assertTrue((self.folder / "backups" / "before-rename-2026-12-10-2").is_dir())
        self.assertEqual(count(self.folder / "windhover.db"), 7)


class StartupEntryTests(unittest.TestCase):
    NEW = '"C:\\Example\\.venv\\Scripts\\pythonw.exe" -m windhover'
    OLD_HERE = '"C:\\Example\\.venv\\Scripts\\pythonw.exe" -m ' + OLD
    OLD_ELSEWHERE = '"D:\\Moved\\.venv\\Scripts\\pythonw.exe" -m ' + OLD

    def test_an_old_entry_of_this_interpreter_is_replaced_not_doubled(self):
        for name in (APP_NAME, "Old Name"):
            key = FakeRunKey({name: self.OLD_HERE, "OtherApp": "other.exe"})
            startup = StartWithWindows(key, command=self.NEW)
            self.assertTrue(startup.enabled)                 # an old command is ours
            self.assertTrue(migration.update_startup(startup))
            self.assertEqual(key.entries, {APP_NAME: self.NEW, "OtherApp": "other.exe"})
            self.assertTrue(startup.up_to_date)
            self.assertFalse(migration.update_startup(startup))   # once

    def test_other_entries_are_left_alone(self):
        for entries in ({}, {"OtherApp": "other.exe"}, {APP_NAME: self.NEW},
                        {"Old Name": self.OLD_ELSEWHERE}):
            key = FakeRunKey(entries)
            self.assertFalse(migration.update_startup(StartWithWindows(key, command=self.NEW)))
            self.assertEqual(key.entries, entries)
        key = FakeRunKey({"Old Name": self.OLD_ELSEWHERE})
        startup = StartWithWindows(key, command=self.NEW)
        self.assertTrue(startup.enabled)                     # shown ticked, "older location"
        self.assertFalse(startup.up_to_date)
        startup.set_enabled(True)                            # untick and tick: one entry
        self.assertEqual(key.entries, {APP_NAME: self.NEW})


class OldNameTests(unittest.TestCase):
    def test_the_old_package_is_gone(self):
        """1.0.1.42: the alias that started the app under the old name was removed (nothing
        imported it); the migration keeps the old names it needs as strings."""
        self.assertFalse((Path(migration.__file__).parents[1] / OLD).exists())

    def test_the_old_pipe_name(self):
        self.assertTrue(migration.old_server_name().startswith(migration.OLD_SERVER_PREFIX))


if __name__ == "__main__":
    unittest.main()
