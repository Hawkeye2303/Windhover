"""Write the installer's wizard images (packaging/images/) from the logo files in
src/windhover/ui/assets, with the app's own renderer (ui/app_icon.py), in the Gold theme's
colours (v0.79.25, the maintainer's retest of 0.79.21: the installer showed a few blurry pixels on a
teal square, Inno Setup's own picture made from a small icon frame).

Every image is drawn at its exact size, one per display scaling, so Inno Setup picks the one
that fits and never scales: the sizes are those Inno Setup 6.6+ uses with its default font
and wizard size (its help, "WizardImageFile" and "WizardSmallImageFile"):

- the large image (the welcome and finish pages, left): 202x386 at 100 %, 269x515, 336x643,
  403x772, 430x824 at 200 %: the Gold backdrop (its warm glow from the top left), the full
  logo in gold and the app's name under it;
- the small image (every other page, top right, square): 58, 77, 97, 116, 124 px: the logo
  on the same backdrop.

Offscreen Qt, no network. Never edit the PNGs by hand: run this again.

    .venv\\Scripts\\python tools\\logo\\installer_images.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "packaging" / "images"
LARGE = ((202, 386), (269, 515), (336, 643), (403, 772), (430, 824))
"""100 %, 125 %, 150 %, 175 %, 200 % (Inno Setup 6.6+ defaults)."""
SMALL = (58, 77, 97, 116, 124)
"""100 %, 125 %, 150 %, 175 %, 200 %."""


def large_name(size: tuple[int, int]) -> str:
    return f"wizard-{size[0]}x{size[1]}.png"


def small_name(n: int) -> str:
    return f"wizard-small-{n}.png"


def _backdrop(p, w: int, h: int, t) -> None:
    """The Gold window's background at full resolution: its colour and the warm glow from the
    top left (ui/kit.paint_backdrop's, drawn at this size instead of a cached small copy)."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QRadialGradient
    from windhover.ui import themes
    p.fillRect(QRectF(0, 0, w, h), QColor(t.bg))
    glow = QColor(themes.mix(t.bg, t.accent, 0.10))
    g = QRadialGradient(QPointF(w * 0.3, 0), max(w, h) * 1.0)
    inner, outer = QColor(glow), QColor(glow)
    inner.setAlphaF(0.9)
    outer.setAlphaF(0.0)
    g.setColorAt(0, inner)
    g.setColorAt(1, outer)
    p.fillRect(QRectF(0, 0, w, h), g)


def large(size: tuple[int, int]):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    from windhover import APP_NAME
    from windhover.ui import app_icon, themes
    w, h = size
    t = themes.get("gold")
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    _backdrop(p, w, h, t)
    logo = round(w * 0.62)
    top = round(h * 0.30) - logo // 2
    p.drawImage((w - logo) // 2, top, app_icon.image(logo, t.accent))
    font = QFont(t.font("pageTitle"))   # Gold's title face (Sitka), as the app's page titles
    font.setPixelSize(max(12, round(w * 0.135)))
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)
    p.setFont(font)
    p.setPen(QColor(t.text))
    name_top = top + logo + round(h * 0.04)
    p.drawText(QRectF(0, name_top, w, font.pixelSize() * 1.6),
               int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), APP_NAME)
    rule_y = name_top + round(font.pixelSize() * 1.75)
    p.setPen(QColor(t.accent_dim))
    p.drawLine(round(w * 0.36), rule_y, round(w * 0.64), rule_y)
    p.end()
    return img.convertToFormat(QImage.Format.Format_RGB32)   # opaque: no alpha for Inno


def small(n: int):
    from PySide6.QtGui import QImage, QPainter
    from windhover.ui import app_icon, themes
    t = themes.get("gold")
    img = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _backdrop(p, n, n, t)
    logo = round(n * 0.78)
    p.drawImage((n - logo) // 2, (n - logo) // 2, app_icon.image(logo, t.accent))
    p.end()
    return img.convertToFormat(QImage.Format.Format_RGB32)


def write(folder: Path = FOLDER) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for size in LARGE:
        path = folder / large_name(size)
        large(size).save(str(path), "PNG")
        out.append(path)
    for n in SMALL:
        path = folder / small_name(n)
        small(n).save(str(path), "PNG")
        out.append(path)
    return out


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    sys.path.insert(0, str(ROOT / "src"))
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])   # noqa: F841 (Qt needs one)
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else FOLDER
    for path in write(folder):
        print(f"wrote {path.name}: {path.stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
