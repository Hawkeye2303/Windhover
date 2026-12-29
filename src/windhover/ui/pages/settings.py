"""Settings page (v0.34.2, layout "b" of the redesign; docs/ui.md "Settings").

Eight sections in a list on the left, one shown at a time on the right; the last one shown
is shown again next time (`Settings.settings_section`). Each section says how it applies:
Hotkeys and the Tracking fields with Save, everything else at once. Typed changes that
aren't saved stay in their fields when you switch section or page: their section is marked
"Unsaved changes" and the Save bar stays in view until you Save or Revert.
"""
from dataclasses import replace

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QFontMetricsF, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QKeySequenceEdit, QLabel, QLineEdit, QProgressBar, QScrollArea, QSizePolicy,
    QSlider, QVBoxLayout, QWidget,
)

from ... import APP_NAME, screen, system
from ...config.settings import (
    RUNESHAPE_CLOSE_RANGE,
    COPY_RELEASE_CHOICES, POB_KEEP_CHOICES, Settings, pob_keep_minutes, price_key_alt_warning,
)
from .. import kit, theme, themes
from ..number_field import Spin
from ..themes import THEMES
from ..voice import VoiceLine
from ..hotkey_lines import BUILD_COMPARE_LINE
from ..widgets import DropDown, Label
from .common import page_column

APPEARANCE, OVERLAY, HOTKEYS, LEAGUE, POB, TRACKING, GAME_DATA, BROWSER, DISCORD, DIAGNOSTICS = (
    "Appearance", "Overlay", "Hotkeys", "League and price checks", "Path of Building",
    "Tracking", "Game data", "Browser extension", "Discord", "Diagnostics")
SYSTEM, START_AT_LOGIN = system.desktop.NAME, system.desktop.START_AT_LOGIN
SECTIONS = (   # name, what is in it, how it applies
    (APPEARANCE, "This window and the in-game windows", "Applies at once"),
    (OVERLAY, "Show, position, opacity, picker size", "Applies at once"),
    (HOTKEYS, "Seven keys, only while the game is in front", "Applies with Save"),
    (LEAGUE, "League, contact, price window", "Applies at once"),
    (POB, "PoB folder, builds, best slot, keep loaded", "Applies at once"),
    (TRACKING, "Client.txt, characters, start-up, history",
     f"Fields apply with Save; {START_AT_LOGIN} and Import at once"),
    (GAME_DATA, "New items, mods and leagues", "Updates only when you click"),
    (BROWSER, "Trade listings from Chrome, Edge or Brave", "Install and Remove apply at once"),
    (DISCORD, "Your game in your Discord status", "Applies at once"),
    (DIAGNOSTICS, "Format check, unknown areas", "Applies at once"),
)
SAVE_SECTIONS = (HOTKEYS, TRACKING)
UNSAVED = "Unsaved changes"
TEXT_WIDTH = 880
"""The widest a section's text runs (longer lines are hard to read on a wide window)."""
GAME_DATA_HINT = ("Press this after a game patch or when a league starts. It takes a few minutes, "
                  "and nothing is downloaded until you click. \"What this tool reads\" lists the "
                  "websites.")
NOT_REGEX = ("Update everything leaves out the regex data at the end of this page, because that "
             "one takes minutes.")
REGEX_DATA_HINT = (
    "The mods the Regex page and Find upgrades know. Update it when a game patch changed mods. "
    "The mod list is about 17 MB; building the regexes from it takes about 10 minutes, longer "
    "on a slow PC. It runs in the background at low priority: you can go on playing.")
WIDE_KEYS = 700
"""From this width the hotkey hints stand beside their fields; below it, under them."""
NO_LEAGUE_ENTRY = "No league chosen"
LOOT_KEY = "Ctrl+Alt+C"
"""Loot mode's key: the game's own copy key, fixed (docs/loot.md)."""

OTHER_APPS_NOTE = (
    "Other apps can react to the same keys. For example, if Discord's clip shortcut is set "
    "to your price key, or to Alt+C (part of the game's Ctrl+Alt+C copy key), a price check "
    "may also save a clip. If something else happens when you price check, change the key "
    "here or in that app.")
"""Under the price key (1.0.2.14, a friend's price check also saved a Discord clip)."""
TRADE_PACING_NOTE = ("Careful spaces out searches further. Use it if the trade site often "
                     "blocks you for 10 minutes.")
"""Under Trade pacing (1.0.7.1, the user's wording)."""
KEEP_HINT = ("Uses about 280 MB while loaded. The first comparison after it closes takes "
             "2-3 seconds longer.")
RANK_HINTS = {
    "balanced": "Balanced: the change in DPS plus half the change in EHP, both in %.",
    "dps": "DPS: the biggest DPS gain; EHP only breaks a tie.",
    "ehp": "EHP: the biggest EHP gain; DPS only breaks a tie.",
}
RANK_RULE = ("Whatever the choice, a slot whose item you couldn't wear (a requirement not "
             "met) or that drops a resistance below its cap counts clearly against it and "
             "shows a warning, and a jewel socket PoB can't compare reliably is never "
             "suggested as best.")


DISCORD_HINT = (
    f"Off by default: your Discord friends see it. {APP_NAME} talks only to the Discord app "
    "on this PC, through its local connection (never the internet), and shows only what it "
    "already reads from Client.txt. It updates when you change area or level up, and is "
    "cleared when you turn this off, when the game closes and when the app quits. Nothing is "
    "ever sent to the game.")
DISCORD_PARTS = (   # setting, box, hint
    ("discord_show_character", "Character level and class",
     "The character you play, with its last level-up, for example \"Level 94 Spirit "
     "Walker\" (the ascendancy, or the base class before you have one). Only the names in "
     "Tracking → My characters count, so put every character you play there. It switches "
     "by itself when one of them levels up, dies or speaks in local chat; after switching "
     "character, pick it in the tray icon's menu → Playing as (remembered across restarts)."),
    ("discord_show_area", "The area you're in",
     "Its name as the loading screen says it, for example \"Frozen Lake Hideout\"."),
    ("discord_show_area_level", "Map name and area level",
     "In a map, its area level after the name: \"Burial Chambers · Area level 79\", the "
     "level from the game's log. Towns, hideouts and campaign areas keep the plain name. "
     "Needs the area above."),
    ("discord_show_map_count", "Maps this session",
     "Adds this session's maps: \"· 12 maps\", counted like the Session page and started "
     "again by Restart session; nothing before the first map. Needs the area above."),
    ("discord_show_time", "How long you've been playing",
     "Since this play session started. Discord counts the time itself: nothing is sent "
     "while it runs."),
    ("discord_show_button", f"A \"Get {APP_NAME}\" button",
     "A link to the app's releases page on GitHub. Shown only with at least one part above."),
)
NO_CHARACTERS = ("My characters is empty (Settings → Tracking), so no level or class is "
                 "shown.")
"""Settings → Discord (feature/discord-presence, docs/discord-presence.md)."""


def _hint(value: str = "", rich: bool = False) -> QLabel:
    """`rich`: this page's own fixed text with <b> in it, never anything from outside."""
    label = kit.text(value, "help", "small", wrap=True)
    if rich:
        label.setTextFormat(Qt.TextFormat.RichText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class _Line(Label):
    """A message line that takes no room while it is empty (it shows with its text)."""

    def __init__(self, role: str):
        super().__init__()
        self.setProperty("role", role)
        kit.font_role(self, "small")
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.hide()

    def setText(self, value: str) -> None:   # noqa: N802
        super().setText(value)
        self.setVisible(bool(value))


def _status() -> QLabel:
    """A result line (role ok / error / muted set when it changes), hidden while empty."""
    return _Line("muted")


def _set_status(label: QLabel, value: str, ok: bool | None) -> None:
    kit.set_prop(label, "role", {True: "ok", False: "error", None: "muted"}[ok])
    label.setText(value)


def _text_baseline(widget: QWidget) -> float:
    """Where the text of a field, button or check box sits from its top, at its size hint."""
    fm = QFontMetricsF(widget.font())
    return (widget.sizeHint().height() - fm.height()) / 2 + fm.ascent()


def _match_baseline(label: QLabel, anchor: QWidget) -> None:
    """Move a top-aligned label down until its first line sits on `anchor`'s text."""
    top = max(0, round(_text_baseline(anchor) - QFontMetricsF(label.font()).ascent()))
    m = label.contentsMargins()
    if m.top() != top:
        label.setContentsMargins(m.left(), top, m.right(), m.bottom())


class _Form(QWidget):
    """Rows of label | field with its hints under it; each label on its field's baseline."""

    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(18)
        self.grid.setColumnStretch(1, 1)
        self.pairs: list[tuple[QLabel, QWidget]] = []
        self.peers: list["_Form"] = []
        """Forms of the same section whose fields start at the same x (Settings → Discord)."""

    def add(self, name: str, field: QWidget, *hints: QWidget, anchor: QWidget | None = None,
            extra: QWidget | None = None) -> QLabel:
        row = self.grid.rowCount()
        label = kit.text(name, "muted", "body")
        label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        col = QVBoxLayout()
        col.setSpacing(6)
        line = QHBoxLayout()
        line.setSpacing(8)
        narrow = field.maximumWidth() < 10000
        line.addWidget(field, 0 if narrow else 1)
        if extra is not None:
            line.addWidget(extra)
        if narrow:
            line.addStretch(1)
        col.addLayout(line)
        for hint in hints:
            col.addWidget(hint)
        self.grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.grid.addLayout(col, row, 1)
        self.pairs.append((label, anchor or field))
        return label

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.Polish, QEvent.Type.Show, QEvent.Type.StyleChange,
                            QEvent.Type.FontChange):
            for label, anchor in self.pairs:
                _match_baseline(label, anchor)
            if self.peers:
                width = max((label.sizeHint().width() for form in (self, *self.peers)
                             for label, _anchor in form.pairs), default=0)
                for form in (self, *self.peers):
                    form.grid.setColumnMinimumWidth(0, width)
        return super().event(event)


