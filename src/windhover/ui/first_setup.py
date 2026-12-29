"""The first-start setup (v0.79.20, the first-install test; replaces the first-start notice of
v0.74.0): nine steps in one window, each skippable, and the whole setup too.

  a. Welcome: what this tool is, and the rules in two sentences.
  b. Game data: "Update everything" with progress; nothing is downloaded without that click
     (Settings → Game data's own button, ui/update_everything.py). Without regex data (the
     Flatpak, a source copy) also "Update regex data" (1.0.20.8); the installer brings it.
  b2. Prices in Ritual and Runeshape (1.0.16.26): the two screen settings, on in a new install,
     and what they do, in plain words.
  c. League: picked from the list the download brought (before it: the leagues the app
     knows).
  d. Character names: suggested from Client.txt's level-up lines (kept in memory only: they
     may include other players), or typed; only the ticked and typed ones are stored.
  e. Path of Building: found or not, with "Choose folder"; optional.
  f. Your tools: every hotkey with its key, one line on what it does and its Enabled /
     Disabled pill (Settings → Hotkeys, v0.79.15).
  g. Done.

Shown once per userdata folder at the start (Settings.first_notice_shown, set when the window
closes in any way), and again from Settings → Appearance "Run the setup again". Never modal,
never takes anything from the game. Works with no userdata and no Client.txt yet.

The buttons (v0.79.23, the maintainer's retest: "Skip setup" beside "Skip this step" confused):
bottom left a quiet link "Set up later" (closes it; Settings → Appearance → "Run the setup
again" brings it back); bottom right "Back" and one main button that reads "Skip" until the
step is done (`_step_done`: goes on and changes nothing), "Next" once it is (applies the step
and goes on) and "Finish" on the last step. No other skip button.

Layout (the v0.44.2 rule): each step's content is in its own scroll area, the window never
reports a height-for-width (wrapped text can't grow it) and nothing is sized from what a
layout produced; the window keeps the size it was given.
"""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QProgressBar, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, screen
from ..system import game_windows
from . import kit, theme, themes
from .live_resize import LiveResize
from .styles import main_qss
from .hotkey_lines import TOOL_LINES
from .pages.reads import TRADE_SITE_NOTE
from .widgets import DropDown, restore

STEPS = ("Welcome", "Game data", "Ritual and Runeshape", "League", "The game's log",
         "Character names", "Path of Building", "Your tools", "Done")
WELCOME, GAME_DATA, SCREEN, LEAGUE, CLIENT_TXT, CHARACTERS, POB, TOOLS, DONE = range(len(STEPS))
"""The game's log (Client.txt) step: 1.0.0.1, a player's log wasn't found."""
SIZE = (760, 580)
MIN_SIZE = (660, 480)
"""Gold's footer needs 614 px (v0.79.20)."""
READS_PAGE = "What this tool reads"

WHAT = ("{app} runs beside Path of Exile 2: it tracks your maps and sessions from the game's "
        "log, checks prices on the trade site, compares items with your Path of Building "
        "build, keeps search regexes for the game's search boxes and shows currency "
        "exchange rates.").format(app=APP_NAME)
PICTURE_RULE = ("takes one picture of "
                "the game window on a press of the price key with no item under the mouse (the "
                "step after next turns that off), ")
RULES = ("{app} never reads the game's memory or its network traffic. It reads the game's log "
         "file, reads the clipboard only right after your own key press, {picture}"
         "contacts websites when you "
         "ask it to and looks for a new version on GitHub by itself (About turns that off); "
         "the page "
         "“What this tool reads” lists every file, key and website.").format(
             app=APP_NAME, picture="" if screen.missing() else PICTURE_RULE)
DOWNLOAD = "Update everything"
DOWNLOAD_LINE = "About {minutes} minutes. Later: Settings → Game data."
MINUTES, MINUTES_WITHOUT_NAMES = 4, 6
"""Worked out from the requests' pace (1.0.20.8): five lists, up to 28 exchange hours and the names,
which are all looked up when the app came without any. Another update soon after is quicker."""
REGEX_LINE = ("The Regex page's builders and Find upgrades need this too. It takes about 10 minutes "
              "and goes on in the background after the setup is closed.")
REGEX_HOSTS = ("About 17 MB from repoe-fork.github.io, with this tool's name and the project's page "
               "as the contact. The regexes are then built on this PC.")
