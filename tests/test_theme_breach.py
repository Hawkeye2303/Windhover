"""The Breach theme (1.0.9.5, docs/ui.md "Breach"): contrast on every Breach surface (the stone
at its lightest grain, the close button's socket, the corrupted chip, the hovered Search), the
flesh never under text or a control, the "It That..." lines and "We That Price Check" only in
Breach, the heading's fit beside the close button for every league, Reduce motion, and the
other themes unchanged. Offscreen; sends nothing."""
import json
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import QApplication, UiTestCase, item_text

ROOT = Path(__file__).resolve().parents[1]
OTHERS = ("gold", "blue", "violet", "yule")


def league_names() -> list[str]:
    """Every league name the app may show in a heading (data/leagues.json), its variants
    included, and the longest one the trade site is expected to use."""
    data = json.loads((ROOT / "data" / "leagues.json").read_text(encoding="utf-8"))
    names = {"Standard", "Hardcore", "HC Conquerors of Wraeclast"}
    for entry in [*data.get("permanent", []), *data.get("dated", [])]:
        if isinstance(entry, str):
            names.add(entry)
            continue
        names.add(entry.get("name", ""))
        for variant in entry.get("variants", []):
            names.add(variant if isinstance(variant, str) else variant.get("name", ""))
    return sorted(n for n in names if n)


