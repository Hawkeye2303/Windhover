"""Shared components for every page and window (docs/ui.md).

A page is built from these and never asks which theme is active: each component reads the
tokens of the theme of its window (`themes.theme_of`) when it is polished, and again when the
window's style sheet changes (a theme switch), so a switch needs no restart and loses nothing.

- Text gets a font *role* (`font_role`): page title, heading, figures, mono ...; the theme
  decides family, size and style. Colours come from the style sheet (ui/styles.py) by `role`.
- Panel, Heading, PageHeader, Tabs, Segmented, Chip, Mark, NumberTile, Gauge, NoteField,
  BaselineRow, Backdrop painting; the charts are in ui/charts.py.

Painted backgrounds, plates and glows are cached in QPixmapCache (size-limited, least recently
used first): nothing is redrawn unless its size or theme changed. No timers, no animations.
"""
import html
import math
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Iterable

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetricsF, QIcon, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QPixmapCache, QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QBoxLayout, QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLayout,
    QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from . import live_resize, themes
from .themes import Theme, theme_of
from .widgets import Label

QPixmapCache.setCacheLimit(16 * 1024)   # KB: plates and backdrops; least recently used go first

_SYNC_EVENTS = (QEvent.Type.Polish, QEvent.Type.StyleChange)


# ---- font roles ---------------------------------------------------------------------------

def font_scale_of(widget: QWidget) -> float:
    """The text size a part of a page asks for (set_font_scale): 1.0 unless an ancestor in
    the same window has one."""
    w = widget
    while w is not None:
        value = w.property("fontScale")
        if value:
            return float(value)
        if w.isWindow():
            break
        w = w.parentWidget()
    return 1.0


def role_font(widget: QWidget, role: str) -> QFont:
    """The theme's font for `role`, scaled by the part's font scale (font_scale_of)."""
    font = theme_of(widget).font(role)
    scale = font_scale_of(widget)
    if abs(scale - 1.0) > 1e-3:
        font = QFont(font)
        if font.pixelSize() > 0:
            font.setPixelSize(max(8, round(font.pixelSize() * scale)))
        else:
            font.setPointSizeF(font.pointSizeF() * scale)
    return font


TEXT_SCALE_MAX = 1.2
"""Text grows with the window up to this (v0.44.1, the Build page; v0.53.0 Find upgrades)."""


def text_scale(width: float, height: float) -> float:
    """How much a part's text grows for the room it has: 1.0 up to about 1280×720, the
    smaller of height / 720 and width / 1280 above, at most TEXT_SCALE_MAX. One rule for the
    Build page and Find upgrades, from the available size (never from a size the layout
    produced, v0.44.2)."""
    return max(1.0, min(TEXT_SCALE_MAX, height / 720, width / 1280))


def set_font_scale(root: QWidget, scale: float) -> bool:
    """Let the text under `root` grow with the window (v0.44.1, the Build page's right
    column): every font role under it is scaled by `scale` (1.0 = the theme's sizes), now
    and after a theme switch. True when it changed."""
    scale = round(scale, 2)
    if abs(float(root.property("fontScale") or 1.0) - scale) < 1e-3:
        return False
    root.setProperty("fontScale", scale)
    for widget in [root, *root.findChildren(QWidget)]:
        role = widget.property("fontRole")
        if role:
            widget.setFont(role_font(widget, role))
    return True


class _FontRoles(QObject):
    """Gives a widget the font of its role in its window's theme (and its part's font scale),
    when it is polished and when the style sheet changes (a theme switch). One shared filter
    object."""

    def eventFilter(self, obj, event) -> bool:   # noqa: N802 (Qt's name)
        if event.type() in _SYNC_EVENTS:
            role = obj.property("fontRole")
            if role:
                font = role_font(obj, role)
                if obj.font() != font:
                    obj.setFont(font)
        elif event.type() == QEvent.Type.Paint and isinstance(obj, QLabel):
            t = theme_of(obj)
            if t.cyber:   # Cyberpunk: light under titles and big numbers
                from . import cyber
                role = obj.property("fontRole")
                if role in cyber.GLOWING:
                    cyber.paint_text_glow(obj, t, role)
        return False


_font_roles = _FontRoles()


def font_role(widget: QWidget, role: str) -> QWidget:
    """Give `widget` the theme's font for `role` (themes.FontSpec roles: body, small, strong,
    label, pageTitle, heading, tab, nav, kpi, figure, figureSmall, figureLarge, mono, brand)."""
    widget.setProperty("fontRole", role)
    widget.setFont(role_font(widget, role))
    widget.installEventFilter(_font_roles)
    return widget


def text(value: str = "", role: str = "", font: str = "", wrap: bool = False,
         align: Qt.AlignmentFlag | None = None, tip: str = "") -> QLabel:
    """A label: colour by style-sheet `role` (muted, help, accent, good, bad, ...), font by
    font role."""
    label = Label(value)
    if role:
        label.setProperty("role", role)
    if font:
        font_role(label, font)
    label.setWordWrap(wrap)
    if align is not None:
        label.setAlignment(align)
    if tip:
        label.setToolTip(tip)
    return label


def refresh_layouts(root: QWidget) -> None:
    """Drop every cached layout size under `root` once (a page shown, a theme switched).
    Fonts that a style sheet sets while polishing don't always reach a QFormLayout's cached
    height-for-width: a wrapped hint under a form field stayed a line short (Build page,
    v0.33.0). One pass, no timer."""
    layouts = root.findChildren(QLayout)
    if root.layout() is not None:
        layouts.append(root.layout())
    for layout in layouts:
        layout.invalidate()
    root.updateGeometry()


def restyle(widget: QWidget) -> None:
    """Re-apply the style sheet after a dynamic property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_prop(widget: QWidget, name: str, value) -> None:
    """Set a style-sheet property and restyle, only when it changed."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        restyle(widget)


class Themed:
    """Mixin: `apply_theme(theme)` runs when the widget is polished and after a theme switch
    (only when the theme really changed)."""
    _applied_theme: tuple | None = None

    def event(self, event) -> bool:   # noqa: D401
        if event.type() in _SYNC_EVENTS:
            t = theme_of(self)
            if (t.key, t.festive) != self._applied_theme:   # Yule's decorations on or off too
                self._applied_theme = (t.key, t.festive)
                self.apply_theme(t)
        return super().event(event)

    def apply_theme(self, t: Theme) -> None:
        pass

    @property
    def theme(self) -> Theme:
        return theme_of(self)


# ---- cached painting ---------------------------------------------------------------------

