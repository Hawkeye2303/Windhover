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
- the labels never take focus and let every click through; they close on Esc, the mouse
  leaving them, the game losing focus, any of this tool's hotkeys, or after 60 s, checked
  by one 250 ms timer that runs only while they are shown. No key is watched but Esc.
"""
import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontMetricsF, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QLabel, QWidget

from . import themes
from ..runeshape.panel import Panel, find_panel
from ..runeshape.rewards import EXCHANGE, Catalogue, Settings
from ..runeshape.value import (BAD, GOOD, NONE, WARN, Quote, RowValue, Rules, finish,
                               mark_best, priced, unpriced)

log = logging.getLogger("windhover.runeshape")

DEBUG_FOLDER = "ocr_debug"
DEBUG_KEEP = 20
CLOSE_AFTER_S = 60.0
AWAY_S = 0.5
TICK_MS = 250
NO_PANEL = "No Runeshape panel was found on screen."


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
    """Each row's box on the parchment (the best row's outline)."""
    label_x: float
    text_height: float


def place(panel: Panel, layout: dict, origin_x: float, origin_y: float,
          mapper=to_logical) -> Placement:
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
    return Placement(tuple(rows), label.x(), h / scale)


# ---- the labels window ----

class RuneshapeLabels(QWidget):
    """One label beside each row, the best row outlined. Never takes focus; every click goes
    through to the game. Painted from the theme's tokens only."""
    PAD_X, PAD_Y, BAR = 8, 3, 4

    def __init__(self, theme_key: str, *, escape=None, game_in_front=None, cursor=None,
                 clock=time.monotonic):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.theme = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.escape = escape or (lambda: False)
        self.game_in_front = game_in_front or (lambda: True)
        self.cursor_pos = cursor or QCursor.pos
        self.clock = clock
        self.values: list[RowValue] = []
        self.placement: Placement | None = None
        self.note = ""
        self.closed_by = ""
        self._shown_at = 0.0
        self._away_since: float | None = None
        self._zone = QRectF()
        self._pills: list[QRectF] = []
        self.tip = _RowTip(self.theme)
        self.timer = QTimer(self, interval=TICK_MS)
        self.timer.timeout.connect(self.tick)

    # model

    def set_theme(self, key: str) -> None:
        self.theme = themes.get(key, themes.DEFAULT_INGAME)
        self.tip.set_theme(self.theme)
        self.update()

    def show_rows(self, placement: Placement, values: list[RowValue], note: str = "") -> None:
        self.placement, self.values, self.note = placement, values, note
        self._layout()
        if not self.isVisible():
            self._shown_at = self.clock()
            self._away_since = None
            self.closed_by = ""
            start = self.cursor_pos()
            margin = 3 * placement.text_height
            zone = QRectF(self.geometry()).adjusted(-margin, -margin, margin, margin)
            self._zone = zone.united(QRectF(start.x() - margin, start.y() - margin,
                                            2 * margin, 2 * margin))
            self.show()
            self.timer.start()
        self.update()

    def set_values(self, values: list[RowValue], note: str = "") -> None:
        if self.placement is None:
            return
        self.values, self.note = values, note
        self._layout()
        self.update()

    def set_note(self, note: str) -> None:
        self.note = note
        self._layout()
        self.update()

    def close_labels(self, why: str) -> None:
        self.timer.stop()
        self.tip.hide()
        if self.isVisible():
            self.closed_by = why
            self.hide()

    # geometry and painting

    def _fonts(self):
        return self.theme.font("figure"), self.theme.font("small")

    def _pill_text(self, value: RowValue) -> tuple[str, str]:
        extra = []
        if value.quantity > 1 and value.low is not None:
            extra.append(f"for {value.quantity}")   # the total for N, never "×N" (read as each)
        if value.best:
            extra.append("Best")
        return value.text, "  ".join(extra)

    def _layout(self) -> None:
        p = self.placement
        figure, small = self._fonts()
        fm, sm = QFontMetricsF(figure), QFontMetricsF(small)
        pill_h = fm.height() + 2 * self.PAD_Y
        pills = []
        for box, value in zip(p.rows, self.values):
            text, extra = self._pill_text(value)
            w = self.BAR + self.PAD_X + fm.horizontalAdvance(text) + self.PAD_X
            if extra:
                w += sm.horizontalAdvance(extra) + self.PAD_X
            pills.append(QRectF(p.label_x, box.center().y() - pill_h / 2, w, pill_h))
        area = QRectF()
        for r in (*p.rows, *pills):
            area = area.united(r)
        if self.note:
            note_w = sm.horizontalAdvance(self.note) + 2 * self.PAD_X
            area = area.united(QRectF(p.label_x, area.bottom() + 4, note_w, sm.height() + 6))
        area = area.adjusted(-3, -3, 3, 3)
        geometry = area.toAlignedRect()
        self.setGeometry(geometry)
        offset = QPointF(geometry.topLeft())
        self._pills = [r.translated(-offset) for r in pills]
        self._rows = [r.translated(-offset) for r in p.rows]

    def colour_of(self, value: RowValue) -> str:
        """The row's confidence colour: the price text and the bar (the maintainer's request of
        2026-12-15: the bar alone was easy to miss). Grey (muted) without a price. The
        labels' own tokens (1.0.1.50): plainly green, yellow and red, as the theme's softer
        meaning colours read alike over the game. Each is at least 4.5:1 on the label's
        background in every theme, also over a white scene (tests/test_runeshape_ui.py)."""
        t = self.theme
        return {GOOD: t.label_good, WARN: t.label_warn, BAD: t.label_bad,
                NONE: t.muted}[value.colour]

    def paintEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.placement is None:
            return
        t = self.theme
        figure, small = self._fonts()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for row, pill, value in zip(self._rows, self._pills, self.values):
            if value.best:   # the outline only: the row's own text stays readable
                painter.setPen(QPen(QColor(t.accent), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(row.adjusted(1, 1, -1, -1), 4, 4)
            fill = QColor(t.panel_fill)
            fill.setAlphaF(0.94)
            painter.setPen(QPen(QColor(t.accent if value.best else t.edge), 1.5 if value.best else 1))
            painter.setBrush(fill)
            painter.drawRoundedRect(pill, t.radius_chip / 2, t.radius_chip / 2)
            bar = QRectF(pill.left() + 1, pill.top() + 1, self.BAR, pill.height() - 2)
            painter.fillRect(bar, QColor(self.colour_of(value)))
            text, extra = self._pill_text(value)
            x = pill.left() + self.BAR + self.PAD_X
            painter.setFont(figure)
            painter.setPen(QColor(self.colour_of(value)))
            fm = QFontMetricsF(figure)
            painter.drawText(QRectF(x, pill.top(), fm.horizontalAdvance(text) + 1, pill.height()),
                             int(Qt.AlignmentFlag.AlignVCenter), text)
            if extra:
                x += fm.horizontalAdvance(text) + self.PAD_X
                painter.setFont(small)
                painter.setPen(QColor(t.accent_hi if value.best else t.muted))
                painter.drawText(QRectF(x, pill.top(), pill.right() - x, pill.height()),
                                 int(Qt.AlignmentFlag.AlignVCenter), extra)
        if self.note:
            sm = QFontMetricsF(small)
            top = max((p.bottom() for p in self._pills), default=0) + 4
            box = QRectF(self._pills[0].left() if self._pills else 0, top,
                         sm.horizontalAdvance(self.note) + 2 * self.PAD_X, sm.height() + 6)
            fill = QColor(t.panel_fill)
            fill.setAlphaF(0.94)
            painter.setPen(QPen(QColor(t.edge), 1))
            painter.setBrush(fill)
            painter.drawRoundedRect(box, 4, 4)
            painter.setFont(small)
            painter.setPen(QColor(t.muted))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), self.note)
        painter.end()

    # closing and the hover tip (the 250 ms check, only while shown)

    def tick(self) -> None:
        now = self.clock()
        if now - self._shown_at >= CLOSE_AFTER_S:
            return self.close_labels("timeout")
        if self.escape():
            return self.close_labels("escape")
        if not self.game_in_front():
            return self.close_labels("focus")
        pos = QPointF(self.cursor_pos())
        if not self._zone.contains(pos):
            if self._away_since is None:
                self._away_since = now
            elif now - self._away_since >= AWAY_S:
                return self.close_labels("mouse")
        else:
            self._away_since = None
        self._hover(pos)

    def _hover(self, pos: QPointF) -> None:
        local = pos - QPointF(self.geometry().topLeft())
        for pill, value in zip(self._pills, self.values):
            if pill.adjusted(-2, -2, 2, 2).contains(local):
                self.tip.show_for(value, self.geometry().topLeft() + pill.topRight().toPoint())
                return
        self.tip.hide()


