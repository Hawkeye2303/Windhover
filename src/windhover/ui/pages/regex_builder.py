"""The regex builders' shared layout (CLAUDE.md section 4e, "Regex builder"; redesigned in
v0.12.0 at the maintainer's request, and again in v0.33.0 as layout "B2" of the new look,
docs/ui.md).

Every builder tab (waystones, tablets, relics, items) is a BuilderPage:
- on the left, the mods: a filter, the counts, the tab's match switch (any / all ...), and a
  list of clickable rows with their roll range and an optional minimum (left click: want,
  green <-> neutral; right click: exclude, red <-> neutral). The list takes the rest of the
  height and is the page's only scroll area. Hover a row for its rolls and regex.
- on the right, the result: the generated regex, "N / 250" with a ring that turns red past
  the limit (with the error), Copy (one clipboard write per click, done by the Regex page),
  Save as entry, Reset, and the Name and Note fields (prefilled from the choices until
  edited); under it the tab's options. In a window too short for both, the options move
  above the mods instead (nothing is cut, nothing scrolls but the list).

The builders send nothing and never touch the clipboard themselves: Copy calls the function
the Regex page passes in. Each tab's regex logic lives in regex_builder/ (no Qt).
"""
import json
import math
import re
from dataclasses import dataclass
from typing import Callable, Hashable

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget, QWidgetItem,
)

from ... import regex_data
from ...regex_builder.ranges import range_tolerant
from ...regex_store import too_long_text
from .. import kit, live_resize, themes
from ..number_field import NumberField, Spin  # noqa: F401  (Spin: the tabs import it here)
from ..widgets import DropDown, FlowLayout

NEUTRAL, WANT, EXCLUDE = 0, 1, 2
STATE_NAMES = {NEUTRAL: "", WANT: "want", EXCLUDE: "exclude"}


NO_REGEX_DATA = (
    "This page needs the regex data, which isn't on this PC yet. You can make it in Settings → "
    "Game data with one click; it takes about 10 minutes in the background.")
"""In place of a builder while there is no data (docs/regex.md "The player's own regex data")."""


def credit_text() -> str:
    """The builders' footer: the regex builder and data in use."""
    from .reads import builder_footer   # the reads page names the community hosts
    return builder_footer()


VALUES_HELP = (
    "Matches the mod only when its roll is at least this. The regex reads the roll before "
    "the range the game shows, e.g. “45(38-45)” (checked in game). Leave the field empty "
    "to match the mod at any roll.")
VALUE_WIDTH = 54
"""The Min column (a field of four digits)."""
SIDE_MIN, SIDE_MAX = 300, 460
SPLIT, SPLIT_ABOVE = (55, 45), (62, 38)
"""Left : right widths; with the options above the mods the list gets more of the width."""
"""The right column's width: the regex, its buttons, Name, Note and the options."""


def ask_duplicate(parent, existing) -> str:
    """Warn that the regex is already an entry. Returns "open", "save" or "cancel"."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle("Already saved")
    box.setText(f"This regex is already saved as “{existing.name}”.")
    box.setInformativeText("Open that entry instead, or save a second copy anyway?")
    open_button = box.addButton("Open existing entry", QMessageBox.ButtonRole.AcceptRole)
    save_button = box.addButton("Save anyway", QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(open_button)
    box.exec()
    clicked = box.clickedButton()
    return "open" if clicked is open_button else "save" if clicked is save_button else "cancel"


def searched_as(mod) -> str:
    """The tooltip line naming the regex a mod is searched with, and the data's own when it
    differs: a number pattern made to cross the roll range (regex_builder/ranges.py)."""
    line = f"Searched as: {mod.search_regex}"
    if mod.search_regex != mod.regex:
        why = []
        if getattr(mod, "fixed", ""):
            why.append("also hits other text")
        if range_tolerant(mod.regex) != mod.regex:
            why.append("misses rolls shown with their range")
        line += f"\n(the data's {mod.regex} {' and '.join(why)})"
    return line


def range_text(lo: float, hi: float) -> str:
    """A roll range for the Range column: "12–18" (low first), "5" when both are equal."""
    lo, hi = sorted((lo, hi))
    n = lambda v: str(int(v)) if float(v).is_integer() else str(v)  # noqa: E731
    return n(lo) if lo == hi else f"{n(lo)}–{n(hi)}"


_RANGE = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")


def range_in(text: str) -> str:
    """The first "(a-b)" roll range in a mod's text, as range_text ("" when none)."""
    m = _RANGE.search(text.split("|")[0])
    return range_text(float(m.group(1)), float(m.group(2))) if m else ""


# ---- small controls -------------------------------------------------------------------

def chip(text: str, tip: str = "") -> QPushButton:
    """A toggle chip: outlined when off, in the accent when on."""
    return kit.chip(text, tip)


class ChipChoice(kit.Segmented):
    """Exactly one of a few options (e.g. Any / Yes / No): the theme's segmented switch."""


def group(title: str, *widgets: QWidget, stretch: bool = False) -> QHBoxLayout:
    """'Title  [widgets…]' on one line; a str between the widgets is a small label ("to")."""
    row = QHBoxLayout()
    row.setSpacing(6)
    if title:
        row.addWidget(kit.text(title, "muted", "body"))
    for widget in widgets:
        if isinstance(widget, str):
            row.addWidget(kit.text(widget, "muted", "body"))
        else:
            row.addWidget(widget)
    if stretch:
        row.addStretch()
    return row


def hint(text: str) -> QLabel:
    return kit.text(text, "help", "small", wrap=True)


ROW_GAP, ROW_GAP_TIGHT = 10, 4   # between option rows; tight in a short window
LINE_GAP, LINE_GAP_TIGHT = 8, 4  # between a row's wrapped lines; likewise (v0.37.3)


