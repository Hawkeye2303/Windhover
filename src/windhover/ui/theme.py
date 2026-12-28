"""Today's gold look as constants, and the app-wide style (v0.33.0: see ui/themes.py).

Since the redesign (docs/ui.md) the main window and the overlay take their look from a theme
(ui/themes.py: Gold, Blue, Violet); these constants are the Gold look the in-game windows not
redesigned yet (price, exchange, build comparison; part 3) still use, plus spacing, the icon
drawings and the opacity helpers. Red and green are used only for meaning (red: deaths,
errors; green: live/ok), never decoration.
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QTransform
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QProxyStyle, QStyle

from .themes import theme_of

# ---- colours ------------------------------------------------------------------
BG = "#14110f"            # page plane
SIDEBAR = "#0f0d0b"
SURFACE = "#1c1815"       # cards, tiles, tables
SURFACE_RAISED = "#25201c"  # hover, inputs
BORDER = "#2f2823"
BORDER_STRONG = "#4a3e32"

TEXT = "#ebe3d4"          # off-white, warm
TEXT_MUTED = "#a39784"
TEXT_FAINT = "#6e645a"

ACCENT = "#c8a46a"        # muted gold
ACCENT_STRONG = "#e2c48c"
ACCENT_DIM = "#7a6040"
ACCENT_HOVER = "#8d7049"    # primary button under the mouse
ACCENT_PRESSED = "#5e4a32"  # primary button held down
ACCENT_WASH = "rgba(200, 164, 106, 0.10)"

GOOD = "#6fb36f"          # meaning only: live, ok
BAD = "#d9644f"           # meaning only: deaths, errors
WARN = "#e0a04a"          # meaning only: a warning (the trade budget at 65 %+)

# Session time groups (history_view.TIME_GROUPS keys). Hand-picked, muted and warm;
# checked with the dataviz colour checks on SURFACE: every pair of the four hues has
# normal-vision dE >= 15 and colour-blind dE >= 9 (OKLab x100); all >= 3:1 against
# SURFACE. Hues and greys are separate sections of the bar, so a hue never touches a
# grey. The not-playing parts share one dim grey (the darkest that still has 3:1 on
# SURFACE) and differ by pattern, not lightness: none of them should draw the eye.
NOT_PLAYING_FILL = "#716b62"
TIME_COLORS = {
    "maps": "#cfa553",       # bronze gold
    "league": "#8f5a80",     # dusty plum
    "hideout": "#6aaab4",    # muted teal
    "campaign": "#6c7a47",   # sage
    "away": NOT_PLAYING_FILL,
    "loading": NOT_PLAYING_FILL,
    "menus": NOT_PLAYING_FILL,
}
# Pattern per not-playing part, inked tone-on-tone (a darker step of the same grey).
TIME_PATTERNS = {"away": "solid", "loading": "stripes", "menus": "dots"}
PATTERN_INK = "#4a453e"
_STRIPE_STEP, _STRIPE_WIDTH = 5.0, 1.6   # 45° lines
_DOT_STEP, _DOT_RADIUS = 4.0, 1.0        # staggered grid


def paint_time_fill(p: QPainter, rect: QRectF, radius: float, key: str) -> None:
    """Fill one part of the time bar (or its legend swatch): colour, then its pattern."""
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.fillPath(path, QColor(TIME_COLORS[key]))
    pattern = TIME_PATTERNS.get(key, "solid")
    if pattern == "solid":
        return
    p.save()
    p.setClipPath(path)
    ink = QColor(PATTERN_INK)
    if pattern == "stripes":
        p.setPen(QPen(ink, _STRIPE_WIDTH))
        h = rect.height()
        x = rect.left() - h
        while x < rect.right():
            p.drawLine(QPointF(x, rect.bottom()), QPointF(x + h, rect.top()))
            x += _STRIPE_STEP
    else:   # dots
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

# ---- fonts and spacing ------------------------------------------------------------
FONT = "Segoe UI"
FONT_TITLE = "Palatino Linotype"   # serif for the app name and page titles only (no numbers)
SIZE_SMALL, SIZE_BODY, SIZE_LARGE, SIZE_TITLE, SIZE_FIGURE = 11, 13, 15, 22, 28

SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL = 4, 8, 12, 16, 24
RADIUS, RADIUS_SMALL = 8, 4
SIDEBAR_WIDTH = 236


def figure_font(pixel_size: int, bold: bool = False) -> QFont:
    """Font for numbers that change while you watch: tabular (fixed-width) digits, so a
    ticking timer doesn't jitter."""
    font = QFont(FONT)
    font.setPixelSize(pixel_size)
    font.setBold(bold)
    font.setFeature(QFont.Tag("tnum"), 1)
    return font


