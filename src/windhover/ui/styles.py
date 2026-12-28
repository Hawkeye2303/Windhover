"""The main window's style sheet, made from a theme's tokens (ui/themes.py, docs/ui.md).

Widgets say what they are with a `role` property (and a few object names); this sheet says
how each role looks in the theme. Fonts are not set here: a style-sheet font would override
the fonts ui/kit.py gives by role (tabular digits, Bahnschrift's named styles), so only the
legacy roles of pages not redesigned yet keep their sizes.
"""
from pathlib import Path

from .themes import Theme, mix, rgba

CANDY_TILE = Path(__file__).with_name("assets") / "candy-stripe.png"
"""The Yule theme's candy-cane stripes (made by tools/festive_tiles.py; Qt picks the @2x file
on a scaled screen)."""


def handle_fill(t: Theme, plain: str) -> str:
    """A scroll bar handle's fill: `plain`, or in Yule red and cream candy-cane stripes."""
    if t.festive and t.candy and CANDY_TILE.is_file():
        return (f"background-color: #c22d3f; background-image: url({CANDY_TILE.as_posix()}); "
                "background-repeat: repeat-xy")
    return f"background: {plain}"


def main_qss(t: Theme) -> str:
    return "\n".join((_base(t), _nav(t), _panels(t), _controls(t), _tabs(t), _mods(t),
                      _legacy(t)))


def _kpi(t: Theme) -> str:
    """Cyberpunk's big numbers in their own colours, every other tile's in the second."""
    if not t.kpi_inks:
        return ""
    return (f'QLabel[fontRole="kpi"] {{ color: {t.kpi_inks[0]}; }}\n'
            f'QLabel[fontRole="kpi"][odd="true"] {{ color: {t.kpi_inks[1]}; }}')


def _base(t: Theme) -> str:
    return f"""
QWidget#mainRoot {{ background: {t.bg}; }}
QStackedWidget#pageArea {{ background: transparent; }}
QWidget {{ color: {t.text}; }}
QLabel {{ color: {t.text}; background: transparent; }}
{_kpi(t)}
QLabel[role="muted"] {{ color: {t.muted}; }}
QLabel[role="help"] {{ color: {t.help}; }}
QLabel[role="accent"] {{ color: {t.accent_hi}; }}
QLabel#voice {{ color: {t.muted}; }}
QLabel[role="good"] {{ color: {t.good}; }}
QLabel[role="bad"] {{ color: {t.bad}; }}
QLabel[role="warn"] {{ color: {t.warn}; }}
QLabel[role="fieldLabel"] {{ color: {t.help}; }}
QLabel[role="pageTitle"] {{ color: {t.accent_hi if t.header_rule else t.text}; }}
QLabel[role="link"] {{ color: {t.muted}; }}
QToolTip {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.edge}; padding: 4px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ {handle_fill(t, t.edge)}; border-radius: 4px; min-height: 24px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ {handle_fill(t, t.edge)}; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QFrame[role="hairline"] {{ border: none; max-height: 1px; min-height: 1px; background: {
    f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent}, stop:0.6 {rgba(t.accent, 0.25)}, "
    f"stop:1 transparent)" if t.header_rule else "transparent"}; }}
QFrame[role="divider"] {{ border: none; background: {t.line}; max-height: 1px; min-height: 1px; }}
QFrame[role="vdivider"] {{ border: none; background: {t.line}; max-width: 1px; min-width: 1px; }}
"""