DOWNLOAD_HOSTS = ("From www.pathofexile.com (the trade site's public lists), web.poecdn.com "
                  "(GGG's recent exchange hours), www.poe2wiki.net and repoe-fork.github.io "
                  "(names, and pictures of new items). Each request names this tool and a "
                  "contact: the one in Settings for GGG, the project's page for the others. "
                  "What this tool reads lists every host.")
"""Step 2's one grey line and its tooltip (v0.79.24, the maintainer's retest)."""
SCREEN_HOW = ("When you press the price key with no item under the mouse, {app} takes one picture "
              "of the game window. It stays in memory and is never sent anywhere.").format(
                  app=APP_NAME)
"""The same words in the setup and in the note to players from before (ui/screen_note.py)."""
WAITING = "Waiting for the trade data…"
READY_TITLE = f"{APP_NAME} is ready"
READY_TEXT = "Click here to set it up."
"""1.0.0.1: the Windows notification at the first start when PoE2 is in front."""
LATER = "Set up later"
LATER_TIP = "Closes the setup; Settings → Appearance → “Run the setup again” brings it back."
SKIP, NEXT, FINISH = "Skip", "Next", "Finish"
"""The main button: Skip until the step is done, Next once it is, Finish on the last."""


def show(app, force: bool = False):
    """The setup window at the start (once per userdata folder), or again on `force`
    (Settings). Returns the window (kept by the app), or None.

    1.0.0.1 (a first-time user: started while in the game, the setup never showed): with PoE2
    in front at the start nothing opens over the game and nothing takes its focus; one
    Windows notification says it is ready, and the setup opens in front on its click or when
    the main window is opened (`app.setup_waiting`). Without the game in front it opens at
    once, in front."""
    if app.settings.first_notice_shown and not force:
        return None
    if not force and app.game_in_front():
        app.setup_waiting = True
        app.tray.notify("setup", READY_TITLE, READY_TEXT)
        return None
    return open_window(app)


def open_window(app) -> "SetupWindow":
    app.setup_waiting = False
    window = SetupWindow(app)
    bring_to_front(window)
    return window


def bring_to_front(window: QWidget) -> None:
    """Shown, raised and activated. Windows lets a program take the front only when the user
    just acted for it (started it, clicked its notification or tray icon), which is when this
    runs; never while the game is in front."""
    restore(window)
    window.show()
    game_windows.bring_app_to_front()
    window.raise_()
    window.activateWindow()
    window.front_asked = True


