"""The Regex page's Saved tab, built around the in-game picker (v0.60.0, the maintainer's prompt
of 2026-12-10, Part 4): the entries as cards, grouped by the picker's wheel pages (8 per
page, slots 1–8 in the picker's order), reordered by dragging (also to another page) or
Alt+arrows; a click opens the entry in the side panel (ui/pages/regex.py); a preview of
the chosen wheel page is drawn by the in-game picker at its own size (v0.71.4).

The grid's columns (2 to 4) are worked out from the available width when it changes,
once: the cards have a fixed height, so nothing measures itself again (as in the v0.44.2
fix of the Build page)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QByteArray, QMimeData, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFontMetricsF, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from ...regex_store import RegexEntry, strip_kind
from .. import kit, live_resize, themes
from ..regex_picker import PER_PAGE, RegexPicker, page_count
from .regex_builder import wrap_regex
from ..widgets import Label

MIME = "application/x-regex-entry"
"""A dragged card carries its entry's id under this type (inside this window only)."""
CARD_MIN, CARD_GAP = 230, 12
COLUMNS = (1, 4)
"""1 column only when two don't fit (the open editor and the wheel beside, v0.71.4)."""
REGEX_LINES = 3


def columns_for(width: int) -> int:
    """2 to 4 columns, as many as fit at CARD_MIN each; 1 when two don't."""
    fit = (width + CARD_GAP) // (CARD_MIN + CARD_GAP)
    return max(COLUMNS[0], min(COLUMNS[1], fit))


class RegexLines(Label):
    """The regex in the code font, wrapped at spaces, at most 3 lines, then "…"; always
    3 lines high, so every card has the same height."""

    def __init__(self):
        super().__init__()
        self._regex = ""
        self._shown_for = None
        self.setProperty("role", "help")
        kit.font_role(self, "mono")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._sync_height()

    def set_regex(self, regex: str) -> None:
        self._regex = regex
        self._shown_for = None
        self._fill()

    def _sync_height(self) -> None:
        line = QFontMetricsF(self.font()).lineSpacing()
        self.setFixedHeight(int(line * REGEX_LINES + 2))

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange):
            self._sync_height()
            self._shown_for = None
            self._fill()

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._fill()

    def _fill(self) -> None:
        width = self.width()
        if (width, self._regex) == self._shown_for:
            return
        self._shown_for = (width, self._regex)
        if not self._regex:
            self.setText("(empty)")
            return
        char = max(1.0, QFontMetricsF(self.font()).horizontalAdvance("M"))
        columns = max(8, int(width // char))
        shown, _index = wrap_regex(self._regex, columns)
        lines = shown.split("\n")
        if len(lines) > REGEX_LINES:
            last = lines[REGEX_LINES - 1]
            lines = lines[:REGEX_LINES - 1] + [last[:max(0, columns - 1)].rstrip() + "…"]
        self.setText("\n".join(lines))


class SlotBadge(QWidget):
    """The slot number (1–8) in a round accent badge; `text()` is the number."""

    def __init__(self, slot: int):
        super().__init__()
        self._text = str(slot)
        kit.font_role(self, "small")
        self.setToolTip(f"Slot {slot} of this wheel page (the picker's order)")
        self._sync()

    def text(self) -> str:
        return self._text

    def _sync(self) -> None:
        side = int(QFontMetricsF(self.font()).height()) + 4
        self.setFixedSize(side, side)

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if event.type() == event.Type.FontChange:
            self._sync()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent))
        p.drawEllipse(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))
        p.setPen(QColor(t.on_accent))
        p.setFont(self.font())
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()


