"""Rebuild runs from Client.txt (v0.49.0, rebuild.py; docs/tracking.md 4b "Rebuild from
Client.txt"). Logs here are written by the tests (fake names, no real chat); the "live truth"
is a database filled by LiveTracking following the log line by line, as the running app does.
"""
import shutil
import tempfile
import time
import tracemalloc
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from tests.test_tracker import CLASSIFIER
from windhover import rebuild
from windhover.live import LiveTracking
from windhover.rebuild import (
    LogChanged, RebuildCancelled, day_range, make_plan, measure, replay_range,
)
from windhover.storage import Store
from windhover.tracker import Tracker

T0 = datetime(2026, 9, 22, 18, 0, 0)     # inside Forbidden Rites (data/leagues.json)
IDLE = timedelta(minutes=10)
OWN = ["TestHero"]


def league_at(t: datetime) -> str | None:
    return "Forbidden Rites" if t >= datetime(2026, 9, 4, 22, 0) else None


class Log:
    """Client.txt lines at minute offsets from T0 (fake names, documentation-only text)."""

    def __init__(self):
        self.lines: list[tuple[datetime, bytes]] = []

    @staticmethod
    def at(minute: float) -> datetime:
        return T0 + timedelta(minutes=minute)

    def _add(self, minute, msg, prefix=True):
        t = self.at(minute)
        text = (f"{t:%Y/%m/%d %H:%M:%S} 1000 abcd [INFO Client 1] {msg}" if prefix
                else f"{t:%Y/%m/%d %H:%M:%S} {msg}")
        self.lines.append((t, (text + "\r\n").encode()))
        return self

    def start(self, m):
        return self._add(m, "***** LOG FILE OPENING *****", prefix=False)

    def close(self, m):
        return self._add(m, "Closing game gracefully")

    def enter(self, m, area, seed=1, level=80, name=None):
        self._add(m, f'Generating level {level} area "{area}" with seed {seed}')
        return self._add(m + 0.05, f"[LOADING SCREEN] ({name or area}) Duration = 2.0 seconds")

    def died(self, m, who="TestHero"):
        return self._add(m, f": {who} has been slain.")

    def chat(self, m, text):
        return self._add(m, text)

    def afk(self, m, on):
        return self._add(m, f": AFK mode is now {'ON' if on else 'OFF'}.")

    def map_run(self, m, area, seed, minutes=6, level=80):
        """Hideout, a map for `minutes`, back to the hideout."""
        self.enter(m, "HideoutCanal")
        self.enter(m + 1, area, seed, level)
        return self.enter(m + 1 + minutes, "HideoutCanal")

    def write(self, path: Path, until: datetime | None = None) -> None:
        path.write_bytes(b"".join(raw for t, raw in self.lines
                                  if until is None or t < until))

    def append(self, path: Path, since: datetime) -> None:
        with open(path, "ab") as fh:
            fh.write(b"".join(raw for t, raw in self.lines if t >= since))


def two_days() -> Log:
    """Day 1: maps, a Reliquary Vault between a setup run and its +1 level run, an Abyss
    entered from a map, deaths (own and another player's), chat that looks like game lines.
    Day 2: maps and Hilda's Campsite (a special area)."""
    log = Log()
    log.start(0)
    log.map_run(1, "MapCrypt", 11)
    log.died(4)
    log.died(4.5, "SomeOtherPlayer")
    log.chat(5, '#Stranger: Generating level 83 area "MapFake" with seed 999')
    log.chat(5.2, "@From Stranger: hi there")
    log.map_run(10, "MapBluff", 12, minutes=2)                # setup visit
    log.enter(14, "MapVoidReliquary", 13, name="The Reliquary Vault")
    log.enter(15, "HideoutCanal")
    log.map_run(16, "MapBluff", 14, minutes=7, level=81)      # its +1 level run
    log.enter(26, "HideoutCanal")
    log.enter(27, "MapLostTowers", 15)
    log.enter(29, "Abyss_Depths1", 16)                         # from the map: a sub-area
    log.enter(31, "MapLostTowers", 15)
    log.enter(33, "HideoutCanal")
    log.close(40)
    day2 = 24 * 60
    log.start(day2)
    log.map_run(day2 + 1, "MapCrypt", 21)
    log.map_run(day2 + 10, "Map_HildaCampsite", 22, minutes=1)
    log.map_run(day2 + 14, "MapSpiderJungle", 23, minutes=9)
    log.close(day2 + 30)
    return log


