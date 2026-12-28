"""Small charts for the pages (docs/ui.md "Charts"), drawn in the theme of their window.

Each chart keeps its data and redraws only when `set_data` gets something new (pages refresh
at most once a second, and only while visible). Colours: the theme's series and accent, red
only for deaths (bad), the time groups' own colours; one grey with patterns for the time that
isn't playing (decided by the maintainer 2026-12-05).
"""
import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import themes
from .themes import Theme, theme_of

TIME_PATTERNS = {"away": "solid", "loading": "stripes", "menus": "dots"}
"""Pattern per not-playing part (all three share the theme's not_playing grey)."""
_STRIPE_STEP, _STRIPE_WIDTH = 5.0, 1.6
_DOT_STEP, _DOT_RADIUS = 4.0, 1.0


def time_color(t: Theme, key: str) -> str:
    return t.time_colors.get(key) or t.not_playing


def paint_time_fill(p: QPainter, rect: QRectF, radius: float, key: str, t: Theme) -> None:
    """One part of a time chart or its legend swatch: its colour, then its pattern."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.fillPath(path, QColor(time_color(t, key)))
    pattern = TIME_PATTERNS.get(key, "solid")
    if pattern == "solid":
        return
    p.save()
    p.setClipPath(path)
    ink = QColor(t.pattern_ink)
    if pattern == "stripes":
        p.setPen(QPen(ink, _STRIPE_WIDTH))
        h = rect.height()
        x = rect.left() - h
        while x < rect.right():
            p.drawLine(QPointF(x, rect.bottom()), QPointF(x + h, rect.top()))
            x += _STRIPE_STEP
    else:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        y, row = rect.top() + _DOT_STEP / 2, 0
        while y < rect.bottom():
            x = rect.left() + _DOT_STEP / 2 + (_DOT_STEP / 2 if row % 2 else 0)
            while x < rect.right():
                p.drawEllipse(QPointF(x, y), _DOT_RADIUS, _DOT_RADIUS)
                x += _DOT_STEP
            y += _DOT_STEP
            row += 1
    p.restore()


def _pen(colour, width: float, style=Qt.PenStyle.SolidLine) -> QPen:
    return QPen(QColor(colour), width, style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


class Chart(QWidget):
    """Base: holds data, repaints only when it changes."""

    def __init__(self, height: int | None = None, minimum: int | None = None):
        super().__init__()
        self._data = None
        if height:
            self.setFixedHeight(height)
        if minimum:
            self.setMinimumHeight(minimum)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed if height else QSizePolicy.Policy.Expanding)

    def set_data(self, data) -> bool:
        if data == self._data:
            return False
        self._data = data
        self.update()
        return True

    def paintEvent(self, event) -> None:   # noqa: N802
        if self._data is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw(p, theme_of(self), self._data)
        p.end()

    def draw(self, p: QPainter, t: Theme, data) -> None:
        raise NotImplementedError


class SwatchChart(Chart):
    """A legend key: the time group's colour and pattern."""
    SIZE = 12

    def __init__(self, key: str):
        super().__init__()
        self.setFixedSize(self.SIZE, self.SIZE)
        self._data = key

    def set_value(self, key) -> None:
        """For a kit.Table cell."""
        if key is not None:
            self.set_data(key)

    def draw(self, p, t, key) -> None:
        paint_time_fill(p, QRectF(0, 0, self.SIZE, self.SIZE), 3 if t.radius else 1, key, t)


class ShareBar(Chart):
    """A thin bar: part of a whole (playing time of the session)."""

    def __init__(self):
        super().__init__(height=6)

    def draw(self, p, t, data) -> None:
        part, whole = data
        w, h = self.width(), self.height()
        if t.cyber and whole > 0:
            from . import cyber
            cyber.paint_share(p, w, h, t, min(1.0, part / whole))
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.raised))
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        if whole > 0 and part > 0:
            p.setBrush(QColor(t.graphic))
            p.drawRoundedRect(QRectF(0, 0, max(h, w * min(1.0, part / whole)), h), h / 2, h / 2)


class SparkBars(Chart):
    """Little columns: the map times in order, the running map in the accent."""

    def __init__(self, height: int = 30):
        super().__init__(height=height)

    def draw(self, p, t, data) -> None:
        values, highlight = data
        if not values:
            return
        w, h = self.width(), self.height()
        n = len(values)
        gap = 3 if n <= 20 else 2 if n <= 40 else 1
        bw = max(1.0, (w - gap * (n - 1)) / n)
        lo, hi = min(values) * 0.7, max(values)
        span = (hi - lo) or 1
        p.setPen(Qt.PenStyle.NoPen)
        for i, v in enumerate(values):
            bh = max(3.0, (h - 2) * (v - lo) / span) if hi > lo else h * 0.6
            p.setBrush(QColor(t.graphic if i == highlight else themes.mix(t.series, t.surface, 0.35)))
            p.drawRoundedRect(QRectF(i * (bw + gap), h - bh, bw, bh), 1.5, 1.5)