HOTKEY_ROWS = ("hideout", "price_check", "build_compare", "loot_copy",
               "toggle_overlay", "regex_picker", "exchange")
"""The Hotkeys page's rows, each with its Enabled/Disabled pill (v0.79.15)."""

class _KeyGrid(QWidget):
    """The hotkeys: name | key field | what it does | Enabled/Disabled (v0.79.15). The hint
    stands beside the field when the section is wide enough, else under it (the pill stays
    on the field's line, at the right); names and hints share the field's baseline."""

    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(20)
        self.grid.setVerticalSpacing(14)
        self.rows: list[tuple[QLabel, QWidget, QLabel]] = []
        self.cells: list[QWidget] = []
        """What stands in each row's hint place: the hint, or the hint with a line under it."""
        self.pills: list[QWidget] = []
        self.wide: bool | None = None

    def add(self, name: str, edit: QWidget, hint: str, pill: QWidget | None = None,
            under: QWidget | None = None) -> None:
        """`under`: a line under the hint, in the hint's place (the price key's Alt warning,
        1.0.0.41)."""
        label = kit.text(name, "muted", "body")
        label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        words = _hint(hint)   # top-aligned: a one-line hint isn't centred in the taller row
        words.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        cell = words
        if under is not None:
            cell = QWidget()
            column = QVBoxLayout(cell)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(4)
            column.addWidget(words)
            column.addWidget(under)
        self.rows.append((label, edit, words))
        self.cells.append(cell)
        self.pills.append(pill or QWidget())

    def not_available(self, pill: QWidget, why: str) -> None:
        """The row of `pill` is for a hotkey this system can't do (before `place`): its key greyed,
        the reason in the hint's place and no switch."""
        i = self.pills.index(pill)
        _label, edit, words = self.rows[i]
        edit.setEnabled(False)
        words.setText(why)
        self.pills[i] = kit.text("Not available", "muted", "body")

    def place(self, wide: bool) -> None:
        if wide == self.wide:
            return
        self.wide = wide
        for (label, edit, _hint_label), hint, pill in zip(self.rows, self.cells, self.pills):
            for w in (label, edit, hint, pill):
                self.grid.removeWidget(w)
        top = Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        right = Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
        for i, ((label, edit, _hint_label), hint, pill) in enumerate(
                zip(self.rows, self.cells, self.pills)):
            if wide:
                self.grid.addWidget(label, i, 0, top)
                self.grid.addWidget(edit, i, 1, top)
                self.grid.addWidget(hint, i, 2)
                self.grid.addWidget(pill, i, 3, right)
            else:
                self.grid.addWidget(label, 2 * i, 0, top)
                self.grid.addWidget(edit, 2 * i, 1, top)
                self.grid.addWidget(pill, 2 * i, 3, right)
                self.grid.addWidget(hint, 2 * i + 1, 1, 1, 3)
        for c in range(4):
            self.grid.setColumnStretch(c, 1 if c == 2 else 0)
        self.grid.setVerticalSpacing(14 if wide else 6)
        self._align()

    def _align(self) -> None:
        for label, edit, hint in self.rows:
            _match_baseline(label, edit)
            if self.wide:   # its first line on the field's text (1.0.14.4: the top never set
                # to 0 first: with nothing changed that asked for a new layout twice per hint)
                hint.setContentsMargins(0, hint.contentsMargins().top(), 0, 0)
                _match_baseline(hint, edit)
            else:           # under the field, a gap before the next key
                hint.setContentsMargins(0, 0, 0, 8)

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self.place(event.size().width() >= WIDE_KEYS)

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.Polish, QEvent.Type.StyleChange, QEvent.Type.FontChange):
            if self.wide is None:
                self.place(False)
            self._align()
        return super().event(event)


class _Section(QScrollArea):
    """One section's contents: a column at most TEXT_WIDTH wide that scrolls when the
    window is short."""

    def __init__(self):
        super().__init__(widgetResizable=True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.body.setMaximumWidth(TEXT_WIDTH)
        self.column = QVBoxLayout(self.body)
        self.column.setContentsMargins(0, 0, 10, 0)
        self.column.setSpacing(14)
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.body, 1)
        row.addStretch(0)
        self.setWidget(holder)

    def add(self, *items) -> None:
        for item in items:
            if isinstance(item, QWidget):
                self.column.addWidget(item)
            elif isinstance(item, int):
                self.column.addSpacing(item)
            else:
                self.column.addLayout(item)

    def part(self, title: str, note: str = "") -> None:
        """A part of a section: its name in the strong font, how it applies beside it."""
        self.column.addSpacing(6)
        self.column.addWidget(kit.divider())
        self.column.addSpacing(2)
        items = [kit.text(title, "", "strong")] + ([kit.text(note, "help", "small")] if note else [])
        self.column.addWidget(kit.BaselineRow(*items, spacing=12, stretch_at=len(items)))

    def finish(self) -> None:
        self.column.addStretch(1)


