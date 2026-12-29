"""What the in-game windows share (v0.35.0, part 3 of the new look; docs/ui.md "In-game
windows"): the price check, its item tooltip, the build comparison, the currency exchange,
the map overlay and the regex wheel.

One layout per window and three looks: everything here comes from the in-game theme's tokens
(Settings > Appearance > In-game windows), never from asking which theme it is.

- `paint_frame`: the window's background in the theme's panel style: an outlined panel
  (open), a card or a cut-corner plate. Only the fill fades with the opacity setting, as one
  layer (Violet's top tint and glow are part of it, so they fade with it and never smear);
  edges, the inner edge and the corner diamonds are drawn solid in the colour they show over
  the full panel.
- `window_style`: the style sheet of labels, buttons, number fields, chips, scroll bars and
  tool tips, from the tokens; `backing_style` adds the text backing below 90 % opacity
  (theme.TEXT_BACKING_MIN).
- Colours that mean the same in every theme: item rarity, the kinds of mod lines, item flags.
- `Rule`: the hairline under a window's header; `DotStrip`: the listings' prices on a line.
"""
from __future__ import annotations

import math
from html import escape

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, \
    QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import kit, styles, theme, themes
from .themes import Theme, mix

# ---- colours with a meaning (the same in every theme) -------------------------------------

RARITY = {"Unique": "#d08a4f", "Magic": "#8fa6d9", "Rare": "#ecd862", "Gem": "#7fb0a6",
          "Currency": "#c9b98f"}
"""The game's rarities, the same in every window and theme (the Build page's inventory uses
them too); Normal is the theme's text colour. Rare is yellow, clearly apart from the
unique orange (the maintainer's request of 2026-12-08; it was a pale gold). Each has at least
4.5:1 on every theme's fills and surfaces (tested)."""

MOD_BLUE = "#8e98f5"
"""The game's mod and augmented-value blue (our value, not GGG's exact one)."""
PALE = "#b9d6f2"
"""The game's pale blue-white: rune, implicit, enchant and crafted lines."""
FRACTURED = "#d2a85e"
MODS = {
    # the item tooltip's line colours follow the game's item box (the maintainer's screenshots of
    # 2026-12-08, replacing the colours of 2026-12-05 where they differed): mods blue (a
    # desecrated one too), runes, implicits, enchants and crafted lines pale blue-white,
    # fractured gold; the corruption enchant is pale like other enchants; a granted skill
    # comes with the base, so it is pale like an implicit (1.0.12.3)
    "enchant": PALE, "corruption": PALE, "implicit": PALE, "rune": PALE, "granted": PALE,
    "fractured": FRACTURED, "explicit": MOD_BLUE, "desecrated": MOD_BLUE,
    "crafted": PALE, "flavour": RARITY["Unique"],
}
KIND_WORDS = {"fractured": FRACTURED, "crafted": "#a9dcf5", "desecrated": "#8fcf7e"}
"""The kind's word on the right of a line keeps its own colour (fractured gold, crafted
light blue, desecrated green)."""
TONES = {"augmented": MOD_BLUE, "fire": "#e48a66", "cold": "#7fb2e6", "lightning": "#e6cf62",
         "chaos": "#c48ad6"}
"""Property values: raised by mods or quality (blue) and the damage types' own colours;
labels are the theme's muted colour, plain values its text colour."""
FLAGS = {"Mirrored": "#8fc3e8", "Sanctified": "#e2c48c"}
"""Corrupted, Twice Corrupted and Unidentified are the theme's bad colour."""


def rarity_colour(rarity: str, t: Theme) -> str:
    return RARITY.get(rarity, t.text)


def mod_colour(kind: str, t: Theme) -> str:
    if kind in ("property", "requirement"):
        return t.muted
    return MODS.get(kind, t.text)


def tone_colour(tone: str, t: Theme) -> str:
    if tone == "label":
        return t.muted
    if tone == "bad":
        return t.bad
    return TONES.get(tone, t.text)


def kind_word_colour(word: str, t: Theme) -> str:
    return KIND_WORDS.get(word, t.help)


def flag_colour(flag: str, t: Theme) -> str:
    return FLAGS.get(flag, t.bad)


