"""The six looks: Gold, Blue, Violet, the Christmas theme Yule, Breach and Cyberpunk (docs/ui.md).

A theme is a set of tokens: colours, fonts, spacing details, the panel style, control shapes,
the chart style and the kind of menu. It never decides what is on a page or where: every page
is written once (ui/kit.py's components) and looks right in each theme.

Two themes are active at the same time (Settings > Appearance): one for the main window and
one for the in-game windows. There is no global "current theme": a window carries its own
(`window_theme`), and a widget finds it with `theme_of(widget)`.

Colours are checked by tests/test_themes.py: every text colour has a contrast of at least
4.5:1 on every surface it is drawn on (help text too), and chart colours at least 3:1 on the
panel surface. Green and red are only used for good and bad.
"""
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

PANEL_STYLES = ("open", "card", "plate")
NAV_STYLES = ("sidebar", "rail", "topbar")


@dataclass(frozen=True)
class FontSpec:
    """A font by role: the first installed family of `families`; `styles` are tried in order
    (named styles of Windows' variable fonts, e.g. Bahnschrift "SemiBold"), else `weight`."""
    families: tuple[str, ...]
    px: int
    weight: int = 400
    styles: tuple[str, ...] = ()
    tnum: bool = False            # tabular digits: a ticking number doesn't jitter
    caps: bool = False            # shown in capitals (the text itself is unchanged)
    spacing: float = 0.0          # letter spacing in px


