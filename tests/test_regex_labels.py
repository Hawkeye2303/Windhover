"""Wheel labels, kinds, full names in the centre and duplicate warnings (v0.19.0)."""
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401

try:
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

from windhover.regex_store import RegexEntry, RegexStore, name_with_kind, strip_kind

NAMES = ["Expedition bosses in ice", "Expedition bosses in fire", "Expedition bosses in lightning",
         "Expedition bosses in chaos"]


class StoreLabelTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "regex.json"

    def test_kind_goes_last_and_the_wheel_label_falls_back_to_the_name_without_it(self):
        name = name_with_kind("Expedition bosses in ice", "Tablet")
        self.assertEqual(name, "Expedition bosses in ice · Tablet")
        self.assertEqual(strip_kind(name, "Tablet"), "Expedition bosses in ice")
        self.assertEqual(strip_kind(name, "Relic"), name)            # another kind: untouched
        self.assertEqual(name_with_kind("", "Tablet"), "Tablet")
        entry = RegexEntry("1", name, regex='"a"', kind="Tablet")
        self.assertEqual(entry.wheel_label, "Expedition bosses in ice")
        entry.label = "  Ice bosses "
        self.assertEqual(entry.wheel_label, "Ice bosses")           # the label wins
        self.assertEqual(RegexEntry("2", "Hand made").wheel_label, "Hand made")

    def test_label_and_kind_persist_and_old_files_still_load(self):
        store = RegexStore(self.path)
        e = store.add("A · Tablet", "n", '"a"', label="Short", kind="Tablet")
        store.update(e.id, name="B · Tablet", note="", regex='"b"')   # label kept when not given
        again = RegexStore(self.path).get(e.id)
        self.assertEqual((again.label, again.kind, again.name), ("Short", "Tablet", "B · Tablet"))
        store.update(e.id, name="B", note="", regex='"b"', label="")
        self.assertEqual(RegexStore(self.path).get(e.id).label, "")
        self.path.write_text('{"entries": [{"id": "x", "name": "Old", "regex": "\\"o\\""}]}',
                             encoding="utf-8")
        old = RegexStore(self.path).entries[0]
        self.assertEqual((old.label, old.kind, old.wheel_label), ("", "", "Old"))

    def test_find_duplicate(self):
        store = RegexStore(self.path)
        a = store.add("A", regex='"a"')
        b = store.add("B", regex='"b"')
        store.add("Empty")
        self.assertIs(store.find_duplicate('"a"'), a)
        self.assertIs(store.find_duplicate('"a"\r\n'), a)           # line breaks don't count
        self.assertIsNone(store.find_duplicate('"a"', exclude_id=a.id))
        self.assertIs(store.find_duplicate('"b"', exclude_id=a.id), b)
        self.assertIsNone(store.find_duplicate(""))                  # empty never counts
        self.assertIsNone(store.find_duplicate('"c"'))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class LabelFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def fit(self, text, width=110, base=13):
        from windhover.ui import theme
        from windhover.ui.regex_picker import fit_label
        return fit_label(text, theme.FONT, base, width)

    def test_short_names_stay_as_they_are(self):
        lines, px = self.fit("Eff waystones", width=140)
        self.assertEqual((" ".join(lines), px), ("Eff waystones", 13))

    def test_up_to_three_lines_then_a_smaller_font_then_the_middle_goes(self):
        lines, px = self.fit("Expedition bosses in ice")
        self.assertLessEqual(len(lines), 3)
        self.assertEqual(" ".join(lines), "Expedition bosses in ice")   # nothing lost
        lines, px = self.fit("Expedition bosses in ice and lightning with extra "
                             "pack size and rarity on top")
        self.assertLessEqual(len(lines), 3)
        self.assertLess(px, 13)                                         # shrunk first
        text = " ".join(lines)
        self.assertIn("…", text)
        self.assertTrue(text.startswith("Expedition") and text.endswith("top"),
                        text)                                           # middle cut, ends kept
        self.assertNotEqual(self.fit("Tablets: Expedition bosses in ice and a very long "
                                     "tail of words that goes on and on and on and on")[0], [])

    def test_names_that_used_to_look_the_same_differ_now(self):
        labels = {" ".join(self.fit(n)[0]) for n in NAMES}
        self.assertEqual(len(labels), len(NAMES))
        for n in NAMES:
            self.assertIn(n.split()[-1], " ".join(self.fit(n)[0]))     # the ending is visible

    def test_a_long_word_is_broken_instead_of_overflowing(self):
        from windhover.ui import theme
        from windhover.ui.regex_picker import wrap_text
        from PySide6.QtGui import QFont, QFontMetrics
        font = QFont(theme.FONT)
        font.setPixelSize(13)
        metrics = QFontMetrics(font)
        lines = wrap_text("W" * 60, metrics, 100)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(metrics.horizontalAdvance(l) <= 100 for l in lines))
        self.assertEqual("".join(lines), "W" * 60)


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class PickerLabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_the_centre_shows_the_whole_name_wrapped_never_cut(self):
        from windhover.ui.regex_picker import RegexPicker
        picker = RegexPicker(write=lambda h, t: True)
        name = "Tablets: Expedition bosses in ice and fire and lightning · Tablet"
        picker.entries = [RegexEntry("1", name, "Expedition; with: Expeditions contain # "
                                     "Additional Bosses encased in ice in Map", '"a"',
                                     kind="Tablet")]
        picker.hover = 0
        head, body, _ = picker.centre_text()
        name = name.removesuffix(" · Tablet")             # the kind is the caption above it
        self.assertEqual(head, name)
        self.assertEqual(picker.centre_caption(), "Tablet")
        n = picker.inner
        lines, body_lines, head_px, _ = picker.centre_layout(head, body, 2 * n - 24, 2 * n - 40)
        self.assertEqual(" ".join(lines), name)          # every word, no ellipsis
        self.assertGreater(len(lines), 1)
        self.assertNotIn("…", " ".join(lines))
        # a name that doesn't fit at 13 px shrinks the text rather than cutting the name
        # (60 words: the 620 px wheel of v0.37.4 fits the 30 of before at full size)
        huge = "Name " * 60
        lines, _, px, _ = picker.centre_layout(huge.strip(), "", 2 * n - 24, 2 * n - 40)
        self.assertEqual(" ".join(lines), huge.strip())
        self.assertLess(px, 13)
        picker.close_picker()