def cached(key: str, size: QSize, dpr: float, draw) -> QPixmap:
    """A pixmap of `size` drawn once by draw(painter, w, h) and kept in QPixmapCache."""
    full = f"kit:{key}:{size.width()}x{size.height()}@{dpr:.2f}"
    pm = QPixmapCache.find(full)
    if pm is not None and not pm.isNull():
        return pm
    pm = QPixmap(max(1, round(size.width() * dpr)), max(1, round(size.height() * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw(p, size.width(), size.height())
    p.end()
    QPixmapCache.insert(full, pm)
    return pm


def paint_sized(widget: QWidget, p: QPainter, key: str, draw, x: float = 0,
                size: QSize | None = None) -> None:
    """A decoration as large as `widget` (or `size`, at `x`), drawn once per size (`cached`).
    While the window's edge is dragged it isn't drawn for every size on the way: the picture of
    the drag's first size is put into the corners at 1:1 (live_resize.draw_corners), and the
    right one is drawn once when the drag has ended."""
    size = size or widget.size()
    dpr = widget.devicePixelRatioF()
    drawn = widget.__dict__.setdefault("_sized_drawn", {})
    drag = live_resize.live(widget)
    if drag is None:
        drawn[x] = size   # its size only: the picture itself stays in the size-limited cache
        p.drawPixmap(QPointF(x, 0), cached(key, size, dpr, draw))
        return
    old = drawn.get(x)
    if old is None:   # not painted before (scrolled into view): another part's picture will do
        old = next((k[1] for k in drag.kept if k[0] == key and live_resize.covers(k[1], size)),
                   None)
    if old is None or not live_resize.covers(old, size):
        old = drawn[x] = size
    pm = drag.keep((key, old), dpr, lambda: cached(key, old, dpr, draw))
    live_resize.draw_corners(p, pm, old, size, x)


def chamfer(r: QRectF, c: float) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(r.left() + c, r.top())
    path.lineTo(r.right() - c, r.top())
    path.lineTo(r.right(), r.top() + c)
    path.lineTo(r.right(), r.bottom() - c)
    path.lineTo(r.right() - c, r.bottom())
    path.lineTo(r.left() + c, r.bottom())
    path.lineTo(r.left(), r.bottom() - c)
    path.lineTo(r.left(), r.top() + c)
    path.closeSubpath()
    return path


def _with_alpha(colour: str, alpha: float) -> QColor:
    c = QColor(colour)
    c.setAlphaF(alpha)
    return c


PLATE_CUT = 10


def paint_plate(p: QPainter, w: float, h: float, t: Theme, cut: float = PLATE_CUT) -> None:
    """A cut-corner panel with a double edge, a faint glow at its top and small diamonds on
    the top corners (the Violet theme's panels)."""
    r = QRectF(0.5, 0.5, w - 1, h - 1)
    path = chamfer(r, cut)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor(themes.mix(t.surface, t.accent_dim, 0.30)))
    g.setColorAt(min(1.0, 90 / max(1.0, h)), QColor(t.surface))
    g.setColorAt(1, QColor(t.surface))
    p.fillPath(path, g)
    glow = QRadialGradient(QPointF(w / 2, 0), max(40.0, w * 0.55))
    glow.setColorAt(0, _with_alpha(t.accent, 0.09))
    glow.setColorAt(1, _with_alpha(t.accent, 0))
    p.fillPath(path, glow)
    p.setPen(QPen(QColor(t.edge), 1))
    p.drawPath(path)
    p.setPen(QPen(_with_alpha(t.edge, 0.5), 1))
    p.drawPath(chamfer(r.adjusted(3.5, 3.5, -3.5, -3.5), max(2.0, cut - 2)))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(t.accent_dim))
    for x in (r.left() + cut / 2, r.right() - cut / 2):
        c = QPointF(x, r.top() + cut / 2)
        p.drawPolygon([c + QPointF(0, -2.6), c + QPointF(2.6, 0), c + QPointF(0, 2.6),
                       c + QPointF(-2.6, 0)])


ORNAMENT = 16


def _paint_ornament(p: QPainter, colour: str) -> None:
    """Our own corner ornament (the Gold theme's bordered cards): a thin bracket and a
    small diamond."""
    p.setPen(QPen(_with_alpha(colour, 0.55), 1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    path = QPainterPath(QPointF(1.5, 13))
    path.lineTo(1.5, 4.5)
    path.quadTo(1.5, 1.5, 4.5, 1.5)
    path.lineTo(13, 1.5)
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_with_alpha(colour, 0.6))
    p.drawPolygon([QPointF(5.5, 3.6), QPointF(7.4, 5.5), QPointF(5.5, 7.4), QPointF(3.6, 5.5)])


def paint_panel(widget: QWidget, p: QPainter, t: Theme, ornaments: bool = False) -> None:
    """The panel style of the theme behind `widget`'s contents: an open hairline on top,
    nothing extra for a card (the style sheet fills it), or a cached plate."""
    if t.frame_art == "stone":   # Breach (1.0.9.5): the card's stone edge
        from . import breach
        breach.paint_card_edge(widget, p, t)
    elif t.cyber:
        from . import cyber
        cyber.paint_card(widget, p, t)
    elif t.panel == "plate":
        paint_sized(widget, p, f"plate:{t.key}", lambda q, w, h: paint_plate(q, w, h, t))
    elif ornaments and t.header_rule:   # the bordered cards of the older pages (Gold)
        orn = cached(f"ornament:{t.key}", QSize(ORNAMENT, ORNAMENT), widget.devicePixelRatioF(),
                     lambda q, w, h: _paint_ornament(q, t.accent))
        r = QRectF(widget.rect())
        for x, y, sx, sy in ((r.left() + 4, r.top() + 4, 1, 1), (r.right() - 4, r.top() + 4, -1, 1),
                             (r.left() + 4, r.bottom() - 4, 1, -1),
                             (r.right() - 4, r.bottom() - 4, -1, -1)):
            p.save()
            p.translate(x, y)
            p.scale(sx, sy)
            p.drawPixmap(0, 0, orn)
            p.restore()


class Panel(Themed, QFrame):
    """A section of a page: open (a hairline above it), a card or a cut-corner plate, as the
    theme says. Its contents margins are the theme's too."""

    def __init__(self, layout=None, parent=None):
        super().__init__(parent)
        self.setProperty("role", "panel")
        if layout is not None:
            layout.setContentsMargins(0, 0, 0, 0)
            self.setLayout(layout)

    def apply_theme(self, t: Theme) -> None:
        self.setContentsMargins(*t.panel_margins)

    def paintEvent(self, event) -> None:   # noqa: N802
        super().paintEvent(event)
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if t.panel == "open":
            p.setPen(QPen(QColor(t.line), 1))
            p.drawLine(QPointF(0, 0.5), QPointF(self.width(), 0.5))
        else:
            paint_panel(self, p, t)
        self.paint_decoration(p, t)
        if t.festive and t.snow and t.panel == "card":
            paint_snow_cap(self, p, t)
        p.end()

    def paint_decoration(self, p: QPainter, t: Theme) -> None:
        """Below the snow cap: a subclass's own decoration (NumberTile's present ribbon)."""


CAP_DEPTH = 7
"""The deepest point of a card's snow cap (px)."""


def paint_snow_cap(widget: QWidget, p: QPainter, t: Theme) -> None:
    """The Yule theme's thin, slightly uneven snow cap along a card's top edge (1.0.0.44):
    drawn once per width (seeded, so the same every time) and cached."""
    w = widget.width()
    if w < 24:
        return

    def draw(q: QPainter, w: float, h: float) -> None:
        rng = random.Random(int(w) * 7919 + 1225)
        r = t.radius
        card = QPainterPath()
        card.addRoundedRect(QRectF(0, 0, w, h + r * 2), r, r)
        q.setClipPath(card)
        x, points = 0.0, []
        while x <= w:
            depth = 2.2 + rng.random() * 2.0
            if rng.random() < 0.12:            # a small soft lump hanging lower
                depth += 2.0 + rng.random() * 1.6
            points.append(QPointF(x, depth))
            x += 6 + rng.random() * 8
        points.append(QPointF(w, 2.6 + rng.random() * 1.6))
        edge = QPainterPath(QPointF(0, 0))
        edge.lineTo(points[0])
        for a, b in zip(points, points[1:]):
            mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2 + 0.9)
            edge.quadTo(a, mid)
        edge.lineTo(points[-1])
        edge.lineTo(w, 0)
        edge.closeSubpath()
        q.setPen(Qt.PenStyle.NoPen)
        q.save()
        q.translate(0, 1.4)
        q.fillPath(edge, QColor(0, 0, 0, 55))
        q.restore()
        fill = QLinearGradient(0, 0, 0, CAP_DEPTH)
        fill.setColorAt(0, QColor(t.snow))
        fill.setColorAt(1, QColor(themes.mix(t.snow, "#b8c8d0", 0.35)))
        q.fillPath(edge, fill)
    paint_sized(widget, p, f"snowcap:{t.key}:{t.radius}", draw, size=QSize(w, CAP_DEPTH + 3))


def paint_ribbon(p: QPainter, w: float, colour: str, radius: float) -> None:
    """A present's ribbon crossing a card's top right corner, with a small bow (1.0.0.44)."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    card = QPainterPath()
    card.addRoundedRect(QRectF(0, 0, w, 200), radius, radius)
    p.setClipPath(card)
    base = QColor(colour)
    dark = QColor(themes.mix(colour, "#000000", 0.35))
    light = QColor(themes.mix(colour, "#ffffff", 0.45))
    reach, half = 46.0, 5.5
    a, b = QPointF(w - reach, 0), QPointF(w, reach)
    d = half * 1.41
    band = QPainterPath(QPointF(a.x() - d, a.y()))
    band.lineTo(a.x() + d, a.y())
    band.lineTo(b.x(), b.y() - d)
    band.lineTo(b.x(), b.y() + d)
    band.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(base)
    p.drawPath(band)
    p.setPen(QPen(dark, 1.0))
    for s in (-1, 1):
        p.drawLine(QPointF(a.x() + s * d, a.y()), QPointF(b.x(), b.y() - s * d))
    p.setPen(QPen(_with_alpha(light.name(), 0.7), 1.2))
    p.drawLine(QPointF(a.x() + 1.2, a.y()), QPointF(b.x(), b.y() - 1.2))
    # the bow, on the band near the corner
    c = QPointF(w - reach * 0.52, reach * 0.48)
    p.setPen(QPen(dark, 0.9))
    for angle in (-40, 140):
        p.save()
        p.translate(c)
        p.rotate(angle)
        loop = QPainterPath(QPointF(0, 0))
        loop.cubicTo(QPointF(4, -8), QPointF(13, -7), QPointF(11, 0))
        loop.cubicTo(QPointF(13, 7), QPointF(4, 8), QPointF(0, 0))
        g = QLinearGradient(0, -7, 0, 7)
        g.setColorAt(0, light)
        g.setColorAt(1, base)
        p.setBrush(g)
        p.drawPath(loop)
        p.restore()
    for angle in (75, 110):   # two short tails
        p.save()
        p.translate(c)
        p.rotate(angle)
        tail = QPainterPath(QPointF(-1.8, 0))
        tail.lineTo(1.8, 0)
        tail.lineTo(2.4, 10)
        tail.lineTo(0, 8.4)
        tail.lineTo(-2.4, 10)
        tail.closeSubpath()
        p.setBrush(base)
        p.drawPath(tail)
        p.restore()
    p.setBrush(light)
    p.drawEllipse(c, 2.8, 2.8)
    p.restore()


def paint_bow(p: QPainter, c: QPointF, size: float, colour: str) -> None:
    """A velvet ribbon bow centred on `c`, `size` px from its knot to a loop's end: two
    shaded loops, a knot and two short notched tails hanging down (the Yule theme's garlands
    and presents, 1.0.0.44)."""
    base = QColor(colour)
    dark = QColor(themes.mix(colour, "#000000", 0.45))
    light = QColor(themes.mix(colour, "#ffffff", 0.38))
    s = size
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(c)
    p.setPen(QPen(dark, max(0.7, s * 0.035)))
    for side in (-1, 1):   # the tails, behind the loops
        tail = QPainterPath(QPointF(side * s * 0.04, s * 0.06))
        tail.cubicTo(QPointF(side * s * 0.2, s * 0.35), QPointF(side * s * 0.14, s * 0.6),
                     QPointF(side * s * 0.3, s * 0.86))
        tail.lineTo(QPointF(side * s * 0.19, s * 0.76))
        tail.lineTo(QPointF(side * s * 0.1, s * 0.9))
        tail.cubicTo(QPointF(side * s * 0.0, s * 0.62), QPointF(side * s * 0.06, s * 0.36),
                     QPointF(-side * s * 0.08, s * 0.08))
        tail.closeSubpath()
        g = QLinearGradient(0, 0, side * s * 0.3, s * 0.9)
        g.setColorAt(0, base)
        g.setColorAt(1, dark)
        p.setBrush(g)
        p.drawPath(tail)
    for side in (-1, 1):   # the loops
        loop = QPainterPath(QPointF(0, 0))
        loop.cubicTo(QPointF(side * s * 0.32, -s * 0.62), QPointF(side * s * 1.05, -s * 0.52),
                     QPointF(side * s * 0.96, -s * 0.04))
        loop.cubicTo(QPointF(side * s * 0.9, s * 0.38), QPointF(side * s * 0.34, s * 0.3),
                     QPointF(0, 0))
        g = QRadialGradient(QPointF(side * s * 0.55, -s * 0.28), s * 0.85)
        g.setColorAt(0, light)
        g.setColorAt(0.5, base)
        g.setColorAt(1, dark)
        p.setBrush(g)
        p.drawPath(loop)
        fold = QPainterPath(QPointF(side * s * 0.14, -s * 0.02))   # the loop's inner shadow
        fold.cubicTo(QPointF(side * s * 0.4, -s * 0.3), QPointF(side * s * 0.72, -s * 0.24),
                     QPointF(side * s * 0.68, -s * 0.03))
        fold.cubicTo(QPointF(side * s * 0.52, s * 0.08), QPointF(side * s * 0.3, s * 0.08),
                     QPointF(side * s * 0.14, -s * 0.02))
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawPath(fold)
        p.restore()
    knot = QRectF(-s * 0.17, -s * 0.2, s * 0.34, s * 0.36)
    g = QLinearGradient(knot.topLeft(), knot.bottomRight())
    g.setColorAt(0, light)
    g.setColorAt(1, dark)
    p.setBrush(g)
    p.drawRoundedRect(knot, s * 0.08, s * 0.08)
    p.restore()


def paint_present(p: QPainter, w: float, h: float, x: float, colour: str,
                  radius: float) -> None:
    """A present's ribbon down a box at `x` (its middle), with a bow at the top (the price
    window's estimate, 1.0.0.44)."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    box = QPainterPath()
    box.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.setClipPath(box)
    half = 5.0
    band = QRectF(x - half, 0, half * 2, h)
    g = QLinearGradient(band.topLeft(), band.topRight())
    g.setColorAt(0, QColor(themes.mix(colour, "#000000", 0.3)))
    g.setColorAt(0.45, QColor(themes.mix(colour, "#ffffff", 0.25)))
    g.setColorAt(1, QColor(themes.mix(colour, "#000000", 0.3)))
    p.fillRect(band, g)
    p.restore()
    paint_bow(p, QPointF(x, 11.0), 12.0, colour)


def panel(*items, spacing: int = 8) -> tuple[Panel, QVBoxLayout]:
    """A Panel with a vertical layout; returns (panel, its column)."""
    col = vbox(*items, spacing=spacing)
    return Panel(col), col


class LegacyCard(QFrame):
    """The card of the pages not redesigned yet (role "card"): bordered in Gold with our
    corner ornaments, a flat card in Blue, a plate in Violet."""

    def __init__(self, ornaments: bool = True):
        super().__init__()
        self.setProperty("role", "card")
        self._ornaments = ornaments

    def paintEvent(self, event) -> None:   # noqa: N802
        super().paintEvent(event)
        t = theme_of(self)
        if t.panel == "plate" or (self._ornaments and t.header_rule):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            paint_panel(self, p, t, ornaments=self._ornaments)
            p.end()


# ---- layout helpers -----------------------------------------------------------------------

def _add(layout, item) -> None:
    if item is None:
        layout.addStretch()
    elif isinstance(item, int):
        layout.addSpacing(item)
    elif isinstance(item, QWidget):
        layout.addWidget(item)
    else:
        layout.addLayout(item)


def hbox(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(spacing)
    row.setContentsMargins(*margins)
    for item in items:
        _add(row, item)
    return row


def vbox(*items, spacing: int = 6, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    col = QVBoxLayout()
    col.setSpacing(spacing)
    col.setContentsMargins(*margins)
    for item in items:
        _add(col, item)
    return col


def wrap(layout, name: str = "") -> QWidget:
    widget = QFrame(objectName=name) if name else QWidget()
    widget.setLayout(layout)
    return widget


def divider(vertical: bool = False) -> QFrame:
    line = QFrame()
    line.setProperty("role", "vdivider" if vertical else "divider")
    return line


# ---- baselines ----------------------------------------------------------------------------

def text_baseline(widget: QWidget) -> float | None:
    """Where the first line of text sits in `widget`, from its top (None: no text)."""
    if isinstance(widget, QLabel):
        if not widget.text() or widget.pixmap() is not None and not widget.pixmap().isNull():
            return None
        fm = QFontMetricsF(widget.font())
        cr = widget.contentsRect()
        flags = widget.alignment()
        if widget.wordWrap() or flags & Qt.AlignmentFlag.AlignTop:
            return cr.top() + fm.ascent()
        if flags & Qt.AlignmentFlag.AlignBottom:
            return cr.bottom() + 1 - fm.height() + fm.ascent()
        return cr.top() + (cr.height() - fm.height()) / 2 + fm.ascent()
    if isinstance(widget, (QLineEdit, QAbstractSpinBox, QComboBox, QAbstractButton)):
        if isinstance(widget, QAbstractButton) and not widget.text():
            return None
        fm = QFontMetricsF(widget.font())
        return (widget.height() - fm.height()) / 2 + fm.ascent()
    return None


class BaselineRow(QWidget):
    """Items left to right whose text shares one baseline: labels in different fonts (a
    Bahnschrift number beside Segoe text, a big figure beside its unit) are moved down by
    their top margin until every first line sits on the lowest baseline in the row. Fields
    and buttons keep their place; labels line up with their text. `stretch` before an item
    index adds a stretch there; `widths` fixes item widths (columns of a list)."""

    def __init__(self, *items, spacing: int = 8, stretch_at: int | None = None,
                 margins=(0, 0, 0, 0)):
        super().__init__()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(*margins)
        self.row.setSpacing(spacing)
        self.items: list[QWidget] = []
        for i, item in enumerate(items):
            if stretch_at is not None and i == stretch_at:
                self.row.addStretch(1)
            self.add(item)
        if stretch_at is not None and stretch_at >= len(items):
            self.row.addStretch(1)
        self._busy = False

    def add(self, widget: QWidget, stretch: int = 0) -> QWidget:
        if isinstance(widget, QLabel):
            widget.setAlignment((widget.alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask)
                                | Qt.AlignmentFlag.AlignTop)
        self.row.addWidget(widget, stretch, Qt.AlignmentFlag.AlignTop)
        self.items.append(widget)
        return widget

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show,
                            QEvent.Type.FontChange, QEvent.Type.StyleChange) and not self._busy:
            self.align()
        return super().event(event)

    def align(self) -> None:
        """Set each label's top margin so all first lines share the lowest baseline."""
        self._busy = True
        try:
            own = {}
            for w in self.items:
                if w.isHidden():
                    continue
                if isinstance(w, QLabel):
                    fm = QFontMetricsF(w.font())
                    own[w] = fm.ascent()
                elif hasattr(w, "own_baseline"):      # moves its own text (Tabs)
                    own[w] = w.own_baseline()
                else:
                    h = w.sizeHint().height()
                    fm = QFontMetricsF(w.font())
                    if isinstance(w, QAbstractButton) and not w.text():
                        continue
                    own[w] = (h - fm.height()) / 2 + fm.ascent()
            if not own:
                return
            target = max(own.values())
            for w, base in own.items():
                if isinstance(w, QLabel):
                    top = round(target - base)
                    m = w.contentsMargins()
                    if m.top() != top:
                        w.setContentsMargins(m.left(), top, m.right(), m.bottom())
                elif hasattr(w, "set_baseline_shift"):
                    w.set_baseline_shift(round(target - base))
        finally:
            self._busy = False


@dataclass(frozen=True)
class Column:
    """A column of a Table: the font role and colour role of its texts, right-aligned or not,
    its share of spare width (stretch, the wrapping column), and `make` for a cell that isn't
    text (a factory of a widget with `set_value`)."""
    font: str = "body"
    role: str = ""
    right: bool = False
    stretch: int = 0
    make: Callable[[], QWidget] | None = None


class Table(QWidget):
    """Rows of cells in columns (a list in a panel: latest maps, a legend, deaths); the texts of
    each row share one baseline, a widget cell (a swatch) sits on the middle of the text. A
    stretching column wraps instead of being cut; the others are never narrower than their
    text. Cells: a str, (text, role), (text, role, font) or None (empty)."""

    def __init__(self, columns: list[Column], head: list[str] | None = None,
                 spacing: tuple[int, int] = (14, 6)):
        super().__init__()
        self.columns = columns
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(spacing[0])
        self.grid.setVerticalSpacing(spacing[1])
        for i, c in enumerate(columns):
            self.grid.setColumnStretch(i, c.stretch)
        self.head: list[QLabel] = []
        if head:
            for i, (h, c) in enumerate(zip(head, columns)):
                label = text(h, "help", "label")
                if c.right:
                    label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
                self.grid.addWidget(label, 0, i, Qt.AlignmentFlag.AlignTop)
                self.head.append(label)
        self._first = 1 if head else 0
        self.rows: list[list[QWidget]] = []
        self.shown = 0
        self._busy = False

    def _cell(self, column: Column) -> QWidget:
        if column.make is not None:
            holder = QWidget()
            box = QVBoxLayout(holder)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(column.make(), 0, Qt.AlignmentFlag.AlignTop)
            return holder
        label = text("", column.role, column.font, wrap=column.stretch > 0)
        flags = Qt.AlignmentFlag.AlignTop | (Qt.AlignmentFlag.AlignRight if column.right
                                             else Qt.AlignmentFlag.AlignLeft)
        label.setAlignment(flags)
        if column.stretch:
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            label.setMinimumWidth(60)
        return label

    def set_rows(self, rows: list[list]) -> None:
        while len(self.rows) < len(rows):
            r = self._first + len(self.rows)
            cells = [self._cell(c) for c in self.columns]
            for i, cell in enumerate(cells):
                self.grid.addWidget(cell, r, i, Qt.AlignmentFlag.AlignTop)
            self.rows.append(cells)
        for cells, values in zip(self.rows, rows):
            for cell, column, value in zip(cells, self.columns, values):
                if column.make is not None:
                    cell.layout().itemAt(0).widget().set_value(value)
                    cell.setVisible(value is not None)
                    continue
                if value is None:
                    value = ""
                if isinstance(value, str):
                    value = (value,)
                cell.setText(value[0])
                set_prop(cell, "role", value[1] if len(value) > 1 and value[1] else column.role)
                font = value[2] if len(value) > 2 else column.font
                if cell.property("fontRole") != font:
                    font_role(cell, font)
                cell.setVisible(True)
        for i, cells in enumerate(self.rows):
            for cell in cells:
                if i >= len(rows):
                    cell.setVisible(False)
        self.shown = len(rows)
        self.align()

    def sizeHint(self) -> QSize:   # noqa: N802
        """The width every text needs on one line (a wrapping column reports none by
        itself), so a parent can tell when the table fits beside something else."""
        hint = super().sizeHint()
        widths = [0] * len(self.columns)
        for cells in ([self.head] if self.head else []) + self.rows:
            for i, cell in enumerate(cells):
                if cell.isHidden():
                    continue
                if isinstance(cell, QLabel):
                    w = math.ceil(QFontMetricsF(cell.font()).horizontalAdvance(cell.text()))
                else:
                    w = cell.sizeHint().width()
                widths[i] = max(widths[i], w)
        used = [w for w in widths if w]
        total = sum(used) + self.grid.horizontalSpacing() * max(0, len(used) - 1)
        return QSize(max(hint.width(), total), hint.height())

    def head_height(self) -> int:
        """The column heads' height with the gap under them (0 without heads)."""
        if not self.head:
            return 0
        return max(h.sizeHint().height() for h in self.head) + self.grid.verticalSpacing()

    def show_rows(self, n: int) -> None:
        """Show only the first n rows (a panel filling its height)."""
        for i, cells in enumerate(self.rows):
            for cell in cells:
                cell.setVisible(i < n and i < self.shown)
        self.align()

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show,
                            QEvent.Type.StyleChange) and not self._busy:
            self.align()
        return super().event(event)

    def align(self) -> None:
        self._busy = True
        try:
            for cells in ([self.head] if self.head else []) + self.rows:
                labels = [c for c in cells if isinstance(c, QLabel)]
                align_baselines(labels)
                if not labels:
                    continue
                fm = QFontMetricsF(labels[0].font())
                base = max(QFontMetricsF(l.font()).ascent() for l in labels)
                middle = base - fm.xHeight() / 2
                for c in cells:
                    if not isinstance(c, QLabel):
                        inner = c.layout().itemAt(0).widget()
                        top = max(0, round(middle - inner.height() / 2))
                        if c.layout().contentsMargins().top() != top:
                            c.layout().setContentsMargins(0, top, 0, 0)
        finally:
            self._busy = False


class PageStack(QStackedWidget):
    """Pages of which one is shown. Qt's own asks **every** page, hidden ones too, how high it
    would be at each width, on every step of a window's resize (1.0.17.2: the hidden regex
    builders were measured while you resized the Runs page). A page here takes the room it is
    given (it wraps, shrinks or scrolls), so none is asked."""

    def hasHeightForWidth(self) -> bool:   # noqa: N802
        return False


class Adaptive(QWidget):
    """Two parts side by side when both fit at their preferred width, else one above the
    other (a narrow window): nothing is cut, and no part is squeezed under its minimum."""

    def __init__(self, first: QWidget, second: QWidget, spacing: int = 16,
                 stretch_first: bool = False):
        """stretch_first: the first part takes the spare width (a filter field), else the
        second (a legend beside a ring)."""
        super().__init__()
        self.first, self.second = first, second
        self.stretch_first = stretch_first
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(spacing)
        if stretch_first:
            self.box.addWidget(first, 1)
            self.box.addWidget(second, 0)
        else:
            self.box.addWidget(first, 0, Qt.AlignmentFlag.AlignTop)
            self.box.addWidget(second, 1)

    @property
    def side_by_side(self) -> bool:
        return self.box.direction() == QBoxLayout.Direction.LeftToRight

    @staticmethod
    def _pref(widget: QWidget) -> int:
        """Preferred width (a fixed-size widget without a layout has no size hint)."""
        return max(widget.sizeHint().width(), widget.minimumWidth())

    def _need(self) -> int:
        return self._pref(self.first) + self.box.spacing() + self._pref(self.second)

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        a, b = self.first.minimumSizeHint(), self.second.minimumSizeHint()
        if self.side_by_side:
            return QSize(max(a.width(), b.width()), max(a.height(), b.height()))
        return QSize(max(a.width(), b.width()), a.height() + self.box.spacing() + b.height())

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._choose(event.size().width())

    def event(self, event) -> bool:
        # the parts' preferred widths change with the theme's fonts, without a resize
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show):
            self._choose(self.width())
        return super().event(event)

    def _choose(self, width: int) -> None:
        want = (QBoxLayout.Direction.LeftToRight if width >= self._need()
                else QBoxLayout.Direction.TopToBottom)
        if self.box.direction() != want:
            self.box.setDirection(want)
            if not self.stretch_first:
                self.box.setAlignment(self.first, Qt.AlignmentFlag.AlignTop if want ==
                                      QBoxLayout.Direction.LeftToRight else
                                      Qt.AlignmentFlag.AlignHCenter)
            self.updateGeometry()