class SettingsPage(QWidget):
    live = False

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.write = None   # the clipboard write (tests replace it)
        self._loaded = False
        self.item_data_removed = False   # "Remove the new items" was the last thing done
        self.sections: dict[str, _Section] = {}

        # ---- the section list on the left ----
        self.section_buttons: dict[str, kit.SectionButton] = {}
        self.section_group = QButtonGroup(self)
        self.section_group.setExclusive(True)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)
        for name, sub, _how in SECTIONS:
            b = kit.SectionButton(name, sub)
            b.clicked.connect(lambda _=False, n=name: self.show_section(n))
            self.section_group.addButton(b)
            self.section_buttons[name] = b
            left.addWidget(b)
        left.addStretch(1)
        left.addWidget(_hint("Each section applies as its note says; nothing here sends "
                             "input to the game."))
        # the list scrolls when the window is too short for all its entries (nine since
        # v0.74.0's Browser extension; the smallest window in the violet theme)
        holder = QWidget()
        holder.setLayout(left)
        self.section_list = QScrollArea(widgetResizable=True)
        self.section_list.setFrameShape(QFrame.Shape.NoFrame)
        self.section_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.section_list.setWidget(holder)

        # ---- the shown section, with its name, how it applies, and the Save bar ----
        self.section_title = kit.Heading("")
        self.section_how = kit.text("", "help", "small")
        head = kit.BaselineRow(self.section_title, self.section_how, spacing=14, stretch_at=2)
        self.stack = kit.PageStack()
        self.save_button = kit.button("Save", "primary")
        self.save_button.clicked.connect(self.save)
        self.revert_button = kit.button("Revert")
        self.revert_button.clicked.connect(self.revert)
        self.unsaved = kit.text("", "warn", "small")
        self.message = _status()
        self.message.setWordWrap(False)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.save_bar = kit.BaselineRow(self.save_button, self.revert_button, self.unsaved,
                                        spacing=12)
        self.save_bar.add(self.message, 1)
        self.save_bar.row.addStretch(0)   # the buttons keep their size while no message shows
        self.save_rule = kit.divider()
        inner = QVBoxLayout()
        inner.setSpacing(14)
        inner.addWidget(head)
        inner.addWidget(self.stack, 1)
        inner.addWidget(self.save_rule)
        inner.addWidget(self.save_bar)
        self.section_panel = kit.Panel(inner)

        self._build_appearance()
        self._build_overlay()
        self._build_hotkeys()
        self._build_league()
        self._build_pob()
        self._build_tracking()
        self._build_game_data()
        self._build_browser()
        self._build_discord()
        self._build_diagnostics()
        for name, _sub, _how in SECTIONS:
            self.stack.addWidget(self.sections[name])

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(20)
        body.addWidget(self.section_list)
        body.addWidget(self.section_panel, 1)
        layout = page_column(self, kit.PageHeader("Settings"))
        layout.addLayout(body, 1)

        self.client_txt.textChanged.connect(lambda _=None: self._update_unsaved())
        self.idle.valueChanged.connect(lambda _=None: self._update_unsaved())
        for edit in self._key_edits().values():
            edit.keySequenceChanged.connect(lambda _=None: self._update_unsaved())

        start = app.settings.settings_section
        self.show_section(start if start in self.sections else APPEARANCE, remember=False)

    # ---- sections ----

    def _build_appearance(self) -> None:
        s = self.sections[APPEARANCE] = _Section()
        self.theme_buttons: dict[str, list[kit.ThemePreview]] = {}
        for which, title, text, kind in (
                ("main", "Main window",
                 "This window: its menu, pages and charts. Default: Gold.", kit.ThemePreview),
                ("ingame", "In-game windows",
                 "Everything shown over the game: the map overlay, the price check and its "
                 "item tooltip, the build comparison, the regex picker and the currency "
                 "exchange. Default: Gold.",
                 kit.IngamePreview)):
            group = QButtonGroup(self)
            group.setExclusive(True)
            previews = []
            for key in THEMES:
                button = kind(key)
                button.clicked.connect(lambda _=False, w=which, k=key: self.app.set_theme(w, k))
                group.addButton(button)
                previews.append(button)
            self.theme_buttons[which] = previews
            s.add(kit.text(title, "", "strong"), _hint(text), kit.FlowBox(*previews), 6)
        s.add(_hint("A click applies the look at once and saves it; nothing you typed, "
                    "picked or scrolled is lost."))
        self.reduce_motion = QCheckBox("Reduce motion")
        self.reduce_motion.toggled.connect(
            lambda on: self.app.set_festive_option("reduce_motion", on))
        s.add(self.reduce_motion,
              _hint("Turns off every theme animation: Yule's snow and twinkling lights, and "
                    "Breach's opening and search glow. Everything is drawn still. Applies at "
                    "once."))
        s.part("Festive decorations", "Yule only")
        self.festive_boxes: dict[str, QCheckBox] = {}
        for name, words in (("festive_decorations", "Festive decorations"),
                            ("festive_snow", "Snowfall in the main window"),
                            ("festive_twinkle", "Twinkling lights"),
                            ("festive_twinkle_ingame",
                             "Twinkle over the game in town and hideout")):
            box = self.festive_boxes[name] = QCheckBox(words)
            box.toggled.connect(lambda on, n=name: self.app.set_festive_option(n, on))
        s.add(self.festive_boxes["festive_decorations"],
              _hint("The Yule theme's fur trim, lights and gift tag in the menu, candy canes, "
                    "snow caps, presents, holly, a Santa hat on the logo and garlands on the "
                    "page header, the price check, the build comparison, the exchange and the "
                    "overlay. Applies at once."))
        s.add(self.festive_boxes["festive_snow"],
              _hint("Calm snow over every page, about 30 frames a second. Stopped while PoE2 "
                    "is in front and while this window is hidden or minimised."))
        s.add(self.festive_boxes["festive_twinkle"],
              _hint("The garlands' and the menu's lights blink twice a second. Stopped while "
                    "PoE2 is in front."))
        s.add(self.festive_boxes["festive_twinkle_ingame"],
              _hint("The garlands on the overlay, the price check, the build comparison and "
                    "the exchange also blink while PoE2 is in front, but only while you are "
                    "in a town or your hideout (read from Client.txt); in maps they stay "
                    "still. Twice a second, only the lights repaint."))
        s.part("First-start setup", "Opens its window")
        self.setup_button = kit.button("Run the setup again")
        self.setup_button.clicked.connect(self.app.open_first_setup)
        s.add(_hint("The steps of the first start (v0.79.20): game data, league, character "
                    "names, Path of Building and your tools. Each can be skipped; nothing is "
                    "downloaded without its button."),
              kit.BaselineRow(self.setup_button, stretch_at=1))
        s.finish()

    def _build_overlay(self) -> None:
        s = self.sections[OVERLAY] = _Section()
        self.overlay_visible = QCheckBox("Show the overlay")
        kit.font_role(self.overlay_visible, "body")
        self.overlay_visible.toggled.connect(self.app.set_overlay_visible)
        reset = kit.button("Reset position")
        reset.clicked.connect(lambda: self._reset_position())
        self.reset_message = _Line("help")
        s.add(kit.BaselineRow(self.overlay_visible, reset, spacing=16, stretch_at=2),
              _hint("The overlay is hidden at every start until you show it, here or with "
                    "its hotkey (Ctrl+Alt+O); its ✕ hides it again."), self.reset_message)

        from ..regex_picker import SCALE_MAX, SCALE_MIN, clamp_scale
        self.overlay_opacity = _OpacitySlider(self.app.set_overlay_opacity)
        self.price_opacity = _OpacitySlider(self.app.set_price_window_opacity)
        self.picker_size = _OpacitySlider(self.app.set_picker_size, SCALE_MIN, SCALE_MAX,
                                          clamp_scale)
        s.part("Opacity and size", "Applies while you drag")
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(3, 1)
        rows = (("Overlay opacity", self.overlay_opacity, None),
                ("Price window opacity", self.price_opacity,
                 "Only the background fades (the price window's item tooltip too); text and "
                 "buttons stay fully visible and get a dark outline below 100 %."),
                ("Regex picker size", self.picker_size,
                 "The wheel of saved regexes (Ctrl+Alt+R): 100 % = 620 pixels, 60–150 %; the "
                 "text grows with it. Used the "
                 "next time it opens."))
        r = 0
        for name, slider, hint in rows:
            label = kit.text(name, "muted", "body")
            grid.addWidget(label, r, 0)
            grid.addWidget(slider, r, 1)
            grid.addWidget(slider.value_label, r, 2)
            r += 1
            if hint:
                grid.addWidget(_hint(hint), r, 0, 1, 4)
                grid.setRowMinimumHeight(r, 0)
                r += 1
            grid.setRowMinimumHeight(r, 10)
            r += 1
        s.add(grid)
        s.finish()

    def _key_edits(self) -> dict[str, QKeySequenceEdit]:
        return {"hideout": self.hideout_key, "price_check": self.price_key,
                "build_compare": self.compare_key, "toggle_overlay": self.overlay_key,
                "regex_picker": self.regex_key, "exchange": self.exchange_key}

    def _build_hotkeys(self) -> None:
        s = self.sections[HOTKEYS] = _Section()
        self.hideout_key = _key_edit()
        self.price_key = _key_edit()
        self.compare_key = _key_edit()
        self.overlay_key = _key_edit()
        self.regex_key = _key_edit()
        self.exchange_key = _key_edit()
        self.key_pills = {action: kit.OnOffPill(
            tip="Enabled: the app listens for this key while the game is in front. Disabled: "
                "it doesn't listen at all, and the game gets the key as if this tool weren't "
                "there; the key stays chosen for later. Applied with Save.")
            for action in HOTKEY_ROWS}
        for pill in self.key_pills.values():
            pill.toggled.connect(lambda _on: self._update_unsaved())
        pills = self.key_pills
        keys = _KeyGrid()
        keys.add("Go to hideout", self.hideout_key,
                 " ".join(("Sends the chat command /hideout.",
                           self.app.hotkey_notes().get("hideout", ""))).strip(), pills["hideout"])
        self.price_key_warning = _Line("warn")   # a price key with Alt (1.0.0.41)
        self.price_key.keySequenceChanged.connect(lambda _=None: self._warn_price_key())
        keys.add("Price check", self.price_key,
                 "Copies the item under the mouse (one Ctrl+Alt+C: the app presses Alt for "
                 "you), reads the clipboard once and shows the price window. The item text "
                 "stays on the clipboard.",
                 pills["price_check"], under=self._price_key_extras())
        keys.add("Build comparison", self.compare_key,
                 BUILD_COMPARE_LINE + " One item copy (Ctrl+Alt+C), then one clipboard read; "
                 "nothing is priced or sent.", pills["build_compare"])
        self.loot_key = _fixed_key(LOOT_KEY)
        keys.add("Log loot (loot mode)", self.loot_key,
                 "Only while loot mode is on (the overlay's Loot button): logs the item under "
                 "the mouse to the loot run (one item copy, then one clipboard read). Fixed: "
                 "it is the game's own copy key; while loot mode is off this tool doesn't "
                 "listen to it and the game alone gets it.", pills["loot_copy"])
        keys.add("Show/hide overlay", self.overlay_key,
                 "Shows or hides the overlay, like “Show the overlay” (Overlay); it is "
                 "hidden at every start until you show it. Sends nothing to the game.",
                 pills["toggle_overlay"])
        keys.add("Regex picker", self.regex_key,
                 "Opens a wheel of your saved regexes (Regex page) at the mouse. Clicking one "
                 "copies it to the clipboard; paste it into the game's search box yourself "
                 "(Ctrl+F, Ctrl+V). Sends nothing to the game. Press again to close.",
                 pills["regex_picker"])
        keys.add("Currency exchange", self.exchange_key,
                 "Opens the currency exchange window: the rate between two exchange items and "
                 "the ones most traded by value, from GGG's hourly exchange data (downloads the latest "
                 "hour on the press if it isn't saved yet). Sends nothing to the game. Press "
                 "again to close.", pills["exchange"])
        for action, why in self.app.hotkeys_not_offered().items():
            keys.not_available(pills[action], why)
        self.key_grid = keys
        self.hotkey_state = kit.text("", "muted", "small", wrap=True)
        s.add(_hint("Active only while Path of Exile 2 is the window in front. Click a field "
                    "and press the new key; empty = no hotkey. Enabled / Disabled on the right "
                    "switches a hotkey on or off without forgetting its key. Also check that "
                    "the key isn't bound in the game's own keybinds."), keys, self.hotkey_state)
        s.finish()

    def _price_key_extras(self) -> QWidget:
        """Under the price key (1.0.1.53, the maintainer's request: the Runeshape check is part
        of what the price key does; before, under League, contact, price window): the Alt
        warning, the Runeshape check with its English-OCR note, and its troubleshooting
        pictures. Both boxes apply at once, as before; the keys and values are unchanged."""
        self.runeshape_read = QCheckBox("Read the Runeshape panel")
        kit.font_role(self.runeshape_read, "body")
        self.runeshape_read.setToolTip(
            "Expedition's Runeshape Combinations panel can't be copied. With this on, a press "
            "of the price key that copies nothing takes one picture of the game window's left "
            "part, reads its text on this PC with Windows' own text recognition, and shows an "
            "exchange price beside each reward, the best one marked. Only on that press, "
            "only while the game is in front; the picture is dropped after the read (unless Save "
            "panel pictures is on). The prices close with any key or click (the game still gets it), another area, another "
            "window in front, or by themselves after the time below. English game text only; not in exclusive "
            "fullscreen. Applies at once.")
        self.runeshape_read.toggled.connect(self._runeshape_toggled)
        self.ritual_read = QCheckBox("Read the Ritual window")
        kit.font_role(self.ritual_read, "body")
        self.ritual_read.setToolTip(
            "With this on, a press of the price key that copies nothing (the mouse isn't on an "
            "item) takes one picture of the game window's left part and recognises the "
            "items Ritual offers by their pictures, on this PC. Each gets a price, and a list "
            "beside the window sorts them; \"?\" is an item it isn't sure of. With the "
            "Runeshape panel on too it is the same one picture. Only on that press, only "
            "while the game is in front; the picture is dropped after the read (unless Save "
            "panel pictures is on). Applies at once.")
        self.ritual_read.toggled.connect(self.app.set_ritual_read)
        low, high = RUNESHAPE_CLOSE_RANGE
        self.runeshape_close = Spin(low, high, self.app.settings.runeshape_close_seconds, " s",
                                    width=80)
        self.runeshape_close.setToolTip(f"{low} to {high} seconds, counted from the moment the "
                                        "prices are in. Applies at once.")
        self.runeshape_close.valueChanged.connect(self._runeshape_close_changed)
        self.runeshape_crops = QCheckBox("Save panel pictures")
        kit.font_role(self.runeshape_crops, "body")
        self.runeshape_crops.toggled.connect(self.app.set_runeshape_save_crops)
        self.runeshape_problem = _Line("error")
        no_picture, no_runeshape = screen.missing(), screen.runeshape_missing()
        for part in (self.ritual_read, self.runeshape_close, self.runeshape_crops):
            part.setEnabled(not no_picture)
        self.runeshape_read.setEnabled(not no_runeshape)
        missing = ((_hint(f"Ritual and Runeshape prices: {no_picture}"),) if no_picture else
                   (_hint(f"Runeshape prices: {no_runeshape}"),) if no_runeshape else ())
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        column.addWidget(self.price_key_warning)
        self.other_apps_note = _hint(OTHER_APPS_NOTE)
        column.addWidget(self.other_apps_note)
        column.addSpacing(6)
        for w in (*missing,
                  self.runeshape_read,
                  _hint("When the price key copies nothing, read the Expedition Runeshape "
                        "panel instead (reads the game window once per press)."),
                  self.runeshape_problem,
                  self.ritual_read,
                  _hint("When the price key copies nothing, show prices over the items in "
                        "Ritual's Favours window (reads the game window once per press). "
                        "Prices of uniques are estimates from poe.ninja, asked at most once an "
                        "hour, and ignore rolls."),
                  kit.wrap(kit.hbox(kit.text("Close the prices after", "text", "body"),
                                    self.runeshape_close, None, spacing=8)),
                  self.runeshape_crops,
                  _hint("For troubleshooting: each press that finds the panel or the Ritual "
                        "window saves only that part of the "
                        "picture to userdata\\ocr_debug (the last 20), so a misread row can "
                        "be checked. Off by default.")):
            column.addWidget(w)
        return box

    def _build_league(self) -> None:
        s = self.sections[LEAGUE] = _Section()
        self.league = DropDown()
        self.league.setFixedWidth(260)
        self.league.activated.connect(self._league_picked)
        self.league_problem = _Line("error")
        self.contact = QLineEdit()
        self.contact.setFixedWidth(260)
        self.contact.setPlaceholderText("e-mail or forum/GitHub name")
        self.contact.editingFinished.connect(self._save_contact)
        self.contact_message = _Line("help")
        self.trade_pacing = DropDown()   # 1.0.7.1
        self.trade_pacing.addItem("Standard (default)", "standard")
        self.trade_pacing.setItemData(
            0, "Only the trade site's own published limits, one request under each.",
            Qt.ItemDataRole.ToolTipRole)
        self.trade_pacing.addItem("Careful", "careful")
        self.trade_pacing.setItemData(
            1, "Also spaces searches out and sends at most 30 trade requests in 10 minutes.",
            Qt.ItemDataRole.ToolTipRole)
        self.trade_pacing.setFixedWidth(260)
        self.trade_pacing.activated.connect(
            lambda _i: self.app.set_trade_pacing(str(self.trade_pacing.currentData())))
        self.mods_ticked = QCheckBox("Tick all mods when the price window opens")
        kit.font_role(self.mods_ticked, "body")
        self.mods_ticked.toggled.connect(self.app.set_price_mods_ticked)
        self.req_level_ticked = QCheckBox("Tick Required Level when the price window opens")
        kit.font_role(self.req_level_ticked, "body")
        self.req_level_ticked.toggled.connect(self.app.set_price_req_level_ticked)
        self.collapse_accounts = QCheckBox("Collapse listings by account")
        kit.font_role(self.collapse_accounts, "body")
        self.collapse_accounts.toggled.connect(self.app.set_price_collapse_accounts)
        form = _Form()
        form.add("Current league", self.league,
                 _hint("Runs are tagged with this league when they start, and price checks "
                       "search it. Runs already stored keep their league: fix them on the Runs "
                       "page: right-click them, Set league. Imported history is tagged by date "
                       "(data/leagues.json); Standard and Hardcore you pick here. After Update "
                       "trade data every league the trade site lists is offered."),
                 self.league_problem)
        form.add("Contact", self.contact,
                 _hint("Sent only to GGG (the trade site and its price data), who ask for a "
                       "way to reach whoever runs a tool. Every other site gets the project's "
                       "page instead. Nothing else about you is sent. Empty = no price requests "
                       "are made. Saved when you leave the field."),
                 self.contact_message)
        form.add("Trade pacing", self.trade_pacing, _hint(TRADE_PACING_NOTE))
        form.add("Price window", self.mods_ticked,
                 _hint("On: every mod starts ticked and you untick what doesn't matter. Off: "
                       "all mods start unticked. Pseudo totals and waystone mods always start "
                       "unticked, and so do a unique's fixed lines (the same on every copy: "
                       "its name already finds them). Applies to the next price check."))
        form.add("Required level", self.req_level_ticked,
                 _hint("On: the Required Level filter (beside Item Level) starts ticked, so a "
                       "search finds only items a character of at most that level can use (a "
                       "range set in its panel is kept for that check only). "
                       "Off by default. Applies to the next price check."))
        form.add("Listings", self.collapse_accounts,
                 _hint("On: a price check's Search asks the trade site for one listing per "
                       "seller (the site's own \"Collapse Listings by Account\"), so one "
                       "seller's many copies don't fill the list and the estimate. Applies to "
                       "the next Search."))
        s.add(form)
        s.finish()

    def _runeshape_toggled(self, on: bool) -> None:
        problem = self.app.set_runeshape_read(on)
        self.runeshape_problem.setText(problem)
        if problem:   # refused: the box shows the setting as it is
            self.runeshape_read.blockSignals(True)
            self.runeshape_read.setChecked(self.app.settings.runeshape_read)
            self.runeshape_read.blockSignals(False)

    def _runeshape_close_changed(self, seconds: int) -> None:
        low, high = RUNESHAPE_CLOSE_RANGE
        if low <= seconds <= high:   # not the "3" of a "30" being typed
            self.app.set_runeshape_close_seconds(seconds)

    def _build_pob(self) -> None:
        """Path of Building (v0.61.0, moved here from the Build page's "Comparison
        settings"): the build comparison's setup. Applies at once, like it did there."""
        s = self.sections[POB] = _Section()
        self.pob_folder = kit.LineField("Empty: the usual folder, "
                                        "%APPDATA%\\Path of Building Community (PoE2).")
        self.pob_folder.editingFinished.connect(
            lambda: self._set_pob(pob_folder=self.pob_folder.text().strip()))
        pob_browse = kit.button("Browse…")
        pob_browse.clicked.connect(self._browse_pob_folder)
        self.pob_folder_state = kit.text("", "hint", "small", wrap=True)
        self.pob_outdated = kit.text("", "warn", "small", wrap=True)
        self.builds_folder_text = kit.text("", "muted", "body", wrap=True)
        builds_button = kit.button("Change folder…")
        builds_button.clicked.connect(self._browse_builds_folder)
        self.keep_loaded = DropDown()
        for text, minutes in POB_KEEP_CHOICES:
            self.keep_loaded.addItem(text + (" (default)" if minutes == 5.0 else ""), minutes)
        self.keep_loaded.setFixedWidth(220)
        self.keep_loaded.activated.connect(
            lambda _i: self._set_pob(pob_idle_minutes=float(self.keep_loaded.currentData()),
                                     pob_keep_chosen=True))
        self.rank_mode = DropDown()
        for key, text in (("balanced", "Balanced (default)"), ("dps", "DPS"), ("ehp", "EHP")):
            self.rank_mode.addItem(text, key)
        self.rank_mode.setFixedWidth(220)
        self.rank_mode.activated.connect(
            lambda _i: self._set_pob(pob_rank_mode=self.rank_mode.currentData()))
        self.rank_hint = _hint("")
        s.add(_hint("The build comparison (Ctrl+Alt+B, Compare on trade results) "
                    "runs your own installed Path of Building for PoE2 in a separate "
                    "background process. Its folder and your build files are only read, never "
                    "changed; nothing is sent anywhere or to the game. The build, its sets and "
                    "the DPS skill are chosen on the Build page."))
        form = _Form()
        form.add("PoB folder", self.pob_folder, self.pob_folder_state, self.pob_outdated,
                 extra=pob_browse)
        form.add("Builds folder", self.builds_folder_text,
                 _hint("Listed on the Build page and in All builds…; read when that page "
                       "opens or on Refresh, never watched."), extra=builds_button)
        form.add("Keep PoB loaded for", self.keep_loaded,
                 _hint(KEEP_HINT + " Counted from the last comparison; never closed during "
                       "one. Unlimited: until this tool quits."))
        form.add("Best slot", self.rank_mode, self.rank_hint, _hint(RANK_RULE))
        s.add(form)
        s.finish()

    def refresh_pob(self) -> None:
        """The Path of Building section from the saved settings (read only: never starts
        PoB)."""
        from ...pob.engine import default_pob_folder
        from .build import _breakable, _select
        st = self.app.settings
        default = default_pob_folder()
        self.pob_folder.setText(st.pob_folder)
        self.pob_folder.setPlaceholderText(f"auto: {default}" if default else "browse")
        text, ok, outdated = self.app.pob_folder_status()
        self.pob_folder_state.setText(_breakable(text))
        kit.set_prop(self.pob_folder_state, "role", "hint" if ok else "error")
        self.pob_outdated.setText(outdated)
        self.pob_outdated.setVisible(bool(outdated))
        self.builds_folder_text.setText(_breakable(self.app.pob_builds_folder()))
        _select(self.rank_mode, st.pob_rank_mode)
        self.rank_hint.setText(RANK_HINTS.get(st.pob_rank_mode, ""))
        _select(self.keep_loaded, pob_keep_minutes(st.pob_idle_minutes))

    def _set_pob(self, **changes) -> None:
        if all(getattr(self.app.settings, key) == value for key, value in changes.items()):
            return
        self.app.set_pob(**changes)
        self.refresh_pob()

    def _browse_pob_folder(self) -> None:
        start = self.pob_folder.text() or str(self.app.settings.resolve_pob_folder() or "")
        path = QFileDialog.getExistingDirectory(self, "Path of Building (PoE2) folder", start)
        if path:
            self.pob_folder.setText(path)
            self._set_pob(pob_folder=path)

    def _browse_builds_folder(self) -> None:
        start = str(self.app.pob_builds_folder())
        path = QFileDialog.getExistingDirectory(self, "Path of Building builds folder", start)
        if path:
            self._set_pob(pob_builds_folder=path)

    def _build_tracking(self) -> None:
        s = self.sections[TRACKING] = _Section()
        self.client_txt = QLineEdit()
        browse = kit.button("Browse…")
        browse.clicked.connect(self._browse)
        # My characters: a summary and the picker (feature/char-suggestions), applied at once
        self.characters_summary = kit.text("", "", "body")
        self.manage_characters = kit.button(
            "Manage characters…", "", "My characters, the names seen in your log, hidden names "
            "and each character's league.")
        self.manage_characters.clicked.connect(self.open_characters)
        self.character_picker = None   # built on its first open
        self.idle = Spin(1, 240, 30, " min", width=110)
        form = _Form()
        form.add("Client.txt", self.client_txt,
                 _hint("The game's log. Empty = found automatically."), extra=browse)
        form.add("My characters", kit.wrap(kit.hbox(
                     self.characters_summary, kit.text("·", "muted", "body"),
                     self.manage_characters, None, spacing=10)),
                 _hint("Only these count for deaths and level-ups. Applies at once."))
        form.add("Idle timeout", self.idle,
                 _hint("A run ends after this long outside it, AFK or alt-tabbed."))
        s.add(form)

        s.part("Map timer", "Applies at once")
        self.map_timer_pauses = QCheckBox("Pause the map timer while in your hideout or a town")
        kit.font_role(self.map_timer_pauses, "body")
        self.map_timer_pauses.toggled.connect(self.app.set_map_timer_pauses)
        s.add(kit.vbox(self.map_timer_pauses, _hint(
            "On: when you leave a map through a portal (to your hideout, a town or the Well "
            "of Souls) and come back, the time away is left out of the map's time and of "
            "maps per hour; it still counts in the session. Off: the map's time runs on "
            "from its first entry until you last leave it. Applies to every run, also to "
            "the ones already stored."), spacing=4))

        s.part("When the app starts", "Used at the next start")
        self.catch_up = QCheckBox("Catch up on maps played while the app was closed")
        kit.font_role(self.catch_up, "body")
        self.catch_up.toggled.connect(self.app.set_catch_up_on_start)
        s.add(kit.vbox(self.catch_up, _hint(
            "At start, the part of Client.txt written since the app last ran (up to 7 days) "
            "is read in the background, and runs it missed are added after a backup of the "
            "database, as Runs → More → Rebuild does. A note says what was added, with Undo."),
            spacing=4))

        s.part(SYSTEM, "Applies at once")
        self.start_with_windows = QCheckBox(START_AT_LOGIN)
        kit.font_role(self.start_with_windows, "body")
        self.start_with_windows.toggled.connect(self._toggle_startup)
        self.startup_note = _hint("")
        s.add(kit.vbox(self.start_with_windows, self.startup_note, spacing=4))

        s.part("History", "Only when you click")
        self.import_button = kit.button("Import history…")
        self.import_button.clicked.connect(self.start_import)
        s.add(_hint("Adds your past runs from the whole Client.txt (the saved path above). "
                    "It opens Rebuild on the Runs page with the whole log picked: reading "
                    "only starts when you click, and nothing changes until you have seen the "
                    "preview (what would be added, corrected and kept) and press Apply, which "
                    "backs up the database first. It never deletes a run, also not one "
                    "Client.txt no longer holds, and never changes a league you set."))
        row = kit.hbox(self.import_button, spacing=10)
        row.addStretch(1)
        s.add(row)
        s.finish()

    def _build_game_data(self) -> None:
        s = self.sections[GAME_DATA] = _Section()
        everything = self.app.update_everything
        self.everything_update = _UpdateRow("Update everything", everything,
                                            self.app.update_everything.start, role="primary")
        self.trade_data_update = _UpdateRow(
            "Update trade data", self.app.trade_data_task, self.app.start_trade_data_update,
            voice_key="remembers", run=everything)
        self.names_update = _UpdateRow(
            "Update item names", self.app.names_task, self.app.start_names_update,
            run=everything)
        s.add(_hint(GAME_DATA_HINT), self.everything_update, _hint(NOT_REGEX))
        s.part("Trade data")
        s.add(_hint("Mods, item types and leagues, for price checks."), self.trade_data_update)
        s.part("Item names")
        s.add(_hint("Names of currency and other items the Currency Exchange trades, and where "
                    "to find pictures for the Build page. New items can take a few days to "
                    "appear here."), self.names_update)
        s.part("Item data")
        self.item_data_update = _UpdateRow(
            "Update item data", self.app.item_data_task, self.app.start_item_data_update,
            run=everything)
        self.item_data_state = _status()
        self.item_data_shipped = kit.button(
            "Remove the new items", "link",
            "Goes back to the items this version came with. Update item data brings the new "
            "ones again.")
        self.item_data_shipped.clicked.connect(self._use_shipped_item_data)
        self.app.item_data_task.changed.connect(self.sync_item_data)
        self.app.update_everything.changed.connect(self.sync_item_data)
        here = not screen.missing()
        for part in (self.item_data_update, self.item_data_state, self.item_data_shipped):
            part.setEnabled(here)
        s.add(_hint("The items Ritual prices can recognise. " + (
                        "Update it when a new item shows \"?\"." if here else screen.missing())),
              self.item_data_update, self.item_data_state,
              kit.BaselineRow(self.item_data_shipped, spacing=12, stretch_at=1),
              _hint("Item lists and pictures: "
                    '<a href="https://github.com/repoe-fork/repoe">RePoE-fork</a>; the pictures '
                    "belong to Grinding Gear Games. Prices of uniques: "
                    '<a href="https://poe.ninja">poe.ninja</a>.', rich=True))
        s.part("Regex data")
        self.regex_data_update = _UpdateRow(
            "Update regex data", self.app.regex_data_task, self.app.start_regex_data_update)
        self.regex_data_state = _status()
        self.app.regex_data_task.changed.connect(self.sync_regex_data)
        s.add(_hint(REGEX_DATA_HINT), self.regex_data_update, self.regex_data_state,
              _hint("Mod list: "
                    '<a href="https://github.com/repoe-fork/repoe">RePoE-fork</a>; the game\'s '
                    "texts belong to Grinding Gear Games. The files are made on this PC and stay "
                    "on it.", rich=True))
        self.sync_item_data()
        self.sync_regex_data()
        s.finish()

    def sync_regex_data(self) -> None:
        """Which regex data is used, or that there is none."""
        if self.app.regex_data_task.running:
            return
        from ... import regex_data
        from ...regex_builder import sources
        shown = regex_data.DATA.shown()
        if shown is None:
            _set_status(self.regex_data_state, "There is no regex data yet. The Regex page and "
                                               "Find upgrades need it.", False)
            return
        text = (f"In use: version {sources.version() or 'unknown'} ({sources.data_date()}), "
                + ("made on this PC." if shown.own else f"came with {APP_NAME}."))
        if regex_data.DATA.restart_needed():
            text = f"Restart {APP_NAME} to use the new regex data. {text}"
        _set_status(self.regex_data_state, text, None)

    def show_update_everything(self) -> None:
        self.sections[GAME_DATA].verticalScrollBar().setValue(0)
        self.everything_update.button.setFocus()

    def show_regex_data(self) -> None:
        """Scrolls to "Update regex data"."""
        section = self.sections[GAME_DATA]
        QTimer.singleShot(0, self, lambda: section.ensureWidgetVisible(
            self.regex_data_state, 0, 60))   # once the page is laid out
        self.regex_data_update.button.setFocus()

    def sync_item_data(self) -> None:
        """What can be recognised now, how much of it the button added, and the way back while
        there is something to take back."""
        if screen.missing():
            self.item_data_shipped.hide()
            return
        data, busy = self.app.item_data(), (self.app.item_data_task.running
                                            or self.app.update_everything.running)
        if not self.app.item_data_task.running:
            self.item_data_removed = False if data.own.exists() else self.item_data_removed
            total, new, when = data.state()
            text = f"{total:,} items ready" + (f", {new:,} new." if new else ".")
            if when is not None:
                text += f" Last updated {when.astimezone():%d %B %Y, %H:%M}."
            elif self.item_data_removed:
                text = f"New items removed. {text}"
            _set_status(self.item_data_state, data.problem or text,
                        False if data.problem else None)
        self.item_data_shipped.setVisible(data.own.exists())
        self.item_data_shipped.setEnabled(not busy)

    def _use_shipped_item_data(self) -> None:
        problem = self.app.use_shipped_item_data()
        self.item_data_removed = not problem
        self.sync_item_data()
        if problem:
            _set_status(self.item_data_state, problem, False)

    def _build_browser(self) -> None:
        """Settings → Browser extension (v0.74.0, browser/): Install / Remove the native
        messaging host for this Windows user, its state, and how to load the extension."""
        from ...browser import messages
        from ...browser.install import extension_folder
        s = self.sections[BROWSER] = _Section()
        folder = extension_folder()   # the installed app ships it too (v1.0.0.5)
        s.add(_hint("The browser extension passes the trade-site listings your own browser "
                    "loaded (you are logged in there, so searches this tool can't run, such "
                    "as Best mix, work) to this tool, which compares them with your build. "
                    "It sends no request of its own, never clicks, searches, whispers or "
                    "loads more, never reads cookies, ignores live searches and stores "
                    "nothing; it works only on www.pathofexile.com/trade2."))
        self.browser_state = _status()
        self.browser_contact = _hint("")
        self.browser_note = _Line("warn")   # 1.0.1.14: "Press Reload on the extension …"
        self.browser_install = kit.button("Install", "primary",
                                          tip="Registers the extension's helper for your "
                                              "Windows user (Chrome, Edge and Brave)")
        self.browser_install.clicked.connect(self._install_browser)
        self.browser_remove = kit.button("Remove",
                                         tip="Removes the helper's registry entries and files")
        self.browser_remove.clicked.connect(self._remove_browser)
        s.add(kit.BaselineRow(self.browser_install, self.browser_remove, spacing=12,
                              stretch_at=2), self.browser_state, self.browser_contact,
              self.browser_note)
        if not system.browser_install.missing:
            keys = "; ".join(f"HKCU\\{key}" for key in system.browser_install.BROWSERS.values())
            s.add(_hint("<b>Install</b> writes a small start file and the helper's description "
                        "into userdata/browser_host and one registry entry per browser for your "
                        f"Windows user: {keys}. Brave reads Chrome's entry. No administrator "
                        "rights. <b>Remove</b> takes all of it away again. If you move this "
                        "tool's folder, click Install again.", rich=True))
        # 1.0.1.14: the steps in Chrome, Edge or Brave, and the folder they end with
        # (1.0.1.16: Install as step 1, Brave named)
        s.part("Load it in Chrome, Edge or Brave")
        self.browser_folder = _hint(str(folder))
        self.browser_folder.setTextFormat(Qt.TextFormat.PlainText)
        self.browser_folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.browser_open_folder = kit.button(
            "Open extension folder", "",
            tip="Opens the extension's folder in Explorer (to pick it in Load unpacked, or to "
                "copy its path)")
        self.browser_open_folder.clicked.connect(lambda: self._show_folder(folder))
        self.browser_steps = [
            _hint("1. Click <b>Install</b> above (once).", rich=True),
            _hint("2. Open <b>chrome://extensions</b> in Chrome, <b>edge://extensions</b> in "
                  "Edge or <b>brave://extensions</b> in Brave (type it into the address bar).", rich=True),
            _hint("3. Turn on <b>Developer mode</b> (Chrome and Brave: the switch at the top "
                  "right; Edge: in the left column).", rich=True),
            _hint("4. Click <b>Load unpacked</b>.", rich=True),
            _hint("5. Pick this folder (it comes with this tool; every update of the tool "
                  "updates it in place):")]
        s.add(*self.browser_steps, self.browser_folder,
              kit.BaselineRow(self.browser_open_folder, spacing=12, stretch_at=1),
              _hint("After an update of this tool, press <b>Reload</b> on the extension in "
                    "chrome://extensions (edge://, brave://): the browser keeps the old one "
                    "until then. This page says so when it sees an older one.", rich=True))
        s.part("Using it")
        s.add(_hint("Pin the extension (the puzzle piece in the toolbar). Its badge: "
                    "green with the number of listings passed on, amber when this tool isn't "
                    "running, red when the helper isn't installed, “off” when switched off. "
                    "Its popup has the on/off switch."),
              _hint("In Find upgrades, click <b>Open this search on the trade site</b>. "
                    "The listings the page loads come back to the panel, marked “from "
                    "browser”, compared with your build and sorted like the others; "
                    "<b>Load more</b> on the site adds the next ones. Other trade searches "
                    "go to the Build page's <b>Browser</b> tab.", rich=True),
              _hint(f"The extension's id is {messages.EXTENSION_ID}; the helper accepts no "
                    "other caller and drops any message that isn't listing data in the "
                    "expected form. What it reads and passes on: What this tool reads → "
                    "Browser extension."))
        self.browser_contact.setTextFormat(Qt.TextFormat.PlainText)
        s.finish()

    def _install_browser(self) -> None:
        try:
            self.app.browser_install().install()
        except (OSError, ValueError) as exc:
            _set_status(self.browser_state, f"Not installed: {exc}", False)
            return
        self.refresh_browser()

    def _remove_browser(self) -> None:
        try:
            self.app.browser_install().remove()
        except OSError as exc:
            _set_status(self.browser_state, f"Couldn't remove it: {exc}", False)
            return
        self.refresh_browser()

    @staticmethod
    def _show_folder(folder) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def refresh_browser(self) -> None:
        """The helper's state and the last message from the browser (v0.74.0)."""
        import time
        state = self.app.browser_install().state()
        if state.installed:
            names = list(state.covered)
            names = (", ".join(names[:-1]) + " and " + names[-1]) if len(names) > 1 \
                else names[0]
            text, ok = f"Installed for {names}.", True
        elif state.files or state.browsers:
            text, ok = "Partly installed: click Install again.", False
        else:
            text, ok = "Not installed.", None
        if state.problem:
            text, ok = f"{text} {state.problem}", False
        _set_status(self.browser_state, text, ok)
        inbox = self.app.browser_inbox()
        if inbox.last_contact is None:
            contact = "No message from the browser since this tool started."
        else:
            at = time.strftime("%H:%M", time.localtime(inbox.last_contact))
            contact = (f"Last message from the browser at {at}; {inbox.received} listing"
                       f"{'s' if inbox.received != 1 else ''} received since this tool "
                       "started.")
        if inbox.dropped:
            contact += (f" {inbox.dropped} message{'s' if inbox.dropped != 1 else ''} "
                        "didn't fit the expected form and were dropped.")
        self.browser_contact.setText(contact)
        self.browser_remove.setEnabled(bool(state.files or state.browsers))
        self.browser_note.setText(self.app.browser_extension_note(shown=self.isVisible()))

    def _build_discord(self) -> None:
        s = self.sections[DISCORD] = _Section()
        self.discord_on = QCheckBox("Show what I'm playing in Discord")
        kit.font_role(self.discord_on, "body")
        self.discord_on.setEnabled(not system.discord.missing)
        self.discord_on.toggled.connect(lambda on: self._set_discord(discord_presence=on))
        self.discord_status = _status()
        form = _Form()
        form.add("Rich Presence", self.discord_on, _hint(DISCORD_HINT), self.discord_status)
        s.add(form)
        s.part("What your Discord friends see",
               "Area, timer and button are ticked when you first turn it on")
        self.discord_boxes: dict[str, QCheckBox] = {}
        self.discord_no_characters = _Line("warn")
        parts = _Form()
        for key, words, hint in DISCORD_PARTS:
            box = self.discord_boxes[key] = QCheckBox(words)
            kit.font_role(box, "body")
            box.toggled.connect(lambda on, k=key: self._set_discord(**{k: on}))
            extra = (self.discord_no_characters,) if key == "discord_show_character" else ()
            parts.add({"discord_show_character": "First line", "discord_show_area": "Second line",
                       "discord_show_area_level": "In a map",
                       "discord_show_map_count": "Map count",
                       "discord_show_time": "Timer", "discord_show_button": "Button"}[key],
                      box, _hint(hint), *extra)
        form.peers, parts.peers = [parts], [form]   # the two groups' boxes line up
        s.add(parts)
        s.finish()

    def _set_discord(self, **changes) -> None:
        self.app.set_discord(**changes)
        self._sync_discord()

    def _sync_discord(self) -> None:
        from ...discord_presence.ipc import CLEARED, NOT_RUNNING, SHOWN
        from ...discord_presence.presence import OFF
        settings = self.app.settings
        for box, value in ((self.discord_on, settings.discord_presence),
                           *((b, getattr(settings, k)) for k, b in self.discord_boxes.items())):
            box.blockSignals(True)
            box.setChecked(bool(value))
            box.blockSignals(False)
        for key, box in self.discord_boxes.items():
            box.setEnabled(settings.discord_presence and (
                key not in ("discord_show_area_level", "discord_show_map_count")
                or settings.discord_show_area))   # the area line's options need the area
        self.discord_no_characters.setText(
            NO_CHARACTERS if settings.discord_presence and settings.discord_show_character
            and not settings.my_characters else "")
        missing = system.discord.missing
        state = missing or self.app.discord_state()
        _set_status(self.discord_status, state,   # green shown, red a problem, else quiet
                    True if state == SHOWN
                    else None if missing or state in (OFF, CLEARED, NOT_RUNNING) else False)

    def _build_diagnostics(self) -> None:
        s = self.sections[DIAGNOSTICS] = _Section()
        self.save_samples = QCheckBox("Save search results for checking the item format")
        kit.font_role(self.save_samples, "body")
        self.save_samples.toggled.connect(self.app.set_save_trade_samples)
        form = _Form()
        form.add("Format check", self.save_samples,
                 _hint("Off normally. On: each Search saves the listings' item data, price and "
                       "listed time to samples/trade_fetch (on this PC only, never uploaded); "
                       "seller names, whisper text, stash names and price notes are removed."))
        s.add(form)

        # 1.0.0.43: kept for troubleshooting after the in-game test settled on 30 ms
        s.part("Item copy")
        self.copy_release = DropDown()
        for ms in COPY_RELEASE_CHOICES:
            self.copy_release.addItem("At once, in the same input (as up to 1.0.0.40)"
                                      if ms == 0 else f"{ms} ms after the C"
                                      + (" (default)" if ms == 30 else ""), ms)
        self.copy_release.setFixedWidth(330)
        self.copy_release.activated.connect(
            lambda _i: self.app.set_copy_release(int(self.copy_release.currentData())))
        copy_form = _Form()
        copy_form.add("Let go of Alt", self.copy_release,
                 _hint("When the item copy (the price check's and the build comparison's) lets "
                       "go of the Ctrl and Alt it pressed for you. Leave it at 30 ms: at once, "
                       "the game sometimes kept Alt held (the item's tooltip stayed up). Only "
                       "for troubleshooting. Applies at once."))
        s.add(copy_form)

        s.part("Unknown areas")
        self.unknown_list = kit.text("", "", "body", wrap=True)
        self.unknown_list.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.unknown_list.setTextFormat(Qt.TextFormat.PlainText)
        self.copy_unknown = kit.button("Copy")
        self.copy_unknown.clicked.connect(self._copy_unknown_areas)
        self.unknown_message = _hint("")
        s.add(_hint("Areas you entered that this tool can't place yet (a league area or town "
                    "after a patch), and maps you never had a run in before (new map: tracked "
                    "and counted as a map). An unknown area entered from a map stays part of "
                    "that map; from the hideout or a town it is handled like a town: the open "
                    "map pauses, nothing ends, no run starts; its time counts as Other. Only "
                    "the area's id, name and level from the game's log, when first seen and how "
                    "often; from lines logged while this tool runs. Copy the list and send it to "
                    "me to add them."),
              self.unknown_list,
              kit.BaselineRow(self.copy_unknown, self.unknown_message, spacing=12,
                              stretch_at=2))
        s.finish()

    # ---- which section is shown ----

    def refresh_characters(self) -> None:
        """The summary and an open picker after a scan, Add, Remove, Not me, Show again or a
        league pick (the app calls it)."""
        from ..character_picker import summary
        self.characters_summary.setText(summary(len(self.app.settings.my_characters)))
        if self.character_picker is not None and self.character_picker.isVisible():
            self.character_picker.refresh()

    def open_characters(self) -> None:
        """"Manage characters…" (also the Session page's "Add a character…"): the picker over
        this page."""
        from ..character_picker import CharacterPicker
        self.show_section(TRACKING)
        if self.character_picker is None:
            self.character_picker = CharacterPicker(self, self.app)
        self.character_picker.open_sheet()

    def show_section(self, name: str, remember: bool = True) -> None:
        if name not in self.sections:
            return
        self.section_buttons[name].setChecked(True)
        self.stack.setCurrentWidget(self.sections[name])
        how = next(h for n, _s, h in SECTIONS if n == name)
        self.section_title.setText(name)
        self.section_how.setText(how)
        self._update_unsaved()
        kit.refresh_layouts(self.sections[name])
        settings = self.app.settings
        if remember and settings.settings_section != name:
            settings.settings_section = name
            path = getattr(self.app, "settings_path", None)
            if path is not None:
                settings.save(path)

    def tab_name(self) -> str:
        """The open section, for the CPU report (MainWindow.state_line)."""
        return self.current_section()

    def current_section(self) -> str:
        return next(n for n, s in self.sections.items() if s is self.stack.currentWidget())

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        # the list takes what its lines need, at most a third of the page (then it cuts
        # its short lines with "…", their full text in the tooltip)
        need = max(b.sizeHint().width() for b in self.section_buttons.values())
        self.section_list.setFixedWidth(min(need, max(210, int(event.size().width() * 0.34))))

    # ---- load / save ----

    def refresh(self) -> None:
        """Show the current state of the options that apply at once. The Save fields are
        loaded from the settings unless they hold changes not saved yet: those stay."""
        if not self._loaded or not self.unsaved_sections():
            self._load_saved()
        s = self.app.settings
        detected = Settings(client_txt="").resolve_client_txt()
        self.client_txt.setPlaceholderText(f"auto: {detected}" if detected else "not found – browse")
        self.hotkey_state.setText(self.app.hotkey_description())
        self.refresh_characters()
        self.league.clear()
        current = self.app.current_league()
        if not current:   # say so instead of showing a league that isn't chosen (v0.25.0)
            self.league.addItem(NO_LEAGUE_ENTRY, None)
        for name in self.app.league_choices():
            self.league.addItem(name, name)
        self.league.setCurrentIndex(max(0, self.league.findData(current)) if current else 0)
        self._show_league_problem()
        self.contact.setText(s.trade_contact)
        self.contact_message.setText("")
        self.refresh_unknown_areas()
        self.refresh_pob()
        self.refresh_browser()
        self.sync_immediate()
        self._update_unsaved()

    def _load_saved(self) -> None:
        s = self.app.settings
        self._loaded = True
        self.client_txt.setText(s.client_txt)
        self.idle.setValue(s.idle_timeout_minutes)
        for edit, value in zip(self._key_edits().values(), self._saved_keys().values()):
            edit.setKeySequence(QKeySequence(key_field_text(value)))
        self.copy_release.setCurrentIndex(max(0, self.copy_release.findData(s.copy_release_ms)))
        self.trade_pacing.setCurrentIndex(max(0, self.trade_pacing.findData(s.trade_pacing)))
        self._warn_price_key()
        for action, pill in self.key_pills.items():
            pill.blockSignals(True)
            pill.setChecked(action not in s.hotkeys_off)
            pill.setText(pill.texts[pill.isChecked()])
            pill.blockSignals(False)
        self.message.setText("")

    def revert(self) -> None:
        """Back to the saved values of the Save fields."""
        self._load_saved()
        self._update_unsaved()

    def _saved_keys(self) -> dict[str, str]:
        s = self.app.settings
        return {"hideout": s.hotkey_hideout, "price_check": s.hotkey_price_check,
                "build_compare": s.hotkey_build_compare,
                "toggle_overlay": s.hotkey_toggle_overlay,
                "regex_picker": s.hotkey_regex_picker, "exchange": s.hotkey_exchange}

    def _warn_price_key(self) -> None:
        """A price key with Alt in it gets a warning under its hint (1.0.0.41)."""
        self.price_key_warning.setText(price_key_alt_warning(self.hotkey_text(self.price_key)))

    def _hotkeys_off(self) -> list[str]:
        """The actions whose pill shows Disabled (v0.79.15)."""
        return sorted(a for a, pill in self.key_pills.items() if not pill.isChecked())

    def unsaved_sections(self) -> list[str]:
        """The Save sections whose fields differ from the saved settings."""
        s = self.app.settings
        out = []
        portable = QKeySequence.SequenceFormat.PortableText
        if any(self.hotkey_text(edit) != QKeySequence(saved).toString(portable)
               for edit, saved in zip(self._key_edits().values(), self._saved_keys().values())
               ) or self._hotkeys_off() != sorted(s.hotkeys_off):
            out.append(HOTKEYS)
        if (self.client_txt.text().strip() != s.client_txt
                or self.idle.value() != float(s.idle_timeout_minutes)):
            out.append(TRACKING)
        return out

    def _update_unsaved(self) -> None:
        if not self._loaded:
            return
        unsaved = self.unsaved_sections()
        for name in SAVE_SECTIONS:
            self.section_buttons[name].set_note(UNSAVED if name in unsaved else "")
        if unsaved:
            self.unsaved.setText(f"{UNSAVED}: {' and '.join(unsaved)}")
            self.message.setText("")
        kit.set_prop(self.unsaved, "role", "warn" if unsaved else "help")
        if not unsaved:
            self.unsaved.setText("No changes to save" if not self.message.text() else "")
        self.unsaved.setVisible(bool(self.unsaved.text()))
        # the Save bar: in the Save sections, and wherever changes wait to be saved
        shown = bool(unsaved) or self.current_section() in SAVE_SECTIONS
        self.save_bar.setVisible(shown)
        self.save_rule.setVisible(shown)
        self.save_button.setEnabled(bool(unsaved))
        self.revert_button.setEnabled(bool(unsaved))

    def refresh_unknown_areas(self) -> None:
        text = self.app.unknown_areas.text()
        self.unknown_list.setText(text or "None so far.")
        self.copy_unknown.setEnabled(bool(text))
        self.unknown_message.setText("")

    def _copy_unknown_areas(self) -> None:
        """Copy click: one clipboard write with our window as owner; nothing is read."""
        text = self.app.unknown_areas.text()
        if not text:
            return
        if self.write is None:
            from ...hotkeys.clipboard import write_clipboard_text
            self.write = write_clipboard_text
        ok = bool(self.write(int(self.window().winId()), text))
        self.unknown_message.setText("Copied." if ok else
                                     "Couldn't copy: another program is using the clipboard. "
                                     "Click again.")

    def sync_immediate(self) -> None:
        for slider, value in ((self.overlay_opacity, self.app.settings.overlay_opacity),
                              (self.price_opacity, self.app.settings.price_window_opacity),
                              (self.picker_size, self.app.settings.picker_size)):
            slider.show_value(value)
        for box, value in ((self.overlay_visible, self.app.overlay_visible),
                           (self.catch_up, self.app.settings.catch_up_on_start),
                           (self.map_timer_pauses, self.app.settings.map_timer_pauses),
                           (self.start_with_windows, self.app.startup.enabled),
                           (self.mods_ticked, self.app.settings.price_mods_ticked),
                           (self.req_level_ticked, self.app.settings.price_req_level_ticked),
                           (self.collapse_accounts, self.app.settings.price_collapse_accounts),
                           (self.runeshape_read, self.app.settings.runeshape_read),
                           (self.ritual_read, self.app.settings.ritual_read),
                           (self.runeshape_crops, self.app.settings.runeshape_save_crops),
                           (self.save_samples, self.app.settings.save_trade_samples)):
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)
        self.runeshape_close.set_value(self.app.settings.runeshape_close_seconds)
        self.startup_note.setText(self._startup_text())
        self._sync_discord()
        if self.app.settings.runeshape_read:   # on, but English removed from Windows since
            from ...screen import ocr
            self.runeshape_problem.setText("" if ocr.english_available()
                                           else ocr.NOT_INSTALLED)
        for which, key in (("main", self.app.settings.theme_main),
                           ("ingame", self.app.settings.theme_ingame)):
            for button in self.theme_buttons[which]:
                button.setChecked(button.key == key)
        for name, box in [*self.festive_boxes.items(), ("reduce_motion", self.reduce_motion)]:
            box.blockSignals(True)
            box.setChecked(bool(getattr(self.app.settings, name)))
            box.blockSignals(False)

    def hotkey_text(self, edit: QKeySequenceEdit | None = None) -> str:
        edit = edit or self.hideout_key
        return key_field_text(edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText))

    def save(self) -> bool:
        keys = {action: self.hotkey_text(edit) for action, edit in self._key_edits().items()}
        saved = self._saved_keys()
        keys.update({a: saved[a] for a in self.app.hotkeys_not_offered() if a in saved})
        off = self._hotkeys_off()
        for action, key in keys.items():
            problem = self.app.check_hotkey(action, key, keys, enabled=action not in off)
            if problem:
                self._show_message(problem, ok=False)
                return False
        new = replace(self.app.settings, client_txt=self.client_txt.text().strip(),
                      idle_timeout_minutes=self.idle.value(),
                      hotkey_hideout=keys["hideout"], hotkey_price_check=keys["price_check"],
                      hotkey_toggle_overlay=keys["toggle_overlay"],
                      hotkey_regex_picker=keys["regex_picker"],
                      hotkey_exchange=keys["exchange"],
                      hotkey_build_compare=keys["build_compare"], hotkeys_off=off)
        self.app.apply_settings(new)
        self.hotkey_state.setText(self.app.hotkey_description())
        self._show_message("Saved.", ok=True)
        self._update_unsaved()
        return True

    def _league_picked(self, index: int) -> None:
        league = self.league.itemData(index)
        if league:   # the "no league chosen" entry is a placeholder, not a league
            self.app.set_league(league)
        self._show_league_problem()

    def _show_league_problem(self) -> None:
        problem = self.app.league_problem()
        self.league_problem.setText(problem)
        self.league_problem.setVisible(bool(problem))
        self.section_buttons[LEAGUE].set_note("Check the league" if problem else "")

    def _save_contact(self) -> None:
        if self.contact.text().strip() == self.app.settings.trade_contact:
            return
        problem = self.app.set_trade_contact(self.contact.text())
        self.contact_message.setText(problem or "Saved.")

    # ---- history import (1.0.1.38: through Rebuild's preview) ----

    def start_import(self) -> None:
        self.app.show_history_import()

    # ---- helpers ----

    def _show_message(self, text: str, ok: bool) -> None:
        _set_status(self.message, text, ok)
        self.message.setToolTip(text)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Find Client.txt", self.client_txt.text(),
                                              "Client.txt (Client.txt);;Text files (*.txt)")
        if path:
            self.client_txt.setText(path)

    def _reset_position(self) -> None:
        pos = self.app.reset_overlay_position()
        what = "square" if self.app.window.collapsed else "panel"
        self.reset_message.setText(f"The overlay {what} is back at its default place "
                                   f"(x {pos.x()}, y {pos.y()}).")

    def _toggle_startup(self, enabled: bool) -> None:
        try:
            self.app.startup.set_enabled(enabled)
        except OSError as exc:
            self._show_message(f"Couldn't change the {SYSTEM} startup entry: {exc}", ok=False)
        self.sync_immediate()

    def _startup_text(self) -> str:
        startup = self.app.startup
        if not startup.enabled:
            return f"Off. When on, {SYSTEM} starts the overlay when you log in."
        if not startup.up_to_date:
            return "On, but the entry points to an older location. Untick and tick to fix it."
        return f"On. {SYSTEM} runs: {startup.command}"


