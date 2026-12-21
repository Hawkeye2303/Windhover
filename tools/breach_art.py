"""Bake the Breach theme's two stone tiles into PNGs (our own drawings, nothing from the game).
Run by hand after changing a tile's look; the app only places and draws the results
(docs/ui.md "Breach", "Re-baking the stone"). Qt's own painter, offscreen; blur by smooth
scaling down and up (no other library); seeded, so the same code bakes the same bytes.

    .venv\\Scripts\\python tools\\breach_art.py

Writes src/windhover/ui/assets/breach/:
  stone.png        the windows' fill: near-black grey stone, a fine even grain, tiling
  border.png       the stone border's grey stone, a coarser grain and pits, tiling (the app
                   cuts the border's chipped shape and shades and cracks it)
Sizes are logical pixels, baked at 2x (SCALE; ui/breach.py TILE_SCALE must match). Everything
else (the border's shape, the black chitin, the flesh, the close button's socket) is drawn
live by src/windhover/ui/breach.py, fitted round each window's text and controls.
After a re-bake: the stone's lightest pixel must stay at or under the theme's `stone_light`
(tests/test_theme_breach.py checks it), or the contrast checks no longer stand for it.
"""
from __future__ import annotations

import os
import random
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt                    # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter   # noqa: E402

OUT = Path(os.environ.get("BREACH_ART_OUT")   # another folder, to compare a bake
           or Path(__file__).resolve().parents[1] / "src" / "windhover" / "ui" / "assets" / "breach")

SCALE = 2
STONE_TILE = 128          # the fill's tile
BORDER_TILE = 96          # the border's tile

STONE = QColor("#111014")
BORDER_STONE = QColor("#2e2b32")


def image(w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    return img


def blur(img: QImage, radius: float) -> QImage:
    """A soft blur: halve the image until it is `radius` times smaller, then scale back up
    smoothly (each halving averages 2x2 pixels)."""
    if radius < 1:
        return img
    w, h = img.width(), img.height()
    small = img
    f = 1.0
    while f * 2 <= radius:
        small = small.scaled(max(1, small.width() // 2), max(1, small.height() // 2),
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        f *= 2
    while small.width() * 2 <= w:
        small = small.scaled(small.width() * 2, small.height() * 2,
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def layer(w: float, h: float, paint) -> QImage:
    img = image(int(w * SCALE), int(h * SCALE))
    q = QPainter(img)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.scale(SCALE, SCALE)
    paint(q)
    q.end()
    return img


# ---- stone ------------------------------------------------------------------------------

def bake_grain(size: int, base: QColor, dots: int, light: tuple, dark: tuple, pits: int,
               seed: int, soften: float) -> QImage:
    """A tiling stone grain: the base colour, small soft lighter and darker specks wrapped
    round the tile's edges, a few pits; no large shapes, so it stays even."""
    rnd = random.Random(seed)

    def paint(q):
        q.fillRect(QRectF(0, 0, size, size), base)
        q.setPen(Qt.PenStyle.NoPen)
        for _ in range(dots):
            x, y = rnd.uniform(0, size), rnd.uniform(0, size)
            r = rnd.uniform(0.35, 1.3)
            lo, hi = light if rnd.random() < 0.5 else dark
            colour = QColor(255, 255, 255) if lo == "w" else QColor(0, 0, 0)
            colour.setAlpha(rnd.randint(hi[0], hi[1]))
            q.setBrush(colour)
            for dx in (-size, 0, size):
                for dy in (-size, 0, size):
                    q.drawEllipse(QPointF(x + dx, y + dy), r, r * rnd.uniform(0.6, 1.0))
        for _ in range(pits):
            x, y = rnd.uniform(0, size), rnd.uniform(0, size)
            r = rnd.uniform(0.6, 1.4)
            for dx in (-size, 0, size):
                for dy in (-size, 0, size):
                    q.setBrush(QColor(0, 0, 0, 120))
                    q.drawEllipse(QPointF(x + dx, y + dy), r, r)
                    q.setBrush(QColor(255, 255, 255, 18))
                    q.drawEllipse(QPointF(x + dx + 0.5, y + dy + 0.6), r * 0.8, r * 0.5)
    img = layer(size, size, paint)
    soft = blur(img, soften)
    out = image(img.width(), img.height())
    p = QPainter(out)
    p.fillRect(out.rect(), base)
    p.drawImage(0, 0, soft)
    p.setOpacity(0.35)              # a little of the sharp grain back on top
    p.drawImage(0, 0, img)
    p.end()
    return out


def bake_stone() -> QImage:
    return bake_grain(STONE_TILE, STONE, 4200, ("w", (4, 9)), ("k", (6, 14)), 0, 3, 1.0)


def bake_border() -> QImage:
    return bake_grain(BORDER_TILE, BORDER_STONE, 2600, ("w", (10, 24)), ("k", (16, 36)), 30, 9, 1.0)


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])   # noqa: F841
    OUT.mkdir(parents=True, exist_ok=True)
    pieces = {"stone": bake_stone(), "border": bake_border()}
    total = 0
    for name, img in pieces.items():
        path = OUT / f"{name}.png"
        img.save(str(path), "PNG", 0)   # 0: the smallest file
        size = path.stat().st_size
        total += size
        print(f"{path.name:18} {img.width()}x{img.height()}  {size / 1024:.1f} KB")
    print(f"total              {total / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
