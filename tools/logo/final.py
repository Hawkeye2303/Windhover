"""The logo, final: B3 finished (the app's logo since v0.40.0).

- "L": the full logo (from 32 px up): gem split by the falcon-W, kestrel head in profile,
  eye a dot flattened towards the beak (brow), pointed wings.
- small icons (16, 20, 24 px), each drawn on its own pixel grid:
  "head": a solid gem with only the falcon's head cut out;  "w": a solid gem with only the W.

    .venv\\Scripts\\python tools\\logo\\final.py check     (enlarged check of the shapes)
"""
import sys

from geom import CUT, P, QTransform, U, circle, poly
import logos_b
from logos_b import HEAD_V8, WING_V9, gem_cut
from logos_gem import stroke

# ---- the full logo ---------------------------------------------------------------------
EYE = (67.4, 30.4, 3.4)          # slightly smaller than B1's 4.0


def brow_eye(cx, cy, r, back=0.25, front=1.5):
    """The eye dot with its top cut along a brow line sloping down towards the beak:
    `back` and `front` are how far the line lies below the dot's top at its back and front."""
    return circle(cx, cy, r).intersected(
        poly((cx - r - 1, cy - r + back - (front - back) / (2 * r)),
             (cx + r + 1, cy - r + front + (front - back) / (2 * r)),
             (cx + r + 1, cy + r + 2), (cx - r - 1, cy + r + 2)))


def full_logo_flat():
    """The logo straight from the boolean operations (curves flattened; the eye an 8-gon)."""
    return U(gem_cut(WING_V9, HEAD_V8), brow_eye(*EYE))


_CLEAN = {}


def full_logo():
    """The logo with real curves (svg_clean): what logo.svg holds."""
    if "L" not in _CLEAN:
        import svg_clean
        _CLEAN["L"] = svg_clean.to_path(svg_clean.clean_logo())
    return _CLEAN["L"]


# ---- small icons ------------------------------------------------------------------------
def gem(n):
    """B's gem in an n x n box: sides at 0.375 of the height, full width less half a pixel."""
    c = n / 2
    return poly((c, 0), (n - 0.5, n * 0.375), (c, n), (0.5, n * 0.375))


# The head for the small icons, drawn in a 24 box: beak to the right, about a third of the head's
# width, with a deep hook; a short neck ending in a soft curve. Fitted inside the gem with a gold
# frame of at least ~2 units everywhere.
HEAD24 = ("M9.2 17C9 15.6 8.6 14.6 7.6 13.6C6.2 12.2 5.8 10.2 6.4 8.6C7.2 6.4 9.2 5.2 11.4 5.2"
          "C13.6 5.2 15.2 6.1 16.2 7.4C17.3 8.1 18.3 9.1 18.6 10.6C18.9 12.1 18.4 13.6 17.2 14.6"
          "C17 13.4 16.4 12.6 15.4 12.5L14.2 12.5C13.6 13.8 13.7 15.3 14.4 17"
          "C12.8 17.6 10.8 17.6 9.2 17Z")
EYE24 = (13.9, 8.8, 1.3)
# 16 px: its own drawing on the 16 grid, the beak exaggerated so it survives
HEAD16 = ("M6 11.6L6 9.6C5.1 8.9 4.7 7.7 5.1 6.5C5.6 5 6.8 4.1 8 4.1C9.4 4.1 10.4 4.7 11 5.6"
          "C11.8 6.1 12.4 6.9 12.5 8C12.6 9 12.1 9.7 11 10.2L11 9L9.6 9"
          "C9.3 10 9.4 10.9 9.8 11.6C8.6 12.1 7.2 12.1 6 11.6Z")


def scaled(path, f):
    return QTransform().scale(f, f).map(path)


def small_head(n):
    if n in (20, 24):             # with real curves (svg_clean): what logo-small-head.svg holds
        if n not in _CLEAN:
            import svg_clean
            _CLEAN[n] = svg_clean.to_path(svg_clean.clean_small_head(n))
        return _CLEAN[n]
    return small_head_flat(n)