def _nav(t: Theme) -> str:
    on_wash = t.nav_on or rgba(t.accent, 0.12)
    tag = t.festive and t.tag_bg   # the open item is a gift tag (nav.NavButton paints it)
    fur = t.festive and t.fur      # the sidebar's fur trim (nav.Sidebar paints it)
    return f"""
QFrame#nav {{ background: {t.nav_bg if t.nav != "topbar" else "transparent"};
    {"border-right: 1px solid " + t.line + ";" if t.nav == "sidebar" and not fur else ""} }}
QLabel#appName {{ color: {t.accent_hi}; }}
QPushButton[role="navItem"] {{ text-align: left; padding: 8px 12px; border: none;
    border-radius: {t.radius_control}px; color: {t.muted}; background: transparent; }}
QPushButton[role="navItem"]:hover {{ color: {t.text}; background: {t.nav_hover or t.surface}; }}
QPushButton[role="navItem"]:checked {{ color: {t.tag_ink if tag else t.accent_hi};
    background: {"transparent" if tag else on_wash}; }}
QPushButton[role="railItem"] {{ border: none; border-radius: 10px; background: transparent;
    padding: 0; }}
QPushButton[role="railItem"]:hover {{ background: {t.surface}; }}
QPushButton[role="railItem"]:checked {{ background: {rgba(t.accent, 0.14)}; }}
QPushButton[role="topItem"] {{ border: none; border-bottom: 2px solid transparent;
    border-radius: 0; color: {t.muted}; background: transparent; padding: 8px 2px 9px 2px; }}
QPushButton[role="topItem"]:hover {{ color: {t.text}; }}
QPushButton[role="topItem"]:checked {{ color: {t.accent_hi}; border-bottom: 2px solid {t.accent}; }}
QFrame#navStatus {{ background: transparent; }}
"""


def _panels(t: Theme) -> str:
    surface = rgba(t.surface, t.surface_alpha) if t.surface_alpha < 1 else t.surface
    panel = {"open": "background: transparent; border: none;",
             "card": f"background: {surface}; border: none; border-radius: {t.radius}px;",
             "plate": "background: transparent; border: none;"}[t.panel]
    card = {"open": f"background: {t.surface}; border: 1px solid {t.line}; "
                    f"border-radius: {t.radius}px;",
            "card": f"background: {surface}; border: none; border-radius: {t.radius}px;",
            "plate": "background: transparent; border: none;"}[t.panel]
    return f"""
QFrame[role="panel"] {{ {panel} }}
QFrame[role="card"] {{ {card} }}
QFrame[role="well"] {{ background: {t.well}; border: 1px solid {t.line};
    border-radius: {max(t.radius_control, t.radius - 2)}px; }}
QFrame[role="preview"] {{ background: transparent; }}
QFrame[role="sheet"] {{ {"background: transparent; border: none;" if t.panel == "plate" else
    f"background: {t.surface}; border: 1px solid {t.edge}; border-radius: {max(t.radius, 4)}px;"} }}
QFrame[role="pickRow"] {{ background: transparent; border: none;
    border-radius: {max(3, t.radius_control)}px; }}
QFrame[role="pickRow"]:hover {{ background: {t.raised}; }}
QFrame[role="pickRow"][chosen="true"] {{ background: {rgba(t.accent, 0.10)}; }}
QFrame[role="entryCard"] {{ background: {t.surface if t.panel != "card" else t.raised};
    border: 1px solid {t.line}; border-radius: {max(4, t.radius_control)}px; }}
QFrame[role="entryCard"]:hover {{ border-color: {t.edge}; }}
QFrame[role="entryCard"][chosen="true"] {{ border-color: {t.ring}; background: {rgba(t.ring, 0.08)}; }}
QFrame[role="entryCard"][linked="true"] {{ border-color: {t.accent_hi}; background: {rgba(t.accent, 0.16)}; }}
QFrame[role="entryCard"][drop="true"] {{ border: 2px dashed {t.accent_hi}; }}
QLabel[role="kindTag"] {{ color: {t.help}; border: 1px solid {t.line}; border-radius: 8px;
    padding: 0px 6px; }}
QTableView[role="runs"] {{ background: transparent; border: none; outline: none;
    selection-background-color: transparent; selection-color: {t.text}; }}
QTableView[role="runs"] QHeaderView {{ background: transparent; border: none; padding: 0; }}
QTableView[role="runs"] QHeaderView::section {{
    background: transparent; color: {t.muted}; border: none; padding: 0; }}
QTreeWidget[role="plain"] {{ background: transparent; border: 1px solid {t.line};
    border-radius: {max(3, t.radius_control)}px; outline: none; color: {t.text}; }}
QTreeWidget[role="plain"]::item {{ padding: 4px 2px; }}
QTreeWidget[role="plain"]::item:hover {{ background: {t.raised}; }}
QTreeWidget[role="plain"]::item:selected {{ background: {rgba(t.accent, 0.12)}; color: {t.text}; }}
QTreeWidget[role="plain"]::item:disabled {{ color: {t.disabled}; }}
QTreeWidget[role="plain"] QHeaderView::section {{ background: transparent; color: {t.muted};
    border: none; border-bottom: 1px solid {t.line}; padding: 4px 8px; }}
"""


