import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tests.test_tracker import CLASSIFIER
from windhover.live import LiveTracking
from windhover.storage import Store
from windhover.tracker import RunStarted, Tracker


def line(time: str, msg: str) -> bytes:
    return f"2026/09/22 {time} 1000 abcd [INFO Client 1] {msg}\r\n".encode()


class LiveTrackingTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.log = Path(self._dir.name) / "Client.txt"
        self.now = datetime(2026, 9, 22, 21, 0, 0)

    def tearDown(self):
        self._dir.cleanup()

    def append(self, *lines: bytes):
        with open(self.log, "ab") as fh:
            fh.write(b"".join(lines))

    def make(self, store, backlog=10_000):
        tracker = Tracker(CLASSIFIER, ["TestHero"])
        return LiveTracking(self.log, tracker, store, backlog_bytes=backlog, clock=lambda: self.now)

    def test_startup_backlog_finds_current_map_then_follows_and_saves(self):
        self.append(
            line("20:50:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
            line("20:55:00", 'Generating level 80 area "MapCrypt" with seed 111'),
            line("20:55:05", "[LOADING SCREEN] (Crypt) Duration = 5.0 seconds"),
        )
        store = Store()
        live = self.make(store)
        updates = live.poll()
        self.assertEqual([u.run.area_id for u in updates if isinstance(u, RunStarted)], ["MapCrypt"])
        self.assertEqual(live.tracker.current_run.area_name, "Crypt")
        sid = store.sessions()[0]["id"]
        self.assertEqual(store.runs(sid)[0]["area_id"], "MapCrypt")

        self.append(line("21:00:30", ": TestHero has been slain."),
                    line("21:01:00", 'Generating level 65 area "HideoutCanal" with seed 1'))
        self.now = datetime(2026, 9, 22, 21, 1, 0)
        live.poll()
        run = store.runs(sid)[0]
        self.assertEqual((run["seconds"], run["deaths"]), (360, 1))
        live.close()

    def test_restarting_the_overlay_does_not_duplicate(self):
        self.append(
            line("20:55:00", 'Generating level 80 area "MapCrypt" with seed 111'),
            line("20:59:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
        )
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "t.db"
            first = self.make(Store(db))
            first.poll()
            first.close()
            self.append(line("21:00:00", 'Generating level 80 area "MapBluff" with seed 222'))
            second = self.make(Store(db))
            second.poll()
            store = second.store
            self.assertEqual(len(store.sessions()), 1)
            runs = store.runs(store.sessions()[0]["id"])
            self.assertEqual([(r["area_id"], r["end_reason"]) for r in runs],
                             [("MapCrypt", "new_run"), ("MapBluff", None)])
            second.close()

    def runs(self, store):
        return [(r["area_id"], r["end_reason"]) for r in reversed(store.recent_runs())]

    def test_startup_scan_never_stores_what_finished_before_the_app_started(self):
        self.append(
            # an older session, fully finished
            line("18:00:00", 'Generating level 80 area "MapOld" with seed 1001'),
            line("18:10:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
            line("18:20:00", "Closing game gracefully"),
            # the current session, started before the app: one finished map, one current
            line("20:30:00", 'Generating level 80 area "MapPort" with seed 222'),
            line("20:35:00", ": TestHero has been slain."),
            line("20:50:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
            line("20:55:00", 'Generating level 80 area "MapCrypt" with seed 111'),
        )
        store = Store()
        live = self.make(store, backlog=100_000)
        live.poll()                                   # app starts at 21:00
        self.assertEqual(self.runs(store), [("MapCrypt", None)])
        session = store.sessions()[0]
        self.assertEqual(len(store.sessions()), 1)
        self.assertEqual((session["started_at"], session["partial_start"]), ("2026-09-22 21:00:00", 1))
        self.assertEqual(store.deaths(session["id"]), [])
        self.assertEqual(store.session_time(session["id"]), {})
        # the overlay's session line counts from the app start too
        self.assertEqual([r.area_id for r in live.tracker.session.runs], ["MapCrypt"])
        self.assertIsNone(live.tracker.last_session)
        # ...but the current run keeps its full time in the instance
        self.now = datetime(2026, 9, 22, 21, 2, 0)
        self.append(line("21:02:00", 'Generating level 65 area "HideoutCanal" with seed 1'))
        live.poll()
        self.assertEqual(store.recent_runs()[0]["seconds"], 420)
        self.assertEqual(store.session_time(session["id"]), {"map": 120.0})
        live.close()

    def test_maps_played_while_the_app_was_closed_are_never_caught_up(self):
        """The maintainer's question of 2026-12-09: the app doesn't catch up from where it last
        stopped in Client.txt. It keeps no read position; at each start it re-reads only the
        log's tail to find where the player is now (4b "Live parsing"), so a session played
        while it was closed is never stored (the Runs page's Rebuild adds it, v0.49.0)."""
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "t.db"
            self.now = datetime(2026, 9, 22, 18, 0, 0)
            first = self.make(Store(db))
            first.poll()                              # the app runs during session 1
            for t, msg in (("18:01:00", 'Generating level 80 area "MapCrypt" with seed 111'),
                           ("18:08:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
                           ("18:10:00", "Closing game gracefully")):
                self.append(line(t, msg))
                self.now = datetime(2026, 9, 22, *map(int, t.split(":")))
                first.poll()
            first.close()                             # the app is quit
            self.append(                              # session 2, the app closed
                b"2026/09/22 20:00:00 ***** LOG FILE OPENING *****\r\n",
                line("20:01:00", 'Generating level 80 area "MapBluff" with seed 222'),
                line("20:09:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
                line("20:10:00", 'Generating level 80 area "MapPort" with seed 333'),
                line("20:19:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
                line("20:20:00", "Closing game gracefully"),
            )
            self.now = datetime(2026, 9, 22, 21, 0, 0)
            second = self.make(Store(db), backlog=1_000_000)   # the whole log is in reach
            try:
                second.poll()
                self.assertEqual(self.runs(second.store), [("MapCrypt", "game_closed")])
                self.assertEqual(len(second.store.sessions()), 1)
            finally:
                second.close()

    def test_run_crashed_shortly_before_the_app_started_still_resumes(self):
        self.append(
            b"2026/09/22 20:30:00 ***** LOG FILE OPENING *****\r\n",
            line("20:40:00", 'Generating level 80 area "MapCrypt" with seed 111'),
            line("20:50:00", ": TestHero (Witch) is now level 90"),   # last line, then a crash
        )
        with open(self.log, "ab") as fh:
            fh.write(b"2026/09/22 20:58:00 ***** LOG FILE OPENING *****\r\n")
        self.append(line("20:58:30", 'Generating level 65 area "HideoutCanal" with seed 1'))
        store = Store()
        live = self.make(store)
        live.poll()                                   # app starts at 21:00
        self.assertEqual(self.runs(store), [])        # crashed run isn't history to store
        self.now = datetime(2026, 9, 22, 21, 1, 0)
        self.append(line("21:01:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        live.poll()                                   # back in the same instance: resumed
        self.assertEqual(self.runs(store), [("MapCrypt", None)])
        self.assertEqual(store.recent_runs()[0]["seconds"], 600)   # 20:40-20:50 counted
        live.close()

    def test_run_closed_cleanly_shortly_before_the_app_started_still_resumes(self):
        self.append(
            line("20:40:00", 'Generating level 80 area "MapCrypt" with seed 111'),
            line("20:50:00", "Closing game gracefully"),
        )
        self.now = datetime(2026, 9, 22, 20, 55, 0)
        store = Store()
        live = self.make(store)
        live.poll()
        self.assertIsNone(live.tracker.session)
        self.assertEqual(store.sessions(), [])
        with open(self.log, "ab") as fh:
            fh.write(b"2026/09/22 20:57:00 ***** LOG FILE OPENING *****\r\n")
        self.append(line("20:58:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        self.now = datetime(2026, 9, 22, 20, 58, 0)
        live.poll()
        self.assertEqual(self.runs(store), [("MapCrypt", None)])
        self.assertEqual(store.recent_runs()[0]["seconds"], 600)
        live.close()

    def test_long_quiet_log_gives_no_session(self):
        self.append(line("18:00:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        store = Store()
        live = self.make(store)                       # 3 h later, no close line ever seen
        live.poll()
        self.assertIsNone(live.tracker.session)
        self.assertIsNone(live.tracker.current_run)
        self.assertEqual(store.sessions(), [])
        live.close()

    def test_overlay_restart_continues_the_stored_session(self):
        self.append(line("20:55:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "t.db"
            first = self.make(Store(db))
            first.poll()                              # app starts at 21:00, in MapCrypt
            self.append(line("21:05:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
                        line("21:06:00", 'Generating level 80 area "MapBluff" with seed 222'),
                        line("21:07:00", ": TestHero has been slain."),
                        line("21:10:00", 'Generating level 65 area "HideoutCanal" with seed 1'))
            self.now = datetime(2026, 9, 22, 21, 10, 0)
            first.poll()
            first.close()

            self.append(line("21:11:00", 'Generating level 80 area "MapPort" with seed 333'))
            self.now = datetime(2026, 9, 22, 21, 11, 0)
            second = self.make(Store(db))
            second.poll()                             # overlay restarted
            store = second.store
            self.assertEqual(len(store.sessions()), 1)
            self.assertEqual(self.runs(store), [("MapCrypt", "new_run"), ("MapBluff", "new_run"),
                                                ("MapPort", None)])
            sid = store.sessions()[0]["id"]
            self.assertEqual(store.sessions()[0]["started_at"], "2026-09-22 21:00:00")
            self.assertEqual(len(store.deaths(sid)), 1)
            # the overlay keeps counting the whole session, nothing twice
            session = second.tracker.session
            self.assertEqual(([r.area_id for r in session.runs], len(session.deaths)),
                             (["MapCrypt", "MapBluff", "MapPort"], 1))
            self.append(line("21:15:00", 'Generating level 65 area "HideoutCanal" with seed 1'))
            self.now = datetime(2026, 9, 22, 21, 15, 0)
            second.poll()
            # all 15 minutes, including the minute in hideout while the overlay was off
            self.assertEqual(store.session_time(sid), {"map": 780.0, "hideout": 120.0})
            second.close()

    def test_overlay_restart_keeps_the_setup_link(self):
        self.append(line("20:55:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "t.db"
            first = self.make(Store(db))
            first.poll()                              # app starts at 21:00, in the setup map
            self.append(line("21:02:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
                        line("21:03:00", 'Generating level 81 area "MapCrypt" with seed 222'))
            self.now = datetime(2026, 9, 22, 21, 3, 0)
            first.poll()
            first.close()
            self.append(line("21:05:00", 'Generating level 65 area "HideoutCanal" with seed 1'))
            self.now = datetime(2026, 9, 22, 21, 5, 0)
            second = self.make(Store(db))
            second.poll()                             # overlay restarted
            sid = second.store.sessions()[0]["id"]
            setup, follow_up = second.store.runs(sid)
            self.assertEqual(follow_up["follows_run_id"], setup["id"])
            runs = second.tracker.session.runs
            self.assertEqual(runs[1].follows_run_id, runs[0].run_id)   # same ids in memory
            self.append(line("21:06:00", 'Generating level 81 area "MapCrypt" with seed 222'))
            self.now = datetime(2026, 9, 22, 21, 6, 0)
            second.poll()                             # saved again: still one link, no copies
            self.assertEqual([r["follows_run_id"] for r in second.store.runs(sid)],
                             [None, setup["id"]])
            second.close()

    def test_end_run_button_is_saved(self):
        self.append(line("20:58:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        store = Store()
        live = self.make(store)
        live.poll()
        live.end_run()
        self.assertEqual(store.runs(store.sessions()[0]["id"])[0]["end_reason"], "manual")
        live.close()


    def _end_map_then_restart(self, d, then: bytes):
        """End map at 21:01 in MapCrypt, the app restarted at 21:02 still in the map, then
        `then` at 21:03 (review C-3)."""
        db = Path(d) / "t.db"
        self.append(line("20:58:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        self.now = datetime(2026, 9, 22, 21, 0, 0)
        first = self.make(Store(db))
        first.poll()
        self.now = datetime(2026, 9, 22, 21, 1, 0)
        first.end_run()
        first.close()
        stored = Store(db)
        before = dict(stored.runs(stored.sessions()[0]["id"])[0])
        stored.close()
        self.now = datetime(2026, 9, 22, 21, 2, 0)
        second = self.make(Store(db))
        second.poll()                             # restarted, still inside MapCrypt
        self.assertIsNone(second.tracker.current_run)   # never adopted as in progress
        self.append(then)
        self.now = datetime(2026, 9, 22, 21, 3, 0)
        second.poll()
        second.flush()
        run = second.store.runs(second.store.sessions()[0]["id"])[0]
        second.close()
        return before, run

    def test_end_map_survives_a_restart_inside_the_map(self):
        """Review C-3 (v0.76.4): End map, the app restarted while still in the map, then the
        hideout: the stored run keeps its manual end and its time."""
        with tempfile.TemporaryDirectory() as d:
            before, run = self._end_map_then_restart(
                d, line("21:03:00", 'Generating level 65 area "HideoutCanal" with seed 1'))
        self.assertEqual(before["end_reason"], "manual")
        for key in ("end_reason", "ended_at", "seconds"):
            self.assertEqual(run[key], before[key], key)

    def test_end_map_survives_a_restart_and_the_game_closing(self):
        with tempfile.TemporaryDirectory() as d:
            before, run = self._end_map_then_restart(
                d, line("21:03:00", "Closing game gracefully"))
        for key in ("end_reason", "ended_at", "seconds"):
            self.assertEqual(run[key], before[key], key)

    def test_a_stored_manual_end_is_never_overwritten(self):
        """The store's own guard (review C-3): a save of the same run with a later end."""
        self.append(line("20:58:00", 'Generating level 80 area "MapCrypt" with seed 111'))
        store = Store()
        live = self.make(store)
        live.poll()
        live.end_run()
        sid = store.sessions()[0]["id"]
        before = dict(store.runs(sid)[0])
        run = live.tracker.session.runs[0]
        run.end_reason, run.ended_at, run.seconds = None, None, run.seconds + 60
        store.save_session(live.tracker.session)
        after = store.runs(sid)[0]
        for key in ("end_reason", "ended_at", "seconds"):
            self.assertEqual(after[key], before[key], key)
        live.close()


if __name__ == "__main__":
    unittest.main()


class RestartSessionLiveTests(unittest.TestCase):
    """v0.78.0: Restart session stores both sessions at once; the map in progress, its
    death, its loot (by run id) move to the new session; an app restart continues it."""
    setUp = LiveTrackingTests.setUp
    tearDown = LiveTrackingTests.tearDown
    append = LiveTrackingTests.append
    make = LiveTrackingTests.make

    def played(self, store):
        self.append(
            line("20:40:00", "[STARTUP] Loading Start"),
            line("20:40:05", 'Generating level 65 area "HideoutCanal" with seed 1'),
            line("20:41:00", 'Generating level 80 area "MapCrypt" with seed 111'),
            line("20:46:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
            line("20:47:00", 'Generating level 80 area "MapBluff" with seed 222'),
        )
        self.now = datetime(2026, 9, 22, 20, 47, 30)
        live = self.make(store, backlog=100_000)
        live.poll()                                      # the app started before Bluff
        self.append(line("20:48:00", ": TestHero has been slain."))
        self.now = datetime(2026, 9, 22, 20, 48, 30)
        live.poll()
        return live

    def test_both_sessions_are_stored_and_the_map_moves(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "t.db")
            live = self.played(store)
            first_id = store.sessions()[0]["id"]
            run_id = store.runs(first_id)[-1]["id"]
            self.now = datetime(2026, 9, 22, 20, 50, 0)
            live.restart_session()
            sessions = {s["id"]: s for s in store.sessions()}
            self.assertEqual(len(sessions), 2)
            new_id = next(i for i in sessions if i != first_id)
            self.assertEqual([r["area_id"] for r in store.runs(first_id)], [])
            self.assertEqual([(r["id"], r["area_id"], r["end_reason"])
                              for r in store.runs(new_id)], [(run_id, "MapBluff", None)])
            self.assertEqual(sessions[first_id]["end_reason"], "manual")
            self.assertEqual(len(store.deaths(new_id)), 1)
            self.assertEqual(store.deaths(first_id), [])
            # the app restarts during the same game session: it continues the new session
            live.close()
            self.append(line("20:51:00", 'Generating level 65 area "HideoutCanal" with seed 1'))
            self.now = datetime(2026, 9, 22, 20, 52, 0)
            again = self.make(Store(Path(d) / "t.db"), backlog=100_000)
            again.poll()
            store = again.store
            self.assertEqual(len(store.sessions()), 2)
            runs = store.runs(new_id)
            self.assertEqual([(r["area_id"], r["seconds"]) for r in runs], [("MapBluff", 240)])
            self.assertIsNone(store.sessions()[0]["ended_at"])   # the new one, still open
            self.assertEqual(store.sessions()[0]["id"], new_id)
            again.close()

    def test_nothing_without_a_session(self):
        store = Store()
        live = self.make(store)
        live.poll()
        self.assertEqual(live.restart_session(), [])
        self.assertEqual(store.sessions(), [])