class OptionRows(QLayout):
    """The option rows' layout (v0.59.0): pairs of a label and its controls. Stacked
    (compact): the labels in a column, each row's controls beside its label. Across
    (expanded): the pairs side by side, as many on a line as fit; a pair wider than the
    line gets the whole line and its controls wrap. A pair whose label or controls are
    hidden is left out."""
    ACROSS_GAP = 18     # between two pairs on one line
    ACROSS_LABEL_GAP = 10   # between a label and its controls, across
    _known: dict = {}   # the sizes remembered (_remembered)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pairs: list[tuple] = []        # (label item, holder item)
        self.label_gap = 14
        self.row_gap = ROW_GAP
        self.across = False
        self.setContentsMargins(0, 0, 0, 0)

    def add_pair(self, label: QWidget, holder: QWidget) -> None:
        self.addChildWidget(label)
        self.addChildWidget(holder)
        self.pairs.append((QWidgetItem(label), QWidgetItem(holder)))
        self.invalidate()

    def addItem(self, item) -> None:   # noqa: N802  (Qt's API; pairs come through add_pair)
        raise TypeError("OptionRows takes pairs: add_pair(label, holder)")

    def count(self) -> int:
        return 2 * len(self.pairs)

    def itemAt(self, index: int):   # noqa: N802
        if 0 <= index < 2 * len(self.pairs):
            return self.pairs[index // 2][index % 2]
        return None

    def takeAt(self, index: int):   # noqa: N802
        if 0 <= index < 2 * len(self.pairs):
            pair = self.pairs.pop(index // 2)
            return pair[index % 2]
        return None

    def expandingDirections(self):   # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:   # noqa: N802
        return True

    def invalidate(self) -> None:
        self._known = {}
        super().invalidate()

    def _remembered(self, key, make):
        """What `make()` works out, kept until this layout or a row's FlowLayout changes: Qt
        asks for it many times on every step of a window's resize (1.0.17.2)."""
        if self._known.get("changes") != FlowLayout.changes:
            self._known = {"changes": FlowLayout.changes}
        if key not in self._known:
            self._known[key] = make()
        return self._known[key]

    def heightForWidth(self, width: int) -> int:   # noqa: N802
        return self._remembered(width, lambda: self.arrange(width)[0])

    def set_row_gap(self, gap: int) -> None:
        if gap != self.row_gap:
            self.row_gap = gap
            self.invalidate()

    def set_across(self, across: bool) -> None:
        if across != self.across:
            self.across = across
            self.label_gap = self.ACROSS_LABEL_GAP if across else 14
            self.invalidate()

    def shown(self) -> list[tuple]:
        return [(a, b) for a, b in self.pairs if not a.isEmpty() and not b.isEmpty()]

    def _label_column(self) -> int:
        return self._remembered("labels", lambda: max(
            (a.sizeHint().width() for a, _ in self.shown()), default=0))

    def sizeHint(self) -> QSize:   # noqa: N802
        """Stacked: the widest row on one line; across: every pair on one line."""
        return QSize(self._remembered("hint", self._size_hint))

    def _size_hint(self) -> QSize:
        pairs = self.shown()
        if self.across:
            width = sum(a.sizeHint().width() + self.label_gap + b.sizeHint().width()
                        for a, b in pairs) + self.ACROSS_GAP * max(0, len(pairs) - 1)
        else:
            width = self._label_column() + self.label_gap + max(
                (b.sizeHint().width() for _, b in pairs), default=0)
        return QSize(width, self.heightForWidth(width))

    def minimumSize(self) -> QSize:   # noqa: N802
        return QSize(self._remembered("least", self._least))

    def _least(self) -> QSize:
        pairs = self.shown()
        if self.across:
            width = max((a.sizeHint().width() + self.label_gap + b.minimumSize().width()
                         for a, b in pairs), default=0)
        else:
            width = self._label_column() + self.label_gap + max(
                (b.minimumSize().width() for _, b in pairs), default=0)
        return QSize(width, 0)

    def setGeometry(self, rect: QRect) -> None:   # noqa: N802
        super().setGeometry(rect)
        self.arrange(rect.width(), rect)

    def arrange(self, width: int, rect: QRect | None = None) -> tuple[int, list]:
        """(the height at this width, [(holder item, its width)]); with rect, places the
        items in it. Pairs on one line share its top; a pair lower than its line is centred
        on the line's first row (chips beside number fields)."""
        pairs = self.shown()
        lines: list[list] = []
        if self.across:
            x = 0
            for a, b in pairs:
                need = a.sizeHint().width() + self.label_gap + b.sizeHint().width()
                if lines and lines[-1] and x + need <= width:
                    lines[-1].append((a, b))
                    x += need + self.ACROSS_GAP
                else:
                    lines.append([(a, b)])
                    x = need + self.ACROSS_GAP
        else:
            lines = [[pair] for pair in pairs]
        column = self._label_column()
        y, holders = 0, []
        for n, line in enumerate(lines):
            placed, x, top = [], 0, 0
            for a, b in line:
                lw = a.sizeHint().width() if self.across else column
                if self.across and len(line) > 1:
                    bw = b.sizeHint().width()
                else:
                    bw = max(b.minimumSize().width(), width - lw - self.label_gap)
                bh = b.heightForWidth(bw) if b.hasHeightForWidth() else b.sizeHint().height()
                bh = max(bh, b.minimumSize().height())
                holders.append((b, bw))
                placed.append((a, b, x, lw, bw, bh))
                top = max(top, bh, a.sizeHint().height())
                x += lw + self.label_gap + bw + self.ACROSS_GAP
            if rect is not None:
                one_line = max((b.sizeHint().height() for _, b, *_ in placed), default=0)
                for a, b, px, lw, bw, bh in placed:
                    dy = (one_line - bh) // 2 if bh < one_line else 0
                    a.setGeometry(QRect(rect.x() + px, rect.y() + y + dy, lw,
                                        a.sizeHint().height()))
                    b.setGeometry(QRect(rect.x() + px + lw + self.label_gap,
                                        rect.y() + y + dy, bw, bh))
            y += top + (self.row_gap if n < len(lines) - 1 else 0)
        return y, holders


class OptionForm(QWidget):
    """The options panel's rows: a label and its controls (wrapping onto more lines when
    the panel is narrow, never cut), stacked under each other or, in the expanded layout,
    side by side (`set_across`). Each label sits on the baseline of its row's first
    control."""

    def __init__(self):
        super().__init__()
        self.grid = OptionRows(self)
        self.rows: list[tuple[QLabel, QWidget, FlowLayout]] = []
        self._busy = False

    def add_row(self, title: str, *items, spacing: int = 6, tip: str = ""
                ) -> tuple[QLabel, QWidget]:
        """Returns (label, holder): hide both to hide the row."""
        label = kit.text(title, "muted", "body", tip=tip)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        holder = QWidget()
        flow = FlowLayout(holder, spacing=spacing, line_spacing=LINE_GAP)
        for item in items:
            flow.add(kit.text(item, "muted", "body") if isinstance(item, str) else item)
        self.grid.add_pair(label, holder)
        self.rows.append((label, holder, flow))
        return label, holder

    def set_across(self, across: bool) -> None:
        """The rows side by side (the expanded layout) or under each other."""
        if across != self.grid.across:   # unchanged: no LayoutRequest (it calls this again)
            self.grid.set_across(across)
            self.updateGeometry()

    def set_tight(self, tight: bool) -> None:
        """Closer rows and wrapped lines in a short window."""
        self.grid.set_row_gap(ROW_GAP_TIGHT if tight else ROW_GAP)
        for _, _, flow in self.rows:
            flow.set_line_spacing(LINE_GAP_TIGHT if tight else LINE_GAP)

    def tight_saves(self, width: int) -> int:
        """How much shorter the rows are when tight, at this width of the form."""
        height, holders = self.grid.arrange(width)
        if not holders:
            return 0
        flows = {id(holder): flow for _, holder, flow in self.rows}
        wraps = sum(max(0, flows[id(item.widget())].line_count(w) - 1)
                    for item, w in holders if id(item.widget()) in flows)
        lines = self._line_count(width)
        return (lines - 1) * (ROW_GAP - ROW_GAP_TIGHT) + wraps * (LINE_GAP - LINE_GAP_TIGHT)

    def _line_count(self, width: int) -> int:
        if not self.grid.across:
            return len(self.grid.shown())
        count, x = 0, None
        for a, b in self.grid.shown():
            need = a.sizeHint().width() + self.grid.label_gap + b.sizeHint().width()
            if x is not None and x + need <= width:
                x += need + OptionRows.ACROSS_GAP
            else:
                count += 1
                x = need + OptionRows.ACROSS_GAP
        return count

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show,
                            QEvent.Type.StyleChange) and not self._busy:
            self.align()
        return super().event(event)

    def align(self) -> None:
        self._busy = True
        try:
            for label, holder, flow in self.rows:
                widgets = [flow.itemAt(i).widget() for i in range(flow.count())]
                widgets = [w for w in widgets if w is not None and not w.isHidden()]
                if not widgets:
                    continue
                height = max(w.sizeHint().height() for w in widgets)
                for w in widgets:   # small labels between fields: centred on the line
                    if isinstance(w, QLabel):
                        w.setMinimumHeight(height)
                        w.setAlignment(Qt.AlignmentFlag.AlignVCenter)
                fm = QFontMetricsF(label.font())
                top = max(0, round((height - fm.height()) / 2))
                m = label.contentsMargins()
                if m.top() != top:
                    label.setContentsMargins(m.left(), top, m.right(), m.bottom())
        finally:
            self._busy = False


# ---- the mod list -----------------------------------------------------------------------

@dataclass
class ModSpec:
    """One clickable row."""
    key: Hashable
    text: str                  # shown in the row
    tip: str = ""              # hover: rolls, regex, ...
    section: str = ""          # rows of one section follow each other under its heading
    value_range: tuple[int, int] | None = None   # offers a minimum value
    search: str = ""           # extra text the filter looks at (affix names, regex)
    range_text: str = ""       # the Range column ("12–18"); from value_range when empty

    def __post_init__(self):
        if not self.range_text and self.value_range is not None:
            self.range_text = range_text(*self.value_range)


class ModRow(QFrame):
    """A mod: its mark (want / exclude), its text, its roll range and the minimum field;
    the text, the range and the field's digits share one baseline."""

    def __init__(self, spec: ModSpec, owner: "ModList"):
        super().__init__()
        self.spec = spec
        self.owner = owner
        self.state = NEUTRAL
        self.setObjectName("modRow")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(spec.tip)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 5, 8, 5)
        row.setSpacing(10)
        self.mark = kit.Mark()
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        self.text = kit.text(spec.text, "modText", "body", wrap=True)
        self.text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.text.setMinimumWidth(80)
        self.text.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.text, 1, Qt.AlignmentFlag.AlignTop)
        self.range = kit.text(spec.range_text, "help", "figureSmall",
                              align=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.range.setFixedWidth(owner.range_width)
        row.addWidget(self.range, 0, Qt.AlignmentFlag.AlignTop)
        if owner.range_width <= 0:   # hidden only after it has a parent: showing a parentless
            self.range.hide()        # label flashes it as a window (v0.37.1)
        self.value_edit: QLineEdit | None = None
        if owner.values_enabled:
            if spec.value_range is not None:
                lo, hi = spec.value_range
                edit = NumberField(None, minimum=0, maximum=9999, optional=True,
                                   wheel="none", align=Qt.AlignmentFlag.AlignCenter)
                edit.setProperty("role", "cellValue")
                kit.font_role(edit, "figure")
                edit.setFixedWidth(VALUE_WIDTH)
                edit.setToolTip(f"Minimum roll (optional; {lo}–{hi}). " + VALUES_HELP)
                edit.textEdited.connect(self._value_edited)
                row.addWidget(edit, 0, Qt.AlignmentFlag.AlignTop)
                self.value_edit = edit
            else:
                spacer = QWidget()
                spacer.setFixedSize(VALUE_WIDTH, 1)
                row.addWidget(spacer, 0, Qt.AlignmentFlag.AlignTop)
        self._busy = False

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Polish,
                            QEvent.Type.StyleChange) and not self._busy:
            self.align()
        return super().event(event)

    def align(self) -> None:
        """The text's first line centred on the field; the range on the text's baseline;
        the mark on the middle of the first line."""
        self._busy = True
        try:
            fm = QFontMetricsF(self.text.font())
            top = 0
            if self.value_edit is not None:
                top = max(0, round((self.value_edit.sizeHint().height() - fm.height()) / 2))
            if self.text.contentsMargins().top() != top:
                self.text.setContentsMargins(0, top, 0, 0)
            base = top + fm.ascent()
            range_top = max(0, round(base - QFontMetricsF(self.range.font()).ascent()))
            if self.range.contentsMargins().top() != range_top:
                self.range.setContentsMargins(0, range_top, 0, 0)
            self.mark.set_offset(max(0, round(top + (fm.height() - kit.Mark.SIZE) / 2)))
        finally:
            self._busy = False

    def value(self) -> int | None:
        if self.value_edit is None or not self.value_edit.text().strip():
            return None
        return int(self.value_edit.text())

    def set_state(self, state: int) -> None:
        self.state = state
        self.mark.set_state(state)
        kit.set_prop(self, "state", STATE_NAMES[state])

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.owner.cycle(self)
        elif event.button() == Qt.MouseButton.RightButton:
            self.owner.right_click(self)
        else:
            super().mousePressEvent(event)

    def _value_edited(self, text: str) -> None:
        if text.strip() and self.state != WANT:
            self.owner.set_row_state(self, WANT, notify=False)   # a value means "want it"
        self.owner.changed.emit()