def _controls(t: Theme) -> str:
    r, rc = t.radius_control, t.radius_chip
    primary_bg = (f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {mix(t.accent, '#ffffff', 0.15)}, "
                  f"stop:1 {mix(t.accent, '#000000', 0.12)})" if t.chart_gradient else t.accent)
    return f"""
QPushButton {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.edge};
    border-radius: {r}px; padding: 5px 14px; }}
QPushButton:hover {{ border-color: {t.ring}; }}
QPushButton:pressed {{ background: {rgba(t.accent, 0.12)}; }}
QPushButton:disabled {{ color: {t.disabled}; border-color: {t.line}; }}
QPushButton[role="primary"] {{ background: {primary_bg}; color: {t.on_accent};
    border: 1px solid {t.accent}; font-weight: 600; }}
QPushButton[role="primary"]:hover {{ background: {t.hover_accent}; border-color: {t.hover_accent}; }}
QPushButton[role="primary"]:pressed {{ background: {mix(t.accent, t.bg, 0.25)}; }}
QPushButton[role="primary"]:disabled {{ background: {t.raised}; border-color: {t.line};
    color: {t.disabled}; }}
QPushButton[role="quiet"] {{ background: transparent; border: 1px solid transparent; color: {t.muted};
    padding: 5px 10px; }}
QPushButton[role="quiet"]:hover {{ color: {t.text}; border-color: {t.edge}; }}
QPushButton[role="quiet"]:disabled {{ color: {t.disabled}; }}
QPushButton[role="link"] {{ background: transparent; border: none; color: {t.accent_hi};
    padding: 2px 0; text-align: left; }}
QPushButton[role="link"]:hover {{ color: {t.text}; }}
QPushButton[role="pageHeading"] {{ background: transparent; color: {t.muted};
    border: none; border-bottom: 2px solid transparent; padding: 2px 0; text-align: left; }}
QPushButton[role="pageHeading"]:hover {{ color: {t.text}; }}
QPushButton[role="pageHeading"][chosen="true"] {{ color: {t.text};
    border-bottom-color: {t.accent}; }}
QPushButton[role="pageHeading"][drop="true"] {{ color: {t.accent_hi};
    border-bottom: 2px dashed {t.accent_hi}; }}
QPushButton[role="rowAction"] {{ background: transparent; border: none; color: {t.muted};
    padding: 0 6px; }}
QPushButton[role="rowAction"]:hover {{ color: {t.accent_hi}; }}
QPushButton[role="star"] {{ background: transparent; border: none; color: {t.help}; padding: 0; }}
QPushButton[role="star"][starred="true"] {{ color: {t.accent_hi}; }}
QPushButton[role="star"]:hover {{ color: {t.text}; }}
QPushButton[role="chip"] {{ background: {"transparent" if t.panel != "card" else t.raised};
    border: 1px solid {t.edge if t.panel != "card" else t.raised}; border-radius: {rc}px;
    padding: 4px 11px; color: {t.muted}; }}
QPushButton[role="chip"]:hover {{ color: {t.text}; border-color: {t.ring_dim}; }}
QPushButton[role="chip"]:checked {{ background: {rgba(t.ring, 0.18)}; border-color: {t.ring};
    color: {t.accent_hi}; }}   /* no bolder text when on: it would be cut (measured regular) */
QPushButton[role="pill"] {{ background: {rgba(t.bad, 0.14)}; border: 1px solid {rgba(t.bad, 0.55)};
    border-radius: 10px; padding: 2px 10px; color: {t.bad}; }}
QPushButton[role="pill"]:checked {{ background: {rgba(t.good, 0.14)};
    border-color: {rgba(t.good, 0.55)}; color: {t.good}; }}
QPushButton[role="pill"]:hover {{ border-color: {t.text}; }}
QFrame[role="seg"] {{ background: {t.well}; border: 1px solid {t.line};
    border-radius: {r + 2}px; }}
QPushButton[role="segItem"] {{ background: transparent; border: 1px solid transparent;
    border-radius: {r}px; padding: 4px 12px; color: {t.muted}; }}
QPushButton[role="segItem"]:hover {{ color: {t.text}; }}
QPushButton[role="segItem"]:checked {{ background: {t.raised if t.panel == "card" else rgba(t.accent, 0.16)};
    border-color: {t.raised if t.panel == "card" else t.accent}; color: {t.text if t.panel == "card" else t.accent_hi};
    }}
QLineEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox, QKeySequenceEdit {{ background: {t.well};
    color: {t.text}; border: 1px solid {t.edge}; border-radius: {r}px; padding: 4px 7px;
    selection-background-color: {t.accent_dim}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QComboBox:focus {{
    border-color: {t.ring}; }}
QLineEdit:disabled, QSpinBox:disabled, QDateEdit:disabled {{ color: {t.disabled}; }}
{dropdown_qss(t)}
{menu_qss(t)}
QPlainTextEdit {{ background: {t.well}; color: {t.text}; border: 1px solid {t.edge};
    border-radius: {r}px; padding: 4px 6px; selection-background-color: {t.accent_dim}; }}
QPlainTextEdit:focus {{ border-color: {t.ring}; }}
QPlainTextEdit[role="regexResult"] {{ background: {t.well}; border: 1px solid {t.line};
    color: {t.accent_hi}; padding: 8px 10px; border-radius: {max(r, t.radius - 2)}px; }}
QPlainTextEdit[role="regexResult"][over="true"] {{ border-color: {t.bad}; }}
QCheckBox {{ color: {t.text}; }}
QListWidget[role="entries"] {{ background: transparent; color: {t.text}; border: none;
    outline: none; }}
QListWidget[role="entries"]::item {{ padding: 0; border: none; }}
QListWidget[role="entries"]::item:selected {{ background: transparent; }}
QProgressBar {{ background: {t.raised}; border: 1px solid {t.line}; border-radius: 4px;
    max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
QSlider:horizontal {{ min-height: 22px; }}
QSlider::groove:horizontal {{ background: {t.raised}; height: 4px; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t.accent}; width: 14px; margin: -6px 0;
    border-radius: 7px; }}
"""