def runs_of(store: Store) -> list[tuple]:
    """Every stored run as comparable values (the setup it follows by its instance)."""
    rows = store.db.execute("SELECT * FROM runs ORDER BY started_at").fetchall()
    by_id = {r["id"]: r for r in rows}
    out = []
    for r in rows:
        setup = by_id.get(r["follows_run_id"])
        subs = tuple(sorted((s["area_id"], s["seed"], round(s["seconds"]))
                            for s in store.sub_areas(r["id"])))
        deaths = store.db.execute("SELECT count(*) FROM deaths WHERE run_id = ?",
                                  (r["id"],)).fetchone()[0]
        out.append((r["area_id"], r["seed"], r["run_type"], r["category"], r["area_level"],
                    r["area_name"], r["started_at"], r["ended_at"], r["end_reason"],
                    round(r["seconds"]), r["league"], setup and (setup["area_id"], setup["seed"]),
                    subs, deaths))
    return out


def sessions_of(store: Store) -> list[tuple]:
    out = []
    for s in sorted(store.sessions(), key=lambda s: s["started_at"]):
        counted = store.session_time(s["id"])
        out.append((s["started_at"], s["ended_at"], s["end_reason"], s["partial_start"],
                    round(sum(counted.values())),
                    tuple(sorted((k, round(v)) for k, v in counted.items()))))
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name)
        self.log_path = self.dir / "Client.txt"
        self._stores: list[Store] = []

    def tearDown(self):
        for store in self._stores:
            store.close()
        self._dir.cleanup()

    def store(self, name: str) -> Store:
        store = Store(self.dir / name)
        self._stores.append(store)
        return store

    def live_truth(self, log: Log, name="truth.db", start=None, stop=None) -> Store:
        """The database the app would have if it had run from `start` (default: before the
        log's first line) to `stop` (default: after its last), polling after every line."""
        path, live, clock = self.start_live(log, name, start)
        self.feed(log, path, live, clock, stop)
        live.close(close_store=False)                 # the app quits (saves, keeps open)
        return live.store

    def start_live(self, log: Log, name: str, start=None, league=None):
        """The app starts at `start`: the log so far is in its own Client.txt copy; its
        league is `league` (chosen in Settings) or the one by date."""
        path = self.dir / f"{name}.txt"
        start = start or log.lines[0][0] - timedelta(minutes=1)
        log.write(path, until=start)
        clock = [start]
        tracker = Tracker(CLASSIFIER, OWN, IDLE)
        tracker.league = league or league_at(start)
        live = LiveTracking(path, tracker, self.store(name), clock=lambda: clock[0])
        live.poll()                                   # the startup replay
        return path, live, clock

    @staticmethod
    def feed(log: Log, path: Path, live: LiveTracking, clock: list, stop=None) -> None:
        """The game writes the following lines; the app polls after each."""
        for t, raw in log.lines:
            if t < clock[0] or (stop is not None and t >= stop):
                continue
            with open(path, "ab") as fh:
                fh.write(raw)
            clock[0] = t
            live.tracker.league = league_at(t)
            live.poll()
        if stop is not None:
            clock[0] = stop

    def rebuild(self, store: Store, rng, *, now=None, tracked=(), path=None, **kw):
        path = path or self.log_path
        now = now or T0 + timedelta(days=3)
        span = measure(path, rng)
        replay = replay_range(path, span, rng, CLASSIFIER, OWN, IDLE, league_at=league_at,
                              now=now, **kw)
        lo, hi = rebuild.view_bounds(replay)
        plan = make_plan(replay, store.rebuild_view(lo, hi), now=now, tracked=tracked)
        return replay, plan

    def apply(self, store, rng, **kw):
        replay, plan = self.rebuild(store, rng, **kw)
        store.apply_rebuild(plan)
        return plan


def both_days() -> rebuild.Range:
    return day_range("dates", date(2026, 9, 22), date(2026, 9, 22), date(2026, 9, 23))


