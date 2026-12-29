"""Cyberpunk's own drawing: cyan and magenta light on near-black, cut corners, a faint grid.

Everything is painted by this code, no picture files. Who uses it, always through the theme's
token `cyber`, never its name (off in the other themes, which stay exactly as they were):
- `paint_backdrop`: the main window's background, a grid with light from two corners.
- `paint_frame`: the in-game windows' cut-corner outline with its glow drawn inside the edge (a
  window can't draw outside itself).
- `paint_card`, `paint_nav`, `paint_bar`, `paint_share`: the cards, the menu's edge, the charts.
- `paint_text_glow`: the light under big numbers and titles.

Drawings are cached by size (kit.cached, kit.paint_sized). **Motion**: only `glitch`, a
GLITCH_MS flicker when an in-game window opens; with Reduce motion there is none.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
)
from PySide6.QtWidgets import QLabel, QWidget

from . import themes

CUT = 13
"""The cut corners (top left, bottom right), px: the windows' margins keep text off them."""
GLITCH_MS = 230
GLOWING = ("pageTitle", "kpi", "itemTitle", "estimate")
"""The font roles that shine (kit's font filter calls `paint_text_glow` for them)."""


def _c(colour: str, alpha: float = 1.0) -> QColor:
    c = QColor(colour)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


# ---- shapes -------------------------------------------------------------------------------------

def shape(r: QRectF, inset: float = 0.0) -> QPainterPath:
    """A panel's outline: the top left and bottom right corners cut."""
    r = r.adjusted(inset, inset, -inset, -inset)
    c = max(0.0, min(CUT, r.height() * 0.3, r.width() * 0.3) - inset * 0.6)
    path = QPainterPath(QPointF(r.left() + c, r.top()))
    for x, y in ((r.right(), r.top()), (r.right(), r.bottom() - c), (r.right() - c, r.bottom()),
                 (r.left(), r.bottom()), (r.left(), r.top() + c)):
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def edge_brush(r: QRectF, t) -> QBrush:
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor(t.second))
    g.setColorAt(1, QColor(t.accent))
    return QBrush(g)


def _glow_in(p: QPainter, path: QPainterPath, brush: QBrush) -> None:
    """Light falling inwards from an outline: wide faint strokes, clipped to the shape."""
    p.save()
    p.setClipPath(path)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for width, alpha in ((22, 0.045), (14, 0.06), (8, 0.09), (4, 0.14)):
        p.setOpacity(alpha)
        p.setPen(QPen(brush, width))
        p.drawPath(path)
    p.restore()


# ---- the in-game windows' frames ------------------------------------------------------------------

def paint_frame(p: QPainter, rect: QRectF, t, opacity: float, fill: str | None,
                edge: str | None) -> None:
    """A window's background and edge (ingame.paint_frame). Only the fill fades with the
    opacity setting. A frame inside a window (its own fill or edge) is plain."""
    from . import kit
    r = QRectF(rect)
    inner = fill is not None or edge is not None
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if inner:
        path = shape(r, 0.5)
        p.setOpacity(max(0.0, min(1.0, opacity)))
        p.fillPath(path, QColor(fill or t.panel_fill))
        p.setOpacity(1.0)
        p.setPen(QPen(QColor(edge or t.edge), 1))
        p.drawPath(path)
        p.restore()
        return
    size = QSize(max(1, round(r.width())), max(1, round(r.height())))
    dpr = p.device().devicePixelRatioF() if p.device() is not None else 1.0
    p.setOpacity(max(0.0, min(1.0, opacity)))
    p.drawPixmap(r.topLeft(), kit.cached(f"cyber-fill:{t.key}", size, dpr,
                                         lambda q, w, h: _fill(q, QRectF(0, 0, w, h), t)))
    p.setOpacity(1.0)
    p.drawPixmap(r.topLeft(), kit.cached(f"cyber-edge:{t.key}", size, dpr,
                                         lambda q, w, h: _edge(q, QRectF(0, 0, w, h), t)))
    p.restore()


def _fill(p: QPainter, r: QRectF, t) -> None:
    path = shape(r, 0.75)
    p.fillPath(path, QColor(t.panel_fill))
    _glow_in(p, path, edge_brush(r, t))


