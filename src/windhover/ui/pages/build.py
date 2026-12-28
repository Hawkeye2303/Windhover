"""Build page (v0.34.0, layout "A3" of the redesign; docs/ui.md "Build", docs/pob-compare.md 4g).

The build comparison's setup (Ctrl+Alt+B), one layout in every theme:
- left, the gear arranged like a character's inventory (ui/inventory.py): Weapon set I / II,
  the equipment, flasks and charms, the tree's jewels. Each item shows its picture when the
  app already has it (a picture link remembered from a trade search, the icon cached), else
  our own symbol; hovering shows our item tooltip beside it. Slots changed with "Equip" are
  marked, with Undo per slot; "1 change" and "Reset to PoB file" sit above.
  "Load pictures" downloads the known but not yet cached pictures, only on that click.
- right, the chosen build: name, level, class, file age; two tabs (v0.48.0). Overview: DPS
  with the DPS skill, life, energy shield, mana, EHP, resistances and up to six starred
  numbers; Recalculate (the only control here that starts PoB); item set, skill set, tree;
  the newest builds with "All builds…"; PoB's status. All stats: every number of
  data/pob_stats.json PoB has a value for, grouped, with a search field and a star per row
  (pob/all_stats.py); only its list scrolls.
- "Comparison settings" opens Settings → Path of Building (v0.61.0: best slot rule, how
  long PoB stays loaded, PoB folder, builds folder; a sheet over this page before); "All
  builds…" (filter, Refresh, Choose file…) opens as a sheet over the page.
- "Paste an item" (v0.42.0): the user pastes an item's text with Ctrl+V and the comparison
  opens; the field reads nothing by itself (no button that reads the clipboard, no
  listener, no context menu) and keeps none of the text.
Opening the page reads the build files only; it never starts the PoB worker. The PoB files
are never written.
"""
import math
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFileDialog, QFrame, QGridLayout, QHeaderView, QLineEdit,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from ...hotkeys.clipboard import MAX_TEXT_CHARS
from ...pob import all_stats, item_kind
from .. import kit, live_resize
from ..inventory import (
    RARITY_COLOURS, UNIT_BIG, UNIT_MAX, WIDE, Inventory, ItemSlot, ItemTip, SlotRow,
)
from ..widgets import DropDown, FlowLayout
from .common import page_column

MAIN_SKILL = "main"
FULL_DPS = "full"
NO_DPS = "Pick a skill"
"""The DPS tile when the chosen skill deals no damage (On Kill Monster Explosion …)."""
RECALC_DPS = "Recalculate for DPS"
"""The DPS tile when the PoB file stores no DPS for the build as it is set here (another DPS
skill chosen here, equipped items, other sets): Path of Building hasn't calculated it yet,
so it isn't known to be zero (v0.44.1; it said "Pick a skill" with Frostbolt chosen)."""
SHORT_LIST = 4
"""Builds listed on the page; the rest under "All builds…"."""
LIST_ROWS = 10
"""Rows of the full list before it scrolls."""
RES = ("Fire", "Cold", "Lightning", "Chaos")
RES_CAP = {"Fire": 75, "Cold": 75, "Lightning": 75, "Chaos": 0}
"""Below these a resistance shows in the bad colour (the usual caps; chaos below zero)."""
RIGHT_MIN, RIGHT_MAX = 330, 430
TEXT_SCALE_MAX = kit.TEXT_SCALE_MAX
"""The right column's text grows with the window up to this (v0.44.1): 1.0 up to about
1280×800, 1.2 from about 1540×860 (kit.text_scale, kit.set_font_scale); its width grows
with it."""
WEAPONS = {1: ("Weapon 1", "Weapon 2"), 2: ("Weapon 1 Swap", "Weapon 2 Swap"),
           3: ("Weapon 1 Set 3", "Weapon 2 Set 3")}
LIST_MIN = 120
"""All stats: the list's least height (px). It takes the rest of the column, which the page
stretches to the visible height (the gear column is fitted to it), so only the list scrolls."""
RES_KEYS = {"FireResist": 75, "ColdResist": 75, "LightningResist": 75, "ChaosResist": 0}
STAR = "★"
"""A row's star: the accent when starred, the help colour when not (the outlined ☆ isn't in the Windows
fonts the app uses: it fell back to a tiny glyph)."""
FLASKS = ("Flask 1", "Flask 2")
CHARMS = ("Charm 1", "Charm 2", "Charm 3")


class _Tile(QWidget):
    """A caption, a number in tabular digits and a small note."""

    def __init__(self, caption: str, big: bool = False):
        super().__init__()
        self.caption = kit.text(caption, "muted", "label")
        self._figure = "kpi" if big else "figureLarge"
        self.value = kit.text("—", "", self._figure)
        self.note = kit.text("", "help", "small", wrap=True)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        col.addWidget(self.caption)
        col.addWidget(self.value)
        col.addWidget(self.note)
        self.note.hide()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set(self, value: str, note: str = "") -> None:
        self.value.setText(value or "—")
        kit.font_role(self.value, self._figure)
        kit.set_prop(self.value, "role", "")
        self.value.setToolTip("")
        self.note.setText(note)

    def set_hint(self, words: str, tip: str) -> None:
        """Words instead of a number (a skill without DPS): in the accent, the body font."""
        self.value.setText(words)
        kit.font_role(self.value, "figureLarge")
        kit.set_prop(self.value, "role", "accent")
        self.value.setToolTip(tip)
        self.note.setText("")


PASTE_HINT = "Paste an item here (Ctrl+V)"
PASTE_OK = "Opened in the comparison window."
PASTE_NOT_ITEM = "That isn't an item's text: copy an item, then paste it here."


class PasteField(QPlainTextEdit):
    """Where the user pastes an item's text (Ctrl+V or Shift+Insert, the user's own paste):
    the text is handed on as `pasted` and never put into the field, so nothing of it is
    shown or kept. Typing does nothing; no context menu (its Paste entry would look at the
    clipboard just to open); nothing here reads the clipboard by itself."""
    pasted = Signal(str)

    def __init__(self):
        super().__init__()
        self.setPlaceholderText(PASTE_HINT)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Paste an item")
        self._fit_height()

    def _fit_height(self) -> None:
        line = QFontMetrics(self.font()).height()
        margins = self.contentsMargins()
        self.setFixedHeight(line + 2 * int(self.document().documentMargin())
                            + margins.top() + margins.bottom() + 2)

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit_height()

    def keyPressEvent(self, event) -> None:   # noqa: N802
        if event.matches(QKeySequence.StandardKey.Paste):
            super().keyPressEvent(event)   # Qt's paste: insertFromMimeData below
        else:
            event.ignore()   # no typing: the field only takes a paste

    def canInsertFromMimeData(self, source) -> bool:   # noqa: N802
        return source.hasText()

    def insertFromMimeData(self, source) -> None:   # noqa: N802
        text = source.text() if source.hasText() else ""
        self.clear()
        self.pasted.emit(text[:MAX_TEXT_CHARS])   # as much as a copied item (1.0.15.4)


class _BuildRow(QFrame):
    """A build in the short list: ✓ and its name when chosen, class and level, age."""
    picked = Signal(str)

    WHO_MIN = 56
    """The class and level's width at least when the name needs the room (v0.44.1)."""

    def __init__(self):
        super().__init__()
        self.setProperty("role", "pickRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name = kit.Elided("", "", "body")
        self.who = kit.text("", "muted", "small")
        self._who = ""
        self.age = kit.text("", "help", "figureSmall")
        row = kit.BaselineRow(spacing=10, margins=(10, 5, 10, 5))
        row.add(self.name, 1)
        row.add(self.who)
        row.add(self.age)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(row)
        self.path = ""

    def show_entry(self, entry, chosen: bool, now: float) -> None:
        self.path = str(entry.path)
        self.name.setText(("✓ " if chosen else "") + entry.title)
        kit.font_role(self.name, "strong" if chosen else "body")
        self._who = (entry.problem and "can't be used" or entry.who
                     + (f" {entry.level}" if entry.level else ""))
        self.who.setText(self._who)
        self.age.setText(_age(entry.mtime, now))
        kit.set_prop(self, "chosen", chosen)
        kit.set_prop(self.name, "role", "help" if entry.problem else "")
        self.setToolTip(entry.problem or str(entry.path))
        self._fit()

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event) -> None:   # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def _fit(self) -> None:
        """The name first (v0.44.1, "Twister Gemlin…" was cut while there was room): the
        class and level give way (cut with "…", down to WHO_MIN) before the name is cut."""
        room = self.width() - 20 - 2 * 10 - self.age.sizeHint().width()
        name = QFontMetrics(self.name.font()).horizontalAdvance(self.name.text()) + 2
        metrics = QFontMetrics(self.who.font())
        who = metrics.horizontalAdvance(self._who) + 2
        width = who if name + who <= room else max(min(who, self.WHO_MIN), room - name)
        shown = metrics.elidedText(self._who, Qt.TextElideMode.ElideRight, max(0, width - 2))
        if shown != self.who.text():
            self.who.setText(shown)
            self.who.setToolTip(self._who if shown != self._who else "")

    def mousePressEvent(self, event) -> None:   # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.path:
            self.picked.emit(self.path)
        super().mousePressEvent(event)


