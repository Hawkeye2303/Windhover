"""The regex picker wheel (Ctrl+Alt+R; decided by the maintainer 2026-12-06).

The hotkey sends nothing to the game: the app opens this wheel centred on the mouse cursor
(the cursor position is read once per press). It only chooses, never saves (saving is on
the Regex page). Like the price window it opens without taking focus, so the game keeps
its keys: it is clicked and scrolled while the game stays in front.

- Up to PER_PAGE entries per page; more pages are turned with the mouse wheel.
- Clicking an entry writes its regex to the clipboard (hotkeys/clipboard.py
  write_clipboard_text: one write per click) and closes the wheel. Nothing is ever read from the clipboard,
  pasted or typed into the game: the user pastes it themselves (Ctrl+F, Ctrl+V).
- An entry longer than the search box limit (data/regex.json, 250) is greyed out and
  can't be copied: the game would reject the whole paste. Its reason shows on hover.
- A left click outside the wheel closes it (raw mouse input, ui/outside_click.py, while
  it's open); the hotkey again or a click into its centre close it too. No timer.
- Look (v0.18.0, the maintainer's to-do): its size is a setting (Settings → Overlay, "Regex
  picker size", 60–150 % of 620 px since v0.37.4, was 70–150 % of 460 px; `Settings.
  picker_size`); the slice under the mouse is lifted out of the ring, tinted in the accent
  (red when it can't be copied) with a bright outer rim.
- Layout 2 (v0.35.3, the new look's part 3; docs/ui.md "In-game windows"): in the in-game
  theme, switched at once also while open. The slices stand apart with a small gap; a
  builder's entry shows its kind as a small caption with our icon (Waystone, Tablet, Relic,
  Item; an entry written by hand has none since v0.37.4) over its label (14 px at 460 px);
  an entry that can't be copied is hatched with "too long · 329/250" under it; the middle
  is a darker disc with the kind, the full name in bold, the note and "54 / 250 · click to
  copy".
- Labels (v0.37.4, the maintainer's report: "103 MR Waystones" touched both edges): each label's
  box (caption, lines, reason) is fitted into its slice's real shape, the wedge between its
  two sides and the ring, with LABEL_MARGIN to every edge, also with 1, 2 and 3 entries.
"""
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QGuiApplication, QPainter,
                           QPainterPath, QPen, QTransform)
from PySide6.QtWidgets import QWidget

from ..regex_store import RegexEntry, strip_kind
from . import themes
from ..system import game_windows
from .outside_click import OutsideClicks

PER_PAGE = 8
SIZE = 460
OUTER = 214.0
INNER = 92.0
"""The wheel as designed (Settings → Overlay, "Regex picker size", scales all three)."""
BASE_PX = 620
"""The wheel at 100 % (v0.37.4, the maintainer's request: about 620 px; was 460): every length
and font of the design is multiplied by BASE_PX / SIZE at 100 %."""
ZOOM = BASE_PX / SIZE
SCALE_MIN, SCALE_MAX = 60, 150
LABEL_MARGIN = 9.0
"""Room between a slice's label and its edges (pixels at the design's 460)."""
LIFT = 7.0
LABEL_PX = 14
"""A slice's label at 100 % (shrinks by up to LABEL_SHRINK px before it is cut)."""
CAPTION_PX = 10
"""The kind over a slice's label at 100 %."""
PREVIEW_CAPTION_PX = 400
"""The Saved page's preview shows the kind captions from this size on."""
PREVIEW_CENTRE = 0.6
"""The Saved page's preview: its middle (only page dots) at this share of the wheel's."""
"""How far the hovered slice moves out of the ring (pixels at 100 %)."""


def clamp_scale(percent) -> int:
    """The picker size setting, 60–150 % (anything else: 100 %)."""
    try:
        value = int(percent)
    except (TypeError, ValueError):
        return 100
    return max(SCALE_MIN, min(SCALE_MAX, value))


@dataclass(frozen=True)
class Look:
    """The wheel's colours and font family, from the in-game theme (Settings → Appearance)."""
    bg: str
    surface: str
    divider: str
    hover: str
    hover_bad: str
    text: str
    strong: str
    muted: str
    faint: str
    accent: str
    bad: str
    font: str
    well: str = ""
    hatch: str = ""
    line: str = ""
    heading: themes.FontSpec | None = None
    stone: bool = False
    """Breach (`frame_art` "stone", 1.0.9.5): stone slices in a chunky stone ring, the hovered
    one deep violet (ui/breach.py)."""

    @classmethod
    def of(cls, t: themes.Theme) -> "Look":
        stone = t.frame_art == "stone"
        return cls(bg=themes.mix(t.panel_fill, t.bg, 0.6),
                   surface=themes.mix(t.surface, t.raised, 0.45), divider=t.edge,
                   hover=(themes.mix(t.accent_dim, t.accent, 0.3) if stone
                          else themes.mix(t.surface, t.accent, 0.20)), stone=stone,
                   hover_bad=themes.mix(t.surface, t.bad, 0.16), text=t.text,
                   strong=t.accent_hi, muted=t.muted, faint=t.disabled, accent=t.accent,
                   bad=t.bad, font=themes.make_font(t.spec("body")).family(),
                   well=themes.mix(t.well, t.panel_fill, 0.3),
                   hatch=themes.mix(t.bg, "#000000", 0.6), heading=t.spec("heading"),
                   line=t.line)


def page_count(n: int) -> int:
    return max(1, math.ceil(n / PER_PAGE))


def page_items(entries: Sequence, page: int) -> list:
    return list(entries[page * PER_PAGE:(page + 1) * PER_PAGE])