def align_baselines(labels: list[QLabel]) -> None:
    """Move labels down (top margin) until every first line sits on the lowest baseline."""
    own = {l: QFontMetricsF(l.font()).ascent() for l in labels}
    if not own:
        return
    target = max(own.values())
    for l, base in own.items():
        top = round(target - base)
        m = l.contentsMargins()
        if m.top() != top:
            l.setContentsMargins(m.left(), top, m.right(), m.bottom())


# ---- headings and page header ------------------------------------------------------------

CANDY_HEIGHT = 6
"""The Yule theme's stripe under the active tab (px; its tab's border keeps the room)."""


def paint_candy(p: QPainter, rect: QRectF, t: Theme) -> None:
    """A candy-cane stripe (1.0.0.44): a rounded cream bar with red diagonals and a soft
    shade along its foot, in `rect`."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    h = rect.height()
    bar = QPainterPath()
    bar.addRoundedRect(rect, h / 2, h / 2)
    p.setClipPath(bar)
    p.fillRect(rect, QColor(t.fur or t.text))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(t.accent))
    x = rect.left() - h
    while x < rect.right() + h:
        p.drawPolygon([QPointF(x, rect.bottom()), QPointF(x + 4, rect.bottom()),
                       QPointF(x + 4 + h, rect.top()), QPointF(x + h, rect.top())])
        x += 9
    shade = QLinearGradient(0, rect.top(), 0, rect.bottom())
    shade.setColorAt(0, QColor(255, 255, 255, 70))
    shade.setColorAt(0.45, QColor(255, 255, 255, 0))
    shade.setColorAt(1, QColor(0, 0, 0, 70))
    p.fillRect(rect, shade)
    p.restore()


class Heading(Themed, Label):
    """A panel's heading: small spaced capitals (Gold), a short semibold line (Blue) or
    engraved capitals with a diamond and a fading line (Violet)."""
    DIAMOND = 14

    def __init__(self, value: str = ""):
        super().__init__(value)
        self.setProperty("role", "muted")
        font_role(self, "heading")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def apply_theme(self, t: Theme) -> None:
        self.setProperty("role", "accent" if t.heading == "engraved" else "muted")
        restyle(self)
        self.setContentsMargins(self.DIAMOND if t.heading == "engraved" else 0, 0, 0, 0)

    def paintEvent(self, event) -> None:   # noqa: N802
        super().paintEvent(event)
        t = theme_of(self)
        if t.heading != "engraved":
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.contentsRect().top() + QFontMetricsF(self.font()).ascent() * 0.62
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent))
        c = QPointF(4, cy)
        p.drawPolygon([c + QPointF(0, -3.2), c + QPointF(3.2, 0), c + QPointF(0, 3.2),
                       c + QPointF(-3.2, 0)])
        end = self.contentsRect().left() + QFontMetricsF(self.font()).horizontalAdvance(
            self.text().upper()) + 12
        if end < self.width() - 8:
            g = QLinearGradient(end, 0, self.width(), 0)
            g.setColorAt(0, _with_alpha(t.accent, 0.40))
            g.setColorAt(1, _with_alpha(t.accent, 0))
            p.fillRect(QRectF(end, cy, self.width() - end, 1), g)
        p.end()


class Holly(QWidget):
    """A small holly sprig beside a page's title in the Yule theme (1.0.0.44): two spiky
    leaves and three berries, drawn once and kept. It takes its width only where the header
    has room: at the smallest window it shrinks to nothing (and isn't drawn) rather than
    widening the page (tests/layout_scaled.py)."""

    SIZE = QSize(38, 34)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.SIZE.height() + 4)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._shift = 0
        self._left = True   # counted among the title's left neighbours (PageHeader.add_left)

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(self.SIZE.width(), self.SIZE.height() + 4)

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return QSize(0, self.SIZE.height() + 4)

    def own_baseline(self) -> float:
        return 0.0   # never moves the title

    def set_baseline_shift(self, shift: int) -> None:
        """The title's ascent: the sprig sits at its capitals' middle."""
        if shift != self._shift:
            self._shift = shift
            self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        if not (t.festive and t.pines) or self.width() < self.SIZE.width():
            return
        pm = cached(f"holly:{t.key}", self.SIZE, self.devicePixelRatioF(),
                    lambda q, w, h: paint_holly(q, w, h, t))
        p = QPainter(self)
        top = min(4, max(0, round(self._shift * 0.62 - 17))) if self._shift else 2
        p.drawPixmap(0, top, pm)
        p.end()


def paint_holly(p: QPainter, w: float, h: float, t: Theme) -> None:
    """Two holly leaves crossed behind three red berries."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    greens = t.pines or ("#1f5230", "#2d6a3b", "#43874c")
    c = QPointF(w * 0.5, h * 0.55)

    def leaf(length: float, width: float) -> QPainterPath:
        path = QPainterPath(QPointF(-length / 2, 0))
        steps = 4
        for edge in (-1, 1):
            xs = [(-length / 2 + length * k / steps) for k in range(1, steps)]
            for i, x in enumerate(xs if edge < 0 else reversed(xs)):
                spike = width * (0.72 if i % 2 == 0 else 0.5)
                path.lineTo(QPointF(x, edge * spike))
            path.lineTo(QPointF(length / 2 if edge < 0 else -length / 2, 0))
        path.closeSubpath()
        return path

    for angle, colour, dx in ((-28, greens[-2] if len(greens) > 1 else greens[0], -6.5),
                              (32, greens[-1], 6.5)):
        p.save()
        p.translate(c.x() + dx, c.y() - 1)
        p.rotate(angle)
        shape = leaf(19.0, 7.6)
        p.setPen(QPen(QColor(themes.mix(colour, "#000000", 0.4)), 0.8))
        p.setBrush(QColor(colour))
        p.drawPath(shape)
        p.setPen(QPen(QColor(themes.mix(colour, "#ffffff", 0.35)), 0.7))
        p.drawLine(QPointF(-8.5, 0), QPointF(8.5, 0))
        p.restore()
    p.setPen(Qt.PenStyle.NoPen)
    for dx, dy in ((-3.2, 1.4), (3.2, 1.4), (0.0, -2.0)):
        b = QPointF(c.x() + dx, c.y() + dy + 2)
        g = QRadialGradient(QPointF(b.x() - 0.9, b.y() - 0.9), 4.4)
        g.setColorAt(0, QColor("#ef5a5f"))
        g.setColorAt(1, QColor("#8c1420"))
        p.setBrush(g)
        p.drawEllipse(b, 3.3, 3.3)
        p.setBrush(QColor(255, 255, 255, 180))
        p.drawEllipse(QPointF(b.x() - 1.1, b.y() - 1.1), 0.85, 0.85)


class PageHeader(Themed, QWidget):
    """The page's title row: the title, widgets beside it (a badge, the tabs), a stretch and
    widgets on the right; a hairline under it where the theme draws one. In Yule a holly
    sprig sits beside the title."""

    def __init__(self, title: str):
        super().__init__()
        self.title = text(title, "pageTitle", "pageTitle")
        self.row = BaselineRow(self.title, spacing=14)
        self.holly = Holly()
        self.row.row.addWidget(self.holly, 0, Qt.AlignmentFlag.AlignTop)
        self.row.items.append(self.holly)
        self.holly.setVisible(False)
        self.row.row.addStretch(1)
        self._right_at = self.row.row.count()
        self.rule = QFrame()
        self.rule.setProperty("role", "hairline")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        col.addWidget(self.row)
        col.addWidget(self.rule)

    def add_left(self, widget: QWidget) -> None:
        index = self.row.row.indexOf(self.title) + 1 + sum(
            1 for w in self.row.items[1:] if getattr(w, "_left", False))
        widget._left = True
        if isinstance(widget, QLabel):
            widget.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.row.row.insertWidget(index, widget, 0, Qt.AlignmentFlag.AlignTop)
        self.row.items.append(widget)
        self._right_at += 1

    def add_right(self, widget: QWidget) -> None:
        self.row.add(widget)

    def apply_theme(self, t: Theme) -> None:
        self.holly.setVisible(bool(t.festive and t.pines))


class Link(Themed, Label):
    """A text link in the theme's link colour (a rich-text anchor ignores the style sheet,
    so its colour is written into the text, again after a theme switch). Clicking emits
    `linkActivated(href)`."""

    def __init__(self, label: str = "", href: str = "go", font: str = "body"):
        super().__init__()
        self._label, self._href = label, href
        font_role(self, font)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._render()

    def set_link(self, label: str, href: str | None = None) -> None:
        self._label = label
        if href is not None:
            self._href = href
        self._render()

    def apply_theme(self, t: Theme) -> None:
        self._render()

    def _render(self) -> None:
        if not self._label:
            self.setText("")
            return
        colour = theme_of(self).accent_hi
        self.setText(f'<a href="{html.escape(self._href)}" style="color:{colour}; '
                     f'text-decoration:none">{html.escape(self._label)}</a>')


# ---- controls ------------------------------------------------------------------------------

class LineField(QLineEdit):
    """A one-line field that shows the start of a text set by the program, and its full
    text as the tooltip when it is too long to show (after `tip`, the field's own help)."""

    def __init__(self, tip: str = ""):
        super().__init__()
        self._tip = tip
        self.textChanged.connect(lambda _: self._sync())
        self._sync()

    def setText(self, value: str) -> None:   # noqa: N802
        super().setText(value)
        if not self.hasFocus():
            self.setCursorPosition(0)

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._sync()

    def fits(self) -> bool:
        room = self.contentsRect().width() - 12      # the text margins inside the frame
        return QFontMetricsF(self.font()).horizontalAdvance(self.text()) <= room

    def _sync(self) -> None:
        full = "" if self.fits() else self.text()
        self.setToolTip("\n\n".join(t for t in (full, self._tip) if t))


class LinkText(Themed, Label):
    """Rich text whose links take the theme's link colour, again after a switch (a
    style sheet doesn't reach an anchor's colour). Links open in your browser only on
    your click."""
    _ANCHOR = re.compile(r"<a (href=\"[^\"]*\")>")

    def __init__(self, html_text: str, colour_role: str = "help", font: str = "small"):
        super().__init__()
        self._html = html_text
        self.setProperty("role", colour_role)
        font_role(self, font)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setOpenExternalLinks(True)
        self._render()

    def apply_theme(self, t: Theme) -> None:
        self._render()

    def _render(self) -> None:
        colour = theme_of(self).accent_hi
        self.setText(self._ANCHOR.sub(
            lambda m: f'<a {m.group(1)} style="color:{colour}; text-decoration:underline">',
            self._html))


def button(label: str, role: str = "", tip: str = "") -> QPushButton:
    """A button: "" (plain), "primary", "quiet" or "link"."""
    b = QPushButton(label)
    if role:
        b.setProperty("role", role)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def chip(label: str, tip: str = "") -> QPushButton:
    """A toggle chip (any number on): outlined when off, accent when on."""
    b = button(label, "chip", tip)
    b.setCheckable(True)
    return b


class OnOffPill(QPushButton):
    """An on/off switch shown as a pill (v0.79.15): the on text in the good colour, the off
    text in the bad one; a click flips it. Always as wide as the wider text, so flipping it
    never moves anything."""

    def __init__(self, on: bool = True, on_text: str = "Enabled", off_text: str = "Disabled",
                 tip: str = ""):
        super().__init__(on_text)
        self.texts = (off_text, on_text)
        self.setProperty("role", "pill")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tip:
            self.setToolTip(tip)
        self.toggled.connect(lambda state: self.setText(self.texts[bool(state)]))
        self.setChecked(on)
        self.setText(self.texts[bool(on)])

    def sizeHint(self) -> QSize:   # noqa: N802
        hint = super().sizeHint()
        fm = self.fontMetrics()
        extra = max(fm.horizontalAdvance(t) for t in self.texts) - fm.horizontalAdvance(self.text())
        return QSize(hint.width() + max(0, extra), hint.height())

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return self.sizeHint()


class ThemePreview(Themed, QAbstractButton):
    """Settings > Appearance: a small picture of a window in the theme `key` (its menu,
    panel style, accent and a chart), its name below. Checkable; the picture is drawn once
    per size and kept in QPixmapCache; the frame and name follow the window's own theme."""
    PICTURE = QSize(164, 96)
    CACHE = "preview"

    def __init__(self, key: str):
        super().__init__()
        self.key = key
        self.shown = themes.get(key)
        self.setCheckable(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)   # repaint the frame on hover
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{self.shown.name}: {self.shown.blurb}")
        self.setAccessibleName(f"{self.shown.name} theme")
        font_role(self, "body")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def apply_theme(self, t: Theme) -> None:
        self.updateGeometry()
        self.update()

    def _label_height(self) -> int:
        return math.ceil(QFontMetricsF(self.font()).height()) + 8

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(self.PICTURE.width() + 8, self.PICTURE.height() + 8 + self._label_height())

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return self.sizeHint()

    def paintEvent(self, event) -> None:   # noqa: N802
        own = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pic = QRectF(4, 4, self.PICTURE.width(), self.PICTURE.height())
        self.shown = themes.get(self.key)   # Yule with or without its decorations
        p.drawPixmap(pic.topLeft(), cached(f"{self.CACHE}:{self.key}:{self.shown.festive}",
                                           self.PICTURE, self.devicePixelRatioF(), self._draw))
        frame = pic.adjusted(-2.5, -2.5, 2.5, 2.5)
        if self.isChecked():
            p.setPen(QPen(QColor(own.accent), 2))
        elif self.underMouse() or self.hasFocus():
            p.setPen(QPen(QColor(own.muted), 1))
        else:
            p.setPen(QPen(QColor(own.edge), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(frame, 4, 4)
        label = QRectF(0, pic.bottom() + 4, self.width(), self._label_height() - 4)
        p.setFont(self.font())
        p.setPen(QColor(own.accent_hi if self.isChecked() else own.text))
        name = f"✓ {self.shown.name}" if self.isChecked() else self.shown.name
        p.drawText(label, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                   name)
        p.end()

    def _draw(self, p: QPainter, w: int, h: int) -> None:
        """The previewed theme's menu, two panels and a few bars, from its tokens."""
        t = self.shown
        p.fillRect(QRectF(0, 0, w, h), QColor(t.bg))
        if t.backdrop == "stone":   # Breach: the page's stone
            from . import breach
            p.fillRect(QRectF(0, 0, w, h), breach.tile_brush("stone"))
        nav = {"sidebar": QRectF(0, 0, 34, h), "rail": QRectF(0, 0, 14, h),
               "topbar": QRectF(0, 0, w, 13)}.get(t.nav, QRectF(0, 0, 14, h))
        p.fillRect(nav, QColor(t.nav_bg))
        if t.cyber:
            from . import cyber
            cyber.paint_preview_back(p, w, h, t, nav)
        if t.frame_art == "stone":   # Breach: the menu's darker stone
            from . import breach
            p.fillRect(nav, breach.tile_brush("stone"))
            p.fillRect(nav, QColor(0, 0, 0, 70))
        p.setPen(Qt.PenStyle.NoPen)
        if nav.width() < w:            # menu entries down the side
            for i in range(4):
                y = 10 + i * 10
                colour = QColor(t.accent if i == 0 else t.muted)
                p.setBrush(colour)
                if nav.width() > 20:
                    p.drawRoundedRect(QRectF(6, y, nav.width() - 12 - (i % 2) * 6, 3), 1, 1)
                else:
                    p.drawEllipse(QPointF(nav.width() / 2, y + 1.5), 2.2, 2.2)
            area = QRectF(nav.right() + 6, 6, w - nav.right() - 12, h - 12)
        else:                          # menu entries along the top
            for i in range(4):
                p.setBrush(QColor(t.accent if i == 0 else t.muted))
                p.drawRect(QRectF(8 + i * 22, 5, 15, 3))
            area = QRectF(6, nav.bottom() + 6, w - 12, h - nav.bottom() - 12)
        p.setBrush(QColor(t.text))
        p.drawRect(QRectF(area.left(), area.top(), 34, 4))           # the page title
        top = area.top() + 10
        half = (area.width() - 6) / 2
        for i in range(2):
            r = QRectF(area.left() + i * (half + 6), top, half, area.bottom() - top)
            self._panel(p, t, r)
            inner = r.adjusted(6, 6, -6, -6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.muted))
            p.drawRect(QRectF(inner.left(), inner.top(), inner.width() * 0.5, 3))
            if i == 0:                 # a number in the accent
                p.setBrush(QColor(t.accent_hi))
                p.drawRect(QRectF(inner.left(), inner.top() + 8, inner.width() * 0.4, 7))
            else:                      # bars in the chart colour
                for j, part in enumerate((0.5, 0.8, 0.35, 0.65, 0.9)):
                    bar_h = (inner.height() - 8) * part
                    p.setBrush(QColor(t.series))
                    p.drawRect(QRectF(inner.left() + j * 7, inner.bottom() - bar_h, 4, bar_h))
        if t.frame_art == "stone":   # Breach: stone edges, a chitin corner, the flesh
            from . import breach
            panels = [QRectF(area.left() + i * (half + 6), top, half, area.bottom() - top)
                      for i in range(2)]
            breach.paint_preview(p, w, h, t, nav, panels)
        if t.festive and t.pines:   # Yule: the fur trim and the header's swags, small
            if t.fur and nav.width() < w:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t.fur))
                p.drawRect(QRectF(nav.right() - 2.5, 0, 2.5, h))
            mid = area.left() + area.width() / 2
            paint_mini_swag(p, t, area.left() - 2, mid, 2.5, 6.0)
            paint_mini_swag(p, t, mid, area.right() + 2, 2.5, 6.0)

    @staticmethod
    def _panel(p: QPainter, t: Theme, r: QRectF) -> None:
        if t.cyber:
            from . import cyber
            cyber.paint_preview_panel(p, r, t)
        elif t.panel == "open":        # no fill, a hairline on top
            p.setPen(QPen(QColor(t.line), 1))
            p.drawLine(r.topLeft(), r.topRight())
        elif t.panel == "plate":       # a cut-corner plate with an edge
            p.setPen(QPen(QColor(t.edge), 1))
            p.setBrush(QColor(t.surface))
            p.drawPath(chamfer(r.adjusted(0.5, 0.5, -0.5, -0.5), 5))
        else:                          # a rounded card
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.surface))
            p.drawRoundedRect(r, 4, 4)