def text_on(fill: str) -> str:
    """Label colour inside a coloured fill: white, or near-black on light fills."""
    c = QColor(fill)
    luminance = 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()
    return "#0b0b0b" if luminance > 0.45 else "#ffffff"


# ---- application-wide setup (main window) -------------------------------------------

_OURS = frozenset((QStyle.PrimitiveElement.PE_IndicatorCheckBox,
                   QStyle.PrimitiveElement.PE_IndicatorSpinUp,
                   QStyle.PrimitiveElement.PE_IndicatorArrowUp,
                   QStyle.PrimitiveElement.PE_IndicatorSpinDown,
                   QStyle.PrimitiveElement.PE_IndicatorArrowDown))
"""What _Style draws itself."""


class _Style(QProxyStyle):
    """Fusion, with checkbox indicators and spin-box arrows drawn in the theme's colours
    (Fusion's own are near-invisible on the dark cards). Drawn in code, no image files."""

    def drawPrimitive(self, element, option, painter, widget=None):
        PE = QStyle.PrimitiveElement
        if element not in _OURS:   # most of what is drawn (1.0.17.2: no theme looked up for it)
            super().drawPrimitive(element, option, painter, widget)
            return
        t = theme_of(widget)   # the theme of the widget's window (gold where there is none)
        if element == PE.PE_IndicatorCheckBox:
            r = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -0.5)
            on = bool(option.state & QStyle.StateFlag.State_On)
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(t.accent if on and enabled else t.edge
                                       if enabled else t.line), 1))
            painter.setBrush(QColor(t.accent_dim if on and enabled else t.raised))
            painter.drawRoundedRect(r, min(3, t.radius_control), min(3, t.radius_control))
            if on:
                s = r.width() / 14
                painter.setPen(QPen(QColor(t.text if enabled else t.disabled), 1.8 * s,
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                    Qt.PenJoinStyle.RoundJoin))
                x, y = r.left(), r.top()
                painter.drawPolyline([QPointF(x + 3.2 * s, y + 7.2 * s),
                                      QPointF(x + 5.8 * s, y + 9.8 * s),
                                      QPointF(x + 10.8 * s, y + 4.2 * s)])
            painter.restore()
            return
        arrows = {PE.PE_IndicatorSpinUp: -1, PE.PE_IndicatorArrowUp: -1,
                  PE.PE_IndicatorSpinDown: 1, PE.PE_IndicatorArrowDown: 1}
        if element in arrows:
            draw_chevron(painter, QRectF(option.rect), arrow_colour(t, option.state, widget),
                         up=arrows[element] < 0)


def draw_chevron(painter, rect: QRectF, colour: str, up: bool = False) -> None:
    """A line chevron centred in `rect`, sized from it: the spin boxes' arrows and the
    drop-downs' (1.0.0.31). Drawn in code, no image files."""
    c, d = rect.center(), min(rect.width(), rect.height()) * 0.18 + 1.5
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(colour), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    k = -1 if up else 1
    painter.drawPolyline([QPointF(c.x() - d, c.y() - k * d / 2),
                          QPointF(c.x(), c.y() + k * d / 2),
                          QPointF(c.x() + d, c.y() - k * d / 2)])
    painter.restore()


def arrow_colour(t, state, widget=None) -> str:
    """An arrow's colour: muted; disabled when off. A drop-down's chevron (1.0.0.31) also
    shows the box's state: the accent with the keyboard focus or its list open, the text's
    colour under the mouse."""
    S = QStyle.StateFlag
    if not state & S.State_Enabled:
        return t.disabled
    if widget is not None and widget.inherits("QComboBox"):
        if state & (S.State_HasFocus | S.State_On) or widget.view().isVisible():
            return t.accent_hi
        if state & S.State_MouseOver or widget.underMouse():
            return t.text
    return t.muted


