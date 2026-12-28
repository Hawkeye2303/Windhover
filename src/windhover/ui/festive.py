"""The Yule theme's garlands and snow (1.0.0.44, docs/ui.md "Yule").

**Garlands:** thick pine draped ON the in-game popups (the price check, every build comparison
window, the currency exchange) and the map overlay: a swag over the top edge, tied with a
velvet bow at both top corners, and tails hanging down over the side edges to about half the
window's height, thinning towards the end; a bauble hangs on a short string beside each tail.
Across the top of the main window's page area, three or four big swags that clearly sag, tied
at each high point with a bow or a cluster of pinecones and berries, baubles hanging below the
ties. Pine in four greens, the darker needles behind, the lighter in front; baubles (red, teal,
silver, gold; small to large, some striped, all with a highlight), red berries, pinecones and
warm fairy lights with a soft glow. Drawn by code from a fixed seed, so it looks the same
every time; painted once per size and kept as a picture.

**Wreaths** (1.0.0.48): the minimised overlay and the regex wheel wear a small wreath round
their circle instead, never over it (`Wreath`, `WreathPicture`).

A popup's garland is a window of its own just above the popup, transparent to the mouse and
never focused: every click on it reaches the popup or the game under it. The popup's content
stays where it was; the swag covers a little of its top edge and the bows sit on the corners
beside the title and the close button, never on them.

**Snow** over every page of the main window (Yule: on by default; Settings > Appearance turns
it off; at 30 frames a second it costs about 2.2 % of one core, the user's choice): bright
flakes in three depths, the far ones smaller, slower and fainter, falling smoothly at about
30 frames a second with a gentle sway, entering at the top and leaving at the bottom. It is a
transparent window of its own above the main window (owned by it: never above another program),
so a frame repaints only the flakes' small squares on that layer, never the pages under it;
each flake's picture is drawn once (at four sub-pixel offsets each way) and kept.

What is drawn comes from the theme's tokens (`festive`, `bulbs`, `pines`, `lights`, `snow`,
`fur`); nothing here checks a theme's name. Settings > Appearance: "Festive decorations"
(on by default; `themes.set_festive`) shows everything that stands still; "Snowfall in the main
window" (on by default) and "Twinkling lights" (off by default; the garlands' and the sidebar's
lights) are the only things that move.

The exceptions to "no animations or new timers" (decided by the maintainer 2026-12-15, CLAUDE.md
section 2): the snowfall's timer (about 30 frames a second, Yule only) and the twinkling's (2
a second) run only while their setting is on, and are **stopped**, not idle, while PoE2 is in
front, and while their window is hidden or minimised. Whether the game is in front comes from
the hotkeys' focus poll (`HotkeyManager.on_focus`) and, while a timer runs, from one window
lookup a second (`probe`): with every hotkey switched off a stopped decoration starts again
when one of our windows is activated.

**Motion of the other themes** (1.0.9.5; docs/ui.md "Motion"): short animations that play
once and end by themselves, through this same switch board (`Festive.play`, one frame timer
that runs only while one plays): Breach's opening of an in-game window (the stone fading in,
the chitin's rim light coming up) and its search glow (the rim light swelling once when a
search starts). Each runs only while its window is visible and is finished at once (its last
picture) when it is hidden or minimised. **Reduce motion** (Settings > Appearance,
`reduce_motion`) turns every one of them off, and Yule's snowfall and twinkling too:
everything is drawn still, in its final state.
"""
from __future__ import annotations

import math
import random
import time
from typing import Callable

from PySide6.QtCore import (
    QEvent, QLineF, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,
)
from PySide6.QtGui import (
    QColor, QLinearGradient, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap,
    QRadialGradient, QRegion,
)
from PySide6.QtWidgets import QWidget

from . import kit, live_resize, themes
from ..system import game_windows

SNOW_MS = 33
"""The snowfall's frame: about 30 a second (the maintainer's round 2 of 2026-12-15: at 4 the flakes
jumped). Its cost: docs/ui.md "Yule"."""
MOTION_MS = 33
"""The one-shot animations' frame timer (about 30 frames a second, like the snow): it runs only
while one plays (`Festive.play`)."""
TWINKLE_MS = 500
"""The twinkling's step: 2 a second."""
LIGHT_REACH = 11
"""How far (px) a garland light's glow reaches from its centre: a twinkle step repaints the
squares this wide around the lights, never the whole garland."""
PROBE_SECONDS = 1.0
"""While a decoration runs, the game's window is looked up once a second."""
SEED = 1225
HEADER_ROOM = 54
"""The room the main window makes above its pages for the swags (px; none without them)."""
HEADER_BAND = 78
"""The swags' band from the top of that room: they reach a little into the pages' top margin,
never down to a page's title."""
HEADER_THICK = 24.0
TIE_Y = 13.0
"""The swags' high points, where they are tied (px from the band's top)."""
SAG = 42.0
"""How far each swag sags between two ties (px)."""


# ---- drawing the garland ------------------------------------------------------------------------

def _mix(a: str, b: str, share: float) -> QColor:
    return QColor(themes.mix(a, b, share))


def _flat(_share: float) -> float:
    return 1.0


def _tail_taper(share: float) -> float:
    """A tail thins towards its end."""
    return 0.95 - 0.62 * share