class CatchUpTests(Base):
    """The question of 2026-12-09: does the app catch up on maps played while it wasn't
    running? No: live tracking only follows the log from the moment it starts; its startup
    replay of the log's tail only finds where the player is now (4b "Live parsing")."""

    def test_maps_played_while_the_app_was_closed_are_not_stored_at_its_next_start(self):
        log = two_days()
        log.write(self.log_path)                      # the game ran; the app didn't
        clock = [T0 + timedelta(days=1, hours=1)]     # the app starts the day after
        store = self.store("app.db")
        live = LiveTracking(self.log_path, Tracker(CLASSIFIER, OWN, IDLE), store,
                            clock=lambda: clock[0])
        live.poll()
        self.assertEqual(store.recent_runs(), [])     # 8 runs in the log, none stored
        live.close(close_store=False)

    def test_an_app_started_during_a_session_keeps_only_the_run_in_progress(self):
        log = two_days()
        app_start = Log.at(18)                        # during the +1 level run
        store = self.live_truth(log, "late.db", start=app_start, stop=Log.at(40))
        stored = [(r[0], r[1]) for r in runs_of(store)]
        self.assertEqual(stored, [("MapBluff", 14), ("MapLostTowers", 15)])
        # the three runs before it (Crypt, the setup visit, the vault) were never stored
        self.assertNotIn(("MapCrypt", 11), stored)

    def test_rebuild_catches_up_with_what_live_tracking_would_have_stored(self):
        log = two_days()
        log.write(self.log_path)
        truth = self.live_truth(log)
        # the app started late on day 1 and wasn't running on day 2
        store = self.live_truth(log, "late.db", start=Log.at(18), stop=Log.at(41))
        self.assertLess(len(runs_of(store)), len(runs_of(truth)))
        self.apply(store, both_days())
        self.assertEqual(runs_of(store), runs_of(truth))
        self.assertEqual(sessions_of(store), sessions_of(truth))

    def test_rebuild_while_the_app_runs_then_the_evening_goes_on(self):
        """The app started late and is still running: Apply adds the earlier runs and time
        to the session it tracks (also in the tracker, so its next saves keep them)."""
        log = two_days()
        log.write(self.log_path)
        truth = self.live_truth(log)
        path, live, clock = self.start_live(log, "running.db", start=Log.at(18))
        self.feed(log, path, live, clock, stop=Log.at(20))   # during the +1 level run
        now = Log.at(20)
        rng = day_range("today", date(2026, 9, 22))
        live.flush()
        replay = replay_range(path, measure(path, rng), rng, CLASSIFIER, OWN, IDLE,
                              league_at=league_at, now=now)
        plan = rebuild.plan_against(live.store, replay, now=now, tracked=live.held_sessions())
        self.assertEqual([c.run.area_id for c in plan.add],
                         ["MapCrypt", "MapBluff", "MapVoidReliquary"])
        self.assertEqual([r.area_id for r in plan.running], ["MapBluff"])
        self.assertTrue(plan.sessions[0].tracked)
        live.apply_rebuild(plan)
        self.assertEqual(live.tracker.session.started_at, Log.at(0))
        self.feed(log, path, live, clock)                    # the rest of both days
        live.close(close_store=False)
        self.assertEqual(runs_of(live.store), runs_of(truth))
        self.assertEqual(sessions_of(live.store), sessions_of(truth))

    def test_rebuild_after_the_app_quit_during_a_session(self):
        log = two_days()
        log.write(self.log_path)
        truth = self.live_truth(log)
        store = self.live_truth(log, "quit.db", stop=Log.at(19))   # quit during the +1 run
        self.apply(store, both_days())
        self.assertEqual(runs_of(store), runs_of(truth))
        self.assertEqual(sessions_of(store), sessions_of(truth))

    def test_added_runs_take_the_league_their_session_was_tracked_with(self):
        """Live tracking tags runs with the league chosen in Settings (here Standard), which
        the log doesn't show: a run added to that session takes its runs' league; a session
        the app never saw gets the league by date."""
        log = two_days()
        log.write(self.log_path)
        path, live, clock = self.start_live(log, "chosen.db", start=Log.at(18),
                                           league="Standard")
        for t, raw in log.lines:
            if clock[0] <= t < Log.at(41):
                with open(path, "ab") as fh:
                    fh.write(raw)
                clock[0] = t
                live.tracker.league = "Standard"          # chosen in Settings
                live.poll()
        live.close(close_store=False)
        store = live.store
        self.assertEqual({r["league"] for r in store.recent_runs()}, {"Standard"})
        self.apply(store, both_days())
        leagues = {(r["area_id"], r["seed"]): r["league"] for r in store.recent_runs()}
        self.assertEqual(len(leagues), 8)
        for (area, seed), league in leagues.items():
            self.assertEqual(league, "Standard" if seed < 20 else "Forbidden Rites", area)

    def test_the_whole_history_missing(self):
        log = two_days()
        log.write(self.log_path)
        truth = self.live_truth(log)
        store = self.store("empty.db")
        plan = self.apply(store, both_days())
        self.assertEqual(len(plan.add), 8)
        self.assertEqual(runs_of(store), runs_of(truth))
        self.assertEqual(sessions_of(store), sessions_of(truth))


