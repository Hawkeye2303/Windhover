"""Make the Yule theme's candy-cane tile for the scroll bar handles (1.0.0.44, docs/ui.md
"Yule"): src/windhover/ui/assets/candy-stripe.png and its @2x twin, a seamless square of red
and cream stripes at 45°. Qt's style sheets can only repeat an image, not draw stripes, so the
handles' stripes come from this tile. Run it again after changing the colours; never edit the
files by hand.

    .venv\\Scripts\\python tools\\festive_tiles.py
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

ASSETS = Path(__file__).resolve().parents[1] / "src" / "windhover" / "ui" / "assets"
SIDE = 12          # px at 1x: one stripe pair along each edge, so the tile repeats seamlessly
RED, CREAM = "#c22d3f", "#f6f1e6"
RED_SHARE = 0.45


def tile(scale: int) -> QImage:
    side = SIDE * scale
    image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(CREAM))
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(RED))
    width = side * RED_SHARE
    for shift in (-side, 0, side):   # the stripe and its copies past both edges
        band = QPainterPath(QPointF(shift, side))
        band.lineTo(shift + side, 0)
        band.lineTo(shift + side + width, 0)
        band.lineTo(shift + width, side)
        band.closeSubpath()
        p.drawPath(band)
    p.end()
    return image


def main() -> None:
    for scale, name in ((1, "candy-stripe.png"), (2, "candy-stripe@2x.png")):
        tile(scale).save(str(ASSETS / name))
        print(ASSETS / name)


if __name__ == "__main__":
    main()