class Segmented(QFrame):
    """A segmented switch: exactly one of a few options is on (Want any / Want all)."""
    changed = Signal()

    def __init__(self, options: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setProperty("role", "seg")
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.keys = [key for key, _ in options]
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        for index, (key, label) in enumerate(options):
            b = button(label, "segItem")
            b.setCheckable(True)
            self.group.addButton(b, index)
            row.addWidget(b)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(lambda _i: self.changed.emit())

    def value(self) -> str:
        return self.keys[max(0, self.group.checkedId())]

    def set_value(self, key: str) -> None:
        self.group.button(self.keys.index(key)).setChecked(True)

    def button(self, key: str) -> QPushButton:
        return self.group.button(self.keys.index(key))


class Tabs(Themed, QFrame):
    """Tabs on top of a page: a segmented bar (Blue), underlined words (Gold) or engraved
    capitals with small diamonds between them (Violet). `group` is the QButtonGroup."""
    GAP = {"segmented": 2, "underline": 18, "engraved": 26}

    def __init__(self, labels: Iterable[str]):
        super().__init__()
        self.setProperty("role", "tabs")
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(3, 3, 3, 3)
        for index, label in enumerate(labels):
            b = button(label, "tab")
            b.setCheckable(True)
            font_role(b, "tab")
            self.group.addButton(b, index)
            self.row.addWidget(b)
        self.group.button(0).setChecked(True)
        self.group.buttonToggled.connect(lambda *_: self.update())   # the festive stripe

    _pad = 0
    _shift = 0

    def buttons(self) -> list[QPushButton]:
        return self.group.buttons()

    def apply_theme(self, t: Theme) -> None:
        self.row.setSpacing(self.GAP[t.tabs])
        self._pad = 3 if t.tabs == "segmented" else 0
        self._margins()

    def _margins(self) -> None:
        pad = self._pad
        self.row.setContentsMargins(pad, pad + self._shift, pad, pad)

    def own_baseline(self) -> float:
        """Where the tab labels' baseline sits without a shift (BaselineRow lines it up
        with the page title's)."""
        b = self.buttons()[0]
        fm = QFontMetricsF(b.font())
        return self._pad + (b.sizeHint().height() - fm.height()) / 2 + fm.ascent()

    def set_baseline_shift(self, dy: int) -> None:
        dy = max(0, dy)
        if dy != self._shift:
            self._shift = dy
            self._margins()

    def paintEvent(self, event) -> None:   # noqa: N802
        super().paintEvent(event)
        t = theme_of(self)
        if t.festive and t.tabs == "underline":   # Yule (1.0.0.44): a candy-cane stripe
            checked = self.group.checkedButton()
            if checked is not None and checked.isVisible():
                g = checked.geometry()
                p = QPainter(self)
                paint_candy(p, QRectF(g.left(), g.bottom() + 1 - CANDY_HEIGHT, g.width(),
                                      CANDY_HEIGHT), t)
                p.end()
            return
        if t.tabs != "engraved":
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent_dim))
        buttons = self.buttons()
        for a, b in zip(buttons, buttons[1:]):
            x = (a.geometry().right() + b.geometry().left()) / 2
            c = QPointF(x, a.geometry().center().y() + 1)
            p.drawPolygon([c + QPointF(0, -2.5), c + QPointF(2.5, 0), c + QPointF(0, 2.5),
                           c + QPointF(-2.5, 0)])
        p.end()