def lightest(image) -> float:
    """The relative luminance of an image's lightest pixel (alpha ignored)."""
    from windhover.ui import themes
    best = 0.0
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            best = max(best, themes._luminance(c.name()))
    return best


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class BreachContrastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_the_stone_tile_is_never_lighter_than_its_contrast_token(self):
        """`stone_light` stands for the stone's lightest grain in the contrast checks
        (themes.text_pairs): no pixel of the baked tile is lighter."""
        from windhover.ui import breach, themes
        t = themes.THEMES["breach"]
        image = breach.tile("stone").toImage()
        self.assertFalse(image.isNull())
        self.assertLessEqual(lightest(image), themes._luminance(t.stone_light) + 1e-6)

    def test_every_text_token_reads_on_the_stone_and_the_panels(self):
        from windhover.ui import themes
        t = themes.THEMES["breach"]
        surfaces = {s for _, _, s, _ in themes.text_pairs(t)}
        self.assertLessEqual({"stone", "panel_fill", "raised", "well", "accent_hover"}, surfaces)
        for name, colour, surface, behind in themes.text_pairs(t):
            with self.subTest(text=name, surface=surface):
                self.assertGreaterEqual(themes.contrast(colour, behind), 4.5)

    def test_disabled_text_keeps_two_and_a_half_to_one(self):
        """The user's rule for disabled text (1.0.9.5): at least 2.5:1 on every surface."""
        from windhover.ui import themes
        t = themes.THEMES["breach"]
        for name, behind in {"bg": t.bg, "surface": t.surface, "raised": t.raised,
                             "well": t.well, "stone": t.stone_light,
                             "panel_fill": t.panel_fill}.items():
            with self.subTest(surface=name):
                self.assertGreaterEqual(themes.contrast(t.disabled, behind), 2.5)

    def test_the_close_buttons_x_reads_in_its_socket_at_rest_and_hovered(self):
        """The ✕ (muted at rest, text on hover: ingame.window_style) against the lightest
        pixel of the socket's inside, where the glyph sits."""
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QImage, QPainter
        from windhover.ui import breach, themes
        t = themes.THEMES["breach"]
        for hover, glyph in ((False, t.muted), (True, t.text)):
            image = QImage(60, 60, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(QColor(t.panel_fill))
            p = QPainter(image)
            breach.paint_socket(p, QPointF(30, 30), hover)
            p.end()
            inside = image.copy(30 - 7, 30 - 7, 14, 14)   # the glyph's box
            behind = lightest(inside)
            ratio = (themes._luminance(glyph) + 0.05) / (behind + 0.05)
            with self.subTest(hover=hover):
                self.assertGreaterEqual(ratio, 4.5)

    def test_the_corrupted_chip_reads_in_crimson(self):
        from windhover.ui import ingame, themes
        t = themes.THEMES["breach"]
        style = ingame.window_style(t)
        self.assertIn('#chip[corrupted="true"] QLabel', style)
        for behind in (t.panel_fill, t.surface, t.raised, t.stone_light):
            self.assertGreaterEqual(themes.contrast(t.bad, behind), 4.5)

    def test_the_hovered_primary_button_uses_accent_hover(self):
        from windhover.ui import ingame, styles, themes
        t = themes.THEMES["breach"]
        self.assertEqual(t.hover_accent, t.accent_hover)
        self.assertIn(t.accent_hover, ingame.window_style(t))
        self.assertIn(t.accent_hover, styles.main_qss(t))
        self.assertGreaterEqual(themes.contrast(t.on_accent, t.accent_hover), 4.5)

    def test_the_other_themes_are_unchanged(self):
        """No hover token, no stone, no voice: their hovered button is accent_hi as before."""
        from windhover.ui import themes
        for key in OTHERS:
            t = themes.THEMES[key]
            with self.subTest(theme=key):
                self.assertEqual(t.accent_hover, "")
                self.assertEqual(t.hover_accent, t.accent_hi)
                self.assertEqual((t.frame_art, t.stone_light, t.voice), ("", "", False))
                self.assertEqual(t.title_indent, 0)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class BreachWheelAndTooltipTests(unittest.TestCase):
    """The regex picker's stone wheel (stone slices, a chunky stone ring, the hovered slice
    deep violet) and the item tooltip's name on the stone (1.0.9.5)."""

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_the_wheels_labels_read_on_its_stone_and_on_the_violet_hover(self):
        from windhover.ui import breach, themes
        from windhover.ui.regex_picker import Look
        t = themes.THEMES["breach"]
        look = Look.of(t)
        self.assertTrue(look.stone)
        for name in ("text", "muted", "strong"):   # a slice's caption and label on the stone
            with self.subTest(colour=name):
                self.assertGreaterEqual(themes.contrast(getattr(look, name), t.stone_light), 4.5)
        self.assertGreaterEqual(themes.contrast(look.faint, t.stone_light), 2.5)
        # the hovered slice: the violet over the stone at its lightest grain (the lightest of
        # the two is the one the label must read on)
        a = breach.WHEEL_HOVER_ALPHA
        blend = "#" + "".join(
            f"{round(a * int(look.hover[i:i + 2], 16) + (1 - a) * int(t.stone_light[i:i + 2], 16)):02x}"
            for i in (1, 3, 5))
        for behind in (look.hover, blend):
            for name in ("strong", "text"):   # lit: its caption and label in `strong`
                with self.subTest(colour=name, behind=behind):
                    self.assertGreaterEqual(themes.contrast(getattr(look, name), behind), 4.5)
        # deep violet: clearly bluer than red and green, and darker than the accent
        r, g, b = (int(look.hover[i:i + 2], 16) for i in (1, 3, 5))
        self.assertGreater(b, r + 15)
        self.assertGreater(b, g + 25)
        self.assertLess(themes._luminance(look.hover), themes._luminance(t.accent))

    def test_the_other_themes_keep_their_flat_wheel(self):
        from windhover.ui import themes
        from windhover.ui.regex_picker import Look
        for key in OTHERS:
            t = themes.THEMES[key]
            look = Look.of(t)
            with self.subTest(theme=key):
                self.assertFalse(look.stone)
                self.assertEqual(look.hover, themes.mix(t.surface, t.accent, 0.20))

    def test_the_stone_ring_never_touches_a_label(self):
        """At every picker size, with 1 to 8 entries: no slice's label box meets the ring."""
        from PySide6.QtCore import QPoint, QRectF
        from windhover.ui import breach
        from windhover.ui.regex_picker import RegexPicker
        from windhover.regex_store import RegexEntry
        picker = RegexPicker()
        picker.set_theme("breach")
        try:
            for scale in (60, 100, 150):
                picker.set_scale(scale)
                for n in (1, 2, 3, 6, 8):
                    entries = [RegexEntry(id=f"e{i}", name=f"Entry number {i} with a long name",
                                          regex="abc") for i in range(n)]
                    picker.open_at(entries, 250, QPoint(960, 540))
                    self.qt.processEvents()
                    c, k = picker._centre(), picker.scale
                    _ring, _hole, stone, _cracks = breach._wheel_paths(
                        c, picker.outer - 1.0 * k, picker.outer + breach.WHEEL_RIM * k, k)
                    self.assertEqual(len(picker.shown()), n)
                    for i in range(n):
                        box = picker.label_box(i)
                        with self.subTest(scale=scale, entries=n, slice=i):
                            self.assertFalse(stone.intersects(QRectF(box)))
                    picker.hide()
            self.assertLessEqual(picker.outer + breach.WHEEL_RIM * picker.scale,
                                 picker.width() / 2)   # the ring inside the window
        finally:
            picker.close()

    def card(self, key):
        from windhover.ui import themes
        from windhover.ui.item_card import ItemCard
        from windhover.ui.item_view import ItemView
        return ItemCard(ItemView(name="Corsair Cap", base="Corsair Cap", item_level=79),
                        themes.THEMES[key])

    def test_the_tooltips_name_sits_on_the_stone_with_the_header_rule(self):
        from PySide6.QtWidgets import QFrame
        from windhover.ui import ingame
        card = self.card("breach")
        band = card.findChild(QFrame, "tipHeader")
        self.assertIn("background: transparent", band.styleSheet())
        layout = card.layout()
        index = layout.indexOf(band)
        self.assertIsInstance(layout.itemAt(index + 1).widget(), ingame.Rule)
        gold = self.card("gold")
        band = gold.findChild(QFrame, "tipHeader")
        self.assertNotIn("transparent", band.styleSheet())   # the flat band, as before
        self.assertFalse(any(isinstance(gold.layout().itemAt(i).widget(), ingame.Rule)
                             for i in range(gold.layout().count())))

    def test_every_rarity_colour_reads_on_the_stone(self):
        from windhover.ui import ingame, themes
        t = themes.THEMES["breach"]
        for rarity in ("Normal", "Magic", "Rare", "Unique", "Gem", "Currency"):
            with self.subTest(rarity=rarity):
                self.assertGreaterEqual(
                    themes.contrast(ingame.rarity_colour(rarity, t), t.stone_light), 4.5)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class VoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_the_lines_speak_only_in_breach(self):
        from windhover.ui import themes, voice
        for key in voice.LINES:
            self.assertTrue(voice.line(themes.THEMES["breach"], key).startswith("It That"))
            for other in OTHERS:
                self.assertEqual(voice.line(themes.THEMES[other], key), "", other)

    def test_the_heading_says_we_that_price_check_only_in_breach(self):
        from windhover.ui import themes, voice
        self.assertEqual(voice.price_heading(themes.THEMES["breach"], "Standard"),
                         "We That Price Check  ·  Standard")
        for other in OTHERS:
            self.assertEqual(voice.price_heading(themes.THEMES[other], "Standard"),
                             "Price check  ·  Standard")

    def test_the_voice_label_is_hidden_without_a_line(self):
        from windhover.ui import themes
        from windhover.ui.voice import VoiceLine
        label = VoiceLine()
        label.say("none", themes.THEMES["gold"])
        self.assertTrue(label.isHidden())
        self.assertEqual(label.text(), "")
        label.say("none", themes.THEMES["breach"])
        self.assertFalse(label.isHidden())
        self.assertEqual(label.text(), "It That Was Not Found")


class BreachPriceWindowTests(UiTestCase):
    def window(self, theme, league="Standard", name="rare_ring"):
        from windhover.items import parse_item
        from windhover.pricing.exchange_ids import ExchangeIds
        from windhover.pricing.stat_match import TradeStats
        from windhover.ui.price_view import build_price_view
        from windhover.ui.price_window import PriceWindow
        stats = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
        item = parse_item(item_text(name))
        w = PriceWindow(theme)
        self.addCleanup(w.deleteLater)
        w.move(20, 20)
        w.show_view(build_price_view(item, ExchangeIds.from_file().match(item.base_type),
                                     stats), league)
        w.show()
        self.qt.processEvents()
        return w

    def test_the_heading_shows_we_that_price_check_only_in_breach(self):
        for key in ("breach", *OTHERS):
            w = self.window(key)
            words = "We That Price Check" if key == "breach" else "Price check"
            self.assertEqual(w.window_title.text(), f"{words}  ·  Standard", key)
            w.close()

    @unittest.skipUnless(Path("C:/Windows/Fonts").is_dir(), "needs the Windows fonts")
    def test_the_heading_fits_beside_the_close_button_for_every_league_in_every_theme(self):
        """At the window's one width (WIDTH, also its narrowest), with the real Windows fonts
        (in a subprocess, tests/heading_fit.py): the text and its indent within the label's
        room beside the close button, the league name whole; Breach's indent only shrinks."""
        import os
        import subprocess
        import sys
        import tempfile
        script = Path(__file__).resolve().parent / "heading_fit.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       QT_QPA_FONTDIR="C:/Windows/Fonts")
            done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                  text=True, env=env, timeout=120, cwd=d)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        result = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(set(result), {"breach", "cyberpunk", *OTHERS})
        for key, found in result.items():
            self.assertTrue(found.pop("_family"), key)   # a real font, not a fallback box
            for league, one in found.items():
                with self.subTest(theme=key, league=league):
                    self.assertTrue(one["text"].endswith(league))
                    self.assertGreaterEqual(one["indent"], 0)
                    self.assertLessEqual(one["indent"], 28 if key == "breach" else 0)
                    self.assertLessEqual(one["indent"] + one["width"], one["room"])
                    self.assertLessEqual(one["room"], one["label"])

    def test_no_listings_says_it_that_was_not_found_only_in_breach(self):
        for key in ("breach", "gold"):
            w = self.window(key)
            w.results.show_results(0, [])
            self.qt.processEvents()
            voice = w.results.voice
            if key == "breach":
                self.assertEqual(voice.text(), "It That Was Not Found")
                self.assertFalse(voice.isHidden())
            else:
                self.assertTrue(voice.isHidden())
            w.close()

    def test_a_search_says_it_that_searches_only_in_breach(self):
        for key in ("breach", "violet"):
            w = self.window(key)
            w.results.show_progress("Searching…")
            self.qt.processEvents()
            spoken = w.results.voice.text() if not w.results.voice.isHidden() else ""
            self.assertEqual(spoken, "It That Searches…" if key == "breach" else "", key)
            w.close()


