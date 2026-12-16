"""The Regex page's builder tabs open fast and give the same regexes (1.0.0.40).

- Saved selections: tests/fixtures/regex/saved_states.json holds 60 saved states (15 per
  builder, seeded at random: options, the match switch, wanted and excluded mods with
  minimums) and the regex each gave on 1.0.0.39, before the speed work (all 160 of the
  seeded run matched once; 60 kept: each restore rebuilds the rows, about 0.2 s). Every
  state is restored as the Saved page's "Open in builder" does and must give the same
  regex, byte for byte, and the same state back.
- The shared other text is kept on disk like the snippets and reads back the same.
- The tabs built ahead once the page is shown: in order, never while the page is hidden,
  the Saved view stays in front; a tab clicked first is built on its click.
- Timing, with a generous limit (the target is 150 ms on a quiet machine; the suite runs
  three processes at once).
"""
from __future__ import annotations

import tests

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from tests.layout_check import settle
from tests.test_ui import UiTestCase

FIXTURE = Path(__file__).parent / "fixtures" / "regex" / "saved_states.json"


class OutsideCacheTests(unittest.TestCase):
    @tests.needs_regex_data
    def test_the_kept_other_text_reads_back_the_same(self):
        from windhover.regex_engine import cache, lines
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get(cache.ENV)
            os.environ[cache.ENV] = d
            try:
                lines._outside_items_once.cache_clear()
                first = lines._outside_items()            # worked out and written
                self.assertTrue((Path(d) / "outside.json").is_file())
                lines._outside_items_once.cache_clear()
                again = lines._outside_items()            # read back
                self.assertEqual(again, first)
                self.assertEqual(lines._work_out_outside(), first)
                # a file with the right key but the wrong shape: worked out again
                stored = json.loads((Path(d) / "outside.json").read_text(encoding="utf-8"))
                stored["pieces"] = {"lines": ["a", 1], "keys": ["a", "b"]}
                (Path(d) / "outside.json").write_text(json.dumps(stored), encoding="utf-8")
                lines._outside_items_once.cache_clear()
                self.assertEqual(lines._outside_items(), first)
            finally:
                lines._outside_items_once.cache_clear()
                if old is None:
                    os.environ.pop(cache.ENV, None)
                else:
                    os.environ[cache.ENV] = old

    def test_two_threads_work_a_kind_out_once(self):
        import threading
        from windhover.regex_engine import cache
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get(cache.ENV)
            os.environ[cache.ENV] = d
            calls = []

            def compute():
                calls.append(1)
                time.sleep(0.2)
                return {"x": 1}
            try:
                threads = [threading.Thread(target=cache.pieces, args=("speedtest", compute))
                           for _ in range(2)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                self.assertEqual(len(calls), 1)
                self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["speedtest.json"])
            finally:
                if old is None:
                    os.environ.pop(cache.ENV, None)
                else:
                    os.environ[cache.ENV] = old


@tests.needs_regex_data
class SavedSelectionTests(UiTestCase):
    def test_saved_states_give_the_same_regex_byte_for_byte(self):
        cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 60)
        app = self.make_app()
        app.open_main_window()
        w = app.main_window
        w.show_page("Regex")
        page = w.current_page()
        for kind in ("waystone", "tablet", "relic", "item"):
            page.show_view(kind)
            builder = page.builders[kind]
            mine = [c for c in cases if c["kind"] == kind]
            self.assertEqual(len(mine), 15)
            for n, case in enumerate(mine):
                with self.subTest(kind=kind, case=n):
                    self.assertTrue(builder.restore(case["state"]))
                    self.assertEqual(builder.regex(), case["regex"])
                    self.assertEqual(builder.state(), case["state"])


class AheadTests(UiTestCase):
    def open_page(self):
        app = self.make_app()
        app.regex_ahead = True
        app.open_main_window()
        w = app.main_window
        w.show_page("Regex")
        return app, w, w.current_page()

    def wait_for(self, done, seconds: float = 60.0) -> bool:
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            if done():
                return True
            time.sleep(0.02)
        return False

    def test_the_tabs_are_built_ahead_in_order_while_saved_stays_in_front(self):
        from windhover.ui.pages.regex import BUILDERS
        _app, _w, page = self.open_page()
        order = []
        build = page._build

        def recording(key):
            order.append(key)
            build(key)
        page._build = recording
        self.assertEqual(page._ahead, "idle")    # the worker starts after a pause: the page paints first
        self.assertTrue(self.wait_for(lambda: len(page.builders) == len(BUILDERS)))
        self.assertEqual(order, list(BUILDERS))
        self.assertIs(page.views.currentWidget(), page.saved_view)
        self.assertEqual(page._ahead, "ready")
        self.assertFalse(page._ahead_due)       # no timer left once all are built

    def test_a_hidden_page_builds_nothing_until_shown_again(self):
        _app, w, page = self.open_page()
        self.assertTrue(self.wait_for(lambda: page._ahead == "ready"))
        w.show_page("Session")
        self.assertFalse(page.isVisible())
        count = len(page.builders)
        self.wait_for(lambda: False, 0.8)        # three pauses' worth
        self.assertEqual(len(page.builders), count)
        w.show_page("Regex")
        self.assertTrue(self.wait_for(lambda: len(page.builders) == 4))

    def test_a_tab_clicked_first_is_built_on_its_click(self):
        _app, _w, page = self.open_page()
        page.show_view("item")                    # before the worker is done
        self.assertIn("item", page.builders)
        self.assertIs(page.views.currentWidget(), page.builders["item"])
        self.assertTrue(self.wait_for(lambda: len(page.builders) == 4))
        self.assertIs(page.views.currentWidget(), page.builders["item"])

    def test_the_pause_is_the_documented_one(self):
        import inspect
        from windhover.ui.pages import regex
        self.assertEqual(regex.AHEAD_PAUSE_MS, 250)
        self.assertIn("singleShot(250, self, self._step_ahead)",
                      inspect.getsource(regex.RegexPage._go_ahead))

    def test_off_in_the_other_tests(self):
        app = self.make_app()
        self.assertFalse(app.regex_ahead)
        app.open_main_window()
        app.main_window.show_page("Regex")
        page = app.main_window.current_page()
        self.wait_for(lambda: False, 0.4)
        self.assertEqual(page.builders, {})
        self.assertEqual(page._ahead, "idle")


@tests.needs_regex_data
class TimingTests(UiTestCase):
    LIMIT_MS = 1500     # generous: 150 ms is the target on a quiet machine (docs/regex.md)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from windhover.regex_builder import engines
        for kind in engines.KINDS:                # the kept pieces, as after a first start
            engines.module(kind).load()

    def first_open(self, kind: str) -> None:
        app = self.make_app()
        app.open_main_window()
        w = app.main_window
        w.show_page("Regex")
        page = w.current_page()
        settle()
        start = time.perf_counter()
        page.show_view(kind)
        settle()
        ms = (time.perf_counter() - start) * 1000
        self.assertLess(ms, self.LIMIT_MS, f"{kind}: {ms:.0f} ms")

    def test_waystones(self):
        self.first_open("waystone")

    def test_tablets(self):
        self.first_open("tablet")

    def test_relics(self):
        self.first_open("relic")

    def test_items(self):
        self.first_open("item")

if __name__ == "__main__":
    unittest.main()
