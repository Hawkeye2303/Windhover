"""1.0.3.1: the level chips' floor and ceiling (the maintainer's card of 2026-12-17;
ui/price_view.py LEVEL_CHIPS, ui/range_panel.py, pricing/query_builder.py _level_range).

Gem Level, Item Level, Required Level, Area Level and Skill Level: for each, a floor only,
a ceiling only, both, both the same, neither and a floor above the ceiling; the chip's text,
the query each sends (only the sides that are set, the site's own ids), the quick picks,
the slider's full range from data/trade_matching.json and its window around the item's
value (1.0.3.2), and the panel (opens under its chip,
closes on a click outside, Enter or Escape, never takes the focus unless a box is clicked).
Nothing is sent: the app test's transport is fake and records the search body."""
import json
import unittest
from dataclasses import replace

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

import tests
from tests.pricing_fakes import fixture, ok
from tests.test_pricing_base import REAL_FETCH, REAL_SEARCH
from tests.test_ui import PriceResultsTests, RoutingTransport, UiTestCase, item_text
from windhover.items import parse_item
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.query_builder import RangeError, build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import (LEVEL_CHIPS, build_price_view, clamp_to_span,
                                     level_span, quick_picks, range_text, slider_window)

ITEMS = tests.FIXTURES / "items"
STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
RULES = STATS.rules
IDS = ExchangeIds.from_file()
CONFIG = TradeConfig.from_file()


def _item(name, folder="advanced"):
    return parse_item((ITEMS / folder / f"{name}.txt").read_text(encoding="utf-8"))


def gem_item():
    """No real copy of a levelled skill gem yet (tests/test_price_view.py does the same):
    the lineage gem with a level filled in."""
    return replace(_item("rakiatas_flow"), quality=20, gem_level=19)


# (chip key, its name, the item, where the query carries it, the item's own value)
FILTERS = (
    ("ilvl", "Item Level", lambda: _item("rare_ring"),
     lambda q: q["filters"]["type_filters"]["filters"].get("ilvl")),
    ("gem_level", "Gem Level", gem_item,
     lambda q: q["filters"].get("misc_filters", {}).get("filters", {}).get("gem_level")),
    ("req_level", "Required Level", lambda: _item("rending_staff_soulrend", "from_tooltip"),
     lambda q: q["filters"].get("req_filters", {}).get("filters", {}).get("lvl")),
    ("area_level", "Area Level", lambda: _item("djinn_barya", "from_tooltip"),
     lambda q: q["filters"].get("misc_filters", {}).get("filters", {}).get("area_level")),
    ("skill:skill.soulrend", "Skill Level",
     lambda: _item("rending_staff_soulrend", "from_tooltip"),
     lambda q: next((f.get("value") for g in q.get("stats", []) for f in g["filters"]
                     if f["id"] == "skill.soulrend"), None)),
)


def view_of(item, **kw):
    """A gem is built without its exchange id (as tests/test_price_view.py does), so it
    gets the chips, not the exchange layout."""
    exchange = None if item.rarity == "Gem" else IDS.match(item.base_type)
    return build_price_view(item, exchange, STATS, **kw)


def sent(item, view):
    q = build_query(item, view, RULES)
    q.validate(CONFIG)
    return q.to_json()["query"]


class ChipTextTests(unittest.TestCase):
    def test_the_five_forms(self):
        self.assertEqual(range_text("Item Level", 80, None), "Item Level 80+")
        self.assertEqual(range_text("Item Level", None, 80), "Item Level ≤ 80")
        self.assertEqual(range_text("Item Level", 78, 82), "Item Level 78–82")
        self.assertEqual(range_text("Item Level", 80, 80), "Item Level 80")
        self.assertEqual(range_text("Item Level", None, None), "Item Level")


