"""The price-check window shown over the game after the price key (Ctrl+D).

Layout ideas follow Exiled Exchange 2 (interaction only: our own code and theme):
title bar with the league, item header with chips (class, Corrupted / Not corrupted, other
flags, editable Item Level / Sockets / Quality ...), "N of M stats", stat rows (toggle,
wrapping text, tier and kind badges, min and max fields), Collapse / Expand, the Search and
Trade buttons, and the results section (step 4) with an item tooltip per result.

Focus model (decided by the maintainer, 2026-12-05, second version):
- the window opens on the hotkey WITHOUT taking focus (WindowDoesNotAcceptFocus, shown
  without activating): the game stays in front, so the hotkeys keep working and the next
  price key replaces the content while the window stays open. Clicking chips, ticks,
  buttons, Collapse, scrolling and the mouse wheel over number fields work without focus;
- it takes keyboard focus only to type: a click into a number field turns focus-taking on
  for the window and activates it (allowed: the click is this process's own input), until
  the window closes. While it has focus the game isn't in front and the hotkeys are off;
- a click outside it while it has focus (e.g. into the game) closes it: Windows then gives
  the clicked window focus by itself. The tool never focuses the game window. A click
  outside while it never had focus isn't seen (no mouse hook): ✕ or the next item;
- Esc (while it has focus) and ✕ close it, the next price check replaces its content;
- `focus_changed` tells the tracker, so time spent in it isn't counted as away.
Nothing here sends anything: the Search and Trade buttons only emit signals.
"""
import re
import statistics
from collections.abc import Callable
from html import escape

from PySide6.QtCore import (
    QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal,
)
from PySide6.QtGui import (
    QFontMetrics, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QSpacerItem, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from . import breach, ingame, kit, theme, themes, voice
from .number_field import NumberField, parse_number
from .price_view import CANT_SEARCH, NOT_RECOGNISED, Chip, PriceView, StatRow
from .fresh_show import show_fresh
from ..system import game_windows
from .outside_click import OutsideClicks
from .unique_picker import PictureBox, UniquePicker
from .item_card import FRAME_MARGINS, ItemCard, fitting_card, place_beside
from .item_view import mark_bonded
from ..pricing import money
from ..number_format import plain
from .result_view import (BUILD_CELL_EMPTY, FEW_LISTINGS, FEW_LISTINGS_BELOW, SORT_LABELS,
                          PRICE_SORT_TIP, SORTS, BuildCell, ResultRow, sort_order,
                          tooltip_view)
from .widgets import Label

WIDTH = 470
READING_TITLE = "Reading the item…"
"""1.0.6.5: the title between a press of the price key and its item (PriceWindow.show_reading)."""
SCREEN_MARGIN = 40
"""The window is at most the screen's available height less this (v0.54.1: the stat rows
grow until then, with no cap of their own; before, they scrolled past 430 px)."""
MAX_RESULTS_HEIGHT = 300
"""The result rows scroll past this (10 rows fit)."""
MIN_SCROLL_HEIGHT = 60
"""On a small screen the stat rows, then the result rows, give way down to this."""
RESULT_COLUMN_WIDTH = 86
"""Item level and Listed columns (fixed, so the columns never overlap; the price column
takes the rest, so one more such column fits)."""
RESULT_SPACING = 8
BUILD_COLUMN_WIDTH = 100
"""The build column ("DPS · EHP", v0.41.0): shown once "Compare all" has a value."""
NARROW_COLUMN_WIDTH = 52
"""Item level and Listed while the build column shows (their values are short)."""
OPEN_WIDTH = 16
"""The "↗" at a row's end (v0.46.0): always this room, shown or not, so no column moves."""
OPEN_LISTING_TIP = ("Open this listing on the trade site in your browser: a search for this "
                    "seller's item (offline sellers and every sale type included, no price). "
                    "This tool itself sends nothing.")
OPEN_LISTING = "Open on trade site"
PANEL_MARGINS = (16, 6, 12, 12)
FIELD_WIDTH = 46
"""A row's min and max fields."""
ROWS_RIGHT_MARGIN = 6
"""Room between the rows' fields and the scroll bar."""
RARITY_COLOURS = dict(ingame.RARITY, Normal=themes.LEGACY.text)
"""The rarities' colours (ui/ingame.py; Normal is the theme's text colour in a window)."""
STATUS_LABELS = {"securable": "Instant buyout", "available": "Instant buyout + in person"}
STATUS_TIPS = {
    "securable": "Only listings you can buy at once, without the seller.",
    "available": "Instant buyouts and listings from sellers who are online (whisper).",
}

BADGES_MAX = 22
"""Badges up to this many average characters of the row's font wide (about 150 px) sit in
their own column right of the mod's text (v0.38.1); wider ones follow the text."""
ROW_GAP = 2
"""Between two stat rows (v0.38.1: was 1, the maintainer asked for a little more room; ten mods
and ten results must still fit at 125 % on a 1080p screen, tests/price_fit.py)."""
EXTRA_INDENT = 18
"""A mod's further lines, under its main line (1.0.17.3)."""
TITLE_PICTURE_SIZE = QSize(36, 36)
"""The picked unique's picture beside its name in the header (1.0.1.12)."""

FRACTURED_COLOUR = ingame.FRACTURED
"""Fractured lines and the 'fractured only' toggle (the tooltip uses the same)."""


def style(t: themes.Theme) -> str:
    """The price window's style sheet at 100 % opacity: the in-game windows' shared one
    (ui/ingame.py) and the window's own few rules. Fonts come from font roles."""
    return ingame.window_style(t) + f"""
#estimatePanel {{ background: transparent; }}
#estimateBig, #big {{ color: {t.accent_hi}; }}
#columnHead {{ color: {t.muted}; }}
#mode, #sortButton {{ color: {t.text}; }}
#rowMenu {{ background: {t.raised}; border: 1px solid {t.edge};
            border-radius: {t.radius_control}px; }}
#buildCell {{ color: {t.muted}; }}
#uniqueTile {{ border: 1px solid {t.edge}; border-radius: {t.radius_chip}px;
               background: {t.raised}; }}
#uniqueTile:hover {{ border-color: {t.ring}; }}
#uniqueName {{ color: {ingame.rarity_colour("Unique", t)}; background: transparent; }}
#uniquePicture {{ color: {t.muted}; background: transparent; }}
#rangePanel {{ background: {t.raised}; border: 1px solid {t.edge};
               border-radius: {t.radius_control}px; }}
QLineEdit[invalid="true"] {{ color: {t.bad}; border-color: {t.bad}; }}
#chip[invalid="true"] {{ border-color: {t.bad}; }}
"""


def _restyle(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    for child in widget.findChildren(QLabel):
        child.style().unpolish(child)
        child.style().polish(child)


def _fmt(value: float | None) -> str:
    if value is None:
        return ""
    return plain(value)   # never in exponent form (v0.68.2)


def _t(widget: QWidget) -> themes.Theme:
    return themes.theme_of(widget)


_font = ingame.role_font
"""A font role set once for per-item widgets (ingame.role_font)."""


def _shift_held() -> bool:
    return bool(QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)


NOTHING_TO_FILTER = "Nothing to filter on this item besides its name and base."
NO_STATS_WITH_FILTERS = "No stats to filter on this item. The filters above narrow the search."
"""An item without stat rows: the second when a number filter is ticked (1.0.2.15: a Barya's
Area Level), so the note doesn't say there's nothing to filter."""


class NumberEdit(NumberField):
    """A number field: type into it, or scroll over it (Shift: ×10). Empty = no bound.
    The app's NumberField (v0.59.0): a click selects the number, no leading zeros."""

    def __init__(self, value: float | None, step: float, placeholder: str = "",
                 width: int = FIELD_WIDTH, start: float | None = None,
                 t: themes.Theme | None = None):
        super().__init__(None, optional=True, decimals=2, digits=6, step=step or 1,
                         wheel="hover", start=start, width=width)
        self.setPlaceholderText(placeholder)
        _font(self, "figure", t or themes.LEGACY)
        self.set_value(value)
        self.returnPressed.connect(self._enter)

    def _enter(self) -> None:
        """Enter ends typing: the window gives the focus up (PriceWindow.release_keyboard)."""
        window = self.window()
        if hasattr(window, "release_keyboard"):
            window.release_keyboard()

    def value(self) -> float | None:
        return parse_number(self.text())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Clicking into the field is the one thing that takes keyboard focus (to type)."""
        window = self.window()
        if self.isEnabled() and hasattr(window, "take_keyboard"):
            window.take_keyboard(self)
        super().mousePressEvent(event)

    def step_by(self, steps: int) -> None:
        """Scrolling: from the start value in an empty field, else by the step (whole
        numbers stay whole)."""
        current = self.value()
        if _shift_held():
            steps *= 10
        new = (self.start or 0) if current is None else current + steps * self.step
        new = round(new, 2) if self.step < 1 else int(round(new))
        self.set_value(new)
        self.value_changed.emit(self.value())


class ChipWidget(QFrame):
    """One header chip: click switches it ('cycle') or turns it on/off ('toggle');
    a number chip has an editable minimum (typing or scrolling turns it on). 1.0.3.1: a
    level chip (Chip.ranged) shows its range ("Item Level 78–82") with a tick box for on/off;
    a click elsewhere on it asks for its range panel (ui/range_panel.py)."""
    changed = Signal()
    range_requested = Signal(object)
    """A level chip was clicked: open its range panel (this widget)."""

    def __init__(self, chip: Chip, t: themes.Theme | None = None):
        super().__init__(objectName="chip")
        self.setProperty("breachClear", True)   # Breach's chitin and flesh keep off it
        t = t or themes.LEGACY
        self.chip = chip
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)   # compact
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 1, 6, 1)
        layout.setSpacing(4)
        self.tick = None
        if chip.ranged:   # 1.0.3.1: on/off in its own box; a click elsewhere: the panel
            self.tick = QCheckBox()
            self.tick.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.tick.setChecked(chip.enabled)
            self.tick.setToolTip("On: this range is searched. Off: any.")
            self.tick.toggled.connect(self._ticked)
            layout.addWidget(self.tick)
        self.label = Label()
        _font(self.label, "small", t)
        layout.addWidget(self.label)
        self.edit = None
        if chip.value is not None and not chip.ranged:
            self.edit = NumberEdit(chip.value, chip.step, width=26, t=t)
            self.edit.value_changed.connect(self._edited)
            layout.addWidget(self.edit)
        if chip.mode != "static":
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(chip.tooltip)
        self.refresh()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.chip.mode == "static":
            return super().mousePressEvent(event)
        if self.chip.ranged:
            self.range_requested.emit(self)
            return
        if self.chip.mode == "cycle":
            self.chip.choice = (self.chip.choice + 1) % len(self.chip.options)
        else:
            self.chip.enabled = not self.chip.enabled
        self.refresh()
        self.changed.emit()

    def _edited(self, value) -> None:
        self.chip.value = value
        self.chip.enabled = value is not None
        self.refresh()
        self.changed.emit()

    def _ticked(self, on: bool) -> None:
        if on != self.chip.enabled:
            self.chip.enabled = on
            self.refresh()
            self.changed.emit()

    def refresh(self) -> None:
        self.label.setText(self.chip.text)
        state = ("static" if self.chip.mode == "static"
                 else "off" if self.chip.is_any
                 else "on" if self.chip.mode == "cycle" or self.chip.enabled else "off")
        self.setProperty("state", state)
        self.setProperty("invalid", bool(self.chip.enabled and self.chip.range_invalid))
        # a corrupted item's "Corrupted" (Breach shows it in its crimson: ingame.window_style)
        self.setProperty("corrupted", self.chip.key == "flag:corrupted"
                         and self.chip.choice == 0 and not self.chip.is_any)
        if self.tick is not None and self.tick.isChecked() != self.chip.enabled:
            self.tick.blockSignals(True)
            self.tick.setChecked(self.chip.enabled)
            self.tick.blockSignals(False)
        _restyle(self)


class _InlineToggle:
    """The 'fractured only' switch drawn as a link-pill inside the row's text."""

    def __init__(self, checked: bool, on_toggled: Callable[[bool], None]):
        self._checked = bool(checked)
        self._on_toggled = on_toggled

    def isChecked(self) -> bool:
        return self._checked

    def click(self) -> None:
        self._checked = not self._checked
        self._on_toggled(self._checked)


class RowWidget(QWidget):
    """One stat row: toggle, wrapping text, its tier/kind badges, min and max.

    v0.38.1 (the maintainer's report after the first in-game test): the toggle, the text's first
    line, the badges and the number fields share one line centre (`_align`); the badges sit in
    their own column right of the text, on the mod's first line, using the free space there
    (before, they followed the text and wrapped onto a line of their own); a set of badges
    wider than BADGES_MAX stays in the text's flow."""
    changed = Signal()
    match_requested = Signal(object)
    """'no match known · match…' or '✎ matched by you · change' was clicked, or the row was
    right-clicked to choose another stat (this widget)."""

    def __init__(self, row: StatRow, t: themes.Theme | None = None):
        super().__init__()
        self.row = row
        self.t = t or themes.LEGACY
        """The window's theme: its badges and links are drawn in its colours (the row is
        built before it is placed in the window, so it is told, not looked up)."""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._tops: list[tuple[QSpacerItem, QVBoxLayout, QWidget]] = []
        """(spacer, column, widget): the toggle and fields, pushed down to the line centre."""
        self._aligning = False
        self.grouped = bool(row.extra_of)
        """1.0.17.3: under its mod's main line: indented, without the tier (`set_grouped`)."""
        self.box = QCheckBox()
        self.box.setChecked(row.enabled)
        self.box.setEnabled(row.searchable)
        self.box.toggled.connect(self._toggled)
        self.text = Label(objectName="rowText")
        _font(self.text, "body", self.t)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setWordWrap(True)
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tips = []
        if row.value_text and row.value_text != _fmt(row.value):
            tips.append(f"Rolled {row.value_text}")
        if row.count_group and row.family:
            tips.append("The trade site has separate entries for one (“an additional …”) and "
                        "for more (“# additional …”), and an item can be under either. The "
                        "search finds items with any of these, each with this row's min/max:")
            tips += [f"  • “{t}”" for t in dict.fromkeys(row.stat_texts)]
        elif row.count_group and row.unverified:
            tips.append("The trade site has several similar entries for this line. The search "
                        "finds items with any of these, each with this row's min/max:")
            tips += [f"  • “{t}”" for t in dict.fromkeys(row.stat_texts)]
            tips.append("So a few results may have a slightly different line.")
        elif row.stat_text and row.rule == "evidence":
            tips.append(f"Trade site: “{row.stat_text}” (the stat saved trade listings "
                        "showed for this line)")
        elif row.stat_text and row.rule not in ("", "exact", "manual"):
            tips.append(f"Trade site: “{row.stat_text}” (matched by the rule: {row.rule})")
        if row.unverified and not row.count_group:
            tips.append("Unverified: this rule hasn't been checked on the trade site yet.")
        if row.proven:
            tips.append(f"Confirmed by {row.proven} saved trade listing"
                        f"{'s' if row.proven != 1 else ''} with this stat.")
        # 1.0.8.7 (the user's request): a row whose stat has its number in its own text (the
        # affinities, "Allocates …") has no hover tip; until then "The trade site writes this
        # number into its text: searched without a value." and the right-click hint below
        text_stat = bool(row.stat_id) and row.value is None
        if row.manual:
            tips.append(f"Trade site: “{row.stat_text}” (matched by you; click "
                        "“change” to pick another stat or remove it)")
        elif row.can_match_by_hand:
            tips.append("No rule matches this line to a trade stat. Click “match…” to "
                        "pick one from the downloaded trade stats (saved for this line).")
        elif row.not_on_site:
            tips.append("A saved trade listing shows this line without a stat: the trade "
                        "site doesn't search it.")
        elif row.note == CANT_SEARCH:
            tips.append("The trade site has no stat for this line, so it can't be searched.")
        elif row.fixed_unique:
            tips.append("The trade site has no stat for this line, so it can't be searched. "
                        "It comes with this unique: the search by its name already covers it.")
        if row.extra_of:   # 1.0.17.3
            tips.append("Belongs to the line above: one modifier with several lines. The trade "
                        "site searches each line by itself.")
        if row.extra_fixed and row.searchable:
            tips.append("Every item with this modifier has this line, so it starts unticked.")
        if row.made_of:   # 1.0.15.30: a total that counts an attribute
            tips.append(row.made_of)
        if row.fixed_value and row.searchable:   # fix/unknown-stat
            tips.append("Every copy of this unique has this line with this value: its name "
                        "already finds it, so it starts unticked. Tick it to search for it "
                        "anyway.")
        if row.can_choose_stat and row.searchable and not row.manual and not text_stat:
            tips.append("Right-click: choose another trade stat for this line.")
        # the label defers right-clicks to the row (no menu of its own)
        self.text.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.fractured_only = None
        self._on_link = False
        switch = bool(row.fractured_id and not row.fractured_always)
        if row.fractured_always:   # 1.0.12.5
            tips.append("This mod only exists as a fractured one: it is searched as that.")
        if switch:   # search only fractured lines of this stat (off by default):
            # an inline pill after the badges, so it wraps with the text instead of
            # taking a column of its own
            self.fractured_only = _InlineToggle(row.fractured_only, self._fractured_toggled)
            tips.append("“Fractured Only”: search this stat only as a fractured mod")
        if switch or row.can_match_by_hand:
            self.text.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
            self.text.linkActivated.connect(self._link)
            self.text.linkHovered.connect(lambda href: setattr(self, "_on_link", bool(href)))
        self.badges = Label(objectName="rowBadges")   # tier and kind, right of the text
        _font(self.badges, "body", self.t)
        self.badges.setTextFormat(Qt.TextFormat.RichText)
        self.badges.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.badges.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.text.setText(self._html())
        if tips:
            self.text.setToolTip("\n".join(tips))
            self.badges.setToolTip("\n".join(tips))
        self._add_top(layout, self.box)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.badges, 0, Qt.AlignmentFlag.AlignTop)
        self.min = NumberEdit(row.min, row.step, "min", start=row.value, t=self.t)
        self.max = NumberEdit(row.max, row.step, "max", start=row.value, t=self.t)
        for edit, attr in ((self.min, "min"), (self.max, "max")):
            edit.value_changed.connect(lambda v, a=attr: self._bound(a, v))
            edit.setEnabled(row.searchable)
            self._add_top(layout, edit)
            edit.setVisible(row.value is not None)   # only once parented: a parentless
            # widget made visible is its own top-level window (the "flashing windows")
        if row.value is None:   # keep the columns aligned
            layout.addSpacing(2 * FIELD_WIDTH + 6)
        self.badges.setVisible(bool(self.badges.text()))
        layout.setContentsMargins(EXTRA_INDENT if self.grouped else 0, 0, 0, 0)
        self._align()
        self.refresh()

    def set_grouped(self, on: bool) -> None:
        """Under its main line or, while that is collapsed away, a row like any other, with
        the tier its mod has."""
        on = on and bool(self.row.extra_of)
        if on != self.grouped:
            self.grouped = on
            self.layout().setContentsMargins(EXTRA_INDENT if on else 0, 0, 0, 0)
            self.text.setText(self._html())
            self.badges.setVisible(bool(self.badges.text()))

    def _add_top(self, layout: QHBoxLayout, widget: QWidget) -> None:
        """The widget in a column of its own, under a spacer `_align` sets."""
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        column.addItem(spacer)
        column.addWidget(widget)
        column.addStretch(1)
        layout.addLayout(column)
        self._tops.append((spacer, column, widget))

    def _align(self) -> None:
        """One line centre for the toggle, the text's first line, the badges and the
        fields: each is pushed down by half the difference to the tallest of them. Again
        whenever fonts or the style change (a theme's style sheet sets the fields' font
        only when it polishes them)."""
        if self._aligning:
            return
        self._aligning = True
        try:
            line = QFontMetrics(self.text.font()).height()
            heights = [w.sizeHint().height() for _, _, w in self._tops]
            centre = max([line, *heights]) / 2
            top = round(centre - line / 2)
            for label in (self.text, self.badges):
                m = label.contentsMargins()
                if m.top() != top:
                    label.setContentsMargins(m.left(), top, m.right(), m.bottom())
            for (spacer, column, widget), height in zip(self._tops, heights):
                push = round(centre - height / 2)
                if spacer.sizeHint().height() != push:
                    spacer.changeSize(0, push, QSizePolicy.Policy.Minimum,
                                      QSizePolicy.Policy.Fixed)
                    column.invalidate()
        finally:
            self._aligning = False

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.StyleChange,
                            QEvent.Type.FontChange, QEvent.Type.Show) and self._tops:
            self._align()
        return super().event(event)

    def _html(self) -> str:
        """The mod text (and its links); the badges go into their own label right of it
        (v0.38.1), unless they are wider than BADGES_MAX of the row: then they follow the
        text as one unit joined by non-breaking spaces, on its last line when they fit
        there (decided by the maintainer 2026-12-05)."""
        row = self.row
        t = self.t
        badges = [] if self.grouped else [ingame.tier_badge(tier, t) for tier in row.tiers]
        badges += [ingame.kind_badge(k, t.muted, t) for k in row.kinds]
        parts = [escape(row.text).replace("\n", "<br>")]
        if row.refused:   # fix/unknown-stat: the site refused its stat just now
            parts = [f"<span style='background-color:{themes.mix(t.panel_fill, t.warn, 0.22)}'>"
                     f"{parts[0]}</span>",
                     f"<span style='color:{t.warn}; font-size:12px'>"
                     f"not accepted by the trade site just now</span>"]
        joined = "&nbsp;".join(badges)
        self.badges.setText(joined)   # measured as the label draws it
        limit = QFontMetrics(self.badges.font()).averageCharWidth() * BADGES_MAX
        beside = bool(badges) and self.badges.sizeHint().width() <= limit
        if not beside:
            self.badges.setText("")
        if badges and not beside:
            parts.append(joined)
        if self.fractured_only is not None:   # may wrap on its own, after the badges
            on = self.fractured_only.isChecked()
            parts.append(
                f"<a href='fractured-only' style='text-decoration:none; font-size:11px; "
                f"color:{FRACTURED_COLOUR if on else t.muted}; background-color:"
                f"{themes.mix(t.panel_fill, FRACTURED_COLOUR, 0.18 if on else 0.06)};'>"
                f"&nbsp;{'✓&nbsp;' if on else ''}Fractured&nbsp;Only&nbsp;</a>")
        if row.can_match_by_hand:   # 'no match known' / 'matched by you': a link
            note = escape(row.note).replace(" ", "&nbsp;")   # wraps as one unit
            label = (f"✎&nbsp;{note}&nbsp;·&nbsp;change" if row.manual
                     else f"{note}&nbsp;·&nbsp;match…")
            parts.append(f"<a href='match' style='text-decoration:none; font-size:12px; "
                         f"color:{t.accent_hi if row.manual else t.muted};'>"
                         f"{label}</a>")
        elif row.note:
            parts.append(f"<span style='color:{t.help}; font-size:12px'>"
                         f"{escape(row.note)}</span>")
        html = " ".join(parts)
        if row.searched_as:   # 1.0.6.7: an opposite word's line, in the site's wording
            html += (f"<br><span style='color:{t.muted}; font-size:12px'>"
                     f"searched as: {escape(row.searched_as)}</span>")
        return html

    def _link(self, href: str) -> None:
        if href == "fractured-only" and self.fractured_only is not None:
            self.fractured_only.click()
        elif href == "match":
            self.match_requested.emit(self)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._on_link:
            return   # the 'fractured only' pill: the label handles it, the row stays as is
        if event.button() == Qt.MouseButton.LeftButton and self.row.searchable:
            self.box.toggle()   # clicking the text toggles the row too
        else:
            super().mousePressEvent(event)

    def contextMenuEvent(self, event) -> None:
        """Right-click: the inline stat search under the row ("Choose another stat"); no
        popup menu (a popup would count as a click outside the window and could take focus
        from the game)."""
        event.accept()
        if self.row.can_choose_stat:
            self.match_requested.emit(self)

    def _toggled(self, on: bool) -> None:
        self.row.enabled = on
        self.refresh()
        self.changed.emit()

    def _fractured_toggled(self, on: bool) -> None:
        self.row.fractured_only = on
        self.text.setText(self._html())
        if on and not self.row.enabled:
            self.box.setChecked(True)   # "fractured only" means "search this" (emits changed)
        else:
            self.changed.emit()

    def _bound(self, attr: str, value) -> None:
        setattr(self.row, attr, value)
        self.row.typed.add(attr)   # the Runes switch leaves it alone (1.0.15.32)
        if not self.row.enabled and self.row.searchable:
            self.box.setChecked(True)   # typing a bound means "search this" (emits changed)
        else:
            self.changed.emit()

    def refresh(self) -> None:
        self.text.setProperty("off", "false" if self.row.enabled else "true")
        _restyle(self.text)

    def retheme(self, t: themes.Theme) -> None:
        """The window's theme changed: the badges and links are drawn in its colours, and
        the line centre follows the new fonts."""
        self.t = t
        self.text.setText(self._html())
        self.badges.setVisible(bool(self.badges.text()))
        self._align()