def text_boxes(window):
    """Every shown text and control of a window, in window pixels, found without ui/breach.py
    (labels with text, buttons, fields), the visible part only; the close button left out
    (it sits in the flesh by design)."""
    from PySide6.QtCore import QPoint, QRectF
    from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QLabel,
                                   QLineEdit)
    boxes = []
    for w in window.findChildren(QWidget_class()):
        if not w.isVisibleTo(window) or w.objectName() == "closeButton":
            continue
        if isinstance(w, QLabel) and not (w.text() or w.pixmap() is not None
                                          and not w.pixmap().isNull()):
            continue
        if not isinstance(w, (QLabel, QAbstractButton, QLineEdit, QAbstractSpinBox, QComboBox)):
            continue
        seen = w.visibleRegion().boundingRect()
        if seen.isEmpty():
            continue
        if isinstance(w, QLabel):   # where its text is (a wide label's empty part is free)
            seen = seen.intersected(text_rect(w))
            if seen.isEmpty():
                continue
        boxes.append((w, QRectF(seen.translated(w.mapTo(window, QPoint(0, 0))))))
    return boxes


def text_rect(label):
    """A label's text box in its own pixels: its aligned (and wrapped) plain text, or its
    whole contents for rich text and pictures."""
    from PySide6.QtCore import Qt
    if not label.text() or "<" in label.text() or label.textFormat() == Qt.TextFormat.RichText:
        return label.contentsRect()
    flags = int(label.alignment().value)
    if label.wordWrap():
        flags |= int(Qt.TextFlag.TextWordWrap.value)
    return label.fontMetrics().boundingRect(label.contentsRect(), flags, label.text())


