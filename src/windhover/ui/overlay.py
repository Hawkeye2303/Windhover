"""The always-on-top tracking panel shown over the game.

Frameless, translucent, and it never takes keyboard focus: clicking its buttons
must not pull focus away from the game (focus changes feed the idle timeout).

The look (v0.35.0, layout C6 of the redesign, docs/ui.md "In-game windows"): "Run" and the
three small buttons on top; the run's time in a ring beside the map's name, type and level
(the ring fills as the map nears the session's median map time); the session's figures in a
row (session time, maps, per hour, median, deaths); End map as the main button. Collapsed:
the ring alone with the time (the app's letter without a running map). One layout in every
in-game theme (ui/ingame.py); it repaints only when what it shows changes (at most once a
second while a map runs), never on a timer of its own.

Placement (v0.50.1, the maintainer's report: the ring's edge sat on the figures, two wrapped notes
made the panel much taller): no Qt layouts. `_place` works out every part's rectangle once,
from the panel's fixed width, the fonts and the texts (each label's own size hint and
height-for-width), never from sizes a layout produced, and sets them; the window gets the
sum as its fixed size. Header, ring and words, figures and the bottom row each get their own
band with a gap between; the notes share the bottom row with End map (one line, no wrapping,
so a note never makes the panel taller).

Loot mode (v0.51.0, docs/loot.md): a "Loot" button in the header, left of the small buttons,
switches it (the app decides; a click never takes focus: NoFocus, like every button here).
While loot mode is on the button is filled and outlined in the accent ("● Loot") and the
whole panel gets an accent outline (the collapsed ring too), so it is clear at a glance
that Ctrl+Alt+C logs loot. What loot mode tells (an item added, why it went off) comes on
the one note line like every other note.
"""
import math
import re

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QWidget

from .. import APP_NAME
from . import app_icon, ingame, kit, theme, themes
from ..system import game_windows
from .themes import Theme
from .view_model import OverlayNote, OverlayView
from .widgets import Label


def panel_fill(t: Theme) -> str:
    """The panel's background: alpha 255 x the opacity setting, so 100 % is solid."""
    return t.panel_fill


def _style(t: Theme) -> str:
    """The overlay's style sheet in the in-game theme: the in-game windows' shared one plus
    its own small buttons. Borders and buttons are solid at every opacity."""
    return ingame.window_style(t) + f"""
#runTitle {{ color: {t.accent_hi}; }}
#icon {{ padding: 1px 6px; color: {t.muted}; background: transparent;
        border-color: transparent; }}
#icon:hover {{ color: {t.text}; border-color: {t.edge}; }}
#statValue {{ color: {t.text}; }}
#statValue[tone="bad"] {{ color: {t.bad}; }}
#statLabel {{ color: {t.muted}; }}
#noteText[tone="warning"] {{ color: {t.warn}; }}
#noteText[tone="info"] {{ color: {t.accent_hi}; }}
#noteMore {{ color: {t.muted}; }}
#noteLink {{ color: {t.accent_hi}; padding: 0px 2px; border: none; background: transparent; }}
#noteLink:hover {{ color: {t.text}; text-decoration: underline; }}
#lootToggle, #lootCosts {{ padding: 1px 8px; color: {t.muted}; background: transparent;
        border: 1px solid {t.edge}; border-radius: {t.radius_control}px; }}
#lootToggle:hover, #lootCosts:hover {{ color: {t.text}; border-color: {t.ring_dim}; }}
#lootToggle[on="true"] {{ color: {t.accent_hi}; border-color: {t.ring};
        background: {theme.solid_over(t.accent, 0.18, t.panel_fill)}; }}
"""


