"""The overlay's notes and placement (v0.50.1, the maintainer's report of 2026-12-09: two wrapped
notes made the overlay much taller, and the ring's edge sat on the figures). One note line
beside End map: warnings first (keyboard helper, hotkeys, Client.txt, league), then
information (the start's catch-up); "+N" for the rest; information leaves after 60 s or at the
next map or with ✕; warnings stay until fixed. Every part placed once from the fonts, never
overlapping or touching (tests/overlay_layout.py, in a subprocess with the real fonts)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from windhover import catch_up, leagues
from tests.test_ui import UiTestCase


class ShortTextTests(unittest.TestCase):
    def test_league_problems_in_a_few_words(self):
        data = leagues.Leagues.from_file()
        now = datetime(2026, 12, 9, 12, 0)
        cases = {
            "": leagues.NO_LEAGUE,
            "Forbidden Rites": "has ended",
            "Conquerors of Wraeclast": "starts",
        }
        expected = {"": "Pick a league in Settings", "Forbidden Rites": "League has ended",
                    "Conquerors of Wraeclast": "League not started yet"}
        for league, part in cases.items():
            problem = leagues.league_problem(league, now, data)
            self.assertIn(part, problem)
            self.assertEqual(leagues.problem_short(problem), expected[league])
        site = leagues.SiteLeagues(names=("Standard",), downloaded=None)
        problem = leagues.league_problem("Hardcore", now, data, site)
        self.assertEqual(leagues.problem_short(problem), "League not on trade site")
        self.assertEqual(leagues.problem_short(""), "")
        self.assertEqual(leagues.problem_short("a new reason"), "Check the league")

    def test_catch_up_in_a_few_words(self):
        from windhover.rebuild import Plan

        class Run:
            def __init__(self, run_type):
                self.run_type = run_type

        class Change:
            def __init__(self, run_type):
                self.run = Run(run_type)

        plan = Plan.__new__(Plan)
        plan.add = [Change("map")] * 5
        plan.correct = [Change("map")]
        self.assertEqual(catch_up.caught_short(plan), "+5 maps caught up")
        plan.add = [Change("map"), Change("reliquary_vault")]
        self.assertEqual(catch_up.caught_short(plan), "+2 runs caught up")
        plan.add = [Change("map")]
        self.assertEqual(catch_up.caught_short(plan), "+1 map caught up")
        plan.add, plan.correct = [], [Change("map")] * 2
        self.assertEqual(catch_up.caught_short(plan), "2 runs corrected")


class OverlayNoteTests(UiTestCase):
    def caught(self, app):
        app.catch_up = catch_up.CatchUp("Caught up 4 maps from while the app was closed.",
                                        short="+4 maps caught up", caught=True)
        clock = [1000.0]
        app._note_clock = lambda: clock[0]
        return clock

    def between_leagues(self, app):
        """No league chosen and none running (as before 1.0's launch on 2026-12-11): the note
        shows. Since the launch the app follows the dated league running now, so the clock
        alone decided this test (it failed from 2026-12-11 19:00 UTC; fixed v0.79.5)."""
        from unittest import mock
        patcher = mock.patch.object(app.leagues, "at", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_warnings_first_then_information_with_plus_n(self):
        from windhover.ui.app import KEY_HOOK_STOPPED, OVERLAY_SHORT
        app = self.make_app()
        self.caught(app)
        app.key_hook_stopped = True
        self.between_leagues(app)
        app.set_league("")                       # no league chosen
        app.refresh()
        notes = app.window.note_line.notes
        self.assertEqual([n.short for n in notes], [OVERLAY_SHORT["key_hook"],
                                                    "Pick a league in Settings",
                                                    "+4 maps caught up"])
        self.assertEqual(notes[0].full, KEY_HOOK_STOPPED)
        self.assertEqual([n.warning for n in notes], [True, True, False])
        line = app.window.note_line
        self.assertEqual(line.more.text(), "+2")
        self.assertIn("pick it in Settings before your next map", line.more.toolTip())
        self.assertIn("Caught up 4 maps", line.more.toolTip())
        # the first is a warning: no Details or ✕ on the line
        self.assertFalse(line.details.isVisibleTo(app.window))
        self.assertFalse(line.dismiss.isVisibleTo(app.window))
        # fixed: the next one moves up, the count goes down
        app.key_hook_stopped = False
        app.refresh()
        self.assertEqual(line.notes[0].short, "Pick a league in Settings")
        self.assertEqual(line.more.text(), "+1")
        app.set_league("Standard")
        app.refresh()
        self.assertEqual(line.notes[0].short, "+4 maps caught up")
        self.assertEqual(line.more.text(), "")
        self.assertTrue(line.details.isVisibleTo(app.window))
        self.assertTrue(line.dismiss.isVisibleTo(app.window))

    def test_notes_never_change_the_overlays_height(self):
        app = self.make_app()
        app.refresh()
        height = app.window.height()
        self.caught(app)
        app.refresh()
        self.assertTrue(app.window.note_line.isVisibleTo(app.window))
        self.assertEqual(app.window.height(), height)
        app.set_league("")
        app.key_hook_stopped = True
        app.refresh()
        self.assertEqual(app.window.height(), height)

    def test_information_leaves_after_60_seconds_and_stays_on_the_runs_page(self):
        app = self.make_app()
        clock = self.caught(app)
        self.between_leagues(app)
        app.set_league("")                       # a warning, to see that it stays
        app.refresh()
        self.assertEqual(len(app.window.note_line.notes), 2)
        clock[0] += 59
        app.refresh()
        self.assertEqual(len(app.window.note_line.notes), 2)
        clock[0] += 1
        app.refresh()
        self.assertEqual([n.short for n in app.window.note_line.notes],
                         ["Pick a league in Settings"])
        clock[0] += 3600                         # warnings stay until fixed
        app.refresh()
        self.assertEqual(len(app.window.note_line.notes), 1)
        self.assertTrue(app.catch_up.overlay_closed)
        self.assertFalse(app.catch_up.page_closed)
        app.open_main_window()
        app.main_window.show_page("Runs")
        page = app.main_window.runs_page
        self.assertTrue(page.catch_up_note.isVisibleTo(page))   # the full text stays there
        self.assertEqual(page.catch_up_text.text(), app.catch_up.note)

    def test_information_leaves_when_the_next_map_starts(self):
        app = self.make_app()
        self.caught(app)
        app.refresh()
        self.assertEqual(app.window.note_line.notes[0].short, "+4 maps caught up")
        app.refresh()                            # the same map: still there
        self.assertEqual(len(app.window.note_line.notes), 1)
        t = datetime.now()
        with open(self.log, "ab") as f:
            for area, seed, name in (("HideoutCanal", 1, "Canal Hideout"),
                                     ("MapBluff", 8, "Bluff")):
                f.write(f"{t:%Y/%m/%d %H:%M:%S} 3 a [DEBUG Client 1] Generating level 80 area "
                        f"\"{area}\" with seed {seed}\r\n{t:%Y/%m/%d %H:%M:%S} 4 a [INFO "
                        f"Client 1] [LOADING SCREEN] ({name}) Duration = 1.0 seconds\r\n"
                        .encode())
        app.refresh()
        self.assertEqual(app.window.run_title.text(), "Bluff")
        self.assertEqual(app.window.note_line.notes, ())
        self.assertFalse(app.window.note_line.isVisibleTo(app.window))

    def test_close_hides_information_at_once(self):
        app = self.make_app()
        self.caught(app)
        app.refresh()
        app.window.note_close.click()
        self.assertEqual(app.window.note_line.notes, ())
        self.assertTrue(app.catch_up.overlay_closed)

    def test_undo_shows_its_own_line_again(self):
        app = self.make_app()
        clock = self.caught(app)
        app.refresh()
        clock[0] += 61
        app.refresh()
        self.assertEqual(app.window.note_line.notes, ())
        cu = app.catch_up                        # what undo_catch_up does to the note
        cu.short, cu.note = catch_up.UNDONE_SHORT, "Undone: …"
        cu.overlay_closed, cu.overlay_since, cu.overlay_run = False, None, None
        app.refresh()
        self.assertEqual(app.window.note_line.notes[0].short, "Catch-up undone")


class OverlayLayoutTests(unittest.TestCase):
    @unittest.skipUnless(Path("C:/Windows/Fonts").is_dir(), "needs the Windows fonts")
    def test_no_part_overlaps_or_touches_at_100_125_150_percent(self):
        """tests/overlay_layout.py with the real Windows fonts and Windows display scaling as
        QT_SCALE_FACTOR (both set before Qt starts, so in a subprocess): every theme, 100 %
        and 30 % opacity, the smallest to the largest content, with and without notes."""
        script = Path(__file__).resolve().parent / "overlay_layout.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            for factor in ("1", "1.25", "1.5"):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_SCALE_FACTOR=factor, QT_QPA_FONTDIR="C:/Windows/Fonts")
                done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                      text=True, env=env, timeout=120, cwd=d)
                self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                result = json.loads(done.stdout.strip().splitlines()[-1])
                self.assertEqual(result["problems"], [], factor)
                self.assertEqual(result["count"], 0, factor)
                for name, heights in result["heights"].items():
                    self.assertEqual(len(heights), 1, (factor, name))


if __name__ == "__main__":
    unittest.main()
