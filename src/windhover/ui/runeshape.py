"""The Runeshape check (docs/remnant-ocr.md): after a price-key press (Ctrl+D unless changed) whose copy brought nothing,
one picture of the game's left part, read on this PC, and a price label beside each row of
the Runeshape Combinations panel.

Rules (CLAUDE.md section 1 "Screen", the maintainer's decisions of 2026-12-15):
- only with Settings → Hotkeys → "Read the Runeshape panel" (under the price key) on (off by default);
- only from `App._price_copy_failed` for a price-check press whose clipboard was never read
  (the change counter didn't move), so a press reads the clipboard or the screen, never both;
- one capture per press (`capture_game_left`), PoE2 in front, its left part only;
- the picture stays in memory; with "Save panel pictures" on, only the found panel's crop
  is saved to userdata/ocr_debug/ (the last 20), never in the repository;
- nothing read here causes input to the game; prices come from the Currency Exchange as a
  price check's do (the same downloads, on this press);
- the labels never take focus and let every click and key through to the game; they close on
  any new key press or mouse button press (raw input, no hook, only while the prices show:
  press_watch.py), the price key, the game losing focus, another area in the log, or after
  the time limit of the settings. One 250 ms timer looks at the last three and at the mouse
  position, only while they are shown. None of this looks at the screen again: only another
  price-key press does.
"""
import logging
import math
import statistics
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter,
                           QPainterPath, QPen)
from PySide6.QtWidgets import QWidget

from . import ingame, themes
from ..runeshape.panel import Panel, Row, find_panel, merged
from ..runeshape.rewards import EXCHANGE, Catalogue, Settings
from ..runeshape.strip import strip_check
from ..runeshape.value import (BAD, GOOD, WARN, Quote, RowValue, Rules, mark_best, priced,
                               unpriced)
from ..system import game_windows
from .widgets import Label

log = logging.getLogger("windhover.runeshape")

DEBUG_FOLDER = "ocr_debug"
DEBUG_KEEP = 20
LOADING_S = 60.0
"""The longest the labels wait for their prices; then, and once the prices are in, the time
limit of the settings counts (`runeshape_close_seconds`, 1.0.15.41)."""
TICK_MS = 250
NO_PANEL = "No Runeshape panel was found on screen."
NO_RITUAL = "No Ritual window was found on screen."
NO_PANEL_OR_RITUAL = "No Runeshape panel or Ritual window was found on screen."


def readers_off(settings) -> str:
    """Which of the two prices a press can't show now, and where to turn them on, for the
    message when nothing was copied; "" when both are on."""
    from .. import screen
    off, never = [], []
    for name, on, missing in (("Ritual", settings.ritual_read, screen.missing()),
                              ("Runeshape", settings.runeshape_read, screen.runeshape_missing())):
        if missing:
            never.append(name)
        elif not on:
            off.append(name)
    lines = []
    if off:
        lines.append(f"{' and '.join(off)} prices are off: Settings → Hotkeys.")
    if never:
        lines.append(f"{' and '.join(never)} prices aren't available on this system yet.")
    return "\n".join(lines)


# ---- placing the labels: the picture's physical pixels -> Qt's logical coordinates ----

def to_logical(x: float, y: float) -> tuple[QPointF, float]:
    """A point in physical screen pixels as Qt's logical point, and that screen's scale.
    On Windows a screen's logical origin is its physical origin; sizes are divided by its
    device pixel ratio."""
    for screen in QGuiApplication.screens():
        g, dpr = screen.geometry(), screen.devicePixelRatio()
        if g.x() <= x < g.x() + g.width() * dpr and g.y() <= y < g.y() + g.height() * dpr:
            return QPointF(g.x() + (x - g.x()) / dpr, g.y() + (y - g.y()) / dpr), dpr
    return QPointF(x, y), 1.0


@dataclass(frozen=True)
class Placement:
    """Where the rows are, in logical coordinates."""
    rows: tuple[QRectF, ...]
    """Each row's box on the parchment."""
    label_x: float
    """Where the tabs start: just right of the rows' paper."""
    text_height: float
    step: float = 0.0
    """The distance of two one-line rows; 0: not known, the text height decides."""
    screen: QRectF | None = None
    """The screen they are on; None: no limit."""


ONE_LINE = 3.4
"""Rows at most this many text heights apart are one-line rows (2.2 to 3.1 measured on the
real panels; one with its runes above the text is about 4)."""


def screen_at(x: float, y: float) -> QRectF | None:
    """The screen a point in logical coordinates is on."""
    screen = QGuiApplication.screenAt(QPointF(x, y).toPoint())
    return QRectF(screen.geometry()) if screen is not None else None


