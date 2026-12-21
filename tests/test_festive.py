"""The Yule theme and its decorations (1.0.0.44, docs/ui.md "Yule"): the settings and their
defaults, the garlands on the in-game popups (click-through, never focused, the popup's content
where it was, its title and close button clear), the main window's swags, holly, presents and
candy canes, the Santa hat, and the two timers (snow and twinkling on by default in Yule), stopped
while PoE2 is in front or their window is hidden or minimised, except the in-game garlands'
twinkling in town or hideout when opted in (CLAUDE.md section 2). Offscreen; sends nothing."""
import math
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import QApplication, UiTestCase


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class YuleThemeTests(unittest.TestCase):
    def test_the_settings_and_their_defaults(self):
        from windhover.config.settings import THEME_KEYS, Settings
        s = Settings()
        self.assertIn("yule", THEME_KEYS)
        self.assertEqual((s.theme_main, s.theme_ingame), ("gold", "gold"))   # not Yule
        self.assertTrue(s.festive_decorations)       # on: shown only in the Yule theme
        self.assertTrue(s.festive_snow)               # Yule's snow on (round 2, 2026-12-15)
        self.assertTrue(s.festive_twinkle)            # the twinkling on (round 3)
        self.assertFalse(s.festive_twinkle_ingame)    # over the game: only when opted in

    def test_old_settings_files_get_the_defaults(self):
        import json
        import tempfile
        from pathlib import Path
        from windhover.config.settings import Settings
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps({"theme_main": "yule", "festive_snow": "yes"}),
                            encoding="utf-8")
            s = Settings.load(path)
        self.assertEqual(s.theme_main, "yule")
        self.assertTrue(s.festive_snow)               # a wrong type takes the default
        self.assertTrue(s.festive_decorations)

    def test_decorations_switch_keeps_the_colours(self):
        from dataclasses import replace
        from windhover.ui import themes
        try:
            themes.set_festive(False)
            plain = themes.THEMES["yule"]
            self.assertFalse(plain.festive)
            themes.set_festive(True)
            festive = themes.THEMES["yule"]
            self.assertTrue(festive.festive)
            self.assertEqual(replace(plain, festive=True), festive)
            self.assertTrue(festive.bulbs and festive.snow)
            for key in ("gold", "blue", "violet"):    # the others have no decorations
                t = themes.THEMES[key]
                self.assertFalse(t.festive or t.bulbs or t.snow, key)
        finally:
            themes.set_festive(True)

    def test_good_and_bad_stay_apart_for_colour_blind_eyes(self):
        """Green and red are good and bad; in Yule they are teal and coral so that they also
        differ for red-green colour blindness (CIELAB distance after a Machado simulation)."""
        from windhover.ui import themes
        t = themes.THEMES["yule"]
        for kind in (None, "protan", "deutan", "tritan"):
            with self.subTest(vision=kind or "normal"):
                self.assertGreater(_distance(t.good, t.bad, kind), 20)

    def test_the_hat_sits_on_top_of_the_logo_clear_of_the_eye(self):
        from PySide6.QtGui import QColor, QImage, QPainter
        from PySide6.QtCore import QRectF
        from windhover.ui import app_icon, themes
        yule = themes.THEMES["yule"]
        img = QImage(140, 140, QImage.Format.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        logo = app_icon.hat_logo_rect(QRectF(0, 0, 140, 140))
        app_icon.draw(p, logo, yule.logo)
        app_icon.draw_hat(p, logo, yule.accent, yule.text)
        p.end()

        def red(x, y):
            c = QColor.fromRgba(img.pixel(x, y))
            return c.alpha() > 200 and c.red() > c.green() + 60

        above = sum(red(x, y) for x in range(140) for y in range(int(logo.top())))
        self.assertGreater(above, 300)                       # the hat stands above the logo
        eye_y = int(logo.top() + 0.25 * logo.width())         # the kestrel's eye
        lower = [red(x, y) for x in range(140) for y in range(eye_y - 4, 140)]
        self.assertFalse(any(lower))                         # nothing of it near the eye

        def white(x, y):
            c = QColor.fromRgba(img.pixel(x, y))
            return c.alpha() > 200 and min(c.red(), c.green(), c.blue()) > 170

        side, left, top = logo.width(), logo.left(), logo.top()
        self.assertTrue(white(int(left + 0.5 * side), int(top + 0.02 * side)))  # the point: inside
        for share in (0.34, 0.42, 0.5, 0.58, 0.66):   # worn: from the fur straight onto the gem
            x = int(left + share * side)
            y = next(y for y in range(140) if white(x, y))
            while white(x, y):
                y += 1
            self.assertGreater(QColor.fromRgba(img.pixel(x, y)).alpha(), 128, share)


def QColourInt(hex_colour: str) -> int:   # noqa: N802
    from PySide6.QtGui import QColor
    return QColor(hex_colour).rgba()


_MACHADO = {   # Machado et al. 2009, severity 1.0
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
               (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
               (-0.011820, 0.042940, 0.968881)),
    "tritan": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602),
               (0.004733, 0.691367, 0.303900)),
}


def _lab(hex_colour: str, kind):
    rgb = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    if kind:
        lin = [max(0.0, min(1.0, sum(m * c for m, c in zip(row, lin)))) for row in _MACHADO[kind]]
    x = (0.4124 * lin[0] + 0.3576 * lin[1] + 0.1805 * lin[2]) / 0.95047
    y = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    z = (0.0193 * lin[0] + 0.1192 * lin[1] + 0.9505 * lin[2]) / 1.08883
    f = [v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116 for v in (x, y, z)]
    return 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])


def _distance(a: str, b: str, kind) -> float:
    return sum((p - q) ** 2 for p, q in zip(_lab(a, kind), _lab(b, kind))) ** 0.5


