"""Finding the Runeshape Combinations panel's rows in the lines Windows read from one
picture (docs/remnant-ocr.md "Finding the panel and its rows").

The panel's title is faint decorative lettering that the recogniser can't read reliably,
so the panel is found from its rows instead: the reward texts are right-aligned, so their
right edges line up, and they stand in one column. Every distance is measured in text
heights, so any resolution, game UI scale and DPI work alike.
"""
import statistics
from dataclasses import dataclass

from .rewards import Catalogue, Reading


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


def find_panel(lines: list[OcrLine], catalogue: Catalogue) -> Panel | None:
    """The panel's rows, top to bottom, or None when the lines don't form one."""
    layout = catalogue.settings.layout
    read = [(line, catalogue.read(line.text)) for line in lines if line.text.strip()]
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


def _longest_run(group, h: float, layout: dict):
    """The longest run of lines, top to bottom, whose neighbours are step_min to step_max
    text heights apart (one column of rows)."""
    group = sorted(group, key=lambda item: item[0].middle)
    best, run = [], []
    for item in group:
        if run:
            step = (item[0].middle - run[-1][0].middle) / h
            if step < layout["step_min"]:
                continue   # the same row read twice, or a line inside it: keep the first
            if step > layout["step_max"]:
                best, run = max(best, run, key=len), []
        run.append(item)
    return max(best, run, key=len)


def _looks_like_reward_text(text: str) -> bool:
    """Enough letters to be a misread reward, not a stray icon mark."""
    letters = sum(ch.isalpha() for ch in text)
    return letters >= 6 and letters >= 0.6 * len(text.replace(" ", ""))
