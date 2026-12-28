"""The Breach theme's painting (1.0.9.5; docs/ui.md "Breach"): near-black stone with a chipped
stone border, black chitin (curved spines and thorny creep) growing from the left corners, and
the flesh at the top right, the colour of dried blood, with the close button in a socket grown
into it. All of it is our own drawing in Qt: two stone tiles baked by tools/breach_art.py
(assets/breach/), everything else drawn here, live.

Who uses it, always through the theme's tokens, never its name (`frame_art == "stone"`,
`backdrop == "stone"`):
- `paint_frame`: the in-game windows' background (ingame.paint_frame hands over to it): the
  price check and its item tooltip, the build comparison, the currency exchange, the map
  overlay, the loot windows and the Build page's item tooltip;
- `paint_backdrop`: the main window and the first-start setup (kit.paint_backdrop): the stone,
  the flesh at the window's top right and the chitin at the page area's bottom left;
- `paint_card_edge`: every card's stone edge (kit.paint_panel); `paint_nav`: the menu's stone
  and its edge (nav.Sidebar); `paint_wheel_disc`, `paint_wheel_slice`, `paint_wheel_gaps`,
  `paint_wheel_rim`: the regex wheel's stone slices, their cuts, the deep violet hover and the
  chunky stone ring;
- `paint_preview`: Settings > Appearance's two thumbnails.

**Never under text.** Each piece is fitted to the room it has: the chitin's spines are
shortened (down to nothing) where they would come within a few px of text or a control, the
creep stops before it, and the flesh's thickness along the top and down the right is kept
`FLESH_CLEAR` px short of every text or control below or left of it (the close button, which
sits in it, excepted). What counts as text: `keep_out` (labels' text, buttons, fields, cards
and anything with the property "breachClear"), found once per paint in the corners' zones only
(a pruned walk), and the painting is cached by what it found, so a hover costs one blit.

**Scale.** A smaller window gets smaller chitin and a thinner flesh (`scale_of`: 1 from 470 px
wide and 300 px tall, down to 0.5); below MIN_DECORATED neither, only the stone and its border.

**Motion** (off with Reduce motion: festive.play draws the last picture at once): `open_window`
fades the stone in from dark and brings the chitin's rim light up (0.55 s), `search_glow`
swells the rim light once when a search starts (1.2 s); both at about 30 frames a second, only
while the window is shown.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QPixmap, QPolygonF, QRadialGradient,
                           QTransform)
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QFrame, QLabel, QLineEdit,
                               QWidget)

from . import live_resize
from .widgets import DropDown   # every drop-down in the app (tests/test_widgets.py)

ASSETS = Path(__file__).resolve().parent / "assets" / "breach"
TILE_SCALE = 2            # the tiles are baked at 2x (tools/breach_art.py SCALE)
DARK = "#0e0d11"          # the opening's first frame, before the stone fades in
SPILL = QColor(110, 70, 190)    # the chitin's dim violet light on the stone
SPILL_ALPHA = 0.11              # at the corner, at rest
GLOW_PEAK = 1.35                # the rim light at the top of a search's glow
OPEN_MS = 550
GLOW_MS = 1200
MIN_DECORATED = QSize(200, 110)
"""A window smaller than this gets no chitin and no flesh: only the stone and its border."""

REST = {"stone": 1.0, "lit": 1.0, "glow": 1.0}
"""The moving parts at rest: the stone's fade-in (0 dark, 1 in place), the chitin's rim light
(0 dark, 1 lit) and its glow (1 at rest, GLOW_PEAK at the top of a search)."""

_TILES: dict[str, QPixmap] = {}
_STONE: dict = {}
"""The stone tile at the last screen scale (`fill_stone`): one small picture."""


def tile(name: str) -> QPixmap:
    if name not in _TILES:
        _TILES[name] = QPixmap(str(ASSETS / f"{name}.png"))
    return _TILES[name]


def tile_brush(name: str, offset: QPointF | None = None) -> QBrush:
    brush = QBrush(tile(name))
    tf = QTransform.fromScale(1 / TILE_SCALE, 1 / TILE_SCALE)
    if offset is not None:
        tf = tf * QTransform.fromTranslate(offset.x(), offset.y())
    brush.setTransform(tf)
    return brush


def fill_stone(p: QPainter, rect: QRectF, dpr: float) -> None:
    """The stone over `rect`, as `tile_brush("stone")` fills it, pixel for pixel, but from a
    tile drawn once for the screen's scale: Qt scales a brush anew for every pixel it fills
    (three times as slow; 1.0.17.2). Only for a rect that starts at the widget's corner."""
    side = tile("stone").width() / TILE_SCALE * dpr
    if side != int(side):   # a scale at which the tile isn't whole pixels
        p.fillRect(rect, tile_brush("stone"))
        return
    if _STONE.get("dpr") != dpr:
        image = QImage(int(side), int(side), QImage.Format.Format_RGB32)
        image.setDevicePixelRatio(dpr)
        q = QPainter(image)
        q.fillRect(QRectF(0, 0, side / dpr, side / dpr), tile_brush("stone"))
        q.end()
        _STONE.update(dpr=dpr, tile=QPixmap.fromImage(image))
    p.drawTiledPixmap(rect, _STONE["tile"])


def scale_of(w: float, h: float) -> float:
    """How large the chitin and the flesh are drawn in a w x h window (1 for the price window,
    smaller for smaller windows, 0 below MIN_DECORATED)."""
    if w < MIN_DECORATED.width() or h < MIN_DECORATED.height():
        return 0.0
    return max(0.5, min(1.0, w / 470, h / 300))


# ---- images -----------------------------------------------------------------------------------

def new_layer(w: float, h: float, dpr: float) -> QImage:
    img = QImage(max(1, int(math.ceil(w * dpr))), max(1, int(math.ceil(h * dpr))),
                 QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.GlobalColor.transparent)
    return img