class DecorationTests(UiTestCase):
    def tearDown(self):
        from windhover.ui import themes
        themes.set_festive(True)   # the switch is module-wide: the next test starts as at start
        super().tearDown()

    def _app(self, main="yule", ingame="yule", **options):
        app = self.make_app()
        for name, on in options.items():
            app.set_festive_option(name, on)
        app.set_theme("main", main)
        app.set_theme("ingame", ingame)
        return app

    def _price(self, app):
        window = app.price_window_widget()
        window.show()
        self.qt.processEvents()
        return window, app.festive.garland(window)

    def test_a_garland_lies_on_the_price_window_without_moving_it(self):
        from PySide6.QtCore import QPoint, Qt
        from windhover.ui import festive
        app = self._app()
        window = app.price_window_widget()
        before = window.frameGeometry()
        window.show()
        self.qt.processEvents()
        garland = app.festive.garland(window)
        self.assertIs(garland, app.festive.garland(window))   # one per popup
        self.assertTrue(garland.isVisible())
        self.assertEqual(window.frameGeometry().topLeft(), before.topLeft())

        def expected():
            g = window.frameGeometry()
            side, top = garland.offset
            return g, side, top
        g, side, top = expected()
        self.assertEqual(garland.geometry().topLeft(), g.topLeft() - QPoint(side, top))
        self.assertEqual(garland.width(), g.width() + 2 * side)
        # on the window: over its top edge and both top corners, the tails to about 0.6 of its
        # height (1.0.0.46), never down the whole window
        self.assertTrue(garland.geometry().contains(g.topLeft()))
        self.assertTrue(garland.geometry().contains(g.topRight()))
        thick = garland.thickness(g.width())
        self.assertGreaterEqual(garland.geometry().bottom(), g.top() + g.height() * 0.6)
        # the tails to 0.6 of the height, a bauble hanging from each end (1.0.0.50)
        self.assertLessEqual(garland.geometry().bottom(), g.top() + g.height() * 0.6
                             + thick * 1.15)
        self.assertLess(garland.height(), top + g.height())
        flags = garland.windowFlags()
        for flag in (Qt.WindowType.WindowTransparentForInput,
                     Qt.WindowType.WindowDoesNotAcceptFocus, Qt.WindowType.Tool):
            self.assertTrue(flags & flag, flag)
        self.assertTrue(garland.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertTrue(garland.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertEqual(garland.focusPolicy(), Qt.FocusPolicy.NoFocus)
        window.move(window.pos() + window.rect().bottomRight() / 4)
        self.qt.processEvents()
        g, side, top = expected()
        self.assertEqual(garland.geometry().topLeft(), g.topLeft() - QPoint(side, top))
        window.hide()
        self.qt.processEvents()
        self.assertFalse(garland.isVisible())

    def test_the_garland_is_on_top_from_the_first_frame(self):
        """The maintainer's screenshots of 2026-12-15: the price window came up over its garland
        until moved. Each garland is owned by its window (Windows keeps an owned window above
        its owner at all times) from the very first frame, at every re-show and after the
        content changes; and its picture is ready then: the swag's pixels lie along the
        window's top edge in the first frame."""
        app = self._app()
        price = app.price_window_widget()
        windows = [price, app.compare_window_widget(), app.exchange_window_widget(),
                   app.window]
        for window in windows:
            garland = app.festive.garland(window)
            window.show()
            self.qt.processEvents()   # the first frame

            def check(why):
                self.assertTrue(garland.isVisible(), why)
                self.assertTrue(garland.isWindow(), why)
                self.assertIs(garland.parentWidget(), window, why)
                self.assertIs(garland.windowHandle().transientParent(),
                              window.windowHandle(), why)   # owned: always above it
                img = garland.grab().toImage()
                r = img.devicePixelRatio()
                side, top = garland.offset
                width = window.frameGeometry().width()
                xs = [side + width * k / 20 for k in range(2, 19)]
                covered = sum(any(img.pixelColor(round(x * r), round((top + dy) * r)).alpha()
                                  > 200 for dy in range(-6, 3)) for x in xs)
                self.assertGreaterEqual(covered, len(xs) - 2, why)   # the swag on the edge
            check(f"{type(window).__name__} first show")
            window.hide()
            self.qt.processEvents()
            self.assertFalse(garland.isVisible())
            window.show()
            self.qt.processEvents()
            check(f"{type(window).__name__} shown again")
            window.resize(window.width() + 40, window.height() + 60)   # the content changed
            self.qt.processEvents()
            check(f"{type(window).__name__} after a resize")
            window.raise_()                                          # brought to the front
            self.qt.processEvents()
            check(f"{type(window).__name__} raised")

    def test_the_garland_is_painted_once_per_size_and_the_same_every_time(self):
        from windhover.ui import festive, themes
        app = self._app()
        _window, garland = self._price(app)
        first = garland.grab().toImage()
        second = garland.grab().toImage()
        self.assertEqual(len(garland.pictures), 1)          # drawn once, then reused
        self.assertEqual(first, second)
        t = themes.THEMES["yule"]
        a, *_ = festive.popup_garland(400, 300, 22)
        b, *_ = festive.popup_garland(400, 300, 22)
        # both corners: a full cluster, the bow on it (1.0.0.47)
        self.assertEqual([kind for _c, _s, kind in a.ties], ["corner", "corner", "bow", "bow"])
        self.assertEqual(len(a.hangers), 2)
        from PySide6.QtGui import QImage, QPainter

        def draw(picture):
            img = QImage(460, 200, QImage.Format.Format_ARGB32)
            img.fill(0)
            p = QPainter(img)
            picture.paint(p, t)
            picture.paint_lights(p, t, 0, False)
            p.end()
            return img
        self.assertEqual(draw(a), draw(b))                  # seeded: the same every time
        self.assertGreater(len(a.lights), 20)
        # full (1.0.0.47): one piece from the left tail round both corners to the right
        # tail, and solid along all of it: nothing shows through its middle anywhere
        self.assertTrue(a.full)
        self.assertEqual(len(a.paths), 1)
        img = draw(a)
        path, _thick, _taper = a.paths[0]
        for k in range(1, 50):
            pt = path.pointAtPercent(k / 50)
            x, y = round(pt.x()), round(pt.y())
            if 0 <= x < img.width() and 0 <= y < img.height():
                self.assertEqual(img.pixelColor(x, y).alpha(), 255, k)

    def test_the_title_and_close_button_stay_clear(self):
        """The comparison window's title and close button: under the garland's window, but
        hardly a pixel of pine or bauble on them (a light's faint glow may reach them)."""
        app = self._app()
        window = app.compare_window_widget()
        window.show()
        self.qt.processEvents()
        garland = app.festive.garland(window)
        self.qt.processEvents()
        image = garland.grab().toImage()
        dpr = image.devicePixelRatio()
        side, top = garland.offset
        for widget in (window.close_button, window.title):
            rect = widget.rect().translated(widget.mapTo(window, widget.rect().topLeft()))
            covered = total = 0
            for y in range(rect.top(), rect.bottom() + 1, 2):
                for x in range(rect.left(), rect.right() + 1, 2):
                    total += 1
                    pixel = image.pixelColor(round((x + side) * dpr), round((y + top) * dpr))
                    covered += pixel.alpha() > 200
            with self.subTest(widget=type(widget).__name__):
                self.assertLess(covered / max(1, total), 0.04)

    def test_the_overlay_has_a_garland_but_not_the_ring(self):
        app = self._app()
        garland = app.festive.garland(app.window)
        self.qt.processEvents()
        self.assertTrue(garland.isVisible())
        app.window.set_collapsed(True)
        self.qt.processEvents()
        self.assertFalse(garland.isVisible())
        app.window.set_collapsed(False)
        self.qt.processEvents()
        self.assertTrue(garland.isVisible())

    def _wreath(self, app, popup):
        from windhover.ui.festive import Wreath
        return next(g for g in app.festive.garlands
                    if isinstance(g, Wreath) and g.popup is popup)

    def test_the_minimised_overlay_wears_a_wreath(self):
        """1.0.0.48: round the collapsed ring only, owned by the overlay (on top from the first
        frame), centred on the ring, transparent to the mouse, never over the gold ring or the
        time (1.0.0.49: attached to the circle's edge), drawn at once, cached per size; none
        in other themes."""
        import math
        from PySide6.QtCore import QPoint, Qt
        app = self._app()
        o = app.window
        o.move(400, 400)
        o.show()
        self.qt.processEvents()
        wreath = self._wreath(app, o)
        self.assertFalse(wreath.isVisible())                       # the panel: its garland
        o.set_collapsed(True)
        self.qt.processEvents()
        self.assertTrue(wreath.isVisible())
        self.assertTrue(wreath.isWindow())
        self.assertIs(wreath.parentWidget(), o)
        self.assertIs(wreath.windowHandle().transientParent(), o.windowHandle())
        self.assertTrue(wreath.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertTrue(wreath.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        ring = o._mini
        centre = ring.mapToGlobal(QPoint(ring.width() // 2, ring.height() // 2))
        self.assertLessEqual(abs(wreath.geometry().center().x() - centre.x()), 1)
        self.assertLessEqual(abs(wreath.geometry().center().y() - centre.y()), 1)
        ring.setText("4:12")
        ring.set_progress(0.6)
        _centre, edge, clip = o.wreath_circle()
        self.assertGreaterEqual(clip, ring.track_reach() + 2)      # the gold ring stays clear
        self.assertLess(clip, edge)
        img = wreath.grab().toImage()                              # the first frame
        dpr = img.devicePixelRatio()
        c = img.width() / 2 / dpr
        clear = 0
        for i in range(72):                                        # all the way round
            a = math.radians(i * 5)
            # 1.5 px in: the clip's soft edge aside (the gold ring ends 2 px further in)
            x, y = c + (clip - 1.5) * math.sin(a), c - (clip - 1.5) * math.cos(a)
            if img.pixelColor(math.floor(x * dpr), math.floor(y * dpr)).alpha() < 60:
                clear += 1   # only a light's faint glow may reach inside
        self.assertEqual(clear, 72)
        for x in range(round((c - clip + 3) * dpr), round((c + clip - 3) * dpr)):
            self.assertEqual(img.pixelColor(x, round(c * dpr)).alpha(), 0)   # the ring's own
        self.assertEqual(len(wreath.pictures), 1)
        wreath.grab()
        self.assertEqual(len(wreath.pictures), 1)                  # cached
        ring.setText("")                                           # the hatted logo: the same
        self.assertEqual(wreath.grab().toImage(), wreath.grab().toImage())
        o.set_collapsed(False)
        self.qt.processEvents()
        self.assertFalse(wreath.isVisible())
        o.set_collapsed(True)
        app.set_theme("ingame", "gold")
        self.qt.processEvents()
        self.assertFalse(wreath.isVisible())

    def _open_wheel(self, app):
        from PySide6.QtGui import QGuiApplication
        from windhover.regex_store import RegexEntry
        app.toggle_regex_picker()
        picker = app.regex_picker
        self.wheel_at = QGuiApplication.primaryScreen().availableGeometry().center()
        picker.open_at([RegexEntry(id=str(i), name=f"Entry {i}", regex="x") for i in range(8)],
                       250, self.wheel_at)
        self.qt.processEvents()
        return picker

    def test_the_regex_wheel_paints_its_wreath_under_its_slices(self):
        """1.0.0.49: on the wheel's rim, under the slices: a slice lifting out on hover is
        drawn above it, no label or slice is touched, the wheel's centre stays on the mouse."""
        import math
        app = self._app()
        picker = self._open_wheel(app)
        self.assertIsNotNone(picker.decoration)
        self.assertGreater(picker.width(), round(460 * picker.scale))   # room for the wreath
        middle = picker.geometry().center()                        # the wheel on the mouse
        self.assertLessEqual(abs(middle.x() - self.wheel_at.x()), 1)
        self.assertLessEqual(abs(middle.y() - self.wheel_at.y()), 1)
        decoration = picker.decoration

        class Bare:   # the same room, nothing painted
            pad = staticmethod(decoration.pad)

            @staticmethod
            def paint(*_args):
                pass

        def grab(hover):
            picker.hover = hover
            return picker.grab().toImage()
        dressed, dressed_hover = grab(None), grab(2)
        picker.decoration = Bare()
        bare, bare_hover = grab(None), grab(2)
        picker.decoration = decoration
        self.assertEqual(dressed.size(), bare.size())
        dpr = dressed.devicePixelRatio()
        c = picker.width() / 2
        # nothing changes inside the slices' edge, hovered or not
        for img_a, img_b in ((dressed, bare), (dressed_hover, bare_hover)):
            for i in range(0, 360, 3):
                for r in (picker.inner + 5, (picker.inner + picker.outer) / 2, picker.outer - 2):
                    a = math.radians(i)
                    x, y = math.floor((c + r * math.sin(a)) * dpr), math.floor((c - r * math.cos(a)) * dpr)
                    self.assertEqual(img_a.pixelColor(x, y), img_b.pixelColor(x, y), (i, r))
        # the lifted slice is drawn above the wreath: wherever hovering changed the bare
        # wheel, the dressed one shows the same
        diffs = same = 0
        for y in range(0, bare.height(), 3):
            for x in range(0, bare.width(), 3):
                if bare_hover.pixelColor(x, y) != bare.pixelColor(x, y):
                    diffs += 1
                    same += dressed_hover.pixelColor(x, y) == bare_hover.pixelColor(x, y)
        self.assertGreater(diffs, 100)
        self.assertGreaterEqual(same, diffs * 0.97)
        app.set_theme("ingame", "gold")                            # no wreath, no extra room
        picker.set_scale(app.settings.picker_size)
        self.assertEqual(decoration.pad(picker.outer + 4, picker.outer, 300), 0)
        self.assertEqual(picker.width(), round(460 * picker.scale))

    def _ornaments_nest(self, drawing, name):
        """1.0.0.50 (the maintainer's rule): every bauble, berry bunch, pinecone and string's top of
        a drawing has its centre in the pine's body, sticks out of it by at most half its
        radius (a quarter of its size) and never reaches the content."""
        import math
        from windhover.ui.festive import BODY_SHARE
        self.assertGreater(len(drawing.ornaments), 3, name)
        path, thick, taper = drawing.paths[0]
        length = path.length()
        frames = []
        for i in range(int(length) + 1):
            pct = path.percentAtLength(min(length, i))
            frames.append((path.pointAtPercent(pct), i / max(1.0, length)))
        for c, r, kind in drawing.ornaments:
            d, share = min((math.hypot(c.x() - pt.x(), c.y() - pt.y()), sh)
                           for pt, sh in frames)
            body = BODY_SHARE * thick * taper(share)
            where = (name, kind, round(c.x()), round(c.y()))
            self.assertLessEqual(d, body + 0.5, where)              # its centre in the pine
            self.assertLessEqual(d + r, body + 0.5 * r + 1, where)  # tucked in, not perched
            box = drawing.keep_out
            if box is not None and r:
                from PySide6.QtCore import QRectF
                self.assertFalse(box.intersects(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)),
                                 where)
        if hasattr(drawing, "inside"):   # a wreath: nothing reaches the content inside
            for c, r, kind in drawing.ornaments:
                d = math.hypot(c.x() - drawing.centre.x(), c.y() - drawing.centre.y())
                self.assertGreaterEqual(d - r, drawing.inside - 0.5, (name, kind))

    def test_no_gap_between_any_decoration_and_its_window(self):
        """1.0.0.49 (the maintainer's rule for every garland and wreath): the pine covers the
        window's or wheel's edge itself, along the top and both sides of every popup with a
        garland, all round the minimised circle and the regex wheel; and never reaches the
        content."""
        import math
        from PySide6.QtCore import QRect
        from windhover.ui import festive
        app = self._app()
        app.window.show()
        windows = [app.price_window_widget(), app.exchange_window_widget(), app.window]
        from tools import readme_screens as rs
        windows.insert(1, rs.compare_window(self.qt, "yule"))
        for window in windows:
            window.show()
            self.qt.processEvents()
            g = app.festive.garland(window)
            g.follow()
            img = g.grab().toImage()
            dpr = img.devicePixelRatio()
            side, top = g.offset
            w, h = window.width(), window.height()
            thick = g.thickness(w)

            def alpha(x, y):   # 0 past the garland's own picture (Qt says opaque black there)
                x, y = math.floor(x * dpr), math.floor(y * dpr)
                if not (0 <= x < img.width() and 0 <= y < img.height()):
                    return 0
                return img.pixelColor(x, y).alpha()
            name = type(window).__name__
            tail_end = top + max(thick * 1.8, h * 0.6)
            ys = [y for y in range(round(top + thick), round(tail_end - thick * 0.5), 3)]
            for x_edge, out in ((side, -1), (side + w, 1)):        # both sides, on the edge
                gaps = [y for y in ys if alpha(x_edge + out * 1, y) < 150]
                self.assertEqual(gaps, [], (name, out))
            gaps = [x for x in range(round(side + thick), round(side + w - thick), 3)
                    if alpha(x, top - 1) < 150]                    # the top edge
            self.assertEqual(gaps, [], (name, "top"))
            for drawing in [d for _pm, d in g.pictures._base.values()]:
                self._ornaments_nest(drawing, name)
            # the content: no pine over any control below the swag
            left, right = g.margins()
            for child in window.findChildren(type(window).__mro__[-3]):
                if (child.isWindow() or not child.isVisible()
                        or child.width() >= w - 1):
                    continue
                at = child.mapTo(window, child.rect().topLeft())
                box = QRect(at, child.size()).translated(side, top)
                y0 = max(box.top(), round(top + thick * 0.5) + 1)
                for y in range(y0, box.bottom(), 4):
                    for x in (box.left(), box.right()):
                        self.assertLess(alpha(x, y), 60, (name, type(child).__name__, x, y))
        # the minimised circle: the wreath covers its edge all round
        app.window.set_collapsed(True)
        self.qt.processEvents()
        wreath = self._wreath(app, app.window)
        img = wreath.grab().toImage()
        dpr = img.devicePixelRatio()
        c = img.width() / 2 / dpr
        _centre, edge, _clip = app.window.wreath_circle()
        for drawing in [d for _pm, d in wreath.pictures._base.values()]:
            self._ornaments_nest(drawing, "minimised circle")
        gaps = []
        for i in range(0, 360, 4):
            a = math.radians(i)
            x, y = c + (edge + 1) * math.sin(a), c - (edge + 1) * math.cos(a)
            if img.pixelColor(math.floor(x * dpr), math.floor(y * dpr)).alpha() < 150:
                gaps.append(i)
        self.assertEqual(gaps, [])
        # the regex wheel: its rim covered all round (the bare rim is the dark background)
        picker = self._open_wheel(app)
        picker.hover = None
        dressed = picker.grab().toImage()
        decoration = picker.decoration
        picker.decoration = type("Bare", (), {"pad": staticmethod(decoration.pad),
                                              "paint": staticmethod(lambda *a: None)})()
        bare = picker.grab().toImage()
        picker.decoration = decoration
        dpr = dressed.devicePixelRatio()
        c = picker.width() / 2
        _c, edge, clip = picker.wreath_circle()
        gaps = []
        for i in range(0, 360, 2):
            a = math.radians(i)
            for r in ((clip + edge) / 2, edge + 1):
                x, y = math.floor((c + r * math.sin(a)) * dpr), math.floor((c - r * math.cos(a)) * dpr)
                if dressed.pixelColor(x, y) == bare.pixelColor(x, y) \
                        or dressed.pixelColor(x, y).alpha() < 200:
                    gaps.append((i, r))
        self.assertLessEqual(len(gaps), 4, gaps)   # a light's or berry's highlight may match
        self.assertIsInstance(decoration, festive.WheelWreath)
        for drawing in [d for _pm, d in decoration.pictures._base.values()]:
            self._ornaments_nest(drawing, "regex wheel")

    def test_a_wreaths_lights_twinkle_only_over_the_game_in_town(self):
        from tests.test_hotkeys import GAME
        app = self._app()
        app.window.show()
        app.window.set_collapsed(True)
        self.qt.processEvents()
        wreath = self._wreath(app, app.window)
        self.assertTrue(wreath.isVisible())
        self.assertFalse(app.festive.running()["twinkle"])         # alone, off the game: still
        self.assertFalse(wreath.moves())
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        app.set_festive_option("festive_twinkle_ingame", True)
        app.festive.set_quiet_area(True)
        self.assertTrue(app.festive.running()["twinkle"])
        self.assertTrue(wreath.moves())
        app.festive.set_quiet_area(False)                          # a map: static
        self.assertFalse(wreath.moves())

    def test_the_main_window_has_big_swags_above_the_page_titles(self):
        from PySide6.QtCore import Qt
        from windhover.ui import festive
        app = self._app()
        app.open_main_window()
        self.qt.processEvents()
        w = app.main_window
        header = app.festive.headers[0]
        self.assertTrue(header.isVisible())
        self.assertEqual(header.height(), festive.HEADER_BAND)
        self.assertEqual(w.garland_room.height(), festive.HEADER_ROOM)   # the header is taller
        self.assertTrue(header.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        room = w.garland_room
        self.assertEqual(header.geometry().topLeft(), room.mapTo(w, room.rect().topLeft()))
        picture = festive.header_garland(header.width())
        self.assertIn(len(picture.paths), (3, 4))                      # 3 or 4 swags
        self.assertEqual(len(picture.ties), len(picture.paths) + 1)    # tied at each high point
        self.assertEqual({kind for *_r, kind in picture.ties}, {"bow", "cluster"})
        self.assertTrue(picture.hangers)
        sag = festive.SAG
        self.assertTrue(40 <= sag <= 60)
        lowest = festive.TIE_Y + sag + festive.HEADER_THICK / 2
        for name, page in (("Session", w.session_page), ("Runs", w.runs_page)):
            page_title = page.header.title
            w.show_page(name)
            self.qt.processEvents()
            top = page_title.mapTo(w, page_title.rect().topLeft()).y()
            self.assertGreater(top, header.geometry().top() + lowest)   # the title stays clear
        self.assertFalse(w.session_page.header.holly.isHidden())      # holly beside it
        app.set_theme("main", "gold")
        self.qt.processEvents()
        self.assertFalse(header.isVisible())
        self.assertEqual(w.garland_room.height(), 0)
        self.assertTrue(w.session_page.header.holly.isHidden())

    def test_the_session_tiles_are_four_presents_and_the_sidebar_is_dressed(self):
        from windhover.ui import nav
        app = self._app()
        app.open_main_window()
        w = app.main_window
        self.assertEqual([tile.gift for tile in w.session_page.tiles[:4]], [0, 1, 2, 3])
        self.assertTrue(all(isinstance(b, nav.NavButton) for b in w.nav.buttons()))
        self.assertEqual(w._nav.drift, nav.DRIFT)
        w.grab()   # paints the tag, the fur, the drift, the caps and the ribbons
        app.set_festive_option("festive_decorations", False)
        self.qt.processEvents()
        self.assertEqual(w._nav.drift, 0)   # the version line back at the foot
        w.grab()

    def test_snow_has_three_depths_in_one_soft_style(self):
        from windhover.ui import festive, themes
        self.assertEqual(len(festive.KINDS), 3)
        far, middle, near = festive.KINDS   # (count, radius, speed, sway, opacity)
        for i in (1, 2, 4):   # far: smaller, slower, fainter
            self.assertLess(far[i], middle[i])
            self.assertLess(middle[i], near[i])
        self.assertGreater(festive.FLAKES, 25)
        t = themes.THEMES["yule"]
        a = festive.flake_sprite(t, 2, 1.0).toImage()
        b = festive.flake_sprite(t, 2, 1.0, 2, 0).toImage()   # half a pixel to the right
        self.assertNotEqual(a, b)                              # sub-pixel steps, not jumps
        self.assertEqual(festive.SNOW_MS, 33)                  # about 30 frames a second
        for kind in range(3):   # snug: nothing cut at the edge, no wide empty margin to repaint
            for dpr in (1.0, 2.0):
                img = festive.flake_sprite(t, kind, dpr, 3, 3).toImage()
                side = img.width()
                self.assertEqual(side, festive.sprite_side(kind, dpr))
                lit = [(x, y) for y in range(side) for x in range(side)
                       if img.pixelColor(x, y).alpha() > 8]
                xs, ys = [x for x, _ in lit], [y for _, y in lit]
                self.assertGreater(min(xs + ys), 0, (kind, dpr))
                self.assertLess(max(xs + ys), side - 1, (kind, dpr))
                self.assertLessEqual(min(xs + ys), 4 * dpr, (kind, dpr))
                self.assertGreaterEqual(max(xs + ys), side - 1 - 4 * dpr, (kind, dpr))

    def test_no_garland_in_other_themes_or_with_the_decorations_off(self):
        app = self._app(ingame="gold")
        _window, garland = self._price(app)
        self.assertFalse(garland.isVisible())
        app.set_theme("ingame", "yule")
        self.qt.processEvents()
        self.assertTrue(garland.isVisible())
        app.set_festive_option("festive_decorations", False)
        self.qt.processEvents()
        self.assertFalse(garland.isVisible())
        self.assertFalse(app.window.window_theme.festive)   # re-applied to every window
        self.assertFalse(self.saved().festive_decorations)
        app.set_festive_option("festive_decorations", True)
        self.qt.processEvents()
        self.assertTrue(garland.isVisible())
        self.assertTrue(app.window.window_theme.festive)

    def test_the_exchange_and_comparison_windows_have_garlands(self):
        app = self._app()
        exchange = app.exchange_window_widget()
        compare = app.compare_window_widget()
        for window in (exchange, compare):
            self.assertIn(window, [g.popup for g in app.festive.garlands])

    def test_twinkling_is_on_by_default_and_stops_over_the_game(self):
        from tests.test_hotkeys import GAME, OTHER
        app = self._app()
        self._price(app)
        self.assertTrue(app.festive.running()["twinkle"])         # on by default (round 3)
        app.set_festive_option("festive_twinkle", True)
        self.assertTrue(app.festive.running()["twinkle"])
        self.backend.window = GAME                                 # PoE2 comes to the front
        app.hotkeys.manager.update_focus()
        self.assertFalse(app.festive.running()["twinkle"])        # stopped, not idle
        self.assertIsNotNone(app.festive.twinkle_timer)
        self.backend.window = OTHER
        app.hotkeys.manager.update_focus()
        self.assertTrue(app.festive.running()["twinkle"])
        app.price_window.hide()
        self.qt.processEvents()
        self.assertTrue(app.festive.running()["twinkle"])         # the overlay's garland
        app.window.hide()
        self.qt.processEvents()
        self.assertFalse(app.festive.running()["twinkle"])        # no garland shown
        self.assertTrue(self.saved().festive_twinkle)

    def test_twinkling_steps_three_phases(self):
        app = self._app(festive_twinkle=True)
        _window, garland = self._price(app)
        phases = []
        for _ in range(3):
            app.festive._twinkle_tick()
            phases.append(app.festive.phase)
        self.assertEqual(sorted(phases), [0, 1, 2])

    def test_snowfall_on_in_yule_only_while_the_window_is_shown(self):
        from PySide6.QtCore import QPoint, QRect, Qt
        from tests.test_hotkeys import GAME, OTHER
        app = self._app()
        app.open_main_window()
        self.qt.processEvents()
        layer = app.festive.snow_layers[0]
        self.assertTrue(layer.isVisible())
        self.assertTrue(app.festive.running()["snow"])            # on by default in Yule
        # its own transparent layer over the window: a window owned by it, click-through
        self.assertTrue(layer.isWindow())
        self.assertIs(layer.parentWidget(), app.main_window)
        flags = layer.windowFlags()
        for flag in (Qt.WindowType.WindowTransparentForInput,
                     Qt.WindowType.WindowDoesNotAcceptFocus, Qt.WindowType.Tool):
            self.assertTrue(flags & flag, flag)
        self.assertFalse(flags & Qt.WindowType.WindowStaysOnTopHint)   # never above others
        self.assertTrue(layer.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        w = app.main_window
        layer.step(0.0)
        self.assertEqual(layer.geometry(), QRect(w.mapToGlobal(QPoint(0, 0)), w.size()))
        before = [list(f[:2]) for f in layer.flakes]
        layer.step(1.0)
        self.assertNotEqual(before, [list(f[:2]) for f in layer.flakes])
        for flake in layer.flakes:   # past the bottom: in again at the top
            flake[1] = layer.height() + 50
        layer.step(0.01)
        self.assertTrue(all(f[1] < 0 for f in layer.flakes))
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        self.assertFalse(app.festive.running()["snow"])           # PoE2 in front: stopped
        self.backend.window = OTHER
        app.hotkeys.manager.update_focus()
        self.assertTrue(app.festive.running()["snow"])
        app.main_window.showMinimized()
        self.qt.processEvents()
        self.assertFalse(app.festive.running()["snow"])           # minimised: stopped
        app.main_window.showNormal()
        self.qt.processEvents()
        self.assertTrue(app.festive.running()["snow"])
        app.main_window.hide()
        self.qt.processEvents()
        self.assertFalse(app.festive.running()["snow"])           # hidden: stopped
        app.main_window.show()
        self.qt.processEvents()
        app.set_theme("main", "gold")
        self.qt.processEvents()
        self.assertFalse(app.festive.running()["snow"])           # only in a festive theme
        self.assertFalse(layer.isVisible())

    def test_snow_falls_on_every_page(self):
        app = self._app()
        app.open_main_window()
        layer = app.festive.snow_layers[0]
        for name, _icon, _page in app.main_window.pages:
            app.main_window.show_page(name)
            self.qt.processEvents()
            self.assertTrue(app.festive.running()["snow"], name)
            self.assertTrue(layer.isVisible(), name)

    def test_a_frame_repaints_only_the_flakes_squares(self):
        app = self._app()
        app.open_main_window()
        self.qt.processEvents()
        layer = app.festive.snow_layers[0]
        layer.step(0.033)
        self.qt.processEvents()
        painted = []
        from PySide6.QtCore import QRect
        layer.update = lambda *args: painted.append(QRect(*args) if len(args) == 4 else args[0])
        layer.step(0.033)
        self.assertTrue(painted)
        self.assertLessEqual(len(painted), len(layer.flakes))   # only flakes that moved
        for rect in painted:
            self.assertLess(rect.width() * rect.height(), 40 * 40)   # a flake's square, never
            self.assertLess(rect.width(), layer.width() / 4)         # the whole layer
        del layer.update

    def test_the_once_a_second_look_stops_the_snow_without_the_hotkeys(self):
        from windhover.ui import festive
        app = self._app(festive_snow=True)
        app.open_main_window()
        self.qt.processEvents()
        self.assertTrue(app.festive.running()["snow"])
        app.festive.probe = lambda: True    # the game came to the front, no hotkey poll
        for _ in range(math.ceil(festive.PROBE_SECONDS * 1000 / festive.SNOW_MS)):
            app.festive._snow_tick()
        self.assertFalse(app.festive.running()["snow"])
        app.festive.probe = lambda: False
        app.festive.window_activated()     # one of our windows took the focus
        self.assertTrue(app.festive.running()["snow"])

    def test_quit_stops_every_timer(self):
        app = self._app(festive_snow=True, festive_twinkle=True)
        app.open_main_window()
        self._price(app)
        self.assertEqual(app.festive.running(), {"snow": True, "twinkle": True, "motion": False})
        app.festive.stop()
        self.assertEqual(app.festive.running(), {"snow": False, "twinkle": False, "motion": False})

    def test_settings_switches_apply_at_once(self):
        app = self._app()
        app.open_main_window()
        w = app.main_window
        w.show_page("Settings")
        page = w.current_page()
        boxes = page.festive_boxes
        self.assertEqual({n: b.isChecked() for n, b in boxes.items()},
                         {"festive_decorations": True, "festive_snow": True,
                          "festive_twinkle": True, "festive_twinkle_ingame": False})
        boxes["festive_snow"].setChecked(False)
        self.qt.processEvents()
        self.assertFalse(app.festive.running()["snow"])
        self.assertFalse(self.saved().festive_snow)
        boxes["festive_snow"].setChecked(True)
        self.qt.processEvents()
        self.assertTrue(app.festive.running()["snow"])
        self.assertTrue(self.saved().festive_snow)
        boxes["festive_decorations"].setChecked(False)
        self.qt.processEvents()
        self.assertFalse(app.festive.running()["snow"])
        self.assertFalse(w.window_theme.festive)

    def test_twinkling_also_moves_the_sidebar_lights(self):
        app = self._app(festive_twinkle=True)
        app.open_main_window()
        self.qt.processEvents()
        nav = app.main_window._nav
        self.assertTrue(nav._light_places())
        app.festive._twinkle_tick()
        self.assertEqual(nav._lights, (app.festive.phase, True))
        app.set_festive_option("festive_twinkle", False)
        self.assertEqual(nav._lights[1], False)                  # every light lit again

    def test_presents_candy_canes_and_quiet_chips(self):
        from windhover.ui import price_window, styles, themes
        yule, gold = themes.THEMES["yule"], themes.THEMES["gold"]
        self.assertTrue(price_window.EstimatePanel.present(yule))
        self.assertFalse(price_window.EstimatePanel.present(gold))
        self.assertTrue(styles.CANDY_TILE.is_file())
        self.assertTrue(styles.CANDY_TILE.with_name("candy-stripe@2x.png").is_file())
        self.assertIn("candy-stripe", styles.main_qss(yule))
        self.assertNotIn("candy-stripe", styles.main_qss(gold))
        # a chosen chip's border: gold in Yule (red read as an error), the accent elsewhere
        self.assertNotEqual(yule.ring, yule.accent)
        self.assertGreaterEqual(themes.contrast(yule.ring_dim, yule.surface), 3.0)
        for key in ("gold", "blue", "violet"):
            t = themes.THEMES[key]
            self.assertEqual((t.ring, t.ring_dim), (t.accent, t.accent_dim))
        app = self._app()
        window, _garland = self._price(app)
        panel = window.findChild(price_window.EstimatePanel)
        if panel is not None:
            self.assertEqual(panel.layout().contentsMargins().left(),
                             14 + price_window.PRESENT_ROOM)

    def test_the_tray_menu_follows_the_main_theme(self):
        from windhover.ui import themes
        app = self._app()
        self.assertIn(themes.THEMES["yule"].raised, app.tray.menu.styleSheet())
        app.set_theme("main", "blue")
        self.assertIn(themes.THEMES["blue"].raised, app.tray.menu.styleSheet())

    def test_the_focus_callback(self):
        from tests.test_hotkeys import GAME, OTHER
        app = self.make_app()
        seen = []
        app.hotkeys.manager.on_focus = seen.append
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        app.hotkeys.manager.update_focus()        # no change: not told again
        self.backend.window = OTHER
        app.hotkeys.manager.update_focus()
        self.assertEqual(seen, [True, False])


    def test_over_the_game_only_in_town_or_hideout_and_only_when_opted_in(self):
        from unittest import mock
        from windhover.logparser.areas import AreaCategory
        from windhover.tracker.tracker import Tracker
        from tests.test_hotkeys import GAME
        app = self._app()
        app.open_main_window()
        self._price(app)
        nav = app.main_window._nav
        self.backend.window = GAME                                 # PoE2 in front
        app.hotkeys.manager.update_focus()
        self.assertFalse(app.festive.running()["twinkle"])        # not opted in
        app.festive.set_quiet_area(True)
        self.assertFalse(app.festive.running()["twinkle"])        # still not: the setting
        app.set_festive_option("festive_twinkle_ingame", True)
        self.assertTrue(app.festive.running()["twinkle"])         # town or hideout: on
        self.assertFalse(app.festive.main_twinkling())            # the main window stays still
        self.assertFalse(nav._lights[1])
        self.assertFalse(app.festive.running()["snow"])           # never snow over the game
        for where, on in ((AreaCategory.MAP, False), (AreaCategory.HIDEOUT, True),
                          (AreaCategory.BOSS, False), (AreaCategory.TOWN, True),
                          (AreaCategory.CAMPAIGN, False)):
            with mock.patch.object(Tracker, "location_category",
                                   new_callable=mock.PropertyMock, return_value=where):
                app.refresh()   # the log poll: switched at once
            self.assertEqual(app.festive.running()["twinkle"], on, where)
        app.set_festive_option("festive_twinkle_ingame", False)
        app.festive.set_quiet_area(True)
        self.assertFalse(app.festive.running()["twinkle"])        # opted out: static

    def test_a_twinkle_step_repaints_only_the_bulbs(self):
        app = self._app()
        window, garland = self._price(app)
        garland.repaint()
        self.qt.processEvents()
        regions = []
        garland.update = lambda *args: regions.append(args)
        garland.update_lights()
        del garland.update
        self.assertEqual(len(regions), 1)
        region = regions[0][0]
        lit = sum(r.width() * r.height() for r in region)
        self.assertGreater(lit, 0)
        self.assertLess(lit, garland.width() * garland.height() * 0.5)

    def test_the_velvet_keeps_the_menu_text_readable(self):
        from windhover.ui import nav, themes
        from windhover.ui.themes import contrast
        t = themes.THEMES["yule"]
        top = themes.mix(t.nav_bg, "#ffffff", nav.VELVET_TOP + nav.VELVET_HIGHLIGHT)
        for name in ("text", "muted", "logo"):   # the name and the menu, at its lightest
            self.assertGreaterEqual(contrast(getattr(t, name), top), 4.5, name)
        # the version line (help) sits at the foot, where the velvet only gets darker
        self.assertGreaterEqual(contrast(t.help, t.nav_bg), 4.5)

    def test_the_minimised_overlay_wears_the_hat_only_in_yule(self):
        from unittest import mock
        from windhover.ui import app_icon
        for theme, want in (("yule", True), ("gold", False)):
            app = self._app(main=theme, ingame=theme)
            ring = app.window._mini
            ring.setText("")
            with mock.patch.object(app_icon, "draw_hat") as hat:
                ring.grab()
            self.assertEqual(hat.called, want, theme)
            ring.setText("3:41")                                   # a timer: the time, no hat
            with mock.patch.object(app_icon, "draw_hat") as hat:
                ring.grab()
            self.assertFalse(hat.called)
            app.quit()

    def test_the_logo_grows_upward_for_its_hat(self):
        from windhover.ui import app_icon, kit, themes
        from PySide6.QtGui import QColor
        mark = kit.AppMark(32)
        mark.apply_theme(themes.THEMES["yule"])
        self.assertEqual(mark.height(), 32 + math.ceil(32 * app_icon.HAT_ROOM))
        mark.apply_theme(themes.THEMES["gold"])
        self.assertEqual(mark.height(), 32)
        hat = (themes.YULE.accent, themes.YULE.text)
        for px in (16, 20, 24):                       # a hand-drawn hat on the crisp marks
            worn = app_icon.icon_image(px, "#e0b34f", hat)
            plain = app_icon.icon_image(px, "#e0b34f")
            rows = len(app_icon.HAT_PIXELS[px])
            self.assertTrue(all(len(row) == px for row in app_icon.HAT_PIXELS[px]))
            for y in range(px):
                for x in range(px):
                    c = worn.pixelColor(x, y)
                    self.assertIn(c.alpha(), (0, 255), (px, x, y))   # no anti-aliasing
                    if y >= rows:                                     # the rest as it was
                        self.assertEqual(c.rgba(), plain.pixelColor(x, y).rgba(), (px, x, y))
            colours = {worn.pixelColor(x, y).name() for y in range(rows) for x in range(px)
                       if worn.pixelColor(x, y).alpha()}
            self.assertTrue({QColor(hat[0]).name(), QColor(hat[1]).name(),
                             QColor(app_icon.MARK_INK).name()} <= colours, px)
            grid = app_icon.HAT_PIXELS[px]
            for y, row in enumerate(grid):   # white always edged in ink or red, never bare
                for x, ch in enumerate(row):
                    if ch == "W":
                        near = {grid[y + dy][x + dx] if 0 <= y + dy < rows and 0 <= x + dx < px
                                else "edge" for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
                        self.assertNotIn(".", near, (px, x, y))
                        self.assertNotIn("#", near, (px, x, y))
        big = app_icon.icon_image(32, "#e0b34f", hat)
        reds = sum(1 for x in range(32) for y in range(10)
                   if QColor.fromRgba(big.pixel(x, y)).red() > 150
                   and QColor.fromRgba(big.pixel(x, y)).green() < 110)
        self.assertGreater(reds, 6)                   # from 32 px it wears the hat


if __name__ == "__main__":
    unittest.main()