ARROW_ROOM = 24
"""A drop-down's room for its chevron at the right (1.0.0.31): the text stops before it."""


def dropdown_qss(t: Theme) -> str:
    """Drop-downs (1.0.0.31, the maintainer's request of 2026-12-15): the text fields' height,
    border and rounded corners (the rule above them), room at the right for the chevron
    that ui/widgets.py's DropDown draws in the theme's colour (muted, the text's colour on
    hover, the accent with focus or open), and the open list in the theme: a list below the box (`combobox-popup: 0`, so
    the box is never covered and the row limit holds), the raised colour, rounded rows, the
    highlight on the current row and the app's scroll bars. No image files."""
    return f"""
QComboBox {{ combobox-popup: 0; padding-right: {ARROW_ROOM}px; }}
QComboBox:hover {{ border-color: {mix(t.edge, t.muted, 0.45)}; }}
QComboBox:focus, QComboBox:on {{ border-color: {t.ring}; }}
QComboBox:disabled {{ color: {t.disabled}; border-color: {t.line}; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right;
    width: {ARROW_ROOM}px; border: none; background: transparent; }}
QComboBox::down-arrow {{ image: none; width: 0; height: 0; }}
QComboBoxPrivateContainer {{ background: {t.raised}; border: none; padding: 0; }}
{list_qss(t, "QComboBox QAbstractItemView")}"""


def list_qss(t: Theme, view: str = "QListView") -> str:
    """A drop-down's open list: inside the box's window (`QComboBox QAbstractItemView`), or
    alone (a SearchDropDown's suggestions, a window of their own that the main window's
    sheet doesn't reach: `QListView`). The app's scroll bar, its handle a shade lighter."""
    handle = mix(t.edge, t.muted, 0.3)   # the app's bar, a shade lighter on the raised list
    bars = f"""
{view} QScrollBar:vertical {{ background: transparent; width: 10px; }}
{view} QScrollBar::handle:vertical {{ {handle_fill(t, handle)}; border-radius: 4px; min-height: 24px; }}
{view} QScrollBar::add-line, {view} QScrollBar::sub-line {{ height: 0; width: 0; }}
{view} QScrollBar::add-page, {view} QScrollBar::sub-page {{ background: transparent; }}
"""
    return f"""
{view} {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.edge}; outline: none;
    padding: 3px; selection-background-color: {t.accent_dim}; selection-color: {t.text}; }}
{view}::item {{ min-height: 22px; padding: 1px 8px; border: none;
    border-radius: {max(3, t.radius_control)}px; color: {t.text}; }}
{view}::item:hover {{ background: {rgba(t.accent, 0.14)}; }}
{view}::item:selected {{ background: {t.accent_dim}; color: {t.text}; }}
{view}::item:disabled {{ color: {t.disabled}; }}{bars}"""


