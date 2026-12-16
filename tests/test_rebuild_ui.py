"""The Runs page's Rebuild from Client.txt (v0.49.0): the menu, reading with progress and
Cancel, the preview, Apply with its backup; the layout in every theme at 1024x640 and
1280x800 (tests/rebuild_layout.py, with the real Windows fonts, in a subprocess).

Every test runs on a fixed clock (`fixed_clock`, FIXED_NOW, an evening): with the real
time the test session, started 80 minutes before "now", crossed midnight in the first 80
minutes of a day and the page's default range "Today" missed its maps (found 2026-12-10
00:03)."""
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from tests.test_ui import QApplication, UiTestCase

CRLF = bytes([13, 10])
FIXED_NOW = datetime(2026, 12, 9, 21, 30)
"""The tests' clock: an evening, so evening_log's session (80 minutes back) lies in one day."""


class _FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED_NOW if tz is None else FIXED_NOW.replace(tzinfo=tz)


class _FixedDate(date):
    @classmethod
    def today(cls):
        return FIXED_NOW.date()


def fixed_clock() -> contextlib.ExitStack:
    """Every clock the Runs page and its Rebuild read (the app, live tracking, the Runs and
    Session pages, the Rebuild panel's dates, the store's stamps) set to FIXED_NOW; the app's code is
    unchanged. Use as a context manager (or close it)."""
    from PySide6.QtCore import QDate

    class FixedQDate(QDate):
        @staticmethod
        def currentDate():
            return QDate(FIXED_NOW.year, FIXED_NOW.month, FIXED_NOW.day)

    stack = contextlib.ExitStack()
    for module in ("windhover.ui.app", "windhover.ui.pages.runs",
                   "windhover.ui.pages.runs_rebuild", "windhover.ui.pages.session",
                   "windhover.storage.store"):
        stack.enter_context(mock.patch(f"{module}.datetime", _FixedDatetime))
    stack.enter_context(mock.patch("windhover.ui.pages.runs_rebuild.date", _FixedDate))
    stack.enter_context(mock.patch("windhover.ui.pages.runs_rebuild.QDate", FixedQDate))
    # live tracking takes its clock as a default argument (bound when the module loaded)
    from windhover.live import LiveTracking
    defaults = dict(LiveTracking.__init__.__kwdefaults__, clock=_FixedDatetime.now)
    stack.enter_context(mock.patch.object(LiveTracking.__init__, "__kwdefaults__", defaults))
    return stack


