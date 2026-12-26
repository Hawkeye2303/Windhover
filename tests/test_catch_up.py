"""Catch up at start (v0.50.0, catch_up.py; docs/tracking.md 4b "Catch up at start"): the
app remembers the last point of Client.txt it handled, and its next start adds the runs
played while it was closed, after a backup, with a note, Details and Undo. Logs here are
written by the tests (fake names, no real chat), in the past of the real clock."""
import shutil
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta

from tests.test_ui import UiTestCase

CRLF = bytes([13, 10])


class Log:
    """Client.txt lines at minute offsets from `base` (3 hours ago by default)."""

    def __init__(self, base: datetime | None = None):
        self.base = base or (datetime.now() - timedelta(hours=3)).replace(microsecond=0)
        self.lines: list[tuple[datetime, bytes]] = []

    def at(self, minute: float) -> datetime:
        return self.base + timedelta(minutes=minute)

    def add(self, minute, msg, prefix=True):
        t = self.at(minute)
        text = (f"{t:%Y/%m/%d %H:%M:%S} 1000 abcd [INFO Client 1] {msg}" if prefix
                else f"{t:%Y/%m/%d %H:%M:%S} {msg}")
        self.lines.append((t, text.encode() + CRLF))
        return self

    def start(self, m):
        return self.add(m, "***** LOG FILE OPENING *****", prefix=False)

    def enter(self, m, area, seed=1, level=80):
        self.add(m, f'Generating level {level} area "{area}" with seed {seed}')
        return self.add(m + 0.05, f"[LOADING SCREEN] ({area}) Duration = 2.0 seconds")

    def map_run(self, m, area, seed, minutes=6):
        self.enter(m, "HideoutCanal")
        self.enter(m + 1, area, seed)
        return self.enter(m + 1 + minutes, "HideoutCanal")

    def chatter(self, m):
        return self.add(m, "#Stranger: hello, is this map Crypt?")

    def write(self, path, until: float | None = None):
        path.write_bytes(b"".join(raw for t, raw in self.lines
                                  if until is None or t < self.at(until)))

    def append(self, path, since: float, until: float | None = None):
        with open(path, "ab") as fh:
            fh.write(b"".join(raw for t, raw in self.lines if t >= self.at(since)
                              and (until is None or t < self.at(until))))


def evening() -> Log:
    """Game start; a map at minute 2 while the app runs; the app is quit at minute 12; then
    three runs while it is closed (one the Reliquary Vault), with chat."""
    log = Log()
    log.start(0)
    log.map_run(2, "MapCrypt", 11)                     # minute 2-9: the app sees it live
    log.map_run(20, "MapBluff", 12)                    # closed from here
    log.chatter(25)
    log.enter(30, "MapVoidReliquary", 13)
    log.enter(31, "HideoutCanal")
    log.map_run(40, "MapLostTowers", 14, minutes=8)
    return log


class CatchUpBase(UiTestCase):
    def setUp(self):
        super().setUp()
        self.log_data = evening()
        self.log_data.write(self.log, until=12)

    def first_session(self, start=3, end=12):
        """The app runs from minute `start` to `end` of the log while the game writes it
        (live tracking on a clock at the log's time), then is quit."""
        from unittest import mock
        import windhover.ui.app as app_module
        real = app_module.LiveTracking
        minute = [start]

        def clock():
            return self.log_data.at(minute[0])

        self.log_data.write(self.log, until=start)
        with mock.patch.object(app_module, "LiveTracking",
                               lambda *a, **k: real(*a, clock=clock, **k)):
            app = self.start()
        self.log_data.append(self.log, since=start, until=end)
        minute[0] = end
        app.refresh()
        self.quit()

    def start(self):
        """The app starts (make_app: show(), so the catch-up starts and live tracking
        polls); then waits until the catch-up has finished."""
        app = self.make_app()
        self.wait(app)
        return app

    def wait(self, app):
        end = time.monotonic() + 30
        while app.catch_up_job is not None and time.monotonic() < end:
            self.qt.processEvents()
            time.sleep(0.005)
        self.qt.processEvents()
        self.assertIsNone(app.catch_up_job)

    def quit(self):
        self.app.quit()
        self.app = None

    def runs(self, app) -> list[tuple]:
        return [(r["area_id"], r["seed"]) for r in reversed(app.store.recent_runs())]

    def backups(self, prefix="windhover"):
        folder = self.db.parent / "backups"
        return sorted(p.name for p in folder.glob(f"{prefix}-*.db")) if folder.exists() else []