def tabs_qss(t: Theme) -> str:
    """kit.Tabs' look, for an in-game window's own style sheet (the currency exchange)."""
    return _tabs(t)


def menu_qss(t: Theme) -> str:
    """Menus: the windows' right-click menus and, since 1.0.0.44, the tray's (the main window
    theme's look)."""
    return f"""
QMenu {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.edge}; padding: 4px 0; }}
QMenu::item {{ padding: 5px 22px 5px 16px; background: transparent; }}
QMenu::item:selected {{ background: {t.accent_dim}; color: {t.text}; }}
QMenu::item:disabled {{ color: {t.help}; }}
QMenu::separator {{ height: 1px; background: {t.line}; margin: 4px 8px; }}
"""


def _tabs(t: Theme) -> str:
    if t.tabs == "segmented":
        return f"""
QFrame[role="tabs"] {{ background: {t.well}; border: 1px solid {t.line}; border-radius: {t.radius_control + 3}px; }}
QPushButton[role="tab"] {{ background: transparent; border: none; border-radius: {t.radius_control}px;
    padding: 6px 14px; color: {t.muted}; }}
QPushButton[role="tab"]:hover {{ color: {t.text}; }}
QPushButton[role="tab"]:checked {{ background: {t.raised}; color: {t.text}; }}
"""
    if t.tabs == "underline" and t.festive:   # Yule: kit.Tabs paints a candy-cane stripe
        return f"""
QFrame[role="tabs"] {{ background: transparent; border: none; }}
QPushButton[role="tab"] {{ background: transparent; border: none; border-bottom: 6px solid transparent;
    border-radius: 0; padding: 6px 4px 4px 4px; color: {t.muted}; }}
QPushButton[role="tab"]:hover {{ color: {t.text}; }}
QPushButton[role="tab"]:checked {{ color: {t.accent_hi}; }}
"""
    if t.tabs == "underline":
        return f"""
QFrame[role="tabs"] {{ background: transparent; border: none; }}
QPushButton[role="tab"] {{ background: transparent; border: none; border-bottom: 2px solid transparent;
    border-radius: 0; padding: 6px 4px 7px 4px; color: {t.muted}; }}
QPushButton[role="tab"]:hover {{ color: {t.text}; }}
QPushButton[role="tab"]:checked {{ color: {t.accent_hi}; border-bottom: 2px solid {t.accent}; }}
"""
    return f"""
QFrame[role="tabs"] {{ background: transparent; border: none; }}
QPushButton[role="tab"] {{ background: transparent; border: none; border-radius: 0;
    padding: 6px 4px; color: {t.muted}; }}
QPushButton[role="tab"]:hover {{ color: {t.text}; }}
QPushButton[role="tab"]:checked {{ color: {t.accent_hi}; }}
"""


def _mods(t: Theme) -> str:
    want, exclude = mix(t.surface, t.good, 0.12), mix(t.surface, t.bad, 0.12)
    cell = (f"background: {t.raised}; border: 1px solid {t.raised}; border-radius: {t.radius_control}px;"
            if t.panel == "card" else
            f"background: transparent; border: none; border-bottom: 1px solid {t.edge}; border-radius: 0;")
    return f"""
QFrame#modRow {{ background: transparent; border: none; border-radius: {max(3, t.radius_control)}px; }}
QFrame#modRow:hover {{ background: {t.raised}; }}
QFrame#modRow[state="want"] {{ background: {want}; }}
QFrame#modRow[state="exclude"] {{ background: {exclude}; }}
QLabel[role="modText"] {{ color: {t.text}; }}
QLabel[role="modRange"] {{ color: {t.help}; }}
QLabel[role="modSection"] {{ color: {t.accent_hi}; }}
QLineEdit[role="cellValue"] {{ {cell} padding: 2px 6px; color: {t.text}; }}
QLineEdit[role="cellValue"]:focus {{ border-color: {t.ring}; }}
QFrame#entryRow {{ background: transparent; border: none; border-radius: {max(3, t.radius_control)}px; }}
"""


