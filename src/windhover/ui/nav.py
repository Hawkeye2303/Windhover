"""The main window's menu, one per theme (docs/ui.md "Window frame"): a sidebar with names
(Gold), a slim icon bar with tooltips (Blue) or a bar across the top (Violet).

Each has the same parts: `group` (a QButtonGroup, page index = button id), `status` (the log
state line) and `placement` ("left" or "top"). The main window builds the theme's menu and
swaps it on a theme switch; the pages are not touched.
"""
import random

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor, QFontMetricsF, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
)
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from . import kit
from .themes import Theme

LOWER = ("settings", "reads", "about")
"""Pages the icon bar puts at its foot."""
MARK_SIZE = 32
"""The logo beside the name (sidebar, top bar): the full logo, from 32 px (ui/app_icon.py)."""
RAIL_MARK_SIZE = 36
"""The logo heading the icon bar, a little larger: it stands alone there."""


class StatusLine(QWidget):
    """A coloured dot (green ok / red problem / grey) and a short text."""

    def __init__(self, show_text: bool = True):
        super().__init__()
        self.dot = kit.StatusDot()
        self.text = kit.text("", "muted", "small")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.text, 1)
        self.text.setVisible(show_text)
        self._state = None
        self.extra = ""

    def set_state(self, ok: bool | None, text: str, tip: str = "") -> None:
        """tip: a longer explanation for the tooltip (default: the text)."""
        if self._state == (ok, text, tip):
            return
        self._state = (ok, text, tip)
        self.dot.set_ok(ok)
        self.text.setText(text)
        tip = tip or text
        self.setToolTip(f"{tip} · version {self.extra}" if self.extra else tip)


class Nav(QFrame):
    placement = "left"

    def __init__(self, pages: list[tuple[str, str]], t: Theme, version: str):
        super().__init__(objectName="nav")
        self.theme = t
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.pages = pages
        self.version = version

    def _add(self, index: int, b: QPushButton) -> QPushButton:
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.group.addButton(b, index)
        return b

    def paintEvent(self, event) -> None:   # noqa: N802
        super().paintEvent(event)
        if self.theme.cyber:
            from . import cyber
            p = QPainter(self)
            cyber.paint_nav(self, p, self.theme)
            p.end()

    def footprint(self) -> QSize:
        """The room it takes from the page area (left: width; top: height)."""
        return QSize(self.width(), 0)


FUR = 12
"""The Yule sidebar's fur trim along its right edge (px)."""
DRIFT = 30
"""The Yule sidebar's snowdrift at its foot (px; the version line sits above it)."""