class _UpdateRow(QWidget):
    """A game data update: its button, progress bar, Cancel, and the last result. The run
    itself lives in the app (UpdateTask), so it carries on when this page is hidden."""

    def __init__(self, title: str, task, start, voice_key: str = "", role: str = "", run=None):
        """`run`: Update everything; the button waits while it runs."""
        super().__init__()
        self.task, self.start, self.run = task, start, run
        self.voice_key = voice_key
        """The voice line above its message while it runs (Breach only: ui/voice.py)."""
        self.voice = VoiceLine()
        self.button = kit.button(title, role)
        self.button.clicked.connect(self._start)
        self.progress = QProgressBar(minimum=0, maximum=1000, textVisible=False)
        self.cancel = kit.button("Cancel")
        self.cancel.clicked.connect(task.cancel)
        self.message = _status()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 2, 0, 0)
        col.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.button)
        row.addWidget(self.progress, 1)
        row.addWidget(self.cancel)
        row.addStretch()
        col.addLayout(row)
        col.addWidget(self.voice)
        col.addWidget(self.message)
        task.changed.connect(self.sync)
        if run is not None:
            run.changed.connect(self._wait)
        self.sync()

    def _wait(self) -> None:
        self.button.setEnabled(not self.task.running and not (
            self.run is not None and self.run.running))

    def _start(self) -> None:
        problem = self.start()
        if problem:
            self._message(problem, ok=False)

    def sync(self) -> None:
        running = self.task.running
        self._wait()
        self.progress.setVisible(running)
        self.cancel.setVisible(running)
        self.progress.setValue(int(self.task.fraction * 1000))
        brief = getattr(self.task, "brief", "") if self.task.ok and not running else ""
        self._message(brief or self.task.text, ok=None if running else self.task.ok)
        self.message.setToolTip(self.task.text if brief else "")
        self.voice.say(self.voice_key if running else "", themes.theme_of(self))

    def _message(self, text: str, ok: bool | None) -> None:
        _set_status(self.message, text, ok)
        self.message.setVisible(bool(text))


