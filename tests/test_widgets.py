"""Drop-downs ignore the mouse wheel unless their list is open (v0.18.5)."""
import os
import re
import unittest
from pathlib import Path

import tests  # noqa: F401

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget
except ImportError:  # pragma: no cover
    QApplication = None

SRC = Path(__file__).resolve().parents[1] / "src" / "windhover"


def wheel(widget, delta=-120):
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    return QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta),
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                       Qt.ScrollPhase.NoScrollPhase, False)


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class DropDownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_wheel_over_a_closed_drop_down_changes_nothing_and_scrolls_the_page(self):
        from windhover.ui.widgets import DropDown
        page = QWidget()
        col = QVBoxLayout(page)
        combo = DropDown()
        combo.addItems(["A", "B", "C"])
        col.addWidget(combo)
        col.addSpacing(2000)
        area = QScrollArea()
        area.setWidget(page)
        area.resize(300, 200)
        area.show()
        self.qt.processEvents()
        combo.setCurrentIndex(1)
        event = wheel(combo)
        QApplication.sendEvent(combo, event)
        self.assertEqual(combo.currentIndex(), 1)
        self.assertFalse(event.isAccepted())   # not consumed: the scroll area takes it
        area.close()

    def test_wheel_works_while_the_list_is_open(self):
        from windhover.ui.widgets import DropDown
        combo = DropDown()
        combo.addItems(["A", "B", "C"])
        combo.show()

        class OpenList:   # a real popup crashes some offscreen runs: stand-in for "open"
            def isVisible(self):
                return True
        combo.view = lambda: OpenList()
        event = wheel(combo)
        QApplication.sendEvent(combo, event)
        self.assertTrue(event.isAccepted())   # handled by the combo itself, not passed on
        combo.close()

    def test_search_drop_down_narrows_as_you_type_and_only_changes_on_a_pick(self):
        from PySide6.QtTest import QTest
        from windhover.ui.widgets import SearchDropDown
        combo = SearchDropDown()
        names = ["Amulets", "Body Armours", "Bows", "Gloves", "One Hand Maces", "Rings",
                 "Two Hand Maces", "Wands"] + [f"Filler {i}" for i in range(30)]
        combo.addItems(names)
        combo.setCurrentIndex(0)
        picks = []
        combo.currentIndexChanged.connect(picks.append)
        combo.show()
        self.assertTrue(combo.isEditable())
        self.assertEqual(combo.maxVisibleItems(), 10)               # small, scrollable list
        self.assertEqual(combo.suggestions("mace"), ["One Hand Maces", "Two Hand Maces"])
        self.assertEqual(combo.suggestions("  BOW "), ["Bows"])      # any part, any case
        completer = combo.completer()
        completer.setCompletionPrefix("mace")
        self.assertEqual(completer.completionCount(), 2)            # what the popup shows
        completer.setCompletionPrefix("filler 2")
        self.assertEqual(completer.completionCount(), 11)           # Filler 2, 20-29
        # typing half a name changes nothing: the entry only changes on a pick
        combo.lineEdit().setText("Bo")
        self.assertEqual((combo.currentText(), picks), ("Amulets", []))
        combo.lineEdit().editingFinished.emit()                      # Enter on text that isn't an entry
        self.assertEqual((combo.currentText(), combo.lineEdit().text(), picks),
                         ("Amulets", "Amulets", []))
        combo.lineEdit().setText("rings")                            # exactly an entry, any case
        combo.lineEdit().editingFinished.emit()
        self.assertEqual((combo.currentText(), combo.lineEdit().text()), ("Rings", "Rings"))
        self.assertEqual(len(picks), 1)
        combo.setCurrentText("Wands")
        self.assertEqual(combo.currentText(), "Wands")
        # the wheel is ignored like for every drop-down
        event = wheel(combo)
        QApplication.sendEvent(combo, event)
        self.assertEqual(combo.currentText(), "Wands")
        combo.close()

    def test_every_drop_down_in_the_app_is_a_drop_down(self):
        offenders = []
        for path in SRC.rglob("*.py"):
            if path.name == "widgets.py":
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\bQComboBox\(|import .*\bQComboBox\b|^\s+QComboBox,", line):
                    offenders.append(f"{path.name}:{number}")
        self.assertEqual(offenders, [], "use ui.widgets.DropDown (ignores the wheel)")


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class DropDownLookTests(unittest.TestCase):
    """Styled drop-downs (1.0.0.31, the maintainer's request of 2026-12-15): the text fields'
    height and frame, a chevron in the theme's colour for each state, the open list in
    the theme. The pages' rows at the smallest window: tests/test_ui.py's layout checks."""

    @classmethod
    def setUpClass(cls):
        from windhover.ui import theme
        cls.qt = QApplication.instance() or QApplication([])
        theme.apply_app(cls.qt)

    def window(self, key):
        from PySide6.QtWidgets import QHBoxLayout, QLineEdit
        from windhover.ui.styles import main_qss
        from windhover.ui.themes import THEMES
        from windhover.ui.widgets import DropDown, SearchDropDown
        t = THEMES[key]
        w = QWidget()
        w.window_theme = t
        w.setStyleSheet(main_qss(t))
        row = QHBoxLayout(w)
        edit, box, search = QLineEdit("text"), DropDown(), SearchDropDown()
        box.addItems([f"Entry {i}" for i in range(20)])
        search.addItems(["Alpha", "Beta", "Gamma"])
        for x in (edit, box, search):
            row.addWidget(x)
        w.show()
        self.qt.processEvents()
        self.addCleanup(w.close)
        return t, edit, box, search

    @staticmethod
    def chevron_pixels(box):
        """The colours drawn in the chevron's square (not the box's own background)."""
        from PySide6.QtGui import QColor
        img = box.grab().toImage()
        r = box.chevron_rect().toAlignedRect()
        background = QColor(img.pixel(r.left() - 2, 2)).name()
        found = set()
        for x in range(r.left(), r.right() + 1):
            for y in range(r.top(), r.bottom() + 1):
                c = QColor(img.pixel(x, y)).name()
                if c != background:
                    found.add(c)
        return found

    def test_the_height_of_the_text_field_beside_it_in_every_theme(self):
        for key in ("gold", "blue", "violet"):
            _, edit, box, search = self.window(key)
            with self.subTest(key):
                self.assertEqual(box.height(), edit.height())
                self.assertEqual(search.height(), edit.height())
                self.assertEqual(box.sizeHint().height(), edit.sizeHint().height())

    def test_the_chevron_takes_the_themes_colour_for_each_state(self):
        for key in ("gold", "blue", "violet"):
            t, _, box, search = self.window(key)
            for drop in (box, search):
                with self.subTest(key, box=type(drop).__name__):
                    self.assertIn(t.muted, self.chevron_pixels(drop))
                    drop.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
                    self.assertEqual(drop.chevron_colour(), t.text)
                    self.assertIn(t.text, self.chevron_pixels(drop))
                    drop.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
                    drop.setEnabled(False)
                    self.assertEqual(drop.chevron_colour(), t.disabled)
                    self.assertIn(t.disabled, self.chevron_pixels(drop))
                    drop.setEnabled(True)
            box.window().activateWindow()
            box.setFocus()
            self.qt.processEvents()
            if box.hasFocus():   # focus needs an active window, which offscreen may refuse
                self.assertEqual(box.chevron_colour(), t.accent_hi)

    def test_the_chevrons_room_stays_free_of_text(self):
        from windhover.ui.styles import ARROW_ROOM
        _, _, box, search = self.window("gold")
        for drop in (box, search):
            r = drop.chevron_rect()
            self.assertGreaterEqual(r.left(), drop.width() - ARROW_ROOM - 1)
            self.assertLessEqual(r.right(), drop.width())
        self.assertLessEqual(search.lineEdit().geometry().right(), search.width() - ARROW_ROOM)

    def test_the_open_list_is_in_the_theme_with_its_scroll_bar(self):
        from unittest import mock
        from PySide6.QtWidgets import QComboBox
        from windhover.ui.styles import dropdown_qss, list_qss
        t, _, box, _ = self.window("blue")
        sheet = dropdown_qss(t)
        self.assertIn("combobox-popup: 0", sheet)   # below the box, the row limit holds
        self.assertIn(f"QComboBox QAbstractItemView {{ background: {t.raised}", sheet)
        self.assertIn(f"QComboBox QAbstractItemView::item:selected {{ background: {t.accent_dim}",
                      sheet)
        self.assertIn("QComboBox QAbstractItemView QScrollBar::handle:vertical", sheet)
        self.assertIn(f"QListView {{ background: {t.raised}", list_qss(t))
        # Qt switched the list's bar off when the box was made; opening turns it back on
        # (a real popup crashes some offscreen runs: the base class's showPopup is a stand-in)
        box.view().setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        with mock.patch.object(QComboBox, "showPopup") as shown:
            box.showPopup()
        shown.assert_called_once()
        self.assertEqual(box.view().verticalScrollBarPolicy(),
                         Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def test_the_search_suggestions_take_the_boxs_theme(self):
        from windhover.ui.styles import list_qss
        for key in ("gold", "violet"):
            t, _, _, search = self.window(key)
            search.style_suggestions()
            self.assertEqual(search.completer().popup().styleSheet(), list_qss(t))

    def test_lists_open_without_the_slide_in(self):
        self.assertFalse(QApplication.isEffectEnabled(Qt.UIEffect.UI_AnimateCombo))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class OwnedTimerTests(unittest.TestCase):
    """Review T-1 (v0.76.9): a single-shot timer without an owner still fires after its
    window was deleted ("Internal C++ object already deleted", 82 tracebacks per suite run);
    with the window as its context Qt drops the call."""

    def test_every_single_shot_has_its_owner(self):
        bare = []
        for path in SRC.rglob("*.py"):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "singleShot(" in line and not re.search(r"singleShot\(\w+, self, ", line):
                    bare.append(f"{path.relative_to(SRC)}:{n}: {line.strip()}")
        self.assertEqual(bare, [])

    @unittest.skipIf(QApplication is None, "PySide6 not installed")
    def test_a_deleted_windows_call_is_dropped(self):
        from PySide6.QtCore import QCoreApplication, QEvent, QTimer
        app = QApplication.instance() or QApplication([])
        calls = []

        class Window(QWidget):
            def refit(self):
                calls.append(self.width())   # raised on a deleted window before
        window = Window()
        QTimer.singleShot(0, window, window.refit)
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        self.assertEqual(calls, [])


class WrappedTests(unittest.TestCase):
    """kit.Wrapped (v0.48.2) grows to every line its width needs, and since v0.52.1 shrinks
    back when the width grows again: QLabel's height-for-width never went below the
    minimum height Wrapped sets itself, so a name once squeezed stayed tall (the Gold
    theme's Mixes table at 1280 wide)."""

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_shrinks_back_when_wider(self):
        from PySide6.QtWidgets import QLabel
        from windhover.ui import kit
        for text in ("Fire res + Crit dmg +3, max 10 div",
                     "a <b>bold</b> name that wraps somewhere in the middle"):
            name = kit.Wrapped(text)
            plain = QLabel(text)
            if "<b>" in text:            # plain unless it asks for formatting (1.0.15.3)
                name.setTextFormat(Qt.TextFormat.RichText)
            plain.setWordWrap(True)
            plain.setFont(name.font())
            one = plain.heightForWidth(2000)
            name.show()                  # offscreen: resize events only reach a shown one
            self.addCleanup(name.deleteLater)
            name.resize(40, 10)          # squeezed: many lines, a tall minimum height
            self.assertGreater(name.minimumHeight(), 2 * one)
            name.resize(2000, name.minimumHeight())
            self.assertLessEqual(name.minimumHeight(), one + 1, text)
            for width in (40, 90, 150, 260, 500):
                self.assertLessEqual(abs(name.heightForWidth(width)
                                         - plain.heightForWidth(width)), 1, (text, width))


if __name__ == "__main__":
    unittest.main()