@dataclass(frozen=True)
class Theme:
    key: str                      # settings value: "gold", "blue", "violet", "yule", "breach",
                                  # "cyberpunk"
    name: str                     # shown in Settings > Appearance
    blurb: str
    # ---- surfaces ----
    bg: str                       # the page plane
    nav_bg: str                   # sidebar, icon bar or top band
    surface: str                  # panels
    raised: str                   # buttons, chips, hovered rows
    well: str                     # text fields, the regex result
    line: str                     # dividers, grid lines
    edge: str                     # field borders, plate edges
    # ---- text (each >= 4.5:1 on bg, nav_bg, surface, raised and well) ----
    text: str
    muted: str                    # secondary text, labels
    help: str                     # help and hint text
    disabled: str                 # disabled controls (exempt from the contrast rule)
    # ---- accent ----
    accent: str                   # fills, outlines, chart series
    accent_hi: str                # accent text
    accent_dim: str               # quiet fills (a checked checkbox)
    on_accent: str                # text on an accent fill
    # ---- meaning only ----
    good: str
    bad: str
    warn: str
    # ---- fonts by role ----
    fonts: dict = field(default_factory=dict)
    # ---- shapes ----
    radius: int = 8               # panels
    radius_control: int = 6       # buttons, fields
    radius_chip: int = 6
    panel: str = "card"           # PANEL_STYLES
    panel_margins: tuple[int, int, int, int] = (16, 14, 16, 14)
    nav: str = "rail"             # NAV_STYLES
    tabs: str = "segmented"       # "underline", "segmented", "engraved"
    heading: str = "sentence"     # "caps", "sentence", "engraved"
    mark: str = "circle"          # the mod rows' want/exclude mark: "circle" or "diamond"
    backdrop: str = "flat"        # "glow", "flat", "night", "pine", "stone"
    header_rule: bool = False     # a hairline under the page title
    # ---- charts ----
    series: str = ""              # bars of finished maps
    chart_gradient: bool = False  # bars fade towards their foot
    time_colors: dict = field(default_factory=dict)
    not_playing: str = ""         # the one grey of the not-playing parts (they differ by pattern)
    pattern_ink: str = ""
    # ---- in-game windows ----
    panel_fill: str = ""          # the in-game windows' background (faded by the opacity setting)
    field: str = "box"            # in-game number fields: "box" or "underline" (v0.35.0)
    label_good: str = "#4fe098"   # the Runeshape prices' confidence colours (1.0.1.50): small
    label_warn: str = "#ffdb4d"   # text over the game, so plainly green, yellow and red, the
    label_bad: str = "#ff7466"    # same in every theme; apart for colour-blind eyes, readable
                                  # on Breach's lit stone, the red apart from Yule's accent
                                  # (1.0.15.48, tests/test_runeshape_ui.py ColourTests)
    # ---- the logo (v0.40.0) ----
    logo_ink: str = ""            # the logo on a light background (a light taskbar or tray);
                                  # on dark ones it is the accent
    logo: str = ""                # the logo inside our windows ("" = the accent; 1.0.0.44)
    chart_accent: str = ""        # charts, gauges and the overlay's ring ("" = the accent;
                                  # Yule: its red fills buttons but is too dark as a line)
    nav_hover: str = ""           # a menu item under the mouse ("" = surface)
    nav_on: str = ""              # the open page's menu item ("" = a wash of the accent)
    ring_colour: str = ""         # the border of a chosen, focused or hovered control
    ring_dim_colour: str = ""     # ("" = the accent and accent_dim; Yule: gold, as red there
                                  # read as an error, the maintainer's round 2 of 2026-12-15)
    # ---- the Christmas decorations (1.0.0.44, docs/ui.md "Yule") ----
    festive: bool = False         # the decorations below are shown (Settings > Appearance
                                  # "Festive decorations"); off, the colours stay
    bulbs: tuple[str, ...] = ()   # the garland's baubles: red, teal, silver, gold
    pines: tuple[str, ...] = ()   # the garland's pine needles, back to front
    lights: str = ""              # the garland's fairy lights
    ribbons: tuple[str, ...] = () # the Session page's four present ribbons
    snow: str = ""                # snow: falling flakes, the cards' caps, the sidebar's drift
    fur: str = ""                 # the sidebar's fur trim
    tag_bg: str = ""              # the open page's menu item as a gift tag
    tag_ink: str = ""
    candy: bool = False           # candy-cane scroll bar handles (assets/candy-stripe.png)
    # ---- Breach's stone, chitin and flesh (1.0.9.5, docs/ui.md "Breach"); off ("", False or
    # 0) in the other themes, which stay exactly as they were ----
    accent_hover: str = ""        # a primary button under the mouse ("" = accent_hi)
    frame_art: str = ""           # "stone": ui/breach.py paints the in-game windows' frames
                                  # (stone, a chipped stone border, chitin at the left corners,
                                  # flesh at the top right), the cards' and the menu's stone
                                  # edge and the main window's flesh
    stone_light: str = ""         # the stone tile's lightest pixel: text on the stone is
                                  # checked against it too (text_pairs)
    voice: bool = False           # the "It That ..." lines above the plain words (ui/voice.py)
    frame_top: int = 0            # the in-game windows' top margin is at least this: room for
                                  # the stone border above the first line
    title_indent: int = 0         # the price window's title starts this far right: room for
                                  # the top left corner's chitin
    # ---- Cyberpunk (ui/cyber.py); off in the other themes ----
    cyber: bool = False           # ui/cyber.py paints the frames, cards, menu edge and bars
    second: str = ""              # its second colour: edges, maps slower than the median
    surface_alpha: float = 1.0    # the cards let this much less of the backdrop through
    kpi_inks: tuple[str, ...] = ()   # the number tiles' figures, in turn (() = the text's)

    @property
    def graphic(self) -> str:
        """The accent of lines and bars on the page (charts, gauges, the overlay's ring)."""
        return self.chart_accent or self.accent

    @property
    def hover_accent(self) -> str:
        """A primary button's fill under the mouse."""
        return self.accent_hover or self.accent_hi

    @property
    def ring(self) -> str:
        """The border of a chosen, focused or hovered control."""
        return self.ring_colour or self.accent

    @property
    def ring_dim(self) -> str:
        """The quieter border of a chosen control (a ticked chip)."""
        return self.ring_dim_colour or self.accent_dim

    def font(self, role: str) -> QFont:
        return make_font(self.fonts.get(role) or self.fonts["body"])

    def spec(self, role: str) -> FontSpec:
        return self.fonts.get(role) or self.fonts["body"]