def small_head_flat(n):
    f = n / 24
    head = P(HEAD16) if n == 16 else scaled(P(HEAD24), f)
    out = CUT(gem(n), head)
    if n >= 20:      # the eye only where it can be at least ~1.5 px
        cx, cy, r = EYE24
        out = U(out, brow_eye(cx * f, cy * f, r * f + (0.15 if n == 20 else 0),
                              back=0.2 * f, front=0.9 * f))
    return out


W_PTS = [(7.0, 6.2), (9.5, 15.2), (12, 10.2), (14.5, 15.2), (17.0, 6.2)]


def w_stroke(points, width, miter=1.6):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainterPath, QPainterPathStroker
    path = QPainterPath()
    path.moveTo(*points[0])
    for pt in points[1:]:
        path.lineTo(*pt)
    st = QPainterPathStroker()
    st.setWidth(width)
    st.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    st.setMiterLimit(miter)          # sharp valleys fall back to flat ones, inside the gem
    st.setCapStyle(Qt.PenCapStyle.FlatCap)
    return st.createStroke(path).simplified()


def small_w(n):
    f = n / 24
    width = {16: 2.1, 20: 2.4, 24: 2.7}[n]
    return CUT(gem(n), w_stroke([(x * f, y * f) for x, y in W_PTS], width))


SMALL = {"head": small_head, "w": small_w}

# 16 px head, set pixel by pixel: (row, first col, last col, coverage); the gem keeps its smooth
# edge, the head pixels are cleared from it. Beak 3 px, a 1 px gape, the hook pixel below.
HEAD16_PIXELS = [(4, 5, 5, 0.55), (4, 6, 6, 1), (4, 7, 7, 0.8), (5, 4, 4, 0.65), (5, 5, 8, 1), (6, 4, 9, 1), (7, 4, 10, 1), (8, 4, 8, 1),
                 (8, 10, 10, 1), (9, 5, 8, 1), (9, 10, 10, 0.5), (10, 5, 8, 1), (11, 6, 8, 1)]


def render(kind, size, colour):
    """The icon a size uses: from 32 px the full logo; below it the small icon ("head" or "w").
    kind "logo" picks the head icon below 32 px."""
    from geom import QColor, icon_image
    if kind == "logo":
        kind = "full" if size >= 32 else "head"
    if kind == "full":
        return icon_image(full_logo(), 120, size, colour)
    if kind == "head" and size == 16:
        img = icon_image(gem(16), 16, 16, colour)
        for row, c0, c1, cov in HEAD16_PIXELS:
            for c in range(c0, c1 + 1):
                px = img.pixelColor(c, row)
                px.setAlphaF(px.alphaF() * (1 - cov))
                img.setPixelColor(c, row, px)
        return img
    return icon_image(SMALL[kind](size), size, size, colour)


def check(out=None):
    from geom import SHEETS
    out = out or str(SHEETS / "final_check.png")
    from geom import QColor, QImage, QPainter, Qt, draw, icon_image
    img = QImage(1500, 700, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#12100e"))
    p = QPainter(img)
    draw(p, full_logo(), 120, 10, 10, 480, "#d6b275")
    x = 520
    for row, kind in enumerate(("head", "w")):
        xx = x
        for n in (16, 20, 24):
            ic = render(kind, n, "#d6b275")
            tile = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
            tile.fill(QColor("#12100e"))
            q = QPainter(tile); q.drawImage(0, 0, ic); q.end()
            z = 240 // n
            big = tile.scaled(n * z, n * z, Qt.AspectRatioMode.IgnoreAspectRatio,
                              Qt.TransformationMode.FastTransformation)
            p.drawImage(xx, 20 + row * 330, big)
            p.drawImage(xx, 280 + row * 330, ic)
            xx += 320
    p.end()
    img.save(out)
    print("saved", out)


if __name__ == "__main__" and "check" in sys.argv:
    check()
