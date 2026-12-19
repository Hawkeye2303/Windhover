"""Write the browser extension's icons from the app's full logo (src/windhover/ui/assets/
logo.svg, the W of the kestrel), in the logo's own gold, and the grey toolbar icons (v0.74.3:
shown on every page but the PoE2 trade site). Offscreen Qt, no network. Never edit the PNGs
by hand: run this again.

    .venv\\Scripts\\python tools\\logo\\extension_icons.py

1.0.8.5 (the user's request after the test on the real site): every size is the full logo.
Before, 16 px was the app's 16 px drawing (the small head, a diamond), the old look. The
app's own pixel-tuned small versions (the small head, the Windows marks) are diamonds too,
so the small sizes get their own tuning here: the logo's coverage of each pixel, measured on a
16 x 16 grid inside it, then made firmer (`FIRM`: coverage below the first number is left out,
above the second is solid, in between scaled), so the wings, the head and the point keep hard
edges in the toolbar. From 32 px the app's renderer draws the vector as it does everywhere.

Files (extension/icons): icon-<n>.png and icon-grey-<n>.png for SIZES (the manifest's
"icons" and the toolbar's default), mark-14.png (the in-page buttons' mark at 1x; at 2x and
above they use logo.svg, a copy of the app's file)."""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIZES = (16, 24, 32, 48, 128)
"""The sizes Chrome, Edge and Brave ask for: the toolbar 16/24/32, the extensions page 48,
the store 128."""
GREY = "#8a8f98"
"""The toolbar icon away from the trade site: a neutral grey, readable on light and dark
toolbars."""
FIRM = {14: (0.3, 0.6), 16: (0.3, 0.6), 24: (0.25, 0.65)}
"""Pixel-tuned sizes: coverage mapped from (low, high) to (none, solid)."""
GRID = 16
"""Each pixel's coverage is measured on a GRID x GRID raster inside it."""


def tuned(n: int, colour: str):
    """The full logo at n px, each pixel's coverage made firmer (FIRM)."""
    from PySide6.QtCore import QByteArray, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    svg = QSvgRenderer(QByteArray((ROOT / "src" / "windhover" / "ui" / "assets" / "logo.svg")
                                  .read_bytes()))
    big = QImage(n * GRID, n * GRID, QImage.Format.Format_ARGB32)
    big.fill(Qt.GlobalColor.transparent)
    p = QPainter(big)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    svg.render(p, QRectF(0, 0, n * GRID, n * GRID))
    p.end()
    low, high = FIRM[n]
    out = QImage(n, n, QImage.Format.Format_ARGB32)
    out.fill(Qt.GlobalColor.transparent)
    for y in range(n):
        for x in range(n):
            total = sum(big.pixelColor(xx, yy).alpha()
                        for yy in range(y * GRID, (y + 1) * GRID)
                        for xx in range(x * GRID, (x + 1) * GRID))
            cover = total / (255 * GRID * GRID)
            alpha = min(1.0, max(0.0, (cover - low) / (high - low)))
            if alpha > 0:
                c = QColor(colour)
                c.setAlphaF(alpha)
                out.setPixelColor(x, y, c)
    return out


def icon(n: int, colour: str):
    from windhover.ui import app_icon
    return tuned(n, colour) if n in FIRM else app_icon.image(n, colour)


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT / "src"))
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])   # noqa: F841 (Qt needs one)
    from windhover.ui import app_icon
    folder = ROOT / "extension" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    writes = [(f"icon-{n}.png", icon(n, app_icon.ICO_COLOUR)) for n in SIZES]
    writes += [(f"icon-grey-{n}.png", icon(n, GREY)) for n in SIZES]
    writes.append(("mark-14.png", tuned(14, app_icon.ICO_COLOUR)))
    for name, img in writes:
        path = folder / name
        path.write_bytes(app_icon._png(img))
        print(f"wrote {path.relative_to(ROOT)}: {path.stat().st_size:,} bytes")
    shutil.copyfile(ROOT / "src" / "windhover" / "ui" / "assets" / "logo.svg", folder / "logo.svg")
    print("copied logo.svg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