def evening_log(now: datetime, filler_bytes: int = 0) -> bytes:
    """A session started 80 minutes ago: six maps (a Reliquary Vault and Hilda's Campsite
    among them), the seventh running now; optional chatter lines to make it large."""
    start = now - timedelta(minutes=80)
    lines = []

    def add(minute, msg, prefix=True):
        t = start + timedelta(minutes=minute)
        lines.append(((f"{t:%Y/%m/%d %H:%M:%S} 1000 abcd [INFO Client 1] {msg}") if prefix
                      else f"{t:%Y/%m/%d %H:%M:%S} {msg}").encode() + CRLF)

    add(0, "***** LOG FILE OPENING *****", prefix=False)
    areas = ["MapCrypt", "MapBluff", "MapVoidReliquary", "MapLostTowers", "Map_HildaCampsite",
             "MapSavannah", "MapRavine"]
    filler = (b"[DEBUG Client 1] [SHADER] Delay: OFF " + b"x" * 200)
    per_map = max(0, filler_bytes // len(areas) // (len(filler) + 60))
    for i, area in enumerate(areas):
        m = 1 + i * 11
        add(m, 'Generating level 65 area "HideoutCanal" with seed 1')
        add(m + 1, f'Generating level 80 area "{area}" with seed {100 + i}')
        for k in range(per_map):
            add(m + 1 + k * 8 / max(per_map, 1), filler.decode())
        if i < len(areas) - 1:
            add(m + 9, 'Generating level 65 area "HideoutCanal" with seed 1')
    return b"".join(lines)


class RebuildPageTests(UiTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(fixed_clock().close)
        self.log.write_bytes(evening_log(FIXED_NOW))

    def open_rebuild(self):
        app = self.make_app()           # live tracking starts now: the maps before are missed
        app.open_main_window()
        w = app.main_window
        w.show_page("Runs")
        page = w.runs_page
        return app, page

    def wait(self, panel):
        end = time.monotonic() + 30
        while panel.reading and time.monotonic() < end:
            self.qt.processEvents()
            time.sleep(0.005)
        self.qt.processEvents()
        self.assertFalse(panel.reading)

    def stored_runs(self, app) -> list:
        return [(r["area_id"], r["seed"]) for r in reversed(app.store.recent_runs())]

    def test_rebuild_sits_in_the_more_menu_only(self):
        app, page = self.open_rebuild()
        menu = page.more_menu()
        self.assertEqual([a.text() for a in menu.actions()], ["Rebuild from Client.txt…"])
        self.assertFalse(page.rebuilding)
        self.assertFalse(page.rebuild.isVisibleTo(page))   # no button on the page itself
        menu.actions()[0].trigger()
        self.assertTrue(page.rebuilding)
        self.assertFalse(page.table_panel.isVisibleTo(page))
        self.assertFalse(page.league_row.isVisibleTo(page))
        self.assertIsNone(app.rebuild_job)                 # opening it reads nothing
        self.assertIn("KB of Client.txt", page.rebuild.size_line.text())
        page.rebuild.back_button.click()
        self.assertFalse(page.rebuilding)
        self.assertTrue(page.table_panel.isVisibleTo(page))
        # the menu opens under its button, into the window
        pos = page.more_menu_position(menu)
        right = page.more.mapToGlobal(page.more.rect().topRight()).x()
        self.assertLessEqual(pos.x() + menu.sizeHint().width(), right + 1)
        menu.deleteLater()

    def test_read_preview_then_apply_with_a_backup(self):
        app, page = self.open_rebuild()
        before = self.stored_runs(app)
        self.assertEqual(before, [("MapRavine", 106)])     # only the run in progress
        page.show_rebuild(True)
        panel = page.rebuild
        self.assertFalse(panel.apply_button.isEnabled())   # nothing read yet
        panel.read_button.click()
        self.assertTrue(panel.progress.isVisibleTo(panel))
        self.assertTrue(panel.cancel_button.isVisibleTo(panel))
        self.wait(panel)
        plan = panel.plan
        self.assertEqual([c.run.area_id for c in plan.add],
                         ["MapCrypt", "MapBluff", "MapVoidReliquary", "MapLostTowers",
                          "Map_HildaCampsite", "MapSavannah"])
        self.assertEqual([r.area_id for r in plan.running], ["MapRavine"])
        self.assertTrue(panel.summary.text().startswith("6 runs to add · 0 to correct"))
        types = {c.run.area_id: c.run.run_type for c in plan.add}
        self.assertEqual(types["MapVoidReliquary"], "reliquary_vault")
        self.assertEqual(types["Map_HildaCampsite"], "special_area")
        self.assertEqual(panel.table.text(0, 0), "To add")
        self.assertEqual(self.stored_runs(app), before)    # reading wrote nothing
        self.assertFalse(app.backup_dir.exists() and any(app.backup_dir.glob("*.db")))
        self.assertTrue(panel.apply_button.isEnabled())
        self.assertIn("To undo: quit the app", panel.backup_note.text())
        panel.apply_button.click()
        backups = list(app.backup_dir.glob("windhover-*.db"))
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0].name, panel.status.text())
        self.assertIn(backups[0].name, panel.backup_note.text())
        self.assertTrue(panel.status.text().startswith("Added 6 runs, corrected 0."))
        self.assertEqual(len(self.stored_runs(app)), 7)
        self.assertFalse(panel.apply_button.isEnabled())
        self.assertEqual(panel.table.text(0, 0), "Added")
        # the live session got the earlier runs and time, and keeps them on its next save
        app.flush()
        session = app.store.sessions()[0]
        self.assertEqual(session["partial_start"], 0)
        self.assertEqual(len(app.store.sessions()), 1)
        # read again: nothing more to do
        panel.read_button.click()
        self.wait(panel)
        self.assertEqual((panel.plan.add, panel.plan.correct), ([], []))
        self.assertFalse(panel.apply_button.isEnabled())
        # back to the runs: they are shown at once
        panel.back_button.click()
        self.assertEqual(page.session_summary.split(" · ")[0], "7 runs")

    def test_import_history_in_settings_opens_the_whole_log_preview(self):
        """Settings → History → Import history (1.0.1.38): Rebuild with the whole
        Client.txt picked; nothing is read or written by the click; the preview names the
        backup's place before Apply; Apply backs up first and deletes nothing."""
        app, page = self.open_rebuild()
        w = app.main_window
        w.show_page("Settings")
        before = self.stored_runs(app)
        w.settings_page.import_button.click()
        self.assertIs(w.current_page(), page)
        self.assertTrue(page.rebuilding)
        panel = page.rebuild
        self.assertEqual(panel.kind.value(), "all")
        self.assertIsNone(app.rebuild_job)                  # the click reads nothing
        self.assertIn("The whole Client.txt", panel.size_line.text())
        self.assertIn(str(app.backup_dir), panel.backup_note.text())
        self.assertIn("windhover-<date>-<time>.db", panel.backup_note.text())
        panel.read_button.click()
        self.wait(panel)
        self.assertEqual(len(panel.plan.add), 6)
        self.assertEqual(self.stored_runs(app), before)    # reading wrote nothing
        panel.apply_button.click()
        backups = list(app.backup_dir.glob("windhover-*.db"))
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0].name, panel.status.text())
        stored = self.stored_runs(app)
        self.assertEqual(len(stored), 7)
        self.assertTrue(set(before) <= set(stored))

    def test_cancel_stops_the_read_and_changes_nothing(self):
        self.log.write_bytes(evening_log(FIXED_NOW, filler_bytes=12 * 1024 * 1024))
        app, page = self.open_rebuild()
        before = self.stored_runs(app)
        page.show_rebuild(True)
        panel = page.rebuild
        self.assertIn("MB of Client.txt", panel.size_line.text())
        panel.read_button.click()
        panel.cancel_button.click()
        self.wait(panel)
        self.assertIsNone(panel.plan)
        self.assertEqual(panel.status.text(), "Cancelled. Nothing was changed.")
        self.assertFalse(panel.progress.isVisibleTo(panel))
        self.assertTrue(panel.read_button.isEnabled())
        self.assertEqual(self.stored_runs(app), before)

    def test_a_range_without_lines_cannot_be_read(self):
        app, page = self.open_rebuild()
        page.show_rebuild(True)
        panel = page.rebuild
        panel.kind.button("dates").click()
        self.assertTrue(panel.dates.isVisibleTo(panel))
        old = panel.first.date().addDays(-30)
        panel.first.setDate(old)
        panel.last.setDate(old.addDays(2))
        panel._range_changed()
        self.assertIn("nothing in this range", panel.size_line.text())
        self.assertFalse(panel.read_button.isEnabled())

    def test_apply_after_live_tracking_stored_more_shows_the_preview_again(self):
        app, page = self.open_rebuild()
        page.show_rebuild(True)
        panel = page.rebuild
        panel.read_button.click()
        self.wait(panel)
        first = panel.plan.add[0].run
        # meanwhile something stored one of those runs (as live tracking might)
        app.store.db.execute(
            "INSERT INTO runs (session_id, area_id, seed, run_type, category, area_level,"
            " started_at, ended_at, end_reason, seconds) VALUES (?, ?, ?, 'map', 'map', 80, ?,"
            " ?, 'new_run', 60)",
            (app.store.sessions()[0]["id"], first.area_id, first.seed, str(first.started_at),
             str(first.ended_at)))
        app.store.db.commit()
        n = len(self.stored_runs(app))
        panel.apply_button.click()
        self.assertIn("made again", panel.status.text())
        self.assertEqual(len(self.stored_runs(app)), n)          # nothing written
        self.assertFalse(app.backup_dir.exists() and any(app.backup_dir.glob("*.db")))
        self.assertEqual(len(panel.plan.add), 5)                   # the new preview
        panel.apply_button.click()                                 # now it applies
        self.assertEqual(len(self.stored_runs(app)), n + 5)

    def test_quitting_while_reading_stops_the_read(self):
        self.log.write_bytes(evening_log(FIXED_NOW, filler_bytes=12 * 1024 * 1024))
        app, page = self.open_rebuild()
        page.show_rebuild(True)
        page.rebuild.read_button.click()
        job = app.rebuild_job
        app.quit()
        self.app = None
        self.assertTrue(job.isFinished())


class RebuildLayoutTests(unittest.TestCase):
    def test_every_theme_at_1024x640_and_1280x800_and_after_one_resize(self):
        """The rebuild panel with a preview: nothing squeezed or cut (tests/layout_check.py),
        the window keeps its size when the panel opens, and one resize settles (no layout
        pass after it changes anything). Real Windows fonts, so in a subprocess."""
        script = Path(__file__).resolve().parent / "rebuild_layout.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       QT_QPA_FONTDIR="C:/Windows/Fonts")
            done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                                  env=env, timeout=180, cwd=d)
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])
        result = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(result["problems"], {})
        self.assertEqual(len(result["checked"]), 8)   # four themes, two sizes


if __name__ == "__main__":
    unittest.main()