class _OpacitySlider(QSlider):
    """30–100 %: applied on every change (live while dragging), saved when the drag ends
    (or at once for a keyboard / click step)."""

    def __init__(self, apply, minimum: int = theme.OPACITY_MIN,
                 maximum: int = theme.OPACITY_MAX, clamp=theme.clamp_opacity):
        super().__init__(Qt.Orientation.Horizontal)
        self.apply = apply
        self.clamp = clamp
        self.setRange(minimum, maximum)
        self.setSingleStep(5)
        self.setPageStep(10)
        self.setMinimumWidth(160)
        self.setMaximumWidth(320)
        self.value_label = kit.text("", "", "figure", align=Qt.AlignmentFlag.AlignRight
                                    | Qt.AlignmentFlag.AlignVCenter)
        self.value_label.setMinimumWidth(48)
        self.valueChanged.connect(self._changed)
        self.sliderReleased.connect(lambda: self.apply(self.value(), save=True))

    def show_value(self, value: int) -> None:
        self.blockSignals(True)
        self.setValue(self.clamp(value))
        self.blockSignals(False)
        self.value_label.setText(f"{self.value()} %")

    def _changed(self, value: int) -> None:
        self.value_label.setText(f"{value} %")
        self.apply(value, save=not self.isSliderDown())


def _fixed_key(text: str) -> QLineEdit:
    """A key that can't be changed, shown like a key field."""
    field = QLineEdit(text)
    field.setReadOnly(True)
    field.setEnabled(False)   # greyed: it looks like what it is, a key that can't be changed
    field.setToolTip("Fixed: it can't be changed.")
    field.setFixedWidth(170)   # as wide as a key field
    kit.font_role(field, "body")
    return field


def key_field_text(key: str) -> str:
    """A hotkey as a key field has it, and back. On macOS Qt calls the Command key "Ctrl" and
    the Control key "Meta"; everywhere else in this tool "Ctrl" is the Control key."""
    names = system.desktop.QT_KEY_NAMES
    return "+".join(names.get(part, part) for part in key.split("+"))


def _key_edit() -> QKeySequenceEdit:
    edit = QKeySequenceEdit()
    edit.setMaximumSequenceLength(1)
    edit.setClearButtonEnabled(True)
    edit.setFixedWidth(170)
    kit.font_role(edit, "body")
    return edit