class RowsLayout(QVBoxLayout):
    """The mod list's rows, one under the other. While the window's edge is dragged
    (1.0.17.2; ui/live_resize.py) only the rows in view are measured and placed for the new
    width: a list has a hundred rows whose text wraps, about ten of them in view, and Qt
    measures each one three times a step. The rest follow once when the drag has ended."""

    def __init__(self, content: QWidget, area: QScrollArea):
        super().__init__(content)
        self.area = area
        self._height = None      # the last whole height asked for

    def _drag(self):
        return None if self._height is None else live_resize.live(self.area)

    def heightForWidth(self, width: int) -> int:   # noqa: N802
        if self._drag() is None:
            self._height = super().heightForWidth(width)
        return self._height

    def setGeometry(self, rect: QRect) -> None:   # noqa: N802
        drag = self._drag()
        if drag is None:
            super().setGeometry(rect)
            return
        QLayout.setGeometry(self, rect)
        drag.later(id(self), self.update)
        margins = self.contentsMargins()
        x, width = rect.x() + margins.left(), rect.width() - margins.left() - margins.right()
        top = self.area.verticalScrollBar().value()
        bottom = top + self.area.viewport().height()
        y = None
        for i in range(self.count()):
            item = self.itemAt(i)
            if item.isEmpty():   # hidden by the filter
                continue
            old = item.geometry()
            if y is None:
                if old.bottom() < top:
                    continue
                y = old.top()
            elif y > bottom and old.top() > bottom:
                break
            height = max(item.minimumSize().height(),
                         item.heightForWidth(width) if item.hasHeightForWidth()
                         else item.sizeHint().height())
            item.setGeometry(QRect(x, y, width, height))
            y += height + self.spacing()


class ModList(QScrollArea):
    """The clickable rows in one scroll area (the builder's only scrollbar)."""
    changed = Signal()
    built = Signal()
    """The rows were (re)built: the column heads follow the Range column's width."""

    def __init__(self, allow_exclude: bool = True, values_enabled: bool = False):
        super().__init__()
        self.allow_exclude = allow_exclude
        self.values_enabled = values_enabled
        self.setObjectName("modList")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows: dict[Hashable, ModRow] = {}
        self.order: list[Hashable] = []      # keys in the order they were picked
        self.sections: list[tuple[QLabel, list[ModRow]]] = []
        self._filter_words: list[str] = []
        self.range_width = 0
        self._range_widths: dict[str, int] = {}
        self.empty = hint("")
        self._build([])

    MIN_HEIGHT = 44
    """About one and a half rows (Qt's default for a scroll area is 54): in the smallest
    window, Violet's larger type and the waystone options on one row each (v0.37.2) leave
    the list this much (v0.37.3)."""

    def minimumSizeHint(self):   # noqa: N802
        hint = super().minimumSizeHint()
        hint.setHeight(min(hint.height(), self.MIN_HEIGHT))
        return hint

    def _range_width(self, specs: list[ModSpec]) -> int:
        """Wide enough for the longest range in the widest theme's figures (of the themes that
        share this width: themes.width_themes)."""
        texts = [s.range_text for s in specs if s.range_text]
        if not texts:
            return 0
        theme = kit.theme_of(self)
        width = self._range_widths.get(theme.key)
        if width is None:
            widths = [QFontMetricsF(t.font("figureSmall")).horizontalAdvance(x)
                      for t in themes.width_themes(theme) for x in texts]
            width = self._range_widths[theme.key] = math.ceil(max(widths)) + 4
        return width

    def _fit_range(self) -> None:
        """The Range column again for the window's theme (built before it was in a window, or
        the theme was switched)."""
        width = self._range_width([r.spec for r in self.rows.values()])
        if width == self.range_width:
            return
        self.range_width = width
        for row in self.rows.values():
            row.range.setFixedWidth(width)
        self.built.emit()

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange:
            self._fit_range()

    def showEvent(self, event) -> None:   # noqa: N802
        super().showEvent(event)
        self._fit_range()

    def resizeEvent(self, event) -> None:   # noqa: N802
        """While the window's edge is dragged the list can get taller after its rows were
        placed (the options above it take fewer lines): the rows that came into view too."""
        super().resizeEvent(event)
        if event.size().height() > event.oldSize().height() \
                and live_resize.live(self) is not None:
            rows = self.widget().layout()
            rows.setGeometry(rows.geometry())

    def _build(self, specs: list[ModSpec]) -> None:
        content = QWidget()
        content.setObjectName("modListContent")
        col = RowsLayout(content, self)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(2)
        self.rows, self.order, self.sections = {}, [], []
        self._range_widths = {}
        self.range_width = self._range_width(specs)
        current = None
        for spec in specs:
            if spec.section and (current is None or current[0].text() != spec.section):
                heading = kit.text(spec.section, "modSection", "heading")
                heading.setContentsMargins(8, 10 if current is not None else 2, 0, 4)
                col.addWidget(heading)
                current = (heading, [])
                self.sections.append(current)
            row = ModRow(spec, self)
            col.addWidget(row)
            self.rows[spec.key] = row
            if current is not None:
                current[1].append(row)
        self.empty = hint("No mods match the filter.")
        self.empty.setContentsMargins(8, 8, 0, 0)
        self.empty.setVisible(False)
        col.addWidget(self.empty)
        col.addStretch()
        self.setWidget(content)   # the old content widget is deleted by Qt
        self._apply_filter()
        self.built.emit()

    def set_mods(self, specs: list[ModSpec]) -> None:
        self._build(specs)

    # ---- state ----

    def cycle(self, row: ModRow) -> None:
        """Left click: want <-> neutral only (an excluded row becomes wanted)."""
        self.set_row_state(row, NEUTRAL if row.state == WANT else WANT)

    def right_click(self, row: ModRow) -> None:
        """Right click: exclude <-> neutral only (a wanted row becomes excluded). Tabs
        without exclusion treat it like a left click."""
        if not self.allow_exclude:
            self.cycle(row)
            return
        self.set_row_state(row, NEUTRAL if row.state == EXCLUDE else EXCLUDE)

    def set_row_state(self, row: ModRow, state: int, notify: bool = True) -> None:
        if state == EXCLUDE and not self.allow_exclude:
            state = NEUTRAL
        if row.state == state:
            return
        if row.spec.key in self.order:
            self.order.remove(row.spec.key)
        if state != NEUTRAL:
            self.order.append(row.spec.key)
        row.set_state(state)
        if notify:
            self.changed.emit()

    def set_state(self, key: Hashable, state: int) -> None:
        """As clicks would (used by tests and by Reset)."""
        self.set_row_state(self.rows[key], state)

    def state(self, key: Hashable) -> int:
        return self.rows[key].state

    def wanted(self) -> list[Hashable]:
        return [k for k in self.order if k in self.rows and self.rows[k].state == WANT]

    def unwanted(self) -> list[Hashable]:
        return [k for k in self.order if k in self.rows and self.rows[k].state == EXCLUDE]

    def values(self) -> dict[Hashable, int]:
        """Minimum values typed into wanted rows."""
        result = {}
        for key in self.wanted():
            value = self.rows[key].value()
            if value is not None:
                result[key] = value
        return result

    def set_value(self, key: Hashable, value: int | None) -> None:
        row = self.rows[key]
        if row.value_edit is not None:
            row.value_edit.setText("" if value is None else str(value))
            row._value_edited(row.value_edit.text())

    def clear(self) -> None:
        for row in self.rows.values():
            row.set_state(NEUTRAL)
            if row.value_edit is not None:
                row.value_edit.clear()
        self.order = []

    # ---- filter ----

    def set_filter(self, text: str) -> None:
        self._filter_words = text.lower().split()
        self._apply_filter()

    def _apply_filter(self) -> None:
        words = self._filter_words
        shown = 0
        for row in self.rows.values():
            haystack = f"{row.spec.text} {row.spec.tip} {row.spec.search}".lower()
            visible = all(w in haystack for w in words)
            row.setVisible(visible)
            shown += visible
        for heading, rows in self.sections:
            heading.setVisible(any(not r.isHidden() for r in rows))
        self.empty.setVisible(bool(self.rows) and shown == 0)

    def visible_keys(self) -> list[Hashable]:
        return [k for k, r in self.rows.items() if not r.isHidden()]