class SparkLine(Chart):
    """A line with a soft fill: maps per hour over the session."""

    def __init__(self, height: int = 30):
        super().__init__(height=height)

    def draw(self, p, t, values) -> None:
        if len(values) < 2:
            return
        w, h = self.width(), self.height()
        lo, hi = min(values), max(values)
        span = (hi - lo) or 1
        pts = [QPointF(3 + (w - 8) * i / (len(values) - 1),
                       4 + (h - 9) * (1 - (v - lo) / span) if hi > lo else h / 2)
               for i, v in enumerate(values)]
        path = QPainterPath(pts[0])
        for q in pts[1:]:
            path.lineTo(q)
        area = QPainterPath(path)
        area.lineTo(pts[-1].x(), h)
        area.lineTo(pts[0].x(), h)
        g = QLinearGradient(0, 0, 0, h)
        c = QColor(t.graphic)
        c.setAlphaF(0.26)
        g.setColorAt(0, c)
        c.setAlphaF(0.0)
        g.setColorAt(1, c)
        p.fillPath(area, g)
        p.setPen(_pen(t.graphic, 1.6))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent_hi))
        p.drawEllipse(pts[-1], 2.6, 2.6)


class RangeBar(Chart):
    """Fastest to slowest map as a line, the median as a dot."""

    def __init__(self):
        super().__init__(height=16)

    def draw(self, p, t, data) -> None:
        lo, mid, hi = data
        w, h = self.width(), self.height()
        scale_lo, scale_hi = lo * 0.8, hi * 1.1 if hi > lo else lo * 1.2 + 1
        x = lambda s: 6 + (w - 12) * (s - scale_lo) / ((scale_hi - scale_lo) or 1)  # noqa: E731
        p.setPen(_pen(t.raised, 6))
        p.drawLine(QPointF(6, h / 2), QPointF(w - 6, h / 2))
        p.setPen(_pen(themes.mix(t.graphic, t.surface, 0.45), 6))
        p.drawLine(QPointF(x(lo), h / 2), QPointF(x(hi), h / 2))
        p.setPen(QPen(QColor(t.surface), 2))
        p.setBrush(QColor(t.accent_hi))
        p.drawEllipse(QPointF(x(mid), h / 2), 5, 5)


@dataclass(frozen=True)
class MapBars:
    """The map times chart's data."""
    seconds: tuple[float, ...]        # every map of the session in order (finished and running)
    deaths: tuple[int, ...]           # deaths per map
    running: bool                     # the last one is still running
    median: float | None              # of the finished maps