class _Pictures:
    """The page's side of a picture download (the app's icon queue asks `wants` before each
    download and hands the picture to `set_icon`)."""

    def __init__(self, page: "BuildPage"):
        self.page = page
        self.urls: set[str] = set()
        self.total = 0          # this click's pictures (the progress, "12 of 23")
        self.problem = ""       # why the last batch stopped (429 / 503), until the next click

    def start(self, urls) -> None:
        self.urls, self.total, self.problem = set(urls), len(urls), ""

    @property
    def done(self) -> int:
        return self.total - len(self.urls)

    def wants(self, url: str) -> bool:
        return url in self.urls

    def set_icon(self, url: str, data) -> None:
        self.urls.discard(url)
        self.page.picture_arrived(url, data)

    def stop(self, text: str) -> None:
        """The source answered 429 / 503 (or its Retry-After lasts): the rest isn't sent."""
        self.urls.clear()
        self.problem = text
        self.page.picture_arrived("", None)


@dataclass(frozen=True)
class PagePlan:
    """The Build page's sizes for one window size and content (BuildPage.plan)."""
    scale: float      # the right column's text
    content: int      # the scroll area's content width: the scroll bar's room kept free
    right: int        # the right column's width
    gear: int         # the gear column's width
    unit: int         # the inventory's largest slot unit (Inventory.max_unit)
    right_height: int = 0   # All stats: the column's height cap, the visible height (v0.48.0)