class LevelRangeTests(unittest.TestCase):
    """Each filter, every case of the card, on the pure view and query (no Qt)."""

    def test_defaults_change_nothing_until_changed(self):
        """min = the item's own value and no max; Required Level the other way round
        ("Required Level ≤ 44", the maintainer's exception); each keeps its tick default."""
        for key, name, make, where in FILTERS:
            with self.subTest(key):
                chip = view_of(make()).chip(key)
                self.assertTrue(chip.ranged)
                if key == "req_level":
                    self.assertEqual((chip.value, chip.max_value, chip.text, chip.enabled),
                                     (None, 44, "Required Level ≤ 44", False))
                else:
                    self.assertEqual((chip.value, chip.max_value), (chip.own, None))
                    self.assertEqual(chip.text, f"{name} {int(chip.own)}+")
        self.assertTrue(view_of(FILTERS[2][2](), req_level_ticked=True)
                        .chip("req_level").enabled)
        self.assertFalse(view_of(_item("rare_ring")).chip("ilvl").enabled)   # as before
        self.assertEqual(set(LEVEL_CHIPS), {"ilvl", "gem_level", "req_level", "area_level"})

    def test_each_case_sends_only_the_sides_set(self):
        cases = ((70, None, {"min": 70}, "{n} 70+"),
                 (None, 75, {"max": 75}, "{n} ≤ 75"),
                 (70, 75, {"min": 70, "max": 75}, "{n} 70–75"),
                 (72, 72, {"min": 72, "max": 72}, "{n} 72"),
                 (None, None, None, "{n}"))
        for key, name, make, where in FILTERS:
            for low, high, expected, text in cases:
                with self.subTest(key=key, low=low, high=high):
                    item = make()
                    view = view_of(item)
                    chip = view.chip(key)
                    chip.value, chip.max_value, chip.enabled = low, high, True
                    self.assertEqual(chip.text, text.format(n=name))
                    self.assertEqual(view.range_problem(), "")
                    self.assertEqual(where(sent(item, view)), expected)

    def test_a_min_above_the_max_is_never_sent(self):
        for key, name, make, where in FILTERS:
            with self.subTest(key):
                item = make()
                view = view_of(item)
                chip = view.chip(key)
                chip.value, chip.max_value, chip.enabled = 80, 70, True
                self.assertTrue(chip.range_invalid)
                self.assertIn(f"{name}: the min (80) is above the max (70)",
                              view.range_problem())
                with self.assertRaises(RangeError):
                    build_query(item, view, RULES)
                chip.enabled = False   # unticked: not searched, so not in the way
                self.assertEqual(view.range_problem(), "")
                self.assertIsNone(where(sent(item, view)))

    def test_unticked_sends_nothing(self):
        for key, name, make, where in FILTERS:
            with self.subTest(key):
                item = make()
                view = view_of(item)
                view.chip(key).enabled = False
                self.assertIsNone(where(sent(item, view)))

    def test_the_slider_ranges_come_from_the_data_file(self):
        """data/trade_matching.json "level_ranges" (its comment names each source)."""
        self.assertEqual(RULES.level_ranges, {"gem_level": (1, 20), "ilvl": (1, 85),
                                              "req_level": (1, 100), "area_level": (1, 85),
                                              "skill": (1, 30)})
        spans = {key: view_of(make()).chip(key).span for key, _, make, _ in FILTERS}
        self.assertEqual(spans, {"ilvl": (1, 85), "gem_level": (1, 20), "req_level": (1, 100),
                                 "area_level": (1, 85), "skill:skill.soulrend": (1, 30)})
        self.assertEqual(level_span(STATS, "gem_level", 21), (1, 21))   # widened to the item
        self.assertEqual(level_span(None, "ilvl", 80), (1, 85))         # the file, no stats

    def test_the_filter_ids_are_the_sites_own(self):
        """Every filter in the site's /data/filters subset, each min-and-max there."""
        filters = json.loads((tests.FIXTURES / "pricing" / "trade_filters_subset.json")
                             .read_text(encoding="utf-8"))
        listed = {(g["id"], f["id"]): f for g in filters["result"] for f in g["filters"]}
        for group, key in (("misc_filters", "gem_level"), ("misc_filters", "area_level"),
                           ("req_filters", "lvl")):
            self.assertTrue(listed[(group, key)].get("minMax"), key)

    def test_quick_picks_sit_around_the_items_value(self):
        for key, _, make, _ in FILTERS:
            with self.subTest(key):
                chip = view_of(make()).chip(key)
                picks = quick_picks(chip)
                self.assertEqual(len(picks), 5)
                self.assertIn(int(chip.own), picks)
                self.assertEqual(picks, list(range(picks[0], picks[0] + 5)))
                self.assertTrue(chip.span[0] <= picks[0] and picks[-1] <= chip.span[1])
        gem = view_of(replace(gem_item(), gem_level=20)).chip("gem_level")
        self.assertEqual(quick_picks(gem), [16, 17, 18, 19, 20])   # shifted at the top end


