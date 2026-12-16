"""The app's one number field (v0.59.0, ui/number_field.py): the unit is only drawn, focusing
selects the number, no leading zeros, empty goes back to the default (or stays empty when
optional), and every number field of the app is one."""
import re
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    HAVE_QT = True
except ImportError:   # pragma: no cover
    HAVE_QT = False

SRC = Path(__file__).resolve().parents[1] / "src" / "windhover"


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class NumberFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def field(self, **options):
        from windhover.ui.number_field import NumberField
        holder = QWidget()
        self.addCleanup(holder.deleteLater)
        field = NumberField(**options)
        field.setParent(holder)
        holder.show()
        self.addCleanup(holder.close)
        return field

    def type_into(self, field, text):
        field.setFocus()
        QApplication.processEvents()           # the focus selects the number (one shot)
        QApplication.processEvents()
        QTest.keyClicks(field, text)

    def test_the_unit_is_drawn_never_typed(self):
        f = self.field(value=0, unit="%", minimum=0, maximum=999)
        self.assertEqual(f.text(), "0")                  # only the number
        self.assertGreater(f.textMargins().right(), 0)   # room kept for the unit
        f.grab()                                         # paints without error
        QTest.keyClicks(f, "%a ")
        self.assertNotIn("%", f.text())
        self.assertNotIn("a", f.text())

    def test_focus_selects_the_number_so_typing_replaces_it(self):
        f = self.field(value=0, unit="%", minimum=0, maximum=999)
        seen = []
        f.value_changed.connect(seen.append)
        self.type_into(f, "46")
        self.assertEqual(f.text(), "46")                 # never "046"
        self.assertEqual(f.value(), 46)
        self.assertEqual(seen[-1], 46)

    def test_no_leading_zeros(self):
        f = self.field(value=0, minimum=0, maximum=9999)
        f.setFocus()
        f.end(False)
        QTest.keyClicks(f, "05")
        self.assertEqual(f.text(), "5")
        g = self.field(value=None, optional=True, decimals=2)
        QTest.keyClicks(g, "0.5")
        self.assertEqual(g.text(), "0.5")                # a point keeps its zero
        self.assertEqual(g.value(), 0.5)

    def test_empty_goes_back_to_the_default_and_an_optional_field_stays_empty(self):
        f = self.field(value=12, minimum=0, maximum=99)
        f.setFocus()
        f.selectAll()
        QTest.keyClick(f, Qt.Key.Key_Backspace)
        self.assertEqual(f.value(), 0)                   # the value at once
        f.clearFocus()
        f.editingFinished.emit()
        self.assertEqual(f.text(), "0")                  # the text when left
        tier = self.field(value=5, minimum=1, maximum=16)
        tier.selectAll()
        QTest.keyClick(tier, Qt.Key.Key_Backspace)
        tier.editingFinished.emit()
        self.assertEqual((tier.text(), tier.value()), ("1", 1))
        opt = self.field(value=7, optional=True)
        opt.selectAll()
        QTest.keyClick(opt, Qt.Key.Key_Backspace)
        opt.editingFinished.emit()
        self.assertEqual((opt.text(), opt.value()), ("", None))

    def test_range_steps_and_the_wheel_only_with_focus(self):
        f = self.field(value=15, minimum=1, maximum=16)
        f.selectAll()
        QTest.keyClicks(f, "99")
        self.assertEqual(f.value(), 16)                  # past the top: the top
        f.setValue(10)
        f.setFocus()
        QTest.keyClick(f, Qt.Key.Key_Up)
        self.assertEqual(f.value(), 11)
        QTest.keyClick(f, Qt.Key.Key_Down)
        QTest.keyClick(f, Qt.Key.Key_Down)
        self.assertEqual(f.value(), 9)
        f.setMinimum(12)
        self.assertEqual(f.value(), 12)

    def test_set_value_is_quiet_and_set_value_with_a_signal_tells(self):
        f = self.field(value=1, minimum=0, maximum=10)
        seen = []
        f.value_changed.connect(seen.append)
        f.set_value(3)
        self.assertEqual(seen, [])
        f.setValue(4)
        self.assertEqual(seen, [4])

    def test_spin_keeps_qspinboxs_names(self):
        from windhover.ui.number_field import Spin
        holder = QWidget()
        self.addCleanup(holder.deleteLater)
        s = Spin(0, 999, 0, " %", width=62)
        s.setParent(holder)
        seen = []
        s.valueChanged.connect(seen.append)
        s.setValue(25)
        self.assertEqual((s.value(), s.unit, seen), (25, "%", [25]))


class EveryNumberFieldIsOneTests(unittest.TestCase):
    def test_no_spin_boxes_or_own_number_validators_are_left(self):
        """Every number field of the app is ui/number_field.py's (the maintainer's rule of
        2026-12-10): no QSpinBox / QDoubleSpinBox and no number validator elsewhere.
        Exception: the Runs page's "Load N pictures" count (a plain count without unit,
        with its arrows)."""
        allowed = {("ui/pages/runs.py", "QSpinBox")}
        found = []
        for path in SRC.rglob("*.py"):
            rel = path.relative_to(SRC).as_posix()
            if rel == "ui/number_field.py":
                continue
            text = path.read_text(encoding="utf-8")
            for name in ("QSpinBox", "QDoubleSpinBox", "QIntValidator", "QDoubleValidator",
                         "QRegularExpressionValidator"):
                if re.search(rf"\b{name}\(", text) and (rel, name) not in allowed:
                    found.append(f"{rel}: {name}")
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
