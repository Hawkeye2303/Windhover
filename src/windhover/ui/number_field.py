"""The one number field of the app (v0.59.0, the maintainer's prompt of 2026-12-10, Part 3.2):
the builders' tiers and minimums, Find upgrades' numbers, the loot and costs windows, the
Runs page's loot and costs, the price check's minimums and maximums and Settings' minutes.

- A unit ("%", "min") is drawn after the number and is never part of the text: only the
  number can be typed or deleted.
- Focusing the field (a click, Tab) selects the number, so typing 46 into "0 %" gives
  "46 %", never "046 %".
- No leading zeros ("046" becomes "46" as it is typed; "0.5" stays).
- Empty: a field with a default goes back to it when left (0 unless another is given); an
  optional field (`optional=True`) stays empty and its value is None ("no minimum").
- Up and Down step the value; the mouse wheel too, only while the field has the focus
  (`wheel="focus"`, the main window) or whenever the pointer is over it (`wheel="hover"`,
  the in-game windows that never take the focus by themselves). Shift: 10 steps.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QRegularExpression, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetricsF, QGuiApplication, QPainter, QPalette, QRegularExpressionValidator
from PySide6.QtWidgets import QLineEdit, QStyle, QStyleOptionFrame

from ..number_format import plain

_LEADING_ZEROS = re.compile(r"^(-?)0+(?=\d)")


def _shift_held() -> bool:
    return bool(QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)


def number_text(value: float | None) -> str:
    """The text for a value: whole numbers without ".0", others as they are ("" for None)."""
    if value is None:
        return ""
    return plain(value)   # never "2e+06" (v0.68.2)


def parse_number(text: str) -> float | int | None:
    """A typed number ("," or "." as the decimal point); None when there is none."""
    text = text.strip().replace(",", ".")
    if text in ("", "-", ".", "-."):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return int(number) if number.is_integer() and "." not in text else number


class NumberField(QLineEdit):
    """A number with an optional unit (module docstring). `value_changed` carries the new
    value (None when an optional field is emptied); it fires on typing, stepping, leaving
    the field and setValue, only when the value changes; set_value is quiet (as setText)
    unless asked."""
    value_changed = Signal(object)

    def __init__(self, value: float | None = None, *, unit: str = "",
                 minimum: float | None = None, maximum: float | None = None,
                 decimals: int = 0, digits: int | None = None, optional: bool = False,
                 default: float | None = None, step: float = 1, wheel: str = "focus",
                 start: float | None = None, width: int | None = None, tip: str = "",
                 align: Qt.AlignmentFlag | None = None):
        super().__init__()
        self.unit = unit
        self.minimum, self.maximum = minimum, maximum
        self.decimals = decimals
        self.optional = optional
        if default is None and not optional:
            default = self._clamp_to(0, minimum, maximum)
        self.default = default
        self.step = step or 1
        self.wheel = wheel
        self.start = start        # where stepping begins in an empty optional field
        self._value = None
        self._digits = digits
        self._set_validator()
        if align is None:
            align = (Qt.AlignmentFlag.AlignLeft if unit else Qt.AlignmentFlag.AlignRight)
        self.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        if width:
            self.setFixedWidth(width)
        if tip:
            self.setToolTip(tip)
        self._sync_margin()
        self.set_value(value if value is not None or optional else self.default)
        self.textEdited.connect(self._edited)
        self.editingFinished.connect(self._finished)

    # ---- the value ----

    def value(self):
        """The number (an int when whole and typed without a point), None if empty and
        optional. While a non-optional field is being typed into, the last good value."""
        return self._value

    def set_value(self, value, quiet: bool = True) -> None:
        if value is None and not self.optional:
            value = self.default
        if value is not None:
            value = self._clamp(value)
            if self.decimals == 0:
                value = int(round(value))
        self.setText(number_text(value))
        self._store(value, quiet)

    def setValue(self, value) -> None:   # noqa: N802  (QSpinBox's name: tells the change)
        self.set_value(value, quiet=False)

    def setMinimum(self, minimum) -> None:   # noqa: N802
        self.minimum = minimum
        self._set_validator()
        if self._value is not None and self._clamp(self._value) != self._value:
            self.set_value(self._value, quiet=False)

    def setMaximum(self, maximum) -> None:   # noqa: N802
        self.maximum = maximum
        self._set_validator()
        if self._value is not None and self._clamp(self._value) != self._value:
            self.set_value(self._value, quiet=False)

    def setRange(self, minimum, maximum) -> None:   # noqa: N802
        self.minimum, self.maximum = minimum, maximum
        self._set_validator()
        if self._value is not None and self._clamp(self._value) != self._value:
            self.set_value(self._value, quiet=False)

    @staticmethod
    def _clamp_to(value, minimum, maximum):
        if minimum is not None and value < minimum:
            value = minimum
        if maximum is not None and value > maximum:
            value = maximum
        return value

    def _clamp(self, value):
        return self._clamp_to(value, self.minimum, self.maximum)

    def _store(self, value, quiet: bool = False) -> None:
        changed = value != self._value or (value is None) != (self._value is None)
        self._value = value
        if changed and not quiet:
            self.value_changed.emit(value)

    def _set_validator(self) -> None:
        negative = self.minimum is None or self.minimum < 0
        if self._digits is not None:
            whole = self._digits
        elif self.maximum is not None:
            whole = max(1, len(str(int(abs(self.maximum)))))
        else:
            whole = 9
        pattern = ("-?" if negative else "") + rf"\d{{0,{whole}}}"
        if self.decimals:
            pattern += rf"([.,]\d{{0,{self.decimals}}})?"
        # the field owns its validator, so it goes when the field does (v0.46.3, review M-1)
        self.setValidator(QRegularExpressionValidator(QRegularExpression(pattern), self))

    # ---- typing ----

    def _edited(self, text: str) -> None:
        cleaned = _LEADING_ZEROS.sub(r"\1", text)
        if cleaned != text:
            position = max(0, self.cursorPosition() - (len(text) - len(cleaned)))
            self.setText(cleaned)
            self.setCursorPosition(position)
        number = parse_number(cleaned)
        if number is None:
            if cleaned.strip() == "":
                self._store(None if self.optional else self.default)
            return
        if self.maximum is not None and number > self.maximum:
            number = self.maximum
            self.setText(number_text(number))
        if self.minimum is not None and number < self.minimum:
            return                      # still being typed ("1" on the way to "12")
        self._store(number)

    def _finished(self) -> None:
        """Leaving the field (or Enter): empty goes back to the default, a number out of
        range to the nearest end, and the text to the value's own spelling."""
        self.set_value(parse_number(self.text()), quiet=False)
        self.update()

    def focusInEvent(self, event) -> None:   # noqa: N802
        super().focusInEvent(event)
        # after the click that gave the focus has placed the cursor (one shot, on focus)
        QTimer.singleShot(0, self, self._select_number)

    def _select_number(self) -> None:
        if self.hasFocus():
            self.selectAll()

    def focusOutEvent(self, event) -> None:   # noqa: N802
        super().focusOutEvent(event)
        if self.text().strip() == "" and not self.optional:
            self._finished()

    def keyPressEvent(self, event) -> None:   # noqa: N802
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.step_by(1 if event.key() == Qt.Key.Key_Up else -1)
            event.accept()
            return
        super().keyPressEvent(event)

    def step_by(self, steps: int) -> None:
        current = self._value
        if _shift_held():
            steps *= 10
        if current is None:
            new = self.start if self.start is not None else (self.minimum or 0)
        else:
            new = current + steps * self.step
        new = round(new, self.decimals) if self.decimals else int(round(new))
        self.set_value(new, quiet=False)
        if self.hasFocus():
            self.selectAll()

    def wheelEvent(self, event) -> None:   # noqa: N802
        if not self.isEnabled() or self.wheel == "none" or (
                self.wheel == "focus" and not self.hasFocus()):
            event.ignore()               # the page scrolls instead
            return
        delta = event.angleDelta().y() or event.angleDelta().x()   # Shift turns y into x
        if delta:
            self.step_by(1 if delta > 0 else -1)
        event.accept()

    # ---- the unit ----

    def _sync_margin(self) -> None:
        room = 0
        if self.unit:
            room = round(QFontMetricsF(self.font()).horizontalAdvance(" " + self.unit)) + 4
        m = self.textMargins()
        if m.right() != room:
            self.setTextMargins(m.left(), m.top(), room, m.bottom())

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if self.unit and event.type() in (event.Type.FontChange, event.Type.StyleChange):
            self._sync_margin()

    def paintEvent(self, event) -> None:   # noqa: N802
        super().paintEvent(event)
        if not self.unit:
            return
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, self)
        m = self.textMargins()
        rect = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        fm = QFontMetricsF(self.font())
        shown = self.text() or self.placeholderText()
        if self.alignment() & Qt.AlignmentFlag.AlignRight:
            x = rect.right() + 1 + fm.horizontalAdvance(" ")
        else:
            x = rect.left() + 2 + min(fm.horizontalAdvance(shown), rect.width())
            x += fm.horizontalAdvance(" ")
        painter = QPainter(self)
        role = (QPalette.ColorRole.Text if self.isEnabled() else QPalette.ColorRole.PlaceholderText)
        painter.setPen(self.palette().color(role))
        painter.setFont(self.font())
        baseline = rect.top() + (rect.height() - fm.height()) / 2 + fm.ascent()
        painter.drawText(round(x), round(baseline), self.unit)
        painter.end()


class Spin(NumberField):
    """A whole-number field (the builders', Settings' minutes):
    the unit is only drawn, focusing selects the number, empty goes back to the lowest
    value; the mouse wheel changes it only while it has the focus, so scrolling past it
    doesn't change values by accident. `valueChanged(int)` as QSpinBox had it."""
    valueChanged = Signal(int)

    def __init__(self, lo: int, hi: int, value: int, suffix: str = "", width: int = 58):
        super().__init__(value, unit=suffix.strip(), minimum=lo, maximum=hi,
                         default=lo, wheel="focus", width=width)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.value_changed.connect(lambda v: self.valueChanged.emit(int(v)))
