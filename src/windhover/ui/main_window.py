"""The main window: Session, Runs, Regex, Build, Settings, What this tool reads, About.

Built only the first time it is opened (Lightweight rules). Closing it hides it to
the tray; while hidden its timer is stopped and it reads nothing.

Its look is the "Main window" theme (Settings > Appearance, docs/ui.md): the window carries
it (`window_theme`), the style sheet and palette are made from it, and the menu is the theme's
(ui/nav.py). `set_theme` switches at once: the pages stay as they are (nothing typed,
selected or scrolled is lost) and the window keeps its size.
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QPainter
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget,
)

from .. import APP_NAME
from . import kit, theme, themes
from .live_resize import LiveResize
from .nav import NAVS
from .styles import main_qss
from .pages.about import AboutPage, app_version
from .pages.build import BuildPage
from .pages.reads import ReadsPage
from .pages.regex import RegexPage
from .pages.runs import RunsPage
from .pages.session import SessionPage
from .pages.settings import SettingsPage
from .character_hint import CharacterHint
from .screen_note import ScreenNote
from .game_data_line import GameDataLine
from .update_banner import UpdateBanner

LIVE_REFRESH_MS = 1000
DEFAULT_SIZE = (1280, 800)
"""Where the screen has room (v0.33.1, the user's choice); else as large as fits
(fit_to_screen). A size you chose yourself is kept instead (Settings.main_width/height)."""
MIN_SIZE = (1024, 640)
"""The smallest the window can be made (client area). No page may make it bigger: every
page fits this size by wrapping, shrinking or scrolling (v0.24.1; before, opening About or a
Regex builder grew the window to the page's own minimum). It fits a 1366x768 screen at
100 % and a 1920x1080 screen at 150 % scaling (1280x720 logical; the tightest page, the
waystone builder, needs about this height for its options and two mod rows)."""
SCROLLS_ITSELF = ("regex", "build", "settings", "reads", "runs")
"""Pages that handle their own scrolling; the others are put in a scroll area that shows
a scroll bar only when the window is smaller than the page's content."""


def _scrolling(page: QWidget) -> QScrollArea:
    area = QScrollArea(objectName="pageScroll", widgetResizable=True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(page)
    return area


def fit_to_screen(size: tuple[int, int], screen) -> tuple[int, int]:
    """The default size, made smaller if the screen's free area is smaller (never below
    MIN_SIZE)."""
    if screen is None:
        return size
    free = screen.availableGeometry()
    frame = 40   # the title bar and borders, roughly
    return (max(MIN_SIZE[0], min(size[0], free.width() - 16)),
            max(MIN_SIZE[1], min(size[1], free.height() - frame)))


class MainWindow(QWidget):
    def __init__(self, app, theme_key: str | None = None):
        super().__init__()
        self.app = app
        self.live_resize = LiveResize(self)   # dragging the edge: ui/live_resize.py
        theme.apply_app(QApplication.instance())
        self.setObjectName("mainRoot")
        key = theme_key or getattr(getattr(app, "settings", None), "theme_main", None)
        self.window_theme = themes.get(key, themes.DEFAULT_MAIN)
        self._apply_look(self.window_theme)
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(*MIN_SIZE)
        settings = getattr(app, "settings", None)
        chosen = (getattr(settings, "main_width", None), getattr(settings, "main_height", None))
        wanted = chosen if all(isinstance(v, int) for v in chosen) else DEFAULT_SIZE
        self._set_size = fit_to_screen(wanted, QApplication.primaryScreen())
        self.resize(*self._set_size)

        self.session_page = SessionPage(app)
        self.runs_page = RunsPage(app)
        self.settings_page = SettingsPage(app)
        self.regex_page = RegexPage(app)
        self.build_page = BuildPage(app)
        self.pages = [("Session", "session", self.session_page), ("Runs", "runs", self.runs_page),
                      ("Regex", "regex", self.regex_page), ("Build", "build", self.build_page),
                      ("Settings", "settings", self.settings_page),
                      ("What this tool reads", "reads", ReadsPage()),
                      ("About", "about", AboutPage(app))]

        self.stack = kit.PageStack(objectName="pageArea")
        for _, icon, page in self.pages:
            self.stack.addWidget(page if icon in SCROLLS_ITSELF else _scrolling(page))
        # the menu sits on top (Violet) or on the left (Gold, Blue) of the page area
        self._top = QVBoxLayout()
        self._top.setContentsMargins(0, 0, 0, 0)
        self._left = QHBoxLayout()
        self._left.setContentsMargins(0, 0, 0, 0)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addLayout(self._left)
        # the update banner above every page (1.0.0.1), shown while a newer release is known
        self.update_banner = UpdateBanner(app) if hasattr(app, "update_release") else None
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        if self.update_banner is not None:
            column.addWidget(self.update_banner)
        # item names or regex data missing (1.0.20.8: the Flatpak, a source copy)
        self.game_data_line = GameDataLine(app) if hasattr(app, "missing_game_data") else None
        if self.game_data_line is not None:
            column.addWidget(self.game_data_line)
        # "New character seen" (feature/char-suggestions): once per name, main window only
        self.character_hint = CharacterHint(app) if hasattr(app, "character_hint") else None
        if self.character_hint is not None:
            column.addWidget(self.character_hint)
        # "New: prices in Ritual" (1.0.16.26): once, for players from before
        self.screen_note = ScreenNote(app) if hasattr(app, "screen_note_wanted") else None
        if self.screen_note is not None:
            column.addWidget(self.screen_note)
        # the room above the pages for the Yule theme's swags (ui/festive.py sets its height:
        # 0 without them)
        self.garland_room = QWidget(objectName="garlandRoom")
        self.garland_room.setFixedHeight(0)
        column.addWidget(self.garland_room)
        column.addWidget(self.stack, 1)
        body.addLayout(column, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(self._top)
        layout.addLayout(body, 1)
        self._nav = None
        self._build_nav(self.window_theme)

        self.timer = QTimer(self, interval=LIVE_REFRESH_MS)
        self.timer.timeout.connect(self._tick)
        self.nav.button(0).setChecked(True)
        self._show_page(0)

    # ---- the look ----

    def _apply_look(self, t: themes.Theme) -> None:
        self.setPalette(themes.palette(t))
        self.setFont(t.font("body"))
        self.setStyleSheet(main_qss(t))

    def _build_nav(self, t: themes.Theme) -> None:
        current = self.stack.currentIndex() if self._nav is not None else 0
        if self._nav is not None:
            self._nav.hide()
            self._nav.setParent(None)
            self._nav.deleteLater()
        nav = NAVS[t.nav]([(title, icon) for title, icon, _ in self.pages], t, app_version())
        (self._top if nav.placement == "top" else self._left).addWidget(nav)
        nav.group.idClicked.connect(self._show_page)
        nav.group.button(max(0, current)).setChecked(True)
        self._nav = nav
        self._fit_minimum()
        self.update_status()

    def _fit_minimum(self) -> None:
        """An explicit minimum: a page's own minimum size never reaches the window, and the
        menu, the update banner (when shown) and the page area are exactly the window's
        minimum in every theme."""
        room = self._nav.footprint()
        banner = self.update_banner
        tall = banner.sizeHint().height() if banner is not None and banner.wanted() else 0
        line = getattr(self, "game_data_line", None)
        tall += line.sizeHint().height() if line is not None and line.missing else 0
        hint = getattr(self, "character_hint", None)
        tall += hint.sizeHint().height() if hint is not None and hint.chain is not None else 0
        note = getattr(self, "screen_note", None)
        tall += note.sizeHint().height() if note is not None and note.what else 0
        tall += self.garland_room.maximumHeight() if hasattr(self, "garland_room") else 0
        self.stack.setMinimumSize(MIN_SIZE[0] - room.width(), MIN_SIZE[1] - room.height() - tall)

    def refresh_update_banner(self) -> None:
        """The banner after a check, a download's progress or its ✕ (the app calls it)."""
        if self.update_banner is None:
            return
        self.update_banner.refresh()
        self._fit_minimum()

    def refresh_game_data_line(self) -> None:
        """When an update began or ended, when the setup is over, and on show."""
        if self.game_data_line is not None:
            self.game_data_line.refresh()
            self._fit_minimum()

    def refresh_character_hint(self) -> None:
        """The hint after a scan, Add, Not me or its ✕ (the app calls it), and on show."""
        if self.character_hint is None:
            return
        self.character_hint.refresh()
        self._fit_minimum()

    def refresh_screen_note(self) -> None:
        """The one-time note after its buttons, and on show."""
        if self.screen_note is not None:
            self.screen_note.refresh()
            self._fit_minimum()

    def set_theme(self, key: str) -> None:
        """Switch the look at once; the pages and the window's size stay as they are."""
        t = themes.get(key, themes.DEFAULT_MAIN)
        if t is self.window_theme:
            return
        size = self.size()
        self.window_theme = t
        self._apply_look(t)
        self._build_nav(t)
        kit.refresh_layouts(self.stack.currentWidget())
        relayout = getattr(self.stack.currentWidget(), "relayout", None)
        if relayout is not None:   # a page that sizes itself from its room: new fonts
            relayout()
        for sheet in self.stack.currentWidget().findChildren(kit.Sheet):
            sheet.follow_page()    # an open sheet over it: the new fonts and room (1.0.0.37)
        if self.size() != size:   # never: the minimum is the same in every theme
            self.resize(size)
        self.update()

    @property
    def nav(self):
        """The menu's buttons (a QButtonGroup; button id = page index)."""
        return self._nav.group

    @property
    def tracking_status(self):
        return self._nav.status

    def resizeEvent(self, event) -> None:   # noqa: N802
        self.live_resize.step(event)
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        kit.paint_backdrop(self, p, self.window_theme)
        p.end()

    def hasHeightForWidth(self) -> bool:   # noqa: N802 (Qt's name)
        """Never: the window's height is the user's choice, not the pages' (v0.24.3).

        Pages with wrapping rows (the builders' FlowLayouts, wrapped labels) give the
        page stack a height-for-width, and a QStackedLayout's is the largest preferred
        height of all its pages, built ones included. For a top-level window with a
        height-for-width Qt corrects every WM_WINDOWPOSCHANGING that carries a size
        (a drag in Windows' move loop, a move to a screen with another scale factor, a
        snap) up to that height: after the Waystones builder was opened, a small drag
        grew a 1024x640 window to 1024x1000 (reproduced on the real Windows platform).
        The pages fit any size from MIN_SIZE up by wrapping, shrinking or scrolling
        (tests/layout_check.py), so nothing is lost inside the window."""
        return False

    def show_page(self, name: str) -> None:
        index = [n for n, _, _ in self.pages].index(name)
        self.nav.button(index).setChecked(True)
        self._show_page(index)

    def current_page(self) -> QWidget:
        return self.pages[self.stack.currentIndex()][2]

    def state_line(self) -> str:
        """What this window shows, for the CPU report in error.log (1.0.14.7): the page, its
        tab, the theme, the size and the window's state. Only the app's own words and
        numbers: never a name, an item, a build or a saved entry."""
        page = self.current_page()
        tab = getattr(page, "tab_name", lambda: "")()
        state = ("hidden" if not self.isVisible() else "minimised" if self.isMinimized()
                 else "maximised" if self.isMaximized() else "open")
        if state in ("open", "maximised"):
            state += ", in front" if self.isActiveWindow() else ", not in front"
        return (f"Main window: page {self.pages[self.stack.currentIndex()][0]}"
                f"{f', tab {tab}' if tab else ''}, theme {self.app.settings.theme_main}, "
                f"{self.width()}x{self.height()} at {self.devicePixelRatioF():.0%}, {state}")

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if self.isVisible():
            self.current_page().refresh()
        kit.refresh_layouts(self.stack.currentWidget())

    def _tick(self) -> None:
        if self.live_resize.on:   # an edge is dragged: the next tick shows it
            return
        page = self.current_page()
        if page.live:
            page.refresh()
        self.update_status()

    def update_status(self) -> None:
        """The sidebar's status area: is the log tracked (hotkey state: Settings page)."""
        app = self.app
        if getattr(app, "key_hook_stopped", False):   # v0.46.7: the more urgent problem
            from .app import KEY_HOOK_STOPPED
            self.tracking_status.set_state(False, "Keyboard helper stopped", KEY_HOOK_STOPPED)
        elif app.live is not None:
            self.tracking_status.set_state(True, "Log tracked")
        else:
            self.tracking_status.set_state(False, "Log not found")

    # ---- lifecycle: refresh on show, stop on hide, close = hide to tray ----

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.current_page().refresh()
        self.update_status()
        self.refresh_game_data_line()
        self.refresh_character_hint()
        self.refresh_screen_note()
        self.timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.timer.stop()
        self.remember_size()

    def remember_size(self) -> None:
        """Keep a size you chose yourself (a resize; not maximised): saved when the window
        is hidden or the tool quits, used the next time it is built."""
        size = self.size().toTuple()
        settings = getattr(self.app, "settings", None)
        if (settings is None or self.isMaximized() or self.isFullScreen()
                or size == self._set_size):
            return
        self._set_size = size
        settings.main_width, settings.main_height = size
        path = getattr(self.app, "settings_path", None)
        if path is not None:
            settings.save(path)

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.hide()
