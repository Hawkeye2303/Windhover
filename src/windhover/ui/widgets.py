"""Shared small widgets.

DropDown: a QComboBox that ignores the mouse wheel unless its list is open (decided by the
user 2026-12-06: scrolling over a League picker changed the league). The wheel then goes to
the page behind it, which scrolls as usual. Every drop-down in the app is a DropDown (or a
subclass); tests/test_widgets.py scans the source so a plain QComboBox can't creep back in.
Number fields are not affected and keep their own wheel rules.

Label: every label in the app (1.0.15.3): plain text unless it asks for formatting.
tests/test_outside_text.py scans the source so a bare QLabel can't creep back in.
"""
from html import escape

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtGui import Qt as QtGuiNamespace   # mightBeRichText lives there
from PySide6.QtWidgets import (QComboBox, QCompleter, QLabel, QLayout, QStyle,
                               QStyleOptionComboBox, QWidget)


def plain_tip(tip: str) -> str:
    """A tooltip that shows `tip` as it is: Qt reads one that looks like HTML as HTML."""
    if not QtGuiNamespace.mightBeRichText(tip):
        return tip
    return f"<p style='white-space:pre-wrap'>{escape(tip)}</p>"


def back_on_screen(window: QWidget) -> None:
    """Moves a window that opens at a saved place no screen shows any more (a monitor gone,
    a smaller resolution) onto the nearest one; one the user can still take by its top stays
    where it was put. The saved place isn't changed: the monitor may come back."""
    from PySide6.QtWidgets import QApplication
    rect = QRect(window.pos(), window.size())
    grip = QRect(rect.left(), rect.top(), rect.width(), min(40, rect.height()))
    screens = QApplication.screens()
    for screen in screens:
        seen = screen.geometry().intersected(grip)
        if seen.width() * 2 >= grip.width() and seen.height() * 2 >= grip.height():
            return

    def away(screen) -> int:
        g, c = screen.geometry(), rect.center()
        return (max(g.left() - c.x(), 0, c.x() - g.right())
                + max(g.top() - c.y(), 0, c.y() - g.bottom()))
    if screens:
        area = min(screens, key=away).availableGeometry()
        window.move(max(area.left(), min(rect.left(), area.right() + 1 - rect.width())),
                    max(area.top(), min(rect.top(), area.bottom() + 1 - rect.height())))


def restore(window: QWidget) -> None:
    """Out of the taskbar before it is shown: show() leaves a minimised window there. A
    maximised one comes back maximised."""
    window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)


class Label(QLabel):
    """A label that shows its text and tooltip as they are, never as HTML: names, notes and
    errors come from outside, and Qt guesses the format otherwise (an <img> in a name made it
    open that file, on another PC too). A label that needs formatting sets
    Qt.TextFormat.RichText itself and escapes every outside text in it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def setToolTip(self, tip: str) -> None:   # noqa: N802
        super().setToolTip(plain_tip(tip))


class DropDown(QComboBox):
    """Also draws its own chevron (1.0.0.31): the window's style sheet gives the box the
    text fields' height, border and corners and keeps the arrow's room free
    (ui/styles.py dropdown_qss), and the chevron in that room takes the theme's colour for
    the box's state (ui/theme.py arrow_colour)."""

    def wheelEvent(self, event) -> None:
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()   # not handled here: the parent (a scroll area) gets it

    def chevron_rect(self) -> QRectF:
        """Where the chevron goes: the style's arrow room, at most as wide as it is high."""
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        room = QRectF(self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                                  QStyle.SubControl.SC_ComboBoxArrow, self))
        side = min(room.width(), room.height(), 12.0)
        return QRectF(room.center().x() - side / 2, room.center().y() - side / 2, side, side)

    def chevron_colour(self) -> str:
        from .theme import arrow_colour
        from .themes import theme_of
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        return arrow_colour(theme_of(self), opt.state, self)

    def showPopup(self) -> None:   # noqa: N802
        """The list scrolls with the app's scroll bar: Qt switched the bar off when the box
        was made, under the app style's menu-like list, before the window's style sheet
        (a list below the box, `combobox-popup: 0`) reached it."""
        self.view().setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        super().showPopup()

    def paintEvent(self, event) -> None:   # noqa: N802
        super().paintEvent(event)
        if not self.styleSheet() and not _has_sheet(self):
            return   # no style sheet: the app style drew the arrow
        from .theme import draw_chevron
        painter = QPainter(self)
        draw_chevron(painter, self.chevron_rect(), self.chevron_colour())
        painter.end()


