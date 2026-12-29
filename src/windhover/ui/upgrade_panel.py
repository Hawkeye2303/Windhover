"""The Build page's "Find upgrades" panel (v0.47.0, the maintainer's prompt of 2026-12-09).

Over the Build page (a kit.Sheet: the page stays as it is, Close or Esc goes back). Since
v1.0.0.22 three parts: 1 your item (its card, then Keep: its own lines), 2 what to look for
(the mode, the stats to add, the floors, the price and filters, Search) and 3 the results
(this slot's searches, then the listings found, compared with the build); side by side in
a wide window, 1 | 2 over 3 in a medium one, stacked in a small one with Search pinned at
the panel's bottom. The slot and the goal sit beside the title; Edit goal puts the editor
in part 2's place. Logic lives in pob/upgrade.py, pob/goals.py and pricing/upgrade_query.py; the
PoB and trade work in ui/upgrade_service.py. Nothing here sends anything by itself: only
Search and "Load 10 more" (one click, one request) reach the trade site.

**Best mix** (v0.51.0): the second search mode. The ticked stats go into one weighted group
(each weight the gain PoB measured per point, readable; the user can change it), with a
least weighted sum; the must-have stats are also required outside it (since v0.72.0 they
are weighted too: before, they were only required).
The site then sorts by the weighted sum. "Open this search on the trade site" puts the
query (as the search sends it) into the site's address, in the browser.

**Mixes** (v0.52.0): every search of the slot is kept (in memory, until the app closes or
the build changes; at most 10, the oldest goes first) with its listings and comparisons.
A small table above the results shows each with its best gain, best gain per divine (the
result sort's value rule), the cheapest real upgrade and how many listings were checked; a
click shows its results again without a request, "Use this mix's settings" copies its stats
and filters back into the panel.
"""
from __future__ import annotations

import html
import math
from dataclasses import replace
from datetime import datetime, timezone

from PySide6.QtCore import QEvent, QMargins, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
    QStackedLayout, QVBoxLayout, QWidget,
)

from .. import regex_data
from ..pob import goals as goal_mod
from ..pob import upgrade
from ..pob.goals import AlwaysStat, Floor, Goal, Part
from ..pob.numbers import catalogue
from ..pricing import upgrade_query as uq
from . import kit
from .themes import theme_of
from .number_field import NumberField as SharedNumberField, parse_number
from ..number_format import grouped
from .widgets import DropDown, FlowLayout, Label, SearchDropDown

LEFT_MIN = 300
"""Part 1's least width at text scale 1 (it is sized to its names, v0.53.0)."""
PART2_MIN = 380
"""Part 2's least width at text scale 1: its search box in one column fits."""
RIGHT_MIN = 470
"""Part 3's least width beside the other two (text scale 1)."""
STACK_BELOW = 960
"""Parts 1 and 2 stand side by side only from this much room (× the text scale): below it
the three parts stack, as at 1024 × 640 in every theme (the maintainer's decision of 2026-12-11)."""
PART_GAP = 14
"""Between a part and the rule beside it."""
BODY_GAP = 8
"""Between the parts and the scroll bar (or the room always kept for it)."""
FREE_WIDTH = 16777215
MODE_LINES = {"normal": "Finds items with at least N of the ticked stats; the site sorts "
                        "them by the most valuable one.",
              "mix": "Ranks listings by the weighted sum of the ticked stats."}
MUST_HEAD_TIP = "Required in every result, not counted in “at least N”."
MIXES_LEGEND = ("Each row names one listing: its best value. Searching the same again "
                "refreshes the row.")
READY_TEXT = "No search yet for this slot."
PANEL_MARGIN = 16
"""Room between the panel and the window's edges (v0.53.0: the panel fills the window)."""
NAME_LINES = 2
"""A visible stat's name fits on at most this many lines in the stats column."""
MUST_WIDTH = 52
"""The Must boxes' column (v0.48.1; "Must ⓘ" since v1.0.0.22)."""
WEIGHT_WIDTH = 56
"""Best mix's Weight column (v0.51.0)."""
SUM_WIDTH = 60
SUM_TIP = ("The trade site's weighted sum for this item (Best mix): the weights × the item's "
           "values, added up. The site lists the highest sums first.")
MIX_TIP = ("Best mix: one weighted group of the ticked stats instead of “at least N”. Each "
           "weight is what Path of Building measured for your goal per point of that stat; "
           "the trade site adds up weight × value on each item and shows the highest sums "
           "first, however the stats are split. Must-have stats stay required outside the "
           "group. A straight sum: caps and requirements aren't in the site's order, so each "
           "listing is still compared with your build. Not yet confirmed on the PoE2 site.")
MIX_TOTAL_TIP = ("The least weighted sum an item needs (weight × value, added up). At first "
                 "what one weighted stat at its search minimum adds, the largest of them. "
                 "0: no minimum, the site only sorts.\nThe ≈ % beside it: what an item with "
                 "this sum would gain against yours, whose own lines make a sum too (hover "
                 "it).")
FLOORS = (("Armour", "Armour", "The item's total Armour at least this (the trade site's "
                                "Armour filter)"),
          ("Evasion", "Evasion", "The item's total Evasion at least this (the trade site's "
                                 "Evasion filter)"),
          ("EnergyShield", "Energy Shield", "The item's total Energy Shield at least this "
                                            "(the trade site's Energy Shield filter)"),
          ("DPS", "DPS", "The weapon's total DPS at least this (the trade site's Damage per "
                         "Second filter: physical + elemental DPS at the listing's own "
                         "quality): any mix of damage and attack speed that reaches it. "
                         "Pre-filled below your weapon's own DPS, so a weapon that trades "
                         "some damage for critical chance or other lines is still found; "
                         "Path of Building judges every listing afterwards"),
          ("PhysicalDPS", "Physical DPS", "The weapon's Physical DPS at least this (the trade "
                                          "site's Physical DPS filter): any mix of physical "
                                          "damage and attack speed that reaches it"),
          ("ElementalDPS", "Elemental DPS", "The weapon's Elemental DPS at least this (the "
                                            "trade site's Elemental DPS filter): any mix of "
                                            "added fire, cold and lightning damage and attack "
                                            "speed that reaches it"),
          ("CritChance", "Critical Chance", "The weapon's critical hit chance at least this "
                                            "(the trade site's Critical Chance filter)"),
          ("AttackRate", "Attacks per Second", "The weapon's attacks per second at least this "
                                               "(the trade site's Attacks per Second filter)"),
          ("Life", "Life", "At least this much total maximum Life on the item (the trade "
                           "site's pseudo stat “+# total maximum Life”)"),
          ("Sockets", "Sockets", "At least this many sockets (the trade site's “Augmentable "
                                 "Sockets”): room for your runes"))
"""v0.65.0: the minimums the panel offers for armour slots: key, label, tooltip; v0.72.0
also an attack weapon's totals; v1.0.0.10 its one DPS total first."""
FLOOR_TIPS = {key: tip for key, _word, tip in FLOORS}
FLOOR_WORDS = {"Armour": "armour", "Evasion": "evasion", "EnergyShield": "energy shield",
               "DPS": "DPS",
               "PhysicalDPS": "physical DPS", "ElementalDPS": "elemental DPS",
               "CritChance": "critical chance", "AttackRate": "attacks per second"}
REFUSED_TEXT = ("The trade site refused the Best mix search. {why} Nothing was retried. The "
                "normal search works as before.")
EMPTY_TEXT = "None of these is an upgrade for your goal."
REFILL_MS = 250
"""While listings are compared the list is built again at most this often (1.0.15.18): one
rebuild per listing took longer than Path of Building's own work."""
ESTIMATE_TIP = ("≈ An estimate: compared as it would be after you change it ({what}). "
                "Right-click → Compare with build shows the full comparison.")


def floor_number(key: str, value) -> float | None:
    """A total's pre-filled minimum: the item's number rounded down (to whole numbers;
    critical chance and attacks per second to two decimals, v0.72.0); None for none."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    if key in ("CritChance", "AttackRate"):
        return math.floor(value * 100 + 1e-6) / 100
    return float(int(value))


BRIDGE_SEARCH_TIP = ("Opens this weighted search on the trade site in your browser; the "
                     "browser extension passes its listings back here. This tool sends no "
                     "request (the site refuses it weighted searches). Only on this click.")
BRIDGE_SEARCH_NOTE = ("Opened in your browser: the browser extension passes the listings "
                      "back here (this tool sent no request).")

GAIN_WIDTH = 56
"""The Gain % and Loss % columns (fixed since v1.0.0.20: the headings sit right over them)."""
MORE_WIDTH = 24
"""A Keep line's "⋯" (its minimum, weight and Must open under it, v1.0.0.20)."""
TOTAL_SHORT = {"Armour": "Armour", "Evasion": "Evasion", "EnergyShield": "ES", "DPS": "DPS",
               "PhysicalDPS": "Phys DPS", "ElementalDPS": "Ele DPS", "CritChance": "Crit",
               "AttackRate": "Attacks/s", "Life": "Life"}
"""A total's name in a line's chip ("in DPS floor")."""
CHIP_WORDS = ("rune", "can't search", "not counted", "floor off", "plain base", "must",
              "weighted", "no weight", "at cap", "fills a gap", "note",
              *(f"in {short} floor" for short in TOTAL_SHORT.values()))
"""Every word a line's chip can show (StatLine.state_chip, note_chip, cover_chip, with
upgrade.CAP_LABEL): the chip column is as wide as the widest of them (1.0.0.38), from the
fonts only, whatever the chips show at the moment."""
LEGEND = "A chip says how a line is searched: hover it for the reason."
KEEP_TIP = ("What your build loses without each line of the item you wear now (measured by "
            "Path of Building). Ticked and Must: searched for, so an upgrade keeps them.")
ADD_TIP = ("The gain of a typical roll of each stat put on top of your item as it is, in % of "
           "your build as it is now: the same item and scale as Keep's losses. A line one of "
           "the item's totals searches, and an empty slot, are measured on a plain copy of the "
           "slot's item.")
NO_REGEX_DATA = (
    "Find upgrades needs the regex data (it lists the stats an item can have), which isn't on "
    "this PC yet. You can make it in Settings → Game data with one click; it takes about 10 "
    "minutes in the background.")
MEASURE_TIP = ("Measures every stat again with Path of Building (on your computer; nothing is "
               "sent)")
MIX_HELP = "Only listings whose weighted sum reaches this; 0 lets the site only sort."
"""The least weighted sum's one line (the maintainer's decision of 2026-12-11, v1.0.0.19)."""
WORSE_TIP = ("Worse: listings that aren't upgrades for your goal (a gain below 0.05 %, a rule "
             "broken, or no comparison). Showing them sends nothing.")
SUM_BOX_TIP = ("Best mix: the trade site's weighted sum of each listing as a column. Hidden at "
               "first: every listing's sum is in its Gain % tooltip.")


def whole(value: float) -> str:
    """A weighted sum as a whole number with grouping ("1,240"), never a decimal or an
    exponent (v1.0.0.19)."""
    return f"{round(value):,}"


PRICE_WIDTH = 110
"""The price column's least width at scale 1; it grows to the longest price shown
(v0.74.4: "2,536 div (1 mirror)" was cut at the left), up to PRICE_MAX."""
PRICE_MAX = 200


def fixed_width(widget: QWidget, base: int) -> QWidget:
    """A fixed width that grows with the panel's text (v0.53.0): `base` at scale 1, set
    again by UpgradePanel._rescale when the scale changes."""
    widget.setProperty("baseWidth", base)
    widget.setFixedWidth(base)
    return widget


def follow_scale(root: QWidget, scale: float | None = None) -> None:
    """The controls under `root` (buttons, boxes, fields, drop-downs) take the body font
    role, which follows the part's text scale (a parent's font doesn't reach children under
    the app's style sheet); fixed widths (fixed_width) are set at `scale` (default: the
    part's, from root's ancestors) (v0.53.0)."""
    from PySide6.QtWidgets import QAbstractButton
    if scale is None:
        scale = kit.font_scale_of(root)
    controls = (QAbstractButton, QLineEdit, DropDown)
    for w in [root, *root.findChildren(QWidget)]:
        if isinstance(w, controls) and not w.property("fontRole"):
            kit.font_role(w, "body")
        base = w.property("baseWidth")
        if base:
            w.setFixedWidth(round(base * scale))


def lines_width(label: QLabel, lines: int) -> int:
    """The least width at which `label`'s text wraps to at most `lines` lines (never less
    than its longest word), from its font: what the stats column gives a name."""
    fm = label.fontMetrics()
    text = label.text()
    flags = int(Qt.TextFlag.TextWordWrap)

    def height(width: int) -> int:
        return fm.boundingRect(0, 0, width, 1 << 20, flags, text).height()
    full = fm.horizontalAdvance(text) + 1
    target = height(full) + (lines - 1) * fm.lineSpacing()
    lo = max([fm.horizontalAdvance(word) for word in text.split()] or [1]) + 1
    hi = max(lo, full)
    while lo < hi:
        mid = (lo + hi) // 2
        if height(mid) <= target:
            hi = mid
        else:
            lo = mid + 1
    return hi


def _signed(value: float | None, digits: int = 1) -> str:
    if value is None:
        return ""
    if abs(value) < 0.05:
        return "±0"
    return f"{value:+.{digits}f}".replace("-", "−")


def arrows(text: str) -> str:
    """PoB's plain "->" as an arrow."""
    return text.replace(" -> ", " → ")


class NumberField(SharedNumberField):
    """A small number field (a minimum, a price, a rule's value): the app's NumberField
    (v0.59.0; empty = none, a click selects the number, no leading zeros)."""

    def __init__(self, value: float | None = None, width: int = 72, tip: str = ""):
        super().__init__(None, optional=True, decimals=2, digits=12, wheel="none",
                         tip=tip)
        fixed_width(self, width)
        self.set_value(value)

    def value(self) -> float | None:
        number = parse_number(self.text())
        return None if number is None else float(number)

    def set_value(self, value: float | None, quiet: bool = True) -> None:
        if value is not None and abs(value) >= 1e6:
            value = round(value)
        super().set_value(value, quiet)


def part_title(number: str, words: str) -> QLabel:
    """A part's small title ("1  Your item")."""
    return kit.text(f"{number}  {words}", "muted", "label")


class Note(Label):
    """A small wrapped line that takes no room while it has no text."""

    def __init__(self, role: str = "help"):
        super().__init__("")
        self.setProperty("role", role)
        kit.font_role(self, "small")
        self.setWordWrap(True)
        self.hide()

    def setText(self, value: str) -> None:   # noqa: N802
        super().setText(value)
        if self.parent() is not None:      # never shown before it has a parent (a flash)
            self.setVisible(bool(value))


class LinkLine(kit.Wrapped):
    """A link that wraps onto more lines (a button can't: a long one made its part as wide
    as its words), with quiet words after it. `clicked` on a click; `words` and `tail`
    are what it says."""
    clicked = Signal()

    def __init__(self):
        super().__init__("", "help", "small")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.words = self.tail = ""
        self.linkActivated.connect(lambda _href: self.clicked.emit())

    def set_words(self, words: str, tail: str = "") -> None:
        self.words, self.tail = words, tail
        self.render()

    def render(self) -> None:
        """Also after a theme switch: a style sheet doesn't reach an anchor's colour."""
        colour = theme_of(self).accent_hi
        text = (f'<a href="x" style="color:{colour}; text-decoration:none">'
                f'{html.escape(self.words)}</a>') if self.words else ""
        if self.tail:
            text += " " + html.escape(self.tail)
        self.setText(text)

    def click(self) -> None:
        self.clicked.emit()


class ItemCard(QFrame):
    """Part 1's card (v1.0.0.22, the plan's L6): the item worn in the slot, named once, in
    its real rarity's colour, with the rarity's word, its base, item level, quality and
    runes, and its totals as small tiles. Hovering it shows the item, like the slot list."""

    def __init__(self, panel: "UpgradePanel"):
        super().__init__()
        self.setProperty("role", "entryCard")
        self.panel = panel
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(4)
        self.name = kit.Wrapped("", "", "strong")
        self.name.setTextFormat(Qt.TextFormat.RichText)
        self.sub = kit.Wrapped("", "help", "small")
        self.tiles = kit.FlowBox(spacing=6, line_spacing=6)
        col.addWidget(self.name)
        col.addWidget(self.sub)
        col.addWidget(self.tiles)
        self.tiles.hide()
        self.tile_words: list[tuple[str, str]] = []

    def set_tiles(self, tiles: list[tuple[str, str, str]]) -> None:
        """[(label, value, tooltip)]: the item's totals, as Path of Building shows them."""
        flow = self.tiles.flow
        while flow.count():
            w = flow.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        for label, value, tip in tiles:
            tile = QFrame()
            tile.setProperty("role", "well")
            tile.setToolTip(tip)
            box = QVBoxLayout(tile)
            box.setContentsMargins(8, 3, 8, 3)
            box.setSpacing(0)
            box.addWidget(kit.text(label, "help", "label"))
            box.addWidget(kit.text(value, "", "figure"))
            flow.addWidget(tile)
            tile.show()
        self.tile_words = [(label, value) for label, value, _tip in tiles]
        self.tiles.setVisible(bool(tiles))
        flow.invalidate()
        self.tiles.updateGeometry()

    def enterEvent(self, event) -> None:   # noqa: N802
        super().enterEvent(event)
        self.panel._card_hover(True)

    def leaveEvent(self, event) -> None:   # noqa: N802
        super().leaveEvent(event)
        self.panel._card_hover(False)


# ---- the goal editor (Part 3) ---------------------------------------------------------------