def compass(dx: float, dy: float) -> float:
    """Angle in degrees, clockwise from straight up (dy grows downwards, like the screen)."""
    return math.degrees(math.atan2(dx, -dy)) % 360.0


def slice_at(dx: float, dy: float, count: int, inner: float = INNER,
             outer: float = OUTER) -> int | None:
    """Which of `count` equal slices (clockwise from the top) the point is on; None in the
    centre or outside the ring."""
    if count <= 0 or not inner <= math.hypot(dx, dy) <= outer:
        return None
    return min(count - 1, int(compass(dx, dy) / (360.0 / count)))


NEWLINE = chr(10)
LABEL_LINES = 3
"""A slice's label wraps to this many lines before anything is cut."""
LABEL_SHRINK = 2
"""...after the font was made up to this many pixels smaller."""


def wrap_text(text: str, metrics: QFontMetrics, width: float) -> list[str]:
    """Word-wrap `text` to `width` pixels; a word wider than the line is broken by letters."""
    lines: list[str] = []
    for paragraph in text.split(NEWLINE):
        current = ""
        for word in paragraph.split():
            while metrics.horizontalAdvance(word) > width and len(word) > 1:
                n = 1
                while n < len(word) - 1 and metrics.horizontalAdvance(word[:n + 1]) <= width:
                    n += 1
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:n])
                word = word[n:]
            trial = f"{current} {word}" if current else word
            if current and metrics.horizontalAdvance(trial) > width:
                lines.append(current)
                trial = word
            current = trial
        lines.append(current)
    return lines


def fit_label_end(text: str, family: str, px: int, width: float,
                  max_lines: int = LABEL_LINES) -> list[str]:
    """A label at `px` over at most `max_lines` lines, the rest cut at the end with "…"
    ("Magic Belts…"): the Saved page's preview (v0.71.4, the maintainer's rule: its labels never
    below the small text size, long ones shortened with "…"). A word wider than the line
    is cut with "…" too, never broken over two lines."""
    font = QFont(family)
    font.setPixelSize(px)
    metrics = QFontMetrics(font)
    words = " ".join(text.split()).split()
    lines: list[str] = []
    current = ""
    for n, word in enumerate(words):
        trial = f"{current} {word}" if current else word
        if metrics.horizontalAdvance(trial) <= width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = word
        if len(lines) == max_lines:
            break
    else:
        if current:
            lines.append(current)
        if len(lines) <= max_lines and all(metrics.horizontalAdvance(x) <= width
                                           for x in lines):
            return lines
    lines = lines[:max_lines]
    rest = len(" ".join(lines)) < len(" ".join(words))
    out = []
    for i, line in enumerate(lines):
        last = i == len(lines) - 1
        if metrics.horizontalAdvance(line) > width or (last and rest):
            line = metrics.elidedText(line + ("…" if last and rest else ""),
                                      Qt.TextElideMode.ElideRight, int(width))
            if last and rest and not line.endswith("…"):
                line = metrics.elidedText(line + " …", Qt.TextElideMode.ElideRight, int(width))
        out.append(line)
    return out


def elide_middle(text: str, limit: int) -> str:
    """`text` cut to `limit` characters by dropping the middle ("Expedition…in ice"): both
    ends stay, which is where names differ."""
    if len(text) <= limit:
        return text
    keep = max(2, limit - 1)
    head, tail = (keep + 1) // 2, keep // 2
    return text[:head].rstrip() + "…" + text[len(text) - tail:].lstrip()


def fit_label(text: str, family: str, base_px: int, width: float, *, bold: bool = False,
              max_lines: int = LABEL_LINES, floor_px: int = 9) -> tuple[list[str], int]:
    """See _fit_label (the result is cached: the wheel repaints on every hover)."""
    lines, px = _fit_label(text, family, base_px, round(width, 1), bold, max_lines, floor_px)
    return list(lines), px


@lru_cache(maxsize=1024)
def _fit_label(text: str, family: str, base_px: int, width: float, bold: bool,
               max_lines: int, floor_px: int) -> tuple[tuple[str, ...], int]:
    lines, px = _fit_label_now(text, family, base_px, width, bold=bold, max_lines=max_lines,
                               floor_px=floor_px)
    return tuple(lines), px