def place(panel: Panel, layout: dict, origin_x: float, origin_y: float,
          mapper=to_logical, screen: QRectF | None = None) -> Placement:
    """The rows' boxes and the label column, from the panel found in a picture whose top-left
    pixel is at (origin_x, origin_y) on the screen (physical pixels)."""
    h = panel.text_height
    rows = []
    scale = 1.0
    for row in panel.rows:
        line = row.line
        mid = line.middle
        top_left, scale = mapper(origin_x + panel.right - layout["row_width"] * h,
                                 origin_y + mid - 1.15 * h)
        bottom_right, _ = mapper(origin_x + panel.right + 0.6 * h, origin_y + mid + 1.15 * h)
        rows.append(QRectF(top_left, bottom_right))
    label, scale = mapper(origin_x + panel.right + layout["label_gap"] * h, origin_y + panel.top)
    middles = [box.center().y() for box in rows]
    steps = [b - a for a, b in zip(middles, middles[1:])
             if layout["step_min"] * h <= (b - a) * scale <= ONE_LINE * h]
    return Placement(tuple(rows), label.x(), h / scale,
                     statistics.median(steps) if steps else 0.0, screen)


# ---- the labels window ----

class _NoPresses:
    """Without Windows' input (tests): never a press."""

    def start(self) -> None: ...

    def stop(self) -> None: ...


def _width(font: QFont, text: str) -> float:
    return QFontMetricsF(font).horizontalAdvance(text)


def _draw(painter: QPainter, font: QFont, colour: str, text: str, box: QRectF,
          align=Qt.AlignmentFlag.AlignLeft) -> float:
    """One line of text in the box, its capitals exactly in the middle (so fonts of two
    sizes or families line up beside each other); returns its width."""
    width = _width(font, text)
    left = {Qt.AlignmentFlag.AlignRight: box.right() - width,
            Qt.AlignmentFlag.AlignHCenter: box.center().x() - width / 2}.get(align, box.left())
    painter.setFont(font)
    painter.setPen(QColor(colour))
    painter.drawText(QPointF(left, box.center().y() + QFontMetricsF(font).capHeight() / 2), text)
    return width


def _marker(left: float, tab: QRectF, tip: float) -> QPainterPath:
    """A page marker's outline: from `left` to the tab's end, pointed on the right."""
    path = QPainterPath(QPointF(left, tab.top()))
    path.lineTo(tab.right() - tip, tab.top())
    path.lineTo(tab.right(), tab.center().y())
    path.lineTo(tab.right() - tip, tab.bottom())
    path.lineTo(left, tab.bottom())
    path.closeSubpath()
    return path


