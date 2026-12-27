"""Prices over the Ritual "Favours" window (docs/ritual-prices.md): a tag on each item and a
small list, the dearest first.

It has no key and no picture of its own: the Runeshape check (runeshape.py) hands it the one
picture of its press, only with Settings → Hotkeys → "Read the Ritual window" on (off by
default). The overlay is the Runeshape labels' (`RuneshapeLabels`): the same colours,
currencies, time limit and closing rules; it never takes focus and every click goes through
to the game.

When a price has to be downloaded first (the exchange's last hour, or poe.ninja's prices of
uniques, over an hour old), a small pop-up beside the window says so, for WAIT_MS at most;
then the prices come in its place: the new ones, or the saved ones with their age and why.
What is shown then never changes. The download itself goes on (`Updater`: one at a time),
also when the pop-up was closed, and is saved for the next press.
"""
import logging
import math
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen

from ..item_grid.fingerprints import Library
from ..item_grid.grid import Grid, expected_square, find_grid
from ..item_grid.tiles import AT_1080, MARKER, Marks, Reader
from ..ritual import values as rv
from ..ritual.estimates import Estimates
from ..ritual.item_data import ItemData
from ..ritual.unique_prices import FRESH_S, UniquePrices, UpdateFailed, transport
from ..runeshape.value import Rules
from . import themes
from .runeshape import (DEBUG_KEEP, RuneshapeLabels, _draw, _width, price_rows, screen_at,
                        to_logical)

log = logging.getLogger("windhover.ritual")

COLUMNS, ROWS = 12, 10
WIDTH_OF_HEIGHT = 0.9
"""At 16:9 and narrower the window's grid ends at 0.87 of the game's height from the left (the
game draws it by height)."""
INVENTORY = 0.616
"""The inventory's width on the right, of the game's height: the Favours window is left of it."""
PRICES_FOLDER = "ritual_prices"
MOST_ROWS = 18
WAIT_MS = 5000
"""The longest the pop-up waits for new prices."""
FEW_KNOWN = 4
"""This many items or more not recognised, and more than were: one line instead of the "?"s."""
NEW_ITEM = "New item? Settings: Update item data"


def picture_width(width: int, height: int) -> int:
    """How much of the game's picture is needed: on wide screens the window's place isn't
    known for sure, so everything left of the inventory."""
    reach = WIDTH_OF_HEIGHT * height
    return min(width, int(max(reach, width - INVENTORY * height) if width > 1.8 * height
                          else reach))


@dataclass(frozen=True)
class Reading:
    """The Favours window as read from one picture."""
    grid: Grid
    items: list


class Files:
    """The fingerprints and marks, loaded on the first picture (on the worker thread)."""

    def __init__(self, data: ItemData | None = None, marks: Path | None = None):
        self.data = data or ItemData()
        self._marks_path = marks or self.data.shipped.with_name("item_marks.json")
        self._marks: Marks | None = None

    def get(self) -> tuple[Library, Marks]:
        if self._marks is None:
            self._marks = Marks.load(self._marks_path)
        return self.data.library(), self._marks


def read_ritual(frame, files: Files, save_to: Path | None = None) -> Reading | None:
    """On the worker thread: the Favours window's items, None when it isn't in the picture."""
    image = QImage(frame.bgra, frame.width, frame.height, frame.width * 4,
                   QImage.Format.Format_RGB32)
    grid = find_grid(image, COLUMNS, ROWS, expected_square(frame.window[3]))
    if grid is None:
        return None
    library, marks = files.get()
    try:
        items = Reader(frame.bgra, frame.width, frame.height, grid, library, marks).items()
    finally:
        for p in library.prints:      # tens of MB otherwise, for as long as the app runs
            p.forget()
    if save_to is not None:
        try:
            save_grid(image, grid, save_to)
        except OSError as exc:
            log.warning("ritual: the picture wasn't saved (%s)", exc)
    return Reading(grid, items)