PANEL_WIDTH = 330
MINI_SIZE = 56
RING = 66
"""The expanded panel's ring (px)."""
LOGO_SHARE = 2.0
"""Without a run the ring shows the logo, its side 2 x the disc's text radius: the gem's points
stay well inside the disc (28 px in the collapsed 56 px ring: the small head icon at 100 %, the
full logo from 125 %)."""
MARGINS = (16, 8, 12, 12)
"""The panel's left, top, right and bottom margins (px)."""
GAP = 8
"""Between the bands: header, ring and words, figures, bottom row."""
RING_GAP = 14
"""Between the ring and the words beside it."""
WORDS_GAP = 2
"""Between the lines beside the ring."""
STATS_GAP = 14
STATS_GAP_MIN = 8
"""The figures' spacing, narrowed down to STATS_GAP_MIN before a figure is left out."""
STATS_DROP = ("median", "per hour")
"""Left out in this order when the figures don't fit the panel's width even at
STATS_GAP_MIN (long values: a session over 10 hours, 100+ maps); the row's tooltip keeps
them all."""
FIGURE_GAP = 1
"""Between a figure and its label below."""
NOTE_ICON = 14
NOTE_GAP = 5
LOOT_OFF, LOOT_ON = "Loot", "● Loot"
"""The loot button's text off and on (loot mode, v0.51.0)."""
LOOT_LINE = 2.0
"""The accent outline's width around the panel (and the collapsed ring) in loot mode."""


def content_width() -> int:
    return PANEL_WIDTH - MARGINS[0] - MARGINS[2]


