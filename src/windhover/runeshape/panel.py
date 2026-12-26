"""Finding the Runeshape Combinations panel's rows in the lines Windows read from one
picture (docs/remnant-ocr.md "Finding the panel and its rows").

The panel's title is faint decorative lettering that the recogniser can't read reliably,
so the panel is found from its rows instead: the reward texts are right-aligned, so their
right edges line up, and they stand in one column. Every distance is measured in text
heights, so any resolution, game UI scale and DPI work alike.

Two rows that line up are a panel. One readable row alone could be any text on the screen (a
loot label on the ground says "3x Exalted Orb" too), so it counts only when it stands on the
panel's paper strip (1.0.15.42, runeshape/strip.py, looked at in the same picture).
"""
import statistics
from collections.abc import Callable
from dataclasses import dataclass

from .rewards import CLOSE, EXACT, WEAK, Catalogue, Reading


@dataclass(frozen=True)
class OcrLine:
    """One line of text as read, its box in the picture's pixels; `words` (text, x, w) when
    the recogniser gave them."""
    text: str
    x: float
    y: float
    w: float
    h: float
    words: tuple[tuple[str, float, float], ...] = ()

    @property
    def right(self) -> float:
        return self.x + self.w

    def right_of(self, reading: Reading | None) -> float:
        """The right edge of the reward's own text: a stray mark the reading dropped after
        it (a rune icon read as "6") doesn't move the edge."""
        tail = reading.tail_words if reading is not None else 0
        if tail and len(self.words) > tail:
            _, x, w = self.words[-tail - 1]
            return x + w
        return self.right

    @property
    def middle(self) -> float:
        return self.y + self.h / 2


@dataclass(frozen=True)
class Row:
    line: OcrLine
    reading: Reading | None
    """None: a line in the column that matched no reward (shown as "?")."""


@dataclass(frozen=True)
class Panel:
    rows: tuple[Row, ...]
    right: float
    """The rows' shared right edge, in the picture's pixels."""
    text_height: float

    @property
    def top(self) -> float:
        return min(r.line.y for r in self.rows)

    @property
    def bottom(self) -> float:
        return max(r.line.y + r.line.h for r in self.rows)

    def box(self, layout: dict) -> tuple[float, float, float, float]:
        """(left, top, right, bottom) of the rows on the parchment, in the picture's pixels."""
        h = self.text_height
        return (self.right - layout["row_width"] * h, self.top - h, self.right + h,
                self.bottom + h)


def find_panel(lines: list[OcrLine], catalogue: Catalogue,
               on_strip: Callable[[float, float, float], bool] | None = None) -> Panel | None:
    """The panel's rows, top to bottom, or None when the lines don't form one. on_strip
    (right edge, middle, text height) says whether a line stands on the panel's paper; with
    it a panel of one row, or with one readable row, is found too."""
    read = [(line, catalogue.read(line.text)) for line in lines if line.text.strip()]
    panel = _column_panel(read, catalogue.settings.layout)
    if panel is None and on_strip is not None:
        panel = _strip_panel(read, catalogue.settings.layout, on_strip)
    return panel


def _strip_panel(read, layout: dict, on_strip) -> Panel | None:
    """A panel with fewer than min_rows readable rows: the lines on paper strips that share
    a right edge, at least one of them a known reward; the others are shown as "?"."""
    on_paper = [(line, r) for line, r in read
                if (r is not None or _looks_like_reward_text(line.text))
                and line.h > 0 and on_strip(line.right_of(r), line.middle, line.h)]
    known = [(line, r) for line, r in on_paper if r is not None]
    if not known:
        return None
    line, reading = known[0]
    h, edge = line.h, line.right_of(reading)
    rows = _longest_run([(l, r) for l, r in on_paper
                         if abs(l.right_of(r) - edge) <= layout["edge_tolerance"] * h],
                        h, layout, keep=line)
    return Panel(tuple(Row(l, r) for l, r in rows), edge, h)


