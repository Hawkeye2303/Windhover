"""The Regex page: saved regexes for the game's search boxes (CLAUDE.md section 5 'Regex').

Entries have a name, a note (what the regex finds) and the regex text; you paste or write
them here. The length is counted live against the search box limit (data/regex.json: 250
characters, verified in game). Longer is an error, not a warning: the game rejects such a
paste completely. It can still be saved, but it is marked on its card, and the picker
(Ctrl+Alt+R) shows it greyed out and won't copy it. Add, edit, delete and reorder;
everything is stored in userdata/regex.json. Edits are kept when you switch entries.

Tabs on top (v0.33.0, layout "B2" of the new look) switch between the saved entries and the
builders. The Saved tab (v0.60.0, the maintainer's prompt of 2026-12-10) is built around the
in-game picker: the entries as cards (ui/pages/regex_saved.py), grouped by wheel page with
the picker's slot numbers, reordered by dragging or Alt+arrows; a click opens the entry in a
side panel (✕ or Esc closes it, asking first about unsaved changes); an entry a builder made
can be opened in that builder again, with its picks; a preview of the chosen wheel page
(260–620 px, v0.71.4) sits in its own column, linked to the cards by hover. Each builder (ui/pages/regex_builder.py and the tab files next to
it) is built on its first use and saves its regex as an entry here. Copy (a card's or a
builder's) calls copy_text(): one clipboard write per click (hotkeys/clipboard.py
write_clipboard_text), nothing read, nothing pasted or typed.
"""
from typing import Callable

from PySide6.QtCore import QEvent, QThread, QTimer, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ...regex_store import clean_regex, too_long_text
from .. import kit
from ..regex_picker import PER_PAGE, page_count
from .common import page_column
from .regex_builder import SIDE_MAX, SIDE_MIN, ask_duplicate
from .regex_saved import (CARD_MIN, CardGrid, CardScroll, EntryCard, WheelPreview,
                          preview_side)

VIEWS = [("saved", "Saved", "saved"), ("waystone", "Waystones", "waystone"),
         ("tablet", "Tablets", "tablet"), ("relic", "Relics", "relic"),
         ("item", "Items", "item")]
"""(key, label, icon) of the tabs; the builders are added as they are built."""
BUILDERS = {"waystone": ("regex_waystone", "WaystoneBuilder"),
            "tablet": ("regex_tablet", "TabletBuilder"),
            "relic": ("regex_relic", "RelicBuilder"),
            "item": ("regex_item", "ItemBuilder")}
"""Builder key -> (module in ui/pages, class), imported on the first click."""

AHEAD_PAUSE_MS = 250
"""The pause before each step of building the tabs ahead (1.0.0.40): the worker's start,
then each tab; never a timer faster than 250 ms (CLAUDE.md "Lightweight"); one single-shot
per step, none once all four are built."""


class PrepareJob(QThread):
    """Warms the regex builder's caches for every builder tab (1.0.0.40): the pieces kept on
    disk (regex_engine/cache.py) and the shared other text, so a tab's first open only
    reads them. Pure Python, no Qt objects touched, nothing kept here: each tab still
    loads its own catalogue when it is built. Started once, when the Regex page is first
    shown; at the lowest priority; cancel() stops it before the next kind."""

    def __init__(self):
        super().__init__()
        self.cancelled = False
        self.failed: list[str] = []

    def cancel(self) -> None:
        self.cancelled = True

    def run(self) -> None:
        from ...regex_builder import engines
        from ...regex_engine import lines
        for kind in engines.KINDS:
            if self.cancelled:
                return
            try:
                engines.module(kind).load()
                if kind == "item":
                    lines.outside_lines()   # the item tab's first regex uses it
            except Exception:   # noqa: BLE001  (the tab itself says what is wrong when opened)
                self.failed.append(kind)
FEW = 3
"""Up to this many entries, a quiet hint says where entries come from."""
GAP = 16