def _fonts(ui, title, figure, mono, *, title_styles=(), figure_styles=(), figure_weight=600,
           figure_tnum=True, heading: FontSpec | None = None, title_px=24, title_weight=400,
           tab: FontSpec | None = None, nav: FontSpec | None = None, kpi_px=32,
           item_px=19) -> dict:
    """The font roles every theme fills (docs/ui.md "Font roles")."""
    fig = lambda px, w=figure_weight, styles=figure_styles: FontSpec(  # noqa: E731
        figure, px, w, styles, tnum=figure_tnum)
    return {
        "body": FontSpec(ui, 13),
        "small": FontSpec(ui, 12),
        "strong": FontSpec(ui, 13, 600),
        "label": FontSpec(ui, 12, 600),            # column heads, field labels
        "pageTitle": FontSpec(title, title_px, title_weight, title_styles),
        "heading": heading or FontSpec(ui, 13, 600),
        "tab": tab or FontSpec(ui, 13),
        "nav": nav or FontSpec(ui, 13),
        "kpi": fig(kpi_px),                        # big numbers on number tiles
        "figure": fig(13),                         # numbers in tables and lists
        "figureSmall": fig(12, 400, tuple(s.replace("SemiBold", "Regular") for s in figure_styles)),
        "figureLarge": fig(17),
        "mono": FontSpec(mono, 15),
        "brand": FontSpec(title, 15, 400, title_styles),
        # the in-game windows (v0.35.0): an item's name, the price estimate
        "itemTitle": FontSpec(title, item_px, title_weight, title_styles),
        "estimate": fig(26),
        "tileFigure": fig(21),                     # the build comparison's four tiles
    }


_UI = ("Segoe UI Variable", "Segoe UI")
_MONO = ("Cascadia Mono", "Consolas")

GOLD = Theme(
    key="gold", name="Gold", blurb="Warm dark, gold accent, open pages with hairlines.",
    bg="#12100e", nav_bg="#0d0b0a", surface="#1a1714", raised="#25201b", well="#0d0b0a",
    line="#2c2621", edge="#3a322a",
    text="#efe7d8", muted="#b8ad98", help="#a09480", disabled="#6e645a",
    accent="#d6b275", accent_hi="#ecd29e", accent_dim="#6e5536", on_accent="#1a140c",
    good="#7cc07c", bad="#e8775f", warn="#e0a04a",
    fonts=_fonts(_UI, ("Sitka", "Palatino Linotype", "Georgia"), _UI, _MONO,
                 title_styles=("Heading", "Display"), figure_weight=600, title_px=26,
                 heading=FontSpec(_UI, 11, 600, caps=True, spacing=1.4), kpi_px=34,
                 nav=FontSpec(_UI, 14)),
    radius=8, radius_control=6, radius_chip=12, panel="open", panel_margins=(0, 14, 0, 8),
    nav="sidebar", tabs="underline", heading="caps", mark="circle", backdrop="glow",
    header_rule=True,
    series="#b8955c", chart_gradient=False,
    time_colors={"maps": "#cfa553", "league": "#a46d93", "hideout": "#6aaab4",
                 "campaign": "#7f8f55"},
    not_playing="#7a736a", pattern_ink="#4a453e",
    panel_fill="#14110f", logo_ink="#8a6526",
)