class Mark(QWidget):
    """The want / exclude mark of a list row: an empty ring or diamond, a filled one with a
    tick (want, green) or a cross (exclude, red)."""
    SIZE = 18

    def __init__(self):
        super().__init__()
        self.state = 0
        self.offset = 0
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_state(self, state: int) -> None:
        if state != self.state:
            self.state = state
            self.update()

    def set_offset(self, y: int) -> None:
        """Drawn this far down (on the middle of a text line beside it)."""
        if y != self.offset:
            self.offset = y
            self.setFixedSize(self.SIZE, self.SIZE + y)
            self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(9, 9)
        p.translate(0, self.offset)
        diamond = t.mark == "diamond"

        def shape(radius: float) -> QPainterPath:
            path = QPainterPath()
            if diamond:
                path.moveTo(c + QPointF(0, -radius))
                path.lineTo(c + QPointF(radius, 0))
                path.lineTo(c + QPointF(0, radius))
                path.lineTo(c + QPointF(-radius, 0))
                path.closeSubpath()
            else:
                path.addEllipse(c, radius, radius)
            return path
        pen = QPen(QColor(t.bg), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)
        if self.state == 1:
            p.fillPath(shape(8.6 if diamond else 8), QColor(t.good))
            p.setPen(pen)
            p.drawPolyline([QPointF(5.3, 9.2), QPointF(8, 11.8), QPointF(12.8, 6.6)])
        elif self.state == 2:
            p.fillPath(shape(8.6 if diamond else 8), QColor(t.bad))
            p.setPen(pen)
            p.drawLine(QPointF(6.4, 6.4), QPointF(11.6, 11.6))
            p.drawLine(QPointF(11.6, 6.4), QPointF(6.4, 11.6))
        else:
            p.setPen(QPen(QColor(t.edge if diamond else themes.mix(t.edge, t.text, 0.25)), 1.3))
            p.drawPath(shape(7.6 if diamond else 7.2))
        p.end()