def _edge(p: QPainter, r: QRectF, t) -> None:
    p.setPen(QPen(edge_brush(r, t), 1.6))
    p.drawPath(shape(r, 0.9))


# ---- the main window ------------------------------------------------------------------------------

def paint_backdrop(widget: QWidget, p: QPainter, t, rect: QRectF) -> None:
    from . import kit
    p.fillRect(rect, QColor(t.bg))
    if rect == QRectF(widget.rect()):
        kit.paint_sized(widget, p, f"cyber-back:{t.key}", lambda q, w, h: _grid(q, w, h, t))
    else:   # a sheet over the page, lined up with its window
        p.drawPixmap(rect.topLeft(), kit.cached(f"cyber-back:{t.key}", rect.size().toSize(),
                                                widget.devicePixelRatioF(),
                                                lambda q, w, h: _grid(q, w, h, t)))


def _grid(p: QPainter, w: float, h: float, t) -> None:
    for x, y, colour in ((0.0, 0.0, t.accent), (1.0, 1.0, t.second)):
        g = QRadialGradient(QPointF(w * x, h * y), max(w, h) * 0.55)
        g.setColorAt(0, _c(colour, 0.10))
        g.setColorAt(1, _c(colour, 0))
        p.fillRect(QRectF(0, 0, w, h), g)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setPen(QPen(_c(t.accent, 0.075), 1))
    for x in range(0, int(w) + 1, 32):
        p.drawLine(x, 0, x, int(h))
    for y in range(0, int(h) + 1, 32):
        p.drawLine(0, y, int(w), y)


def paint_card(widget: QWidget, p: QPainter, t) -> None:
    """Over a card's fill (the style sheet's), under its contents."""
    from . import kit
    if widget.width() < 24 or widget.height() < 18:
        return
    kit.paint_sized(widget, p, f"cyber-card:{t.key}",
                    lambda q, w, h: _card(q, QRectF(0, 0, w, h), t))


def _card(p: QPainter, r: QRectF, t) -> None:
    """A thin edge, lit from the top."""
    g = QLinearGradient(0, 0, 0, 34)
    g.setColorAt(0, _c(t.accent, 0.20))
    g.setColorAt(1, _c(t.accent, 0))
    p.fillRect(QRectF(0, 0, r.width(), 34), g)
    p.setPen(QPen(QColor(t.line), 1))
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    line = QLinearGradient(0, 0, r.width(), 0)
    line.setColorAt(0, QColor(t.accent))
    line.setColorAt(1, QColor(t.second))
    p.fillRect(QRectF(0, 0, r.width(), 2), line)


def paint_nav(widget: QWidget, p: QPainter, t) -> None:
    """The icon bar's edge towards the pages: a line and its light."""
    w, h = widget.width(), widget.height()
    wash = QLinearGradient(w, 0, w - 16, 0)
    wash.setColorAt(0, _c(t.accent, 0.20))
    wash.setColorAt(1, _c(t.accent, 0))
    p.fillRect(QRectF(w - 16, 0, 16, h), wash)
    line = QLinearGradient(0, 0, 0, h)
    line.setColorAt(0, QColor(t.accent))
    line.setColorAt(1, QColor(t.second))
    p.fillRect(QRectF(w - 2, 0, 2, h), line)


# ---- charts ---------------------------------------------------------------------------------------

def paint_bar(p: QPainter, r: QRectF, t, slow: bool) -> None:
    """A finished map's column; one slower than the median in the second colour (the dashed
    median line says the same without colour)."""
    colour = t.second if slow else t.series
    for grow, alpha in ((3, 0.10), (1.5, 0.16)):
        p.fillRect(r.adjusted(-grow, -grow, grow, 0), _c(colour, alpha))
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor(colour))
    g.setColorAt(1, QColor(themes.mix(colour, t.surface, 0.62)))
    p.fillRect(r, g)


def paint_share(p: QPainter, w: float, h: float, t, share: float) -> None:
    """The playing time's bar."""
    p.fillRect(QRectF(0, 0, w, h), QColor(t.raised))
    g = QLinearGradient(0, 0, w, 0)
    g.setColorAt(0, QColor(t.graphic))
    g.setColorAt(1, QColor(t.second))
    p.fillRect(QRectF(0, 0, max(h, w * share), h), g)


# ---- glowing text ---------------------------------------------------------------------------------