class GoalEditor(QWidget):
    """What counts for the build: the goal, "Never drop below" rules and "Always search
    for" stats. Emits `changed` with every edit (the panel saves it per build)."""
    changed = Signal()

    def __init__(self, stat_texts_source):
        super().__init__()
        self._stat_texts_source = stat_texts_source
        """() -> [(trade stat id, its text)] for "Always search for" (the downloaded list)."""
        self.numbers = catalogue()
        self.metrics: dict = {}
        """The build's numbers now (a new rule's value)."""
        self.goal = Goal()
        self._quiet = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        self.mode = kit.Segmented([(m, goal_mod.MODE_LABELS[m]) for m in goal_mod.MODES])
        self.mode.changed.connect(self._mode_changed)
        col.addWidget(kit.text("What counts", "help", "label"))
        col.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignLeft)
        self.custom_box = QWidget()
        self.custom_rows = QVBoxLayout(self.custom_box)
        self.custom_rows.setContentsMargins(0, 0, 0, 0)
        self.custom_rows.setSpacing(6)
        self.add_part = kit.button("+ Add a number", "quiet",
                                   tip="Up to four of Path of Building's numbers, each with "
                                       "its importance.")
        self.add_part.clicked.connect(lambda: self._add_part())
        col.addWidget(self.custom_box)
        col.addWidget(self.add_part, 0, Qt.AlignmentFlag.AlignLeft)

        col.addWidget(kit.text("Never drop below", "help", "label"))
        self.floor_box = QWidget()
        self.floor_rows = QVBoxLayout(self.floor_box)
        self.floor_rows.setContentsMargins(0, 0, 0, 0)
        self.floor_rows.setSpacing(6)
        col.addWidget(self.floor_box)
        self.add_floor = kit.button("+ Add a rule", "quiet",
                                    tip="An item that breaks a rule is marked with the reason "
                                        "and shown at the bottom, never hidden. A new rule "
                                        "starts at your build's value now.")
        self.add_floor.clicked.connect(lambda: self._add_floor())
        col.addWidget(self.add_floor, 0, Qt.AlignmentFlag.AlignLeft)

        col.addWidget(kit.text("Always search for", "help", "label"))
        self.always_box = QWidget()
        self.always_rows = QVBoxLayout(self.always_box)
        self.always_rows.setContentsMargins(0, 0, 0, 0)
        self.always_rows.setSpacing(6)
        col.addWidget(self.always_box)
        self.add_always = kit.button("+ Add a stat", "quiet",
                                     tip="Stats from the trade site's list, always required "
                                         "in the search, even when Path of Building sees no "
                                         "gain from them.")
        self.add_always.clicked.connect(lambda: self._add_always())
        col.addWidget(self.add_always, 0, Qt.AlignmentFlag.AlignLeft)
        # v1.0.0.21: the editor takes the place of the stats while open; Done brings them back
        self.done = kit.button("Done", "", tip="Back to the stats; every change is already "
                                               "saved for this build")
        col.addSpacing(4)
        col.addWidget(self.done, 0, Qt.AlignmentFlag.AlignLeft)

    @staticmethod
    def _narrow(box: DropDown) -> DropDown:
        """A drop-down that takes the room its row has, not its longest entry's (the editor
        lives in one part of the panel since v1.0.0.21); its tooltip has the whole text."""
        box.setSizeAdjustPolicy(box.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(10)
        box.setToolTip(box.currentText())
        return box

    # ---- filling ----
    def set_goal(self, goal: Goal, metrics: dict) -> None:
        self._quiet = True
        self.goal, self.metrics = goal, dict(metrics or {})
        self.mode.set_value(goal.mode)
        for layout in (self.custom_rows, self.floor_rows, self.always_rows):
            _clear(layout)
        for part in goal.parts:
            self._add_part(part)
        for floor in goal.floors:
            self._add_floor(floor)
        for stat in goal.always:
            self._add_always(stat)
        self._quiet = False
        self._sync()

    def _number_box(self, numbers, key: str | None) -> DropDown:
        box = DropDown()
        for n in numbers:
            box.addItem(n.label + (" (lower is better)" if n.lower else ""), n.key)
        if key is not None:
            index = box.findData(key)
            box.setCurrentIndex(max(0, index))
        box.currentIndexChanged.connect(lambda _i, b=box: b.setToolTip(b.currentText()))
        return self._narrow(box)

    def _add_part(self, part: Part | None = None) -> None:
        if part is None and self.custom_rows.count() >= self.numbers.max_custom:
            return
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        box = self._number_box(self.numbers.goals(), part.key if part else None)
        weight = kit.Segmented([("low", "Low"), ("normal", "Normal"), ("high", "High")])
        weight.set_value(part.importance if part else "normal")
        remove = kit.button("×", "quiet", tip="Remove this number")
        line.addWidget(box, 1)
        line.addWidget(weight)
        line.addWidget(remove)
        row.parts = (box, weight)
        box.currentIndexChanged.connect(lambda _i: self._sync())
        weight.changed.connect(self._sync)
        remove.clicked.connect(lambda: self._remove(self.custom_rows, row))
        self.custom_rows.addWidget(row)
        follow_scale(row)
        row.show()
        if part is None:
            self._sync()

    def _add_floor(self, floor: Floor | None = None) -> None:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        box = self._number_box(self.numbers.goals(), floor.key if floor else None)
        word = kit.text("", "help", "small")
        field = NumberField(None, 110)
        remove = kit.button("×", "quiet", tip="Remove this rule")
        line.addWidget(box, 1)
        line.addWidget(word)
        line.addWidget(field)
        line.addWidget(remove)
        row.parts = (box, word, field)

        def number_changed(_i=0) -> None:
            n = self.numbers.get(box.currentData())
            word.setText("at most" if n is not None and n.lower else "at least")
            if not self._quiet:
                field.set_value(goal_mod.default_floor(box.currentData(), self.metrics))
            self._sync()
        box.currentIndexChanged.connect(number_changed)
        field.editingFinished.connect(self._sync)
        remove.clicked.connect(lambda: self._remove(self.floor_rows, row))
        self.floor_rows.addWidget(row)
        follow_scale(row)
        row.show()
        if floor is not None:
            n = self.numbers.get(floor.key)
            word.setText("at most" if n is not None and n.lower else "at least")
            field.set_value(floor.value)
        else:
            number_changed()

    def _add_always(self, stat: AlwaysStat | None = None) -> None:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        box = SearchDropDown()
        entries = self._stat_texts_source() or []
        if stat is not None and all(i != stat.id for i, _t in entries):
            entries = [(stat.id, stat.text)] + list(entries)
        for stat_id, text in entries:
            box.addItem(text, stat_id)
        if stat is not None:
            box.setCurrentIndex(max(0, box.findData(stat.id)))
        if not entries:
            box.lineEdit().setPlaceholderText("Settings → Update trade data first")
        self._narrow(box)
        field = NumberField(stat.min if stat else None, 72, tip="The least value (empty: any)")
        must = QCheckBox("Must")
        must.setChecked(stat.must if stat is not None else True)   # starts as must-have
        must.setToolTip(MUST_TIP + " Off: one of that group with the ticked stats.")
        remove = kit.button("×", "quiet", tip="Remove this stat")
        line.addWidget(box, 1)
        line.addWidget(kit.text("min", "help", "small"))
        line.addWidget(field)
        line.addWidget(must)
        line.addWidget(remove)
        row.parts = (box, field, must)
        box.setToolTip(box.currentText())      # a long stat's whole text (v0.48.2)
        box.activated.connect(lambda _i: (box.setToolTip(box.currentText()), self._sync()))
        field.editingFinished.connect(self._sync)
        must.toggled.connect(lambda _on: self._sync())
        remove.clicked.connect(lambda: self._remove(self.always_rows, row))
        self.always_rows.addWidget(row)
        follow_scale(row)
        row.show()
        if stat is None:
            self._sync()

    def _remove(self, layout, row: QWidget) -> None:
        layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._sync()

    def _mode_changed(self) -> None:
        if self.mode.value() == "custom" and self.custom_rows.count() == 0:
            self._quiet = True
            self._add_part(Part("TotalEHP"))
            self._quiet = False
        self._sync()

    # ---- reading ----
    def _rows(self, layout) -> list[QWidget]:
        out = []
        for i in range(layout.count()):
            w = layout.itemAt(i).widget()
            if w is not None and not getattr(w, "_gone", False):
                out.append(w)
        return out

    def read(self) -> Goal:
        goal = Goal(self.mode.value())
        for row in self._rows(self.custom_rows):
            box, weight = row.parts
            key = box.currentData()
            if key and all(p.key != key for p in goal.parts):
                goal.parts.append(Part(key, weight.value()))
        for row in self._rows(self.floor_rows):
            box, _word, field = row.parts
            key, value = box.currentData(), field.value()
            if key and value is not None and all(f.key != key for f in goal.floors):
                goal.floors.append(Floor(key, value))
        for row in self._rows(self.always_rows):
            box, field, must = row.parts
            stat_id = box.currentData()
            if stat_id and all(a.id != stat_id for a in goal.always):
                goal.always.append(AlwaysStat(stat_id, box.currentText(), field.value(),
                                              must.isChecked()))
        if goal.mode == "custom" and not goal.parts:
            goal.mode = "both"
        return goal

    def _sync(self) -> None:
        custom = self.mode.value() == "custom"
        self.custom_box.setVisible(custom)
        self.add_part.setVisible(custom and self.custom_rows.count() < self.numbers.max_custom)
        if self._quiet:
            return
        self.goal = self.read()
        self.changed.emit()


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w._gone = True
            w.hide()
            w.deleteLater()


# ---- one stat of the ranking ----------------------------------------------------------------

MUST_TIP = ("Must-have: always in the search with its minimum. It doesn't count towards "
            "“at least N of the ticked stats”; in Best mix it is weighted as well, so more "
            "of it ranks higher.")


class TickText(kit.Wrapped):
    """A stat's text beside its tick box: it wraps to more lines, never cut (a QCheckBox's
    own text can't wrap: "…Recharge Rat" in Gold, v0.48.2); a click on it ticks the box."""

    def __init__(self, value: str, box: QCheckBox):
        super().__init__(value, "", "body")
        self._box = box
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._line_up()

    def _line_up(self) -> None:
        """The box as tall as one line of the text, so its mark sits on the first line."""
        self._box.setFixedHeight(max(self._box.sizeHint().height() // 2,
                                     QFontMetrics(self.font()).height()))

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if getattr(self, "_box", None) is not None and event.type() in (
                QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._line_up()

    def mousePressEvent(self, event) -> None:   # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._box.isEnabled():
            self._box.toggle()
        event.accept()


def tick_cell(box: QCheckBox, label: QLabel) -> QWidget:
    """The tick box and its wrapping text side by side, the box on the first line."""
    cell = QWidget()
    line = QHBoxLayout(cell)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(6)
    line.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
    line.addWidget(label, 1)
    return cell


class Chip(Label):
    """A line's state as a small quiet tag (the theme's badge), its reason in the tooltip
    (v1.0.0.20): "weighted", "in DPS floor", "rune", "can't search". Replaces the grey line
    that took a row of its own under each stat."""

    def __init__(self, word: str = "", tip: str = ""):
        super().__init__(word)
        self.setProperty("role", "badge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if tip:
            self.setToolTip(tip)

    def set_scale(self, scale: float) -> None:
        """The badge style sets its size in px; it grows with the panel's text (v0.53.0)."""
        sheet = f"font-size: {round(11 * scale)}px;" if abs(scale - 1.0) > 1e-3 else ""
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)
            self.updateGeometry()


def note_chip(note: str) -> str:
    """A measurement's note as a chip's word (the note itself is the chip's tooltip)."""
    if "cap" in note:
        return "at cap"
    if note.startswith("covers"):
        return "fills a gap"
    return "note"


class StatLine:
    """The widgets of one stat in its grid: tick with its text, a chip for how it is
    searched, the gain (or a Keep line's loss), minimum, weight, Must. A Keep line's
    minimum, weight and Must sit in a strip under the line that its "⋯" opens (v1.0.0.20):
    the row itself is tick, line, chip and loss."""

    def __init__(self, result: upgrade.StatResult):
        self.result = result
        cand = result.candidate
        self.tick = QCheckBox()
        self.tick.setAccessibleName(cand.text)
        self.text = TickText(cand.text, self.tick)
        self.cell = tick_cell(self.tick, self.text)
        self.chip = Chip()
        self.chip.hide()         # only hidden here: shown before it has a parent, it would
        self.reason = ""         # be a window for an instant (a flash; v0.68.1)
        """Why the line is searched as it is, in words (the chip's tooltip; before v1.0.0.20
        the grey line under the stat)."""
        self.twin = ""
        """A Keep line: the suggested stat of the same trade stat it stands for (v1.0.0.26)."""
        self.gain = kit.text("", "", "figure", align=Qt.AlignmentFlag.AlignRight
                             | Qt.AlignmentFlag.AlignVCenter)
        fixed_width(self.gain, GAIN_WIDTH)
        kept = result.kind != "add"
        self.must = QCheckBox("Must" if kept else "")   # an Add line: under "Must"
        self.must.setToolTip(MUST_TIP)
        if not kept:
            fixed_width(self.must, MUST_WIDTH)
        self.minimum = NumberField(cand.minimum, 64, tip=(
            f"The least value searched (a perfect roll is {grouped(cand.best, 6)}); empty: any value"
            if cand.best is not None else "Searched for being there at all"))
        if cand.minimum is None:
            self.minimum.setEnabled(False)
        self.weight = NumberField(None, WEIGHT_WIDTH, tip=(
            "Best mix: this stat's weight, what Path of Building measured for your goal per "
            "point (readable: all weights × one power of ten). Change it to count the stat "
            "more or less; 0 leaves it out."))
        self.weight.setPlaceholderText("0")
        self.weight.hide()
        self.more = self.extra = self.weight_word = None
        self.opened = False
        """A Keep line's strip (minimum, weight, Must) is open."""
        if kept:
            self.more = kit.button("⋯", "link", tip="This line's minimum, weight and Must")
            fixed_width(self.more, MORE_WIDTH)
            self.more.clicked.connect(self.toggle_extra)
            self.extra = QWidget()
            strip = QHBoxLayout(self.extra)
            strip.setContentsMargins(24, 0, 0, 4)
            strip.setSpacing(8)
            strip.addWidget(kit.text("Min", "help", "small"))
            strip.addWidget(self.minimum)
            self.weight_word = kit.text("Weight", "help", "small")
            strip.addWidget(self.weight_word)
            strip.addWidget(self.weight)
            strip.addWidget(self.must)
            strip.addStretch(1)
            self.weight_word.hide()
            self.extra.hide()
        self.cover = ""
        """v0.69.0: "covered by Energy Shield ≥ 308" when one of the item's totals searches
        this line (it is greyed and unticked then; ticked on purpose, it is a line again)."""
        self.cover_chip = ""
        self.context = lambda: (False, 0.0)
        """() -> (Best mix is the mode, this line's weight): set by the panel."""
        self._note = result.note
        self._gain_role = ""
        self.paint_cover()

    @property
    def kept(self) -> bool:
        """A line of the current item (Keep, v0.63.0), not a suggested stat."""
        return self.result.kind != "add"

    @property
    def searchable(self) -> bool:
        cand = self.result.candidate
        return not cand.problem and bool(cand.stat_id)

    def widgets(self) -> list[QWidget]:
        """Every widget of the line that sits in the grid itself."""
        out = [self.cell, self.chip, self.gain]
        if self.kept:
            return out + [self.more, self.extra]
        return out + [self.minimum, self.weight, self.must]

    def toggle_extra(self) -> None:
        self.opened = not self.opened
        if self.extra is not None:
            self.extra.setVisible(self.opened and not self.cell.isHidden())

    def _tip(self) -> str:
        r = self.result
        m = r.measure
        if self.kept:
            bits = [f"Your item's line: {r.candidate.text}"]
            if r.counted:
                bits.append(f"Without it: DPS {_signed(-m.dps_pct(), 2)} % · EHP "
                            f"{_signed(-m.pct('TotalEHP'), 2)} % (measured by Path of "
                            "Building on your item without this line; a share of what "
                            "your build has now).")
                if m.dps_after:      # PoB's own numbers (v0.74.8, the maintainer's point 5)
                    bits.append(f"DPS {grouped(m.dps_after)} with it, "
                                f"{grouped(m.dps_before)} without.")
            if r.candidate.problem:
                bits.append(r.candidate.problem[0].upper() + r.candidate.problem[1:] + ".")
            elif r.capped:
                bits.append(upgrade.cap_tip(r))
            elif r.candidate.minimum is not None:
                bits.append(f"Searched with at least {grouped(r.candidate.minimum, 6)} "
                            f"({r.candidate.stat_text or r.candidate.template}).")
        else:
            bits = [r.candidate.stat_text or r.candidate.template,
                    f"Measured with {r.candidate.text} (a typical roll) "
                    + ("put on top of your item as it is." if r.on_worn else
                       "on a plain copy of the slot's item.")]
            if r.counted:
                bits.append(f"DPS {_signed(m.dps_pct(), 2)} % · EHP "
                            f"{_signed(m.pct('TotalEHP'), 2)} %"
                            + (" (in % of your build as it is now, like Keep)"
                               if r.on_worn or m.base is not None else ""))
            if r.counted and r.limited and r.bare is not None and r.on_top is not None:
                bits.append(self._plain_tip())
        if r.note:
            bits.append(r.note)
        return "\n".join(bits)

    def _plain_tip(self) -> str:
        """v1.0.0.18: an armour piece's own defences multiply the line."""
        r = self.result
        return (f"Counted as on a plain copy of the base (EHP "
                f"{_signed(r.bare.pct('TotalEHP'), 2)} % there): on top of your "
                f"item it would read {_signed(r.on_top, 1)}, because your item's "
                "own Armour, Evasion and Energy Shield multiply it, and a "
                "replacement rarely has as much. Its DPS part is as measured on "
                "your item.")

    def show(self, role_of, kept_by_runes: bool = False) -> None:
        """A suggested stat's gain, or a Keep line's loss (what the build loses without it,
        shown with a minus); a rune line kept by "Use my runes" quietly."""
        r = self.result
        score = r.score
        if self.kept:
            self.gain.setText(_signed(-score, 1) if r.counted else "n/a")
            self._gain_role = "help" if not r.counted or kept_by_runes else (
                "bad" if score >= 0.05 else "help")
        else:
            self.gain.setText(_signed(score, 1) if r.counted else "n/a")
            self._gain_role = role_of(score) if r.counted else "help"
        note = r.note
        if self.kept and r.kind == "rune":
            note = ("kept: “Use my runes” puts your runes into the new item" if kept_by_runes
                    else "lost with the item unless the new one gets your runes (“Use my "
                         "runes” assumes it)")
        if self.kept and r.capped:       # v1.0.0.16: a floor at the cap's value, no weight
            note = " · ".join(n for n in (upgrade.CAP_LABEL, note) if n)
            self.weight.setToolTip("At its cap: no weight. " + upgrade.cap_tip(r))
        self._note = note
        if self.kept and not self.searchable:
            for box in (self.tick, self.must):
                box.setChecked(False)
                box.setEnabled(False)
        self.paint_cover()

    @property
    def covered_now(self) -> bool:
        """Searched through the item's total: covered and not ticked on purpose."""
        return bool(self.cover) and not self.tick.isChecked()

    def set_cover(self, text: str, chip: str = "") -> None:
        self.cover, self.cover_chip = text, chip
        self.paint_cover()

    def state_chip(self) -> tuple[str, str]:
        """(the chip's word, its reason): how the line is searched as things are now."""
        r = self.result
        mix, weight = self.context()
        ticked, must = self.tick.isChecked(), self.must.isChecked()
        if self.kept and r.kind == "rune":
            return "rune", self._note
        if self.kept and not self.searchable:
            why = (r.candidate.problem or "the trade site has no stat for this line").rstrip(".")
            if self.cover:   # 1.0.0.39: what does search it (a 1.0 weapon's crit line)
                why += "; " + self.cover
            return "can't search", why
        if not r.counted:
            return "not counted", self._note or "Path of Building doesn't calculate this line"
        if self.kept and r.capped:
            return upgrade.CAP_LABEL, upgrade.cap_tip(r)
        if self.covered_now:
            return (self.cover_chip or "floor off"), (
                self.cover + ": the search asks for the item's total, so any mix of lines "
                "that reaches it is found. Tick this line to search it as a line as well")
        if not self.kept and r.limited and r.bare is not None and r.on_top is not None:
            return "plain base", self._plain_tip()
        if ticked and must:
            low = self.minimum.value()
            return "must", ("required in every result"
                            + (f", at least {grouped(low, 6)}" if low is not None else "")
                            + (": not counted in “at least N”" if not mix
                               else "; weighted as well" if weight > 0 else ""))
        if ticked and mix:
            if weight > 0:
                return "weighted", (f"counts in the weighted sum with weight "
                                    f"{grouped(weight, 6)} per point")
            return "no weight", ("ticked, but without a weight (no gain measured): left out "
                                 "of the weighted sum")
        if self._note:
            return note_chip(self._note), self._note
        return "", ""

    def paint_cover(self) -> None:
        """The chip, the greying and the tooltips for the line as it is searched now."""
        covered = self.covered_now
        self.reason = " · ".join(n for n in ((self.cover if covered else ""), self._note)
                                 if n)
        word, why = self.state_chip()
        self.chip.setText(word)
        self.chip.setToolTip(why[:1].upper() + why[1:] + ("." if why and why[-1] not in ".)"
                                                          else ""))
        self.chip.setVisible(bool(word) and not self.cell.isHidden())
        kit.set_prop(self.gain, "role", "help" if covered else self._gain_role)
        kit.set_prop(self.text, "role", "help" if covered else "")
        tip = self._tip()
        if self.cover and covered:
            tip += ("\n" + self.cover[0].upper() + self.cover[1:] + ": the search asks for the "
                    "item's total, so any mix of lines that reaches it is found. Tick this "
                    "line to search it as a line as well.")
        elif self.cover.startswith("covered by"):
            # ticked: a line (weighted in Best mix) and a total (v0.74.7)
            tip += ("\nSearched as a line (weighted in Best mix) and, through the item's "
                    "total, as a minimum: " + self.cover + ".")
        elif self.cover:          # ticked, its total not (v1.0.0.10: the crit line at first)
            tip += ("\nSearched as a line (weighted in Best mix). Its total isn't a minimum: "
                    + self.cover + ".")
        elif self._note and self._note != self.result.note:
            tip += "\n" + self._note[0].upper() + self._note[1:] + "."   # a rune, a cap
        if self.twin:
            tip += "\n" + self.twin + "."
        self.tick.setToolTip(tip)
        self.text.setToolTip(tip)


# ---- one listing ----------------------------------------------------------------------------

FROM_BROWSER = "from browser"
FROM_BROWSER_TIP = ("Found by the search in your browser and passed on by the browser "
                    "extension; this tool sent no request for it.")


class ListingRow(QFrame):
    """One listing: its name, what is assumed (≈) or broken (⚠), its price, the gain for
    the goal and its value; ↗ opens it on the trade site, a right-click offers "Compare
    with build". The item tooltip shows on hover (the price window's)."""

    def __init__(self, result: upgrade.ListingResult, row, panel: "UpgradePanel"):
        super().__init__()
        self.setProperty("role", "pickRow")
        self.result, self.row, self.panel = result, row, panel
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(2)
        # the same columns as the heading (columns_head); the note goes under the grid, not
        # across it: spanning the columns, it kept a hidden Sum's gap in rows with a note
        # only, so their numbers sat a gap left of the others' and the headings (v0.52.1)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        outer.addLayout(grid)
        self.name = kit.Wrapped("", "", "body")   # wraps, never cut (v0.48.2)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        self.price = kit.text("", "", "figure", align=right)
        self.gain = kit.text("", "", "figure", align=right)
        self.value = kit.text("", "help", "figure", align=right)
        self.sum = kit.text("", "help", "figure", align=right)
        for w, width in ((self.price, PRICE_WIDTH), (self.gain, 72), (self.value, 72),
                         (self.sum, SUM_WIDTH)):
            fixed_width(w, width)
        self.open = kit.button("↗", "link", tip="Opens this listing on the trade site in your "
                                               "browser (only on this click).")
        fixed_width(self.open, 28)
        self.open.clicked.connect(lambda: panel.app.open_listing(row.listing,
                                                                 panel.ticked_ids()))
        keep = self.open.sizePolicy()     # a listing without a seller keeps the ↗'s room,
        keep.setRetainSizeWhenHidden(True)   # so its numbers stay under their headings
        self.open.setSizePolicy(keep)
        if not row.listing.seller:   # only hidden here (shown without a parent: a flash)
            self.open.hide()
        self.note = kit.text("", "help", "small", wrap=True)
        base = Qt.AlignmentFlag.AlignBaseline
        grid.addWidget(self.name, 0, 0, base)
        grid.addWidget(self.price, 0, 1, base)
        grid.addWidget(self.gain, 0, 2, base)
        grid.addWidget(self.value, 0, 3, base)
        grid.addWidget(self.sum, 0, 4, base)
        grid.addWidget(self.open, 0, 5, base)
        grid.setColumnStretch(0, 1)
        if row.listing.source == "browser":   # v0.74.0: passed on by the browser extension
            tag = Label(FROM_BROWSER)
            tag.setProperty("role", "badge")
            tag.setToolTip(FROM_BROWSER_TIP)
            outer.addWidget(tag, 0, Qt.AlignmentFlag.AlignLeft)
        outer.addWidget(self.note)
        self.refresh()

    def refresh(self) -> None:
        r, row = self.result, self.row
        listing = row.listing
        name = listing.item_name or listing.item_type or "?"
        if listing.item_name and listing.item_type and listing.item_type not in name:
            name += f" · {listing.item_type}"
        mark = "⚠ " if r.broken else ("≈ " if r.assumed else "")
        self.name.setText(mark + name)
        main, asked = row.shown
        self.price_full = main if not asked else f"{main} ({asked})"
        self.price_short = main          # when the full one is wider than PRICE_MAX
        self.price.setText(self.price_full)
        self.price.setToolTip(f"Listed for {row.price}" + (f" ≈ {main}" if asked else "")
                              + (" · in person" if row.in_person else ""))
        if r.measure is None and not r.problem:
            self.gain.setText("…")
            self.gain.setProperty("role", "help")
        elif r.problem:
            self.gain.setText("n/a")
            self.gain.setProperty("role", "help")
        else:
            self.gain.setText(_signed(r.gain))
            self.gain.setProperty("role", "bad" if r.broken else self.panel.role_of(r.gain))
        kit.restyle(self.gain)
        if r.value is not None:
            self.value.setText(upgrade.value_text(r.value))
            self.value.setToolTip(self.panel.value_tip())
        else:   # a blank cell looked like a missing number
            self.value.setText("" if r.measure is None and not r.problem else "–")
            # v1.0.0.24: a price in another currency is converted like everywhere else; only
            # a currency the exchange hour has no rate for stays without a value
            why = (f"No Currency Exchange rate for {listing.currency} orbs in this hour, so "
                   f"{row.price} can't be put in divines: no %/div.\n" if row.no_rate else
                   "No Currency Exchange rates for this league yet: no %/div.\n"
                   if self.panel.convert is None and listing.amount is not None else
                   "Value is worked out for upgrades with a price only.\n")
            self.value.setToolTip(why + self.panel.value_tip())
        t = theme_of(self)
        notes = []
        if r.broken:
            notes.append(f'<span style="color:{t.bad}">Breaks your rule: '
                         f'{html.escape("; ".join(r.broken))}</span>')
        if r.assumed:
            notes.append("≈ Assumed: " + html.escape("; ".join(arrows(a) for a in r.assumed)))
        if r.problem:
            notes.append(html.escape(r.problem))
        self.note.setTextFormat(Qt.TextFormat.RichText)
        self.note.setText(" · ".join(notes))
        self.note.setVisible(bool(notes))
        self.gain.setToolTip(self._gain_tip())
        total = listing.weight_sum
        self.sum.setVisible(self.panel.sums_shown)
        self.sum.setText(whole(total) if total is not None else "–")
        self.sum.setToolTip(SUM_TIP)

    def _gain_tip(self) -> str:
        r = self.result
        if r.problem:
            return r.problem
        if r.measure is None:
            return "Comparing with your build…"
        m = r.measure
        tip = (f"For your goal: {_signed(r.gain, 2)} %\nDPS {_signed(m.dps_pct(), 2)} % · "
               f"EHP {_signed(m.pct('TotalEHP'), 2)} %")
        if r.assumed:
            tip += "\n" + ESTIMATE_TIP.format(what="; ".join(arrows(a) for a in r.assumed))
        for note in r.notes:   # why the switches changed nothing (a corrupted item)
            tip += "\n" + arrows(note[0].upper() + note[1:]) + "."
        total = self.row.listing.weight_sum
        if total is not None:   # Best mix (v0.51.0): the site's own sum
            own = self.panel.sum_own()   # v1.0.0.25: against your item's own sum
            straight = (total - own) / self.panel.sum_scale()
            tip += (f"\nThe trade site's weighted sum: {whole(total)} (yours: {whole(own)}; "
                    f"≈ {_signed(straight)} % as a straight sum of the weights)")
        return tip

    def enterEvent(self, event) -> None:   # noqa: N802
        if self.row.listing.item:
            self.panel.tooltip().show_item(dict(self.row.listing.item), self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802
        self.panel.tooltip().hide()
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:   # noqa: N802
        self.panel.tooltip().hide()
        menu = self.panel.row_menu(self)
        menu.exec(event.globalPos())
        menu.deleteLater()


# ---- one search kept in the Mixes table (v0.52.0) ------------------------------------------

# one listing per row since v1.0.0.14: its best (by value), with that listing's own numbers
BEST_TIP = ("Each search's best listing: the one with the best value (gain per divine by the "
            "Value rule). This column is its gain for your goal in %; Price and %/div beside "
            "it belong to the same listing. Without prices the listing with the largest "
            "gain. A row's tooltip also names the largest gain and the cheapest upgrade.")
MIX_COLUMNS = (("Best", 64, BEST_TIP),
               ("Price", 80, "The best listing's price"),
               ("%/div", 64, ""),
               ("Checked", 56, "Listings compared with your build, of those fetched"))
BEST_MARK = "★ "
MIX_GAP = 8          # between the Mixes table's columns (rows and heading)
MIX_NAME_MIN = 150   # less room than this for a name: the numbers go on a second line


class ModeTag(Chip):
    """A mix's search mode as a small quiet tag ("Best mix", "Normal"), the theme's badge
    style; as wide as the widest mode's word, so the names after it line up (v0.52.1)."""

    def __init__(self, mode: str):
        super().__init__(uq.MODE_LABELS.get(mode, mode),
                         "Searched as a weighted Best mix" if mode == "mix"
                         else "Searched as a normal search")

    def _wider(self, size):
        fm = self.fontMetrics()
        extra = (max(fm.horizontalAdvance(w) for w in uq.MODE_LABELS.values())
                 - fm.horizontalAdvance(self.text()))
        return size.grownBy(QMargins(0, 0, max(0, extra), 0))

    def sizeHint(self):   # noqa: N802
        return self._wider(super().sizeHint())

    def minimumSizeHint(self):   # noqa: N802
        return self._wider(super().minimumSizeHint())


def time_of_day() -> str:
    """Now as "14:32" (local time), for a kept search's tooltip."""
    return datetime.now().strftime("%H:%M")


def mix_when(mix: upgrade.Mix) -> str:
    """When a kept search was last run, in words."""
    if not mix.at:
        return ""
    who = " by your browser" if mix.browser else ""
    if mix.runs > 1:
        return (f"Searched again {mix.at}{who} ({mix.runs} times): the row shows the "
                "latest run.")
    return f"Searched {mix.at}{who}."


def listing_name(listing) -> str:
    """A listing's name as the results show it ("Gale Knuckle · Grand Mitts")."""
    name = getattr(listing, "item_name", "") or getattr(listing, "item_type", "") or "?"
    kind = getattr(listing, "item_type", "")
    if getattr(listing, "item_name", "") and kind and kind not in name:
        name += f" · {kind}"
    return name


class MixRow(QFrame):
    """One kept search: its name, then ONE listing's numbers (v1.0.0.14), its best by value:
    that listing's gain, price and gain per divine, and the listings checked; a click shows
    its results again (from memory), ↗ opens its query on the trade site."""

    def __init__(self, mix: upgrade.Mix, summary: upgrade.MixSummary, best: bool,
                 chosen: bool, panel: "UpgradePanel"):
        super().__init__()
        self.setProperty("role", "pickRow")
        self.setProperty("chosen", chosen)
        self.mix, self.panel = mix, panel
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grid = QGridLayout(self)   # one baseline for the tag, the name and the numbers
        self.grid.setContentsMargins(6, 3, 6, 3)
        self.grid.setHorizontalSpacing(MIX_GAP)
        self.grid.setVerticalSpacing(2)
        # the mode's tag, then the name (the best one's with ★ before it): the tags line up
        # from row to row
        self.tag = ModeTag(mix.mode)
        self.tag.set_scale(panel.scale)
        self.name = kit.Wrapped((BEST_MARK if best else "") + mix.name,
                                "accent" if best else "", "body")
        tip = mix.tip
        if best:
            tip = ("The best mix by value: its best listing gives the most gain per divine "
                   "of all this slot's searches.\n" + tip)
        when = mix_when(mix)
        self.name.setToolTip(tip + ("\n" + when if when else "")
                             + "\nClick: show its listings again (no new request).")
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        g = summary.gain
        price = self.price_of(summary.best)
        cells = ((_signed(g) if g is not None else "–",
                  panel.role_of(g) if g is not None else "help"),
                 (price or "–", "" if price else "help"),
                 (upgrade.value_text(summary.value),
                  "" if summary.value is not None else "help"),
                 (f"{summary.checked} of {summary.shown}", "help"))
        self.cells = []
        for (value, role), (_head, width, _tip) in zip(cells, MIX_COLUMNS):
            label = kit.text(value, role, "figure", align=right)
            fixed_width(label, width)
            self.cells.append(label)
        about = self.about(summary)
        if about:
            self.name.setToolTip(self.name.toolTip() + "\n" + about)
            self.cells[0].setToolTip(about)
            self.cells[1].setToolTip(about)
        self.cells[2].setToolTip((about + "\n\n" if about else "") + panel.value_tip())
        self.open = kit.button("↗", "link", tip="Opens this search on the trade site in your "
                                               "browser (the query as it was sent; only on "
                                               "this click)")
        fixed_width(self.open, 28)
        self.open.clicked.connect(lambda: panel.open_mix(mix))
        self.two_lines = None
        self._arrange(False)

    def price_of(self, result) -> str:
        """A listing's price as its row in the results shows it ("12 ex"); "" without one."""
        if result is None:
            return ""
        row = next((r for r in self.mix.rows if r.listing is result.listing), None)
        if row is not None and getattr(row.listing, "amount", None) is not None:
            return row.shown[0]
        return f"{result.price:.2f}" if result.price else ""

    def said(self, result) -> str:
        """One listing in words: "+5.5 % Gale Knuckle · Grand Mitts, 12 ex"."""
        price = self.price_of(result)
        return (f"{_signed(result.gain)} % {listing_name(result.listing)}"
                + (f", {price}" if price else ""))

    def about(self, summary: upgrade.MixSummary) -> str:
        """The row's listings in words: its best (the numbers shown), the largest gain and
        the cheapest upgrade, each with its own listing."""
        if summary.best is None:
            return ""
        how = ("by value" if summary.value is not None
               else "the largest gain: none has a value yet")
        lines = [f"Best listing ({how}): {self.said(summary.best)}"
                 + (f", {upgrade.value_text(summary.value)} %/div"
                    if summary.value is not None else "")]
        if summary.top_gain is not None and summary.top_gain is not summary.best:
            lines.append(f"Highest gain: {self.said(summary.top_gain)}")
        if summary.cheapest is not None and summary.cheapest is not summary.best:
            lines.append(f"Cheapest upgrade: {self.said(summary.cheapest)}")
        return "\n".join(lines)

    def _fixed(self) -> int:
        """The room everything but the name takes on one line."""
        m = self.grid.contentsMargins()
        widths = [self.tag.sizeHint().width()] + [c.width() for c in self.cells] + [
            self.open.width()]
        return m.left() + m.right() + sum(widths) + MIX_GAP * len(widths)

    def _arrange(self, two_lines: bool) -> None:
        """One line: tag, name, numbers, ↗. Too narrow for a name of MIX_NAME_MIN (the Gold
        theme at 1280 wide): the tag and the name over the whole row, the numbers and ↗ on
        a second line, still under their headings (v0.52.1)."""
        if two_lines == self.two_lines:
            return
        self.two_lines = two_lines
        grid = self.grid
        widgets = [self.tag, self.name, *self.cells, self.open]
        for w in widgets:
            grid.removeWidget(w)
        base = Qt.AlignmentFlag.AlignBaseline
        last = 2 + len(self.cells)          # the ↗'s column
        grid.addWidget(self.tag, 0, 0, base)
        grid.addWidget(self.name, 0, 1, 1, last if two_lines else 1, base)
        for i, cell in enumerate(self.cells):
            grid.addWidget(cell, 1 if two_lines else 0, 2 + i, base)
        grid.addWidget(self.open, 1 if two_lines else 0, last, base)
        grid.setColumnStretch(1, 1)
        # lay out now: a re-arrangement from inside a resize waited for a layout pass that
        # never came (the widgets stayed where they were); the parent learns the new height
        grid.invalidate()
        grid.activate()
        self.updateGeometry()

    def _check(self) -> None:
        """One line or two, from the row's width and its parts' sizes in the theme's style
        (polished first: unstyled, the tag measured smaller and a squeezed row kept one
        line). Depends on the width and the sizes only, never on the arrangement: no loop."""
        self.tag.ensurePolished()
        self.name.ensurePolished()
        want = self.width() - self._fixed() < min(
            round(MIX_NAME_MIN * self.panel.scale),
            self.name.fontMetrics().horizontalAdvance(self.name.text()))
        if want != self.two_lines:
            self._arrange(want)

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._check()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:   # a theme switch changes the sizes
            self._check()
        return super().event(event)

    def mousePressEvent(self, event) -> None:   # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.panel.show_mix(self.mix)
        event.accept()

    def contextMenuEvent(self, event) -> None:   # noqa: N802
        menu = self.panel.mix_menu(self.mix)
        menu.exec(event.globalPos())
        menu.deleteLater()


# ---- the panel -------------------------------------------------------------------------------

class SlotDropDown(DropDown):
    """The panel's slot list (v0.67.0): says when its list closes and when the mouse
    enters or leaves the closed box, for the item tooltip."""
    list_closed = Signal()
    hover_changed = Signal(bool)

    def hidePopup(self) -> None:   # noqa: N802
        super().hidePopup()
        self.list_closed.emit()

    def showPopup(self) -> None:   # noqa: N802
        self.hover_changed.emit(False)   # the closed box's tooltip goes; the rows' come
        super().showPopup()

    def enterEvent(self, event) -> None:   # noqa: N802
        super().enterEvent(event)
        self.hover_changed.emit(True)

    def leaveEvent(self, event) -> None:   # noqa: N802
        super().leaveEvent(event)
        self.hover_changed.emit(False)

class UpgradePanel(kit.Sheet):
    """Find upgrades over the Build page. Since v0.53.0 it fills the window (a small
    margin) and its text grows with the window by the Build page's rule (kit.text_scale),
    worked out from the sheet's size only. Since v1.0.0.22 three parts (your item | what to
    look for | results) in one of three arrangements, chosen from the sheet's width and
    the two first parts' needs (their visible names on NAME_LINES lines): never from a
    size the layout produced (v0.44.2's rule)."""
    COVER = True   # nothing of the Build page beside or below the panel (v0.52.1)

    def __init__(self, page: QWidget, app):
        super().__init__(page, "Find upgrades")
        self.app = app
        self.details = None
        self.targets: dict[str, upgrade.SlotTarget] = {}
        self.target: upgrade.SlotTarget | None = None
        self.goal = Goal()
        self.stat_results: list[upgrade.StatResult] = []
        self.skipped: list[upgrade.Candidate] = []
        self.stat_lines: dict[str, StatLine] = {}
        self.keep_results: list[upgrade.StatResult] = []   # Keep (v0.63.0): the item's lines
        self.covered: dict[str, tuple] = {}    # line key -> the totals that search it (v0.69.0)
        self.capped: set[str] = set()          # Keep lines at their cap for the goal (v1.0.0.16)
        self.twins: dict[str, str] = {}        # Add key -> Keep key of one trade stat (v1.0.0.26)
        self.keep_lines: dict[str, StatLine] = {}
        self.ticks: dict[str, bool] = {}
        self.musts: dict[str, bool] = {}       # Must per suggested stat (v0.48.1), in memory
        self._count_choice: int | None = None  # the user's "at least N" (None: the default)
        self.minimums: dict[str, float | None] = {}
        self.listings: list[upgrade.ListingResult] = []
        self.rows: list = []
        self.check = None
        self.convert = None
        self.value_floor = None   # the slot's price floor of the Value rule (slot_floor)
        self.sort = "gain"
        self.searched_ticked: tuple[str, ...] = ()
        self._tooltip = None
        self._plain_metrics: dict = {}
        self.mode = "normal"                   # Best mix (v0.51.0): "mix"
        self.measured = upgrade.MixWeights()
        self.weights: dict[str, float | None] = {}   # the user's weights (in memory)
        self.min_total: float | None = None    # the user's least sum (None: the default)
        self.searched_mode = "normal"
        self.shown_mix: upgrade.Mix | None = None   # the kept search shown (v0.52.0)
        self._pending: tuple | None = None           # (name, tip, settings, mode, target)
        self.refill_timer = QTimer(self, singleShot=True, interval=REFILL_MS)
        self.refill_timer.timeout.connect(lambda: self._refill())
        self.scale = 1.0                       # the text's growth with the window (v0.53.0)
        self.show_all = False                  # "Show N more stats" open (v0.53.0)
        self.show_worse = False                # worse listings shown (v0.64.0)
        self.more_fetches = 0                  # "Load 10 more" fetches of this search
        self._kept: set[str] = set()           # stats the user changed: always shown
        self.show_keep_all = False             # Keep's lines without an effect open (v1.0.0.20)

        # ---- the header: the slot and the goal beside the title (v1.0.0.22) ----
        self.slot_box = SlotDropDown()
        self.slot_box.activated.connect(lambda _i: self.open_for(self.slot_box.currentData()))
        # v0.67.0: the item's tooltip on a hovered row of the list and on the chosen slot
        self.slot_box.highlighted.connect(self._slot_hovered)
        self.slot_box.list_closed.connect(self._hide_slot_tip)
        self.slot_box.hover_changed.connect(self._slot_box_hover)
        self._slot_tip = None                  # ui/inventory.ItemTip, made on first hover
        self.goal_word = kit.text("Goal", "help", "label")
        self.goal_chip = Chip()
        self.goal_button = kit.button("Edit goal", "link",
                                      tip="What counts for this build, rules it must keep, "
                                          "stats to always search for (saved per build)")
        self.goal_button.clicked.connect(self._toggle_goal)
        head = self.heading.parentWidget()     # the sheet's title row: title … Close
        middle = Qt.AlignmentFlag.AlignVCenter
        for at, w in enumerate((kit.text("Slot", "help", "label"), self.slot_box,
                                self.goal_word, self.goal_chip, self.goal_button), start=1):
            head.row.insertSpacing(2 * at - 1, 18 if at in (1, 3) else 8)
            head.row.insertWidget(2 * at, w, 0, middle)
        # why nothing can be searched (no build, no slot): the one line of the body then
        self.item_line = kit.text("", "", "body", wrap=True)
        self.item_line.hide()
        self.column.addWidget(self.item_line)

        # ---- part 1: your item (its card, then Keep: its own lines) ----
        p1 = self.part1 = QWidget()
        c1 = self.part1_col = QVBoxLayout(p1)
        c1.setContentsMargins(0, 0, 0, 0)
        c1.setSpacing(8)
        c1.addWidget(part_title("1", "Your item"))
        self.card = ItemCard(self)
        c1.addWidget(self.card)
        self._worn: dict = {}                  # the worn item's numbers (the card's tiles)
        self.stats_status = kit.Wrapped("", "help", "small")
        self.cancel_button = kit.button("Cancel", "quiet")
        self.cancel_button.clicked.connect(self.cancel_rank)
        # how many stats were measured and how long it took: in its tooltip (v1.0.0.19)
        self.retry_button = kit.button("↻ Measure again", "link", tip=MEASURE_TIP)
        self.retry_button.clicked.connect(lambda: self._start_rank(force=True))
        status = QHBoxLayout()
        status.setContentsMargins(0, 0, 0, 0)
        status.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignTop)
        status.addWidget(self.cancel_button, 0, Qt.AlignmentFlag.AlignTop)
        status.addWidget(self.stats_status, 1)
        self.regex_data_button = kit.button("Go to Update regex data", "primary")
        self.regex_data_button.clicked.connect(lambda: self.app.show_regex_data_setting())
        self.regex_data_button.hide()
        self.app.regex_data_task.changed.connect(self._regex_data_changed)
        c1.addLayout(status)
        c1.addWidget(self.regex_data_button, 0, Qt.AlignmentFlag.AlignLeft)
        # Keep: the item's own lines (tick, line, chip, loss; v1.0.0.20)
        self.keep_box = QWidget()
        kc = self.keep_col = QVBoxLayout(self.keep_box)
        kc.setContentsMargins(0, 4, 0, 0)
        kc.setSpacing(4)
        khead = QHBoxLayout()
        khead.setContentsMargins(0, 0, 0, 0)
        khead.setSpacing(10)
        keep_title = kit.Wrapped("Keep · what you lose without each line", "", "strong")
        # v1.0.0.28: the chips' legend is the heading's tooltip, not a line of its own
        keep_title.setToolTip(KEEP_TIP + "\n" + LEGEND)
        self.keep_title = keep_title
        khead.addWidget(keep_title, 1)
        loss_head = kit.text("Loss %", "help", "label", align=Qt.AlignmentFlag.AlignRight,
                             tip=KEEP_TIP)
        fixed_width(loss_head, GAIN_WIDTH)
        khead.addWidget(loss_head, 0, Qt.AlignmentFlag.AlignBottom)
        room = fixed_width(QWidget(), MORE_WIDTH)      # the "⋯" column
        room.setFixedHeight(1)
        khead.addWidget(room)
        kc.addLayout(khead)
        self.keep_grid_box = QWidget()
        self.keep_grid = QGridLayout(self.keep_grid_box)
        self.keep_grid.setContentsMargins(0, 0, 0, 0)
        self.keep_grid.setHorizontalSpacing(10)
        self.keep_grid.setVerticalSpacing(4)
        self.keep_grid.setColumnStretch(0, 1)
        kc.addWidget(self.keep_grid_box)
        # the lines without an effect for the goal (±0, n/a) and the runes "Use my runes"
        # keeps, behind one link (v1.0.0.20) that wraps; the runes' words after it
        self.more_keep = LinkLine()
        self.more_keep.clicked.connect(self._toggle_more_keep)
        self.more_keep.hide()
        kc.addWidget(self.more_keep)
        self.keep_box.hide()
        c1.addWidget(self.keep_box)
        c1.addStretch(1)

        # ---- part 2: what to look for, or the goal editor while it is open (v1.0.0.21).
        # The stack is on its holder before it is filled, and the holder is never shown
        # without a parent: no window flashes (v0.37.1) ----
        p2 = self.part2 = QWidget()
        self.look_stack = QStackedLayout(p2)
        self.look_stack.setContentsMargins(0, 0, 0, 0)
        self.look_page = QWidget()
        self.look_stack.addWidget(self.look_page)
        self.editor = GoalEditor(self._stat_texts)
        self.editor.changed.connect(self._goal_edited)
        self.editor.done.clicked.connect(self.close_goal)
        self.editor_page = QWidget()
        ec = QVBoxLayout(self.editor_page)
        ec.setContentsMargins(0, 0, 0, 0)
        ec.setSpacing(8)
        ec.addWidget(part_title("2", "Your goal"))
        ec.addWidget(self.editor)
        ec.addStretch(1)
        self.look_stack.addWidget(self.editor_page)
        lc = self.look_col = QVBoxLayout(self.look_page)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.setSpacing(8)
        lc.addWidget(part_title("2", "What to look for"))
        # the mode at the top of the part it changes, with what it does in one line
        self.mode_box = kit.Segmented([(m, uq.MODE_LABELS[m]) for m in uq.MODES])
        self.mode_box.button("normal").setToolTip(
            "At least N of the ticked stats, the cheapest first")
        self.mode_box.button("mix").setToolTip(MIX_TIP)
        self.mode_box.changed.connect(self._mode_changed)
        self.mode_line = kit.Wrapped(MODE_LINES["normal"], "help", "small")
        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(12)
        mode_row.addWidget(self.mode_box, 0, Qt.AlignmentFlag.AlignTop)
        mode_row.addWidget(self.mode_line, 1)
        lc.addLayout(mode_row)
        # Add: the stats that would help
        head = QHBoxLayout()
        head.setContentsMargins(0, 4, 0, 0)
        head.setSpacing(10)
        add_title = kit.Wrapped("Add · stats that would help", "", "strong")
        add_title.setToolTip(ADD_TIP + "\n" + LEGEND)
        self.add_title = add_title
        head.addWidget(add_title, 1)
        bottom = Qt.AlignmentFlag.AlignBottom
        gain_head = kit.text("Gain %", "help", "label", align=Qt.AlignmentFlag.AlignRight)
        gain_head.setToolTip("The gain for your goal of a typical roll, in % points; "
                             "resistances and attributes you are missing count beside it")
        fixed_width(gain_head, GAIN_WIDTH)
        head.addWidget(gain_head, 0, bottom)
        self.min_head = kit.text("Min", "help", "label", align=Qt.AlignmentFlag.AlignRight)
        fixed_width(self.min_head, 64)
        head.addWidget(self.min_head, 0, bottom)
        self.weight_head = kit.text("Weight", "help", "label",
                                    align=Qt.AlignmentFlag.AlignRight)
        self.weight_head.setToolTip("Best mix: each stat's weight in the weighted sum")
        fixed_width(self.weight_head, WEIGHT_WIDTH)
        self.weight_head.hide()
        head.addWidget(self.weight_head, 0, bottom)
        must_head = kit.text("Must ⓘ", "help", "label")
        must_head.setToolTip(MUST_HEAD_TIP + "\n" + MUST_TIP)
        fixed_width(must_head, MUST_WIDTH)
        head.addWidget(must_head, 0, bottom)
        self.stats_head = QWidget()
        self.stats_head.setLayout(head)
        lc.addWidget(self.stats_head)
        self.stats_grid_box = QWidget()
        self.stats_grid = QGridLayout(self.stats_grid_box)
        self.stats_grid.setContentsMargins(0, 0, 0, 0)
        self.stats_grid.setHorizontalSpacing(10)
        self.stats_grid.setVerticalSpacing(4)
        self.stats_grid.setColumnStretch(0, 1)
        lc.addWidget(self.stats_grid_box)
        # the stats without a gain for the goal (capped resistances, lines PoB doesn't
        # calculate) behind one link (v0.53.0)
        self.more_stats = kit.button("", "link")
        self.more_stats.clicked.connect(self._toggle_more_stats)
        self.more_stats.hide()
        lc.addWidget(self.more_stats, 0, Qt.AlignmentFlag.AlignLeft)
        self.skipped_line = kit.text("", "help", "small", wrap=True)
        self.skipped_line.hide()
        lc.addWidget(self.skipped_line)
        # Floors: the item's totals as minimums (v0.65.0), pre-filled with the item worn
        # now. The ticked ones show with their fields; the others wait in one link
        # ("Physical DPS, Critical Chance, Sockets: off") that opens the row (v1.0.0.22)
        self.floor_boxes: dict[str, tuple[QCheckBox, NumberField]] = {}
        self.floor_holders: dict[str, QWidget] = {}
        self.floor_notes: dict[str, QLabel] = {}
        self.floors_open = False
        self.floors_row = QWidget()
        fc = QVBoxLayout(self.floors_row)
        fc.setContentsMargins(0, 4, 0, 0)
        fc.setSpacing(6)
        floors_title = kit.Wrapped("Floors · the trade site's item totals", "", "strong")
        floors_title.setToolTip("Minimums for the item's own totals, pre-filled with the "
                                "item you wear now, measured without its runes (your "
                                "quality kept); off until ticked")
        fc.addWidget(floors_title)
        holders = []
        for key, word, tip in FLOORS:
            box = QCheckBox(word)
            box.setToolTip(tip)
            field = NumberField(None, 64, tip=tip)
            box.toggled.connect(lambda on, k=key: self._floor_ticked(k, on))
            field.editingFinished.connect(self._query_changed)
            field.editingFinished.connect(self._refresh_cover)
            note = kit.text("", "help", "small")
            note.hide()
            pair = QHBoxLayout()
            pair.setSpacing(6)
            pair.addWidget(box)
            pair.addWidget(kit.text("at least", "help", "small"))
            pair.addWidget(field)
            pair.addWidget(note)
            holder = QWidget()
            holder.setLayout(pair)
            pair.setContentsMargins(0, 0, 0, 0)
            holders.append(holder)
            self.floor_boxes[key] = (box, field)
            self.floor_holders[key] = holder
            self.floor_notes[key] = note
        # wraps onto more lines (v0.72.0); each tick box stays beside its field
        self.floors_flow = kit.FlowBox(*holders, spacing=16, line_spacing=6)
        fc.addWidget(self.floors_flow)
        self.floors_off = LinkLine()
        self.floors_off.clicked.connect(self._toggle_floors)
        self.floors_off.hide()
        fc.addWidget(self.floors_off)
        self.floors_row.hide()
        lc.addWidget(self.floors_row)
        self.own_runes = 0                     # the runes in the item worn now (v0.66.0)
        self.socket_hint = kit.text("", "accent", "small", wrap=True)
        self.socket_hint.hide()
        lc.addWidget(self.socket_hint)
        # price and filters: as before, in rows that wrap
        self.max_price = NumberField(None, 80, tip="The highest price (empty: any)")
        self.currency = DropDown()
        for key in uq.CURRENCIES:
            self.currency.addItem({"divine": "Divine", "exalted": "Exalted",
                                   "chaos": "Chaos"}[key], key)
        self.armour = kit.Segmented([("same", "Same armour type"), ("any", "Any")])
        self.level = QCheckBox("Up to my level")
        self.level.setToolTip("Only items you can wear now (level requirement up to your "
                              "character's level)")
        price = QHBoxLayout()
        price.setSpacing(8)
        price.addWidget(kit.text("Max price", "help", "small"))
        price.addWidget(self.max_price)
        price.addWidget(self.currency)
        price_box = QWidget()
        price_box.setLayout(price)
        price.setContentsMargins(0, 0, 0, 0)
        self.runes = QCheckBox("Use my runes")
        self.runes.setToolTip("Compares each listing with your current item's runes in its "
                              "empty sockets (where they fit). Never a corrupted item, never "
                              "an added socket. The result is marked ≈ (an estimate).")
        self.quality = QCheckBox("20 % quality")
        self.quality.setToolTip("Compares each listing raised to 20 % quality where it has "
                                "less. Never a corrupted item. The result is marked ≈.")
        self.more_button = kit.button("More filters", "link")
        self.more_button.setCheckable(True)
        self.more_button.toggled.connect(lambda on: self.more_box.setVisible(on))
        filters = kit.FlowBox(price_box, self.level, self.armour, spacing=16, line_spacing=6)
        lc.addSpacing(4)
        lc.addWidget(filters)
        lc.addWidget(kit.FlowBox(self.runes, self.quality, self.more_button, spacing=16,
                                 line_spacing=6))
        self.rarity = DropDown()
        for key, label in (("any", "Any rarity"), ("rare", "Rare"), ("unique", "Unique")):
            self.rarity.addItem(label, key)
        self.corrupted = DropDown()
        for key, label in (("any", "Corrupted or not"), ("no", "Not corrupted")):
            self.corrupted.addItem(label, key)
        self.status = DropDown()
        for key, label in (("securable", "Instant buyout"),
                           ("available", "Instant buyout and in person")):
            self.status.addItem(label, key)
        self.worse_default = QCheckBox("Always show worse listings")
        self.worse_default.setToolTip("Listings that aren't upgrades for your goal are hidden "
                                      "at first (“N worse: show” shows them); ticked, they "
                                      "are shown at first. Remembered.")
        self.worse_default.toggled.connect(self._worse_default_set)
        # the Sum column is hidden at first (the maintainer's decision of 2026-12-11): a listing's
        # sum is in its tooltip; in memory only, nothing saved
        self.sum_box = QCheckBox("Sum column")
        self.sum_box.setToolTip(SUM_BOX_TIP)
        self.sum_box.toggled.connect(lambda _on: self._refill())
        self.more_box = kit.FlowBox(self.rarity, self.corrupted, self.status,
                                    self.worse_default, self.sum_box, spacing=8,
                                    line_spacing=6)
        self.more_box.hide()
        lc.addWidget(self.more_box)
        for w in (self.currency, self.rarity, self.corrupted, self.status):
            w.activated.connect(lambda _i: self._options_changed())
        self.armour.changed.connect(self._options_changed)
        for box in (self.level, self.runes, self.quality):
            box.toggled.connect(lambda _on: self._options_changed())
        self.max_price.editingFinished.connect(self._options_changed)
        lc.addStretch(1)

        # ---- the search box: what Search asks for, Search, what it sends. At the end of
        # part 2 when the three parts sit side by side; pinned in a bar at the panel's
        # bottom, outside the scroll area, when they are stacked (v1.0.0.22) ----
        self.count_box = DropDown()
        self.count_box.activated.connect(lambda _i: self._count_chosen())
        count_row = QHBoxLayout()
        count_row.setContentsMargins(0, 0, 0, 0)
        count_row.addWidget(kit.text("Find items with at least", "", "body"))
        count_row.addWidget(self.count_box)
        self.count_tail = kit.Wrapped("of the ticked stats", "", "body")
        count_row.addWidget(self.count_tail, 1)
        self.count_row = QWidget()
        self.count_row.setLayout(count_row)
        # must-have stats left too few for the group: N lowered (v0.48.1)
        self.count_note = kit.text("", "accent", "small", wrap=True)
        self.count_note.hide()
        # Best mix: the least weighted sum instead of "at least N" (v0.51.0)
        self.total_field = NumberField(None, 72, tip=MIX_TOTAL_TIP)
        self.total_field.editingFinished.connect(self._total_set)
        self.total_gain = kit.Wrapped("", "help", "small")
        self.reset_weights = kit.button("Reset weights", "quiet",
                                        tip="The weights and the least sum as measured")
        self.reset_weights.clicked.connect(self._reset_weights)
        mix_row = QHBoxLayout()
        mix_row.setContentsMargins(0, 0, 0, 0)
        least = kit.text("Least weighted sum", "", "body")
        least.setToolTip(MIX_TOTAL_TIP)
        mix_row.addWidget(least)
        mix_row.addWidget(self.total_field)
        mix_row.addWidget(self.total_gain, 1)
        mix_row.addWidget(self.reset_weights, 0, Qt.AlignmentFlag.AlignTop)
        self.mix_row = QWidget()
        self.mix_row.setLayout(mix_row)
        self.mix_row.hide()
        self.mix_help = kit.text(MIX_HELP, "help", "small", wrap=True)
        self.mix_help.hide()
        self.mix_note = kit.text("", "help", "small", wrap=True)
        self.mix_note.hide()
        self.ask_row = QWidget()
        ask = QVBoxLayout(self.ask_row)
        ask.setContentsMargins(0, 0, 0, 0)
        ask.setSpacing(0)
        ask.addWidget(self.count_row)
        ask.addWidget(self.mix_row)
        self.ask_notes = QWidget()
        notes = QVBoxLayout(self.ask_notes)
        notes.setContentsMargins(0, 0, 0, 0)
        notes.setSpacing(2)
        for w in (self.count_note, self.mix_help, self.mix_note):
            notes.addWidget(w)
        self.search_button = kit.button("Search", "primary",
                                        tip="One search and one fetch of the 10 cheapest "
                                            "listings on the trade site (only on this click)")
        self.search_button.clicked.connect(self.search)
        self.open_button = kit.button("Open in browser ↗", "link",
                                      tip="Open this search on the trade site: the same "
                                          "query in your browser (its address holds the "
                                          "query), to browse it there. The browser sends "
                                          "the search, not this tool; only on this click.")
        self.open_button.clicked.connect(self.open_search)
        self.below_link = kit.button("Results below ↓", "link",
                                     tip="Scrolls this panel to the results")
        self.below_link.clicked.connect(self.show_results)
        # what Search will send, in plain words ("7 filters: 4 weighted stats, DPS,
        # category, max price"): nothing is sent for it
        self.filter_line = kit.text("", "help", "small", wrap=True)
        self.search_note = Note()               # shows itself when it has words
        # Best mix refused by the site: said plainly, the normal search offered (v0.51.0)
        self.refused_box = QWidget()
        refused = QVBoxLayout(self.refused_box)
        refused.setContentsMargins(0, 0, 0, 0)
        refused.setSpacing(4)
        self.refused_text = kit.text("", "bad", "small", wrap=True)
        self.normal_button = kit.button("Use the normal search", "quiet",
                                        tip="Switches back to “at least N of the ticked "
                                            "stats”; press Search to search")
        self.normal_button.clicked.connect(lambda: self.set_mode("normal"))
        refused.addWidget(self.refused_text)
        refused.addWidget(self.normal_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.refused_box.hide()
        self.sent_box = QWidget()
        sent = QVBoxLayout(self.sent_box)
        sent.setContentsMargins(0, 0, 0, 0)
        sent.setSpacing(2)
        for w in (self.filter_line, self.search_note, self.refused_box):
            sent.addWidget(w)
        self.search_box = QWidget()
        self.search_grid = QGridLayout(self.search_box)
        self.search_grid.setContentsMargins(0, 0, 0, 0)
        self.search_grid.setHorizontalSpacing(12)
        self.search_grid.setVerticalSpacing(6)
        self.search_rule = kit.divider()
        self.pinned: bool | None = None
        lc.insertWidget(lc.count() - 1, self.search_box)
        # the bar under the scroll area (stacked arrangements)
        self.bar = QWidget()
        bc = self.bar_col = QVBoxLayout(self.bar)
        bc.setContentsMargins(0, 0, 0, 0)
        bc.setSpacing(8)
        bc.addWidget(kit.divider())
        self.bar.hide()
        self.panel.layout().addWidget(self.bar)
        self._arrange_search(False)

        # ---- part 3: the results (this slot's searches, then the listings) ----
        p3 = self.part3 = QWidget()
        rc = QVBoxLayout(p3)
        rc.setContentsMargins(0, 0, 0, 0)
        rc.setSpacing(8)
        rc.addWidget(part_title("3", "Results"))
        # before any search (the plan's L2): one quiet line and what Search will send
        self.ready_line = kit.Wrapped("", "help", "body")
        rc.addWidget(self.ready_line)
        # the searches of this slot, kept in memory (v0.52.0)
        self.mixes_box = QWidget()
        mc = QVBoxLayout(self.mixes_box)
        mc.setContentsMargins(0, 0, 0, 0)
        mc.setSpacing(2)
        mixes_head = QHBoxLayout()
        mixes_head.setContentsMargins(6, 0, 6, 0)
        mixes_head.setSpacing(MIX_GAP)
        title = kit.Wrapped("Searches for this slot", "", "strong")
        # v1.0.0.28: what a row means is the heading's tooltip, not a line under the table
        title.setToolTip(MIXES_LEGEND + "\nEvery search of this slot, kept until the app "
                         "closes or the build changes (at most 10; the oldest goes first). "
                         "Nothing is saved.")
        self.mixes_title = title
        mixes_head.addWidget(title, 1)
        self.value_heads = []   # the headings whose tooltip names the slot's price floor
        for word, width, tip in MIX_COLUMNS:
            label = kit.text(word, "help", "label", align=Qt.AlignmentFlag.AlignRight,
                             tip=tip or upgrade.value_tip())
            fixed_width(label, width)
            mixes_head.addWidget(label, 0, Qt.AlignmentFlag.AlignBottom)
            if not tip:
                self.value_heads.append(label)
        room = fixed_width(QWidget(), 28)   # the ↗'s column (a widget gets the layout's gap)
        room.setFixedHeight(1)
        mixes_head.addWidget(room)
        mc.addLayout(mixes_head)
        self.mix_list = QWidget()
        self.mix_col = QVBoxLayout(self.mix_list)
        self.mix_col.setContentsMargins(0, 0, 0, 0)
        self.mix_col.setSpacing(1)
        mc.addWidget(self.mix_list)
        self.copy_button = kit.button("Use this mix's settings", "quiet",
                                      tip="Copies the shown mix's stats, weights and filters "
                                          "back into the panel, so you can change one thing "
                                          "and search again. Sends nothing.")
        self.copy_button.clicked.connect(lambda: self.copy_mix(self.shown_mix))
        mc.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignLeft)
        rc.addWidget(self.mixes_box)
        self.mixes_box.hide()
        # one heading ("Best mix · Phys + Crit +2 · searched 14:32", or "· kept from
        # earlier") and one count line under it (v1.0.0.19, the plan's L7)
        self.results_head = QWidget()
        rv = QVBoxLayout(self.results_head)
        rv.setContentsMargins(0, 6, 0, 0)
        rv.setSpacing(4)
        rh = QHBoxLayout()
        rh.setContentsMargins(0, 0, 0, 0)
        self.results_title = kit.Wrapped("", "", "strong")
        self.from_memory = False               # the listings shown are a kept search's
        self.sort_box = kit.Segmented([("gain", "Gain"), ("price", "Price"), ("value", "Value")])
        self.sort_box.changed.connect(self._sort_changed)
        self.sort_box.button("value").setToolTip(upgrade.value_tip())
        rh.addWidget(self.results_title, 1)
        rh.addWidget(kit.text("Sort", "help", "small"))
        rh.addWidget(self.sort_box)
        rv.addLayout(rh)
        # wraps instead of widening the column: it also says what the site sorted by
        # (v1.0.0.13); its last part is a link that shows or hides the worse listings
        self.results_count = kit.Wrapped("", "help", "small")
        self.results_count.setTextFormat(Qt.TextFormat.RichText)
        self.results_count.linkActivated.connect(lambda _href: self._toggle_worse())
        self.count_text = ""                   # the count line as plain words
        rv.addWidget(self.results_count)
        rc.addWidget(self.results_head)
        # the heading is a grid shaped like ListingRow's, so the numbers stay under their
        # headings whatever is hidden (v0.52.1)
        self.columns_head = QWidget()
        ch = QGridLayout(self.columns_head)
        ch.setContentsMargins(6, 0, 6, 0)
        ch.setHorizontalSpacing(12)
        ch.addWidget(kit.text("Item", "help", "label"), 0, 0)
        ch.setColumnStretch(0, 1)
        for i, (word, width, tip) in enumerate((
                ("Price", PRICE_WIDTH, ""), ("Gain %", 72, "For your goal"),
                ("%/div", 72, upgrade.value_tip()), ("Sum", SUM_WIDTH, SUM_TIP))):
            label = kit.text(word, "help", "label", align=Qt.AlignmentFlag.AlignRight, tip=tip)
            fixed_width(label, width)
            ch.addWidget(label, 0, 1 + i)
            if word == "%/div":
                self.value_heads.append(label)
            if word == "Price":
                self.price_head = label
        self.sum_head = label
        self.sums_shown = False
        label.hide()
        room = fixed_width(QWidget(), 28)        # the ↗'s column
        room.setFixedHeight(1)
        ch.addWidget(room, 0, 5)
        rc.addWidget(self.columns_head)
        self.list_box = QWidget()
        self.list_col = QVBoxLayout(self.list_box)
        self.list_col.setContentsMargins(0, 0, 0, 0)
        self.list_col.setSpacing(2)
        rc.addWidget(self.list_box)
        self.empty_line = kit.text("", "muted", "body", wrap=True)
        rc.addWidget(self.empty_line)
        self.more_results = kit.button("Load 10 more", "",
                                       tip="One fetch of the next 10 listings of this search "
                                           "(only on this click)")
        self.more_results.clicked.connect(self.load_more)
        rc.addWidget(self.more_results, 0, Qt.AlignmentFlag.AlignLeft)
        rc.addStretch(1)

        # ---- the three parts in one grid: side by side, 1 | 2 over 3, or stacked
        # (_arrange, from the sheet's width only) ----
        self.parts = QWidget()
        self.grid = QGridLayout(self.parts)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(PART_GAP)
        self.grid.setVerticalSpacing(18)
        self.rules = [kit.divider(vertical=True), kit.divider(vertical=True),
                      kit.divider(), kit.divider()]
        self.arrangement = ""                  # "wide", "medium" or "narrow"
        self.part_widths: tuple = ()
        self.parts_capped = False
        self.need1 = self.need2 = self.hard1 = self.hard2 = round(LEFT_MIN)
        self.flat1 = self.need1
        self._sizing = self._size_again = False
        self.column.addWidget(self.parts, 1)
        # the scroll bar's room is always kept (v0.44.2's rule): the parts are as wide with
        # the bar as without it, so its coming and going never changes how they wrap
        self.scroll.verticalScrollBar().rangeChanged.connect(self._keep_bar_room)
        self._keep_bar_room()
        self._show_results_state()
        self._size_parts()

    # ---- the sheet ----------------------------------------------------------------------

    def _place(self) -> None:
        """The whole window but a small margin, at every size (v0.53.0); the text's scale
        and the parts' arrangement from the sheet's size (the page's, set by the window),
        never from a size the panel's own layout produced, so placing never feeds back
        into itself."""
        margin = PANEL_MARGIN
        self.panel.setParent(self) if self.panel.parent() is not self else None
        width = max(160, self.width() - 2 * margin)
        height = max(160, self.height() - 2 * margin)
        self._set_scale(kit.text_scale(self.width(), self.height()))
        self.panel.setGeometry(margin, margin, width, height)
        self.panel.show()
        self._arrange()

    def refit(self) -> None:
        """After a theme switch (kit.Sheet.follow_page): the scale from the sheet's new size
        and the parts measured again with the theme's fonts, then the arrangement, as at a
        fresh open (1.0.0.37)."""
        self._set_scale(kit.text_scale(self.width(), self.height()), force=True)
        kit.refresh_layouts(self.panel)   # heights cached with the old fonts (the top row)
        self._arrange()

    def apply_theme(self, t) -> None:
        super().apply_theme(t)
        self._set_scale(self.scale, force=True)   # the theme's fonts, at the same scale
        if getattr(self, "target", None) is not None:
            self._show_item()                     # the rarity's colour in this theme
        if hasattr(self, "results_count"):
            self._show_results_state()            # the links' colour in this theme
            for link in self.panel.findChildren(LinkLine):
                link.render()

    def _set_scale(self, scale: float, force: bool = False) -> None:
        """The text and the fixed widths grow by `scale`: font roles through
        kit.set_font_scale, everything else (buttons, boxes, fields, drop-downs) through
        the panel's own font, which children without a role inherit."""
        scale = round(scale, 2)
        changed = kit.set_font_scale(self.panel, scale)
        if not changed and not force and abs(scale - self.scale) < 1e-3:
            return
        self.scale = scale
        self._rescale()
        self._size_parts()

    def _rescale(self, root: QWidget | None = None) -> None:
        """Every fixed width (fixed_width) under `root` at the current scale."""
        root = root or self.panel
        follow_scale(root, self.scale)
        for chip in root.findChildren(Chip):
            chip.set_scale(self.scale)

    # ---- the three parts' widths and arrangement (v1.0.0.22) ------------------------------

    def parts_room(self) -> int:
        """The width the three parts have, from the sheet's own width: the panel's margins,
        the gap beside the scroll bar and the bar's own room taken off. The bar's room is
        kept whether it shows or not (_keep_bar_room), so this is the parts' width at
        every moment and the bar's coming and going changes nothing."""
        m = self.panel.contentsMargins()
        bar = self.scroll.verticalScrollBar().sizeHint().width()
        return (max(160, self.width() - 2 * PANEL_MARGIN) - m.left() - m.right()
                - BODY_GAP - bar)

    def _keep_bar_room(self, *_range) -> None:
        """The scroll bar's room stays free while it is hidden: the parts are as wide with
        the bar as without it. Laid out at once: left to the next event pass, the parts
        were 10 px wider for one pass each time the bar went or came."""
        bar = self.scroll.verticalScrollBar()
        gap = BODY_GAP + (0 if bar.maximum() > bar.minimum() else bar.sizeHint().width())
        m = self.column.contentsMargins()
        if m.right() != gap:
            self.column.setContentsMargins(m.left(), m.top(), gap, m.bottom())
            self.column.activate()

    @staticmethod
    def _row_need(layout, skip=()) -> int:
        """The widest minimum of a column's visible rows, each measured by itself (a
        layout's cached item sizes lagged a change behind)."""
        need = 0
        for i in range(layout.count()):
            item = layout.itemAt(i)
            w = item.widget()
            if w is not None:
                if w not in skip and not w.isHidden():
                    need = max(need, w.minimumSizeHint().width())
            elif item.layout() is not None:
                need = max(need, item.layout().minimumSize().width())
        return need

    def _size_parts(self) -> None:
        """What parts 1 and 2 need, then the arrangement. From the fonts and the visible
        names only (not from the window), so a resize never changes the needs; worked out
        again when the names, the mode or the scale change. A change that arrives while
        measuring (queued events are handled first) is handled once afterwards."""
        if not hasattr(self, "parts"):
            return
        if self._sizing:
            self._size_again = True
            return
        self._sizing = True
        try:
            self._measure_parts()
            if self._size_again:
                self._size_again = False
                self._measure_parts()
        finally:
            self._sizing = False
        self._arrange()

    def _measure_parts(self) -> None:
        """need1, need2: each part's width with its longest visible stat name on at most
        NAME_LINES lines; hard1, hard2: with the names as narrow as they may get (the
        wide arrangement's cap); flat1: part 1 with every Keep name on one line (the
        medium arrangement's spare room, v1.0.0.27)."""
        from PySide6.QtWidgets import QApplication
        QApplication.sendPostedEvents(None, QEvent.Type.PolishRequest)
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        # 1.0.0.38: every widget of parts 1 and 2 measured afresh, the hidden page of part 2
        # (the goal editor, or the stats while it is open) too: polished (a never shown
        # editor had no style yet: 320 px instead of 486) and its cached size dropped (a
        # layout keeps each widget's size from before the last font or scale change until the
        # widget's updateGeometry; invalidating the layouts doesn't drop it: 417 or 486 px
        # for the same panel). Opening Edit goal moved the parts (with the user's build: side
        # by side became 1 | 2 over 3)
        for part in (self.part1, self.part2):
            for widget in part.findChildren(QWidget):
                widget.ensurePolished()
                widget.updateGeometry()
        least = round(160 * self.scale)
        name = {True: least, False: least}
        flat = least            # part 1's longest Keep name on one line (v1.0.0.27)
        box = 0
        for key, line in list(self.keep_lines.items()) + list(self.stat_lines.items()):
            if not self._stat_shown(key):
                continue
            line.text.ensurePolished()
            line.tick.ensurePolished()
            name[line.kept] = max(name[line.kept], lines_width(line.text, NAME_LINES))
            if line.kept:
                flat = max(flat, lines_width(line.text, 1))
            box = max(box, line.tick.sizeHint().width())
        chips = self._chip_room()
        for grid in (self.keep_grid, self.stats_grid):
            grid.setColumnMinimumWidth(0, box + 6 + least)
            grid.setColumnMinimumWidth(1, chips)
        kit.refresh_layouts(self.part1)
        kit.refresh_layouts(self.part2)
        kept = not self.keep_box.isHidden()
        base1 = self.keep_grid.minimumSize().width() if kept else 0
        rows1 = self._row_need(self.keep_col, (self.keep_grid_box,)) if kept else 0
        self.hard1 = max(round(LEFT_MIN * self.scale), base1, rows1,
                         self._row_need(self.part1_col, (self.keep_box,)))
        self.need1 = max(self.hard1, base1 - least + name[True])
        self.flat1 = max(self.need1, base1 - least + flat)
        base2 = self.stats_grid.minimumSize().width()
        self.hard2 = max(round(PART2_MIN * self.scale), base2,
                         self._row_need(self.look_col, (self.stats_grid_box, self.search_box)),
                         self.editor_page.minimumSizeHint().width())
        self.need2 = max(self.hard2, base2 - least + name[False])

    def _chip_room(self) -> int:
        """The chip column's width: the widest word a chip can show (CHIP_WORDS) in the
        badge's style at the panel's scale (1.0.0.38). The chips change after a measure (a
        tick, a floor, the covers): measured as they happened to be, part 2's least width
        went from 448 to 574 px and back for the same lines, and Edit goal (which measures
        again) moved the parts. One hidden probe, never shown."""
        probe = getattr(self, "_chip_probe", None)
        if probe is None:
            probe = self._chip_probe = Chip()
            probe.setParent(self.panel)
            probe.hide()
        probe.set_scale(self.scale)
        probe.ensurePolished()
        room = 0
        for word in (*CHIP_WORDS, upgrade.CAP_LABEL):
            probe.setText(word)
            room = max(room, probe.sizeHint().width(), probe.minimumSizeHint().width())
        return room

    def _arrange(self) -> None:
        """One of three arrangements, from the parts' room (the sheet's width) and the two
        first parts' least widths (hard1, hard2: the fonts and the fixed columns, not the
        stat names, so showing more stats never flips the arrangement). Wide: the three
        side by side when the least widths and RIGHT_MIN for the results fit; parts 1 and
        2 at their needs, narrowed towards their least widths when the results would get
        under 40 %; the results the rest. Medium: 1 | 2 on top when the two least widths
        fit and the room is at least STACK_BELOW, the results below. Narrow (a small
        window): the three stacked, each full width. In both of these Search is pinned in
        the bar at the panel's bottom."""
        if not hasattr(self, "parts"):
            return
        room, gap = self.parts_room(), PART_GAP
        third = round(RIGHT_MIN * self.scale)
        wide_gaps, mid_gaps = 4 * gap + 2, 2 * gap + 1
        hard = self.hard1 + self.hard2
        w1, w2, capped = self.need1, self.need2, False
        if hard + wide_gaps + third <= room:
            kind = "wide"
            both = max(hard, room - wide_gaps - max(third, math.ceil(0.4 * room)))
        elif hard + mid_gaps <= room and room >= round(STACK_BELOW * self.scale):
            kind, both = "medium", room - mid_gaps
        else:
            kind, both = "narrow", 0
        if both:
            # parts 1 and 2 share `both`: each its need, or narrowed by its share of what
            # is missing, never under its least width
            slack1, slack2 = w1 - self.hard1, w2 - self.hard2
            cut = min(w1 + w2 - both, slack1 + slack2)
            if cut > 0:
                cut2 = min(slack2, cut - min(slack1, round(cut * slack1 / (slack1 + slack2))))
                cut1 = min(slack1, cut - cut2)
                w1, w2, capped = w1 - cut1, w2 - cut2, True
        if kind == "medium":
            # v1.0.0.27 (the maintainer's picture: Keep's lines wrapped while part 2 had room to
            # spare): part 1 grows towards its Keep names on one line (flat1) as far as
            # part 2 keeps its own need; part 2 takes the rest of the row
            w1 = max(w1, min(self.flat1, both - self.need2))
            w2 = 0
        elif kind == "narrow":
            w1 = w2 = 0
        widths = (kind, w1, w2)
        if widths == self.part_widths:
            return
        self.part_widths, self.parts_capped = widths, capped
        p1, p2, p3 = self.part1, self.part2, self.part3
        if kind != self.arrangement:
            self.arrangement = kind
            grid = self.grid
            v1, v2, h1, h2 = self.rules
            for w in (p1, p2, p3, *self.rules):
                grid.removeWidget(w)
            for i in range(5):
                grid.setColumnStretch(i, 0)
                grid.setRowStretch(i, 0)
            if kind == "wide":
                for column, w in enumerate((p1, v1, p2, v2, p3)):
                    grid.addWidget(w, 0, column)
                grid.setColumnStretch(4, 1)
                grid.setRowStretch(0, 1)
                shown = (v1, v2)
            elif kind == "medium":
                grid.addWidget(p1, 0, 0)
                grid.addWidget(v1, 0, 1)
                grid.addWidget(p2, 0, 2)
                grid.addWidget(h1, 1, 0, 1, 3)
                grid.addWidget(p3, 2, 0, 1, 3)
                grid.setColumnStretch(2, 1)
                grid.setRowStretch(2, 1)
                shown = (v1, h1)
            else:
                for row, w in enumerate((p1, h1, p2, h2, p3)):
                    grid.addWidget(w, row, 0)
                grid.setColumnStretch(0, 1)
                grid.setRowStretch(4, 1)
                shown = (h1, h2)
            for rule in self.rules:
                rule.setVisible(rule in shown)
            for part in (p1, p2, p3):
                part.show()
        for part, width in ((p1, w1), (p2, w2)):
            if width:
                part.setFixedWidth(width)
            else:
                part.setMinimumWidth(0)
                part.setMaximumWidth(FREE_WIDTH)
        self._pin_search(kind != "wide")
        self.grid.invalidate()
        self.parts.updateGeometry()

    def _arrange_search(self, pinned: bool) -> None:
        """The search box in one column (the end of part 2), or as a bar: what is asked,
        Search, Open in browser and "Results below" on one line, the notes under it."""
        grid = self.search_grid
        for w in (self.search_rule, self.ask_row, self.ask_notes, self.search_button,
                  self.open_button, self.below_link, self.sent_box):
            grid.removeWidget(w)
        for i in range(4):
            grid.setColumnStretch(i, 0)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if pinned:
            grid.addWidget(self.ask_row, 0, 0)
            grid.addWidget(self.search_button, 0, 1, left)
            grid.addWidget(self.open_button, 0, 2, left)
            grid.addWidget(self.below_link, 0, 3, left)
            grid.addWidget(self.ask_notes, 1, 0, 1, 4)
            grid.addWidget(self.sent_box, 2, 0, 1, 4)
            grid.setColumnStretch(0, 1)
        else:
            grid.addWidget(self.search_rule, 0, 0, 1, 4)
            grid.addWidget(self.ask_row, 1, 0, 1, 4)
            grid.addWidget(self.ask_notes, 2, 0, 1, 4)
            grid.addWidget(self.search_button, 3, 0, left)
            grid.addWidget(self.open_button, 3, 1, left)
            grid.addWidget(self.sent_box, 4, 0, 1, 4)
            grid.setColumnStretch(3, 1)
        self.search_rule.setVisible(not pinned)
        self.below_link.setVisible(pinned)
        for w in (self.ask_row, self.ask_notes, self.search_button, self.open_button,
                  self.sent_box):
            w.show()
        grid.invalidate()

    def _pin_search(self, pinned: bool) -> None:
        """Search at the end of part 2 (side by side), or pinned in the bar at the panel's
        bottom, outside the scroll area, so it is on screen however long the lists are
        (stacked). The box moves from one layout straight into the other: it is never
        without a parent."""
        if pinned != self.pinned:
            (self.bar_col if self.pinned else self.look_col).removeWidget(self.search_box)
            if pinned:
                self.bar_col.addWidget(self.search_box)
            else:
                self.look_col.insertWidget(self.look_col.count() - 1, self.search_box)
            self.pinned = pinned
            self._arrange_search(pinned)
            self.search_box.show()
        self.bar.setVisible(pinned and self.target is not None)

    def show_results(self) -> None:
        """"Results below ↓": the panel scrolled to part 3 (stacked arrangements)."""
        from PySide6.QtWidgets import QApplication
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        self.scroll.verticalScrollBar().setValue(
            self.part3.mapTo(self.body, QPoint(0, 0)).y())

    def close_sheet(self) -> None:
        if self._tooltip is not None:
            self._tooltip.hide()
        self._hide_slot_tip()
        super().close_sheet()

    def tooltip(self):
        from .price_window import ItemTooltip
        if self._tooltip is None:
            tip = ItemTooltip(self.app.settings.theme_main)
            tip.icon_source = self.app.request_icon
            tip.bonded_source = lambda: self.app.bonded_active()
            self._tooltip = tip
        key = self.app.settings.theme_main
        if getattr(self._tooltip.window_theme, "key", None) != key:
            self._tooltip.set_theme(key)
        return self._tooltip

    def role_of(self, value: float | None) -> str:
        if value is None or abs(value) < 0.05:
            return "help"
        return "good" if value > 0 else "bad"

    # ---- opening ------------------------------------------------------------------------

    def open_for(self, slot: str | None = None) -> None:
        """Opens the panel for a slot (the Build page's button or a slot's right-click).
        Measures the slot's stats with PoB on this click (local only); sends nothing."""
        details, problem, _changed = self.app.pob_details()
        self.details = details
        self.close_goal()                   # another slot: its stats, not the editor
        service = self.app.upgrade_service()
        self.targets = service.targets(details)
        self._fill_slots()
        if not self.app.settings.pob_build or details is None:
            self._no_build(problem or "No build chosen: pick your Path of Building build on "
                                      "the Build page.")
            self.open_sheet()
            return
        if slot not in self.targets:
            slot = self.target.slot if self.target is not None and \
                self.target.slot in self.targets else next(
                    (s for s, t in self.targets.items() if not t.problem), None)
        self._load_settings()
        if slot is None:
            self._no_build("No slot of this build can be searched.")
            self.open_sheet()
            return
        self.slot_box.blockSignals(True)   # not a hover: no item tooltip (v0.68.1)
        self.slot_box.setCurrentIndex(max(0, self.slot_box.findData(slot)))
        self.slot_box.blockSignals(False)
        changed = self.target is None or self.target.key != self.targets[slot].key
        if changed and self.target is not None \
                and getattr(self.app, "_browser_inbox", None) is not None:
            self.app.browser_inbox().retire_slot(self.target.key)   # the panel moved on
        self.target = self.targets[slot]
        if changed or (self.shown_mix is not None
                       and self.shown_mix not in service.mixes(self.target)):
            service.cancel_compare()        # another slot, or the build changed: the kept
            self._clear_results()           # searches of before aren't this build's
        self._show_target()
        self.open_sheet()
        self._start_rank()
        self._fill_mixes()

    def _fill_slots(self) -> None:
        """Each slot by its name only ("Weapon II · main hand", v1.0.0.19: the item is named
        once, beside the list, and a hovered row shows it); an empty slot says so
        ("Gloves · (empty)")."""
        self.slot_box.blockSignals(True)
        self.slot_box.clear()
        for slot, target in self.targets.items():
            label = target.label or slot
            self.slot_box.addItem(label if target.name else f"{label} · (empty)", slot)
        self.slot_box.blockSignals(False)

    # ---- the slot list's item tooltip (v0.67.0) ----

    def gear_of(self, slot: str | None):
        """The Build page's gear entry (pob.builds.GearItem) of a slot, or None."""
        if self.details is None or slot is None:
            return None
        return next((g for g in self.details.gear if g.slot == slot), None)

    def slot_view(self, slot: str | None):
        """The item in the slot as the game shows it (ui/item_view.from_pob, like the
        Build page's tooltip; from the files only, no picture, never a download); None
        when the slot is unknown. An empty slot: its name and "Empty slot."."""
        from ..pob import base_data
        from .item_view import ItemView, from_pob
        gear = self.gear_of(slot)
        if gear is None:
            return None
        target = self.targets.get(slot)
        label = (target.label if target is not None else "") or gear.label or slot
        if gear.empty:
            view = ItemView(label, "", "Normal")
            view.note = "Empty slot."
            return view
        bases = base_data.load_bases(self.app.settings.resolve_pob_folder())
        info = bases.get(gear.base) if gear.base else None
        if info is None:   # a magic or normal item: its base is part of its name
            found = [n for n in bases if n in gear.name]
            info = bases[max(found, key=len)] if found else None
        view = from_pob(gear.raw, item_class=info.item_class if info else "",
                        base_values=info.armour if info else None,
                        base_req=info.req if info else None,
                        bonded_active=self.app.bonded_active(self.details))
        view.note = label if label != view.item_class else ""
        return view

    def slot_tip(self):
        from .inventory import ItemTip
        if self._slot_tip is None:
            self._slot_tip = ItemTip(self)
        return self._slot_tip

    def _slot_hovered(self, index: int) -> None:
        """A row of the open slot list is hovered (or chosen with the arrow keys): its
        item beside that row."""
        view = self.slot_view(self.slot_box.itemData(index))
        if view is None:
            self._hide_slot_tip()
            return
        lst = self.slot_box.view()
        if not lst.isVisible():           # the arrow keys on the closed box: beside it
            self.slot_tip().show_view(self.slot_box, view)
            return
        row = lst.visualRect(lst.model().index(index, 0))
        rect = QRect(lst.viewport().mapToGlobal(row.topLeft()), row.size())
        self.slot_tip().show_view(lst, view, rect=rect)

    def _slot_box_hover(self, inside: bool) -> None:
        """The mouse over the closed slot box: the chosen slot's item beside it."""
        if not inside or self.slot_box.view().isVisible():
            if not inside:
                self._hide_slot_tip()
            return
        view = self.slot_view(self.slot_box.currentData())
        if view is not None:
            self.slot_tip().show_view(self.slot_box, view)

    def _hide_slot_tip(self) -> None:
        if self._slot_tip is not None:
            self._slot_tip.hide()

    def _no_build(self, text: str) -> None:
        self.target = None
        self.item_line.setText(text)
        self.item_line.show()
        for w in (self.goal_word, self.goal_chip, self.goal_button, self.parts, self.bar):
            w.hide()

    def _show_target(self) -> None:
        t = self.target
        self.item_line.hide()
        for w in (self.goal_word, self.goal_chip, self.goal_button, self.parts):
            w.show()
        self.bar.setVisible(bool(self.pinned))
        self._worn = {}               # the card's tiles come with the measurement
        self._show_item()
        self.armour.setVisible(bool(t.defences))
        self._show_goal()

    def _show_goal(self) -> None:
        """The goal as a chip beside the title: what counts, in a few words; the rules and
        the stats always searched in its tooltip."""
        bits = self.goal.summary().removeprefix("Goal: ").split(" · ")
        head = bits[0] if len(bits[0]) <= 40 else bits[0][:39].rstrip(" ,") + "…"
        rules = len(bits) - 1
        self.goal_chip.setText(head + (f" · {rules} rule{'s' if rules != 1 else ''}"
                                       if rules else ""))
        self.goal_chip.setToolTip(self.goal.summary().replace(" · ", "\n"))

    def item_rarity(self) -> str:
        """The worn item's real rarity, Path of Building's word ("Unique", "Rare", "Magic",
        "Normal"); "" for an empty slot. Never assumed (the maintainer's decision of 2026-12-11)."""
        gear = self.gear_of(self.target.slot) if self.target is not None else None
        return gear.rarity.capitalize() if gear is not None and not gear.empty else ""

    def _show_item(self) -> None:
        """The item's card: its name once, in its rarity's colour, then the rarity's word,
        base, item level, quality and runes, and its totals as tiles."""
        import re
        from . import ingame
        t = self.target
        if t is None:
            return
        card = self.card
        if not t.name:
            card.name.setText("Empty slot")
            card.sub.setText(" · ".join(b for b in (
                f"measured with a plain {t.base}" if t.base else "", t.item_cls) if b))
            card.set_tiles([])
            return
        gear = self.gear_of(t.slot)
        raw = gear.raw if gear is not None else ""
        rarity = self.item_rarity()
        colour = ingame.rarity_colour(rarity, theme_of(self))
        card.name.setText(f'<span style="color:{colour}">{html.escape(t.name)}</span>')
        level = re.search(r"^Item Level: (\d+)", raw, re.M)
        quality = re.search(r"^Quality: \+?(\d+)", raw, re.M)
        runes = self._worn.get("runes")
        runes = int(runes) if isinstance(runes, (int, float)) else 0
        bits = [t.base if t.base and t.base not in t.name else t.item_cls, rarity.lower(),
                f"item level {level.group(1)}" if level else "",
                f"quality {quality.group(1)} %" if quality and int(quality.group(1)) else "",
                f"{runes} rune{'s' if runes != 1 else ''}" if runes else ""]
        card.sub.setText(" · ".join(b for b in bits if b))
        card.set_tiles(self.card_tiles())

    def card_tiles(self) -> list[tuple[str, str, str]]:
        """The worn item's totals as Path of Building shows them on the item (its runes
        and quality included): an attack weapon's DPS, Physical, Elemental, Crit and
        Attacks/s; an armour piece's Armour, Evasion, ES and Life; jewellery: none. From
        the measurement's probe: nothing more is measured for it."""
        t, n = self.target, self._worn
        if t is None or not n:
            return []

        def number(key):
            value = n.get(key)
            return float(value) if isinstance(value, (int, float)) \
                and not isinstance(value, bool) and value > 0 else 0.0
        tip = "Your item as Path of Building shows it, its runes and quality included"
        if upgrade.weapon_totals(t.item_cls):
            rows = [("DPS", whole(int(upgrade.weapon_dps(n))) if upgrade.weapon_dps(n) else ""),
                    ("Physical", whole(int(number("physicalDps"))) if number("physicalDps")
                     else ""),
                    ("Elemental", whole(int(number("elementalDps")))
                     if number("elementalDps") else ""),
                    ("Crit", f"{number('critChance'):.2f} %" if number("critChance") else ""),
                    ("Attacks/s", f"{number('attackRate'):.2f}" if number("attackRate")
                     else "")]
        elif t.defences:
            rows = [(word, whole(int(number(key))) if number(key) else "")
                    for word, key in (("Armour", "armour"), ("Evasion", "evasion"),
                                      ("ES", "energyShield"), ("Life", "life"))]
        else:
            rows = []
        return [(word, value, tip) for word, value in rows if value]

    def _card_hover(self, inside: bool) -> None:
        """The mouse over the card: the item beside it, as the slot list shows it."""
        if not inside:
            self._hide_slot_tip()
            return
        view = self.slot_view(self.target.slot) if self.target is not None else None
        if view is not None:
            self.slot_tip().show_view(self.card, view)

    # ---- settings (per build) ------------------------------------------------------------

    def _build_key(self) -> str:
        return self.app.settings.pob_build

    def _load_settings(self) -> None:
        s = self.app.settings
        self.goal = Goal.from_dict(s.upgrade_goals.get(self._build_key()))
        options = s.upgrade_options if isinstance(s.upgrade_options, dict) else {}
        f = uq.UpgradeFilters.from_dict(options.get("filters"))
        widgets = (self.max_price, self.currency, self.armour, self.level, self.rarity,
                   self.corrupted, self.status, self.runes, self.quality)
        for w in widgets:
            w.blockSignals(True)
        self.max_price.set_value(f.max_price)
        self.currency.setCurrentIndex(max(0, self.currency.findData(f.currency)))
        self.armour.set_value(f.armour)
        self.level.setChecked(f.level)
        self.rarity.setCurrentIndex(max(0, self.rarity.findData(f.rarity)))
        self.corrupted.setCurrentIndex(max(0, self.corrupted.findData(f.corrupted)))
        self.status.setCurrentIndex(max(0, self.status.findData(f.status)))
        self.runes.setChecked(bool(options.get("runes")))
        self.quality.setChecked(bool(options.get("quality")))
        for w in widgets:
            w.blockSignals(False)
        self.worse_default.blockSignals(True)
        self.worse_default.setChecked(bool(s.upgrade_show_worse))
        self.worse_default.blockSignals(False)
        self._show_goal()

    def filters(self) -> uq.UpgradeFilters:
        return uq.UpgradeFilters(self.max_price.value(), self.currency.currentData(),
                                 self.armour.value(), self.level.isChecked(),
                                 self.rarity.currentData(), self.corrupted.currentData(),
                                 self.status.currentData())

    def fill(self) -> dict | None:
        out = {}
        if self.runes.isChecked():
            out["runes"] = True
        if self.quality.isChecked():
            out["quality"] = 20
        return out or None

    def _options_changed(self) -> None:
        s = self.app.settings
        s.upgrade_options = {"filters": self.filters().to_dict(),
                             "runes": self.runes.isChecked(),
                             "quality": self.quality.isChecked()}
        self.app.settings.save(self.app.settings_path)
        self._refresh_keep()      # "Use my runes" keeps the runes' lines
        self._socket_hint()
        self._sync_mix()          # the filters leave room for more or fewer weighted stats

    def _refresh_keep(self) -> None:
        """The Keep lines' numbers and notes again ("Use my runes" decides whether the
        runes' lines are kept)."""
        for line in self.keep_lines.values():
            line.show(self.role_of, self.runes.isChecked())
        self._refresh_cover()
        self._show_stat_lines()

    @property
    def goal_open(self) -> bool:
        return self.look_stack.currentWidget() is self.editor_page

    def _toggle_goal(self) -> None:
        """Edit goal: the editor in the stats' place (v1.0.0.21); Done, here or in the
        editor, brings the stats back. Nothing else in the panel moves."""
        opening = not self.goal_open
        if opening:
            self.editor.set_goal(self.goal, self.build_metrics())
        self.look_stack.setCurrentWidget(self.editor_page if opening else self.look_page)
        self.goal_button.setText("Done" if opening else "Edit goal")
        self._size_parts()

    def close_goal(self) -> None:
        if self.goal_open:
            self._toggle_goal()

    def build_metrics(self) -> dict:
        """The build's numbers now: PoB's (the measurement's) or the file's stored ones."""
        measured = self.app.upgrade_service().measured(self.target) if self.target else None
        if measured is not None:
            return (measured[2].get("build") or {}).get("metrics") or {}
        stats = self.details.stats if self.details is not None else {}
        return dict(stats or {})

    def _goal_edited(self) -> None:
        self.goal = self.editor.goal
        s = self.app.settings
        goals = dict(s.upgrade_goals)
        goals[self._build_key()] = self.goal.to_dict()
        s.upgrade_goals = goals
        self.app.settings.save(self.app.settings_path)
        self._show_goal()
        self._rank_again()
        self._judge_all()

    def _stat_texts(self) -> list[tuple[str, str]]:
        stats = self.app.trade_stats()
        if stats is None:
            return []
        out = []
        for group in ("pseudo", "explicit"):
            for stat_id, text in (stats.entries or {}).get(group, []):
                out.append((stat_id, text + (" (pseudo)" if group == "pseudo" else "")))
        return out

    # ---- the stat ranking (Part 4) ---------------------------------------------------------

    def _start_rank(self, force: bool = False) -> None:
        service = self.app.upgrade_service()
        target = self.target
        if target is None:
            return
        service.cancel_rank()         # another slot's measurement must not land here
        self.keep_results = []        # another slot or a new measurement: its own lines
        self.floors_row.hide()        # filled from the measurement (the item worn now)
        self.regex_data_button.hide()
        if target.problem:
            self._show_stats([], [], target.problem)
            return
        if self.app.trade_stats() is None:
            self._show_stats([], [], "The trade site's stat list isn't downloaded yet: "
                                     "Settings → Update trade data (only on that click).")
            return
        if regex_data.missing():
            self._show_stats([], [], NO_REGEX_DATA)
            self.regex_data_button.show()
            return
        kept = None if force else service.measured(target)
        if kept is not None:
            self._measured(kept)
            return
        self.stats_status.setText("Measuring each stat with Path of Building…")
        self.cancel_button.show()
        self.retry_button.hide()
        self._clear_stats()
        service.rank(target, self._rank_progress, self._measured, self._rank_failed)

    def _regex_data_changed(self) -> None:
        """The first regex data has arrived: the slot that waited for it is measured."""
        if (not self.regex_data_button.isHidden() and not self.app.regex_data_task.running
                and not regex_data.missing()):
            self._start_rank()

    def _rank_progress(self, done: int, total: int) -> None:
        self.stats_status.setText(f"Measuring with Path of Building: {done} of {total} "
                                  "stats…")

    def cancel_rank(self) -> None:
        self.app.upgrade_service().cancel_rank()
        self.cancel_button.hide()
        self.retry_button.show()
        self.stats_status.setText("Cancelled. Measure again to rank the stats.")

    def _rank_failed(self, text: str) -> None:
        self.cancel_button.hide()
        self.retry_button.show()
        self.stats_status.setText(text)

    def _measured(self, kept) -> None:
        offered, skipped, probe = kept
        self.cancel_button.hide()
        self.retry_button.show()
        self._plain_metrics = (probe.get("plain") or {}).get("metrics") or {}
        worn = probe.get("currentItem")
        self._worn = dict(worn) if isinstance(worn, dict) else {}
        self._show_item()
        t = self.target
        results = upgrade.stat_results(offered, probe, t.item_cls if t is not None else "",
                                       t.defences if t is not None else ())
        keep = upgrade.keep_results(probe, list(offered) + list(skipped))
        self._fill_floors(upgrade.floor_numbers(probe))   # without the runes (v1.0.0.11)
        self._show_stats(results, skipped, "", keep=keep)

    # ---- the item's totals as minimums (v0.65.0) ---------------------------------------

    NUMBER_OF = {"Armour": "armour", "Evasion": "evasion", "EnergyShield": "energyShield",
                 "Life": "life", "Sockets": "sockets", "PhysicalDPS": "physicalDps",
                 "ElementalDPS": "elementalDps", "CritChance": "critChance",
                 "AttackRate": "attackRate"}

    def _fill_floors(self, numbers: dict) -> None:
        """The minimums row for an armour slot: Armour / Evasion / Energy Shield the base
        has, and Life, pre-filled with the item worn now (rounded down), all off. Since
        v1.0.0.11 `numbers` are the item's without its runes (upgrade.floor_numbers), its
        own quality kept; each tooltip says so when runes were left out."""
        t = self.target
        offered = t is not None and t.item_cls in upgrade.rules().minimum_classes
        sockets = t is not None and t.item_cls in upgrade.rules().socket_classes
        weapon = t is not None and upgrade.weapon_totals(t.item_cls)
        runes = numbers.get("runes")
        self.own_runes = int(runes) if isinstance(runes, (int, float)) else 0
        bare = bool(numbers.get("withoutRunes"))
        for key, (box, field) in self.floor_boxes.items():
            if key == "Sockets":
                shown = sockets
            elif key in upgrade.WEAPON_TOTALS:
                shown = weapon        # v0.72.0: an attack weapon's totals
            else:
                shown = offered and (key == "Life" or key in t.defences)
            tip = FLOOR_TIPS[key]
            note = ""
            if key == "DPS":
                # v1.0.0.10: one floor for the weapon, a share of its physical + elemental DPS
                own = upgrade.weapon_dps(numbers)
                value = upgrade.dps_floor(numbers)
                if own > 0:
                    tip += (f".\nPre-filled: {upgrade.rules().weapon_dps_share:.0%} of "
                            f"{grouped(float(int(own)), 6)} (your weapon's physical + "
                            "elemental DPS" + (", without your runes" if bare else "") + ")")
                    note = (f"{upgrade.rules().weapon_dps_share:.0%} of "
                            f"{grouped(float(int(own)), 6)}"
                            + (", without your runes" if bare else ""))
            else:
                value = numbers.get(self.NUMBER_OF[key])
                if bare and key != "Sockets" and floor_number(key, value):
                    tip += (".\nPre-filled from your item without its runes (your quality "
                            "kept): the site counts a listing as it is listed, and “Use my "
                            "runes” puts yours into it for the comparison")
            box.setToolTip(tip)
            field.setToolTip(tip)
            box.blockSignals(True)
            box.setChecked(False)
            box.blockSignals(False)
            field.set_value(floor_number(key, value))
            field.setEnabled(False)
            box.setVisible(shown)
            field.setVisible(shown)
            self.floor_notes[key].setText(note)
            self.floor_notes[key].setVisible(bool(note))
        self.floors_open = False
        self.floors_row.setVisible(offered or sockets or weapon)
        self._show_floors()
        self._socket_hint()

    def _show_floors(self) -> None:
        """The ticked floors with their fields; the others wait in one link ("Physical DPS,
        Critical Chance, Sockets: off") that opens the row (v1.0.0.22). A box that is
        hidden itself isn't offered for this slot."""
        off = []
        for key, (box, _field) in self.floor_boxes.items():
            offered = not box.isHidden()
            self.floor_holders[key].setVisible(offered and (box.isChecked()
                                                            or self.floors_open))
            if offered and not box.isChecked():
                off.append(box.text())
        self.floors_off.set_words("Show only the ticked floors" if self.floors_open
                                  else ", ".join(off) + ": off")
        self.floors_off.setToolTip("" if self.floors_open else
                                   "Totals of the item that aren't minimums now. A click "
                                   "shows them, pre-filled with your item's own numbers.")
        self.floors_off.setVisible(bool(off))
        self.floors_flow.updateGeometry()

    def _toggle_floors(self) -> None:
        self.floors_open = not self.floors_open
        self._show_floors()
        self._size_parts()

    def _floor_ticked(self, key: str, on: bool) -> None:
        self.floor_boxes[key][1].setEnabled(on)
        self._show_floors()
        self._sync_mix()          # one filter more or less
        self._socket_hint()
        self._refresh_cover()

    def _tick_totals(self, totals) -> None:
        """The totals the current item gets real value from, ticked at its own numbers
        (v0.69.0); only those shown with a number."""
        for key in totals:
            box, field = self.floor_boxes.get(key, (None, None))
            if box is not None and not box.isHidden() and not self.floors_row.isHidden() \
                    and field.value():
                box.setChecked(True)

    def cover_text(self, totals) -> str:
        """'covered by Energy Shield ≥ 308' (or what to tick for it). An attack weapon's
        line (v1.0.0.10) adds to its DPS total and to Physical or Elemental DPS: one ticked
        total covers it, and with none ticked the note names the first (DPS)."""
        ticked, open_ = [], []
        for key in totals:
            box, field = self.floor_boxes[key]
            value = field.value()
            if box.isChecked() and value:
                ticked.append(f"{box.text()} ≥ {grouped(value, 6)}")
            else:
                open_.append(box.text())
        if any(key in upgrade.WEAPON_TOTALS for key in totals):
            open_ = [] if ticked else open_[:1]
        parts = []
        if ticked:
            parts.append("covered by " + " and ".join(ticked))
        if open_:
            parts.append("left to the item's total: tick " + " and ".join(open_)
                         + " under Floors")
        return "; ".join(parts)

    def cover_chip(self, totals) -> str:
        """A covered line's chip: "in DPS floor" for its first ticked total, "floor off"
        while none of its totals is a minimum."""
        for key in totals:
            box, field = self.floor_boxes[key]
            if box.isChecked() and field.value():
                return f"in {TOTAL_SHORT.get(key, box.text())} floor"
        return "floor off"

    def _refresh_cover(self) -> None:
        """Each line a total covers: its chip and greying for the totals as they are."""
        covered = getattr(self, "covered", {})
        for key, line in list(self.keep_lines.items()) + list(self.stat_lines.items()):
            totals = covered.get(key)
            line.set_cover(self.cover_text(totals) if totals else "",
                           self.cover_chip(totals) if totals else "")

    def sockets_value(self) -> int | None:
        """The ticked least number of sockets, or None (v0.66.0)."""
        box, field = self.floor_boxes["Sockets"]
        value = field.value()
        if self.floors_row.isHidden() or box.isHidden() or not box.isChecked() \
                or not value or value < 1:
            return None
        return int(value)

    def _socket_hint(self) -> None:
        """With "Use my runes" on and the item's runes worth moving, suggest the minimum
        sockets: the estimate only puts in as many runes as a listing has sockets."""
        box, _field = self.floor_boxes["Sockets"]
        want = (self.runes.isChecked() and self.own_runes > 0 and not box.isHidden()
                and not self.floors_row.isHidden() and not box.isChecked())
        n = self.own_runes
        self.socket_hint.setText(
            f"“Use my runes” is on: tick Sockets (at least {n}) so the listings have room for "
            f"your {n} rune{'s' if n != 1 else ''}; the estimate only puts in as many runes "
            "as a listing has sockets." if want else "")
        self.socket_hint.setVisible(want)

    def floor_values(self) -> tuple[dict, float | None]:
        """(the ticked defence minimums {Armour/Evasion/EnergyShield: n}, the ticked life
        minimum or None): only shown, ticked fields with a number."""
        defences, life = {}, None
        if self.floors_row.isHidden():
            return defences, life
        for key, (box, field) in self.floor_boxes.items():
            value = field.value()
            if key == "Sockets" or box.isHidden() or not box.isChecked() or not value \
                    or value <= 0:
                continue
            if key == "Life":
                life = value
            else:
                defences[key] = value
        return defences, life

    def _rank_again(self) -> None:
        if self.stat_results or self.keep_results:
            self._show_stats(self.stat_results, self.skipped, "", keep_ticks=True)

    def _all_results(self) -> list[upgrade.StatResult]:
        """The Keep lines first, then the suggested stats."""
        return list(self.keep_results) + list(self.stat_results)

    def _line(self, key: str) -> StatLine | None:
        return self.keep_lines.get(key) or self.stat_lines.get(key)

    def _show_stats(self, results, skipped, problem: str, keep_ticks: bool = False,
                    keep: list | None = None) -> None:
        ranked = upgrade.rank_stats(results, self.goal) if results else []
        keep = self.keep_results if keep is None else keep
        kept = upgrade.rank_keep(keep, self.goal) if keep else []
        self.stat_results, self.skipped, self.keep_results = ranked, skipped, kept
        upgrade.mark_caps(kept, ranked)     # for this goal (v1.0.0.16), before the weights
        self.measured = upgrade.mix_weights(kept + ranked)
        t = self.target
        self.covered = {r.candidate.key: c for r in kept + ranked
                        if (c := upgrade.covered_by(r.candidate.template, t.item_cls,
                                                    t.defences))} if t is not None else {}
        fresh_totals = None
        if not keep_ticks or not self.ticks:
            # armour lines a total covers are searched through it (v0.69.0); an attack
            # weapon's are ticked and weighted, the totals their minimums (v0.74.7)
            picked, musts = upgrade.default_choice(kept, ranked, self.covered,
                                                   t.item_cls if t is not None else "")
            fresh_totals = upgrade.default_totals(kept, self.covered)
            self.ticks = {r.candidate.key: r.candidate.key in picked for r in kept + ranked}
            self.minimums = {r.candidate.key: r.candidate.minimum for r in kept + ranked}
            self.musts = {key: True for key in musts}
            self._count_choice = None
            self.weights, self.min_total = {}, None
            self._kept, self.show_all, self.show_keep_all = set(), False, False
            self.capped = set()
        # v1.0.0.26: a suggested stat of the same trade stat as one of your item's lines is
        # neither shown nor searched: the line under Keep is that stat (upgrade.twins)
        self.twins = upgrade.twins(kept, ranked)
        for key in self.twins:
            self.ticks[key] = False
            self.musts.pop(key, None)
        self._cap_floors(kept)
        self._clear_stats()
        self.stat_lines, self.keep_lines = {}, {}
        rows = {True: 0, False: 0}
        for res in kept + ranked:
            line = StatLine(res)
            key = res.candidate.key
            line.context = lambda k=key: (self.mode == "mix", self.weight_of(k))
            line.tick.setChecked(self.ticks.get(key, False))
            line.minimum.set_value(self.minimums.get(key, res.candidate.minimum))
            line.must.setChecked(self.musts.get(key, False))
            line.tick.toggled.connect(lambda on, k=key: self._ticked(k, on))
            line.must.toggled.connect(lambda on, k=key: self._must_set(k, on))
            line.minimum.editingFinished.connect(lambda k=key, f=line.minimum:
                                                 self._minimum_set(k, f.value()))
            line.weight.set_value(self.weight_of(key) or None)
            line.weight.editingFinished.connect(lambda k=key, f=line.weight:
                                                self._weight_set(k, f.value()))
            middle = Qt.AlignmentFlag.AlignVCenter
            row = rows[line.kept]
            rows[line.kept] += 2 if line.kept else 1
            if line.kept:
                grid = self.keep_grid
                grid.addWidget(line.cell, row, 0, middle)
                grid.addWidget(line.chip, row, 1, middle | Qt.AlignmentFlag.AlignLeft)
                grid.addWidget(line.gain, row, 2)
                grid.addWidget(line.more, row, 3)
                grid.addWidget(line.extra, row + 1, 0, 1, 4)
            else:
                grid = self.stats_grid
                grid.addWidget(line.cell, row, 0, middle)
                grid.addWidget(line.chip, row, 1, middle | Qt.AlignmentFlag.AlignLeft)
                grid.addWidget(line.gain, row, 2)
                grid.addWidget(line.minimum, row, 3)
                grid.addWidget(line.weight, row, 4)
                grid.addWidget(line.must, row, 5)
            # filled in once placed: a part shown before it had a parent was a window for
            # an instant (the maintainer's flashing windows, v0.68.1)
            twin = next((r for r in ranked if self.twins.get(r.candidate.key) == key), None)
            if twin is not None:
                line.twin = (f"Also a suggested stat, “{twin.candidate.text}” "
                             f"({_signed(twin.score)} % on top of your item): the same trade "
                             "stat, so it is shown and searched once, here, as your line")
            line.show(self.role_of, self.runes.isChecked())
            (self.keep_lines if line.kept else self.stat_lines)[key] = line
        self.keep_box.setVisible(bool(kept))
        self.stats_head.setVisible(bool(ranked))
        self._rescale(self.keep_grid_box)
        self._rescale(self.stats_grid_box)
        self._show_stat_lines()
        if fresh_totals is not None:
            self._tick_totals(fresh_totals)
        self._refresh_cover()
        tip = MEASURE_TIP
        if problem:
            self.stats_status.setText(problem)
        else:
            self.stats_status.setText("")
            if ranked:
                took = self.app.upgrade_service().timings.get(self.target.slot)
                tip += (f".\n{len(ranked)} stats measured"
                        + (f" in {took:.1f} s" if took else "")
                        + ", kept until the build changes. Ticked: the best for your goal")
        self.retry_button.setToolTip(tip)
        if skipped:
            self.skipped_line.setText(f"{len(skipped)} more can't be searched safely "
                                      "(hover for why).")
            self.skipped_line.setToolTip("\n".join(f"{c.template}: {c.problem}"
                                                   for c in skipped))
        else:
            self.skipped_line.setText("")
        self.skipped_line.setVisible(bool(skipped))
        self._fill_count()

    def _cap_floors(self, kept) -> None:
        """A line at its cap for the goal (v1.0.0.16, upgrade.mark_caps) is a floor: its
        minimum is the cap's value and, when it is worth searching, it is ticked and Must.
        Applied when a line's state changes (a new measurement, another goal), unless the
        user changed that line themselves; a line that leaves its cap takes its usual minimum
        back and stops being Must."""
        was = getattr(self, "capped", set())
        now = {r.candidate.key for r in kept if r.capped}
        tick_min = upgrade.rules().tick_min_gain
        for res in kept:
            key = res.candidate.key
            if (key in now) == (key in was) or key in self._kept:
                continue
            if key in now:
                self.minimums[key] = res.cap.value
                if res.score >= tick_min:
                    self.ticks[key] = self.musts[key] = True
            else:
                self.minimums[key] = res.candidate.minimum
                self.musts[key] = False
        self.capped = now

    def _stat_shown(self, key: str) -> bool:
        """A stat shows when it has a gain for the goal, is ticked, weighted or Must, or the
        user changed it (v0.53.0); the rest wait behind "Show N more stats". One of the
        item's own lines (Keep) shows when losing it costs something, or it is ticked, Must
        or changed by the user; the lines without an effect (±0, n/a) and the runes that
        "Use my runes" keeps wait behind Keep's own link (v1.0.0.20)."""
        if key in self._kept:
            return True
        keep = self.keep_lines.get(key)
        if keep is not None:
            r = keep.result
            if self.show_keep_all or self.ticks.get(key) or self.musts.get(key):
                return True
            if r.kind == "rune" and self.runes.isChecked():
                return False
            return bool(r.counted and r.score is not None and abs(r.score) >= 0.05)
        if key in self.twins:      # v1.0.0.26: shown under Keep, as your item's line
            return False
        if self.show_all:
            return True
        line = self.stat_lines.get(key)
        if line is None:
            return False
        r = line.result
        return bool((r.counted and r.score is not None and r.score >= 0.05)
                    or self.ticks.get(key) or self.musts.get(key)
                    or (self.weights.get(key) or 0) > 0)

    def hidden_stats(self) -> list[str]:
        """The stats behind the link (by the rule, whether the list is open or not)."""
        keep = self.show_all
        self.show_all = False
        try:
            return [k for k in self.stat_lines
                    if k not in self.twins and not self._stat_shown(k)]
        finally:
            self.show_all = keep

    def hidden_keep(self) -> list[str]:
        """The item's own lines behind Keep's link (by the rule, open or not)."""
        keep = self.show_keep_all
        self.show_keep_all = False
        try:
            return [k for k in self.keep_lines if not self._stat_shown(k)]
        finally:
            self.show_keep_all = keep

    def _show_stat_lines(self) -> None:
        """Each line shown or hidden by _stat_shown, its chip as things are now, the two
        links' words, the column's width again (the longest visible name may have
        changed). Best mix shows Weight where Normal shows Min; a Must stat's minimum
        still counts there, so Min stays while a shown stat is Must."""
        mix = self.mode == "mix"
        shown = {key: self._stat_shown(key)
                 for key in list(self.keep_lines) + list(self.stat_lines)}
        mins = not mix or any(shown[k] and self.musts.get(k) for k in self.stat_lines)
        self.min_head.setVisible(mins)
        for key, line in self.stat_lines.items():
            on = shown[key]
            for w in (line.cell, line.gain, line.must):
                w.setVisible(on)
            line.minimum.setVisible(on and mins)
            line.weight.setVisible(on and mix)
            line.paint_cover()
        for key, line in self.keep_lines.items():
            on = shown[key]
            for w in (line.cell, line.gain, line.more):
                w.setVisible(on)
            line.weight.setVisible(mix)
            line.weight_word.setVisible(mix)
            line.extra.setVisible(on and line.opened)
            line.paint_cover()
        hidden = len(self.hidden_stats())
        if self.show_all and hidden:
            self.more_stats.setText("Show fewer")
            self.more_stats.setToolTip("Only the stats with a gain for your goal and those "
                                       "you ticked, weighted or made Must")
        elif hidden:
            self.more_stats.setText(f"Show {hidden} more stat" + ("s" if hidden > 1 else ""))
            self.more_stats.setToolTip("Stats without a gain for your goal now: resistances "
                                       "and attributes already at their cap or requirement, "
                                       "lines Path of Building doesn't calculate, and the "
                                       "rest")
        self.more_stats.setVisible(bool(hidden))
        folded = self.hidden_keep()
        if self.show_keep_all and folded:
            self.more_keep.set_words("Show fewer")
            self.more_keep.setToolTip("Only the lines your build would miss and those you "
                                      "ticked or made Must")
        elif folded:
            runes = [k for k in folded if self.keep_lines[k].result.kind == "rune"]
            rest = len(folded) - len(runes)
            words = []
            if rest:
                words.append(f"{rest} line{'s' if rest != 1 else ''} with no effect for "
                             "your goal")
            if runes:
                words.append("runes kept by “Use my runes”" if rest else
                             f"{len(runes)} rune line{'s' if len(runes) != 1 else ''} kept "
                             "by “Use my runes”")
            self.more_keep.set_words(words[0], "· " + words[1] if len(words) > 1 else "")
            self.more_keep.setToolTip("Lines of your item that change nothing for your goal "
                                      "(±0) or that Path of Building doesn't calculate "
                                      "(n/a), and the runes “Use my runes” puts into the "
                                      "new item. A click shows them here.")
        self.more_keep.setVisible(bool(folded))
        self._size_parts()

    def _toggle_more_stats(self) -> None:
        self.show_all = not self.show_all
        self._show_stat_lines()

    def _toggle_more_keep(self) -> None:
        self.show_keep_all = not self.show_keep_all
        self._show_stat_lines()

    def _keep_shown(self, key: str) -> None:
        """A stat the user changed stays in the list (also after "Show fewer")."""
        if key not in self._kept:
            self._kept.add(key)

    def _clear_stats(self) -> None:
        for grid in (self.keep_grid, self.stats_grid):
            while grid.count():
                item = grid.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.deleteLater()
            # 1.0.0.38: the chip column is never empty, so its gap stays whether any chip
            # shows or not (an empty column loses its spacing: part 2's least width moved by
            # 10 px with the chips). Placed before it can show: no flash (v0.68.1)
            keep = QWidget()
            keep.setFixedSize(0, 0)
            grid.addWidget(keep, 0, 1)
            keep.show()      # now: added to a shown part it would show only a pass later

    def _ticked(self, key: str, on: bool) -> None:
        self.ticks[key] = on
        self._keep_shown(key)
        line = self._line(key)
        if line is not None:
            line.paint_cover()     # ticked on purpose: searched as a line again
        if not on and self.musts.get(key):      # an unticked stat isn't searched at all
            self.musts[key] = False
            if line is not None:
                line.must.blockSignals(True)
                line.must.setChecked(False)
                line.must.blockSignals(False)
        self._fill_count()

    def _must_set(self, key: str, on: bool) -> None:
        """A stat's Must (v0.48.1): always searched with its minimum, outside the count
        group; a must-have stat is ticked too."""
        self.musts[key] = on
        self._keep_shown(key)
        line = self._line(key)
        if on and not self.ticks.get(key) and line is not None:
            line.tick.setChecked(True)          # _ticked fills the count
            return
        self._show_stat_lines()                 # its chip, and Best mix's Min column
        self._fill_count()

    def _count_chosen(self) -> None:
        self._count_choice = self.count_box.currentData()
        self._fill_count()
        self._query_changed()

    def chosen_stats(self) -> list[tuple[str, upgrade.Candidate, bool]]:
        """[(key, candidate, must)] of the ticked stats that can be searched, the Keep lines
        first; one per trade stat (v0.63.0: a kept line and a suggested stat may be the same
        stat): a must-have one wins, else the first."""
        rows = []
        for res in self._all_results():
            key, cand = res.candidate.key, res.candidate
            if key in self.twins:     # v1.0.0.26: your item's line of that stat is the one
                continue
            if self.ticks.get(key) and cand.stat_id and not cand.problem:
                rows.append((key, cand, bool(self.musts.get(key))))
        must_ids = {c.stat_id for _k, c, m in rows if m}
        out, seen = [], set()
        for key, cand, must in rows:
            if cand.stat_id in seen or (not must and cand.stat_id in must_ids):
                continue
            seen.add(cand.stat_id)
            out.append((key, cand, must))
        return out

    def count_sizes(self) -> tuple[int, int]:
        """(stats in the "at least N" group, must-have stats): the ticked stats (Keep and
        suggested, one per trade stat) and the goal's "Always search for" stats, each by its
        Must."""
        group = musts = 0
        for _key, _cand, must in self.chosen_stats():
            if must:
                musts += 1
            else:
                group += 1
        for stat in self.goal.always:
            if stat.must:
                musts += 1
            else:
                group += 1
        return group, musts

    def _minimum_set(self, key: str, value: float | None) -> None:
        self.minimums[key] = value
        line = self._line(key)
        if line is not None:
            line.paint_cover()    # a Must's chip names its minimum
        self._sync_mix()          # Best mix's least sum starts from the minimums

    def _fill_count(self, keep: int | None = None) -> None:
        """'At least N' over the stats that aren't must-have: the user's choice, lowered (with
        a note) when must-have stats leave fewer; it comes back when they leave room."""
        group, musts = self.count_sizes()
        if keep is not None:
            self._count_choice = keep
        n, note = upgrade.count_plan(self._count_choice, group, musts)
        self.count_box.blockSignals(True)
        self.count_box.clear()
        for i in range(1, group + 1):
            self.count_box.addItem(str(i), i)
        self.count_box.setCurrentIndex(max(0, self.count_box.findData(n)))
        self.count_box.blockSignals(False)
        self.count_tail.setText(f"of the {group} other ticked stats" if musts
                                else f"of the {group} ticked stats")
        normal = self.mode != "mix"
        self.count_row.setVisible(group > 0 and normal)
        self.count_note.setText(note)
        self.count_note.setVisible(bool(note) and normal)
        self._sync_mix()
        self._search_tip()

    # ---- Best mix (v0.51.0) ----------------------------------------------------------------

    def set_mode(self, mode: str) -> None:
        if mode in uq.MODES and mode != self.mode_box.value():
            self.mode_box.set_value(mode)
        self._mode_changed()

    def _mode_changed(self) -> None:
        self.mode = self.mode_box.value()
        mix = self.mode == "mix"
        self.refused_box.hide()
        self.mode_line.setText(MODE_LINES[self.mode])
        self.weight_head.setVisible(mix)
        self._show_stat_lines()          # the Weight column, and the column's width
        self._fill_count()
        self._search_tip()

    def _search_tip(self) -> None:
        """Search's tooltip says how the site orders the listings it fetches, or, for Best
        mix with the browser extension in use, that it opens the search in the browser."""
        mix = self.mode == "mix"
        if mix and self.app.browser_bridge_on():
            self.search_button.setToolTip(BRIDGE_SEARCH_TIP)
            return
        self.search_button.setToolTip(
            "One weighted search and one fetch of the 10 listings with the highest weighted "
            "sum (only on this click)" if mix else
            "One search and one fetch of 10 listings on the trade site, "
            f"{self.sort_text()} (only on this click)")

    def weight_of(self, key: str) -> float:
        """A stat's weight: the user's, else the measured one (0 without a gain)."""
        own = self.weights.get(key)
        return own if own is not None else self.measured.weights.get(key, 0.0)

    def _weight_set(self, key: str, value: float | None) -> None:
        self.weights[key] = max(0.0, value) if value is not None else None
        self._keep_shown(key)
        line = self._line(key)
        if line is not None:
            line.weight.set_value(self.weight_of(key) or None)
            line.paint_cover()                  # "weighted" or "no weight"
        self._sync_mix()

    def _total_set(self) -> None:
        value = self.total_field.value()
        self.min_total = max(0.0, value) if value is not None else None
        self._sync_mix()

    def _reset_weights(self) -> None:
        self.weights, self.min_total = {}, None
        for key, line in list(self.keep_lines.items()) + list(self.stat_lines.items()):
            line.weight.set_value(self.weight_of(key) or None)
            line.paint_cover()
        self._sync_mix()

    def mix_parts(self) -> tuple[list[tuple[str, uq.Wanted]], list[str]]:
        """Best mix's weighted stats ([(key, Wanted with its weight)], the largest first,
        as many as the site's filter limit leaves) and what was left out, in words."""
        chosen, notes, zero, capped = [], [], [], []
        for key, cand, must in self.chosen_stats():
            # v0.72.0 (the maintainer's test, point 5): a must-have stat is required at its minimum
            # and weighted as well, so more of it ranks higher (a line at its cap, v1.0.0.16,
            # has no weight: only its floor)
            weight = self.weight_of(key)
            if weight > 0:
                chosen.append((key, uq.Wanted(cand.stat_id, None, cand.text, weight)))
            elif not must and key in getattr(self, "capped", ()):
                capped.append(cand.text)
            elif not must:
                zero.append(cand.text)
        chosen.sort(key=lambda kw: -kw[1].weight)
        if capped:
            notes.append(f"{len(capped)} ticked stat" + (" is" if len(capped) == 1 else "s are")
                         + " at a cap and not Must: left out (tick Must to require the "
                           "floor).")
        if zero:
            notes.append(f"{len(zero)} ticked stat" + (" has" if len(zero) == 1 else "s have")
                         + " no weight (no gain measured): left out.")
        loose = [a for a in self.goal.always if not a.must]
        if loose:
            notes.append(f"{len(loose)} “Always search for” stat"
                         + (" isn't" if len(loose) == 1 else "s aren't")
                         + " a must-have: it has no measured weight, so Best mix leaves it out "
                           "(tick Must to require it).")
        base = self._base_search()
        if base is not None and chosen:
            room = uq.mix_room(base, upgrade.rules().mix_max_filters)
            if len(chosen) > room:
                notes.append(f"{len(chosen) - room} smallest weight"
                             + ("s" if len(chosen) - room != 1 else "")
                             + f" left out: Path of Building never sends more than "
                               f"{upgrade.rules().mix_max_filters} filters in one search.")
                chosen = chosen[:room]
        return chosen, notes

    def least_total(self, chosen=None) -> float:
        """The least weighted sum: the user's, else the default from the weighted stats."""
        if self.min_total is not None:
            return self.min_total
        if chosen is None:
            chosen, _notes = self.mix_parts()
        mins = {r.candidate.key: r.candidate.minimum for r in self._all_results()}
        return upgrade.default_min_total((w.weight, self.minimums.get(k, mins.get(k)))
                                         for k, w in chosen)

    def _sync_mix(self) -> None:
        """Best mix's rows: the least sum and its gain in words, what is left out, which
        fields count (a must-have's minimum and weight, the others' weight)."""
        mix = self.mode == "mix"
        self.mix_row.setVisible(mix and bool(self.stat_results or self.keep_results))
        self.mix_help.setVisible(not self.mix_row.isHidden())
        for key, line in self.stat_lines.items():
            must = bool(self.musts.get(key))
            # only a ticked stat is weighted: the others' weight is dimmed (v0.62.5, the
            # user's report: it read as if they were in the search); a must too (v0.72.0)
            line.weight.setEnabled(bool(self.ticks.get(key)))
            line.minimum.setEnabled(line.result.candidate.minimum is not None
                                    and (must or not mix))
        for key, line in self.keep_lines.items():
            must = bool(self.musts.get(key))
            line.weight.setEnabled(bool(self.ticks.get(key)))
            line.minimum.setEnabled(line.result.candidate.minimum is not None
                                    and bool(line.result.candidate.stat_id)
                                    and (must or not mix))
        if not mix:
            self.mix_note.hide()
            self._refresh_summary()
            return
        chosen, notes = self.mix_parts()
        total = self.least_total(chosen)
        self.total_field.set_value(total)
        # v1.0.0.25 (the maintainer's report: "343 ≈ +34.3 %" while every listing found gained 1 to
        # 9 %): a listing replaces your item, whose own lines are weighted too
        own = self.own_sum(chosen)
        gain = self.measured.gain_of(total, own)
        self.total_gain.setText(f"≈ {_signed(gain)} % for your goal" if total else
                                "no minimum: the site only sorts")
        self.total_gain.setToolTip(self.own_sum_tip(total, own, chosen) if total else "")
        if not chosen:
            notes.insert(0, "Tick at least one stat with a weight to search a Best mix.")
        self.mix_note.setText(" ".join(notes))
        self.mix_note.setVisible(bool(notes))
        self._refresh_summary()

    def own_sum(self, chosen=None) -> float:
        """Your item's own weighted sum with the weights Best mix sends (v1.0.0.25): what a
        listing's sum is compared against."""
        if chosen is None:
            chosen, _notes = self.mix_parts()
        return upgrade.own_sum(self.keep_results, {w.id: w.weight for _k, w in chosen})

    def own_sum_tip(self, total: float, own: float, chosen) -> str:
        weighted = {w.id for _k, w in chosen}
        lines = [r.candidate.text for r in self.keep_results
                 if r.kind != "rune" and not r.candidate.problem
                 and r.candidate.stat_id in weighted]
        scale = self.measured.scale
        mine = (f"Your item's own lines make a weighted sum of {whole(own)} with the same "
                f"weights ({'; '.join(lines)}). " if lines else
                "None of your item's lines is weighted, so its own sum is 0. ")
        return (mine + f"A listing replaces it, so a sum of {whole(total)} is about "
                f"({whole(total)} − {whole(own)}) / {grouped(scale, 6)} = "
                f"{_signed(self.measured.gain_of(total, own))} % for your goal, read as a "
                "straight sum of the weights.\nThe sum doesn't see runes, quality, caps or how "
                "stats multiply: Path of Building compares each listing afterwards, and that "
                "is the gain shown in the results.")

    def sum_own(self) -> float:
        """Your item's own sum for the listings shown: the shown mix's, else today's."""
        if self.shown_mix is not None and self.shown_mix.settings.get("own") is not None:
            return float(self.shown_mix.settings["own"])
        return self.own_sum()

    def _query_changed(self) -> None:
        self._refresh_summary()   # nothing is sent: the next Search uses it

    def _refresh_summary(self) -> None:
        """What Search will send, in plain words ("7 filters: 4 weighted stats, DPS,
        category, max price"): under Search and, before any search, in part 3 (the plan's
        L2). Built here from the panel's own settings: nothing is sent for it."""
        search = self.current_search() if self.stat_results or self.keep_results else None
        words = ""
        if search is not None and not self._mix_problem(search):
            words = uq.filter_summary(uq.build_upgrade_query(search))
        self.filter_line.setText(words)
        self.filter_line.setVisible(bool(words))
        self._show_ready()

    def _show_ready(self) -> None:
        """Part 3 before any search of this slot: one quiet line and what Search will
        send."""
        mixes = self.target is not None and bool(
            self.app.upgrade_service().mixes(self.target))
        idle = self.check is None and not self.listings and not mixes
        words = self.filter_line.text()
        self.ready_line.setText(READY_TEXT + (f" Search will send {words}." if words else "")
                                if idle else "")
        self.ready_line.setVisible(idle)

    def ticked_ids(self) -> tuple[str, ...]:
        return self.searched_ticked

    # ---- the search (Part 5) -------------------------------------------------------------

    def current_search(self) -> uq.UpgradeSearch | None:
        t = self.target
        if t is None or t.problem:
            return None
        chosen = [(uq.Wanted(c.stat_id, self.minimums.get(k, c.minimum), c.text), must)
                  for k, c, must in self.chosen_stats()]
        own = [(uq.Wanted(a.id, a.min, a.text), a.must) for a in self.goal.always]
        # must-have: required ("and"), the maintainer's own first; the rest: "at least N of them"
        always = [w for w, must in own + chosen if must]
        ticked = [w for w, must in chosen + own if not must]
        group, musts = self.count_sizes()
        count, _note = upgrade.count_plan(self._count_choice, group, musts)
        level = int(self.details.info.level or 0) if self.details is not None else 0
        search = uq.UpgradeSearch(t.category, ticked, count, always, t.defences, level or None,
                                  self.filters())
        search.defence_min, search.life_min = self.floor_values()
        search.sockets_min = self.sockets_value()
        search.base_type = t.base_type
        if self.mode == "mix":
            chosen, _notes = self.mix_parts()
            search.mode, search.ticked, search.count = "mix", [], 0
            search.weighted = [w for _k, w in chosen]
            search.min_total = self.least_total(chosen)
        else:
            search.sort_stat = self.sort_stat()
        return search

    def sort_stat(self) -> str | None:
        """The trade stat a Normal search is sorted by on the site, highest first (v0.63.1,
        the maintainer's report: cheapest first brought the cheapest junk): of the ticked stats
        with a value (a Keep line or a suggestion), the one worth most for the goal (its
        measured gain or loss). None without one: the cheapest first."""
        score = {r.candidate.key: r.score for r in self._all_results() if r.counted}
        best = None
        for key, cand, _must in self.chosen_stats():
            if cand.minimum is None and cand.typical_value is None:
                continue          # searched for being there: no value to sort by
            if key in getattr(self, "capped", ()):
                continue          # at its cap (v1.0.0.16): more of it is worth nothing
            if best is None or score.get(key, 0.0) > score.get(best[0], 0.0):
                best = (key, cand)
        return best[1].stat_id if best is not None else None

    def sort_text(self) -> str:
        """How the next Normal search is ordered on the site, in words."""
        stat_id = self.sort_stat()
        if stat_id is None:
            return "the cheapest first"
        cand = next(c for _k, c, _m in self.chosen_stats() if c.stat_id == stat_id)
        return f"the highest “{cand.stat_text or cand.template}” first"

    def sort_words(self, search: uq.UpgradeSearch) -> tuple[str, str]:
        """What the trade site is asked to sort a search by (v1.0.0.13), for the results'
        count line: (a few words, the sentence for its tooltip). The app fetches the first
        listings in that order and only then works out their gain for the build."""
        if search.mode == "mix":
            return ("sorted by the weighted sum on the site",
                    "The trade site sorts this search by its weighted sum, the highest first")
        stat_id = search.sort_stat
        text = next((w.text for w in search.always + search.ticked if w.id == stat_id), "") \
            if stat_id else ""
        if stat_id and text:
            return (f"sorted by {upgrade.short_stat(text)} on the site",
                    f"The trade site sorts this search by “{text}”, the highest first (the "
                    "ticked stat worth most for your goal)")
        return ("cheapest first on the site",
                "The trade site sorts this search by price, the cheapest first (no ticked "
                "stat has a value to sort by)")

    def count_words(self, shown: int, total: int) -> tuple[str, str]:
        """The results' count line and its tooltip (v1.0.0.13, the maintainer's decision of
        2026-12-11): how many the site found, what it sorted them by, how many of those
        were fetched: "101 found · sorted by Phys dmg on the site · 10 fetched". Nothing is
        sent for it: the words were kept with the search."""
        mix = self.shown_mix
        words = (mix.settings.get("sorted") if mix is not None else None) or ("", "")
        browser = mix is not None and bool(mix.browser)
        got = f"{shown} from your browser" if browser else f"{shown} fetched"
        if not words[0]:
            return f"{shown} of {total} listings", ""
        tip = (f"{words[1]}. The {shown} listing{'s' if shown != 1 else ''} here "
               f"{'are' if shown != 1 else 'is'} the first in that order; "
               "Path of Building works out each one's gain for your build afterwards, so "
               "the best listing for you can be further down the site's list"
               + (" (“Load more” on the site adds the next ones)." if browser
                  else " (Load 10 more fetches the next ones)."))
        return f"{total} found · {words[0]} · {got}", tip

    def _base_search(self) -> uq.UpgradeSearch | None:
        """The search without its weighted stats (Best mix's filter count)."""
        t = self.target
        if t is None or t.problem:
            return None
        musts = sum(1 for _k, _c, must in self.chosen_stats() if must)
        musts += sum(1 for a in self.goal.always if a.must)
        level = int(self.details.info.level or 0) if self.details is not None else 0
        defence_min, life_min = self.floor_values()
        return uq.UpgradeSearch(t.category, always=[uq.Wanted("x.y")] * musts,
                                defences=t.defences, character_level=level or None,
                                filters=self.filters(), defence_min=defence_min,
                                life_min=life_min, sockets_min=self.sockets_value(),
                                base_type=t.base_type)

    def _mix_problem(self, search: uq.UpgradeSearch) -> str:
        if search.mode == "mix" and not search.weighted:
            return "Best mix needs at least one ticked stat with a weight."
        return ""

    def open_search(self) -> None:
        """"Open this search on the trade site": the query as the search sends it (the max
        price converted), in the browser's address: upgrade_query.query_to_send, the same
        function Search uses (v0.62.5). Sends nothing itself."""
        search = self.current_search()
        if search is None:
            return
        problem = self._mix_problem(search)
        if problem:
            self.search_note.setText(problem)
            return
        query = self.app.upgrade_service().address_query(search)
        name, tip = self._mix_words(search)
        self._open_marked(query, search.mode, name, tip, self.snapshot(search))

    def _open_marked(self, query, mode: str, name: str, tip: str, settings: dict) -> None:
        """Opens the search in the browser with a new one-time marker in the address's
        fragment and remembers it (in memory), so the listings the browser extension passes
        on for it come back to this panel (v0.74.0; the marker since
        feature/trade-site-compare: the extension passes nothing from a page without one)."""
        inbox = self.app.browser_inbox()
        marker = inbox.new_marker() if self.target is not None else ""
        problem = self.app.open_search(query, marker)
        if problem:
            self.search_note.setText(problem)
            return
        if self.target is None:
            return
        from ..browser.inbox import OpenedSearch
        inbox.note_opened(OpenedSearch(
            query=query.to_json(), marker=marker, league=self.app.pricing_league(),
            slot_key=self.target.key, mode=mode, name=name, tip=tip,
            settings=dict(settings), sent=query))

    def add_browser_listings(self, found, listings) -> None:
        """Listings the browser extension passed on for a search opened from this panel
        (v0.74.0): shown with the normal results as a mix ("Browser · <name>"; the row of
        the same search when the app ran it before, v1.0.0.15),
        compared with the build like the app's own, sorted the same way. This tool sent no
        request for them; the site's "Load more", clicked in the browser, adds the next
        ones here. No "Load 10 more" here: the app doesn't fetch the browser's search."""
        from ..pricing.trade import PriceCheck, SearchResult
        service = self.app.upgrade_service()
        mix = next((m for m in service.mixes(self.target) if m.browser == found.search_id),
                   None)
        if mix is None:
            opened = found.opened
            rates = None
            try:
                rates = self.app.price_cache().cached_table(found.league)
            except Exception:   # noqa: BLE001  (no saved rates: prices stay unconverted)
                rates = None
            check = PriceCheck(SearchResult(found.search_id, found.total, ()), (), (), "")
            # the row of the same search (what was asked, v1.0.0.15): a browser run of a
            # search the app also ran takes that row, as its latest run
            key = opened.settings.get("intent") or "browser:" + found.search_id
            mix = upgrade.Mix(f"Browser · {opened.name}", opened.tip, opened.mode,
                              key, opened.sent,
                              dict(opened.settings), check, service.converter(rates),
                              browser=found.search_id, at=time_of_day())
            service.remember(self.target, mix)
        elif found.total and mix.check is not None and mix.check.search.total != found.total:
            mix.check = replace(mix.check, search=replace(mix.check.search, total=found.total))
        if mix is not self.shown_mix:
            self.show_mix(mix)
        self.from_memory = False    # these arrive now
        self.check = mix.check
        count = len(listings)
        self.search_note.setText(
            f"From your browser: {count} listing{'s' if count != 1 else ''} of the search "
            "opened on the trade site (this tool sent no request; “Load more” on the site "
            "adds the next ones here).")
        held = {r.listing.id for r in self.listings}   # the search opened again
        self._add_listings([listing for listing in listings if listing.id not in held])

    def clear_notes(self) -> None:
        """A new search starts from a clean slate (v0.62.5): the last search's note and its
        red refusal are gone before anything else is said."""
        self.search_note.setText("")
        self.refused_text.setText("")
        self.refused_box.hide()

    def search(self) -> None:
        """Search: one search and one fetch of 10 (only on this click). Best mix with the
        browser extension in use (v0.74.6): opens the search in the browser at once, as
        "Open this search on the trade site" does, instead of first sending the weighted
        search the site refuses this tool; the extension passes the browser's listings
        back here. Without the extension, as before."""
        self.clear_notes()
        search = self.current_search()
        if search is None:
            return
        problem = self._mix_problem(search)
        if problem:
            self.search_note.setText(problem)
            return
        if search.mode == "mix" and self.app.browser_bridge_on():
            self.open_search()
            if not self.search_note.text():
                self.search_note.setText(BRIDGE_SEARCH_NOTE)
            self._search_tip()
            return
        service = self.app.upgrade_service()
        service.cancel_compare()
        self.searched_mode = search.mode
        self.searched_ticked = tuple(w.id for w in search.always + search.ticked
                                     + search.weighted)
        self._pending = self._mix_words(search) + (self.snapshot(search), search.mode,
                                                   self.target)
        self.search_note.setText("Searching the trade site…")
        self.search_button.setEnabled(False)
        started = service.search(search, lambda text: self.search_note.setText(text),
                                 self._search_done, self._search_failed)
        if not started:
            self.search_button.setEnabled(True)

    def _search_done(self, payload) -> None:
        from .result_view import result_rows
        check, convert = payload
        self.search_button.setEnabled(True)
        asked = self._pending[-1] if self._pending is not None else None
        if asked is not None and (self.target is None or self.target.key != asked.key):
            self._keep_unshown(check, convert, asked)   # another slot was picked meanwhile
            return
        self.check, self.convert = check, convert
        notes = [getattr(self.app.upgrade_service(), "price_note", ""),   # v0.48.5
                 "From the cache (the same search a moment ago)." if check.from_cache else ""]
        self.search_note.setText(" ".join(n for n in notes if n))
        self._clear_results()
        self.check, self.convert = check, convert
        self.show_worse = bool(self.app.settings.upgrade_show_worse)
        self.more_fetches = 0
        service = self.app.upgrade_service()
        if self._pending is not None and service.last_sent is not None \
                and self.target is not None:
            mix = self._new_mix(check, convert, self.listings, self.rows)
            service.remember(self.target, mix)
            self.shown_mix = mix
        self._pending = None
        self.from_memory = False
        self._add_listings(check.listings)
        if self.pinned:                 # stacked: the results are below the stats
            self.show_results()

    def _new_mix(self, check, convert, listings: list, rows: list) -> upgrade.Mix:
        """The finished search (`_pending`) as a Mixes row."""
        service = self.app.upgrade_service()
        name, tip, settings, mode, _target = self._pending
        # keyed by what was asked, not by what was sent (v1.0.0.15): the same search
        # again, also at another hour's rates, refreshes its row
        key = settings.get("intent") or service.last_sent.key()
        return upgrade.Mix(name, tip, mode, key, service.last_sent, settings, check, convert,
                           listings, rows, at=time_of_day())

    def _keep_unshown(self, check, convert, asked) -> None:
        """A search whose slot isn't shown any more (review finding BB-4): kept among its own
        slot's Mixes, never shown or compared in the slot shown now. Its listings are
        compared when its row is clicked (`show_mix`)."""
        service = self.app.upgrade_service()
        if service.last_sent is not None:
            service.remember(asked, self._new_mix(check, convert,
                                                  *self._results_of(check.listings, convert)))
        self._pending = None
        self.search_note.setText(f"The search for {asked.label or asked.slot} is kept in that "
                                 "slot's Mixes.")

    @staticmethod
    def _results_of(listings, convert) -> tuple[list, list]:
        """(the results, their rows) of newly fetched listings."""
        from .result_view import result_rows
        rows = result_rows(listings, datetime.now(timezone.utc), convert)
        return [upgrade.ListingResult(r.listing, price=r.primary) for r in rows], rows

    def _search_failed(self, text: str) -> None:
        self.search_button.setEnabled(True)
        if self.searched_mode == "mix" and self.app.upgrade_service().last_refused:
            self.search_note.setText("")
            self.refused_text.setText(REFUSED_TEXT.format(why=text))
            self.refused_box.show()
            return
        self.search_note.setText(text)

    def sum_scale(self) -> float:
        """The readable weights' power of ten (a listing's weighted sum as a gain): the shown
        mix's, else the measured one."""
        if self.shown_mix is not None and self.shown_mix.settings.get("scale"):
            return float(self.shown_mix.settings["scale"])
        return self.measured.scale

    def load_more(self) -> None:
        if self.check is None:
            return
        self.more_results.setEnabled(False)
        self.search_note.setText("Loading 10 more…")
        check, mix = self.check, self.shown_mix
        if not self.app.upgrade_service().more(
                check, len(self.listings),
                lambda listings: self._more_done(listings, check, mix), self._more_failed):
            self.more_results.setEnabled(True)

    def _more_done(self, listings, check, mix) -> None:
        self.more_results.setEnabled(True)
        self.search_note.setText("")
        if self.check is not check:      # another search or slot is shown by now: they
            if mix is not None:          # belong to the one they were asked for (BB-4)
                results, rows = self._results_of(listings, mix.convert)
                mix.listings += results
                mix.rows += rows
                mix.more_fetches += 1
                self._fill_mixes()
            return
        self.more_fetches += 1
        if self.shown_mix is not None:
            self.shown_mix.more_fetches = self.more_fetches
        self._add_listings(listings)

    def _more_failed(self, text: str) -> None:
        self.more_results.setEnabled(True)
        self.search_note.setText(text)

    def _add_listings(self, listings) -> None:
        results, rows = self._results_of(listings, self.convert)
        self.listings += results
        self.rows += rows
        self._refill()
        # the ones still waiting too: a new compare() drops the rest of the one before
        waiting = [r.listing for r in self.listings if r.measure is None and not r.problem]
        if rows and waiting and self.target is not None:
            self.app.upgrade_service().compare(self.target, waiting, self.fill(),
                                               self._compared, self._compared_all)

    def _compared(self, listing, measure, assumed, notes, problem) -> None:
        for result in self.listings:
            if result.listing is listing:
                result.measure, result.assumed = measure, list(assumed)
                result.notes = list(notes)
                result.problem = problem
                upgrade.judge(result, self.goal)
                break
        if not self.refill_timer.isActive():   # the next few come within milliseconds
            self.refill_timer.start()

    def _compared_all(self) -> None:
        self._refill()

    def _judge_all(self) -> None:
        for result in self.listings:
            upgrade.judge(result, self.goal)
        if self.target is not None:     # the kept searches are judged by the new goal too
            for mix in self.app.upgrade_service().mixes(self.target):
                for result in mix.listings:
                    upgrade.judge(result, self.goal)
        self._refill()

    def _sort_changed(self) -> None:
        self.sort = self.sort_box.value()
        self._refill()

    def _clear_results(self) -> None:
        self.listings, self.rows = [], []
        self.check, self.convert, self.shown_mix = None, None, None
        self.from_memory = False
        self._refill()

    def slot_floor(self) -> float | None:
        """The value rule's price floor of this slot (v1.0.0.14): over the upgrades of all its
        kept searches and of the listings shown, together, so every row and every search
        is ranked with the same one."""
        mixes = self.app.upgrade_service().mixes(self.target) if self.target else []
        groups = [m.listings for m in mixes]
        if not any(g is self.listings for g in groups):
            groups.append(self.listings)
        self.value_floor = upgrade.value_floor(groups)
        return self.value_floor

    def value_tip(self) -> str:
        """The Value rule in words, with the slot's price floor as it is now."""
        floor, words = self.value_floor, ""
        if floor:
            say = getattr(self.convert, "words", None)
            words = say(floor) if say else f"{floor:.2g} (in the exchange's main currency)"
        return upgrade.value_tip(floor=words)

    def _refill(self) -> None:
        """The listings in the chosen order (no request: sorting and judging are local)."""
        self.refill_timer.stop()
        upgrade.value_rank(self.listings, floor=self.slot_floor())
        tip = self.value_tip()
        self.sort_box.button("value").setToolTip(tip)
        for label in self.value_heads:
            label.setToolTip(tip)
        while self.list_col.count():
            item = self.list_col.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        row_of = {id(r.listing): r for r in self.rows}
        self.sums_shown = self.sum_box.isChecked() and any(
            r.listing.weight_sum is not None for r in self.listings)
        self.sum_head.setVisible(self.sums_shown)
        for result in upgrade.sorted_results(self.listings, self.sort):
            if not self.show_worse and self.worse(result):
                continue
            widget = ListingRow(result, row_of[id(result.listing)], self)
            self._rescale(widget)
            self.list_col.addWidget(widget)
            widget.show()
        self._fit_prices()
        self._show_results_state()
        self._fill_mixes()

    def _fit_prices(self) -> None:
        """The price column as wide as its longest price (at least PRICE_WIDTH, at most
        PRICE_MAX at scale 1), the heading and every row alike, so a price in another
        currency ("2,536 div (1 mirror)") shows whole (v0.74.4). From the fonts, so the
        width follows the text scale like the other columns. A price still wider than
        PRICE_MAX shows its converted part only ("2,536 div"; the tooltip has what was
        asked): never cut."""
        rows = [w for w in self.list_box.findChildren(ListingRow) if not w.isHidden()]
        scale = self.scale or 1.0

        def need(row, text):
            row.price.ensurePolished()
            return (row.price.fontMetrics().horizontalAdvance(text) + 6) / scale
        base = PRICE_WIDTH
        for row in rows:
            text = row.price_full
            if need(row, text) > PRICE_MAX:
                text = row.price_short
            row.price.setText(text)
            base = max(base, need(row, text))
        base = min(math.ceil(base), PRICE_MAX)
        for label in (self.price_head, *(row.price for row in rows)):
            fixed_width(label, base)
            label.setFixedWidth(round(base * scale))

    @staticmethod
    def worse(result: upgrade.ListingResult) -> bool:
        """A listing that isn't an upgrade, once compared (v0.64.0): hidden at first. One
        still being compared is shown ("…")."""
        compared = result.measure is not None or bool(result.problem)
        return compared and not result.upgrade

    def hidden_worse(self) -> int:
        return 0 if self.show_worse else sum(1 for r in self.listings if self.worse(r))

    def _toggle_worse(self) -> None:
        self.show_worse = not self.show_worse
        self._refill()

    def _worse_default_set(self, on: bool) -> None:
        """"Always show worse listings" (Settings' upgrade_show_worse): saved, and applied
        to the listings shown now."""
        self.app.settings.upgrade_show_worse = bool(on)
        self.app.settings.save(self.app.settings_path)
        self.show_worse = bool(on)
        self._refill()

    def more_left(self) -> int:
        """How many more "Load 10 more" fetches are offered while the search has found no
        upgrade (data/upgrade_search.json results.more_without_upgrade); None-like large once
        it has one: then it goes on to the end of the search, as before."""
        if any(r.upgrade for r in self.listings):
            return 1 << 30
        return max(0, upgrade.rules().more_without_upgrade - self.more_fetches)

    def _show_results_state(self) -> None:
        shown = bool(self.listings)
        self.results_head.setVisible(shown)
        self.columns_head.setVisible(shown)
        check = self.check
        total = check.search.total if check is not None else 0
        done = all(r.measure is not None or r.problem for r in self.listings)
        hidden = self.hidden_worse()
        worse = sum(1 for r in self.listings if self.worse(r))
        upgrades = any(r.upgrade for r in self.listings)
        title, title_tip = self.title_words()
        self.results_title.setText(title)
        self.results_title.setToolTip(title_tip)
        if shown:
            # one count line (v1.0.0.19): found, the site's order, fetched, upgrades, worse
            text, tip = self.count_words(len(self.listings), total)
            ups = sum(1 for r in self.listings if r.upgrade)
            parts = [text, f"{ups} upgrade{'s' if ups != 1 else ''}" if done
                     else "comparing…"]
            link = ""
            if worse:
                link = f"{worse} worse: " + ("show" if hidden else "hide")
                tip += ("\n" if tip else "") + WORSE_TIP
            self.count_text = " · ".join(parts + ([link] if link else []))
            marked = html.escape(" · ".join(parts))
            if link:
                colour = theme_of(self).accent_hi
                marked += (f' · <a href="worse" style="color:{colour}; '
                           f'text-decoration:none">{html.escape(link)}</a>')
            self.results_count.setText(marked)
            self.results_count.setToolTip(tip)
        else:
            self.count_text = ""
        more = check is not None and len(self.listings) < min(len(check.search.ids), total)
        tried_out = more and done and not upgrades and self.more_left() <= 0
        if check is None:
            self.empty_line.setText("")
        elif not self.listings:
            self.empty_line.setText("Nothing found: fewer ticked stats, a lower minimum or a "
                                    "higher price finds more.")
        elif tried_out:
            self.empty_line.setText(
                f"No upgrade in {len(self.listings)} listings ({self.more_fetches} more "
                "fetches): change the search: fewer Must stats, lower minimums or a higher "
                "price.")
        elif done and not upgrades:
            left = self.more_left() if more else 0
            self.empty_line.setText(EMPTY_TEXT + (
                f" Load 10 more to keep looking ({left} more "
                f"fetch{'es' if left != 1 else ''} while none is found)." if left else ""))
        else:
            self.empty_line.setText("")
        self.empty_line.setVisible(bool(self.empty_line.text()))
        self.more_results.setVisible(more and not tried_out)
        self._show_ready()

    def title_words(self) -> tuple[str, str]:
        """The results' heading and its tooltip (v1.0.0.19): the shown search's mode and name
        and when it ran ("Best mix · Phys + Crit +2 · searched 14:32"), or "· kept from
        earlier" for a kept search shown again (no request: said in the tooltip)."""
        mix = self.shown_mix
        if mix is None or not self.listings:
            return "", ""
        tail = "kept from earlier" if self.from_memory else (
            f"searched {mix.at}" if mix.at else "")
        words = " · ".join(w for w in (uq.MODE_LABELS.get(mix.mode, ""), mix.name, tail) if w)
        tip = "\n".join(w for w in (
            mix.tip, mix_when(mix),
            "Shown again from memory: nothing was sent." if self.from_memory else "") if w)
        return words, tip

    # ---- the mixes (v0.52.0) -----------------------------------------------------------------

    def intent_key(self, search: uq.UpgradeSearch) -> str:
        """What this search asks for (upgrade_query.intent_key with the league): a kept
        search's identity in the Mixes table (v1.0.0.15)."""
        return uq.intent_key(search, self.app.pricing_league())

    def snapshot(self, search: uq.UpgradeSearch | None = None) -> dict:
        """The panel's search settings, to copy back later (memory only). With the `search`
        they made: also what the site is asked to sort it by, in words ("sorted", v1.0.0.13),
        and what was asked as one key ("intent", v1.0.0.15)."""
        return {"sorted": self.sort_words(search) if search is not None else None,
                "intent": self.intent_key(search) if search is not None else "",
                "mode": self.mode, "ticks": dict(self.ticks), "musts": dict(self.musts),
                "minimums": dict(self.minimums), "weights": dict(self.weights),
                "min_total": self.min_total, "count": self._count_choice,
                "filters": self.filters().to_dict(), "runes": self.runes.isChecked(),
                "quality": self.quality.isChecked(), "ticked_ids": self.searched_ticked,
                "fill": self.fill(), "scale": self.measured.scale,
                "own": self.own_sum() if self.mode == "mix" else None,
                "floors": {k: (b.isChecked(), f.value())
                           for k, (b, f) in self.floor_boxes.items()}}

    def _mix_words(self, search: uq.UpgradeSearch) -> tuple[str, str]:
        """A search's short name ('Crit + ES +2, max 5 div'; its mode is the row's tag) and
        its full description."""
        f = search.filters
        label = uq.CURRENCY_LABELS.get(f.currency, f.currency)
        max_text = f"max {grouped(f.max_price, 6)} {label}" if f.max_price else "any price"
        if search.mode == "mix":
            texts = [w.text for w in search.weighted] + [w.text for w in search.always]
            lines = [f"Best mix: weighted sum at least {grouped(search.min_total or 0, 6)}"]
            lines += [f"  {w.text} × {grouped(w.weight, 6)}" for w in search.weighted]
        else:
            texts = [w.text for w in search.always] + [w.text for w in search.ticked]
            lines = [f"At least {search.count} of:"] if search.ticked else []
            if search.sort_stat:
                lines.insert(0, f"Sorted on the site: {self.sort_text()}")
            lines += [f"  {w.text}" + (f" (min {grouped(w.min, 6)})" if w.min is not None else "")
                      for w in search.ticked]
        lines += [f"Must: {w.text}" + (f" (min {grouped(w.min, 6)})" if w.min is not None else "")
                  for w in search.always]
        floors = [f"{FLOOR_WORDS[k]} ≥ {grouped(v, 6)}" for k, v in search.defence_min.items()]
        if search.life_min:
            floors.append(f"life ≥ {grouped(search.life_min, 6)}")
        if search.sockets_min:
            floors.append(f"{search.sockets_min} socket" + ("s" if search.sockets_min != 1
                                                            else "") + " or more")
        bits = [max_text, "same armour type" if f.armour == "same" and search.defences
                else "", *floors, "up to my level" if f.level else "",
                {"rare": "rare", "unique": "unique"}.get(f.rarity, ""),
                "not corrupted" if f.corrupted == "no" else ""]
        lines.append("Filters: " + ", ".join(b for b in bits if b))
        return upgrade.mix_name(texts, max_text), "\n".join(lines)

    def _fill_mixes(self) -> None:
        """The Mixes table: one row per kept search of this slot, newest first."""
        while self.mix_col.count():
            item = self.mix_col.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        mixes = self.app.upgrade_service().mixes(self.target) if self.target else []
        self.mixes_box.setVisible(bool(mixes))
        if not mixes:
            return
        # one price floor for the whole slot: every search's best listing and the ★ are
        # judged with the same one (v1.0.0.14)
        floor = self.slot_floor()
        summaries = [upgrade.mix_summary(m.listings, floor=floor) for m in mixes]
        best = upgrade.best_mix(summaries)
        for i in reversed(range(len(mixes))):
            row = MixRow(mixes[i], summaries[i], i == best, mixes[i] is self.shown_mix, self)
            self._rescale(row)
            self.mix_col.addWidget(row)
            row.show()
        self.copy_button.setEnabled(self.shown_mix is not None)

    def mix_rows(self) -> list[MixRow]:
        out = []
        for i in range(self.mix_col.count()):
            w = self.mix_col.itemAt(i).widget()
            if isinstance(w, MixRow):
                out.append(w)
        return out

    def show_mix(self, mix: upgrade.Mix) -> None:
        """Shows a kept search's listings again, from memory: no request. Listings whose
        comparison was dropped (a newer search came) are compared again, locally."""
        if mix is None or mix is self.shown_mix:
            return
        service = self.app.upgrade_service()
        service.cancel_compare()
        self.check, self.convert = mix.check, mix.convert
        self.listings, self.rows = mix.listings, mix.rows
        self.shown_mix = mix
        self.more_fetches = mix.more_fetches
        self.show_worse = bool(self.app.settings.upgrade_show_worse)
        self.searched_mode = mix.mode
        self.searched_ticked = tuple(mix.settings.get("ticked_ids") or ())
        self.refused_box.hide()
        self.from_memory = True     # the heading says "kept from earlier"
        self.search_note.setText("")
        for result in self.listings:
            upgrade.judge(result, self.goal)
        self._refill()
        waiting = [r.listing for r in self.listings if r.measure is None and not r.problem]
        if waiting and self.target is not None:
            service.compare(self.target, waiting, mix.settings.get("fill"), self._compared,
                            self._compared_all)

    def open_mix(self, mix: upgrade.Mix) -> None:
        """A mix's ↗: its query as it was sent, in the browser's address (with a new
        marker)."""
        self._open_marked(mix.sent, mix.mode, mix.name.removeprefix("Browser · "), mix.tip,
                          mix.settings)

    def copy_mix(self, mix: upgrade.Mix | None) -> None:
        """"Use this mix's settings": its stats (ticks, musts, minimums, weights), the least
        sum, "at least N", the mode and the filters back into the panel. Sends nothing; a
        stat the slot no longer offers is left out."""
        if mix is None:
            return
        st = mix.settings
        keys = {r.candidate.key for r in self._all_results()}
        self.ticks = {k: bool((st.get("ticks") or {}).get(k)) for k in keys}
        self.musts = {k: v for k, v in (st.get("musts") or {}).items() if k in keys}
        self.minimums.update({k: v for k, v in (st.get("minimums") or {}).items()
                              if k in keys})
        self.weights = {k: v for k, v in (st.get("weights") or {}).items() if k in keys}
        self.min_total = st.get("min_total")
        self._count_choice = st.get("count")
        f = uq.UpgradeFilters.from_dict(st.get("filters"))
        widgets = (self.max_price, self.currency, self.armour, self.level, self.rarity,
                   self.corrupted, self.status, self.runes, self.quality)
        for w in widgets:
            w.blockSignals(True)
        self.max_price.set_value(f.max_price)
        self.currency.setCurrentIndex(max(0, self.currency.findData(f.currency)))
        self.armour.set_value(f.armour)
        self.level.setChecked(f.level)
        self.rarity.setCurrentIndex(max(0, self.rarity.findData(f.rarity)))
        self.corrupted.setCurrentIndex(max(0, self.corrupted.findData(f.corrupted)))
        self.status.setCurrentIndex(max(0, self.status.findData(f.status)))
        self.runes.setChecked(bool(st.get("runes")))
        self.quality.setChecked(bool(st.get("quality")))
        for w in widgets:
            w.blockSignals(False)
        self._refresh_keep()
        for key, (on, value) in (st.get("floors") or {}).items():
            if key in self.floor_boxes:
                box, field = self.floor_boxes[key]
                field.set_value(value)
                box.setChecked(bool(on) and not box.isHidden())
        self.more_button.setChecked(f.rarity != "any" or f.corrupted != "any"
                                    or f.status != "securable")
        self.mode_box.set_value(st.get("mode") if st.get("mode") in uq.MODES else "normal")
        self.mode = self.mode_box.value()
        self._show_stats(self.stat_results, self.skipped, "", keep_ticks=True)
        self._mode_changed()
        self._options_changed()     # the filters as usual (the settings' upgrade_options)
        self.search_note.setText(f"“{mix.name}” copied into the panel: change one thing and "
                                 "press Search.")

    def mix_menu(self, mix: upgrade.Mix) -> QMenu:
        """A kept search's right-click (v1.0.0.19): its listings again, its settings back
        into the panel, its query on the trade site. Only the last one leaves the app, in
        the browser, on that click."""
        menu = QMenu(self)
        menu.addAction("Show its listings again", lambda: self.show_mix(mix))
        menu.addAction("Use this mix's settings", lambda: self.copy_mix(mix))
        menu.addAction("Open on trade site", lambda: self.open_mix(mix))
        return menu

    # ---- a listing's menu ----------------------------------------------------------------

    def row_menu(self, row: ListingRow) -> QMenu:
        menu = QMenu(self)
        listing = row.row.listing
        menu.addAction("Compare with build",
                       lambda: self.app.compare_listing(listing, self.fill(),
                                                        self.ticked_ids()))
        if listing.seller:
            menu.addAction("Open on trade site",
                           lambda: self.app.open_listing(listing, self.ticked_ids()))
        return menu
