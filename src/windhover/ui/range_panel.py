"""The level chips' range panel (1.0.3.1, the maintainer's card of 2026-12-17).

Gem Level, Item Level, Required Level, Area Level and Skill Level each get a floor and a
ceiling, both inclusive (ui/price_view.py LEVEL_CHIPS, Chip.value / Chip.max_value). A click
on such a chip opens this panel right under it:
- RangeSlider: two handles on one track, snapping to whole numbers; the far left end means
  no floor, the far right end no ceiling, labelled "no min" and "no max" under the track,
  with the window's first and last numbers under their own places (1.0.3.2: the slider
  covers a window around the item's own value, price_view.slider_window: ±10 for Item,
  Area and Required Level, ±5 for Skill Level, 1–20 for Gem Level, clamped to
  data/trade_matching.json "level_ranges" and widened to a min or max outside it);
- quick picks around the item's own value: a click sets exactly that number (min = max);
- two number boxes, min and max, like the stat rows' (empty: no limit on that side); they
  take any value in the full range (a value beyond it is clamped to it), and one outside
  the window widens the slider.
A min above the max marks both boxes and the chip, and Search refuses to run.

The panel is a child of the price window, drawn inside it (as the row menu and the stat
picker): never a window of its own, so it never takes the focus from the game; only a click
into one of its boxes does, as in the stat rows (PriceWindow.take_keyboard). It closes on a
left click anywhere outside it, on Enter or on Escape; the chip shows the new range at once.
Nothing here sends anything: the range goes into the one search a click on Search sends.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from . import ingame, themes
from .price_view import Chip, clamp_to_span, quick_picks, slider_window
from .widgets import Label

MARGIN = 9
"""The track's ends inside the slider (px): a handle at an end is drawn whole."""
HANDLE_RADIUS = 6
TRACK_Y = 10
"""The track's height in the slider (px); the end labels sit under it."""
SLIDER_HEIGHT = 34
SLIDER_WIDTH = 260
OPEN_GAP_EXTRA = 8
"""Each open end's stretch is its label's width plus this (px): wide enough that "no min"
and the window's first number never touch."""