RUNES_TIP = ("On: Defences, damage and pseudo totals count what this item's runes and other "
             "augments give.\n"
             "Off, for this item only: they are left out, so the search also finds items "
             "without them: you can add your own.")


PICKER_SUGGESTIONS = 8


class StatSearchField(QLineEdit):
    """The manual-match search: a click lets the window take the keyboard (like a number
    field); typing narrows the suggestions; Up/Down move, Enter picks, Esc closes."""

    def __init__(self, picker: "StatPicker"):
        super().__init__()
        self.picker = picker
        self.setPlaceholderText("type words of the trade stat…")
        self.textEdited.connect(picker.search)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        window = self.window()
        if hasattr(window, "take_keyboard"):
            window.take_keyboard(self)
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.picker.pick_current()
        elif key == Qt.Key.Key_Down:
            self.picker.move(1)
        elif key == Qt.Key.Key_Up:
            self.picker.move(-1)
        elif key == Qt.Key.Key_Escape:
            self.picker.cancel()
        else:
            super().keyPressEvent(event)


class SuggestionRow(Label):
    """One trade stat in the picker; a click picks it."""

    def __init__(self, suggestion, on_pick: Callable):
        super().__init__(suggestion.text.replace("\n", " "), objectName="suggestion")
        self.suggestion = suggestion
        self.on_pick = on_pick
        self.setWordWrap(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(suggestion.id)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_pick(self.suggestion)
        event.accept()


class StatPicker(QFrame):
    """Inline under a 'no match known' row (no popup window: a popup would count as a click
    outside): search the downloaded trade stats, most similar first, and pick one. When the
    line has several numbers, or the stat's text has another count of them, the user says
    which number is the value (or none) before it is used. Sends nothing."""
    chosen = Signal(object, str, object)
    """(StatRow, stat id, value slots: None = all, () = none, (i,) = the i-th number)."""
    removed = Signal(object)
    closed = Signal()

    def __init__(self, row: StatRow, search: Callable):
        from ..pricing.manual_matches import default_slots, needs_value_choice
        super().__init__(objectName="statPicker")
        self.row = row
        self.search_fn = search
        self._default_slots = default_slots
        self._needs_choice = needs_value_choice
        self.rows: list[SuggestionRow] = []
        self.index = 0
        self.picked = None
        self.slots = None
        col = QVBoxLayout(self)
        col.setContentsMargins(8, 6, 8, 6)
        col.setSpacing(3)
        head = QHBoxLayout()
        if row.manual:
            title = f"Your match: “{row.stat_text}”"
        elif row.searchable and row.stat_text:   # right-click on an automatically matched row
            now = (" or ".join(f"“{t}”" for t in dict.fromkeys(row.stat_texts)) if row.count_group
                   else f"“{row.stat_text}”")
            title = (f"Choose another stat for this line (saved for every roll of it; your "
                     f"choice wins over the automatic match). Now: {now}")
        else:
            title = "Match this line to a trade stat (saved for every roll of it)"
        self.title = Label(title, objectName="faint", wordWrap=True)
        head.addWidget(self.title, 1)
        close = QPushButton("✕")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setToolTip("Close without changing anything")
        close.clicked.connect(self.cancel)
        head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(head)
        self.field = StatSearchField(self)
        col.addWidget(self.field)
        self.list_box = QWidget(objectName="body")
        self.list_layout = QVBoxLayout(self.list_box)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(0)
        col.addWidget(self.list_box)
        self.message = Label(objectName="faint", wordWrap=True)
        self.message.hide()
        col.addWidget(self.message)
        self.values_box = QWidget(objectName="body")
        self.values_layout = QHBoxLayout(self.values_box)
        self.values_layout.setContentsMargins(0, 2, 0, 0)
        self.values_layout.setSpacing(4)
        self.values_box.hide()
        col.addWidget(self.values_box)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.remove_button = QPushButton("Remove my match", objectName="small")
        self.remove_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.remove_button.setVisible(row.manual)
        self.remove_button.clicked.connect(lambda: self.removed.emit(self.row))
        buttons.addWidget(self.remove_button)
        self.use_button = QPushButton("Use this", objectName="small")
        self.use_button.setProperty("role", "secondary")
        self.use_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.use_button.hide()
        self.use_button.clicked.connect(self._use)
        buttons.addWidget(self.use_button)
        col.addLayout(buttons)
        self.search("")

    def search(self, text: str) -> None:
        for r in self.rows:
            r.hide()
            r.deleteLater()
        self.rows = []
        found = self.search_fn(self.row, text) if self.search_fn else []
        for suggestion in found[:PICKER_SUGGESTIONS]:
            r = SuggestionRow(suggestion, self.pick)
            r.setParent(self.list_box)
            self.list_layout.addWidget(r)
            r.show()
            self.rows.append(r)
        self.index = 0
        self._mark()
        words = text.strip()
        has_stats = bool(self.row.stat_id or self.row.note)   # built with a stat list
        self.message.setText(
            "" if found else f"No trade stat that fits this line contains “{words}”."
            if words else "No trade stat fits this line (the same count of numbers and "
            "similar words)." if has_stats else "No trade stats downloaded.")
        self.message.setVisible(bool(self.message.text()))
        self._resized()

    def move(self, step: int) -> None:
        if self.rows:
            self.index = (self.index + step) % len(self.rows)
            self._mark()

    def _mark(self) -> None:
        for i, r in enumerate(self.rows):
            r.setProperty("current", "true" if i == self.index else "false")
            _restyle(r)

    def pick_current(self) -> None:
        if self.values_box.isVisible():
            self._use()
        elif self.rows:
            self.pick(self.rows[self.index].suggestion)

    def pick(self, suggestion) -> None:
        """A stat was picked: used at once, unless the value needs choosing first."""
        self.picked = suggestion
        line_numbers = len(self.row.values)
        self.slots = self._default_slots(line_numbers, suggestion.numbers)
        if not self._needs_choice(line_numbers, suggestion.numbers):
            self._use()
            return
        self.title.setText(f"“{suggestion.text}”: which number of the line is its value?")
        while self.values_layout.count():
            item = self.values_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.values_layout.addWidget(Label("Value:", objectName="faint"))
        options: list[tuple[str, tuple[int, ...] | None]] = [
            (_fmt(v), (i,)) for i, v in enumerate(self.row.values)]
        if line_numbers >= 2 and suggestion.numbers == line_numbers:
            options.append(("all (average)", None))
        options.append(("none", ()))
        self.value_buttons = []
        for label, slots in options:
            b = QPushButton(label, objectName="valueChoice")
            b.setCheckable(True)
            b.setChecked(slots == self.slots)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip("Searched without a value (only that the stat is there)"
                         if slots == () else "The search's min/max apply to this number")
            b.clicked.connect(lambda _c=False, s=slots: self._choose(s))
            self.values_layout.addWidget(b)
            self.value_buttons.append((b, slots))
        self.values_layout.addStretch()
        self.values_box.show()
        self.use_button.show()
        self._resized()

    def _choose(self, slots) -> None:
        self.slots = slots
        for b, s in self.value_buttons:
            b.setChecked(s == slots)

    def _use(self) -> None:
        if self.picked is not None:
            self.chosen.emit(self.row, self.picked.id, self.slots)

    def cancel(self) -> None:
        self.closed.emit()

    def _resized(self) -> None:
        window = self.window()
        if hasattr(window, "_fit") and window.isVisible():
            window._fit()


TIP_MARGINS = FRAME_MARGINS


def tooltip_style(t: themes.Theme, opacity: float) -> str:
    """The item tooltip's style sheet: its labels' colours and, below 90 %, their backing."""
    return (f"QLabel {{ color: {t.text}; }}\n"
            f"#tipRule {{ background: {t.line}; }}\n"
            + ingame.backing_style(t, opacity))


class ItemTooltip(QWidget):
    """The fetched item of one result, as the app's one item tooltip (ui/item_card.py
    `ItemCard`, v0.36.0) in the window's panel style with its edge in the item's rarity
    colour, beside the hovered row; under it what the listing asks. Pictures (the item's and
    its socketed runes') are loaded through `icon_source(url, tooltip)` (the app: disk cache,
    or one download for this hover); the app answers with set_icon()."""

    def __init__(self, theme_key: str | None = None):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.window_theme = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.icon_source: Callable[[str, "ItemTooltip"], None] | None = None
        self.bonded_source: Callable[[], bool | None] | None = None
        """Whether the chosen build can use Bonded lines (the app; None = not known)."""
        self.view = None
        self.opacity = 1.0
        """Background opacity, the price window's slider (applies from the next hover)."""
        self._styled: tuple | None = None
        self._edge = ""
        self._wanted: set[str] = set()
        self._anchor: QWidget | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.frame = QFrame(objectName="tip")
        self.frame.setStyleSheet("#tip { background: transparent; border: none; }")
        frame_col = QVBoxLayout(self.frame)   # kept; only the content widget is replaced
        frame_col.setContentsMargins(*TIP_MARGINS)
        frame_col.setSpacing(0)
        self.content: ItemCard | None = None
        outer.addWidget(self.frame)

    def set_theme(self, key: str) -> None:
        self.window_theme = themes.get(key, themes.DEFAULT_INGAME)
        self.hide()   # the next hover draws it in the new theme

    @property
    def icon(self):
        """The picture box of the item shown (None when it has no picture link)."""
        return self.content.picture if self.content is not None else None

    # ---- content ----

    def show_item(self, item: dict, anchor: QWidget) -> None:
        t = self.window_theme
        view = self.view = tooltip_view(item)
        if self.bonded_source is not None:
            mark_bonded(view, self.bonded_source())
        self._anchor = anchor
        colour = ingame.rarity_colour(view.rarity, t)
        self._edge = theme.solid_over(colour, 0.55, t.panel_fill)   # framed in the rarity
        if self._styled != (t.key, self.opacity):
            self._styled = (t.key, self.opacity)
            self.setStyleSheet(tooltip_style(t, self.opacity))
        if self.content is not None:   # drop the previous item (swapping the frame's
            self.content.hide()        # layout instead left the new one uninstalled)
            self.frame.layout().removeWidget(self.content)
            self.content.deleteLater()
        self.content = fitting_card(view, t, self.frame, footer=self._footer(anchor),
                                    max_height=self._room(anchor))
        self.frame.layout().addWidget(self.content)
        self.content.show()   # visible now, not on the next event pass, so it is measured
        self._wanted = set(self.content.links())
        self._fit_and_place()
        show_fresh(self)   # 1.0.6.5: never the previous item's picture for a frame
        self._fit_and_place()   # wrapped rich text measures exactly only once shown;
        # corrected before anything is painted
        if self.icon_source is not None:
            # the item's picture first, then each socketed rune's (each may answer at once
            # from the cache, or later)
            for url in self.content.links():
                if url in self._wanted:
                    self.icon_source(url, self)

    @staticmethod
    def _footer(anchor: QWidget) -> str:
        """Under a row of results: what the listing asks and how long ago it was listed."""
        row = getattr(anchor, "row", None)
        if not isinstance(row, ResultRow):
            return ""
        text = f"Listed for {row.price}"
        if row.age:
            text += " · just now" if row.age == "now" else f" · {row.age} ago"
        if row.with_rune:
            text += f"\nOnly with its rune, so not in the estimate:\n{row.with_rune}"
        if row.other_enchant:
            text += f"\nAnother enchant, so not in the estimate:\n{row.other_enchant}"
        return text

    # ---- pictures ----

    def wants(self, url: str) -> bool:
        """Still showing the item with this picture or socketed rune (a download finishing
        late for another item is dropped)."""
        return self.isVisible() and bool(url) and url in self._wanted

    def set_icon(self, url: str, data: bytes | None) -> None:
        if not url or url not in self._wanted or self.content is None:
            return
        pixmap = QPixmap()
        loaded = bool(data) and pixmap.loadFromData(data, "PNG")
        self.content.set_pixmap(url, pixmap if loaded else None)

    # ---- size, place and paint ----

    # No LayoutRequest handler (v0.44.2): measuring invalidates the layouts, which queues
    # the next LayoutRequest, so measuring on it never stopped (about 1,500 a second while
    # a tooltip was shown). The card has its width from the start (fitting_card), and the
    # size is measured when the content changes: show_item, before and after showing.

    def showEvent(self, event) -> None:   # noqa: N802
        ingame.refresh_backing(self, self.opacity)
        super().showEvent(event)

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self.frame.geometry()), self.window_theme, self.opacity,
                           edge=self._edge or None)
        p.end()

    def _fit_and_place(self) -> None:
        self.resize(self._measure())
        if self._anchor is not None:
            self.move(self._place(self._anchor))

    def _measure(self) -> QSize:
        """The size the content needs: wrapped lines at the card's width (adjustSize before
        the first show measured the wrapped labels too short)."""
        self.ensurePolished()   # the labels' style (fonts, italics, borders) first
        for child in self.frame.findChildren(QWidget):
            if child.layout() is not None:
                child.layout().invalidate()
                child.updateGeometry()
        layout = self.frame.layout()
        layout.invalidate()
        self.frame.updateGeometry()   # the outer layout caches the previous item's height
        self.layout().invalidate()
        width = layout.sizeHint().width()
        height = (layout.totalHeightForWidth(width) if layout.hasHeightForWidth()
                  else layout.totalSizeHint().height())
        return QSize(width, height)

    @staticmethod
    def _screen_area(anchor: QWidget) -> QRect | None:
        window = anchor.window()
        row_top = anchor.mapToGlobal(QPoint(0, 0))
        screen = (QGuiApplication.screenAt(row_top + QPoint(anchor.width() // 2, 0))
                  or window.screen() or QGuiApplication.primaryScreen())
        return screen.availableGeometry() if screen is not None else None

    @staticmethod
    def _room(anchor: QWidget) -> int:
        """The card's height at most: the row's screen, less the frame (v0.44.0)."""
        area = ItemTooltip._screen_area(anchor)
        return (area.height() if area is not None else 10_000) - TIP_MARGINS[1]             - TIP_MARGINS[3]

    def _place(self, anchor: QWidget) -> QPoint:
        """Beside the price window at the hovered row's height, on the side (left or
        right) with more room, so it never covers the row; always fully on the row's
        screen (item_card.place_beside, the Build page's rule too)."""
        window = anchor.window().frameGeometry()
        row_top = anchor.mapToGlobal(QPoint(0, 0))
        area = self._screen_area(anchor)
        if area is None:
            return QPoint(window.x() - self.width() - 6, row_top.y() - 8)
        beside = QRect(window.left(), row_top.y(), window.width(), anchor.height())
        return place_beside(beside, self.size(), area, gap=6)


class ResultRowWidget(QFrame):
    """One listing: its price (converted, the asking price beside it), item level and age."""

    def __init__(self, row: ResultRow, tooltip: ItemTooltip, parent: QWidget | None = None,
                 on_menu: Callable | None = None, on_cell: Callable | None = None,
                 on_open: Callable | None = None):
        super().__init__(parent, objectName="resultRow")
        self.row, self.tooltip = row, tooltip
        self.setProperty("withRune", row.left_out)   # dimmed (1.0.15.36, ingame.py)
        self._on_menu = on_menu
        """(this row, the global position) on a right-click; None = no menu."""
        self._on_open = on_open
        """(the Listing) on a click on "↗": the app opens it on the trade site."""
        self.build_cell: BuildCell | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(RESULT_SPACING)
        self.labels = []
        for width, align in ((None, Qt.AlignmentFlag.AlignLeft),
                             (RESULT_COLUMN_WIDTH, Qt.AlignmentFlag.AlignRight),
                             (RESULT_COLUMN_WIDTH, Qt.AlignmentFlag.AlignRight)):
            label = Label(alignment=align | Qt.AlignmentFlag.AlignVCenter)
            label.setTextFormat(Qt.TextFormat.RichText)
            _font(label, "figure", _t(self))
            if width is None:   # the price takes the rest; a very long one is clipped
                label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                layout.addWidget(label, 1)
            else:
                label.setFixedWidth(width)
                layout.addWidget(label)
            self.labels.append(label)
        # "Compare all": the change in DPS and EHP for the best slot; a click opens the
        # full comparison (hidden until the build column shows)
        self.cell = BuildCellLabel(lambda: on_cell(self.row.listing) if on_cell else None)
        _font(self.cell, "figure", _t(self))
        self.cell.setFixedWidth(BUILD_COLUMN_WIDTH)
        layout.addWidget(self.cell)
        self.cell.hide()
        # "↗": this listing on the trade site (only with its seller known); its room is kept
        # when hidden, so the columns line up in every row and under their heads
        self.open_button = QPushButton("↗", objectName="openListing")
        self.open_button.setProperty("role", "link")
        self.open_button.setFixedWidth(OPEN_WIDTH)
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_button.setToolTip(OPEN_LISTING_TIP)
        self.open_button.setAccessibleName(OPEN_LISTING)
        policy = self.open_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.open_button.setSizePolicy(policy)
        self.open_button.clicked.connect(self._open)
        layout.addWidget(self.open_button)
        self.open_button.setVisible(self.can_open)
        self.retheme()

    @property
    def can_open(self) -> bool:
        return self._on_open is not None and bool(self.row.listing.seller)

    def _open(self) -> None:
        if self.can_open:
            self.tooltip.hide()
            self._on_open(self.row.listing)

    def set_columns(self, build: bool) -> None:
        """With the build column, Item level and Listed get narrower (their values are short)."""
        width = NARROW_COLUMN_WIDTH if build else RESULT_COLUMN_WIDTH
        for label in self.labels[1:]:
            label.setFixedWidth(width)
        self.cell.setVisible(build)

    def set_cell(self, cell: BuildCell | None) -> None:
        self.build_cell = cell
        self._cell_text()

    def _cell_text(self) -> None:
        t, cell = _t(self), self.build_cell
        if cell is None:
            self.cell.setText("")
            self.cell.setToolTip("")
            self.cell.clickable = False
            return
        if cell.running:
            self.cell.setText(centred(f'<span style="color:{t.help}">…</span>'))
            self.cell.setToolTip("Comparing with your build…")
            self.cell.clickable = False
            return
        if cell.problem:   # "n/a", unlike "±0" for no change; the reason in the tooltip
            self.cell.setText(centred(f'<span style="color:{t.help}">n/a</span>'))
            self.cell.setToolTip(cell.problem)
            self.cell.clickable = False
            return

        def part(value: float | None) -> str:
            if value is None:
                return f'<span style="color:{t.help}">{BUILD_CELL_EMPTY}</span>'
            if abs(value) < 0.05:
                return f'<span style="color:{t.help}">±0</span>'
            colour = t.good if value > 0 else t.bad
            return f'<span style="color:{colour}">{value:+.1f}</span>'.replace("-", "−")

        self.cell.setText(two_columns(part(cell.dps), part(cell.ehp)))
        dps = "—" if cell.dps is None else f"{cell.dps:+.1f} %".replace("-", "−")
        ehp = "—" if cell.ehp is None else f"{cell.ehp:+.1f} %".replace("-", "−")
        self.cell.setToolTip(f"Best slot: {cell.slot}\nDPS {dps} · EHP {ehp}\n"
                             "Click for the full comparison.")
        self.cell.clickable = True

    def contextMenuEvent(self, event) -> None:   # noqa: N802
        if self._on_menu is not None:
            self.tooltip.hide()
            self._on_menu(self, event.globalPos())
            event.accept()
        else:
            super().contextMenuEvent(event)

    def retheme(self) -> None:
        """The texts in the window's theme (its quiet colour is part of them)."""
        row, t = self.row, _t(self)
        faint = "<span>" if row.left_out else f'<span style="color:{t.muted}">'
        main, asked = row.shown   # the asking price beside it only in another currency
        if asked:
            price = f"{escape(main)} {faint}({escape(asked)})</span>"
        elif row.value:
            price = escape(main)
        elif row.no_rate:
            price = f"{escape(row.price)} {faint}(no exchange rate)</span>"
        else:
            price = escape(row.price)
        if row.in_person:   # no buyout fee: whisper the seller
            price += f" {faint}· in person</span>"
        if row.with_rune:   # 1.0.15.36: passes only with its runes, not in the estimate
            price += " · with rune"
        if row.other_enchant:   # 1.0.16.45: not the item's own, not in the estimate
            price += " · other enchant"
        line = QFontMetrics(t.font("figure")).height()
        for label, text in zip(self.labels, (price, escape(row.ilvl), escape(row.age))):
            label.setText(text)
            label.setMinimumHeight(line + 1)   # the whole line, never cut vertically
        if hasattr(self, "cell"):
            self._cell_text()

    def enterEvent(self, event) -> None:
        if self.row.listing.item:
            self.tooltip.show_item(dict(self.row.listing.item), self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.tooltip.hide()
        super().leaveEvent(event)


def two_columns(left: str, right: str) -> str:
    """The build column's two values (or heads), each right-aligned in its own half, so
    the DPS and EHP figures line up from row to row."""
    return ('<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td width="50%" align="right">{left}</td>'
            f'<td width="50%" align="right">{right}</td></tr></table>')


def centred(text: str) -> str:
    """A value that belongs to neither half ("…" while running, "n/a")."""
    return ('<table width="100%" cellspacing="0" cellpadding="0"><tr>'
            f'<td align="center">{text}</td></tr></table>')


class BuildCellLabel(Label):
    """The build column's value: a left click opens the full comparison of that listing."""

    def __init__(self, on_click: Callable):
        super().__init__(objectName="buildCell",
                         alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setTextFormat(Qt.TextFormat.RichText)
        self._on_click = on_click
        self.clickable = False

    def mousePressEvent(self, event: QMouseEvent) -> None:   # noqa: N802
        if self.clickable and event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self._on_click()
        else:
            super().mousePressEvent(event)

    def enterEvent(self, event) -> None:   # noqa: N802
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.clickable
                       else Qt.CursorShape.ArrowCursor)
        super().enterEvent(event)


class RowMenu(QFrame):
    """A result row's right-click menu, drawn inside the price window (a child widget, not a
    popup: a popup would count as a click outside and could take focus from the game). It
    closes on its entry, when the mouse leaves it, or with the next results."""

    COMPARE_TIP = ("Opens the build comparison for this listing (Path of Building on this "
                   "computer; nothing is sent, nothing is copied).")

    def __init__(self, parent: QWidget):
        super().__init__(parent, objectName="rowMenu")
        col = QVBoxLayout(self)
        col.setContentsMargins(3, 3, 3, 3)
        col.setSpacing(0)
        self.entries: dict[str, QPushButton] = {}
        for text, tip in (("Compare with build", self.COMPARE_TIP),
                          (OPEN_LISTING, OPEN_LISTING_TIP)):
            entry = QPushButton(text)
            entry.setProperty("role", "quiet")
            entry.setCursor(Qt.CursorShape.PointingHandCursor)
            entry.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            entry.setToolTip(tip)
            entry.setStyleSheet("text-align: left;")
            entry.clicked.connect(lambda _=False, key=text: self._chosen(key))
            col.addWidget(entry)
            self.entries[text] = entry
        self.entry = self.entries["Compare with build"]
        self._actions: dict[str, Callable] = {}
        self.hide()

    def open_at(self, global_pos: QPoint, action: Callable | None = None,
                actions: dict[str, Callable] | None = None) -> None:
        """Shows the entries given (text -> what a click does) under the mouse; `action`
        alone is "Compare with build" (as before v0.46.0)."""
        if actions is None:
            actions = {"Compare with build": action} if action is not None else {}
        self._actions = dict(actions)
        for text, entry in self.entries.items():
            entry.setVisible(text in self._actions)
        self.adjustSize()
        parent = self.parentWidget()
        pos = parent.mapFromGlobal(global_pos) - QPoint(6, 6)   # under the mouse already
        pos.setX(max(0, min(pos.x(), parent.width() - self.width())))
        pos.setY(max(0, min(pos.y(), parent.height() - self.height())))
        self.move(pos)
        self.show()
        self.raise_()

    def _chosen(self, key: str = "Compare with build") -> None:
        action = self._actions.get(key)
        self._actions = {}
        self.hide()
        if action is not None:
            action()

    def leaveEvent(self, event) -> None:   # noqa: N802
        self.hide()
        super().leaveEvent(event)


_ESTIMATE = re.compile(r"^Estimate (?P<low>.+?)–(?P<high>.+?) · median (?P<median>.+?)"
                       r"(?: · |$)")


PRESENT_X = 18
"""The Yule theme's present: its ribbon's middle, from the panel's left (px)."""
PRESENT_ROOM = 22
"""What the ribbon adds to the panel's left margin, so it covers nothing."""


class EstimatePanel(kit.Themed, QFrame):
    """C4's estimate panel: the median large, the range and count beside the number of
    matches, and B4's strip of the listings' prices. Painted in the theme's panel style
    (it fades with the window's opacity). In Yule it is a present: a ribbon down its left side
    with a bow at the top (1.0.0.44)."""

    def __init__(self):
        super().__init__(objectName="estimatePanel")
        self.setProperty("breachClear", True)
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 4, 14, 6)
        self._col = col
        col.setSpacing(1)

        top = QHBoxLayout()   # the median large, the listings' strip beside it
        top.setSpacing(14)
        self.big = Label(objectName="estimateBig")
        kit.font_role(self.big, "estimate")
        self.few = Label(FEW_LISTINGS, objectName="info")   # beside the median (v0.38.1)
        kit.font_role(self.few, "small")
        self.few.setToolTip(f"Fewer than {FEW_LISTINGS_BELOW} listings: the estimate is a "
                            "rough guide.")
        self.few.hide()
        self.few_voice = voice.VoiceLine(small=True)   # Breach: "It That Is Scarce" beside it
        self.dots = ingame.DotStrip()
        self.dots.behind = "surface"
        big = QVBoxLayout()
        big.setSpacing(0)
        big.addWidget(self.big)
        few_row = QHBoxLayout()
        few_row.setSpacing(6)
        few_row.addWidget(self.few_voice)
        few_row.addWidget(self.few)
        few_row.addStretch(1)
        big.addLayout(few_row)
        top.addLayout(big)
        top.addWidget(self.dots, 1, Qt.AlignmentFlag.AlignVCenter)
        col.addLayout(top)
        line = QHBoxLayout()   # the range and count, the number matched
        line.setSpacing(10)
        self.estimate = Label(objectName="info", wordWrap=True)
        kit.font_role(self.estimate, "small")
        self.matched = Label("Matched: —", objectName="info")
        kit.font_role(self.matched, "small")
        line.addWidget(self.estimate, 1)
        line.addWidget(self.matched, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        col.addLayout(line)

    def show_estimate(self, text: str, rows: list[ResultRow]) -> None:
        """'Estimate 3–12 ex · median 6 ex · 8 listings …': the median large, the rest as
        written; any other text (no rates, no estimate) as it is."""
        match = _ESTIMATE.match(text) if rows else None
        self.big.setText(f"≈ {match['median']}" if match else "")
        self.big.setVisible(bool(match))
        few = f" · {FEW_LISTINGS}"
        self.few.setVisible(bool(match) and few in text)
        self.few_voice.say("few" if self.few.isVisibleTo(self) else "", _t(self))
        if match:
            text = text.replace(few, "")
        self.estimate.setText(text[len("Estimate "):] if match else text)
        self.estimate.setVisible(bool(text) and bool(rows))
        priced = sorted((r.primary, r.value) for r in rows
                        if r.primary and r.value and not r.left_out)
        if match and len(priced) >= 2:
            values = [v for v, _ in priced]
            kept, lower, higher = money.split_far(values)   # far ones off the scale
            inside = [(v, s) for v, s in priced if v in kept]
            self.dots.set_values(kept, statistics.median(values),
                                 (inside[0][1], match["median"], inside[-1][1]),
                                 far=(lower, higher))
        else:
            self.dots.set_values([], None, ("", "", ""))

    @staticmethod
    def present(t: themes.Theme) -> bool:
        return bool(t.festive and t.ribbons)

    def apply_theme(self, t: themes.Theme) -> None:
        left = 14 + (PRESENT_ROOM if self.present(t) else 0)
        if self._col.contentsMargins().left() != left:
            self._col.setContentsMargins(left, 4, 14, 6)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = _t(self)
        opacity = getattr(self.window(), "opacity", None) or 1.0
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self.rect()), t, opacity, fill=t.surface, edge=t.edge)
        if self.present(t):
            kit.paint_present(p, self.width(), self.height(), PRESENT_X, t.ribbons[-1],
                              t.radius_control)
        p.end()


class ResultsPanel(QFrame):
    """What a search brought back: the rate-limit notice, the estimate panel (with the
    number matched), the result rows under their column heads, or one line of progress.
    Shown only once there is something to show (no empty area before a search). The buyout
    mode (`mode`) sits in the window's button row: it is chosen before searching."""
    status_changed = Signal(str)
    content_changed = Signal()
    """Rows, placeholder or notice changed: the window refits its height."""
    compare_requested = Signal(object)
    """A result row's "Compare with build" (the Listing): the app opens the comparison."""
    compare_all_clicked = Signal()
    """"Compare all" (or "Stop" while it runs)."""
    cell_clicked = Signal(object)
    """A build column value was clicked (the Listing): the full comparison."""
    listings_replaced = Signal()
    """The listings shown are gone (a new search, a new item): a running Compare all stops."""
    open_requested = Signal(object)
    """A row's "↗" or its menu's "Open on trade site" (the Listing): the app opens it in
    the browser (v0.46.0). A plain click on a row never does."""
    more_wanted = Signal()
    """The user clicked "Load 10 more" at the end of the list, or "Try again" (v0.77.0; a
    scroll to the end did it too until v0.79.16): the app fetches the next listings of the
    same search. Never emitted by anything else."""
    update_trade_clicked = Signal()
    """The notice's "Update trade data" link (fix/unknown-stat: offered when the site
    refused the same stat a second time that day): the app starts the update. Only on
    this click."""

    def __init__(self, status: str = "securable"):
        super().__init__(objectName="results")
        self.status = status
        self.allowed = True
        """False for an exchange item (priced without a search): never shown."""
        self.has_results = False
        self.tooltip = ItemTooltip()
        self.can_compare = False
        """A build is set and the item can be worn: right-click and Compare all offered."""
        self.cells: dict[str, BuildCell] = {}
        self.sort = "price"
        self.result_rows: list[ResultRow] = []
        self.menu: RowMenu | None = None
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 6, 0, 0)
        col.setSpacing(4)
        self.mode = QPushButton(objectName="mode")
        self.mode.setProperty("role", "quiet")
        self.mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mode.clicked.connect(self._cycle_status)
        self.notice_voice = voice.VoiceLine()   # Breach: "It That Was Lost", "It That Remembers"
        col.addWidget(self.notice_voice)
        self.notice = Label(objectName="notice", wordWrap=True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.linkActivated.connect(self._notice_link)
        self.notice.hide()
        col.addWidget(self.notice)
        self.panel = EstimatePanel()
        self.panel.hide()
        self.matched = self.panel.matched
        self.estimate = self.panel.estimate
        col.addWidget(self.panel)
        # "Compare all" and the sort order, above the column heads
        self.tools = QWidget()
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 2, 0, 0)
        tools.setSpacing(8)
        self.compare_all = QPushButton("Compare all")
        self.compare_all.setProperty("role", "secondary")
        self.compare_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compare_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.compare_all.setToolTip(
            "Compares every listing shown with your build, one after another, in Path of "
            "Building on this computer. Uses only the listings already here: no search, no "
            "request, no clipboard.")
        self.compare_all.clicked.connect(self.compare_all_clicked.emit)
        self.sort_button = QPushButton(objectName="sortButton")
        self.sort_button.setProperty("role", "quiet")
        self.sort_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sort_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sort_button.clicked.connect(self._cycle_sort)
        tools.addWidget(self.compare_all)
        tools.addStretch(1)
        tools.addWidget(self.sort_button)
        self._sort_text()
        self.tools.hide()
        col.addWidget(self.tools)
        self.columns = QWidget()
        cols = QHBoxLayout(self.columns)
        cols.setContentsMargins(6, 2, 6, 0)
        cols.setSpacing(RESULT_SPACING)
        price = self.price_head = Label("Price", objectName="columnHead")
        price.setToolTip(PRICE_SORT_TIP.format(app=APP_NAME))
        kit.font_role(price, "heading")
        cols.addWidget(price, 0, Qt.AlignmentFlag.AlignBottom)
        self.hint = Label("hover a row for the item", objectName="faint")
        kit.font_role(self.hint, "small")
        self.hint.hide()
        cols.addWidget(self.hint, 1, Qt.AlignmentFlag.AlignBottom)
        self.heads = []
        for text in ("Item level", "Listed", ""):
            # right-aligned over its column; a head wider than the column (capitals in a
            # wide font) reaches left into the price column's room, never past its right
            head = Label(text, objectName="columnHead", alignment=Qt.AlignmentFlag.AlignRight)
            kit.font_role(head, "heading")
            head.setMinimumWidth(RESULT_COLUMN_WIDTH)
            cols.addWidget(head, 0, Qt.AlignmentFlag.AlignBottom)
            self.heads.append(head)
        self.heads[2].setTextFormat(Qt.TextFormat.RichText)
        self.heads[2].setText(two_columns("DPS", "EHP"))
        self.heads[2].setFixedWidth(BUILD_COLUMN_WIDTH)
        self.heads[2].setToolTip("The change in DPS and EHP (%) for the best slot in your "
                                 "build. Click a value for the full comparison.")
        self.heads[2].hide()
        open_head = QWidget()   # over the rows' "↗": the same room, so the heads line up
        open_head.setFixedWidth(OPEN_WIDTH)
        cols.addWidget(open_head)
        self.build_column = False
        self.columns.hide()
        col.addWidget(self.columns)
        # the rows scroll on their own past MAX_RESULTS_HEIGHT (PriceWindow._fit)
        self.list = QScrollArea(widgetResizable=True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list_body = QWidget(objectName="body")
        body = QVBoxLayout(self.list_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.rows = QVBoxLayout()
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        body.addLayout(self.rows)
        # v0.79.16 (the first-install test): "Load 10 more" at the end of the list,
        # only on its click. A scroll to the end loaded more before, and since new cheaper
        # listings sort in above the dearer ones the end could never be reached.
        self.more_button = QPushButton(objectName="loadMore")
        self.more_button.setProperty("role", "secondary")
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.more_button.setToolTip(
            "Fetches the next listings of the same search (one request). The trade site "
            "sends at most the first 100 listings of a search; the new ones are sorted in "
            "with the others, and the list stays where you are.")
        self.more_button.clicked.connect(self._want_more)
        # in a bar of its own, hidden with it, so its margins take no room without it
        self.more_bar = QWidget()
        more_row = QHBoxLayout(self.more_bar)
        more_row.setContentsMargins(0, 6, 0, 4)
        more_row.addWidget(self.more_button)
        more_row.addStretch(1)
        self.more_bar.hide()
        body.addWidget(self.more_bar)
        self.list.setWidget(self.list_body)
        self.list.hide()
        col.addWidget(self.list)
        self.more_available = False
        """More listings of this search can be fetched (set by the app)."""
        self.more_line = Label(objectName="faint", wordWrap=True)
        self.more_line.setTextFormat(Qt.TextFormat.RichText)
        self.more_line.linkActivated.connect(lambda _href: self._want_more())
        kit.font_role(self.more_line, "small")
        self.more_line.hide()
        col.addWidget(self.more_line)
        self.voice = voice.VoiceLine()   # Breach: "It That Searches…", "It That Was Not Found"
        col.addWidget(self.voice)
        self.placeholder = Label(objectName="faint", wordWrap=True)
        self.placeholder.hide()
        col.addWidget(self.placeholder)
        self.set_status(status)
        self.hide()

    def set_status(self, status: str) -> None:
        self.status = status
        self.mode.setText(STATUS_LABELS.get(status, status) + "  ▾")
        self.mode.setToolTip(STATUS_TIPS.get(status, "") + "\nClick to switch.")

    def _cycle_status(self) -> None:
        order = list(STATUS_LABELS)
        self.set_status(order[(order.index(self.status) + 1) % len(order)]
                        if self.status in order else order[0])
        self.status_changed.emit(self.status)

    def _shown(self) -> None:
        """Visible only with something in it; then the window refits."""
        self.setVisible(self.allowed and (self.has_results or bool(self.placeholder.text())
                                          or bool(self.notice.text())))
        self.content_changed.emit()

    def show_placeholder(self, text: str) -> None:
        self._clear()
        self.has_results = False
        self.panel.hide()
        self.matched.setText("Matched: —")
        self.placeholder.setText(text)
        self.placeholder.setVisible(bool(text))
        self._say("")
        self._shown()

    def _say(self, key: str) -> None:
        """The voice line above the placeholder (Breach only; voice.VoiceLine): "none" is the
        big one, centred over a centred "No listings found."."""
        t = _t(self)
        big = key == "none"
        self.voice.say(key, t, big=big)
        centred = big and self.voice.isVisibleTo(self)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter if centred
                                      else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.placeholder.setContentsMargins(0, 0, 0, 22 if centred else 0)

    def voice_cluster(self) -> QRectF | None:
        """Where the big voice line's text is (the window's pixels), for Breach's spine
        cluster beside it; None when it isn't shown."""
        if not (self.voice.big and self.voice.isVisible() and self.voice.text()):
            return None
        local = self.voice.fontMetrics().boundingRect(
            self.voice.contentsRect(), int(self.voice.alignment().value), self.voice.text())
        return QRectF(local.translated(self.voice.mapTo(self.window(), QPoint(0, 0))))

    def show_results(self, total: int, rows: list[ResultRow], estimate: str = "",
                     cached: bool = False) -> None:
        self._clear()
        self.matched.setText(f"Matched: {total:,}" + ("  (cached)" if cached else ""))
        self.panel.show_estimate(estimate, rows)
        self.panel.setEnabled(True)
        self.panel.show()
        self.columns.setVisible(bool(rows))
        self.list.setVisible(bool(rows))
        self.hint.setVisible(any(r.listing.item for r in rows))
        self.result_rows = list(rows)
        self.cells = {}
        self.build_column = False
        self._set_build_column(False)
        for row in rows:
            widget = ResultRowWidget(row, self.tooltip, self.list_body, self._open_menu,
                                     self.cell_clicked.emit, self.open_requested.emit)
            self.rows.addWidget(widget)
            widget.show()   # visible now (not on the next event pass), so _fit measures it
        self._apply_sort()   # cheapest first by our rates (v0.77.1), not the site's order
        self.placeholder.setText("" if rows else "No listings found.")
        self.placeholder.setVisible(not rows)
        self._say("" if rows else "none")
        self.has_results = True
        self._tools_shown()
        self._shown()

    def append_results(self, rows: list[ResultRow], estimate: str = "") -> None:
        """More listings of the same search (v0.77.0): added under the others, the estimate
        from all of them; the order follows the current sort."""
        if not self.has_results or not rows:
            return
        self.result_rows += list(rows)
        self.panel.show_estimate(estimate, self.result_rows)
        self.columns.show()
        self.list.show()
        self.placeholder.setText("")
        self.placeholder.hide()
        self._say("")
        if any(r.listing.item for r in rows):
            self.hint.show()
        bar = self.list.verticalScrollBar()
        where = bar.value()   # the list stays where the user is (v0.79.16)
        for row in rows:
            widget = ResultRowWidget(row, self.tooltip, self.list_body, self._open_menu,
                                     self.cell_clicked.emit, self.open_requested.emit)
            widget.set_columns(self.build_column)
            self.rows.addWidget(widget)
            widget.show()
        self._apply_sort()
        self._tools_shown()
        self._shown()
        self.list_body.layout().activate()   # the new height first, so the value can stay
        bar.setValue(where)

    def set_more(self, text: str, available: bool, button: str = "") -> None:
        """The line under the list (how many are shown, or what is happening; a "Try again"
        link while `available`) and the button at the end of the list (`button`, e.g.
        "Load 10 more", shown while `available`; v0.79.16)."""
        self.more_available = available and self.has_results
        self.more_line.setText(text)
        self.more_line.setVisible(bool(text) and self.has_results)
        self.more_button.setText(button)
        self.more_bar.setVisible(bool(button) and self.more_available)
        self._shown()

    def _want_more(self) -> None:
        if self.more_available and self.isEnabled() and self.panel.isEnabled():
            self.more_available = False   # one fetch at a time: the app sets it again
            self.more_wanted.emit()

    # ---- the build comparison of listings (v0.41.0) ----

    def set_compare_available(self, available: bool, tip: str = "") -> None:
        """A build is set and the item can be worn: right-click "Compare with build" and
        "Compare all" are offered; else neither."""
        self.can_compare = available
        self._tools_shown()

    def _tools_shown(self) -> None:
        rows = bool(self.result_rows) and self.has_results
        self.compare_all.setVisible(self.can_compare)
        values = any(c.dps is not None or c.ehp is not None for c in self.cells.values())
        self.sort_button.setVisible(values)
        self.tools.setVisible(rows and (self.can_compare or values))

    def set_compare_all_state(self, running: bool, done: int = 0, total: int = 0) -> None:
        if running:
            self.compare_all.setText(f"Stop ({done} of {total})")
            self.compare_all.setToolTip("Stops comparing; the values found so far stay.")
        else:
            self.compare_all.setText("Compare all")
            self.compare_all.setToolTip(
                "Compares every listing shown with your build, one after another, in Path of "
                "Building on this computer. Uses only the listings already here: no search, "
                "no request, no clipboard.")

    def set_cell(self, listing_id: str, cell: BuildCell | None) -> None:
        """One listing's build value (or its progress, or why there is none)."""
        if cell is None:
            self.cells.pop(listing_id, None)
        else:
            self.cells[listing_id] = cell
        if not self.build_column and cell is not None:
            self._set_build_column(True)
        for widget in self.row_widgets():
            if widget.row.listing.id == listing_id:
                widget.set_cell(cell)
        if self.sort != "price":
            self._apply_sort()
        self._tools_shown()
        self.content_changed.emit()

    def row_widgets(self) -> list["ResultRowWidget"]:
        return [w for i in range(self.rows.count())
                if isinstance(w := self.rows.itemAt(i).widget(), ResultRowWidget)]

    def _set_build_column(self, on: bool) -> None:
        self.build_column = on
        width = NARROW_COLUMN_WIDTH if on else RESULT_COLUMN_WIDTH
        for head in self.heads[:2]:
            head.setMinimumWidth(width)
            head.setText({"Item level": "iLvl", "iLvl": "iLvl"}.get(head.text(), head.text())
                         if on else {"iLvl": "Item level"}.get(head.text(), head.text()))
        self.heads[2].setVisible(on)
        for widget in self.row_widgets():
            widget.set_columns(on)

    def _sort_text(self) -> None:
        self.sort_button.setText(f"Sort: {SORT_LABELS[self.sort]}  ▾")
        self.sort_button.setToolTip("Order of the listings: price (cheapest first by the "
                                    "exchange rates), or the "
                                    "change in DPS or EHP for the best slot (largest first).\n"
                                    "Click to switch.")

    def _cycle_sort(self) -> None:
        self.set_sort(SORTS[(SORTS.index(self.sort) + 1) % len(SORTS)])

    def set_sort(self, by: str) -> None:
        self.sort = by if by in SORTS else "price"
        self._sort_text()
        self._apply_sort()

    def _apply_sort(self) -> None:
        widgets = {w.row.listing.id: w for w in self.row_widgets()}
        order = sort_order(self.result_rows, self.cells, self.sort)
        for position, index in enumerate(order):
            widget = widgets.get(self.result_rows[index].listing.id)
            if widget is not None and self.rows.indexOf(widget) != position:
                self.rows.removeWidget(widget)
                self.rows.insertWidget(position, widget)

    def shown_listings(self) -> list:
        """The listings in the order shown (Compare all goes through them in this order)."""
        return [w.row.listing for w in self.row_widgets()]

    def _open_menu(self, widget: "ResultRowWidget", global_pos: QPoint) -> None:
        """Right-click: "Compare with build" (a build is set, the item can be worn) and
        "Open on trade site" (the seller is known); no menu without either."""
        listing = widget.row.listing
        actions: dict[str, Callable] = {}
        if self.can_compare:
            actions["Compare with build"] = lambda: self.compare_requested.emit(listing)
        if widget.can_open:
            actions[OPEN_LISTING] = lambda: self.open_requested.emit(listing)
        if not actions:
            return
        window = self.window()
        if self.menu is None or self.menu.parentWidget() is not window:
            self.menu = RowMenu(window)
        self.menu.open_at(global_pos, actions=actions)

    def show_progress(self, text: str) -> None:
        """A status line while a search runs (e.g. waiting for the rate limit); in Breach
        "It That Searches…" above it, or "It That Waits" above a wait."""
        self.placeholder.setText(text)
        self.placeholder.setVisible(bool(text))
        self._say("" if not text else "wait" if text.startswith("Waiting") else "searching")
        self._shown()

    def mark_stale(self) -> None:
        """Filters changed after a search: dim the results; nothing is re-searched."""
        if not self.has_results:
            return
        for i in range(self.rows.count()):
            widget = self.rows.itemAt(i).widget()
            if widget is not None:
                widget.setEnabled(False)
        self.panel.setEnabled(False)
        self.more_available = False   # the next listings would be the old search's
        self.more_line.hide()
        self.more_bar.hide()
        self.placeholder.setText("Filters changed: press Search to update.")
        self.placeholder.show()
        self._say("")
        self._shown()

    def show_notice(self, text: str, rich: bool = False, calm: bool = False,
                    voice_key: str = "") -> None:
        """e.g. 'Rate limited: retry in 42 s.' (empty = hide). rich: the text is HTML with
        its parts escaped by the caller (a link); otherwise shown as plain text. calm: in the
        theme's amber, not red (fix/unknown-stat: the site's refusal, said calmly).
        voice_key: Breach's line above it ("lost", "remembers"; voice.LINES)."""
        self.notice_voice.say(voice_key if text else "", _t(self))
        self.notice.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
        self.notice.setProperty("level", "amber" if calm else "")
        _restyle(self.notice)
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        self._shown()

    def _notice_link(self, href: str) -> None:
        if href == "update-trade":
            self.update_trade_clicked.emit()

    def retheme(self) -> None:
        t = _t(self)
        self.notice_voice.retheme(t)
        self.voice.say(self.voice.key, t, big=self.voice.key == "none")
        self._say(self.voice.key)
        self.panel.few_voice.retheme(t)
        for i in range(self.rows.count()):
            widget = self.rows.itemAt(i).widget()
            if isinstance(widget, ResultRowWidget):
                widget.retheme()
        self.panel.update()

    def list_height(self) -> int:
        """Height of all result rows (0 when none are shown)."""
        if self.list.isHidden():
            return 0
        self.rows.invalidate()
        body = self.list_body.layout()
        body.invalidate()   # the rows and, while shown, the "Load 10 more" button
        return body.totalSizeHint().height()

    def _clear(self) -> None:
        self.tooltip.hide()
        if self.menu is not None:
            self.menu.hide()
        had = bool(self.result_rows)
        self.result_rows = []
        self.cells = {}
        self.more_available = False
        self.more_line.setText("")
        self.more_line.hide()
        self.more_bar.hide()
        self.tools.hide()
        if had:
            self.listings_replaced.emit()
        self.columns.hide()
        self.list.hide()
        self.hint.hide()
        while self.rows.count():
            widget = self.rows.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()


class PriceWindow(QWidget):
    closed = Signal()
    moved = Signal(QPoint)
    changed = Signal()
    """A chip or row was changed by the user."""
    trade_clicked = Signal()
    search_clicked = Signal()
    focus_changed = Signal(bool)
    """True while this window has keyboard focus (the tracker doesn't count it as away)."""
    update_names_clicked = Signal()
    """"Update now" under an exchange item whose id isn't known (the names may be old)."""
    game_data_clicked = Signal()
    """The button of the line about missing item names: Settings → Game data (1.0.20.8)."""
    save_text_clicked = Signal()
    """"Save item text" under the note about text that isn't recognised (v0.25.4)."""
    manual_match_chosen = Signal(object, str, object)
    """A stat was picked for a row by hand: (StatRow, stat id, value slots)."""
    manual_match_removed = Signal(object)
    """'Remove my match' on a row matched by hand (StatRow)."""
    unique_picked = Signal(str)
    """A tile of an unidentified unique's picker was clicked: its name (1.0.1.7). The app
    makes the pick and its one search."""
    choose_another = Signal()
    """"Choose another" after a pick: back to the picker (no request)."""

    def __init__(self, theme_key: str | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        theme.apply_app(QApplication.instance())   # themed checkboxes (idempotent)
        self.setWindowTitle("Price check")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)   # also while unfocused
        self.window_theme = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.base_style = style(self.window_theme)
        """The style sheet at 90 % opacity and above (exactly the 100 % look)."""
        self.typing = False
        """True once a number field was clicked: the window may take focus until Enter,
        Search or closing."""
        self.stat_search: Callable | None = None
        """(StatRow, typed text) -> trade stat suggestions for a manual match (set by the
        app: pricing/manual_matches.suggestions over the downloaded stats); None = no
        stats downloaded, so no 'match…' link does anything."""
        self.picker: StatPicker | None = None
        self.unique_picker: UniquePicker | None = None
        """The picker of an unidentified unique, while it is the body (1.0.1.7)."""
        self.picture_links: Callable[[tuple[str, ...], str], dict[str, str]] | None = None
        """(unique names, base) -> each name's picture link (set by the app; nothing
        sent): None = tiles without pictures."""
        self.request_picture: Callable | None = None
        """(link, target) -> the picture from the disk cache or one queued download (the
        app's icon loader); called only for a shown picker."""
        self.cached_picture: Callable[[str], bytes | None] | None = None
        """(link) -> the picture's bytes from the icon cache, never a download (set by the
        app): the picked unique's picture beside its name when its tile had none."""
        self.outside_clicks = OutsideClicks(group="item windows")
        """A left click outside the window closes it (watched only while it's open); a click
        in the build comparison window (its peer) doesn't."""
        self.outside_clicks.on_outside = lambda: QTimer.singleShot(0, self, self.close_window)
        self.outside_clicks.on_press = self.outside_clicks.on_outside
        self.setStyleSheet(self.base_style)
        self.setFixedWidth(WIDTH)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view: PriceView | None = None
        self.collapsed = False
        self.reading = False   # 1.0.6.5: between a press and its item (show_reading)
        self.row_widgets: dict[str, RowWidget] = {}
        self.chip_widgets: dict[str, ChipWidget] = {}
        self.range_panel = None
        """1.0.3.1: the level chips' range panel (ui/range_panel.py), made on the first click."""
        self._drag_offset: QPoint | None = None
        self.opacity = 1.0
        """Background opacity (Settings slider, 0.3–1.0); text and controls stay opaque."""
        self.names_text, self.names_running, self.names_ok = "", False, None
        """The item names update (Settings or "Update now"), shown under an exchange item
        whose id isn't known."""
        self.league: str | None = None
        """The league in the heading ("Price check  ·  Standard")."""

        panel = self.panel = QFrame(objectName="panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(*ingame.frame_margins(self.window_theme, PANEL_MARGINS))
        layout.setSpacing(4)

        bar = QHBoxLayout()
        self.window_title = Label(voice.price_heading(self.window_theme), objectName="windowTitle")
        kit.font_role(self.window_title, "heading")
        bar.addWidget(self.window_title, 1)
        close = self.close_button = QPushButton("✕", objectName="closeButton")
        close.setProperty("role", "quiet")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip("Close (Esc, or click outside the window)")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(self.close_window)
        bar.addWidget(close)
        layout.addLayout(bar)

        # header (C4): name, base and chips centred under each other (fixed spacing; no
        # label may take spare height, the window is sized to its content in _fit)
        header = QVBoxLayout()
        header.setContentsMargins(0, 2, 0, 0)
        header.setSpacing(1)
        self.title = Label(objectName="title", wordWrap=True,
                           alignment=Qt.AlignmentFlag.AlignHCenter)
        kit.font_role(self.title, "itemTitle")
        # 1.0.1.12: after a pick on an unidentified unique's picker, its picture beside the
        # name, so the user sees which tile they clicked (none: the name alone, centred)
        self.title_row = QWidget()
        title_line = QHBoxLayout(self.title_row)
        title_line.setContentsMargins(0, 0, 0, 0)
        title_line.setSpacing(8)
        self.title_picture = PictureBox(self.title_row, TITLE_PICTURE_SIZE, placeholder=False)
        self.title_picture.hide()
        self.title_picture_name: str | None = None
        title_line.addStretch(1)
        title_line.addWidget(self.title_picture, 0, Qt.AlignmentFlag.AlignVCenter)
        title_line.addWidget(self.title, 0)
        title_line.addStretch(1)
        self.subtitle = Label(objectName="subtitle", wordWrap=True,
                              alignment=Qt.AlignmentFlag.AlignHCenter)
        kit.font_role(self.subtitle, "body")
        self.chips_box = QWidget()
        self.chips_layout = _FlowRows(self.chips_box)
        for widget in (self.title, self.title_row, self.subtitle, self.chips_box):
            widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        for widget in (self.title_row, self.subtitle, self.chips_box):
            header.addWidget(widget)
        layout.addLayout(header)
        layout.addWidget(ingame.Rule())
        self.notes = Label(objectName="note", wordWrap=True)
        kit.font_role(self.notes, "small")
        layout.addWidget(self.notes)
        # 1.0.20.8: there are no item names yet, and this item's price needs them
        self.names_box = QWidget()
        names_row = QHBoxLayout(self.names_box)
        names_row.setContentsMargins(0, 0, 0, 0)
        self.names_label = Label(objectName="info", wordWrap=True)
        self.names_button = QPushButton("Settings → Game data")
        self.names_button.setProperty("role", "secondary")
        self.names_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.names_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.names_button.setToolTip("Opens the main window there. Nothing is downloaded yet.")
        self.names_button.clicked.connect(self.game_data_clicked.emit)
        names_row.addWidget(self.names_label, 1)
        names_row.addWidget(self.names_button, 0, Qt.AlignmentFlag.AlignTop)
        self.names_box.hide()
        layout.addWidget(self.names_box)
        # v0.25.4: item text that isn't recognised can be kept for a later fix, from the
        # text this key press already read (no second copy, no clipboard read)
        self.unrecognised_box = QWidget()
        save_row = QHBoxLayout(self.unrecognised_box)
        save_row.setContentsMargins(0, 0, 0, 0)
        self.saved_label = Label(objectName="info", wordWrap=True)
        self.save_text_button = QPushButton("Save item text")
        self.save_text_button.setProperty("role", "secondary")
        self.save_text_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_text_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.save_text_button.setToolTip(
            "Saves this item's copied text to samples/items/unrecognised/ in the project "
            "folder, so its new lines can be added to the app's data later. Nothing is sent.")
        self.save_text_button.clicked.connect(self.save_text_clicked.emit)
        save_row.addWidget(self.saved_label, 1)
        save_row.addWidget(self.save_text_button, 0, Qt.AlignmentFlag.AlignTop)
        self.unrecognised_box.hide()
        layout.addWidget(self.unrecognised_box)

        # "7 of 9 stats", Collapse, and the min / max columns' heads over the fields
        counter_row = QHBoxLayout()
        counter_row.setSpacing(6)
        self.counter = Label(objectName="counter")
        kit.font_role(self.counter, "small")
        self.collapse_button = QPushButton()
        self.collapse_button.setProperty("role", "quiet")
        self.collapse_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.collapse_button.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
        counter_row.addWidget(self.counter)
        counter_row.addWidget(self.collapse_button)
        self.runes_switch = QCheckBox("Runes")   # 1.0.15.32; here since 1.0.15.35
        self.runes_switch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.runes_switch.setToolTip(RUNES_TIP)
        self.runes_switch.toggled.connect(self.set_runes)
        self.runes_switch.hide()
        counter_row.addSpacing(6)
        counter_row.addWidget(self.runes_switch)
        counter_row.addStretch()
        self.bound_heads = []
        for text in ("Min", "Max"):
            head = Label(text, objectName="columnHead", alignment=Qt.AlignmentFlag.AlignCenter)
            kit.font_role(head, "heading")
            head.setFixedWidth(FIELD_WIDTH)
            counter_row.addWidget(head, 0, Qt.AlignmentFlag.AlignBottom)
            self.bound_heads.append(head)
        counter_row.addSpacing(ROWS_RIGHT_MARGIN - counter_row.spacing())
        layout.addLayout(counter_row)

        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.scroll)

        # Search, Trade, (room for one more), the buyout mode; the trade budget under them
        self.results = ResultsPanel()
        self.results.tooltip.window_theme = self.window_theme
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 4, 0, 0)
        buttons.setSpacing(8)
        self.search_button = QPushButton("Search")
        self.search_button.setProperty("role", "primary")
        self.search_button.clicked.connect(self._search_clicked)
        self.trade_button = QPushButton("Trade ↗")
        self.trade_button.setProperty("role", "secondary")
        self.trade_button.clicked.connect(self.trade_clicked.emit)
        self.other_unique_button = QPushButton("Choose another")
        self.other_unique_button.setProperty("role", "quiet")
        self.other_unique_button.setToolTip(
            "Back to the uniques this item can be: pick another (no search until you do).")
        self.other_unique_button.clicked.connect(self.choose_another.emit)
        self.other_unique_button.hide()
        for button in (self.search_button, self.trade_button, self.other_unique_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(button)
        self.other_unique_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        buttons.addStretch(1)
        buttons.addWidget(self.results.mode)
        layout.addLayout(buttons)
        self.wait_voice = voice.VoiceLine()   # Breach: "It That Waits" above the site's limit
        layout.addWidget(self.wait_voice)
        self.budget = Label(objectName="budget", wordWrap=True)
        """The trade budget (shown from half of a limit) or a pause with its countdown."""
        kit.font_role(self.budget, "small")
        self.budget.hide()
        layout.addWidget(self.budget)
        self.results.content_changed.connect(self._fit)
        self.results.status_changed.connect(lambda _status: self.results.mark_stale())
        layout.addWidget(self.results)
        layout.addStretch(1)   # never used when the height fits; keeps rows from spreading

    def set_theme(self, key: str) -> None:
        """The in-game theme (Settings > Appearance): applied at once, also while open; the
        item, ticks, bounds and results stay as they are."""
        t = themes.get(key, themes.DEFAULT_INGAME)
        if t is self.window_theme:
            return
        self.window_theme = t
        self.panel.layout().setContentsMargins(*ingame.frame_margins(t, PANEL_MARGINS))
        self._set_heading()
        self.results.tooltip.set_theme(key)
        self.base_style = style(t)
        opacity, self.opacity = self.opacity, None
        self.set_opacity(round(opacity * 100))   # the style sheet with the new colours
        self._colour_title()
        for widget in self.findChildren(QWidget):   # fonts set once (_font) and by role
            role = widget.property("fontRole")
            if role:
                widget.setFont(t.font(role))
        for widget in self.row_widgets.values():
            widget.retheme(t)
        self.results.retheme()
        self.chips_layout.reflow()   # fonts changed: chip widths too
        if self.isVisible():
            self._fit()
            QTimer.singleShot(0, self, self._refit)   # fonts are applied on Qt's next pass
        self.update()

    def set_opacity(self, percent: int) -> None:
        """Fade only the window's background and its result tooltip's (30–100 %, applied
        at once; 100 % = alpha 255). Text, fields, checkboxes, buttons and borders stay
        fully opaque; below theme.TEXT_BACKING_MIN text rows, checkboxes, flat buttons and
        chips get a backing in the panel colour so the background right behind them stays
        that solid. At 90 % and above the style is exactly the 100 % look."""
        opacity = theme.clamp_opacity(percent) / 100
        if opacity == self.opacity:
            return
        self.opacity = self.results.tooltip.opacity = opacity
        self.setStyleSheet(self.base_style
                           + ingame.backing_style(self.window_theme, opacity, controls=True))
        self.results.tooltip.hide()   # the next hover draws it with the new opacity
        self.update()

    def showEvent(self, event) -> None:   # noqa: N802
        ingame.refresh_backing(self, self.opacity)
        super().showEvent(event)
        ingame.opening(self)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self.panel.geometry()), self.window_theme, self.opacity)
        p.end()

    def _set_heading(self) -> None:
        """"Price check  ·  Standard" ("We That Price Check" in Breach: voice.price_heading).
        Breach moves it right by `title_indent` (room for the corner's chitin) only as far as
        the heading still fits beside the close button: the hardcore league's long name takes
        some of that room, and the chitin shortens itself to keep off it."""
        self.window_title.setText(voice.price_heading(self.window_theme, self.league))
        self.window_title.setContentsMargins(self.title_indent(), 0, 0, 0)

    def title_room(self) -> int:
        """The heading label's width: the window's, less its margins and the close button."""
        bar = self.panel.layout().itemAt(0).layout()
        return (WIDTH - PANEL_MARGINS[0] - PANEL_MARGINS[2]
                - self.close_button.sizeHint().width() - max(0, bar.spacing()))

    def title_indent(self) -> int:
        label = self.window_title
        text = QFontMetrics(ingame.cached_font("heading", self.window_theme)).horizontalAdvance(
            label.text())
        return max(0, min(self.window_theme.title_indent, self.title_room() - text - 1))

    def breach_extras(self) -> dict:
        """What Breach draws beside the content (ui/breach.py): a spine beside each shown row
        worth at least 1 divine, clipped to the list, and the cluster beside "It That Was Not
        Found"."""
        results = self.results
        marks, clip = [], None
        if results.isVisible() and results.list.isVisible():
            view = results.list.viewport()
            clip = QRectF(view.rect().translated(view.mapTo(self, QPoint(0, 0))))
            for i in range(results.rows.count()):
                row = results.rows.itemAt(i).widget()
                if (isinstance(row, ResultRowWidget) and row.isVisible() and row.row.high_value
                        and not row.row.left_out):
                    box = QRectF(row.rect().translated(row.mapTo(self, QPoint(0, 0))))
                    if box.intersects(clip):
                        marks.append(box)
        return {"marks": marks, "clip": clip,
                "cluster": results.voice_cluster() if results.isVisible() else None}

    def _colour_title(self) -> None:
        rarity = self.view.rarity if self.view is not None else ""
        self.title.setStyleSheet(f"color: {ingame.rarity_colour(rarity, self.window_theme)};")

    # ---- content ----

    def show_view(self, view: PriceView, league: str | None = None, *,
                  search_ready: bool = False) -> None:
        """Replace the content with this item and show the window, without taking focus."""
        self.view = view
        self.picker = None   # it lived in the old body, replaced below
        self._set_title_picture(view)   # before the old picker goes: its tile's picture
        self._retire_unique_picker()
        if not self.names_running:   # an earlier update's result was about the earlier item
            self.names_text, self.names_ok = "", None
        self._show_names_line()
        self.league = league
        self._set_heading()
        self.title.setText(view.title)
        self._colour_title()
        self.subtitle.setText(view.subtitle)
        self.subtitle.setVisible(bool(view.subtitle))
        self.notes.setText("\n".join(view.notes))
        self.notes.setVisible(bool(view.notes))
        self.saved_label.setText("")
        self.save_text_button.setEnabled(True)
        self.unrecognised_box.setVisible(
            bool((view.unrecognised or view.unread) and view.exchange is None))
        self._fill_chips(view)
        self._show_runes_switch()
        if view.picking:   # an unidentified unique: which one is it? (1.0.1.7)
            body = self._unique_picker_body(view)
        else:
            body = QWidget(objectName="body")   # placed once, styled once (setWidget)
            if view.exchange is not None:
                self._exchange_body(body, view)
            else:
                self._rows_body(body, view)
        self._set_body(body)
        # 1.0.1.12: a picked unidentified unique with nothing to filter: no empty list
        self.scroll.setVisible(not (view.picked is not None and not view.rows))
        exchange = view.exchange is not None
        self.trade_button.setText("Exchange ↗" if exchange else "Trade ↗")
        self.trade_button.setToolTip(
            "Opens the trade site's Currency Exchange in your browser." if exchange else
            "Opens this search on the official trade site in your browser.")
        self.search_button.setVisible(not exchange and not view.picking)
        self.trade_button.setVisible(not view.picking)   # also hidden by show_problem
        self.results.mode.setVisible(not exchange and not view.picking)
        self.other_unique_button.setVisible(len(view.candidates) > 1 and not view.picking)
        for head in self.bound_heads:
            head.setVisible(not exchange and not view.picking
                            and any(r.value is not None for r in view.rows))
        if exchange:
            self.budget.hide()
        self.set_search_state(False, search_ready)
        self.results.allowed = not exchange
        self.results.notice.setText("")
        self.results.notice.hide()
        had_listings = bool(self.results.result_rows)
        self.results.blockSignals(True)     # one fit below, once everything is set
        self.results.show_placeholder("")   # nothing under the buttons before a search
        self.results.blockSignals(False)
        if had_listings:   # a new item: a running Compare all of the old listings stops
            self.results.listings_replaced.emit()
        self.collapsed = False
        self._update_counter()
        self._fit()
        self.reading = False
        show_fresh(self)   # 1.0.6.5: hidden, it shows nothing until the new item is painted
        self.raise_()   # on top, never activated: the game keeps focus and the hotkeys
        if game_windows.on_a_real_screen():   # a real native window
            self.outside_clicks.start(int(self.winId()))
        QTimer.singleShot(0, self, self._refit)   # once more after Qt's next event pass

    def show_problem(self, text: str, league: str | None = None, note: str = "") -> None:
        """A press that gave no item (v0.76.12, the maintainer's report "Ctrl+Alt+D sometimes does
        nothing"): the window opens anyway with the plain reason, never stays shut. No rows,
        no Search or Trade: there is nothing to search for."""
        self._clear_item("No item", text, note)
        self.league = league
        self._set_heading()
        self.collapsed = False
        self._update_counter()
        self._fit()
        self.reading = False
        show_fresh(self)
        self.raise_()
        if game_windows.on_a_real_screen():
            self.outside_clicks.start(int(self.winId()))
        QTimer.singleShot(0, self, self._refit)

    def show_reading(self) -> None:
        """1.0.6.5: the price key was pressed while the window shows an item: until the new
        item's text arrives (the copy's wait, at most 0.75 s) the window says so instead of
        showing the previous item. Same place and size (no fit), no focus, nothing sent;
        hidden, nothing happens (the next item is filled in before the window shows)."""
        if not self.isVisible():
            return
        self._clear_item(READING_TITLE, "", "")
        self.subtitle.hide()
        self.reading = True
        self._update_counter()   # no "0 of 0 stats" line
        self.update()

    def _clear_item(self, title: str, text: str, note: str) -> None:
        """The previous item's content gone: title, text and note only, no rows, no
        Search or Trade, no listings (a running Compare all of them stops)."""
        self.view = None
        self.picker = None
        self.close_range_panel()
        self.results.tooltip.hide()
        self._set_title_picture(None)
        self._retire_unique_picker()
        self.title.setText(title)
        self._colour_title()
        self.subtitle.setText(text)
        self.subtitle.show()
        self.notes.setText(note)   # the price key's one-time note (1.0.0.41), if due
        self.notes.setVisible(bool(note))
        self.unrecognised_box.hide()
        self.names_box.hide()
        self.chips_layout.clear()
        self.chip_widgets = {}
        self.row_widgets = {}
        self._sections = []
        body = QWidget(objectName="body")
        QVBoxLayout(body).setContentsMargins(0, 0, 0, 0)
        self._set_body(body)
        self.scroll.show()
        for widget in (self.search_button, self.trade_button, self.results.mode, self.budget,
                       self.runes_switch,
                       self.wait_voice, self.other_unique_button, *self.bound_heads):
            widget.hide()
        self.results.allowed = False
        self.results.notice.setText("")
        self.results.notice.hide()
        had_listings = bool(self.results.result_rows)
        self.results.blockSignals(True)
        self.results.show_placeholder("")
        self.results.blockSignals(False)
        if had_listings:
            self.results.listings_replaced.emit()

    def _refit(self) -> None:
        """Re-measure, resize and repaint after the content was replaced in the visible
        window (whether or not it's active): anything Qt only laid out on its event pass
        is counted now."""
        if self.isVisible():
            self._fit()
            self.update()

    def _fill_chips(self, view: PriceView) -> None:
        self.close_range_panel()   # its chip belongs to the item before
        self.chips_layout.clear()
        self.chip_widgets = {}
        for chip in view.chips:
            widget = ChipWidget(chip, self.window_theme)
            widget.setParent(self.chips_box)   # parented (never a stray top-level window)
            widget.ensurePolished()             # styled, so the flow measures real widths
            widget.changed.connect(self._changed)
            widget.range_requested.connect(self.open_range_panel)
            self.chip_widgets[chip.key] = widget
            self.chips_layout.add(widget)
            widget.show()   # visible now: added to an already visible window, Qt would show
            # it only on the next event pass, after _fit measured the header without it
            # (the replaced item's buttons were then drawn over the rows)
        self.chips_box.setVisible(bool(view.chips))

    def _set_body(self, body: QWidget) -> None:
        """The scroll area's new content. The old one is taken out, kept hidden under this
        window and deleted on Qt's next pass, never at once (1.0.5, found by the release's
        full run): `setWidget` deleted it at once, and a picker tile's click replaces the
        body from inside that tile's own mouse event, so Qt went on with a freed tile (an
        access violation, now and then, since 1.0.1.7)."""
        old = self.scroll.takeWidget()   # Qt makes it parentless and hidden
        if old is not None:
            old.hide()
            old.setParent(self)   # owned by the window (never a top-level) until deleted
            old.deleteLater()
        self.scroll.setWidget(body)

    def _unique_picker_body(self, view: PriceView) -> UniquePicker:
        """One tile per possible unique (ui/unique_picker.py): picture and name, no prices,
        nothing searched. Pictures: from the disk cache or the icon loader's queue, only
        now that the picker shows; a tile without one keeps its name."""
        self.row_widgets, self._sections = {}, []
        links = self.picture_links(view.candidates, view.base) if self.picture_links else {}
        picker = UniquePicker(view.candidates, links)
        picker.picked.connect(self.unique_picked.emit)
        self.unique_picker = picker
        if self.request_picture is not None:
            picker.pictures.request_all(self.request_picture)
        return picker

    def _set_title_picture(self, view: PriceView | None) -> None:
        """The picked unique's picture beside its name (1.0.1.12): the picture its tile had,
        else the icon cache's copy (`cached_picture`: a lookup, never a download), else
        none. Only for an unidentified unique searched as a picked unique."""
        name = view.picked if view is not None and view.candidates else None
        pixmap = None
        if name is not None:
            tile = self.unique_picker.tiles.get(name) if self.unique_picker else None
            if tile is not None and tile.picture.pixmap is not None:
                pixmap = tile.picture.pixmap
            else:
                pixmap = self._cached_unique_picture(name, view.base)
        self.title_picture_name = name if pixmap is not None else None
        self.title_picture.set_pixmap(pixmap)
        self.title_picture.setVisible(pixmap is not None)

    def _cached_unique_picture(self, name: str, base: str) -> QPixmap | None:
        if self.picture_links is None or self.cached_picture is None:
            return None
        url = self.picture_links((name,), base).get(name) or ""
        data = self.cached_picture(url) if url else None
        pixmap = QPixmap()
        return pixmap if data and pixmap.loadFromData(data, "PNG") else None

    def _retire_unique_picker(self) -> None:
        """The picker is replaced or closed: its pictures still queued are never sent."""
        if self.unique_picker is not None:
            self.unique_picker.pictures.retire()
            self.unique_picker = None

    def _rows_body(self, body: QWidget, view: PriceView) -> None:
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 6, 0)
        col.setSpacing(ROW_GAP)
        self.row_widgets = {}
        self._sections: list[tuple[QLabel, list[RowWidget]]] = []
        section = None
        for row in view.rows:
            if row.section != section:
                section = row.section
                header = Label(voice.section_title(self.window_theme, section, NOT_RECOGNISED),
                               objectName="section")   # capitals: the font role

                _font(header, "heading", self.window_theme)
                col.addWidget(header)
                self._sections.append((header, []))
            widget = self._row_widget(row)
            self._sections[-1][1].append(widget)
            col.addWidget(widget)
        if not view.rows and view.picked is None:   # a picked unique: its note says it all
            numbers = any(c.value is not None and c.enabled   # 1.0.2.15: a ticked
                          for c in view.chips)            # Area Level, ...
            col.addWidget(Label(NO_STATS_WITH_FILTERS if numbers else NOTHING_TO_FILTER,
                                objectName="note"))
        col.addStretch()

    def _row_widget(self, row: StatRow) -> RowWidget:
        widget = RowWidget(row, self.window_theme)
        widget.changed.connect(self._changed)
        widget.match_requested.connect(self.open_picker)
        self.row_widgets[row.key] = widget
        return widget

    def set_runes(self, on: bool) -> None:
        """The Runes switch (1.0.15.32): the Defences, Damage and pseudo rows with or without
        what runes and other augments give; ticks and typed numbers stay
        (PriceView.set_runes). Nothing is searched; the results are marked stale like any
        filter change. The rows are drawn anew (a section can come or go), at the same
        scroll position."""
        view = self.view
        if view is None or on == view.runes:
            return
        self.close_picker()
        if self.typing:   # the field typed in is replaced
            self.release_keyboard()
        view.set_runes(on)
        place = self.scroll.verticalScrollBar().value()
        body = QWidget(objectName="body")
        self._rows_body(body, view)
        self._set_body(body)
        if self.collapsed:
            self.set_collapsed(True)
        self._changed()
        self.scroll.verticalScrollBar().setValue(place)
        QTimer.singleShot(0, self, self._refit)

    def _show_runes_switch(self) -> None:
        """The switch beside Collapse, above every row it changes: only while the shown item
        has a rune that changes one."""
        view = self.view
        shown = (view is not None and view.exchange is None and not view.picking
                 and view.runes_matter)
        self.runes_switch.blockSignals(True)
        self.runes_switch.setChecked(bool(shown and view.runes))
        self.runes_switch.blockSignals(False)
        self.runes_switch.setVisible(shown)

    # ---- manual matching (CLAUDE.md 4d step 3) ----

    def open_picker(self, widget: RowWidget) -> None:
        """'match…' / 'change' on a row: the stat search inline right under it."""
        reopen = self.picker is not None and self.picker.row is widget.row
        self.close_picker()
        if reopen or self.stat_search is None:
            return   # a second click on the same link closes it
        body = self.scroll.widget()
        layout = body.layout() if body is not None else None
        if layout is None or layout.indexOf(widget) < 0:
            return
        picker = StatPicker(widget.row, self.stat_search)
        picker.setParent(body)   # parented before it is shown (never a top-level window)
        picker.chosen.connect(self.manual_match_chosen)
        picker.removed.connect(self.manual_match_removed)
        picker.closed.connect(self.close_picker)
        layout.insertWidget(layout.indexOf(widget) + 1, picker)
        picker.show()
        self.picker = picker
        self._fit()
        self.scroll.ensureWidgetVisible(picker)

    def close_picker(self) -> None:
        picker, self.picker = self.picker, None
        if picker is not None:
            picker.hide()
            picker.deleteLater()
            self.release_keyboard()   # typing in its field ends with it
            self._fit()

    def replace_row(self, old: StatRow, new: StatRow) -> None:
        """A row matched (or unmatched) by hand: swap it in place, keeping every other row's
        ticks and bounds; the results are marked stale like any filter change."""
        self.close_picker()
        if self.view is None or old not in self.view.rows:
            return
        self.view.rows[self.view.rows.index(old)] = new
        widget = self.row_widgets.pop(old.key, None)
        body = self.scroll.widget()
        if widget is None or body is None:
            return
        layout = body.layout()
        replacement = self._row_widget(new)
        replacement.setParent(body)
        layout.insertWidget(layout.indexOf(widget), replacement)
        replacement.show()
        for _header, widgets in self._sections:
            if widget in widgets:
                widgets[widgets.index(widget)] = replacement
        widget.hide()
        widget.deleteLater()
        self._changed()

    def mark_refused(self, stat_id: str) -> list[str]:
        """fix/unknown-stat: the site refused this stat id ("Unknown stat provided"). Every
        ticked row that sends it (its own stat, its fractured id or one of a count group's
        stats; an option stat 'id|option' by its id) is highlighted, never unticked: the
        refusal is usually a short hiccup on the site, and the user decides. Returns the
        texts of those rows, and of a granted skill's level chip on that stat."""
        names: list[str] = []
        if self.view is None or not stat_id:
            return names
        for row in self.view.rows:
            ids = {i for i in (row.stat_id, row.search_id, row.fractured_id, *row.stat_ids)
                   if i}
            if not row.enabled or not (stat_id in ids
                                       or stat_id in {i.partition("|")[0] for i in ids}):
                continue
            row.refused = True
            widget = self.row_widgets.get(row.key)
            if widget is not None:
                widget.text.setText(widget._html())
            names.append(row.text)
        names += [chip.text for chip in self.view.chips
                  if chip.key == f"skill:{stat_id}" and chip.enabled]
        if names:
            self._fit()
        return names

    def set_budget(self, text: str, level: str = "") -> None:
        """The line under Search (result_view.budget_view); '' hides it."""
        if (text, level) == (self.budget.text(), self.budget.property("level") or "")                 and self.budget.isVisible() == bool(text):
            return
        self.budget.setText(text)
        self.budget.setProperty("level", level)
        _restyle(self.budget)
        visible = bool(text) and self.view is not None and self.view.exchange is None
        if visible != self.budget.isVisible():
            self.budget.setVisible(visible)
            self._say_wait()
            self._fit()

    def _say_wait(self) -> None:
        """Breach: "It That Waits" above the line under Search while the site's limit holds."""
        waiting = getattr(self, "_block_left", 0) > 0 and self.budget.isVisibleTo(self)
        shown = self.wait_voice.isVisibleTo(self)
        self.wait_voice.say("wait" if waiting else "", self.window_theme)
        if shown != self.wait_voice.isVisibleTo(self) and self.isVisible():
            self._fit()

    def set_search_countdown(self, seconds: int) -> None:
        """While a Search waits for its turn (Pacing): the time left on the button."""
        self.search_button.setText(f"Waiting {seconds} s…")

    def set_search_state(self, busy: bool, ready: bool = True, tip: str = "") -> None:
        """Search runs only on a click; while one runs the button can't be pressed again."""
        was = getattr(self, "_search_state", (False, True, ""))[0]
        self._search_state = (busy, ready, tip)
        self._paint_search()
        if busy and not was and self.window_theme.frame_art:   # Breach's search glow
            breach.search_glow(self)

    def set_search_blocked(self, seconds: int) -> None:
        """1.0.2.4: while the trade site's block (or our pause) lasts, Search is disabled and
        shows the time left ("Wait 9:45"), the one countdown in the window; 0 = not
        blocked."""
        seconds = max(0, int(seconds))
        if seconds == getattr(self, "_block_left", 0):
            return
        self._block_left = seconds
        self._paint_search()
        self._say_wait()

    def _paint_search(self) -> None:
        from .result_view import countdown_text
        busy, ready, tip = getattr(self, "_search_state", (False, True, ""))
        left = getattr(self, "_block_left", 0)
        button = self.search_button
        if busy:
            button.setText("Searching…")
            button.setEnabled(False)
        elif left:
            button.setText(countdown_text(left))
            button.setEnabled(False)
            tip = ("Search comes back when the wait is over; nothing is sent to the trade "
                   "site until then.")
        else:
            problem = self.view.range_problem() if self.view is not None else ""
            button.setText("Search")
            button.setEnabled(ready and not problem)
            tip = problem or tip   # 1.0.3.1: a level chip's min above its max
        button.setToolTip(tip or ("One search and one fetch of the 10 cheapest listings, "
                                  "only when you click."))

    def update_exchange(self) -> None:
        """Redraw the exchange layout after its ExchangeView changed (price arrived)."""
        if self.view is None or self.view.exchange is None:
            return
        body = QWidget(objectName="body")
        self._exchange_body(body, self.view)
        self._set_body(body)
        self._fit()

    def _exchange_body(self, body: QWidget, view: PriceView) -> None:
        self.row_widgets, self._sections = {}, []
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 6, 6, 6)
        grid.setVerticalSpacing(6)
        ex = view.exchange
        rows = [("Unit price", ex.unit_price)]
        if ex.stack:
            rows.append((f"Stack of {ex.stack[0]}", ex.stack_value))
        for line, (name, value) in enumerate(rows):
            grid.addWidget(Label(name, objectName="info"), line, 0)
            big = Label(value, objectName="big")
            _font(big, "figureLarge", self.window_theme)
            grid.addWidget(big, line, 1, Qt.AlignmentFlag.AlignRight)
        line = len(rows)
        if ex.detail:
            grid.addWidget(Label(ex.detail, objectName="info", wordWrap=True), line, 0, 1, 2)
            line += 1
        message = Label(ex.message or "Priced on the Currency Exchange (no trade search).",
                        objectName="faint", wordWrap=True)
        grid.addWidget(message, line, 0, 1, 2)
        if not ex.known and not view.names_missing:   # else the line above says it
            grid.addWidget(self._names_hint(), line + 1, 0, 1, 2)

    def _names_hint(self) -> QWidget:
        """'Item names may be outdated. Update now?' with its button, or the update's state."""
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 2, 0, 0)
        if self.names_running or self.names_ok:
            text = self._names_state()
        elif self.names_ok is False and self.names_text:
            text = self.names_text
        else:
            text = "Item names may be outdated. Update now?"
        hint = Label(text, objectName="info", wordWrap=True)
        row.addWidget(hint, 1)
        if not self.names_running and not self.names_ok:
            button = QPushButton("Update now")
            button.setProperty("role", "secondary")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setToolTip("Updates the Currency Exchange item names (as Settings → Update "
                              "item names): recent exchange hours, the community wiki and "
                              "RePoE. Takes a few minutes; nothing is priced by itself.")
            button.clicked.connect(self.update_names_clicked.emit)
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        self.names_hint_label = hint
        return box

    def _names_state(self) -> str:
        return (f"Updating item names: {self.names_text}" if self.names_running else
                "Item names updated. Press the price-check key on the item again to price it.")

    def _show_names_line(self) -> None:
        """The line about missing item names, or how their update goes (1.0.20.8)."""
        there = self.view is not None and self.view.names_missing
        self.names_box.setVisible(there)
        if there:
            under_way = self.names_running or bool(self.names_ok)
            self.names_label.setText(self._names_state() if under_way else
                                     "Item names are missing, so currency isn't recognised by name.")
            self.names_button.setVisible(not under_way)

    def show_saved_text(self, text: str, ok: bool) -> None:
        """The result of "Save item text" (the button stays off after a save)."""
        self.saved_label.setText(text)
        self.save_text_button.setEnabled(not ok)
        self._fit()

    def set_names_update(self, text: str, running: bool, ok: bool | None) -> None:
        """The item names update's state (it runs in the app, started here or in Settings)."""
        self.names_text, self.names_running, self.names_ok = text, running, ok
        if self.view is not None and self.view.names_missing:
            self._show_names_line()
            if self.isVisible():
                self._fit()
        elif (self.isVisible() and self.view is not None and self.view.exchange is not None
                and not self.view.exchange.known):
            self.update_exchange()

    def _changed(self) -> None:
        self.results.mark_stale()   # results are for the old filters; never re-searched
        self._update_counter()
        self.chips_layout.reflow()   # a chip's label may have grown or shrunk
        self._fit()
        self._paint_search()   # 1.0.3.1: a min above a max disables Search
        self.changed.emit()

    # ---- the level chips' range panel (1.0.3.1, ui/range_panel.py) ----

    def open_range_panel(self, chip_widget: "ChipWidget") -> None:
        """A level chip was clicked: its range panel under it (a click on the same chip
        while it is open closes it: the panel's own event filter)."""
        from .range_panel import RangePanel
        if self.range_panel is None:
            self.range_panel = RangePanel(self, self.window_theme)
            self.range_panel.changed.connect(self._range_changed)
            self.range_panel.closed.connect(self._fit)   # the room it took goes back
        self.range_panel.open_for(chip_widget)
        self._fit()                    # a short window (a gem, a Barya) grows to hold it
        self.range_panel.place()

    def _range_panel_room(self) -> int:
        """While the range panel is open: the window's height that shows it whole under its
        chip (0 when it is closed)."""
        panel = self.range_panel
        if panel is None or not panel.is_open or panel.chip_widget is None:
            return 0
        chip = panel.chip_widget
        top = chip.mapTo(self, QPoint(0, chip.height() + 2)).y()
        return top + panel.sizeHint().height() + 6

    def _range_changed(self) -> None:
        widget = self.range_panel.chip_widget if self.range_panel is not None else None
        if widget is not None:
            widget.refresh()
        self._changed()

    def close_range_panel(self) -> None:
        if self.range_panel is not None:
            self.range_panel.close_panel()

    def _update_counter(self) -> None:
        view = self.view
        ticked, total = view.counts() if view is not None else (0, 0)
        # 1.0.1.12: a picked unidentified unique without stats has no "0 of 0 stats" and
        # no empty row for it: its note sits right above Search
        empty_pick = view is not None and view.picked is not None and not total
        self.counter.setVisible(not empty_pick)
        if view is None or view.exchange is not None or view.picking or empty_pick:
            self.counter.setText("")
            self.collapse_button.hide()
            return
        self.counter.setText(f"{ticked} of {total} stats")
        self.collapse_button.setVisible(bool(view.rows))
        self.collapse_button.setText("Expand ▾" if self.collapsed else "Collapse ▴")
        self.collapse_button.setToolTip(
            "Show all rows" if self.collapsed else "Show only the ticked rows")

    def set_collapsed(self, collapsed: bool) -> None:
        """Collapsed: only ticked rows (and their section headers) stay visible."""
        self.collapsed = collapsed
        for header, widgets in getattr(self, "_sections", []):
            visible = 0
            main = False   # the main line above a mod's further lines is shown
            for widget in widgets:
                show = not collapsed or widget.row.enabled
                if widget.row.extra_of:
                    widget.set_grouped(main)
                else:
                    main = show
                widget.setVisible(show)
                visible += show
            header.setVisible(visible > 0)
        self._update_counter()
        self._fit()

    def _fit(self) -> None:
        """Resize to the content (v0.54.1, the maintainer's test with Erian's Cobble, 21 stats:
        the window first grows up to the screen's height, less SCREEN_MARGIN; beyond that the
        stat rows scroll, down to MIN_SCROLL_HEIGHT, then the result rows). 1.0.13.2: a
        waystone's own properties scroll away only after the result rows gave way (on a
        1536 x 864 screen the last one, Waystone Drop Chance, was ticked and searched but
        out of sight right above Search). The rows' list is
        a fixed-height scroll area in the panel's layout above the buttons, so it always ends
        above them; the buttons, the estimate and the listings stay visible. A window whose
        bottom would leave the screen is moved up (not remembered: the place the user dragged
        it to stays). Called whenever the content changes: a new item, collapse/expand,
        chips, results."""
        body = self.scroll.widget()
        rows_height = 0
        if body is not None:
            layout = body.layout()
            layout.invalidate()   # rows shown/hidden: drop the cached height
            width = WIDTH - PANEL_MARGINS[0] - PANEL_MARGINS[2] - 8
            rows_height = (layout.totalHeightForWidth(width) if layout.hasHeightForWidth()
                           else body.sizeHint().height()) + 2
            self.scroll.setFixedHeight(max(0, rows_height))
        list_height = min(self.results.list_height(), MAX_RESULTS_HEIGHT)
        self.results.list.setFixedHeight(list_height)
        height = self._content_height()
        screen = self.screen() or QApplication.primaryScreen()
        limit = (screen.availableGeometry().height() - SCREEN_MARGIN) if screen else height
        # scrolled, the rows are as wide as the panel less the scroll bar
        scrolled = (WIDTH - PANEL_MARGINS[0] - PANEL_MARGINS[2]
                    - self.scroll.verticalScrollBar().sizeHint().width())

        def rows_give(least: int) -> None:
            nonlocal height
            now = self.scroll.height()
            give = min(height - limit, now - least)
            if body is not None and give > 0:
                self.scroll.setFixedHeight(self._row_edge(body, scrolled, now - give))
                height = self._content_height()

        kept = self._waystone_height(body, scrolled) if height > limit else 0
        rows_give(max(MIN_SCROLL_HEIGHT, kept))   # the stat rows give way first
        if height > limit and list_height:        # then the result rows
            give = min(height - limit, max(0, list_height - MIN_SCROLL_HEIGHT))
            self.results.list.setFixedHeight(list_height - give)
            height = self._content_height()
        if kept:                                  # then a waystone's properties too
            rows_give(MIN_SCROLL_HEIGHT)
        height = max(height, self._range_panel_room())
        self.setFixedHeight(height)
        if screen is not None and self.isVisible():   # its bottom stays on the screen
            area = screen.availableGeometry()
            if self.frameGeometry().bottom() > area.bottom():
                self.move(self.x(), max(area.top(), area.bottom() - self.height() + 1))

    def _waystone_height(self, body: QWidget | None, width: int) -> int:
        """The list's height that shows a waystone's own properties whole (its first
        section), laid out at `width`; 0 for any other item."""
        rows = [w for w in self.row_widgets.values()
                if w.row.section == "Waystone" and not w.isHidden()]
        if body is None or not rows:
            return 0
        layout = body.layout()
        full = (layout.totalHeightForWidth(width) if layout.hasHeightForWidth()
                else body.sizeHint().height())
        layout.setGeometry(QRect(0, 0, width, full))
        return max(w.geometry().bottom() + 1 for w in rows) + ROW_GAP

    @staticmethod
    def _row_edge(body: QWidget, width: int, height: int) -> int:
        """A scrolled list's height ending between two rows, never through one (v0.54.1: a
        half row right above Search looked as if the list ran under the buttons): the top
        of the first row that wouldn't fit whole, laid out at the measuring width."""
        layout = body.layout()
        full = (layout.totalHeightForWidth(width) if layout.hasHeightForWidth()
                else body.sizeHint().height())
        layout.setGeometry(QRect(0, 0, width, full))
        tops = [layout.itemAt(i).geometry().top() for i in range(layout.count())
                if (w := layout.itemAt(i).widget()) is not None and not w.isHidden()]
        fitting = [t for t in tops if MIN_SCROLL_HEIGHT <= t <= height]
        return max(fitting) if fitting else height

    def _content_height(self) -> int:
        """The panel's own layout (the window's layout caches the panel's old height). Every
        nested layout caches its height too (e.g. the results panel's from before its rows
        existed), and so does the parent layout's item for each of them until Qt's next event
        pass, so all of them are invalidated first (updateGeometry clears the item's cache)."""
        for child in self.panel.findChildren(QWidget):
            if child.layout() is not None:
                child.layout().invalidate()
                child.updateGeometry()
        layout = self.panel.layout()
        for i in range(layout.count()):   # and the rows nested in the panel's own layout
            nested = layout.itemAt(i).layout()   # (the min / max heads' row kept its height)
            if nested is not None:
                nested.invalidate()
        layout.invalidate()
        return (layout.totalHeightForWidth(WIDTH) if layout.hasHeightForWidth()
                else layout.totalSizeHint().height())

    # ---- closing and focus ----

    def take_keyboard(self, field: QWidget) -> None:
        """A number field was clicked: let the window take focus and activate it so the user
        can type (Windows allows it: the click was this process's own input). Stays so
        until Enter, Search (release_keyboard) or the window closes."""
        if not self.typing:
            self.typing = True
            self._set_accepts_focus(True)
        self.activateWindow()
        field.setFocus(Qt.FocusReason.MouseFocusReason)

    def _search_clicked(self) -> None:
        self.search_clicked.emit()
        self.release_keyboard()   # typing done: the focus goes back (no-op if never typed)

    def release_keyboard(self) -> None:
        """Enter in a field or Search after typing (decided by the maintainer 2026-12-06): give
        the focus up WITHOUT choosing who gets it. The window becomes non-activating again
        and is hidden and shown again at once: hiding the active window makes Windows
        activate the window below it (normally the game), and showing it again doesn't
        activate it. The tool never focuses the game window itself."""
        if not self.typing:
            return
        self.typing = False   # from here a WindowDeactivate doesn't close the window
        self._set_accepts_focus(False)
        if self.isVisible() and self.isActiveWindow():
            self.hide()
            self.show()
            self.raise_()

    def _set_accepts_focus(self, accepts: bool) -> None:
        """Changed on the native window only (QWindow.setFlag: same window, just its
        no-activate style; QWidget.setWindowFlags would recreate and hide it)."""
        handle = self.windowHandle()
        if handle is not None:
            handle.setFlag(Qt.WindowType.WindowDoesNotAcceptFocus, not accepts)

    def close_window(self) -> None:
        self.results.tooltip.hide()
        self.close_range_panel()
        self.outside_clicks.stop()
        self._retire_unique_picker()
        if self.typing:   # the next opening doesn't take focus again
            self.typing = False
            self._set_accepts_focus(False)
        if self.isVisible():
            self.hide()
            self.focus_changed.emit(False)
            self.closed.emit()

    def event(self, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.WindowActivate:
            self.focus_changed.emit(True)
        elif kind == QEvent.Type.WindowDeactivate:
            if self.typing:
                self.close_window()   # clicked outside while typing (emits focus False)
            else:
                self.focus_changed.emit(False)   # gave the focus up (release_keyboard)
        return super().event(event)

    def nativeEvent(self, event_type, message):
        """Raw mouse input while open (outside_click.py): a press outside closes it. The
        message is always passed on (Windows cleans up raw input in its default handling)."""
        if (self.outside_clicks.active and bytes(event_type) == b"windows_generic_MSG"
                and self.outside_clicks.is_outside_press(int(message))):
            QTimer.singleShot(0, self, self.close_window)
        return False, 0

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self.range_panel is not None and self.range_panel.is_open:
                self.range_panel.close_panel()   # 1.0.3.1: Escape closes the panel first
            else:
                self.close_window()
        else:
            super().keyPressEvent(event)

    # ---- drag the window by its background ----

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            self.moved.emit(self.pos())


class _FlowRows:
    """Chips in rows that wrap at the window's width (a minimal flow layout)."""

    def __init__(self, box: QWidget, width: int = WIDTH - 30):
        self.col = QVBoxLayout(box)
        self.col.setContentsMargins(0, 4, 0, 2)
        self.col.setSpacing(4)
        self.width = width
        self.widgets: list[QWidget] = []
        self._row: QHBoxLayout | None = None
        self._used = 0

    def clear(self) -> None:
        while self.col.count():
            item = self.col.takeAt(0)
            row = item.layout()
            if row is not None:
                while row.count():
                    w = row.takeAt(0).widget()
                    if w is not None:
                        w.hide()   # gone now, not only once deleted (it would overlap)
                        w.deleteLater()
        self.widgets = []
        self._row, self._used = None, 0

    def reflow(self) -> None:
        """Lay the same chips out again (after a label changed its width)."""
        widgets = self.widgets
        while self.col.count():
            row = self.col.takeAt(0).layout()
            if row is not None:
                while row.count():
                    row.takeAt(0)
                row.deleteLater()
        self.widgets, self._row, self._used = [], None, 0
        for widget in widgets:
            self.add(widget)

    def add(self, widget: QWidget) -> None:
        need = widget.sizeHint().width() + 4
        if self._row is None or self._used + need > self.width:
            self._row = QHBoxLayout()   # centred (C4)
            self._row.setSpacing(4)
            self._row.addStretch()
            self._row.addStretch()
            self.col.addLayout(self._row)
            self._used = 0
        self._row.insertWidget(self._row.count() - 1, widget)
        self._used += need
        self.widgets.append(widget)


def default_position(width: int = WIDTH) -> QPoint:
    """Right side of the primary screen, below the top edge."""
    screen = QApplication.primaryScreen()
    if screen is None:
        return QPoint(100, 120)
    area = screen.availableGeometry()
    return QPoint(area.right() - width - 60, area.top() + 120)
