"""The character picker (feature/char-suggestions, docs/discord-presence.md "The character
picker"): Settings → Tracking → "Manage characters…" and the Session page's "Playing as" →
"Add a character…" open it, a sheet over the Settings page in the main window's theme.

Three sections: **My characters** (grouped by league, the current league first), **Seen in
your log** (the names with level-ups that aren't in My characters, the likeliest yours
first) and **Hidden names**. Each row: a "mine" tick, the name, "Level 68 Smith of Kitava",
when it was last seen, and the chain line ("levelled here from
2 to 68, every level · levelled in 9 sessions"). Only My characters' rows have the league
(an editable drop-down: the user's pick always wins and is kept; else the guess from when it
was first seen; 1.0.6.9, the user's request: none on Seen rows or hidden names, whose league
doesn't matter until they are added). My characters' rows have **Remove** (back
to Seen), Seen rows **Add** and **Not me**, hidden names **Show again**. **Add manually** adds
a name the log hasn't shown yet; the start's scan then reads the whole log once for it
("reading your log…"). Everything applies at once; nothing is added without a click. Built
from `OverlayApp.character_view` (settings and the stored scan; no read of the log).
"""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from . import kit
from .widgets import DropDown

TITLE = "Manage characters"
INTRO = ("Only My characters count for deaths, level-ups and \"Playing as\". Names with "
         "level-ups in your game log that aren't yours yet are under Seen in your log, the "
         "likeliest yours first: a character you levelled from level 1 has a line for nearly "
         "every level, someone in your party only for the levels they gained in your area. "
         "Nothing is added without your click.")
MINE = "My characters"
SEEN = "Seen in your log"
HIDDEN = "Hidden names"
NO_MINE = "None yet: tick one below, or add one by hand."
NO_SEEN = "No other names with level-ups in your log."
READING = "reading your log…"
LIKELY = "likely yours"
LIKELY_TIP = ("Its level-ups start at level 2 or 3 and cover at least 90% of the levels up "
              "to its highest. A friend who always levels with you can look like this too.")
CURRENT = "current league"
PICKED_TIP = "Your pick: kept, whatever the log suggests."
GUESS_TIP = ("A guess from when it was first seen in your log (the log never names the "
             "league). Pick or type another: your choice is kept.")
MINE_TIP = "Ticked: one of My characters. Applies at once."
ADD_TIP = "Adds this name to My characters (saved at once)."
NOT_ME_TIP = ("Hides this name for good and deletes what the app noted about it. Hidden "
              "names can show it again.")
REMOVE_TIP = "Takes it out of My characters, back into Seen in your log."
SHOW_AGAIN = "Show again"
SHOW_AGAIN_TIP = ("Shows this name again. The app reads your whole log once more, for this "
                  "name only, in the background.")
MANUAL_HINT = "A name the log hasn't shown yet, as the game writes it"
MANUAL_TIP = ("Adds the name to My characters; the app then reads your log once for it in "
              "the background.")
LEAGUE_WIDTH = 240


def sessions_text(n: int) -> str:
    return f"levelled in {n} session{'s' if n != 1 else ''}"


def detail(row) -> str:
    """The row's second line: the chain, the sessions, the last time seen."""
    if row.reading:
        return READING
    parts = [row.chain or "not in your log yet"]
    if row.sessions:
        parts.append(sessions_text(row.sessions))
    if row.last_seen is not None:
        parts.append(f"last seen {row.last_seen.day} {row.last_seen:%b %Y}")
    return " · ".join(parts)


def summary(count: int) -> str:
    """Settings → Tracking's line beside "Manage characters…"."""
    if count == 0:
        return "No characters yet"
    return f"{count} character{'s' if count != 1 else ''}"