class WholeLogImportTests(Base):
    """Settings → History → Import history goes through Rebuild with the whole Client.txt
    (1.0.1.38, the audit's finding 2): before, a second import replaced the first, so a
    league set by hand went back to the date's and runs a trimmed Client.txt no longer held
    were deleted."""

    def setUp(self):
        super().setUp()
        self.log = two_days()
        self.log.write(self.log_path)

    @staticmethod
    def whole() -> rebuild.Range:
        return day_range("all", date(2026, 9, 25))

    def test_the_whole_log_range_starts_before_any_line(self):
        rng = self.whole()
        self.assertEqual(rng.label, "The whole Client.txt")
        span = measure(self.log_path, rng)
        self.assertEqual((span.start, span.end), (0, self.log_path.stat().st_size))

    def test_a_trimmed_client_txt_never_deletes_a_run(self):
        store = self.store("a.db")
        first = self.apply(store, self.whole())
        self.assertEqual(len(first.add), 8)
        before = runs_of(store)
        # the player trimmed Client.txt (or the game began a new one): only day 2 is left
        data = b"".join(raw for t, raw in self.log.lines if t >= Log.at(24 * 60))
        self.log_path.write_bytes(data)
        _replay, plan = self.rebuild(store, self.whole())
        self.assertEqual((plan.add, plan.correct), ([], []))
        self.assertEqual(len(plan.kept), 5)          # day 1's runs: shown as kept
        self.assertEqual(len(plan.same), 3)
        self.assertTrue(any("replaced or cut" in n for n in plan.notes), plan.notes)
        store.apply_rebuild(plan)
        self.assertEqual(runs_of(store), before)

    def test_a_league_set_by_hand_is_kept_by_a_second_import(self):
        store = self.store("a.db")
        self.apply(store, self.whole())
        ids = {(r["area_id"], r["seed"]): r["id"] for r in store.recent_runs(50)}
        store.set_league([ids[("MapCrypt", 11)], ids[("MapCrypt", 21)]], "Standard")
        _replay, plan = self.rebuild(store, self.whole())
        notes = {(c.run.area_id, c.run.seed): c.notes for c in plan.same + plan.correct}
        self.assertIn("league", notes[("MapCrypt", 11)])
        store.apply_rebuild(plan)
        # and again after Client.txt was trimmed to day 2
        data = b"".join(raw for t, raw in self.log.lines if t >= Log.at(24 * 60))
        self.log_path.write_bytes(data)
        store.apply_rebuild(self.rebuild(store, self.whole())[1])
        leagues = {(r["area_id"], r["seed"]): r["league"] for r in store.recent_runs(50)}
        self.assertEqual(leagues[("MapCrypt", 11)], "Standard")
        self.assertEqual(leagues[("MapCrypt", 21)], "Standard")
        self.assertEqual(leagues[("MapBluff", 12)], "Forbidden Rites")
        self.assertEqual(len(leagues), 8)