def merged(first: Panel | None, second: Panel | None) -> Panel | None:
    """Two readings of one picture (1.0.15.42): each row as the one that read it better has
    it, and the rows only one of them found."""
    if first is None or second is None:
        return first or second
    h = first.text_height
    if abs(first.right - second.right) > 2 * h:   # not the same column: the longer one
        return max(first, second, key=lambda p: len(p.rows))
    rows = list(first.rows)
    for row in second.rows:
        same = next((i for i, r in enumerate(rows)
                     if abs(r.line.middle - row.line.middle) <= h), None)
        if same is None:
            rows.append(row)
        elif _sureness(row.reading) > _sureness(rows[same].reading):
            rows[same] = row
    return Panel(tuple(sorted(rows, key=lambda r: r.line.middle)), first.right, h)


def _sureness(reading: Reading | None) -> tuple:
    if reading is None:
        return (0,)
    return (1, {WEAK: 0, CLOSE: 1, EXACT: 2}[reading.match], not reading.quantity_unsure,
            not reading.level_missing, not reading.level_fixed)


def _column_panel(read, layout: dict) -> Panel | None:
    """At least min_rows rewards in one column."""
    matched = [(line, r) for line, r in read if r is not None]
    if len(matched) < layout["min_rows"]:
        return None
    h = statistics.median(line.h for line, _ in matched)
    if h <= 0:
        return None
    tolerance = layout["edge_tolerance"] * h
    best: list[tuple[OcrLine, Reading]] = []
    for line, reading in matched:   # the largest group of matches sharing a right edge
        edge = line.right_of(reading)
        group = [(l, r) for l, r in matched if abs(l.right_of(r) - edge) <= tolerance]
        column = _longest_run(group, h, layout)
        if len(column) > len(best):
            best = column
    if len(best) < layout["min_rows"]:
        return None
    edge = statistics.median(line.right_of(r) for line, r in best)
    top, bottom = best[0][0].middle, best[-1][0].middle
    rows = {id(line): Row(line, r) for line, r in best}
    column = [(line, r) for line, r in read   # other lines in the same column
              if id(line) not in rows and abs(line.right_of(r) - edge) <= tolerance
              and 0.6 * h <= line.h <= 1.6 * h
              and (r is not None or _looks_like_reward_text(line.text))]
    for line, r in column:   # unread lines between the rows: shown as "?"
        if r is None and top - h <= line.middle <= bottom + h:
            rows[id(line)] = Row(line, None)
    # 1.0.1.50: rows above the first or below the last match too (the maintainer's panel of
    # 2026-12-16 lost four "Skill: <gem>" rows under its last match), while each keeps the
    # rows' spacing from the one before, so every reward row gets a label
    below = sorted((c for c in column if c[0].middle > bottom + h), key=lambda c: c[0].middle)
    above = sorted((c for c in column if c[0].middle < top - h), key=lambda c: -c[0].middle)
    for side, start in ((below, bottom), (above, top)):
        last = start
        for line, r in side:
            step = abs(line.middle - last) / h
            if step < layout["step_min"]:
                continue   # the same row read twice
            if step > layout["step_max"]:
                break
            rows[id(line)] = Row(line, r)
            last = line.middle
    ordered = sorted(rows.values(), key=lambda row: row.line.y)
    return Panel(tuple(ordered), edge, h)


def _longest_run(group, h: float, layout: dict, keep: OcrLine | None = None):
    """The longest run of lines, top to bottom, whose neighbours are step_min to step_max
    text heights apart (one column of rows); keep: the run that holds this line."""
    def key(run):
        return (keep is None or any(line is keep for line, _ in run), len(run))

    group = sorted(group, key=lambda item: item[0].middle)
    best, run = [], []
    for item in group:
        if run:
            step = (item[0].middle - run[-1][0].middle) / h
            if step < layout["step_min"]:
                continue   # the same row read twice, or a line inside it: keep the first
            if step > layout["step_max"]:
                best, run = max(best, run, key=key), []
        run.append(item)
    return max(best, run, key=key)


def _looks_like_reward_text(text: str) -> bool:
    """Enough letters to be a misread reward, not a stray icon mark."""
    letters = sum(ch.isalpha() for ch in text)
    return letters >= 6 and letters >= 0.6 * len(text.replace(" ", ""))