class GarlandPicture:
    """One garland: its paths (each with a thickness and a taper), the ties where it is held
    (a bow or a cluster of pinecones and berries) and the baubles hanging on strings, drawn
    once into a picture; the lights drawn over it per twinkle step."""

    def __init__(self, paths: list[tuple[QPainterPath, float, Callable[[float], float]]],
                 ties: list[tuple[QPointF, float, str]] = (),
                 hangers: list[tuple[QPointF, float, float]] = (),
                 seed: int = SEED, spread: float = 0.45, bias: float = 0.0,
                 full: bool = False, keep_out: QRectF | None = None):
        self.paths = paths
        self.keep_out = keep_out
        """Where nothing may be drawn (1.0.0.49: a popup's content below the swag, 2 px clear
        of its controls): the pine is clipped there, baubles, cones and berries are moved out
        of it and no light sits near it."""
        self.full = full
        """The in-game garlands' fuller pine (1.0.0.47, the maintainer's request): a solid dark body
        first, then many short layered sprigs; the main window's swags keep the needles."""
        self.ties = list(ties)          # (centre, size, "bow" | "cluster")
        self.hangers = list(hangers)    # (where the string starts, its length, bauble radius)
        self.seed = seed
        self.spread = spread
        """How far from a path's middle line the baubles may sit (share of half its width)."""
        self.bias = bias
        """Moves the baubles off the middle line (negative: towards the top of a left-to-right
        swag, so they stay off a popup's title)."""
        self.lights: list[QPointF] = []
        self.ornaments: list[tuple[QPointF, float, str]] = []
        """Every bauble, berry cluster, pinecone and string's top drawn: (centre, the radius it
        reaches, kind), for the check that each sits in the pine (1.0.0.50)."""

    def paint(self, p: QPainter, t: themes.Theme) -> None:
        rng = random.Random(self.seed)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.ornaments = []
        p.save()
        if self.keep_out is not None:
            everything = QPainterPath()
            everything.addRect(self.keep_out.adjusted(-1e4, -1e4, 1e4, 1e4))
            hole = QPainterPath()
            hole.addRect(self.keep_out)
            p.setClipPath(everything.subtracted(hole))
        for path, thick, taper in self.paths:
            if not self.full:   # the full pine's shadow follows its body (`_body`)
                self._shadow(p, path, thick * taper(0.5))
        for anchor, length, r in self.hangers:
            self._hanger(p, t, anchor, length, r, rng)
        for path, thick, taper in self.paths:
            if self.full:
                self._body(p, t, path, thick, taper)
                self._sprigs(p, t, path, thick, taper, rng)
            else:
                self._pine(p, t, path, thick, taper, rng)
        for path, thick, taper in self.paths:
            self._trim(p, t, path, thick, taper, rng)
        p.restore()
        if self.keep_out is not None:   # no light, nor its glow's bright part, over the content
            near = self.keep_out.adjusted(-7, -7, 7, 7)
            self.lights = [c for c in self.lights if not near.contains(c)]
        bow = (t.bulbs or ("#c22d3f",))[0]
        for c, size, kind in self.ties:
            if kind == "bow":
                kit.paint_bow(p, c, size, bow)
            elif kind == "corner":
                self._corner(p, t, c, size, rng)
            else:
                self._cluster(p, t, c, size, rng)

    @staticmethod
    def _frames(path: QPainterPath, step: float):
        """(point, tangent, normal, share along) every `step` px along the path."""
        length = path.length()
        n = max(2, int(length / step))
        for i in range(n + 1):
            pct = path.percentAtLength(min(length, i * length / n))
            pt = path.pointAtPercent(pct)
            a = math.radians(path.angleAtPercent(pct))
            dx, dy = math.cos(a), -math.sin(a)
            yield pt, (dx, dy), (-dy, dx), i / n

    @staticmethod
    def _shadow(p: QPainter, path: QPainterPath, width: float) -> None:
        """A soft shadow under the pine, so it lies on the window rather than floats."""
        stroker = QPainterPathStroker()
        stroker.setWidth(width * 0.8)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        outline = stroker.createStroke(path)
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        for dy, alpha in ((width * 0.22, 40), (width * 0.12, 45)):
            p.translate(0, dy)
            p.fillPath(outline, QColor(0, 0, 0, alpha))
            p.translate(0, -dy)
        p.restore()

    def _pine(self, p, t, path, thick, taper, rng) -> None:
        """Needles in the theme's greens, back to front: the dark ones longer, behind; the
        light ones shorter, in front; a few light tips on top."""
        greens = t.pines or ("#1f5230",)
        n = len(greens)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_mix(greens[0], "#000000", 0.45))
        for pt, _d, _n, share in self._frames(path, 2.5):   # the dark core
            r = thick * 0.3 * taper(share)
            p.drawEllipse(pt, r, r * 0.85)
        layers: list[list[QLineF]] = [[] for _ in range(n + 1)]
        tip = _mix(greens[-1], "#eef4d8", 0.35)
        for pt, (dx, dy), (nx, ny), share in self._frames(path, 1.2):
            half = thick / 2 * taper(share)
            for _ in range(5):
                layer = min(n - 1, int(rng.random() ** 0.85 * n))
                front = layer / (n - 1) if n > 1 else 1.0
                side = 1 if rng.random() < 0.5 else -1
                off = rng.uniform(-0.3, 0.3) * half
                bx, by = pt.x() + nx * off, pt.y() + ny * off
                tilt = rng.uniform(0.3, 1.15) * (1 if rng.random() < 0.75 else -1)
                vx = nx * side * math.cos(tilt) + dx * math.sin(tilt)
                vy = ny * side * math.cos(tilt) + dy * math.sin(tilt)
                length = half * rng.uniform(0.55, 1.0) * (1.08 - 0.32 * front)
                layers[layer].append(QLineF(bx, by, bx + vx * length, by + vy * length))
                if front == 1.0 and rng.random() < 0.18:   # a light tip on a front needle
                    k = rng.uniform(0.55, 0.9)
                    layers[n].append(QLineF(bx + vx * length * k, by + vy * length * k,
                                            bx + vx * length, by + vy * length))
        for i, lines in enumerate(layers):
            colour = QColor(greens[i]) if i < n else tip
            width = (1.6 - 0.5 * i / max(1, n - 1)) if i < n else 0.9
            p.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLines(lines)

    def _body(self, p, t, path, thick, taper) -> None:
        """The garland's solid body under the sprigs: a dark-green band along the path with a
        soft edge, so nothing behind shows through anywhere along it."""
        greens = t.pines or ("#1f5230",)
        p.setPen(Qt.PenStyle.NoPen)
        shade = QPainterPath()   # a soft shadow, thinning with the body: one fill, no build-up
        shade.setFillRule(Qt.FillRule.WindingFill)
        a, z = path.pointAtPercent(0), path.pointAtPercent(1)
        open_ends = abs(a.x() - z.x()) + abs(a.y() - z.y()) > 1   # no blob below a tail's end
        for pt, _d, _n, share in self._frames(path, 2.0):
            if open_ends and not 0.03 < share < 0.97:
                continue
            r = thick * 0.42 * taper(share)
            shade.addEllipse(QPointF(pt.x(), pt.y() + thick * 0.14), r, r * 0.9)
        p.fillPath(shade, QColor(0, 0, 0, 60))
        for share_r, colour in ((BODY_SHARE, _mix(greens[0], "#000000", 0.25)),
                                (CORE_SHARE, _mix(greens[0], "#000000", 0.45))):
            soft = QColor(colour)
            if share_r > 0.42:
                soft.setAlpha(150)
            p.setBrush(soft)
            for pt, _d, _n, share in self._frames(path, 1.5):
                r = thick * share_r * taper(share)
                if open_ends:   # a tail's end: the body gives way to the sprigs, no dark cap
                    r *= min(1.0, share / 0.05, (1 - share) / 0.05) ** 0.5
                p.drawEllipse(pt, r, r * 0.92)

    def _sprigs(self, p, t, path, thick, taper, rng) -> None:
        """Many short sprigs over the body, back to front in the theme's greens (dark behind,
        light in front), each a short stem with two needles, pointing every way, overlapping;
        the outer ones reach past the body, so the edge stays fluffy and uneven."""
        greens = t.pines or ("#1f5230",)
        n = len(greens)
        layers: list[list[QLineF]] = [[] for _ in range(n + 1)]
        tip = _mix(greens[-1], "#eef4d8", 0.35)
        for pt, (dx, dy), (nx, ny), share in self._frames(path, 0.8):
            half = thick / 2 * taper(share)
            for _ in range(3):
                layer = min(n - 1, int(rng.random() ** 0.8 * n))
                front = layer / (n - 1) if n > 1 else 1.0
                off = rng.uniform(-0.62, 0.62) * half
                bx, by = pt.x() + nx * off, pt.y() + ny * off
                out = 1 if off >= 0 else -1          # mostly outward, some along, some back
                a = rng.uniform(-1.25, 1.25) + (0 if rng.random() < 0.8 else math.pi)
                vx = (nx * out) * math.cos(a) + dx * math.sin(a)
                vy = (ny * out) * math.cos(a) + dy * math.sin(a)
                length = half * rng.uniform(0.32, 0.62) * (1.1 - 0.3 * front)
                ex, ey = bx + vx * length, by + vy * length
                lines = layers[layer]
                lines.append(QLineF(bx, by, ex, ey))   # the stem
                for k, side in ((0.55, 1), (0.8, -1)):  # two needles off it
                    sx, sy = bx + vx * length * k, by + vy * length * k
                    c, s_ = math.cos(0.6 * side), math.sin(0.6 * side)
                    wx, wy = vx * c - vy * s_, vx * s_ + vy * c
                    lines.append(QLineF(sx, sy, sx + wx * length * 0.45,
                                        sy + wy * length * 0.45))
                if front == 1.0 and rng.random() < 0.22:   # a light tip
                    layers[n].append(QLineF(bx + vx * length * 0.7, by + vy * length * 0.7,
                                            ex, ey))
        for i, lines in enumerate(layers):
            colour = QColor(greens[i]) if i < n else tip
            width = (1.5 - 0.45 * i / max(1, n - 1)) if i < n else 0.9
            p.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLines(lines)

    def _corner(self, p, t, c: QPointF, size: float, rng) -> None:
        """The full cluster behind a corner's bow: three small pinecones fanned out, a bunch
        of red berries and two baubles, so the bow rests on a filled corner."""
        # the left corner's cluster, mirrored at the right one (1.0.0.50: both nestled alike)
        m = 1 if c.x() <= self.paths[0][0].boundingRect().center().x() else -1
        for dx, dy, angle in ((-0.42, 0.28, -30), (0.38, 0.32, 35), (-0.05, 0.55, 5)):
            at = self._tuck(QPointF(c.x() + m * dx * size, c.y() + dy * size), size * 0.25)
            self._cone(p, at, size * 0.5, rng, angle=m * angle + 90)
            self.ornaments.append((at, size * 0.25, "cone"))
        colours = t.bulbs or ("#c22d3f",)
        for dx, dy, r in ((0.45, -0.05, 0.24), (-0.5, -0.1, 0.2)):
            at = self._tuck(QPointF(c.x() + m * dx * size, c.y() + dy * size), size * r)
            self._bauble(p, at, size * r, colours[rng.randrange(len(colours))],
                         rng.random() < 0.4, rng)
            self.ornaments.append((at, size * r, "bauble"))
        at = self._tuck(QPointF(c.x() + m * size * 0.12, c.y() + size * 0.42), size * 0.26)
        self._berries(p, at, size * 0.1, rng, count=6)
        self.ornaments.append((at, size * 0.26, "berries"))

    def _trim(self, p, t, path, thick, taper, rng) -> None:
        """Baubles of mixed sizes, berries, pinecones and the lights' places along one path,
        each nestled into the pine (1.0.0.50, the maintainer's rule): its centre in the body's
        middle band, never more than a quarter of its size past the pine's edge, never over
        the content; a spot where one doesn't fit is left empty."""
        colours = t.bulbs or ("#c22d3f",)
        frames = list(self._frames(path, 1.0))
        length = max(1.0, path.length())

        def at(share: float, spread: float, bias: float = 0.0):
            pt, _d, normal, s = frames[min(len(frames) - 1, int(share * (len(frames) - 1)))]
            return pt, normal, taper(s), rng.uniform(-spread, spread) + bias

        step = max(22.0, thick * 1.1)
        pos = rng.uniform(0.3, 0.7) * step
        while pos < length - 4:
            pt, normal, k, u = at(pos / length, self.spread, self.bias)
            if rng.random() < 0.16:
                size = thick * 0.42 * k
                c = self._nest(pt, normal, k, u, thick, size * 0.5)
                if c is not None:
                    self._cone(p, c, size, rng)
                    self.ornaments.append((c, size * 0.5, "cone"))
            else:   # mostly small, a few about twice the old size
                r = thick * (0.15 + 0.33 * rng.random() ** 1.8) * max(0.55, k)
                colour, striped = colours[rng.randrange(len(colours))], rng.random() < 0.3
                c = self._nest(pt, normal, k, u, thick, r)
                if c is not None:
                    self._bauble(p, c, r, colour, striped, rng)
                    self.ornaments.append((c, r, "bauble"))
            if rng.random() < 0.5:
                pt, normal, k, u = at(min(1.0, (pos + step * 0.5) / length), 0.5,
                                      self.bias * 0.5)
                r = thick * 0.08 * max(0.7, k)
                c = self._nest(pt, normal, k, u, thick, r * 2.6)   # the bunch's reach
                if c is not None:
                    self._berries(p, c, r, rng)
                    self.ornaments.append((c, r * 2.6, "berries"))
            pos += step * rng.uniform(0.75, 1.25)
        pos = rng.uniform(0, 8)
        while pos < length:
            pt, (nx, ny), k, u = at(pos / length, 0.7)
            off = u * thick / 2 * k
            c = QPointF(pt.x() + nx * off, pt.y() + ny * off)
            self.lights.append(c)
            pos += rng.uniform(10, 15)

    def _tuck(self, c: QPointF, r: float) -> QPointF:
        """A corner's or tie's ornament pulled towards the pine's middle line until it sits in
        the body, sticking out by at most half its radius (1.0.0.50)."""
        path, thick, taper = self.paths[0]
        if getattr(self, "_tuck_frames", None) is None:
            self._tuck_frames = [(pt, share) for pt, _d, _n, share in self._frames(path, 1.0)]
        pt, share = min(self._tuck_frames,
                        key=lambda f: (f[0].x() - c.x()) ** 2 + (f[0].y() - c.y()) ** 2)
        d = math.hypot(c.x() - pt.x(), c.y() - pt.y())
        limit = max(0.0, BODY_SHARE * thick * taper(share) - 0.5 * r - 0.5)
        if d <= limit:
            return c
        k = limit / d
        return QPointF(pt.x() + (c.x() - pt.x()) * k, pt.y() + (c.y() - pt.y()) * k)

    def _nest(self, pt: QPointF, normal: tuple[float, float], k: float, u: float,
              thick: float, r: float) -> QPointF | None:
        """Where an ornament reaching `r` sits across the path at `pt` (`u`: its wanted
        place, in shares of half the width), kept within the body so that it sticks out by
        at most half its radius (a quarter of its size); None where it doesn't fit there or
        would reach the content."""
        limit = BODY_SHARE * thick * k - 0.5 * r
        if limit < 0:
            return None
        off = max(-limit, min(limit, u * thick / 2 * k))
        c = QPointF(pt.x() + normal[0] * off, pt.y() + normal[1] * off)
        box = self.keep_out
        if box is not None and box.intersects(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)):
            return None
        return c

    def _hanger(self, p, t, anchor: QPointF, length: float, r: float, rng) -> None:
        colours = t.bulbs or ("#c22d3f",)
        end = QPointF(anchor.x(), anchor.y() + length)
        box = self.keep_out
        if box is not None and box.intersects(QRectF(end.x() - r, end.y() - r, 2 * r, 2 * r)):
            rng.random(), rng.random()   # left out (it would hang over the content)
            return
        self.ornaments.append((anchor, 0.0, "string"))
        p.save()
        p.setPen(QPen(QColor(216, 200, 154, 210), 0.9))
        p.drawLine(anchor, QPointF(end.x(), end.y() - r * 1.15))
        p.restore()
        self._bauble(p, end, r, colours[rng.randrange(len(colours))], rng.random() < 0.45, rng)

    def _cluster(self, p, t, c: QPointF, size: float, rng) -> None:
        """Two pinecones, a small bauble and a bunch of berries where two swags meet."""
        for dx, dy, angle in ((-0.28, 0.12, -35), (0.3, 0.1, 40)):
            at = QPointF(c.x() + dx * size, c.y() + dy * size)
            self._cone(p, at, size * 0.62, rng, angle=angle + 90)
            self.ornaments.append((at, size * 0.31, "cone"))
        colours = t.bulbs or ("#c22d3f",)
        at = QPointF(c.x() + size * 0.05, c.y() - size * 0.12)
        self._bauble(p, at, size * 0.26, colours[rng.randrange(len(colours))], False, rng)
        self.ornaments.append((at, size * 0.26, "bauble"))
        at = QPointF(c.x(), c.y() + size * 0.3)
        self._berries(p, at, size * 0.1, rng, count=5)
        self.ornaments.append((at, size * 0.26, "berries"))

    @staticmethod
    def _bauble(p, c: QPointF, r: float, colour: str, striped: bool, rng) -> None:
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        cap = QLinearGradient(c.x() - r * 0.3, 0, c.x() + r * 0.3, 0)
        cap.setColorAt(0, QColor("#8d8a80"))
        cap.setColorAt(0.5, QColor("#e9e4d6"))
        cap.setColorAt(1, QColor("#77746b"))
        p.setBrush(cap)
        p.drawRoundedRect(QRectF(c.x() - r * 0.28, c.y() - r * 1.22, r * 0.56, r * 0.36), 1, 1)
        g = QRadialGradient(QPointF(c.x() - r * 0.35, c.y() - r * 0.4), r * 1.35)
        g.setColorAt(0, _mix(colour, "#ffffff", 0.55))
        g.setColorAt(0.45, QColor(colour))
        g.setColorAt(1, _mix(colour, "#000000", 0.5))
        p.setBrush(g)
        p.drawEllipse(c, r, r)
        if striped:
            ball = QPainterPath()
            ball.addEllipse(c, r, r)
            p.setClipPath(ball)
            light = QColor(colour).lightnessF() > 0.7
            p.translate(c)
            p.rotate(rng.uniform(-25, 25))
            p.setBrush(QColor("#c22d3f" if light else "#f6efe0"))
            for y in (-0.42, 0.18):
                p.drawRect(QRectF(-r, y * r, 2 * r, r * 0.24))
            p.restore()
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 215))
        p.drawEllipse(QPointF(c.x() - r * 0.36, c.y() - r * 0.42), r * 0.26, r * 0.17)
        p.setBrush(QColor(255, 255, 255, 90))
        p.drawEllipse(QPointF(c.x() + r * 0.38, c.y() + r * 0.42), r * 0.12, r * 0.08)
        p.restore()

    @staticmethod
    def _berries(p, c: QPointF, r: float, rng, count: int | None = None) -> None:
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        for _ in range(count or rng.randint(3, 5)):
            b = QPointF(c.x() + rng.uniform(-1.6, 1.6) * r, c.y() + rng.uniform(-1.4, 1.4) * r)
            g = QRadialGradient(QPointF(b.x() - r * 0.3, b.y() - r * 0.3), r * 1.4)
            g.setColorAt(0, QColor("#ef5a5f"))
            g.setColorAt(1, QColor("#8c1420"))
            p.setBrush(g)
            p.drawEllipse(b, r, r)
            p.setBrush(QColor(255, 255, 255, 170))
            p.drawEllipse(QPointF(b.x() - r * 0.35, b.y() - r * 0.35), r * 0.25, r * 0.25)
        p.restore()

    @staticmethod
    def _cone(p, c: QPointF, length: float, rng, angle: float | None = None) -> None:
        p.save()
        p.translate(c)
        p.rotate(angle if angle is not None else rng.uniform(-60, 60) + 90)
        w = length * 0.62
        g = QLinearGradient(-w / 2, 0, w / 2, 0)
        g.setColorAt(0, QColor("#4a2d18"))
        g.setColorAt(0.5, QColor("#8a5a32"))
        g.setColorAt(1, QColor("#3d2413"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        body = QPainterPath(QPointF(0, -length / 2))
        body.cubicTo(QPointF(w / 2, -length / 3), QPointF(w / 2, length / 3),
                     QPointF(0, length / 2))
        body.cubicTo(QPointF(-w / 2, length / 3), QPointF(-w / 2, -length / 3),
                     QPointF(0, -length / 2))
        p.drawPath(body)
        p.setPen(QPen(QColor("#2e1a0c"), 0.8))
        for i in range(1, 5):   # the scales
            y = -length / 2 + i * length / 5.2
            p.drawArc(QRectF(-w * 0.4, y - 1.5, w * 0.8, 3.0), 180 * 16, 180 * 16)
        p.restore()

    def paint_lights(self, p: QPainter, t: themes.Theme, phase: int, twinkling: bool) -> None:
        paint_lights(p, t, self.lights, phase, twinkling)


def paint_lights(p: QPainter, t: themes.Theme, lights: list[QPointF], phase: int,
                 twinkling: bool, scale: float = 1.0) -> None:
    """Warm fairy lights with a soft glow (the garlands'); while twinkling every third one is
    dim, which third moves on with `phase`."""
    colour = t.lights or "#fff1c8"
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    clear = QColor(colour)
    clear.setAlpha(0)
    for i, c in enumerate(lights):
        dim = twinkling and (i + phase) % 3 == 0
        r = (6.0 if dim else 10.0) * scale
        glow = QRadialGradient(c, r)
        g0 = QColor(colour)
        g0.setAlpha(60 if dim else 175)
        g1 = QColor(colour)
        g1.setAlpha(25 if dim else 70)
        glow.setColorAt(0, g0)
        glow.setColorAt(0.35, g1)
        glow.setColorAt(1, clear)
        p.setBrush(glow)
        p.drawEllipse(c, r, r)
        core = QColor(colour)
        core.setAlpha(140 if dim else 255)
        p.setBrush(core)
        p.drawEllipse(c, 1.9 * scale, 1.9 * scale)
    p.restore()


STRING_BULBS = ("#f0a020", "#d8323f", "#3fae5a", "#f6d64a", "#3d8fe0")
"""The sidebar's light string (on its cream fur trim, where warm white would vanish): amber,
red, green, yellow and blue bulbs in turn."""

STRING_REACH = 16
"""How far (px) a bulb and its glow reach beside the wire: the part a twinkle step repaints."""


def paint_light_string(p: QPainter, t: themes.Theme, wire_x: float, places: list[QPointF],
                       phase: int, twinkling: bool) -> None:
    """A string of coloured bulbs down the fur trim (ui/nav.py): a thin dark wire that bows a
    little between the bulbs, each bulb hanging off it on its cap, turned alternately left and
    right, with a soft glow; while twinkling every third bulb is dim."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    ink = QColor(t.pines[0] if t.pines else "#143a24").darker(150)
    wire = QPainterPath(QPointF(wire_x, 0))
    last = QPointF(wire_x, 0)
    for i, c in enumerate(places):
        bow = 3.5 if i % 2 else -3.0   # the wire sags a little between two bulbs
        wire.quadTo(QPointF((last.x() + c.x()) / 2 + bow, (last.y() + c.y()) / 2), c)
        last = c
    p.setPen(QPen(ink, 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(wire)
    for i, c in enumerate(places):
        colour = QColor(STRING_BULBS[i % len(STRING_BULBS)])
        dim = twinkling and (i + phase) % 3 == 0
        turn = 38.0 if i % 2 else -38.0
        p.save()
        p.translate(c)
        p.rotate(turn)
        body = QPointF(0, 6.2)
        if not dim:   # the glow
            glow = QRadialGradient(body, 12.0)
            g0, g1, g2 = QColor(colour), QColor(colour), QColor(colour)
            g0.setAlpha(150)
            g1.setAlpha(55)
            g2.setAlpha(0)
            glow.setColorAt(0, g0)
            glow.setColorAt(0.4, g1)
            glow.setColorAt(1, g2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(body, 12.0, 12.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(-2.0, -0.6, 4.0, 3.4), 0.8, 0.8)   # the cap on the wire
        fill = colour.darker(160) if dim else colour
        bulb = QRadialGradient(QPointF(-1.2, 4.6), 6.0)
        bulb.setColorAt(0, fill.lighter(150))
        bulb.setColorAt(0.5, fill)
        bulb.setColorAt(1, fill.darker(135))
        p.setPen(QPen(fill.darker(190), 0.8))
        p.setBrush(bulb)
        shape = QPainterPath(QPointF(-2.1, 2.6))   # a bulb: narrow at the cap, round below
        shape.cubicTo(QPointF(-4.6, 5.0), QPointF(-3.8, 10.4), QPointF(0, 10.6))
        shape.cubicTo(QPointF(3.8, 10.4), QPointF(4.6, 5.0), QPointF(2.1, 2.6))
        shape.closeSubpath()
        p.drawPath(shape)
        if not dim:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 250, 230, 200))
            p.drawEllipse(QPointF(-1.3, 5.2), 0.9, 1.6)
        p.restore()
    p.restore()


BODY_SHARE = 0.46
"""The full pine's solid body: its half width in shares of the thickness (`_body`)."""
TAIL_END = 0.7
"""A side tail's thickness at its end, in shares of the swag's (1.0.0.49: it thins only
gently; 0.35 before)."""
TAIL_INSIDE = 0.31
"""How far a side tail's solid body reaches over the window, in shares of the swag's
thickness (about a third of its width), when the content's margin has room for it."""
TAIL_FLUFF = 0.12
"""Room left for the sprigs' fluffy edge between the body and the content (shares of the
thickness)."""
CONTENT_CLEAR = 2
"""Pixels kept clear between the garland and the content's controls."""
CORE_SHARE = 0.40
"""The full pine's solid core: its half width in shares of the thickness (`_body`)."""


def body_inside(thick: float, room: float) -> float:
    """How far a garland's or wreath's body reaches over its window's edge (1.0.0.49): about
    a third of its width where `room` (px to the content) allows it with the sprigs' fluff,
    at least far enough for its solid core to cover the edge itself (never a gap), never
    more than `room`."""
    least = min((BODY_SHARE - CORE_SHARE) * thick + 1.5, max(0.0, room))
    return max(least, min(TAIL_INSIDE * thick, room - TAIL_FLUFF * thick))


def popup_garland(w: int, h: int, thick: float,
                  margins: tuple[float, float] = (16.0, 12.0)
                  ) -> tuple[GarlandPicture, int, int, int]:
    """The garland on a popup `w` x `h`: (picture, side, top, height), where side and top are
    the room it takes left of and above the popup, and height the garland window's height (it
    reaches down the popup's sides to about 0.6 of its height; half before 1.0.0.46).
    `margins`: (left, right) px from the popup's edges to its nearest controls: the side
    tails lie on the edges, their body reaching about a third of their width over the window
    where the margin has room, never nearer than CONTENT_CLEAR px to a control (1.0.0.49)."""
    side = round(thick * 1.35)
    top = round(thick * 1.25)
    end_y = top - thick * 0.52        # tied a little above the corners,
    mid_y = top - thick * 0.2         # resting on the top edge in the middle, off the title
    c_y = end_y + (mid_y - end_y) / 0.75
    tail_len = max(thick * 1.8, h * 0.6)

    # one continuous piece (1.0.0.47): up the left tail, round the corner, along the swag,
    # round the other corner and down the right tail
    def tail(edge: float, out: int, margin: float):
        """A tail's end, its two controls and its top, below the corner (`out`: -1 left).
        Glued to the edge (1.0.0.49): its body's inner side runs straight down `inside` px
        over the window, so its middle line moves out as the tail thins."""
        room = margin - CONTENT_CLEAR   # px over the window the pine may reach
        inside = body_inside(thick, room)

        def x(k: float) -> float:   # the middle line where the tail is `k` of the full width
            return edge + out * (BODY_SHARE * thick * k - inside)
        return (QPointF(x(TAIL_END), top + tail_len),
                QPointF(x(1 - (1 - TAIL_END) * 0.7), top + tail_len * 0.65),
                QPointF(x(1 - (1 - TAIL_END) * 0.3), top + tail_len * 0.3),
                QPointF(x(1.0), end_y + thick * 0.45))
    l_end, l_c1, l_c2, l_top = tail(side, -1, margins[0])
    r_end, r_c1, r_c2, r_top = tail(side + w, 1, margins[1])
    start = QPointF(side + thick * 0.4, end_y + thick * 0.05)
    stop = QPointF(side + w - thick * 0.4, end_y + thick * 0.05)
    left = QPainterPath(l_end)
    left.cubicTo(l_c1, l_c2, l_top)
    piece = QPainterPath(l_end)
    piece.cubicTo(l_c1, l_c2, l_top)
    piece.quadTo(QPointF(side - thick * 0.04, end_y - thick * 0.02), start)
    piece.cubicTo(QPointF(side + w * 0.3, c_y), QPointF(side + w * 0.7, c_y), stop)
    piece.quadTo(QPointF(side + w + thick * 0.04, end_y - thick * 0.02), r_top)
    piece.cubicTo(r_c2, r_c1, r_end)
    tail_share = left.length() / max(1.0, piece.length())

    def taper(share: float) -> float:
        """Full along the swag and round the corners, thinning down each tail to its end."""
        u = max(tail_share - share, share - (1 - tail_share), 0.0) / max(tail_share, 1e-6)
        return 1.0 - (1 - TAIL_END) * u

    bow = thick * 0.95
    corner = thick * 0.9
    ties = [(QPointF(side - thick * 0.02, end_y + thick * 0.12), corner, "corner"),
            (QPointF(side + w + thick * 0.02, end_y + thick * 0.12), corner, "corner"),
            (QPointF(side - thick * 0.02, end_y + thick * 0.02), bow, "bow"),
            (QPointF(side + w + thick * 0.02, end_y + thick * 0.02), bow, "bow")]
    # a bauble on a string from each tail's end, the string's top inside the pine (1.0.0.50:
    # never beside a tail, tied to nothing)
    hangers = [(QPointF(l_end.x() - thick * 0.12, l_end.y() - thick * 0.12), thick * 0.75,
                thick * 0.3),
               (QPointF(r_end.x() + thick * 0.12, r_end.y() - thick * 0.12), thick * 0.55,
                thick * 0.26)]
    # the content, below the swag: nothing drawn there, CONTENT_CLEAR px off its controls
    keep_out = QRectF(side + margins[0] - CONTENT_CLEAR, top + thick * 0.5,
                      w - margins[0] - margins[1] + 2 * CONTENT_CLEAR, h)
    picture = GarlandPicture([(piece, thick, taper)], ties, hangers, spread=0.3, bias=-0.3,
                             full=True, keep_out=keep_out)
    return picture, side, top, round(top + tail_len + thick * 1.1)


def header_garland(w: int) -> GarlandPicture:
    """Three or four big swags across the main window's page area (`w` wide), tied at each
    high point with a bow or a cluster, baubles hanging below the inner ties."""
    n = 3 if w < 1000 else 4
    thick = HEADER_THICK
    margin = 26.0
    xs = [margin + i * (w - 2 * margin) / n for i in range(n + 1)]
    c_y = TIE_Y + SAG / 0.75
    paths = []
    for x0, x1 in zip(xs, xs[1:]):
        d = x1 - x0
        path = QPainterPath(QPointF(x0, TIE_Y))
        path.cubicTo(QPointF(x0 + d * 0.28, c_y), QPointF(x1 - d * 0.28, c_y),
                     QPointF(x1, TIE_Y))
        paths.append((path, thick, _flat))
    rng = random.Random(SEED + n)
    ties, hangers = [], []
    for i, x in enumerate(xs):
        bow = i % 2 == 0
        ties.append((QPointF(x, TIE_Y + (2 if bow else 0)), thick * (0.85 if bow else 1.0),
                     "bow" if bow else "cluster"))
        if 0 < i < n:
            for dx, length in ((-5.0, 16 + rng.random() * 10), (6.0, 26 + rng.random() * 10)):
                hangers.append((QPointF(x + dx, TIE_Y + 4), length,
                                thick * rng.uniform(0.3, 0.42)))
    return GarlandPicture(paths, ties, hangers, seed=SEED + n)


# ---- the wreath round a circle ------------------------------------------------------------------

WREATH_SIMPLE_BELOW = 12.0
"""A band thinner than this in device pixels is drawn plain: pine, berries and the bow, no
pinecones or lights (still clearly a wreath)."""


def wreath_band(edge: float) -> float:
    """A wreath's thickness round a circle of radius `edge`: like a garland on a window that
    wide (28 to 48 px), but never more than 0.7 of the radius (about 19 px round the 56 px
    minimised overlay)."""
    return min(max(28.0, min(48.0, 2 * edge * 0.098)), max(16.0, edge * 0.7))


def wreath_middle(edge: float, band: float, clip: float) -> float:
    """The wreath's middle line: on the circle's edge, its solid body reaching over the circle
    by about a third of its width where there is room before `clip` (the content), never
    less than up to the edge itself (1.0.0.49: attached, no gap)."""
    return edge + BODY_SHARE * band - body_inside(band, edge - clip)


def wreath_side(edge: float, clip: float) -> int:
    """The side of the square a wreath round a circle of radius `edge` needs: the pine's
    fluffy edge, its shadow and the bow at the bottom."""
    band = wreath_band(edge)
    return 2 * math.ceil(wreath_middle(edge, band, clip) + band * 0.85 + 3)


class WreathPicture(GarlandPicture):
    """A Christmas wreath round a circle (the minimised overlay and the regex wheel, 1.0.0.48;
    attached to the circle's edge since 1.0.0.49): the in-game garlands' full pine all the way
    round, of even thickness (a solid body, layered sprigs, a fluffy outer edge), red berry
    clusters, small pinecones, a bauble here and there round a big circle, tiny warm lights
    and a red bow at the bottom. Nothing is drawn inside `clip` (the content: the gold ring
    and the time, the wheel's slices), so they stay exactly as they are."""

    def __init__(self, edge: float, clip: float, dpr: float):
        side = wreath_side(edge, clip)
        self.side = side
        self.centre = QPointF(side / 2, side / 2)
        self.edge = edge
        self.inside = clip
        self.band = wreath_band(edge)
        self.middle = wreath_middle(edge, self.band, clip)
        circle = QPainterPath()
        circle.addEllipse(self.centre, self.middle, self.middle)
        super().__init__([(circle, self.band, _flat)], seed=SEED + 7, full=True)
        self.simple = self.band * dpr < WREATH_SIMPLE_BELOW

    def paint(self, p: QPainter, t: themes.Theme) -> None:
        rng = random.Random(self.seed)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.ornaments, self.lights = [], []
        p.save()
        path, thick, taper = self.paths[0]
        self._body(p, t, path, thick, taper)
        self._sprigs(p, t, path, thick, taper, rng)
        self._dress(p, t, rng)
        # never inside the content: wiped with an exact circle (a clip path subtracted from a
        # rectangle is flattened to a polygon, and sprigs leaked a pixel or two past it)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0))
        p.drawEllipse(self.centre, self.inside, self.inside)
        p.restore()
        bow = (t.bulbs or ("#c22d3f",))[0]
        kit.paint_bow(p, QPointF(self.centre.x(), self.centre.y() + self.middle + 1),
                      self.band * 0.85, bow)

    def _at(self, angle: float, out: float) -> QPointF:
        """A point at `angle` degrees (0 at the top, clockwise), `out` shares of the half band
        from its middle line outward."""
        a = math.radians(angle)
        r = self.middle + out * self.band / 2
        return QPointF(self.centre.x() + r * math.sin(a), self.centre.y() - r * math.cos(a))

    def _spot(self, angle: float, r: float, rng: random.Random) -> QPointF | None:
        """An ornament reaching `r` at `angle`, nestled in the ring (1.0.0.50): its centre in
        the body, at most half its radius past the pine's outer edge, clear of the content
        (it isn't cut off there); None where it doesn't fit."""
        body = BODY_SHARE * self.band
        hi = body - 0.5 * r                                  # px outward from the middle
        lo = max(-hi, self.inside + r - self.middle)         # inward, clear of the content
        if lo > hi:
            return None
        off = lo + (hi - lo) * rng.random()
        a = math.radians(angle)
        radius = self.middle + off
        return QPointF(self.centre.x() + radius * math.sin(a),
                       self.centre.y() - radius * math.cos(a))

    def _dress(self, p: QPainter, t: themes.Theme, rng: random.Random) -> None:
        """Berry clusters all round, a few pinecones and a bauble or two (not under the bow),
        the lights' places; spaced by the band's thickness, so a bigger circle gets more of
        each at the same density. Each nestled within the ring (`_spot`)."""
        around = 2 * math.pi * self.middle / self.band   # the circle's length in bands
        berries = max(7, round(around / 1.7))
        r_berry = self.band * 0.12
        for i in range(berries):
            angle = 360 * (i + rng.uniform(0.15, 0.55)) / berries
            if abs(angle - 180) < 24:   # the bow's place
                continue
            c = self._spot(angle, r_berry * 2.6, rng)
            if c is not None:
                self._berries(p, c, r_berry, rng, count=3 if self.simple else rng.randint(3, 4))
                self.ornaments.append((c, r_berry * 2.6, "berries"))
        if self.simple:
            return
        cones = max(4, round(around / 4.3))
        for i in range(cones):
            angle = 360 * (i + 0.6) / cones + rng.uniform(-8, 8)
            if abs(angle - 180) < 30:
                continue
            c = self._spot(angle, self.band * 0.25, rng)
            if c is not None:
                self._cone(p, c, self.band * 0.5, rng, angle=angle + 90 + rng.uniform(-25, 25))
                self.ornaments.append((c, self.band * 0.25, "cone"))
        baubles = round(around / 5) if around > 25 else 0   # round a big circle only
        if baubles:
            colours = t.bulbs or ("#c22d3f",)
            for i in range(baubles):
                angle = 360 * (i + 0.2) / baubles + rng.uniform(-6, 6)
                r = self.band * rng.uniform(0.2, 0.27)
                colour, striped = colours[rng.randrange(len(colours))], rng.random() < 0.35
                c = self._spot(angle, r, rng) if abs(angle - 180) > 30 else None
                if c is not None:
                    self._bauble(p, c, r, colour, striped, rng)
                    self.ornaments.append((c, r, "bauble"))
        lights = max(8, round(around / 2.4))
        for i in range(lights):
            angle = 360 * (i + 0.5) / lights + rng.uniform(-6, 6)
            if abs(angle - 180) > 20:
                c = self._spot(angle, 3.0, rng)
                if c is not None:
                    self.lights.append(c)

    def paint_lights(self, p: QPainter, t: themes.Theme, phase: int, twinkling: bool) -> None:
        paint_lights(p, t, self.lights, phase, twinkling,
                     scale=max(0.55, min(1.0, self.band / 30)))


class WheelWreath:
    """The regex wheel's wreath (1.0.0.49): painted by the wheel itself, over its own rim and
    under its slices, so a slice lifting out on hover is drawn above it and the labels are
    never covered. The wheel asks `pad` for the room it needs round its window and calls
    `paint` after its background; nothing is drawn while the in-game theme has no garlands.
    Its lights stay lit (the wheel is open for a moment only)."""

    def __init__(self, festive: "Festive"):
        self.festive = festive
        self.pictures = _Pictures()

    def pad(self, edge: float, clip: float, half: float) -> int:
        """Pixels the wheel's window must grow on each side (its half width now `half`)."""
        if not self.festive.garlands_on():
            return 0
        return max(0, math.ceil(wreath_side(edge, clip) / 2 - half))

    def paint(self, p: QPainter, centre: QPointF, edge: float, clip: float,
              dpr: float) -> None:
        t = self.festive.ingame_theme()
        if not self.festive.garlands_on() or not t.pines:
            return
        side = wreath_side(edge, clip)
        key = ("wheel", round(edge, 2), round(clip, 2), dpr, t.pines, t.bulbs)
        picture = self.pictures.get(key, (side, side), dpr,
                                    lambda: WreathPicture(edge, clip, dpr), t, 0, False)
        p.drawPixmap(QPointF(centre.x() - side / 2, centre.y() - side / 2), picture)


# ---- the switch board ---------------------------------------------------------------------------

class Festive(QObject):
    """Knows the settings, whether the game is in front, every garland and snow layer, and
    starts or stops the two timers. One per app."""

    def __init__(self, settings: Callable[[], object], probe: Callable[[], bool] | None = None):
        super().__init__()
        self._settings = settings
        """() -> the app's Settings (read at each check: they are replaced on Save)."""
        self.probe = probe
        """() -> is PoE2 in front right now; None: only `set_game_front` tells."""
        self.game_front = False
        self.quiet_area = False
        """The tracked area is a town or hideout (from Client.txt, `set_quiet_area`): where the
        in-game garlands may twinkle over the game, when the user opted in."""
        self.garlands: list[Garland] = []
        self.headers: list[HeaderSwag] = []
        self.snow_layers: list[SnowLayer] = []
        self.phase = 0
        """The twinkling's step: every third light is dim, which third moves on."""
        self.snow_timer: QTimer | None = None
        self.twinkle_timer: QTimer | None = None
        self._ticks = {"snow": 0, "twinkle": 0}
        self._last_frame = 0.0
        self.motion_timer: QTimer | None = None
        """The one-shot animations' frame timer (`play`): runs only while one plays."""
        self.plays: dict[object, _Play] = {}
        global _ACTIVE
        _ACTIVE = self

    # ---- what is on ----

    def main_theme(self) -> themes.Theme:
        return themes.get(getattr(self._settings(), "theme_main", None), themes.DEFAULT_MAIN)

    def ingame_theme(self) -> themes.Theme:
        return themes.get(getattr(self._settings(), "theme_ingame", None),
                          themes.DEFAULT_INGAME)

    @staticmethod
    def _has_garland(t: themes.Theme) -> bool:
        return bool(t.festive and t.pines)

    def garlands_on(self) -> bool:
        return self._has_garland(self.ingame_theme())

    def header_on(self) -> bool:
        return self._has_garland(self.main_theme())

    def motion_on(self) -> bool:
        """Settings > Appearance "Reduce motion" is off: themes may animate (1.0.9.5)."""
        return not getattr(self._settings(), "reduce_motion", False)

    def snow_on(self) -> bool:
        t = self.main_theme()
        return bool(getattr(self._settings(), "festive_snow", True) and t.festive and t.snow
                    and self.motion_on())

    def twinkle_setting(self) -> bool:
        return bool(getattr(self._settings(), "festive_twinkle", True) and self.motion_on())

    def twinkle_over_game_setting(self) -> bool:
        return bool(getattr(self._settings(), "festive_twinkle_ingame", False)
                    and self.motion_on())

    def twinkling(self) -> bool:
        """The lights blink right now (the setting on and the timer running)."""
        return _active(self.twinkle_timer)

    def main_twinkling(self) -> bool:
        """The main window's lights (the header's and the sidebar's) blink: never while the
        game is in front, also when the in-game garlands may."""
        return self.twinkling() and not self.game_front

    # ---- the game in front ----

    def set_game_front(self, front: bool) -> None:
        """The hotkeys' focus poll saw the game come to or leave the front."""
        front = bool(front)
        if front != self.game_front:
            self.game_front = front
            self.sync()

    def ask_probe(self) -> None:
        if self.probe is not None:
            try:
                self.set_game_front(self.probe())
            except Exception:   # a lookup that fails must never stop the app
                pass

    def set_quiet_area(self, quiet: bool) -> None:
        """The tracked area changed (the app's log poll): a town or hideout, or not."""
        quiet = bool(quiet)
        if quiet != self.quiet_area:
            self.quiet_area = quiet
            self.sync()

    def window_activated(self) -> None:
        """One of our windows took the focus: the game isn't in front any more."""
        self.set_game_front(False)

    # ---- attaching ----

    def garland(self, popup: QWidget, when: Callable[[], bool] | None = None) -> "Garland":
        """A garland for an in-game popup or the overlay (built at once, shown with it while
        the in-game theme has garlands and `when()` says yes)."""
        for g in self.garlands:
            if g.popup is popup and not isinstance(g, Wreath):
                return g
        g = Garland(self, popup, when)
        self.garlands.append(g)
        popup.destroyed.connect(lambda _=None, g=g: self._drop_garland(g))
        g.follow()
        return g

    # ---- one-shot animations (1.0.9.5) ----

    def play(self, key, widget: QWidget, ms: int, frame: Callable[[float], None]) -> bool:
        """Play `frame(progress)` from 0 to 1 over `ms` on `widget` (one at a time per `key`:
        a new one replaces it). Not at all with Reduce motion on or the widget hidden: then
        only `frame(1.0)`, the final picture. False when it didn't start."""
        old = self.plays.pop(key, None)
        if old is not None:
            old.finish()
        if not self.motion_on() or not _shown(widget):
            frame(1.0)
            self._motion_timer_sync()
            return False
        self.plays[key] = _Play(widget, ms, frame)
        frame(0.0)
        self._motion_timer_sync()
        return True

    def playing(self, key) -> bool:
        return key in self.plays

    def finish_all(self) -> None:
        """Every animation to its final picture at once (Reduce motion turned on, quit)."""
        plays, self.plays = self.plays, {}
        for one in plays.values():
            one.finish()
        self._motion_timer_sync()

    def _motion_timer_sync(self) -> None:
        if self.plays:
            if self.motion_timer is None:
                self.motion_timer = QTimer(self, interval=MOTION_MS)
                self.motion_timer.setTimerType(Qt.TimerType.PreciseTimer)
                self.motion_timer.timeout.connect(self._motion_tick)
            if not self.motion_timer.isActive():
                self.motion_timer.start()
        elif _active(self.motion_timer):
            self.motion_timer.stop()

    def _motion_tick(self) -> None:
        now = time.monotonic()
        for key, one in list(self.plays.items()):
            if not one.alive() or one.step(now):   # hidden, minimised, gone or done
                one.finish()
                self.plays.pop(key, None)
        self._motion_timer_sync()

    def wreath(self, popup: QWidget, circle: Callable[[], tuple[QPointF, float, float]],
               when: Callable[[], bool] | None = None) -> "Wreath":
        """A wreath round a round in-game window's circle (the minimised overlay): `circle()`
        gives its centre in the window, its edge's radius and the content's (nothing drawn
        inside it); shown with the window while the in-game theme has garlands and `when()`
        says yes."""
        for g in self.garlands:
            if g.popup is popup and isinstance(g, Wreath):
                return g
        g = Wreath(self, popup, circle, when)
        self.garlands.append(g)
        popup.destroyed.connect(lambda _=None, g=g: self._drop_garland(g))
        g.follow()
        return g

    def wheel_wreath(self, wheel: QWidget) -> "WheelWreath":
        """The regex wheel's wreath: handed to the wheel, which paints it under its slices."""
        wreath = getattr(wheel, "decoration", None)
        if not isinstance(wreath, WheelWreath):
            wreath = WheelWreath(self)
            wheel.decoration = wreath
        return wreath

    def _drop_garland(self, g: "Garland") -> None:
        if g in self.garlands:
            self.garlands.remove(g)
            g.popup = None
            try:
                g.hide()
                g.deleteLater()
            except RuntimeError:   # already deleted with the app
                pass
        self._sync_if_alive()

    def _sync_if_alive(self) -> None:
        """A window went: check again, unless the app is being torn down (its timers gone)."""
        try:
            self.sync()
        except RuntimeError:
            pass

    def main_window(self, window: QWidget, room: QWidget | None = None) -> None:
        """The main window's swags (in `room`, the band it keeps above its pages) and its
        snow layer (over every page)."""
        if any(layer.target is window for layer in self.snow_layers):
            return
        if room is not None:
            header = HeaderSwag(self, window, room)
            self.headers.append(header)
            header.destroyed.connect(lambda _=None, h=header: self._drop(h))
        layer = SnowLayer(self, window)
        self.snow_layers.append(layer)
        layer.destroyed.connect(lambda _=None, layer=layer: self._drop(layer))
        self.sync()

    def snow(self, window: QWidget) -> "SnowLayer":
        """The snow layer over a main window (built by `main_window` when missing)."""
        self.main_window(window)
        return next(layer for layer in self.snow_layers if layer.target is window)

    def _drop(self, item) -> None:
        self.snow_layers = [x for x in self.snow_layers if x is not item]
        self.headers = [x for x in self.headers if x is not item]
        self._sync_if_alive()

    # ---- the timers ----

    def sync(self) -> None:
        """Check everything again: a setting, a theme, the game's focus or a window changed."""
        if self.plays and not self.motion_on():
            self.finish_all()
        for g in list(self.garlands):
            g.follow()
        for item in [*self.headers, *self.snow_layers]:
            item.follow()
        snow = self.snow_on() and not self.game_front and any(
            layer.can_run() for layer in self.snow_layers)
        garlands = any(g.isVisible() for g in self.garlands)
        if self.game_front:   # only the in-game garlands, only in town or hideout, opted in
            twinkle = self.twinkle_over_game_setting() and self.quiet_area and garlands
        else:   # a wreath's lights twinkle only over the game (`Wreath.moves`)
            twinkle = self.twinkle_setting() and (
                any(g.isVisible() and not isinstance(g, Wreath) for g in self.garlands)
                or any(h.can_run() for h in self.headers))
        if snow:
            if self.snow_timer is None:
                self.snow_timer = QTimer(self, interval=SNOW_MS)
                self.snow_timer.setTimerType(Qt.TimerType.PreciseTimer)
                self.snow_timer.timeout.connect(self._snow_tick)
            if not self.snow_timer.isActive():
                self._last_frame = time.monotonic()
                self.snow_timer.start()
        elif self.snow_timer is not None:
            self.snow_timer.stop()
        was = (self.twinkling(), self.main_twinkling())
        if twinkle:
            if self.twinkle_timer is None:
                self.twinkle_timer = QTimer(self, interval=TWINKLE_MS)
                self.twinkle_timer.timeout.connect(self._twinkle_tick)
            if not self.twinkle_timer.isActive():
                self.twinkle_timer.start()
        elif self.twinkle_timer is not None:
            self.twinkle_timer.stop()
        if was != (self.twinkling(), self.main_twinkling()):   # all lit again, or blinking
            self.phase = 0
            self._repaint_lights(main=True)

    def _repaint_lights(self, main: bool = False) -> None:
        """A twinkle step: each garland repaints only its bulbs; the main window's header and
        sidebar only while they blink (`main`: also once when they stop)."""
        for g in self.garlands:
            if g.isVisible():
                g.update_lights()
        if not (main or self.main_twinkling()):
            return
        for header in self.headers:
            if header.isVisible():
                header.update()
        for header in self.headers:   # the sidebar's lights along its fur trim
            nav = getattr(header.target, "_nav", None)
            if hasattr(nav, "set_lights"):
                nav.set_lights(self.phase, self.main_twinkling())

    def running(self) -> dict[str, bool]:
        """Which timers run right now (for the tests and the cost check)."""
        return {"snow": _active(self.snow_timer), "twinkle": self.twinkling(),
                "motion": _active(self.motion_timer)}

    def _probe_due(self, which: str, every_ms: int) -> bool:
        self._ticks[which] += 1
        if self._ticks[which] * every_ms >= PROBE_SECONDS * 1000:
            self._ticks[which] = 0
            return True
        return False

    def _snow_tick(self) -> None:
        if self._probe_due("snow", SNOW_MS):
            self.ask_probe()
            if self.game_front:
                return
        now = time.monotonic()
        seconds = min(0.1, max(0.0, now - self._last_frame))   # smooth also when a frame is late
        self._last_frame = now
        for layer in self.snow_layers:
            if layer.can_run():
                layer.step(seconds)

    def _twinkle_tick(self) -> None:
        if self._probe_due("twinkle", TWINKLE_MS):
            self.ask_probe()   # the game came to the front: `sync` decides whether to go on
            if not self.twinkling():
                return
        self.phase = (self.phase + 1) % 3
        self._repaint_lights()

    def stop(self) -> None:
        """Quit: every timer stopped, every garland and snow layer gone."""
        try:
            self.finish_all()
        except RuntimeError:   # windows already deleted with the app
            self.plays = {}
        for timer in (self.snow_timer, self.twinkle_timer, self.motion_timer):
            if _active(timer):
                timer.stop()
        for item in [*self.garlands, *self.snow_layers]:
            try:
                item.hide()
            except RuntimeError:
                pass


def _active(timer: QTimer | None) -> bool:
    try:
        return bool(timer is not None and timer.isActive())
    except RuntimeError:   # deleted with the app
        return False


_ACTIVE: Festive | None = None
"""The app's switch board (one per app), for windows that play a theme's animation."""


def play(key, widget: QWidget, ms: int, frame: Callable[[float], None]) -> bool:
    """`Festive.play` of the running app; without one (a window on its own, in a test) only
    the final picture, `frame(1.0)`."""
    board = _ACTIVE
    if board is not None:
        try:
            return board.play(key, widget, ms, frame)
        except RuntimeError:   # the app's board was deleted with it
            pass
    frame(1.0)
    return False


def _shown(widget: QWidget) -> bool:
    """Visible, and its window not minimised."""
    try:
        return bool(widget.isVisible() and not widget.window().isMinimized())
    except RuntimeError:   # deleted
        return False


class _Play:
    """One running animation: its widget, start and length, and what draws a frame."""

    def __init__(self, widget: QWidget, ms: int, frame: Callable[[float], None]):
        self.widget = widget
        self.ms = max(1, ms)
        self.frame = frame
        self.start = time.monotonic()
        self.done = False

    def alive(self) -> bool:
        return _shown(self.widget)

    def step(self, now: float) -> bool:
        """Draw the frame for `now`; True when that was the last."""
        progress = min(1.0, (now - self.start) * 1000 / self.ms)
        if progress >= 1.0:
            return True
        try:
            self.frame(progress)
        except RuntimeError:   # its widget went
            return True
        return False

    def finish(self) -> None:
        if self.done:
            return
        self.done = True
        try:
            self.frame(1.0)
        except RuntimeError:
            pass


class _Pictures:
    """A garland's pictures: the pine, baubles and the rest once per size, and that with the
    lights once per twinkle step (at most two sizes and six lit pictures kept)."""

    def __init__(self):
        self._base: dict[tuple, tuple[QPixmap, GarlandPicture]] = {}
        self._lit: dict[tuple, QPixmap] = {}

    def get(self, key: tuple, size: tuple[int, int], dpr: float,
            make: Callable[[], GarlandPicture], t: themes.Theme, phase: int,
            twinkling: bool) -> QPixmap:
        lit_key = (*key, phase if twinkling else -1)
        picture = self._lit.get(lit_key)
        if picture is not None:
            return picture
        if key not in self._base:
            if len(self._base) >= 2:
                self._base.clear()
                self._lit.clear()
            drawing = make()
            base = QPixmap(max(1, round(size[0] * dpr)), max(1, round(size[1] * dpr)))
            base.setDevicePixelRatio(dpr)
            base.fill(Qt.GlobalColor.transparent)
            p = QPainter(base)
            drawing.paint(p, t)
            p.end()
            self._base[key] = (base, drawing)
        base, drawing = self._base[key]
        picture = base.copy()
        picture.setDevicePixelRatio(dpr)
        p = QPainter(picture)
        drawing.paint_lights(p, t, phase, twinkling)
        p.end()
        if len(self._lit) >= 6:
            self._lit.clear()
        self._lit[lit_key] = picture
        return picture

    def __len__(self) -> int:
        return len(self._base)

    def drawing(self, key: tuple) -> "GarlandPicture | None":
        found = self._base.get(key)
        return found[1] if found is not None else None


_OVERLAY_FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                  | Qt.WindowType.WindowTransparentForInput
                  | Qt.WindowType.WindowDoesNotAcceptFocus
                  | Qt.WindowType.NoDropShadowWindowHint)


def _see_through(widget: QWidget) -> None:
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    game_windows.over_the_game(widget)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class Garland(QWidget):
    """The garland of one popup (or the overlay), in a window of its own just above the popup,
    transparent to the mouse and never taking the focus. Follows the popup's place, size and
    visibility. **Owned by the popup** (1.0.0.46): Windows keeps an owned window above its owner
    at all times, so the garland is on top from the first frame, at every re-show and after any
    restack. Before, it was a window of its own that `follow` raised when the popup's Show
    event came; but Qt sends that event before it shows the popup's native window, so the popup
    then came up over its garland (both always on top, the later one wins) until the next move
    raised the garland again (the maintainer's screenshots of 2026-12-15)."""

    def __init__(self, festive: Festive, popup: QWidget, when: Callable[[], bool] | None = None):
        super().__init__(popup, _OVERLAY_FLAGS | Qt.WindowType.WindowStaysOnTopHint)
        self.festive = festive
        self.popup: QWidget | None = popup
        self.when = when
        _see_through(self)
        self.pictures = _Pictures()
        self.offset = (0, 0)
        """(side, top): the popup's top left inside this window."""
        self._bulbs: tuple[tuple, QRegion] | None = None
        """(picture key, the squares its bulbs and their glow cover): a twinkle step repaints
        only these."""
        popup.installEventFilter(self)

    def eventFilter(self, obj, event):   # noqa: N802
        if obj is self.popup:
            kind = event.type()
            if kind in (QEvent.Type.Show, QEvent.Type.Hide):
                self.festive.sync()   # shows or hides this one, starts or stops the twinkling
            elif kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.WindowStateChange,
                          QEvent.Type.WindowActivate, QEvent.Type.ActivationChange):
                self.follow()   # also back above the popup when it came to the front
        return False

    def wanted(self) -> bool:
        popup = self.popup
        return bool(popup is not None and popup.isVisible() and not popup.isMinimized()
                    and self.festive.garlands_on() and (self.when is None or self.when()))

    @staticmethod
    def thickness(width: int) -> float:
        """Scaled to the window: about 9.8 % of its width, 28 to 48 px (1.4 times the first
        size since 1.0.0.46, the maintainer's request; the bows and baubles follow it)."""
        return max(28.0, min(48.0, width * 0.098))

    def follow(self) -> None:
        """Placed on the popup and shown above it with it; hidden otherwise."""
        if not self.wanted():
            if self.isVisible():
                self.hide()
            return
        g = self.popup.frameGeometry()
        _picture, side, top, height = popup_garland(g.width(), g.height(),
                                                    self.thickness(g.width()), self.margins())
        self.offset = (side, top)
        target = QRect(g.left() - side, g.top() - top, g.width() + 2 * side, height)
        if self.geometry() != target:
            self.setGeometry(target)
        if not self.isVisible():
            self.show()
        self._own()
        self.raise_()   # on the popup, never behind it

    def margins(self) -> tuple[float, float]:
        """(left, right): px from the popup's edges to its nearest content (1.0.0.49), where
        the side tails may reach over it; measured from its visible widgets (all but those
        as wide as the window: its frame) once per size and kept."""
        popup = self.popup
        size = (popup.width(), popup.height())
        if getattr(self, "_margins", None) and self._margins[0] == size:
            return self._margins[1]
        left = right = None
        for child in popup.findChildren(QWidget):
            if child.isWindow() or not child.isVisible() or child.width() >= size[0] - 1:
                continue
            x = child.mapTo(popup, QPoint(0, 0)).x()
            left = x if left is None else min(left, x)
            r = size[0] - (x + child.width())
            right = r if right is None else min(right, r)
        found = (float(max(0, left if left is not None else 16)),
                 float(max(0, right if right is not None else 12)))
        if left is not None:   # a popup still being built measures again next time
            self._margins = (size, found)
        return found

    def _own(self) -> None:
        """Make sure Windows knows the popup owns this window (Qt sets it when this window's
        native window is made; set again if the popup's native window came later)."""
        mine, owner = self.windowHandle(), self.popup.windowHandle()
        if mine is not None and owner is not None and mine.transientParent() is not owner:
            mine.setTransientParent(owner)

    def paintEvent(self, _event):   # noqa: N802
        t = self.festive.ingame_theme()
        if not t.pines or self.popup is None:
            return
        g = self.popup.frameGeometry()
        margins = self.margins()
        key = (g.width(), g.height(), margins, self.devicePixelRatioF(), t.pines, t.bulbs)
        picture = self.pictures.get(
            key, (self.width(), self.height()), self.devicePixelRatioF(),
            lambda: popup_garland(g.width(), g.height(), self.thickness(g.width()),
                                  margins)[0],
            t, self.festive.phase, self.festive.twinkling())
        self._note_bulbs(key)
        p = QPainter(self)
        p.drawPixmap(0, 0, picture)
        p.end()

    def _note_bulbs(self, key: tuple) -> None:
        """The squares the picture's bulbs and their glow cover (a twinkle step repaints only
        these)."""
        if self._bulbs is None or self._bulbs[0] != key:
            drawing = self.pictures.drawing(key)
            region = QRegion()
            for c in (drawing.lights if drawing is not None else []):
                region = region.united(QRect(math.floor(c.x()) - LIGHT_REACH,
                                             math.floor(c.y()) - LIGHT_REACH,
                                             2 * LIGHT_REACH + 2, 2 * LIGHT_REACH + 2))
            self._bulbs = (key, region)

    def update_lights(self) -> None:
        """A twinkle step: repaint only the bulbs' squares (all of it before the first paint)."""
        if self._bulbs is None:
            self.update()
        else:
            self.update(self._bulbs[1])