def paint_text_glow(label: QLabel, t, role: str) -> None:
    """The light under a title or a big number, drawn just before the label draws its text."""
    if not label.text() or label.wordWrap() or label.textFormat() == Qt.TextFormat.RichText:
        return
    r = QRectF(label.contentsRect())
    fm = label.fontMetrics()
    flags = label.alignment()
    x = r.left()
    if flags & Qt.AlignmentFlag.AlignHCenter:
        x = r.left() + (r.width() - fm.horizontalAdvance(label.text())) / 2
    elif flags & Qt.AlignmentFlag.AlignRight:
        x = r.right() - fm.horizontalAdvance(label.text())
    y = r.top() + (r.height() - fm.height()) / 2 + fm.ascent()
    if flags & Qt.AlignmentFlag.AlignTop:
        y = r.top() + fm.ascent()
    elif flags & Qt.AlignmentFlag.AlignBottom:
        y = r.bottom() - fm.descent()
    p = QPainter(label)
    p.setFont(label.font())
    if role == "pageTitle":   # its two colours slipped apart
        for dx, colour in ((-1.6, t.second), (1.6, t.accent)):
            p.setPen(QColor(colour))
            p.drawText(QPointF(x + dx, y), label.text())
    else:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addText(QPointF(x, y), label.font(), label.text())
        colour = label.palette().color(label.foregroundRole())
        p.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in ((9, 0.06), (6, 0.08), (3, 0.13)):
            c = QColor(colour)
            c.setAlphaF(alpha)
            p.setPen(QPen(c, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
    p.end()


# ---- the opening flicker ----------------------------------------------------------------------------

class _Glitch(QWidget):
    """Lies over a window for GLITCH_MS and draws a few strips of its picture slipped aside.
    Clicks go through it."""

    SLIPS = (((0.10, 0.16, -9), (0.52, 0.10, 12)), ((0.30, 0.09, 14), (0.74, 0.14, -7)),
             ((0.04, 0.08, 6), (0.44, 0.18, -12)), ((0.62, 0.07, 5),))

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.picture = window.grab()
        self.step = 0
        self.setGeometry(window.rect())
        self.show()
        self.raise_()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        w, h = self.width(), self.height()
        dpr = self.picture.devicePixelRatio()
        p = QPainter(self)
        p.setClipPath(shape(QRectF(self.rect()), 1))
        for top, tall, slip in self.SLIPS[min(self.step, len(self.SLIPS) - 1)]:
            y, high = round(h * top), max(2, round(h * tall))
            p.fillRect(QRectF(0, y, w, high), QColor(t.panel_fill))
            p.drawPixmap(QRectF(slip, y, w, high), self.picture,
                         QRectF(0, y * dpr, w * dpr, high * dpr))
            p.fillRect(QRectF(0, y, w, 1.5), QColor(t.accent))
            p.fillRect(QRectF(0, y + high - 1.5, w, 1.5), QColor(t.second))
        p.end()


def glitch(window: QWidget) -> None:
    """An in-game window opened: the flicker, once. With Reduce motion: nothing."""
    from . import festive
    over: list[_Glitch] = []

    def frame(progress: float) -> None:
        if progress >= 1.0:
            while over:
                one = over.pop()
                one.hide()
                one.deleteLater()
            return
        if progress <= 0:   # the window is still being laid out
            return
        if not over:
            over.append(_Glitch(window))
        step = int(progress * len(_Glitch.SLIPS))
        if over[0].step != step:
            over[0].step = step
            over[0].update()
    festive.play(("cyber-glitch", id(window)), window, GLITCH_MS, frame)


# ---- Settings > Appearance ---------------------------------------------------------------------------

def paint_preview_back(p: QPainter, w: float, h: float, t, nav: QRectF) -> None:
    """The small picture's grid and menu."""
    p.setPen(QPen(_c(t.accent, 0.16), 1))
    for x in range(0, int(w), 9):
        p.drawLine(x, 0, x, int(h))
    for y in range(0, int(h), 9):
        p.drawLine(0, y, int(w), y)
    p.fillRect(nav, QColor(t.nav_bg))


def paint_preview_panel(p: QPainter, r: QRectF, t) -> None:
    p.fillPath(shape(r, 0.5), QColor(t.surface))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(edge_brush(r, t), 1))
    p.drawPath(shape(r, 0.5))