class Ring(QWidget):
    """The run's time in a ring. The arc is the running map's share of the session's median
    map (full from the median on, in the brighter accent); no arc without a median. The disc
    inside is at least theme.TEXT_BACKING_MIN solid at every opacity, so the time stays
    readable; the rim fades with the panel. Text is the time, or the app's letter."""

    def __init__(self, size: int, collapsed: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._text = ""
        self.progress: float | None = None
        self.opacity = 1.0
        self.collapsed = collapsed
        self.loot = False
        """Loot mode: the collapsed ring gets the accent outline (v0.51.0)."""
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, collapsed is False)

    # a QLabel-like text, so the overlay's code and tests read it the same way
    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:   # noqa: N802
        if text != self._text:
            self._text = text
            self.update()

    def set_progress(self, progress: float | None) -> None:
        if progress != self.progress:
            self.progress = progress
            self.update()

    def sizeHint(self) -> QSize:   # noqa: N802
        return self.size()

    def disc_radius(self) -> float:
        side = min(self.width(), self.height())
        stroke = max(3.0, side / 16)
        rim = (stroke + 2) * 2 if self.collapsed else stroke + 1
        return side / 2 - rim - 3   # inside the drawn disc, clear of its soft edge

    def track_reach(self) -> float:
        """The radius the progress ring's stroke reaches (its outer edge)."""
        side = min(self.width(), self.height())
        stroke = max(3.0, side / 16)
        inset = 0.5 + (stroke + 2 if self.collapsed else stroke / 2 + 1)
        return side / 2 - inset + stroke / 2

    def text_rect(self) -> QRectF:
        """The square inside the disc: where the time is written (always at least
        theme.TEXT_BACKING_MIN solid)."""
        half = self.disc_radius() / math.sqrt(2)
        c = QRectF(self.rect()).center()
        return QRectF(c.x() - half, c.y() - half, 2 * half, 2 * half)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        stroke = max(3.0, side / 16)
        outer = QRectF(0.5, 0.5, side - 1, side - 1)
        if self.collapsed:   # the round window itself: its fill fades with the opacity
            p.setPen(QPen(QColor(ingame.edge_colour(t)), 1))
            p.setBrush(theme.faded(t.panel_fill, self.opacity))
            p.drawEllipse(outer)
            if self.loot:   # loot mode: the accent outline
                p.setPen(QPen(QColor(t.graphic), LOOT_LINE))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(outer.adjusted(1, 1, -1, -1))
        track = outer.adjusted(stroke + 2, stroke + 2, -stroke - 2, -stroke - 2) \
            if self.collapsed else outer.adjusted(stroke / 2 + 1, stroke / 2 + 1,
                                                  -stroke / 2 - 1, -stroke / 2 - 1)
        disc = track.adjusted(stroke / 2 + 1, stroke / 2 + 1, -stroke / 2 - 1, -stroke / 2 - 1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.faded(themes.mix(t.panel_fill, t.bg, 0.6),
                               max(self.opacity, theme.TEXT_BACKING_MIN)))
        p.drawEllipse(disc)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(themes.mix(t.panel_fill, t.edge, 0.8)), stroke))
        p.drawEllipse(track)
        if self.progress:
            full = self.progress >= 1
            pen = QPen(QColor(t.accent_hi if full else t.graphic), stroke,
                       Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            span = -360 * 16 if full else -round(360 * 16 * max(0.02, self.progress))
            p.drawArc(track, 90 * 16, span)
        if not self._text:   # no run: the app's logo where the time goes (v0.40.0)
            side = round(self.disc_radius() * LOGO_SHARE)
            c = QRectF(self.rect()).center()
            box = QRectF(c.x() - side / 2, c.y() - side / 2, side, side)
            if t.festive:   # Yule (1.0.0.44): the logo wears the Santa hat, both in the box
                box = app_icon.hat_logo_rect(box.adjusted(0, -side * 0.06, 0, side * 0.04))
            app_icon.draw(p, box, t.logo or t.accent)
            if t.festive:
                app_icon.draw_hat(p, box, t.accent, t.text)
            p.end()
            return
        words = self._text
        font = t.font("figureLarge")
        fm = QFontMetricsF(font)
        box = self.text_rect()
        px = font.pixelSize()
        while px > 9 and fm.horizontalAdvance(words) > 1.7 * self.disc_radius():
            px -= 1
            font.setPixelSize(px)
            fm = QFontMetricsF(font)
        p.setFont(font)
        p.setPen(QColor(t.text))
        base = box.center().y() + (fm.ascent() - fm.descent()) / 2
        p.drawText(QPointF(box.center().x() - fm.horizontalAdvance(words) / 2, base), words)
        p.end()


def _figure_width(value: QLabel) -> int:
    """A figure's width with its widest digits: the time changes every second, the places
    only when a figure's length does (OverlayWindow._shape), so no digit may outgrow them."""
    fm = value.fontMetrics()
    text = value.text()
    widest = max(fm.horizontalAdvance(re.sub(r"\d", d, text)) for d in "0123456789")
    return value.sizeHint().width() + max(0, widest - fm.horizontalAdvance(text))


class StatsRow(QWidget):
    """The session's figures: a value over its label, side by side. Placed by `place` from
    the labels' own size hints (no layout): the spacing narrows, then STATS_DROP figures are
    left out, until the row fits the width it is given."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent, objectName="stats")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)   # the backing below 90 %
        self.cells: list[tuple[QLabel, QLabel]] = []
        self.stats: tuple = ()
        self.left_out: list[str] = []

    def show_stats(self, stats: tuple) -> None:
        while len(self.cells) < len(stats):
            value = Label(self, objectName="statValue")
            kit.font_role(value, "figureLarge")
            label = Label(self, objectName="statLabel")
            kit.font_role(label, "small")
            value.hide()
            label.hide()
            self.cells.append((value, label))
        self.stats = stats
        for i, (value, label) in enumerate(self.cells):
            if i < len(stats):
                v, words, tone = stats[i]
                value.setText(v)
                label.setText(words)
                kit.set_prop(value, "tone", tone)

    def place(self, width: int) -> int:
        """Place the cells within `width`; returns the row's height (0 without figures)."""
        cells = self.cells[:len(self.stats)]
        for value, label in self.cells:
            value.ensurePolished()
            label.ensurePolished()
        sizes = [(max(_figure_width(v), l.sizeHint().width()), v.sizeHint().height(),
                  l.sizeHint().height()) for v, l in cells]
        shown = list(range(len(cells)))

        def total(gap):
            return sum(sizes[i][0] for i in shown) + gap * max(0, len(shown) - 1)

        gap = STATS_GAP
        while total(gap) > width and gap > STATS_GAP_MIN:
            gap -= 1
        self.left_out = []
        for words in STATS_DROP:
            if total(gap) <= width:
                break
            for i in shown:
                if self.stats[i][1] == words:
                    shown.remove(i)
                    self.left_out.append(words)
                    break
        height = max((sizes[i][1] + FIGURE_GAP + sizes[i][2] for i in shown), default=0)
        x = 0
        for i, (value, label) in enumerate(cells):
            visible = i in shown
            value.setVisible(visible)
            label.setVisible(visible)
            if visible:
                w, hv, hl = sizes[i]
                value.setGeometry(x, 0, w, hv)
                label.setGeometry(x, hv + FIGURE_GAP, w, hl)
                x += w + gap
        for value, label in self.cells[len(cells):]:
            value.hide()
            label.hide()
        self.setFixedSize(max(0, x - gap), height)
        return height

    def texts(self) -> list[str]:
        return [f"{v.text()} {l.text()}" for v, l in self.cells if v.isVisibleTo(self)]


class NoteIcon(QWidget):
    """The note line's small sign: a triangle with "!" for a warning, a ring with "i" for
    information; painted in the note's colour (no picture files)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.warning = True
        self.setFixedSize(NOTE_ICON, NOTE_ICON)

    def set_warning(self, warning: bool) -> None:
        if warning != self.warning:
            self.warning = warning
            self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        colour = QColor(t.warn if self.warning else t.accent_hi)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        pen = QPen(colour, 1.4)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        c = r.center().x()
        if self.warning:
            path = QPainterPath(QPointF(c, r.top()))
            path.lineTo(r.right(), r.bottom())
            path.lineTo(r.left(), r.bottom())
            path.closeSubpath()
            p.drawPath(path)
            mark_top, mark_bottom, dot = r.top() + 0.38 * r.height(), r.top() + 0.70 * r.height(), \
                r.top() + 0.85 * r.height()
        else:
            p.drawEllipse(r)
            dot = r.top() + 0.30 * r.height()
            mark_top, mark_bottom = r.top() + 0.45 * r.height(), r.top() + 0.78 * r.height()
        p.drawLine(QPointF(c, mark_top), QPointF(c, mark_bottom))
        p.setBrush(colour)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(c, dot), 0.9, 0.9)
        p.end()


LINK_TIPS = {"catch_up": "Show it on the Runs page (Undo is there)",
             "client_txt": "Open Settings → Tracking to choose the game's Client.txt"}
"""What a note's link (and a click on its text) does, for its tooltip (1.0.0.1)."""


class NoteLine(QWidget):
    """The overlay's one note line (v0.50.1): the first note's icon and short text (its full
    sentence in the tooltip), "+N" for the others (their full texts in its tooltip), a link
    for a note with an action (the catch-up note's Details, Client.txt's "Set it", 1.0.0.1;
    a click on such a note's text or icon does the same) and the catch-up note's ✕. One line:
    the short text is elided, never wrapped, so the line's height is fixed by its fonts."""

    def __init__(self, action, close, parent: QWidget | None = None):
        super().__init__(parent, objectName="noteLine")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)   # the backing below 90 %
        self.notes: tuple = ()
        self.icon = NoteIcon(self)
        self.text = Label(self, objectName="noteText")
        kit.font_role(self.text, "small")
        self.more = Label(self, objectName="noteMore")
        kit.font_role(self.more, "small")
        self.details = QPushButton("Details", self, objectName="noteLink")
        kit.font_role(self.details, "small")
        self.dismiss = QPushButton("✕", self, objectName="icon")
        self.dismiss.setToolTip("Hide this note (the Runs page keeps it)")
        self._action = action
        for button in (self.details, self.dismiss):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details.clicked.connect(self._act)
        self.dismiss.clicked.connect(close)
        self.hide()

    def _act(self) -> None:
        if self.notes and self.notes[0].action:
            self._action.emit(self.notes[0].action)

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt's name)
        """A click on a note with an action (its text or icon) does what its link does; any
        other press goes on to the panel (which moves the overlay)."""
        if (event.button() == Qt.MouseButton.LeftButton and self.notes
                and self.notes[0].action):
            event.accept()
            self._act()
            return
        super().mousePressEvent(event)

    def show_notes(self, notes: tuple) -> None:
        self.notes = notes
        if not notes:
            return
        first: OverlayNote = notes[0]
        self.icon.set_warning(first.warning)
        kit.set_prop(self.text, "tone", "warning" if first.warning else "info")
        tip = first.full + (f"\n\nClick: {LINK_TIPS[first.action]}"
                            if first.action in LINK_TIPS else "")
        self.text.setToolTip(tip)
        self.icon.setToolTip(tip)
        self.details.setText(first.link or "Details")
        self.details.setToolTip(LINK_TIPS.get(first.action, ""))
        hand = Qt.CursorShape.PointingHandCursor if first.action else Qt.CursorShape.ArrowCursor
        for w in (self.text, self.icon):
            w.setCursor(hand)
        rest = notes[1:]
        self.more.setText(f"+{len(rest)}" if rest else "")
        self.more.setToolTip("Also:\n" + "\n".join(f"• {n.full}" for n in rest) if rest else "")

    def line_height(self) -> int:
        """The line's height with every part shown (fixed by the fonts, not by the notes)."""
        for w in (self.text, self.more, self.details, self.dismiss):
            w.ensurePolished()
        return max(NOTE_ICON, self.text.sizeHint().height(), self.more.sizeHint().height(),
                   self.details.sizeHint().height(), self.dismiss.sizeHint().height())

    def place(self, width: int, height: int) -> None:
        """Place the parts within `width` x `height`, left to right; the short text gets
        what the others leave and is elided when that is less than it needs."""
        if not self.notes:
            self.hide()
            return
        first: OverlayNote = self.notes[0]
        parts = [(self.more, bool(self.more.text())), (self.details, bool(first.link)),
                 (self.dismiss, first.closable)]
        fixed = NOTE_ICON + NOTE_GAP + sum(w.sizeHint().width() + NOTE_GAP
                                           for w, on in parts if on)
        fm = self.text.fontMetrics()
        room = max(0, width - fixed)
        need = fm.horizontalAdvance(first.short) + 2
        shown = first.short if need <= room else fm.elidedText(
            first.short, Qt.TextElideMode.ElideRight, room)
        self.text.setText(shown)
        text_w = min(need, room)
        x = 0
        self.icon.setGeometry(x, (height - NOTE_ICON) // 2, NOTE_ICON, NOTE_ICON)
        x += NOTE_ICON + NOTE_GAP
        h = self.text.sizeHint().height()
        self.text.setGeometry(x, (height - h) // 2, text_w, h)
        x += text_w
        for w, on in parts:
            w.setVisible(on)
            if on:
                x += NOTE_GAP
                size = w.sizeHint()
                w.setGeometry(x, (height - size.height()) // 2, size.width(), size.height())
                x += size.width()
        self.setFixedSize(x, height)
        self.show()

    def elided(self) -> bool:
        return bool(self.notes) and self.text.text() != self.notes[0].short


class OverlayWindow(QWidget):
    end_run_clicked = Signal()
    main_window_clicked = Signal()
    hide_clicked = Signal()
    moved = Signal(QPoint)
    collapsed_changed = Signal(bool)
    note_action_clicked = Signal(str) # a note's link or text: its action (v0.50.0, 1.0.0.1)
    note_closed = Signal()            # its ✕
    loot_clicked = Signal()           # the Loot button (v0.51.0)
    costs_clicked = Signal()          # the Costs button, only while loot mode is on (v0.54.0)

    def __init__(self, theme_key: str | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.window_theme = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.base_style = _style(self.window_theme)
        """The style sheet at 90 % opacity and above (exactly the 100 % look)."""
        self.setStyleSheet(self.base_style)
        self._drag_offset: QPoint | None = None
        self._press_pos: QPoint | None = None
        self._dragged = False
        self._collapsed = False
        self._last_view: OverlayView | None = None
        self.opacity = 1.0
        """Background opacity (Settings slider, 0.3–1.0); text and controls stay opaque."""
        self.bands: dict[str, QRect] = {}
        """Where `_place` put each part (panel pixels): the overlap tests read it."""

        panel = self._panel = QFrame(self, objectName="panel")
        # Collapsed form: the ring alone; click it to expand, drag it to move.
        self._mini = self._mark = Ring(MINI_SIZE, collapsed=True, parent=self)
        self._mini.setToolTip("Click to expand, drag to move")
        self._mini.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mini.hide()

        # no title (1.0.0.1, the maintainer's request: the "Run" label said nothing); the header's
        # empty part still moves the overlay, its buttons stay on the right
        self._header_buttons = []
        for text, tip, signal in (("–", "Collapse to the small round timer",
                                   lambda: self.set_collapsed(True)),
                                  ("☰", "Open the main window", self.main_window_clicked),
                                  ("✕", "Hide the overlay (show it again with its hotkey or in Settings)",
                                   self.hide_clicked)):
            button = self._button(text, signal, object_name="icon")
            button.setToolTip(tip)
            self._header_buttons.append(button)

        self.loot = False
        self.loot_button = self._button(LOOT_OFF, self.loot_clicked, object_name="lootToggle")
        kit.font_role(self.loot_button, "small")
        self.loot_button.setToolTip("Loot mode: Ctrl+Alt+C logs the hovered item to your last map")
        self.costs_button = self._button("Costs", self.costs_clicked, object_name="lootCosts")
        kit.font_role(self.costs_button, "small")
        self.costs_button.setToolTip("The loot map's costs: waystone, tablets and other")
        self.costs_button.hide()
        self.timer = Ring(RING, parent=panel)
        self.run_title = Label(panel, objectName="runTitle", wordWrap=True)
        kit.font_role(self.run_title, "itemTitle")
        self.run_detail = Label(panel, objectName="info", wordWrap=True)
        self.sub_detail = Label(panel, objectName="info", wordWrap=True)
        self.location = Label(panel, objectName="info", wordWrap=True)
        for label in (self.run_detail, self.sub_detail, self.location):
            kit.font_role(label, "body")
            label.hide()
        self._words = (self.run_title, self.run_detail, self.sub_detail, self.location)
        self.session = StatsRow(panel)
        # the notes' one line (v0.50.1), beside End map
        self.note_line = NoteLine(self.note_action_clicked, self.note_closed, panel)
        self.note_details, self.note_close = self.note_line.details, self.note_line.dismiss
        self.end_run = self._button("End map", self.end_run_clicked, object_name="endRun")
        self.end_run.setProperty("role", "primary")
        self._set_can_end_run(False)   # no run until the tracker says so
        self._place()

    def set_theme(self, key: str) -> None:
        """The in-game theme (Settings > Appearance): applied at once, opacity kept."""
        t = themes.get(key, themes.DEFAULT_INGAME)
        if t is self.window_theme:
            return
        self.window_theme = t
        self.base_style = _style(t)
        opacity, self.opacity = self.opacity, None
        self.set_opacity(round(opacity * 100))
        self._place()

    def set_opacity(self, percent: int) -> None:
        """Fade only the panel's background and the collapsed ring's (30–100 %, applied at
        once; 100 % = alpha 255). Text, buttons and borders stay fully opaque; below
        theme.TEXT_BACKING_MIN the text rows and the small buttons get a backing in the
        panel colour so the background right behind them stays that solid."""
        opacity = theme.clamp_opacity(percent) / 100
        if opacity == self.opacity:
            return
        self.opacity = opacity
        self._mini.opacity = self.timer.opacity = opacity
        backing = ingame.backing_style(self.window_theme, opacity)
        if backing:
            rgba = theme.backing_rgba(self.window_theme.panel_fill, opacity)
            self.setStyleSheet(self.base_style + backing
                               + f"QWidget QPushButton#icon, QWidget QWidget#stats, "
                               f"QWidget QWidget#noteLine {{ background: {rgba}; "
                               f"border-radius: 3px; }}\n")
        else:
            self.setStyleSheet(self.base_style)   # exactly the 100 % look
        self._mini.update()
        self.timer.update()
        self.update()

    def showEvent(self, event) -> None:   # noqa: N802
        ingame.refresh_backing(self, self.opacity)
        super().showEvent(event)

    def paintEvent(self, event) -> None:
        if self._collapsed or not self._panel.isVisible():
            return
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self._panel.geometry()), self.window_theme, self.opacity)
        if self.loot:   # loot mode: an accent outline around the whole panel
            half = LOOT_LINE / 2
            r = QRectF(self._panel.geometry()).adjusted(half, half, -half, -half)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(self.window_theme.graphic), LOOT_LINE))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(ingame.frame_path(r, self.window_theme))
        p.end()

    def set_loot(self, on: bool, tip: str = "") -> None:
        """Loot mode on or off (the app decides): the button's look and text, the outline."""
        on = bool(on)
        self.loot_button.setToolTip(tip or ("Loot mode is on: Ctrl+Alt+C logs the hovered "
                                            "item. Click to switch it off." if on else
                                            "Loot mode: Ctrl+Alt+C logs the hovered item to "
                                            "your last map"))
        if on == self.loot:
            return
        self.loot = on
        self._mini.loot = on
        self.loot_button.setText(LOOT_ON if on else LOOT_OFF)
        self.costs_button.setVisible(on)
        kit.set_prop(self.loot_button, "on", "true" if on else "false")
        self._place()
        self._mini.update()
        self.update()

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def wreath_circle(self) -> tuple[QPointF, float, float]:
        """The collapsed ring's centre in this window, the round window's edge and the radius
        inside which a decoration may not reach (the Yule wreath, 1.0.0.48): the progress
        ring's outer edge and 2 px more, so the ring and the time stay as they are."""
        g = self._mini.geometry()
        return (QPointF(g.x() + g.width() / 2, g.y() + g.height() / 2),
                g.width() / 2 - 0.5, self._mini.track_reach() + 2)

    def set_collapsed(self, collapsed: bool) -> None:
        """Swap between the full panel and the round timer, keeping the top-left corner."""
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        self._panel.setVisible(not collapsed)
        self._mini.setVisible(collapsed)
        self._place()
        self.collapsed_changed.emit(collapsed)

    def _place(self) -> None:
        """Every part's rectangle, worked out once from the panel's fixed width, the fonts
        and the texts (v0.50.1; the v0.44.2 rule: never from sizes a layout produced), then
        the window's fixed size from their sum. Bands top to bottom: the header, the ring
        with the words beside it (the taller of the two), the figures, the bottom row (the
        note line and End map side by side, as tall as the taller of the two with every note
        part shown, whether a note shows or not). GAP between bands, so nothing touches."""
        if self._collapsed:
            self._mini.setGeometry(0, 0, MINI_SIZE, MINI_SIZE)
            self.setFixedSize(MINI_SIZE, MINI_SIZE)
            return
        left, top, right, bottom = ingame.frame_margins(self.window_theme, MARGINS)
        width = content_width()
        for w in self._panel.findChildren(QWidget):
            w.ensurePolished()
        bands = {}
        # header: the three buttons on the right, Loot (and Costs) left of them; no title
        # (1.0.0.1), the rest of the band moves the overlay
        sizes = [b.sizeHint() for b in self._header_buttons]
        loot = self.loot_button.sizeHint()
        h = max([loot.height()] + [s.height() for s in sizes])
        x = PANEL_WIDTH - right
        for button, size in reversed(list(zip(self._header_buttons, sizes))):
            x -= size.width()
            button.setGeometry(x, top + (h - size.height()) // 2, size.width(), size.height())
            x -= 2
        x -= 6 + loot.width()   # the loot button left of the small buttons
        self.loot_button.setGeometry(x, top + (h - loot.height()) // 2, loot.width(),
                                     loot.height())
        bands["loot"] = self.loot_button.geometry()
        if self.loot:   # Costs left of Loot, only while loot mode is on (v0.54.0)
            costs = self.costs_button.sizeHint()
            x -= 6 + costs.width()
            self.costs_button.setGeometry(x, top + (h - costs.height()) // 2, costs.width(),
                                          costs.height())
            bands["costs"] = self.costs_button.geometry()
        bands["header"] = QRect(left, top, width, h)
        y = top + h + GAP
        # the ring and the words beside it, the words centred against the ring
        words_x = left + RING + RING_GAP
        words_w = PANEL_WIDTH - right - words_x
        shown = [w for w in self._words if w.text()]
        heights = [w.heightForWidth(words_w) if w.wordWrap() else w.sizeHint().height()
                   for w in shown]
        words_h = sum(heights) + WORDS_GAP * max(0, len(shown) - 1)
        h = max(RING, words_h)
        self.timer.setGeometry(left, y + (h - RING) // 2, RING, RING)
        wy = y + (h - words_h) // 2
        for w in self._words:
            w.setVisible(w in shown)
        for w, wh in zip(shown, heights):
            w.setGeometry(words_x, wy, words_w, wh)
            wy += wh + WORDS_GAP
        bands["ring"] = QRect(left, y + (h - RING) // 2, RING, RING)
        bands["words"] = QRect(words_x, y + (h - words_h) // 2, words_w, words_h)
        y += h + GAP
        # the figures
        if self.session.stats:
            sh = self.session.place(width)
            self.session.move(left, y)
            self.session.show()
            bands["stats"] = QRect(left, y, self.session.width(), sh)
            y += sh + GAP
        else:
            self.session.hide()
        # the bottom row: the note line on the left, End map on the right
        end = self.end_run.sizeHint()
        line_h = self.note_line.line_height()
        h = max(end.height(), line_h)
        self.end_run.setGeometry(PANEL_WIDTH - right - end.width(), y + (h - end.height()) // 2,
                                 end.width(), end.height())
        bands["end"] = self.end_run.geometry()
        self.note_line.place(width - end.width() - GAP, line_h)
        if self.note_line.notes:
            self.note_line.move(left, y + (h - line_h) // 2)
            bands["note"] = self.note_line.geometry()
        y += h + bottom
        self.bands = bands
        self._panel.setGeometry(0, 0, PANEL_WIDTH, y)
        self.setFixedSize(PANEL_WIDTH, y)
        self.update()

    def _button(self, text: str, signal, object_name: str = "") -> QPushButton:
        button = QPushButton(text, self._panel, objectName=object_name)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(signal)
        return button

    def show_view(self, view: OverlayView) -> bool:
        """Show the view; does nothing if it's unchanged. True if it redrew."""
        if view == self._last_view:
            return False
        last, self._last_view = self._last_view, view
        self.run_title.setText(view.run_title)
        for label, text in ((self.run_detail, view.run_detail),
                            (self.sub_detail, view.sub_detail), (self.location, view.location)):
            label.setText(text)
        for ring in (self.timer, self._mini):
            ring.setText(view.run_timer)
            ring.set_progress(view.progress)
        self.note_line.show_notes(view.notes)
        self.session.show_stats(view.stats)
        self.session.setToolTip(view.session)
        self._set_can_end_run(view.can_end_run)
        if last is None or self._shape(last) != self._shape(view):
            self._place()   # only when texts that decide the places change (not every tick)
        return True

    @staticmethod
    def _shape(view: OverlayView) -> tuple:
        """What decides the parts' places: the texts beside the ring, the figures' widths
        and the notes. The time in the ring and the arc don't."""
        return (view.run_title, view.run_detail, view.sub_detail, view.location,
                tuple((len(v), label) for v, label, _ in view.stats), view.notes)

    def _set_can_end_run(self, can: bool) -> None:
        self.end_run.setEnabled(can)
        self.end_run.setToolTip("End the current run now (it won't resume)" if can
                                else "No active run")

    # ---- drag anywhere to move; a click (no drag) on the round timer expands it ----

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._drag_offset = self._press_pos - self.pos()
            self._dragged = False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is None:
            return
        point = event.globalPosition().toPoint()
        if not self._dragged and ((point - self._press_pos).manhattanLength()
                                  < QApplication.startDragDistance()):
            return  # small jitter during a click is not a drag
        self._dragged = True
        self.move(point - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is None:
            return
        self._drag_offset = None
        if self._dragged:
            self.moved.emit(self.pos())
        elif self._collapsed:
            self.set_collapsed(False)
