"""Saved regexes (regex_store.py), the Regex page and the Ctrl+Alt+R picker wheel.

The clipboard is never touched here: the picker's write is replaced by a fake."""
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.hotkeys.bindings import check_binding
from windhover.regex_store import RegexStore, clean_regex, search_box_limit

try:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtWidgets import QApplication
except ImportError:   # pragma: no cover
    QApplication = None

LONG = "x" * 251


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "regex.json"

    def test_limit_is_the_verified_250(self):
        self.assertEqual(search_box_limit(), 250)

    def test_add_edit_move_delete_and_persist(self):
        store = RegexStore(self.path)
        a = store.add("Waystones", "pack size", '"pack siz"')
        b = store.add()
        store.update(b.id, name="  ", note=" note ", regex='"rare"\r\n')
        self.assertEqual((b.name, b.note, b.regex), ("Untitled", "note", '"rare"'))
        self.assertTrue(store.move(b.id, -1))
        self.assertFalse(store.move(b.id, -1))   # already first
        again = RegexStore(self.path)
        self.assertEqual([e.id for e in again.entries], [b.id, a.id])
        self.assertEqual(again.get(a.id).regex, '"pack siz"')
        again.delete(b.id)
        self.assertEqual([e.name for e in RegexStore(self.path).entries], ["Waystones"])

    def test_move_to_puts_an_entry_anywhere_in_the_order(self):
        """v0.60.0: dragging a card (also to another wheel page) is one move_to."""
        store = RegexStore(self.path)
        ids = [store.add(f"E{i}", regex=f'"{i}"').id for i in range(10)]
        self.assertTrue(store.move_to(ids[9], 0))
        self.assertEqual([e.name for e in store.entries][:2], ["E9", "E0"])
        self.assertTrue(store.move_to(ids[9], 8))       # first slot of wheel page 2
        self.assertEqual(RegexStore(self.path).entries[8].name, "E9")
        self.assertFalse(store.move_to(ids[9], 8))      # already there
        self.assertFalse(store.move_to("nope", 0))
        self.assertTrue(store.move_to(ids[0], 99))      # past the end: last
        self.assertEqual(store.entries[-1].name, "E0")

    def test_builder_state_is_kept_and_an_old_file_is_backed_up_once(self):
        """v0.60.0: an entry made by a builder keeps its picks and options; a version 1
        file is copied to backups/ before the first save of version 2; main's reader
        (only the old keys) still reads the new file."""
        import json
        old = {"version": 1, "entries": [{"id": "a", "name": "Old", "note": "", "regex": '"x"',
                                          "label": "", "kind": ""}]}
        self.path.write_text(json.dumps(old), encoding="utf-8")
        store = RegexStore(self.path)
        self.assertEqual(store.file_format, 1)
        self.assertEqual(store.get("a").builder_tab, "")
        state = {"tab": "waystone", "state": {"options": {"tier_min": 5}, "mods": []}}
        made = store.add("Built", regex='"y"', kind="Waystone", builder=state)
        copies = sorted((self.path.parent / "backups").glob("regex.before-v0.60.0-*.json"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(json.loads(copies[0].read_text(encoding="utf-8")), old)
        store.add("Again")                                  # version 2 now: no second copy
        self.assertEqual(len(list((self.path.parent / "backups").glob("*.json"))), 1)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 2)
        again = RegexStore(self.path)
        self.assertEqual(again.get(made.id).builder, state)
        self.assertEqual(again.get(made.id).builder_tab, "waystone")
        # what main (v0.56.x) reads: id, name, note, regex, label, kind of each entry
        for e in data["entries"]:
            self.assertTrue({"id", "name", "note", "regex", "label", "kind"} <= set(e))
        # a name edited by hand keeps the state; a regex edited by hand drops it
        again.update(made.id, name="Renamed", note="", regex='"y"')
        self.assertEqual(again.get(made.id).builder_tab, "waystone")
        again.update(made.id, name="Renamed", note="", regex='"z"')
        self.assertEqual(again.get(made.id).builder, {})

    def test_over_the_limit_is_saved_but_not_usable(self):
        store = RegexStore(self.path)
        entry = store.add("Too long", regex=LONG)
        self.assertEqual(RegexStore(self.path).get(entry.id).regex, LONG)   # saved
        self.assertFalse(entry.usable(250))
        self.assertIn("rejects a paste longer than 250 characters completely",
                      entry.problem(250))
        self.assertTrue(store.add(regex="y" * 250).usable(250))           # exactly 250 is fine
        self.assertIn("Empty", store.add().problem(250))

    def test_line_breaks_are_removed(self):
        self.assertEqual(clean_regex('"a"\n"b"\r\n'), '"a""b"')

    def test_an_unreadable_file_is_kept_aside_not_overwritten(self):
        self.path.write_text("{not json", encoding="utf-8")
        store = RegexStore(self.path)
        self.assertTrue(store.load_error)
        store.add("New")
        self.assertEqual((self.path.with_suffix(".unreadable.json")).read_text(encoding="utf-8"),
                         "{not json")
        self.assertEqual(len(json.loads(self.path.read_text(encoding="utf-8"))["entries"]), 1)


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class WrapRegexTests(unittest.TestCase):
    """v0.33.1: the regex field breaks its lines itself, only at spaces (Qt broke between
    "!" and "^"), and maps every shown character back to the regex."""
    REGEX = '"ty: r" "yss t" "1[5-8]\\(.*e g|ze i" "!^m.*l essence$" "!r damage$"'

    def rebuild(self, text, shown, index):
        out = []
        for ch, i in zip(shown, index):
            if ch != "\n":
                self.assertEqual(text[i], ch)
                out.append(ch)
            elif text[i] == " ":
                out.append(" ")              # the space the line broke at
        return "".join(out)

    def test_lines_fit_break_at_spaces_and_map_back(self):
        from windhover.ui.pages.regex_builder import wrap_regex
        for columns in (60, 40, 30, 20, 12, 6):
            shown, index = wrap_regex(self.REGEX, columns)
            self.assertEqual(len(shown), len(index))
            self.assertTrue(all(len(line) <= columns for line in shown.split("\n")), columns)
            self.assertEqual(self.rebuild(self.REGEX, shown, index), self.REGEX, columns)
            if columns >= len('"!^m.*l'):
                self.assertNotIn("!\n^", shown)
        self.assertEqual(wrap_regex(self.REGEX, 200)[0], self.REGEX)   # one line
        self.assertEqual(wrap_regex("", 20), ("", []))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class LineFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_a_long_name_starts_at_its_beginning_and_shows_its_full_text_as_tooltip(self):
        from windhover.ui import kit
        field = kit.LineField("Saved with the entry.")
        field.resize(120, 30)
        long = "Abyss, increased Experience gain in Map (+1 more) · Tablet"
        field.setText(long)
        self.assertEqual(field.cursorPosition(), 0)
        self.assertEqual(field.toolTip(), long + "\n\nSaved with the entry.")
        field.setText("Abyss")
        self.assertEqual(field.toolTip(), "Saved with the entry.")


class WheelGeometryTests(unittest.TestCase):
    def test_slices_clockwise_from_the_top(self):
        from windhover.ui.regex_picker import INNER, OUTER, page_count, page_items, slice_at
        r = (INNER + OUTER) / 2
        self.assertEqual(slice_at(1, -r, 8), 0)      # just right of straight up
        self.assertEqual(slice_at(r, 0, 8), 2)       # right
        self.assertEqual(slice_at(0, r, 8), 4)       # down
        self.assertEqual(slice_at(-1, -r, 8), 7)     # just left of up
        self.assertIsNone(slice_at(0, 0, 8))         # the centre
        self.assertIsNone(slice_at(OUTER + 5, 0, 8))  # outside the ring
        self.assertEqual(slice_at(-r, 0, 1), 0)      # one entry: the whole ring
        self.assertEqual((page_count(0), page_count(8), page_count(9)), (1, 1, 2))
        self.assertEqual(page_items(list(range(10)), 1), [8, 9])

    def test_ctrl_alt_r_belongs_to_the_picker(self):
        bindings = {"hideout": "F5", "price_check": "Ctrl+Alt+D", "toggle_overlay": "Ctrl+Alt+O",
                    "regex_picker": "Ctrl+Alt+R"}
        self.assertIsNone(check_binding("Ctrl+Alt+R", "regex_picker", bindings))
        self.assertIsNone(check_binding("F8", "regex_picker", bindings))
        self.assertIn("reserved", check_binding("Ctrl+Alt+R", "hideout", bindings))
        self.assertIn("reserved", check_binding("Ctrl+V", "regex_picker", bindings))
        self.assertIn("already used", check_binding("F5", "regex_picker", bindings))
        self.assertIn("chat", check_binding("R", "regex_picker", bindings))


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        from windhover.regex_store import RegexEntry
        from windhover.ui.regex_picker import RegexPicker
        self.writes = []
        self.ok = True
        self.picker = RegexPicker(write=lambda hwnd, text: (self.writes.append(text), self.ok)[1])
        self.addCleanup(self.picker.close_picker)
        self.entries = [RegexEntry(str(i), f"Entry {i}", f"note {i}", f'"r{i}"')
                        for i in range(10)]
        self.entries[1].regex = LONG

    def point(self, index, count):
        """The middle of slice `index` of `count`, in widget coordinates."""
        import math
        size = self.picker.size_px
        angle = math.radians((index + 0.5) * 360 / count)
        r = (self.picker.inner + self.picker.outer) / 2
        return QPointF(size / 2 + r * math.sin(angle), size / 2 - r * math.cos(angle))

    def click(self, pos, button=Qt.MouseButton.LeftButton):
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        event = QMouseEvent(QEvent.Type.MouseButtonPress, pos, self.picker.mapToGlobal(pos),
                            button, button, Qt.KeyboardModifier.NoModifier)
        self.picker.mousePressEvent(event)

    def wheel(self, delta):
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtCore import QPoint
        event = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(), QPoint(0, delta),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        self.picker.wheelEvent(event)

    def test_opens_centred_on_the_mouse_without_focus(self):
        from windhover.ui.regex_picker import BASE_PX as SIZE   # 100 % (v0.37.4)
        from PySide6.QtGui import QGuiApplication
        mid = QGuiApplication.primaryScreen().availableGeometry().center()
        self.picker.open_at(self.entries, 250, mid)
        self.assertTrue(self.picker.isVisible())
        self.assertEqual(self.picker.pos() + QPoint(SIZE // 2, SIZE // 2), mid)
        flags = self.picker.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(self.picker.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.picker.open_at(self.entries, 250, QPoint(5, 5))   # kept on the screen
        self.assertGreaterEqual(self.picker.x(), 0)
        self.assertEqual(self.picker.width(), SIZE)

    def test_size_setting_scales_the_wheel_and_its_hit_areas(self):
        import math
        from windhover.ui.regex_picker import BASE_PX, INNER, OUTER, SIZE, ZOOM, clamp_scale
        self.assertEqual([clamp_scale(v) for v in (50, 60, 70, 120, 200, "x")],
                         [60, 60, 70, 120, 150, 100])   # 60-150 % since v0.37.4
        self.assertEqual(self.picker.width(), BASE_PX)    # 100 % = 620 px
        INNER, OUTER = INNER * ZOOM, OUTER * ZOOM          # at 100 %
        self.picker.set_scale(130)
        size = round(SIZE * ZOOM * 1.3)
        self.assertEqual((self.picker.width(), self.picker.height()), (size, size))
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        angle = math.radians(2.5 * 45)
        r = (INNER + OUTER) / 2 * 1.3   # slice 2's middle at 130 %
        pos = QPointF(size / 2 + r * math.sin(angle), size / 2 - r * math.cos(angle))
        self.assertEqual(self.picker.index_at(pos), 2)
        outside_old_ring = QPointF(size / 2, size / 2 - (OUTER + 20))   # inside at 130 %
        self.assertEqual(self.picker.index_at(outside_old_ring), 0)
        centre = self.picker.mapToGlobal(QPoint(size // 2, size // 2))
        self.assertTrue(self.picker.in_wheel_global(centre.x(), centre.y() - int(OUTER) - 20))
        self.picker.set_scale(60)
        self.assertEqual(self.picker.width(), round(BASE_PX * 0.6))

    def test_hovered_slice_is_drawn_lifted_and_divided(self):
        """The hover look (v0.18.0): the hovered slice's rim is bright where a flat slice is
        dark, and gaps separate the slices (layout 2)."""
        from PySide6.QtGui import QColor
        from windhover.ui import theme
        from windhover.ui.regex_picker import LIFT, OUTER, SIZE
        self.picker.set_scale(74)   # 74 % of 620 px: about the design's 460 px
        k = self.picker.scale
        SIZE, OUTER, LIFT = self.picker.size_px, self.picker.outer, LIFT * k
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        rim = QPoint(SIZE // 2, SIZE // 2 - int(OUTER) + 1)   # on the top boundary, slice 0/7
        flat = self.picker.grab().toImage()
        self.picker.hover = 2
        lifted = self.picker.grab().toImage()
        import math
        angle = math.radians(2.5 * 45)
        rim_r = OUTER + LIFT - 1.5 * k   # the lifted slice's bright outer rim
        dpr = lifted.devicePixelRatio()   # the images are in device pixels
        x = round((SIZE / 2 + rim_r * math.sin(angle)) * dpr)
        y = round((SIZE / 2 - rim_r * math.cos(angle)) * dpr)
        gold = QColor(theme.ACCENT_STRONG)
        self.assertLess(abs(lifted.pixelColor(x, y).red() - gold.red()), 40)
        self.assertGreater(abs(flat.pixelColor(x, y).red() - gold.red()), 60)
        # a gap on the top boundary between slices 7 and 0
        line = flat.pixelColor(round(rim.x() * dpr), round((SIZE // 2 - 150) * dpr))
        body = flat.pixelColor(round((rim.x() + 25) * dpr), round((SIZE // 2 - 150) * dpr))
        self.assertNotEqual(line.name(), body.name())

    def test_layout_2_in_every_theme_count_and_size(self):
        """The new look (v0.35.3): 1, 3, 8 and 20 entries at 70, 100 and 150 % in each
        theme paint; every slice's caption and label lines fit its width and stay inside
        the ring; labels are never smaller than the old 13 px look shrank to (11 px at
        100 %); a theme switch while open keeps the page, the hover and the entries."""
        import math
        from PySide6.QtGui import QFont, QFontMetrics
        from windhover.regex_store import RegexEntry
        from windhover.ui import themes
        from windhover.ui.regex_picker import LABEL_PX, LABEL_SHRINK, fit_label
        kinds = ["", "Waystone", "Tablet", "Relic", "Item"]
        names = ["Gold", "Delirium waystones, T16 corrupted, quantity", "Breach",
                 "Abyss, increased Experience gain in Map (+1 more)", "Life + res rings"]
        for count in (1, 3, 8, 20):
            entries = [RegexEntry(str(i), names[i % 5], "note", '"r"' if i % 7 else LONG,
                                  kind=kinds[i % 5]) for i in range(count)]
            for key in ("gold", "blue", "violet"):
                for scale in (70, 100, 150):
                    with self.subTest(count=count, theme=key, scale=scale):
                        self.picker.set_theme(key)
                        self.picker.set_scale(scale)
                        self.picker.open_at(entries, 250, QPoint(900, 500))
                        self.picker.hover = 0
                        self.picker.grab()   # paints without error
                        self.assert_labels_fit(entries)
        self.picker.set_scale(100)
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        self.picker.set_page(1)
        self.picker.hover = 1
        before = self.picker.grab().toImage()
        self.picker.set_theme("gold")
        self.assertEqual((self.picker.page, self.picker.hover, len(self.picker.entries)),
                         (1, 1, 10))
        self.assertIs(self.picker.window_theme, themes.get("gold"))
        self.assertNotEqual(self.picker.grab().toImage(), before)   # drawn in the new colours

    def assert_labels_fit(self, entries):
        """Every shown slice's label box keeps LABEL_MARGIN inside its slice (the ring and
        both sides), its lines and caption fit the box's width, labels stay readable."""
        import math
        from PySide6.QtGui import QFont, QFontMetrics
        from windhover.ui.regex_picker import LABEL_MARGIN, LABEL_PX
        picker = self.picker
        k = picker.scale
        c = picker._centre()
        shown = picker.shown()
        step = 360 / len(shown)
        m = LABEL_MARGIN * k - 0.5
        for i, entry in enumerate(shown):
            box = picker.label_box(i)
            corners = (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight())
            for p in corners:
                self.assertLessEqual(math.hypot(p.x() - c.x(), p.y() - c.y()),
                                     picker.outer - m, (entry.name, i, len(shown)))
            nx = min(max(c.x(), box.left()), box.right())
            ny = min(max(c.y(), box.top()), box.bottom())
            self.assertGreaterEqual(math.hypot(nx - c.x(), ny - c.y()), picker.inner + m)
            if len(shown) > 1:
                for side, sign in ((i * step, -1), ((i + 1) * step, 1)):
                    a = math.radians(side)
                    for p in corners:
                        dx, dy = p.x() - c.x(), p.y() - c.y()
                        self.assertGreaterEqual(
                            sign * (dx * -math.cos(a) - dy * math.sin(a)), m,
                            (entry.name, i, len(shown), side))
            lines, px = picker._label_lines(entry, box.width(), entry.usable(picker.limit))
            self.assertGreaterEqual(px, max(9, round((LABEL_PX - 2) * k)))
            font = QFont(picker.look.font)
            font.setPixelSize(px)
            metrics = QFontMetrics(font)
            self.assertTrue(all(metrics.horizontalAdvance(l) <= box.width() + 1
                                for l in lines), (lines, box.width()))
            if entry.kind:
                _font, w = picker.caption_fit(entry.kind, box.width())
                self.assertLessEqual(w, box.width() + 0.5)

    def test_labels_keep_a_margin_with_one_to_three_entries(self):
        """The maintainer's report (v0.37.4): "103 MR Waystones" touched both edges of its slice
        and was cut when hovered. Every label keeps a clear margin, also hovered, with 1, 2,
        3 and 8 entries, at every size; an entry written by hand has no kind caption."""
        from windhover.regex_store import RegexEntry
        from windhover.ui.regex_picker import kind_word
        names = ["103 MR Waystones", "Delirium waystones, T16 corrupted, quantity",
                 "Life + res rings", "Gold"]
        for count in (1, 2, 3, 8):
            entries = [RegexEntry(str(i), names[i % 4], "", '"r"',
                                  kind="Waystone" if i % 2 else "") for i in range(count)]
            for scale in (60, 100, 150):
                with self.subTest(count=count, scale=scale):
                    self.picker.set_scale(scale)
                    self.picker.open_at(entries, 250, QPoint(900, 500))
                    for hover in (None, 0):
                        self.picker.hover = hover
                        self.picker.grab()
                        self.assert_labels_fit(entries)
        self.assertEqual(kind_word(""), "")                       # no "Hand-made"
        self.picker.hover = 0
        self.assertEqual(self.picker.centre_caption(), "")         # entry 0: by hand

    def test_clicking_an_entry_copies_once_and_closes(self):
        copied = []
        self.picker.copied.connect(copied.append)
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        self.click(self.point(2, 8))
        self.assertEqual(self.writes, ['"r2"'])
        self.assertEqual(copied, ["Entry 2"])
        self.assertFalse(self.picker.isVisible())

    def test_an_entry_over_the_limit_is_not_copied(self):
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        self.click(self.point(1, 8))
        self.assertEqual(self.writes, [])
        self.assertTrue(self.picker.isVisible())
        self.assertIn("rejects a paste longer than 250", self.picker.message)

    def test_a_busy_clipboard_keeps_it_open_with_a_message(self):
        self.ok = False
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        self.click(self.point(0, 8))
        self.assertEqual(len(self.writes), 1)
        self.assertTrue(self.picker.isVisible())
        self.assertIn("Click again", self.picker.message)

    def test_wheel_turns_pages_and_stops_at_the_ends(self):
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        self.assertEqual((self.picker.pages, len(self.picker.shown())), (2, 8))
        self.wheel(120)                       # up on the first page: stays
        self.assertEqual(self.picker.page, 0)
        self.wheel(-120)
        self.assertEqual((self.picker.page, [e.name for e in self.picker.shown()]),
                         (1, ["Entry 8", "Entry 9"]))
        self.wheel(-120)
        self.assertEqual(self.picker.page, 1)
        self.click(self.point(1, 2))          # page 2 has two halves
        self.assertEqual(self.writes, ['"r9"'])

    def test_centre_closes_and_other_buttons_do_nothing(self):
        SIZE = self.picker.size_px
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        self.click(self.point(0, 8), Qt.MouseButton.RightButton)
        self.assertEqual((self.writes, self.picker.isVisible()), ([], True))
        self.click(QPointF(SIZE / 2, SIZE / 2))
        self.assertFalse(self.picker.isVisible())

    def test_empty_shows_a_hint_and_any_click_closes(self):
        self.picker.open_at([], 250, QPoint(900, 500))
        self.picker.grab()   # paints without error
        self.click(self.point(0, 8))
        self.assertFalse(self.picker.isVisible())

    def test_outside_means_outside_the_round_wheel(self):
        SIZE = self.picker.size_px
        self.picker.open_at(self.entries, 250, QPoint(900, 500))
        top_left = self.picker.mapToGlobal(QPoint(0, 0))
        centre = self.picker.mapToGlobal(QPoint(SIZE // 2, SIZE // 2))
        contains = self.picker.outside_clicks.contains
        self.assertTrue(contains(centre.x(), centre.y()))
        self.assertFalse(contains(top_left.x() + 2, top_left.y() + 2))   # transparent corner


ARMOURED = "Monsters are Armoured"
FLASK = "Players gain #% reduced Flask Charges"
"""Two waystone mods the builder tests pick (by text)."""


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class RegexAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        from windhover.config.settings import Settings
        from windhover.config.startup import StartWithWindows
        from windhover.ui.app import OverlayApp
        from tests.test_hotkeys import FakeBackend
        from tests.test_ui import FakeRunKey
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        Settings(client_txt=str(d / "none.txt"), league="Standard").save(d / "settings.json")
        self.app = OverlayApp(self.qt, settings_path=d / "settings.json", db_path=d / "t.db",
                              hotkey_backend=FakeBackend(),
                              startup=StartWithWindows(FakeRunKey(), command="x"))
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(self.app.quit)

    def test_hotkey_opens_at_the_cursor_and_again_closes(self):
        from unittest import mock
        self.assertEqual(self.app.hotkey_bindings()["regex_picker"], "Ctrl+Alt+R")
        self.app.regex_store().add("A", regex='"a"')
        from PySide6.QtGui import QGuiApplication
        mid = QGuiApplication.primaryScreen().availableGeometry().center()
        with mock.patch("PySide6.QtGui.QCursor.pos", return_value=mid):
            self.app._hotkey_action_done("regex_picker", True)
        picker = self.app.regex_picker
        self.assertTrue(picker.isVisible())
        self.assertEqual(picker.pos() + QPoint(310, 310), mid)   # 620 px: centred on it
        self.assertEqual([e.name for e in picker.entries], ["A"])
        self.app._hotkey_action_done("regex_picker", True)
        self.assertFalse(picker.isVisible())
        self.assertEqual(self.app.regex_store().path.name, "regex.json")
        self.assertEqual(self.app.regex_store().path.parent, Path(self.dir.name))

    def page(self):
        from windhover.ui.pages.regex import RegexPage
        self.writes = []
        self.write_ok = True
        page = RegexPage(self.app, write=lambda hwnd, text: (self.writes.append(text),
                                                             self.write_ok)[1])
        page.confirm = lambda text: True
        return page

    def test_page_add_edit_save_and_error_over_the_limit(self):
        page = self.page()
        self.assertTrue(page.empty.isVisibleTo(page))
        page.add()
        page.name.setText("Waystones")
        page.regex.setPlainText(LONG)
        self.assertEqual(page.length.text(), "251 / 250 characters")
        self.assertIn("rejects a paste longer than 250 characters completely",
                      page.problem.text())
        page.save()
        entry = self.app.regex_store().entries[0]
        self.assertEqual((entry.name, entry.regex), ("Waystones", LONG))   # saved anyway
        card = page.cards[entry.id]
        self.assertEqual((card.length.text(), card.length.property("role")),
                         ("251 / 250", "bad"))                # marked on its card
        self.assertFalse(card.copy_button.isEnabled())
        self.assertIn("too long to use", page.message.text())
        page.regex.setPlainText('"pack siz"')
        page.save()
        card = page.cards[entry.id]
        self.assertEqual((card.length.text(), card.length.property("role")),
                         ("10 / 250", "help"))
        self.assertTrue(card.copy_button.isEnabled())

    def test_save_button_shows_saved_and_clears_the_unsaved_state(self):
        # v0.10.3: clicked passed checked=False into save(), which then saved silently
        # and left "Not saved yet." on screen.
        page = self.page()
        entry = self.app.regex_store().add("Waystones")
        page.refresh()
        page.open_entry(entry.id)
        self.assertFalse(page.save_button.isEnabled())    # nothing to save yet
        self.assertFalse(page.revert_button.isEnabled())
        page.note.setPlainText("pack size")
        self.assertEqual(page.message.text(), "Not saved yet.")
        self.assertTrue(page.save_button.isEnabled())
        self.assertTrue(page.revert_button.isEnabled())
        page.save_button.click()
        self.assertEqual(self.app.regex_store().entries[0].note, "pack size")
        self.assertEqual(page.message.text(), "Saved.")
        self.assertEqual(page.message.property("role"), "ok")
        self.assertFalse(page.dirty())
        self.assertFalse(page.save_button.isEnabled())
        self.assertFalse(page.revert_button.isEnabled())
        page.note.setPlainText("pack size!")             # a real change: unsaved again
        self.assertEqual(page.message.text(), "Not saved yet.")
        page.note.setPlainText("pack size")              # back to the saved text
        self.assertEqual(page.message.text(), "")
        self.assertFalse(page.save_button.isEnabled())
        page.regex.setPlainText('"x"')
        page.revert_button.click()
        self.assertEqual(page.regex.toPlainText(), "")
        self.assertFalse(page.save_button.isEnabled())

    def test_switching_keeps_edits_and_reorder_and_delete(self):
        page = self.page()
        store = self.app.regex_store()
        first, second = store.add("First"), store.add("Second")
        page.refresh()
        page.open_entry(first.id)
        page.note.setPlainText("edited")
        page.open_entry(second.id)          # switching saves the edit
        self.assertEqual(store.get(first.id).note, "edited")
        page.move(-1)
        self.assertEqual([e.name for e in store.entries], ["Second", "First"])
        self.assertEqual(page.current_id, second.id)
        page.delete()
        self.assertEqual([e.name for e in store.entries], ["First"])
        self.assertFalse(page.editor.isVisibleTo(page))   # nothing open after a delete
        page.open_entry(first.id)
        page.delete()
        self.assertTrue(page.empty.isVisibleTo(page))

    def test_delete_asks_first(self):
        page = self.page()
        entry = self.app.regex_store().add("Keep")
        page.refresh()
        page.open_entry(entry.id)
        page.confirm = lambda text: False
        page.delete()
        self.assertEqual(len(self.app.regex_store().entries), 1)

    def builder(self, key="waystone"):
        page = self.page()
        self.assertNotIn(key, page.builders)              # built only on its first use
        page.show_view(key)
        b = page.builders[key]
        self.assertIs(page.views.currentWidget(), b)
        self.assertTrue(page.nav.checkedButton().text().lower().startswith(key[:4]))
        return page, b

    def mod_id(self, builder, text):
        """A mod's id by its text (the data's patterns can change, the texts don't)."""
        return next(m.id for m in builder.data.mods if m.text == text)

    @staticmethod
    def engine(kind):
        """Our engine for a kind and its catalogue: the page must show its answer."""
        from windhover.regex_builder import engines
        code = engines.module(kind)
        return code, code.load()

    def test_page_has_tabs_on_top(self):
        """v0.33.0 (layout B2): tabs beside the title (a column on the left since v0.12.0)."""
        page = self.page()
        labels = [b.text() for b in page.nav.buttons()]
        self.assertEqual(labels, ["Saved", "Waystones", "Tablets", "Relics", "Items"])
        self.assertTrue(page.header.isAncestorOf(page.tabs))
        self.assertEqual(page.nav.checkedButton().text(), "Saved")
        page.nav.button(1).click()
        self.assertIs(page.views.currentWidget(), page.builders["waystone"])
        page.nav.button(0).click()
        self.assertIs(page.views.currentWidget(), page.saved_view)

    @tests.needs_regex_data
    def test_waystone_chance_and_one_option_per_row(self):
        """v0.37.2 (the maintainer's request): "Drop chance" is "Waystone chance" (the regex is
        unchanged), and each option has its own row: Corrupted no longer wraps under Rarity
        as if it belonged to it."""
        from PySide6.QtWidgets import QLabel
        from windhover.ui.pages.regex_builder import OptionForm
        page, b = self.builder()
        form = b.findChildren(OptionForm)[0]
        self.assertEqual([label.text() for label, _h, _f in form.rows],
                         ["Tier", "Revives", "Rarity", "Corrupted", "At least"])
        texts = {l.text() for l in b.findChildren(QLabel)}
        self.assertIn("Waystone chance", texts)
        self.assertNotIn("Drop chance", texts)
        b.minimums["drop_chance"].setValue(50)
        W, data = self.engine("waystone")
        self.assertEqual(b.result.toPlainText(),
                         W.build(W.Picks(minimums={"drop_chance": 50}), data))
        self.assertEqual(b.note.text(), "Waystone Chance ≥ 50 %")
        self.assertNotIn("Drop", b.name.text() + b.note.text())

    @tests.needs_regex_data
    def test_builder_builds_the_regex_and_saves_an_entry(self):
        from windhover.ui.pages.regex_builder import EXCLUDE, WANT
        page, b = self.builder()
        self.assertEqual(b.result.toPlainText(), "")
        self.assertFalse(b.save_button.isEnabled())       # nothing to save yet
        self.assertFalse(b.copy_button.isEnabled())
        self.assertEqual(b.length.text(), "0 / 250")
        self.assertIn("RePoE-fork", b.credit.text())
        b.tier_min.setValue(15)
        b.revives_max.setValue(0)
        b.corrupted.button("yes").click()                 # Corrupted
        b.minimums["monster_effectiveness"].setValue(86)
        W, data = self.engine("waystone")
        picks = W.Picks(tier_min=15, revives_max=0, corrupted="yes",
                        minimums={"monster_effectiveness": 86})
        expected = W.build(picks, data)
        self.assertEqual(b.result.toPlainText(), expected)
        self.assertEqual(b.length.text(), f"{len(expected)} / 250")
        self.assertEqual((b.name.text(), b.note.text()), W.describe(picks, data))
        self.assertEqual(b.name.text(), "T15–16 · corrupted · Waystone")
        armoured, flask = self.mod_id(b, ARMOURED), self.mod_id(b, FLASK)
        b.tick(armoured, WANT)
        b.tick(flask, EXCLUDE)
        picks.wanted, picks.unwanted = [armoured], [flask]
        self.assertEqual(b.result.toPlainText(), W.build(picks, data))
        self.assertEqual(b.counts.text(), "1 wanted · 1 excluded")
        b.name.setText("My maps")
        b.name.textEdited.emit("My maps")                 # as typing does
        b.rarity["rare"].click()                          # Rare: the name stays mine
        self.assertEqual(b.name.text(), "My maps")
        self.assertTrue(b.note.text().startswith("Tier 15–16; rare;"))   # note still follows
        b.save_button.click()
        store = self.app.regex_store()
        entry = store.entries[-1]
        self.assertEqual((entry.name, entry.regex), ("My maps", b.result.toPlainText()))
        self.assertTrue(entry.note.startswith("Tier 15–16; rare;"))
        self.assertIn("Saved as “My maps”", b.message.text())
        self.assertEqual(page.current_id, entry.id)       # selected in the list
        page.show_view("saved")
        self.assertEqual(page.name.text(), "My maps")
        self.assertFalse(page.save_button.isEnabled())

    @tests.needs_regex_data
    def test_copy_writes_the_regex_once_per_click(self):
        page, b = self.builder()
        b.tick(self.mod_id(b, ARMOURED))
        self.assertEqual(self.writes, [])                 # nothing until the click
        b.copy_button.click()
        self.assertEqual(self.writes, [b.result.toPlainText()])
        self.assertTrue(self.writes[0])
        self.assertIn("Copied", b.message.text())
        self.write_ok = False                             # clipboard busy
        b.copy_button.click()
        self.assertEqual(len(self.writes), 2)             # one try per click, no retry loop
        self.assertIn("Click again", b.message.text())

    @tests.needs_regex_data
    def test_left_click_toggles_want_and_right_click_toggles_exclude(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from windhover.ui.pages.regex_builder import EXCLUDE, NEUTRAL, WANT
        page, b = self.builder()
        sk = self.mod_id(b, ARMOURED)
        row = b.mods.rows[sk]
        W, data = self.engine("waystone")
        states = []
        for _ in range(3):   # left click never reaches exclude
            QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
            states.append(row.state)
        self.assertEqual(states, [WANT, NEUTRAL, WANT])
        QTest.mouseClick(row, Qt.MouseButton.RightButton, pos=QPoint(5, 5))   # want -> exclude
        self.assertEqual(row.state, EXCLUDE)
        QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))    # exclude -> want
        self.assertEqual(row.state, WANT)
        QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))    # -> neutral
        self.assertEqual(row.state, NEUTRAL)
        QTest.mouseClick(row, Qt.MouseButton.RightButton, pos=QPoint(5, 5))
        self.assertEqual(row.state, EXCLUDE)
        self.assertEqual(row.property("state"), "exclude")   # red in the style sheet
        self.assertEqual(b.result.toPlainText(), W.build(W.Picks(unwanted=[sk]), data))
        self.assertIn("!", b.result.toPlainText())
        QTest.mouseClick(row, Qt.MouseButton.RightButton, pos=QPoint(5, 5))
        self.assertEqual(row.state, NEUTRAL)
        self.assertIn("Searched as: ", row.toolTip())   # hover: the mod and the regex

    def test_wheel_label_field_is_saved_and_used_by_the_picker(self):
        page = self.page()
        entry = self.app.regex_store().add("Tablets: Expedition bosses in ice · Tablet", "n",
                                           '"ice"', kind="Tablet")
        page.refresh()
        page.open_entry(entry.id)
        self.assertEqual(page.wheel_label.text(), "")
        self.assertFalse(page.save_button.isEnabled())
        page.wheel_label.setText("Ice bosses")
        page.wheel_label.textEdited.emit("Ice bosses")
        self.assertTrue(page.save_button.isEnabled())       # a label edit counts as unsaved
        page.save()
        self.assertEqual(self.app.regex_store().get(entry.id).label, "Ice bosses")
        self.assertEqual(self.app.regex_store().get(entry.id).wheel_label, "Ice bosses")
        self.assertIn("Wheel label: Ice bosses", page.cards[entry.id].name.toolTip())
        page.wheel_label.setText("")
        page.save()
        self.assertEqual(self.app.regex_store().get(entry.id).wheel_label,
                         "Tablets: Expedition bosses in ice")   # the name without its kind

    def test_a_long_regex_shows_three_lines_on_its_card_then_an_ellipsis(self):
        page = self.page()
        long = " ".join(f'"word{i}"' for i in range(40))
        entry = self.app.regex_store().add("Long", "first line\nsecond line", long)
        page.refresh()
        page.resize(1400, 900)
        page.show()
        self.qt.processEvents()
        card = page.cards[entry.id]
        lines = card.regex.text().split("\n")
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[-1].endswith("…"))
        self.assertEqual(card.regex.toolTip(), long)              # the whole regex on hover
        self.assertEqual(card.note.text(), "first line")          # the note's first line
        page.hide()

    def test_saving_an_identical_regex_warns_and_offers_the_existing_entry(self):
        page = self.page()
        store = self.app.regex_store()
        first = store.add("First", regex='"same"')
        second = store.add("Second", regex='"other"')
        page.refresh()
        asked = []
        answers = ["cancel", "save", "open"]

        def ask(existing):
            asked.append(existing.id)
            return answers.pop(0)
        page.ask_duplicate = ask
        page.open_entry(second.id)
        page.regex.setPlainText('"same"')
        self.assertFalse(page.save())                         # cancel: nothing changes
        self.assertEqual(store.get(second.id).regex, '"other"')
        self.assertTrue(page.save())                          # save anyway
        self.assertEqual(store.get(second.id).regex, '"same"')
        self.assertEqual(asked, [first.id, first.id])
        page.regex.setPlainText('"same" ')                    # a different text: no warning
        page.regex.setPlainText('"same"' + chr(10))           # only a line break: still the same
        self.assertFalse(page.save())                         # open the existing entry
        self.assertEqual(page.current_id, first.id)
        self.assertEqual(asked, [first.id] * 3)
        page.regex.setPlainText('"unique"')
        page.save()                                           # nothing to warn about
        self.assertEqual(len(asked), 3)

    @tests.needs_regex_data
    def test_opening_the_identical_entry_keeps_the_one_being_edited(self):
        """Review finding RX-3: "Open existing entry" saved the edited entry with the other's
        regex first, so its own regex and picks were gone."""
        page = self.page()
        store = self.app.regex_store()
        first = store.add("First", regex='"same"')
        second = store.add("Second", regex='"other"', builder={"mods": [[1, 1, None]]})
        page.refresh()
        page.ask_duplicate = lambda entry: "open"
        page.open_entry(second.id)
        page.regex.setPlainText('"same"')
        page.note.setPlainText("typed too")
        self.assertFalse(page.save())
        self.assertEqual(page.current_id, first.id)
        self.assertEqual(page.regex.toPlainText(), '"same"')
        kept = store.get(second.id)
        self.assertEqual((kept.regex, kept.builder), ('"other"', {"mods": [[1, 1, None]]}))
        self.assertEqual(kept.note, "typed too")       # only the refused regex is dropped

    @tests.needs_regex_data
    def test_builder_save_warns_about_an_identical_entry_and_can_open_it(self):
        page, b = self.builder("tablet")
        store = self.app.regex_store()
        b.mods.set_state(b.mods.visible_keys()[0], 1)
        regex = b.regex()
        existing = store.add("Already here", regex=regex)
        asked = []
        b.ask_duplicate = lambda e: (asked.append(e.id), "open")[1]
        self.assertIsNone(b.save())
        self.assertEqual(asked, [existing.id])
        self.assertEqual(len(store.entries), 1)               # nothing new saved
        self.assertEqual(page.current_id, existing.id)        # the existing entry is shown
        self.assertIs(page.views.currentWidget(), page.saved_view)
        page.show_view("tablet")
        b.ask_duplicate = lambda e: "save"
        entry_id = b.save()
        self.assertEqual(len(store.entries), 2)
        self.assertEqual(store.get(entry_id).kind, "Tablet")  # the picker shows it as a tag
        self.assertTrue(store.get(entry_id).name.endswith(" · Tablet"))
        b.ask_duplicate = lambda e: "cancel"
        self.assertIsNone(b.save())
        self.assertEqual(len(store.entries), 2)

    @tests.needs_regex_data
    def test_builder_filter_and_reset(self):
        from windhover.ui.pages.regex_builder import EXCLUDE, WANT
        page, b = self.builder()
        sk = self.mod_id(b, ARMOURED)
        b.tick(sk, WANT)
        b.tick(sk, EXCLUDE)
        self.assertEqual(b.choices.wanted, [])
        self.assertEqual(b.choices.unwanted, [sk])
        W, data = self.engine("waystone")
        self.assertEqual(b.result.toPlainText(), W.build(W.Picks(unwanted=[sk]), data))
        b.filter.setText("flask")
        shown = [b.mods.rows[k].spec.text for k in b.mods.visible_keys()]
        self.assertEqual(shown, ["Players gain #% reduced Flask Charges"])
        b.filter.setText("no such mod")
        self.assertTrue(b.mods.empty.isVisibleTo(b))
        b.reset()
        self.assertEqual(b.result.toPlainText(), "")
        self.assertEqual(b.name.text(), "Waystone")
        self.assertEqual(len(b.mods.visible_keys()), len(b.data.mods))

    @tests.needs_regex_data
    def test_builder_has_one_scroll_area_and_no_delirium(self):
        from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea
        page, b = self.builder()
        self.assertEqual(b.findChildren(QScrollArea), [b.mods])   # the mod list only
        texts = " ".join([w.text() for w in b.findChildren(QPushButton)]
                         + [w.text() for w in b.findChildren(QLabel)])
        self.assertNotIn("Delir", texts)

    @tests.needs_regex_data
    def test_builders_open_expanded_and_remember_the_layout_per_builder(self):
        """v0.59.0: every builder opens expanded (options across the top, Name and Note
        open); the footer's switch gives the compact layout, kept per builder in the
        settings (the backup before the new format: tests/test_settings.py)."""
        import json
        from windhover.config.settings import Settings
        from tests.layout_check import settle
        page, b = self.builder("tablet")
        page.resize(1100, 800)
        page.show()
        self.addCleanup(page.close)
        settle()
        self.assertTrue(b.expanded)
        self.assertEqual(b.options_place(), "top")
        self.assertTrue(b.details.isVisible())
        self.assertFalse(b.details_toggle.isVisible())
        self.assertEqual(b.layout_switch.text(), "Compact layout")
        b.layout_switch.click()
        settle()
        self.assertFalse(b.expanded)
        self.assertEqual(b.options_place(), "side")
        self.assertEqual(b.layout_switch.text(), "Expanded layout")
        saved = json.loads(self.app.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["regex_layouts"], {"tablet": "compact"})
        self.assertEqual(Settings.load(self.app.settings_path).regex_layouts,
                         {"tablet": "compact"})
        page.show_view("waystone")                     # another builder: still expanded
        settle()
        self.assertTrue(page.builders["waystone"].expanded)
        page2 = self.page()                            # built again: compact remembered
        page2.show_view("tablet")
        self.assertFalse(page2.builders["tablet"].expanded)
        page2.builders["tablet"].layout_switch.click()
        self.assertEqual(self.app.settings.regex_layouts["tablet"], "expanded")

    @tests.needs_regex_data
    def test_relics_have_no_layout_switch(self):
        page, b = self.builder("relic")
        self.assertIsNone(b.options_panel)
        self.assertTrue(b.layout_switch.isHidden())

    @tests.needs_regex_data
    def test_name_and_note_go_behind_a_toggle_when_the_height_is_short(self):
        """v0.33.1 (the maintainer's rule): in the compact layout the options stay beside the
        mods; a short window puts Name and Note behind "Name and note" first, a tall one
        shows them."""
        from tests.layout_check import settle
        page, b = self.builder("tablet")
        b.toggle_layout()                              # compact (v0.59.0)
        self.assertFalse(b.expanded)
        page.resize(1100, 1400)
        page.show()
        self.addCleanup(page.close)
        settle()
        self.assertFalse(b.details_toggle.isVisible())
        self.assertTrue(b.details.isVisible())
        self.assertGreaterEqual(b.side_col.indexOf(b.options_panel), 0)
        behind = None
        for height in range(900, 400, -10):            # lower until the toggle appears
            page.resize(1100, height)
            settle()
            self.assertGreaterEqual(b.side_col.indexOf(b.options_panel), 0, height)  # beside
            if b.details_toggle.isVisible():
                behind = height
                self.assertFalse(b.details.isVisible())
                self.assertFalse(b._tight)             # the toggle comes before tight options
                break
        self.assertIsNotNone(behind, "no height put Name and Note behind the toggle")
        page.resize(1100, behind)
        settle()
        b.details_toggle.click()
        settle()
        self.assertTrue(b.details.isVisible())
        self.assertTrue(b.details_toggle.text().endswith("▾"))
        b.name.setText("Abyss, increased Experience gain in Map (+1 more) · Tablet")
        self.assertEqual(b.name.cursorPosition(), 0)     # its start is shown

    @tests.needs_regex_data
    def test_result_field_shows_whole_lines_and_copies_the_plain_regex(self):
        import math
        from PySide6.QtGui import QFontMetricsF
        from tests.layout_check import settle
        page, b = self.builder("tablet")
        page.resize(1100, 900)
        page.show()
        self.addCleanup(page.close)
        regex = '"ty: r" "yss t" "1[5-8]\\(.*e g|ze i" "!^m.*l essence$" "gol.*ap" "x" "y"'
        b.result.set_regex(regex)
        settle()
        field = b.result
        self.assertEqual(field.toPlainText(), regex)
        line = QFontMetricsF(field.font()).lineSpacing()
        lines = (field.height() - field._frame()) / line
        self.assertLess(abs(lines - round(lines)), 1 / line + 1e-6)    # whole lines only
        self.assertTrue(field.MIN_LINES <= round(lines) <= field.MAX_LINES)
        self.assertNotIn("!\n^", field.document().toPlainText())
        field.selectAll()
        self.assertEqual(field.createMimeDataFromSelection().text(), regex)

    @tests.needs_regex_data
    def test_tablet_builder(self):
        from windhover.ui.pages.regex_builder import EXCLUDE, WANT
        page, b = self.builder("tablet")
        self.assertEqual(b.result.toPlainText(), "")
        self.assertIn("Min: lowest roll", b.how_line.text())   # one hint line (v0.33.1)
        gold = self.mod_id(b, "#% increased Gold found in Map")
        chests = self.mod_id(b, "Map contains # additional Rare Chests")
        b.rarity["rare"].click()
        b.types["irradiated"].click()
        b.uses.setValue(5)
        b.mods.set_state(gold, WANT)
        b.mods.set_state(chests, EXCLUDE)
        T, data = self.engine("tablet")
        picks = T.Picks(rare=True, types=["irradiated"], uses_min=5, wanted=[gold],
                        unwanted=[chests])
        self.assertEqual(b.result.toPlainText(), T.build(picks, data))
        self.assertEqual(b.name.text(),
                         "Irradiated · Gold · Tablet")
        row = b.mods.rows[chests]
        b.mods.set_value(chests, 3)                  # a value wants the row
        self.assertEqual(row.state, WANT)
        picks = T.Picks(rare=True, types=["irradiated"], uses_min=5, wanted=[gold, chests],
                        values={chests: 3})
        self.assertEqual(b.result.toPlainText(), T.build(picks, data))
        self.assertIn("(≥ 3)", b.note.text())
        sections = [h.text().upper() for h, _ in b.mods.sections]   # the theme sets the case
        self.assertEqual(sections[0], "ANY TABLET TYPE")
        self.assertIn("BREACH", sections)
        b.save_button.click()
        self.assertEqual(self.app.regex_store().entries[-1].name,
                         "Irradiated · Gold (+1 more) · Tablet")
        b.reset()
        self.assertEqual(b.result.toPlainText(), "")
        self.assertIsNone(row.value())

    @tests.needs_regex_data
    def test_relic_builder(self):
        from windhover.ui.pages.regex_builder import EXCLUDE, WANT
        page, b = self.builder("relic")
        self.assertFalse(hasattr(b, "rarity"))            # no relic options besides the mods
        life, water, traps = (self.mod_id(b, t) for t in (
            "#% increased maximum Life", "Monsters have #% chance to drop double Sacred Water",
            "Traps deal #% reduced Damage"))
        R, data = self.engine("relic")
        b.mods.set_state(life, WANT)
        b.mods.set_state(water, WANT)
        self.assertEqual(b.result.toPlainText(), R.build(R.Picks(wanted=[life, water]), data))
        b.match.button("both").click()
        both = R.Picks(wanted=[life, water], match="both")
        self.assertEqual(b.result.toPlainText(), R.build(both, data))
        b.mods.set_state(traps, EXCLUDE)
        both.unwanted = [traps]
        self.assertEqual(b.result.toPlainText(), R.build(both, data))
        self.assertEqual([h.text().upper() for h, _ in b.mods.sections], ["PREFIXES", "SUFFIXES"])
        self.assertIsNone(b.mods.rows[self.mod_id(b, "+# metres to Dodge Roll distance")]
                          .value_edit)
        b.mods.set_value(life, 20)
        both.values = {life: 20}
        self.assertEqual(b.result.toPlainText(), R.build(both, data))
        b.reset()
        self.assertEqual(b.result.toPlainText(), "")
        self.assertEqual(b.match.value(), "any")

    @tests.needs_regex_data
    def test_item_builder_rare_and_magic(self):
        from windhover.ui.pages.regex_builder import EXCLUDE, WANT
        page, b = self.builder("item")
        from windhover.ui.widgets import SearchDropDown
        self.assertIsInstance(b.item_class, SearchDropDown)   # type to narrow the long lists
        self.assertIsInstance(b.base, SearchDropDown)
        b.item_class.setCurrentText("Rings")
        self.assertFalse(b.base.isVisibleTo(b))          # rare: no base, the match switch
        self.assertTrue(b.match.isVisibleTo(b))
        self.assertEqual([h.text().upper() for h, _ in b.mods.sections][:2],
                         ["PREFIXES", "SUFFIXES"])
        life, strength = "prefix|+# to maximum Life", "suffix|+# to Strength"
        I, data = self.engine("item")
        b.mods.set_state(life, WANT)
        b.mods.set_state(strength, WANT)
        picks = I.Picks(item_class="Rings", wanted=[life, strength])
        self.assertEqual(b.result.toPlainText(), I.build(picks, data))    # all
        b.match.button("any").click()
        picks.rare_mode = "any"
        self.assertEqual(b.result.toPlainText(), I.build(picks, data))
        b.mods.set_state(strength, EXCLUDE)
        picks.wanted, picks.unwanted = [life], [strength]
        self.assertEqual(b.result.toPlainText(), I.build(picks, data))
        self.assertIsNotNone(b.mods.rows[life].value_edit)
        b.mods.set_value(life, 100)
        picks.values = {life: 100}
        self.assertEqual(b.result.toPlainText(), I.build(picks, data))
        self.assertIn("Min: lowest roll", b.how_line.text())
        self.assertEqual(b.name.text(), "Rare Rings · +Maximum Life · Item")
        # magic: affix names, a base, the three switches
        b.rarity.button("magic").click()
        self.assertEqual(b.result.toPlainText(), "")       # the rare picks are gone
        self.assertTrue(b.base.isVisibleTo(b))
        self.assertFalse(b.match.isVisibleTo(b))
        self.assertNotIn("Min", b.how_line.text())          # magic: no minimums
        self.assertIn(("prefix", "Hale"), b.mods.rows)
        self.assertIsNone(b.mods.rows[("prefix", "Hale")].value_edit)
        b.base.setCurrentText("Gold Ring")
        b.mods.set_state(("prefix", "Hale"), WANT)
        magic = I.Picks(item_class="Rings", rarity="magic", base="Gold Ring",
                        magic_wanted=[("prefix", "Hale")])
        self.assertEqual(b.result.toPlainText(), I.build(magic, data))
        b.both.click()
        magic.only_if_both = True
        self.assertEqual(b.result.toPlainText(), I.build(magic, data))
        self.assertEqual(b.name.text(), "Magic Gold Ring · Hale · Item")
        b.save_button.click()
        self.assertEqual(self.app.regex_store().entries[-1].name, "Magic Gold Ring · Hale · Item")
        b.item_class.setCurrentText("Amulets")             # a new class: its own mods
        self.assertEqual(b.mods.wanted(), [])
        b.reset()
        self.assertEqual(b.rarity.value(), "rare")
        self.assertFalse(b.both.isChecked())
        self.assertEqual(b.result.toPlainText(), "")

    @tests.needs_regex_data
    def test_item_builder_hides_unreleased_unless_asked(self):
        from PySide6.QtCore import Qt
        page, b = self.builder("item")
        classes = lambda: [b.item_class.itemText(i) for i in range(b.item_class.count())]
        bases = lambda: [b.base.itemText(i) for i in range(b.base.count())]
        self.assertFalse(b.unreleased.isChecked())
        self.assertEqual(len(classes()), 32)        # RePoE-fork 1.0.0.2.8 (shields as one class), the site of 2026-12-13
        for hidden in ("Daggers", "Claws", "Flails", "One Hand Axes", "Two Hand Axes"):
            self.assertNotIn(hidden, classes())
        b.item_class.setCurrentText("Rings")
        self.assertNotIn("Golden Hoop", bases())
        b.base.setCurrentText("Gold Ring")
        b.unreleased.click()                              # shown, the choice kept
        self.assertEqual(len(classes()), 37)
        self.assertEqual(b.item_class.currentText(), "Rings")
        self.assertEqual(b.base.currentText(), "Gold Ring")
        self.assertIn("Golden Hoop", bases())
        tip = Qt.ItemDataRole.ToolTipRole
        self.assertIn("Not in the game yet", b.base.itemData(bases().index("Golden Hoop"), tip))
        self.assertIsNone(b.base.itemData(bases().index("Gold Ring"), tip))
        b.item_class.setCurrentText("Daggers")
        self.assertIn("Not in the game yet",
                      b.item_class.itemData(classes().index("Daggers"), tip))
        self.assertTrue(b.mods.rows)                      # its mods are offered
        b.unreleased.click()                              # hidden again: back to a real class
        self.assertNotIn("Daggers", classes())
        self.assertEqual(b.item_class.currentText(), classes()[0])
        self.assertEqual(b.mods.wanted(), [])

    @tests.needs_regex_data
    def test_builder_tier_from_cannot_pass_to(self):
        page, b = self.builder()
        b.tier_max.setValue(10)
        b.tier_min.setValue(14)                           # capped at "to"
        self.assertEqual(b.tier_min.value(), 10)
        self.assertEqual(b.result.toPlainText(), '"ier 10"')

    @tests.needs_regex_data
    def test_builder_over_the_limit_is_an_error_but_can_be_saved(self):
        from windhover.ui.pages.regex_builder import WANT
        page, b = self.builder()
        b.match.button("all").click()                     # all of them: one term per mod
        for mod in b.data.mods:
            b.tick(mod.id, WANT)
        for spin in b.minimums.values():
            spin.setValue(86)
        text = b.result.toPlainText()
        self.assertGreater(len(text), 250)
        self.assertEqual(b.length.property("role"), "error")
        self.assertEqual(b.result.property("over"), "true")
        self.assertTrue(b.problem.isVisibleTo(b))
        self.assertIn("rejects a paste longer than 250", b.problem.text())
        self.assertFalse(b.copy_button.isEnabled())       # the game would reject it
        b.save()
        self.assertIn("too long", b.message.text())
        self.assertFalse(self.app.regex_store().entries[-1].usable(250))

    def test_switching_to_the_builder_keeps_unsaved_edits(self):
        page = self.page()
        entry = self.app.regex_store().add("Mine")
        page.refresh()
        page.open_entry(entry.id)
        page.note.setPlainText("typed")
        page.show_view("waystone")
        self.assertEqual(self.app.regex_store().entries[0].note, "typed")

    def all_builders(self):
        page = self.page()
        for key in ("waystone", "tablet", "relic", "item"):
            page.show_view(key)
        return page

    @tests.needs_regex_data
    def test_the_engine_pieces_are_kept_and_follow_their_inputs(self):
        """v0.71.5: what a kind's snippets are is worked out once and kept on disk under a
        hash of every input; a stale or broken file is worked out again."""
        import json
        import os
        from windhover.regex_engine import cache, tablet, waystone
        folder = cache.folder()
        self.assertIsNotNone(folder)
        self.assertNotEqual(folder, cache.USERDATA_DIR / "cache" / "regex_engine")  # tests
        computed = waystone.load().snippets                    # written (or read) once
        path = folder / "waystone.json"
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["key"], cache.key())
        self.assertEqual(stored["pieces"], computed)
        calls = []
        self.assertEqual(cache.pieces("waystone", lambda: calls.append(1) or {}), computed)
        self.assertEqual(calls, [])                            # read, not worked out
        # a stale key: worked out again and written again
        stored["key"] = "old"
        path.write_text(json.dumps(stored), encoding="utf-8")
        self.assertEqual(waystone.load().snippets, computed)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["key"], cache.key())
        path.write_text("not json", encoding="utf-8")          # broken: replaced
        self.assertEqual(waystone.load().snippets, computed)
        # the cached pieces are the same as working them out without the cache
        old = os.environ[cache.ENV]
        os.environ[cache.ENV] = "off"
        try:
            self.assertEqual(waystone.load().snippets, computed)
            self.assertEqual(tablet.load().snippets,
                             json.loads(json.dumps(tablet.load().snippets)))
        finally:
            os.environ[cache.ENV] = old
        names = {p.relative_to(cache.DATA_DIR.parent).as_posix() for p in cache.inputs()}
        for name in ("src/windhover/regex_engine/waystone.py", "data/regex_item_text.json",
                     "data/regex_own/Waystone.json", "data/regex_own/lines.json"):
            self.assertIn(name, names)

    @tests.needs_regex_data
    def test_the_other_text_is_shared_and_the_same_as_adding_it_line_by_line(self):
        from windhover.regex_engine import lines as L
        shared = L.Lines()
        L.add_outside(shared)
        alone = L.Lines()
        templates, singles = L.outside_templates()
        for t in templates:
            alone.add_template(t, key=L.line_key(t), plain=True, outside=True)
        for one in singles:
            alone.add(one, key=L.line_key(one), outside=True)
        self.assertEqual(list(shared.out_key_of.items()), list(alone.out_key_of.items()))

    def test_builders_stay_built_while_the_window_is_hidden(self):
        # v0.71.5 (the maintainer's prompt: they open fast now): no longer freed after 10 minutes
        page = self.all_builders()
        built = dict(page.builders)
        self.assertFalse(hasattr(page, "free_untouched_builders"))
        self.assertEqual(page.builders, built)

    # ---- the Saved page (v0.60.0) ----

    def saved_entries(self, n):
        store = self.app.regex_store()
        return [store.add(f"Entry {i}", regex=f'"e{i}"') for i in range(n)]

    def test_cards_are_grouped_by_wheel_page_with_the_pickers_slots(self):
        from windhover.ui.regex_picker import page_items
        page = self.page()
        entries = self.saved_entries(10)
        page.refresh()
        self.assertEqual([h.text() for h in page.grid.headings],
                         ["Wheel page 1", "Wheel page 2"])
        self.assertEqual(page.count.text(), "10 entries · 2 wheel pages")
        for number in (0, 1):
            shown = page_items(entries, number)
            self.assertEqual([page.cards[e.id].slot.text() for e in shown],
                             [str(i + 1) for i in range(len(shown))])
        self.assertEqual(page.cards[entries[8].id].slot.text(), "1")   # page 2, slot 1
        self.assertEqual(page.cards[entries[0].id].kind.text(), "Custom")
        self.assertFalse(page.editor.isVisibleTo(page))      # nothing open until a click

    def test_two_to_four_columns_from_the_width(self):
        from windhover.ui.pages.regex_saved import columns_for
        # one column only when two don't fit (the editor and the wheel beside, v0.71.4)
        self.assertEqual([columns_for(w) for w in (300, 471, 480, 726, 955, 956, 3000)],
                         [1, 1, 2, 3, 3, 4, 4])
        page = self.page()
        self.saved_entries(3)
        page.refresh()
        self.assertTrue(page.grid.set_width(1000))
        self.assertEqual(page.grid.columns, 4)
        self.assertFalse(page.grid.set_width(990))          # same columns: nothing rebuilt
        self.assertEqual(len(page.cards), 3)

    def test_dragging_and_alt_arrows_reorder_also_across_pages(self):
        from PySide6.QtTest import QTest
        page = self.page()
        e = self.saved_entries(10)
        store = self.app.regex_store()
        page.refresh()
        names = lambda: [x.name for x in store.entries]   # noqa: E731
        page._dropped(e[0].id, e[2].id, True)               # dropped on the right of #2
        self.assertEqual(names()[:3], ["Entry 1", "Entry 2", "Entry 0"])
        page._dropped(e[9].id, e[0].id, False)              # page 2 -> page 1, before #0
        self.assertEqual(names()[:4], ["Entry 1", "Entry 2", "Entry 9", "Entry 0"])
        page.grid.page_dropped.emit(e[1].id, 1)             # on "Wheel page 2": its slot 1
        self.assertEqual(store.entries[8].name, "Entry 1")
        self.assertEqual(page.cards[e[1].id].slot.text(), "1")
        card = page.cards[e[2].id]
        QTest.keyClick(card, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(store.entries[0].name, "Entry 2")
        QTest.keyClick(page.cards[e[2].id], Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(store.entries[page.grid.columns].name, "Entry 2")   # one row down
        self.assertFalse(hasattr(page, "up_button"))        # Move up / Move down are gone

    def test_closing_the_editor_asks_about_unsaved_changes(self):
        page = self.page()
        entry, = self.saved_entries(1)
        store = self.app.regex_store()
        page.refresh()
        page.open_entry(entry.id)
        self.assertTrue(page.editor.isVisibleTo(page))
        self.assertEqual(page.cards[entry.id].property("chosen"), "true")
        self.assertTrue(page.close_editor())                 # nothing changed: no question
        self.assertFalse(page.editor.isVisibleTo(page))
        answers = ["cancel", "discard", "save"]
        asked = []
        page.ask_unsaved = lambda: (asked.append(1), answers.pop(0))[1]
        for expected_note in ("", "kept"):
            page.open_entry(entry.id)
            page.note.setPlainText("kept")
            if not asked:
                page._esc.activated.emit()                   # Esc: cancel keeps it open
                self.assertTrue(page.editor.isVisibleTo(page))
                self.assertEqual(page.note.toPlainText(), "kept")
            page.close_button.click()
            self.assertFalse(page.editor.isVisibleTo(page))
            self.assertEqual(store.get(entry.id).note, expected_note)   # discard, then save
        self.assertEqual(len(asked), 3)

    def test_a_card_copies_its_regex_once_per_click(self):
        page = self.page()
        entry, = self.saved_entries(1)
        page.refresh()
        page.cards[entry.id].copy_button.click()
        self.assertEqual(self.writes, ['"e0"'])
        self.assertIn("Copied", page.status.text())
        self.assertIsNone(page.current_id)                   # Copy doesn't open it

    def test_add_creates_a_card_and_opens_it(self):
        page = self.page()
        page.add()
        entry, = self.app.regex_store().entries
        self.assertIn(entry.id, page.cards)
        self.assertEqual(page.current_id, entry.id)
        self.assertTrue(page.editor.isVisibleTo(page))

    def test_a_quiet_hint_only_with_few_entries(self):
        page = self.page()
        self.assertFalse(page.few_hint.isVisibleTo(page))    # none: the empty panel says it
        self.assertTrue(page.empty.isVisibleTo(page))
        self.saved_entries(2)
        page.refresh()
        self.assertTrue(page.few_hint.isVisibleTo(page))
        self.saved_entries(2)
        page.refresh()
        self.assertFalse(page.few_hint.isVisibleTo(page))

    def test_the_wheel_preview_shows_the_chosen_page(self):
        page = self.page()
        e = self.saved_entries(9)
        page.refresh()
        self.assertEqual(page.preview_label.text(), "Wheel page 1 of 2")
        page.open_entry(e[8].id)
        self.assertEqual(page.preview_label.text(), "Wheel page 2 of 2")
        self.assertEqual(page.preview.page, 1)
        self.assertEqual(page.grid.headings[1].property("chosen"), "true")
        picture = page.preview._render()
        self.assertFalse(picture.isNull())
        self.assertLessEqual(picture.deviceIndependentSize().width(), page.preview.width())
        self.assertFalse(page.preview._picker.isVisible())  # never shown, only painted
        page.grid.page_clicked.emit(0)
        self.assertEqual(page.preview.page, 0)

    def test_the_wheel_preview_is_large_and_its_labels_never_small(self):
        """v0.71.4 (the maintainer's report: about 130 px, unreadable): at least 260 px, growing
        with the room up to the in-game 620 px; labels at least the small text size, long
        ones cut at the end with "…"."""
        from windhover.ui.pages.regex_saved import (PREVIEW_MAX, PREVIEW_MIN, WheelPreview,
                                                    preview_side)
        from windhover.ui.regex_picker import LABEL_LINES
        self.assertEqual(preview_side(500, 900), PREVIEW_MIN)        # little room: 260
        self.assertEqual(preview_side(1000, 900), 420)               # 42 % of the width
        self.assertEqual(preview_side(1000, 300), 300)               # never taller
        self.assertEqual(preview_side(3000, 2000), PREVIEW_MAX)
        names = ["T15–16 · corrupted · Extra Cold (+2 more) · Waystone",
                 "Delirium waystones with pack size and rarity", "Irradiated · Gold · Tablet",
                 "Rare Rings · +Maximum Life · Item", "Relic · Sanctum Honour · Relic",
                 "Breach · Splinters · Tablet", "Magic Belts · Hale · Item", "Vendor"]
        kinds = ["Waystone", "", "Tablet", "Item", "Relic", "Tablet", "Item", ""]
        store = self.app.regex_store()
        entries = [store.add(n, regex='"x"', kind=k) for n, k in zip(names, kinds)]
        preview = WheelPreview()
        preview.label_px = 12
        for count in (1, 3, 8):
            for side in (PREVIEW_MIN, 300, 400, PREVIEW_MAX):
                preview.set_side(side)
                preview.resize(side, side)
                preview.show_page(entries[:count], 250, 0, "blue")
                self.assertFalse(preview._render().isNull())
                picker = preview.picker()
                self.assertEqual(picker.size_px, side)                # drawn at its size
                for i, entry in enumerate(entries[:count]):
                    width = picker.label_box(i).width()
                    lines, px = picker._label_lines(entry, width, True)
                    self.assertGreaterEqual(px, 12, (count, side, entry.name))
                    self.assertLessEqual(len(lines), LABEL_LINES)
                    if " ".join(lines).replace("…", "").split() != entry.wheel_label.split():
                        # cut where it was shortened, never silently
                        self.assertTrue(any(x.endswith("…") for x in lines),
                                        (count, side, lines))
        preview.close()

    def test_hovering_a_slot_marks_its_card_and_a_card_lifts_its_slot(self):
        page = self.page()
        entries = self.saved_entries(10)
        page.refresh()
        page.resize(1200, 700)
        page.show()
        QApplication.processEvents()
        self.assertGreaterEqual(page.preview.width(), 260)
        page.preview.slot_hovered.emit(entries[2].id)
        self.assertEqual(page.cards[entries[2].id].property("linked"), "true")
        self.assertEqual(page.cards[entries[1].id].property("linked"), "false")
        self.assertEqual(page.preview_name.text(), entries[2].name)
        page.preview.slot_hovered.emit("")
        self.assertEqual(page.cards[entries[2].id].property("linked"), "false")
        # a slot under the mouse is the entry the picker would copy there
        picker = page.preview.picker()
        box = picker.label_box(3)
        self.assertEqual(page.preview.entry_at(box.center()), entries[3].id)
        # a card on the second wheel page shows that page and lifts its slot
        page.cards[entries[9].id].hovered.emit(entries[9].id)
        self.assertEqual((page.preview.page, page.preview.lit), (1, entries[9].id))
        self.assertEqual(page.preview.picker().hover, 1)
        page.cards[entries[9].id].hovered.emit("")
        self.assertEqual((page.preview.page, page.preview.lit), (0, None))
        # the editor open beside: the wheel still at least 260 px
        page.open_entry(entries[0].id)
        QApplication.processEvents()
        self.assertGreaterEqual(page.preview.width(), 260)
        self.assertTrue(page.preview_box.isVisibleTo(page))
        # no room for one column of cards beside both: the wheel steps aside, then back
        page.resize(760, 600)
        QApplication.processEvents()
        self.assertFalse(page.preview_box.isVisibleTo(page))
        page.close_editor()
        QApplication.processEvents()
        self.assertTrue(page.preview_box.isVisibleTo(page))
        self.assertGreaterEqual(page.preview.width(), 260)
        page.close()

    @tests.needs_regex_data
    def test_open_in_builder_brings_back_the_picks_and_saves_to_the_entry(self):
        from windhover.ui.pages.regex_builder import WANT
        page, b = self.builder()
        store = self.app.regex_store()
        b.tier_min.setValue(15)
        b.corrupted.button("yes").click()
        b.minimums["monster_effectiveness"].setValue(86)
        b.tick(self.mod_id(b, ARMOURED), WANT)
        regex, name = b.result.toPlainText(), b.name.text()
        entry_id = b.save()
        entry = store.get(entry_id)
        self.assertEqual(entry.builder_tab, "waystone")
        b.reset()
        self.assertEqual(b.result.toPlainText(), "")
        page.select_entry(entry_id)
        self.assertTrue(page.builder_button.isVisibleTo(page))
        self.assertEqual(page.builder_button.text(), "Open in Waystones builder")
        self.assertTrue(page.open_in_builder())
        self.assertIs(page.views.currentWidget(), b)
        self.assertEqual(b.result.toPlainText(), regex)
        self.assertEqual((b.tier_min.value(), b.minimums["monster_effectiveness"].value()),
                         (15, 86))
        self.assertEqual(b.mods.rows[self.mod_id(b, ARMOURED)].state, WANT)
        self.assertEqual(b.name.text(), name)
        self.assertEqual(b.save_button.text(), "Save to entry")
        b.tick(self.mod_id(b, FLASK), WANT)
        self.assertEqual(b.save(), entry_id)                 # updates it, nothing new
        self.assertEqual(len(store.entries), 1)
        self.assertEqual(store.get(entry_id).regex, b.result.toPlainText())
        b.reset()
        self.assertEqual(b.save_button.text(), "Save as entry")   # Reset unlinks it
        hand = store.add("By hand", regex='"x"')
        page.select_entry(hand.id)
        self.assertFalse(page.builder_button.isVisibleTo(page))
        self.assertFalse(page.open_in_builder())

    @tests.needs_regex_data
    def test_an_entry_without_picks_gets_them_from_its_regex_only_when_exact(self):
        """v0.71.6: an entry saved before picks were stored is worked out with our engine;
        "Open in builder" only when the engine writes the same regex again, else why not."""
        from windhover.ui.pages.regex_builder import WANT
        page, b = self.builder()
        store = self.app.regex_store()
        b.tier_min.setValue(14)
        b.corrupted.button("no").click()
        b.tick(self.mod_id(b, ARMOURED), WANT)
        regex = b.result.toPlainText()
        b.reset()
        old = store.add("Older entry", regex=regex, kind="Waystone")   # no picks stored
        self.assertEqual(old.builder_tab, "")
        page.select_entry(old.id)
        self.assertTrue(page.builder_button.isVisibleTo(page))
        self.assertFalse(page.builder_note.isVisibleTo(page))
        self.assertEqual(store.get(old.id).builder_tab, "waystone")   # stored for next time
        self.assertTrue(page.open_in_builder())
        self.assertEqual(b.result.toPlainText(), regex)
        self.assertEqual(b.tier_min.value(), 14)
        self.assertEqual(b.mods.rows[self.mod_id(b, ARMOURED)].state, WANT)
        # Save updates that entry; "Save as new" adds one and then saves to it
        self.assertTrue(b.save_new_button.isVisibleTo(b))
        b.tick(self.mod_id(b, FLASK), WANT)
        self.assertEqual(b.save(), old.id)
        self.assertEqual(len(store.entries), 1)
        b.tier_min.setValue(15)
        new_id = b.save(as_new=True)
        self.assertNotEqual(new_id, old.id)
        self.assertEqual(len(store.entries), 2)
        self.assertNotEqual(store.get(old.id).regex, b.result.toPlainText())
        self.assertEqual(b.linked_entry, new_id)
        b.reset()
        self.assertFalse(b.save_new_button.isVisibleTo(b))
        # a regex the engine would write otherwise: no button, the reason, nothing stored
        other = store.add("Hand made", regex=regex + ' "x"', kind="Waystone")
        page.select_entry(other.id)
        self.assertFalse(page.builder_button.isVisibleTo(page))
        self.assertTrue(page.builder_note.isVisibleTo(page))
        self.assertTrue(page.builder_note.text().startswith("No “Open in builder”: "))
        self.assertEqual(store.get(other.id).builder_tab, "")

    @tests.needs_regex_data
    def test_every_builder_restores_what_it_saved(self):
        page = self.page()
        store = self.app.regex_store()
        for key in ("tablet", "relic", "item"):
            page.show_view(key)
            b = page.builders[key]
            for k in b.mods.visible_keys()[:2]:
                b.mods.set_state(k, 1)
            regex = b.regex()
            self.assertTrue(regex, key)
            entry_id = b.save()
            self.assertEqual(store.get(entry_id).builder_tab, key)
            b.reset()
            page.select_entry(entry_id)
            self.assertTrue(page.open_in_builder(), key)
            self.assertEqual(b.regex(), regex, key)
            self.assertEqual(b.save_button.text(), "Save to entry")

    def test_settings_picker_size_applies_to_the_next_opening(self):
        from windhover.config.settings import Settings
        from windhover.ui.pages.settings import SettingsPage
        from windhover.ui.regex_picker import BASE_PX as SIZE   # 100 % (v0.37.4)
        page = SettingsPage(self.app)
        page.refresh()
        self.assertEqual(page.picker_size.value(), 100)
        page.picker_size.setValue(120)
        self.assertEqual(Settings.load(self.app.settings_path).picker_size, 120)
        self.app.toggle_regex_picker()
        self.assertEqual(self.app.regex_picker.width(), round(SIZE * 1.2))
        self.app.toggle_regex_picker()

    def test_settings_saves_the_picker_key(self):
        from windhover.ui.pages.settings import SettingsPage
        from PySide6.QtGui import QKeySequence
        page = SettingsPage(self.app)
        page.refresh()
        self.assertEqual(page.hotkey_text(page.regex_key), "Ctrl+Alt+R")
        page.regex_key.setKeySequence(QKeySequence("F8"))
        self.assertTrue(page.save())
        self.assertEqual(self.app.settings.hotkey_regex_picker, "F8")


if __name__ == "__main__":
    unittest.main()
