"""Areas no rule of data/areas.json covers (v0.25.4, Part H of 2026-12-07): the list Settings
→ Diagnostics shows, and how the tracker handles one (v0.71.1): an id starting with "Map" is a
new map (a map run, listed when new); entered from a map an unknown area stays part of it; from
the hideout or a town it is like a town (the open map pauses). All ids here are made up."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests.test_live import line
from tests.test_tracker import CLASSIFIER, Script
from windhover.live import LiveTracking
from windhover.logparser import events as ev
from windhover.logparser.areas import AreaCategory as C
from windhover.storage import Store
from windhover.tracker import (EndReason, RunResumed, RunStarted, SubAreaEntered,
                               Tracker, summarize)
from windhover.ui.view_model import build_view, type_label
from windhover.unknown_areas import MAX_AREAS, UnknownAreas

T0 = datetime(2026, 12, 11, 21, 30)
NEW = "Kalguur_Vault_1"   # an invented 1.0 area id no rule covers


def entered(area_id, minute=0, level=80, seed=7):
    return ev.AreaEntered(T0 + timedelta(minutes=minute), 0, area_id, level, seed)


def loading(name, minute=0.1):
    return ev.LoadingScreenFinished(T0 + timedelta(minutes=minute), 0, name, 3.0)


class UnknownAreasTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "unknown_areas.json"

    def test_new_area_is_listed_with_name_level_first_seen_and_count(self):
        self.assertEqual(CLASSIFIER.classify(NEW).category, C.UNKNOWN)
        areas = UnknownAreas(self.path, CLASSIFIER)
        self.assertTrue(areas.note(entered(NEW, 0, level=81)))
        self.assertTrue(areas.note(loading("The Kalguuran Vault")))
        areas.note(entered("HideoutCanal", 5))
        areas.note(loading("Canal Hideout", 5.1))          # a known area's name: not taken
        areas.note(entered(NEW, 9, level=82, seed=8))
        self.assertEqual(areas.text(), f"{NEW} · The Kalguuran Vault · level 82 · "
                                       f"first seen 2026-12-11 21:30 · 2 times")
        again = UnknownAreas(self.path, CLASSIFIER)        # saved, read back
        self.assertEqual(again.text(), areas.text())
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(set(saved["areas"][0]),
                         {"area_id", "name", "level", "first_seen", "last_seen", "count",
                          "kind"})   # kind since v0.71.1 (main ignores it)

    def test_known_areas_and_the_startup_replay_are_not_counted(self):
        areas = UnknownAreas(self.path, CLASSIFIER)
        for area_id in ("MapCrypt", "HideoutCanal", "G1_town", "G1_7", "Abyss_Foo"):
            self.assertFalse(areas.note(entered(area_id)))
        self.assertFalse(areas.note(entered(NEW), record=False))
        self.assertFalse(areas.note(loading("The Kalguuran Vault"), record=False))
        self.assertEqual(areas.entries(), [])
        self.assertFalse(self.path.exists())

    def test_ids_a_new_rule_covers_are_dropped(self):
        areas = UnknownAreas(self.path, CLASSIFIER)
        areas.note(entered(NEW))
        areas.note(entered("MapNewThing"))                  # a map: never listed
        from windhover.logparser.areas import AreaClassifier, AreaInfo
        updated = AreaClassifier([("Kalguur_.*", AreaInfo(C.LEAGUE, "kalguur"))])
        self.assertEqual(UnknownAreas(self.path, updated).entries(), [])

    def test_the_list_is_bounded_and_an_unreadable_file_is_ignored(self):
        areas = UnknownAreas(self.path, CLASSIFIER)
        for i in range(MAX_AREAS + 5):
            areas.note(entered(f"New_{i:03}", minute=i))
        self.assertEqual(len(areas.entries()), MAX_AREAS)
        self.assertNotIn("New_000", areas.areas)            # the oldest went first
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(UnknownAreas(self.path, CLASSIFIER).entries(), [])

    def test_five_hundred_are_kept_across_a_restart(self):
        """Review C-5 (v0.76.10): 500, not 100: 1.0's new maps alone can pass 100."""
        self.assertEqual(MAX_AREAS, 500)
        areas = UnknownAreas(self.path, CLASSIFIER)
        for i in range(150):
            areas.note(entered(f"New_{i:03}", minute=i))
        again = UnknownAreas(self.path, CLASSIFIER)
        self.assertEqual(len(again.entries()), 150)
        self.assertIn("New_000", again.areas)               # the first ones stay


