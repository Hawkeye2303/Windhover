import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from tests.test_tracker import CLASSIFIER, Script
from windhover.storage import Store
from windhover.storage.store import SCHEMA_VERSION
from windhover.tracker import Tracker


def counts(store):
    return {t: store.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("sessions", "runs", "sub_areas", "deaths", "level_ups")}


def play(s: Script):
    s.start(0)
    s.enter(0, "HideoutCanal")
    s.enter(1, "MapCrypt", seed=111)
    s.loading(1.1, "Crypt")
    s.enter(3, "Abyss_Depths1", seed=900)
    s.died(4)
    s.died(4.5, name="OtherPlayer")             # not own: never stored
    s.enter(5, "MapCrypt", seed=111)
    s.level(6)
    s.enter(7, "HideoutCanal")
    s.enter(8, "MapBluff", seed=222)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()

    def tearDown(self):
        self.store.close()

    def test_saves_session_runs_sub_areas_and_own_events(self):
        s = Script()
        play(s)
        sid = self.store.save_session(s.tracker.session)
        self.assertEqual(counts(self.store),
                         {"sessions": 1, "runs": 2, "sub_areas": 1, "deaths": 1, "level_ups": 1})
        crypt, bluff = self.store.runs(sid)
        self.assertEqual((crypt["area_id"], crypt["area_name"], crypt["run_type"]),
                         ("MapCrypt", "Crypt", "map"))
        self.assertEqual((crypt["seconds"], crypt["sub_area_seconds"], crypt["deaths"]), (240, 120, 1))
        self.assertEqual((crypt["end_reason"], crypt["ended_at"]), ("new_run", "2026-09-22 20:07:00"))
        self.assertIsNone(bluff["end_reason"])
        self.assertEqual(self.store.deaths(sid)[0]["character"], "TestHero")
        self.assertEqual(self.store.session_time(sid),
                         {"hideout": 120.0, "map": 237.0, "loading": 3.0, "league": 120.0})
        self.assertNotIn("OtherPlayer", repr([tuple(r) for r in self.store.deaths(sid)]))

    def test_recent_runs_newest_first_with_filter_and_paging(self):
        s = Script()
        play(s)
        s.enter(9, "HideoutCanal")
        s.enter(10, "ExpeditionLogBook_Atoll", seed=333)
        self.store.save_session(s.tracker.session)
        runs = self.store.recent_runs()
        self.assertEqual([r["area_id"] for r in runs],
                         ["ExpeditionLogBook_Atoll", "MapBluff", "MapCrypt"])
        crypt = runs[2]
        self.assertEqual((crypt["sub_area_count"], crypt["sub_area_seconds"], crypt["deaths"]),
                         (1, 120, 1))
        self.assertEqual([r["area_id"] for r in self.store.recent_runs(run_type="map")],
                         ["MapBluff", "MapCrypt"])
        self.assertEqual([r["area_id"] for r in self.store.recent_runs(limit=1, offset=1)],
                         ["MapBluff"])
        self.assertEqual(self.store.run_types(), [("map", 2), ("expedition_logbook", 1)])

    def test_saving_again_merges_without_duplicates(self):
        s = Script()
        play(s)
        sid = self.store.save_session(s.tracker.session)
        s.enter(10, "HideoutCanal")
        s.close(11)
        self.assertEqual(self.store.save_session(s.tracker.last_session), sid)
        self.assertEqual(counts(self.store)["runs"], 2)
        session = self.store.sessions()[0]
        self.assertEqual((session["end_reason"], session["ended_at"]), ("game_closed", "2026-09-22 20:11:00"))
        self.assertEqual(self.store.runs(sid)[1]["seconds"], 120)

    def test_overlay_restart_replaying_the_tail_merges_into_the_open_session(self):
        first = Script()
        play(first)
        sid = self.store.save_session(first.tracker.session)

        # Overlay restarted; the replayed tail starts mid-session (no game start line).
        second = Script()
        second.enter(5, "MapCrypt", seed=111)       # partial view of MapCrypt
        second.enter(7, "HideoutCanal")
        second.enter(8, "MapBluff", seed=222)
        second.enter(12, "HideoutCanal")
        second.enter(13, "MapPort", seed=333)       # new since the last save
        self.assertTrue(second.tracker.session.partial_start)
        self.assertEqual(self.store.save_session(second.tracker.session), sid)

        self.assertEqual(counts(self.store)["sessions"], 1)
        runs = {r["area_id"]: r for r in self.store.runs(sid)}
        self.assertEqual(set(runs), {"MapCrypt", "MapBluff", "MapPort"})
        self.assertEqual(runs["MapCrypt"]["seconds"], 240)            # kept the fuller value
        self.assertEqual(runs["MapCrypt"]["started_at"], "2026-09-22 20:01:00")
        self.assertEqual(runs["MapBluff"]["seconds"], 240)
        self.assertEqual(self.store.sessions()[0]["started_at"], "2026-09-22 20:00:00")
        self.assertEqual(self.store.sessions()[0]["partial_start"], 0)

    def test_partial_session_far_from_open_session_is_new_and_old_one_closed(self):
        first = Script()
        play(first)
        self.store.save_session(first.tracker.session)
        later = Script()
        later.enter(120, "MapPort", seed=333)          # 2 h later, end of old one never seen
        self.store.save_session(later.tracker.session)
        old, new = sorted(self.store.sessions(), key=lambda r: r["started_at"])
        self.assertEqual((old["end_reason"], old["ended_at"]), ("unknown", "2026-09-22 20:08:00"))
        self.assertIsNone(new["end_reason"])
        bluff = [r for r in self.store.runs(old["id"]) if r["area_id"] == "MapBluff"][0]
        self.assertEqual((bluff["end_reason"], bluff["ended_at"]), ("unknown", "2026-09-22 20:08:00"))

    def test_same_instance_revisited_as_separate_run_is_stored_twice(self):
        # Seen in the sample log: portal back to a boss/map after another run started.
        s = Script()
        s.enter(0, "MapUberBoss_Ritual", seed=5)
        s.enter(1, "HideoutCanal")
        s.enter(2, "ExpeditionLogBook_Atoll", seed=6)
        s.enter(4, "HideoutCanal")
        s.enter(5, "MapUberBoss_Ritual", seed=5)
        s.enter(8, "HideoutCanal")
        sid = self.store.save_session(s.tracker.session)
        self.store.save_session(s.tracker.session)
        boss = [r for r in self.store.runs(sid) if r["area_id"] == "MapUberBoss_Ritual"]
        self.assertEqual([r["seconds"] for r in boss], [60, 180])

    def test_tail_replay_inside_a_closed_session_joins_it(self):
        first = Script()
        play(first)
        first.enter(10, "HideoutCanal")
        first.close(11)
        sid = self.store.save_session(first.tracker.last_session)
        replay = Script()                           # tail starts inside the closed session
        replay.enter(8, "MapBluff", seed=222)
        replay.enter(10, "HideoutCanal")
        replay.close(11)
        self.assertEqual(self.store.save_session(replay.tracker.last_session), sid)
        self.assertEqual(counts(self.store)["sessions"], 1)
        self.assertEqual(self.store.sessions()[0]["end_reason"], "game_closed")

    def test_resumed_run_is_open_again_in_the_database(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.tick(15)
        sid = self.store.save_session(s.tracker.session)
        self.assertEqual(self.store.runs(sid)[0]["end_reason"], "idle")
        s.enter(16, "MapCrypt", seed=111)
        self.store.save_session(s.tracker.session)
        self.assertIsNone(self.store.runs(sid)[0]["end_reason"])

    def test_file_database_is_created_and_reopened(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sub" / "test.db"
            store = Store(path)
            s = Script()
            play(s)
            store.save_session(s.tracker.session)
            store.close()
            store = Store(path)
            self.assertEqual(counts(store)["runs"], 2)
            store.close()

    def test_follow_up_link_is_stored_loaded_and_listed(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1, level=80)
        s.enter(2, "HideoutCanal")
        s.enter(3, "MapCrypt", seed=2, level=81)
        sid = self.store.save_session(s.tracker.session)
        self.store.save_session(s.tracker.session)            # idempotent
        setup, follow_up = self.store.runs(sid)
        self.assertEqual((setup["follows_run_id"], follow_up["follows_run_id"]), (None, setup["id"]))
        newest = self.store.recent_runs()
        self.assertEqual([(r["id"], r["follow_up_id"]) for r in newest],
                         [(follow_up["id"], None), (setup["id"], follow_up["id"])])
        loaded = self.store.load_session(sid)
        self.assertEqual(loaded.runs[1].follows_run_id, loaded.runs[0].run_id)

    def test_version_1_database_is_upgraded(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "v1.db"
            from windhover.storage.store import _SCHEMA
            db = sqlite3.connect(path)
            db.executescript(_SCHEMA + "PRAGMA user_version = 1;")
            db.execute("INSERT INTO sessions (started_at, partial_start) VALUES ('2026-09-01 10:00:00', 0)")
            db.commit()
            db.close()
            store = Store(path)
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            backups = list((Path(d) / "backups").glob("windhover-*.db"))
            self.assertEqual(len(backups), 1)            # copied before the migration
            old = sqlite3.connect(backups[0])
            self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 1)
            old.close()
            self.assertEqual(store.sessions()[0]["source"], "live")   # old rows count as live
            self.assertIn("follows_run_id",
                          [c[1] for c in store.db.execute("PRAGMA table_info(runs)")])
            store.close()

    def test_new_or_current_database_is_not_backed_up(self):
        with tempfile.TemporaryDirectory() as d:
            Store(Path(d) / "db.db").close()
            Store(Path(d) / "db.db").close()
            self.assertFalse((Path(d) / "backups").exists())

    def test_league_tag_filters_and_fixing_it(self):
        s = Script()
        s.tracker.league = "Forbidden Rites"
        play(s)                                       # MapCrypt, MapBluff
        s.tracker.league = None
        s.enter(9, "HideoutCanal")
        s.enter(10, "MapPort", seed=333)              # untagged
        sid = self.store.save_session(s.tracker.session)
        names = lambda **kw: [r["area_id"] for r in self.store.recent_runs(**kw)]
        self.assertEqual(names(league="Forbidden Rites"), ["MapBluff", "MapCrypt"])
        self.assertEqual(names(league=""), ["MapPort"])
        self.assertEqual(len(names()), 3)
        self.assertEqual(self.store.run_types("Forbidden Rites"), [("map", 2)])
        self.assertEqual(self.store.run_leagues(), [(None, 1), ("Forbidden Rites", 2)])
        bluff = next(r["id"] for r in self.store.runs(sid) if r["area_id"] == "MapBluff")
        self.assertEqual(self.store.set_league([bluff], "Standard"), 1)
        self.store.save_session(s.tracker.session)    # a later live save keeps the fixed tag
        self.assertEqual(names(league="Standard"), ["MapBluff"])
        loaded = self.store.load_session(sid)
        self.assertEqual([r.league for r in loaded.runs], ["Forbidden Rites", "Standard", None])

    def test_backup_copies_the_database_and_keeps_the_newest_five(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "db.db")
            s = Script()
            play(s)
            store.save_session(s.tracker.session)
            folder = Path(d) / "backups"
            for i in range(7):
                (folder / f"windhover-20260101-00000{i}.db").parent.mkdir(exist_ok=True)
                (folder / f"windhover-20260101-00000{i}.db").write_bytes(b"old")
            copy = store.backup(folder)
            store.close()
            self.assertEqual(len(list(folder.glob("windhover-*.db"))), 5)
            self.assertTrue(copy.exists())
            restored = Store(copy)
            self.assertEqual(counts(restored)["runs"], 2)
            restored.close()


    def test_stored_reliquary_vaults_are_retagged_once_after_a_backup(self):
        """v0.38.0: runs stored while the vault was a map become run type reliquary_vault
        (category league) and their time moves from map to league time; the file is backed
        up first; the schema stays 3 (the main branch's app still opens it)."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "db.db"
            store = Store(path)
            self.assertEqual(store.retagged, 0)
            s = Script()
            s.start(0)
            s.enter(0, "MapCrypt", seed=1)
            s.enter(4, "HideoutCanal")
            s.enter(5, "MapVoidReliquary", seed=7, level=65)
            s.enter(6, "HideoutCanal")
            s.close(7)
            sid = store.save_session(s.tracker.last_session)
            # as an older version stored it: a map, its time map time
            store.db.execute("UPDATE runs SET run_type = 'map', category = 'map' "
                             "WHERE area_id = 'MapVoidReliquary'")
            store.db.execute("UPDATE session_time SET seconds = 300 WHERE category = 'map'")
            store.db.execute("DELETE FROM session_time WHERE category = 'league'")
            store.db.commit()
            store.close()
            store = Store(path)
            self.assertEqual(store.retagged, 1)
            self.assertEqual(len(list((Path(d) / "backups").glob("windhover-*.db"))), 1)
            vault = [r for r in store.runs(sid) if r["area_id"] == "MapVoidReliquary"][0]
            self.assertEqual((vault["run_type"], vault["category"]), ("reliquary_vault", "league"))
            self.assertEqual(store.session_time(sid),
                             {"map": 240.0, "league": 60.0, "hideout": 120.0})
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 3)
            store.close()
            store = Store(path)                      # nothing left to do: no second backup
            self.assertEqual(store.retagged, 0)
            self.assertEqual(len(list((Path(d) / "backups").glob("windhover-*.db"))), 1)
            store.close()

    def test_stored_special_areas_are_retagged_once_after_a_backup(self):
        """v0.39.0: Moment of Zen, Hilda's Campsite and every claimable hideout stored as
        maps become run type special_area (category league), their time league time; Site
        of the Chosen and other maps are left alone."""
        special = ("MapUniqueMerchant03_Raft", "Map_HildaCampsite", "MapHideoutCanal_Claimable",
                   "MapHideoutShoreline_Claimable")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "db.db"
            store = Store(path)
            s = Script()
            s.start(0)
            s.enter(0, "MapCrypt", seed=1)
            s.enter(4, "HideoutCanal")
            s.enter(5, "MapSiteOfTheChosen", seed=2)
            s.enter(6, "HideoutCanal")
            for i, area in enumerate(special):
                s.enter(7 + 2 * i, area, seed=10 + i, level=65)   # one minute each
                s.enter(8 + 2 * i, "HideoutCanal")
            s.close(16)
            sid = store.save_session(s.tracker.last_session)
            store.db.execute("UPDATE runs SET run_type = 'map', category = 'map'")
            store.db.execute("UPDATE session_time SET seconds = 540 WHERE category = 'map'")
            store.db.execute("DELETE FROM session_time WHERE category = 'league'")
            store.db.commit()
            store.close()
            store = Store(path)
            self.assertEqual(store.retagged, 4)
            self.assertEqual(len(list((Path(d) / "backups").glob("windhover-*.db"))), 1)
            types = {r["area_id"]: (r["run_type"], r["category"]) for r in store.runs(sid)}
            self.assertEqual(types, {"MapCrypt": ("map", "map"),
                                     "MapSiteOfTheChosen": ("map", "map"),
                                     **{a: ("special_area", "league") for a in special}})
            self.assertEqual(store.session_time(sid)["map"], 300.0)
            self.assertEqual(store.session_time(sid)["league"], 240.0)
            store.close()
            store = Store(path)
            self.assertEqual(store.retagged, 0)
            store.close()

    def test_newer_schema_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.db"
            db = sqlite3.connect(path)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
            db.close()
            with self.assertRaises(RuntimeError):
                Store(path)

    def test_a_newer_database_is_never_changed(self):
        # v0.46.4 (review C-2): refused before anything opens it for writing, in either
        # journal mode, with a plain message; the file's bytes stay the same, no -wal appears
        from windhover.storage import NewerDatabase
        for mode in ("delete", "wal"):
            with self.subTest(mode), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "test.db"
                db = sqlite3.connect(path)
                db.execute(f"PRAGMA journal_mode = {mode}")
                db.execute("CREATE TABLE future (x)")
                db.execute("INSERT INTO future VALUES (1)")
                db.commit()
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
                db.commit()
                db.close()
                before = path.read_bytes()
                files = sorted(p.name for p in Path(d).iterdir())
                with self.assertRaises(NewerDatabase) as caught:
                    Store(path)
                self.assertIn(f"schema {SCHEMA_VERSION + 1}", str(caught.exception))
                self.assertIn("It was not changed", str(caught.exception))
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(sorted(p.name for p in Path(d).iterdir()), files)


if __name__ == "__main__":
    unittest.main()