class BuildPage(QWidget):
    live = False

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._skill_keys: list = []
        self._entries: list = []
        self._recalculating = False
        self._details = None
        self._changed: list[str] = []
        self._pixmaps: dict[str, QPixmap] = {}
        self._links: dict[str, str] = {}       # slot -> picture link
        self._rune_links: set[str] = set()     # the socketed runes' picture links
        self._wanted = _Pictures(self)
        self.gear_rows: dict[str, dict] = {}
        self._tab = "overview"                 # the right column's tab (v0.48.0)
        self._stat_rows: list = []             # All stats: pob.all_stats.StatRow
        self._star_source: dict = {}           # what all_stats.starred needs to say why
        self._stat_widgets: list = []          # [(heading, [(row, star, label, value)])]

        self.header = kit.PageHeader("Build")
        self.settings_button = kit.button("Comparison settings",
                                          tip="Settings → Path of Building: the PoB folder, "
                                              "the builds folder, the best slot rule and how "
                                              "long Path of Building stays loaded")
        self.settings_button.clicked.connect(lambda: self.open_settings())
        self.upgrade_button = kit.button("Find upgrades", "",
                                         tip="Which stats help a gear slot most for your "
                                             "goal, and a trade search for them (also: "
                                             "right-click a slot)")
        self.upgrade_button.clicked.connect(lambda: self.open_upgrades())
        self.header.add_right(self.upgrade_button)
        self.header.add_right(self.settings_button)

        left = self._build_gear()
        right = self._build_overview()
        content = QWidget()
        self.content = content
        row = QGridLayout(content)
        self.content_grid = row
        row.setContentsMargins(0, 0, 6, 0)
        row.setHorizontalSpacing(28)
        row.addWidget(left, 0, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(right, 0, 1)
        row.setColumnStretch(0, 1)
        row.setColumnMinimumWidth(1, RIGHT_MIN)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(content)
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _v: self.tip.hide())
        # the scroll area's own size (the page's room, set by the page's layout from the
        # window) sizes the page; never the viewport, which the scroll bar changes
        self.scroll.installEventFilter(self)
        page_column(self, self.header).addWidget(self.scroll, 1)

        self.tip = ItemTip(self)
        self.builds_sheet = self._build_builds_sheet()
        self._upgrade_panel = None

    # ---- Find upgrades (v0.47.0) ----
    def upgrade_panel(self):
        """The "Find upgrades" panel, made on first use."""
        if self._upgrade_panel is None:
            from ..upgrade_panel import UpgradePanel
            self._upgrade_panel = UpgradePanel(self, self.app)
        return self._upgrade_panel

    def open_upgrades(self, slot: str | None = None) -> None:
        self.tip.hide()
        self.upgrade_panel().open_for(slot)

    def _slot_menu(self, slot, global_pos) -> None:
        """A slot's right-click: "Find upgrades for …" where the slot offers it."""
        from PySide6.QtWidgets import QMenu
        from ...pob import upgrade
        self.tip.hide()
        name = slot.item.slot if slot is not None and slot.item is not None else ""
        if not name or not upgrade.offered_slot(name) or self._details is None:
            return
        if name not in self.app.upgrade_service().targets(self._details):
            return   # an empty jewel socket, a Time-Lost or Timeless jewel (v0.68.0)
        menu = QMenu(self)
        menu.addAction(f"Find upgrades for {slot.label}", lambda s=name: self.open_upgrades(s))
        menu.exec(global_pos)
        menu.deleteLater()

    # ---- building the page ----
    def _build_gear(self) -> QWidget:
        # v0.79.13: the caption once and short buttons; "Weapon set I / II" on each button
        # was too wide for Gold's segments at 1024 px (Gold the default since v0.79.13)
        self.weapon_sets_label = kit.text("Weapon set", "muted", "small")
        self.weapon_sets = kit.Segmented([("1", "I"), ("2", "II"), ("3", "III")])
        self.weapon_sets.button("3").hide()   # only for a build with PoB 0.25.0's third set
        self.weapon_sets.changed.connect(self._weapon_set_chosen)
        self.pob_working_state = kit.text("", "accent", "body")
        self.pob_reset = kit.button("Reset to PoB file", "quiet",
                                    tip="Forget every item equipped here: comparisons use "
                                        "the PoB file as it is saved.")
        self.pob_reset.clicked.connect(lambda: self.app.pob_working("reset"))
        top = kit.BaselineRow(self.weapon_sets_label, self.weapon_sets, spacing=8, stretch_at=2)
        top.add(self.pob_working_state)
        top.add(self.pob_reset)

        # the PoB file was saved again after items were equipped here
        self.newer_text = kit.text("", "warn", "small", wrap=True)
        self.pob_use_file = kit.button("Use the PoB file")
        self.pob_use_file.clicked.connect(lambda: self.app.pob_working("file"))
        self.pob_keep = kit.button("Keep my working copy")
        self.pob_keep.clicked.connect(lambda: self.app.pob_working("keep"))
        self.newer_box = QWidget()
        newer = QVBoxLayout(self.newer_box)
        newer.setContentsMargins(0, 0, 0, 0)
        newer.addWidget(self.newer_text)
        newer.addLayout(kit.hbox(self.pob_use_file, self.pob_keep, None))

        self.undo_box = QWidget()
        self.undo_flow = FlowLayout(self.undo_box, spacing=8, line_spacing=6)

        self.inventory = Inventory()
        for slot in self.inventory.slots.values():
            slot.hovered.connect(self._hovered)
            slot.menu_requested.connect(self._slot_menu)

        self.flasks = SlotRow(spacing=8)
        self.jewels = SlotRow(spacing=8)
        self.flasks_heading = kit.Heading("Flasks & charms")
        # v0.79.13: Gold's spaced capitals are wider than the flask column at 1024 px; the
        # heading wraps there rather than being cut
        self.flasks_heading.setWordWrap(True)
        self.flasks_heading.setSizePolicy(QSizePolicy.Policy.Preferred,
                                          QSizePolicy.Policy.Preferred)
        self.jewels_heading = kit.Heading("Tree jewels")
        # flasks and charms, then the tree's jewels beside them (they wrap onto more lines)
        rows = QGridLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setHorizontalSpacing(28)
        rows.setVerticalSpacing(8)
        self.rows = rows
        self._rows_side = None
        self._arrange_rows(True)

        self.pictures_line = kit.text("", "help", "small", wrap=True)
        self.load_pictures = kit.button("Load pictures", "",
                                        tip="Downloads the missing pictures of these items and "
                                            "their runes, one at a time: the ones a trade "
                                            "search has shown from GGG's image server "
                                            "(web.poecdn.com), the others from RePoE-fork "
                                            "(paths learnt by Update item names). Then they "
                                            "are kept in userdata/icon_cache. Only on this "
                                            "click.")
        self.load_pictures.clicked.connect(self._load_pictures)
        pictures = kit.hbox(self.pictures_line, self.load_pictures, spacing=12)
        pictures.setStretch(0, 1)
        self.pictures_row = pictures

        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)
        col.addWidget(top)
        col.addWidget(self.newer_box)
        col.addWidget(self.undo_box)
        col.addWidget(self.inventory)
        col.addSpacing(4)
        col.addLayout(rows)
        col.addSpacing(4)
        col.addLayout(pictures)
        self.gear_card = box
        self.gear_box = box
        return box

    def eventFilter(self, obj, event) -> bool:   # noqa: N802
        if obj is self.scroll and event.type() == QEvent.Type.Resize:
            self.relayout()
        return False

    def showEvent(self, event) -> None:   # noqa: N802
        super().showEvent(event)
        self.relayout()   # a theme switch or a font change while the page was hidden

    def _build_overview(self) -> QWidget:
        self.overview_title = kit.text("", "accent", "pageTitle", wrap=True)
        self.overview_who = kit.text("", "muted", "body", wrap=True)
        self.build_problem = kit.text("", "bad", "body", wrap=True)
        self.tiles = {"dps": _Tile("DPS", big=True), "life": _Tile("Life"),
                      "es": _Tile("Energy shield"), "mana": _Tile("Mana"), "ehp": _Tile("EHP")}
        self.dps_skill = DropDown()
        self.dps_skill.setToolTip("The DPS tile and the DPS ranking follow this skill. Saved "
                                  "for each build in this tool only; the PoB file is never "
                                  "changed.")
        self.dps_skill.setMinimumWidth(150)
        self.dps_skill.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.dps_skill.activated.connect(self._dps_skill_chosen)
        self.dps_state = kit.text("", "warn", "small", wrap=True)
        dps = QGridLayout()
        dps.setContentsMargins(0, 0, 0, 0)
        dps.setHorizontalSpacing(16)
        dps.addWidget(self.tiles["dps"], 0, 0, Qt.AlignmentFlag.AlignBottom)
        skill = QVBoxLayout()
        skill.setSpacing(2)
        skill.addWidget(kit.text("DPS skill", "muted", "label"))
        skill.addWidget(self.dps_skill)
        dps.addLayout(skill, 0, 1, Qt.AlignmentFlag.AlignBottom)
        dps.setColumnStretch(1, 1)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        for i, key in enumerate(("life", "es", "mana", "ehp")):
            self.tiles[key].caption.setWordWrap(True)
            grid.addWidget(self.tiles[key], 0, i, Qt.AlignmentFlag.AlignTop)
        grid.setColumnStretch(4, 1)
        self.res_values: dict[str, QWidget] = {}
        res = QGridLayout()
        res.setContentsMargins(0, 0, 0, 0)
        res.setHorizontalSpacing(18)
        res.setVerticalSpacing(0)
        for i, name in enumerate(RES):
            value = kit.text("—", "", "figureLarge")
            res.addWidget(value, 0, i)
            res.addWidget(kit.text(name, "help", "small"), 1, i)
            self.res_values[name] = value
        res.setColumnStretch(len(RES), 1)
        self.res_heading = kit.text("Resistances", "muted", "label")
        self.tiles_box = QWidget()
        tcol = QVBoxLayout(self.tiles_box)
        tcol.setContentsMargins(0, 0, 0, 0)
        tcol.setSpacing(10)
        tcol.addLayout(dps)
        tcol.addWidget(self.dps_state)
        tcol.addLayout(grid)
        tcol.addWidget(self.res_heading)
        tcol.addLayout(res)
        # the numbers starred in All stats (v0.48.0), up to six, three to a line
        self.stars_box = QWidget()
        self.stars_grid = QGridLayout(self.stars_box)
        self.stars_grid.setContentsMargins(0, 4, 0, 0)
        self.stars_grid.setHorizontalSpacing(14)
        self.stars_grid.setVerticalSpacing(8)
        self.stars_hint = kit.text("Star numbers under All stats to show them here.", "help",
                                   "small", wrap=True)
        tcol.addWidget(self.stars_box)
        tcol.addWidget(self.stars_hint)

        self.numbers_source = kit.text("", "help", "small", wrap=True)
        self.recalculate = kit.button("Recalculate", "",
                                      tip="Ask Path of Building for the numbers of the build "
                                          "as the comparison uses it (your equipped items, the "
                                          "sets and DPS skill chosen here). Starts it if it "
                                          "isn't loaded.")
        self.recalculate.clicked.connect(self.app.pob_recalculate)
        self.recalc_state = kit.text("", "bad", "small", wrap=True)
        self.source_box = QWidget()
        source = kit.hbox(self.numbers_source, self.recalculate, spacing=12)
        source.setStretch(0, 1)
        scol = QVBoxLayout(self.source_box)
        scol.setContentsMargins(0, 0, 0, 0)
        scol.setSpacing(4)
        scol.addLayout(source)
        scol.addWidget(self.recalc_state)

        self.item_set, self.skill_set, self.tree = DropDown(), DropDown(), DropDown()
        self.item_set_text, self.skill_set_text, self.tree_text = (
            kit.text("", "", "body"), kit.text("", "", "body"), kit.text("", "", "body"))
        self.sets_box = QWidget()
        sets = QGridLayout(self.sets_box)
        sets.setContentsMargins(0, 0, 0, 0)
        sets.setHorizontalSpacing(14)
        sets.setVerticalSpacing(8)
        for i, (name, box, text, key) in enumerate((
                ("Item set", self.item_set, self.item_set_text, "item_set"),
                ("Skill set", self.skill_set, self.skill_set_text, "skill_set"),
                ("Tree", self.tree, self.tree_text, "spec"))):
            box.setMinimumWidth(120)
            box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            box.activated.connect(lambda _i, k=key: self._set_chosen(k))
            label = kit.text(name, "muted", "body")
            sets.addWidget(label, i, 0, Qt.AlignmentFlag.AlignVCenter)
            holder = QWidget()
            hl = kit.hbox(box, text, spacing=0)
            holder.setLayout(hl)
            sets.addWidget(holder, i, 1)
        sets.setColumnStretch(1, 1)
        self.sets_hint = kit.text("Which of the build's sets the comparison uses. Saved for "
                                  "each build in this tool only; the PoB file is never "
                                  "changed.", "help", "small", wrap=True)

        self.paste_heading = kit.Heading("Compare an item")
        self.paste_field = PasteField()
        self.paste_field.setToolTip("Paste an item you copied (in the game, a trade window's "
                                    "copy button, the trade site): the comparison with this "
                                    "build opens. The text isn't kept.")
        self.paste_field.pasted.connect(self._item_pasted)
        self.paste_state = kit.text("", "help", "small", wrap=True)
        self.paste_state.hide()

        self.builds_heading = kit.Heading("Builds")
        self.all_builds = kit.Link("All builds…", "all")
        self.all_builds.linkActivated.connect(lambda _h: self._open_builds())
        head = kit.BaselineRow(self.builds_heading, spacing=10, stretch_at=1)
        head.add(self.all_builds)
        self.short_rows = [_BuildRow() for _ in range(SHORT_LIST)]
        for row in self.short_rows:
            row.picked.connect(self._choose_path)
        self.short_empty = kit.text("", "help", "small", wrap=True)

        self.pob_dot = kit.StatusDot()
        self.pob_status = kit.text("", "muted", "small", wrap=True)
        self.pob_status_note = kit.text("", "help", "small", wrap=True)
        self.pob_outdated = kit.text("", "warn", "small", wrap=True)
        status = kit.hbox(self.pob_dot, self.pob_status, spacing=6)
        status.setStretch(1, 1)
        status.setAlignment(self.pob_dot, Qt.AlignmentFlag.AlignTop)

        self.tabs = kit.Tabs(["Overview", "All stats", "Browser"])
        self.tabs.group.idClicked.connect(self._tab_chosen)
        self.all_box = self._build_all_stats()
        from ..browser_list import BrowserList   # v0.74.0: the browser extension's list
        self.browser_box = BrowserList(self.app, self.refresh_browser)
        self.browser_box.hide()

        # the part only Overview shows (its own widgets keep their own visibility)
        self.overview_rest = QWidget()
        rest = QVBoxLayout(self.overview_rest)
        rest.setContentsMargins(0, 0, 0, 0)
        rest.setSpacing(10)
        rest.addWidget(kit.divider())
        rest.addWidget(self.sets_box)
        rest.addWidget(self.sets_hint)
        rest.addWidget(kit.divider())
        rest.addWidget(self.paste_heading)
        rest.addWidget(self.paste_field)
        rest.addWidget(self.paste_state)
        rest.addWidget(kit.divider())
        rest.addWidget(head)
        for row in self.short_rows:
            rest.addWidget(row)
        rest.addWidget(self.short_empty)
        rest.addStretch(1)
        rest.addWidget(kit.divider())
        rest.addLayout(status)
        rest.addWidget(self.pob_status_note)
        rest.addWidget(self.pob_outdated)

        box = QWidget()
        box.setMinimumWidth(RIGHT_MIN)
        box.setMaximumWidth(RIGHT_MAX)
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        col.addWidget(self.overview_title)
        col.addWidget(self.overview_who)
        col.addWidget(self.build_problem)
        col.addSpacing(4)
        col.addWidget(self.tabs, 0, Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self.tiles_box)
        col.addWidget(self.all_box, 1)
        col.addWidget(self.browser_box, 1)
        col.addWidget(self.source_box)
        col.addWidget(self.overview_rest, 1)
        self.overview_card = box
        return box

    def _build_all_stats(self) -> QWidget:
        """The All stats tab (v0.48.0): a search field, whether the numbers are the file's
        or fresh, the weapon set they are for, and the list (the only part that scrolls)."""
        self.stats_search = QLineEdit()
        self.stats_search.setPlaceholderText("Search: resist, max hit, recoup…")
        self.stats_search.setClearButtonEnabled(True)
        self.stats_search.setToolTip("Shows the numbers whose name (or group) has every word "
                                     "you type.")
        kit.font_role(self.stats_search, "body")
        self.stats_search.textChanged.connect(lambda _t: self._filter_stats())
        self.stats_kind = kit.text("", "accent", "small", wrap=True)
        self.stats_set_note = kit.text("", "warn", "small", wrap=True)   # another set shown
        self.stats_scroll = QScrollArea(widgetResizable=True)
        self.stats_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.stats_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stats_scroll.setMinimumHeight(LIST_MIN)
        self.stats_scroll.verticalScrollBar().valueChanged.connect(lambda _v: self.tip.hide())
        self.stats_empty = kit.text("", "help", "body", wrap=True)
        self.stats_empty.hide()
        self.stats_note = kit.text("", "warn", "small", wrap=True)   # a seventh star refused
        self.stats_note.hide()
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addWidget(self.stats_search)
        col.addWidget(self.stats_kind)
        col.addWidget(self.stats_set_note)
        col.addWidget(self.stats_note)
        col.addWidget(self.stats_empty)
        col.addWidget(self.stats_scroll, 1)
        box.hide()
        return box

    def _item_pasted(self, text: str) -> None:
        """The user's paste: the comparison opens, or a short note says it wasn't an item."""
        ok = self.app.compare_pasted(text)
        self.paste_state.setText(PASTE_OK if ok else PASTE_NOT_ITEM)
        kit.set_prop(self.paste_state, "role", "help" if ok else "warn")
        self.paste_state.show()

    def open_settings(self) -> None:
        """"Comparison settings": Settings → Path of Building (moved there in v0.61.0)."""
        from .settings import POB
        window = self.app.main_window
        window.show_page("Settings")
        window.settings_page.show_section(POB)

    def _build_builds_sheet(self) -> kit.Sheet:
        sheet = kit.Sheet(self, "All builds")
        self.filter = kit.LineField()
        self.filter.setPlaceholderText("Filter builds by name, class or folder")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.refresh_button = kit.button("Refresh", tip="Read the builds folder again.")
        self.refresh_button.clicked.connect(self.refresh_builds)
        self.choose_file = kit.button("Choose file…", tip="A build file anywhere on this "
                                                          "computer.")
        self.choose_file.clicked.connect(self._browse_pob_build)
        top = kit.hbox(self.filter, self.refresh_button, self.choose_file, spacing=8)
        top.setStretch(0, 1)
        self.builds = QTreeWidget()
        self.builds.setProperty("role", "plain")
        self.builds.setColumnCount(4)
        self.builds.setHeaderLabels(["Build", "Class", "Level", "Last change"])
        self.builds.setRootIsDecorated(False)
        self.builds.setUniformRowHeights(True)
        self.builds.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.builds.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        header = self.builds.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.builds.itemClicked.connect(self._build_clicked)
        self.builds.setMinimumWidth(200)
        self.builds_state = kit.text("", "help", "small", wrap=True)
        self.builds_file = kit.text("", "help", "small", wrap=True)
        sheet.column.addLayout(top)
        sheet.column.addWidget(self.builds, 1)
        sheet.column.addWidget(self.builds_state)
        sheet.column.addWidget(self.builds_file)
        sheet.opened_rows = LIST_ROWS
        return sheet

    # ---- show ----
    def refresh(self) -> None:
        """The page was opened: the builds folder is read (here and on Refresh only)."""
        self.refresh_builds()
        self.refresh_pob()

    def refresh_builds(self) -> None:
        folder = self.app.pob_builds_folder()
        self._entries = self.app.pob_scan_builds()
        if not folder.is_dir():
            text = ("The builds folder isn't there. Change it in Settings → Path of "
                    "Building, or Choose file… picks another build.")
        elif not self._entries:
            text = "No build files in this folder."
        else:
            n = sum(1 for e in self._entries if not e.problem)
            text = f"{n} PoE2 build{'s' if n != 1 else ''}"
            bad = len(self._entries) - n
            if bad:
                text += f" · {bad} file{'s' if bad != 1 else ''} that can't be used (greyed)"
            text += ". Click one to compare with it."
        self.builds_state.setText(text)
        self._fill_builds()

    def _fill_builds(self) -> None:
        self.builds.clear()
        current = _norm(self.app.settings.pob_build)
        now = time.time()
        for entry in self._entries:
            item = QTreeWidgetItem([entry.title, entry.problem or entry.who,
                                    str(entry.level) if entry.level else "",
                                    _age(entry.mtime, now)])
            item.setData(0, Qt.ItemDataRole.UserRole, str(entry.path))
            item.setToolTip(0, str(entry.path))
            item.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if entry.problem:
                item.setToolTip(1, entry.problem)
                item.setDisabled(True)
            if _norm(entry.path) == current:
                font = item.font(0)
                font.setBold(True)
                for column in range(4):
                    item.setFont(column, font)
                item.setText(0, "✓ " + entry.title)
            self.builds.addTopLevelItem(item)
            if _norm(entry.path) == current:
                item.setSelected(True)
        self._fit_list(min(LIST_ROWS, max(3, len(self._entries))))
        self._apply_filter(self.filter.text())
        self._fill_short_list(now)

    def _fill_short_list(self, now: float) -> None:
        """The chosen build first, then the newest others."""
        current = _norm(self.app.settings.pob_build)
        usable = [e for e in self._entries if not e.problem]
        chosen = [e for e in usable if _norm(e.path) == current]
        shown = (chosen + [e for e in usable if _norm(e.path) != current])[:SHORT_LIST]
        for row, entry in zip(self.short_rows, shown + [None] * SHORT_LIST):
            row.setVisible(entry is not None)
            if entry is not None:
                row.show_entry(entry, _norm(entry.path) == current, now)
        more = len(self._entries) - len(shown)
        if not self._entries:
            self.short_empty.setText("No builds in the builds folder: All builds… → Choose "
                                     "file…, or set the folder in Settings → Path of Building.")
        elif more > 0:
            self.short_empty.setText(f"{more} more under All builds…")
        else:
            self.short_empty.setText("")
        self.short_empty.setVisible(bool(self.short_empty.text()))

    def _fit_list(self, rows: int) -> None:
        self._list_rows = rows
        self.builds.ensurePolished()
        # the style sheet pads each row by 4 px above and below
        row_h = max(self.builds.sizeHintForRow(0), QFontMetrics(self.builds.font()).height() + 12)
        head = self.builds.header().sizeHint().height()
        self.builds.setMinimumHeight(head + row_h * min(rows, 5) + 2 * self.builds.frameWidth()
                                     + 2)
        self.builds.setMaximumHeight(head + row_h * rows + 2 * self.builds.frameWidth() + 2)

    def _apply_filter(self, text: str) -> None:
        words = text.lower().split()
        for i in range(self.builds.topLevelItemCount()):
            item = self.builds.topLevelItem(i)
            hay = " ".join(item.text(c) for c in range(4)).lower()
            item.setHidden(not all(w in hay for w in words))

    def refresh_pob(self, working=None) -> None:
        """Everything but the builds list (the folder isn't read again). working: the
        engine's WorkingState when the app just changed it (else read)."""
        s = self.app.settings
        _text, ok, outdated = self.app.pob_folder_status()
        self.pob_outdated.setText(outdated)
        self.pob_outdated.setVisible(bool(outdated))
        details, problem, changed = self.app.pob_details()
        self._details, self._changed = details, list(changed)
        self._show_overview(details, problem)
        self._show_working(working)
        self._show_gear(details, changed)
        self._fill_skills()
        self._show_status(ok)
        if self._entries:
            self._fill_builds()
        self.builds_file.setText(f"Chosen: {_breakable(s.pob_build)}" if s.pob_build else "")
        self.relayout()   # the content changed (both columns): one calculation
        self._settle()

    def _settle(self) -> None:
        for _ in range(4):   # each pass may post a request to the parent: content, scroll area
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)

    def set_recalculating(self, on: bool) -> None:
        self._recalculating = bool(on)
        self.recalculate.setEnabled(not on)
        self.recalculate.setText("Calculating…" if on else "Recalculate")
        self.relayout()   # the right column's content changed

    def _show_status(self, folder_ok: bool) -> None:
        """PoB's status at the bottom of the right column (read now; no timer)."""
        from ...pob.engine import pob_version
        comparer = self.app._pob
        running = comparer is not None and comparer.running
        minutes = self.app.settings.pob_idle_minutes
        keep = ("until this tool quits" if not minutes else
                f"{int(minutes * 60)} s" if minutes < 1 else f"{minutes:g} min")
        if not folder_ok:
            self.pob_dot.set_ok(False)
            self.pob_status.setText("Path of Building isn't usable: see Settings → Path of Building.")
            self.pob_status_note.setText("")
        else:
            version, _date = pob_version(self.app.settings.resolve_pob_folder())
            self.pob_dot.set_ok(True if running else None)
            self.pob_status.setText(f"Path of Building {version} · "
                                    + ("loaded" if running else "not running"))
            self.pob_status_note.setText(
                f"Stays loaded {keep} after the last comparison." if running else
                f"Starts on the next Ctrl+Alt+B; stays loaded {keep}.")
        self.pob_status_note.setVisible(bool(self.pob_status_note.text()))

    # ---- overview ----
    def _show_overview(self, details, problem: str) -> None:
        s = self.app.settings
        has_build = bool(s.pob_build)
        if details is None:
            self.overview_title.setText(Path(s.pob_build).stem if has_build
                                        else "No build chosen")
            self.overview_who.setText("" if has_build else
                                      "Pick a build under Builds (or All builds…): the build "
                                      "comparison (Ctrl+Alt+B) compares with it.")
            self.overview_who.setVisible(not has_build)
            self.build_problem.setText(problem)
            self.build_problem.setVisible(bool(problem))
            for widget in (self.tiles_box, self.source_box, self.sets_box, self.sets_hint):
                widget.setVisible(False)
            self._stat_rows = []
            self._star_source = {}
            self._apply_tab()
            return
        info = details.info
        self.overview_title.setText(info.name)
        self.overview_title.setToolTip(s.pob_build)
        cls = info.class_name
        if info.ascendancy:
            cls = f"{info.ascendancy} ({info.class_name})"
        who = " · ".join(p for p in (f"level {info.level}" if info.level else "", cls,
                                     f"saved {info.age_text()}" if info.age_text() else "") if p)
        self.overview_who.setText(who)
        self.overview_who.setToolTip(s.pob_build)
        self.overview_who.setVisible(True)
        self.build_problem.setVisible(False)
        self.tiles_box.setVisible(True)
        self.source_box.setVisible(True)
        recalc = self.app.pob_recalc_for_now()
        working = bool(self.app.pob_working_state() and self.app.pob_working_state().active)
        choice = self.app.pob_dps_choice()
        differs = working or details.other_sets or bool(choice)
        dps_name = self._dps_name(details, choice)
        # the skill the offence numbers belong to (v0.48.2): PoB's answer names it; the file
        # stores them for its main skill only, so another chosen skill waits for Recalculate
        chosen = choice.get("skill") if choice and not choice.get("full") else ""
        skill_pending = recalc is None and bool(chosen) and chosen != info.main_skill
        if recalc is not None:
            offence_skill = recalc.get("mainSkill") or dps_name
        else:
            offence_skill = chosen if skill_pending else info.main_skill
        if recalc is not None:
            metrics = recalc.get("metrics") or {}
            full = recalc.get("dpsMode") == "full"
            dps = metrics.get("FullDPS") if full else (metrics.get("CombinedDPS")
                                                       or metrics.get("TotalDPS"))
            numbers = dict(dps=dps, life=metrics.get("Life"), es=metrics.get("EnergyShield"),
                           mana=metrics.get("Mana"), ehp=metrics.get("TotalEHP"),
                           res=[metrics.get(f"{e}Resist") for e in RES])
            skill = "Full DPS" if full else (recalc.get("mainSkill") or dps_name)
            self.numbers_source.setText("Calculated by Path of Building for the build as the "
                                        "comparison uses it"
                                        + (" (with your equipped items)." if working else "."))
        else:
            numbers = dict(dps=details.dps(), life=details.stat("Life"),
                           es=details.stat("EnergyShield"), mana=details.stat("Mana"),
                           ehp=details.stat("TotalEHP"),
                           res=[details.stat(f"{e}Resist") for e in RES])
            skill = ("Full DPS" if info.uses_full_dps and (details.stat("FullDPS") or 0) > 0
                     else info.main_skill)
            if differs:
                why = []
                if working:
                    why.append("your equipped items")
                if details.other_sets:
                    why.append("the sets chosen here")
                if choice:
                    why.append("the DPS skill chosen here")
                self.numbers_source.setText(
                    "From the PoB file, as it was saved: without " + _join(why)
                    + ". Recalculate asks Path of Building.")
            else:
                self.numbers_source.setText("From the PoB file, as Path of Building stored "
                                            "them when it was saved.")
        self.recalculate.setVisible(differs or recalc is not None)
        self.recalculate.setEnabled(not self._recalculating)
        error = self.app.pob_recalc_error
        self.recalc_state.setText(error)
        self.recalc_state.setVisible(bool(error))
        dps = _number(numbers["dps"])
        if recalc is None and (skill_pending
                               or dps is not None and abs(dps) < 1e-9 and differs):
            # the file's number is for the build as saved, not as set here: not known yet
            self.tiles["dps"].set_hint(RECALC_DPS, f"The PoB file stores no DPS for "
                                       f"{dps_name or 'the DPS skill'} as the build is set "
                                       "here. Recalculate asks Path of Building.")
        elif dps is not None and abs(dps) < 1e-9:   # the skill deals no damage
            self.tiles["dps"].set_hint(NO_DPS, f"{skill or 'This skill'} has no DPS. "
                                       "Choose the skill to compare with in “DPS skill”.")
        else:
            self.tiles["dps"].set(_short(numbers["dps"]), skill or "")
        self.tiles["life"].set(_whole(numbers["life"]))
        self.tiles["es"].set(_whole(numbers["es"]))
        self.tiles["mana"].set(_whole(numbers["mana"]))
        self.tiles["ehp"].set(_short(numbers["ehp"]))
        for name, value in zip(RES, numbers["res"]):
            label = self.res_values[name]
            v = _number(value)
            label.setText("—" if v is None else f"{v:.0f}%")
            kit.set_prop(label, "role", "bad" if v is not None and v < RES_CAP[name] else "")
        self._show_sets(details)
        self._show_all_stats(details, recalc, offence_skill or "", skill_pending)
        self._apply_tab()

    # ---- the right column's tabs and All stats (v0.48.0) ----
    def tab_name(self) -> str:
        """The open tab, for the CPU report (MainWindow.state_line)."""
        return {"all": "All stats", "browser": "Browser"}.get(self._tab, "Overview")

    def _tab_chosen(self, index: int) -> None:
        self._tab = {1: "all", 2: "browser"}.get(index, "overview")
        self.tip.hide()
        self.browser_box.hide_tooltip()
        self._apply_tab()
        self.relayout()

    def _apply_tab(self) -> None:
        has = self._details is not None
        all_ = has and self._tab == "all"
        browser = has and self._tab == "browser"
        self.tabs.setVisible(has)
        self.tiles_box.setVisible(has and not all_ and not browser)
        self.all_box.setVisible(all_)
        self.browser_box.setVisible(browser)
        self.overview_rest.setVisible(not all_ and not browser)

    def refresh_browser_note(self) -> None:
        """The Browser tab's "Press Reload on the extension" line (1.0.1.14)."""
        self.browser_box.refresh_note()

    def refresh_browser(self) -> None:
        """The Browser tab's list again (an item was compared from the browser, v0.74.0;
        since feature/trade-site-compare the Compare history); its tab names how many."""
        self.browser_box.refresh()
        count = len(self.app.browser_inbox().history)
        self.tabs.buttons()[2].setText(f"Browser ({count})" if count else "Browser")

    def _stars(self) -> list[str]:
        path = self.app.settings.pob_build
        return all_stats.clean_stars(self.app.settings.pob_stars.get(path, [])) if path else []

    def _show_all_stats(self, details, recalc, skill: str, skill_pending: bool = False) -> None:
        """All stats' list and the Overview's starred numbers: PoB's values as stored in the
        file, or as its last Recalculate answered for the build as it is now. `skill`: the
        skill the offence numbers belong to (or will, after Recalculate: `skill_pending`)."""
        metrics = (recalc.get("metrics") or {}) if recalc is not None else None
        flags = recalc.get("skillFlags") if recalc is not None else None
        rows = all_stats.stat_rows(details.stats, metrics, flags, skill_pending)
        self._stat_rows = rows
        self._star_source = dict(stored=details.stats, metrics=metrics, skill_flags=flags,
                                 skill=skill, main_skill=details.info.main_skill)
        pending = any(r.pending for r in rows)
        numbers_set = ((recalc.get("weaponSet") if recalc is not None else None)
                       or getattr(details.info, "weapon_set", 1) or 1)
        weapons = f"weapon set {all_stats.set_name(int(numbers_set))}"
        if recalc is not None:
            at = recalc.get("at")
            when = time.strftime("%H:%M", time.localtime(at)) if at else ""
            self.stats_kind.setText("Fresh numbers from Path of Building"
                                    + (f" at {when}" if when else "") + f" · {weapons}.")
            kit.set_prop(self.stats_kind, "role", "accent")
            tip = "Calculated by Path of Building for the build as the comparison uses it."
        else:
            age = details.info.age_text()
            self.stats_kind.setText("Saved numbers" + (f" ({age})" if age else "")
                                    + f" · {weapons}."
                                    + (" A dash: Recalculate gets it." if pending else ""))
            kit.set_prop(self.stats_kind, "role", "muted")
            tip = ("As Path of Building stored them in the build file when it was saved. "
                   + (all_stats.CALCS_TIP if pending else ""))
        self.stats_kind.setToolTip(tip + "\n" + all_stats.SET_TIP)
        note = all_stats.weapon_note(int(numbers_set), self._weapon_set(details))
        self.stats_set_note.setText(note)
        self.stats_set_note.setToolTip(all_stats.SET_TIP)
        self.stats_set_note.setVisible(bool(note))

        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 12, 0)      # clear of the list's scroll bar
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(3)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        self._stat_widgets = []
        r = 0
        for group in all_stats.grouped(rows):
            title = group.title + (f" · {skill}" if group.key == "offence" and skill else "")
            head = kit.Wrapped(title, "muted", "label")
            head.setContentsMargins(0, 10 if r else 0, 0, 2)
            grid.addWidget(head, r, 0, 1, 3)
            r += 1
            entries = []
            waiting = [row for row in group.rows if row.why == all_stats.SKILL]
            if waiting:    # one line for the offence numbers of the chosen skill (v0.48.2)
                main = details.info.main_skill or "its main skill"
                note = kit.Wrapped(f"Path of Building stored these for {main}, the file's "
                                   f"main skill. Recalculate calculates them for {skill}.",
                                   "help", "small")
                note.setToolTip(all_stats.pending_tip(waiting[0], skill, main))
                grid.addWidget(note, r, 1, 1, 2)
                r += 1
                entries.append((waiting, None, note, None))
            for row in group.rows:
                if row.why == all_stats.SKILL:
                    continue
                star = kit.button(STAR, "star")
                kit.font_role(star, "figureLarge")   # the glyph is small in the body font
                star.setFixedSize(26, 26)
                star.clicked.connect(lambda _c=False, k=row.key: self._star_clicked(k))
                label = kit.Wrapped(row.label, "", "body")   # never cut (v0.48.2)
                value = kit.text(row.text(), "", "figure", align=right)
                cap = RES_KEYS.get(row.key)
                role = ("help" if row.pending else
                        "bad" if cap is not None and row.value is not None and row.value < cap
                        else "")
                kit.set_prop(value, "role", role)
                tips = []
                if row.pending:
                    tips.append(all_stats.pending_tip(row, skill, details.info.main_skill))
                if row.number.per_skill and skill:
                    tips.append(f"For {skill} (the DPS skill).")
                if row.number.over and row.over:
                    tips.append("In brackets: how far it is over the cap (PoB's own number).")
                value.setToolTip("\n".join(tips))
                base = Qt.AlignmentFlag.AlignBaseline
                grid.addWidget(star, r, 0, Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(label, r, 1, base)
                grid.addWidget(value, r, 2, base)
                r += 1
                entries.append(([row], star, label, value))
            self._stat_widgets.append((head, group.title, entries))
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(r, 1)
        self.stats_scroll.setWidget(holder)       # the old list is deleted
        self.stats_note.hide()
        self._paint_stars()
        self._filter_stats()

    def _filter_stats(self) -> None:
        query = self.stats_search.text().strip()
        shown = 0
        for head, title, entries in self._stat_widgets:
            found = False
            for rows, star, label, value in entries:
                ok = any(all_stats.matches(row, title, query) for row in rows)
                for widget in (star, label, value):
                    if widget is not None:
                        widget.setVisible(ok)
                found = found or ok
                shown += ok
            head.setVisible(found)
        if shown:
            self.stats_empty.hide()
        else:
            self.stats_empty.setText(f"No number matches “{query}”." if query else
                                     "Path of Building has no numbers stored for this build: "
                                     "Recalculate asks it.")
            self.stats_empty.show()

    def _paint_stars(self) -> None:
        stars = self._stars()
        full = len(stars) >= all_stats.MAX_STARS
        for _head, _title, entries in self._stat_widgets:
            for rows, star, _label, _value in entries:
                if star is None:
                    continue
                on = rows[0].key in stars
                kit.set_prop(star, "starred", on)
                star.setToolTip("Shown on Overview: click to take it off." if on else
                                f"Up to {all_stats.MAX_STARS} numbers show on Overview: "
                                "unstar one first." if full else "Show this number on Overview.")
        self._show_starred(stars)

    def _star_clicked(self, key: str) -> None:
        path = self.app.settings.pob_build
        if not path:
            return
        new = all_stats.toggled(self._stars(), key)
        if new is None:
            self.stats_note.setText(f"{all_stats.MAX_STARS} numbers are starred already: "
                                    "unstar one to show this one on Overview.")
            self.stats_note.show()
            return
        self.stats_note.hide()
        stars = dict(self.app.settings.pob_stars)
        if new:
            stars[path] = new
        else:
            stars.pop(path, None)
        self.app.settings.pob_stars = stars
        self.app.settings.save(self.app.settings_path)
        self._paint_stars()

    def _show_starred(self, stars: list[str]) -> None:
        """The Overview's starred numbers: three to a line, in the order starred."""
        grid = self.stars_grid
        while grid.count():
            item = grid.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        shown = all_stats.starred(self._stat_rows, stars, **self._star_source)
        for i, star in enumerate(shown):
            tile = _Tile(star.label)
            tile.caption.setWordWrap(True)
            tile.set(star.text, star.note)        # 0 or none: why, not a bare dash (v0.48.2)
            tile.note.setVisible(bool(star.note))
            if star.note:
                kit.set_prop(tile.value, "role", "help")
                for widget in (tile.value, tile.note):
                    widget.setToolTip(star.tip)
            grid.addWidget(tile, i // 3, i % 3, Qt.AlignmentFlag.AlignTop)
            tile.show()
        for c in range(3):
            grid.setColumnStretch(c, 1)
        self.stars_box.setVisible(bool(shown))
        self.stars_hint.setVisible(not shown)

    def res_text(self) -> str:
        """The four resistances as one line ("75 / 75 / 74 / 12 %"), for tests and the
        accessible description."""
        return " / ".join(self.res_values[n].text().rstrip("%") for n in RES) + " %"

    def _dps_name(self, details, choice) -> str:
        if not choice:
            return details.info.main_skill
        if choice.get("full"):
            return "Full DPS"
        return choice.get("skill") or details.info.main_skill

    def _show_sets(self, details) -> None:
        several = False
        for box, text, choices, key in (
                (self.item_set, self.item_set_text, details.item_sets, "item_set"),
                (self.skill_set, self.skill_set_text, details.skill_sets, "skill_set"),
                (self.tree, self.tree_text, details.trees, "spec")):
            box.clear()
            current = str(details.sets.get(key) or "")
            for choice in choices:
                mark = " (active in PoB)" if choice.key == details.file_sets.get(key) else ""
                box.addItem(choice.title + mark, choice.key)
            _select(box, current)
            many = len(choices) > 1
            several = several or many
            box.setVisible(many)
            text.setVisible(not many)
            text.setText(choices[0].title if choices else "—")
        self.sets_box.setVisible(True)
        self.sets_hint.setVisible(several)

    def _set_chosen(self, key: str) -> None:
        details, _problem, _changed = self.app.pob_details()
        if details is None:
            return
        sets = dict(details.sets)
        sets[key] = {"item_set": self.item_set, "skill_set": self.skill_set,
                     "spec": self.tree}[key].currentData()
        # only what differs: the others follow the file when another is made active in PoB
        sets = {k: v for k, v in sets.items() if str(v) != str(details.file_sets.get(k))}
        self.app.set_pob_sets(sets or None)
        self.refresh_pob()

    # ---- gear ----
    def _show_working(self, working) -> None:
        working = working if working is not None else self.app.pob_working_state()
        newer = bool(working and working.newer_file)
        active = bool(working and working.active)
        n = len(working.slots) if active else 0
        self.pob_working_state.setText(f"{n} change{'s' if n != 1 else ''}" if active else "")
        self.pob_working_state.setVisible(active)
        self.pob_working_state.setToolTip(
            f"{n} slot{'s differ' if n != 1 else ' differs'} from the PoB file (marked in the "
            "inventory): items you equipped here with “Equip”. Comparisons count "
            "them; each build keeps its own copy (userdata/pob); the PoB file is never "
            "changed." if active else "")
        self.working_summary = ("Comparisons use the PoB file as saved." if not active else
                                f"{n} slot{'s differ' if n != 1 else ' differs'} from the "
                                "PoB file.")
        self.newer_text.setText("You saved the PoB file again after equipping items here: "
                                "which should comparisons use?" if newer else "")
        self.newer_box.setVisible(newer)
        self.pob_reset.setVisible(active and not newer)

    def _show_gear(self, details, changed: list[str]) -> None:
        self.tip.hide()
        self.gear_rows = {}
        self.gear_card.setVisible(details is not None)
        while self.undo_flow.count():
            item = self.undo_flow.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        if details is None:
            self.undo_box.hide()
            return
        working = self.app.pob_working_copy()
        by_slot = {item.slot: item for item in details.gear}
        self._links = {}
        self._rune_links = set()
        inv = self.inventory.slots
        weapon_set = self._weapon_set(details)
        placed: dict[str, ItemSlot] = {
            "Weapon 1": inv["Weapon"], "Weapon 2": inv["Offhand"],
            "Weapon 1 Swap": inv["Weapon Swap"], "Weapon 2 Swap": inv["Offhand Swap"],
            "Weapon 1 Set 3": inv["Weapon Set 3"], "Weapon 2 Set 3": inv["Offhand Set 3"]}
        for name in ("Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2",
                     "Ring 3", "Belt"):
            placed[name] = inv[name]
        self.inventory.set_third_ring("Ring 3" in by_slot)
        flask_slots, jewel_slots = [], []
        for item in details.gear:
            if item.slot in placed:
                continue
            if item.socket:
                slot = ItemSlot(item.slot, (1, 1))
                jewel_slots.append(slot)
            else:
                tall = item.slot.startswith("Flask")
                slot = ItemSlot(item.slot, (1, 1.6) if tall else (1, 1))
                flask_slots.append(slot)
            slot.hovered.connect(self._hovered)
            placed[item.slot] = slot
        for name, slot in placed.items():
            item = by_slot.get(name)
            if item is None:     # Ring 3 without an item: not shown
                continue
            ghost = ""
            if name in ("Weapon 2", "Weapon 2 Swap", "Weapon 2 Set 3") and item.empty:
                main = by_slot.get(name.replace("2", "1", 1))
                if main is not None and not main.empty and item_kind.two_handed(
                        main.base or main.name, main.slot):
                    ghost = main.name
            kind = item_kind.kind("" if item.empty else item.base or item.name, name)
            if ghost:
                main = by_slot[name.replace("2", "1", 1)]
                kind = item_kind.kind(main.base or main.name, main.slot)
            url = self.app.picture_link(item) if not item.empty else ""
            if url:
                self._links[name] = url
            for rune in ([] if item.empty else rune_names(item.raw)):
                rune_url = self.app.picture_link(SimpleNamespace(name=rune, base=rune,
                                                                 rarity="Normal"))
                if rune_url:
                    self._rune_links.add(rune_url)
            slot.show_item(item, kind, item.label, name in changed, self._picture(url), ghost)
            entry = {"label": SimpleNamespace(text=lambda label=item.label: label),
                     "name": slot, "changed": name in changed}
            if name in changed:
                undo = kit.button(f"↶ Undo {item.label}", "quiet")
                gone = working.touching(name) if working is not None else []
                others = sorted({c.slot for c in gone if c.slot != name}
                                | {s for c in gone for s in c.cleared if s != name})
                tip = "Puts the PoB file's item back in this slot."
                if others:
                    tip += " Also undoes " + ", ".join(others) + " (changed together)."
                undo.setToolTip(tip)
                undo.clicked.connect(lambda _c=False, s=name: self.app.pob_undo_slot(s))
                self.undo_flow.addWidget(undo)
                undo.show()
                entry["undo"] = undo
            self.gear_rows[name] = entry
        # the gear list's order: weapons, armour, …, flasks, charms, jewels
        order = [item.slot for item in details.gear]
        self.gear_rows = {k: self.gear_rows[k] for k in order if k in self.gear_rows}
        self.undo_box.setVisible(self.undo_flow.count() > 0)
        self.flasks.set_slots(flask_slots)
        self.jewels.set_slots(jewel_slots)
        self.jewels_heading.setVisible(bool(jewel_slots))
        self.jewels.setVisible(bool(jewel_slots))
        self._show_weapon_set(weapon_set, details)
        self._show_pictures_line(relayout=False)   # its line counts in the gear's height

    def plan(self) -> PagePlan:
        """The page's sizes (v0.44.2): one calculation from the page's available width and
        height (the scroll area's own size and the page's width, both set by the page's
        layout from the window) and the build's content, never from a size the layout
        produced (the viewport, the gear's width: they change when the scroll bar comes
        or goes, and reading them made the page re-size itself without end when
        maximised). The scroll bar's room is always kept free, so its coming and going
        changes nothing. Measuring sets the slot sizes it tries; `relayout` leaves the
        chosen ones."""
        # changes already made but not yet laid out (new widgets' fonts, new texts) count
        # before measuring: the queued polish and layout requests are handled now
        QApplication.sendPostedEvents(None, QEvent.Type.PolishRequest)
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        width, height = self.scroll.width(), self.scroll.height()
        bar = self.scroll.verticalScrollBar().sizeHint().width()
        content = max(0, width - bar)
        scale = kit.text_scale(self.width(), height)
        drag = live_resize.live(self)
        if drag is not None:
            # while the window's edge is dragged the text keeps its size (a new one gives every
            # label of the card another font); it follows once when the drag has ended
            scale = float(self.overview_card.property("fontScale") or 1.0)
            drag.later(id(self), self.relayout)
        kit.set_font_scale(self.overview_card, scale)
        # the right column: 30 % of the page, between RIGHT_MIN and RIGHT_MAX times the
        # scale, never below what its content needs (cached sizes dropped first: its
        # texts may just have changed)
        kit.refresh_layouts(self.overview_card)
        need = self.overview_card.layout().minimumSize().width()
        right = max(need, round(max(RIGHT_MIN, min(RIGHT_MAX * scale, self.width() * 0.3))))
        margins = self.content_grid.contentsMargins()
        gear = max(0, content - margins.left() - margins.right()
                   - self.content_grid.horizontalSpacing() - right)
        # the largest slot size whose gear still fits the visible height
        layout = self.gear_card.layout()

        def fits(unit: int) -> bool:
            self.inventory.set_max_unit(unit)
            self._size_slot_rows(gear)
            kit.refresh_layouts(self.gear_card)
            return layout.heightForWidth(gear) <= height
        best = UNIT_MAX
        if self.gear_rows and gear / WIDE > UNIT_MAX and fits(UNIT_MAX + 1):
            lo, hi = UNIT_MAX + 1, UNIT_BIG
            best = UNIT_MAX + 1
            while lo <= hi:
                mid = (lo + hi) // 2
                if fits(mid):
                    best, lo = mid, mid + 1
                else:
                    hi = mid - 1
        # All stats: the column never taller than the visible height, so its list (the only
        # part that scrolls), the search and Recalculate stay in view even when a small
        # window lets the gear scroll the page (1024×640)
        cap = 0
        if self._details is not None and self._tab in ("all", "browser"):   # never below what it needs
            cap = max(height, self.overview_card.layout().minimumSize().height())
        return PagePlan(scale, content, right, gear, best, cap)

    def relayout(self) -> None:
        """Size the page from `plan`: on the scroll area's resize, on showing the page and
        when the gear's content changes; never on a size the page itself set. Values equal
        to the current ones are left alone, so a repeat changes nothing. Never nested: a
        resize that arrives while measuring (Qt handling a queued layout of the window) is
        calculated once afterwards, with its own size; what this sets never resizes the
        scroll area, so there is nothing to repeat after that."""
        if getattr(self, "_relayout_running", False):
            self._relayout_pending = True
            return
        self._relayout_running = True
        try:
            self._relayout_pending = True
            while self._relayout_pending:
                self._relayout_pending = False
                self._apply(self.plan())
        finally:
            self._relayout_running = False

    def _apply(self, plan: PagePlan) -> None:
        # All stats: exactly the visible height, at the top of its cell (a capped widget
        # is centred otherwise); Overview: free, stretched to the gear's height as before
        card = self.overview_card
        low, high = ((plan.right_height, plan.right_height) if plan.right_height
                     else (0, 16777215))               # QWIDGETSIZE_MAX
        if (card.minimumHeight(), card.maximumHeight()) != (low, high):
            card.setMinimumHeight(low)
            card.setMaximumHeight(high)
            self.content_grid.setAlignment(card, Qt.AlignmentFlag.AlignTop if plan.right_height
                                           else Qt.AlignmentFlag(0))
        self.inventory.set_max_unit(plan.unit)
        self._size_slot_rows(plan.gear)
        for widget, wanted in ((self.content, plan.content), (self.overview_card, plan.right),
                               (self.gear_card, plan.gear)):
            if widget.minimumWidth() != wanted or widget.maximumWidth() != wanted:
                widget.setFixedWidth(wanted)
        self.last_plan = plan

    def _size_slot_rows(self, width: int) -> None:
        unit = max(30, round(self.inventory.unit_for(width) * 0.82))
        self.flasks.set_unit(unit)
        self.jewels.set_unit(unit)
        # flasks and charms stay on one line; the jewels take the rest of the width
        slots = self.flasks.slots
        gap = self.jewels.flow._h
        need = sum(s.width() for s in slots) + self.flasks.flow._h * max(0, len(slots) - 1)
        self.flasks.setMinimumWidth(need)
        # beside each other while six jewels fit on a line next to the flasks, else stacked
        jewels = len(self.jewels.slots)
        room = width - need - self.rows.horizontalSpacing()
        side = not jewels or room >= min(jewels, 6) * (unit + gap)
        self._arrange_rows(side)
        # the jewels spread evenly over their lines (11 on two lines: 6 and 5, not 9 and 2)
        if jewels:
            space = room if side else width
            per_line = max(1, (space + gap) // (unit + gap))
            lines = math.ceil(jewels / per_line)
            even = math.ceil(jewels / lines)
            self.jewels.setMaximumWidth(even * (unit + gap) - gap)

    def _arrange_rows(self, side: bool) -> None:
        if side == self._rows_side:
            return
        self._rows_side = side
        rows = self.rows
        for w in (self.flasks_heading, self.flasks, self.jewels_heading, self.jewels):
            rows.removeWidget(w)
        rows.addWidget(self.flasks_heading, 0, 0)
        rows.addWidget(self.flasks, 1, 0, Qt.AlignmentFlag.AlignTop)
        # the spare width after the jewels (their row has a maximum width: the even spread)
        if side:
            rows.addWidget(self.jewels_heading, 0, 1)
            rows.addWidget(self.jewels, 1, 1)
            rows.setColumnStretch(0, 0)
            rows.setColumnStretch(1, 0)
            rows.setColumnStretch(2, 1)
        else:
            rows.addWidget(self.jewels_heading, 2, 0)
            rows.addWidget(self.jewels, 3, 0)
            rows.setColumnStretch(0, 0)
            rows.setColumnStretch(1, 0)
            rows.setColumnStretch(2, 1)
        rows.invalidate()

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self.tip.hide()

    @staticmethod
    def _has_third_set(details) -> bool:
        """PoB 0.25.0's third weapon set: its slots are listed (pob.builds.gear) when the
        build has it."""
        return details is not None and any(g.slot in WEAPONS[3] for g in details.gear)

    def _weapon_set(self, details) -> int:
        chosen = self.app.settings.build_weapon_set
        sets = (1, 2, 3) if self._has_third_set(details) else (1, 2)
        if chosen in sets:
            return chosen
        own = getattr(details.info, "weapon_set", 1)
        return own if own in sets else 1

    def _show_weapon_set(self, n: int, details=None) -> None:
        details = details if details is not None else self._details
        self.weapon_sets.button("3").setVisible(self._has_third_set(details))
        self.weapon_sets.set_value(str(n))
        self.inventory.set_weapon_set(n)
        for key, which in (("1", "first"), ("2", "second"), ("3", "third")):
            self.weapon_sets.button(key).setToolTip(
                f"The {which} weapon set (Weapon {all_stats.set_name(int(key))})"
                + self._active_note(int(key)))

    def _active_note(self, n: int) -> str:
        details = self._details
        if details is not None and getattr(details.info, "weapon_set", 1) == n:
            return ": the one active in the PoB file."
        return "."

    def _weapon_set_chosen(self) -> None:
        n = int(self.weapon_sets.value())
        self.app.settings.build_weapon_set = n
        self.app.settings.save(self.app.settings_path)
        self._show_weapon_set(n)
        self.tip.hide()

    # ---- pictures ----
    def _picture(self, url: str) -> QPixmap | None:
        if not url:
            return None
        if url not in self._pixmaps:
            data = self.app.cached_picture(url)
            if data is None:
                return None
            pm = QPixmap()
            if not pm.loadFromData(data):
                return None
            self._pixmaps[url] = pm
        return self._pixmaps[url]

    def missing_pictures(self) -> list[str]:
        """Known picture links of the shown items and their runes whose pictures aren't
        cached yet."""
        for url in self._rune_links:
            self._picture(url)   # a rune already cached isn't missing
        return sorted({u for u in [*self._links.values(), *self._rune_links]
                       if u not in self._pixmaps})

    def _show_pictures_line(self, relayout: bool = True) -> None:
        """The line under the gear. Its height counts in the gear's: when a new text needs
        another number of lines, the page is sized again (content changed)."""
        plan = getattr(self, "last_plan", None)
        before = self.pictures_row.heightForWidth(plan.gear) if plan else None
        filled = sum(1 for e in self.gear_rows.values()
                     if e["name"].item is not None and not e["name"].item.empty)
        have = sum(1 for e in self.gear_rows.values() if e["name"].picture is not None)
        missing = self.missing_pictures()
        text = f"{have} of {filled} items with a picture"
        if missing:
            text += (f"; {len(missing)} more can be loaded (items and runes). Load pictures "
                     "fetches them from GGG's image server or RePoE-fork, only on your click.")
        elif have < filled:
            text += ("; the rest show our symbols. Settings → Update item names learns "
                     "RePoE-fork's picture paths; a trade search teaches this page an item's "
                     "picture.")
        loading = bool(self._wanted.urls)
        if self._wanted.problem and not loading:   # a 429 / 503 stopped the last click's
            problem = self._wanted.problem
            text = (text.rstrip(".") + ". " + problem[:1].upper() + problem[1:] + ".")
        self.pictures_line.setText(text)
        self.load_pictures.setVisible(bool(missing))
        self.load_pictures.setEnabled(not loading)
        self.load_pictures.setText(f"Loading {self._wanted.done} of {self._wanted.total}…"
                                   if loading else f"Load {len(missing)} picture"
                                   + ("s" if len(missing) != 1 else ""))
        if relayout and plan is not None:
            self.pictures_row.invalidate()
            if self.pictures_row.heightForWidth(plan.gear) != before:
                self.relayout()

    def _load_pictures(self) -> None:
        """The click: the missing pictures through the app's icon loader, one at a time."""
        urls = self.missing_pictures()
        if not urls:
            return
        self._wanted.start(urls)
        self._show_pictures_line()
        self.app.load_pictures(urls, self._wanted)

    def picture_arrived(self, url: str, data) -> None:
        if data:
            pm = QPixmap()
            if pm.loadFromData(data):
                self._pixmaps[url] = pm
                for entry in self.gear_rows.values():
                    slot = entry["name"]
                    if self._links.get(slot.slot) == url or (
                            slot.item is not None and self._links.get(slot.item.slot) == url):
                        slot.set_picture(pm)
        self._show_pictures_line()

    # ---- the hover tooltip ----
    def _hovered(self, slot) -> None:
        if slot is None or not slot.isVisible():
            self.tip.hide()
            return
        area = self.rect().adjusted(8, 8, -8, -8)
        view, pictures = self._tip_view(slot)
        self.tip.show_for(slot, area, view, pictures)

    def _tip_view(self, slot):
        """The hovered item as the game shows it (ui/item_view.from_pob): PoB's item text,
        the class, base defences and base requirements from PoB's own base data, whether
        the build can use Bonded lines (PoB's rule, pob/bonded.py), and the pictures the
        page already has (never a download on hover)."""
        from ...pob import base_data
        from ..item_view import from_pob
        item = slot.item
        if item is None or item.empty:
            return None, {}
        folder = self.app.settings.resolve_pob_folder()
        bases = base_data.load_bases(folder)
        info = bases.get(item.base) if item.base else None
        if info is None:   # a magic or normal item: its base is part of its name
            found = [n for n in bases if n in item.name]
            info = bases[max(found, key=len)] if found else None
        bonded_active = self.app.bonded_active(self._details)
        links: dict[str, str] = {}

        def rune_link(name: str) -> str:
            url = self.app.picture_link(SimpleNamespace(name=name, base=name,
                                                        rarity="Normal"))
            if url:
                links[name] = url
            return url
        view = from_pob(item.raw, item_class=info.item_class if info else "",
                        base_values=info.armour if info else None,
                        base_req=info.req if info else None, bonded_active=bonded_active,
                        picture=rune_link)
        view.icon = self._links.get(slot.slot) or (self._links.get(item.slot, "")
                                                   if item is not None else "")
        # the slot only when it says more than the class the properties already show
        # ("Body Armour" twice, v0.44.0)
        notes = [slot.label] if slot.label != view.item_class else []
        if slot.changed:
            notes.append("changed here with “Equip”; the PoB file has another item")
        view.note = " · ".join(notes)
        pictures = {}
        for url in [view.icon, *links.values()]:
            pm = self._picture(url) if url else None
            if pm is not None:
                pictures[url] = pm
        return view, pictures

    # ---- the DPS skill ----
    def _fill_skills(self) -> None:
        from ...pob.build_file import skill_texts
        skills, uses_full = self.app.pob_build_skills()
        choice = self.app.pob_dps_choice() or {}
        main = next((sk for sk in skills if sk.main), None)
        box = self.dps_skill
        box.clear()
        self._skill_keys = []
        box.addItem("PoB's main skill" + (f" ({main.skill})" if main else ""), MAIN_SKILL)
        self._skill_keys.append(None)
        if uses_full or choice.get("full"):
            box.addItem("Full DPS (the skills PoB adds up)", FULL_DPS)
            self._skill_keys.append({"full": True})
        for skill, text in zip(skills, skill_texts(skills)):
            box.addItem(text, len(self._skill_keys))
            self._skill_keys.append(skill.key())
        index = 0
        state = ""
        if choice.get("full"):
            index = 1
            if not uses_full:
                state = "This build doesn't use Full DPS any more: PoB's main skill is used."
        elif choice.get("skill"):
            index = next((i for i, key in enumerate(self._skill_keys)
                          if key and key.get("skill") == choice.get("skill")
                          and key.get("index") == choice.get("index")), -1)
            if index < 0:
                index = next((i for i, key in enumerate(self._skill_keys)
                              if key and key.get("skill") == choice.get("skill")), -1)
            if index < 0:
                box.addItem(f"{choice.get('skill')} (not in the build any more)",
                            len(self._skill_keys))
                self._skill_keys.append(dict(choice))
                index = box.count() - 1
                state = ("This skill isn't in the build's active skill set any more: PoB's "
                         "main skill is used until you choose another.")
        comparer = self.app._pob
        if not state and comparer is not None and not comparer.dps_found:
            state = "Path of Building didn't find this skill: its main skill is used."
        box.setCurrentIndex(index)
        box.setEnabled(bool(self.app.settings.pob_build))
        self.dps_state.setText(state)
        self.dps_state.setVisible(bool(state))

    # ---- changes ----
    def _build_clicked(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if path and not item.isDisabled():
            self._choose_path(path)

    def _choose_path(self, path: str) -> None:
        if path and _norm(path) != _norm(self.app.settings.pob_build):
            self._set_pob(pob_build=path)

    def _open_builds(self) -> None:
        self.builds_sheet.show()                      # styled, so its rows measure right
        self._fit_list(getattr(self, "_list_rows", 3))
        self.builds_sheet.open_sheet()

    def _dps_skill_chosen(self, index: int) -> None:
        if not 0 <= index < len(self._skill_keys):
            return
        self.app.set_pob_dps_skill(self._skill_keys[index])
        self.refresh_pob()

    def _set_pob(self, **changes) -> None:
        if all(getattr(self.app.settings, key) == value for key, value in changes.items()):
            return
        self.app.set_pob(**changes)
        self.refresh_pob()

    def _browse_pob_build(self) -> None:
        start = self.app.settings.pob_build or str(self.app.pob_builds_folder())
        path, _ = QFileDialog.getOpenFileName(self, "Path of Building build", start,
                                              "PoB builds (*.xml)")
        if path:
            self._set_pob(pob_build=path)


# ---- helpers ------------------------------------------------------------------------------

def rune_names(raw: str) -> list[str]:
    """The runes PoB lists for an item ("Rune: X" lines before its mods)."""
    out = []
    for line in (raw or "").splitlines():
        line = line.strip()
        if line.startswith("Implicits:"):
            break
        if line.startswith("Rune:") and line[5:].strip() and line[5:].strip() != "None":
            out.append(line[5:].strip())
    return out


def _hint(text: str) -> QWidget:
    return kit.text(text, "help", "small", wrap=True)


def _select(box: DropDown, data) -> None:
    for i in range(box.count()):
        if box.itemData(i) == data or str(box.itemData(i)) == str(data):
            box.setCurrentIndex(i)
            return


def _norm(path) -> str:
    import os
    return os.path.normcase(os.path.abspath(str(path))) if path else ""


def _age(mtime: float, now: float) -> str:
    if not mtime:
        return ""
    seconds = max(0, now - mtime)
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 2 * 86400:
        return f"{int(seconds // 3600)} h ago"
    return time.strftime("%Y-%m-%d", time.localtime(mtime))


def _breakable(path) -> str:
    """A path that a wrapping label may break after each folder (a long path has no spaces
    and would otherwise make the page wider than the window)."""
    zwsp = "​"
    return str(path).replace("\\", "\\" + zwsp).replace("/", "/" + zwsp)


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _whole(value) -> str:
    v = _number(value)
    return "—" if v is None else f"{v:,.0f}"


def _short(value) -> str:
    """1.92M, 256.5k, 9,876."""
    v = _number(value)
    if v is None:
        return "—"
    if abs(v) >= 1e6:
        return f"{v / 1e6:.2f}M"
    if abs(v) >= 1e4:
        return f"{v / 1e3:.1f}k"
    return f"{v:,.0f}"


__all__ = ["BuildPage", "RARITY_COLOURS", "QRect"]