class RegexPage(QWidget):
    live = False

    def __init__(self, app, write: Callable[[int, str], bool] | None = None):
        """write(hwnd, text) -> ok: the clipboard write for Copy (default
        hotkeys/clipboard.py write_clipboard_text, imported on the first copy; tests pass a
        fake)."""
        super().__init__()
        self.app = app
        self.write = write
        self.current_id: str | None = None
        self.preview_page = 0
        self.wheel_room = True
        """False only while the editor leaves no room for cards and the wheel."""
        self._rebuilt: dict = {}
        """(entry id, regex) -> regex_builder.reverse.Rebuilt, worked out once per regex."""
        self._loading = False
        limit = app.regex_store().limit

        # ---- the top: title, count, Add; the wheel preview in the corner ----
        self.add_button = kit.button("Add", "primary", "A new entry: paste or write a regex.")
        self.add_button.clicked.connect(self.add)
        self.count = kit.Elided("", "muted", "small")   # never widens the row
        self.status = kit.text("", "muted", "small")
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(kit.Heading("Saved regexes"))
        title_row.addWidget(self.count, 1, Qt.AlignmentFlag.AlignBottom)
        title_row.addWidget(self.add_button)
        self.order_hint = _hint(
            "In game, Ctrl+Alt+R shows them on a wheel, 8 per page, in this order. "
            "Drag a card to move it (also to another page), or select it and press "
            "Alt+arrows.")
        self.few_hint = _hint(
            "Tip: the Waystones, Tablets, Relics and Items tabs build a regex from the mods "
            "you pick; their Save button adds it here.")
        top_left = QVBoxLayout()
        top_left.setSpacing(4)
        top_left.addLayout(title_row)
        top_left.addWidget(self.order_hint)
        top_left.addWidget(self.few_hint)
        top_left.addWidget(self.status)
        top_left.addStretch(1)
        # the wheel preview: its own column right of the cards (v0.71.4, the user's
        # report: 140 px in the header corner was unreadable), sized from the room
        self.preview = WheelPreview()
        self.preview.label_px = kit.role_font(self, "small").pixelSize() or 12
        self.preview.slot_hovered.connect(self._slot_hovered)
        self.preview_label = kit.Elided("", "help", "small")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.preview_name = kit.Elided(" ", "muted", "small")   # the hovered entry's name
        self.preview_name.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        corner = QVBoxLayout()
        corner.setSpacing(2)
        corner.setContentsMargins(0, 0, 0, 0)
        corner.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        corner.addWidget(self.preview_label)
        corner.addWidget(self.preview_name)
        corner.addStretch(1)
        self.preview_box = QWidget()
        self.preview_box.setLayout(corner)
        self.preview_box.setSizePolicy(QSizePolicy.Policy.Maximum,
                                       QSizePolicy.Policy.Preferred)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addLayout(top_left, 1)

        # ---- the cards ----
        self.grid = CardGrid()
        self.grid.page_clicked.connect(self.show_preview_page)
        self.grid.page_dropped.connect(lambda entry_id, n: self.move_entry(entry_id,
                                                                            n * PER_PAGE))
        self.cards_scroll = CardScroll(self.grid)
        self.empty = QWidget()
        empty_panel, empty_col = kit.panel(spacing=8)
        empty_col.addWidget(kit.text("No saved regexes yet", "", "figureLarge"))
        empty_col.addWidget(kit.text(
            "Build one on the Waystones, Tablets, Relics or Items tab and click Save, or "
            "click Add and paste or write your own.", "muted", "body", wrap=True))
        ec = QVBoxLayout(self.empty)
        ec.setContentsMargins(0, 0, 0, 0)
        ec.addWidget(empty_panel)
        ec.addStretch(1)
        cards_col = QVBoxLayout()
        cards_col.setSpacing(10)
        cards_col.addLayout(top)
        cards_col.addWidget(kit.divider())
        cards_col.addWidget(self.cards_scroll, 1)
        cards_col.addWidget(self.empty, 1)

        # ---- the editor (a side panel, open while an entry is chosen) ----
        self.name = kit.LineField()      # a long name: its start, the full text as tooltip
        self.name.setPlaceholderText("e.g. Waystones: pack size, no ele weakness")
        self.wheel_label = QLineEdit()
        self.wheel_label.setPlaceholderText("Optional (empty = the name)")
        self.wheel_label.setToolTip("Shown on this entry's slice of the Ctrl+Alt+R wheel "
                                    "instead of the name. The wheel's centre always shows the "
                                    "full name.")
        self.note = kit.NoteField(lines=3, min_lines=2)
        self.note.setPlaceholderText("What it finds, where to use it (stash, vendor, …)")
        # whole lines only, never a line cut through (3 to 4 lines; longer ones scroll)
        self.regex = kit.NoteField(lines=4, min_lines=3)
        self.regex.setProperty("role", "regexResult")
        kit.font_role(self.regex, "mono")
        self.regex.setPlaceholderText('Paste or write the regex, e.g. "pack siz" "!ele weak"')
        self.length = kit.text("", "muted", "figure")
        self.gauge = kit.Gauge(30)
        self.problem = kit.text("", "bad", "small", wrap=True)
        for field in (self.name, self.wheel_label):
            field.textEdited.connect(self._edited)
        for field in (self.note, self.regex):
            field.textChanged.connect(self._edited)
        self.save_button = kit.button("Save", "primary")
        # A lambda: clicked passes checked=False, which save() took as keep_selection=False
        # and saved silently, leaving "Not saved yet." on screen (fixed in v0.10.3).
        self.save_button.clicked.connect(lambda: self.save())
        self.revert_button = kit.button("Revert", "quiet")
        self.revert_button.clicked.connect(lambda: self._show_current())
        self.builder_button = kit.button("Open in builder", "",
                                         "Open the builder that made it, with its picks and "
                                         "options; its Save then updates this entry.")
        self.builder_button.clicked.connect(lambda: self.open_in_builder())
        # an entry without stored picks: why it has no "Open in builder" (v0.71.6)
        self.builder_note = kit.text("", "help", "small", wrap=True)
        self.delete_button = kit.button("Delete", "quiet")
        self.delete_button.clicked.connect(self.delete)
        self.close_button = kit.button("✕", "quiet", "Close (Esc)")
        self.close_button.setFixedWidth(34)
        self.close_button.clicked.connect(lambda: self.close_editor())
        self.message = kit.text("", "muted", "small", wrap=True)
        regex_head = QHBoxLayout()
        regex_head.setSpacing(8)
        regex_head.addWidget(kit.text("Regex", "fieldLabel", "label"), 1)
        regex_head.addWidget(self.length)
        regex_head.addWidget(self.gauge)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.save_button, 1)
        buttons.addWidget(self.revert_button, 1)
        more = QHBoxLayout()
        more.setSpacing(8)
        more.addWidget(self.builder_button)
        more.addStretch(1)
        more.addWidget(self.delete_button)
        editor_head = QHBoxLayout()
        editor_head.setSpacing(8)
        editor_head.addWidget(kit.Heading("Entry"), 1)
        editor_head.addWidget(self.close_button)
        editor_panel, col = kit.panel(spacing=6)
        col.addLayout(editor_head)
        col.addSpacing(4)
        for text, widget in (("Name", self.name), ("Wheel label", self.wheel_label),
                             ("Note", self.note)):
            col.addWidget(kit.text(text, "fieldLabel", "label"))
            col.addWidget(widget)
            col.addSpacing(4)
        col.addLayout(regex_head)
        col.addWidget(self.regex)
        col.addWidget(self.problem)
        col.addSpacing(4)
        col.addLayout(buttons)
        col.addWidget(self.message)
        col.addSpacing(4)
        col.addLayout(more)
        col.addWidget(self.builder_note)
        col.addWidget(_hint(
            f"At most {limit} characters: a longer paste is rejected completely. Clicking an "
            "entry on the in-game wheel copies its regex; paste it into the search box "
            "yourself (Ctrl+F, Ctrl+V): the tool never types or pastes into the game. Line "
            "breaks are removed when saving (a search box takes one line)."))
        holder = QWidget()
        hc = QVBoxLayout(holder)
        hc.setContentsMargins(0, 0, 0, 0)
        hc.addWidget(editor_panel)
        hc.addStretch(1)
        # the entry form scrolls in a small window instead of growing it (v0.24.1)
        self.editor = QScrollArea(widgetResizable=True)
        self.editor.setObjectName("pageScroll")
        self.editor.setFrameShape(QFrame.Shape.NoFrame)
        self.editor.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.editor.setWidget(holder)
        self.editor.setMinimumWidth(SIDE_MIN)
        self.editor.setMaximumWidth(SIDE_MAX)
        self.editor.hide()

        self.saved_view = QWidget()
        body = QHBoxLayout(self.saved_view)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)
        body.addLayout(cards_col, 1)
        body.addWidget(self.preview_box, 0)
        body.addWidget(self.editor, 0)
        self.saved_view.installEventFilter(self)
        self._esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.saved_view,
                              context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._esc.activated.connect(lambda: self.close_editor())
        self.views = kit.PageStack()
        self.views.addWidget(self.saved_view)
        self.builders: dict[str, QWidget] = {}   # built on the first click on their entry,
        # or ahead once the page was shown (1.0.0.40); kept while the app runs (v0.71.5)
        self._ahead = "idle"         # "idle", "loading" (PrepareJob), "ready"
        self._ahead_due = False      # a single-shot is pending

        # ---- the header: title and the tabs ----
        self.header = header = kit.PageHeader("Regex")
        self.tabs = kit.Tabs([text for _, text, _ in VIEWS])
        self.tabs.setToolTip("Saved: your entries (the picker's wheel). The others build a "
                             "regex from mods and options.")
        header.add_left(self.tabs)
        self.nav = self.tabs.group
        self.nav_keys = [key for key, _, _ in VIEWS]
        self.nav.idClicked.connect(lambda index: self.show_view(self.nav_keys[index]))
        page_column(self, header).addWidget(self.views, 1)
        self.app.regex_data_task.changed.connect(self._regex_data_changed)
        self.refresh()

    # ---- views ----

    def tab_name(self) -> str:
        """The open tab and a builder's layout, for the CPU report (MainWindow.state_line)."""
        shown = self.views.currentWidget()
        for key, text, _ in VIEWS:
            if key != "saved" and self.builders.get(key) is shown:
                return f"{text} ({'expanded' if shown.expanded else 'compact'})"
        return VIEWS[0][1]

    def show_view(self, key: str) -> None:
        """'saved' = the saved entries; a builder key ('waystone', ...) = that builder,
        built now if it isn't yet."""
        if key != "saved" and key not in self.builders:
            self._build(key)
        if key != "saved" and self.current_id is not None and self.dirty():
            self.save(keep_selection=False)   # edits are kept, as when switching entries
        self.nav.button(self.nav_keys.index(key)).setChecked(True)
        self.views.setCurrentWidget(self.saved_view if key == "saved" else self.builders[key])
        if key == "saved":
            self.refresh()

    def _build(self, key: str) -> None:
        import importlib
        module, cls = BUILDERS[key]
        builder = getattr(importlib.import_module(f"{__package__}.{module}"), cls)(
            self.app, copy=self.copy_text)
        builder.tab = key
        builder.saved.connect(self._builder_saved)
        builder.open_entry.connect(self.select_entry)
        self.views.addWidget(builder)
        self.builders[key] = builder

    def _regex_data_changed(self) -> None:
        """The first regex data has arrived: the tabs that found none are built again."""
        from ... import regex_data
        if self.app.regex_data_task.running or regex_data.missing():
            return
        for key in [key for key, b in self.builders.items() if b.load_error]:
            old = self.builders.pop(key)
            shown = self.views.currentWidget() is old
            if shown:
                self.show_view(key)
            self.views.removeWidget(old)
            old.deleteLater()
        self._rebuilt.clear()
        if self.isVisible():
            self._go_ahead()

    # ---- the builder tabs built ahead (1.0.0.40) ----
    # Each tab's first open took 0.5 to 1.5 s (reading and working out the engine's data,
    # then its rows). Once the page is shown: PrepareJob warms the data on a worker thread,
    # then one tab is built every AHEAD_PAUSE_MS on this thread while the page is visible,
    # in the tabs' order, without switching to it. A tab clicked first is built then, as
    # before; a hidden page builds nothing until it is shown again.

    def showEvent(self, event) -> None:   # noqa: N802
        super().showEvent(event)
        self._go_ahead()

    def _go_ahead(self) -> None:
        """The next step after a pause (the page paints first; the worker shares Python's
        lock with this thread): the worker, then one tab per pause."""
        if not getattr(self.app, "regex_ahead", True) or len(self.builders) == len(BUILDERS):
            return
        if self._ahead in ("idle", "ready") and not self._ahead_due:
            self._ahead_due = True
            QTimer.singleShot(250, self, self._step_ahead)   # AHEAD_PAUSE_MS

    def _ahead_ready(self, _job) -> None:
        self._ahead = "ready"
        self._go_ahead()

    def _step_ahead(self) -> None:
        self._ahead_due = False
        if not self.isVisible():
            return                    # shown again: showEvent goes on
        if self._ahead == "idle":
            if self.app.threads.start(PrepareJob(), self._ahead_ready,
                                      QThread.Priority.LowestPriority):
                self._ahead = "loading"
            return
        missing = [key for key in BUILDERS if key not in self.builders]
        if missing:
            self._build(missing[0])
            self._go_ahead()

    @property
    def builder(self):
        """The waystone builder, if built (kept for tests and older callers)."""
        return self.builders.get("waystone")

    def copy_text(self, text: str) -> bool:
        """A Copy click (a card's or a builder's): one clipboard write with our window as
        owner. Nothing is read; the game gets nothing (you paste it yourself)."""
        if self.write is None:
            from ...hotkeys.clipboard import write_clipboard_text
            self.write = write_clipboard_text
        return bool(self.write(int(self.window().winId()), text))

    def _builder_saved(self, entry_id: str) -> None:
        """A builder result became an entry (or updated its entry): open it here for when
        you go back."""
        self.current_id = entry_id
        self._fill(entry_id)

    def open_in_builder(self) -> bool:
        """The open entry's builder, with the picks and options it was saved with; its
        Save then updates this entry (until Reset). False for an entry without them."""
        entry = self.store.get(self.current_id) if self.current_id else None
        if entry is None or entry.builder_tab not in BUILDERS:
            return False
        if self.dirty():
            self.save(keep_selection=False)
            entry = self.store.get(entry.id)
        self.show_view(entry.builder_tab)
        builder = self.builders[entry.builder_tab]
        if builder.load_error:   # it says why
            return False
        texts = entry.builder.get("texts")
        builder.restore(entry.builder.get("state", {}), entry.name, entry.note, texts)
        builder.link_entry(entry.id)
        builder.check_picks(entry.regex, isinstance(texts, list))
        return True

    # ---- state ----

    @property
    def store(self):
        return self.app.regex_store()

    @property
    def cards(self) -> dict[str, EntryCard]:
        return self.grid.cards

    def refresh(self) -> None:
        """Rebuild the cards from the store (keeps the open entry)."""
        self._fill(self.current_id)

    def _make_card(self, entry, slot: int) -> EntryCard:
        card = EntryCard(entry, slot, self.store.limit)
        if entry.label:
            card.name.setToolTip(f"{entry.name}\nWheel label: {entry.label}")
        card.clicked.connect(self.open_entry)
        card.hovered.connect(self._card_hovered)
        card.copy_clicked.connect(self.copy_entry)
        card.dropped.connect(self._dropped)
        card.moved.connect(self._moved)
        card.set_chosen(entry.id == self.current_id)
        return card

    def _fill(self, open_id: str | None) -> None:
        store = self.store
        entries = store.entries
        ids = [e.id for e in entries]
        if open_id not in ids:
            open_id = None
        self.current_id = open_id
        self.grid.fill(entries, self._make_card)
        has = bool(entries)
        self.cards_scroll.setVisible(has)
        self.empty.setVisible(not has)
        self.preview_box.setVisible(has and self.wheel_room)
        self.order_hint.setVisible(has)
        self.few_hint.setVisible(0 < len(entries) <= FEW)
        pages = page_count(len(entries)) if entries else 0
        self.count.setText("" if not has else
                           f"{len(entries)} {'entry' if len(entries) == 1 else 'entries'} · "
                           f"{pages} wheel page{'s' if pages != 1 else ''}")
        if open_id is not None:
            self.preview_page = ids.index(open_id) // PER_PAGE
        self.show_preview_page(self.preview_page)
        self.editor.setVisible(open_id is not None)
        self._place_wheel()
        self._show_current()
        if store.load_error:
            self._message(store.load_error + " It is kept as regex.unreadable.json on the "
                          "next save.", ok=False)
            self.editor.setVisible(True)
            self._place_wheel()

    def eventFilter(self, obj, event) -> bool:   # noqa: N802
        if obj is self.saved_view and event.type() == QEvent.Type.Resize:
            self._place_wheel()
        return super().eventFilter(obj, event)

    def _place_wheel(self) -> None:
        """The preview's side from the room the Saved tab has (v0.71.4): its width beside
        the editor when that is open, its height below the two lines under the wheel.
        Worked out from the tab's size only (never from a size the wheel produced)."""
        view = self.saved_view
        width = view.width() - GAP
        if not self.editor.isHidden():
            width -= max(SIDE_MIN, min(SIDE_MAX, self.editor.sizeHint().width())) + GAP
        below = (self.preview_label.sizeHint().height()
                 + self.preview_name.sizeHint().height() + 6)
        side = preview_side(width, view.height() - below)
        self.preview.set_side(side)
        # only at the smallest windows with the editor open (Gold at 1024 x 640) is there
        # no room for one column of cards beside it: then the wheel steps aside until the
        # editor closes
        self.wheel_room = width - side - GAP >= CARD_MIN
        self.preview_box.setVisible(bool(self.store.entries) and self.wheel_room)

    def _card_hovered(self, entry_id: str) -> None:
        """A hovered card lifts its slot on the preview (its page shown while hovered)."""
        entries = self.store.entries
        ids = [e.id for e in entries]
        if entry_id in ids:
            page = ids.index(entry_id) // PER_PAGE
            self.preview.show_page(entries, self.store.limit, page,
                                   self.app.settings.theme_ingame)
            self.preview.highlight(entry_id)
            self.preview_name.setText(entries[ids.index(entry_id)].name)
        else:
            self.preview.highlight(None)
            self.preview.show_page(entries, self.store.limit, self.preview_page,
                                   self.app.settings.theme_ingame)
            self.preview_name.setText(" ")

    def _slot_hovered(self, entry_id: str) -> None:
        """A hovered slot on the preview marks its card (scrolled into view)."""
        for key, card in self.cards.items():
            card.set_linked(key == entry_id)
        entry = self.store.get(entry_id) if entry_id else None
        self.preview_name.setText(entry.name if entry is not None else " ")
        card = self.cards.get(entry_id)
        if card is not None:
            self.cards_scroll.ensureWidgetVisible(card, 0, 12)

    def show_preview_page(self, page: int) -> None:
        entries = self.store.entries
        pages = page_count(len(entries)) if entries else 1
        self.preview_page = max(0, min(page, pages - 1))
        self.preview.show_page(entries, self.store.limit, self.preview_page,
                               self.app.settings.theme_ingame)
        self.preview_label.setText(f"Wheel page {self.preview_page + 1} of {pages}"
                                   if entries else "")
        self.grid.choose_page(self.preview_page)

    def open_entry(self, entry_id: str) -> None:
        """A card's click: open it in the side panel (edits to the open one are kept)."""
        if entry_id == self.current_id and self.editor.isVisible():
            return
        if self.current_id is not None and self.dirty():
            self.save(keep_selection=False)   # edits are kept when switching entries
        self.current_id = entry_id
        for key, card in self.cards.items():
            card.set_chosen(key == entry_id)
        ids = [e.id for e in self.store.entries]
        if entry_id in ids:
            self.show_preview_page(ids.index(entry_id) // PER_PAGE)
        self.editor.show()
        self._place_wheel()
        self._show_current()

    def close_editor(self) -> bool:
        """✕ or Esc: close the side panel; unsaved changes are saved, dropped or kept open
        as you answer. False when it stays open."""
        if self.current_id is None and not self.editor.isVisible():
            return True
        if self.dirty():
            answer = self.ask_unsaved()
            if answer == "cancel":
                return False
            if answer == "save" and not self.save():
                return False
        closing = self.current_id
        self.current_id = None
        self.editor.hide()
        self._place_wheel()
        for card in self.cards.values():
            card.set_chosen(False)
        card = self.cards.get(closing)
        if card is not None:
            card.setFocus()
        return True

    def ask_unsaved(self) -> str:
        """The open entry has unsaved changes: "save", "discard" or "cancel" (tests replace
        this)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Unsaved changes")
        box.setText("This entry has changes that aren't saved.")
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(save)
        box.exec()
        clicked = box.clickedButton()
        return "save" if clicked is save else "discard" if clicked is discard else "cancel"

    def _show_current(self) -> None:
        entry = self.store.get(self.current_id) if self.current_id else None
        self._loading = True
        self.name.setText(entry.name if entry else "")
        self.wheel_label.setText(entry.label if entry else "")
        self.note.setPlainText(entry.note if entry else "")
        self.regex.setPlainText(entry.regex if entry else "")
        self._loading = False
        why = self._work_out_picks(entry)
        self.builder_note.setText(why)
        self.builder_note.setVisible(bool(why))
        entry = self.store.get(self.current_id) if self.current_id else None
        self.builder_button.setVisible(bool(entry and entry.builder_tab in BUILDERS))
        if entry and entry.builder_tab in BUILDERS:
            self.builder_button.setText(
                f"Open in {dict((k, t) for k, t, _ in VIEWS)[entry.builder_tab]} builder")
        self.delete_button.setEnabled(entry is not None)
        self._update_length()
        self._update_buttons()
        self._message("", ok=None)

    def _work_out_picks(self, entry) -> str:
        """An entry without stored picks (saved before v0.60.0, or written by hand): its
        picks worked out from its regex with our engine (regex_builder/reverse.py). Stored,
        and "Open in builder" offered, only when the engine writes the saved regex again
        from them; else returns why not (never a guess). "" when nothing is to say."""
        if entry is None or entry.builder_tab in BUILDERS or not entry.regex:
            return ""
        key = (entry.id, entry.regex)
        if key not in self._rebuilt:
            from ...regex_builder import reverse
            loaded = {tab: b.data for tab, b in self.builders.items()
                      if tab in reverse.TABS and hasattr(b, "data")}
            try:
                self._rebuilt[key] = reverse.rebuild(entry.regex, entry.kind, loaded)
            except Exception as exc:   # noqa: BLE001  (a data problem: said, never guessed)
                self._rebuilt[key] = reverse.Rebuilt(reason=f"It couldn't be read ({exc}).")
        found = self._rebuilt[key]
        if found.state is not None and found.tab in BUILDERS:
            self.store.set_builder(entry.id, {"tab": found.tab, "state": found.state})
            return ""
        return "No “Open in builder”: " + found.reason

    def dirty(self) -> bool:
        entry = self.store.get(self.current_id) if self.current_id else None
        if entry is None:
            return False
        return ((self.name.text().strip() or "Untitled") != entry.name
                or self.wheel_label.text().strip() != entry.label
                or self.note.toPlainText().strip() != entry.note
                or clean_regex(self.regex.toPlainText()) != entry.regex)

    def _edited(self, *_):
        if self._loading:
            return
        self._update_length()
        dirty = self._update_buttons()
        self._message("Not saved yet." if dirty else "", ok=None)

    def _update_buttons(self) -> bool:
        """Save and Revert only do something with unsaved changes. Returns dirty()."""
        dirty = self.dirty()
        self.save_button.setEnabled(dirty)
        self.revert_button.setEnabled(dirty)
        return dirty

    def _update_length(self) -> None:
        limit = self.store.limit
        text = clean_regex(self.regex.toPlainText())
        over = len(text) > limit
        self.length.setText(f"{len(text)} / {limit} characters")
        kit.set_prop(self.length, "role", "error" if over else "muted")
        self.gauge.set_value(len(text), limit)
        self.problem.setText(too_long_text(len(text), limit) + " You can save it, but the "
                             "picker shows it greyed out and won't copy it until it's shorter."
                             if over else "")
        self.problem.setVisible(over)

    # ---- actions ----

    def save(self, keep_selection: bool = True) -> bool:
        if self.current_id is None:
            return False
        if keep_selection:   # an explicit Save click (not the silent save when switching)
            twin = self.store.find_duplicate(self.regex.toPlainText(), self.current_id)
            if twin is not None:
                answer = self.ask_duplicate(twin)
                if answer == "open":
                    # not saved over this entry's own regex when the other one opens
                    self.regex.setPlainText(self.store.get(self.current_id).regex)
                    self.select_entry(twin.id)
                    return False
                if answer != "save":
                    return False
        entry = self.store.update(self.current_id, name=self.name.text(),
                                  note=self.note.toPlainText(), regex=self.regex.toPlainText(),
                                  label=self.wheel_label.text())
        if keep_selection:
            self._fill(entry.id)
            over = entry.length > self.store.limit
            self._message("Saved, but too long to use in the game." if over else "Saved.",
                          ok=not over)
        else:
            self._refresh_card(entry)
        return True

    def _refresh_card(self, entry) -> None:
        """One card again after a silent save (its place and slot unchanged)."""
        old = self.cards.get(entry.id)
        if old is None:
            return
        card = self._make_card(entry, int(old.slot.text()))
        old.parentWidget().layout().replaceWidget(old, card)
        old.hide()
        old.deleteLater()
        self.cards[entry.id] = card

    def ask_duplicate(self, existing) -> str:
        """Another entry has exactly this regex: "open" it, "save" anyway or "cancel"
        (tests replace this)."""
        return ask_duplicate(self, existing)

    def select_entry(self, entry_id: str) -> None:
        """Show the saved entries with this one open (edits here are kept first)."""
        if self.current_id is not None and self.dirty():
            self.save(keep_selection=False)
        self.current_id = entry_id
        self.show_view("saved")

    def add(self) -> None:
        if self.current_id is not None and self.dirty():
            self.save(keep_selection=False)
        entry = self.store.add()
        self._fill(entry.id)
        card = self.cards.get(entry.id)
        if card is not None:
            self.cards_scroll.ensureWidgetVisible(card)
        self.name.setFocus()
        self.name.selectAll()

    def delete(self) -> None:
        entry = self.store.get(self.current_id) if self.current_id else None
        if entry is None:
            return
        if not self.confirm(f"Delete “{entry.name}”? This can't be undone."):
            return
        self.store.delete(entry.id)
        self.current_id = None
        self._fill(None)

    def confirm(self, text: str) -> bool:
        """Asks before deleting (tests replace this)."""
        answer = QMessageBox.question(self, "Delete regex", text,
                                      QMessageBox.StandardButton.Yes
                                      | QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Cancel)
        return answer == QMessageBox.StandardButton.Yes

    def copy_entry(self, entry_id: str) -> bool:
        """A card's Copy: its saved regex, one clipboard write."""
        entry = self.store.get(entry_id)
        if entry is None or not entry.usable(self.store.limit):
            return False
        ok = self.copy_text(entry.regex)
        self.status.setText(f"Copied “{entry.name}”. Paste it into the game's search box."
                            if ok else "Couldn't copy: another program is using the "
                            "clipboard. Click again.")
        kit.set_prop(self.status, "role", "muted" if ok else "error")
        return ok

    def move_entry(self, entry_id: str, index: int) -> bool:
        """Put an entry at this place in the picker's order (8 per wheel page)."""
        if self.current_id is not None and self.dirty():
            self.save(keep_selection=False)
        if not self.store.move_to(entry_id, index):
            return False
        self._fill(self.current_id)
        card = self.cards.get(entry_id)
        if card is not None:
            card.setFocus()
            self.cards_scroll.ensureWidgetVisible(card)
        ids = [e.id for e in self.store.entries]
        self.show_preview_page(ids.index(entry_id) // PER_PAGE)
        return True

    def _dropped(self, dragged: str, target: str, after: bool) -> None:
        ids = [e.id for e in self.store.entries]
        if dragged not in ids or target not in ids:
            return
        old, at = ids.index(dragged), ids.index(target)
        index = at + (1 if after else 0)
        if old < index:
            index -= 1          # the dragged card leaves its place first
        self.move_entry(dragged, index)

    def _moved(self, entry_id: str, step: int) -> None:
        """Alt+Left/Right: one place; Alt+Up/Down: one row of the grid."""
        ids = [e.id for e in self.store.entries]
        if entry_id not in ids:
            return
        if abs(step) >= 100:
            step = self.grid.columns * (1 if step > 0 else -1)
        index = ids.index(entry_id) + step
        if 0 <= index < len(ids):
            self.move_entry(entry_id, index)

    def move(self, step: int) -> None:
        """The open entry one place earlier or later (kept for older callers)."""
        if self.current_id is None:
            return
        ids = [e.id for e in self.store.entries]
        self.move_entry(self.current_id, ids.index(self.current_id) + step)

    # ---- helpers ----

    def _message(self, text: str, ok: bool | None) -> None:
        kit.set_prop(self.message, "role", {True: "ok", False: "error", None: "muted"}[ok])
        self.message.setText(text)


def _hint(text: str) -> QLabel:
    return kit.text(text, "help", "small", wrap=True)