def save_grid(image: QImage, grid: Grid, folder: Path) -> Path:
    """"Save panel pictures": only the grid, into userdata/ocr_debug/, the last DEBUG_KEEP."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"ritual-{datetime.now():%Y%m%d-%H%M%S-%f}.png"
    edge = 6
    crop = image.copy(max(0, int(grid.x) - edge), max(0, int(grid.y) - edge),
                      int(grid.cols * grid.square) + 2 * edge,
                      int(grid.rows * grid.square) + 2 * edge)
    if not crop.save(str(path), "PNG"):
        raise OSError(f"can't write {path}")
    for old in sorted(folder.glob("ritual-*.png"))[:-DEBUG_KEEP]:
        old.unlink(missing_ok=True)
    return path


@dataclass(frozen=True)
class GridPlace:
    """Where the grid and its items are, in Qt's logical coordinates."""
    grid: QRectF
    boxes: tuple[QRectF, ...]
    square: float
    screen: QRectF | None = None


def place(reading: Reading, left: float, top: float, mapper=to_logical,
          screen: QRectF | None = None) -> GridPlace:
    """From the picture whose top left pixel is at (left, top) on the screen."""
    def box(x, y, w, h) -> QRectF:
        return QRectF(mapper(left + x, top + y)[0], mapper(left + x + w, top + y + h)[0])
    g = reading.grid
    whole = box(g.x, g.y, g.cols * g.square, g.rows * g.square)
    return GridPlace(whole, tuple(box(*i.box) for i in reading.items),
                     whole.width() / g.cols, screen)