class Wreath(Garland):
    """The wreath round a round in-game window (the minimised overlay with the time or the
    hatted logo; 1.0.0.48), in a window of its own owned by it like a garland: centred on the
    circle, attached to its edge (1.0.0.49), transparent to the mouse (clicks reach the circle
    or the game), never focused, on top from the first frame. Its lights twinkle only over
    the game in town or hideout with that setting on (`moves`); everywhere else they stay
    lit."""

    def __init__(self, festive: Festive, popup: QWidget,
                 circle: Callable[[], tuple[QPointF, float, float]],
                 when: Callable[[], bool] | None = None):
        super().__init__(festive, popup, when)
        self.circle = circle
        """() -> (the circle's centre in the window, its edge's radius, the radius inside
        which nothing may be drawn: the content)."""
        self._moving = False

    def moves(self) -> bool:
        f = self.festive
        return bool(f.twinkling() and f.game_front and f.twinkle_over_game_setting()
                    and f.quiet_area)

    def follow(self) -> None:
        if not self.wanted():
            if self.isVisible():
                self.hide()
            return
        centre, edge, clip = self.circle()
        side = wreath_side(edge, clip)
        at = self.popup.mapToGlobal(centre)
        target = QRect(round(at.x() - side / 2), round(at.y() - side / 2), side, side)
        frame = self.popup.frameGeometry()
        self.offset = (frame.left() - target.left(), frame.top() - target.top())
        if self.geometry() != target:
            self.setGeometry(target)
        if not self.isVisible():
            self.show()
        self._own()
        self.raise_()

    def paintEvent(self, _event):   # noqa: N802
        t = self.festive.ingame_theme()
        if not t.pines or self.popup is None:
            return
        _centre, edge, clip = self.circle()
        dpr = self.devicePixelRatioF()
        key = ("wreath", round(edge, 2), round(clip, 2), dpr, t.pines, t.bulbs)
        picture = self.pictures.get(key, (self.width(), self.height()), dpr,
                                    lambda: WreathPicture(edge, clip, dpr), t,
                                    self.festive.phase, self.moves())
        self._note_bulbs(key)
        p = QPainter(self)
        p.drawPixmap(0, 0, picture)
        p.end()

    def update_lights(self) -> None:
        """A twinkle step: only while its lights move, and once more when they stop (all lit
        again)."""
        moving = self.moves()
        if moving or moving != self._moving:
            super().update_lights()
        self._moving = moving


