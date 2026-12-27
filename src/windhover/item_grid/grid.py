"""Finds a grid of item squares (columns × rows) on a picture, to a fraction of a pixel.

The game draws its windows for a height of 1600 units, a square being 78 of them: 52.65 px
at 1080p. The grid's lines are thin, a little lighter than the squares on both sides. So:

1. the picture is averaged over short pieces across the line direction (Qt does that), and in
   each piece a pixel column counts when it is such a thin light line;
2. the place where all columns + 1 lines, one square apart, are present is the grid's left
   side; the same downwards for its top;
3. every line's own middle is measured and a straight fit gives the origin and the square's
   size to about a twentieth of a pixel (the icons are drawn at such fractions);
4. a line missing over most of its length, or a further line beyond the last one (a larger
   grid: a stash tab), means it isn't this grid.
"""
from dataclasses import dataclass

UNITS_HIGH, SQUARE_UNITS = 1600, 78
LINE_FROM = 4
"""A line is at least this much lighter (0-255) than the squares beside it."""
PRESENT, FAINT, FAINT_LINES = 0.55, 0.3, 2
"""Of its length, each line shows at least PRESENT, but for the few that item pictures or the
window's frame cover (`_support`)."""
BEYOND = 0.6
LINE_SHIFT = 0.0053
"""A line's light middle is this part of a square before the squares' own edge (0.18 px at
1080p: from where the items' pictures are drawn on the samples)."""


@dataclass(frozen=True)
class Grid:
    """Square (c, r) starts at (x + c * square, y + r * square), in the picture's pixels."""
    x: float
    y: float
    square: float
    cols: int
    rows: int
    support: float = 1.0
    """How much of its lines was seen (0 to 1)."""

    def box(self, col: int, row: int, w: int = 1, h: int = 1) -> tuple[float, float, float, float]:
        s = self.square
        return self.x + col * s, self.y + row * s, w * s, h * s


def expected_square(window_height: int) -> float:
    return window_height * SQUARE_UNITS / UNITS_HIGH


def find_grid(image, cols: int, rows: int, square: float, tolerance: float = 0.012) -> Grid | None:
    """`image`: a QImage. `square`: the expected size; the real one within `tolerance`."""
    grey = image.convertToFormat(image.Format.Format_Grayscale8)
    w, h = grey.width(), grey.height()
    if w < cols * square or h < rows * square:
        return None
    across = _line_map(grey, square, vertical=True)
    x = _best_start(_counts(across, 0, len(across)), cols, square, tolerance)
    if x is None:
        return None
    start, size = x
    down = _line_map(grey, size, vertical=False)
    pieces = _pieces(start, start + cols * size, size, len(down))
    y = _best_start(_counts(down, *pieces), rows, size, 0.004)
    if y is None:
        return None
    # again across, now only beside the grid's own rows
    pieces_y = _pieces(y[0], y[0] + rows * y[1], square, len(across))
    counts_x = _counts(across, *pieces_y)
    x = _best_start(counts_x, cols, size, 0.004)
    if x is None:
        return None
    pieces = _pieces(x[0], x[0] + cols * x[1], size, len(down))
    counts_y = _counts(down, *pieces)
    x_fit = _fit(across, pieces_y, *x, cols)
    y_fit = _fit(down, pieces, *y, rows)
    if x_fit is None or y_fit is None:
        return None
    size = (x_fit[1] * cols + y_fit[1] * rows) / (cols + rows)   # squares are square
    if abs(size - square) < 0.002 * square:
        size = square   # the size the game's window height gives, exactly
    shift = LINE_SHIFT * size
    left = x_fit[0] + (x_fit[1] - size) * cols / 2 + shift
    top = y_fit[0] + (y_fit[1] - size) * rows / 2 + shift
    support = 1.0
    for counts, first, n, total in ((counts_x, left, cols, pieces_y[1] - pieces_y[0]),
                                    (counts_y, top, rows, pieces[1] - pieces[0])):
        parts = [_near(counts, first + k * size) / max(1, total) for k in range(-1, n + 2)]
        if parts[0] >= BEYOND or parts[-1] >= BEYOND:
            return None   # goes on: another, larger grid
        seen = sorted(parts[1:-1])
        if sum(p < FAINT for p in seen) > FAINT_LINES or seen[len(seen) // 4] < PRESENT:
            return None
        support = min(support, sum(seen) / len(seen))
    return Grid(left, top, size, cols, rows, support)


def _line_map(grey, square: float, vertical: bool) -> list[list[int]]:
    """One row per piece (a third of a square) of how much lighter than its surroundings each
    pixel is, as a thin line would be; 0 where it isn't."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTransform
    if not vertical:
        grey = grey.transformed(QTransform().rotate(-90).scale(-1, 1))   # x and y swapped
    length = grey.width()
    count = max(1, round(grey.height() / (square / 3)))
    small = grey.scaled(length, count, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation).convertToFormat(
        grey.Format.Format_Grayscale8)
    data, step = bytes(small.constBits()), small.bytesPerLine()
    out = []
    for i in range(count):
        v = data[i * step:i * step + length]
        line = [0] * length
        for p in range(4, length - 4):
            here = v[p]
            if here > LINE_FROM:
                side = max(v[p - 3], v[p - 4], v[p + 3], v[p + 4])
                if here - side >= LINE_FROM:
                    line[p] = here - side
        out.append(line)
    return out


def _pieces(start: float, end: float, square: float, count: int) -> tuple[int, int]:
    third = square / 3
    return max(0, round(start / third)), min(count, round(end / third))


def _counts(lines: list[list[int]], first: int, last: int) -> list[int]:
    """How many of the pieces first..last have a line at each pixel (or right beside it)."""
    rows = lines[first:last]
    if not rows:
        return []
    there = [sum(1 for v in column if v) for column in zip(*rows)]
    return [max(there[max(0, i - 1):i + 2]) for i in range(len(there))]


def _near(counts: list[int], at: float) -> int:
    i = round(at)
    return counts[i] if 0 <= i < len(counts) else 0


def _best_start(counts: list[int], n: int, square: float,
                tolerance: float) -> tuple[float, float] | None:
    """(start, square) where n + 1 lines one square apart are best seen: their sum, and the
    weaker ones (the lower quarter) once more, so a strong frame can't stand in for them."""
    best, found = 0, None
    steps = max(1, round(n * square * tolerance))
    for j in range(-steps, steps + 1):
        size = square + j / n
        offsets = [round(k * size) for k in range(n + 1)]
        for start in range(0, len(counts) - offsets[-1]):
            values = sorted([counts[start + o] for o in offsets])
            score = sum(values) + (n + 1) * values[n // 4]
            if score > best:
                best, found = score, (float(start), size)
    return found


def _fit(lines: list[list[int]], pieces: tuple[int, int], start: float, square: float,
         n: int) -> tuple[float, float] | None:
    """A straight fit through the lines' own middles: (the first line's place, the square)."""
    rows = lines[pieces[0]:pieces[1]]
    xs, ys = [], []
    for k in range(n + 1):
        at = round(start + k * square)
        weights = [sum(row[p] for row in rows) if 0 <= p < len(rows[0]) else 0
                   for p in range(at - 2, at + 4)]
        total = sum(weights)
        if total:
            xs.append(k)
            ys.append(sum((at - 2 + i + 0.5) * w for i, w in enumerate(weights)) / total)
    if len(xs) < n * 0.7:
        return None
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    slope = (sum((a - mean_x) * (b - mean_y) for a, b in zip(xs, ys))
             / sum((a - mean_x) ** 2 for a in xs))
    return mean_y - slope * mean_x, slope
