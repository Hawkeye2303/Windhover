import unittest
from datetime import datetime, timedelta

from tests import FIXTURES
from windhover.logparser import AreaClassifier, parse_line
from windhover.logparser import events as ev
from windhover.logparser.areas import AreaCategory as C
from windhover.tracker import Activity as A
from windhover.tracker import (
    EndReason, RunEnded, RunResumed, RunStarted, SessionEnded, SessionStarted,
    SubAreaEntered, Tracker,
)

T0 = datetime(2026, 9, 22, 20, 0, 0)
CLASSIFIER = AreaClassifier.from_file()


class Script:
    """Feeds events to a tracker at minute offsets from T0; collects notifications."""

    def __init__(self, own=("TestHero",), idle_minutes=10):
        self.tracker = Tracker(CLASSIFIER, own, timedelta(minutes=idle_minutes))
        self.updates = []

    @staticmethod
    def at(minute: float) -> datetime:
        return T0 + timedelta(minutes=minute)

    def _feed(self, event):
        self.updates += self.tracker.handle(event)

    def enter(self, minute, area_id, seed=1, level=80):
        self._feed(ev.AreaEntered(self.at(minute), 0, area_id, level, seed))

    def loading(self, minute, name):
        self._feed(ev.LoadingScreenFinished(self.at(minute), 0, name, 3.0))

    def died(self, minute, name="TestHero"):
        self._feed(ev.PlayerDied(self.at(minute), 0, name, suicide=False))

    def level(self, minute, name="TestHero", lvl=90):
        self._feed(ev.LevelUp(self.at(minute), 0, name, "Huntress", lvl))

    def focus(self, minute, focused):
        self._feed(ev.FocusChanged(self.at(minute), 0, focused))

    def afk(self, minute, on):
        self._feed(ev.AfkChanged(self.at(minute), 0, on))

    def start(self, minute):
        self._feed(ev.GameStarted(self.at(minute), None))

    def close(self, minute):
        self._feed(ev.GameClosed(self.at(minute), 0))

    def tick(self, minute):
        self.updates += self.tracker.tick(self.at(minute))

    def end_button(self, minute):
        self.updates += self.tracker.end_run(self.at(minute))

    def kinds(self, cls):
        return [u for u in self.updates if isinstance(u, cls)]

    @property
    def runs(self):
        session = self.tracker.session or self.tracker.last_session
        return session.runs