class HeaderSwag(QWidget):
    """The swags across the top of the main window's page area: a child of the window, over
    the room it keeps above its pages (`room`, made `HEADER_ROOM` tall while they show) and
    transparent to the mouse."""

    def __init__(self, festive: Festive, window: QWidget, room: QWidget):
        super().__init__(window)
        self.festive = festive
        self.target = window
        self.area = room
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pictures = _Pictures()
        self._drawn: QSize | None = None
        """The size last drawn in full: what a drag of the window's edge shows."""
        self.setVisible(False)
        room.installEventFilter(self)

    def eventFilter(self, obj, event):   # noqa: N802
        if obj is self.area and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._place()
        return False

    def _place(self) -> None:
        a = self.area
        top_left = a.mapTo(self.target, QPoint(0, 0))
        target = QRect(top_left.x(), top_left.y(), a.width(), HEADER_BAND)
        if self.geometry() != target:
            self.setGeometry(target)

    def can_run(self) -> bool:
        w = self.target
        return bool(self.isVisible() and w.isVisible() and not w.isMinimized())

    def follow(self) -> None:
        on = self.festive.header_on()
        room = HEADER_ROOM if on else 0
        if self.area.height() != room or self.area.maximumHeight() != room:
            self.area.setFixedHeight(room)
            fit = getattr(self.target, "_fit_minimum", None)
            if callable(fit):
                fit()
        if on:
            self._place()
        if on != self.isVisible():
            self.setVisible(on)
        if on:
            self.raise_()

    def paintEvent(self, _event):   # noqa: N802
        t = self.festive.main_theme()
        if not t.pines:
            return
        size, old = self.size(), self._drawn
        # while the edge is dragged: the last garland, its halves at the two ends (1.0.17.2,
        # ui/live_resize.py); drawing one takes far longer than a step
        if old is None or not live_resize.live(self) or not live_resize.covers(old, size):
            old = self._drawn = size
        key = (old.width(), self.devicePixelRatioF(), t.pines, t.bulbs)
        picture = self.pictures.get(key, (old.width(), old.height()), self.devicePixelRatioF(),
                                    lambda: header_garland(old.width()), t,
                                    self.festive.phase, self.festive.main_twinkling())
        p = QPainter(self)
        if old == size:
            p.drawPixmap(0, 0, picture)
        else:
            live_resize.draw_corners(p, picture, old, size)
        p.end()