def QWidget_class():
    from PySide6.QtWidgets import QWidget
    return QWidget


class FleshNeverUnderTextTests(UiTestCase):
    """The flesh (and so the crust round it) keeps off every text and control (docs/ui.md
    "Breach": the never-under-text rule), in the windows that carry it."""

    def assert_clear(self, window, r, top, side, where):
        from windhover.ui import breach
        shape = breach.flesh_shape(r.width(), r.height(), top, side).translated(r.topLeft())
        for w, box in text_boxes(window):
            with self.subTest(window=where, widget=type(w).__name__,
                              text=getattr(w, "text", lambda: "")()[:30]):
                self.assertFalse(shape.intersects(box.adjusted(1, 1, -1, -1)))

    def frame_of(self, window):
        """The window's frame as ui/breach.py last painted it: its rect and flesh profile."""
        from PySide6.QtCore import QPoint, QRectF
        from windhover.ui import breach
        window.grab()   # one paint: the frame cache is built
        cache = window.__dict__.get("_breach_frame")
        self.assertIsNotNone(cache, type(window).__name__)
        x, y, w, h, _dpr, scale = cache.key[:6]
        r = QRectF(x, y, w, h)
        close = breach.close_button(window)
        cbox = (QRectF(close.rect().translated(close.mapTo(window, QPoint(0, 0))))
                if close is not None else None)
        zones = [breach.chitin_zone(r, "tl", scale), breach.chitin_zone(r, "bl", scale),
                 breach.flesh_zone(r, scale)]
        rects = [b for b in breach.keep_out(window, zones) if cbox is None or not b.intersects(cbox)]
        top, side = breach.flesh_fit(r, rects, cbox, scale)
        return r, top, side, scale

    def test_price_window(self):
        from windhover.items import parse_item
        from windhover.pricing.exchange_ids import ExchangeIds
        from windhover.pricing.stat_match import TradeStats
        from windhover.ui.price_view import build_price_view
        from windhover.ui.price_window import PriceWindow
        stats = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
        for league in ("Standard", "HC Conquerors of Wraeclast"):
            item = parse_item(item_text("rare_ring"))
            w = PriceWindow("breach")
            self.addCleanup(w.deleteLater)
            w.move(20, 20)
            w.show_view(build_price_view(item, ExchangeIds.from_file().match(item.base_type),
                                         stats), league)
            w.show()
            w.results.show_results(0, [])
            self.qt.processEvents()
            r, top, side, scale = self.frame_of(w)
            self.assertEqual(scale, 1.0)
            self.assertGreater(max(top), 20)   # the flesh is there, round the socket at least
            self.assert_clear(w, r, top, side, f"price {league}")
            w.close()

    def test_overlay(self):
        from windhover.ui.overlay import OverlayWindow
        from windhover.ui.view_model import OverlayView
        w = OverlayWindow("breach")
        self.addCleanup(w.deleteLater)
        w.show()
        stats = (("1:42:18", "session", ""), ("11", "maps", ""), ("6.4", "per hour", ""),
                 ("5:33", "median", ""), ("2", "deaths", "bad"))
        w.show_view(OverlayView("Burial Bog", "Map · level 82", "4:12", "", "", "…", True,
                                stats=stats, progress=0.76))
        self.qt.processEvents()
        r, top, side, scale = self.frame_of(w)
        self.assertGreater(scale, 0)
        self.assert_clear(w, r, top, side, "overlay")
        w.close()

    def test_exchange_window(self):
        from windhover.ui.exchange_window import ExchangeWindow
        w = ExchangeWindow("breach")
        self.addCleanup(w.deleteLater)
        w.move(20, 20)
        w.open_window("Standard")
        self.qt.processEvents()
        r, top, side, scale = self.frame_of(w)
        self.assert_clear(w, r, top, side, "exchange")
        w.close()

    def test_main_window_on_every_page(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtWidgets import QWidget
        from windhover.ui import breach
        app = self.make_app()
        app.set_theme("main", "breach")
        app.open_main_window()
        window = app.main_window
        window.resize(1280, 800)
        for name, _, _ in window.pages:
            window.show_page(name)
            for _ in range(4):
                self.qt.processEvents()
            window.grab()
            r = QRectF(window.rect())
            pages = window.findChild(QWidget, "pageArea")
            area = QRectF(pages.geometry())
            rects = breach.keep_out(window, [breach.flesh_zone(r, 1.0),
                                             breach.chitin_zone(area, "bl", 0.8)])
            top, side = breach.flesh_fit(r, rects, None, 1.0)
            self.assert_clear(window, r, top, side, f"main {name}")

    def test_too_small_a_window_gets_no_flesh_or_chitin(self):
        from windhover.ui import breach
        self.assertEqual(breach.scale_of(150, 300), 0)
        self.assertEqual(breach.scale_of(400, 90), 0)
        self.assertGreater(breach.scale_of(240, 140), 0)
        self.assertEqual(breach.scale_of(470, 600), 1.0)


class ReduceMotionTests(UiTestCase):
    def test_the_setting_is_off_by_default_and_saved(self):
        from windhover.config.settings import Settings
        self.assertFalse(Settings().reduce_motion)
        app = self.make_app()
        app.set_festive_option("reduce_motion", True)
        self.assertTrue(self.saved().reduce_motion)

    def test_breachs_opening_and_search_glow_play_and_settle(self):
        from windhover.ui import breach
        app = self.make_app()
        app.set_theme("ingame", "breach")
        w = app.price_window_widget()
        w.show()
        self.qt.processEvents()
        key = ("breach-open", id(w))
        self.assertTrue(app.festive.playing(key))
        self.assertTrue(app.festive.running()["motion"])
        breach.search_glow(w)
        self.assertTrue(app.festive.playing(("breach-glow", id(w))))
        app.festive.finish_all()
        self.assertEqual(breach.anim(w), breach.REST)
        self.assertFalse(app.festive.running()["motion"])

    def test_reduce_motion_draws_the_final_picture_at_once_with_no_timer(self):
        from windhover.ui import breach
        app = self.make_app()
        app.set_festive_option("reduce_motion", True)
        app.set_theme("ingame", "breach")
        w = app.price_window_widget()
        w.show()
        self.qt.processEvents()
        breach.search_glow(w)
        self.assertEqual(breach.anim(w), breach.REST)
        self.assertEqual(app.festive.plays, {})
        self.assertFalse(app.festive.running()["motion"])

    def test_turning_it_on_ends_a_running_play_and_stops_snow_and_twinkling(self):
        from windhover.ui import breach
        app = self.make_app()
        app.set_theme("ingame", "breach")
        w = app.price_window_widget()
        w.show()
        self.qt.processEvents()
        self.assertTrue(app.festive.running()["motion"])
        app.set_festive_option("reduce_motion", True)
        self.assertFalse(app.festive.running()["motion"])
        self.assertEqual(breach.anim(w), breach.REST)
        app.set_theme("main", "yule")
        app.set_theme("ingame", "yule")
        app.open_main_window()
        self.qt.processEvents()
        self.assertFalse(app.festive.snow_on())
        self.assertFalse(app.festive.twinkle_setting())
        self.assertEqual(app.festive.running(), {"snow": False, "twinkle": False,
                                                 "motion": False})


if __name__ == "__main__":
    unittest.main()