BLUE = Theme(
    key="blue", name="Blue", blurb="Graphite cards, sky-blue accent, slim icon bar.",
    bg="#0f1115", nav_bg="#0a0b0e", surface="#161a20", raised="#1f242c", well="#0a0b0e",
    line="#252a33", edge="#2e343e",
    text="#e8eaed", muted="#a7afbb", help="#959eab", disabled="#5d6470",
    accent="#5aa9ff", accent_hi="#8cc4ff", accent_dim="#24476e", on_accent="#04111f",
    good="#4cc38a", bad="#f0706a", warn="#e8a84a",
    fonts=_fonts(_UI, _UI, ("Bahnschrift",) + _UI, _MONO, figure_styles=("SemiBold",),
                 figure_tnum=True, title_px=22, title_weight=600, kpi_px=34,
                 heading=FontSpec(_UI, 13, 600), item_px=18),
    radius=10, radius_control=6, radius_chip=6, panel="card", panel_margins=(16, 14, 16, 14),
    nav="rail", tabs="segmented", heading="sentence", mark="circle", backdrop="flat",
    series="#4a86c8", chart_gradient=False,
    time_colors={"maps": "#5aa9ff", "league": "#b9dbff", "hideout": "#4d7fbd",
                 "campaign": "#9aa7c7"},
    not_playing="#6b737f", pattern_ink="#3f454f",
    panel_fill="#14171c", logo_ink="#1f68c4",
)

VIOLET = Theme(
    key="violet", name="Violet", blurb="Night violet, engraved capitals, cut-corner panels.",
    bg="#0c0a10", nav_bg="#0c0a10", surface="#17121e", raised="#241d30", well="#0f0c15",
    line="#2a2234", edge="#3a2f4a",
    text="#ece6f2", muted="#b7abc6", help="#a397b4", disabled="#5f5570",
    accent="#b49cf2", accent_hi="#d7c8ff", accent_dim="#5b4a80", on_accent="#140d22",
    good="#7fd49b", bad="#f07a7a", warn="#e8b060",
    fonts=_fonts(_UI, ("Palatino Linotype", "Georgia"), ("Palatino Linotype", "Georgia"), _MONO,
                 figure_weight=400, title_px=30,
                 heading=FontSpec(("Palatino Linotype", "Georgia"), 12, 400, caps=True,
                                  spacing=2.0),
                 tab=FontSpec(("Palatino Linotype", "Georgia"), 13, 400, caps=True, spacing=1.8),
                 nav=FontSpec(("Palatino Linotype", "Georgia"), 13, 400, caps=True, spacing=1.6),
                 kpi_px=36, item_px=21),
    radius=0, radius_control=3, radius_chip=3, panel="plate", panel_margins=(20, 16, 20, 16),
    nav="topbar", tabs="engraved", heading="engraved", mark="diamond", backdrop="night",
    series="#8f74d6", chart_gradient=True,
    time_colors={"maps": "#9a80e0", "league": "#d7c8ff", "hideout": "#7a68aa",
                 "campaign": "#c98fbd"},
    not_playing="#6c6478", pattern_ink="#403a4a",
    panel_fill="#15111b", field="underline", logo_ink="#6a4cc6",
)

YULE = Theme(
    key="yule", name="Yule",
    blurb="Christmas: pine green and velvet Santa red, cream, gold and snow.",
    # pine for the content, a lighter card layer above it; the sidebar velvet red
    bg="#0c231a", nav_bg="#741a27", surface="#163628", raised="#1f4334", well="#091c15",
    line="#2a5041", edge="#3b6a57",
    text="#f7efdd", muted="#dcd3bf", help="#c4bca8", disabled="#6f8278",
    # Santa red fills buttons and selections (cream on it 5.1:1); warm gold for highlights
    # and every line or bar (`chart_accent`: no red is both readable under cream and 3:1 as a
    # line on pine)
    accent="#c4324a", accent_hi="#ecc66e", accent_dim="#5a1a26", on_accent="#fff8ea",
    chart_accent="#d9a441", nav_hover="#8a2a36", nav_on="#5a111d",
    ring_colour="#e2b85a", ring_dim_colour="#9c8045",
    # meaning colours of their own, apart from the decoration also for colour-blind eyes
    # (docs/ui.md "Yule"): sea green for good, coral for bad, amber for warnings
    good="#5fd6c4", bad="#ff9a7a", warn="#f2c14e",
    fonts=_fonts(_UI, ("Sitka", "Palatino Linotype", "Georgia"), _UI, _MONO,
                 title_styles=("Heading", "Display"), figure_weight=600, title_px=26,
                 heading=FontSpec(_UI, 11, 600, caps=True, spacing=1.4), kpi_px=34,
                 nav=FontSpec(_UI, 14)),
    radius=10, radius_control=6, radius_chip=12, panel="card", panel_margins=(8, 14, 8, 14),
    nav="sidebar", tabs="underline", heading="caps", mark="circle", backdrop="pine",
    header_rule=True,
    series="#9fb8c8", chart_gradient=False,
    time_colors={"maps": "#e2bb62", "league": "#e8899a", "hideout": "#8fc7e6",
                 "campaign": "#b9c8a0"},
    not_playing="#7d8c85", pattern_ink="#3e6252",
    panel_fill="#10271e", logo_ink="#8a1f2e", logo="#ecc66e", festive=True,
    bulbs=("#c22d3f", "#2fa3a0", "#cfd5da", "#e2b85a"),
    pines=("#143a24", "#1f5230", "#2d6a3b", "#43874c"),
    lights="#fff1c8",
    ribbons=("#e2b85a", "#2fa3a0", "#cfd5da", "#c22d3f"),
    snow="#f8f5ec", fur="#f6f1e6", tag_bg="#f4e9cf", tag_ink="#741a27", candy=True,
)