class MapTimesChart(Chart):
    """Columns: every map of the session, the running one striped; a red dot over a map with
    a death; the median of the finished maps as a dashed line; minutes on the left."""
    EMPTY = "No maps yet: each map you finish appears here."

    def __init__(self):
        super().__init__(minimum=120)

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(400, 170)

    @staticmethod
    def ticks(top_seconds: float) -> list[int]:
        """Grid lines in whole minutes, the top line the first step at or above the longest
        map (7:25 → 0, 2, 4, 6, 8m; v0.33.1: it was 10m): 1, 2, 5, 10, 15, 30 or 60
        minute steps, at most four of them."""
        minutes = max(1.0, top_seconds / 60)
        for step in (1, 2, 5, 10, 15, 30, 60):
            if math.ceil(minutes / step - 1e-9) <= 4:
                break
        top = step * math.ceil(minutes / step - 1e-9)
        return [m * 60 for m in range(0, int(top) + 1, step)]

    def draw(self, p, t, data: MapBars) -> None:
        w, h = self.width(), self.height()
        small = t.font("figureSmall")
        p.setFont(small)
        fm = QFontMetricsF(small)
        if not data.seconds:
            p.setPen(QColor(t.help))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, self.EMPTY)
            return
        ticks = self.ticks(max(max(data.seconds), data.median or 0))   # dots: top margin
        label_w = fm.horizontalAdvance("88m") + 8
        left, right, top, bottom = label_w, 6, 14, fm.height() + 8
        ch = h - top - bottom
        hi = ticks[-1] or 60
        y = lambda s: top + ch * (1 - s / hi)  # noqa: E731
        for s in ticks:
            p.setPen(QPen(QColor(t.line), 1))
            p.drawLine(QPointF(left, y(s)), QPointF(w - right, y(s)))
            p.setPen(QColor(t.help))
            p.drawText(QRectF(0, y(s) - fm.height() / 2, left - 8, fm.height()),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{s // 60}m")
        n = len(data.seconds)
        slot = (w - left - right) / n
        bw = max(1.5, min(26.0, slot * 0.64))
        radius = min(3.0, bw / 3) if t.radius else 0.0
        label_every = max(1, math.ceil(fm.horizontalAdvance("88") * 1.6 / slot))
        for i, s in enumerate(data.seconds):
            cx = left + slot * (i + 0.5)
            r = QRectF(cx - bw / 2, y(s), bw, max(1.0, y(0) - y(s)))
            path = QPainterPath()
            path.addRoundedRect(r.adjusted(0, 0, 0, radius), radius, radius)
            now = data.running and i == n - 1
            p.save()
            p.setClipRect(QRectF(0, 0, w, y(0)))
            if now:
                fill = QColor(t.graphic)
                fill.setAlphaF(0.14)
                p.fillPath(path, fill)
                p.setClipPath(path, Qt.ClipOperation.IntersectClip)
                stripe = QColor(t.graphic)
                stripe.setAlphaF(0.5)
                p.setPen(QPen(stripe, 1))
                xx = r.left() - r.height()
                while xx < r.right():
                    p.drawLine(QPointF(xx, r.bottom()), QPointF(xx + r.height(), r.top()))
                    xx += 5
                p.setClipping(False)
                p.setPen(QPen(QColor(t.graphic), 1.2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
            elif t.cyber:
                from . import cyber
                cyber.paint_bar(p, r, t, bool(data.median) and s > data.median)
            elif t.chart_gradient:
                g = QLinearGradient(0, r.top(), 0, r.bottom())
                g.setColorAt(0, QColor(themes.mix(t.series, t.accent_hi, 0.25)))
                g.setColorAt(1, QColor(themes.mix(t.series, t.surface, 0.35)))
                p.fillPath(path, g)
            else:
                p.fillPath(path, QColor(t.series))
            p.restore()
            if data.deaths[i]:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t.bad))
                dot = max(2.2, min(3.5, bw / 3))
                p.drawEllipse(QPointF(cx, y(s) - dot - 4), dot, dot)
            last = i == n - 1
            if last or i % label_every == label_every - 1 or label_every == 1:
                p.setPen(QColor(t.accent_hi if now else t.help))
                label = "now" if now else str(i + 1)
                p.drawText(QRectF(cx - 22, y(0) + 4, 44, fm.height()),
                           Qt.AlignmentFlag.AlignCenter, label)
        if data.median:
            pen = QPen(QColor(t.text), 1.2, Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([4, 3])
            p.setPen(pen)
            p.drawLine(QPointF(left, y(data.median)), QPointF(w - right, y(data.median)))


class DashKey(QWidget):
    """The legend key of the median line."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(18, 12)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        pen = QPen(QColor(t.text), 1.2, Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([4, 3])
        p.setPen(pen)
        p.drawLine(QPointF(0, 7), QPointF(18, 7))
        p.end()


class DotKey(QWidget):
    """The legend key of a death: a red dot."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(10, 12)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.bad))
        p.drawEllipse(QPointF(5, 7), 3.5, 3.5)
        p.end()


class Donut(Chart):
    """Time per location as a ring, the playing share in its middle."""

    def __init__(self, size: int = 124):
        super().__init__()
        self.setFixedSize(size, size)

    def draw(self, p, t, data) -> None:
        slices, centre, caption = data
        size = self.width()
        ring = 13
        r = QRectF(ring / 2 + 2, ring / 2 + 2, size - ring - 4, size - ring - 4)
        total = sum(s for _, s in slices) or 1
        p.setPen(QPen(QColor(t.raised), ring, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(r, 0, 360 * 16)
        start = 90 * 16
        for key, seconds in slices:
            span = -round(360 * 16 * seconds / total)
            if span == 0:
                continue
            # a hairline gap between parts, in the panel colour
            p.setPen(QPen(QColor(time_color(t, key)), ring, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.FlatCap))
            p.drawArc(r, start, span)
            start += span
        p.setPen(QColor(t.text))
        big = t.font("figureLarge")
        big.setPixelSize(22)
        p.setFont(big)
        p.drawText(QRectF(0, size / 2 - 24, size, 28), Qt.AlignmentFlag.AlignCenter, centre)
        p.setPen(QColor(t.help))
        p.setFont(t.font("small"))
        p.drawText(QRectF(0, size / 2 + 4, size, 18), Qt.AlignmentFlag.AlignCenter, caption)