def apply_app(app) -> None:
    """Dark palette + Fusion, so every standard widget follows the theme. Idempotent."""
    if app.property("appThemed"):
        return
    app.setProperty("appThemed", True)
    style = _Style("Fusion")
    app.setStyle(style)
    # a drop-down's list opens at once: no slide-in, which showed the native white frame
    # for a moment before the theme's colours (1.0.0.31)
    app.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)   # dark Windows title bars
    except AttributeError:   # pragma: no cover - older Qt
        pass
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG, QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: SURFACE, QPalette.ColorRole.AlternateBase: "#211c18",
        QPalette.ColorRole.Text: TEXT, QPalette.ColorRole.Button: SURFACE_RAISED,
        QPalette.ColorRole.ButtonText: TEXT, QPalette.ColorRole.Highlight: ACCENT_DIM,
        QPalette.ColorRole.HighlightedText: TEXT, QPalette.ColorRole.ToolTipBase: SURFACE_RAISED,
        QPalette.ColorRole.ToolTipText: TEXT, QPalette.ColorRole.PlaceholderText: TEXT_FAINT,
        QPalette.ColorRole.Link: ACCENT_STRONG, QPalette.ColorRole.Mid: BORDER,
    }
    for role, colour in roles.items():
        p.setColor(role, QColor(colour))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(TEXT_FAINT))
    app.setPalette(p)
    font = QFont(FONT)
    font.setPixelSize(SIZE_BODY)
    app.setFont(font)


# ---- icons, drawn in code (no image files) ------------------------------------------

def nav_icon(name: str) -> QIcon:
    """Line icons for the sidebar: muted normally, gold when the page is active."""
    icon = QIcon()
    for colour, state in ((TEXT_MUTED, QIcon.State.Off), (ACCENT_STRONG, QIcon.State.On)):
        for size in (18, 36):
            icon.addPixmap(_draw_icon(name, QColor(colour), size), QIcon.Mode.Normal, state)
    return icon