class PlanTests(Base):
    def setUp(self):
        super().setUp()
        self.log = two_days()
        self.log.write(self.log_path)

    def test_the_preview_is_exactly_what_apply_writes(self):
        store = self.live_truth(self.log, "late.db", start=Log.at(18), stop=Log.at(41))
        before = {r[:2]: r for r in runs_of(store)}
        _replay, plan = self.rebuild(store, both_days())
        expected_added = sorted((c.run.area_id, c.run.seed) for c in plan.add)
        corrected = {(c.run.area_id, c.run.seed): c for c in plan.correct}
        store.apply_rebuild(plan)
        after = {r[:2]: r for r in runs_of(store)}
        self.assertEqual(sorted(set(after) - set(before)), expected_added)
        self.assertEqual(set(before) - set(after), set())            # nothing deleted
        for key, change in corrected.items():
            self.assertNotEqual(after[key], before[key], change.fixes)
        for key in set(before) - set(corrected):
            self.assertEqual(after[key], before[key])                # untouched
        for c in plan.add:
            row = after[(c.run.area_id, c.run.seed)]
            self.assertEqual((row[6], row[9], row[10]),
                             (str(c.run.started_at), round(c.run.seconds), c.run.league))

    def test_running_it_twice_changes_nothing_the_second_time(self):
        store = self.live_truth(self.log, "late.db", start=Log.at(18), stop=Log.at(41))
        first = self.apply(store, both_days())
        self.assertGreater(first.changes, 0)
        rows, sessions = runs_of(store), sessions_of(store)
        _replay, again = self.rebuild(store, both_days())
        self.assertEqual((again.add, again.correct, again.sessions), ([], [], []))
        self.assertEqual(len(again.same), 8)
        store.apply_rebuild(again)
        self.assertEqual((runs_of(store), sessions_of(store)), (rows, sessions))

    def test_hand_edits_and_end_map_are_kept(self):
        store = self.live_truth(self.log, "quit.db", stop=Log.at(19))
        ids = {r["area_id"]: r["id"] for r in store.recent_runs()}
        store.set_league([ids["MapCrypt"]], "Standard")                  # Set league
        store.db.execute("UPDATE runs SET run_type = 'boss_test' WHERE id = ?",
                         (ids["MapVoidReliquary"],))
        store.db.execute("UPDATE runs SET end_reason = 'manual', seconds = 30 WHERE id = ?",
                         (ids["MapBluff"],))                             # an End map press
        store.db.commit()
        before = {r[:2]: r for r in runs_of(store)}
        _replay, plan = self.rebuild(store, both_days())
        notes = {(c.run.area_id, c.run.seed): c.notes for c in plan.same + plan.correct}
        self.assertIn("league", notes[("MapCrypt", 11)])
        self.assertIn("run type", notes[("MapVoidReliquary", 13)])
        self.assertIn("End map", notes[("MapBluff", 12)])
        store.apply_rebuild(plan)
        after = {r[:2]: r for r in runs_of(store)}
        self.assertEqual(after[("MapCrypt", 11)][10], "Standard")
        self.assertEqual(after[("MapVoidReliquary", 13)][2], "boss_test")
        self.assertEqual(after[("MapBluff", 12)], before[("MapBluff", 12)])

    def test_a_range_with_no_maps_changes_nothing(self):
        store = self.live_truth(self.log, "quit.db", stop=Log.at(19))
        before = (runs_of(store), sessions_of(store))
        rng = day_range("dates", date(2026, 9, 25), date(2026, 9, 25), date(2026, 9, 26))
        span = measure(self.log_path, rng)
        self.assertEqual(span.bytes, 0)
        _replay, plan = self.rebuild(store, rng)
        self.assertEqual((plan.add, plan.correct, plan.same, plan.kept, plan.sessions),
                         ([], [], [], [], []))
        self.assertIn("Client.txt has nothing in this range.", plan.notes)
        store.apply_rebuild(plan)
        self.assertEqual((runs_of(store), sessions_of(store)), before)

    def test_only_the_range_is_touched(self):
        store = self.store("empty.db")
        day2 = day_range("dates", date(2026, 9, 22), date(2026, 9, 23))
        plan = self.apply(store, day2)
        self.assertEqual({c.run.started_at.date() for c in plan.add}, {date(2026, 9, 23)})
        self.assertEqual({r[6][:10] for r in runs_of(store)}, {"2026-09-23"})
        first = sessions_of(store)
        self.assertEqual(len(first), 1)
        self.apply(store, day_range("dates", date(2026, 9, 22), date(2026, 9, 22)))
        self.assertEqual(len(runs_of(store)), 8)
        self.assertEqual(sessions_of(store)[1], first[0])           # day 2 untouched

    def test_no_chat_and_no_other_players_are_stored(self):
        store = self.store("empty.db")
        self.apply(store, both_days())
        dump = "\n".join(store.db.iterdump())
        for text in ("SomeOtherPlayer", "Stranger", "MapFake", "hi there"):
            self.assertNotIn(text, dump)
        self.assertIn("TestHero", dump)                              # own deaths only

    def test_the_run_in_progress_is_left_to_live_tracking(self):
        log = Log()
        log.start(0)
        log.map_run(1, "MapCrypt", 11)
        log.enter(10, "HideoutCanal")
        log.enter(11, "MapBluff", 12)                                # still in it
        log.write(self.log_path)
        store = self.store("empty.db")
        _replay, plan = self.rebuild(store, both_days(), now=Log.at(13))
        self.assertEqual([r.area_id for r in plan.running], ["MapBluff"])
        self.assertEqual([c.run.area_id for c in plan.add], ["MapCrypt"])