_VOICE = ("Palatino Linotype", "Georgia")
"""The "It That ..." lines (Breach): a serif apart from the plain words below them."""

BREACH = Theme(
    key="breach", name="Breach",
    blurb="Near-black stone, black chitin at two corners, dark flesh at a third.",
    # near-black grey stone; the menu darker still
    bg="#111014", nav_bg="#0d0c0f", surface="#131216", raised="#1c1a20", well="#0e0d10",
    line="#25232a", edge="#3a3640",
    text="#e9e6ee", muted="#bdb8c6", help="#a39dad", disabled="#77717f",
    # a deep, dull violet fills buttons and selections (light text on it 7.8:1), lavender
    # for highlights; a slightly lighter violet under the mouse (6.3:1)
    accent="#4c3c7a", accent_hi="#ab9cd6", accent_dim="#2a2140", on_accent="#ece8f4",
    accent_hover="#5b4891", ring_colour="#6a58a6",
    good="#7fd6a8", bad="#ff5d72", warn="#ff8f86",
    fonts={**_fonts(_UI, ("Bahnschrift SemiCondensed", "Bahnschrift", "Segoe UI"), _UI, _MONO,
                    figure_weight=500, title_px=28,
                    heading=FontSpec(("Bahnschrift SemiCondensed", "Bahnschrift"), 12, 600,
                                     caps=True, spacing=1.6),
                    kpi_px=34, item_px=21),
           "voice": FontSpec(_VOICE, 16, spacing=1.0),
           "voiceBig": FontSpec(_VOICE, 20, spacing=1.0),
           "voiceSmall": FontSpec(_VOICE, 13, spacing=0.6)},
    radius=6, radius_control=4, radius_chip=4, panel="card", panel_margins=(8, 14, 8, 14),
    nav="sidebar", tabs="underline", heading="caps", mark="circle", backdrop="stone",
    series="#8c7cc0", chart_gradient=False, chart_accent="#9a8ad2",
    time_colors={"maps": "#9a8ccc", "league": "#d0748c", "hideout": "#7f95b3",
                 "campaign": "#9aa07e"},
    not_playing="#5f5a68", pattern_ink="#2e2b34",
    panel_fill="#111014", field="underline", logo_ink="#2a2140",
    frame_art="stone", stone_light="#262528", voice=True, frame_top=13, title_indent=28,
)