class Gauge(QWidget):
    """A ring that fills with the regex length against the search box limit (red past it)."""

    def __init__(self, size: int = 40):
        super().__init__()
        self.setFixedSize(size, size)
        self.value, self.limit = 0, 1

    def set_value(self, value: int, limit: int) -> None:
        if (value, limit) != (self.value, self.limit):
            self.value, self.limit = value, max(1, limit)
            self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        p.setPen(QPen(QColor(t.edge), 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(r, 0, 360 * 16)
        over = self.value > self.limit
        share = min(1.0, self.value / self.limit)
        if share > 0:
            p.setPen(QPen(QColor(t.bad if over else t.graphic), 4.5, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap))
            p.drawArc(r, 90 * 16, -int(360 * 16 * share))
        p.end()


class NoteField(QPlainTextEdit):
    """A few lines of text that never show half a line: the visible height is snapped to
    whole lines (B2's note was cut through its last line). Offers the QLineEdit calls the
    builders use (text, setText, textEdited, setCursorPosition)."""
    textEdited = Signal(str)

    def __init__(self, lines: int = 3, min_lines: int = 1):
        super().__init__()
        self.lines, self.min_lines = lines, min_lines
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setTabChangesFocus(True)
        self._setting = False
        self.textChanged.connect(self._changed)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def _frame(self) -> float:
        doc = self.document().documentMargin() * 2
        m = self.contentsMargins()
        return doc + m.top() + m.bottom() + self.frameWidth() * 2

    def _line(self) -> float:
        return QFontMetricsF(self.font()).lineSpacing()

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(200, math.ceil(self._frame() + self.lines * self._line()))

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        # never shorter than its scroll bar (arrows and handle) needs, once the text is longer
        # (its container's hint: a hidden bar's own hint is empty)
        m = self.contentsMargins()
        scroll = self.verticalScrollBar()
        holder = scroll.parentWidget() or scroll
        bar = (max(scroll.minimumSizeHint().height(), holder.minimumSizeHint().height())
               + m.top() + m.bottom())
        return QSize(80, max(bar, math.ceil(self._frame() + self.min_lines * self._line())))

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        line = self._line()
        inner = self.viewport().height() + self.viewportMargins().bottom()
        doc = self.document().documentMargin() * 2
        whole = max(1, int((inner - doc) // line))
        extra = max(0, int(inner - doc - whole * line))
        if self.viewportMargins().bottom() != extra:
            self.setViewportMargins(0, 0, 0, extra)

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, value: str) -> None:   # noqa: N802
        self._setting = True
        self.setPlainText(value)
        self._setting = False

    def setCursorPosition(self, position: int) -> None:   # noqa: N802
        cursor = self.textCursor()
        cursor.setPosition(min(position, len(self.toPlainText())))
        self.setTextCursor(cursor)
        self.verticalScrollBar().setValue(0)

    def _changed(self) -> None:
        if not self._setting:
            self.textEdited.emit(self.toPlainText())


class StatusDot(QWidget):
    """A small dot: green (ok), red (problem) or grey."""

    def __init__(self, size: int = 8):
        super().__init__()
        self.ok: bool | None = None
        self.setFixedSize(size + 4, size + 4)

    def set_ok(self, ok: bool | None) -> None:
        if ok != self.ok:
            self.ok = ok
            self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.help if self.ok is None else t.good if self.ok else t.bad))
        r = (self.width() - 4) / 2
        c = QPointF(self.width() / 2, self.height() / 2)
        if t.mark == "diamond":
            p.drawPolygon([c + QPointF(0, -r), c + QPointF(r, 0), c + QPointF(0, r),
                           c + QPointF(-r, 0)])
        else:
            p.drawEllipse(c, r, r)
        p.end()


class NumberTile(Panel):
    """A number with its label and a note, and an optional small chart under it. `set_gift`
    (1.0.0.44): the n-th of a row of presents, wrapped with the theme's n-th ribbon where the
    theme has ribbons and its decorations are on."""

    gift: int | None = None

    def set_gift(self, index: int | None) -> None:
        self.gift = index
        set_prop(self.value, "odd", "true" if index is not None and index % 2 else "false")
        self.update()

    def paint_decoration(self, p: QPainter, t: Theme) -> None:
        if self.gift is not None and t.festive and t.ribbons:
            paint_ribbon(p, self.width(), t.ribbons[self.gift % len(t.ribbons)], t.radius)

    def __init__(self, foot: QWidget | None = None):
        super().__init__()
        self.label = Heading()
        self.value = text("", "", "kpi")
        self.note = text("", "help", "small", wrap=True)
        self.foot = foot
        col = vbox(self.label, self.value, self.note, spacing=2)
        col.addStretch(1)
        if foot is not None:
            col.addSpacing(6)
            col.addWidget(foot)
        self.setLayout(col)

    def show_tile(self, tile) -> None:
        """A history_view.Tile: label, value, note, alert (bad colour)."""
        self.label.setText(tile.label)
        self.value.setText(tile.value)
        self.note.setText(tile.note or " ")
        self.note.setToolTip(tile.note if len(tile.note) > 40 else "")
        set_prop(self.value, "role", "bad" if tile.alert else "")


# ---- icons ----------------------------------------------------------------------------------

def nav_icon(name: str, t: Theme, on_colour: str | None = None) -> QIcon:
    """The line icons (theme.py's drawings) in the theme's colours: muted, accent when on."""
    from .theme import _draw_icon
    icon = QIcon()
    for colour, state in ((t.muted, QIcon.State.Off), (on_colour or t.accent_hi, QIcon.State.On)):
        for size in (18, 36, 54):
            icon.addPixmap(_draw_icon(name, QColor(colour), size), QIcon.Mode.Normal, state)
    return icon


# ---- backdrop -------------------------------------------------------------------------------

BACKDROP_SCALE = 4
"""The glows are smooth: drawn at a quarter of the size and scaled up (a small cached pixmap)."""


def _glows(t: Theme) -> list[tuple[float, float, float, str, float]]:
    if t.backdrop == "glow":
        return [(0.3, 0.0, 1.0, themes.mix(t.bg, t.accent, 0.10), 0.9)]
    if t.backdrop == "night":
        return [(0.12, -0.1, 0.65, themes.mix(t.bg, t.accent, 0.28), 0.55),
                (1.0, 1.05, 0.55, themes.mix(t.bg, t.accent, 0.18), 0.5),
                (0.7, 0.15, 0.3, themes.mix(t.bg, t.accent, 0.14), 0.35)]
    return []


def paint_backdrop(widget: QWidget, p: QPainter, t: Theme, rect: QRectF | None = None) -> None:
    """The window's background: flat (Blue), a warm glow from the top left (Gold) or a night
    sky with soft violet glows and faint stars (Violet). Cached; stars are a few dots."""
    rect = rect or QRectF(widget.rect())
    if t.backdrop == "stone":   # Breach (1.0.9.5): ui/breach.py (its stone covers everything)
        from . import breach
        breach.paint_backdrop(widget, p, t, rect)
        return
    if t.cyber:
        from . import cyber
        cyber.paint_backdrop(widget, p, t, rect)
        return
    p.fillRect(rect, QColor(t.bg))
    if t.backdrop == "pine":
        paint_pine(widget, p, t, rect)
        return
    glows = _glows(t)
    if glows:
        small = QSize(max(1, int(rect.width()) // BACKDROP_SCALE),
                      max(1, int(rect.height()) // BACKDROP_SCALE))

        def draw(q: QPainter, w: float, h: float) -> None:
            for x, y, r, colour, a in glows:
                g = QRadialGradient(QPointF(w * x, h * y), max(w, h) * r)
                g.setColorAt(0, _with_alpha(colour, a))
                g.setColorAt(1, _with_alpha(colour, 0))
                q.fillRect(QRectF(0, 0, w, h), g)
        pm = cached(f"glow:{t.key}", small, 1.0, draw)
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(rect, pm, QRectF(pm.rect()))
        p.restore()
    if t.backdrop == "night":
        rnd = random.Random(7)
        p.setPen(Qt.PenStyle.NoPen)
        area = rect.width() * rect.height()
        for _ in range(int(min(90, area / 14000))):
            x, y = rect.left() + rnd.random() * rect.width(), rect.top() + rnd.random() * rect.height()
            p.setBrush(_with_alpha(t.accent_hi, rnd.uniform(0.05, 0.2)))
            radius = rnd.uniform(0.5, 1.1)
            p.drawEllipse(QPointF(x, y), radius, radius)


PINE_TILE = 160


def paint_pine(widget: QWidget, p: QPainter, t: Theme, rect: QRectF) -> None:
    """The Yule theme's background (1.0.0.44): pine green, a little lighter at the top, with a
    very faint texture of short needle strokes (a cached tile, half strength), so text stays as
    readable as on the flat colour."""
    g = QLinearGradient(0, rect.top(), 0, rect.bottom())
    g.setColorAt(0, QColor(themes.mix(t.bg, t.surface, 0.55)))
    g.setColorAt(0.6, QColor(t.bg))
    g.setColorAt(1, QColor(themes.mix(t.bg, "#000000", 0.18)))
    p.fillRect(rect, g)

    def draw(q: QPainter, w: float, h: float) -> None:
        rnd = random.Random(1225)
        for _ in range(110):
            x, y = rnd.random() * w, rnd.random() * h
            angle = rnd.uniform(-0.9, 0.9) + (math.pi / 2 if rnd.random() < 0.5 else 0)
            length = rnd.uniform(4, 9)
            dark = rnd.random() < 0.4
            q.setPen(QPen(_with_alpha("#000000" if dark else t.surface,
                                      rnd.uniform(0.12, 0.25) if dark
                                      else rnd.uniform(0.25, 0.45)), 1.0))
            for dx in (0, -w, w):   # wrap at the tile's edges: no seams
                for dy in (0, -h, h):
                    q.drawLine(QPointF(x + dx, y + dy),
                               QPointF(x + dx + math.cos(angle) * length,
                                       y + dy + math.sin(angle) * length))
    tile = cached(f"pine:{t.key}", QSize(PINE_TILE, PINE_TILE), widget.devicePixelRatioF(), draw)
    p.save()
    p.setOpacity(0.5)
    p.drawTiledPixmap(rect, tile)
    p.restore()


# ---- a name that wraps, never cut (v0.48.2) -----------------------------------------------------

class Wrapped(Label):
    """A label that takes the width its column gives it and wraps to as many lines as its text
    needs: never cut, never widening the column. Its least height follows its width, so a
    layout that sizes rows from size hints (a grid in a two-column panel) still gives it
    every line: Find upgrades' "…Recharge Rat" and All stats' cut names (v0.48.2)."""

    def __init__(self, value: str = "", role: str = "", font: str = "body"):
        super().__init__(value)
        if role:
            self.setProperty("role", role)
        if font:
            font_role(self, font)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return QSize(40, super().minimumSizeHint().height())

    def heightForWidth(self, width: int) -> int:   # noqa: N802
        """The text's height at this width. QLabel's own answer never goes below the
        minimum height, which _fit sets from it: a name that once wrapped narrow stayed that
        tall after the room grew back (the Gold theme's Mixes table, v0.52.1)."""
        if self.minimumHeight() <= 0:
            return super().heightForWidth(width)
        from PySide6.QtGui import Qt as QtGuiNamespace   # mightBeRichText lives there
        m = self.contentsMargins()
        room = max(1, width - m.left() - m.right() - 2 * self.margin())
        flags = int(self.alignment()) | int(Qt.TextFlag.TextWordWrap)
        if self.textFormat() == Qt.TextFormat.RichText or (
                self.textFormat() == Qt.TextFormat.AutoText
                and QtGuiNamespace.mightBeRichText(self.text())):
            from PySide6.QtGui import QTextDocument
            doc = QTextDocument()
            doc.setDocumentMargin(0)
            doc.setDefaultFont(self.font())
            option = doc.defaultTextOption()       # as QLabel: break between words only
            option.setWrapMode(option.WrapMode.WordWrap)
            doc.setDefaultTextOption(option)
            doc.setHtml(self.text())
            doc.setTextWidth(room)
            text = int(doc.size().height() + 0.999)
        else:
            text = self.fontMetrics().boundingRect(0, 0, room, 1 << 20, flags,
                                                   self.text()).height()
        return text + m.top() + m.bottom() + 2 * self.margin()

    def _fit(self) -> None:
        need = self.heightForWidth(max(40, self.width()))
        if need > 0 and need != self.minimumHeight():
            self.setMinimumHeight(need)     # a width change only: no loop

    def setText(self, value: str) -> None:   # noqa: N802
        super().setText(value)
        self._fit()

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()


# ---- one line cut with "…" (v0.34.0) ------------------------------------------------------------

class Elided(Label):
    """A label on one line that is cut with "…" when it has less room than its text (the
    full text stays its text() and goes into its tooltip); never wraps, never widens its
    row."""

    def __init__(self, value: str = "", role: str = "", font: str = "body"):
        super().__init__(value)
        if role:
            self.setProperty("role", role)
        if font:
            font_role(self, font)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return QSize(40, super().minimumSizeHint().height())

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().windowText().color())
        r = self.contentsRect()
        fm = QFontMetricsF(self.font())
        shown = fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, r.width())
        self.setToolTip(self.text() if shown != self.text() else "")
        # left unless the label was set to centre (the wheel preview's lines, v0.71.4)
        across = self.alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask
        if across != Qt.AlignmentFlag.AlignHCenter:
            across = Qt.AlignmentFlag.AlignLeft
        p.drawText(r, int(across | Qt.AlignmentFlag.AlignTop), shown)
        p.end()


# ---- sheets: a panel over the page (v0.34.0) -------------------------------------------------

class SheetPanel(Panel):
    """The panel of a Sheet: filled in every theme (an open panel would show the page
    through it)."""

    def __init__(self, layout=None):
        super().__init__(layout)
        self.setProperty("role", "sheet")

    def apply_theme(self, t: Theme) -> None:
        # padding on every side whatever the theme's panel margins (an open panel has none
        # at its sides)
        left, top, right, bottom = t.panel_margins
        self.setContentsMargins(max(left, 22), max(top, 18), max(right, 22), max(bottom, 18))

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        if t.panel == "plate":
            super().paintEvent(event)
        else:
            QFrame.paintEvent(self, event)   # the style sheet fills and edges it


class Sheet(Themed, QWidget):
    """Rarely used settings or a long list, over the page: a dimmed page behind, a panel in
    the middle with a heading and Close. A child of the page, so it never leaves the window
    and never changes its size; Esc, Close or a click beside the panel closes it. The body
    scrolls when the page is short."""
    closed = Signal()
    WIDTH = 720
    # False: the page shows dimmed behind the panel. True: the window's own backdrop
    # (paint_backdrop, lined up with the window's) hides the page completely, for a panel
    # wide and tall enough that a dimmed page beside it would still be read (Find upgrades,
    # v0.52.1).
    COVER = False

    def __init__(self, page: QWidget, title: str):
        from PySide6.QtWidgets import QScrollArea
        super().__init__(page)
        self.page = page
        self.heading = Heading(title)
        self.close_button = button("Close", "quiet")
        self.close_button.clicked.connect(self.close_sheet)
        head = BaselineRow(self.heading, spacing=12, stretch_at=1)
        head.add(self.close_button)
        self.body = QWidget()
        self.column = QVBoxLayout(self.body)
        self.column.setContentsMargins(0, 0, 8, 0)
        self.column.setSpacing(12)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        col = QVBoxLayout()
        col.setSpacing(12)
        col.addWidget(head)
        col.addWidget(self.scroll, 1)
        self.panel = SheetPanel(col)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        page.installEventFilter(self)
        self.hide()

    def open_sheet(self) -> None:
        self.setGeometry(self.page.rect())
        self._place()
        self.raise_()
        self.show()
        self.setFocus()

    def close_sheet(self) -> None:
        if self.isVisible():
            self.hide()
            self.closed.emit()

    def eventFilter(self, obj, event) -> bool:   # noqa: N802
        # 1.0.0.37: also while the page is hidden (another page shown: a theme switch in
        # Settings gives the pages another size, and the sheet kept the old one), and on the
        # page's show after a theme switch
        if obj is self.page and not self.isHidden() and (
                event.type() == QEvent.Type.Resize
                or event.type() == QEvent.Type.Show and self._stale):
            self.follow_page()
        return False

    _stale = False
    """A theme switch since the sheet was last placed: its content is measured again."""

    def apply_theme(self, t: Theme) -> None:
        super().apply_theme(t)
        self._stale = True

    def follow_page(self) -> None:
        """The page's whole size and, after a theme switch, the content measured again with
        the theme's fonts (`refit`), as a fresh open does (1.0.0.37, the maintainer's test: Find
        upgrades kept the size and arrangement of the theme it opened in). On the page's
        resize, on its show after a theme switch and from the main window's theme switch."""
        if self.isHidden():
            return
        remeasure, self._stale = self._stale, False
        self.setGeometry(self.page.rect())
        self._place()
        if remeasure:
            self.refit()
        # the layout pass that follows works from fresh sizes: sizes cached at the old width
        # between placing and that pass split Find upgrades' rows evenly after a switch
        refresh_layouts(self.panel)

    def refit(self) -> None:
        """After a theme switch: what the sheet worked out from the old theme's fonts."""
        self._place()

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        margin = 24
        width = min(self.WIDTH, self.width() - 2 * margin)
        self.panel.setParent(self) if self.panel.parent() is not self else None
        # the whole body's height at this width (the scroll area's own hint is small)
        m = self.panel.contentsMargins()
        inner = width - m.left() - m.right() - self.column.contentsMargins().right()
        self.column.invalidate()
        body = (self.column.totalHeightForWidth(inner) if self.column.hasHeightForWidth()
                else self.column.totalSizeHint().height())
        need = (m.top() + m.bottom() + self.heading.parentWidget().sizeHint().height()
                + self.panel.layout().spacing() + body + 4)
        height = min(need, self.height() - 2 * margin)
        self.panel.setGeometry((self.width() - width) // 2, margin, width, max(120, height))
        self.panel.show()

    def keyPressEvent(self, event) -> None:   # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close_sheet()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:   # noqa: N802
        if not self.panel.geometry().contains(event.position().toPoint()):
            self.close_sheet()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        if self.COVER:
            window = self.window()
            origin = QPointF(self.mapFrom(window, window.rect().topLeft()))
            paint_backdrop(self, p, t, QRectF(origin, QSizeF(window.size())))
        else:
            p.fillRect(self.rect(), _with_alpha(t.bg, 0.72))
        p.end()


# ---- the Settings page's section list (v0.34.0) ----------------------------------------------

class SectionButton(Themed, QAbstractButton):
    """An entry of a section list: its name and a short line of what is in it; the shown
    one is marked with the accent (a bar and a light fill). `set_note` puts a short warning
    ("Unsaved changes") in the warning colour in place of the line."""

    def __init__(self, title: str, sub: str):
        super().__init__()
        self.title, self.sub = title, sub
        self.note = ""
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self.setToolTip(sub)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def apply_theme(self, t: Theme) -> None:
        self.updateGeometry()
        self.update()

    def set_note(self, note: str) -> None:
        if note != self.note:
            self.note = note
            self.setToolTip(f"{note}. {self.sub}" if note else self.sub)
            self.update()

    def _fonts(self):
        t = theme_of(self)
        return t.font("body"), t.font("small")

    def sizeHint(self) -> QSize:   # noqa: N802
        body, small = self._fonts()
        h = QFontMetricsF(body).height() + QFontMetricsF(small).height() + 18
        w = max(QFontMetricsF(body).horizontalAdvance(self.title),
                QFontMetricsF(small).horizontalAdvance(self.sub)) + 30
        return QSize(math.ceil(w), math.ceil(h))

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        body, small = self._fonts()
        return QSize(120, self.sizeHint().height())

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0, 1, 0, -1)
        radius = float(t.radius_control)
        if self.isChecked():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_with_alpha(t.ring, 0.13))
            p.drawRoundedRect(r, radius, radius)
            p.setBrush(QColor(t.ring))
            p.drawRoundedRect(QRectF(r.left(), r.top() + 8, 3, r.height() - 16), 1.5, 1.5)
        elif self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.raised))
            p.drawRoundedRect(r, radius, radius)
        body, small = self._fonts()
        fb, fs = QFontMetricsF(body), QFontMetricsF(small)
        room = r.width() - 24
        y = r.top() + 8 + fb.ascent()
        p.setFont(body)
        p.setPen(QColor(t.accent_hi if self.isChecked() else t.text))
        p.drawText(QPointF(r.left() + 14, y), fb.elidedText(self.title, Qt.TextElideMode.ElideRight, room))
        p.setFont(small)
        p.setPen(QColor(t.warn if self.note else t.muted))
        p.drawText(QPointF(r.left() + 14, y + fb.descent() + 3 + fs.ascent()),
                   fs.elidedText(self.note or self.sub, Qt.TextElideMode.ElideRight, room))
        p.end()