class SliderWindowTests(unittest.TestCase):
    """1.0.3.2 (the maintainer's tweak): the slider covers a window around the item's own
    value (±10 for Item, Area and Required Level, ±5 for Skill Level, Gem Level 1–20),
    clamped to the full range and widened to a min or max outside it."""

    def chip(self, key, own, **kw):
        make = {k: m for k, _, m, _ in FILTERS}[key]
        chip = view_of(make()).chip(key)
        chip.own = own
        chip.value, chip.max_value = kw.get("low", own), kw.get("high")
        return chip

    def test_the_window_around_the_items_value(self):
        self.assertEqual(slider_window(self.chip("ilvl", 80)), (70, 85))   # clamped at 85
        self.assertEqual(slider_window(self.chip("ilvl", 50)), (40, 60))
        self.assertEqual(slider_window(self.chip("req_level", 44, low=None, high=44)),
                         (34, 54))
        self.assertEqual(slider_window(self.chip("area_level", 76)), (66, 85))
        self.assertEqual(slider_window(self.chip("skill:skill.soulrend", 16)), (11, 21))
        self.assertEqual(slider_window(self.chip("gem_level", 19)), (1, 20))   # as before

    def test_clamped_to_the_full_range(self):
        self.assertEqual(slider_window(self.chip("ilvl", 5)), (1, 15))
        self.assertEqual(slider_window(self.chip("skill:skill.soulrend", 2)), (1, 7))
        self.assertEqual(slider_window(self.chip("skill:skill.soulrend", 28)), (23, 30))
        self.assertEqual(slider_window(self.chip("req_level", 95, low=None)), (85, 100))

    def test_widened_by_a_min_or_max_outside_it(self):
        self.assertEqual(slider_window(self.chip("ilvl", 80, low=60)), (60, 85))
        self.assertEqual(slider_window(self.chip("ilvl", 50, low=45, high=75)), (40, 75))
        self.assertEqual(slider_window(self.chip("req_level", 44, low=None, high=80)),
                         (34, 80))
        self.assertEqual(slider_window(self.chip("skill:skill.soulrend", 16, low=None,
                                                 high=None)), (11, 21))

    def test_a_typed_value_beyond_the_full_range_is_clamped(self):
        chip = self.chip("ilvl", 80)
        self.assertEqual([clamp_to_span(chip, v) for v in (0, 1, 84.4, 85, 200, None)],
                         [1, 1, 84, 85, 85, None])