_CHAKRA = ("Chakra Petch",) + _UI
CYBERPUNK = Theme(
    key="cyberpunk", name="Cyberpunk", blurb="Cyan and magenta light, cut corners, a grid behind.",
    # the colours of cyberdream.nvim (THIRD_PARTY_NOTICES.md), on a darker ground
    bg="#070a12", nav_bg="#05070d", surface="#0e1521", raised="#182434", well="#05070d",
    line="#22364c", edge="#35597a",
    text="#ffffff", muted="#b4c6dc", help="#9db1c9", disabled="#5f7186",
    accent="#5ef1ff", accent_hi="#5ef1ff", accent_dim="#17505c", on_accent="#061018",
    accent_hover="#a6f7ff",
    good="#5eff6c", bad="#ff7768", warn="#f1ff5e",
    fonts=_fonts(_CHAKRA, _CHAKRA, _CHAKRA, _MONO, figure_weight=600, title_px=26,
                 title_weight=700, heading=FontSpec(_CHAKRA, 13, 600), kpi_px=34, item_px=20)
    | {"small": FontSpec(_CHAKRA, 12, 500, spacing=-0.5)},
    radius=0, radius_control=0, radius_chip=0, panel="card", nav="rail", tabs="underline",
    series="#5ef1ff", second="#ff5ef1", cyber=True, surface_alpha=0.88,
    kpi_inks=("#5ef1ff", "#ff7af4"),
    time_colors={"maps": "#5ef1ff", "league": "#ff5ef1", "hideout": "#5ea1ff",
                 "campaign": "#bd5eff"},
    not_playing="#6f8097", pattern_ink="#33445a",
    panel_fill="#080c14", logo_ink="#00707a",
)

THEMES: dict[str, Theme] = {t.key: t for t in (GOLD, BLUE, VIOLET, YULE, BREACH, CYBERPUNK)}
DEFAULT_MAIN = "gold"     # v0.79.13: Gold for both (blue and violet before); config/settings.py too
DEFAULT_INGAME = "gold"
LEGACY = GOLD
"""A widget outside any themed window (none since v0.35.0, part 3 of the redesign) is drawn
in the gold look."""


def set_festive(on: bool) -> None:
    """Settings > Appearance "Festive decorations" (1.0.0.44): the Yule theme with or without
    its decorations; its colours stay. The app re-applies the windows' themes after it."""
    THEMES[YULE.key] = YULE if on else replace(YULE, festive=False)


def get(key: str | None, default: str = DEFAULT_MAIN) -> Theme:
    return THEMES.get(key or "", THEMES[default])


def normalise(key, default: str) -> str:
    return key if key in THEMES else default


def theme_of(widget) -> Theme:
    """The theme of the window a widget is in (a window carries `window_theme`); windows
    without one keep the legacy gold look."""
    w = widget
    while w is not None:
        # not getattr: PySide takes over ten times as long to find that a widget has none, and
        # every paint of every widget asks (1.0.17.2)
        t = w.__dict__.get("window_theme")
        if t is not None:
            return t
        w = w.parentWidget()
    return LEGACY


# ---- fonts ------------------------------------------------------------------------------

FONT_FILES = Path(__file__).with_name("assets") / "fonts"
BUNDLED = {
    "Chakra Petch": ("ChakraPetch-Regular", "ChakraPetch-Medium",
                     "ChakraPetch-SemiBold", "ChakraPetch-Bold"),
}
"""Cyberpunk's font, in the app's own folder (THIRD_PARTY_NOTICES.md): read when a theme
first asks for one, never installed on the PC."""


def width_themes(theme: Theme) -> list[Theme]:
    """The themes that share a width measured once for all of them, so that a switch moves
    nothing: every one on the system's fonts, and `theme`. One with a font of its own (BUNDLED)
    counts only while it is on: it never moves anything in the others."""
    return [t for t in THEMES.values() if t is theme or not _has_own_font(t)]


def _has_own_font(t: Theme) -> bool:
    return any(family in BUNDLED for spec in t.fonts.values() for family in spec.families)


@lru_cache(maxsize=None)
def _load_bundled(family: str) -> None:
    for name in BUNDLED.get(family, ()):
        QFontDatabase.addApplicationFont(str(FONT_FILES / f"{name}.ttf"))