def _pen(colour: str, width: float, dashed: bool = False) -> QPen:
    pen = QPen(QColor(colour), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    if dashed:
        pen.setStyle(Qt.PenStyle.DotLine)
    return pen


def _whole(value: float | None) -> int | None:
    return None if value is None else int(round(value))


class RangeSlider(QWidget):
    """Two handles on one track over the whole numbers `low` to `high` (the window around the
    item's own value, `price_view.slider_window`), with an open end on each side, labelled
    "no min" and "no max" under the track, and the window's first and last numbers under
    their own positions. Positions: 0 = no floor (the far left), 1..n = low..high, n + 1 =
    no ceiling (the far right). The left handle never passes the right one while dragged
    (typed values may cross: then the span between them is drawn in the theme's colour for
    bad)."""
    changed = Signal(object, object)
    """(floor or None, ceiling or None): a drag or a click moved a handle."""

    NO_MIN, NO_MAX = "no min", "no max"

    def __init__(self, low: int, high: int, parent: QWidget | None = None,
                 t: themes.Theme | None = None):
        super().__init__(parent)
        ingame.role_font(self, "small", t or themes.LEGACY)
        self.lo_pos, self.hi_pos = 0, 2
        self._drag: str | None = None
        self.set_range(low, high)
        self.setFixedHeight(SLIDER_HEIGHT)
        self.setMinimumWidth(SLIDER_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_range(self, low: int, high: int) -> None:
        """A new window (`low` to `high`); the handles keep their values where they can."""
        floor, ceiling = self.values() if hasattr(self, "n") else (None, None)
        self.low, self.high = int(low), max(int(low), int(high))
        self.n = self.high - self.low + 1
        self.set_values(floor, ceiling)

    # ---- values and positions ----

    def _pos_of(self, value: float | None, open_pos: int) -> int:
        if value is None:
            return open_pos
        return max(1, min(self.n, int(round(value)) - self.low + 1))

    def set_values(self, floor: float | None, ceiling: float | None) -> None:
        """Shows a range (quietly: no `changed`)."""
        self.lo_pos = self._pos_of(floor, 0)
        self.hi_pos = self._pos_of(ceiling, self.n + 1)
        self.update()

    def values(self) -> tuple[int | None, int | None]:
        floor = None if self.lo_pos == 0 else self.low + self.lo_pos - 1
        ceiling = None if self.hi_pos == self.n + 1 else self.low + self.hi_pos - 1
        return floor, ceiling

    def _gap(self) -> float:
        """The open ends' stretch: from the far end to the window's first (last) number."""
        metrics = self.fontMetrics()
        widest = max(metrics.horizontalAdvance(self.NO_MIN),
                     metrics.horizontalAdvance(self.NO_MAX))
        number = max(metrics.horizontalAdvance(str(self.low)),
                     metrics.horizontalAdvance(str(self.high)))
        return widest - MARGIN + number / 2 + OPEN_GAP_EXTRA

    def x_of(self, pos: int) -> float:
        if pos <= 0:
            return float(MARGIN)
        if pos >= self.n + 1:
            return float(self.width() - MARGIN)
        first, last = MARGIN + self._gap(), self.width() - MARGIN - self._gap()
        if self.n == 1:
            return (first + last) / 2
        return first + (pos - 1) * (last - first) / (self.n - 1)

    def pos_at(self, x: float) -> int:
        """The nearest position to `x` (an open end only past half its stretch)."""
        return min(range(self.n + 2), key=lambda pos: (abs(self.x_of(pos) - x), pos))

    # ---- mouse ----

    def mousePressEvent(self, event: QMouseEvent) -> None:   # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        x = event.position().x()
        lo_x, hi_x = self.x_of(self.lo_pos), self.x_of(self.hi_pos)
        if abs(x - lo_x) < abs(x - hi_x):
            self._drag = "lo"
        elif abs(x - lo_x) > abs(x - hi_x):
            self._drag = "hi"
        else:   # on top of each other: the side the click is on
            self._drag = "lo" if x < lo_x else "hi"
        self._move_to(x)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:   # noqa: N802
        if self._drag is not None:
            self._move_to(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:   # noqa: N802
        self._drag = None

    def wheelEvent(self, event) -> None:   # noqa: N802
        event.ignore()   # never changed by the wheel (the drop-downs' rule, docs/ui.md)

    def _move_to(self, x: float) -> None:
        pos = self.pos_at(x)
        before = (self.lo_pos, self.hi_pos)
        if self._drag == "lo":
            self.lo_pos = max(0, min(pos, self.n, max(self.hi_pos, 1)))
        elif self._drag == "hi":
            self.hi_pos = min(self.n + 1, max(pos, 1, min(self.lo_pos, self.n)))
        if (self.lo_pos, self.hi_pos) != before:
            self.update()
            self.changed.emit(*self.values())

    # ---- drawing ----

    def end_labels(self) -> list[tuple[str, float]]:
        """What is written under the track, left to right, with each text's centre (or, for
        the open ends, its outer edge): "no min", the window's first number, its last one,
        "no max"."""
        labels = [(self.NO_MIN, float(0)), (str(self.low), self.x_of(1))]
        if self.n > 1:
            labels.append((str(self.high), self.x_of(self.n)))
        labels.append((self.NO_MAX, float(self.width())))
        return labels

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        mid = TRACK_Y
        far_left, far_right = self.x_of(0), self.x_of(self.n + 1)
        first, last = self.x_of(1), self.x_of(self.n)
        painter.setPen(_pen(t.edge, 2, dashed=True))   # the open ends: no limit
        painter.drawLine(QPointF(far_left, mid), QPointF(first, mid))
        painter.drawLine(QPointF(last, mid), QPointF(far_right, mid))
        painter.setPen(_pen(t.edge, 2))
        painter.drawLine(QPointF(first, mid), QPointF(last, mid))
        for x in (first, last):   # the window's ends
            painter.drawLine(QPointF(x, mid - 4), QPointF(x, mid + 4))
        lo_x, hi_x = self.x_of(self.lo_pos), self.x_of(self.hi_pos)
        crossed = self.lo_pos > self.hi_pos
        painter.setPen(_pen(t.bad if crossed else t.accent, 3))
        painter.drawLine(QPointF(min(lo_x, hi_x), mid), QPointF(max(lo_x, hi_x), mid))
        for pos, x in ((self.lo_pos, lo_x), (self.hi_pos, hi_x)):
            open_end = pos in (0, self.n + 1)   # no limit: a hollow handle
            painter.setPen(QPen(QColor(t.ring), 1.5))
            painter.setBrush(QColor(t.raised) if open_end else QColor(t.accent_hi))
            painter.drawEllipse(QRectF(x - HANDLE_RADIUS, mid - HANDLE_RADIUS,
                                       2 * HANDLE_RADIUS, 2 * HANDLE_RADIUS))
        painter.setPen(QColor(t.muted))
        metrics = self.fontMetrics()
        top = mid + HANDLE_RADIUS + 2
        height = self.height() - top
        for index, (text, x) in enumerate(self.end_labels()):
            width = metrics.horizontalAdvance(text)
            if text == self.NO_MIN:
                left = x
            elif text == self.NO_MAX:
                left = x - width
            else:
                left = x - width / 2
            painter.drawText(QRectF(left, top, width + 1, height),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), text)
        painter.end()


class RangePanel(QFrame):
    """The panel under a level chip (module docstring). `chip` is edited in place; `changed`
    after each edit, `closed` once it is hidden."""
    changed = Signal()
    closed = Signal()

    def __init__(self, parent: QWidget, t: themes.Theme | None = None):
        super().__init__(parent, objectName="rangePanel")
        from .price_window import FIELD_WIDTH, NumberEdit   # the stat rows' own boxes
        t = t or themes.LEGACY
        self.chip: Chip | None = None
        self.chip_widget: QWidget | None = None
        self._syncing = False
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 8, 10, 8)
        col.setSpacing(6)
        head = QHBoxLayout()
        self.title = Label(objectName="section")
        ingame.role_font(self.title, "small", t)
        head.addWidget(self.title)
        head.addStretch()
        self.own_label = Label(objectName="faint")
        ingame.role_font(self.own_label, "small", t)
        head.addWidget(self.own_label)
        col.addLayout(head)
        self.slider_box = QHBoxLayout()
        self.slider_box.setContentsMargins(0, 0, 0, 0)
        col.addLayout(self.slider_box)
        self.slider: RangeSlider | None = None
        self._t = t
        self.picks_row = QHBoxLayout()
        self.picks_row.setSpacing(4)
        picks_label = Label("Exactly", objectName="faint")
        ingame.role_font(picks_label, "small", t)
        self.picks_row.addWidget(picks_label)
        self.pick_buttons: list[QPushButton] = []
        self.picks_end = self.picks_row.count()
        self.picks_row.addStretch()
        col.addLayout(self.picks_row)
        boxes = QHBoxLayout()
        boxes.setSpacing(6)
        self.min_box = NumberEdit(None, 1, "min", width=FIELD_WIDTH, t=t)
        self.max_box = NumberEdit(None, 1, "max", width=FIELD_WIDTH, t=t)
        dash = Label("–", objectName="faint")
        for box in (self.min_box, self.max_box):
            box.setToolTip("Empty: no limit on this side")
            box.value_changed.connect(self._typed)
            box.returnPressed.connect(self.close_panel)
            box.editingFinished.connect(self._typing_done)
        boxes.addWidget(Label("Min", objectName="columnHead"))
        boxes.addWidget(self.min_box)
        boxes.addWidget(dash)
        boxes.addWidget(Label("Max", objectName="columnHead"))
        boxes.addWidget(self.max_box)
        boxes.addStretch()
        col.addLayout(boxes)
        self.problem = Label(objectName="notice", wordWrap=True)
        ingame.role_font(self.problem, "small", t)
        self.problem.hide()
        col.addWidget(self.problem)
        self.hide()

    # ---- opening and closing ----

    def open_for(self, chip_widget: QWidget) -> None:
        """Shows the panel for `chip_widget`'s chip, right under the chip."""
        chip = chip_widget.chip
        self.chip, self.chip_widget = chip, chip_widget
        self.title.setText(chip.options[0])
        self.own_label.setText(f"This item: {_whole(chip.own)}" if chip.own is not None else "")
        if self.slider is not None:
            self.slider_box.removeWidget(self.slider)
            self.slider.deleteLater()
        self.slider = RangeSlider(*slider_window(chip), self, t=self._t)
        self.slider.changed.connect(self._slid)
        self.slider_box.addWidget(self.slider)
        for button in self.pick_buttons:
            self.picks_row.removeWidget(button)
            button.deleteLater()
        self.pick_buttons = []
        for number in quick_picks(chip):
            button = QPushButton(str(number), objectName="valueChoice")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(f"Exactly {number} (min and max)")
            button.clicked.connect(lambda _=False, n=number: self.pick(n))
            self.picks_row.insertWidget(self.picks_end + len(self.pick_buttons), button)
            self.pick_buttons.append(button)
        self._show_values()
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)

    def place(self) -> None:
        parent, chip = self.parentWidget(), self.chip_widget
        pos = chip.mapTo(parent, QPoint(0, chip.height() + 2))
        x = max(4, min(pos.x(), parent.width() - self.width() - 4))
        y = pos.y()
        if y + self.height() > parent.height() - 4:
            y = max(4, parent.height() - self.height() - 4)
        self.move(x, y)

    def close_panel(self) -> None:
        if not self.isVisible():
            return
        QApplication.instance().removeEventFilter(self)
        self.hide()
        window = self.window()
        if hasattr(window, "release_keyboard"):
            window.release_keyboard()   # typing done: the keyboard goes back to the game
        self.closed.emit()

    @property
    def is_open(self) -> bool:
        return self.isVisible()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:   # noqa: N802
        """While open: a left press anywhere outside the panel closes it. A press on the
        chip that opened it is used up here (it only closes; it doesn't open it again)."""
        if (event.type() == QEvent.Type.MouseButtonPress and self.isVisible()
                and isinstance(event, QMouseEvent)
                and event.button() == Qt.MouseButton.LeftButton):
            point = event.globalPosition().toPoint()
            if not self.rect().contains(self.mapFromGlobal(point)):
                on_chip = (self.chip_widget is not None and self.chip_widget.rect().contains(
                    self.chip_widget.mapFromGlobal(point)))
                self.close_panel()
                return on_chip
        return False

    def keyPressEvent(self, event) -> None:   # noqa: N802
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.close_panel()
            event.accept()
            return
        super().keyPressEvent(event)

    # ---- edits ----

    def pick(self, number: int) -> None:
        """A quick pick: exactly that number."""
        self._set(number, number)

    def _slid(self, floor, ceiling) -> None:
        self._set(floor, ceiling)

    def _typed(self, _value=None) -> None:
        if self._syncing:
            return
        self._set(clamp_to_span(self.chip, self.min_box.value()),
                  clamp_to_span(self.chip, self.max_box.value()), boxes=False)

    def _typing_done(self) -> None:
        """A box left (Enter, a click elsewhere): it shows the value in use (a number beyond
        the full range as clamped to it)."""
        if self.chip is not None and not self._syncing:
            self._show_values(boxes=True)

    def _set(self, floor: int | None, ceiling: int | None, boxes: bool = True) -> None:
        chip = self.chip
        if chip is None:
            return
        chip.value, chip.max_value = floor, ceiling
        if floor is not None or ceiling is not None:
            chip.enabled = True   # changing a range turns its filter on (as typing did)
        self._show_values(boxes=boxes)
        self.changed.emit()

    def _show_values(self, boxes: bool = True) -> None:
        chip = self.chip
        self._syncing = True
        try:
            if boxes:
                self.min_box.set_value(_whole(chip.value))
                self.max_box.set_value(_whole(chip.max_value))
            window = slider_window(chip)   # widened to a min or max outside it
            if (self.slider.low, self.slider.high) != window:
                self.slider.set_range(*window)
            self.slider.set_values(chip.value, chip.max_value)
        finally:
            self._syncing = False
        exact = chip.value if chip.value is not None and chip.value == chip.max_value else None
        for button in self.pick_buttons:
            button.setChecked(exact is not None and int(button.text()) == exact)
        invalid = chip.range_invalid
        for box in (self.min_box, self.max_box):
            if bool(box.property("invalid")) != invalid:
                box.setProperty("invalid", invalid)
                box.style().unpolish(box)
                box.style().polish(box)
        self.problem.setText("The min is above the max: change one of them to search."
                             if invalid else "")
        self.problem.setVisible(invalid)
        if self.isVisible():
            self.adjustSize()
            self.place()