def wrap_regex(text: str, columns: int) -> tuple[str, list[int]]:
    """The regex in lines of at most `columns` characters (a monospaced font), broken only
    at spaces (Qt would also break after "!", "|" or "-", e.g. between "!" and "^"); a
    term longer than a line is split where it must. Returns the shown text and, for each
    shown character, its index in `text` (a space a line breaks at becomes the line
    break; a split inserts one, standing for the next character)."""
    columns = max(4, columns)
    lines: list[list[int]] = [[]]
    for start, term in _terms(text):
        line = lines[-1]
        if line and len(line) + 1 + len(term) > columns:
            lines.append([])
            line = lines[-1]
        elif line:
            line.append(start - 1)                    # the space before the term
        for i in range(len(term)):
            if len(line) >= columns:
                lines.append([])
                line = lines[-1]
            line.append(start + i)
    shown: list[str] = []
    index: list[int] = []
    for n, line in enumerate(lines):
        if n:
            first = line[0] if line else len(text)
            shown.append("\n")
            index.append(first - 1 if text[first - 1:first] == " " else first)
        shown.extend(text[i] for i in line)
        index.extend(line)
    return "".join(shown), index


def _terms(text: str) -> list[tuple[int, str]]:
    """(start, term) of each space-separated part."""
    return [(m.start(), m.group()) for m in re.finditer(r"[^ ]+", text)]


