"""The logo's geometry: SVG path strings -> QPainterPath, boolean ops, SVG export, rendering.

These scripts made the app's logo (v0.40.0, docs/ui.md "Logo"); the app only reads their
results in src/windhover/ui/assets. To make the files again (offscreen Qt, no network):
    .venv\\Scripts\\python tools\\logo\\sheet_final.py
        logo.svg, logo-small-head.svg, logo-small-head-16.png into the assets folder, and the
        check sheet logo-sheet.png into samples/design/logo (never committed)
    .venv\\Scripts\\python tools\\logo\\make_ico.py
        windhover.ico (16-256 px) from those files, in the logo's own gold
logos_b.py and logos_gem.py are the earlier rounds the final shapes are built from.
"""
import math
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ASSETS = ROOT / "src" / "windhover" / "ui" / "assets"
"""Where the approved files go (tracked)."""
SHEETS = ROOT / "samples" / "design" / "logo"
"""Check sheets and diff pictures (samples/ is never committed)."""


def setup_env() -> None:
    os.chdir(HERE)
    os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=offscreen.json"
    os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"


setup_env()

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor, QGuiApplication, QImage, QPainter, QPainterPath, QTransform,
)

app = QGuiApplication.instance() or QGuiApplication([])

_TOK = re.compile(r"[MLHVCQSZmlhvcqsz]|-?\d*\.?\d+(?:e-?\d+)?")


def P(d: str, evenodd: bool = False) -> QPainterPath:
    """Parse an SVG path (M L H V C Q Z, absolute and relative)."""
    path = QPainterPath()
    if evenodd:
        path.setFillRule(Qt.FillRule.OddEvenFill)
    toks = _TOK.findall(d)
    i, cmd = 0, None
    x = y = sx = sy = 0.0

    def num():
        nonlocal i
        v = float(toks[i]); i += 1
        return v

    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t; i += 1
            if cmd in "Zz":
                path.closeSubpath(); x, y = sx, sy
                continue
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if c == "M":
            x, y = num() + ox, num() + oy
            path.moveTo(x, y); sx, sy = x, y
            cmd = "l" if rel else "L"
        elif c == "L":
            x, y = num() + ox, num() + oy
            path.lineTo(x, y)
        elif c == "H":
            x = num() + ox; path.lineTo(x, y)
        elif c == "V":
            y = num() + (y if rel else 0.0); path.lineTo(x, y)
        elif c == "C":
            a, b, cc, dd, e, f = (num() for _ in range(6))
            path.cubicTo(a + ox, b + oy, cc + ox, dd + oy, e + ox, f + oy)
            x, y = e + ox, f + oy
        elif c == "Q":
            a, b, e, f = (num() for _ in range(4))
            path.quadTo(a + ox, b + oy, e + ox, f + oy)
            x, y = e + ox, f + oy
        else:
            raise ValueError(f"unsupported path command {cmd}")
    return path


def U(*paths: QPainterPath) -> QPainterPath:
    out = QPainterPath()
    for p in paths:
        out = out.united(p)
    return out.simplified()


def CUT(base: QPainterPath, *holes: QPainterPath) -> QPainterPath:
    out = base
    for h in holes:
        out = out.subtracted(h)
    return out.simplified()


def mirror(path: QPainterPath, cx: float) -> QPainterPath:
    """Mirror around the vertical line x = cx."""
    return QTransform(-1, 0, 0, 1, 2 * cx, 0).map(path)


def sym(half: QPainterPath, cx: float) -> QPainterPath:
    return U(half, mirror(half, cx))


def poly(*pts) -> QPainterPath:
    p = QPainterPath()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    p.closeSubpath()
    return p


def circle(cx, cy, r) -> QPainterPath:
    p = QPainterPath()
    p.addEllipse(QPointF(cx, cy), r, r)
    return p


def rot(path: QPainterPath, deg: float, cx: float, cy: float) -> QPainterPath:
    t = QTransform().translate(cx, cy).rotate(deg).translate(-cx, -cy)
    return t.map(path)


def to_svg_d(path: QPainterPath, nd: int = 2) -> str:
    """QPainterPath -> SVG d (moves, lines, cubics)."""
    out, i, n = [], 0, path.elementCount()
    f = lambda v: f"{round(v, nd):g}"
    while i < n:
        e = path.elementAt(i)
        if e.type == QPainterPath.ElementType.MoveToElement:
            if out:
                out.append("Z")
            out.append(f"M{f(e.x)} {f(e.y)}"); i += 1
        elif e.type == QPainterPath.ElementType.LineToElement:
            out.append(f"L{f(e.x)} {f(e.y)}"); i += 1
        elif e.type == QPainterPath.ElementType.CurveToElement:
            c1, c2, p = e, path.elementAt(i + 1), path.elementAt(i + 2)
            out.append(f"C{f(c1.x)} {f(c1.y)} {f(c2.x)} {f(c2.y)} {f(p.x)} {f(p.y)}"); i += 3
        else:
            i += 1
    out.append("Z")
    return "".join(out)


def svg_doc(path: QPainterPath, box: float, colour: str = "#d6b275") -> str:
    rule = "evenodd" if path.fillRule() == Qt.FillRule.OddEvenFill else "nonzero"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {box:g} {box:g}">'
            f'<path fill="{colour}" fill-rule="{rule}" d="{to_svg_d(path)}"/></svg>\n')


def draw(p: QPainter, path: QPainterPath, box: float, x: float, y: float, size: float,
         colour) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.translate(x, y)
    p.scale(size / box, size / box)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(colour))
    p.drawPath(path)
    p.restore()


def icon_image(path: QPainterPath, box: float, size: int, colour) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    draw(p, path, box, 0, 0, size, colour)
    p.end()
    return img


def lum(hexc: str) -> float:
    c = QColor(hexc)
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c.red()) + 0.7152 * ch(c.green()) + 0.0722 * ch(c.blue())


def contrast(a: str, b: str) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)