# ---- a wrapping row, the app's mark (v0.34.2) ------------------------------------------------

class FlowBox(QWidget):
    """Widgets left to right, wrapping onto the next line when the row is narrow (the
    Appearance previews, the reads page's summary)."""

    def __init__(self, *widgets: QWidget, spacing: int = 16, line_spacing: int = 12):
        from .widgets import FlowLayout
        super().__init__()
        self.flow = FlowLayout(self, spacing=spacing, line_spacing=line_spacing)
        for w in widgets:
            self.flow.addWidget(w)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:   # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:   # noqa: N802
        return self.flow.heightForWidth(width)


class AppMark(Themed, QWidget):
    """The app's logo in the window theme's accent (the menus, About; v0.40.0), drawn at the
    screen's device pixels so each size gets its own file (ui/app_icon.py: the 16 px drawing,
    the small head from 20 px, the full logo from 32 px); again after a theme switch."""

    def __init__(self, size: int = 64, tooltip: str = ""):
        super().__init__()
        self._size = size
        self._colour: str | None = None
        self.setFixedSize(size, size)
        if tooltip:
            self.setToolTip(tooltip)

    def hat_room(self, t: Theme) -> int:
        """The room above the logo for Yule's Santa hat (1.0.0.44): the mark grows upward by
        it, so the logo keeps its size."""
        from . import app_icon
        return math.ceil(self._size * app_icon.HAT_ROOM) if t.festive else 0

    def apply_theme(self, t: Theme) -> None:
        self._colour = t.logo or t.accent
        self.setFixedSize(self._size, self._size + self.hat_room(t))
        self.update()

    def colour(self) -> str:
        t = theme_of(self)
        return self._colour or t.logo or t.accent

    def paintEvent(self, event) -> None:   # noqa: N802
        from . import app_icon
        p = QPainter(self)
        t = theme_of(self)
        rect = QRectF(0, self.hat_room(t), self._size, self._size)
        app_icon.draw(p, rect, self.colour())
        if t.festive:   # Yule (1.0.0.44): the logo wears a Santa hat
            app_icon.draw_hat(p, rect, t.accent, t.text)
        p.end()