@lru_cache(maxsize=None)
def _family(families: tuple[str, ...]) -> str:
    for family in families:
        _load_bundled(family)
    installed = set(QFontDatabase.families())
    return next((f for f in families if f in installed), families[-1])


@lru_cache(maxsize=None)
def _styles(family: str) -> frozenset:
    return frozenset(QFontDatabase.styles(family))


def make_font(spec: FontSpec) -> QFont:
    """A font of its own for the caller (a copy: painting a page asks for hundreds)."""
    return QFont(_made_font(spec))


@lru_cache(maxsize=None)
def _made_font(spec: FontSpec) -> QFont:
    family = _family(spec.families)
    font = QFont(family)
    font.setPixelSize(spec.px)
    style = next((s for s in spec.styles if s in _styles(family)), "")
    if style:
        font.setStyleName(style)
    else:
        font.setWeight(QFont.Weight(spec.weight))
    if spec.tnum:
        font.setFeature(QFont.Tag("tnum"), 1)
    if spec.caps:
        font.setCapitalization(QFont.Capitalization.AllUppercase)
    if spec.spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spec.spacing)
    return font


# ---- colour helpers ---------------------------------------------------------------------

def rgba(colour: str, alpha: float) -> str:
    c = QColor(colour)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {round(255 * alpha)})"


@lru_cache(maxsize=1024)
def mix(a: str, b: str, t: float) -> str:
    """a blended towards b by t (0 = a, 1 = b), as an opaque colour."""
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * t),
                  round(ca.green() + (cb.green() - ca.green()) * t),
                  round(ca.blue() + (cb.blue() - ca.blue()) * t)).name()


def _luminance(colour: str) -> float:
    c = QColor(colour)

    def channel(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(c.redF()) + 0.7152 * channel(c.greenF()) + 0.0722 * channel(c.blueF())


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two opaque colours."""
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


ROW_TINT = 0.12
"""How strongly a wanted (green) or excluded (red) row is tinted: help text on it keeps 4.5:1."""


def text_pairs(t: Theme) -> list[tuple[str, str, str, str]]:
    """(name, text colour, surface name, surface colour) for every text token on every
    surface it is drawn on: the contrast test checks each pair."""
    surfaces = {"bg": t.bg, "nav_bg": t.nav_bg, "surface": t.surface, "raised": t.raised,
                "well": t.well,
                "want row": mix(t.surface, t.good, ROW_TINT),
                "exclude row": mix(t.surface, t.bad, ROW_TINT)}
    if t.stone_light:   # Breach: text over the stone, at its lightest grain
        surfaces["stone"] = t.stone_light
        surfaces["panel_fill"] = t.panel_fill
    texts = {"text": t.text, "muted": t.muted, "help": t.help, "accent_hi": t.accent_hi,
             "good": t.good, "bad": t.bad, "warn": t.warn}
    out = [(n, c, s, sc) for n, c in texts.items() for s, sc in surfaces.items()]
    out.append(("on_accent", t.on_accent, "accent", t.accent))
    if t.accent_hover:   # a primary button under the mouse
        out.append(("on_accent", t.on_accent, "accent_hover", t.accent_hover))
    return out


def palette(t: Theme) -> QPalette:
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: t.bg, QPalette.ColorRole.WindowText: t.text,
        QPalette.ColorRole.Base: t.well, QPalette.ColorRole.AlternateBase: t.surface,
        QPalette.ColorRole.Text: t.text, QPalette.ColorRole.Button: t.raised,
        QPalette.ColorRole.ButtonText: t.text, QPalette.ColorRole.Highlight: t.accent_dim,
        QPalette.ColorRole.HighlightedText: t.text, QPalette.ColorRole.ToolTipBase: t.raised,
        QPalette.ColorRole.ToolTipText: t.text, QPalette.ColorRole.PlaceholderText: t.help,
        QPalette.ColorRole.Link: t.accent_hi, QPalette.ColorRole.Mid: t.line,
    }
    for role, colour in roles.items():
        p.setColor(role, QColor(colour))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.disabled))
    return p