def _fit_label_now(text: str, family: str, base_px: int, width: float, *, bold: bool = False,
                   max_lines: int = LABEL_LINES, floor_px: int = 9) -> tuple[list[str], int]:
    """A slice label as at most `max_lines` lines: first the text as it is at the normal
    size, then at a slightly smaller size (up to LABEL_SHRINK px, not below floor_px), and
    only then cut in the middle, between whole words ("Delirium waystones, … quantity").
    Returns (lines, pixel size)."""
    def metrics_for(px: int) -> QFontMetrics:
        font = QFont(family)
        font.setPixelSize(px)
        font.setBold(bold)
        return QFontMetrics(font)

    text = " ".join(text.split())
    smallest = max(floor_px, base_px - LABEL_SHRINK) if base_px > floor_px else base_px
    for px in range(base_px, smallest - 1, -1):
        metrics = metrics_for(px)
        # a word wider than the slice would be broken mid-word: a smaller font first
        if px > smallest and any(metrics.horizontalAdvance(w) > width for w in text.split()):
            continue
        lines = wrap_text(text, metrics, width)
        if len(lines) <= max_lines:
            return lines, px
    metrics = metrics_for(smallest)
    words = text.split()
    for keep in range(len(words) - 1, 1, -1):   # whole words from both ends, "…" between
        head, tail = words[:(keep + 1) // 2], words[len(words) - keep // 2:]
        cut = " ".join(head) + " … " + " ".join(tail)
        lines = wrap_text(cut, metrics, width)
        if len(lines) <= max_lines and all(metrics.horizontalAdvance(w) <= width
                                           for w in head + tail):
            return lines, smallest
    low, high = 1, len(text)   # a few very long words: cut inside them
    while low < high:   # the longest cut that still fits
        mid = (low + high + 1) // 2
        if len(wrap_text(elide_middle(text, mid), metrics, width)) <= max_lines:
            low = mid
        else:
            high = mid - 1
    return wrap_text(elide_middle(text, low), metrics, width)[:max_lines], smallest


class RegexPicker(QWidget):
    closed = Signal()
    copied = Signal(str)
    """The entry's name, after its regex was written to the clipboard."""

    def __init__(self, write: Callable[[int, str], bool] | None = None,
                 theme_key: str | None = None):
        """write(hwnd, text) -> ok: the clipboard write (default hotkeys/clipboard.py
        write_clipboard_text; tests pass a fake). theme_key: the in-game theme."""
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowTitle("Regex picker")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.scale = ZOOM
        self.size_px = round(SIZE * ZOOM)
        self.outer, self.inner = OUTER * ZOOM, INNER * ZOOM
        self.setFixedSize(self.size_px, self.size_px)
        self.decoration = None
        """A decoration painted round the wheel, over its rim and under its slices (the Yule
        wreath, `festive.WheelWreath`, set by the app): `pad(edge, clip, half)` and
        `paint(p, centre, edge, clip, dpr)`."""
        self._boxes: dict = {}   # label fits by (page, entries, scale, theme)
        if write is None:
            from ..hotkeys.clipboard import write_clipboard_text as write
        self.write = write
        self.entries: list[RegexEntry] = []
        self.limit = 250
        self.page = 0
        self.hover: int | None = None
        """Index on the current page under the mouse."""
        self.message = ""
        """A reason shown in the centre (an entry that can't be copied, a busy clipboard)."""
        self._wheel = 0
        self.outside_clicks = OutsideClicks()
        # Outside = outside the round wheel: the window's corners are transparent and let
        # clicks through to the game, so a click there counts as outside too.
        self.outside_clicks.contains = self.in_wheel_global
        self.outside_clicks.on_press = lambda: QTimer.singleShot(0, self, self.close_picker)
        self.window_theme = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.look = Look.of(self.window_theme)
        self.label_floor = 0
        """Labels and reasons never smaller than this (px; 0: the picker's own rule). The
        Saved page's preview sets the main window's small text size (v0.71.4)."""
        self.caption_floor = 0
        """The kind caption never smaller than this (px; 0: down to 7 px)."""
        self.quiet_centre = False
        """The Saved page's preview: the middle shows only the page dots (its text is for
        the game, "Click one to copy it"), is smaller (PREVIEW_CENTRE: more room for the
        labels) and long labels are cut at the end (fit_label_end)."""

    def set_side(self, px: int) -> None:
        """Any size in pixels (the Saved page's preview, v0.71.4): drawn at that size, not
        scaled down from the in-game size, so its fonts are real sizes."""
        px = max(60, int(px))
        centre = PREVIEW_CENTRE if self.quiet_centre else 1.0
        if px == self.size_px and abs(self.inner - INNER * px / SIZE * centre) < 0.01:
            return
        self.scale = px / SIZE
        self.size_px = px
        self._boxes.clear()
        centre = PREVIEW_CENTRE if self.quiet_centre else 1.0
        self.outer, self.inner = OUTER * self.scale, INNER * self.scale * centre
        self.setFixedSize(px, px)
        self.update()

    def set_theme(self, key: str | None) -> None:
        """The in-game theme (Settings → Appearance): colours and font, at once."""
        self.window_theme = themes.get(key, themes.DEFAULT_INGAME)
        self.look = Look.of(self.window_theme)
        self._boxes.clear()
        if self.decoration is not None:   # its room comes and goes with the theme
            self._fit()
        self.update()

    def set_scale(self, percent: int) -> None:
        """The size setting (60–150 % of BASE_PX): the wheel, its ring, the gaps and the
        fonts."""
        self.scale = clamp_scale(percent) / 100 * ZOOM
        self.size_px = round(SIZE * self.scale)
        self._boxes.clear()
        self.outer, self.inner = OUTER * self.scale, INNER * self.scale
        self._fit()
        self.update()

    # ---- opening and closing ----

    def open_at(self, entries: Sequence[RegexEntry], limit: int, pos: QPoint) -> None:
        """Show the wheel centred on `pos` (the mouse), kept on that screen, without focus."""
        self.entries, self.limit = list(entries), limit
        self.page, self.hover, self.message, self._wheel = 0, None, "", 0
        self._boxes.clear()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        size = self.size_px
        pad = (size - round(SIZE * self.scale)) // 2   # a decoration's room may leave the screen
        x, y = pos.x() - size // 2, pos.y() - size // 2
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left() - pad, min(x, area.right() - size + 1 + pad))
            y = max(area.top() - pad, min(y, area.bottom() - size + 1 + pad))
        self.move(x, y)
        self.show()
        self.raise_()   # on top, never activated: the game keeps the keyboard
        if game_windows.on_a_real_screen():   # a real native window
            self.outside_clicks.start(int(self.winId()))
        self.update()

    def close_picker(self) -> None:
        self.outside_clicks.stop()
        if self.isVisible():
            self.hide()
            self.closed.emit()

    # ---- geometry ----

    @property
    def pages(self) -> int:
        return page_count(len(self.entries))

    def shown(self) -> list[RegexEntry]:
        return page_items(self.entries, self.page)

    def _centre(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() / 2)

    def index_at(self, pos: QPointF) -> int | None:
        c = self._centre()
        return slice_at(pos.x() - c.x(), pos.y() - c.y(), len(self.shown()), self.inner,
                        self.outer)

    def wreath_circle(self) -> tuple[QPointF, float, float]:
        """The wheel's centre, its rim's edge and the slices' outer edge, inside which a
        decoration never shows (the Yule wreath, painted under the slices: 1.0.0.49)."""
        return self._centre(), self.outer + 4 * self.scale, self.outer

    def _fit(self) -> None:
        """The window's size: the wheel's, and the room its decoration needs round it (none
        without one); the wheel stays centred in it."""
        base = round(SIZE * self.scale)
        pad = 0
        if self.decoration is not None:
            pad = self.decoration.pad(self.outer + 4 * self.scale, self.outer, base / 2)
        self.size_px = base + 2 * pad
        self.setFixedSize(self.size_px, self.size_px)

    def in_wheel_global(self, x: int, y: int) -> bool:
        local = self.mapFromGlobal(QPoint(x, y))
        c = self._centre()
        return math.hypot(local.x() - c.x(), local.y() - c.y()) <= self.outer

    # ---- input (works without focus: Windows sends mouse input to the window under it) ----

    def mouseMoveEvent(self, event) -> None:
        index = self.index_at(event.position())
        if index != self.hover:
            self.hover = index
            self.message = ""
            self.setCursor(Qt.CursorShape.PointingHandCursor if index is not None
                           and self.shown()[index].usable(self.limit)
                           else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event) -> None:
        if self.hover is not None:
            self.hover = None
            self.update()

    def wheelEvent(self, event) -> None:
        """Turn pages: one notch (120) = one page; stops at the first and last page."""
        self._wheel += event.angleDelta().y()
        while abs(self._wheel) >= 120:
            step = -1 if self._wheel > 0 else 1
            self._wheel -= 120 * -step
            self.set_page(self.page + step)
        event.accept()

    def set_page(self, page: int) -> None:
        page = max(0, min(page, self.pages - 1))
        if page != self.page:
            self.page, self.hover, self.message = page, None, ""
            self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return   # right, middle and side buttons do nothing here
        index = self.index_at(event.position())
        if index is None:
            c, p = self._centre(), event.position()
            if math.hypot(p.x() - c.x(), p.y() - c.y()) < self.inner or not self.shown():
                self.close_picker()   # the centre closes it
            return
        self.choose(self.shown()[index])

    def choose(self, entry: RegexEntry) -> bool:
        """Copy one entry's regex (one clipboard write) and close. False if it can't be."""
        problem = entry.problem(self.limit)
        if problem:
            self.message = problem
            self.update()
            return False
        if not self.write(int(self.winId()), entry.regex):
            self.message = ("Couldn't copy: another program is using the clipboard. "
                            "Click again.")
            self.update()
            return False
        self.copied.emit(entry.name)
        self.close_picker()
        return True

    def nativeEvent(self, event_type, message):
        """Raw mouse input while open: a left press outside the wheel closes it. The
        message is always passed on."""
        if (self.outside_clicks.active and bytes(event_type) == b"windows_generic_MSG"
                and self.outside_clicks.is_outside_press(int(message))):
            QTimer.singleShot(0, self, self.close_picker)
        return False, 0

    # ---- drawing (our own wheel; no game art) ----

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._centre()
        k = self.scale
        look = self.look
        outer_r, inner_r = self.outer, self.inner
        outer = QRectF(c.x() - outer_r, c.y() - outer_r, 2 * outer_r, 2 * outer_r)
        p.setPen(QPen(QColor(look.divider), 1.5))
        p.setBrush(QColor(look.bg))
        p.drawEllipse(outer.adjusted(-4 * k, -4 * k, 4 * k, 4 * k))
        if look.stone:   # Breach: the stone behind the slices (their ring is drawn over them)
            from .breach import paint_wheel_disc
            paint_wheel_disc(p, c, outer_r + 4 * k)
        if self.decoration is not None:   # over the rim, under the slices
            _c, edge, clip = self.wreath_circle()
            self.decoration.paint(p, c, edge, clip, self.devicePixelRatioF())
        shown = self.shown()
        count = max(1, len(shown))
        step = 360.0 / count
        hovered = self.hover if self.hover is not None and self.hover < len(shown) else None
        gap = QPen(QColor(look.bg), max(2.0, 3 * k))   # the slices stand apart (layout 2)
        for i, entry in enumerate(shown):   # every slice, flat (the hovered one again below)
            path = self._slice_path(c, i, count, step)
            p.setPen(Qt.PenStyle.NoPen)
            if look.stone:
                from .breach import paint_wheel_slice
                paint_wheel_slice(p, path)
            else:
                p.setBrush(QColor(look.surface))
                p.drawPath(path)
            if not entry.usable(self.limit):
                self._hatch(p, path)
            if look.stone:
                from .breach import paint_wheel_gaps
                paint_wheel_gaps(p, path, gap.widthF())
                continue
            p.setPen(gap)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        if look.stone:   # the chunky stone ring round the slices, under the lifted one
            from .breach import paint_wheel_rim
            paint_wheel_rim(p, c, outer_r, k)
        if hovered is not None:
            self._paint_hovered(p, c, hovered, count, step, shown[hovered].usable(self.limit))
        for i, entry in enumerate(shown):
            usable = entry.usable(self.limit)
            lift = self._lift(i, count, step) if i == hovered else QPointF(0, 0)
            box = self.label_box(i)
            self._paint_label(p, entry, box.center() - c + c + lift, box.width(),
                              i == hovered, usable)
        disc = inner_r - 3 * k   # the centre: a darker disc with its own edge
        p.setPen(QPen(QColor(look.divider), max(1.0, 1.4 * k)))
        p.setBrush(QColor(look.well))
        p.drawEllipse(c, disc, disc)
        if look.stone:   # Breach: the centre's stone, a little darker than the slices
            from .breach import tile_brush
            middle = QPainterPath()
            middle.addEllipse(c, disc - 0.7 * k, disc - 0.7 * k)
            p.fillPath(middle, tile_brush("stone"))
            p.fillPath(middle, QColor(0, 0, 0, 70))
        self._paint_centre(p, c)
        p.end()

    # ---- where a slice's label goes ----

    def label_box(self, i: int) -> QRectF:
        """The rectangle slice i's label (caption, lines, reason) takes, fitted inside the
        slice with LABEL_MARGIN to its sides and to the ring (cached per page)."""
        shown = self.shown()
        key = (self.page, tuple(id(e) for e in shown), self.scale, self.window_theme.key,
               self.limit, self.label_floor, i)
        if key not in self._boxes:
            self._boxes[key] = self._fit_box(i, shown)
        return QRectF(self._boxes[key])

    def label_height(self, entry: RegexEntry, width: float) -> float:
        """How tall the label of `entry` is at `width` (caption, its lines, the reason)."""
        k = self.scale
        usable = entry.usable(self.limit)
        lines, px = self._label_lines(entry, width, usable)
        font = QFont(self.look.font)
        font.setPixelSize(px)
        height = len(lines) * QFontMetrics(font).height()
        if self.shows_caption(entry):
            height += QFontMetrics(self.caption_font()).height() + 2 * k
        if not usable:
            small = QFont(self.look.font)
            small.setPixelSize(self.reason_px())
            height += QFontMetrics(small).height()
        return height

    def shows_caption(self, entry: RegexEntry) -> bool:
        """A builder's entry shows its kind over the label; the Saved page's preview only
        when it is large enough (PREVIEW_CAPTION_PX: a smaller one needs the room for the
        label; the card beside it shows the kind)."""
        if not entry.kind:
            return False
        return not self.quiet_centre or self.size_px >= PREVIEW_CAPTION_PX

    def reason_px(self) -> int:
        """The "too long · 329/250" line under a label."""
        return max(9, round(12 * self.scale), self.label_floor)

    def _label_lines(self, entry: RegexEntry, width: float, usable: bool):
        k = self.scale
        floor = self.label_floor
        if self.quiet_centre and floor:
            px = max(round(LABEL_PX * k), floor)
            return fit_label_end(entry.wheel_label, self.look.font, px, width,
                                 LABEL_LINES if usable else 2), px
        return fit_label(entry.wheel_label, self.look.font,
                         max(10, round(LABEL_PX * k), floor),
                         width, max_lines=LABEL_LINES if usable else 2,
                         floor_px=max(9, round((LABEL_PX - LABEL_SHRINK) * k), floor))

    def _fit_box(self, i: int, shown: list) -> QRectF:
        """The widest label box (up to 126 px at the design size) whose corners all keep
        LABEL_MARGIN inside the slice: inside the ring and clear of both sides."""
        k = self.scale
        count = max(1, len(shown))
        step = 360.0 / count
        c = self._centre()
        m = LABEL_MARGIN * k if not self.quiet_centre else max(3.0, LABEL_MARGIN * k / 3)
        inner, outer = self.inner + m, self.outer - m
        mid = math.radians(i * step + step / 2) if count > 1 else 0.0
        entry = shown[i]
        # a label raised to the floor (the Saved page's preview) may take as much wider
        widest = 126.0 * k * max(1.0, self.label_floor / max(1.0, LABEL_PX * k))
        best = None
        for r_part in (0.5, 0.56, 0.44, 0.62):   # the middle of the ring first
            r = self.inner + (self.outer - self.inner) * r_part
            at = QPointF(c.x() + r * math.sin(mid), c.y() - r * math.cos(mid))
            width = widest
            while width >= 24 * k:
                height = self.label_height(entry, width)
                box = QRectF(at.x() - width / 2, at.y() - height / 2, width, height)
                if self._inside(box, c, inner, outer, i, count, step, m):
                    if best is None or box.width() > best.width() + 0.5:
                        best = box
                    break
                width -= 2 * k
            if best is not None and best.width() >= widest - 0.5:
                break
        if best is None:   # nothing fits with the margin: the narrowest at the middle
            r = (self.inner + self.outer) / 2
            at = QPointF(c.x() + r * math.sin(mid), c.y() - r * math.cos(mid))
            width = 24 * k
            height = self.label_height(entry, width)
            best = QRectF(at.x() - width / 2, at.y() - height / 2, width, height)
        return best

    @staticmethod
    def _inside(box: QRectF, c: QPointF, inner: float, outer: float, i: int, count: int,
                step: float, m: float) -> bool:
        corners = (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight())
        for corner in corners:
            dx, dy = corner.x() - c.x(), corner.y() - c.y()
            if math.hypot(dx, dy) > outer:
                return False
        # the inner circle: the box must not reach into it anywhere (its nearest point)
        nx = min(max(c.x(), box.left()), box.right())
        ny = min(max(c.y(), box.top()), box.bottom())
        if math.hypot(nx - c.x(), ny - c.y()) < inner:
            return False
        if count == 1:
            return True
        # a slice of at most 180 degrees is where two half-planes meet: clockwise of its
        # first side and counter-clockwise of its second; every corner at least m inside
        for side, sign in ((i * step, -1.0), ((i + 1) * step, 1.0)):
            a = math.radians(side)
            ux, uy = math.sin(a), -math.cos(a)      # along the side, from the centre
            for corner in corners:
                dx, dy = corner.x() - c.x(), corner.y() - c.y()
                if sign * (dx * uy - dy * ux) < m:
                    return False
        return True

    def _hatch(self, p: QPainter, path: QPainterPath) -> None:
        """An entry that can't be copied: its slice hatched with dark diagonal lines."""
        k = self.scale
        brush = QBrush(QColor(self.look.hatch), Qt.BrushStyle.BDiagPattern)
        brush.setTransform(QTransform.fromScale(1.6 * k, 1.6 * k))   # lines ~10 px apart
        p.fillPath(path, brush)

    def caption_font(self, px: int | None = None) -> QFont:
        """The kind over a slice's label: the theme's heading font (capitals and letter
        spacing in Gold and Violet), 10 px at 100 % (the old tag was 9 px)."""
        key = ("font", self.window_theme.key, self.scale, px, self.caption_floor)
        if key not in _CAPTIONS:
            _CAPTIONS[key] = self._caption_font(px)
        return QFont(_CAPTIONS[key])

    def _caption_font(self, px: int | None) -> QFont:
        spec = self.look.heading
        font = themes.make_font(spec)
        font.setPixelSize(px or max(8, round(CAPTION_PX * self.scale), self.caption_floor))
        if spec.spacing:
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spec.spacing * 0.8 * self.scale)
        return font

    def caption_fit(self, kind: str, width: float) -> tuple[QFont, float]:
        """The caption's font and its width with the icon, never wider than `width`: a
        little smaller (down to 7 px), then without letter spacing, and only then cut with
        "…" (a small wheel with many entries)."""
        key = ("fit", self.window_theme.key, self.scale, kind, round(width),
               self.caption_floor)
        if key not in _CAPTIONS:
            _CAPTIONS[key] = self._caption_fit(kind, width)
        font, w = _CAPTIONS[key]
        return QFont(font), w

    def _caption_fit(self, kind: str, width: float) -> tuple[QFont, float]:
        word = kind_word(kind)
        text = word.upper() if self.look.heading.caps else word
        base = max(8, round(CAPTION_PX * self.scale), self.caption_floor)
        # first without letter spacing, then a little smaller (v0.37.4: "WAYSTO…" in a
        # narrow slice), and only below 7 px (or the caption floor) cut
        lowest = max(7, self.caption_floor)
        tries = [(base, True)] + [(px, False) for px in range(base, lowest - 1, -1)]
        for px, spaced in tries:
            font = self.caption_font(px)
            if not spaced:
                font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0)
            metrics = QFontMetrics(font)
            w = metrics.height() * 0.9 + 4 * self.scale + metrics.horizontalAdvance(text)
            if w <= width:
                return font, w
        return font, min(w, width)

    def _paint_caption(self, p: QPainter, kind: str, at: QPointF, height: float,
                       colour: str, width: float) -> None:
        """The kind's icon and word, centred on `at` (the top of the caption row)."""
        k = self.scale
        font, w = self.caption_fit(kind, width)
        icon = height * 0.9
        text = kind_word(kind).upper() if self.look.heading.caps else kind_word(kind)
        # elided only when it really doesn't fit (the same text the fit measured)
        word = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight,
                                             int(w - icon - 4 * k) + 2)
        x = at.x() - w / 2
        paint_kind_icon(p, kind, QRectF(x, at.y() + (height - icon) / 2, icon, icon), colour,
                        max(1.0, 1.1 * k))
        p.setFont(font)
        p.setPen(QColor(colour))
        p.drawText(QRectF(x + icon + 4 * k, at.y(), w, height),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, word)

    def _paint_label(self, p: QPainter, entry: RegexEntry, at: QPointF, width: float,
                     hovered: bool, usable: bool) -> None:
        """A slice's text (layout 2): the entry's kind with its icon as a small caption,
        then the wheel label (else the name without its kind) over up to three lines,
        slightly smaller before it is cut in the middle; under an entry that can't be
        copied, why ("too long · 329/250")."""
        k = self.scale
        look = self.look
        lines, px = self._label_lines(entry, width, usable)
        font = QFont(look.font)
        font.setPixelSize(px)
        line_h = QFontMetrics(font).height()
        caption = self.shows_caption(entry)
        cap_h = QFontMetrics(self.caption_font()).height() if caption else 0.0
        gap = 2 * k if caption else 0.0
        why = "" if usable else (f"too long · {entry.length}/{self.limit}"
                                 if entry.length > self.limit else "empty")
        small = QFont(look.font)
        small.setPixelSize(self.reason_px())
        why_h = QFontMetrics(small).height() if why else 0.0
        top = at.y() - (cap_h + gap + len(lines) * line_h + why_h) / 2
        lit = hovered and usable
        if caption:   # a builder's entry: its kind (one written by hand has none)
            self._paint_caption(p, entry.kind, QPointF(at.x(), top), cap_h,
                                look.strong if lit else look.muted if usable else look.faint,
                                width)
        y = top + cap_h + gap
        p.setFont(font)
        p.setPen(QColor(look.strong if lit else look.text if usable else look.muted))
        for line in lines:
            p.drawText(QRectF(at.x() - width / 2, y, width, line_h),
                       Qt.AlignmentFlag.AlignCenter, line)
            y += line_h
        if why:
            p.setFont(small)
            p.setPen(QColor(look.bad))
            p.drawText(QRectF(at.x() - width / 2, y, width, why_h),
                       Qt.AlignmentFlag.AlignCenter, why)

    def _slice_path(self, c: QPointF, i: int, count: int, step: float,
                    offset: QPointF | None = None, inset: float = 0.0) -> QPainterPath:
        """A slice's outline (`inset`: drawn that many pixels inside it, gaps kept)."""
        dx, dy = (offset.x(), offset.y()) if offset is not None else (0.0, 0.0)
        o, n = self.outer - inset, self.inner + inset
        outer = QRectF(c.x() - o + dx, c.y() - o + dy, 2 * o, 2 * o)
        inner = QRectF(c.x() - n + dx, c.y() - n + dy, 2 * n, 2 * n)
        path = QPainterPath()
        if count == 1:
            path.addEllipse(outer)
            path.addEllipse(inner)
            return path
        start = i * step
        if inset:   # keep the sides off the gaps: the angle that inset spans at each radius
            a_out = math.degrees(inset / max(o, 1.0))
            a_in = math.degrees(inset / max(n, 1.0))
            path.arcMoveTo(outer, 90 - start - a_out)
            path.arcTo(outer, 90 - start - a_out, -(step - 2 * a_out))
            path.arcTo(inner, 90 - (start + step - a_in), step - 2 * a_in)
            path.closeSubpath()
            return path
        path.arcMoveTo(outer, 90 - start)
        path.arcTo(outer, 90 - start, -step)
        path.arcTo(inner, 90 - (start + step), step)
        path.closeSubpath()
        return path

    def _lift(self, i: int, count: int, step: float) -> QPointF:
        """The hovered slice's offset out of the ring, along its middle (none for a single
        entry: its slice is the whole ring)."""
        if count <= 1:
            return QPointF(0, 0)
        mid = math.radians(i * step + step / 2)
        lift = LIFT * self.scale
        return QPointF(lift * math.sin(mid), -lift * math.cos(mid))

    def _paint_hovered(self, p: QPainter, c: QPointF, i: int, count: int, step: float,
                       usable: bool) -> None:
        """The slice under the mouse: lifted out, tinted, outlined, with a bright rim."""
        k = self.scale
        lift = self._lift(i, count, step)
        path = self._slice_path(c, i, count, step, lift)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 90))   # a soft shadow where it lifted from
        p.drawPath(self._slice_path(c, i, count, step, QPointF(lift.x() * 0.3, lift.y() * 0.3
                                                                + 2 * k)))
        if self.look.stone and usable:   # Breach: deep violet over the stone
            from .breach import paint_wheel_slice
            paint_wheel_slice(p, path, self.look.hover)
            p.setBrush(Qt.BrushStyle.NoBrush)
        else:
            p.setBrush(QColor(self.look.hover if usable else self.look.hover_bad))
        p.setPen(QPen(QColor(self.look.accent if usable else self.look.bad), max(1.5, 1.5 * k)))
        p.drawPath(path)
        if not usable:
            self._hatch(p, path)
        rim = self.outer - 1.5 * k
        box = QRectF(c.x() - rim + lift.x(), c.y() - rim + lift.y(), 2 * rim, 2 * rim)
        p.setPen(QPen(QColor(self.look.strong if usable else self.look.bad), max(2.0, 4 * k),
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if count == 1:
            p.drawEllipse(box)
        else:
            p.drawArc(box, round((90 - i * step) * 16), round(-step * 16))

    def hovered_entry(self) -> RegexEntry | None:
        shown = self.shown()
        if self.hover is not None and self.hover < len(shown):
            return shown[self.hover]
        return None

    def centre_text(self) -> tuple[str, str, str]:
        """(heading, body, body colour) of the middle: the hovered entry's full name (without
        " · <kind>": the kind is the caption above it) and its note (or a reason it can't be
        copied); the name is never shortened. The kind above
        and "54 / 250 · click to copy" below are `centre_caption` and `centre_footer`."""
        shown = self.shown()
        if not shown:
            return ("No saved regexes", "Add them on the Regex page (☰ → Regex). Click to "
                    "close.", self.look.muted)
        entry = self.hovered_entry()
        if entry is not None:
            problem = self.message or entry.problem(self.limit)
            body = problem or (entry.note or entry.regex)
            return (strip_kind(entry.name, entry.kind), body,
                    self.look.bad if problem else self.look.muted)
        return ("Regex", self.message or "Click one to copy it.\nCentre: close.",
                self.look.bad if self.message else self.look.muted)

    def centre_caption(self) -> str:
        entry = self.hovered_entry()
        return kind_word(entry.kind) if entry is not None and entry.kind else ""

    def centre_footer(self) -> str:
        entry = self.hovered_entry()
        if entry is None or self.message or entry.problem(self.limit):
            return ""
        return f"{entry.length} / {self.limit} · click to copy"

    def centre_layout(self, head: str, body: str, width: float, height: float):
        """Lines of the heading and the body that fit the middle: the heading is wrapped
        over as many lines as it needs and never cut; when everything doesn't fit, both
        fonts shrink a little (down to 8 px), and only then is the body (a note) cut short.
        Returns (heading lines, body lines, heading px, body px)."""
        k = self.scale
        top = max(9, round(13 * k))
        for head_px in range(top, 7, -1):
            body_px = max(8, head_px - 2)
            head_font, body_font = QFont(self.look.font), QFont(self.look.font)
            head_font.setPixelSize(head_px)
            head_font.setBold(True)
            body_font.setPixelSize(body_px)
            head_lines = wrap_text(head, QFontMetrics(head_font), width)
            body_metrics = QFontMetrics(body_font)
            body_lines = wrap_text(body, body_metrics, width)
            used = (len(head_lines) * QFontMetrics(head_font).height() + 4
                    + len(body_lines) * body_metrics.height())
            if used <= height:
                return head_lines, body_lines, head_px, body_px
        room = int((height - len(head_lines) * QFontMetrics(head_font).height() - 4)
                   // body_metrics.height())
        body_lines = body_lines[:max(0, room)]
        if body_lines and room < len(wrap_text(body, body_metrics, width)):
            body_lines[-1] = elide_middle(body_lines[-1] + "…", max(2, len(body_lines[-1])))
            if not body_lines[-1].endswith("…"):
                body_lines[-1] += "…"
        return head_lines, body_lines, head_px, body_px

    def _paint_centre(self, p: QPainter, c: QPointF) -> None:
        """The middle (layout 2): the kind, the full name in bold, the note (or why it
        can't be copied), "54 / 250 · click to copy" in the accent, the page dots."""
        k, n = self.scale, self.inner
        look = self.look
        if self.quiet_centre:
            self._paint_dots(p, c)
            return
        box = QRectF(c.x() - n + 12 * k, c.y() - n + 14 * k, 2 * n - 24 * k, 2 * n - 40 * k)
        head, body, colour = self.centre_text()
        caption, footer = self.centre_caption(), self.centre_footer()
        cap_h = QFontMetrics(self.caption_font()).height() + 3 * k if caption else 0.0
        foot_font = QFont(look.font)
        foot_font.setPixelSize(max(9, round(12 * k)))
        foot_h = QFontMetrics(foot_font).height() + 4 * k if footer else 0.0
        head_lines, body_lines, head_px, body_px = self.centre_layout(
            head, body, box.width(), box.height() - cap_h - foot_h)
        head_font, body_font = QFont(look.font), QFont(look.font)
        head_font.setPixelSize(head_px)
        head_font.setBold(True)
        body_font.setPixelSize(body_px)
        head_h, body_h = QFontMetrics(head_font).height(), QFontMetrics(body_font).height()
        total = cap_h + len(head_lines) * head_h + 4 + len(body_lines) * body_h + foot_h
        y = box.top() + max(0.0, (box.height() - total) / 2)   # centred in the middle
        if caption:
            font = self.caption_font()
            p.setFont(font)
            p.setPen(QColor(look.strong))
            p.drawText(QRectF(box.left(), y, box.width(), cap_h - 3 * k),
                       Qt.AlignmentFlag.AlignCenter, caption)
            y += cap_h
        p.setFont(head_font)
        p.setPen(QColor(look.text))
        for line in head_lines:
            p.drawText(QRectF(box.left(), y, box.width(), head_h),
                       Qt.AlignmentFlag.AlignHCenter, line)
            y += head_h
        y += 4
        p.setFont(body_font)
        p.setPen(QColor(colour))
        for line in body_lines:
            p.drawText(QRectF(box.left(), y, box.width(), body_h),
                       Qt.AlignmentFlag.AlignHCenter, line)
            y += body_h
        if footer:
            y += 4 * k
            p.setFont(foot_font)
            p.setPen(QColor(look.strong))
            p.drawText(QRectF(box.left() - 8 * k, y, box.width() + 16 * k, foot_h - 4 * k),
                       Qt.AlignmentFlag.AlignHCenter, footer)
        self._paint_dots(p, c)

    def _paint_dots(self, p: QPainter, c: QPointF) -> None:
        k, n, look = self.scale, self.inner, self.look
        if self.pages > 1:   # page dots under the text
            dots = self.pages
            gap = 10.0 * k
            x0 = c.x() - gap * (dots - 1) / 2
            dot_y = c.y() + n - 14 * k
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(dots):
                p.setBrush(QColor(look.accent if i == self.page else look.divider))
                p.drawEllipse(QPointF(x0 + i * gap, dot_y), 3 * k, 3 * k)


_CAPTIONS: dict = {}
"""Caption fonts and fits by theme, size, kind and width: a few dozen at most."""


def kind_word(kind: str) -> str:
    """What a slice's caption says: the builder that made the entry ('' for an entry
    written by hand: no caption since v0.37.4, the maintainer's request)."""
    return kind or ""


def paint_kind_icon(p: QPainter, kind: str, rect: QRectF, colour: str, width: float) -> None:
    """Our small line icon for an entry's kind (a 12 x 12 drawing scaled into `rect`): a pen
    (hand-made), a cut stone (Waystone), a tablet, a vial (Relic), a ring (Item)."""
    path = _kind_path(kind.lower())
    scale = min(rect.width(), rect.height()) / 12
    p.save()
    p.translate(rect.left(), rect.top())
    p.scale(scale, scale)
    p.setPen(QPen(QColor(colour), width / max(scale, 0.01), Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.restore()


@lru_cache(maxsize=16)
def _kind_path(key: str) -> QPainterPath:
    path = QPainterPath()
    if key == "waystone":
        path.moveTo(1, 4.2)
        path.lineTo(3.6, 1.6)
        path.lineTo(8.4, 1.6)
        path.lineTo(11, 4.2)
        path.lineTo(6, 10.6)
        path.closeSubpath()
        path.moveTo(1, 4.2)
        path.lineTo(11, 4.2)
    elif key == "tablet":
        path.addRect(QRectF(2.2, 1.4, 7.6, 9.2))
        path.moveTo(4.2, 3.8)
        path.lineTo(7.8, 8.2)
    elif key == "relic":
        path.moveTo(4.4, 1.4)
        path.lineTo(7.6, 1.4)
        path.addRoundedRect(QRectF(3, 3.2, 6, 7.6), 2.2, 2.2)
    elif key == "item":
        path.addEllipse(QPointF(6, 7.2), 3.4, 3.4)
        path.moveTo(6, 1.2)
        path.lineTo(7.3, 2.6)
        path.lineTo(6, 3.8)
        path.lineTo(4.7, 2.6)
        path.closeSubpath()
    else:   # hand-made: a pen nib
        path.moveTo(2, 10.4)
        path.lineTo(3.2, 7.2)
        path.lineTo(8.8, 1.6)
        path.lineTo(10.4, 3.2)
        path.lineTo(4.8, 8.8)
        path.closeSubpath()
    return path