def paint_mini_swag(p: QPainter, t: Theme, x0: float, x1: float, y: float, sag: float,
                    tails: float = 0.0) -> None:
    """A tiny garland for the Appearance previews (Yule): a pine swag sagging `sag` px between
    two red bows at (x0, y) and (x1, y), a few baubles; with `tails` it hangs that far down
    both ends."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath(QPointF(x0, y))
    path.quadTo(QPointF((x0 + x1) / 2, y + 2 * sag), QPointF(x1, y))
    if tails:
        for x in (x0, x1):
            tail = QPainterPath(QPointF(x, y))
            tail.quadTo(QPointF(x + (1.2 if x == x0 else -1.2), y + tails * 0.5),
                        QPointF(x, y + tails))
            p.setPen(QPen(QColor(t.pines[1]), 2.6, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap))
            p.drawPath(tail)
    for colour, width in ((t.pines[0], 4.2), (t.pines[2], 2.6)):
        p.setPen(QPen(QColor(colour), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    for i, share in enumerate((0.22, 0.45, 0.68, 0.86)):
        point = path.pointAtPercent(share)
        p.setBrush(QColor(t.bulbs[i % len(t.bulbs)] if t.bulbs else t.accent))
        p.drawEllipse(QPointF(point.x(), point.y() + 1.6), 1.5, 1.5)
    for x in (x0, x1):   # the bows
        p.setBrush(QColor(t.ribbons[-1] if t.ribbons else t.accent))
        p.drawEllipse(QPointF(x - 1.6, y), 1.6, 1.1)
        p.drawEllipse(QPointF(x + 1.6, y), 1.6, 1.1)
        p.drawEllipse(QPointF(x, y), 0.8, 0.8)
    p.restore()


# ---- Settings > Appearance > In-game windows (v0.34.0) ----------------------------------------

class IngamePreview(ThemePreview):
    """A picture of the in-game windows in the theme `key`: the map overlay and the regex
    wheel over a dark scene (our own drawing, no game art)."""
    CACHE = "ingame-preview"

    def _draw(self, p: QPainter, w: int, h: int) -> None:
        t = self.shown
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor("#1d2620"))
        g.setColorAt(1, QColor("#2b2419"))
        p.fillRect(QRectF(0, 0, w, h), g)
        for x, y, r, c in ((w * 0.30, h * 0.30, 34, "#6b5a2e"),
                           (w * 0.85, h * 0.85, 26, "#4c3a22")):
            rg = QRadialGradient(QPointF(x, y), r)
            rg.setColorAt(0, QColor(c))
            rg.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(0, 0, w, h), rg)
        # the map overlay, top right
        r = QRectF(w - 70, 6, 64, 40)
        fill = QColor(t.panel_fill)
        fill.setAlphaF(0.94)
        p.setBrush(fill)
        if t.frame_art == "stone":   # Breach: a price window instead: stone, chitin, flesh
            from . import breach
            r = QRectF(w - 82, 4, 78, 62)
            breach.paint_mini_frame(p, r, 0.32)
        elif t.cyber:
            from . import cyber
            cyber.paint_preview_panel(p, r, t)
        elif t.panel == "plate":
            p.setPen(QPen(QColor(t.edge), 1))
            p.drawPath(chamfer(r.adjusted(0.5, 0.5, -0.5, -0.5), 5))
        elif t.panel == "open":
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(r)
            p.setPen(QPen(QColor(t.accent_dim), 1))
            p.drawLine(r.topLeft(), r.topRight())
        else:
            p.setPen(QPen(QColor(t.line), 1))
            p.drawRoundedRect(r, 4, 4)
        p.setPen(Qt.PenStyle.NoPen)
        x0 = r.left() + (8 if t.frame_art else 6)   # Breach: off the chitin and the flesh
        bars = r.left() + (24 if t.frame_art else 6)
        p.setBrush(QColor(t.text))
        p.drawRect(QRectF(x0, r.top() + 6, 26, 3))
        p.setBrush(QColor(t.accent_hi))
        p.drawRect(QRectF(x0, r.top() + 13, 18, 6))
        p.setBrush(QColor(t.series))
        for j, part in enumerate((0.5, 0.8, 0.4, 0.7, 0.9, 0.55)):
            bh = 12 * part
            p.drawRect(QRectF(bars + j * 6, r.bottom() - 5 - bh, 3.5, bh))
        if t.festive and t.pines:   # Yule: the garland lies on the overlay, tails down its sides
            paint_mini_swag(p, t, r.left() - 1, r.right() + 1, r.top() - 0.5, 4.0,
                            tails=r.height() * 0.55)
        # the regex wheel, bottom left: eight slices, one lifted
        c = QPointF(36, h - 34)
        outer, inner = 28.0, 11.0
        for i in range(8):
            a0 = -90 + i * 45 + 2
            lift = 3.0 if i == 1 else 0.0
            mid = math.radians(a0 + 20.5)
            cc = c + QPointF(math.cos(mid) * lift, math.sin(mid) * lift)
            box = QRectF(cc.x() - outer, cc.y() - outer, 2 * outer, 2 * outer)
            path = QPainterPath()
            path.arcMoveTo(box, -a0)
            path.arcTo(box, -a0, -41)
            path.arcTo(QRectF(cc.x() - inner, cc.y() - inner, 2 * inner, 2 * inner),
                       -a0 - 41, 41)
            path.closeSubpath()
            slice_fill = QColor(t.accent if i == 1 else t.panel_fill)
            slice_fill.setAlphaF(0.95)
            p.setBrush(slice_fill)
            p.setPen(QPen(QColor(t.edge), 0.8))
            p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.panel_fill))
        p.drawEllipse(c, inner - 2, inner - 2)
        p.setBrush(QColor(t.text))
        p.drawRect(QRectF(c.x() - 5, c.y() - 1.5, 10, 3))