class LiveUnknownAreasTests(unittest.TestCase):
    def test_only_lines_after_the_start_are_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "Client.txt"
            log.write_bytes(line("20:50:00", f'Generating level 80 area "{NEW}" with seed 3')
                            + line("20:50:04", "[LOADING SCREEN] (Old Vault) Duration = 3.0 seconds"))
            areas = UnknownAreas(Path(d) / "unknown_areas.json", CLASSIFIER)
            now = [datetime(2026, 9, 22, 21, 0)]
            live = LiveTracking(log, Tracker(CLASSIFIER, ["TestHero"]), Store(),
                                clock=lambda: now[0], unknown_areas=areas)
            live.poll()                                         # the startup replay
            self.assertEqual(areas.entries(), [])
            with open(log, "ab") as fh:
                fh.write(line("21:00:10", f'Generating level 81 area "{NEW}" with seed 4')
                         + line("21:00:14", "[LOADING SCREEN] (The Vault) Duration = 3.0 seconds"))
            now[0] = datetime(2026, 9, 22, 21, 1)
            live.poll()
            [area] = areas.entries()
            self.assertEqual((area.area_id, area.name, area.level, area.count),
                             (NEW, "The Vault", 81, 1))
            live.close()


class NewMapTests(unittest.TestCase):
    """Case 1 (v0.71.1, the maintainer's rule): an id starting with "Map" is a new map: a run that
    counts as a map, and listed in Diagnostics when no stored run has had it."""

    def test_a_new_map_is_a_map_run_that_counts(self):
        s = Script()
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapConquerorsCitadel", seed=31)
        s.enter(6, "HideoutCanal")
        [run] = s.runs
        self.assertEqual((run.run_type, run.category), ("map", C.MAP))
        self.assertEqual(summarize(s.tracker.session, s.at(7)).maps, 1)

    def test_without_the_catch_all_rule_the_code_still_makes_it_a_map(self):
        from windhover.logparser.areas import AreaClassifier, AreaInfo
        narrow = AreaClassifier([("MapCrypt", AreaInfo(C.MAP, "map")),
                                 ("Hideout.*", AreaInfo(C.HIDEOUT, None))])
        self.assertEqual(narrow.classify("MapConquerorsCitadel").run_type, "map")
        self.assertEqual(narrow.classify("ConquerorKeep").category, C.UNKNOWN)
        s = Script()
        s.tracker = Tracker(narrow, ["TestHero"])
        s.enter(0, "MapConquerorsCitadel", seed=31)
        self.assertEqual(s.tracker.current_run.run_type, "map")

    def test_it_is_listed_until_a_run_of_it_is_stored(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "unknown_areas.json"
            areas = UnknownAreas(path, CLASSIFIER, known_maps={"MapCrypt"})
            self.assertFalse(areas.note(entered("MapCrypt")))           # stored before
            self.assertTrue(areas.note(entered("MapConquerorsCitadel", level=79)))
            areas.note(loading("Conquerors' Citadel"))
            self.assertEqual(areas.text(), "MapConquerorsCitadel · new map, counted as a map · "
                                           "Conquerors' Citadel · level 79 · first seen "
                                           "2026-12-11 21:30 · 1 time")
            again = UnknownAreas(path, CLASSIFIER, known_maps={"MapCrypt",
                                                                "MapConquerorsCitadel"})
            self.assertEqual(len(again.entries()), 1)                   # kept, not counted
            self.assertFalse(again.note(entered("MapConquerorsCitadel")))
            self.assertEqual(UnknownAreas(None, CLASSIFIER).note(entered("MapNew")), False)

    def test_the_app_knows_the_stored_map_ids(self):
        store = Store()
        s = Script()
        s.enter(0, "MapCrypt", seed=1)
        s.enter(3, "ExpeditionLogBook_Atoll", seed=2)
        s.close(5)
        store.save_session(s.tracker.last_session)
        self.assertEqual(store.map_ids(), {"MapCrypt"})
        store.close()


class UnknownFromAHubTests(unittest.TestCase):
    """Case 2 (v0.71.1): any other unknown area entered from the hideout or a town is listed
    as unknown but handled like a town: the open map pauses, nothing ends, no run starts."""

    def test_the_open_map_pauses_and_goes_on(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=111)
        s.enter(3, "HideoutCanal")
        s.enter(4, NEW, seed=5)                   # from the hideout
        s.enter(6, "G1_town")
        s.enter(7, "Conqueror_Encampment", seed=6)   # from a town
        s.enter(8, "HideoutCanal")
        s.enter(9, "MapCrypt", seed=111)          # back through the portal
        s.enter(12, "HideoutCanal")
        [run] = s.runs
        self.assertTrue(run.is_open)
        self.assertEqual((run.seconds, run.sub_areas), (6 * 60, {}))   # only time inside
        self.assertEqual(len(s.kinds(RunStarted)), 1)
        self.assertEqual(s.tracker.session.seconds_by_category[C.UNKNOWN], 2 * 60 + 60)

    def test_it_is_listed_in_diagnostics(self):
        areas = UnknownAreas(None, CLASSIFIER)
        self.assertTrue(areas.note(entered(NEW)))
        self.assertTrue(areas.note(entered("Conqueror_Encampment", 2)))
        self.assertEqual({a.area_id for a in areas.entries()}, {NEW, "Conqueror_Encampment"})
        self.assertEqual({a.kind for a in areas.entries()}, {""})

    def test_a_long_stay_ends_the_map_by_the_idle_timeout_and_it_resumes(self):
        s = Script(idle_minutes=10)
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.enter(6, NEW, seed=5)                   # from the hideout: like a town
        s.tick(16)                                # 11 min outside the map
        run = s.runs[0]
        self.assertEqual((run.end_reason, run.ended_at), (EndReason.IDLE, s.at(5)))
        s.enter(18, "MapCrypt", seed=111)
        self.assertEqual(len(s.runs), 1)
        self.assertTrue(run.is_open)
        self.assertEqual(len(s.kinds(RunResumed)), 1)

    def test_a_new_map_after_it_is_a_new_run(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(3, "HideoutCanal")
        s.enter(4, "WraeclastHub_Town9", seed=6)
        s.enter(5, "MapBluff", seed=222)
        crypt, bluff = s.runs
        self.assertEqual((crypt.end_reason, crypt.ended_at), (EndReason.NEW_RUN, s.at(3)))
        self.assertTrue(bluff.is_open)

    def test_between_a_setup_run_and_its_follow_up_it_keeps_the_link(self):
        s = Script()
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapCrypt", seed=1, level=80)
        s.enter(3, "HideoutCanal")
        s.enter(4, NEW, seed=50)
        s.enter(5, "HideoutCanal")
        s.enter(8, "MapCrypt", seed=2, level=81)
        setup, follow_up = s.runs
        self.assertEqual(follow_up.follows_run_id, setup.run_id)

    def test_the_overlay_names_the_area_and_keeps_the_map(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.loading(0.1, "Crypt")
        s.enter(2, "HideoutCanal")
        s.enter(3, NEW, seed=5, level=81)
        s.loading(3.1, "The Kalguuran Vault")
        view = build_view(s.tracker, s.at(4))
        self.assertEqual(view.run_title, "Crypt")
        self.assertEqual(view.location, "Area: The Kalguuran Vault")


class UnknownFromAMapTests(unittest.TestCase):
    """Case 3 (v0.71.0, unchanged): entered from a map it stays part of that map."""

    def test_it_joins_the_map(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapCrypt", seed=111)
        s.enter(4, NEW, seed=5)
        s.enter(6, "MapCrypt", seed=111)
        s.enter(9, "HideoutCanal")
        [run] = s.runs
        self.assertTrue(run.is_open)
        self.assertEqual((run.seconds, run.sub_area_seconds), (6 * 60, 2 * 60))
        self.assertEqual(run.sub_areas[(NEW, 5)].run_type, "unknown_area")
        self.assertEqual(len(s.kinds(SubAreaEntered)), 1)
        buckets = s.tracker.session.seconds_by_category
        self.assertEqual((buckets[C.MAP], buckets[C.UNKNOWN]), (360, 120))

    def test_the_overlay_shows_the_map_run(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.loading(0.1, "Crypt")
        s.enter(1, NEW, seed=5)
        view = build_view(s.tracker, s.at(2))
        self.assertEqual((view.run_title, view.location), ("Crypt", ""))


class StoredTests(unittest.TestCase):
    def test_live_tracking_stores_only_the_map_and_lists_the_area(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "Client.txt"
            log.write_bytes(line("20:59:00", 'Generating level 1 area "HideoutCanal" with seed 1'))
            areas = UnknownAreas(Path(d) / "unknown_areas.json", CLASSIFIER, known_maps=set())
            now = [datetime(2026, 9, 22, 21, 0)]
            store = Store()
            live = LiveTracking(log, Tracker(CLASSIFIER, ["TestHero"]), store,
                                clock=lambda: now[0], unknown_areas=areas)
            live.poll()
            with open(log, "ab") as fh:
                fh.write(line("21:00:10", 'Generating level 80 area "MapCrypt" with seed 9')
                         + line("21:02:00", 'Generating level 1 area "HideoutCanal" with seed 1')
                         + line("21:02:30", f'Generating level 81 area "{NEW}" with seed 4')
                         + line("21:02:34", "[LOADING SCREEN] (The Vault) Duration = 3.0 seconds")
                         + line("21:04:00", 'Generating level 1 area "HideoutCanal" with seed 1')
                         + line("21:05:00", 'Generating level 80 area "MapCrypt" with seed 9'))
            now[0] = datetime(2026, 9, 22, 21, 7)
            live.poll()
            live.flush()
            stored = [(r["area_id"], r["run_type"]) for r in store.recent_runs()]
            self.assertEqual(stored, [("MapCrypt", "map")])
            self.assertEqual([(a.area_id, a.name, a.kind) for a in areas.entries()],
                             [("MapCrypt", "", "map"), (NEW, "The Vault", "")])   # newest first
            live.close()

    def test_rebuild_from_client_txt_adds_the_map_with_its_unknown_area(self):
        """Rebuild and the catch-up at start read the log with the same tracker."""
        from datetime import date
        from windhover import rebuild
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "Client.txt"
            log.write_bytes(b"2026/09/22 21:00:00 ***** LOG FILE OPENING *****\r\n"
                            + line("21:00:05", 'Generating level 1 area "HideoutCanal" with seed 1')
                            + line("21:01:00", 'Generating level 82 area "Conqueror_Arena_03" '
                                               'with seed 42')
                            + line("21:02:00", 'Generating level 1 area "HideoutCanal" with seed 1')
                            + line("21:03:00", 'Generating level 80 area "MapCrypt" with seed 9')
                            + line("21:05:00", f'Generating level 81 area "{NEW}" with seed 4')
                            + line("21:06:00", 'Generating level 80 area "MapCrypt" with seed 9')
                            + line("21:08:00", "Closing game gracefully"))
            rng = rebuild.day_range("dates", date(2026, 9, 22), date(2026, 9, 22),
                                    date(2026, 9, 22))
            replay = rebuild.replay_range(log, rebuild.measure(log, rng), rng, CLASSIFIER,
                                          ["TestHero"], timedelta(minutes=10),
                                          now=datetime(2026, 9, 25))
            store = Store()
            plan = rebuild.make_plan(replay, store.rebuild_view(*rebuild.view_bounds(replay)),
                                     now=datetime(2026, 9, 25))
            [added] = plan.add
            self.assertEqual((added.run.area_id, added.run.run_type, added.run.seconds),
                             ("MapCrypt", "map", 240))
            self.assertEqual(list(added.run.sub_areas), [(NEW, 4)])
            store.close()


if __name__ == "__main__":
    unittest.main()