def _draw_icon(name: str, colour: QColor, size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 18   # drawn on an 18-unit grid
    pen = QPen(colour, 1.6 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
               Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    pt = lambda x, y: QPointF(x * s, y * s)
    if name == "session":       # clock
        p.drawEllipse(QRectF(2 * s, 2 * s, 14 * s, 14 * s))
        p.drawLine(pt(9, 9), pt(9, 5))
        p.drawLine(pt(9, 9), pt(12, 11))
    elif name == "runs":        # list
        for y in (4.5, 9, 13.5):
            p.drawPoint(pt(3, y))
            p.drawLine(pt(6.5, y), pt(15.5, y))
    elif name == "settings":    # sliders
        for y, x in ((5, 11), (13, 6)):
            p.drawLine(pt(2.5, y), pt(15.5, y))
            p.setBrush(colour)
            p.drawEllipse(pt(x, y), 2 * s, 2 * s)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif name == "regex":       # search glass with a pattern dot
        p.drawEllipse(QRectF(2.5 * s, 2.5 * s, 9.5 * s, 9.5 * s))
        p.drawLine(pt(10.6, 10.6), pt(15.5, 15.5))
        p.drawPoint(pt(5.6, 7.25))
        p.drawPoint(pt(7.25, 7.25))
        p.drawPoint(pt(8.9, 7.25))
    elif name == "reads":       # eye
        path = QPainterPath(pt(1.5, 9))
        path.quadTo(pt(9, 1.5), pt(16.5, 9))
        path.quadTo(pt(9, 16.5), pt(1.5, 9))
        p.drawPath(path)
        p.drawEllipse(pt(9, 9), 2.3 * s, 2.3 * s)
    elif name == "build":       # a passive tree: three linked nodes
        p.drawLine(pt(5, 13), pt(9, 5))
        p.drawLine(pt(9, 5), pt(13, 13))
        p.drawLine(pt(5, 13), pt(13, 13))
        p.setBrush(colour)
        for x, y in ((9, 4.5), (4.5, 13.5), (13.5, 13.5)):
            p.drawEllipse(pt(x, y), 2.4 * s, 2.4 * s)
        p.setBrush(Qt.BrushStyle.NoBrush)
    elif name == "about":       # info
        p.drawEllipse(QRectF(2 * s, 2 * s, 14 * s, 14 * s))
        p.drawLine(pt(9, 8.5), pt(9, 12.5))
        p.drawPoint(pt(9, 5.6))
    # the Regex page's own navigation (v0.12.0)
    elif name == "saved":       # bookmark
        p.drawPolygon([pt(4.5, 2), pt(13.5, 2), pt(13.5, 16), pt(9, 12.2), pt(4.5, 16)])
    elif name == "waystone":    # a cut stone: hexagon with a facet line
        p.drawPolygon([pt(9, 1.8), pt(15, 5.4), pt(15, 12.6), pt(9, 16.2), pt(3, 12.6),
                       pt(3, 5.4)])
        p.drawPolyline([pt(3, 5.4), pt(9, 9), pt(15, 5.4)])
        p.drawLine(pt(9, 9), pt(9, 16.2))
    elif name == "tablet":      # an engraved tablet
        p.drawRoundedRect(QRectF(3.5 * s, 2 * s, 11 * s, 14 * s), 2 * s, 2 * s)
        for y in (6, 9, 12):
            p.drawLine(pt(6.5, y), pt(11.5, y))
    elif name == "relic":       # an urn
        path = QPainterPath(pt(6, 2.5))
        path.lineTo(pt(12, 2.5))
        path.lineTo(pt(11, 5))
        path.cubicTo(pt(16.5, 7), pt(15, 15.5), pt(9, 15.5))
        path.cubicTo(pt(3, 15.5), pt(1.5, 7), pt(7, 5))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(pt(7, 5), pt(11, 5))
    elif name == "item":        # a ring with a stone
        p.drawEllipse(QRectF(3 * s, 6 * s, 12 * s, 10 * s))
        p.drawPolygon([pt(9, 1.5), pt(11.5, 4), pt(9, 6.5), pt(6.5, 4)])
    p.end()
    return pm


OPACITY_MIN, OPACITY_MAX = 30, 100
"""Range of the overlay / price window opacity sliders (percent, Settings)."""


def clamp_opacity(percent) -> int:
    try:
        value = int(percent)
    except (TypeError, ValueError):
        return OPACITY_MAX
    return max(OPACITY_MIN, min(OPACITY_MAX, value))


def faded(colour: str, opacity: float) -> QColor:
    """`colour` (opaque) with alpha = 255 x opacity: 100 % is exactly alpha 255."""
    c = QColor(colour)
    c.setAlpha(round(255 * max(0.0, min(1.0, opacity))))
    return c


def solid_over(colour: str, alpha: float, base: str) -> str:
    """The opaque colour `colour` at `alpha` shows over the opaque `base` (how a translucent
    border looks over a solid panel), so it can be drawn solid at any background opacity."""
    top, under = QColor(colour), QColor(base)
    mix = [round(alpha * t + (1 - alpha) * u) for t, u in
           ((top.red(), under.red()), (top.green(), under.green()), (top.blue(), under.blue()))]
    return QColor(*mix).name()


TEXT_BACKING_MIN = 0.9
"""Below this background opacity, text rows and flat controls get a backing in the panel
colour so the background right behind them is at least this solid."""


def backing_alpha(opacity: float) -> float:
    """Alpha of the backing behind text so that panel + backing cover TEXT_BACKING_MIN:
    opacity + b * (1 - opacity) = TEXT_BACKING_MIN. 0 at or above TEXT_BACKING_MIN, so
    nothing changes at 100 %."""
    if opacity >= TEXT_BACKING_MIN:
        return 0.0
    return (TEXT_BACKING_MIN - opacity) / (1 - opacity)


def backing_rgba(fill: str, opacity: float) -> str:
    """The backing colour for style sheets: the panel's fill at backing_alpha(opacity)."""
    c = QColor(fill)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {round(255 * backing_alpha(opacity))})"


def tile_icon(name: str, size: int = 14, colour: str = TEXT_FAINT) -> QPixmap:
    """Small muted icons next to the stat tiles' labels."""
    pm = QPixmap(size * 2, size * 2)   # drawn at 2x for sharpness
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 16
    c = QColor(colour)
    p.setPen(QPen(c, 1.3 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    pt = lambda x, y: QPointF(x * s, y * s)
    if name == "clock":
        p.drawEllipse(QRectF(1.5 * s, 1.5 * s, 13 * s, 13 * s))
        p.drawPolyline([pt(8, 4.5), pt(8, 8), pt(10.5, 9.5)])
    elif name == "map":          # folded map
        p.drawPolygon([pt(1.5, 3.5), pt(5.5, 2), pt(10.5, 3.5), pt(14.5, 2), pt(14.5, 12.5),
                       pt(10.5, 14), pt(5.5, 12.5), pt(1.5, 14)])
        p.drawLine(pt(5.5, 2), pt(5.5, 12.5))
        p.drawLine(pt(10.5, 3.5), pt(10.5, 14))
    elif name == "pace":         # gauge
        path = QPainterPath(pt(2, 12))
        path.arcTo(QRectF(2 * s, 3 * s, 12 * s, 12 * s), 180, -180)
        p.drawPath(path)
        p.drawLine(pt(8, 9), pt(11, 5.5))
    elif name == "hourglass":
        p.drawLine(pt(3.5, 1.5), pt(12.5, 1.5))
        p.drawLine(pt(3.5, 14.5), pt(12.5, 14.5))
        p.drawPolyline([pt(4.5, 1.5), pt(4.5, 4), pt(8, 8), pt(4.5, 12), pt(4.5, 14.5)])
        p.drawPolyline([pt(11.5, 1.5), pt(11.5, 4), pt(8, 8), pt(11.5, 12), pt(11.5, 14.5)])
    elif name == "skull":
        path = QPainterPath(pt(3.5, 11))
        path.cubicTo(pt(1, 7), pt(2, 1.5), pt(8, 1.5))
        path.cubicTo(pt(14, 1.5), pt(15, 7), pt(12.5, 11))
        path.lineTo(pt(12.5, 14))
        path.lineTo(pt(3.5, 14))
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(c)
        p.drawEllipse(pt(5.8, 7.5), 1.3 * s, 1.3 * s)
        p.drawEllipse(pt(10.2, 7.5), 1.3 * s, 1.3 * s)
    elif name == "crown":
        p.drawPolygon([pt(2, 12.5), pt(2, 5), pt(5.5, 8), pt(8, 3), pt(10.5, 8), pt(14, 5),
                       pt(14, 12.5)])
    p.end()
    return pm


def empty_icon(size: int = 56) -> QPixmap:
    """Empty state: a dormant waystone-like ring with a diamond, in dim gold."""
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 56
    p.setPen(QPen(QColor(ACCENT_DIM), 2 * s))
    p.drawEllipse(QRectF(4 * s, 4 * s, 48 * s, 48 * s))
    p.setPen(QPen(QColor(ACCENT_DIM), 1 * s, Qt.PenStyle.DashLine))
    p.drawEllipse(QRectF(11 * s, 11 * s, 34 * s, 34 * s))
    p.setPen(QPen(QColor(ACCENT), 1.6 * s))
    p.drawPolygon([QPointF(28 * s, 17 * s), QPointF(36 * s, 28 * s), QPointF(28 * s, 39 * s),
                   QPointF(20 * s, 28 * s)])
    p.end()
    return pm


# Our own corner ornament for the main cards: a thin bracket with a small diamond.
ORNAMENT_SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 18 18">
  <path d="M1.5 13 V4.5 Q1.5 1.5 4.5 1.5 H13" fill="none" stroke="{ACCENT}"
        stroke-width="1" stroke-linecap="round" opacity="0.55"/>
  <path d="M5.5 3.6 L7.4 5.5 L5.5 7.4 L3.6 5.5 Z" fill="{ACCENT}" opacity="0.6"/>
</svg>"""
ORNAMENT_SIZE = 16
_ornament: QPixmap | None = None


def ornament_corners(painter: QPainter, rect: QRectF, inset: float = 4) -> None:
    """Draw the ornament into the four corners of rect (mirrored per corner)."""
    global _ornament
    n = ORNAMENT_SIZE
    if _ornament is None:
        _ornament = QPixmap(n * 2, n * 2)
        _ornament.setDevicePixelRatio(2)
        _ornament.fill(Qt.GlobalColor.transparent)
        p = QPainter(_ornament)
        QSvgRenderer(QByteArray(ORNAMENT_SVG.encode())).render(p, QRectF(0, 0, n, n))
        p.end()
    corners = ((rect.left() + inset, rect.top() + inset, 1, 1),
               (rect.right() - inset, rect.top() + inset, -1, 1),
               (rect.left() + inset, rect.bottom() - inset, 1, -1),
               (rect.right() - inset, rect.bottom() - inset, -1, -1))
    for x, y, sx, sy in corners:
        painter.save()
        painter.setTransform(QTransform(sx, 0, 0, sy, x, y), True)
        painter.drawPixmap(0, 0, _ornament)
        painter.restore()