def _has_sheet(widget) -> bool:
    """Whether a style sheet reaches the widget (its own or an ancestor's)."""
    w = widget
    while w is not None:
        if w.styleSheet():
            return True
        w = w.parentWidget()
    return False


class SearchDropDown(DropDown):
    """A long drop-down you can type into (v0.18.7, the maintainer's request 2026-12-06).

    Click the arrow for a short scrollable list (MAX_VISIBLE rows), or click the text and
    type: the suggestions list narrows to the entries that contain what you typed (any
    part of the name, any case). Pick one with the mouse, or Up/Down and Enter. Enter or
    leaving the field with text that is exactly an entry picks it; any other text is put
    back to the current entry. The current entry only changes on a pick, so the signals
    (currentIndexChanged, activated) fire for real choices, never for half-typed text.
    Still ignores the mouse wheel like every DropDown.
    """
    MAX_VISIBLE = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(self.MAX_VISIBLE)
        completer = QCompleter(self.model(), self)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setMaxVisibleItems(self.MAX_VISIBLE)
        self.setCompleter(completer)
        completer.popup().installEventFilter(self)   # styled when it shows (1.0.0.31)
        self.lineEdit().setPlaceholderText("Type to search…")
        self.lineEdit().editingFinished.connect(self._settle)
        self.lineEdit().installEventFilter(self)

    def currentText(self) -> str:
        """The chosen entry (not the half-typed text)."""
        return self.itemText(self.currentIndex()) if self.currentIndex() >= 0 else ""

    def setCurrentIndex(self, index: int) -> None:
        super().setCurrentIndex(index)
        self._show_current()

    def setCurrentText(self, text: str) -> None:
        """Pick the entry with this text (an editable QComboBox would only set the field)."""
        index = self.findText(text, Qt.MatchFlag.MatchFixedString)
        if index >= 0:
            self.setCurrentIndex(index)

    def _show_current(self) -> None:
        self.lineEdit().setText(self.currentText())
        self.lineEdit().setCursorPosition(0)

    def _settle(self) -> None:
        """Enter or focus lost: an exact entry is picked, anything else is undone."""
        typed = self.lineEdit().text().strip().lower()
        for index in range(self.count()):
            if self.itemText(index).lower() == typed:
                if index != self.currentIndex():
                    self.setCurrentIndex(index)
                    self.activated.emit(index)
                break
        self._show_current()

    def suggestions(self, text: str) -> list[str]:
        """What the typed text offers (the list the completer shows): the entries that
        contain it, in list order."""
        needle = text.strip().lower()
        return [self.itemText(i) for i in range(self.count())
                if needle in self.itemText(i).lower()]

    def eventFilter(self, watched, event) -> bool:
        if watched is self.lineEdit() and event.type() == QEvent.Type.FocusIn:
            QTimer.singleShot(0, self, self.lineEdit().selectAll)   # typing replaces the name
        elif event.type() == QEvent.Type.Show and watched is self.completer().popup():
            self.style_suggestions()
        return False

    def style_suggestions(self) -> None:
        """The suggestions list is a window of its own (QCompleter takes it out of the
        box's window), so the window's style sheet doesn't reach it: it gets the open
        list's look of the box's theme before it is painted (1.0.0.31)."""
        from .styles import list_qss
        from .themes import theme_of
        popup = self.completer().popup()
        sheet = list_qss(theme_of(self))
        if popup.styleSheet() != sheet:
            popup.setStyleSheet(sheet)


