"""Is a line of text on the Runeshape panel's paper (1.0.15.42, docs/remnant-ocr.md "One
row")? Looked at in the picture the price key's press already took, in memory only: no
second picture, nothing kept.

Each row of the panel is one light strip of paper, much wider than its text (the rune icons
on it included), ending in the book's dark frame. Measured on the maintainer's six panels:
the paper is even from the text's right edge for 23 to 31 text heights to the left, then
falls to about a quarter of its brightness. A loot label, chat or a tooltip is as wide as
its own text at most.
"""
import statistics
from collections.abc import Callable

EVEN = 18
"""Text heights of even paper needed left of the text's right edge."""
END = (19, 38)
"""Where the dark frame must follow, in text heights."""


def strip_check(bgra: bytes, width: int, height: int) -> Callable[[float, float, float], bool]:
    """on_strip(right, middle, text height) for one picture (32-bit BGRA, no padding)."""
    def cell(x: float, y: float, w: float, h: float):
        """The median colour of a small box, or None outside the picture."""
        points = []
        for j in range(4):
            py = int(y + h * (j + 0.5) / 4)
            for i in range(4):
                px = int(x + w * (i + 0.5) / 4)
                if 0 <= px < width and 0 <= py < height:
                    at = (py * width + px) * 4
                    points.append(bgra[at:at + 3])
        if len(points) < 8:
            return None
        blue, green, red = (statistics.median(p[k] for p in points) for k in range(3))
        return red, green, blue

    def light(colour) -> float:
        return 0.3 * colour[0] + 0.59 * colour[1] + 0.11 * colour[2]

    def on_strip(right: float, middle: float, h: float) -> bool:
        def at(k: int):
            return cell(right - (k + 1) * h, middle - 0.7 * h, h, 1.4 * h)
        cells = [at(k) for k in range(EVEN)]
        if None in cells:
            return False
        paper = statistics.median(light(c) for c in cells)
        if paper < 90:
            return False
        if sum(0.65 * paper <= light(c) <= 1.3 * paper for c in cells) < EVEN - 1:
            return False
        red, green, blue = (statistics.median(c[k] for c in cells) for k in range(3))
        if not (red >= green >= blue and 0.05 * red <= red - blue <= 0.4 * red):
            return False   # paper is a warm, pale colour
        ends = (at(k) for k in range(*END))
        return any(c is not None and light(c) < 0.5 * paper for c in ends)

    return on_strip