class CatchUpTests(CatchUpBase):
    def test_a_log_that_turns_up_after_the_start_is_tracked_and_caught_up(self):
        """Review finding TA-1: with no Client.txt at the start (the game not installed yet,
        its drive not ready) tracking never began until the app was started again."""
        self.first_session()
        self.log_data.append(self.log, since=12)       # played while the app was closed
        hidden = self.log.with_name("not yet.txt")
        self.log.rename(hidden)
        app = self.start()
        self.assertIsNone(app.live)
        clock = [1000.0]
        app._note_clock, app._log_looked_at = (lambda: clock[0]), None
        app.refresh()
        self.assertIsNone(app.live)
        hidden.rename(self.log)
        with mock.patch.object(app, "start_tracking", wraps=app.start_tracking) as looked:
            for _ in range(9):                         # looked for every 10 s, not every tick
                clock[0] += 1
                app.refresh()
            self.assertEqual(looked.call_count, 0)
            clock[0] += 1
            app.refresh()
            self.assertEqual(looked.call_count, 1)
        self.wait(app)
        self.assertIsNotNone(app.live)
        self.assertNotIn("not found", app.status)
        self.assertGreater(len(self.runs(app)), 1)     # and what was missed is added

    def test_the_games_folder_is_searched_once_a_minute_at_most(self):
        """No path chosen: the search reads the registry and Steam's files."""
        from windhover import client_txt_finder
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.client_txt = ""
        s.save(self.settings_path)
        with mock.patch.object(client_txt_finder, "find", return_value=None) as find:
            app = self.start()
            clock = [1000.0]
            app._note_clock, app._log_looked_at = (lambda: clock[0]), None
            app.refresh()
            find.reset_mock()
            for _ in range(120):
                clock[0] += 1
                app.refresh()
            self.assertEqual(find.call_count, 2)
            find.return_value = self.log
            clock[0] += 60
            app.refresh()
        self.wait(app)
        self.assertIsNotNone(app.live)

    def test_quit_play_maps_start_catches_up(self):
        self.first_session()                       # the Crypt is tracked live
        point = self.saved().log_point
        self.assertEqual(point["size"], self.log.stat().st_size)
        self.assertEqual(point["time"], self.log_data.at(9.05).isoformat(timespec="seconds"))
        self.log_data.append(self.log, since=12)   # played while the app was closed
        app = self.start()
        cu = app.catch_up
        self.assertTrue(cu.caught)
        # the Crypt was still open when the app was quit (back in the hideout, it could
        # have resumed): the log shows its end
        self.assertEqual(cu.note, f"Caught up 3 runs from while {app_name()} was closed "
                                  "(1 corrected).")
        self.assertEqual([(c.run.area_id, c.fixes) for c in cu.plan.correct],
                         [("MapCrypt", ("end",))])
        self.assertEqual(self.runs(app), [("MapCrypt", 11), ("MapBluff", 12),
                                          ("MapVoidReliquary", 13), ("MapLostTowers", 14)])
        types = {r["area_id"]: r["run_type"] for r in app.store.recent_runs()}
        self.assertEqual(types["MapVoidReliquary"], "reliquary_vault")
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(cu.backup.name, self.backups()[0])
        # the note on the overlay and the Runs page
        line = app.window.note_line              # one line: short text, sentence in its tooltip
        self.assertEqual(line.notes[-1].short, "+3 runs caught up")
        self.assertEqual(line.notes[-1].full, cu.note)
        self.assertTrue(line.isVisibleTo(app.window))
        self.assertTrue(app.window.note_details.isVisibleTo(app.window))
        app.open_main_window()
        app.main_window.show_page("Runs")
        page = app.main_window.runs_page
        self.assertTrue(page.catch_up_note.isVisibleTo(page))
        self.assertEqual(page.catch_up_text.text(), cu.note)
        self.assertTrue(page.catch_up_undo.isEnabled())
        # Details: what was written, as Rebuild's preview after Apply
        app.window.note_details.click()
        self.assertTrue(page.rebuilding)
        self.assertEqual(page.rebuild.plan, cu.plan)
        self.assertEqual(page.rebuild.table.text(0, 0), "Added")
        self.assertFalse(page.rebuild.apply_button.isEnabled())
        # no chat and no other players stored
        self.assertEqual(app.store.db.execute(
            "SELECT count(*) FROM deaths WHERE character != 'MyCharacter'").fetchone()[0], 0)
        # the point moves on once the catch-up has finished
        app.refresh()
        self.assertEqual(self.saved().log_point["size"], self.log.stat().st_size)
        # ✕ hides the note on the overlay only
        app.window.note_close.click()
        self.assertFalse(app.window.note_line.isVisibleTo(app.window))
        self.assertTrue(page.catch_up_note.isVisibleTo(page) or page.rebuilding)

    def test_starting_twice_adds_nothing_and_shows_nothing(self):
        self.first_session()
        self.log_data.append(self.log, since=12)
        self.start()
        self.quit()
        before = self.backups()
        app = self.start()
        self.assertIsNone(app.catch_up)                  # nothing missing: no note
        self.assertEqual(self.backups(), before)         # and no backup
        self.assertEqual(len(self.runs(app)), 4)

    def test_nothing_missing_means_no_backup_and_no_note(self):
        self.first_session()
        app = self.start()                               # nothing written meanwhile
        self.assertIsNone(app.catch_up)
        self.assertEqual(self.backups(), [])
        self.assertEqual(app.window.note_line.notes, ())
        self.assertFalse(app.window.note_line.isVisibleTo(app.window))

    def test_a_crash_after_a_periodic_save_catches_up_from_there(self):
        """The point is saved while the app runs (at most every 30 s while the log grows):
        a crash leaves the last one, and the next start catches up from it."""
        self.first_session(end=3)                        # the point saved while running
        saved_while_running = self.settings_path.read_bytes()
        self.log_data.append(self.log, since=3, until=12)
        self.start()                                     # runs on, then "crashes":
        self.quit()
        self.settings_path.write_bytes(saved_while_running)   # as a crash leaves it
        self.log_data.append(self.log, since=12)
        app = self.start()
        self.assertTrue(app.catch_up.caught)
        self.assertEqual(len(self.runs(app)), 4)

    def test_a_crash_without_a_saved_point_catches_up_nothing_and_says_so(self):
        """No point (the first start, settings from before v0.50.0, or a crash before the
        first save): nothing is caught up and the note points to Rebuild."""
        self.log_data.write(self.log)                    # everything played before
        app = self.start()
        self.assertEqual(app.catch_up.note,
                         f"Didn't catch up on maps from while {app_name()} was closed (no "
                         "saved place in Client.txt): use Runs → More → Rebuild.")
        self.assertFalse(app.catch_up.caught)
        self.assertEqual(self.runs(app), [])
        self.assertEqual(self.backups(), [])
        app.open_main_window()
        app.main_window.show_page("Runs")
        page = app.main_window.runs_page
        self.assertFalse(page.catch_up_undo.isVisibleTo(page))
        page.catch_up_details.click()                    # Details: Rebuild itself
        self.assertTrue(page.rebuilding)
        self.assertIsNone(page.rebuild.plan)

    def test_the_app_started_during_a_map(self):
        self.first_session()
        log = self.log_data
        log.enter(150, "HideoutCanal")
        log.enter(171, "MapSavannah", 15)                # running when the app starts
        log.add(178, ": AFK mode is now OFF.")
        log.append(self.log, since=12)
        app = self.start()
        self.assertEqual(app.catch_up.note, f"Caught up 3 runs from while {app_name()} was "
                                            "closed (1 corrected).")
        self.assertEqual([r.area_id for r in app.catch_up.plan.running], ["MapSavannah"])
        self.assertEqual(app.tracker.current_run.area_id, "MapSavannah")
        self.quit()
        app = self.start()
        runs = self.runs(app)
        self.assertEqual(runs.count(("MapSavannah", 15)), 1)
        self.assertEqual(len(runs), 5)

    def test_runs_of_the_game_session_still_going_show_under_this_session(self):
        """The app was closed for more than 15 minutes in the middle of a game session and
        started again while it goes on: live tracking starts a new stored session, and the
        runs caught up go into it (as if the app had run all along), not the one before."""
        log = Log(datetime.now() - timedelta(minutes=90))
        log.start(0)
        log.map_run(2, "MapCrypt", 11)
        log.map_run(20, "MapBluff", 12)                  # closed from minute 12
        log.map_run(40, "MapLostTowers", 13)
        log.map_run(60, "MapSavannah", 14)
        log.enter(85, "MapRavine", 15)                   # running when the app starts
        log.add(89, ": AFK mode is now OFF.")
        self.log_data = log
        self.first_session(start=3, end=12)
        log.append(self.log, since=12)
        app = self.start()
        self.assertEqual(len(app.catch_up.plan.add), 3)
        app.flush()
        now_id = app.current_session_id()
        sessions = {r["area_id"]: r["session_id"] for r in app.store.recent_runs()}
        self.assertEqual([a for a, sid in sessions.items() if sid == now_id],
                         ["MapRavine", "MapSavannah", "MapLostTowers", "MapBluff"])
        self.assertNotEqual(sessions["MapCrypt"], now_id)   # the first app's own session
        self.assertEqual(len(app.tracker.session.runs), 4)   # the overlay counts them too
        app.open_main_window()
        app.main_window.show_page("Runs")
        self.assertTrue(app.main_window.runs_page.session_summary.startswith("4 runs"))

    def test_the_app_quit_during_a_map_gets_its_end(self):
        log = Log()
        log.start(0)
        log.enter(1, "HideoutCanal")
        log.enter(2, "MapCrypt", 11)                     # the app is quit during it
        log.enter(20, "HideoutCanal")
        log.map_run(25, "MapBluff", 12)
        self.log_data = log
        self.first_session(start=3, end=10)
        log.append(self.log, since=10)
        app = self.start()
        plan = app.catch_up.plan
        self.assertEqual([c.run.area_id for c in plan.add], ["MapBluff"])
        self.assertEqual([(c.run.area_id, c.fixes) for c in plan.correct],
                         [("MapCrypt", ("end", "time"))])   # it went on after the quit
        self.assertEqual(app.catch_up.note,
                         f"Caught up 1 map from while {app_name()} was closed (1 corrected).")

    def test_a_gap_over_7_days_catches_up_nothing(self):
        from windhover import catch_up
        from windhover.config.settings import Settings
        old = Log(datetime.now() - timedelta(days=8))
        old.start(0)
        old.enter(1, "HideoutCanal")
        old.write(self.log)
        size = self.log.stat().st_size
        Settings(client_txt=str(self.log), league="Standard",
                 pob_builds_folder=str(self.builds_dir),
                 log_point=catch_up.point(self.log, old.at(1.05), size)).save(self.settings_path)
        self.log_data.append(self.log, since=0)          # three hours ago: today's maps
        app = self.start()
        self.assertIn("(closed for more than 7 days)", app.catch_up.note)
        self.assertEqual(self.runs(app), [])
        self.assertEqual(self.backups(), [])

    def test_a_replaced_log_catches_up_nothing(self):
        self.first_session()
        saved = self.saved().log_point
        new = evening()                                  # a new Client.txt, shorter
        new.write(self.log, until=3)
        self.assertLess(self.log.stat().st_size, saved["size"])
        app = self.start()
        self.assertIn("(Client.txt was replaced or cut since)", app.catch_up.note)
        self.quit()
        # replaced by a longer one: the line at the saved size has another time
        self.settings_path.write_text(self.settings_path.read_text(encoding="utf-8"),
                                      encoding="utf-8")
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.log_point = saved
        s.save(self.settings_path)
        other = Log(self.log_data.base + timedelta(minutes=1))
        other.start(0)
        for m in range(1, 60, 3):
            other.map_run(m, "MapCrypt", 100 + m, minutes=1)
        other.write(self.log)
        self.assertGreater(self.log.stat().st_size, saved["size"])
        app = self.start()
        self.assertIn("(Client.txt was replaced or cut since)", app.catch_up.note)
        self.assertEqual(self.runs(app), [("MapCrypt", 11)])   # only the live-tracked one

    def test_undo_restores_the_backup_and_keeps_what_was_played_since(self):
        self.first_session()
        log = self.log_data
        log.map_run(100, "MapSavannah", 15)              # played after the app started
        log.append(self.log, since=12, until=90)
        app = self.start()
        cu = app.catch_up
        self.assertEqual(len(self.runs(app)), 4)
        cu.started = log.at(90)                          # as if the app started at minute 90
        log.append(self.log, since=90)
        app.refresh()                                    # live tracking sees the new map
        app.flush()
        self.assertIn(("MapSavannah", 15), self.runs(app))
        app.open_main_window()
        app.main_window.show_page("Runs")
        page = app.main_window.runs_page
        page.catch_up_undo.click()
        self.wait(app)                                   # what was played since: read again
        self.assertTrue(cu.undone)
        self.assertEqual(self.runs(app), [("MapCrypt", 11), ("MapSavannah", 15)])
        undo_copies = self.backups("before-undo")
        self.assertEqual(len(undo_copies), 1)
        self.assertIn(undo_copies[0], cu.note)
        self.assertTrue(cu.note.startswith("Undone: the database is back as it was"))
        self.assertFalse(page.catch_up_undo.isVisibleTo(page))
        self.assertEqual(app.window.note_line.notes[0].short, "Catch-up undone")
        self.assertEqual(app.window.note_line.notes[0].full, cu.note)
        # live tracking goes on: the session is stored once
        app.flush()
        self.assertEqual(len(app.store.sessions()), 1)

    def test_undo_is_off_after_other_changes(self):
        self.first_session()
        self.log_data.append(self.log, since=12)
        app = self.start()
        run_id = app.store.recent_runs()[0]["id"]
        app.store.set_league([run_id], "Standard")       # Set league since the catch-up
        ok, why = app.undo_catch_up()
        self.assertFalse(ok)
        self.assertIn("Undo would lose that", why)
        self.assertEqual(len(self.runs(app)), 4)

    def test_the_switch_in_settings_turns_it_off(self):
        self.first_session()
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        self.assertTrue(s.catch_up_on_start)             # on by default
        s.catch_up_on_start = False
        s.save(self.settings_path)
        self.log_data.append(self.log, since=12)
        app = self.start()
        self.assertIsNone(app.catch_up)
        self.assertEqual(self.runs(app), [("MapCrypt", 11)])
        app.open_main_window()
        app.main_window.show_page("Settings")
        box = app.main_window.settings_page.catch_up
        self.assertFalse(box.isChecked())
        box.setChecked(True)
        self.assertTrue(self.saved().catch_up_on_start)

    def test_the_start_never_waits_for_the_read(self):
        self.first_session()
        self.log_data.append(self.log, since=12)
        app = self.make_app()
        # show() has returned: live tracking has polled; the catch-up's result comes later
        self.assertIsNotNone(app.live.started_at)
        self.assertIsNotNone(app.catch_up_job)
        self.assertIsNone(app.catch_up)
        self.wait(app)
        self.assertTrue(app.catch_up.caught)

    def test_quitting_while_it_reads_keeps_the_old_point(self):
        self.first_session()
        point = self.saved().log_point
        self.log_data.append(self.log, since=12)
        app = self.make_app()
        self.assertIsNotNone(app.catch_up_job)
        self.quit()                                      # before the catch-up finished
        self.assertEqual(self.saved().log_point, point)  # the next start tries again
        app = self.start()
        self.assertTrue(app.catch_up.caught)

    def test_the_point_is_saved_no_more_often_than_every_30_s(self):
        app = self.start()
        clock = [1000.0]
        app._point_clock = lambda: clock[0]
        app._point_saved_at = clock[0]
        writes = []
        save = app.settings.save
        app.settings.save = lambda path: (writes.append(1), save(path))
        self.log_data.append(self.log, since=12, until=25)
        app.refresh()
        self.assertEqual(writes, [])                     # grown, but within 30 s
        clock[0] += 31
        app.refresh()
        self.assertEqual(len(writes), 1)
        clock[0] += 31
        app.refresh()
        self.assertEqual(len(writes), 1)                 # not grown: not saved again