class EntryCard(QFrame):
    """One saved entry: slot number, name, kind tag, the note's first line, the regex (3
    lines), its length against the limit with the meter, and Copy. A click selects it
    (the side panel opens it); a drag moves it; Alt+arrows move it one place."""
    clicked = Signal(str)
    hovered = Signal(str)
    """The mouse entered this card (its id) or left it ("")."""
    copy_clicked = Signal(str)
    dropped = Signal(str, str, bool)   # dragged id, onto this id, after it (else before)
    moved = Signal(str, int)           # id, Alt+arrow direction (-1, +1, -columns, +columns)

    def __init__(self, entry: RegexEntry, slot: int, limit: int):
        super().__init__()
        self.entry_id = entry.id
        self.setProperty("role", "entryCard")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._press: QPoint | None = None
        self.slot = SlotBadge(slot)
        # the name as the wheel shows it: the kind is the tag beside it
        self.name = kit.Elided(strip_kind(entry.name, entry.kind), "", "strong")
        self.name.setToolTip(entry.name)
        kind = entry.kind or "Custom"
        self.kind = kit.text(kind, "kindTag", "small",
                             tip="Made on the builder tab of this kind" if entry.kind
                             else "Written or pasted by hand")
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self.slot, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.name, 1)
        head.addWidget(self.kind)
        first = entry.note.strip().split("\n")[0] if entry.note.strip() else ""
        self.note = kit.Elided(first or " ", "muted", "small")
        self.note.setToolTip(entry.note)
        self.regex = RegexLines()
        self.regex.set_regex(entry.regex)
        self.regex.setToolTip(entry.regex)
        over = entry.length > limit
        self.length = kit.text(f"{entry.length} / {limit}", "bad" if over else "help",
                               "figureSmall")
        self.gauge = kit.Gauge(18)
        self.gauge.set_value(entry.length, limit)
        self.copy_button = kit.button("Copy", "quiet")
        usable = entry.usable(limit)
        self.copy_button.setEnabled(usable)
        self.copy_button.setToolTip("Put the regex on the clipboard (once, on this click)."
                                    if usable else entry.problem(limit))
        self.copy_button.clicked.connect(lambda: self.copy_clicked.emit(self.entry_id))
        foot = QHBoxLayout()
        foot.setSpacing(6)
        foot.addWidget(self.gauge, 0, Qt.AlignmentFlag.AlignVCenter)
        foot.addWidget(self.length, 0, Qt.AlignmentFlag.AlignVCenter)
        foot.addStretch(1)
        foot.addWidget(self.copy_button)
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 10, 10, 8)
        col.setSpacing(5)
        col.addLayout(head)
        col.addWidget(self.note)
        col.addWidget(self.regex)
        col.addLayout(foot)
        tip = entry.problem(limit)
        if tip:
            self.setToolTip(tip)

    def set_chosen(self, chosen: bool) -> None:
        kit.set_prop(self, "chosen", "true" if chosen else "false")

    def set_linked(self, linked: bool) -> None:
        """Its slot is hovered on the wheel preview (v0.71.4)."""
        kit.set_prop(self, "linked", "true" if linked else "false")

    def enterEvent(self, event) -> None:   # noqa: N802
        self.hovered.emit(self.entry_id)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802
        self.hovered.emit("")
        super().leaveEvent(event)

    # ---- clicks, drags, keys ----

    def mousePressEvent(self, event) -> None:   # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:   # noqa: N802
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return super().mouseMoveEvent(event)
        if (event.position().toPoint() - self._press).manhattanLength() < \
                QApplication.startDragDistance():
            return
        self._press = None
        drag = QDrag(self)
        data = QMimeData()
        data.setData(MIME, QByteArray(self.entry_id.encode("utf-8")))
        drag.setMimeData(data)
        picture = self.grab()
        drag.setPixmap(picture.scaledToWidth(max(1, picture.width() // 2),
                                             Qt.TransformationMode.SmoothTransformation))
        drag.setHotSpot(QPoint(picture.width() // 4, 10))
        drag.exec(Qt.DropAction.MoveAction)

    def mouseReleaseEvent(self, event) -> None:   # noqa: N802
        if self._press is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press = None
            self.clicked.emit(self.entry_id)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:   # noqa: N802
        alt = event.modifiers() & Qt.KeyboardModifier.AltModifier
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -100,
                 Qt.Key.Key_Down: 100}
        if alt and event.key() in steps:
            self.moved.emit(self.entry_id, steps[event.key()])
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self.entry_id)
            event.accept()
            return
        super().keyPressEvent(event)

    def _dragged_id(self, event) -> str | None:
        data = event.mimeData()
        if not data.hasFormat(MIME):
            return None
        dragged = bytes(data.data(MIME)).decode("utf-8", "replace")
        return dragged if dragged != self.entry_id else None

    def dragEnterEvent(self, event) -> None:   # noqa: N802
        if self._dragged_id(event):
            kit.set_prop(self, "drop", "true")
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:   # noqa: N802
        if self._dragged_id(event):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:   # noqa: N802
        kit.set_prop(self, "drop", "false")
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:   # noqa: N802
        kit.set_prop(self, "drop", "false")
        dragged = self._dragged_id(event)
        if dragged:
            after = event.position().x() > self.width() / 2
            event.acceptProposedAction()
            self.dropped.emit(dragged, self.entry_id, after)


class PageHeading(QPushButton):
    """A "Wheel page N" heading: a click shows that page in the preview; a card dropped on
    it goes to that page's first slot."""
    dropped = Signal(str, int)

    def __init__(self, page: int):
        super().__init__(f"Wheel page {page + 1}")
        self.page = page
        self.setProperty("role", "pageHeading")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Show this page in the wheel preview. Drop a card here to put it "
                        "first on this page.")
        kit.font_role(self, "label")
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:   # noqa: N802
        if event.mimeData().hasFormat(MIME):
            kit.set_prop(self, "drop", "true")
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:   # noqa: N802
        kit.set_prop(self, "drop", "false")
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:   # noqa: N802
        kit.set_prop(self, "drop", "false")
        dragged = bytes(event.mimeData().data(MIME)).decode("utf-8", "replace")
        event.acceptProposedAction()
        self.dropped.emit(dragged, self.page)