class FlowLayout(QLayout):
    """Items left to right, wrapping onto the next line when the width runs out (v0.24.1:
    the builders' option rows, so a narrow window wraps them instead of growing). Its
    minimum width is its widest item; its height follows the width (heightForWidth)."""

    def __init__(self, parent=None, spacing: int = 8, line_spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._h = spacing
        self._v = line_spacing
        self.setContentsMargins(0, 0, 0, 0)

    _known: dict = {}   # the sizes remembered until the next invalidate()
    changes = 0
    """Counts every invalidation of any FlowLayout: a layout made of them (the builders'
    OptionRows) knows by it that what it worked out may be old."""

    def invalidate(self) -> None:
        """Something in it changed (Qt calls this too): the remembered sizes go. Until then
        they are asked for many times per layout pass, on every step of a window's resize
        (1.0.17.2)."""
        self._known = {}
        FlowLayout.changes += 1
        super().invalidate()

    def _hints(self) -> list:
        """(item, its size hint) of every shown item."""
        hints = self._known.get("hints")
        if hints is None:
            hints = self._known["hints"] = [(i, i.sizeHint()) for i in self._items
                                            if not i.isEmpty()]
        return hints

    def addItem(self, item) -> None:
        self._items.append(item)
        self.invalidate()

    def add(self, thing) -> None:
        """A widget, or a layout (wrapped in a plain widget so it moves as one piece)."""
        if isinstance(thing, QLayout):
            holder = QWidget()
            thing.setContentsMargins(0, 0, 0, 0)
            holder.setLayout(thing)
            thing = holder
        self.addWidget(thing)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        if not 0 <= index < len(self._items):
            return None
        item = self._items.pop(index)
        self.invalidate()
        return item

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        height = self._known.get(width)
        if height is None:
            height = self._known[width] = self._arrange(QRect(0, 0, width, 0), move=False)
        return height

    def set_line_spacing(self, spacing: int) -> None:
        """The gap between wrapped lines (a builder's options in a short window: closer)."""
        if spacing != self._v:
            self._v = spacing
            self.invalidate()

    def line_count(self, width: int) -> int:
        """How many lines the items take at this width (0 when nothing is shown)."""
        return self._arrange(QRect(0, 0, width, 0), move=False, count=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self) -> QSize:
        """Everything on one line."""
        size = self._known.get("hint")
        if size is None:
            hints = [hint for _, hint in self._hints()]
            m = self.contentsMargins()
            width = sum(h.width() for h in hints) + self._h * max(0, len(hints) - 1)
            height = max((h.height() for h in hints), default=0)
            size = self._known["hint"] = QSize(width + m.left() + m.right(),
                                               height + m.top() + m.bottom())
        return QSize(size)

    def minimumSize(self) -> QSize:
        size = self._known.get("least")
        if size is None:
            size = QSize()
            for item, _ in self._hints():
                size = size.expandedTo(item.minimumSize())
            m = self.contentsMargins()
            size = self._known["least"] = size + QSize(m.left() + m.right(),
                                                       m.top() + m.bottom())
        return QSize(size)

    def _arrange(self, rect: QRect, move: bool, count: bool = False) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        lines: list[list] = [[]]
        x = area.x()
        for item, hint in self._hints():
            if lines[-1] and x + hint.width() > area.right() + 1:
                lines.append([])
                x = area.x()
            lines[-1].append((item, x, hint))
            x += hint.width() + self._h
        if count:
            return len(lines) if lines[-1] else 0
        y = area.y()
        for n, line in enumerate(lines):
            height = max((hint.height() for _, _, hint in line), default=0)
            if move:   # each item centred on its line (chips are lower than number fields)
                for item, x, hint in line:
                    item.setGeometry(QRect(QPoint(x, y + (height - hint.height()) // 2), hint))
            y += height + (self._v if n < len(lines) - 1 else 0)
        return y - rect.y() + m.bottom()