class CharacterPicker(kit.Sheet):
    WIDTH = 1000

    def __init__(self, page: QWidget, app):
        super().__init__(page, TITLE)
        self.app = app
        self.intro = kit.text(INTRO, "help", "small", wrap=True)
        self.manual = QLineEdit()
        self.manual.setPlaceholderText(MANUAL_HINT)
        self.manual.setToolTip(MANUAL_TIP)
        self.manual.returnPressed.connect(self._add_manually)
        self.manual_add = kit.button("Add manually", "", MANUAL_TIP)
        self.manual_add.clicked.connect(self._add_manually)
        self.manual_note = kit.text("", "bad", "small", wrap=True)
        self.manual_note.hide()
        self.rows = QVBoxLayout()
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(10)
        self.column.addWidget(self.intro)
        self.column.addLayout(kit.hbox(self.manual, self.manual_add, spacing=10))
        self.column.addWidget(self.manual_note)
        self.column.addLayout(self.rows)
        self.column.addStretch(1)
        # for tests and pictures: casefolded name → its widgets
        self.ticks: dict[str, QCheckBox] = {}
        self.leagues: dict[str, DropDown] = {}
        self.adds: dict[str, object] = {}
        self.not_mes: dict[str, object] = {}
        self.removes: dict[str, object] = {}
        self.show_agains: dict[str, object] = {}
        self._actions: list[QWidget] = []   # each row's buttons, one width for all
        self._shown = None

    def open_sheet(self) -> None:
        self.refresh()
        super().open_sheet()

    def refresh(self) -> None:
        """Rebuilt only when what it shows changed (never while a league is being typed)."""
        view = self.app.character_view()
        if view == self._shown or any(d.lineEdit() is not None and d.lineEdit().hasFocus()
                                      for d in self.leagues.values()):
            return
        self._shown = view
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()   # gone at once, not at the next event pass
                item.widget().deleteLater()
        for d in (self.ticks, self.leagues, self.adds, self.not_mes, self.removes,
                  self.show_agains):
            d.clear()
        self._actions = []
        self._heading(MINE, f"{view.count}" if view.count else "")
        if not view.groups:
            self.rows.addWidget(kit.text(NO_MINE, "muted", "small"))
        for league, rows in view.groups:
            note = CURRENT if league == view.current else ""
            self.rows.addWidget(kit.BaselineRow(
                kit.text(league, "accent", "label"), kit.text(note, "help", "small"),
                spacing=10, stretch_at=2))
            for row in rows:
                self.rows.addWidget(self._row(row, view.leagues))
        self._heading(SEEN, "")
        if not view.seen:
            self.rows.addWidget(kit.text(NO_SEEN, "muted", "small"))
        for row in view.seen:
            self.rows.addWidget(self._row(row, view.leagues))
        if view.hidden:
            self._heading(HIDDEN, "")
            for name, reading in view.hidden:
                self.rows.addWidget(self._hidden(name, reading))
        # the buttons' column as wide as its widest, so every league drop-down lines up
        width = max((w.sizeHint().width() for w in self._actions), default=0)
        for w in self._actions:
            w.setFixedWidth(width)
        for i in range(self.rows.count()):   # shown now, not at the next event pass
            widget = self.rows.itemAt(i).widget()
            if widget is not None:
                widget.show()
        if self.isVisible():
            self._place()

    def _heading(self, title: str, note: str) -> None:
        self.rows.addSpacing(6)
        self.rows.addWidget(kit.divider())
        items = [kit.text(title, "", "strong")] + ([kit.text(note, "muted", "small")]
                                                   if note else [])
        self.rows.addWidget(kit.BaselineRow(*items, spacing=10, stretch_at=len(items)))

    def _row(self, row, choices) -> QWidget:
        key = row.name.casefold()
        tick = QCheckBox()
        tick.setChecked(row.mine)
        tick.setToolTip(MINE_TIP)
        tick.toggled.connect(lambda on, n=row.name: self._tick(n, on))
        self.ticks[key] = tick
        title = [kit.text(row.name, "", "strong")]
        if row.headline:
            title.append(kit.text(row.headline, "", "body"))
        if row.likely and not row.mine:
            title.append(kit.text(LIKELY, "good", "small", tip=LIKELY_TIP))
        words = QVBoxLayout()
        words.setContentsMargins(0, 0, 0, 0)
        words.setSpacing(2)
        words.addWidget(kit.BaselineRow(*title, spacing=10, stretch_at=len(title)))
        words.addWidget(kit.text(detail(row), "muted", "small", wrap=True))
        league = how = None
        if row.mine:   # the league only for My characters (1.0.6.9)
            league = DropDown()
            league.setEditable(True)
            league.addItems(list(choices))
            league.setCurrentText(row.league)
            league.setFixedWidth(LEAGUE_WIDTH)
            league.setToolTip(PICKED_TIP if row.picked else GUESS_TIP)
            league.lineEdit().setPlaceholderText("League unknown")
            league.activated.connect(lambda _i, n=row.name, d=league: self._league(n, d))
            league.lineEdit().editingFinished.connect(
                lambda n=row.name, d=league: self._league(n, d))
            self.leagues[key] = league
            how = kit.text("" if row.picked else "guess", "help", "small", tip=GUESS_TIP)
            how.setFixedWidth(44)
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(tick)
        layout.addLayout(words, 1)
        if league is not None:
            layout.addWidget(league)
            layout.addWidget(how)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(10)
        buttons.addStretch(1)
        if row.mine:
            remove = kit.button("Remove", "quiet", REMOVE_TIP)
            remove.clicked.connect(lambda _=False, n=row.name: self.app.remove_character(n))
            self.removes[key] = remove
            buttons.addWidget(remove)
        elif not row.reading:
            add = kit.button("Add", "primary" if row.likely else "", ADD_TIP)
            add.clicked.connect(lambda _=False, n=row.name: self.app.add_character(n))
            not_me = kit.button("Not me", "quiet", NOT_ME_TIP)
            not_me.clicked.connect(lambda _=False, n=row.name: self.app.hide_character(n))
            self.adds[key], self.not_mes[key] = add, not_me
            buttons.addWidget(add)
            buttons.addWidget(not_me)
        actions = kit.wrap(buttons)
        self._actions.append(actions)
        layout.addWidget(actions)
        return kit.wrap(layout)

    def _hidden(self, name: str, reading: bool) -> QWidget:
        if reading:
            return kit.BaselineRow(kit.text(name, "", "strong"),
                                   kit.text(READING, "muted", "small"), spacing=10, stretch_at=2)
        again = kit.button(SHOW_AGAIN, "link", SHOW_AGAIN_TIP)
        again.clicked.connect(lambda _=False, n=name: self.app.show_character_again(n))
        self.show_agains[name.casefold()] = again
        return kit.BaselineRow(kit.text(name, "muted", "body"), again, spacing=10, stretch_at=2)

    def _tick(self, name: str, on: bool) -> None:
        if on:
            self.app.add_character(name)
        else:
            self.app.remove_character(name)

    def _league(self, name: str, box: DropDown) -> None:
        text = box.currentText().strip()
        shown = self._shown
        row = next((r for _l, rows in (shown.groups if shown else ()) for r in rows
                    if r.name == name), None) or next(
            (r for r in (shown.seen if shown else ()) if r.name == name), None)
        if row is not None and text == row.league:
            return   # unchanged (focus left the field): a guess stays a guess
        box.lineEdit().clearFocus()
        self.app.set_character_league(name, text)

    def _add_manually(self) -> None:
        problem = self.app.add_character(self.manual.text())
        self.manual_note.setText(problem)
        self.manual_note.setVisible(bool(problem))
        if not problem:
            self.manual.clear()