class _RowTip(QLabel):
    """Why a label has its colour: the row as read and the reasons. Its own small window
    beside the label, shown while the mouse is over it (found by the 250 ms check, as the
    labels let the mouse through), never focus, never a click."""

    def __init__(self, theme):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWordWrap(True)
        self.setMaximumWidth(360)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.set_theme(theme)
        self.hide()

    def set_theme(self, theme) -> None:
        self.setFont(theme.font("small"))
        self.setStyleSheet(f"QLabel {{ background: {theme.panel_fill}; color: {theme.text}; "
                           f"border: 1px solid {theme.edge}; padding: 6px 8px; }}")

    def show_for(self, value: RowValue, at) -> None:
        r = value.reading
        lines = [f"{r.quantity}x {r.name}" + (f" (Level {r.level})" if r.level else "")
                 if r is not None else "Not read"]
        lines += value.hover_lines()
        self.setText("\n".join(lines))
        self.adjustSize()
        self.move(at.x() + 6, at.y())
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

    # the parts the tests replace

    def capture(self):
        if self._capture is not None:
            return self._capture()
        from ..screen.capture import capture_game_left
        c = self.settings.capture
        return capture_game_left(self.is_game, c["width"], c["height"])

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
        if self.labels is not None:
            self.labels.close_labels(why)

    def press(self, reason: str) -> None:
        """A price-check press that copied nothing and read nothing: one picture, read on a
        worker thread. `reason` is the copy's (shown when no panel is found)."""
        from ..screen.capture import CaptureError
        self.close("press")
        self._reason = reason
        if not self.english():   # no picture it couldn't read; one clear line instead
            self._not_installed()
            return
        self.captures += 1
        try:
            frame = self.capture()
        except CaptureError as exc:
            self._no_panel(str(exc))
            return
        catalogue = self.catalogue()
        save_to = (Path(self.app.settings_path).parent / DEBUG_FOLDER
                   if self.app.settings.runeshape_save_crops else None)

        def work(report):
            return read_frame(frame, catalogue, self.settings, self.recognise, save_to)

        self.app._run_job(work, lambda gen, text: None, self._read_done, self._read_failed)

    def _current(self, gen) -> bool:
        return gen == self.app._price_generation

    def _no_panel(self, why: str) -> None:
        """No panel (or no picture): the usual "nothing copied" message, with the one-time
        price key note when it is due (1.0.1.32), and the reason in one more line."""
        from .app import plain_reason
        self.app.price_window_widget().show_problem(
            f"{plain_reason(self._reason)}.\n{why}", self.app.pricing_league(),
            note=self.app.price_key_note())

    def _not_installed(self) -> None:
        from ..screen import ocr
        self.app.price_window_widget().show_problem(ocr.NOT_INSTALLED,
                                                    self.app.pricing_league())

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
        if panel is None:
            self._no_panel(NO_PANEL)
            return
        self.panel = panel
        log.debug("runeshape: %d rows: %s", len(panel.rows),
                  ", ".join(r.reading.name if r.reading else "?" for r in panel.rows))
        if self.app.price_window is not None:
            self.app.price_window.close_window()   # this press has no item to show
        placement = place(panel, self.settings.layout, frame.left, frame.top)
        values = [unpriced(row) for row in panel.rows]
        labels = self.labels_window()
        needs_price = any(r.reading is not None and r.reading.kind == EXCHANGE
                          for r in panel.rows)
        labels.show_rows(placement, values, "Getting exchange prices…" if needs_price else "")
        if needs_price:
            self._start_prices(panel)

    def labels_window(self) -> RuneshapeLabels:
        if self.labels is None:
            backend = self.app._backend() if hasattr(self.app, "_backend") else None
            escape = getattr(backend, "escape_pressed", None)
            self.labels = RuneshapeLabels(self.app.settings.theme_ingame, escape=escape,
                                          game_in_front=self._game_in_front)
        else:
            self.labels.set_theme(self.app.settings.theme_ingame)
        return self.labels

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
            latest, _ = cache.table(league, CX_TABLE,
                                    on_wait=lambda s: report(f"Waiting for the exchange host: "
                                                             f"{math.ceil(s)} s…"))
            return latest, price_rows(panel, cache, ids, league, latest, progress)

        app._run_job(work, self._prices_progress, self._prices_done, self._prices_failed)

    def _prices_progress(self, gen, text: str) -> None:
        if self._current(gen) and self.labels is not None:
            self.labels.set_note(text)

    def _prices_done(self, gen, payload) -> None:
        if not self._current(gen) or self.labels is None or self.panel is None:
            return
        latest, quotes = payload
        cache = self.app.price_cache()
        rules = Rules.from_settings(self.settings.confidence, cache.config)
        values = []
        for i, row in enumerate(self.panel.rows):
            if i in quotes:
                values.append(priced(row, quotes[i], latest, cache.config, rules))
            else:
                values.append(unpriced(row))
                if values[-1].text == "…":
                    values[-1].text = "no price"
                    values[-1].reasons.insert(0, "Its exchange id isn't known yet.")
        finish(values, latest, cache.config)   # one unit for the whole panel
        mark_best(values)
        self.labels.set_values(values)

    def _prices_failed(self, gen, exc) -> None:
        if not self._current(gen) or self.labels is None or self.panel is None:
            return
        why = self.app._problem_text(exc) if hasattr(self.app, "_problem_text") else str(exc)
        values = []
        for row in self.panel.rows:
            v = unpriced(row)
            if v.text == "…":
                v.text = "no price"
                v.reasons.insert(0, f"No exchange price: {why}")
            values.append(v)
        self.labels.set_values(values, "No exchange prices: hover a label for why.")