class RuneshapeLabels(QWidget):
    """One tab beside each row, starting at the row's paper like a page marker (1.0.15.48,
    the maintainer's pick of three designs): the total in green, yellow or red for how sure it is
    (`value.GOOD`, `WARN`, `BAD`); all of one width, the best one framed in the accent, with
    its tip.
    Never takes focus; every click goes through to the game. Painted from the theme's tokens
    only. Sizes are for a 1080p game and grow with the panel (`_scale`)."""
    PAD, GAP, TIP, HEIGHT = 12, 10, 7, 28
    BEST_TIP, BEST_HEIGHT = 9, 32
    STEP = 47.5
    """The distance of two rows of the panel at 1080p."""
    FILL = 0.95

    def __init__(self, theme_key: str, *, presses=None, game_in_front=None, cursor=None,
                 clock=time.monotonic):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.theme = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.presses = presses or _NoPresses()
        """Tells `press_seen` of a new key or mouse button press: `press_watch.PressWatch`."""
        self.game_in_front = game_in_front or (lambda: True)
        self.cursor_pos = cursor or QCursor.pos
        self.clock = clock
        self.values: list[RowValue] = []
        self.placement: Placement | None = None
        self.note = ""
        self.closed_by = ""
        self.close_after = 20.0
        self._deadline = 0.0
        self._tabs: list[QRectF] = []
        self._detail = 0
        self._note_box = QRectF()
        self.tip = _RowTip(self.theme)
        self.timer = QTimer(self, interval=TICK_MS)
        self.timer.timeout.connect(self.tick)

    # model

    def set_theme(self, key: str) -> None:
        self.theme = themes.get(key, themes.DEFAULT_INGAME)
        self.tip.set_theme(self.theme)
        if self.placement is not None:   # other fonts, other widths
            self._layout()
        self.update()

    def show_rows(self, placement: Placement, values: list[RowValue], note: str = "",
                  waiting: bool = False) -> None:
        """waiting: the prices are still being loaded (`set_values` brings them)."""
        self.placement, self.values, self.note = placement, values, note
        self._layout()
        self._deadline = self.clock() + (LOADING_S if waiting else self.close_after)
        if not self.isVisible():
            self.closed_by = ""
            self.show()
        self.timer.start()
        if waiting:   # only presses after the prices appeared count
            self.presses.stop()
        else:
            self.presses.start()
        self.update()

    def set_values(self, values: list[RowValue], note: str = "") -> None:
        """The prices are in (or won't come): the time limit counts from here."""
        if self.placement is None:
            return
        self.values, self.note = values, note
        self._deadline = self.clock() + self.close_after
        self._layout()
        if self.isVisible():
            self.presses.start()
        self.update()

    def set_note(self, note: str) -> None:
        self.note = note
        self._layout()
        self.update()

    def close_labels(self, why: str) -> None:
        self.timer.stop()
        self.presses.stop()
        self.tip.hide()
        if self.isVisible():
            self.closed_by = why
            self.hide()

    # geometry and painting

    def _step(self) -> float:
        p = self.placement
        return p.step or 2.45 * p.text_height

    def _scale(self) -> float:
        """1 at 1080p, larger with the panel on larger screens; on small ones the text keeps
        its size while the rows leave room for it."""
        step = self._step()
        return max(0.75, min(1.0, step / (self.HEIGHT + 3)), min(2.0, step / self.STEP))

    def _font(self, role: str) -> QFont:
        font = self.theme.font(role)
        font.setPixelSize(round(font.pixelSize() * self._scale()))
        if role.startswith("figure") and not font.styleName() and font.weight() < 600:
            font.setWeight(QFont.Weight.DemiBold)   # thin figures are hard to read over the game
        return font

    def _price_font(self, value: RowValue) -> QFont:
        if value.low is None:
            return self._font("small")
        return self._font("figureLarge" if value.best else "figure")

    def _texts(self, value: RowValue, detail: int = 0) -> tuple[str, str]:
        """(the row's total, the smaller text at the tab's end: the price of one, an old
        price's age). detail > 0: too little room, that text is left to the hover."""
        extra = "" if detail else "  ".join(t for t in (value.each_text, value.age) if t)
        return value.text, extra

    def _need(self, value: RowValue, detail: int) -> float:
        """The width a row's tab needs, its point included."""
        s = self._scale()
        text, extra = self._texts(value, detail)
        w = self.PAD * s + _width(self._price_font(value), text)
        if extra:
            w += self.GAP * s + _width(self._font("small"), extra)
        return w + (self._cap_width(detail) + 9 * s if value.best else self.PAD * s + self.TIP * s)

    def _cap_width(self, detail: int) -> float:
        """The best tab's accent end up to where the other tabs end."""
        s = self._scale()
        return (8 + self.TIP) * s + (_width(self._font("label"), "Best") if detail < 2 else 0)

    def _layout(self) -> None:
        p, s, step = self.placement, self._scale(), self._step()
        room = p.screen.right() - p.label_x - 2 if p.screen is not None else math.inf
        for detail in range(3):   # everything, then without the small text, then without "Best"
            width = max((self._need(v, detail) for v in self.values), default=0.0)
            if width + self.BEST_TIP * s <= room:
                break
        width = math.ceil(min(width, room - self.BEST_TIP * s))
        self._detail = detail
        height = min(self.HEIGHT * s, step - 3)
        best_height = min(self.BEST_HEIGHT * s, 2 * (step - 2) - height)
        tabs = []
        for box, value in zip(p.rows, self.values):
            h = best_height if value.best else height
            w = width + (self.BEST_TIP * s if value.best else 0)
            tabs.append(QRectF(p.label_x, box.center().y() - h / 2, w, h))
        area = QRectF()
        for r in tabs:
            area = area.united(r)
        self._note_box = QRectF()
        if self.note:
            font = self._font("small")
            h = QFontMetricsF(font).height() + 6
            w = min(_width(font, self.note) + 2 * self.PAD * s, room)
            top = area.bottom() + 4
            if p.screen is not None and top + h > p.screen.bottom():
                top = area.top() - 4 - h
            self._note_box = QRectF(p.label_x, top, w, h)
            area = area.united(self._note_box)
        geometry = area.adjusted(-2, -2, 2, 2).toAlignedRect()
        self.setGeometry(geometry)
        offset = QPointF(geometry.topLeft())
        self._tabs = [r.translated(-offset) for r in tabs]
        self._note_box.translate(-offset)

    def colour_of(self, value: RowValue) -> str:
        """The price's colour says how sure it is, the best one's too; the quiet one without a
        price."""
        t = self.theme
        return {GOOD: t.label_good, WARN: t.label_warn, BAD: t.label_bad}.get(value.colour,
                                                                              t.muted)

    def paintEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.placement is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for tab, value in zip(self._tabs, self.values):
            self._paint_tab(painter, tab, value)
        if self.note:
            path = QPainterPath()
            path.addRoundedRect(self._note_box, 4, 4)
            self._paint_plate(painter, path, self.theme.edge, 1)
            font = self._font("small")
            painter.setFont(font)
            painter.setPen(QColor(self.theme.muted))
            text = QFontMetricsF(font).elidedText(self.note, Qt.TextElideMode.ElideRight,
                                                  self._note_box.width() - 8)
            painter.drawText(self._note_box, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.end()

    def _paint_plate(self, painter: QPainter, path: QPainterPath, edge: str, line: float) -> None:
        ingame.fill_shape(painter, path, self.theme, self.FILL)
        painter.setPen(QPen(QColor(edge), line))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    def _paint_tab(self, painter: QPainter, tab: QRectF, value: RowValue) -> None:
        t, s = self.theme, self._scale()
        text, extra = self._texts(value, self._detail)
        tip = (self.BEST_TIP if value.best else self.TIP) * s
        end = tab.right() - tip   # where its point begins
        path = _marker(tab.left(), tab, tip)
        if value.best:
            cap = tab.right() - self.BEST_TIP * s - self._cap_width(self._detail)
            ingame.fill_shape(painter, path, t, self.FILL)
            painter.fillPath(_marker(cap, tab, tip), QColor(t.accent))
            painter.setPen(QPen(QColor(t.ring_colour or t.accent), 1.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            if self._detail < 2:
                _draw(painter, self._font("label"), t.on_accent, "Best",
                      QRectF(cap + 8 * s, tab.top(), end - cap, tab.height()))
            end = cap - 9 * s
        else:
            self._paint_plate(painter, path, t.edge, 1)
            end -= self.PAD * s
        x = tab.left() + self.PAD * s
        _draw(painter, self._price_font(value), self.colour_of(value), text,
              QRectF(x, tab.top(), end - x, tab.height()))
        if extra:
            _draw(painter, self._font("small"), t.muted, extra,
                  QRectF(tab.left(), tab.top(), end - tab.left(), tab.height()),
                  Qt.AlignmentFlag.AlignRight)

    # closing and the hover tip (the 250 ms check, only while shown)

    def tick(self) -> None:
        if self.clock() >= self._deadline:
            return self.close_labels("timeout")
        if not self.game_in_front():
            return self.close_labels("focus")
        self._hover(QPointF(self.cursor_pos()))

    def press_seen(self) -> None:
        self.close_labels("input")

    def _hover(self, pos: QPointF) -> None:
        local = pos - QPointF(self.geometry().topLeft())
        for tab, value in zip(self._tabs, self.values):
            if tab.adjusted(-2, -2, 2, 2).contains(local):
                self.tip.show_for(value, tab.translated(QPointF(self.geometry().topLeft())),
                                  self.placement.screen)
                return
        self.tip.hide()


class _RowTip(Label):
    """Why a label has its colour: the row as read and the reasons. Its own small window
    beside the label, shown while the mouse is over it (found by the 250 ms check, as the
    labels let the mouse through), never focus, never a click."""
    WIDTH = 360

    def __init__(self, theme):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.set_theme(theme)
        self.hide()

    def set_theme(self, theme) -> None:
        self.setFont(theme.font("small"))
        self.setStyleSheet(f"QLabel {{ background: {theme.panel_fill}; color: {theme.text}; "
                           f"border: 1px solid {theme.edge}; padding: 6px 8px; }}")

    def show_for(self, value: RowValue, tab: QRectF, screen: QRectF | None) -> None:
        r = value.reading
        first = (f"{r.quantity}x {r.name}" + (f" (Level {r.level})" if r.level else "")
                 if r is not None else "Not read")
        self.show_lines([first, *value.hover_lines()], tab, screen)

    def show_lines(self, lines: list[str], tab: QRectF, screen: QRectF | None) -> None:
        """Right of the tab, or, without room there, under it; never on the panel."""
        room = screen.right() - tab.left() if screen is not None else self.WIDTH
        self.setMaximumWidth(int(max(160, min(self.WIDTH, room))))
        self.setText("\n".join(lines))
        self.adjustSize()
        x, y = tab.right() + 6, tab.top()
        if screen is not None:
            if x + self.width() > screen.right():
                x, y = tab.left(), tab.bottom() + 4
            if y + self.height() > screen.bottom():
                y = min(y, screen.bottom() - self.height())
        self.move(math.floor(x), math.floor(y))
        self.show()


# ---- the press ----

class RuneshapeCheck(QObject):
    """One Runeshape check per press, owned by the app (built on the first press)."""

    def __init__(self, app, capture=None, recognise=None, english=None):
        super().__init__()
        self.app = app
        self.settings = Settings.load()
        self.labels: RuneshapeLabels | None = None
        self.panel: Panel | None = None
        self.captures = 0   # tests: one per press at most
        self._capture = capture
        self._recognise = recognise
        self._english = english
        self._catalogue: Catalogue | None = None
        self._catalogue_key = None
        self._reason = ""
        self._looked_for = ""
        """What the last picture was searched for, as the message says it."""
        self._was_shown = False
        """Prices were showing when the price key was pressed: a press that then finds no
        panel only closes them (1.0.15.41)."""
        self._area: int | None = None
        self.ritual = None

    # the parts the tests replace

    def capture(self):
        if self._capture is not None:
            return self._capture()
        from ..screen.capture import capture_game_left
        c = self.settings.capture
        return capture_game_left(self.is_game, c["width"], c["height"], self._ritual_reach())

    def _ritual_reach(self):
        """The picture must reach over the whole Ritual window, when that is read too."""
        if not self.app.settings.ritual_read:
            return None
        from .ritual import picture_width
        return picture_width

    def ritual_prices(self):
        """The Ritual window's prices (docs/ritual-prices.md), built on the first press with
        their setting on."""
        if self.ritual is None:
            from .ritual import RitualPrices
            self.ritual = RitualPrices(self)
        return self.ritual

    def recognise(self, data: bytes, width: int, height: int, scale: float = 1.0):
        if self._recognise is not None:
            return self._recognise(data, width, height, scale)
        from ..screen import ocr
        return ocr.recognize(data, width, height, scale)

    def english(self) -> bool:
        """Windows' English recogniser is installed (asked on each press, 1.0.1.31)."""
        if self._english is not None:
            return self._english()
        from ..screen import ocr
        return ocr.english_available()

    def is_game(self, window) -> bool:
        hotkeys = self.app.hotkeys
        return hotkeys is not None and hotkeys.manager.matcher.matches(window)

    def catalogue(self) -> Catalogue:
        site = self.app.exchange_catalogue()
        ids = self.app.exchange_ids()
        key = (id(site), id(ids))
        if self._catalogue is None or key != self._catalogue_key:
            names = list(ids.by_name)
            if site is not None:
                names += sorted(site.names)
            self._catalogue = Catalogue.build(names, self.settings)
            self._catalogue_key = key
        return self._catalogue

    # the flow

    def close(self, why: str = "closed") -> None:
        for labels in self._all_labels():
            labels.close_labels(why)
        if self.ritual is not None:
            self.ritual.forget()

    def _all_labels(self) -> list[RuneshapeLabels]:
        shown = (self.labels, self.ritual.labels if self.ritual is not None else None)
        return [labels for labels in shown if labels is not None]

    def hotkey_pressed(self, action: str) -> None:
        """The price key closes the labels (before a picture is taken, so they are never in
        it) and then reads the panel anew (`press`); this tool's other keys leave them."""
        if action == "price_check":
            self._was_shown = any(labels.isVisible() for labels in self._all_labels())
            self.close("hotkey")

    def _area_now(self) -> int | None:
        live = getattr(self.app, "live", None)
        return live.tracker.areas_entered if live is not None else None

    def _area_changed(self) -> bool:
        return self._area is not None and self._area_now() != self._area

    def check_area(self) -> None:
        """After each look at the log (1.0.15.41): another area closes the labels. Only our
        own window; nothing is sent to the game."""
        if self._area_changed():
            self.close("area")

    def press(self, reason: str) -> None:
        """A price-check press that copied nothing and read nothing: one picture, read on a
        worker thread: the Ritual window's items, else the Runeshape panel, each only with
        its setting on. `reason` is the copy's (shown when neither is found)."""
        from ..screen.capture import CaptureError
        self.close("press")
        self._reason = reason
        self._area = self._area_now()
        settings = self.app.settings
        runes = bool(settings.runeshape_read) and self.english()
        if not runes and not settings.ritual_read:
            self._not_installed()   # no picture it couldn't read; one clear line instead
            return
        self._looked_for = (NO_RITUAL if not runes else
                            NO_PANEL_OR_RITUAL if settings.ritual_read else NO_PANEL)
        files = self.ritual_prices().files if settings.ritual_read else None
        self.captures += 1
        try:
            frame = self.capture()
        except CaptureError as exc:
            self._no_panel(str(exc))
            return
        catalogue = self.catalogue() if runes else None
        save_to = (Path(self.app.settings_path).parent / DEBUG_FOLDER
                   if self.app.settings.runeshape_save_crops else None)

        def work(report):
            if files is not None:
                from .ritual import read_ritual
                ritual = read_ritual(frame, files, save_to)
                if ritual is not None:
                    return frame, ritual
            if not runes:
                return frame, None
            return read_frame(_left_part(frame, self.settings.capture["width"]), catalogue,
                              self.settings, self.recognise, save_to)

        self.app._run_job(work, lambda gen, text: None, self._read_done, self._read_failed)

    def _current(self, gen) -> bool:
        return gen == self.app._price_generation

    def _no_panel(self, why: str) -> None:
        """No panel (or no picture): the usual "nothing copied" message, with the one-time
        price key note when it is due (1.0.1.32), the reason in one more line, and which of the
        two prices is off."""
        from .app import plain_reason
        text = "\n".join(filter(None, (f"{plain_reason(self._reason)}.", why,
                                       readers_off(self.app.settings))))
        self.app.price_window_widget().show_problem(text, self.app.pricing_league(),
                                                    note=self.app.price_key_note())

    def _not_installed(self) -> None:
        from ..screen import ocr
        text = "\n".join(filter(None, (ocr.NOT_INSTALLED, readers_off(self.app.settings))))
        self.app.price_window_widget().show_problem(text, self.app.pricing_league())

    def _read_failed(self, gen, exc) -> None:
        from ..screen import ocr
        if not self._current(gen):
            return
        if isinstance(exc, ocr.OcrUnavailable) and str(exc) == ocr.NOT_INSTALLED:
            self._not_installed()   # removed since the check: the same one line
        else:
            self._no_panel(str(exc) or exc.__class__.__name__)

    def _read_done(self, gen, result) -> None:
        if not self._current(gen):
            return
        frame, panel = result
        if self._area_changed():   # left while the picture was read: nothing to show
            return
        if panel is None:
            if not self._was_shown:   # else: the panel is closed, and so are its prices
                self._no_panel(self._nothing_found())
            return
        if not isinstance(panel, Panel):
            self._close_price_window()   # this press has no item to show
            self.ritual_prices().show(frame, panel)
            return
        self.panel = panel
        log.debug("runeshape: %d rows: %s", len(panel.rows),
                  ", ".join(r.reading.name if r.reading else "?" for r in panel.rows))
        self._close_price_window()   # this press has no item to show
        placement = place(panel, self.settings.layout, frame.left, frame.top)
        placement = replace(placement, screen=screen_at(placement.label_x,
                                                        placement.rows[0].center().y()))
        values = [unpriced(row) for row in panel.rows]
        labels = self.labels_window()
        needs_price = any(r.reading is not None and r.reading.kind == EXCHANGE
                          for r in panel.rows)
        labels.show_rows(placement, values, "Getting exchange prices…" if needs_price else "",
                         waiting=needs_price)
        if needs_price:
            self._start_prices(panel)

    def _close_price_window(self) -> None:
        if self.app.price_window is not None:
            self.app.price_window.close_window()

    def _nothing_found(self) -> str:
        """What was looked for; with the Runeshape prices on but no text recognition, why they
        weren't."""
        from ..screen import ocr
        if self._looked_for == NO_RITUAL and self.app.settings.runeshape_read:
            return f"{NO_RITUAL}\n{ocr.NOT_INSTALLED}"
        return self._looked_for

    def labels_window(self) -> RuneshapeLabels:
        self.labels = self.make_labels(self.labels, RuneshapeLabels)
        return self.labels

    def make_labels(self, labels, kind):
        """`labels`, built on the first use, with the theme, keys and time limit of now."""
        if labels is None:
            backend = self.app._backend() if hasattr(self.app, "_backend") else None
            from .press_watch import watch_for
            watch = watch_for(backend)
            labels = kind(self.app.settings.theme_ingame, presses=watch,
                          game_in_front=self._game_in_front)
            if watch is not None:
                watch.pressed.connect(labels.press_seen)
        else:
            labels.set_theme(self.app.settings.theme_ingame)
        if self.app.hotkeys is not None and hasattr(labels.presses, "own_shortcut"):
            manager = self.app.hotkeys.manager   # another one after a key was changed
            manager.on_own_press = labels.presses.own_shortcut
            labels.presses.own_keys = lambda: [vk for _, vk in manager.hook_keys().values()]
        labels.close_after = float(self.app.settings.runeshape_close_seconds)
        return labels

    def _game_in_front(self) -> bool:
        hotkeys = self.app.hotkeys
        return hotkeys is None or hotkeys.manager.game_focused

    # prices

    def _start_prices(self, panel: Panel) -> None:
        app = self.app
        problem = app.league_problem()
        if problem:
            self._prices_failed(app._price_generation, ValueError(problem))
            return
        league = app.pricing_league()
        cache = app.price_cache()
        ids = app.exchange_ids()

        def work(report):
            from ..pricing.prices import CX_TABLE
            def progress(done, total):
                report(f"Looking back: {done} of {total} earlier hours…")
            latest, stale = cache.table(
                league, CX_TABLE, on_wait=lambda s: report(f"Waiting for the exchange host: "
                                                           f"{math.ceil(s)} s…"))
            return latest, *price_rows(panel, cache, ids, league, latest, stale, progress)

        app._run_job(work, self._prices_progress, self._prices_done, self._prices_failed)

    def _prices_progress(self, gen, text: str) -> None:
        if self._current(gen) and self.labels is not None:
            self.labels.set_note(text)

    def _prices_done(self, gen, payload) -> None:
        if not self._current(gen) or self.labels is None or self.panel is None:
            return
        latest, quotes, problems = payload
        cache = self.app.price_cache()
        rules = Rules.from_settings(self.settings.confidence, cache.config)
        values = []
        for i, row in enumerate(self.panel.rows):
            if i in quotes:
                values.append(priced(row, quotes[i], latest, cache.config, rules))
            elif i in problems:   # its own reason; the other rows keep their prices
                values.append(self._without_price(row, problems[i]))
            else:
                values.append(unpriced(row))
                if values[-1].text == "…":
                    values[-1].text = "no price"
                    values[-1].reasons.insert(0, "Its exchange id isn't known yet.")
        mark_best(values)
        self.labels.set_values(values, "Some prices couldn't be loaded: hover a label for why."
                               if problems else "")

    def _without_price(self, row: Row, exc) -> RowValue:
        value = unpriced(row)
        if value.text == "…":
            why = self.app._problem_text(exc) if hasattr(self.app, "_problem_text") else str(exc)
            value.text = "no price"
            value.reasons.insert(0, f"No exchange price: {why}")
        return value

    def _prices_failed(self, gen, exc) -> None:
        if not self._current(gen) or self.labels is None or self.panel is None:
            return
        values = [self._without_price(row, exc) for row in self.panel.rows]
        self.labels.set_values(values, "No exchange prices: hover a label for why.")


def _left_part(frame, width_part: float):
    """The picture as the Runeshape check takes it alone: no wider for the Ritual window."""
    width = int(frame.window[2] * width_part) if frame.window[2] else frame.width
    if width >= frame.width:
        return frame
    rows = (frame.bgra[at:at + width * 4]
            for at in range(0, frame.width * frame.height * 4, frame.width * 4))
    return replace(frame, width=width, bgra=b"".join(rows))


def read_frame(frame, catalogue: Catalogue, settings: Settings, recognise,
               save_to: Path | None = None):
    """On the worker thread: read the picture, find the panel, save the panel's crop when
    asked. The same picture is read once more, enlarged, when nothing was found or a row
    wasn't read surely (1.0.15.42), and each row keeps its better reading. Returns (frame,
    panel or None)."""
    on_strip = strip_check(frame.bgra, frame.width, frame.height)
    lines = recognise(frame.bgra, frame.width, frame.height, 1.0)
    panel = find_panel(lines, catalogue, on_strip)
    if panel is None or not all(r.reading is not None and r.reading.sure for r in panel.rows):
        from PySide6.QtCore import Qt as _Qt
        factor = float(settings.capture["upscale"])
        big = _image(frame).scaled(int(frame.width * factor), int(frame.height * factor),
                                   _Qt.AspectRatioMode.IgnoreAspectRatio,
                                   _Qt.TransformationMode.SmoothTransformation)
        data = bytes(big.constBits())[: big.width() * big.height() * 4]
        panel = merged(panel, find_panel(recognise(data, big.width(), big.height(), factor),
                                         catalogue, on_strip))
        if panel is not None:
            panel = replace(panel, rows=tuple(_with_quantity(frame, r, catalogue, recognise)
                                              for r in panel.rows))
    if panel is not None and save_to is not None:
        try:
            save_crop(frame, panel, settings.layout, save_to)
        except OSError as exc:
            log.warning("runeshape: the panel picture wasn't saved (%s)", exc)
    return frame, panel


QUANTITY_LEFT, QUANTITY_PX = 2.5, 28
"""The missing quantity's part of the picture: from this many text heights left of the name
(more takes in the rune icon beside it, which hid the "3x" in the first place), enlarged to
this text height."""


def _with_quantity(frame, row: Row, catalogue: Catalogue, recognise) -> Row:
    """A row whose "Nx" wasn't read surely ("3x Greater Orb of Transmutation" came back without its
    3x at some sizes, 1.0.15.42): only its text, cut from the same picture, once more."""
    if row.reading is None or not row.reading.quantity_unsure:
        return row
    from PySide6.QtCore import QRect, Qt as _Qt
    line, h = row.line, row.line.h
    part = QRect(int(line.x - QUANTITY_LEFT * h), int(line.middle - 1.15 * h),
                 int(line.w + (QUANTITY_LEFT + 0.6) * h), int(2.3 * h))
    part = part.intersected(QRect(0, 0, frame.width, frame.height))
    factor = QUANTITY_PX / h
    cut = _image(frame).copy(part).scaled(
        max(1, int(part.width() * factor)), max(1, int(part.height() * factor)),
        _Qt.AspectRatioMode.IgnoreAspectRatio, _Qt.TransformationMode.SmoothTransformation)
    data = bytes(cut.constBits())[: cut.width() * cut.height() * 4]
    for again in recognise(data, cut.width(), cut.height(), factor):
        reading = catalogue.read(again.text)
        if (reading is not None and reading.quantity_read and not reading.quantity_unsure
                and reading.name == row.reading.name):
            return Row(line, replace(reading, tail_words=row.reading.tail_words))
    return row


def _image(frame):
    from PySide6.QtGui import QImage
    return QImage(frame.bgra, frame.width, frame.height, frame.width * 4,
                  QImage.Format.Format_ARGB32).copy()


def save_crop(frame, panel: Panel, layout: dict, folder: Path) -> Path:
    """The debug setting's copy: only the panel's part of the picture, into
    userdata/ocr_debug/ (git-ignored like all userdata); the last DEBUG_KEEP are kept."""
    left, top, right, bottom = panel.box(layout)
    h = panel.text_height
    x0, y0 = max(0, int(left - h)), max(0, int(top - 2 * h))
    x1, y1 = min(frame.width, int(right + h)), min(frame.height, int(bottom + h))
    crop = _image(frame).copy(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"runeshape-{datetime.now():%Y%m%d-%H%M%S-%f}"
    path, n = folder / f"{stem}.png", 1
    while path.exists():   # two presses within the clock's step keep both
        path, n = folder / f"{stem}-{n}.png", n + 1
    if not crop.save(str(path), "PNG"):
        raise OSError(f"can't write {path}")
    for old in sorted(folder.glob("runeshape-*.png"))[:-DEBUG_KEEP]:
        old.unlink(missing_ok=True)
    return path


def price_rows(panel: Panel, cache, ids, league: str, latest, stale: bool = False,
               progress=None, offline: str = "") -> tuple[dict, dict]:
    """On the worker thread: ({row index: [Quote, ...]}, {row index: why it has no price}).
    A row with its item known: that item's price (the last full hour, else the look-back, as
    a price check); a levelled row without its level: every level that traded in the latest
    hour. A row whose exchange id isn't known is in neither.

    One row's failed look-back leaves the others alone (1.0.15.43, review finding PB-1): the
    row takes the last good price among the hours already saved, with its age, else it has a
    reason. After one failed download (stale: the latest hour's failed too) this press asks
    for nothing more; the other rows use what is saved. `offline`: nothing is asked for at
    all, for this reason."""
    from ..pricing.prices import ExchangeGap, NoExchangeData, PriceError, PriceResult
    out: dict[int, list[Quote]] = {}
    problems: dict[int, Exception] = {}
    now = cache.clock()
    failure: Exception | None = PriceError("the latest prices couldn't be loaded") if stale else (
        PriceError(offline) if offline else None)

    def result_for(item_id: str) -> PriceResult | None:
        nonlocal failure
        price = latest.by_id.get(item_id)
        if price is not None:
            return PriceResult(price, latest, max(0.0, now - latest.fetched_at), stale)
        problem = failure
        if problem is None:
            try:
                return cache.exchange_price(item_id, league, on_progress=progress)
            except (NoExchangeData, ExchangeGap) as exc:   # looked, nothing there: no failure
                problem = exc
            except PriceError as exc:
                problem = failure = exc
        for table in cache.saved_hours(league):            # newest first, no download
            price = table.by_id.get(item_id)
            if price is not None:
                return PriceResult(price, table, max(0.0, now - (int(table.etag) + 3600)), True)
        raise problem

    for i, row in enumerate(panel.rows):
        r = row.reading
        if r is None or r.kind != EXCHANGE:
            continue
        if r.exchange_name is not None:
            match = ids.match(r.exchange_name)
            if match is None or not match.id:
                continue
            try:
                result = result_for(match.id)
            except PriceError as exc:
                problems[i] = exc
                continue
            quote = Quote.from_result(result, latest, match.verified) if result else None
            out[i] = [quote] if quote is not None else []
            continue
        quotes = []
        age = max(0.0, now - latest.fetched_at)
        for name in r.level_names():
            match = ids.match(name)
            price = latest.by_id.get(match.id) if match else None
            if price is not None:
                q = Quote.from_result(PriceResult(price, latest, age, stale), latest,
                                      match.verified)
                if q is not None:
                    quotes.append(q)
        out[i] = quotes
    return out, problems