class MapRunTests(unittest.TestCase):
    def test_portal_trips_sum_time_in_instance(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapCrypt", seed=111)      # 5 min in map
        s.enter(6, "HideoutCanal")            # 2 min in hideout (portal out)
        s.enter(8, "MapCrypt", seed=111)      # same seed = same run, 3 more min
        s.enter(11, "HideoutCanal")
        s.enter(12, "MapBluff", seed=222)     # new seed ends MapCrypt
        self.assertEqual(len(s.runs), 2)
        crypt, bluff = s.runs
        self.assertEqual(crypt.seconds, 8 * 60)
        self.assertEqual(crypt.end_reason, EndReason.NEW_RUN)
        self.assertEqual(crypt.ended_at, s.at(11))  # last time inside, not when noticed
        self.assertTrue(bluff.is_open)
        self.assertEqual(len(s.kinds(RunStarted)), 2)

    def test_hideout_town_and_campaign_are_not_runs_and_dont_end_a_map(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "G1_town")
        s.enter(6, "G1_7")
        s.enter(7, "MapCrypt", seed=111)
        self.assertEqual(len(s.runs), 1)
        self.assertTrue(s.runs[0].is_open)
        buckets = s.tracker.session.seconds_by_category
        self.assertEqual((buckets[C.MAP], buckets[C.TOWN], buckets[C.CAMPAIGN]), (300, 60, 60))

    def test_loading_screen_names_the_run_once(self):
        s = Script()
        s.enter(0, "MapAlpineRidge", seed=1)
        s.loading(0.1, "Alpine Ridge")
        s.enter(1, "HideoutCanal")
        s.loading(1.1, "Canal Hideout")
        self.assertEqual(s.runs[0].area_name, "Alpine Ridge")

    def test_pinnacle_boss_is_its_own_run_type(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.enter(6, "MapUberBoss_Ritual", seed=333)
        crypt, boss = s.runs
        self.assertEqual(crypt.end_reason, EndReason.NEW_RUN)
        self.assertEqual((boss.category, boss.run_type), (C.BOSS, "pinnacle_boss"))


class LeagueAreaTests(unittest.TestCase):
    def test_league_area_entered_from_map_joins_it(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(4, "Abyss_Depths1", seed=900)  # 3 min in sub-area
        s.enter(7, "MapCrypt", seed=111)       # back: still the same run
        s.enter(9, "HideoutCanal")
        self.assertEqual(len(s.runs), 1)
        run = s.runs[0]
        self.assertEqual(run.seconds, 6 * 60)            # map instance only
        self.assertEqual(run.sub_area_seconds, 3 * 60)
        self.assertEqual(run.total_seconds, 9 * 60)
        self.assertEqual(run.sub_areas[("Abyss_Depths1", 900)].run_type, "abyss")
        self.assertEqual(len(s.kinds(SubAreaEntered)), 1)

    def test_sub_area_of_sub_area_and_reentry_stay_with_the_map(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(1, "Abyss_Depths1", seed=900)
        s.enter(2, "Abyss_Boss1", seed=901)    # entered from the map's sub-area
        s.enter(3, "MapCrypt", seed=111)
        s.enter(4, "HideoutCanal")
        s.enter(5, "Abyss_Depths1", seed=900)  # known instance of the map: same run
        self.assertEqual(len(s.runs), 1)
        self.assertEqual(set(s.runs[0].sub_areas), {("Abyss_Depths1", 900), ("Abyss_Boss1", 901)})

    def test_league_area_from_hideout_is_its_own_run_and_ends_the_map(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.enter(6, "ExpeditionLogBook_Atoll", seed=444)
        crypt, logbook = s.runs
        self.assertEqual(crypt.end_reason, EndReason.NEW_RUN)
        self.assertEqual((logbook.category, logbook.run_type), (C.LEAGUE, "expedition_logbook"))
        self.assertEqual(logbook.sub_areas, {})

    def test_league_area_from_league_run_joins_it(self):
        s = Script()
        s.enter(0, "HideoutCanal")
        s.enter(1, "IncursionHubEndgame", seed=10)
        s.enter(2, "IncursionTemple", seed=11)
        s.enter(5, "IncursionHubEndgame", seed=10)
        self.assertEqual(len(s.runs), 1)
        self.assertEqual(s.runs[0].run_type, "incursion")
        self.assertIn(("IncursionTemple", 11), s.runs[0].sub_areas)

    def test_league_area_from_boss_or_campaign_is_its_own_run(self):
        s = Script()
        s.enter(0, "MapUberBoss_Ritual", seed=1)
        s.enter(1, "Abyss_Depths1", seed=2)
        s.enter(2, "G2_13")
        s.enter(3, "Sanctum_1_Foyer_1", seed=3)
        self.assertEqual([r.run_type for r in s.runs], ["pinnacle_boss", "abyss", "sanctum"])


class IdleTimeoutTests(unittest.TestCase):
    def test_idle_in_hideout_ends_run_at_exit_time_and_reentry_resumes(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.tick(14)
        self.assertEqual(s.kinds(RunEnded), [])
        s.tick(15)                              # 10 min after leaving the map
        run = s.runs[0]
        self.assertEqual((run.end_reason, run.ended_at), (EndReason.IDLE, s.at(5)))
        self.assertIsNone(s.tracker.current_run)
        s.enter(20, "MapCrypt", seed=111)       # same instance again: resume, not a new run
        s.enter(22, "HideoutCanal")
        self.assertEqual(len(s.runs), 1)
        self.assertEqual(len(s.kinds(RunResumed)), 1)
        self.assertEqual(run.seconds, 7 * 60)
        self.assertEqual(run.end_reason, None)

    def test_new_map_after_idle_end_is_a_new_run(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.enter(30, "MapBluff", seed=222)       # timeout noticed on this event
        crypt, bluff = s.runs
        self.assertEqual(crypt.end_reason, EndReason.IDLE)
        self.assertTrue(bluff.is_open)
        self.assertIs(s.tracker.current_run, bluff)

    def test_unfocused_in_map_ends_run_and_idle_time_is_not_counted(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.focus(4, False)
        s.tick(14)
        run = s.runs[0]
        self.assertEqual((run.end_reason, run.ended_at, run.seconds), (EndReason.IDLE, s.at(4), 240))
        s.focus(20, True)                       # back in the same map: resumed
        s.enter(21, "HideoutCanal")
        self.assertEqual(run.seconds, 300)
        self.assertTrue(run.is_open)

    def test_short_afk_or_alt_tab_counts_as_map_time(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.afk(2, True)
        s.afk(8, False)
        s.focus(9, False)
        s.focus(15, True)
        s.tick(30)
        s.enter(30, "HideoutCanal")
        self.assertEqual(s.kinds(RunEnded), [])
        self.assertEqual(s.runs[0].seconds, 30 * 60)

    def test_price_window_focus_is_not_away_or_idle(self):
        """While our price window has focus the game logs Lost focus; that's still play."""
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.loading(0.05, "Crypt")
        s.updates += s.tracker.set_overlay_focus(True, s.at(2))
        s.focus(2, False)                       # the game noticed our window
        s.tick(14)                              # longer than the idle timeout
        self.assertEqual(s.kinds(RunEnded), [])
        s.updates += s.tracker.set_overlay_focus(False, s.at(15))   # clicked the game
        s.focus(15, True)
        s.enter(20, "HideoutCanal")
        self.assertEqual(s.runs[0].seconds, 20 * 60)
        buckets = s.tracker.session.seconds_by_category
        self.assertNotIn(A.AWAY, buckets)

    def test_leaving_the_price_window_for_another_app_is_away(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.loading(0.05, "Crypt")
        s.updates += s.tracker.set_overlay_focus(True, s.at(1))
        s.focus(1, False)
        s.updates += s.tracker.set_overlay_focus(False, s.at(3))   # clicked a browser
        s.focus(6, True)
        s.enter(7, "HideoutCanal")
        self.assertEqual(s.tracker.session.seconds_by_category[A.AWAY], 180)

    def test_timeout_is_configurable(self):
        s = Script(idle_minutes=2)
        s.enter(0, "MapCrypt", seed=111)
        s.enter(1, "HideoutCanal")
        s.tick(3)
        self.assertEqual(s.runs[0].end_reason, EndReason.IDLE)


class ManualEndTests(unittest.TestCase):
    def test_end_button_ends_run_and_reentry_starts_a_new_one(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.end_button(3)
        run = s.runs[0]
        self.assertEqual((run.end_reason, run.ended_at, run.seconds), (EndReason.MANUAL, s.at(3), 180))
        s.enter(4, "HideoutCanal")
        s.enter(5, "MapCrypt", seed=111)
        self.assertEqual(len(s.runs), 2)

    def test_end_button_without_run_does_nothing(self):
        s = Script()
        s.enter(0, "HideoutCanal")
        s.end_button(1)
        self.assertEqual(s.kinds(RunEnded), [])


class CharacterEventTests(unittest.TestCase):
    def test_only_own_characters_count_and_attach_to_the_run(self):
        s = Script(own=("TestHero", "MyAlt"))
        s.enter(0, "MapCrypt", seed=111)
        s.died(1)
        s.died(2, name="OtherPlayer")
        s.level(3, name="testhero")            # names compared case-insensitively
        s.level(3, name="OtherPlayer")
        s.enter(4, "Abyss_Depths1", seed=900)
        s.died(5, name="MyAlt")                # death in the map's sub-area counts for the map
        s.enter(6, "HideoutCanal")
        s.level(7, name="MyAlt")               # outside any run
        session = s.tracker.session
        self.assertEqual([d.name for d in session.deaths], ["TestHero", "MyAlt"])
        self.assertEqual([d.run_id for d in session.deaths], [1, 1])
        self.assertEqual([lv.run_id for lv in session.level_ups], [1, None])
        self.assertEqual((s.runs[0].deaths, s.runs[0].level_ups), (2, 1))


class SessionTests(unittest.TestCase):
    def test_game_close_ends_run_and_session(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapCrypt", seed=111)
        s.close(4)
        session = s.tracker.last_session
        self.assertIsNone(s.tracker.session)
        self.assertEqual((session.end_reason, session.ended_at), (EndReason.GAME_CLOSED, s.at(4)))
        self.assertEqual(s.runs[0].end_reason, EndReason.GAME_CLOSED)
        self.assertEqual(s.runs[0].seconds, 180)
        self.assertEqual(session.seconds_by_category[C.HIDEOUT], 60)
        self.assertEqual(len(s.kinds(SessionStarted)), 1)
        self.assertEqual(len(s.kinds(SessionEnded)), 1)

    def test_late_restart_without_close_ends_previous_session_at_last_event(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=111)
        s.died(2)                               # last event before the crash
        s.start(60)                             # > 15 min later: a new session
        first = s.kinds(SessionEnded)[0].session
        self.assertEqual((first.end_reason, first.ended_at), (EndReason.GAME_RESTARTED, s.at(2)))
        self.assertEqual(first.runs[0].seconds, 120)
        self.assertIsNotNone(s.tracker.session)
        self.assertEqual(s.tracker.session.runs, [])
        s.enter(61, "MapCrypt", seed=111)       # too late to resume
        self.assertEqual(len(s.tracker.session.runs), 1)
        self.assertEqual(s.kinds(RunResumed), [])

    def test_starting_mid_session_without_game_start_line(self):
        s = Script()
        s.focus(0, True)
        self.assertEqual(s.tracker.session.started_at, s.at(0))
        self.assertTrue(s.tracker.session.partial_start)
        s.focus(3, False)
        self.assertEqual(s.tracker.session.last_event_at, s.at(3))


class CrashRestartTests(unittest.TestCase):
    def crash_in_map(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=111)
        s.died(4)                               # last line before the crash
        s.start(6)                              # client restarted 2 min later
        s.enter(7, "HideoutCanal")
        return s

    def test_quick_restart_continues_session_and_reentry_within_15_min_resumes(self):
        s = self.crash_in_map()
        run = s.runs[0]
        self.assertEqual(s.kinds(SessionEnded), [])
        self.assertFalse(s.tracker.session.partial_start)
        self.assertEqual((run.end_reason, run.ended_at), (EndReason.GAME_RESTARTED, s.at(4)))
        s.enter(19, "MapCrypt", seed=111)       # 15 min after the run's last line
        s.enter(21, "HideoutCanal")
        self.assertEqual(len(s.runs), 1)
        self.assertEqual(len(s.kinds(RunResumed)), 1)
        self.assertEqual(run.seconds, 6 * 60)   # crash gap not counted
        self.assertTrue(run.is_open)

    def test_reentry_after_15_min_is_a_new_run(self):
        s = self.crash_in_map()
        s.enter(20, "MapCrypt", seed=111)
        self.assertEqual(len(s.runs), 2)
        self.assertEqual(s.runs[0].end_reason, EndReason.GAME_RESTARTED)

    def test_other_run_first_cancels_resume(self):
        s = self.crash_in_map()
        s.enter(8, "MapBluff", seed=222)
        s.enter(9, "HideoutCanal")
        s.enter(10, "MapCrypt", seed=111)
        self.assertEqual([r.area_id for r in s.runs], ["MapCrypt", "MapBluff", "MapCrypt"])


class CleanCloseRestartTests(unittest.TestCase):
    def close_in_map(self, restart_minute):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=111)
        s.close(4)                              # normal close inside the map
        s.start(restart_minute)
        return s

    def test_quick_restart_reopens_session_and_reentry_resumes(self):
        s = self.close_in_map(6)
        session, run = s.tracker.session, s.runs[0]
        self.assertIs(session, s.kinds(SessionEnded)[0].session)   # same session, reopened
        self.assertEqual((session.ended_at, session.end_reason), (None, None))
        self.assertEqual(len(s.kinds(SessionStarted)), 1)
        s.enter(7, "HideoutCanal")
        s.enter(19, "MapCrypt", seed=111)       # 15 min after the close
        s.enter(21, "HideoutCanal")
        self.assertEqual(len(s.runs), 1)
        self.assertEqual(len(s.kinds(RunResumed)), 1)
        self.assertEqual(run.seconds, 6 * 60)   # closed time not counted
        self.assertTrue(run.is_open)

    def test_reentry_after_15_min_is_a_new_run(self):
        s = self.close_in_map(6)
        s.enter(20, "MapCrypt", seed=111)
        self.assertEqual(len(s.runs), 2)
        self.assertEqual(s.runs[0].end_reason, EndReason.GAME_CLOSED)

    def test_late_restart_is_a_new_session(self):
        s = self.close_in_map(30)
        self.assertEqual(len(s.kinds(SessionStarted)), 2)
        s.enter(31, "MapCrypt", seed=111)
        self.assertEqual((len(s.tracker.session.runs), s.kinds(RunResumed)), (1, []))
        self.assertEqual(s.tracker.last_session.end_reason, EndReason.GAME_CLOSED)


class StartupReplayTests(unittest.TestCase):
    """Replaying a log tail (as the follower's startup backlog gives it) finds the current area."""

    def test_tail_starting_mid_session_finds_current_map(self):
        s = Script()
        s.level(0)                              # tail starts mid-session
        s.enter(1, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.enter(6, "MapBluff", seed=222)        # the player is here now
        s.tick(8)
        self.assertEqual(s.tracker.current_run.area_id, "MapBluff")
        self.assertTrue(s.tracker.session.partial_start)

    def test_tail_ending_long_ago_in_hideout_ends_the_run(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.tick(60)                              # overlay started much later
        self.assertIsNone(s.tracker.current_run)
        self.assertEqual(s.runs[0].end_reason, EndReason.IDLE)

    def test_tail_ending_with_game_closed_has_no_session(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.close(3)
        s.tick(10)
        self.assertIsNone(s.tracker.session)
        self.assertIsNone(s.tracker.current_run)


class SessionTimeTests(unittest.TestCase):
    """Every second of a session is in exactly one bucket: the buckets sum to its duration."""

    def assert_adds_up(self, session, buckets):
        duration = (session.ended_at - session.started_at).total_seconds()
        self.assertEqual(sum(buckets.values()), duration)

    def test_menus_loading_and_away_have_their_own_buckets(self):
        s = Script()
        s.start(0)                              # login / character select
        s.enter(1, "HideoutCanal")
        s.loading(1.05, "Canal Hideout")        # 3 s stated, line 3 s after entering
        s.focus(2, False)                       # alt-tabbed 2 min
        s.focus(4, True)
        s.enter(5, "MapCrypt", seed=111)
        s.loading(5.25, "Crypt")                # line 15 s later, 3 s stated: 12 s count as map
        s.afk(7, True)
        s.afk(8, False)
        s.close(10)
        session = s.tracker.last_session
        buckets = session.seconds_by_category
        self.assertEqual(dict(buckets), {A.MENUS: 60, A.LOADING: 6, C.HIDEOUT: 117,
                                         A.AWAY: 180, C.MAP: 237})
        self.assert_adds_up(session, buckets)

    def test_crash_gap_counts_as_menus(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=111)
        s.died(3)                               # last line, then a crash
        s.start(8)
        s.enter(9, "MapCrypt", seed=111)
        s.close(12)
        session = s.tracker.last_session
        self.assertEqual(dict(session.seconds_by_category), {C.MAP: 360, A.MENUS: 360})
        self.assert_adds_up(session, session.seconds_by_category)

    def test_clean_close_then_quick_restart_counts_the_gap_as_menus(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.close(2)
        s.start(5)
        s.enter(6, "HideoutCanal")
        s.close(7)
        session = s.tracker.last_session
        self.assertEqual(dict(session.seconds_by_category), {C.HIDEOUT: 180, A.MENUS: 240})
        self.assert_adds_up(session, session.seconds_by_category)

    def test_live_totals_include_the_ongoing_visit(self):
        s = Script()
        s.start(0)
        s.enter(1, "MapCrypt", seed=111)
        s.loading(1.05, "Crypt")
        live = s.tracker.session_seconds_by_category(s.at(4))
        self.assertEqual(dict(live), {A.MENUS: 60, A.LOADING: 3, C.MAP: 177})
        # waiting for a loading line: shown as loading for a while
        s.enter(5, "HideoutCanal")
        self.assertEqual(s.tracker.session_seconds_by_category(s.at(5.5))[A.LOADING], 33)

    def test_missing_loading_line_counts_for_the_area(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=111)        # no loading line (seen 11 times in the samples)
        s.enter(5, "HideoutCanal")
        s.loading(5.05, "Canal Hideout")
        s.close(6)
        self.assertEqual(dict(s.tracker.last_session.seconds_by_category),
                         {C.MAP: 300, A.LOADING: 3, C.HIDEOUT: 57})


class FixtureReplayTest(unittest.TestCase):
    def test_fixture_file(self):
        tracker = Tracker(CLASSIFIER, ["TestHero"])
        lines = (FIXTURES / "client_sample.txt").read_text(encoding="utf-8").splitlines()
        for event in filter(None, map(parse_line, lines)):
            tracker.handle(event)
        session = tracker.last_session
        self.assertEqual(session.end_reason, EndReason.GAME_CLOSED)
        (run,) = session.runs
        self.assertEqual((run.area_id, run.area_name, run.run_type), ("MapAlpineRidge", "Alpine Ridge", "map"))
        self.assertEqual(run.deaths, 1)
        self.assertEqual(run.level_ups, 1)
        self.assertEqual(run.end_reason, EndReason.GAME_CLOSED)



class LeagueTagTests(unittest.TestCase):
    def test_runs_get_the_league_chosen_when_they_start(self):
        s = Script()
        s.tracker.league = "Standard"
        s.enter(0, "MapCrypt", seed=1)
        s.tracker.league = "Hardcore"                # changed mid-run: the open run keeps its tag
        s.enter(2, "Abyss_Depths1", seed=9)          # sub-area: still the map's run
        s.enter(3, "HideoutCanal")
        s.enter(4, "MapBluff", seed=2)
        self.assertEqual([r.league for r in s.runs], ["Standard", "Hardcore"])


class ReliquaryVaultTests(unittest.TestCase):
    def test_the_vault_is_its_own_run_and_its_time_is_league_time(self):
        """v0.38.0: MapVoidReliquary ("The Reliquary Vault") matched Map.* and counted as a
        map; "Sealed Vault" (MapVaalVault) is a real map and stays one."""
        self.assertEqual(CLASSIFIER.classify("MapVoidReliquary").run_type, "reliquary_vault")
        self.assertEqual(CLASSIFIER.category("MapVoidReliquary"), C.LEAGUE)
        self.assertEqual(CLASSIFIER.classify("MapVaalVault").run_type, "map")
        self.assertEqual(CLASSIFIER.setup_link_types(),
                         frozenset({"reliquary_vault", "special_area"}))
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1)
        s.enter(4, "HideoutCanal")
        s.enter(5, "MapVoidReliquary", seed=7, level=65)    # from the hideout: its own run
        s.enter(6, "HideoutCanal")
        s.close(7)
        crypt, vault = s.runs
        self.assertEqual((vault.run_type, vault.total_seconds), ("reliquary_vault", 60))
        self.assertEqual(crypt.end_reason, EndReason.NEW_RUN)
        self.assertEqual(dict(s.tracker.last_session.seconds_by_category),
                         {C.MAP: 240, C.HIDEOUT: 120, C.LEAGUE: 60})


class SpecialAreaTests(unittest.TestCase):
    SPECIAL = ("MapUniqueMerchant03_Raft", "Map_HildaCampsite", "MapHideoutCanal_Claimable",
               "MapHideoutShoreline_Claimable")

    def test_special_areas_are_one_run_type_like_the_vault(self):
        """v0.39.0, the maintainer's request: Moment of Zen, Hilda's Campsite and every claimable
        hideout share the run type special_area (category league, never a map, keeps a
        setup link); Site of the Chosen and other unique maps stay maps."""
        for area in self.SPECIAL:
            with self.subTest(area):
                info = CLASSIFIER.classify(area)
                self.assertEqual((info.run_type, info.category, info.keeps_setup_link),
                                 ("special_area", C.LEAGUE, True))
        for area in ("MapSiteOfTheChosen", "MapUniqueMerchant01_Ship", "MapHideoutCanal",
                     "MapCrypt"):
            with self.subTest(area):
                self.assertEqual(CLASSIFIER.classify(area).run_type, "map")
        self.assertEqual(CLASSIFIER.category("HideoutCanal"), C.HIDEOUT)
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1)
        s.enter(4, "HideoutCanal")
        s.enter(5, "MapUniqueMerchant03_Raft", seed=7, level=65)   # its own run
        s.enter(6, "HideoutCanal")
        s.close(7)
        crypt, raft = s.runs
        self.assertEqual((raft.run_type, raft.total_seconds), ("special_area", 60))
        self.assertEqual(crypt.end_reason, EndReason.NEW_RUN)
        self.assertEqual(dict(s.tracker.last_session.seconds_by_category),
                         {C.MAP: 240, C.HIDEOUT: 120, C.LEAGUE: 60})


class SetupRunTests(unittest.TestCase):
    """Setup → +1 level run pairs (CLAUDE.md 4b): two runs, the second linked to the first."""

    def pair(self, between=(), level=81, area="MapCrypt", seed=2):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapCrypt", seed=1, level=80)     # short setup visit
        s.enter(3, "HideoutCanal")
        for i, area_between in enumerate(between):
            s.enter(4 + i * 0.5, area_between, seed=50 + i)
        s.enter(8, area, seed=seed, level=level)
        return s

    def test_same_map_new_seed_one_level_higher_via_hideout_and_town_is_linked(self):
        s = self.pair(between=("G1_town", "HideoutCanal"))
        setup, follow_up = s.runs
        self.assertEqual(follow_up.follows_run_id, setup.run_id)
        self.assertIsNone(setup.follows_run_id)
        self.assertEqual((setup.run_type, follow_up.run_type), ("map", "map"))   # both real maps
        self.assertEqual(setup.end_reason, EndReason.NEW_RUN)

    def test_setup_ended_by_idle_timeout_is_still_linked(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=1, level=80)
        s.enter(2, "HideoutCanal")
        s.tick(20)                                   # idle timeout ends the setup run
        s.enter(21, "MapCrypt", seed=2, level=81)
        self.assertEqual(s.runs[0].end_reason, EndReason.IDLE)
        self.assertEqual(s.runs[1].follows_run_id, s.runs[0].run_id)

    def test_other_patterns_are_not_linked(self):
        cases = {
            "same level": self.pair(level=80),
            "two levels up": self.pair(level=82),
            "other map": self.pair(area="MapBluff"),
            "campaign zone in between": self.pair(between=("G1_7",)),
            "league run in between": self.pair(between=("ExpeditionLogBook_Atoll",)),
        }
        for name, s in cases.items():
            with self.subTest(name):
                self.assertIsNone(s.runs[-1].follows_run_id)

    def test_portal_trips_into_the_setup_and_its_league_areas_keep_the_link(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=1, level=80)
        s.enter(1, "Abyss_Depths1", seed=9)          # sub-area of the setup
        s.enter(2, "MapCrypt", seed=1, level=80)
        s.enter(3, "HideoutCanal")
        s.enter(4, "MapCrypt", seed=2, level=81)
        self.assertEqual(len(s.runs), 2)
        self.assertEqual(s.runs[1].follows_run_id, s.runs[0].run_id)

    def test_a_reliquary_vault_in_between_keeps_the_link(self):
        """v0.38.0, the maintainer's request: the vault is its own run (never a map), and a visit
        between the setup and its +1 level run doesn't break their link."""
        s = self.pair(between=("MapVoidReliquary", "HideoutCanal"))
        setup, vault, follow_up = s.runs
        self.assertEqual((vault.run_type, vault.category), ("reliquary_vault", C.LEAGUE))
        self.assertEqual(follow_up.follows_run_id, setup.run_id)
        self.assertIsNone(vault.follows_run_id)
        # a campaign zone before the vault still breaks it, as it would without the vault
        s = self.pair(between=("G1_7", "HideoutCanal", "MapVoidReliquary", "HideoutCanal"))
        self.assertIsNone(s.runs[-1].follows_run_id)
        # and a vault doesn't make an unrelated map a follow-up
        s = self.pair(between=("MapVoidReliquary", "HideoutCanal"), area="MapBluff")
        self.assertIsNone(s.runs[-1].follows_run_id)

    def test_a_special_area_in_between_keeps_the_link(self):
        """v0.39.0: like the Reliquary Vault (a claimable hideout, Moment of Zen, ...)."""
        for area in SpecialAreaTests.SPECIAL:
            with self.subTest(area):
                s = self.pair(between=(area, "HideoutCanal"))
                setup, special, follow_up = s.runs
                self.assertEqual(special.run_type, "special_area")
                self.assertEqual(follow_up.follows_run_id, setup.run_id)

    def test_not_linked_across_sessions(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1, level=80)
        s.close(2)
        s.start(40)                                  # long after: a new session
        s.enter(41, "HideoutCanal")
        s.enter(42, "MapCrypt", seed=2, level=81)
        self.assertIsNone(s.runs[-1].follows_run_id)


if __name__ == "__main__":
    unittest.main()


class RestartSessionTests(unittest.TestCase):
    """v0.78.0: the main window's Restart session."""

    def played(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapCrypt", seed=111)        # a finished map
        s.died(3)
        s.enter(6, "HideoutCanal")
        s.enter(8, "MapBluff", seed=222)        # the map in progress
        s.died(9)
        s.level(10)
        return s

    def restart(self, s, minute):
        old = s.tracker.session
        s.updates += s.tracker.restart_session(s.at(minute))
        return old, s.tracker.session

    def test_a_map_in_progress_moves_whole_into_the_new_session(self):
        s = self.played()
        bluff = s.tracker.current_run
        old, new = self.restart(s, 12)
        self.assertIsNot(old, new)
        self.assertEqual([r.area_id for r in old.runs], ["MapCrypt"])
        self.assertEqual(new.runs, [bluff])
        self.assertIs(s.tracker.current_run, bluff)
        self.assertTrue(bluff.is_open)
        # the old session ends where the map began; the new one starts there
        self.assertEqual((old.ended_at, old.end_reason), (s.at(8), EndReason.MANUAL))
        self.assertEqual((new.started_at, new.partial_start), (s.at(8), False))
        self.assertEqual([d.time for d in old.deaths], [s.at(3)])
        self.assertEqual([d.time for d in new.deaths], [s.at(9)])
        self.assertEqual(len(new.level_ups), 1)
        self.assertEqual(s.kinds(SessionEnded)[-1].session, old)
        self.assertEqual(s.kinds(SessionStarted)[-1].session, new)
        # time adds up on both sides: old = 0–8 min, new = 8 min until now
        self.assertEqual(sum(old.seconds_by_category.values()), 8 * 60)
        self.assertEqual(old.seconds_by_category[C.MAP], 5 * 60)
        s.enter(15, "HideoutCanal")
        self.assertEqual(bluff.seconds, 7 * 60)      # the run itself is whole
        self.assertEqual(sum(s.tracker.session.seconds_by_category.values()), 7 * 60)
        self.assertEqual(s.tracker.session.seconds_by_category[C.MAP], 7 * 60)

    def test_without_a_map_in_progress_it_splits_now(self):
        s = self.played()
        s.enter(12, "HideoutCanal")
        s.end_button(12)
        old, new = self.restart(s, 14)
        self.assertEqual(len(old.runs), 2)
        self.assertEqual(new.runs, [])
        self.assertEqual((old.ended_at, new.started_at), (s.at(14), s.at(14)))
        self.assertEqual(sum(old.seconds_by_category.values()), 14 * 60)
        s.enter(16, "MapCrypt", seed=333)            # the next map: in the new session
        self.assertEqual([r.seed for r in s.tracker.session.runs], [333])
        self.assertEqual(sum(s.tracker.session.seconds_by_category.values()), 2 * 60)

    def test_the_idle_timeout_and_the_games_close_keep_working(self):
        s = self.played()
        old, new = self.restart(s, 12)
        s.enter(13, "HideoutCanal")
        s.tick(24)                                   # 11 min out of the map
        self.assertEqual(new.runs[0].end_reason, EndReason.IDLE)
        s.close(25)
        self.assertEqual(new.end_reason, EndReason.GAME_CLOSED)
        self.assertIsNot(s.tracker.last_session, old)

    def test_a_quick_game_restart_continues_the_new_session(self):
        s = self.played()
        old, new = self.restart(s, 12)
        s.start(14)                                  # crash and restart within 15 min
        self.assertIs(s.tracker.session, new)
        s.start(60)                                  # a later restart: another session
        self.assertIsNot(s.tracker.session, new)

    def test_an_idle_ended_map_stays_old_and_never_resumes(self):
        s = self.played()
        s.enter(12, "HideoutCanal")
        s.tick(23)                                   # Bluff ended by the idle timeout
        old, new = self.restart(s, 24)
        s.enter(25, "MapBluff", seed=222)            # same instance: a new run now
        self.assertEqual(len(new.runs), 1)
        self.assertEqual([r.area_id for r in old.runs], ["MapCrypt", "MapBluff"])

    def test_twice_during_the_same_map(self):
        s = self.played()
        first_old, second = self.restart(s, 12)
        _, third = self.restart(s, 13)
        self.assertEqual(second.runs, [])
        self.assertEqual(len(third.runs), 1)
        self.assertEqual(second.ended_at, second.started_at)

    def test_no_session_no_restart(self):
        s = Script()
        self.assertEqual(s.tracker.restart_session(s.at(1)), [])
        self.assertIsNone(s.tracker.session)


class LeagueMapTests(unittest.TestCase):
    """v0.79.0: every Conquerors_ area is a 'League map' run, never a map in the statistics."""

    def test_from_town_each_visit_is_a_league_map_run(self):
        from windhover.tracker.summary import summarize
        s = Script()
        s.start(0)
        s.enter(0, "G1_town")
        s.enter(1, "Conquerors_ForestCamp", seed=1, level=5)
        s.enter(3, "G1_town")
        s.enter(4, "Conquerors_Village_Offense", seed=2, level=7)
        s.enter(7, "G1_town")
        s.enter(8, "MapCrypt", seed=111)
        s.enter(12, "HideoutCanal")
        self.assertEqual([(r.area_id, r.run_type, r.category) for r in s.runs],
                         [("Conquerors_ForestCamp", "league_map", C.LEAGUE),
                          ("Conquerors_Village_Offense", "league_map", C.LEAGUE),
                          ("MapCrypt", "map", C.MAP)])
        summary = summarize(s.tracker.session, s.at(12))
        self.assertEqual(summary.maps, 1)                       # map counts unchanged
        self.assertEqual(summary.median_map_seconds, None)      # the map is still open
        self.assertEqual(summary.runs_by_type["league_map"], 2)
        buckets = s.tracker.session.seconds_by_category
        self.assertEqual(buckets[C.LEAGUE], 5 * 60)            # not "Other", not maps
        self.assertEqual(buckets[C.UNKNOWN], 0)
        self.assertEqual(buckets[C.MAP], 4 * 60)

    def test_the_known_names(self):
        for area_id in ("Conquerors_Prison", "Conquerors_Village_Defence",
                        "Conquerors_Village_Offense", "Conquerors_NobleCemetery",
                        "Conquerors_ForestCamp", "Conquerors_Anything_New"):
            info = CLASSIFIER.classify(area_id)
            self.assertEqual((info.category, info.run_type), (C.LEAGUE, "league_map"), area_id)


class WellOfSoulsTests(unittest.TestCase):
    """v0.79.0: The Well of Souls (Abyss_Hub) is like a town: no run, it pauses a map."""

    def test_it_is_a_town(self):
        info = CLASSIFIER.classify("Abyss_Hub")
        self.assertEqual((info.category, info.run_type), (C.TOWN, None))

    def test_from_the_hideout_it_pauses_the_map_and_is_no_run(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapHeadland", seed=111)
        s.enter(9, "HideoutCanal")
        s.enter(12, "Abyss_Hub", seed=5, level=22)
        s.enter(18, "HideoutCanal")
        self.assertEqual([r.area_id for r in s.runs], ["MapHeadland"])
        self.assertTrue(s.runs[0].is_open)                      # paused, not ended
        s.enter(19, "MapHeadland", seed=111)                    # back in: the same run
        s.enter(21, "HideoutCanal")
        self.assertEqual(len(s.runs), 1)
        self.assertEqual(s.runs[0].seconds, 10 * 60)
        self.assertEqual(s.tracker.session.seconds_by_category[C.TOWN], 6 * 60)

    def test_from_an_abyss_run_it_is_no_sub_area(self):
        s = Script()
        s.enter(0, "G2_5_1", level=24)
        s.enter(1, "Abyss_Intro", seed=7, level=22)
        s.enter(5, "Abyss_Hub", seed=8, level=22)
        s.enter(6, "G2_5_1", level=24)
        (intro,) = s.runs
        self.assertEqual((intro.run_type, intro.sub_areas), ("abyss", {}))
        self.assertEqual(intro.seconds, 4 * 60)

    def test_real_abyss_areas_still_count(self):
        s = Script()
        s.enter(0, "MapCrypt", seed=111)
        s.enter(2, "Abyss_Depths1", seed=9)                     # from the map: joins it
        s.enter(4, "MapCrypt", seed=111)
        s.enter(5, "HideoutCanal")
        s.enter(6, "Abyss_Depths1", seed=10)                    # from the hideout: its own
        s.enter(9, "HideoutCanal")
        crypt, depths = s.runs
        self.assertEqual([sub.run_type for sub in crypt.sub_areas.values()], ["abyss"])
        self.assertEqual((depths.area_id, depths.run_type), ("Abyss_Depths1", "abyss"))
        for area_id in ("Abyss_Intro", "Abyss_Boss1", "Abyss_Depths3"):
            self.assertEqual(CLASSIFIER.classify(area_id).run_type, "abyss")
        arena = CLASSIFIER.classify("Abyss_Pinnacle")              # 1.0.1.17: a run only
        self.assertEqual((arena.category, arena.fight.run_type), (C.TOWN, "abyss_pinnacle"))


ARENA_FIXTURE = FIXTURES / "well_of_souls_arena.txt"
"""Real lines of five visits to the Well of Souls' arena (Abyss_Pinnacle), copied from the
user's Client.txt with only the line kinds needed (no chat, names or addresses): 2026-11-07
22:56 desecrating items (Kulemak's greeting only), 2026-12-14 21:32, 2026-12-15 20:09 and
22:22 revealing desecrations (the atlas opened there), 2026-12-15 23:23 the fight (4:02)."""


def arena_visit(start: str) -> list:
    """The parsed events of one visit of the fixture: from its entry to the hideout's
    loading line after it."""
    events, inside = [], False
    for line in ARENA_FIXTURE.read_text(encoding="utf-8").splitlines():
        if line.startswith(start) and "Abyss_Pinnacle" in line:
            inside = True
        if inside and (event := parse_line(line)) is not None:
            events.append(event)
            if (isinstance(event, ev.LoadingScreenFinished)
                    and event.area_name != "The Well of Souls"):
                break
    return events


class WellOfSoulsArenaTests(unittest.TestCase):
    """1.0.1.17 (the maintainer's finding of 2026-12-16): Abyss_Pinnacle is entered to reveal
    desecrations, to desecrate items and to fight Kulemak; only the fight is an "Abyss
    pinnacle" run, the other visits are town time like the Well of Souls itself."""

    def replay(self, start):
        tracker = Tracker(CLASSIFIER, [], timedelta(minutes=10))
        updates = []
        for event in arena_visit(start):
            updates += tracker.handle(event)
        return tracker, updates

    def test_the_fight_of_23_23_is_an_abyss_pinnacle_run(self):
        tracker, updates = self.replay("2026/12/15 23:23:12")
        (run,) = tracker.session.runs
        self.assertEqual((run.area_id, run.run_type, run.category, run.area_level),
                         ("Abyss_Pinnacle", "abyss_pinnacle", C.LEAGUE, 79))
        self.assertEqual(run.started_at, datetime(2026, 12, 15, 23, 23, 12))
        self.assertEqual(run.area_name, "The Well of Souls")
        self.assertEqual(run.seconds, 4 * 60 + 2)                   # 23:23:12 to 23:27:14
        self.assertTrue(run.is_open)                                # paused in the hideout
        buckets = tracker.session.seconds_by_category
        self.assertEqual(buckets[C.TOWN], 0)                        # all of it league time
        self.assertGreater(buckets[C.LEAGUE], 3 * 60)
        self.assertEqual(len([u for u in updates if isinstance(u, RunStarted)]), 1)

    def test_the_three_reveal_visits_are_town_time(self):
        for start, seconds in (("2026/12/14 21:32:38", 21), ("2026/12/15 20:09:15", 33),
                               ("2026/12/15 22:22:42", 37)):
            with self.subTest(start=start):
                tracker, updates = self.replay(start)
                self.assertEqual(tracker.session.runs, [])
                self.assertEqual([u for u in updates if isinstance(u, RunStarted)], [])
                buckets = tracker.session.seconds_by_category
                self.assertEqual(buckets[C.LEAGUE], 0)
                inside = buckets[C.TOWN] + buckets[A.LOADING] + buckets[A.AWAY]
                self.assertGreaterEqual(inside, seconds - 3)       # (the hideout's load)
                self.assertLessEqual(inside, seconds + 3)

    def test_kulemaks_greeting_alone_is_no_fight(self):
        tracker, _ = self.replay("2026/11/07 22:56:04")
        self.assertEqual(tracker.session.runs, [])
        self.assertTrue(any(isinstance(e, ev.LoadingScreenFinished)
                            for e in arena_visit("2026/11/07 22:56:04")))
        self.assertFalse(any(isinstance(e, ev.BossFightLine)
                             for e in arena_visit("2026/11/07 22:56:04")))

    def test_the_fixture_has_no_chat_names_or_addresses(self):
        import re
        text = ARENA_FIXTURE.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"\] [#$&%@]")
        self.assertNotRegex(text, r"\d+\.\d+\.\d+\.\d+:\d+")
        self.assertNotIn("Connecting", text)
        speakers = set(re.findall(r"\[INFO Client \d+\] ([^:\[]+): ", text))
        speakers.discard("Successfully allocated passive skill id")   # the game's notice
        self.assertEqual(speakers, {"Kulemak", "Lurking Creature"})

    def fight(self, s, minute, speaker="Kulemak"):
        s._feed(ev.BossFightLine(s.at(minute), None, speaker))

    def test_a_visit_becomes_the_run_from_its_entry_with_its_time_and_deaths(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "MapHeadland", seed=111)
        s.enter(5, "HideoutCanal")
        s.enter(6, "Abyss_Pinnacle", seed=7, level=79)
        s.loading(6, "The Well of Souls")
        s.died(7)
        self.assertEqual([r.area_id for r in s.runs], ["MapHeadland"])
        self.assertTrue(s.runs[0].is_open)                         # paused, as in a town
        self.fight(s, 8)
        s.enter(10, "HideoutCanal")
        headland, arena = s.runs
        self.assertEqual(headland.end_reason, EndReason.NEW_RUN)
        self.assertEqual(headland.ended_at, s.at(5))
        self.assertEqual((arena.run_type, arena.started_at, arena.seconds, arena.deaths),
                         ("abyss_pinnacle", s.at(6), 4 * 60, 1))
        self.assertEqual(s.tracker.session.deaths[0].run_id, arena.run_id)
        buckets = s.tracker.session.seconds_by_category
        self.assertEqual(buckets[C.LEAGUE], 4 * 60)
        self.assertEqual(buckets[C.TOWN], 0)

    def test_another_speaker_or_another_area_changes_nothing(self):
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "Abyss_Pinnacle", seed=7)
        self.fight(s, 2, speaker="Lurking Creature")
        s.enter(3, "Abyss_Hub", seed=8)
        self.fight(s, 4)                                           # not in the arena
        s.enter(5, "HideoutCanal")
        self.assertEqual(s.runs, [])
        self.assertEqual(s.tracker.session.seconds_by_category[C.TOWN], 4 * 60)

    def test_a_retry_after_a_death_joins_the_fight(self):
        """As before 1.0.1.17: an arena entered from the fight's own instance (a new seed
        after a death) joins it once Kulemak speaks there."""
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.enter(1, "Abyss_Pinnacle", seed=7, level=82)
        self.fight(s, 2)
        s.enter(4, "Abyss_Pinnacle", seed=8, level=82)
        self.fight(s, 5)
        s.enter(6, "HideoutCanal")
        (run,) = s.runs
        self.assertEqual([sub.seed for sub in run.sub_areas.values()], [8])
        self.assertEqual(run.total_seconds, 5 * 60)