class LogFileTests(Base):
    def test_measure_finds_the_range_by_its_times(self):
        log = two_days()
        log.write(self.log_path)
        data = self.log_path.read_bytes()
        day2 = day_range("dates", date(2026, 9, 23), date(2026, 9, 23))
        span = measure(self.log_path, day2)
        self.assertTrue(data[span.start:].startswith(b"2026/09/23"))
        self.assertEqual(span.end, len(data))
        self.assertEqual((span.first_time, span.last_time), (Log.at(0), Log.at(24 * 60 + 30)))
        day1 = day_range("dates", date(2026, 9, 22), date(2026, 9, 22))
        self.assertEqual(measure(self.log_path, day1).end, span.start)

    def test_a_log_that_was_replaced_or_cut(self):
        log = two_days()
        log.write(self.log_path)
        store = self.store("a.db")
        self.apply(store, both_days())
        before = runs_of(store)
        # the user deleted Client.txt; the game began a new one on day 2, cut mid-line
        data = b"".join(raw for t, raw in log.lines if t >= Log.at(24 * 60))
        self.log_path.write_bytes(b"ld 12 [INFO Client 1] half a line\r\n" + data)
        _replay, plan = self.rebuild(store, both_days())
        self.assertTrue(any("replaced or cut" in n for n in plan.notes), plan.notes)
        self.assertEqual((plan.add, plan.correct), ([], []))
        self.assertEqual(len(plan.kept), 5)                          # day 1's: kept
        store.apply_rebuild(plan)
        self.assertEqual(runs_of(store), before)

    def test_a_log_replaced_while_it_is_read_shows_nothing(self):
        log = two_days()
        log.write(self.log_path)
        span = measure(self.log_path, both_days())
        self.log_path.write_bytes(self.log_path.read_bytes()[:500])  # cut meanwhile
        with self.assertRaises(LogChanged):
            replay_range(self.log_path, span, both_days(), CLASSIFIER, OWN, IDLE)

    def test_cancelling_stops_the_read_and_returns_nothing(self):
        log = two_days()
        log.write(self.log_path)
        span = measure(self.log_path, both_days())
        calls = []

        def cancelled():
            calls.append(1)
            return len(calls) > 2
        with self.assertRaises(RebuildCancelled):
            replay_range(self.log_path, span, both_days(), CLASSIFIER, OWN, IDLE,
                         cancelled=cancelled, step=256)

    def test_reading_starts_at_the_game_start_before_the_range(self):
        log = two_days()
        log.write(self.log_path)
        # a range starting during day 1's session: the game start is read first
        rng = rebuild.Range(Log.at(20), Log.at(60), "part")
        span = measure(self.log_path, rng)
        replay = replay_range(self.log_path, span, rng, CLASSIFIER, OWN, IDLE)
        self.assertEqual(replay.read_from, 0)
        self.assertFalse(replay.sessions[0].partial_start)
        # and it reads on to the end of the session open at the range's end
        rng = rebuild.Range(Log.at(0), Log.at(20), "part")
        replay = replay_range(self.log_path, measure(self.log_path, rng), rng, CLASSIFIER,
                              OWN, IDLE)
        self.assertEqual(replay.sessions[0].end_reason, "game_closed")
        self.assertLess(replay.read_to, self.log_path.stat().st_size)