class ResultField(QPlainTextEdit):
    """The generated regex, read-only, in the theme's mono font. Its height is whole lines
    only: as many as the regex needs at this width, 2 to 4 (a longer one scrolls by
    lines), so no line is ever cut through. Lines break only at spaces (wrap_regex).
    `toPlainText()` and a copied selection are the plain regex."""
    MIN_LINES, MAX_LINES = 2, 4

    def __init__(self):
        super().__init__()
        self._regex = ""
        self._index: list[int] = []
        self._columns = 0
        self.setReadOnly(True)
        self.setProperty("role", "regexResult")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        kit.font_role(self, "mono")
        self._size()

    def set_regex(self, text: str) -> None:
        if text != self._regex:
            self._regex = text
            self._columns = 0      # wrap again
        self._size()

    def toPlainText(self) -> str:   # noqa: N802
        return self._regex

    def createMimeDataFromSelection(self):   # noqa: N802
        """A selection copied by hand: the plain regex part, without the line breaks."""
        cursor = self.textCursor()
        a, b = sorted((cursor.selectionStart(), cursor.selectionEnd()))
        data = QMimeData()
        if self._index and a < b:
            lo = self._index[min(a, len(self._index) - 1)]
            hi = self._index[b - 1] + 1 if b - 1 < len(self._index) else len(self._regex)
            data.setText(self._regex[lo:hi])
        return data

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._columns = 0
            self._size()

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._size()

    def _frame(self) -> float:
        m = self.contentsMargins()
        return (self.document().documentMargin() * 2 + m.top() + m.bottom()
                + self.frameWidth() * 2)

    def columns(self) -> int:
        """Characters per line at the field's width (room kept for a scroll bar)."""
        m = self.contentsMargins()
        width = (self.width() - self.frameWidth() * 2 - m.left() - m.right()
                 - self.document().documentMargin() * 2 - 4
                 - self.verticalScrollBar().sizeHint().width())
        char = max(1.0, QFontMetricsF(self.font()).horizontalAdvance("M"))
        return max(4, int(width // char))

    def _size(self) -> None:
        columns = self.columns()
        if columns != self._columns:
            self._columns = columns
            shown, self._index = wrap_regex(self._regex, columns)
            self.setPlainText(shown)
        lines = self.document().blockCount() if self._regex else 1
        line = QFontMetricsF(self.font()).lineSpacing()
        lines = min(self.MAX_LINES, max(self.MIN_LINES, lines))
        height = math.ceil(self._frame() + lines * line)
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)


class _Side(QWidget):
    """The right column: the result and, unless the window is very small, the options
    (BuilderPage._place_options). Its minimum height is the result panel's."""

    def __init__(self, result: QWidget):
        super().__init__()
        self.result = result

    def minimumSizeHint(self):   # noqa: N802
        hint = super().minimumSizeHint()
        hint.setHeight(self.result.minimumSizeHint().height())
        return hint


# ---- a builder's state (v0.60.0) ----------------------------------------------------------

def _widget_value(widget):
    """An option widget's value as JSON (None for a widget this doesn't know)."""
    if isinstance(widget, NumberField):
        return widget.value()
    if isinstance(widget, kit.Segmented):
        return widget.value()
    if isinstance(widget, DropDown):
        return widget.currentText()
    if isinstance(widget, QPushButton) and widget.isCheckable():
        return widget.isChecked()
    return None


def _set_widget_value(widget, value) -> None:
    """Set an option widget from a saved value; a value it can't take is skipped."""
    if isinstance(widget, NumberField):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            widget.setValue(value)
    elif isinstance(widget, kit.Segmented):
        if isinstance(value, str) and value in widget.keys:
            widget.set_value(value)
    elif isinstance(widget, DropDown):
        if isinstance(value, str):
            index = widget.findText(value)
            if index >= 0:
                widget.setCurrentIndex(index)
    elif isinstance(widget, QPushButton) and widget.isCheckable():
        if isinstance(value, bool):
            widget.setChecked(value)


# ---- the builder page ---------------------------------------------------------------------

class BuilderPage(QWidget):
    """One builder tab. Subclasses set the class attributes and implement load_data,
    build_options, mod_specs, regex, describe and reset_options."""
    saved = Signal(str)        # the new entry's id
    open_entry = Signal(str)   # "Open the existing entry" after a duplicate warning
    tab = ""                   # the Regex page's key for this builder ("waystone", …)

    title = "Regex"            # the result panel's heading
    default_name = "Regex"     # the entry's name when the Name field is empty
    kind = ""                  # saved with the entry; the picker shows it as a small tag
    allow_exclude = True
    values_enabled = False     # rows with a roll range offer a minimum value
    match_options: list[tuple[str, str]] = [("any", "Want any"), ("all", "Want all")]
    match_tip = "Any: an item with at least one wanted mod matches. All: it needs every one."
    too_long_hint = " Pick fewer mods."

    def __init__(self, app, copy: Callable[[str], bool] | None = None):
        super().__init__()
        self.app = app
        self.copy_function = copy
        self._loading = False
        self._auto_name = self._auto_note = True
        self.options_panel: QWidget | None = None
        self.linked_entry: str | None = None
        """The saved entry this builder was opened from (Saved page, "Open in builder"):
        Save writes back to it until Reset (v0.60.0)."""
        self.expanded = self._saved_layout() != "compact"
        """The layout (v0.59.0): expanded (the default) has the options across the top, the
        mods below and the result with Name and Note on the right; compact keeps the options
        under the result. The last choice is kept per builder (settings `regex_layouts`)."""
        self._compact = False        # a very small window: options above the mods, no hint
        self._tight = False          # a short window: the options without heading, closer
        self._values_shown = True    # the tab shows the Min hint (not for magic items)
        try:
            self.load_data()
            self.load_error = ""
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            self.load_error = (f"The regex data can't be read ({exc}). Settings → Game data → "
                               "Update regex data makes it again.")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        if self.load_error and regex_data.missing():
            layout.addWidget(kit.text(NO_REGEX_DATA, "muted", "body", wrap=True))
            self.data_button = kit.button("Go to Update regex data", "primary")
            self.data_button.clicked.connect(lambda: self.app.show_regex_data_setting())
            layout.addWidget(self.data_button, 0, Qt.AlignmentFlag.AlignLeft)
            layout.addStretch()
            return
        if self.load_error:
            layout.addWidget(kit.text(self.load_error, "bad", "body", wrap=True))
            layout.addStretch()
            return
        self.result_panel = self._result_panel()
        self.options_panel = self._options_panel()
        self.mods_panel = self._mods_panel()
        self.left = QVBoxLayout()
        self.left.setSpacing(12)
        self.left.addWidget(self.mods_panel, 1)
        self.side = _Side(self.result_panel)
        self.side.setMinimumWidth(SIDE_MIN)
        self.side.setMaximumWidth(SIDE_MAX)
        self.side_col = QVBoxLayout(self.side)
        self.side_col.setContentsMargins(0, 0, 0, 0)
        self.side_col.setSpacing(12)
        self.side_col.addWidget(self.result_panel)
        if self.options_panel is not None:
            self.side_col.addWidget(self.options_panel)
        self.side_col.addStretch(1)
        self.body = body = QHBoxLayout()
        body.setSpacing(14)
        body.addLayout(self.left, SPLIT[0])    # the mods; the right column gets enough width
        body.addWidget(self.side, SPLIT[1])    # that the options wrap into few lines
        layout.addLayout(body, 1)
        # the links in the theme's link colour; your browser opens one, on your click only
        self.credit = kit.LinkText(credit_text())
        self.layout_switch = kit.button("", "link")
        kit.font_role(self.layout_switch, "small")
        self.layout_switch.clicked.connect(self.toggle_layout)
        self._label_layout_switch()
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(16)
        footer.addWidget(self.credit, 1)
        footer.addWidget(self.layout_switch, 0, Qt.AlignmentFlag.AlignTop)
        if self.options_panel is None:   # nothing to place differently
            self.layout_switch.hide()
        self.footer = footer
        layout.addLayout(footer)
        self.mods.set_mods(self.mod_specs())
        self.sync_values_note()
        self.update_result()

    # ---- to implement ----

    def load_data(self) -> None:
        raise NotImplementedError

    def data_date(self) -> str:
        return "?"

    def build_options(self, form: OptionForm) -> bool:
        """Add the tab's option rows to the form; False if the tab has no options."""
        return False

    def mod_specs(self) -> list[ModSpec]:
        raise NotImplementedError

    def regex(self) -> str:
        raise NotImplementedError

    def describe(self) -> tuple[str, str]:
        raise NotImplementedError

    def reset_options(self) -> None:
        pass

    def state_widgets(self) -> dict:
        """The option widgets whose values make up the builder's state, by a stable name,
        in the order they are restored (v0.60.0: "Open in builder")."""
        return {}

    def mods_heading(self) -> str:
        return "Mods"

    # ---- building the widgets ----

    def _result_panel(self) -> QWidget:
        self.length = kit.text("", "muted", "figureLarge")
        self.length_unit = kit.text("characters", "help", "small")
        self.gauge = kit.Gauge(38)
        heading = kit.Heading(self.title)
        count = kit.BaselineRow(self.length, self.length_unit, spacing=6, stretch_at=2)
        head = QHBoxLayout()
        head.setSpacing(10)
        # Name and Note go behind this toggle in a short window (BuilderPage._place_options);
        # it sits in the head row, so it costs no height
        self.details_toggle = kit.button("Name and note ▸", "quiet",
                                         "Show the saved entry's name and note.")
        self.details_toggle.setCheckable(True)
        self.details_toggle.setVisible(False)
        self.details_toggle.toggled.connect(self._toggle_details)
        head.addLayout(kit.vbox(heading, count, spacing=2), 1)
        head.addWidget(self.details_toggle, 0, Qt.AlignmentFlag.AlignBottom)
        head.addWidget(self.gauge, 0, Qt.AlignmentFlag.AlignTop)
        self.result = ResultField()
        self.result.setPlaceholderText("Pick mods or options: the regex appears here.")
        self.problem = kit.text("", "bad", "small", wrap=True)
        self.problem.setVisible(False)

        self.copy_button = kit.button("Copy", "primary",
                                      "Put the regex on the clipboard (once, on this click); "
                                      "paste it into the game's search box yourself.")
        self.copy_button.clicked.connect(lambda: self.copy())
        self.save_button = kit.button("Save as entry", "",
                                      "Add it to the saved regexes (and the Ctrl+Alt+R picker) "
                                      "with this name and note.")
        self.save_button.clicked.connect(lambda: self.save())
        self.reset_button = kit.button("Reset", "quiet", "Clear every choice on this tab.")
        self.reset_button.clicked.connect(lambda: self.reset())
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.copy_button, 1)
        buttons.addWidget(self.save_button, 1)
        buttons.addWidget(self.reset_button)
        # opened from a saved entry: Save updates it, this adds a new one (v0.71.6)
        self.save_new_button = kit.button("Save as new", "quiet",
                                          "Add it as a new saved entry; the one this builder "
                                          "was opened from stays as it is.")
        self.save_new_button.clicked.connect(lambda: self.save(as_new=True))
        save_new = QHBoxLayout()
        save_new.setContentsMargins(0, 0, 0, 0)
        save_new.addStretch(1)
        save_new.addWidget(self.save_new_button)
        self.message = kit.text("", "muted", "small", wrap=True)
        self.message.setVisible(False)

        self.name = kit.LineField("The saved entry's name (suggested from your choices until "
                                  "you edit it).")
        self.name.textEdited.connect(self._name_edited)
        self.note = kit.NoteField(lines=3, min_lines=1)
        self.note.setToolTip("The saved entry's note (follows your choices until you edit "
                             "it).")
        self.note.textEdited.connect(self._note_edited)
        # usable in the smallest window (v0.24.1; the layout test holds them to it)
        self.name.setMinimumWidth(100)
        self.note.setMinimumWidth(80)
        # Name and Note: shown when there is room, else behind the "Name and note" toggle
        # (the note shrinks to one line first; BuilderPage._place_options)
        self.details = QWidget()
        self.details_grid = QGridLayout(self.details)
        self.details_grid.setContentsMargins(0, 2, 0, 0)
        self.details_grid.setVerticalSpacing(6)
        self.details_grid.setHorizontalSpacing(10)
        self.name_label = kit.text("Name", "fieldLabel", "label")
        self.note_label = kit.text("Note", "fieldLabel", "label")
        self._inline = None
        self.set_details_inline(False)
        panel, col = kit.panel(spacing=8)
        col.addLayout(head)
        col.addWidget(self.result)
        col.addWidget(self.problem)
        col.addLayout(buttons)
        col.addLayout(save_new)
        self.save_new_button.setVisible(False)   # only after it has a parent (no flash)
        col.addWidget(self.message)
        col.addWidget(self.details, 1)
        panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        return panel

    def set_details_inline(self, inline: bool) -> None:
        """Name and Note with their labels above the fields, or beside them (the expanded
        layout: two label lines fewer, so they stay open in a 1024x640 window)."""
        if inline == self._inline:
            return
        self._inline = inline
        grid = self.details_grid
        for w in (self.name_label, self.name, self.note_label, self.note):
            grid.removeWidget(w)
        top = Qt.AlignmentFlag.AlignTop
        if inline:
            fm = QFontMetricsF(self.name_label.font())
            pad = max(0, round((self.name.sizeHint().height() - fm.height()) / 2))
            for label in (self.name_label, self.note_label):
                label.setContentsMargins(0, pad, 0, 0)
            grid.addWidget(self.name_label, 0, 0, top)
            grid.addWidget(self.name, 0, 1)
            grid.addWidget(self.note_label, 1, 0, top)
            grid.addWidget(self.note, 1, 1)
            grid.setRowStretch(1, 1)
            grid.setRowStretch(3, 0)
            grid.setColumnStretch(1, 1)
        else:
            for label in (self.name_label, self.note_label):
                label.setContentsMargins(0, 0, 0, 0)
            grid.addWidget(self.name_label, 0, 0, 1, 2)
            grid.addWidget(self.name, 1, 0, 1, 2)
            grid.addWidget(self.note_label, 2, 0, 1, 2)
            grid.addWidget(self.note, 3, 0, 1, 2)
            grid.setRowStretch(1, 0)
            grid.setRowStretch(3, 1)
            grid.setColumnStretch(1, 1)

    def _toggle_details(self, shown: bool) -> None:
        self.details_toggle.setText("Name and note ▾" if shown else "Name and note ▸")
        self._place_options()

    def _options_panel(self) -> QWidget | None:
        form = OptionForm()
        if not self.build_options(form):
            form.deleteLater()
            return None
        self.options = form
        panel, col = kit.panel(spacing=10)
        self.options_heading = kit.Heading("Options")
        col.addWidget(self.options_heading)
        col.addWidget(form)
        return panel

    def _mods_panel(self) -> QWidget:
        how = ("Left-click a mod to want it (green), again to drop it. Right-click to exclude "
               "it (red), again to drop it." if self.allow_exclude
               else "Click a mod to want it, again to drop it.")
        how += " Hover for the rolls and the regex."
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter mods…")
        self.filter.setToolTip(how)
        self.filter.setClearButtonEnabled(True)
        self.filter.setMinimumWidth(140)
        self.filter.textChanged.connect(lambda text: self.mods.set_filter(text))
        self.match = ChipChoice(self.match_options)
        self.match.setToolTip(self.match_tip)
        self.match.changed.connect(self._changed)
        self.counts = kit.text("", "muted", "body")
        self.counts.setToolTip(how)
        self.mods_title = kit.text(self.mods_heading(), "help", "label")   # the Mod column
        self.mods_title.setToolTip(how)
        right = QWidget()
        rrow = QHBoxLayout(right)
        rrow.setContentsMargins(0, 0, 0, 0)
        rrow.setSpacing(12)
        rrow.addStretch(1)
        rrow.addWidget(self.counts)
        rrow.addWidget(self.match)
        top = kit.Adaptive(self.filter, right, spacing=12, stretch_first=True)
        self.how_line = hint("")
        self.how_line.setToolTip(how + (" " + VALUES_HELP if self.values_enabled else ""))
        panel, col = kit.panel(spacing=8)
        col.addWidget(top)
        col.addWidget(self.how_line)
        self.range_head = kit.text("Range", "help", "label",
                                   align=Qt.AlignmentFlag.AlignRight)
        self.min_head = kit.text("Min", "help", "label", align=Qt.AlignmentFlag.AlignCenter,
                                 tip=VALUES_HELP)
        self.min_head.setFixedWidth(VALUE_WIDTH)
        if not self.values_enabled:   # never setVisible(True) before it has a parent (v0.37.1)
            self.min_head.hide()
        heads = QHBoxLayout()
        heads.setContentsMargins(8 + kit.Mark.SIZE + 10, 4, 8 + 8, 2)
        heads.setSpacing(10)
        heads.addWidget(self.mods_title, 1)
        heads.addWidget(self.range_head)
        heads.addWidget(self.min_head)
        self._heads = heads
        col.addLayout(heads)
        col.addWidget(kit.divider())
        self.mods = ModList(self.allow_exclude, self.values_enabled)
        self.mods.changed.connect(self._changed)
        self.mods.built.connect(self._sync_heads)
        col.addWidget(self.mods, 1)
        return panel

    def _sync_heads(self) -> None:
        """The column heads over the Range and Min columns of the rows."""
        width = self.mods.range_width
        self.range_head.setVisible(width > 0)
        if width:
            self.range_head.setFixedWidth(width)
        bar = self.mods.verticalScrollBar().sizeHint().width()
        m = self._heads.contentsMargins()
        self._heads.setContentsMargins(m.left(), m.top(), 8 + 8 + bar, m.bottom())
        has_min = self.values_enabled and any(r.value_edit is not None
                                              for r in self.mods.rows.values())
        self.min_head.setVisible(has_min)

    # ---- the layout: expanded or compact ----

    def layout_key(self) -> str:
        return (self.kind or type(self).__name__).lower()

    def _saved_layout(self) -> str:
        layouts = getattr(getattr(self.app, "settings", None), "regex_layouts", None)
        return layouts.get(self.layout_key(), "") if isinstance(layouts, dict) else ""

    def _label_layout_switch(self) -> None:
        if self.expanded:
            self.layout_switch.setText("Compact layout")
            self.layout_switch.setToolTip("Put the options under the regex, on the right "
                                          "(kept for this builder).")
        else:
            self.layout_switch.setText("Expanded layout")
            self.layout_switch.setToolTip("Put the options across the top, with Name and "
                                          "Note open beside the mods (kept for this "
                                          "builder).")

    def toggle_layout(self) -> None:
        """The footer's switch: the other layout, remembered for this builder."""
        self.expanded = not self.expanded
        self._label_layout_switch()
        settings = getattr(self.app, "settings", None)
        if settings is not None and isinstance(getattr(settings, "regex_layouts", None), dict):
            settings.regex_layouts = {**settings.regex_layouts,
                                      self.layout_key(): ("expanded" if self.expanded
                                                          else "compact")}
            path = getattr(self.app, "settings_path", None)
            if path is not None:
                settings.save(path)
        self._place_options()

    def _put_options(self, where: str) -> None:
        """Move the options panel to "side" (under the result), "left" (above the mods)
        or "top" (across the page, above mods and result)."""
        panel = self.options_panel
        places = {"side": (self.side_col, 1), "left": (self.left, 0),
                  "top": (self.layout(), 0)}
        target, index = places[where]
        if target.indexOf(panel) >= 0:
            return
        for layout, _ in places.values():
            if layout.indexOf(panel) >= 0:
                layout.removeWidget(panel)
        target.insertWidget(index, panel)

    def options_place(self) -> str:
        """Where the options are now: "side", "left", "top" or "" (none)."""
        panel = self.options_panel
        if panel is None:
            return ""
        for name, layout in (("side", self.side_col), ("left", self.left),
                             ("top", self.layout())):
            if layout.indexOf(panel) >= 0:
                return name
        return ""

    # ---- the options' place ----

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._place_options()

    def event(self, event) -> bool:
        # a theme switch changes the fonts, so the heights, without a resize
        if event.type() == QEvent.Type.LayoutRequest and self.options_panel is not None:
            self._place_options()
        return super().event(event)

    def _place_options(self) -> None:
        if not hasattr(self, "details"):
            return
        if self.expanded and self.options_panel is not None:
            self._place_expanded()
        else:
            self._place_compact()

    def _options_width(self, width: int) -> int:
        """The options' own width in a panel this wide: without the panel's margins, which
        the theme sets on the panel itself (kit.Panel), not on its layout (1.0.14.3: read
        from the layout they were 0, so at some widths the rows were counted on fewer lines
        than they take; the tight options then saved more than estimated and the panel
        switched between tight and open without end)."""
        panel = self.options_panel
        own, inner = panel.contentsMargins(), panel.layout().contentsMargins()
        return max(1, width - own.left() - own.right() - inner.left() - inner.right())

    def _place_expanded(self) -> None:
        """The expanded layout: the options across the top (their heading and some row
        spacing go first in a short window), the mods below on the left and the result with
        Name and Note on the right; only when even that doesn't fit do Name and Note go
        behind the "Name and note" toggle (and the hint line above the mods)."""
        panel = self.options_panel
        self._put_options("top")
        self.options.set_across(True)
        self.set_details_inline(True)
        outer = self.layout().spacing()
        room = self.height() - self.credit.height() - outer
        rcol = self.result_panel.layout().spacing()
        width = max(1, self.width())
        measured = (panel.heightForWidth(width) if panel.hasHeightForWidth()
                    else panel.minimumSizeHint().height())
        tight_saves = (self.options_heading.sizeHint().height() + panel.layout().spacing()
                       + self.options.tight_saves(self._options_width(width)))
        full = measured + (tight_saves if self._tight else 0)

        def shown(w: QWidget) -> int:
            return 0 if w.isHidden() else w.minimumSizeHint().height() + rcol
        base = self.result_panel.minimumSizeHint().height() - shown(self.details)
        details = self.details.minimumSizeHint().height() + rcol
        opened = details if self.details_toggle.isChecked() else 0
        if base + details + full + outer <= room:
            tight, behind = False, False
        elif base + details + full - tight_saves + outer <= room:
            tight, behind = True, False
        else:
            tight, behind = True, True
        self.details_toggle.setVisible(behind)
        self.details.setVisible(not behind or self.details_toggle.isChecked())
        compact = behind and base + opened + full - tight_saves + outer > room
        if (tight, compact) != (self._tight, self._compact):
            self._tight, self._compact = tight, compact
            self.sync_values_note()
        if self.body.stretch(0) != SPLIT[0]:
            self.body.setStretch(0, SPLIT[0])
            self.body.setStretch(1, SPLIT[1])
        if panel.hasHeightForWidth():
            height = panel.heightForWidth(width)
            if panel.minimumHeight() != height:
                panel.setMinimumHeight(height)

    def _place_compact(self) -> None:
        """Make the right column fit the window, in this order (the maintainer's rule of
        2026-12-08): the note shrinks to one line (the layout does it: the note is the only
        part that shrinks); then Name and Note go behind the "Name and note" toggle; then
        the options lose their heading and some row spacing; only in a very small window do
        the options move above the mods (and the hint line goes). The heights are taken as
        if everything were shown, so the choice never flips back and forth."""
        if self.options_panel is not None:
            self.options.set_across(False)
        self.set_details_inline(False)
        room = self.height() - self.credit.height() - self.layout().spacing()
        rcol = self.result_panel.layout().spacing()

        def shown(w: QWidget) -> int:
            return 0 if w.isHidden() else w.minimumSizeHint().height() + rcol
        base = self.result_panel.minimumSizeHint().height() - shown(self.details)
        details = self.details.minimumSizeHint().height() + rcol
        toggle = 0          # in the head row: no height of its own
        panel = self.options_panel
        # the right column's width beside the mods (not its narrower width while the
        # options are above them: the decision must not depend on its own result)
        width = min(SIDE_MAX, max(SIDE_MIN, round(
            (self.width() - self.body.spacing()) * SPLIT[1] / sum(SPLIT))))
        if panel is not None:
            measured = (panel.heightForWidth(width) if panel.hasHeightForWidth()
                        else panel.minimumSizeHint().height())
            tight_saves = (self.options_heading.sizeHint().height() + panel.layout().spacing()
                           + self.options.tight_saves(self._options_width(width)))
            full = measured + (tight_saves if self._tight else 0)
            options = (full + self.side_col.spacing(),
                       full - tight_saves + self.side_col.spacing())
        else:
            options = (0, 0)
        opened = toggle + (details if self.details_toggle.isChecked() else 0)
        if base + details + options[0] <= room:
            level = 0                       # everything on the right
        elif base + opened + options[0] <= room:
            level = 1                       # Name and Note behind the toggle
        elif base + opened + options[1] <= room:
            level = 2                       # and the options tight
        else:
            level = 3                       # the options above the mods
        behind = base + details > room if level == 3 else level >= 1
        self.details_toggle.setVisible(behind)
        self.details.setVisible(not behind or self.details_toggle.isChecked())
        tight, compact = level >= 2, level == 3
        if (tight, compact) != (self._tight, self._compact):
            self._tight, self._compact = tight, compact
            self.sync_values_note()
        if panel is None:
            return
        split = SPLIT if level < 3 else SPLIT_ABOVE
        if self.body.stretch(0) != split[0]:
            self.body.setStretch(0, split[0])
            self.body.setStretch(1, split[1])
        self._put_options("side" if level < 3 else "left")
        # the column's layout doesn't ask for the wrapped rows' height: hold it to it
        column = self.side.width() if level < 3 else self.mods_panel.width()
        if panel.hasHeightForWidth() and column > 0:
            height = panel.heightForWidth(column)
            if panel.minimumHeight() != height:
                panel.setMinimumHeight(height)

    def _hints(self) -> list[QLabel]:
        """The hint a very small window leaves out (its text is in the tooltips)."""
        return [self.how_line] if hasattr(self, "how_line") else []

    def sync_values_note(self) -> None:
        """The one hint line above the mods (the Min part only when the tab offers
        minimums; none in a very small window) and the options' heading and spacing."""
        if hasattr(self, "how_line"):
            parts = (["Left-click: want", "right-click: exclude"] if self.allow_exclude
                     else ["Click: want"])
            if self.values_enabled and self._values_shown:
                parts.append("Min: lowest roll")         # hover: in the tooltip
            else:
                parts.append("hover: rolls and regex")
            self.how_line.setText(" · ".join(parts))
            self.how_line.setVisible(not self._compact)
        if self.options_panel is not None:   # the options: no heading, closer rows
            self.options_heading.setVisible(not self._tight)
            self.options.set_tight(self._tight)

    # ---- state ----

    def _changed(self, *_) -> None:
        if self._loading:
            return
        self.update_result()

    # ---- the state kept with a saved entry (v0.60.0) ----

    def state(self) -> dict:
        """The picks and options as plain JSON values: {"options": {name: value},
        "match": …, "mods": [[key, state, minimum or None], …]} (a tuple key as a list)."""
        options = {}
        for name, widget in self.state_widgets().items():
            value = _widget_value(widget)
            if value is not None:
                options[name] = value
        mods = []
        for key, row in self.mods.rows.items():
            if row.state:
                mods.append([list(key) if isinstance(key, tuple) else key, row.state,
                             row.value()])
        return {"options": options, "match": self.match.value(), "mods": mods}

    def pick_texts(self, state: dict) -> list[str]:
        """The picked mods' texts, in the order of the state's "mods"."""
        texts = {json.dumps(list(k) if isinstance(k, tuple) else k): row.spec.text
                 for k, row in self.mods.rows.items()}
        return [texts.get(json.dumps(item[0]), "") for item in state["mods"]]

    def _row_key(self, by_json: dict, saved, text: str | None):
        """The row a saved pick means: its key's, when that is still the same mod; else the one
        row with its text (other regex data numbers the mods differently); else None."""
        key = by_json.get(json.dumps(saved))
        if not text or (key is not None and self.mods.rows[key].spec.text == text):
            return key
        same = [k for k, row in self.mods.rows.items() if row.spec.text == text]
        return same[0] if len(same) == 1 else None

    def restore(self, state: dict, name: str = "", note: str = "", texts=None) -> bool:
        """Show a saved state again (the Saved page's "Open in builder"): the options in
        their order, the mods (rebuilt for the chosen options), the match switch, and the
        entry's name and note as if typed. Picks the data no longer has are left out
        (`left_out`); `texts`: the picks' own texts, saved since 1.0.20.5.
        Returns False when the state isn't one this builder can read."""
        if not isinstance(state, dict) or not hasattr(self, "mods"):
            return False
        texts = texts if isinstance(texts, list) else []
        self.left_out = 0
        self._loading = True
        try:
            self.filter.clear()
            self.reset_options()           # the defaults first (wide ranges, rare items)
            options = state.get("options") if isinstance(state.get("options"), dict) else {}
            widgets = self.state_widgets()
            for key, widget in widgets.items():
                if key in options:
                    _set_widget_value(widget, options[key])
            self.after_restore_options()
            self.mods.set_mods(self.mod_specs())
            self.mods.clear()
            match = state.get("match")
            if isinstance(match, str) and match in self.match.keys:
                self.match.set_value(match)
            by_json = {json.dumps(list(k) if isinstance(k, tuple) else k): k
                       for k in self.mods.rows}
            for n, item in enumerate(state.get("mods") or []):
                if not isinstance(item, list) or len(item) != 3:
                    continue
                key = self._row_key(by_json, item[0], texts[n] if n < len(texts) else None)
                if key is None or item[1] not in (WANT, EXCLUDE):
                    self.left_out += key is None
                    continue
                self.mods.set_state(key, item[1])
                if isinstance(item[2], int) and item[2] > 0:
                    self.mods.set_value(key, item[2])
        finally:
            self._loading = False
        self._auto_name, self._auto_note = not name, not note
        self.update_result()
        self._loading = True
        if name:
            self.name.setText(name)
            self.name.setCursorPosition(0)
        if note:
            self.note.setText(note)
            self.note.setCursorPosition(0)
            self.note.setToolTip(note)
        self._loading = False
        return True

    def after_restore_options(self) -> None:
        """After the options were set from a saved state (a tab that shows parts by its
        options does that here)."""

    def update_result(self) -> None:
        text = self.regex()
        limit = self.app.regex_store().limit
        over = len(text) > limit
        self.result.set_regex(text)
        kit.set_prop(self.result, "over", "true" if over else "false")
        self.length.setText(f"{len(text)} / {limit}")
        self.length.setToolTip("Characters; the game's search box takes at most "
                               f"{limit}.")
        kit.set_prop(self.length, "role", "error" if over else "muted")
        self.gauge.set_value(len(text), limit)
        self.problem.setText(too_long_text(len(text), limit) + self.too_long_hint
                             if over else "")
        self.problem.setVisible(over)
        name, note = self.describe()
        self._loading = True
        if self._auto_name:
            self.name.setText(name)
        if self._auto_note:
            self.note.setText(note)
            self.note.setCursorPosition(0)
        self.name.setCursorPosition(0)
        self.note.setToolTip(self.note.text())
        self._loading = False
        self.save_button.setEnabled(bool(text))
        self.save_new_button.setEnabled(bool(text))
        self.copy_button.setEnabled(bool(text) and not over)
        wanted, unwanted = len(self.mods.wanted()), len(self.mods.unwanted())
        parts = [f"{wanted} wanted"] + ([f"{unwanted} excluded"] if self.allow_exclude else [])
        self.counts.setText(" · ".join(parts))
        kit.set_prop(self.counts, "role", "accent" if wanted or unwanted else "muted")
        self._message("", ok=None)

    def _name_edited(self, _text: str) -> None:
        self._auto_name = False

    def _note_edited(self, _text: str) -> None:
        self._auto_note = False

    # ---- actions ----

    def copy(self) -> bool:
        """One clipboard write, on the Copy click (the Regex page does it)."""
        text = self.regex()
        limit = self.app.regex_store().limit
        if not text or self.copy_function is None:
            return False
        if len(text) > limit:
            self._message("Too long for the game's search box: not copied.", ok=False)
            return False
        if not self.copy_function(text):
            self._message("Couldn't copy: another program is using the clipboard. Click "
                          "again.", ok=False)
            return False
        self._message("Copied. Paste it into the game's search box (Ctrl+F, Ctrl+V).", ok=True)
        return True

    def link_entry(self, entry_id: str | None) -> None:
        """Opened from a saved entry (or unlinked by Reset): Save writes back to it."""
        self.linked_entry = entry_id
        linked = entry_id is not None
        self.save_button.setText("Save to entry" if linked else "Save as entry")
        self.save_new_button.setVisible(linked)
        self.save_button.setToolTip(
            "Save your changes to the saved entry this builder was opened from (its place "
            "on the wheel stays)." if linked else
            "Add it to the saved regexes (and the Ctrl+Alt+R picker) with this name and note.")

    def builder_state(self) -> dict:
        if not self.tab:
            return {}
        state = self.state()
        return {"tab": self.tab, "state": state, "texts": self.pick_texts(state)}

    def check_picks(self, regex: str, with_texts: bool) -> None:
        """After an entry was opened: says so when its picks may not be the ones it was saved
        with, because the regex data changed since. Its saved regex stays as it is until Save."""
        if self.left_out:
            mods = "1 pick is" if self.left_out == 1 else f"{self.left_out} picks are"
            self._message(f"{mods} no longer in the regex data and left out. Your saved regex "
                          "stays as it is until you save.", ok=False)
        elif not with_texts and self.regex() != regex:
            self._message("The regex data changed since you saved this, so check the picks before "
                          "you save. Until then your saved regex stays as it is.", ok=False)

    def save(self, as_new: bool = False) -> str | None:
        """Add the regex as a new saved entry (or, when opened from one, save to that
        entry; `as_new`: "Save as new", a new entry all the same, which this builder then
        saves to), with the builder's state for "Open in builder"; returns its id."""
        text = self.regex()
        if not text:
            return None
        store = self.app.regex_store()
        linked = store.get(self.linked_entry) if self.linked_entry and not as_new else None
        if linked is not None:
            entry = store.update(linked.id, name=self.name.text().strip() or linked.name,
                                 note=self.note.text().strip(), regex=text,
                                 builder=self.builder_state())
            self._message(f"Saved to “{entry.name}”." + (
                " It's too long to use in the game." if entry.length > store.limit else ""),
                ok=entry.length <= store.limit)
            self.saved.emit(entry.id)
            return entry.id
        existing = store.find_duplicate(text)
        if existing is not None:
            answer = self.ask_duplicate(existing)
            if answer == "open":
                self.open_entry.emit(existing.id)
                return None
            if answer != "save":
                return None
        entry = store.add(self.name.text().strip() or self.default_name,
                          self.note.text().strip(), text, kind=self.kind,
                          builder=self.builder_state())
        if as_new:
            self.link_entry(entry.id)   # its next Save updates the new entry
        if entry.length > store.limit:
            self._message("Saved, but too long to use in the game.", ok=False)
        else:
            self._message(f"Saved as “{entry.name}”: it's in the list and in the picker.",
                          ok=True)
        self.saved.emit(entry.id)
        return entry.id

    def ask_duplicate(self, existing) -> str:
        """The regex is already saved as another entry: "open" it, "save" anyway or
        "cancel" (tests replace this)."""
        return ask_duplicate(self, existing)

    def reset(self) -> None:
        self._loading = True
        self.reset_options()
        self.match.set_value(self.match.keys[0])
        self.mods.clear()
        self.filter.clear()
        self._loading = False
        self._auto_name = self._auto_note = True
        self.link_entry(None)
        self.update_result()

    def _message(self, text: str, ok: bool | None) -> None:
        kit.set_prop(self.message, "role", {True: "good", False: "bad", None: "muted"}[ok])
        self.message.setText(text)
        self.message.setVisible(bool(text))