def _legacy(t: Theme) -> str:
    """Roles of the pages not redesigned yet (Runs, Build, Settings, What this tool reads,
    About): they keep their layout and take the theme's colours."""
    return f"""
QLabel[role="faint"] {{ color: {t.help}; font-size: 11px; }}
QLabel[role="sectionTitle"] {{ font-size: 11px; font-weight: 600; color: {t.muted};
    letter-spacing: 1px; }}
QLabel[role="tileLabel"] {{ color: {t.muted}; font-size: 12px; }}
QLabel[role="tileValue"] {{ color: {t.text}; }}
QLabel[role="tileValue"][alert="true"] {{ color: {t.bad}; }}
QLabel[role="tileNote"] {{ color: {t.help}; font-size: 11px; }}
QLabel[role="legendTime"] {{ color: {t.text}; }}
QLabel[role="legendHead"] {{ color: {t.muted}; font-size: 11px; font-weight: 600; letter-spacing: 1px;
    padding-top: 4px; }}
QLabel[role="badge"] {{ border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 600;
    border: 1px solid {t.edge}; color: {t.muted}; }}
QLabel[role="badge"][live="true"] {{ color: {t.text}; border-color: {t.good}; }}
QLabel[role="emptyTitle"] {{ font-size: 18px; color: {t.accent_hi}; }}
QLabel[role="unverified"] {{ color: {t.warn}; font-size: 11px; font-weight: 600; }}
QLabel[role="error"] {{ color: {t.bad}; }}
QLabel[role="ok"] {{ color: {t.good}; }}
QLabel[role="warn"] {{ color: {t.warn}; }}
QLabel[role="hint"] {{ color: {t.help}; font-size: 12px; }}
QLabel[role="formLabel"] {{ color: {t.muted}; padding-top: 5px; }}
QLabel[role="body"] {{ color: {t.text}; }}
QLabel[role="pill"] {{ border-radius: 9px; padding: 1px 9px; font-size: 11px; font-weight: 600;
    color: {t.accent_hi}; background: {rgba(t.accent, 0.10)}; border: 1px solid {t.accent_dim}; }}
QLabel[role="pill"][tone="quiet"] {{ color: {t.muted}; background: transparent; border-color: {t.edge}; }}
QListWidget {{ color: {t.text}; outline: none; background: {t.surface}; border: 1px solid {t.line};
    border-radius: 4px; }}
QListWidget::item {{ padding: 7px 8px; border-bottom: 1px solid {t.line}; }}
QListWidget::item:selected {{ background: {rgba(t.ring, 0.10)};
    border-left: 2px solid {t.ring}; }}
QListWidget::item:hover {{ background: {t.raised}; }}
QGroupBox {{ border: 1px solid {t.line}; border-radius: {max(t.radius, 4)}px; margin-top: 14px;
    padding: 12px; background: {t.surface}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {t.accent_hi}; }}
QTableWidget {{ background: {t.surface}; alternate-background-color: {mix(t.surface, t.raised, 0.5)};
    gridline-color: {t.line}; border: 1px solid {t.line}; border-radius: {max(t.radius, 4)}px;
    selection-background-color: {t.accent_dim}; }}
QHeaderView::section {{ background: {t.nav_bg}; color: {t.muted}; border: none;
    border-bottom: 1px solid {t.edge}; padding: 6px 8px; font-weight: 600; }}
QTableWidget[role="plain"] {{ border: none; background: transparent;
    alternate-background-color: {rgba(t.text, 0.025)}; }}
QTableWidget::item {{ padding: 0 8px; }}
QTableWidget::item:selected {{ background: {rgba(t.accent, 0.12)}; color: {t.text}; }}
QTableWidget[role="plain"] QHeaderView::section {{ background: transparent; color: {t.muted};
    font-size: 11px; padding: 4px 8px 8px 8px; }}
QTableCornerButton::section {{ background: transparent; border: none; }}
"""
