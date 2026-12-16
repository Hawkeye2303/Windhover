"""v0.46.4 (review C-2, D-3): a failure at start is written to error.log and shown in a
plain message; a database from a newer version is reported, never changed; a setting of
the wrong type takes its default with a log line instead of stopping the start. Temporary
folders only, never the real userdata."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication
except ImportError:   # pragma: no cover
    QApplication = None

from windhover import APP_NAME, errorlog
from windhover.config.settings import Settings
from windhover.storage import SCHEMA_VERSION


class ErrorLogTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.d = Path(self._dir.name)

    def test_a_large_log_keeps_its_newest_half(self):
        log = self.d / errorlog.LOG_NAME
        log.write_text("".join(f"line {i:06d}\n" for i in range(30_000)), encoding="utf-8")
        errorlog.trim(log, limit=200_000)
        text = log.read_text(encoding="utf-8")
        self.assertLessEqual(len(text), 100_000)
        self.assertTrue(text.startswith("line "))          # cut at a line start
        self.assertTrue(text.endswith("line 029999\n"))    # the newest lines kept
        errorlog.trim(log, limit=200_000)                  # small now: left alone
        self.assertEqual(log.read_text(encoding="utf-8"), text)

    def test_without_a_console_errors_go_to_the_log(self):
        saved = sys.stderr, sys.excepthook
        sys.stderr = None   # as under pythonw
        try:
            path = errorlog.start(self.d)
            print("tracking error: something", file=sys.stderr)
            try:
                raise ValueError("uncaught at start")
            except ValueError:
                sys.excepthook(*sys.exc_info())
        finally:
            stream = sys.stderr
            sys.stderr, sys.excepthook = saved
            if stream is not None and stream is not saved[0]:
                stream.close()
        text = path.read_text(encoding="utf-8")
        self.assertIn("tracking error: something", text)
        self.assertIn("ValueError: uncaught at start", text)


class WrongTypeSettingsTests(unittest.TestCase):
    def test_a_wrong_type_takes_its_default_with_a_log_line(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            path.write_text(json.dumps({
                "idle_timeout_minutes": "ten", "overlay_x": "left", "my_characters": 5,
                "league": 7, "overlay_y": 300.0, "pob_idle_minutes": 10,
                "trade_contact": "me@example.com"}), encoding="utf-8")
            s = Settings.load(path)
            default = Settings()
            self.assertEqual((s.idle_timeout_minutes, s.overlay_x, s.my_characters, s.league),
                             (default.idle_timeout_minutes, None, default.my_characters, ""))
            self.assertEqual((s.overlay_y, type(s.overlay_y)), (300, int))   # whole float: fixed
            self.assertEqual(s.trade_contact, "me@example.com")               # good ones kept
            log = (Path(d) / errorlog.LOG_NAME).read_text(encoding="utf-8")
            for part in ("idle_timeout_minutes = 'ten'", "overlay_x = 'left'",
                         "my_characters = 5", "league = 7"):
                self.assertIn(part, log)
            self.assertNotIn("trade_contact", log)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class StartFailureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.d = Path(self._dir.name)
        self.settings = self.d / "settings.json"
        Settings(client_txt=str(self.d / "Client.txt"), league="Standard",
                 pob_builds_folder=str(self.d)).save(self.settings)
        self.db = self.d / "windhover.db"

    def start(self):
        """OverlayApp as main() builds it (temp paths, fake hotkeys); the failure goes
        through main()'s start_failed with a stand-in for the message box."""
        from windhover.config.startup import StartWithWindows
        from windhover.ui.app import OverlayApp, start_failed
        from tests.test_hotkeys import FakeBackend
        from tests.test_ui import FakeRunKey
        shown = []
        try:
            app = OverlayApp(self.qt, settings_path=self.settings, db_path=self.db,
                             hotkey_backend=FakeBackend(),
                             startup=StartWithWindows(FakeRunKey(), command='"x" -m y'))
        except Exception as exc:
            start_failed(exc, self.d, show=shown.append)
            return None, shown
        self.addCleanup(app.quit)
        return app, shown

    def test_a_damaged_database_is_shown_and_logged(self):
        self.db.write_bytes(b"this is not a database" * 100)
        app, shown = self.start()
        self.assertIsNone(app)
        self.assertEqual(len(shown), 1)
        log = self.d / errorlog.LOG_NAME
        self.assertTrue(shown[0].startswith(f"{APP_NAME} could not start."))
        self.assertIn("The database could not be opened: file is not a database.", shown[0])
        self.assertIn(str(log), shown[0])
        text = log.read_text(encoding="utf-8")
        self.assertIn("could not start", text)
        self.assertIn("Traceback", text)
        self.assertIn("file is not a database", text)

    def test_a_newer_database_is_reported_and_left_unchanged(self):
        db = sqlite3.connect(self.db)
        db.execute("PRAGMA journal_mode = wal")
        db.execute("CREATE TABLE future (x)")
        db.commit()
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        db.commit()
        db.close()
        before = self.db.read_bytes()
        app, shown = self.start()
        self.assertIsNone(app)
        self.assertIn("was written by a newer version", shown[0])
        self.assertIn("It was not changed.", shown[0])
        self.assertEqual(self.db.read_bytes(), before)
        self.assertFalse(self.db.with_name(self.db.name + "-wal").exists())

    def test_wrong_setting_types_no_longer_stop_the_start(self):
        data = json.loads(self.settings.read_text(encoding="utf-8"))
        data.update(idle_timeout_minutes="ten", overlay_x="left", my_characters=5, league=7)
        self.settings.write_text(json.dumps(data), encoding="utf-8")
        app, shown = self.start()
        self.assertEqual(shown, [])
        self.assertIsNotNone(app)
        self.assertEqual(app.settings.overlay_x, None)
        self.assertIn("idle_timeout_minutes = 'ten'",
                      (self.d / errorlog.LOG_NAME).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