class CardGrid(QWidget):
    """The cards by wheel page: "Wheel page N" (a click shows it in the preview, a card
    dropped on it goes to its first slot), then a grid of up to 8 cards. Columns from the
    width (`set_width`), rebuilt only when they change or the entries do."""
    page_clicked = Signal(int)
    page_dropped = Signal(str, int)

    def __init__(self):
        super().__init__()
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(0, 0, 4, 0)
        self.col.setSpacing(8)
        self.columns = COLUMNS[0]
        self.chosen_page = 0
        """The page shown in the preview: its heading is marked (kept when rebuilt)."""
        self.cards: dict[str, EntryCard] = {}
        self.headings: list[PageHeading] = []
        self._boxes: list[tuple[QWidget, list[EntryCard]]] = []
        """Each wheel page's box and its cards in order."""
        self._make: Callable[[RegexEntry, int], EntryCard] | None = None
        self._entries: list[RegexEntry] = []

    def choose_page(self, page: int) -> None:
        self.chosen_page = page
        for i, heading in enumerate(self.headings):
            kit.set_prop(heading, "chosen", "true" if i == page else "false")

    def set_width(self, width: int) -> bool:
        """The available width changed: True when the columns did (the grid is rebuilt)."""
        columns = columns_for(width)
        if columns == self.columns:
            return False
        self.columns = columns
        for box, page in self._boxes:   # the same cards in other cells (1.0.17.2: made anew
            grid = box.layout()         # before, on every such step of a window's resize)
            for card in page:
                grid.removeWidget(card)
            self._place(grid, page)
        return True

    def _place(self, grid: QGridLayout, cards: list[EntryCard]) -> None:
        """`cards` in `columns` columns of the same width, a page's six columns at most."""
        for c in range(max(self.columns, grid.columnCount())):
            grid.setColumnStretch(c, 1 if c < self.columns else 0)
        for i, card in enumerate(cards):
            grid.addWidget(card, i // self.columns, i % self.columns)

    def fill(self, entries: list[RegexEntry], make) -> None:
        self._entries, self._make = list(entries), make
        while self.col.count():
            item = self.col.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.cards, self.headings, self._boxes = {}, [], []
        if make is None:
            return
        for page in range(page_count(len(entries)) if entries else 0):
            shown = entries[page * PER_PAGE:(page + 1) * PER_PAGE]
            heading = PageHeading(page)
            heading.setProperty("chosen", "true" if page == self.chosen_page else "false")
            heading.clicked.connect(lambda _=False, n=page: self.page_clicked.emit(n))
            heading.dropped.connect(self.page_dropped)
            if page:
                self.col.addSpacing(6)
            self.col.addWidget(heading, 0, Qt.AlignmentFlag.AlignLeft)
            self.headings.append(heading)
            box = QWidget()
            grid = QGridLayout(box)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(CARD_GAP)
            grid.setVerticalSpacing(CARD_GAP)
            cards = [make(entry, i + 1) for i, entry in enumerate(shown)]
            self._place(grid, cards)
            self.cards.update(zip((entry.id for entry in shown), cards))
            self._boxes.append((box, cards))
            self.col.addWidget(box)
        self.col.addStretch(1)


class CardScroll(QScrollArea):
    """The grid in a scroll area; tells the grid its width when that changes."""

    def __init__(self, grid: CardGrid):
        super().__init__(widgetResizable=True)
        self.grid = grid
        self.setObjectName("pageScroll")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(grid)

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            # always as if the scroll bar were there: with the viewport's width a column more
            # took the bar away and one less brought it back, without end (1.0.15.17)
            bar = self.verticalScrollBar().sizeHint().width()
            self.grid.set_width(self.width() - bar - 4)


PREVIEW_MIN, PREVIEW_MAX = 260, 620
"""The wheel preview's side (v0.71.4, the maintainer's report: 130 px was unreadable): at least
260 px, at most the in-game wheel at 100 % (regex_picker.BASE_PX)."""
PREVIEW_SHARE = 0.42
"""Of the width beside the editor, the wheel takes this much (the cards the rest)."""


def preview_side(width: int, height: int) -> int:
    """The preview's side for the room the Saved tab has (`width` beside the open editor,
    `height` below the label): PREVIEW_SHARE of the width, no taller than the room, within
    PREVIEW_MIN..PREVIEW_MAX."""
    return max(PREVIEW_MIN, min(PREVIEW_MAX, round(width * PREVIEW_SHARE), height))


class WheelPreview(QWidget):
    """One wheel page as the in-game picker draws it (its own painting, off screen, in the
    in-game theme), drawn at the preview's own size (v0.71.4: no longer a 434 px picture
    scaled down to 140 px, whose labels couldn't be read), labels never below the main
    window's small text. Hovering a slot lifts it and says which entry it is
    (`slot_hovered`); `highlight` lifts the slot of a hovered card. Redrawn only when the
    entries, the page, the highlighted slot, the theme or the size change."""
    slot_hovered = Signal(str)
    """The entry id under the mouse, "" when none."""

    def __init__(self, side: int = PREVIEW_MIN):
        super().__init__()
        self._side = side
        # asks for its side, but a layout may squeeze it to PREVIEW_MIN (a fixed size raised
        # the tab's minimum, so the window could never make it smaller again)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
        self.setMouseTracking(True)
        self.entries: list[RegexEntry] = []
        self.limit = 250
        self.page = 0
        self.lit: str | None = None
        """The highlighted entry's id (a hovered slot or card)."""
        self.theme_key: str | None = None
        self.label_px = 12
        self._picture: QPixmap | None = None
        self._key = None
        self._picker: RegexPicker | None = None
        self.setToolTip("The wheel page as Ctrl+Alt+R shows it in the game")

    def set_side(self, side: int) -> None:
        """The side it asks for (RegexPage._place_wheel)."""
        if side != self._side:
            self._side = side
            self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(self._side, self._side)

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return QSize(PREVIEW_MIN, PREVIEW_MIN)

    def side(self) -> int:
        """The side it is drawn at: the room it got, square."""
        return max(PREVIEW_MIN // 2, min(self.width(), self.height()))

    def _offset(self) -> QPointF:
        side = self.side()
        return QPointF((self.width() - side) / 2, (self.height() - side) / 2)

    def show_page(self, entries: list[RegexEntry], limit: int, page: int,
                  theme_key: str | None) -> None:
        self.entries, self.limit, self.theme_key = list(entries), limit, theme_key
        self.page = max(0, min(page, page_count(len(entries)) - 1))
        self.update()

    def shown(self) -> list[RegexEntry]:
        return self.entries[self.page * PER_PAGE:(self.page + 1) * PER_PAGE]

    def highlight(self, entry_id: str | None) -> None:
        """Lift this entry's slot (None: none)."""
        if entry_id != self.lit:
            self.lit = entry_id
            self.update()

    def picker(self) -> RegexPicker:
        if self._picker is None:   # never shown: only its painting is used
            self._picker = RegexPicker(write=lambda _hwnd, _text: False,
                                       theme_key=self.theme_key)
            self._picker.quiet_centre = True
        picker = self._picker
        picker.label_floor = self.label_px
        picker.caption_floor = max(0, self.label_px - 2)
        picker.set_theme(self.theme_key)
        picker.set_side(self.side())
        picker.entries, picker.limit, picker.page = list(self.entries), self.limit, self.page
        ids = [e.id for e in self.shown()]
        picker.hover = ids.index(self.lit) if self.lit in ids else None
        picker.message = ""
        return picker

    def entry_at(self, pos) -> str:
        """The id of the entry whose slot is at `pos` ("" for none)."""
        picker = self.picker()
        index = picker.index_at(QPointF(pos) - self._offset())
        shown = self.shown()
        return shown[index].id if index is not None and index < len(shown) else ""

    def _render(self) -> QPixmap:
        ratio = self.devicePixelRatioF()
        key = (tuple((e.id, e.name, e.label, e.kind, e.regex) for e in self.entries),
               self.limit, self.page, self.lit, self.theme_key, self.side(), ratio,
               self.label_px)
        if self._picture is not None and (key == self._key or (
                live_resize.live(self) is not None and key[:5] == self._key[:5])):
            return self._picture   # while the window is resized: the last one, whatever its size
        picker = self.picker()
        picker._boxes.clear()
        side = self.side()
        picture = QPixmap(round(side * ratio), round(side * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        picker.render(picture)
        self._picture, self._key = picture, key
        return picture

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        picture = self._render()
        have, side = picture.width() / picture.devicePixelRatio(), self.side()
        if abs(have - side) < 0.51:
            p.drawPixmap(self._offset(), picture)
        else:   # the last picture during a resize: centred, never enlarged, whole
            fit = min(have, side)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(QRectF((self.width() - fit) / 2, (self.height() - fit) / 2, fit, fit),
                         picture, QRectF(picture.rect()))
        p.end()

    def mouseMoveEvent(self, event) -> None:   # noqa: N802
        entry_id = self.entry_at(event.position())
        if (entry_id or None) != self.lit:
            self.highlight(entry_id or None)
            self.slot_hovered.emit(entry_id)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802
        if self.lit is not None:
            self.highlight(None)
            self.slot_hovered.emit("")
        super().leaveEvent(event)

    def closeEvent(self, event) -> None:   # noqa: N802
        if self._picker is not None:
            self._picker.deleteLater()
            self._picker = None
        super().closeEvent(event)