class SetupWindow(QWidget):
    closed = Signal()

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.live_resize = LiveResize(self)   # dragging the edge: ui/live_resize.py
        theme.apply_app(QApplication.instance())
        self.setObjectName("mainRoot")
        self._trade_running = app.trade_data_task.running
        self.window_theme = themes.get(app.settings.theme_main, themes.DEFAULT_MAIN)
        t = self.window_theme
        self.setPalette(themes.palette(t))
        self.setFont(t.font("body"))
        self.setStyleSheet(main_qss(t))
        self.setWindowTitle(f"{APP_NAME} · setup")
        self.setMinimumSize(*MIN_SIZE)
        self.resize(*SIZE)
        self._suggested: list[QCheckBox] = []

        self.step_label = kit.text("", "muted", "small")
        self.title = kit.text("", "", "pageTitle")
        self.stack = QStackedWidget()
        self.later = kit.button(LATER, "link", LATER_TIP)
        self.back = kit.button("Back")
        self.next = kit.button(NEXT, "primary")
        for b in (self.later, self.back, self.next):
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.later.clicked.connect(self.close)
        self.back.clicked.connect(lambda: self.go(self.stack.currentIndex() - 1))
        self.next.clicked.connect(self._next)

        for build in (self._welcome, self._game_data, self._screen, self._league,
                      self._client_txt,
                      self._characters, self._pob, self._tools, self._done):
            self.stack.addWidget(self._page(build()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(6)
        layout.addWidget(self.step_label)
        layout.addWidget(self.title)
        layout.addSpacing(6)
        layout.addWidget(self.stack, 1)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        foot.addWidget(self.later)
        foot.addStretch(1)
        for b in (self.back, self.next):
            foot.addWidget(b)
        layout.addWidget(kit.divider())
        layout.addLayout(foot)

        app.update_everything.changed.connect(self._download_changed)
        self.go(WELCOME)

    # ---- the frame ----

    @staticmethod
    def _page(content: QWidget) -> QScrollArea:
        """A step's content in its own scroll area: its text wraps to the window's width and
        scrolls when the window is low; it never makes the window bigger."""
        area = QScrollArea(widgetResizable=True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content.setObjectName("setupStep")
        area.setWidget(content)
        area.viewport().setAutoFillBackground(False)
        content.setAutoFillBackground(False)
        return area

    @staticmethod
    def _column(*items, spacing: int = 10) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 12, 0)
        col.setSpacing(spacing)
        for item in items:
            if isinstance(item, QWidget):
                col.addWidget(item)
            else:
                col.addLayout(item)
        col.addStretch(1)
        return page

    @staticmethod
    def _words(value: str, role: str = "", font: str = "body") -> QLabel:
        label = kit.text(value, role, font, wrap=True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def go(self, index: int) -> None:
        index = max(0, min(len(STEPS) - 1, index))
        self.stack.setCurrentIndex(index)
        self.step_label.setText(f"Step {index + 1} of {len(STEPS)}")
        self.title.setText(STEPS[index])
        self.back.setEnabled(index > 0)
        self.later.setVisible(index != DONE)
        {SCREEN: self._enter_screen, LEAGUE: self._enter_league, CLIENT_TXT: self._enter_client_txt,
         CHARACTERS: self._enter_characters,
         POB: self._enter_pob, TOOLS: self._enter_tools, DONE: self._enter_done,
         GAME_DATA: self._download_changed}.get(index, lambda: None)()
        self.update_main_button()

    def _step_done(self, index: int) -> bool:
        """Whether a step has what it is for: then the main button reads Next (and applies
        it), else Skip (and changes nothing)."""
        if index == GAME_DATA:
            run, regex = self.app.update_everything, self.app.regex_data_task
            if self.regex_update is not None and (regex.running or regex.ok):
                return True
            return bool(run.running or run.ok or self.app.trade_data_task.ok
                        or self.app.site_leagues() is not None)
        if index == LEAGUE:
            return bool(self.league.currentText())
        if index == CLIENT_TXT:
            path = self.app.settings.resolve_client_txt()
            return path is not None and path.is_file()
        if index == CHARACTERS:
            return any(b.isChecked() for b in self._suggested) or bool(self.typed.text().strip())
        if index == POB:
            folder = self.app.settings.resolve_pob_folder()
            return folder is not None and folder.is_dir()
        return True   # Welcome, the two boxes and Your tools: nothing to fill in

    def update_main_button(self) -> None:
        index = self.stack.currentIndex()
        self.next.setText(FINISH if index == DONE else NEXT if self._step_done(index) else SKIP)

    def _next(self) -> None:
        index = self.stack.currentIndex()
        if self.next.text() == NEXT:   # Skip goes on without changing anything
            {SCREEN: self._apply_screen, LEAGUE: self._apply_league, CHARACTERS: self._apply_characters,
             TOOLS: self._apply_tools}.get(index, lambda: None)()
        if index == DONE:
            self.close()
        else:
            self.go(index + 1)

    def _change(self, change) -> None:
        """Runs `change` (a step's setting) and lets an open Settings page show it: its Save
        fields are loaded again when they held nothing unsaved before (else they are kept,
        and the page shows them as unsaved, as for any change made elsewhere)."""
        window = self.app.main_window
        page = window.settings_page if window is not None else None
        clean = page is not None and not page.unsaved_sections()
        change()
        if page is not None:
            if clean:
                page.revert()
            page.refresh()

    def resizeEvent(self, event) -> None:   # noqa: N802
        self.live_resize.step(event)
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        kit.paint_backdrop(self, p, self.window_theme)
        p.end()

    def hasHeightForWidth(self) -> bool:   # noqa: N802 (Qt's name)
        """Never (the v0.24.3 / v0.44.2 rule): wrapped text gives the steps a
        height-for-width, and Qt would raise a top-level window to it on every move."""
        return False

    def closeEvent(self, event) -> None:   # noqa: N802
        """Closed in any way (Finish, Set up later, the title bar, quitting): counts as shown,
        so it doesn't come back at the next start."""
        if not self.app.settings.first_notice_shown:
            self.app.settings.first_notice_shown = True
            self.app.settings.save(self.app.settings_path)
        super().closeEvent(event)
        self.app.refresh_game_data_line()
        self.closed.emit()

    # ---- a. welcome ----

    def _welcome(self) -> QWidget:
        reads = kit.button(READS_PAGE, "link", "Every file, key and website it uses.")
        reads.clicked.connect(self._open_reads_page)
        return self._column(
            self._words(f"Welcome to {APP_NAME}.", "", "strong"),
            self._words(WHAT),
            self._words(TRADE_SITE_NOTE, "help"),
            self._words(RULES, "help"),
            kit.hbox(reads, None, spacing=0),
            self._words("A few short steps follow. Each can be skipped, and Settings → "
                        "Appearance runs this setup again.", "muted", "small"))

    def _open_reads_page(self) -> None:
        self.app.open_main_window()
        self.app.main_window.show_page(READS_PAGE)

    # ---- b. game data ----

    def _game_data(self) -> QWidget:
        self.download = kit.button(DOWNLOAD, "primary")
        self.download.clicked.connect(self._start_download)
        self.download_progress = QProgressBar(minimum=0, maximum=1000, textVisible=False)
        self.download_cancel = kit.button("Cancel")
        self.download_cancel.clicked.connect(self.app.update_everything.cancel)
        self.download_status = kit.text("", "muted", "small", wrap=True)
        row = kit.hbox(self.download, spacing=10)
        row.addWidget(self.download_progress, 1)
        row.addWidget(self.download_cancel)
        minutes = MINUTES_WITHOUT_NAMES if self.app.names_missing() else MINUTES
        where = self._words(DOWNLOAD_LINE.format(minutes=minutes), "help", "small")
        where.setToolTip(DOWNLOAD_HOSTS)
        return self._column(
            self._words("Price checks need the current mods, item types, leagues and item names. "
                        "Nothing is downloaded until you click, and you can go on while it "
                        "runs."),
            where, row, self.download_status, *self._regex_data())

    def _regex_data(self) -> list[QWidget]:
        """Only where the app came without the regex data and there is none yet."""
        from .. import regex_data
        self.regex_update = None
        if not (regex_data.missing() or self.app.regex_data_task.running):
            return []
        from .pages.settings import _UpdateRow
        self.regex_update = _UpdateRow("Update regex data", self.app.regex_data_task,
                                       self.app.start_regex_data_update)
        self.app.regex_data_task.changed.connect(self.update_main_button)
        words = self._words(REGEX_LINE, "help", "small")
        words.setToolTip(REGEX_HOSTS)
        return [kit.divider(), words, self.regex_update]

    def _start_download(self) -> None:
        problem = self.app.update_everything.start()
        if problem:
            self._status(problem, False)

    def _download_changed(self) -> None:
        """Update everything changed: progress, its result, and the League step's list when the
        trade data has arrived."""
        run, trade = self.app.update_everything, self.app.trade_data_task
        if self._trade_running and not trade.running:
            self._fill_league()   # the trade site's list arrived (or the update ended)
        self._trade_running = trade.running
        self.download.setEnabled(not run.running)
        self.download_progress.setVisible(run.running)
        self.download_cancel.setVisible(run.running)
        self.download_progress.setValue(int(run.fraction * 1000))
        self._status(run.text, None if run.running else run.ok)
        self.update_main_button()

    def _status(self, text: str, ok: bool | None) -> None:
        kit.set_prop(self.download_status, "role",
                     {True: "ok", False: "error", None: "muted"}[ok])
        self.download_status.setText(text)

    # ---- b2. prices in Ritual and Runeshape ----

    def _screen(self) -> QWidget:
        self.ritual_read = QCheckBox("Read the Ritual window")
        self.runeshape_read = QCheckBox("Read the Runeshape panel")
        for box in (self.ritual_read, self.runeshape_read):
            kit.font_role(box, "body")
        self.runeshape_problem = self._words("", "warn", "small")
        self.screen_intro, self.screen_how = self._words(""), self._words(SCREEN_HOW)
        here = not screen.missing()
        self.ritual_read.setEnabled(here)
        self.runeshape_read.setEnabled(not screen.runeshape_missing())
        only = self._words("Only on that key press, and only while the game is in front. Settings → "
                           "Hotkeys has both boxes. Only “Save panel pictures” there, off unless "
                           "you tick it, keeps pictures on this PC.", "muted", "small")
        if not here:
            self.screen_how.hide()
            only.hide()
        return self._column(
            self.screen_intro,
            self.screen_how,
            kit.vbox(self.ritual_read, self._words(
                "Prices on the items in Ritual's Favours window. Uniques are estimates from "
                "poe.ninja.", "help", "small"), spacing=2),
            kit.vbox(self.runeshape_read, self._words(
                "Prices beside the rewards of a Runeshape remnant.", "help", "small"),
                self.runeshape_problem, spacing=2),
            only)

    def _enter_screen(self) -> None:
        missing = screen.missing()
        if missing:
            self.ritual_read.setChecked(False)
            self.runeshape_read.setChecked(False)
            self.screen_intro.setText("Prices on the items Ritual offers and on Expedition's "
                                      f"Runeshape rewards: {missing[0].lower()}{missing[1:]}")
            self.runeshape_problem.hide()
            return
        from ..screen import ocr
        self.ritual_read.setChecked(self.app.settings.ritual_read)
        self.runeshape_read.setChecked(self.app.settings.runeshape_read)
        both = self.app.settings.ritual_read and self.app.settings.runeshape_read
        self.screen_intro.setText("The price key also shows prices on the items Ritual offers and "
                                  "on Expedition's Runeshape rewards."
                                  + (" Both are on." if both else ""))
        self.runeshape_problem.setText(screen.runeshape_missing() or (
            "" if ocr.english_available() else ocr.NOT_INSTALLED))
        self.runeshape_problem.setVisible(bool(self.runeshape_problem.text()))

    def _apply_screen(self) -> None:
        if screen.missing():
            return
        s = self.app.settings
        if self.ritual_read.isChecked() != s.ritual_read:
            self._change(lambda: self.app.set_ritual_read(self.ritual_read.isChecked()))
        if self.runeshape_read.isChecked() != s.runeshape_read:
            self._change(lambda: self.app.set_runeshape_read(self.runeshape_read.isChecked()))

    # ---- c. league ----

    def _league(self) -> QWidget:
        self.league = DropDown()
        self.league.currentIndexChanged.connect(lambda _i: self.update_main_button())
        self.league_note = self._words("", "help", "small")
        return self._column(
            self._words("Runs are tagged with the league you play, and price checks search "
                        "it. Pick it here; Settings → League and price checks changes it "
                        "later."),
            kit.hbox(self.league, None, spacing=0), self.league_note)

    def _enter_league(self) -> None:
        self._fill_league()

    def _fill_league(self) -> None:
        """The leagues to pick from: the trade site's list once downloaded. While the
        download of step 2 still fetches it: empty, "Waiting for the trade data…", filled
        when it arrives (a league already picked stays picked if it is in the new list)."""
        picked = self.league.currentText()
        self.league.clear()
        if self.app.trade_data_task.running and self.app.site_leagues() is None:
            self.league.setEnabled(False)
            self.league_note.setText(WAITING)
            self.update_main_button()
            return
        choices = self.app.league_choices()
        current = picked if picked in choices else self.app.current_league()
        self.league.setEnabled(True)
        self.league.addItems(choices)
        if current in choices:
            self.league.setCurrentIndex(choices.index(current))
        downloaded = self.app.site_leagues() is not None
        self.league_note.setText(
            "From the trade site's list (the download of the step before)." if downloaded
            else "The trade site's list comes with the download of the step before; until "
                 "then these are the leagues this tool knows.")
        self.update_main_button()

    def _apply_league(self) -> None:
        league = self.league.currentText()
        if league and league != self.app.settings.league:
            self._change(lambda: self.app.set_league(league))

    # ---- d. the game's log (1.0.0.1) ----

    def _client_txt(self) -> QWidget:
        self.client_txt_state = self._words("", "", "strong")
        self.client_txt_choose = kit.button("Choose file…")
        self.client_txt_choose.clicked.connect(self._choose_client_txt)
        return self._column(
            self._words(f"{APP_NAME} tracks your maps from the game's log, Client.txt, in the "
                        "game's folder under logs. It is only ever read."),
            self.client_txt_state, kit.hbox(self.client_txt_choose, None, spacing=0),
            self._words("Looked for in Steam's libraries, the Epic Games Launcher's games and "
                        "the standalone client's folder. Settings → Tracking has it later.",
                        "muted", "small"))

    def _enter_client_txt(self) -> None:
        path = self.app.settings.resolve_client_txt()
        if path is not None and path.is_file():
            self.client_txt_state.setText(f"Found: {path}")
            kit.set_prop(self.client_txt_state, "role", "ok")
        else:
            self.client_txt_state.setText(
                "Not found: choose it, or start the game once and run this setup again.")
            kit.set_prop(self.client_txt_state, "role", "muted")

    def _choose_client_txt(self) -> None:
        current = self.app.settings.resolve_client_txt()
        path, _ = QFileDialog.getOpenFileName(self, "Find Client.txt",
                                              str(current) if current else "",
                                              "Client.txt (Client.txt);;Text files (*.txt)")
        if path:
            self._change(lambda: self.app.apply_settings(
                replace(self.app.settings, client_txt=str(Path(path)))))
            self._enter_client_txt()
            self.update_main_button()

    # ---- e. character names ----

    def _characters(self) -> QWidget:
        self.suggestions = QVBoxLayout()
        self.suggestions.setSpacing(4)
        self.suggestion_note = self._words("", "help", "small")
        self.typed = QLineEdit()
        self.typed.textChanged.connect(lambda _t: self.update_main_button())
        self.typed.setPlaceholderText("Other names, separated by commas")
        return self._column(
            self._words("Deaths and level-ups count only for your own characters. Tick "
                        "yours, or type their names."),
            self.suggestion_note, self.suggestions, self.typed,
            self._words("Suggestions come from the game's log, which lists everyone who "
                        "levels up near you: they are only shown here, and only the names "
                        "you tick or type are kept (Settings → Tracking).", "muted", "small"))

    def _enter_characters(self) -> None:
        from ..first_setup import characters_in_log
        for box in self._suggested:
            self.suggestions.removeWidget(box)
            box.deleteLater()
        self._suggested = []
        path = self.app.settings.resolve_client_txt()
        found = characters_in_log(path if path is not None and path.is_file() else None)
        mine = {n.casefold() for n in self.app.settings.my_characters}
        for seen in found:
            box = QCheckBox(f"{seen.name}  ·  {seen.char_class}, level {seen.level}")
            box.setProperty("name", seen.name)
            box.setChecked(seen.name.casefold() in mine)
            box.toggled.connect(lambda _on: self.update_main_button())
            self.suggestions.addWidget(box)
            self._suggested.append(box)
        if path is None or not path.is_file():
            note = ("The game's log (Client.txt) wasn't found yet: start the game once, or set "
                    "it in Settings → Tracking. Type your character's name below.")
        elif not found:
            note = "No level-ups in the log yet: type your character's name below."
        else:
            note = "Seen levelling up in the game's log, most often first:"
        self.suggestion_note.setText(note)
        current = [n for n in self.app.settings.my_characters
                   if n.casefold() not in {s.name.casefold() for s in found}]
        self.typed.setText(", ".join(current))

    def _apply_characters(self) -> None:
        from ..first_setup import merge_names
        # the ticked suggestions and the typed names (the names already kept are shown as
        # ticked boxes or in the field, so unticking or deleting one takes it out)
        ticked = [b.property("name") for b in self._suggested if b.isChecked()]
        names = merge_names([], ticked, self.typed.text())
        if names != self.app.settings.my_characters:
            self._change(lambda: self.app.apply_settings(
                replace(self.app.settings, my_characters=names)))

    # ---- f. Path of Building ----

    def _pob(self) -> QWidget:
        self.pob_state = self._words("", "", "strong")
        self.pob_choose = kit.button("Choose folder…")
        self.pob_choose.clicked.connect(self._choose_pob)
        return self._column(
            self._words("Optional. With Path of Building for PoE2 installed, Ctrl+Alt+B "
                        "shows what an item would change in your build, and the Build page "
                        "finds upgrades. It is only ever read, never changed."),
            self.pob_state, kit.hbox(self.pob_choose, None, spacing=0),
            self._words("Skip it if you don't use Path of Building; Settings → Path of "
                        "Building has it later.", "muted", "small"))

    def _enter_pob(self) -> None:
        folder = self.app.settings.resolve_pob_folder()
        if folder is not None and folder.is_dir():
            self.pob_state.setText(f"Found: {folder}")
            kit.set_prop(self.pob_state, "role", "ok")
        else:
            self.pob_state.setText("Not found in its usual place.")
            kit.set_prop(self.pob_state, "role", "muted")

    def _choose_pob(self) -> None:
        start = str(self.app.settings.resolve_pob_folder() or "")
        path = QFileDialog.getExistingDirectory(self, "Path of Building (PoE2) folder", start)
        if path:
            self._change(lambda: self.app.set_pob(pob_folder=path))
            self._enter_pob()
            self.update_main_button()

    # ---- g. your tools ----

    def _tools(self) -> QWidget:
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        self.tool_pills: dict[str, kit.OnOffPill] = {}
        self.tool_keys: dict[str, QLabel] = {}
        from ..hotkeys.bindings import ACTION_LABELS
        not_offered = self.app.hotkeys_not_offered()   # {action: why}: no key and no switch
        notes = self.app.hotkey_notes()
        for row, action in enumerate(TOOL_LINES):
            name = kit.text(ACTION_LABELS[action], "", "strong")
            key = kit.text("", "accent", "figure")
            line = " ".join((TOOL_LINES[action], notes.get(action, ""))).strip()
            words = kit.text(not_offered.get(action) or line, "help", "small", wrap=True)
            pill = kit.OnOffPill(tip="Disabled: the app doesn't listen for this key at all; "
                                     "Settings → Hotkeys switches it back on.")
            self.tool_pills[action], self.tool_keys[action] = pill, key
            top = Qt.AlignmentFlag.AlignTop
            grid.addWidget(name, 2 * row, 0, top)
            grid.addWidget(key, 2 * row, 1, top)
            switch = kit.text("Not available", "muted", "body") if action in not_offered else pill
            grid.addWidget(switch, 2 * row, 2, top | Qt.AlignmentFlag.AlignRight)
            if action == "price_check":   # a price key with Alt gets a warning (1.0.0.41)
                self.price_key_warning = kit.text("", "warn", "small", wrap=True)
                self.price_key_warning.hide()
                cell = QWidget()
                column = QVBoxLayout(cell)
                column.setContentsMargins(0, 0, 0, 0)
                column.setSpacing(4)
                column.addWidget(words)
                column.addWidget(self.price_key_warning)
                words = cell
            grid.addWidget(words, 2 * row + 1, 0, 1, 3)
        return self._column(
            self._words("Every tool has one hotkey, active only while the game is in front. "
                        "Switch off the ones you don't want: the game then gets that key as "
                        "if this tool weren't there. Keys change in Settings → Hotkeys."),
            grid)

    def _enter_tools(self) -> None:
        from ..hotkeys.manager import LOOT_KEY
        keys = dict(self.app.hotkey_bindings(), loot_copy=LOOT_KEY)
        off = set(self.app.settings.hotkeys_off)
        not_offered = self.app.hotkeys_not_offered()
        for action, pill in self.tool_pills.items():
            pill.setChecked(action not in off)
            self.tool_keys[action].setText("" if action in not_offered else keys.get(action) or "no key")
        from ..config.settings import price_key_alt_warning
        warning = price_key_alt_warning(keys.get("price_check", ""))
        self.price_key_warning.setText(warning)
        self.price_key_warning.setVisible(bool(warning))

    def _apply_tools(self) -> None:
        off = sorted(a for a, pill in self.tool_pills.items() if not pill.isChecked())
        others = [a for a in self.app.settings.hotkeys_off if a not in self.tool_pills]
        off = sorted({*off, *others})
        if off != sorted(self.app.settings.hotkeys_off):
            self._change(lambda: self.app.apply_settings(
                replace(self.app.settings, hotkeys_off=off)))

    # ---- h. done ----

    def _done(self) -> QWidget:
        self.summary = self._words("")
        return self._column(
            self._words("You're set.", "", "strong"), self.summary,
            self._words("In the game, Ctrl+Alt+O shows the map overlay (it stays hidden "
                        "until you do). The main window is in the tray; Settings → "
                        "Appearance runs this setup again.", "help"))

    def _enter_done(self) -> None:
        s = self.app.settings
        league = self.app.current_league() or "none chosen"
        names = ", ".join(s.my_characters) or "none yet"
        pob = s.resolve_pob_folder()
        log = s.resolve_client_txt()
        off = len({*s.hotkeys_off, *self.app.hotkeys_not_offered()}
                  & set(TOOL_LINES))   # (a removed key's name: ignored)
        tools = (f"{len(TOOL_LINES) - off} of {len(TOOL_LINES)} hotkeys on" if off
                 else "every hotkey on")
        self.summary.setText(
            f"League: {league}\n"
            f"Game's log: {log if log is not None and log.is_file() else 'not found'}\n"
            f"Characters: {names}\n"
            f"Path of Building: {pob if pob is not None and pob.is_dir() else 'not set'}\n"
            f"Tools: {tools}")