class BigLogTests(Base):
    def test_a_big_log_is_quick_and_small_in_memory(self):
        """About 40 MB of log (a week of heavy play with chatter between the area lines):
        the range is found at once and read at a steady pace without holding the file."""
        log = Log()
        filler = ("[DEBUG Client 1] [SHADER] Delay: OFF " + "x" * 120)
        m = 0.0
        day_marks = []
        for day in range(7):
            m = day * 24 * 60
            day_marks.append(m)
            log.start(m)
            for i in range(150):                           # 150 maps a day
                log.map_run(m + 1, "MapCrypt" if i % 2 else "MapBluff", 1000 + day * 1000 + i)
                for k in range(150):
                    log._add(m + 2 + k * 0.03, filler)
                m += 8
            log.close(m + 1)
        log.lines.sort(key=lambda x: x[0])
        log.write(self.log_path)
        size = self.log_path.stat().st_size
        self.assertGreater(size, 30 * 1024 * 1024)
        rng = day_range("dates", date(2026, 9, 22), date(2026, 9, 22), date(2026, 9, 29))
        started = time.perf_counter()
        span = measure(self.log_path, rng)
        measured = time.perf_counter() - started
        self.assertLess(measured, 0.5)
        tracemalloc.start()
        started = time.perf_counter()
        store = self.store("big.db")
        replay, plan = self.rebuild(store, rng)
        took = time.perf_counter() - started
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertEqual(len(plan.add), 7 * 150)
        self.assertLess(peak, 40 * 1024 * 1024, f"{peak / 1e6:.1f} MB")
        self.assertLess(took, 30.0)
        print(f"\n  big log: {size / 1e6:.1f} MB, measure {measured * 1000:.0f} ms, "
              f"read and plan {took:.1f} s, peak {peak / 1e6:.1f} MB", end="")


class BackupTests(Base):
    def test_the_backup_is_made_and_restores_the_database(self):
        log = two_days()
        log.write(self.log_path)
        db = self.dir / "userdata" / "windhover.db"
        store = self.live_truth(log, "late.db", start=Log.at(18), stop=Log.at(41))
        store.close()
        self._stores.remove(store)
        shutil.copy(self.dir / "late.db", db.parent.mkdir(parents=True) or db)
        store = Store(db)
        before = (runs_of(store), sessions_of(store))
        backup = store.backup(db.parent / "backups")
        self.assertTrue(backup.name.startswith("windhover-2"))
        self.apply(store, both_days())
        self.assertNotEqual(runs_of(store), before[0])
        store.close()
        # the restore note: quit, copy the backup over the database, remove -wal and -shm
        for extra in (db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm")):
            extra.unlink(missing_ok=True)
        shutil.copy(backup, db)
        restored = Store(db)
        self.assertEqual((runs_of(restored), sessions_of(restored)), before)
        restored.close()



class WellOfSoulsArenaRebuildTests(unittest.TestCase):
    """1.0.1.17: Rebuild from Client.txt (and so the catch-up at start, and the history
    import) follows the arena's rule: of the five real visits only Kulemak's fight of
    2026-12-15 23:23 is an "Abyss pinnacle" run."""

    def test_only_the_fight_is_a_run(self):
        from tests.test_tracker import ARENA_FIXTURE
        from windhover.history_import import replay_history
        rng = rebuild.Range(datetime(2026, 11, 1), datetime(2026, 12, 17), "test")
        replay = replay_range(ARENA_FIXTURE, measure(ARENA_FIXTURE, rng), rng, CLASSIFIER,
                              OWN, IDLE)
        imported = replay_history(ARENA_FIXTURE, CLASSIFIER, OWN, IDLE)
        for sessions in (replay.sessions, imported):
            runs = [r for s in sessions for r in s.runs]
            self.assertEqual([(r.area_id, r.run_type, r.started_at) for r in runs],
                             [("Abyss_Pinnacle", "abyss_pinnacle",
                               datetime(2026, 12, 15, 23, 23, 12))])


if __name__ == "__main__":
    unittest.main()