def blur(img: QImage, radius: float) -> QImage:
    """A soft blur: halve the image until it is `radius` times smaller, then scale back up
    smoothly (each halving averages 2x2 pixels)."""
    if radius < 1:
        return img
    dpr = img.devicePixelRatio()
    w, h = img.width(), img.height()
    small, f = img, 1.0
    while f * 2 <= radius:
        small = small.scaled(max(1, small.width() // 2), max(1, small.height() // 2),
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        f *= 2
    while small.width() * 2 <= w:
        small = small.scaled(small.width() * 2, small.height() * 2,
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    out = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(dpr)
    return out


def over(base: QImage, top: QImage) -> None:
    p = QPainter(base)
    p.drawImage(0, 0, top)
    p.end()


def erase(layer: QImage, rects, soft: float = 7.0) -> None:
    """Cut the layer out under each rect, softly at the edges."""
    p = QPainter(layer)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
    p.setPen(Qt.PenStyle.NoPen)
    steps = 6
    for r in rects:
        for i in range(steps, 0, -1):
            grow = 2 + soft * i / steps
            p.setBrush(QColor(0, 0, 0, int(255 * (1 - (i - 1) / steps) * 0.4)))
            p.drawRoundedRect(r.adjusted(-grow, -grow, grow, grow), grow, grow)
        p.setBrush(QColor(0, 0, 0, 255))
        p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 2, 2)
    p.end()


# ---- keeping text clear -----------------------------------------------------------------------

CLEAR_ROLES = ("panel", "card", "sheet", "entryCard", "well")
"""Frames with these roles count as one block (their fill would cover the decoration)."""


def _label_rect(w: QLabel) -> QRect:
    """Where a label's text (or picture) really is, in its own pixels."""
    if not w.text():
        pm = w.pixmap()
        return w.rect() if pm is not None and not pm.isNull() else QRect()
    if w.textFormat() == Qt.TextFormat.RichText or "<" in w.text():
        return w.contentsRect()   # rich text: its whole box
    flags = int(w.alignment().value) | (int(Qt.TextFlag.TextWordWrap.value) if w.wordWrap() else 0)
    return w.fontMetrics().boundingRect(w.contentsRect(), flags, w.text())


def keep_out(window: QWidget, zones: list[QRectF]) -> list[QRectF]:
    """Every text and control in `window` that reaches into one of the zones (window pixels):
    a walk that skips every hidden widget and every one outside the zones with all its
    children."""
    out: list[QRectF] = []
    if not zones:
        return out

    def walk(parent: QWidget) -> None:
        for c in parent.children():
            if not isinstance(c, QWidget) or c.isHidden() or c.isWindow():
                continue
            top_left = c.mapTo(window, QPoint(0, 0))
            box = QRectF(top_left.x(), top_left.y(), c.width(), c.height())
            if not any(box.intersects(z) for z in zones):
                continue
            seen = c.visibleRegion().boundingRect()   # the part not scrolled away
            if seen.isEmpty():
                continue
            local = None
            if isinstance(c, QLabel):
                local = _label_rect(c)
            elif isinstance(c, (QAbstractButton, QLineEdit, QAbstractSpinBox, DropDown)):
                local = c.rect()
            elif c.property("breachClear") or (isinstance(c, QFrame)
                                               and c.property("role") in CLEAR_ROLES):
                local = c.rect()
            if local is not None:
                local = local.intersected(seen)
                if not local.isEmpty():
                    out.append(QRectF(local.translated(top_left)))
                continue
            walk(c)
    walk(window)
    return out


def signature(rects) -> tuple:
    return tuple((round(r.x()), round(r.y()), round(r.width()), round(r.height())) for r in rects)


# ---- the border -------------------------------------------------------------------------------

BORDER = {"top": 8.6, "left": 8.6, "right": 7.2, "bottom": 7.2}
"""The border's mean width per side in the price window: the lit sides a little wider."""


def band_of(scale: float, thin: bool = False) -> dict[str, float]:
    """The border's widths for a window drawn at `scale` (thin: a card's edge)."""
    f = 0.5 if thin else 0.62 + 0.38 * max(scale, 0.5)
    return {k: v * f for k, v in BORDER.items()}


def wobble(n: int, rnd, amount: float) -> list[float]:
    ph = [rnd.uniform(0, math.tau) for _ in range(3)]
    return [amount * (0.5 * math.sin(k / 5.5 + ph[0]) + 0.3 * math.sin(k / 2.1 + ph[1])
                      + 0.2 * math.sin(k / 0.9 + ph[2])) for k in range(n)]


def chips(n: int, rnd, every: float, depth: tuple, length: tuple) -> list[float]:
    """Notches: now and then a few samples pushed in by a chip's depth, its sides sloped."""
    out = [0.0] * n
    k = int(rnd.uniform(2, every))
    while k < n:
        span = rnd.randint(*length)
        d = rnd.uniform(*depth)
        for j in range(span):
            if 0 <= k + j < n:
                edge = min(j + 1, span - j)
                out[k + j] = max(out[k + j], d * min(1.0, edge / 1.6))
        k += span + int(rnd.uniform(every * 0.5, every * 1.5))
    return out


def border_paths(r: QRectF, band: dict[str, float], seed: int = 11):
    """The border's outer edge (chipped, the window's own shape) and its inner edge (uneven,
    a few notches and bulges), as polygons, each going round clockwise from the top left."""
    rnd = random.Random(seed)
    step = 2.5
    f = band["top"] / BORDER["top"]
    sides = []
    for side, length in (("top", r.width()), ("right", r.height()), ("bottom", r.width()),
                         ("left", r.height())):
        n = int(length / step) + 1
        outer = [0.3 + abs(v) + c for v, c in zip(wobble(n, rnd, 0.5 * f),
                                                  chips(n, rnd, 28, (1.2 * f, 2.6 * f), (2, 4)))]
        inner = [band[side] + v + b - c for v, b, c in zip(
            wobble(n, rnd, 1.1 * f), chips(n, rnd, 22, (0.8 * f, 2.0 * f), (2, 5)),
            chips(n, rnd, 30, (1.0 * f, 2.4 * f), (2, 4)))]
        sides.append((side, n, outer, inner))
    out_pts, in_pts = [], []
    L, T, R, B = r.left(), r.top(), r.right(), r.bottom()
    corner = 4.5 * max(0.6, f)       # the outer edge's rounded corners, cut straight
    for side, n, outer, inner in sides:
        for k in range(n):
            t = k / max(1, n - 1)
            if side == "top":
                x = L + t * r.width()
                if corner <= x - L <= r.width() - corner:
                    out_pts.append(QPointF(x, T + outer[k]))
                xi = min(max(x, L + band["left"]), R - band["right"])
                in_pts.append(QPointF(xi, T + inner[k]))
            elif side == "right":
                y = T + t * r.height()
                if corner <= y - T <= r.height() - corner:
                    out_pts.append(QPointF(R - outer[k], y))
                yi = min(max(y, T + band["top"]), B - band["bottom"])
                in_pts.append(QPointF(R - inner[k], yi))
            elif side == "bottom":
                x = R - t * r.width()
                if corner <= R - x <= r.width() - corner:
                    out_pts.append(QPointF(x, B - outer[k]))
                xi = min(max(x, L + band["left"]), R - band["right"])
                in_pts.append(QPointF(xi, B - inner[k]))
            else:
                y = B - t * r.height()
                if corner <= B - y <= r.height() - corner:
                    out_pts.append(QPointF(L + outer[k], y))
                yi = min(max(y, T + band["top"]), B - band["bottom"])
                in_pts.append(QPointF(L + inner[k], yi))
    return QPolygonF(out_pts), QPolygonF(in_pts)


def crack_paths(r: QRectF, band: dict[str, float], seed: int = 5) -> list[QPainterPath]:
    """A few short cracks into the border from its outer edge, one with a branch."""
    rnd = random.Random(seed)
    out = []
    for side, f in (("top", 0.42), ("top", 0.71), ("left", 0.58), ("bottom", 0.33),
                    ("right", 0.52), ("bottom", 0.86)):
        f += rnd.uniform(-0.04, 0.04)
        depth = band[side] * rnd.uniform(0.6, 0.95)
        if side in ("top", "bottom"):
            x = r.left() + f * r.width()
            y0, sign = (r.top(), 1) if side == "top" else (r.bottom(), -1)
            pts = [QPointF(x, y0 + sign * 0.5)]
            d = 0.5
            while d < depth:
                d += rnd.uniform(1.4, 2.4)
                x += rnd.uniform(-1.6, 1.6)
                pts.append(QPointF(x, y0 + sign * min(d, depth)))
        else:
            y = r.top() + f * r.height()
            x0, sign = (r.left(), 1) if side == "left" else (r.right(), -1)
            pts = [QPointF(x0 + sign * 0.5, y)]
            d = 0.5
            while d < depth:
                d += rnd.uniform(1.4, 2.4)
                y += rnd.uniform(-1.6, 1.6)
                pts.append(QPointF(x0 + sign * min(d, depth), y))
        path = QPainterPath(pts[0])
        for q in pts[1:]:
            path.lineTo(q)
        if len(pts) > 3 and rnd.random() < 0.5:     # a branch from its middle
            a = pts[len(pts) // 2]
            path.moveTo(a)
            path.lineTo(a + QPointF(rnd.uniform(-3, 3), rnd.uniform(-3, 3)))
        out.append(path)
    return out


def _closed(poly: QPolygonF) -> QPainterPath:
    path = QPainterPath()
    path.addPolygon(poly)
    path.closeSubpath()
    return path


def paint_border(p: QPainter, r: QRectF, outer: QPolygonF, inner: QPolygonF,
                 band: dict[str, float], dpr: float, shadow: bool = True) -> None:
    """The stone border between `outer` and `inner`, lit from the top left, with its cracks,
    and (shadow) the stone's soft shadow on the fill inside it."""
    ring, hole = _closed(outer), _closed(inner)
    stone = ring.subtracted(hole)
    if shadow:   # the stone's shadow on the fill below and right of the border's inner edge
        layer = new_layer(r.right() + 2, r.bottom() + 2, dpr)
        q = QPainter(layer)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(QPen(QColor(0, 0, 0, 150), 3.5 * band["top"] / BORDER["top"] + 0.5))
        q.drawPath(hole.translated(1.4, 1.6))
        q.end()
        p.save()
        p.setClipPath(hole)
        p.drawImage(QPointF(0, 0), blur(layer, 2.5 * dpr))
        p.restore()
    p.save()
    p.setClipPath(stone)
    p.fillRect(r, tile_brush("border"))
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor(255, 255, 255, 34))
    g.setColorAt(0.45, QColor(255, 255, 255, 0))
    g.setColorAt(0.55, QColor(0, 0, 0, 0))
    g.setColorAt(1, QColor(0, 0, 0, 105))
    p.fillRect(r, g)
    for side in ("top", "left", "right", "bottom"):     # each side's bevel across the band
        w = band[side] + 2
        box = QRectF(r)
        if side == "top":
            a, b = QPointF(0, r.top()), QPointF(0, r.top() + w)
            box.setBottom(r.top() + w)
        elif side == "left":
            a, b = QPointF(r.left(), 0), QPointF(r.left() + w, 0)
            box.setRight(r.left() + w)
        elif side == "right":
            a, b = QPointF(r.right(), 0), QPointF(r.right() - w, 0)
            box.setLeft(r.right() - w)
        else:
            a, b = QPointF(0, r.bottom()), QPointF(0, r.bottom() - w)
            box.setTop(r.bottom() - w)
        sg = QLinearGradient(a, b)
        sg.setColorAt(0, QColor(255, 255, 255, 40) if side in ("top", "left")
                      else QColor(0, 0, 0, 70))
        sg.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(box, sg)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for crack in crack_paths(r, band):          # dark cracks, a faint light lip below each
        p.setPen(QPen(QColor(255, 255, 255, 30), 0.6))
        p.drawPath(crack.translated(0.6, 0.6))
        p.setPen(QPen(QColor(8, 7, 10, 220), 0.95))
        p.drawPath(crack)
    # the inner edge: dark where it faces away from the light, a light lip where it faces it
    p.setPen(QPen(QColor(6, 5, 8, 210), 1.3))
    p.drawPath(hole)
    lip = QLinearGradient(r.topLeft(), r.bottomRight())
    lip.setColorAt(0, QColor(255, 255, 255, 0))
    lip.setColorAt(0.6, QColor(255, 255, 255, 0))
    lip.setColorAt(1, QColor(255, 255, 255, 40))
    p.setPen(QPen(QBrush(lip), 0.8))
    p.drawPath(hole.translated(-0.8, -0.8))
    # the outer edge: a dark line, light along the top and left
    hi = QLinearGradient(r.topLeft(), r.bottomRight())
    hi.setColorAt(0, QColor(255, 255, 255, 60))
    hi.setColorAt(0.5, QColor(255, 255, 255, 0))
    p.setPen(QPen(QBrush(hi), 0.8))
    p.drawPath(ring.translated(0.9, 0.9))
    p.setClipping(False)
    p.setPen(QPen(QColor(6, 5, 8, 235), 1.2))
    p.drawPath(ring)
    p.restore()


# ---- the chitin -------------------------------------------------------------------------------
# Black chitin growing out of the stone: curved spines and thorny creep, glossy near-black,
# a faint violet rim light on their edges (the part that lights up and glows) and thin dark
# red veins.

CHITIN_DARK = QColor(7, 6, 9)
CHITIN_BODY = QColor(30, 27, 34)        # the lit side
CHITIN_GLOSS = QColor(178, 168, 198)
CHITIN_EDGE = QColor(3, 2, 4, 235)
RIM = QColor(150, 112, 228)          # the violet rim light
VEIN = QColor(104, 12, 28, 190)      # the dark red veins
EDGE_RUN = 110            # how far down (or up) the left edge a corner's chitin reaches
BORDER_IN = 8.0           # the border's mean width, where the chitin grows from


def spine_points(base: QPointF, angle: float, length: float, width: float, bend: float,
                 n: int = 16):
    """A curved, tapering spine's centre line and its two sides: from `base` along `angle`,
    curving sideways by `bend` times its length towards its tip, a little flared at the
    foot. Returns (centre, left, right), each n + 1 points."""
    u = QPointF(math.cos(angle), math.sin(angle))
    nrm = QPointF(-math.sin(angle), math.cos(angle))
    centre, left, right = [], [], []
    for k in range(n + 1):
        t = k / n
        c = base + u * (length * t) + nrm * (bend * length * t * t)
        d = u * length + nrm * (2 * bend * length * t)
        dl = math.hypot(d.x(), d.y()) or 1.0
        side = QPointF(-d.y() / dl, d.x() / dl)
        half = width / 2 * (1 - t) ** 0.85 * (1 + 0.35 * (1 - t) ** 6)
        centre.append(c)
        left.append(c + side * half)
        right.append(c - side * half)
    return centre, left, right


def spine_path(base, angle, length, width, bend) -> QPainterPath:
    _, left, right = spine_points(base, angle, length, width, bend)
    path = QPainterPath(left[0])
    for q in left[1:]:
        path.lineTo(q)
    for q in reversed(right[:-1]):
        path.lineTo(q)
    path.closeSubpath()
    return path


def polyline(points) -> QPainterPath:
    path = QPainterPath(points[0])
    for q in points[1:]:
        path.lineTo(q)
    return path


def paint_spine(p: QPainter, base: QPointF, angle: float, length: float, width: float,
                bend: float, seed: int, rim: float = 1.0, tip: bool = False) -> None:
    """One spine: a near-black body, a glossy streak, chitin bands near the foot, a thin dark
    red vein, the violet rim light along its outer edge at `rim` (0 dark .. 1 lit, above 1
    while a search glows); `tip` lights its point violet (the row marker)."""
    rnd = random.Random(seed)
    centre, left, right = spine_points(base, angle, length, width, bend)
    body = spine_path(base, angle, length, width, bend)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(left[0], right[0])
    g.setColorAt(0, CHITIN_BODY)
    g.setColorAt(0.45, QColor(14, 12, 17))
    g.setColorAt(1, QColor(4, 3, 5))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawPath(body)
    p.setClipPath(body)
    if tip:
        tg = QLinearGradient(centre[int(len(centre) * 0.45)], centre[-1])
        tg.setColorAt(0, QColor(RIM.red(), RIM.green(), RIM.blue(), 0))
        tg.setColorAt(1, QColor(196, 168, 255, int(235 * min(1.0, rim))))
        p.setBrush(tg)
        p.drawPath(body)
    k = rnd.randint(1, 2)   # chitin bands: thin dark rings across the foot, a faint light edge
    while k < len(centre) * 0.55:
        a, b = left[k], right[k]
        p.setPen(QPen(QColor(0, 0, 0, 200), 0.7))
        p.drawLine(a, b)
        p.setPen(QPen(QColor(CHITIN_GLOSS.red(), CHITIN_GLOSS.green(), CHITIN_GLOSS.blue(), 26), 0.5))
        p.drawLine(a + (centre[k + 1] - centre[k]) * 0.35, b + (centre[k + 1] - centre[k]) * 0.35)
        k += rnd.randint(2, 3)
    vein = []   # a thin dark red thread up the body's lower half, wandering a little
    for i, c in enumerate(centre[:int(len(centre) * rnd.uniform(0.4, 0.6))]):
        vein.append(c + (right[i] - c) * (0.2 + 0.2 * math.sin(i * 0.9 + seed % 7)))
    if len(vein) > 2:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(VEIN, max(0.4, min(0.8, width * 0.05)), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        p.drawPath(polyline(vein))
    gloss = [c + (l - c) * 0.55 for c, l in zip(centre[1:-2], left[1:-2])]   # the shine
    if len(gloss) > 2:
        for w_, a_ in ((max(1.0, width * 0.24), 20), (max(0.5, width * 0.07), 75)):
            p.setPen(QPen(QColor(CHITIN_GLOSS.red(), CHITIN_GLOSS.green(), CHITIN_GLOSS.blue(), a_),
                          w_, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(polyline(gloss))
    r = max(0.0, rim)   # the rim light's soft spill inside the outer edge
    inner = [c + (q - c) * 0.72 for c, q in zip(centre, right)]
    p.setPen(QPen(QColor(RIM.red(), RIM.green(), RIM.blue(), int(min(255, 38 * r))),
                  max(1.0, width * 0.22), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawPath(polyline(inner[:-2]))
    p.setClipping(False)
    n = len(right)   # the rim light along the outer edge, fading towards the tip
    for i in range(n - 1):
        fade = (1 - i / n) ** 0.5
        p.setPen(QPen(QColor(RIM.red(), RIM.green(), RIM.blue(), int(min(255, 165 * r * fade))),
                      0.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(right[i], right[i + 1])
    p.setPen(QPen(CHITIN_EDGE, 0.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(body)
    p.restore()


def outline(pts) -> QPainterPath:
    """A tapering strand's outline from its points [(x, y, width)]."""
    left, right = [], []
    for i, (x, y, w) in enumerate(pts):
        x0, y0, _ = pts[max(0, i - 1)]
        x1, y1, _ = pts[min(len(pts) - 1, i + 1)]
        dx, dy = x1 - x0, y1 - y0
        n = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / n, dx / n
        left.append(QPointF(x + nx * w / 2, y + ny * w / 2))
        right.append(QPointF(x - nx * w / 2, y - ny * w / 2))
    path = QPainterPath(left[0])
    for q in left[1:] + list(reversed(right)):
        path.lineTo(q)
    path.closeSubpath()
    return path


def paint_creep(p: QPainter, points, seed: int, rim: float = 1.0) -> None:
    """A strand of thorny creep: [(point, width)], tapering; near-black, glossy, a vein down
    its middle, the rim light along its inner side."""
    if len(points) < 2:
        return
    path = outline([(q.x(), q.y(), w) for q, w in points])
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(CHITIN_DARK)
    p.drawPath(path)
    p.setClipPath(path)
    centre = [q for q, _ in points]
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(CHITIN_GLOSS.red(), CHITIN_GLOSS.green(), CHITIN_GLOSS.blue(), 60), 1.0))
    p.drawPath(polyline([q + QPointF(-0.7, -0.9) for q in centre]))
    p.setPen(QPen(VEIN, 0.5))
    p.drawPath(polyline([q + QPointF(0.4 * math.sin(i * 1.3 + seed), 0)
                         for i, q in enumerate(centre)]))
    p.setClipping(False)
    r = max(0.0, rim)
    for i in range(len(points) - 1):
        (a, wa), (b, wb) = points[i], points[i + 1]
        d = b - a
        dl = math.hypot(d.x(), d.y()) or 1.0
        nx = QPointF(-d.y() / dl, d.x() / dl)
        if nx.x() + nx.y() < 0:      # the side facing into the window
            nx = -nx
        p.setPen(QPen(QColor(RIM.red(), RIM.green(), RIM.blue(), int(min(255, 140 * r))), 0.8))
        p.drawLine(a + nx * (wa / 2), b + nx * (wb / 2))
    p.setPen(QPen(CHITIN_EDGE, 0.5))
    p.drawPath(path)
    p.restore()


def corner_spines(seed: int):
    """The spines growing from the corner (0, 0) into the window, (base, angle, length, width,
    bend, seed): two or three large curved ones from the corner, medium and small ones round
    their feet, and a run along the left edge lying close to it, curving back to the wall."""
    rnd = random.Random(seed)
    spines = []
    for count, (l0, l1), (a0, a1) in ((3, (48, 74), (34, 72)), (5, (24, 40), (12, 82)),
                                      (6, (11, 20), (4, 86))):
        for _ in range(count):
            deg = rnd.uniform(a0, a1)
            along = rnd.uniform(0, 18)
            if deg > 45:
                base = QPointF(BORDER_IN - 2 + rnd.uniform(-1, 1.5), along)
            else:
                base = QPointF(along, BORDER_IN - 2 + rnd.uniform(-1, 1.5))
            length = rnd.uniform(l0, l1)
            bend = rnd.uniform(0.22, 0.42) * rnd.choice((1, -1))
            spines.append((base, math.radians(deg), length, length * rnd.uniform(0.3, 0.38),
                           bend, rnd.randrange(1 << 30)))
    for _ in range(6):
        y = rnd.uniform(18, EDGE_RUN)
        up = y > 30 and rnd.random() < 0.4
        deg = -rnd.uniform(62, 80) if up else rnd.uniform(58, 80)
        length = rnd.uniform(12, 28) * (1.15 - 0.5 * y / EDGE_RUN)
        bend = rnd.uniform(0.25, 0.4) * (-1 if up else 1)   # curving back towards the wall
        spines.append((QPointF(BORDER_IN - 2.5 + rnd.uniform(-1, 1), y), math.radians(deg),
                       length, length * rnd.uniform(0.32, 0.4), bend, rnd.randrange(1 << 30)))
    spines.sort(key=lambda s: -s[2])     # the largest behind
    return spines


def corner_creep(seed: int):
    """The creep at a corner: a strand down the left edge and one along the top edge, on the
    border's inner edge, tapering away from the corner; each with thorns, as small spines."""
    rnd = random.Random(seed)
    strands, thorns = [], []
    for edge, reach, w0 in (("left", EDGE_RUN + 10, 7.0), ("top", 70, 6.0)):
        pts = []
        s = 0.0
        while s <= reach:
            f = s / reach
            wob = 1.1 * math.sin(s / 7.0 + seed) + 0.5 * math.sin(s / 2.6)
            w = max(1.0, w0 * (1 - f) ** 0.7)
            inset = BORDER_IN - 1.0 + wob * 0.6
            pts.append((QPointF(inset, s) if edge == "left" else QPointF(s, inset), w))
            s += 2.5
        strands.append(pts)
        s = rnd.uniform(6, 10)
        while s < reach * 0.85:
            f = s / reach
            spread = rnd.uniform(25, 55)
            if edge == "left":
                base = QPointF(BORDER_IN - 1.0 + w0 * (1 - f) ** 0.7 * 0.3, s)
                ang = math.radians((90 - spread) * rnd.choice((1, -1)))
            else:
                base = QPointF(s, BORDER_IN - 1.0 + w0 * (1 - f) ** 0.7 * 0.3)
                ang = math.radians(90 + spread * rnd.choice((1, -1)))
            length = rnd.uniform(3.5, 7.5) * (1.2 - f * 0.6)
            thorns.append((base, ang, length, length * 0.55, rnd.uniform(-0.35, 0.35),
                           rnd.randrange(1 << 30)))
            s += rnd.uniform(6, 12)
    return strands, thorns


def cluster_spines(seed: int, base: QPointF):
    """A small spine cluster rising from one point (beside "It That Was Not Found")."""
    rnd = random.Random(seed)
    out = []
    for length, deg, bend in ((28, -98, 0.3), (20, -128, 0.38), (19, -64, -0.36),
                              (12, -150, 0.35), (11, -34, -0.35)):
        b = base + QPointF(rnd.uniform(-2, 2), rnd.uniform(-0.5, 0.5))
        out.append((b, math.radians(deg + rnd.uniform(-5, 5)), length, length * 0.34, bend,
                    rnd.randrange(1 << 30)))
    return out


def corner_transform(r: QRectF, corner: str, scale: float) -> QTransform:
    """From the corner space ((0, 0) the corner, x and y into the window) to the window, the
    chitin drawn at `scale`."""
    if corner == "tl":
        return QTransform(scale, 0, 0, scale, r.left(), r.top())
    return QTransform(scale, 0, 0, -scale, r.left(), r.bottom())


def blocked_by(path: QPainterPath, rects, clear: float) -> bool:
    """Whether `path`, grown by `clear`, touches any of `rects`. Only the rects near its
    bounding box are tested against the grown path (the costly part); the box is grown by
    twice `clear` and a pixel, more than a miter join can reach, so the answer is the same."""
    box = path.boundingRect().adjusted(-2 * clear - 1, -2 * clear - 1, 2 * clear + 1, 2 * clear + 1)
    near = [b for b in rects if box.intersects(b)]
    if not near:
        return False
    if any(path.intersects(b) for b in near):
        return True
    stroker = QPainterPathStroker()   # the band `clear` wide round it (no union: the same)
    stroker.setWidth(clear * 2)
    band = stroker.createStroke(path)
    return any(band.intersects(b) for b in near)


def fit_spines(spines, tf: QTransform, rects, clear: float = 5.0):
    """Each spine as long as it can be without coming within `clear` px of text or a control:
    shortened in steps (its width with it), left out below 6 px."""
    out = []
    for base, angle, length, width, bend, seed in spines:
        ln = length
        while ln >= 6:
            w = width * min(1.0, 0.5 + 0.5 * ln / length)
            if not blocked_by(tf.map(spine_path(base, angle, ln, w, bend)), rects, clear):
                out.append((base, angle, ln, w, bend, seed))
                break
            ln *= 0.85
    return out


def fit_creep(strand, tf: QTransform, rects, clear: float = 4.0):
    """A creep strand up to its first point that would come within `clear` px of text."""
    out = []
    for q, w in strand:
        c = tf.map(q)
        half = w * abs(tf.m11()) / 2
        box = QRectF(c.x() - half - clear, c.y() - half - clear, 2 * (half + clear),
                     2 * (half + clear))
        if any(box.intersects(b) for b in rects):
            break
        out.append((q, w))
    return out


def chitin_zone(r: QRectF, corner: str, scale: float) -> QRectF:
    """Where a corner's chitin can reach (window pixels)."""
    w, h = 150 * scale, (EDGE_RUN + 90) * scale
    if corner == "tl":
        return QRectF(r.left(), r.top(), w, h)
    return QRectF(r.left(), r.bottom() - h, w, h)


def fit_chitin(r: QRectF, rects, scale: float, corners=("tl", "bl")):
    """Each corner's chitin fitted to the room it has: (transform, creep strands, thorns,
    spines) per corner."""
    pieces = []
    for corner in corners:
        seed = 41 if corner == "tl" else 57
        tf = corner_transform(r, corner, scale)
        strands, thorns = corner_creep(seed)
        strands = [fit_creep(s, tf, rects) for s in strands]
        pieces.append((tf, strands, fit_spines(thorns, tf, rects, 3.0),
                       fit_spines(corner_spines(seed), tf, rects)))
    return pieces


def paint_chitin(p: QPainter, pieces, rects, size: QRectF, dpr: float, rim: float) -> None:
    """The fitted chitin over a dim violet light from each corner (cut out under text)."""
    spill = new_layer(size.right() + 1, size.bottom() + 1, dpr)
    q = QPainter(spill)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.setPen(Qt.PenStyle.NoPen)
    for tf, _, _, spines in pieces:
        reach = max([s[2] for s in spines] + [10])
        centre = tf.map(QPointF(reach * 0.3, reach * 0.3))
        radius = (reach * 1.2 + 20) * abs(tf.m11())
        g = QRadialGradient(centre, radius)
        a = min(1.0, SPILL_ALPHA * rim)
        g.setColorAt(0, QColor(SPILL.red(), SPILL.green(), SPILL.blue(), int(255 * a)))
        g.setColorAt(0.5, QColor(SPILL.red(), SPILL.green(), SPILL.blue(), int(255 * a * 0.3)))
        g.setColorAt(1, QColor(SPILL.red(), SPILL.green(), SPILL.blue(), 0))
        q.setBrush(g)
        q.drawEllipse(centre, radius, radius)
    q.end()
    erase(spill, rects, 6)
    p.drawImage(QPointF(0, 0), spill)
    for tf, strands, thorns, spines in pieces:
        p.save()
        p.setTransform(tf, True)
        for s in thorns:
            paint_spine(p, *s, rim=rim * 0.8)
        for s in strands:
            paint_creep(p, s, 3, rim=rim)
        for s in spines:
            paint_spine(p, *s, rim=rim)
        p.restore()


def paint_row_spine(p: QPainter, row: QRectF, rim: float) -> None:
    """A row worth at least 1 divine: a small dark spine with a violet tip, in the margin on
    its left."""
    h = row.height() - 5
    base = QPointF(row.left() - 4.5, row.bottom() - 2.5)
    paint_spine(p, base, -math.pi / 2, h, 5.0, 0.18, 7, rim=rim, tip=True)


def paint_cluster(p: QPainter, box: QRectF, rim: float) -> None:
    """The small spine cluster beside "It That Was Not Found", left of its text."""
    base = QPointF(box.left() - 22, box.bottom() + 1)
    g = QRadialGradient(base + QPointF(0, -12), 26)
    g.setColorAt(0, QColor(SPILL.red(), SPILL.green(), SPILL.blue(), int(40 * rim)))
    g.setColorAt(1, QColor(SPILL.red(), SPILL.green(), SPILL.blue(), 0))
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(base + QPointF(0, -12), 26, 26)
    p.restore()
    for s in cluster_spines(77, base):
        paint_spine(p, *s, rim=rim)


# ---- the flesh --------------------------------------------------------------------------------

FLESH_BODY = QColor(58, 10, 16, 248)        # dried blood
FLESH_GROOVE = QColor(16, 2, 5, 180)
FLESH_RIB = QColor(122, 40, 46)             # the ribs' light side (dim)
FLESH_CORE = QColor(104, 6, 16, 170)        # the faint crimson glow inside
FLESH_LIP = QColor(10, 2, 4, 230)
FLESH_WET = QColor(150, 56, 62, 50)
FLESH_STEP = 3.0                            # the profile's sampling, in px
FLESH_TOP = 0.42                            # the thick part's reach along the top edge, of the width
FLESH_REACH = 300                           # and at most this far (the main window)
FLESH_SIDE = 190                            # down the right edge, in px (at scale 1)
FLESH_CLEAR = 7.0                           # how close to text or a control it may come
SOCKET_R = 13.0                             # the close button's hollow, round its centre
SOCKET_SWELL = SOCKET_R + 13                # the flesh reaches this far round the socket


def ragged_edge(n: int, rnd, amount: float) -> list[float]:
    """A ragged edge's offsets: slow bulges and small tears."""
    ph = [rnd.uniform(0, math.tau) for _ in range(3)]
    return [amount * (0.55 * math.sin(k / 6.5 + ph[0]) + 0.3 * math.sin(k / 2.3 + ph[1])
                      + 0.15 * math.sin(k / 1.1 + ph[2])) + rnd.uniform(-0.5, 0.5) * amount
            for k in range(n)]


def flesh_profile(w: float, h: float, scale: float = 1.0) -> tuple[list[float], list[float]]:
    """The flesh's wanted thickness, every FLESH_STEP px: along the top edge from the left
    (0 until the thick part, a thin tail before it), and down the right edge from the top."""
    reach = min(w * FLESH_TOP, FLESH_REACH)
    top = []
    for k in range(int(w / FLESH_STEP) + 1):
        d = w - k * FLESH_STEP                     # distance from the right corner
        f = max(0.0, 1 - d / reach)
        lobes = 1 + 0.3 * math.sin(d / 14.0 + 1.3) + 0.14 * math.sin(d / 6.1)
        thick = 2 + 46 * scale * f ** 0.75 * max(0.45, lobes)
        tail = max(0.0, 1 - (d - reach) / (w * 0.14)) * 3.5 if d > reach else 0.0
        top.append(thick if d <= reach else tail)
    side, run = [], FLESH_SIDE * scale
    for k in range(int(h / FLESH_STEP) + 1):
        y = k * FLESH_STEP
        f = max(0.0, 1 - y / run)
        side.append(2 + 32 * scale * f ** 1.15 * (1 + 0.2 * math.sin(y / 9.0)) if f > 0 else
                    max(0.0, 2.5 - (y - run) / 20))
    return top, side


def fit_profile(want: list[float], limit: list[float], slope: float = 1.3) -> list[float]:
    """The wanted thickness, never above the limit, the limit eased so the edge slopes
    (at most `slope` px of thickness per px) instead of stepping round a label."""
    eased = list(limit)
    n = len(eased)
    for i in range(1, n):
        eased[i] = min(eased[i], eased[i - 1] + slope * FLESH_STEP)
    for i in range(n - 2, -1, -1):
        eased[i] = min(eased[i], eased[i + 1] + slope * FLESH_STEP)
    return [max(0.0, min(a, b)) for a, b in zip(want, eased)]


def flesh_zone(r: QRectF, scale: float) -> QRectF:
    """Where the flesh can reach (window pixels)."""
    reach = min(r.width() * FLESH_TOP, FLESH_REACH) + r.width() * 0.14 + 20
    return QRectF(r.right() - reach, r.top(), reach, FLESH_SIDE * scale + 60)


def flesh_fit(r: QRectF, rects, cbox: QRectF | None, scale: float):
    """The flesh's profile for this window: the wanted thickness, swollen round the socket,
    never closer than FLESH_CLEAR to the text and controls below and left of it (the close
    button excepted: it sits in the flesh)."""
    top, side = flesh_profile(r.width(), r.height(), scale)
    step, clear = FLESH_STEP, FLESH_CLEAR
    if cbox is not None:     # the socket's swelling: the flesh reaches round it
        c, rad = cbox.center() - r.topLeft(), SOCKET_SWELL
        for k in range(len(top)):
            dx = k * step - c.x()
            if abs(dx) < rad:
                top[k] = max(top[k], c.y() + math.sqrt(rad * rad - dx * dx))
        for k in range(len(side)):
            dy = k * step - c.y()
            if abs(dy) < rad:
                side[k] = max(side[k], r.width() - c.x() + math.sqrt(rad * rad - dy * dy))
    big = 10_000.0
    top_limit, side_limit = [big] * len(top), [big] * len(side)
    for x in rects:
        x = x.translated(-r.left(), -r.top())
        for k in range(len(top)):
            if x.left() - clear <= k * step <= x.right() + clear:
                top_limit[k] = min(top_limit[k], x.top() - clear)
        for k in range(len(side)):
            if x.top() - clear <= k * step <= x.bottom() + clear:
                side_limit[k] = min(side_limit[k], r.width() - x.right() - clear)
    return fit_profile(top, top_limit), fit_profile(side, side_limit)


def flesh_bounds(zone: QRectF, r: QRectF) -> QRect:
    """What the flesh's picture covers: the window's width (its soft shading darkens the
    border's whole top edge) down to the bottom of its zone."""
    return QRectF(0, 0, r.right() + 1, min(zone.bottom() + 40, r.bottom()) + 1).toAlignedRect()


def flesh_shape(w: float, h: float, top: list[float], side: list[float],
                seed: int = 23) -> QPainterPath:
    """The flesh's outline from its fitted profile (its ragged edge included), w x h."""
    rnd = random.Random(seed)
    xs = [k * FLESH_STEP for k in range(len(top))]
    ys = [k * FLESH_STEP for k in range(len(side))]
    tear_top, tear_side = ragged_edge(len(xs), rnd, 1.8), ragged_edge(len(ys), rnd, 1.6)
    band = QPainterPath(QPointF(-2, -2))
    band.lineTo(QPointF(w + 2, -2))
    for x, t, tear in reversed(list(zip(xs, top, tear_top))):
        band.lineTo(QPointF(x, max(0.0, t + tear * min(1.0, t / 8)) if t > 0.5 else -1))
    band.closeSubpath()
    tongue = QPainterPath(QPointF(w + 2, -2))
    for y, s, tear in zip(ys, side, tear_side):
        tongue.lineTo(QPointF(w - (max(0.0, s + tear * min(1.0, s / 8)) if s > 0.5 else -1), y))
    tongue.lineTo(QPointF(w + 2, h + 2))
    tongue.closeSubpath()
    return band.united(tongue)


def flesh_image(w: float, h: float, top: list[float], side: list[float], dpr: float,
                seed: int = 23) -> QImage:
    """The flesh for a w x h window from its fitted profile: a ragged, ribbed membrane along
    the top edge and down the right, the colour of dried blood, a faint crimson glow inside."""
    rnd = random.Random(seed)
    step = FLESH_STEP
    xs = [k * step for k in range(len(top))]
    ys = [k * step for k in range(len(side))]
    shape = flesh_shape(w, h, top, side, seed)
    rnd.random()   # the shape's tears came from its own generator

    def t_at(x):  # thickness along the top at x
        return top[max(0, min(len(top) - 1, int(round(x / step))))]

    def s_at(y):
        return side[max(0, min(len(side) - 1, int(round(y / step))))]

    def lay(paint):
        img = new_layer(w, h, dpr)
        q = QPainter(img)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint(q)
        q.end()
        return img

    def fill(q, colour):
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(colour)
        q.drawPath(shape)

    shadow = lay(lambda q: (q.translate(0, 2.0), fill(q, QColor(0, 0, 0, 170))))
    body = lay(lambda q: fill(q, FLESH_BODY))

    def inner(q):   # a narrower core along the membrane, for the faint glow inside
        core = QPainterPath(QPointF(xs[0], 0))
        for x, t in zip(xs, top):
            core.lineTo(QPointF(x, t * 0.45))
        for y, s in zip(ys, side):
            core.lineTo(QPointF(w - s * 0.45, y))
        core.lineTo(QPointF(w, 0))
        core.closeSubpath()
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(FLESH_CORE)
        q.drawPath(core)
    glow = blur(lay(inner), 4 * dpr)

    def ribs(q):
        q.setClipPath(shape)
        x = rnd.uniform(0, 4)
        while x < w + 8:      # across the top band: curved ribs, leaning towards the corner
            t = t_at(min(x, w))
            if t > 3:
                t *= rnd.uniform(0.6, 0.85)
                lean = 3 + t * 0.8
                path = QPainterPath(QPointF(x - lean * 0.3, -2))
                path.quadTo(QPointF(x + lean * 0.35, t * 0.45), QPointF(x + lean, t))
                heavy = rnd.uniform(0.6, 1.4)
                rib = QColor(FLESH_RIB)
                rib.setAlpha(int(40 + 40 * rnd.random()))
                for colour, wd, dx in ((FLESH_GROOVE, 1.4 * heavy, 0.0), (rib, 0.7 * heavy, 1.1)):
                    q.setPen(QPen(colour, wd, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    q.drawPath(path.translated(dx, 0))
            x += rnd.uniform(5, 11)
        y = rnd.uniform(4, 10)
        while y < h:          # down the right edge: ribs across it
            s_ = s_at(y)
            if s_ > 3:
                s_ *= rnd.uniform(0.6, 0.85)
                path = QPainterPath(QPointF(w + 2, y - 2))
                path.quadTo(QPointF(w - s_ * 0.5, y + 1.5), QPointF(w - s_, y + 2 + s_ * 0.5))
                rib = QColor(FLESH_RIB)
                rib.setAlpha(65)
                for colour, wd, dy in ((FLESH_GROOVE, 1.4, 0.0), (rib, 0.7, 1.1)):
                    q.setPen(QPen(colour, wd, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    q.drawPath(path.translated(0, dy))
            y += rnd.uniform(5, 10)

    def rim(q):       # the ragged edge: a dark lip and a faint wet highlight just inside it
        q.setBrush(Qt.BrushStyle.NoBrush)
        q.setPen(QPen(FLESH_LIP, 1.3))
        q.drawPath(shape)
        q.setPen(QPen(FLESH_WET, 0.7))
        q.drawPath(shape.translated(-0.6, -0.9))
    out = new_layer(w, h, dpr)
    for part in (blur(shadow, 3 * dpr), body, glow, lay(ribs), lay(rim)):
        over(out, part)
    return out


def paint_socket(p: QPainter, centre: QPointF, hover: bool) -> None:
    """The close button's socket: a dark hollow grown into the flesh, its upper left wall in
    shadow, a lit lip at its lower right; on hover a faint crimson glow round its wall (the
    middle, under the X, stays dark)."""
    r = SOCKET_R
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    swell = QRadialGradient(centre, r + 6)          # the flesh swelling round it
    swell.setColorAt(0.6, QColor(90, 18, 24, 120))
    swell.setColorAt(1, QColor(90, 18, 24, 0))
    p.setBrush(swell)
    p.drawEllipse(centre, r + 6, r + 6)
    g = QRadialGradient(centre + QPointF(0.8, 1.0), r)
    g.setColorAt(0, QColor(6, 2, 3))
    g.setColorAt(0.62, QColor(10, 3, 5))
    g.setColorAt(1, QColor(34, 8, 12))
    p.setBrush(g)
    p.drawEllipse(centre, r, r)
    if hover:
        h = QRadialGradient(centre, r)
        h.setColorAt(0.5, QColor(170, 24, 40, 0))
        h.setColorAt(0.82, QColor(170, 24, 40, 105))
        h.setColorAt(1, QColor(170, 24, 40, 40))
        p.setBrush(h)
        p.drawEllipse(centre, r, r)
    shade = QPainterPath()                          # the upper left wall in shadow
    shade.addEllipse(centre, r, r)
    cut = QPainterPath()
    cut.addEllipse(centre + QPointF(2.2, 2.6), r, r)
    p.setBrush(QColor(0, 0, 0, 150))
    p.drawPath(shade.subtracted(cut))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(4, 1, 2, 230), 1.4))
    p.drawEllipse(centre, r, r)
    lip = QPainterPath()                            # the lit lip, lower right
    box = QRectF(centre.x() - r - 0.8, centre.y() - r - 0.8, 2 * r + 1.6, 2 * r + 1.6)
    lip.arcMoveTo(box, -100)
    lip.arcTo(box, -100, 120)
    p.setPen(QPen(QColor(200, 80, 84, 150 if hover else 90), 0.9, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap))
    p.drawPath(lip)
    p.restore()


# ---- a window's frame -------------------------------------------------------------------------

def close_button(window: QWidget) -> QAbstractButton | None:
    """The window's own close button ("✕"), which sits in the flesh's socket."""
    for b in window.findChildren(QAbstractButton, "closeButton"):
        if b.isVisible() and b.window() is window:
            return b
    return None


def anim(window) -> dict:
    return getattr(window, "breach_anim", None) or REST


class _Frame:
    """One window's cached frame, in three parts with keys of their own, so a change in one
    corner never redraws the others: the stone fill and the border (the window's size), the
    flesh (and the text and controls near it, and the close button), the chitin (and the text
    near the two left corners). The chitin is kept lit (`chitin`); while the opening or a
    search's glow plays, one more picture (dark, or at the glow's peak) is drawn once and the
    frames cross-fade between the two, then it is dropped."""
    __slots__ = ("key", "fill", "border", "flesh", "flesh_key", "chitin", "chitin_key", "pieces",
                 "rects", "shape", "inner", "extra", "extra_rim", "flesh_at", "chitin_at")

    def __init__(self):
        self.key = self.flesh_key = self.chitin_key = None
        self.shape = QPainterPath()
        self.inner = QPainterPath()
        self.fill = self.border = self.flesh = self.chitin = self.extra = None
        self.extra_rim = None
        self.flesh_at = self.chitin_at = QRect()   # where the cropped pictures go
        self.pieces = []
        self.rects = []


def _window_of(p: QPainter):
    device = p.device()
    return device if isinstance(device, QWidget) else None


def paint_frame(p: QPainter, rect: QRectF, t, opacity: float = 1.0, fill: str | None = None,
                edge: str | None = None) -> None:
    """An in-game window's stone frame (ingame.paint_frame hands over to it in Breach). A
    frame inside a window (the price estimate's box) is a plain stone card with its edge."""
    window = _window_of(p)
    r = QRectF(rect)
    if window is None or fill is not None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), t.radius_control, t.radius_control)
        p.setOpacity(max(0.0, min(1.0, opacity)))
        p.fillPath(path, QColor(fill or t.surface))
        p.setOpacity(1.0)
        p.setPen(QPen(QColor(edge or t.edge), 1))
        p.drawPath(path)
        p.restore()
        return
    dpr = window.devicePixelRatioF()
    scale = scale_of(r.width(), r.height())
    band = band_of(scale)
    close = close_button(window) if scale else None
    cbox = (QRectF(close.rect().translated(close.mapTo(window, QPoint(0, 0))))
            if close is not None else None)
    zones = ([chitin_zone(r, "tl", scale), chitin_zone(r, "bl", scale), flesh_zone(r, scale)]
             if scale else [])
    rects = keep_out(window, zones)
    others = [x for x in rects if cbox is None or not x.intersects(cbox)]
    extras = getattr(window, "breach_extras", None)
    extras = extras() if callable(extras) else {}
    marks = [m for m in extras.get("marks", ())]
    blocks = others + [QRectF(m.left() - 8, m.top() + 2, 7, m.height() - 4) for m in marks]
    a = anim(window)
    cache: _Frame = window.__dict__.setdefault("_breach_frame", _Frame())
    geometry = (r.x(), r.y(), r.width(), r.height(), dpr, scale)
    changed = False
    if cache.key != geometry:          # the size: the fill, the border's shape and stone
        changed = cache.key is not None
        cache.key = geometry
        cache.flesh_key = cache.chitin_key = None
        outer, inner = border_paths(r, band)
        shape = cache.shape = _closed(outer)
        cache.inner = _closed(inner)
        cache.fill = new_layer(r.right() + 1, r.bottom() + 1, dpr)
        q = QPainter(cache.fill)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setClipPath(shape)
        q.fillRect(r, tile_brush("stone", r.topLeft()))
        q.end()
        cache.border = new_layer(r.right() + 1, r.bottom() + 1, dpr)
        q = QPainter(cache.border)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        q.setClipPath(shape)
        paint_border(q, r, outer, inner, band, dpr)
        q.end()
    if scale:
        fz = zones[2]
        near = [x for x in others if x.intersects(fz)]
        fkey = (signature(near), signature([cbox]) if cbox else None)
        if cache.flesh_key != fkey:    # the flesh, fitted round what is near it
            changed = changed or cache.flesh_key is not None
            cache.flesh_key = fkey
            top, side = flesh_fit(r, near, cbox, scale)
            at = cache.flesh_at = flesh_bounds(fz, r)
            cache.flesh = new_layer(at.width(), at.height(), dpr)
            q = QPainter(cache.flesh)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            q.translate(-at.x(), -at.y())
            q.setClipPath(cache.shape)
            q.drawImage(r.topLeft(), flesh_image(r.width(), r.height(), top, side, dpr))
            q.end()
        corners = zones[0].united(zones[1])
        cnear = [x for x in blocks if x.intersects(corners)]
        ckey = signature(cnear)
        if cache.chitin_key != ckey:   # the chitin, fitted round what is near the corners
            changed = changed or cache.chitin_key is not None
            cache.chitin_key = ckey
            cache.pieces = fit_chitin(r, cnear, scale)
            cache.rects = cnear
            cache.chitin_at = chitin_bounds(cache.pieces, corners, r)
            cache.chitin = cache.extra = None
            cache.extra_rim = None
    else:
        cache.flesh = cache.chitin = cache.extra = None
        cache.pieces, cache.rects = [], []
    if changed:
        window.update()   # found during a paint that may have covered only a part
    rim = a["lit"] * a["glow"]
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    fade = max(0.0, min(1.0, opacity))
    p.setClipPath(cache.shape)
    if a["stone"] < 1:   # the opening: dark first, the stone fading in over it
        p.setOpacity(fade)
        p.fillRect(r, QColor(DARK))
    p.setOpacity(fade * a["stone"])
    p.drawImage(QPointF(0, 0), cache.fill)
    p.setOpacity(a["stone"])
    p.drawImage(QPointF(0, 0), cache.border)
    if cache.flesh is not None:
        p.drawImage(QPointF(cache.flesh_at.topLeft()), cache.flesh)
    p.setOpacity(1.0)
    if cache.pieces:
        _draw_chitin(p, cache, r, dpr, rim)
    if edge:   # an item tooltip's rarity colour, along the border's inner edge
        p.setPen(QPen(QColor(edge), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(cache.inner)
    if cbox is not None:
        paint_socket(p, cbox.center(), close.underMouse())
    clip = extras.get("clip")
    if marks:
        p.save()
        if clip is not None:
            p.setClipRect(clip.adjusted(-10, 0, 0, 0))
        for m in marks:
            paint_row_spine(p, m, rim)
        p.restore()
    if extras.get("cluster") is not None and scale:
        paint_cluster(p, extras["cluster"], rim)
    p.restore()


def chitin_bounds(pieces, zones: QRectF, r: QRectF) -> QRect:
    """What the fitted chitin and its violet light can cover: its zones and each corner's
    light (as paint_chitin draws it), within the window."""
    box = QRectF(zones)
    for tf, _, _, spines in pieces:
        reach = max([s[2] for s in spines] + [10])
        centre = tf.map(QPointF(reach * 0.3, reach * 0.3))
        radius = (reach * 1.2 + 20) * abs(tf.m11())
        box = box.united(QRectF(centre.x() - radius, centre.y() - radius, 2 * radius, 2 * radius))
    return box.adjusted(-2, -2, 2, 2).intersected(QRectF(0, 0, r.right() + 1, r.bottom() + 1)) \
        .toAlignedRect()


def _chitin_layer(cache: _Frame, r: QRectF, dpr: float, rim: float) -> QImage:
    at = cache.chitin_at
    img = new_layer(at.width(), at.height(), dpr)
    q = QPainter(img)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.translate(-at.x(), -at.y())
    paint_chitin(q, cache.pieces, cache.rects, r, dpr, rim)
    q.end()
    return img


def _draw_chitin(p: QPainter, cache: _Frame, r: QRectF, dpr: float, rim: float) -> None:
    """The chitin at rim light `rim`. At rest (1) the kept lit picture; between 0 and 1 a
    cross-fade from the dark picture to it, above 1 from it to the glow's peak (the rim light
    is linear in `rim`, so the fade is the picture at that light). The extra picture is drawn
    once per animation and dropped when the light is back at rest."""
    if cache.chitin is None:
        cache.chitin = _chitin_layer(cache, r, dpr, 1.0)
    rim = round(rim, 3)
    if abs(rim - 1.0) < 1e-3:
        cache.extra = cache.extra_rim = None
        p.drawImage(QPointF(cache.chitin_at.topLeft()), cache.chitin)
        return
    want = 0.0 if rim < 1 else GLOW_PEAK
    if cache.extra is None or cache.extra_rim != want:
        cache.extra, cache.extra_rim = _chitin_layer(cache, r, dpr, want), want
    if rim < 1:
        low, high, t = cache.extra, cache.chitin, max(0.0, rim)
    else:
        low, high, t = cache.chitin, cache.extra, min(1.0, (rim - 1.0) / (GLOW_PEAK - 1.0))
    at = QPointF(cache.chitin_at.topLeft())
    p.drawImage(at, low)
    p.setOpacity(t)
    p.drawImage(at, high)
    p.setOpacity(1.0)


# ---- motion -----------------------------------------------------------------------------------

def _set(window, **parts) -> None:
    state = dict(anim(window))
    state.update(parts)
    window.breach_anim = state
    try:
        window.update()
    except RuntimeError:
        pass


def open_window(window) -> None:
    """The opening (OPEN_MS): the stone fades in from dark over the first 60 %, the spines'
    rim light comes up from dark from 20 % on. With Reduce motion: drawn at rest at once."""
    from . import festive

    def frame(progress: float) -> None:
        f = max(0.0, min(1.0, (progress - 0.2) / 0.8))
        _set(window, stone=max(0.0, min(1.0, progress / 0.6)), lit=1 - (1 - f) ** 2)
    festive.play(("breach-open", id(window)), window, OPEN_MS, frame)


def search_glow(window) -> None:
    """A search started: the spines' rim light swells to GLOW_PEAK and settles (GLOW_MS)."""
    from . import festive

    def frame(progress: float) -> None:
        _set(window, glow=1.0 + (GLOW_PEAK - 1.0) * math.sin(math.pi * max(0.0, min(1.0, progress))))
    festive.play(("breach-glow", id(window)), window, GLOW_MS, frame)


# ---- the main window, cards, the menu, the wheel ------------------------------------------------

def paint_backdrop(widget: QWidget, p: QPainter, t, rect: QRectF) -> None:
    """The main window's background: the stone, the flesh at the window's top right and the
    chitin at the page area's bottom left (beside the menu), both off every text and card."""
    window = widget
    fill_stone(p, rect, window.devicePixelRatioF())
    r = QRectF(window.rect())
    if r.width() < 400:
        return
    pages = window.findChild(QWidget, "pageArea")
    area = QRectF(pages.geometry()) if pages is not None and pages.isVisible() else r
    dpr = window.devicePixelRatioF()
    cache: _Frame = window.__dict__.setdefault("_breach_frame", _Frame())
    if live_resize.live(window) is not None and _drag_backdrop(p, cache, r, dpr):
        return
    zones = [flesh_zone(r, 1.0), chitin_zone(area, "bl", 0.8)]
    rects = keep_out(window, zones)
    key = ("main", r.width(), r.height(), area.left(), dpr, signature(rects))
    if cache.key != key:
        cache.key = key
        cache.flesh = new_layer(r.width(), r.height(), dpr)
        q = QPainter(cache.flesh)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, side = flesh_fit(r, rects, None, 1.0)
        q.drawImage(QPointF(0, 0), flesh_image(r.width(), r.height(), top, side, dpr))
        pieces = fit_chitin(QRectF(area.left() - 4, area.top(), area.width(), area.height()),
                            rects, 0.8, corners=("bl",))
        paint_chitin(q, pieces, rects, r, dpr, 1.0)
        q.end()
        if cache.chitin_key is not None:
            widget.update()   # found during a paint that may have covered only a part
        cache.chitin_key = key
    p.drawImage(QPointF(0, 0), cache.flesh)


def _drag_backdrop(p: QPainter, cache: _Frame, r: QRectF, dpr: float) -> bool:
    """While the window's edge is dragged (1.0.17.2): the last drawn flesh, kept in the top
    right corner, and the last drawn chitin, in the bottom left, both at 1:1. False when there
    is no picture to use (never painted, or the theme or screen scale changed)."""
    if cache.flesh is None or cache.key is None or cache.key[0] != "main" \
            or cache.flesh.devicePixelRatio() != dpr:
        return False
    ow, oh = cache.key[1], cache.key[2]
    band = min(flesh_zone(QRectF(0, 0, ow, oh), 1.0).bottom() + 40, oh)
    left = ow / 2
    for at, src in (
            (QPointF(r.width() - ow, 0), QRectF(0, 0, ow, band)),             # the flesh
            (QPointF(0, r.height() - oh + band), QRectF(0, band, left, oh - band)),   # the chitin
            (QPointF(r.width() - ow + left, band), QRectF(left, band, ow - left, oh - band))):
        if not src.isEmpty():
            p.drawImage(at, cache.flesh, QRectF(src.x() * dpr, src.y() * dpr,
                                                src.width() * dpr, src.height() * dpr))
    return True


EDGE_SEED = 31


def paint_card_edge(widget: QWidget, p: QPainter, t) -> None:
    """A card's stone edge: a thin chipped border of the border stone, lit from the top left
    (cached per size)."""
    from .kit import paint_sized
    w, h = widget.width(), widget.height()
    if w < 24 or h < 18:
        return

    def draw(q: QPainter, w_: float, h_: float) -> None:
        r = QRectF(0, 0, w_, h_)
        band = band_of(1.0, thin=True)
        outer, inner = border_paths(r, band, EDGE_SEED + int(w_ + h_) % 7)
        paint_border(q, r, outer, inner, band, widget.devicePixelRatioF(), shadow=False)
    paint_sized(widget, p, f"breach-edge:{t.key}", draw)


NAV_EDGE = 5.0


def paint_nav(widget: QWidget, p: QPainter, t) -> None:
    """The menu: darker stone and a stone edge down its right side, towards the pages, its
    inner side a little chipped (cached per size)."""
    from .kit import paint_sized

    def draw(q: QPainter, w_: float, h_: float) -> None:
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.fillRect(QRectF(0, 0, w_, h_), tile_brush("stone"))
        q.fillRect(QRectF(0, 0, w_, h_), QColor(0, 0, 0, 70))
        rnd = random.Random(19)
        n = int(h_ / 2.5) + 2
        dents = chips(n, rnd, 22, (0.8, 2.0), (2, 5))
        bumps = wobble(n, rnd, 0.9)
        strip = QPainterPath(QPointF(w_, -1))
        for k in range(n):
            strip.lineTo(QPointF(w_ - NAV_EDGE - bumps[k] + dents[k], k * 2.5))
        strip.lineTo(QPointF(w_, h_ + 1))
        strip.closeSubpath()
        q.fillPath(strip, tile_brush("border"))
        g = QLinearGradient(w_ - NAV_EDGE - 1, 0, w_, 0)
        g.setColorAt(0, QColor(255, 255, 255, 30))
        g.setColorAt(1, QColor(0, 0, 0, 80))
        q.fillPath(strip, g)
        q.setPen(QPen(QColor(6, 5, 8, 220), 1.2))
        q.drawPath(strip)
    paint_sized(widget, p, f"breach-nav:{t.key}", draw)


WHEEL_RIM = 11.0
"""The regex wheel's stone ring, outside the slices, at 100 % (the slices' edge to its outside;
the wheel's widget leaves 16 px round the slices)."""
WHEEL_HOVER_ALPHA = 0.82
"""The hovered slice's deep violet over its stone (the grain faintly through)."""
WHEEL_GAP = QColor(4, 3, 6)
"""The cuts between the wheel's stone slices (the window's background colour vanishes on the
stone)."""
WHEEL_GAP_LIP = QColor(255, 255, 255, 22)
_WHEEL_PATHS: dict = {}


def _wheel_paths(centre: QPointF, inner: float, outer: float, k: float):
    """The ring's outer edge (chipped), its inner edge (uneven) and a few cracks, cached by
    size: the wheel repaints on every hover."""
    key = (round(centre.x(), 1), round(centre.y(), 1), round(inner, 1), round(outer, 1))
    if key in _WHEEL_PATHS:
        return _WHEEL_PATHS[key]
    rnd = random.Random(13)
    n = max(96, int(math.tau * outer / 2.5))
    f = max(0.6, k)
    out_d = [0.3 + abs(v) + c for v, c in zip(wobble(n, rnd, 0.6 * f),
                                              chips(n, rnd, 26, (1.4 * f, 3.2 * f), (2, 5)))]
    in_d = [v + b for v, b in zip(wobble(n, rnd, 0.9 * f),
                                  chips(n, rnd, 24, (0.6 * f, 1.6 * f), (2, 4)))]
    outer_pts, inner_pts = [], []
    for i in range(n):
        a = math.tau * i / n
        cs, sn = math.cos(a), math.sin(a)
        ro, ri = outer - out_d[i], inner + in_d[i]
        outer_pts.append(centre + QPointF(cs * ro, sn * ro))
        inner_pts.append(centre + QPointF(cs * ri, sn * ri))
    ring, hole = _closed(QPolygonF(outer_pts)), _closed(QPolygonF(inner_pts))
    cracks = []
    for share in (0.07, 0.31, 0.46, 0.63, 0.88):
        a = math.tau * (share + rnd.uniform(-0.02, 0.02))
        depth = (outer - inner) * rnd.uniform(0.45, 0.8)
        d, wiggle = 0.5, 0.0
        path = QPainterPath()
        for j in range(12):
            r = outer - d
            q = centre + QPointF(math.cos(a + wiggle) * r, math.sin(a + wiggle) * r)
            path.moveTo(q) if j == 0 else path.lineTo(q)
            if d >= depth:
                break
            d = min(depth, d + rnd.uniform(1.3, 2.2) * f)
            wiggle += rnd.uniform(-1.4, 1.4) * f / max(outer, 1.0)
        cracks.append(path)
    if len(_WHEEL_PATHS) > 8:
        _WHEEL_PATHS.clear()
    _WHEEL_PATHS[key] = found = (ring, hole, ring.subtracted(hole), cracks)
    return found


def paint_wheel_disc(p: QPainter, centre: QPointF, radius: float) -> None:
    """The regex wheel's stone behind its slices and gaps."""
    disc = QPainterPath()
    disc.addEllipse(centre, radius, radius)
    p.fillPath(disc, tile_brush("stone"))


def paint_wheel_slice(p: QPainter, path: QPainterPath, hover: str | None = None) -> None:
    """A slice of the regex wheel on the stone; `hover`: its deep violet, the grain faintly
    through (the labels on it: tests/test_theme_breach.py's contrast check)."""
    p.fillPath(path, tile_brush("stone"))
    if hover:
        colour = QColor(hover)
        colour.setAlphaF(WHEEL_HOVER_ALPHA)
        p.fillPath(path, colour)


def paint_wheel_gaps(p: QPainter, path: QPainterPath, width: float) -> None:
    """A slice's cut: near-black, with a faint light lip just inside it (lit from the top
    left)."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(WHEEL_GAP_LIP, max(1.0, width * 0.25)))
    p.drawPath(path.translated(width * 0.45, width * 0.45))
    p.setPen(QPen(WHEEL_GAP, width))
    p.drawPath(path)


def paint_wheel_rim(p: QPainter, centre: QPointF, inner: float, scale: float) -> None:
    """The regex wheel's chunky stone ring, from `inner` (the slices' outer edge) out by
    WHEEL_RIM: the window border's stone, chipped outside, uneven inside, lit from the top
    left, a few cracks, its shadow on the slices below it."""
    k = scale
    outer = inner + WHEEL_RIM * k
    ring, hole, stone, cracks = _wheel_paths(centre, inner - 1.0 * k, outer, k)
    box = QRectF(centre.x() - outer, centre.y() - outer, 2 * outer, 2 * outer)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setClipPath(hole)   # its shadow on the slices: a soft dark band inside the inner edge
    for width, alpha in ((7.0, 40), (4.0, 60), (2.0, 90)):
        p.setPen(QPen(QColor(0, 0, 0, alpha), width * k))
        p.drawPath(hole.translated(0.8 * k, 1.0 * k))
    p.setClipping(False)
    p.fillPath(stone, tile_brush("border"))
    g = QLinearGradient(box.topLeft(), box.bottomRight())
    g.setColorAt(0, QColor(255, 255, 255, 38))
    g.setColorAt(0.45, QColor(255, 255, 255, 0))
    g.setColorAt(0.55, QColor(0, 0, 0, 0))
    g.setColorAt(1, QColor(0, 0, 0, 110))
    p.fillPath(stone, g)
    p.setClipPath(stone)   # the bevel across the band: light at the outside, dark inside
    rg = QRadialGradient(centre, outer)
    span = (outer - inner) / outer
    rg.setColorAt(max(0.0, 1 - span * 1.1), QColor(0, 0, 0, 70))
    rg.setColorAt(1 - span * 0.45, QColor(0, 0, 0, 0))
    rg.setColorAt(1, QColor(255, 255, 255, 30))
    p.fillPath(stone, rg)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for crack in cracks:
        p.setPen(QPen(QColor(255, 255, 255, 30), 0.6 * k))
        p.drawPath(crack.translated(0.6 * k, 0.6 * k))
        p.setPen(QPen(QColor(8, 7, 10, 220), 0.95 * k))
        p.drawPath(crack)
    hi = QLinearGradient(box.topLeft(), box.bottomRight())
    hi.setColorAt(0, QColor(255, 255, 255, 60))
    hi.setColorAt(0.5, QColor(255, 255, 255, 0))
    p.setPen(QPen(QBrush(hi), 0.8 * k))
    p.drawPath(ring.translated(0.9 * k, 0.9 * k))
    p.setClipping(False)
    p.setPen(QPen(QColor(6, 5, 8, 235), 1.2 * k))
    p.drawPath(ring)
    p.setPen(QPen(QColor(6, 5, 8, 210), 1.3 * k))
    p.drawPath(hole)
    p.restore()


# ---- Settings > Appearance's thumbnails ---------------------------------------------------------

def paint_mini_frame(p: QPainter, r: QRectF, scale: float, flesh: bool = True,
                     chitin: str = "bl") -> None:
    """A tiny stone frame for a thumbnail: the stone, a thin border, a chitin corner (`chitin`:
    "tl", "bl" or "") and the flesh corner at the top right."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    band = {k: v * 0.36 for k, v in BORDER.items()}
    outer, inner = border_paths(r, band, 7)
    p.setClipPath(_closed(outer))
    p.fillRect(r, tile_brush("stone"))
    p.setClipping(False)
    dpr = p.device().devicePixelRatioF() if p.device() is not None else 2.0
    paint_border(p, r, outer, inner, band, dpr, shadow=False)
    if chitin:
        pieces = fit_chitin(r, [], scale, corners=(chitin,))
        for tf, strands, thorns, spines in pieces:
            p.save()
            p.setTransform(tf, True)
            for s in spines[:8]:
                paint_spine(p, *s)
            for s in strands:
                paint_creep(p, s, 3)
            p.restore()
    if flesh:
        top, side = flesh_profile(r.width(), r.height(), scale)
        top = [min(v, r.height() * 0.4) for v in top]
        p.drawImage(r.topLeft(), flesh_image(r.width(), r.height(), top, side, dpr))
    p.restore()


def paint_preview(p: QPainter, w: float, h: float, t, nav: QRectF, panels: list[QRectF]) -> None:
    """The main window's thumbnail in Breach: the stone page, the menu's stone edge, each
    panel's stone edge, the chitin at the page's bottom left and the flesh at the top right."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    page = QRectF(nav.right(), 0, w - nav.right(), h)
    for r in panels:
        band = {k: v * 0.3 for k, v in BORDER.items()}
        outer, inner = border_paths(r, band, 3)
        paint_border(p, r, outer, inner, band, 2.0, shadow=False)
    p.fillRect(QRectF(nav.right() - 2.5, 0, 2.5, h), tile_brush("border"))
    p.fillRect(QRectF(nav.right() - 0.8, 0, 0.8, h), QColor(6, 5, 8, 220))
    for tf, strands, thorns, spines in fit_chitin(page, [], 0.34, corners=("bl",)):
        p.save()
        p.setTransform(tf, True)
        for s in spines[:8]:
            paint_spine(p, *s)
        for s in strands:
            paint_creep(p, s, 3)
        p.restore()
    top, side = flesh_profile(w, h, 0.36)
    p.drawImage(QPointF(0, 0), flesh_image(w, h, [min(v, 16) for v in top], side, 2.0))
    p.restore()