class NavButton(QPushButton):
    """A sidebar item. The open page's item is a gift tag where the theme has one and its
    decorations are on (Yule, 1.0.0.44): a cream tag with a hole and a gold string, its icon
    and name in the tag's ink."""

    def paintEvent(self, event):   # noqa: N802
        t = kit.theme_of(self)
        if not (self.isChecked() and t.festive and t.tag_bg):
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(6, 3, -4, -3)
        cut = r.height() * 0.42
        tag = QPainterPath(QPointF(r.left() + cut, r.top()))
        tag.lineTo(r.right() - 4, r.top())
        tag.quadTo(r.right(), r.top(), r.right(), r.top() + 4)
        tag.lineTo(r.right(), r.bottom() - 4)
        tag.quadTo(r.right(), r.bottom(), r.right() - 4, r.bottom())
        tag.lineTo(r.left() + cut, r.bottom())
        tag.lineTo(r.left(), r.center().y())
        tag.closeSubpath()
        p.save()
        p.translate(0, 1.5)
        p.fillPath(tag, QColor(0, 0, 0, 60))   # a soft shadow under the card
        p.restore()
        fill = QLinearGradient(0, r.top(), 0, r.bottom())
        fill.setColorAt(0, QColor(themes_mix(t.tag_bg, "#ffffff", 0.35)))
        fill.setColorAt(1, QColor(t.tag_bg))
        p.fillPath(tag, fill)
        p.setPen(QPen(QColor(themes_mix(t.tag_bg, t.tag_ink, 0.30)), 1))
        p.drawPath(tag)
        hole = QPointF(r.left() + cut * 0.72, r.center().y())
        p.setBrush(QColor(t.nav_bg))
        p.drawEllipse(hole, 2.6, 2.6)
        p.setBrush(Qt.BrushStyle.NoBrush)
        string = QPainterPath(hole)
        string.cubicTo(QPointF(hole.x() - 6, hole.y() - 9), QPointF(2, r.top() - 1),
                       QPointF(0, r.top() + 2))
        p.setPen(QPen(QColor(t.accent_hi), 1.3))
        p.drawPath(string)
        x = r.left() + cut + 8
        size = self.iconSize()
        icon_y = r.center().y() - size.height() / 2
        self.icon().paint(p, int(x), int(round(icon_y)), size.width(), size.height(),
                          Qt.AlignmentFlag.AlignCenter, QIcon.Mode.Normal, QIcon.State.On)
        x += size.width() + 8
        p.setPen(QColor(t.tag_ink))
        p.setFont(self.font())
        fm = QFontMetricsF(self.font())
        words = fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, r.right() - 6 - x)
        p.drawText(QRectF(x, r.top(), r.right() - x, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)
        p.end()


def themes_mix(a: str, b: str, share: float) -> str:
    from .themes import mix
    return mix(a, b, share)


def paint_fur(p: QPainter, w: float, h: float, t: Theme) -> None:
    """A soft, slightly fluffy fur trim, `w` wide and `h` high (seeded: the same every time)."""
    rng = random.Random(25)
    edge = QColor(themes_mix(t.fur, "#9e9888", 0.35))
    body = QLinearGradient(0, 0, w, 0)
    body.setColorAt(0, QColor(t.fur))
    body.setColorAt(0.65, QColor(t.fur))
    body.setColorAt(1, edge)
    p.setPen(Qt.PenStyle.NoPen)
    p.fillRect(QRectF(w * 0.35, 0, w * 0.65, h), body)
    y = -4.0
    while y < h + 4:
        r = 3.6 + rng.random() * 2.6
        c = QPointF(w * 0.45 + rng.uniform(-1.4, 1.4), y)
        g = QRadialGradient(c, r)
        g.setColorAt(0, QColor(t.fur))
        g.setColorAt(0.7, QColor(t.fur))
        fade = QColor(t.fur)
        fade.setAlpha(0)
        g.setColorAt(1, fade)
        p.setBrush(g)
        p.drawEllipse(c, r, r)
        y += 3.2 + rng.random() * 2.4
    p.setPen(QPen(QColor(edge.red(), edge.green(), edge.blue(), 90), 0.8))
    y = 2.0
    while y < h:   # a few fine hairs
        x = w * 0.35 + rng.random() * w * 0.55
        p.drawLine(QPointF(x, y), QPointF(x + rng.uniform(-1.5, 1.5), y + rng.uniform(2, 4)))
        y += 5 + rng.random() * 6


VELVET_TOP = 0.08
"""The sheen's white at the sidebar's top (share of white over the velvet red)."""
VELVET_BOTTOM = 0.24
"""The sheen's shade at the bottom (share of black)."""
VELVET_HIGHLIGHT = 0.05
"""The faint diagonal highlight's white at its brightest."""


def paint_velvet(p: QPainter, w: float, h: float) -> None:
    """Velvet's soft sheen over the sidebar's red (Yule, 1.0.0.44): a little lighter near the
    top, darker toward the bottom, and a faint diagonal highlight; the menu's text stays at
    least 4.5:1 on its lightest point (tests/test_festive.py)."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    fall = QLinearGradient(0, 0, 0, h)
    fall.setColorAt(0, QColor(255, 255, 255, round(255 * VELVET_TOP)))
    fall.setColorAt(0.35, QColor(255, 255, 255, 0))
    fall.setColorAt(0.6, QColor(0, 0, 0, 0))
    fall.setColorAt(1, QColor(0, 0, 0, round(255 * VELVET_BOTTOM)))
    p.fillRect(QRectF(0, 0, w, h), fall)
    shine = QLinearGradient(0, h * 0.10, w, h * 0.34)   # a soft band across, top left down
    shine.setColorAt(0, QColor(255, 255, 255, 0))
    shine.setColorAt(0.45, QColor(255, 255, 255, round(255 * VELVET_HIGHLIGHT)))
    shine.setColorAt(0.6, QColor(255, 255, 255, round(255 * VELVET_HIGHLIGHT * 0.6)))
    shine.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillRect(QRectF(0, 0, w, h), shine)


def paint_drift(p: QPainter, w: float, h: float, t: Theme) -> None:
    """A soft snowdrift along the foot, `w` wide and `h` high (seeded)."""
    rng = random.Random(12)
    path = QPainterPath(QPointF(0, h))
    path.lineTo(0, h * 0.55)
    x, y = 0.0, h * 0.55
    while x < w:
        nx = min(w, x + 40 + rng.random() * 40)
        ny = h * (0.15 + rng.random() * 0.45)
        path.cubicTo(QPointF(x + (nx - x) * 0.4, y - 8), QPointF(x + (nx - x) * 0.6, ny - 6),
                     QPointF(nx, ny))
        x, y = nx, ny
    path.lineTo(w, h)
    path.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.save()
    p.translate(0, -1.5)
    p.fillPath(path, QColor(255, 255, 255, 40))
    p.restore()
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor(t.snow))
    g.setColorAt(1, QColor(themes_mix(t.snow, "#a9bcc8", 0.45)))
    p.fillPath(path, g)
    p.setBrush(QColor(255, 255, 255, 200))
    for _ in range(int(w / 18)):   # a few glints
        p.drawEllipse(QPointF(rng.random() * w, h * (0.55 + rng.random() * 0.4)), 0.7, 0.7)


class Sidebar(Nav):
    WIDTH = 236

    def __init__(self, pages, t, version):
        super().__init__(pages, t, version)
        self.setFixedWidth(self.WIDTH)
        mark = kit.AppMark(MARK_SIZE, APP_NAME)
        name = kit.text(APP_NAME, "", "brand")
        name.setObjectName("appName")
        brand = kit.hbox(mark, name, spacing=10, margins=(16, 16, 12, 16))
        brand.setStretch(1, 1)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addLayout(brand)
        items = QVBoxLayout()
        items.setContentsMargins(12, 4, 12, 0)
        items.setSpacing(2)
        tag = t.festive and bool(t.tag_bg)
        for i, (title, icon) in enumerate(pages):
            b = self._add(i, NavButton(title))
            b.setProperty("role", "navItem")
            kit.font_role(b, "nav")
            b.setIcon(kit.nav_icon(icon, t, on_colour=t.tag_ink if tag else None))
            b.setIconSize(QSize(18, 18))
            items.addWidget(b)
        col.addLayout(items)
        col.addStretch(1)
        self.status = StatusLine()
        version_label = kit.text(f"Version {version}", "help", "small")
        foot = QFrame(objectName="navStatus")
        f = QVBoxLayout(foot)
        self.drift = DRIFT if t.festive and t.snow else 0
        f.setContentsMargins(16, 12, 12, 12 + self.drift)
        f.setSpacing(6)
        f.addWidget(self.status)
        f.addWidget(version_label)
        col.addWidget(foot)
        self._lights = (0, False)
        """The fur trim's fairy lights: (twinkle step, twinkling), set by ui/festive.py."""

    def footprint(self) -> QSize:
        return QSize(self.WIDTH, 0)

    def set_lights(self, phase: int, twinkling: bool) -> None:
        """The twinkling moved on (or stopped): only the fur trim repaints."""
        if (phase, twinkling) != self._lights:
            self._lights = (phase, twinkling)
            from .festive import STRING_REACH
            left = self.width() - FUR - STRING_REACH
            self.update(left, 0, self.width() - left, self.height())

    def _wire_x(self) -> float:
        """The light string's wire: on the fur, far enough in that a bulb turned outward stays inside."""
        return self.width() - FUR * 0.5 - 6

    def _light_places(self) -> list[QPointF]:
        """Fairy lights strung down the fur trim, a little apart (seeded: always the same)."""
        rng = random.Random(1225)
        x = self._wire_x()
        bottom = self.height() - self.drift - 10
        places, y = [], 20.0
        while y < bottom:
            places.append(QPointF(x + rng.uniform(-1.2, 1.2), y))
            y += rng.uniform(32, 40)
        return places

    def paintEvent(self, event):   # noqa: N802
        super().paintEvent(event)
        t = self.theme
        if t.frame_art == "stone":   # Breach (1.0.9.5): darker stone, a stone edge on its right
            from .breach import paint_nav
            p = QPainter(self)
            paint_nav(self, p, t)
            p.end()
            return
        if not t.festive:
            return
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        if t.fur:   # the velvet's sheen, under the menu's items
            kit.paint_sized(self, p, f"velvet:{t.key}", paint_velvet,
                            size=QSize(self.width() - FUR, self.height()))
        if self.drift:
            drift = kit.cached(f"drift:{t.key}", QSize(self.width(), self.drift), dpr,
                               lambda q, w, h: paint_drift(q, w, h, t))
            p.drawPixmap(0, self.height() - self.drift, drift)
        if t.fur:
            kit.paint_sized(self, p, f"fur:{t.key}", lambda q, w, h: paint_fur(q, w, h, t),
                            x=self.width() - FUR, size=QSize(FUR, self.height()))
        if t.lights:
            from .festive import paint_light_string
            paint_light_string(p, t, self._wire_x(), self._light_places(),
                               *self._lights)
        p.end()


class Rail(Nav):
    WIDTH = 64

    def __init__(self, pages, t, version):
        super().__init__(pages, t, version)
        self.setFixedWidth(self.WIDTH)
        col = QVBoxLayout(self)
        col.setContentsMargins(11, 14, 11, 14)
        col.setSpacing(6)
        logo = kit.AppMark(RAIL_MARK_SIZE, APP_NAME)
        col.addWidget(logo, 0, Qt.AlignmentFlag.AlignHCenter)
        col.addSpacing(14)
        lower = []
        for i, (title, icon) in enumerate(pages):
            b = self._add(i, QPushButton())
            b.setProperty("role", "railItem")
            b.setToolTip(title)
            b.setAccessibleName(title)
            b.setFixedSize(42, 42)
            b.setIcon(kit.nav_icon(icon, t))
            b.setIconSize(QSize(20, 20))
            if icon in LOWER:
                lower.append(b)
            else:
                col.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        col.addStretch(1)
        for b in lower:
            col.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
        col.addSpacing(8)
        self.status = StatusLine(show_text=False)
        self.status.extra = version
        col.addWidget(self.status, 0, Qt.AlignmentFlag.AlignHCenter)

    def footprint(self) -> QSize:
        return QSize(self.WIDTH, 0)


class TopBar(Nav):
    placement = "top"
    HEIGHT = 58

    def __init__(self, pages, t, version):
        super().__init__(pages, t, version)
        self.setFixedHeight(self.HEIGHT)
        mark = kit.AppMark(MARK_SIZE, APP_NAME)
        self.name = kit.text(APP_NAME, "", "nav")
        self.name.setObjectName("appName")
        row = QHBoxLayout()
        row.setContentsMargins(24, 8, 24, 0)
        row.setSpacing(12)
        row.addWidget(mark)
        row.addWidget(self.name)
        row.addStretch(1)
        self.items = QHBoxLayout()
        self.items.setSpacing(20)
        for i, (title, _icon) in enumerate(pages):
            b = self._add(i, QPushButton(title))
            b.setProperty("role", "topItem")
            kit.font_role(b, "nav")
            self.items.addWidget(b)
        row.addLayout(self.items)
        row.addStretch(1)
        self.status = StatusLine()
        self.status.extra = version
        row.addWidget(self.status)
        line = _BandLine()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addLayout(row, 1)
        col.addWidget(line)

    def footprint(self) -> QSize:
        return QSize(0, self.HEIGHT)

    def resizeEvent(self, event) -> None:   # noqa: N802
        """A narrow window drops the app name (the mark keeps it as a tooltip), then the
        status text (the dot keeps it as a tooltip), never a page name."""
        super().resizeEvent(event)
        need_items = sum(b.sizeHint().width() for b in self.group.buttons()) \
            + self.items.spacing() * (len(self.group.buttons()) - 1)
        free = self.width() - 48 - 34 - 24 - need_items - 40
        text_w = self.status.text.sizeHint().width() + 20
        name_w = self.name.sizeHint().width() + 12
        self.status.text.setVisible(free >= text_w)
        self.name.setVisible(free >= text_w + name_w)


class _BandLine(QWidget):
    """A thin accent line under the top bar, fading at both ends."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(1)

    def paintEvent(self, event) -> None:   # noqa: N802
        from PySide6.QtGui import QColor, QLinearGradient, QPainter
        t = kit.theme_of(self)
        if t.cyber:   # ui/cyber.py draws the menu's edge
            return
        p = QPainter(self)
        g = QLinearGradient(0, 0, self.width(), 0)
        c = QColor(t.accent)
        for at, a in ((0, 0.0), (0.5, 0.45), (1, 0.0)):
            c.setAlphaF(a)
            g.setColorAt(at, c)
        p.fillRect(self.rect(), g)
        p.end()


NAVS = {"sidebar": Sidebar, "rail": Rail, "topbar": TopBar}