class RitualLabels(RuneshapeLabels):
    """The tags and the list, or the pop-up. Colours, fonts and closing are the Runeshape
    labels'. A price in divine is written dark on its colour, everything else in its colour on
    the dark plate, so 3.8 div and 3.8 c can't be mixed up in any theme."""
    TAG, INSET, LIST_GAP, LIST_WIDTH, ROW = 17, 1.5, 46, 268, 21
    """At 1080p: a tag's height and its distance from the item's edge; the list's distance
    from the grid (just past the window's frame), its widest, a row's height."""
    FAINT = 0.72
    """A price under 1 exalted: this much of its colour, more where the theme needs it to
    stay readable on the plate."""
    READABLE = 4.5

    def __init__(self, theme_key: str, **parts):
        super().__init__(theme_key, **parts)
        self.shown: list[rv.Priced] = []
        self.updating: tuple[str, int, int] | None = None
        """The pop-up instead of prices: (its text, done, total)."""
        self._tags: list[tuple[QRectF, tuple[str, ...]]] = []
        self._list = QRectF()
        self._rows: list[tuple[QRectF, rv.Line | None, str, str]] = []
        self._notes: list[tuple[QRectF, str]] = []

    # model

    def show_items(self, placement: GridPlace, items: list[rv.Priced], note: str = "") -> None:
        self.shown, self.updating = items, None
        self.show_rows(placement, [p.value for p in items], note)

    def show_update(self, placement: GridPlace, text: str, done: int = 0, total: int = 0
                    ) -> None:
        """The pop-up beside the window; it closes as the prices do."""
        first = self.updating is None or not self.isVisible()
        self.shown, self.updating = [], (text, done, total)
        if first:
            self.show_rows(placement, [])
            # never closed by a short time limit just before its prices come
            self._deadline = max(self._deadline, self.clock() + WAIT_MS / 1000 + 2)
        else:
            self._layout()
            self.update()

    # geometry

    def _scale(self) -> float:
        return max(0.75, min(2.0, self.placement.square / AT_1080))

    def _tag_font(self) -> QFont:
        font = self._font("small")
        font.setPixelSize(max(10, round(12 * self._scale())))
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _tag_texts(self, p: rv.Priced) -> list[str]:
        """The tag's words, then shorter ones for less room."""
        if p.known and p.value.low is None:
            return ["–"]                       # its name and "no price" are in the list
        text = p.value.text
        out = [text]
        value = p.value
        if value.high is not None and value.low is not None and value.high > value.low:
            low, _, high = text.partition("–")
            low, high = low.strip(), high.strip()
            if "<1" in low:                    # "<1–3 ex"
                out.append(f"≤{high}")
            elif high:                         # its low end and "+"
                out.append(f"{low}{'' if ' ' in low else ' ' + text.rsplit(' ', 1)[-1]}+")
        out.append(out[-1].replace(" ", ""))
        return out

    def _tag(self, box: QRectF, p: rv.Priced, font: QFont) -> tuple[QRectF, tuple[str, ...]]:
        """At the item's bottom left, clear of the deferral marker and the stack number."""
        s, pad = self._scale(), 4 * self._scale()
        height, inset, marker = self.TAG * s, self.INSET * s, MARKER * s
        room, bottom = box.width() - 2 * inset, box.bottom() - inset
        beside = room - marker if p.item.deferred else room     # left of its marker
        texts = self._tag_texts(p)
        if p.each:
            two = next((t for t in texts if _width(font, t) + 2 * pad <= beside), None)
            if two is not None and _width(font, "each") + pad <= beside:
                width = min(beside, max(_width(font, two), _width(font, "each")) + 2 * pad)
                return QRectF(box.left() + inset, bottom - 1.65 * height, width,
                              1.65 * height), (two, "each")
            texts = [f"{t} ea." for t in texts]
        text = next((t for t in texts if _width(font, t) + 2 * pad <= room), texts[-1])
        width = min(room, _width(font, text) + 2 * pad)
        if width > beside:                                      # above its marker
            height, bottom = min(height, 14.5 * s), box.bottom() - marker
        return QRectF(box.left() + inset, bottom - height, width, height), (text,)

    def _unread(self) -> int:
        """The items not recognised, when they are most of them (else 0)."""
        unknown = sum(not p.known for p in self.shown)
        return unknown if unknown >= FEW_KNOWN and 2 * unknown > len(self.shown) else 0

    def _layout(self) -> None:
        p, s = self.placement, self._scale()
        font, unread = self._tag_font(), self._unread()
        self._tags = [self._tag(box, i, font) for box, i in zip(p.boxes, self.shown)]
        if self.updating is not None:
            self._place_update(p, s)
        else:
            self._place_list(p, s)
        area = QRectF(self._list)
        for (tag, _), item in zip(self._tags, self.shown):
            if item.known or not unread:
                area = area.united(tag)
        geometry = area.adjusted(-2, -2, 2, 2).toAlignedRect()
        self.setGeometry(geometry)
        by = -QPointF(geometry.topLeft())
        self._tags = [(t.translated(by), x) for t, x in self._tags]
        self._list.translate(by)
        self._rows = [(r.translated(by), *rest) for r, *rest in self._rows]
        self._notes = [(r.translated(by), x) for r, x in self._notes]

    def _beside(self, p: GridPlace, s: float) -> tuple[float, float]:
        """(where the list starts, the room there): just past the window's frame, or, on a
        narrow screen, over the grid's empty right side."""
        x = p.grid.right() + self.LIST_GAP * s
        room = p.screen.right() - x - 4 if p.screen is not None else math.inf
        if room < 150 * s:
            return p.grid.right() - self.LIST_WIDTH * s, self.LIST_WIDTH * s
        return x, room

    def _place_update(self, p: GridPlace, s: float) -> None:
        x, room = self._beside(p, s)
        font, pad = self._font("small"), 10 * s
        text, height = self.updating[0], self.ROW * s
        width = min(max(200 * s, _width(font, self._update_text(True)) + 2 * pad), room)
        self._rows = []
        self._notes = [(QRectF(x + pad, p.grid.top() + 5 * s, width - 2 * pad, height), text)]
        self._list = QRectF(x, p.grid.top(), width, height + 18 * s)

    def _update_text(self, widest: bool = False) -> str:
        text, done, total = self.updating
        return f"{text} {total if widest else done} of {total}" if total else text

    def _place_list(self, p: GridPlace, s: float) -> None:
        lines = rv.lines(self.shown)
        unknown, unread = sum(not i.known for i in self.shown), self._unread()
        rows = [(line, line.title, line.price) for line in lines[:MOST_ROWS]]
        if len(lines) > MOST_ROWS:
            rows.append((None, f"{len(lines) - MOST_ROWS} more, on the items", ""))
        notes = []
        if unread:
            notes.append(f"{unread} of {len(self.shown)} items weren't recognised. This game "
                         "resolution may not be read well yet.")
        elif unknown:
            rows.append((None, f"{unknown} not recognised", rv.UNKNOWN))
            notes.append(NEW_ITEM)
        notes += self.note.split("\n") if self.note else []
        pad, height = 10 * s, self.ROW * s
        x, room = self._beside(p, s)
        body, figure = self._font("small"), self._font("figure")
        need = max((_width(body, t) + _width(figure, v) + 14 * s for _, t, v in rows),
                   default=120 * s)
        width = min(max(170 * s, need + 2 * pad), self.LIST_WIDTH * s, room)
        y = top = p.grid.top() + 6 * s
        self._rows = []
        for line, text, value in rows:
            self._rows.append((QRectF(x, y, width, height), line, text, value))
            y += height
        self._notes = []
        metrics = QFontMetricsF(body)
        y += 3 * s if notes and rows else 0
        for note in notes:
            for part in _wrapped(metrics, note, width - 2 * pad):
                self._notes.append((QRectF(x + pad, y, width - 2 * pad, metrics.height()), part))
                y += metrics.height()
        self._list = QRectF(x, top - 6 * s, width, y - top + 12 * s)

    # painting

    def price_colour(self, p: rv.Priced) -> QColor:
        """The colour that says how sure it is, fainter under 1 exalted."""
        colour = QColor(self.colour_of(p.value))
        if not p.small:
            return colour
        back = QColor(self.theme.panel_fill)
        for percent in range(round(100 * self.FAINT), 100, 4):
            faint = QColor(*(round((a * percent + b * (100 - percent)) / 100) for a, b in zip(
                colour.getRgb()[:3], back.getRgb()[:3])))
            if themes.contrast(faint.name(), back.name()) >= self.READABLE:
                return faint
        return colour

    def _on(self, painter: QPainter, p: rv.Priced, pill: QRectF, radius: float) -> QColor:
        """The colour to write its price in; a divine price's pill is painted first."""
        colour = self.price_colour(p)
        if not p.divine:
            return colour
        path = QPainterPath()
        path.addRoundedRect(pill, radius, radius)
        painter.fillPath(path, colour)
        return QColor(self.theme.panel_fill)

    def paintEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.placement is None:
            return
        t, s = self.theme, self._scale()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font, unread, centre = self._tag_font(), self._unread(), Qt.AlignmentFlag.AlignHCenter
        for (tag, texts), item in zip(self._tags, self.shown):
            if unread and not item.known:
                continue
            path = QPainterPath()
            path.addRoundedRect(tag, 3 * s, 3 * s)
            best = item.value.best
            self._paint_plate(painter, path, t.ring_colour or t.accent if best else t.edge,
                              1.4 if best else 1)
            gap = (2 if best else 1) * s
            colour = self._on(painter, item, tag.adjusted(gap, gap, -gap, -gap), 2 * s)
            height = tag.height() / len(texts)
            for i, text in enumerate(texts):
                part = QRectF(tag.left(), tag.top() + i * height, tag.width(), height)
                _draw(painter, font, colour, text, part, centre)
        path = QPainterPath()
        path.addRoundedRect(self._list, 4, 4)
        self._paint_plate(painter, path, t.edge, 1)
        if self.updating is not None:
            self._paint_update(painter)
        else:
            self._paint_list(painter)
        painter.end()

    def _paint_list(self, painter: QPainter) -> None:
        t, s = self.theme, self._scale()
        body, figure = self._font("small"), self._font("figure")
        pad = 10 * s
        for box, line, text, price in self._rows:
            p = line.priced if line is not None else None
            if p is not None and p.value.best:
                frame = QPainterPath()
                frame.addRoundedRect(box.adjusted(3 * s, 1, -3 * s, -1), 3, 3)
                painter.setPen(QPen(QColor(t.ring_colour or t.accent), 1.2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(frame)
            inner = box.adjusted(pad, 0, -pad, 0)
            taken = _width(figure, price)
            pill = QRectF(inner.right() - taken - 4 * s, box.top() + 3.5 * s, taken + 8 * s,
                          box.height() - 7 * s)
            colour = self._on(painter, p, pill, 2.5 * s) if p is not None else t.muted
            _draw(painter, figure, colour, price, inner, Qt.AlignmentFlag.AlignRight)
            name = QFontMetricsF(body).elidedText(text, Qt.TextElideMode.ElideRight,
                                                  inner.width() - taken - 10 * s)
            faded = p is None or line.greyed or p.value.low is None
            _draw(painter, body, t.muted if faded else t.text, name, inner)
        for box, text in self._notes:
            _draw(painter, body, t.muted, text, box)

    def _paint_update(self, painter: QPainter) -> None:
        t, s = self.theme, self._scale()
        (box, _), = self._notes
        _draw(painter, self._font("small"), t.text, self._update_text(), box)
        _, done, total = self.updating
        track = QRectF(box.left(), box.bottom() + 2 * s, box.width(), 3 * s)
        painter.fillRect(track, QColor(t.edge))
        part = done / total if total else 0.0
        painter.fillRect(QRectF(track.left(), track.top(), track.width() * part, track.height()),
                         QColor(t.accent_hi))

    # the hover text: on the list only (over an item the game shows its own)

    def _hover(self, pos: QPointF) -> None:
        origin = QPointF(self.geometry().topLeft())
        for box, line, _, _ in self._rows:
            if line is not None and box.contains(pos - origin):
                item, value = line.priced.item, line.priced.value
                lines = [" / ".join(item.names)]
                if line.greyed:
                    lines.append("You can't afford it right now.")
                if item.deferred:
                    lines.append("Deferred.")
                if value.each_text:
                    lines.append(value.each_text)
                self.tip.show_lines(lines + value.hover_lines(), box.translated(origin),
                                    self.placement.screen)
                return
        self.tip.hide()


def _wrapped(metrics: QFontMetricsF, text: str, width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        longer = f"{line} {word}".strip()
        if line and metrics.horizontalAdvance(longer) > width:
            lines.append(line)
            line = word
        else:
            line = longer
    return [*lines, line] if line else lines


class Updater(QObject):
    """The one download of prices for the Ritual window: the exchange's last full hour, then
    poe.ninja's lists, one request at a time. Started only by a press that found the window
    and needs them; it finishes and saves also when nobody waits any more."""
    progress = Signal(int, int)
    ended = Signal()

    def __init__(self, app, prices: UniquePrices):
        super().__init__()
        self.app, self.prices = app, prices
        self.running = False
        self.league = ""
        self.exchange = self.uniques = False
        """What it asks for."""
        self.done = (0, 0)
        self.problem = ""
        """Why poe.ninja's prices didn't come, the last time."""
        self.no_exchange = ""
        """Why the exchange's hour didn't come, the last time."""

    def start(self, league: str, cache, exchange: bool, uniques: bool) -> None:
        if self.running or not (exchange or uniques):
            return
        from .price_job import PriceJob
        steps = int(exchange) + (len(self.prices.old(league)) if uniques else 0)

        def work(report):
            from ..pricing.prices import CX_TABLE, PriceError
            report(f"0 {steps}")
            if exchange:
                try:
                    if cache.table(league, CX_TABLE)[1]:       # it failed: an older hour
                        self.no_exchange = "the latest hour couldn't be loaded"
                except PriceError as exc:   # this press asks for nothing more of it
                    self.no_exchange = str(exc).removeprefix("currency-exchange: ")
            if uniques:
                self.prices.update(league, lambda done, total: report(
                    f"{done + int(exchange)} {steps}"))

        self.running, self.league = True, league
        self.exchange, self.uniques = exchange, uniques
        self.done, self.problem, self.no_exchange = (0, steps), "", ""
        job = PriceJob(work, 0)
        queued = Qt.ConnectionType.QueuedConnection
        job.progress.connect(self._progress, queued)
        job.failed.connect(self._failed, queued)
        if not self.app.threads.start(job, self._ended):
            self.running = False

    def asked(self) -> str:
        """Who is being waited for."""
        at_exchange = not self.uniques or (self.exchange and not self.done[0])
        return self.prices.source.name if self.running and not at_exchange else "the exchange"

    def _progress(self, text: str) -> None:
        self.done = tuple(map(int, text.split()))
        self.progress.emit(*self.done)

    def _failed(self, exc) -> None:
        self.problem = str(exc) if isinstance(exc, UpdateFailed) else (
            f"they couldn't be saved ({exc})" if isinstance(exc, OSError) else str(exc))
        log.warning("ritual: the prices of uniques weren't updated: %s", self.problem)

    def _ended(self, _job) -> None:
        self.running = False
        self.ended.emit()


class RitualPrices(QObject):
    """The Favours window's part of a press, for `RuneshapeCheck` (which owns the picture,
    the area check and the closing)."""

    def __init__(self, check, files: Files | None = None, prices: UniquePrices | None = None):
        super().__init__()
        self.check, self.app = check, check.app
        self.files = files or Files(self.app.item_data())
        self.prices = prices or UniquePrices(self.folder / PRICES_FOLDER, transport())
        self.updater = Updater(self.app, self.prices)
        self.updater.progress.connect(lambda *_: self._show_update())
        self.updater.ended.connect(self._updated)
        self.labels: RitualLabels | None = None
        self.reading: Reading | None = None
        self.placed: GridPlace | None = None
        self._press: object | None = None
        """The press whose prices are still to come; None once they are shown."""
        self._waits = False
        """Its pop-up is up and the updater runs."""
        self._joined = False
        """The updater already ran for an earlier press, perhaps for something else."""
        self._popup = False
        """Its pop-up was shown (closed since: nothing comes after it)."""
        self.timer = QTimer(self, singleShot=True, interval=WAIT_MS)
        self.timer.timeout.connect(self._late)

    @property
    def folder(self) -> Path:
        return Path(self.app.settings_path).parent

    # one press

    def show(self, frame, reading: Reading) -> None:
        placed = place(reading, frame.left, frame.top)
        self.placed = replace(placed, screen=screen_at(placed.grid.center().x(),
                                                       placed.grid.center().y()))
        self.reading = reading
        self.labels = self.check.make_labels(self.labels, RitualLabels)
        self._gen = self.app._price_generation
        known = [i for i in reading.items if i.names]
        if not known:
            self._press = None
            self.labels.show_items(self.placed, rv.pending(reading.items),
                                   "" if reading.items else "No items offered.")
            return
        self._press, self._popup = object(), False
        self.timer.start()
        self._joined = self.updater.running
        self._fetch()
        if self._waits:
            self._show_update()
        else:
            self._price()

    def _fetch(self) -> None:
        """Starts what this press needs, or waits for the download that runs already."""
        league, cache = self.app.pricing_league(), self.app.price_cache()
        uniques = any(rv.is_unique(i) for i in self.reading.items)
        if league and not self.app.league_problem() and not self.updater.running:
            self.updater.start(league, cache, cache.needs_download(league),
                               uniques and self.prices.due(league))
        self._waits = self.updater.running

    def forget(self) -> None:
        """The prices were closed: none come afterwards (a running download goes on)."""
        self._press = None
        self.timer.stop()

    def _alive(self) -> bool:
        """Prices are still wanted for the last press."""
        if self._press is None or self._gen != self.app._price_generation or (
                self._popup and not self.labels.isVisible()):
            self.forget()
            return False
        return True

    def _show_update(self, text: str = "") -> None:
        if not self._alive() or not (self._waits or text):
            return
        self._popup = True
        done, total = (0, 0) if text else self.updater.done
        self.labels.show_update(self.placed, text or (
            "Updating unique prices…" if self.updater.uniques else "Updating prices…"),
            done, total)

    def _updated(self) -> None:
        if not self._waits:
            return
        self._waits = False
        if not self._alive():
            return
        if self._joined:       # an earlier press's: it may have been for less, or another league
            self._joined = False
            self._fetch()
            if self._waits:
                self._show_update()
                return
        same = self.updater.league == self.app.pricing_league()
        self._price(offline=self.updater.no_exchange if same else "")

    def _late(self) -> None:
        """WAIT_MS are over: what is saved, with why."""
        if self._alive():
            self._waits = False
            self._price(late=f"{self.updater.asked()} took longer than {WAIT_MS // 1000} s")

    def _price(self, late: str = "", offline: str = "") -> None:
        """`late`, `offline`: why this press asks the exchange for nothing (more)."""
        app, items = self.app, self.reading.items
        self._press = press = object()       # an earlier job's answer isn't used
        league, problem = app.pricing_league(), app.league_problem()
        cache, ids = app.price_cache(), app.exchange_ids()
        rules = Rules.from_settings(self.check.settings.confidence, cache.config)
        estimates = self.prices.load(league)
        why = ""
        if any(rv.is_unique(i) for i in items) and league and not problem:
            why = self._why_old(league, late)
        now = self.prices.clock()

        def work(report):
            return load_prices(items, cache, ids, league, estimates, rules, now, report,
                               problem, why, saved_only=late or offline)

        app._run_job(work, lambda gen, text: press is self._press and self._show_update(text),
                     lambda gen, result: self._done(press, result),
                     lambda gen, exc: self._failed(press, exc))

    def _why_old(self, league: str, late: str) -> str:
        """One short line when the prices of uniques couldn't be made new."""
        if not self.prices.old(league):
            return ""
        source, (left, why) = self.prices.source.name, self.prices.wait()
        if left:
            return f"{source}: {why}. Asked again in {max(1, round(left / 60))} min."
        if late.startswith(source):
            return f"{late}: saved for the next press."
        return f"{source}: {self.updater.problem}." if self.updater.problem else ""

    def _done(self, press, result: rv.Shown) -> None:
        if press is self._press and self._alive():
            self._finish(result.items, result.note)

    def _finish(self, items, note: str) -> None:
        self._press = None
        self.timer.stop()
        if self.check._area_changed() or not self.check._game_in_front():
            self.labels.close_labels("focus")
            return
        self.labels.show_items(self.placed, items, note)

    def _failed(self, press, exc) -> None:
        if press is not self._press or not self._alive():
            return
        why = self.app._problem_text(exc) if hasattr(self.app, "_problem_text") else str(exc)
        items = rv.pending(self.reading.items)
        for p in items:
            if p.known:
                p.value.text, p.value.reasons = "no price", [why]
        self._finish(items, f"No prices: {why}")


def load_prices(items: list, cache, ids, league: str | None, estimates: Estimates | None,
                rules: Rules, now: float, report=lambda text: None, problem: str = "",
                why: str = "", saved_only: str = "") -> rv.Shown:
    """On the worker thread: every item's price. Without the exchange the estimates are still
    shown, with their own rates. `why`: a line about the prices of uniques. `saved_only`: why
    nothing may be downloaded any more."""
    from ..pricing.prices import CX_TABLE, PriceError
    notes, quotes, problems, table = [], {}, {}, None
    others = any(i.names and not rv.is_unique(i) for i in items)
    try:
        if problem or not league:
            raise PriceError(problem or "No league chosen: set the league in Settings.")
        if saved_only:
            hours = [t for t in (cache.cached_table(league), *cache.saved_hours(league)) if t]
            if not hours:
                raise PriceError(saved_only)
            table, stale = hours[0], False
            if cache.needs_download(league) and others:
                notes.append(f"Saved exchange prices: {saved_only}.")
        else:
            table, stale = cache.table(league, CX_TABLE, on_wait=lambda s: report(
                f"Waiting for the exchange host: {math.ceil(s)} s…"))
        quotes, problems = price_rows(
            rv.wanted(items), cache, ids, league, table, stale,
            lambda done, total: report("Looking through earlier hours…"), offline=saved_only)
    except PriceError as exc:
        table = rv.table_from(estimates)
        if others or problem or not league:
            notes.append(f"No exchange prices: {exc}")
        problems = {i: exc for i, item in enumerate(items) if item.names}
    priced = rv.price(items, quotes, problems, table, cache.config, rules, estimates, now)
    if any(p.estimate for p in priced):
        if estimates is None:
            notes.append("No prices of uniques saved for this league yet.")
        else:
            notes.append(f"~ estimate, ignores rolls. Unique prices: {estimates.source}"
                         f"{_age(now - estimates.made)}.")
        if why:
            notes.append(why)
    return rv.Shown(priced, "\n".join(notes))


def _age(seconds: float) -> str:
    """", 5 h old" once they are older than what is asked for anew."""
    hours = seconds / 3600
    if seconds < FRESH_S + 60:
        return ""
    return f", {hours:.0f} h old" if hours < 48 else f", {hours / 24:.0f} days old"