def read_frame(frame, catalogue: Catalogue, settings: Settings, recognise,
               save_to: Path | None = None):
    """On the worker thread: read the picture, find the panel (reading it again enlarged
    when the text is small and nothing was found), save the panel's crop when asked.
    Returns (frame, panel or None)."""
    lines = recognise(frame.bgra, frame.width, frame.height, 1.0)
    panel = find_panel(lines, catalogue)
    heights = sorted(l.h for l in lines if l.text.strip())
    small = heights and heights[len(heights) // 2] < settings.capture["small_text_px"]
    if panel is None and small:
        from PySide6.QtCore import Qt as _Qt
        image = _image(frame)
        factor = float(settings.capture["upscale"])
        big = image.scaled(int(frame.width * factor), int(frame.height * factor),
                           _Qt.AspectRatioMode.IgnoreAspectRatio,
                           _Qt.TransformationMode.SmoothTransformation)
        data = bytes(big.constBits())[: big.width() * big.height() * 4]
        panel = find_panel(recognise(data, big.width(), big.height(), factor), catalogue)
    if panel is not None and save_to is not None:
        try:
            save_crop(frame, panel, settings.layout, save_to)
        except OSError as exc:
            log.warning("runeshape: the panel picture wasn't saved (%s)", exc)
    return frame, panel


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


def price_rows(panel: Panel, cache, ids, league: str, latest, progress=None) -> dict:
    """On the worker thread: {row index: [Quote, ...]} for each exchange row. A row with its
    item known: that item's price (the last full hour, else the look-back, as a price
    check); a levelled row without its level: every level that traded in the latest hour.
    A row whose exchange id isn't known is left out."""
    from ..pricing.prices import PriceResult
    out: dict[int, list[Quote]] = {}
    for i, row in enumerate(panel.rows):
        r = row.reading
        if r is None or r.kind != EXCHANGE:
            continue
        if r.exchange_name is not None:
            match = ids.match(r.exchange_name)
            if match is None or not match.id:
                continue
            result = cache.exchange_price(match.id, league, on_progress=progress)
            quote = Quote.from_result(result, latest, match.verified) if result else None
            out[i] = [quote] if quote is not None else []
            continue
        quotes = []
        age = max(0.0, cache.clock() - latest.fetched_at)
        for name in r.level_names():
            match = ids.match(name)
            price = latest.by_id.get(match.id) if match else None
            if price is not None:
                q = Quote.from_result(PriceResult(price, latest, age, False), latest,
                                      match.verified)
                if q is not None:
                    quotes.append(q)
        out[i] = quotes
    return out
