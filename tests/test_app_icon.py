"""The app's logo (v0.40.0, docs/ui.md "Logo"): the file for each size, the .ico, the shades on
light and dark taskbars, and where the app shows it (tray, taskbar, menus, About, overlay)."""
import struct
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import UiTestCase   # skipped without PySide6

ROOT = tests.FIXTURES.parents[1]


def opaque_colours(img, min_alpha=255) -> set[str]:
    """The colours of the solid pixels of an image (edge pixels round differently)."""
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    found = set()
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() >= min_alpha:
                found.add(c.name())
    return found


def drawn(widget):
    """The widget's own painting on transparent (without its parent's background)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QRegion
    from PySide6.QtWidgets import QWidget
    img = QImage(widget.size(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    widget.render(img, QPoint(), QRegion(), QWidget.RenderFlag(0))
    return img


def alpha_mask(img) -> list[int]:
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    return [img.pixelColor(x, y).alpha() for y in range(img.height()) for x in range(img.width())]


class LogoFileTests(UiTestCase):
    def test_each_size_uses_its_own_file(self):
        from windhover.ui import app_icon as a
        self.assertEqual([a.variant(n) for n in (16, 19, 20, 24, 31, 32, 48, 256)],
                         [a.PIXEL16, a.PIXEL16, a.HEAD, a.HEAD, a.HEAD, a.FULL, a.FULL, a.FULL])
        for name in (a.FULL, a.HEAD, a.PIXEL16):
            self.assertTrue((a.ASSETS / name).is_file(), name)

    def test_16_px_is_the_pixel_drawing_exactly(self):
        from PySide6.QtGui import QImage
        from windhover.ui import app_icon as a
        drawing = QImage(str(a.ASSETS / a.PIXEL16))
        self.assertEqual((drawing.width(), drawing.height()), (16, 16))
        self.assertEqual(alpha_mask(a.image(16, "#5aa9ff")), alpha_mask(drawing))

    def test_svg_sizes_match_their_file(self):
        from PySide6.QtCore import QByteArray, QRectF, Qt
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
        from windhover.ui import app_icon as a
        for n, name in ((20, a.HEAD), (24, a.HEAD), (32, a.FULL), (64, a.FULL)):
            ref = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
            ref.fill(Qt.GlobalColor.transparent)
            p = QPainter(ref)
            QSvgRenderer(QByteArray((a.ASSETS / name).read_bytes())).render(p, QRectF(0, 0, n, n))
            p.end()
            self.assertEqual(alpha_mask(a.image(n, "#b49cf2")), alpha_mask(ref), n)

    def test_every_icon_size_is_drawn_in_one_colour(self):
        from windhover.ui import app_icon as a
        for n in a.ICON_SIZES:
            img = a.image(n, "#5aa9ff")
            self.assertEqual((img.width(), img.height()), (n, n))
            self.assertEqual(opaque_colours(img), {"#5aa9ff"}, n)
            share = sum(1 for v in alpha_mask(img) if v > 128) / (n * n)
            self.assertTrue(0.2 < share < 0.75, (n, share))   # a logo, not empty, not a block

    def test_ico_has_every_size_and_matches_the_logo(self):
        from PySide6.QtGui import QImageReader
        from windhover.ui import app_icon as a
        self.assertEqual(a.ICO_SIZES, (16, 20, 24, 32, 40, 48, 64, 128, 256))   # v0.79.25
        data = a.ICO_FILE.read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual((reserved, kind, count), (0, 1, len(a.ICO_SIZES)))
        sizes = [struct.unpack_from("<B", data, 6 + 16 * i)[0] or 256 for i in range(count)]
        self.assertEqual(sizes, list(a.ICO_SIZES))
        reader = QImageReader(str(a.ICO_FILE))
        self.assertEqual(reader.imageCount(), count)
        for i, n in enumerate(a.ICO_SIZES):
            reader.jumpToImage(i)
            img = reader.read()
            self.assertEqual(img.width(), n, reader.errorString())
            want = alpha_mask(a.icon_image(n, a.ICO_COLOUR))
            got = alpha_mask(img)
            self.assertLessEqual(max(abs(g - w) for g, w in zip(got, want)), 2,
                                 f"{n} px differs: run tools/logo/make_ico.py")

    def test_the_app_icon_has_every_size_windows_asks_for(self):
        """Tray and title bar 16-32 px, taskbar 24-48 px at 100-200 % (v0.79.25): each drawn,
        so none is scaled by Windows."""
        from windhover.ui import app_icon as a
        for n in (16, 20, 24, 28, 32, 30, 36, 40, 42, 48, 64, 128, 256):
            self.assertIn(n, a.ICON_SIZES)
        self.assertTrue(set(a.ICO_SIZES) <= set(a.ICON_SIZES))
        icon = a.icon("#d6b275")
        self.assertEqual(sorted(s.width() for s in icon.availableSizes()), sorted(a.ICON_SIZES))

    def test_small_marks_are_the_hand_drawn_grids_pixel_for_pixel(self):
        """16, 20 and 24 px (v0.79.26, the user's choice): the diamond with one eye, set on
        the pixel grid with a 1 px dark outline; nothing soft, nothing scaled."""
        import importlib.util
        from PySide6.QtGui import QImage
        from windhover.ui import app_icon as a
        spec = importlib.util.spec_from_file_location(
            "small_marks", ROOT / "tools" / "logo" / "small_marks.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        self.assertEqual(tuple(tool.DIAMOND), a.MARK_SIZES)
        self.assertEqual((tool.GOLD, tool.INK), (a.ICO_COLOUR, a.MARK_INK))
        for n in a.MARK_SIZES:
            with self.subTest(n):
                img = QImage(str(a.ASSETS / a.mark_name(n))).convertToFormat(
                    QImage.Format.Format_ARGB32)
                self.assertEqual((img.width(), img.height()), (n, n))
                want = tool.outline(tool.grid(n))
                for y in range(n):
                    got = ""
                    for x in range(n):
                        c = img.pixelColor(x, y)
                        self.assertIn(c.alpha(), (0, 255))           # crisp: no soft edges
                        got += ("." if c.alpha() == 0 else "#" if c.name() == a.ICO_COLOUR
                                else "o" if c.name() == a.MARK_INK else "?")
                    self.assertEqual(got, want[y], (n, y))
                rows = tool.grid(n)
                self.assertNotEqual(rows, [r[::-1] for r in rows])  # the eye: one, off centre

    def test_windows_icons_use_the_marks_at_16_20_24_and_the_logo_above(self):
        from windhover.ui import app_icon as a
        for n in a.MARK_SIZES:
            img = a.icon_image(n, "#5aa9ff")
            self.assertEqual(opaque_colours(img), {"#5aa9ff", a.MARK_INK}, n)
            self.assertEqual(set(alpha_mask(img)), {0, 255}, n)
        for n in (28, 30, 32, 40, 48, 256):
            self.assertIs(a.icon_image(n, "#5aa9ff"), a.image(n, "#5aa9ff"))
            self.assertNotIn(a.MARK_INK, opaque_colours(a.icon_image(n, "#5aa9ff")))   # no outline
        pm = a.icon("#5aa9ff").pixmap(16, 16).toImage()
        self.assertEqual(alpha_mask(pm), alpha_mask(a.icon_image(16, "#5aa9ff")))

    def pictures(self, ico: bytes) -> dict:
        """{size: its pixels as Qt draws them} of an .ico as app_icon.ico_bytes makes it."""
        import struct
        from PySide6.QtGui import QImage
        from windhover.ui import app_icon as a
        found = {}
        for i in range(struct.unpack_from("<H", ico, 4)[0]):
            n, length, offset = struct.unpack_from("<B7xII", ico, 6 + 16 * i)
            data = ico[offset:offset + length]
            if n == 0:   # 256 px: a PNG
                n, img = 256, QImage.fromData(data)
            else:        # a header of 40 bytes, the rows bottom-up, the mask
                rows = [data[40 + y * n * 4:40 + (y + 1) * n * 4] for y in reversed(range(n))]
                img = QImage(b"".join(rows), n, n, QImage.Format.Format_ARGB32).copy()
                self.assertEqual(a._dib(img), data, n)   # its header and mask fit its pixels
            self.assertEqual((img.width(), img.height()), (n, n))
            img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            found[n] = bytes(img.constBits())
        return found

    def test_ico_is_up_to_date(self):
        """The same pictures at every size. Not the same bytes: Qt rounds a few edge pixels by
        one step differently from one kind of processor to another, so one step is allowed."""
        from windhover.ui import app_icon as a
        old = "the .ico is older than the logo files: run tools/logo/make_ico.py"
        kept, made = self.pictures(a.ICO_FILE.read_bytes()), self.pictures(a.ico_bytes())
        self.assertEqual(sorted(kept), sorted(made), old)
        for n in made:
            step = max(abs(x - y) for x, y in zip(kept[n], made[n], strict=True))
            self.assertLessEqual(step, 1, f"{n} px: {old}")

    def test_ico_file_is_named_after_the_app(self):
        from windhover import APP_NAME
        from windhover.ui import app_icon as a
        self.assertEqual(a.ICO_FILE.name, APP_NAME.lower().replace(" ", "") + ".ico")

    def test_the_scripts_that_make_the_files_are_kept(self):
        for name in ("geom.py", "logos_b.py", "logos_gem.py", "final.py", "svg_clean.py",
                     "sheet_final.py", "make_ico.py", "offscreen.json"):
            self.assertTrue((ROOT / "tools" / "logo" / name).is_file(), name)


class ShadeTests(UiTestCase):
    DARK_TASKBARS = ("#202020", "#1c1c1c", "#2b2b2b")
    LIGHT_TASKBARS = ("#eeeeee", "#f3f3f3", "#e3e3e3")

    def test_accent_on_dark_and_ink_on_light_taskbars_are_readable(self):
        from windhover.ui import app_icon, themes
        for t in themes.THEMES.values():
            for bg in self.DARK_TASKBARS:
                c = app_icon.taskbar_colour(t, light=False)
                self.assertEqual(c, t.logo or t.accent)
                self.assertGreaterEqual(themes.contrast(c, bg), 3.0, (t.key, bg))
            for bg in self.LIGHT_TASKBARS:
                c = app_icon.taskbar_colour(t, light=True)
                self.assertEqual(c, t.logo_ink)
                self.assertGreaterEqual(themes.contrast(c, bg), 3.0, (t.key, bg))

    def test_inks_are_the_logo_works_darker_shades(self):
        from windhover.ui import themes
        self.assertEqual({k: t.logo_ink for k, t in themes.THEMES.items()},
                         {"gold": "#8a6526", "blue": "#1f68c4", "violet": "#6a4cc6",
                          "yule": "#8a1f2e", "cyberpunk": "#00707a"})

    def test_taskbar_shade_is_read_without_failing(self):
        from windhover.ui import app_icon
        self.assertIn(app_icon.taskbar_is_light(), (True, False))


class AppIconTests(UiTestCase):
    def icon_colours(self, icon, size=24):
        """The colours of the logo itself (the small marks' dark outline left out)."""
        from windhover.ui.app_icon import MARK_INK
        return opaque_colours(icon.pixmap(size, size).toImage()) - {MARK_INK}

    def test_tray_and_window_icon_follow_main_theme_and_taskbar(self):
        from windhover.ui import themes
        app = self.make_app()
        light = [False]
        app.taskbar_light = lambda: light[0]
        app.app_icon_shade = None
        app.refresh_app_icon()
        main = themes.get(app.settings.theme_main)
        self.assertEqual(self.icon_colours(app.tray.icon.icon()), {main.accent})
        self.assertEqual(self.icon_colours(self.qt.windowIcon()), {main.accent})
        light[0] = True                      # Windows switched to a light taskbar
        app.tray.menu_opening.emit()         # checked again when the tray menu opens
        self.assertEqual(self.icon_colours(app.tray.icon.icon()), {main.logo_ink})
        self.assertEqual(self.icon_colours(self.qt.windowIcon(), 48), {main.logo_ink})
        app.set_theme("main", "gold")
        self.assertEqual(self.icon_colours(app.tray.icon.icon()), {themes.GOLD.logo_ink})
        light[0] = False
        app.open_main_window()               # and when the main window opens
        self.assertEqual(self.icon_colours(app.tray.icon.icon(), 16), {themes.GOLD.accent})
        app.set_theme("ingame", "blue")      # the in-game theme leaves the tray alone
        self.assertEqual(self.icon_colours(app.tray.icon.icon()), {themes.GOLD.accent})

    def test_icon_is_set_again_only_when_its_shade_changed(self):
        app = self.make_app()
        calls = []
        app.taskbar_light = lambda: False
        app.app_icon_shade = None
        app.refresh_app_icon()
        app.tray.set_icon = lambda icon: calls.append(icon)
        app.refresh_app_icon()
        app.tray.menu_opening.emit()
        self.assertEqual(calls, [])

    def test_tray_tooltip_is_the_name(self):
        from windhover import APP_NAME
        app = self.make_app()
        self.assertTrue(app.tray.icon.toolTip().startswith(APP_NAME))

    def test_app_user_model_id_is_the_plain_name(self):
        from windhover import APP_NAME
        from windhover.ui import app_icon
        aumid = app_icon.app_user_model_id()
        self.assertEqual(aumid, APP_NAME.replace(" ", ""))
        self.assertRegex(aumid, r"^[A-Za-z0-9.]{1,128}$")   # Windows: no spaces, 128 at most

    def test_app_sets_its_id_before_any_window(self):
        import inspect
        from windhover.ui import app
        src = inspect.getsource(app.main)
        self.assertLess(src.index("set_app_user_model_id()"), src.index("QApplication("))


class MarkTests(UiTestCase):
    def test_menus_and_about_show_the_logo_in_the_themes_accent(self):
        from windhover.ui import kit, themes
        app = self.make_app()
        app.open_main_window()
        w = app.main_window
        for key in ("gold", "blue", "violet"):
            w.set_theme(key)
            self.qt.processEvents()
            t = themes.get(key)
            marks = [m for m in w.findChildren(kit.AppMark) if m.isVisible()]
            self.assertTrue(marks, key)
            for m in marks:
                self.assertEqual(opaque_colours(drawn(m)), {t.accent}, key)

    def test_overlay_ring_shows_the_logo_without_a_run(self):
        from PySide6.QtGui import QImage
        from windhover.ui import overlay, themes
        app = self.make_app()
        ring = app.window._mini
        ring.setText("")
        t = themes.theme_of(ring)
        img = ring.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
        accent = [(x, y) for y in range(img.height()) for x in range(img.width())
                  if img.pixelColor(x, y).name() == t.accent]
        self.assertGreater(len(accent), 40)        # the logo, not a letter or nothing
        xs, ys = [x for x, _ in accent], [y for _, y in accent]
        side = round(ring.disc_radius() * overlay.LOGO_SHARE)
        self.assertLessEqual(max(xs) - min(xs) + 1, side)
        self.assertLessEqual(max(ys) - min(ys) + 1, side)
        ring.setText("4:05")                       # a run: its time instead
        img = ring.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
        self.assertFalse(any(img.pixelColor(x, y).name() == t.accent
                             for y in range(img.height()) for x in range(img.width())))


if __name__ == "__main__":
    unittest.main()