# ---- snow ---------------------------------------------------------------------------------------

KINDS = (   # (how many, radius px, speed px/s, sway px, opacity): far, middle, near
    (13, 2.6, 13.0, 4.0, 0.62),
    (9, 3.6, 21.0, 7.0, 0.85),
    (6, 5.0, 32.0, 10.0, 0.97),
)
FLAKES = sum(k[0] for k in KINDS)
PHASES = 4
"""Each flake's picture is kept at 4 x 4 sub-pixel offsets: it moves by a quarter of a screen
pixel, never jumps a whole one."""


def sprite_side(kind: int, dpr: float) -> int:
    """A flake picture's side in device pixels: just what is drawn (the body's radius, the near
    flakes' crystal arms 1.75 radii long), a pixel and a quarter-pixel shift spare. A frame
    repaints these squares, so they stay as small as the flake."""
    r = KINDS[kind][1]
    reach = r * (1.8 if kind == len(KINDS) - 1 else 1.0)
    return math.ceil((2 * reach + 3) * dpr) + 1


def flake_sprite(t: themes.Theme, kind: int, dpr: float, fx: int = 0, fy: int = 0) -> QPixmap:
    """One flake's picture: a bright white centre with a short soft edge (snow, not dust); the
    near flakes also carry a faint six-armed crystal; shifted by (fx, fy) quarters of a screen
    pixel."""
    _n, r, _speed, _sway, alpha = KINDS[kind]
    side = sprite_side(kind, dpr)
    pm = QPixmap(side, side)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(side / 2 + fx / PHASES, side / 2 + fy / PHASES)
    p.scale(dpr, dpr)
    colour = QColor(t.snow)
    clear = QColor(colour)
    clear.setAlpha(0)
    if kind == len(KINDS) - 1:   # near: a faint crystal, six arms with a pair of twigs each
        arm = QColor(colour)
        arm.setAlphaF(alpha * 0.42)
        p.setPen(QPen(arm, 0.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        rng = random.Random(SEED + kind)
        p.rotate(rng.uniform(0, 60))
        for _ in range(6):
            p.drawLine(QPointF(0, 0), QPointF(0, -r * 1.75))
            for at, twig in ((0.9, 0.42), (1.3, 0.3)):
                p.drawLine(QPointF(0, -r * at), QPointF(-r * twig, -r * (at + twig)))
                p.drawLine(QPointF(0, -r * at), QPointF(r * twig, -r * (at + twig)))
            p.rotate(60)
    p.setPen(Qt.PenStyle.NoPen)
    glow = QRadialGradient(QPointF(0, 0), r)   # the body: bright to about half, then a short fade
    for stop, k in ((0, 1.0), (0.42, 0.95), (0.62, 0.55), (0.82, 0.16), (1.0, 0.0)):
        col = QColor(colour)
        col.setAlphaF(alpha * k)
        glow.setColorAt(stop, col)
    p.setBrush(glow)
    p.drawEllipse(QPointF(0, 0), r, r)
    p.end()
    pm.setDevicePixelRatio(dpr)   # painted in screen pixels; drawn at its logical size
    return pm


class SnowLayer(QWidget):
    """The snow over a main window: a transparent window of its own above it (owned by it, so
    never above another program), transparent to the mouse, never focused. A frame repaints
    only the squares the flakes left and entered, on this layer alone."""

    def __init__(self, festive: Festive, window: QWidget):
        super().__init__(window, _OVERLAY_FLAGS)
        self.festive = festive
        self.target = window
        _see_through(self)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAutoFillBackground(False)
        self.rng = random.Random(SEED)
        self.flakes: list[list] = []
        """[x share, y px, kind, sway phase, sway speed, drawn, square] per flake; `drawn` the
        device pixel and quarter offsets it was last painted at, `square` the logical square
        that covers (None: not yet)."""
        for kind, (count, *_rest) in enumerate(KINDS):
            for _ in range(count):
                self.flakes.append([self.rng.random(), self.rng.random() * 800, kind,
                                    self.rng.random() * math.tau,
                                    self.rng.uniform(0.25, 0.5), None, None])
        self._sprites: dict[tuple, QPixmap] = {}
        self._sizes_for = 0.0
        self._kind_sizes: list[tuple[int, int]] = []
        self._frames = 0
        self._spread_done = False
        self.setVisible(False)
        window.installEventFilter(self)

    def eventFilter(self, obj, event):   # noqa: N802
        if obj is self.target:
            kind = event.type()
            if kind in (QEvent.Type.Move, QEvent.Type.Resize):
                if self.isVisible():
                    self._place()
            elif kind == QEvent.Type.ActivationChange and self.target.isActiveWindow():
                self.festive.window_activated()
            elif kind in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.WindowStateChange):
                self.festive.sync()
        return False

    def _place(self) -> None:
        w = self.target
        target = QRect(w.mapToGlobal(QPoint(0, 0)), w.size())
        if self.geometry() != target:
            self.setGeometry(target)
            if not self._spread_done and w.height() > 0:   # spread over the real height once
                for flake in self.flakes:
                    flake[1] = flake[1] / 800 * w.height()
                self._spread_done = True

    def can_run(self) -> bool:
        w = self.target
        return bool(self.festive.snow_on() and w.isVisible() and not w.isMinimized())

    def follow(self) -> None:
        on = self.can_run()
        if on:
            self._place()
        if on != self.isVisible():
            self.setVisible(on)

    def _sizes(self, dpr: float) -> list[tuple[int, float]]:
        """Per kind of flake: its picture's side in device pixels and half of it, kept per
        screen scale (a frame works them out once, not once per flake)."""
        if self._sizes_for != dpr:
            self._sizes_for = dpr
            self._kind_sizes = [(side, side // 2) for side in
                                (sprite_side(kind, dpr) for kind in range(len(KINDS)))]
        return self._kind_sizes

    def _key(self, flake) -> tuple[int, int, int, int]:
        """Where a flake is painted: device pixel x, y and quarter offsets."""
        return self._key_at(flake, self.devicePixelRatioF(), self.width())

    @staticmethod
    def _key_at(flake, dpr: float, width: int) -> tuple[int, int, int, int]:
        xs, y, kind, sway, _speed, _drawn, _rect = flake
        x = (xs * width + math.sin(sway) * KINDS[kind][3]) * dpr
        y = y * dpr
        ix, iy = math.floor(x), math.floor(y)
        fx, fy = int((x - ix) * PHASES + 0.5), int((y - iy) * PHASES + 0.5)
        if fx == PHASES:
            ix, fx = ix + 1, 0
        if fy == PHASES:
            iy, fy = iy + 1, 0
        return ix, iy, fx, fy

    def _rect(self, kind: int, key: tuple[int, int, int, int]) -> QRect:
        """The logical square a flake painted at `key` covers."""
        dpr = self.devicePixelRatioF()
        return QRect(*self._rect_at(self._sizes(dpr)[kind], key, dpr))

    @staticmethod
    def _rect_at(size: tuple[int, int], key, dpr: float) -> tuple[int, int, int, int]:
        """`_rect` as plain numbers (x, y, width, height): a frame makes no Qt objects."""
        side, half = size
        left, top = key[0] - half, key[1] - half
        if dpr == 1.0:
            return left, top, side + 1, side + 1
        x0, y0 = math.floor(left / dpr), math.floor(top / dpr)
        return (x0, y0, math.ceil((left + side) / dpr) - x0 + 1,
                math.ceil((top + side) / dpr) - y0 + 1)

    def step(self, seconds: float = SNOW_MS / 1000) -> None:
        """One frame: every flake falls a little and sways; a flake that moved repaints the
        square it left and the one it entered (both are one: it moves less than a pixel).
        The far flakes, which move less than half a pixel a frame, are repainted every other
        frame, half of them on each (still under a pixel a step: as smooth to the eye)."""
        self._frames += 1
        frame = self._frames
        if seconds == 0.0 or frame % 8 == 0:
            self._place()   # the window's frame can move its inside without a Move event
        h = max(1, self.height())
        width = self.width()
        dpr = self.devicePixelRatioF()
        sizes = self._sizes(dpr)
        turn = seconds * math.tau / 4
        key_at, rect_at, update, rng = self._key_at, self._rect_at, self.update, self.rng
        for i, flake in enumerate(self.flakes):
            kind = flake[2]
            _n, r, speed, _sway, _alpha = KINDS[kind]
            flake[1] += speed * seconds
            flake[3] += flake[4] * turn
            if flake[1] - r * 2.2 > h:   # out at the bottom: in again at the top
                flake[1] = -r * 2.2 - rng.random() * 30
                flake[0] = rng.random()
            elif kind == 0 and (i + frame) & 1 and seconds:
                continue
            key = key_at(flake, dpr, width)
            if key != flake[5]:
                x, y, w, hh = rect = rect_at(sizes[kind], key, dpr)
                old = flake[6]
                flake[5], flake[6] = key, rect
                if old is None:
                    update(x, y, w, hh)
                else:
                    ox, oy, ow, oh = old
                    x0, y0 = min(x, ox), min(y, oy)
                    update(x0, y0, max(x + w, ox + ow) - x0, max(y + hh, oy + oh) - y0)

    def _sprite(self, t: themes.Theme, kind: int, fx: int, fy: int) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (t.snow, kind, dpr, fx, fy)
        sprite = self._sprites.get(key)
        if sprite is None:
            sprite = self._sprites[key] = flake_sprite(t, kind, dpr, fx, fy)
        return sprite

    def paintEvent(self, event):   # noqa: N802
        """Every flake at the place it was last stepped to: the painter's clip (the squares
        that changed) leaves the rest alone, cheaper than testing each flake against it."""
        t = self.festive.main_theme()
        if not t.snow:
            return
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        width = self.width()
        sizes = self._sizes(dpr)
        sprites, snow = self._sprites, t.snow
        for flake in self.flakes:
            kind = flake[2]
            key = flake[5]
            if key is None:
                key = flake[5] = self._key_at(flake, dpr, width)
                flake[6] = self._rect_at(sizes[kind], key, dpr)
            sprite = sprites.get((snow, kind, dpr, key[2], key[3]))
            if sprite is None:
                sprite = self._sprite(t, kind, key[2], key[3])
            half = sizes[kind][1]
            p.drawPixmap(QPointF((key[0] - half) / dpr, (key[1] - half) / dpr), sprite)
        p.end()