def app_name() -> str:
    from windhover import APP_NAME
    return APP_NAME


class SettingsFormatTests(unittest.TestCase):
    def test_settings_of_an_older_version_are_backed_up_before_the_first_save(self):
        import json
        import tempfile
        from pathlib import Path
        from windhover.config.settings import Settings
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            path.write_text(json.dumps({"league": "Standard"}), encoding="utf-8")
            s = Settings.load(path)
            self.assertEqual(s.log_point, {})
            self.assertTrue(s.catch_up_on_start)
            s.save(path)
            # only this format's copies (v0.56.0: Find upgrades' format of v0.47.0 makes
            # its own copy of an old file too, "settings.before-v0.47.0-…")
            def ours():
                return sorted(p.name for p in (Path(d) / "backups").iterdir()
                              if p.name.startswith("settings-before-v0.50-"))
            copies = ours()
            self.assertEqual(len(copies), 1)
            self.assertEqual(json.loads((Path(d) / "backups" / copies[0]).read_text()),
                             {"league": "Standard"})
            s.save(path)                                 # once only
            self.assertEqual(ours(), copies)
            shutil.rmtree(Path(d) / "backups")

    def test_a_damaged_point_is_dropped(self):
        from windhover.catch_up import valid_point
        self.assertEqual(valid_point({"path": "x", "time": "nope", "size": 3}), {})
        self.assertEqual(valid_point({"path": "x", "time": "2026-12-09T10:00:00"}), {})
        self.assertEqual(valid_point("text"), {})
        good = {"path": "x", "time": "2026-12-09T10:00:00", "size": 3}
        self.assertEqual(valid_point(good), good)


if __name__ == "__main__":
    unittest.main()