# ---- the frame ----------------------------------------------------------------------------

def opening(window) -> None:
    """A window was shown: the theme's opening (off with Reduce motion)."""
    t = window.window_theme
    if t.frame_art:   # Breach's
        from . import breach
        breach.open_window(window)
    elif t.cyber:
        from . import cyber
        cyber.glitch(window)


def edge_colour(t: Theme) -> str:
    """The frame's outline, solid (the colour it shows over the full panel)."""
    if t.panel == "open":   # an outlined panel: the accent at a third
        return theme.solid_over(t.accent, 0.36, t.panel_fill)
    return t.edge


def frame_margins(t: Theme, margins: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """A window's content margins in theme `t`: Breach's top margin is at least `frame_top`,
    room for its stone border above the first line (1.0.9.5); the others' are unchanged."""
    left, top, right, bottom = margins
    return left, max(top, t.frame_top), right, bottom


def frame_path(rect: QRectF, t: Theme) -> QPainterPath:
    if t.panel == "plate":
        return kit.chamfer(rect, kit.PLATE_CUT)
    if t.cyber:
        from . import cyber
        return cyber.shape(rect)
    path = QPainterPath()
    path.addRoundedRect(rect, t.radius, t.radius)
    return path


def fill_shape(p: QPainter, path: QPainterPath, t: Theme, alpha: float) -> None:
    """The in-game background in a small shape without a frame (the Runeshape tabs): the
    theme's fill, and Breach's stone over it (`frame_art`)."""
    colour = QColor(t.panel_fill)
    colour.setAlphaF(alpha)
    p.fillPath(path, colour)
    if t.frame_art == "stone":
        from . import breach
        p.save()
        p.setOpacity(0.9 * alpha)
        p.fillPath(path, breach.tile_brush("stone"))
        p.restore()


def paint_frame(p: QPainter, rect: QRectF, t: Theme, opacity: float = 1.0,
                fill: str | None = None, edge: str | None = None) -> None:
    """The window's background and edge (see the module text). `rect` in widget pixels.
    Breach's stone frame (`frame_art`, 1.0.9.5) is painted by ui/breach.py."""
    if t.frame_art == "stone":
        from . import breach
        breach.paint_frame(p, rect, t, opacity, fill, edge)
        return
    if t.cyber:
        from . import cyber
        cyber.paint_frame(p, rect, t, opacity, fill, edge)
        return
    r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
    path = frame_path(r, t)
    fill = fill or t.panel_fill
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setOpacity(max(0.0, min(1.0, opacity)))   # the fill fades as one layer
    if t.panel == "plate":   # fill, top tint and glow composed once, then faded together
        size = QSize(math.ceil(rect.width()), math.ceil(rect.height()))
        dpr = p.device().devicePixelRatioF() if p.device() is not None else 1.0
        layer = kit.cached(f"ingame-fill:{t.key}:{fill}", size, dpr,
                           lambda q, w, h: _plate_fill(q, w, h, t, fill))
        p.drawPixmap(QPointF(rect.left(), rect.top()), layer)
    else:
        p.fillPath(path, QColor(fill))
    p.setOpacity(1.0)
    p.setPen(QPen(QColor(edge or edge_colour(t)), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    if t.panel == "plate":   # the inner edge and the corner diamonds, solid
        inner = kit.chamfer(r.adjusted(3.5, 3.5, -3.5, -3.5), max(2.0, kit.PLATE_CUT - 2))
        p.setPen(QPen(QColor(theme.solid_over(t.edge, 0.5, fill)), 1))
        p.drawPath(inner)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent_dim))
        cut = kit.PLATE_CUT
        for x in (r.left() + cut / 2, r.right() - cut / 2):
            c = QPointF(x, r.top() + cut / 2)
            p.drawPolygon([c + QPointF(0, -2.6), c + QPointF(2.6, 0), c + QPointF(0, 2.6),
                           c + QPointF(-2.6, 0)])
    p.restore()


def _plate_fill(p: QPainter, w: float, h: float, t: Theme, fill: str) -> None:
    """A plate's fill at full strength: the fill, a tint of the accent at the top fading
    out within 110 px, and a faint glow from the top centre."""
    r = QRectF(0.5, 0.5, w - 1, h - 1)
    path = kit.chamfer(r, kit.PLATE_CUT)
    p.fillPath(path, QColor(fill))
    tint = QLinearGradient(0, 0, 0, h)
    top = QColor(mix(fill, t.accent_dim, 0.32))
    tint.setColorAt(0, top)
    clear = QColor(top)
    clear.setAlpha(0)
    tint.setColorAt(min(1.0, 110 / max(1.0, h)), clear)
    p.fillPath(path, tint)
    glow = QRadialGradient(QPointF(w / 2, 0), max(60.0, w * 0.6))
    glow.setColorAt(0, _alpha(t.accent, 0.10))
    glow.setColorAt(1, _alpha(t.accent, 0.0))
    p.fillPath(path, glow)


def _alpha(colour: str, a: float) -> QColor:
    c = QColor(colour)
    c.setAlphaF(a)
    return c


# ---- style sheet ---------------------------------------------------------------------------

def qss_font(t: Theme, role: str, px: int | None = None) -> str:
    """A font role as style-sheet properties (family, size, weight). Capitals and letter
    spacing can't be set in a style sheet: labels that need them use kit.font_role."""
    spec = t.spec(role)
    family = themes.make_font(spec).family()
    return (f'font-family: "{family}"; font-size: {px or spec.px}px; '
            f"font-weight: {spec.weight};")


def window_style(t: Theme) -> str:
    """The in-game windows' style sheet at 100 % opacity (exactly their 100 % look)."""
    fill = t.panel_fill
    chip_on = theme.solid_over(t.ring, 0.14, fill)
    hover = theme.solid_over(t.accent, 0.08, fill)
    if t.field == "underline":
        field = (f"background: transparent; border: none; border-bottom: 1px solid {t.edge}; "
                 f"border-radius: 0px;")
        field_focus = f"border-bottom: 1px solid {t.ring};"
    else:
        field = (f"background: {t.well}; border: 1px solid {t.edge}; "
                 f"border-radius: {t.radius_control}px;")
        field_focus = f"border-color: {t.ring};"
    # Breach: a window's close button sits in the flesh's socket, which shows its hover
    close_rule = (f"\n#closeButton, #closeButton:hover {{ border-color: transparent; "
                  f"background: transparent; }}\n#closeButton:hover {{ color: {t.text}; }}"
                  f"\n#chip[corrupted=\"true\"] {{ border-color: {t.bad}; }}"
                  f"\n#chip[corrupted=\"true\"] QLabel {{ color: {t.bad}; }}"
                  if t.frame_art == "stone" else "")
    plain = ""
    if t.cyber:   # the plain buttons in the theme's own font (elsewhere the app's is the same)
        plain = (f'QPushButton[role="primary"], QPushButton[role="secondary"], '
                 f'QPushButton[role="quiet"] {{ {qss_font(t, "body")} }}\n')
    return plain + f"""
#panel {{ background: transparent; border: none; }}   /* painted by the window (opacity) */
QLabel {{ color: {t.text}; }}
QLabel[role="muted"], #info, #counter, #note, #subtitle, #windowTitle {{ color: {t.muted}; }}
QLabel[role="help"], #faint {{ color: {t.help}; }}
QLabel[role="accent"], #section {{ color: {t.accent_hi}; }}
QLabel[role="good"] {{ color: {t.good}; }}
QLabel[role="bad"], #notice, #status {{ color: {t.bad}; }}
QLabel[role="warn"] {{ color: {t.warn}; }}
#section {{ padding-top: 2px; }}
#rowText[off="true"] {{ color: {t.muted}; }}
#budget {{ color: {t.muted}; }}
#budget[level="amber"] {{ color: {t.warn}; }}
#notice[level="amber"] {{ color: {t.warn}; }}
#budget[level="red"] {{ color: {t.bad}; }}
QLabel:disabled {{ color: {t.disabled}; }}
#chip {{ border: 1px solid {t.edge}; border-radius: {t.radius_chip}px; background: transparent; }}
#chip QLabel {{ color: {t.muted}; }}
#chip[state="on"] {{ border-color: {t.ring_dim}; background: {chip_on}; }}
#chip[state="on"] QLabel {{ color: {t.text}; }}
#chip[state="static"] {{ background: {t.raised}; border-color: {t.edge}; }}
#chip[state="static"] QLabel {{ color: {t.muted}; }}
#chip:hover {{ border-color: {t.ring}; }}
QLineEdit {{ color: {t.text}; {field} padding: 1px 4px;
            selection-background-color: {t.accent_dim}; }}
QLineEdit:focus {{ {field_focus} }}
QLineEdit {{ padding-top: 0px; padding-bottom: 0px; }}

QLineEdit:disabled {{ color: {t.disabled}; background: transparent; }}
#chip QLineEdit {{ background: transparent; border: none; border-bottom: 1px solid {t.edge};
                  border-radius: 0px; padding: 0px 1px; }}
QPushButton {{ color: {t.muted}; background: transparent; border: 1px solid transparent;
              border-radius: {t.radius_control}px; padding: 2px 6px; }}
QPushButton:hover {{ color: {t.text}; border-color: {t.edge}; }}
QPushButton:disabled {{ color: {t.disabled}; }}
QPushButton[role="primary"] {{ color: {t.on_accent}; background: {t.accent};
                              border-color: {t.accent}; padding: 4px 14px; font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background: {t.hover_accent}; border-color: {t.hover_accent}; }}
QPushButton[role="primary"]:disabled {{ color: {t.disabled}; background: {t.raised};
                                       border-color: {t.edge}; }}
QPushButton[role="secondary"] {{ color: {t.text}; background: {t.raised};
                                border-color: {t.edge}; padding: 4px 12px; }}
QPushButton[role="secondary"]:hover {{ border-color: {t.ring}; }}
QPushButton[role="secondary"]:disabled {{ color: {t.disabled}; }}
QPushButton[role="quiet"] {{ color: {t.muted}; padding: 2px 4px; }}{close_rule}
QPushButton[role="link"] {{ color: {t.accent_hi}; padding: 0px; border: none; }}
QPushButton[role="link"]:hover {{ color: {t.text}; }}
#statPicker {{ border: 1px solid {t.edge}; border-radius: {t.radius_control}px;
               background: {t.surface}; }}
#suggestion {{ padding: 2px 4px; border-radius: {t.radius_control}px; }}
#suggestion:hover, #suggestion[current="true"] {{ background: {t.raised}; }}
#valueChoice {{ border-color: {t.edge}; padding: 1px 6px; }}
#valueChoice:checked {{ color: {t.text}; border-color: {t.ring_dim}; background: {chip_on}; }}
#resultRow {{ border-radius: {t.radius_control}px; }}
#resultRow:hover {{ background: {hover}; }}
#resultRow[withRune="true"] QLabel:enabled {{ color: {t.help}; }}
QScrollArea, #body {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 0px; }}
QScrollBar::handle:vertical {{ {styles.handle_fill(t, t.edge)}; border-radius: 3px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ {styles.handle_fill(t, t.accent_dim)}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page
    {{ background: none; border: none; height: 0px; }}
QToolTip {{ color: {t.text}; background: {t.raised}; border: 1px solid {t.edge}; }}
#voice {{ color: {t.muted}; }}
"""


def backing_style(t: Theme, opacity: float, controls: bool = False) -> str:
    """Below theme.TEXT_BACKING_MIN: a backing in the window's fill behind text (and, with
    `controls`, check boxes, flat buttons, disabled fields and chips), so what is right
    behind them stays at least that solid. Empty at or above it (the 100 % look)."""
    if not theme.backing_alpha(opacity):
        return ""
    back = theme.backing_rgba(t.panel_fill, opacity)
    # more specific than the window's own rules (QWidget QLabel beats QLabel), so the
    # backing wins whatever order Qt applied the rules in (a backing set before the window
    # was first shown lost to "background: transparent" otherwise)
    rules = f"\nQWidget QLabel {{ background: {back}; border-radius: 3px; }}\n"
    if controls:
        # an underlined field has no box of its own: its digits get the backing too
        field = "QWidget QLineEdit" if t.field == "underline" else "QWidget QLineEdit:disabled"
        rules += (f"QWidget QCheckBox, QWidget QPushButton, "
                  f"QWidget QPushButton[role=\"secondary\"], {field}, "
                  f"QWidget QFrame#chip {{ background: {back}; }}\n"
                  f"QWidget QFrame#chip QLabel {{ background: transparent; }}\n")
    return rules


def refresh_backing(window: QWidget, opacity: float) -> None:
    """Call from a window's showEvent: a style sheet with a backing that was set before the
    window was first shown wasn't applied to its labels (seen offscreen and in tests: the
    rules were there, the labels drew none). Setting it again once fixes it; nothing happens
    at or above theme.TEXT_BACKING_MIN (the 100 % look)."""
    if theme.backing_alpha(opacity) and not window.property("backingShown"):
        window.setProperty("backingShown", True)
        sheet = window.styleSheet()
        window.setStyleSheet("")
        window.setStyleSheet(sheet)


# ---- fonts set once ----------------------------------------------------------------------------

_FONTS: dict = {}
"""(theme key, role) -> QFont: a few dozen at most."""


def role_font(widget: QWidget, role: str, t: Theme) -> None:
    """A font role set once, for widgets built per item (rows, chips, result rows, tooltip
    lines, the build comparison's cells): kit.font_role's event filter costs a Python call
    per event and made a new item 40 % slower to show. `refont` sets them again after a
    theme switch (the widget keeps its role in the property `fontRole`)."""
    widget.setProperty("fontRole", role)
    widget.setFont(cached_font(role, t))


def cached_font(role: str, t: Theme):
    """The theme's font for `role`, made once (also for measuring text before it is shown)."""
    font = _FONTS.get((t.key, role))
    if font is None:
        font = _FONTS[(t.key, role)] = t.font(role)
    return font


def refont(root: QWidget, t: Theme) -> None:
    """A theme switch: every widget under `root` with a font role gets that role's font."""
    for widget in root.findChildren(QWidget):
        role = widget.property("fontRole")
        if role:
            role_font(widget, role, t)


# ---- rich-text pieces ------------------------------------------------------------------------

def tier_badge(text: str, t: Theme) -> str:
    """A mod's tier ('P1', 'S4'): quiet, in the muted colour."""
    return (f"<span style='color:{t.muted}; font-size:11px;'>&nbsp;{escape(text)}&nbsp;</span>")


def kind_badge(text: str, colour: str, t: Theme) -> str:
    """A line's kind ('fractured', 'crafted'): its colour on a faint tint of it."""
    return (f"<span style='color:{colour}; background-color:{mix(t.panel_fill, colour, 0.16)};"
            f" font-size:11px;'>&nbsp;{escape(text)}&nbsp;</span>")


# ---- small painted parts -----------------------------------------------------------------

class Rule(QWidget):
    """The hairline under a header: the accent fading out (open), a plain line (card) or a
    line fading to both sides with a diamond in the middle (the theme's diamond mark)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(9)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, y = self.width(), self.height() / 2
        g = QLinearGradient(0, 0, w, 0)
        if t.mark == "diamond":
            g.setColorAt(0, _alpha(t.accent_dim, 0.0))
            g.setColorAt(0.5, QColor(t.accent_dim))
            g.setColorAt(1, _alpha(t.accent_dim, 0.0))
        elif t.panel == "open":
            g.setColorAt(0, QColor(t.accent))
            g.setColorAt(0.6, _alpha(t.accent, 0.25))
            g.setColorAt(1, _alpha(t.accent, 0.0))
        else:
            g.setColorAt(0, QColor(t.line))
            g.setColorAt(1, QColor(t.line))
        p.setPen(QPen(g, 1))
        p.drawLine(QPointF(0, y), QPointF(w, y))
        if t.mark == "diamond":
            c = QPointF(w / 2, y)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawPolygon([c + QPointF(0, -3.5), c + QPointF(3.5, 0), c + QPointF(0, 3.5),
                           c + QPointF(-3.5, 0)])
        p.end()


class DotStrip(QWidget):
    """The listings' prices as dots on a line (B4's strip in the estimate panel): each
    listing with a known value where its price falls between the cheapest and the dearest
    (a log scale, so one very dear listing doesn't squash the others), the median raised
    and named, the cheapest and the dearest labelled under the line. Listings far from the
    median (pricing/money.split_far) are left off the scale and counted at its ends:
    "1 far higher ›" (v0.38.1)."""

    HEIGHT = 36

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.values: list[float] = []
        self.median: float | None = None
        self.labels: tuple[str, str, str] = ("", "", "")   # cheapest, median, dearest
        self.far: tuple[int, int] = (0, 0)   # listings off the scale: lower, higher
        self.behind = "panel_fill"
        """The token of the fill it sits on: its labels' backing below 90 % opacity."""
        self.setProperty("breachClear", True)   # Breach's chitin keeps off it
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_values(self, values: list[float], median: float | None,
                   labels: tuple[str, str, str], far: tuple[int, int] = (0, 0)) -> None:
        self.values = sorted(v for v in values if v and v > 0)
        self.median = median if median and median > 0 else None
        self.labels = labels
        self.far = far
        self.setVisible(len(self.values) >= 2)
        self.update()

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(200, self.HEIGHT)

    def x_of(self, value: float, left: float, right: float) -> float:
        lo, hi = self.values[0], self.values[-1]
        if hi <= lo:
            return (left + right) / 2
        f = (math.log(value) - math.log(lo)) / (math.log(hi) - math.log(lo))
        return left + max(0.0, min(1.0, f)) * (right - left)

    def paintEvent(self, event) -> None:   # noqa: N802
        if len(self.values) < 2:
            return
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = t.font("figureSmall")
        fm = QFontMetricsF(font)
        pad = 8.0
        left, right = pad, self.width() - pad
        y = 12.0
        lower, higher = self.far
        p.setFont(font)
        p.setPen(QColor(t.muted))
        if lower:   # off the scale: counted at the line's end, the line stops before
            words = f"‹ {lower} far lower"
            p.drawText(QPointF(0, y + fm.ascent() / 2 - 1), words)
            left += fm.horizontalAdvance(words) + 6
        if higher:
            words = f"{higher} far higher ›"
            width = fm.horizontalAdvance(words)
            p.drawText(QPointF(self.width() - width, y + fm.ascent() / 2 - 1), words)
            right -= width + 6
        p.setPen(QPen(QColor(t.line), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(left, y), QPointF(right, y))
        a, b = self.x_of(self.values[0], left, right), self.x_of(self.values[-1], left, right)
        span = t.accent_dim if t.graphic == t.accent else themes.mix(t.graphic, t.panel_fill, 0.6)
        p.setPen(QPen(QColor(span), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(a, y), QPointF(b, y))
        p.setPen(QPen(QColor(t.panel_fill), 1.2))
        p.setBrush(QColor(t.graphic))
        for v in self.values:
            p.drawEllipse(QPointF(self.x_of(v, left, right), y), 3.6, 3.6)
        mid = None
        if self.median is not None:
            mid = self.x_of(self.median, left, right)
            p.setBrush(QColor(t.accent_hi))
            p.drawEllipse(QPointF(mid, y - 6), 3.6, 3.6)
        p.setFont(font)
        base = y + 10 + fm.ascent()
        low, med, high = self.labels
        spots = []
        if low:
            spots.append((a, low, t.muted))
        if med and mid is not None:
            spots.append((mid, med, t.text))
        if high:
            spots.append((b, high, t.muted))
        placed: list[tuple[float, float]] = []
        backing = theme.backing_alpha(getattr(self.window(), "opacity", None) or 1.0)
        for x, words, colour in sorted(spots, key=lambda s: 0 if s[2] == t.text else 1):
            width = fm.horizontalAdvance(words)
            x0 = max(0.0, min(self.width() - width, x - width / 2))
            if any(x0 < e + 6 and x0 + width + 6 > s for s, e in placed):
                continue   # never over another label: the median wins
            placed.append((x0, x0 + width))
            if backing:   # like the labels' backing (theme.TEXT_BACKING_MIN)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(_alpha(getattr(t, self.behind), backing))
                p.drawRoundedRect(QRectF(x0 - 2, base - fm.ascent(), width + 4, fm.height()),
                                  3, 3)
            p.setPen(QColor(colour))
            p.drawText(QPointF(x0, base), words)
        p.end()