class RangePanelTests(UiTestCase):
    """The panel in a real price window (offscreen), for each filter."""

    def window(self, item, **kw):
        from windhover.ui.price_window import PriceWindow
        w = PriceWindow()
        self.addCleanup(w.deleteLater)
        w.show_view(view_of(item, **kw), "Standard")
        w.show()
        self.qt.processEvents()
        return w

    def press(self, widget, pos=QPoint(3, 3)):
        ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(pos), widget.mapToGlobal(QPointF(pos)),
                         Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, ev)
        release = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(pos),
                              widget.mapToGlobal(QPointF(pos)), Qt.MouseButton.LeftButton,
                              Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, release)

    def open_panel(self, w, key):
        chip_widget = w.chip_widgets[key]
        self.press(chip_widget, QPoint(chip_widget.width() - 4, chip_widget.height() // 2))
        self.qt.processEvents()
        panel = w.range_panel
        self.assertTrue(panel.is_open)
        return chip_widget, panel

    def test_each_filter_opens_its_panel_under_the_chip_without_taking_focus(self):
        for key, name, make, _ in FILTERS:
            with self.subTest(key):
                w = self.window(make())
                chip_widget, panel = self.open_panel(w, key)
                below = chip_widget.mapTo(w, QPoint(0, chip_widget.height()))
                self.assertGreaterEqual(panel.y(), below.y())
                self.assertEqual(panel.title.text(), name)
                self.assertEqual((panel.slider.low, panel.slider.high),
                                 slider_window(chip_widget.chip))
                self.assertFalse(w.typing)   # opening never takes the keyboard
                self.assertEqual(panel.parentWidget(), w)   # inside the window, not its own

    def test_the_boxes_quick_picks_and_slider_set_the_chip(self):
        for key, name, make, where in FILTERS:
            with self.subTest(key):
                w = self.window(make())
                chip_widget, panel = self.open_panel(w, key)
                chip = chip_widget.chip
                pick = quick_picks(chip)[1]
                panel.pick_buttons[1].click()   # exactly that number
                self.assertEqual((chip.value, chip.max_value, chip.enabled), (pick, pick, True))
                self.assertEqual(chip_widget.label.text(), f"{name} {pick}")
                self.assertTrue(panel.pick_buttons[1].isChecked())
                panel.max_box.setText("")
                panel.max_box.textEdited.emit("")   # typed: max emptied
                self.assertEqual((chip.value, chip.max_value), (pick, None))
                self.assertEqual(chip_widget.label.text(), f"{name} {pick}+")
                panel.min_box.setText("")
                panel.min_box.textEdited.emit("")
                self.assertEqual(chip_widget.label.text(), name)   # no limit
                # the slider: the far left end is no floor, the far right end no ceiling
                slider = panel.slider
                self.press(slider, QPoint(int(slider.x_of(3)), slider.height() // 2))
                low = slider.low + 2
                self.assertEqual((chip.value, chip.max_value), (low, None))
                self.press(slider, QPoint(int(slider.x_of(slider.n)), slider.height() // 2))
                self.assertEqual((chip.value, chip.max_value), (low, slider.high))
                self.assertEqual(chip_widget.label.text(), f"{name} {low}–{slider.high}")
                self.assertEqual((panel.min_box.value(), panel.max_box.value()),
                                 (low, slider.high))

    def test_the_slider_shows_the_window_and_labels_its_ends(self):
        """Item Level 80 with 78–84 set: the slider runs 70 to 85, "no min" at the far left,
        "no max" at the far right, 70 and 85 under their own places, no text touching."""
        w = self.window(_item("rare_ring"))
        chip_widget, panel = self.open_panel(w, "ilvl")
        panel.min_box.setText("78")
        panel.min_box.textEdited.emit("78")
        panel.max_box.setText("84")
        panel.max_box.textEdited.emit("84")
        slider = panel.slider
        self.assertEqual((slider.low, slider.high), (70, 85))
        self.assertEqual(slider.values(), (78, 84))
        labels = slider.end_labels()
        self.assertEqual([text for text, _ in labels], ["no min", "70", "85", "no max"])
        metrics = slider.fontMetrics()
        spans = []
        for text, x in labels:
            width = metrics.horizontalAdvance(text)
            left = x if text == "no min" else x - width if text == "no max" else x - width / 2
            spans.append((left, left + width))
        for (_, right), (left, _) in zip(spans, spans[1:]):
            self.assertLess(right, left)   # apart
        self.assertGreaterEqual(spans[0][0], 0)
        self.assertLessEqual(spans[-1][1], slider.width())
        self.assertEqual(labels[1][1], slider.x_of(1))
        self.assertEqual(labels[2][1], slider.x_of(slider.n))
        # the handles of 78 and 84 sit well apart (the reason for the window)
        self.assertGreater(slider.x_of(slider.n) - slider.x_of(1), 100)
        self.assertGreater(slider.x_of(84 - 69) - slider.x_of(78 - 69), 40)
        grab = slider.grab()   # paints without an error
        self.assertFalse(grab.isNull())

    def test_a_typed_value_outside_the_window_widens_the_slider(self):
        w = self.window(_item("rare_ring"))
        chip_widget, panel = self.open_panel(w, "ilvl")
        chip = chip_widget.chip
        panel.min_box.setText("60")
        panel.min_box.textEdited.emit("60")
        self.assertEqual((panel.slider.low, panel.slider.high), (60, 85))
        self.assertEqual(panel.slider.values(), (60, None))
        self.assertEqual(chip_widget.label.text(), "Item Level 60+")
        panel.min_box.setText("200")   # beyond the full range: clamped to it
        panel.min_box.textEdited.emit("200")
        self.assertEqual(chip.value, 85)
        panel.min_box.editingFinished.emit()
        self.assertEqual(panel.min_box.value(), 85)   # the box shows the value in use
        self.assertEqual((panel.slider.low, panel.slider.high), (70, 85))   # back to the window
        panel.max_box.setText("30")
        panel.max_box.textEdited.emit("30")
        self.assertEqual((panel.slider.low, panel.slider.high), (30, 85))
        self.assertTrue(chip.range_invalid)

    def test_skill_level_has_a_window_of_five(self):
        w = self.window(_item("rending_staff_soulrend", "from_tooltip"))
        chip_widget, panel = self.open_panel(w, "skill:skill.soulrend")
        own = int(chip_widget.chip.own)
        low, high = chip_widget.chip.span
        self.assertEqual((panel.slider.low, panel.slider.high),
                         (max(low, own - 5), min(high, own + 5)))

    def test_a_min_above_the_max_marks_the_boxes_and_stops_search(self):
        w = self.window(_item("rare_ring"))
        chip_widget, panel = self.open_panel(w, "ilvl")
        before = w.search_button.isEnabled()   # as the window without an app shows it
        panel.min_box.setText("82")
        panel.min_box.textEdited.emit("82")
        panel.max_box.setText("78")
        panel.max_box.textEdited.emit("78")
        self.assertTrue(panel.min_box.property("invalid"))
        self.assertTrue(panel.max_box.property("invalid"))
        self.assertTrue(chip_widget.property("invalid"))
        self.assertFalse(panel.problem.isHidden())
        self.assertFalse(w.search_button.isEnabled())
        self.assertIn("the min (82) is above the max (78)", w.search_button.toolTip())
        panel.max_box.setText("84")
        panel.max_box.textEdited.emit("84")
        self.assertFalse(panel.min_box.property("invalid"))
        self.assertEqual(w.search_button.isEnabled(), before)
        self.assertEqual(chip_widget.label.text(), "Item Level 82–84")

    def test_it_closes_on_a_click_outside_enter_and_escape(self):
        w = self.window(_item("rare_ring"))
        chip_widget, panel = self.open_panel(w, "ilvl")
        self.press(w.search_button)   # a click outside the panel, inside the window
        self.assertFalse(panel.is_open)
        chip_widget, panel = self.open_panel(w, "ilvl")
        self.press(chip_widget, QPoint(chip_widget.width() - 4, 4))   # its own chip: closes
        self.qt.processEvents()
        self.assertFalse(panel.is_open)
        chip_widget, panel = self.open_panel(w, "ilvl")
        QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                                Qt.KeyboardModifier.NoModifier))
        self.assertFalse(panel.is_open)
        self.assertTrue(w.isVisible())   # Escape closed the panel, not the window
        chip_widget, panel = self.open_panel(w, "ilvl")
        self.press(panel.min_box)   # a click into a box: the one way to take the keyboard
        self.assertTrue(w.typing)
        panel.min_box.setText("80")
        panel.min_box.textEdited.emit("80")
        panel.min_box.returnPressed.emit()   # Enter
        self.assertFalse(panel.is_open)
        self.assertFalse(w.typing)            # the keyboard went back
        self.assertEqual(chip_widget.label.text(), "Item Level 80+")

    def test_the_tick_box_turns_it_on_and_off(self):
        w = self.window(_item("rending_staff_soulrend", "from_tooltip"))
        req = w.chip_widgets["req_level"]
        self.assertFalse(req.tick.isChecked())
        self.assertEqual(req.label.text(), "Required Level ≤ 44")
        req.tick.setChecked(True)
        self.assertTrue(req.chip.enabled)
        self.assertEqual(req.property("state"), "on")
        req.tick.setChecked(False)
        self.assertEqual(req.property("state"), "off")


class LevelRangeSearchTests(UiTestCase):
    """The one search Search sends carries the range; a min above the max sends nothing."""
    app_with = PriceResultsTests.app_with
    wait_jobs = PriceResultsTests.wait_jobs
    digest = PriceResultsTests.digest
    market = PriceResultsTests.market
    CX, REF = PriceResultsTests.CX, PriceResultsTests.REF

    def transport(self):
        bodies = []

        class Recording(RoutingTransport):
            def send(self, method, url, headers, body):
                if body is not None and "/search/" in url:
                    bodies.append(json.loads(body))
                return super().send(method, url, headers, body)
        return Recording(ok(fixture("trade_search.json"), REAL_SEARCH),
                         ok(fixture("trade_fetch.json"), REAL_FETCH), ok(self.digest())), bodies

    def test_search_sends_the_range_and_refuses_min_above_max(self):
        transport, bodies = self.transport()
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        chip = w.view.chip("ilvl")
        chip.value, chip.max_value, chip.enabled = 84, 80, True
        w._changed()
        self.assertFalse(w.search_button.isEnabled())
        w.search_clicked.emit()   # even if pressed some other way: nothing is sent
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 0)
        chip.max_value = 86
        w._changed()
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)
        self.assertEqual(bodies[0]["query"]["filters"]["type_filters"]["filters"]["ilvl"],
                         {"min": 84, "max": 86})


if __name__ == "__main__":
    unittest.main()
