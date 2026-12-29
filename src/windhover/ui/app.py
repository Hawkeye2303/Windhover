"""Application controller: settings, live tracking, hotkeys, overlay, tray, main window.

One process, three parts (CLAUDE.md section 2): the in-game overlay, the main window
(built only when first opened) and the tray icon. Quit is only in the tray menu.
"""
import os
import sqlite3
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QThread, QTimer
from PySide6.QtWidgets import QApplication

from .. import APP_NAME, system
from ..rebuild import restore_note as rebuild_restore_note
from ..config.paths import DATABASE_PATH
from ..config.settings import PRICE_KEY_NOTE, SETTINGS_PATH, Settings
from ..config.startup import StartWithWindows
from ..hotkeys.bindings import check_binding
from ..hotkeys.game_window import GameWindowMatcher
from ..hotkeys.manager import LOOT_KEY, Backend, HotkeyManager
from ..hotkeys.qt_bridge import HotkeyBridge
from ..leagues import Leagues
from ..live import LiveTracking
from ..logparser import AreaClassifier
from ..logparser.areas import AreaCategory
from ..storage import Store
from ..tracker import Tracker
from . import app_icon, festive, theme, themes
from .overlay import OverlayWindow
from .tray import Tray
from .view_model import OverlayNote, build_view
from .widgets import back_on_screen, restore

POLL_MS = 1000
POINT_SAVE_S = 30.0
"""The catch-up's point of Client.txt goes into the settings at most this often (the
live session's save interval, live.SAVE_INTERVAL), and only while the log grows."""
QUIT_WAIT_S = 5.0
"""Quitting waits at most this long, all worker threads together, for the jobs it
cancelled (v1.0.0.8, review T-2; before: 20 s for the app's jobs, then 20 s for each Update
button's). Everything is saved before the wait; a job still running after it is only
reading (a network answer, Client.txt) and ends with the process (main())."""
UNDO_PREFIX = "before-undo"
"""Undo's copy of the database (userdata/backups/before-undo-<time>.db): outside the
newest-5 rotation, so making it can't remove the backup Undo puts back."""
DEFAULT_OVERLAY_POS = (20, 200)
DEFAULT_EXCHANGE_POS = (560, 160)
"""Where the exchange window opens the first time (then where it was dragged to)."""
TOO_COMPLEX = "Too many filters for one search: untick some rows."
REFUSED_HOLD_SECONDS = 60.0
"""fix/unknown-stat: a search the trade site refused (a 4xx other than 429) can't be sent
again for this long, whatever is clicked; a changed search can go at once. GGG counts every
4xx toward a threshold that can restrict access."""
UPDATE_OFFER_SECONDS = 600.0
"""The same stat refused again more than this long after its first refusal: the notice
offers Update trade data (a refusal of a valid stat lasted about half a minute, a friend's
log of 2026-12-17; one still refused 10 minutes later is likely gone from the site's list)."""
UNKNOWN_STAT_TEXT = ("The trade site didn't accept this mod right now: \u201c{name}\u201d. This "
                     "is usually a short hiccup on the site. Search again in a minute, or "
                     "untick it and search now.")
"""A 400 "Unknown stat provided: <id>"; the mod's row is highlighted, never unticked."""
NOT_COPIED, NOT_COMPARED = "Not copied for Path of Building", "Not compared"
UNREADABLE_LISTING = f"{APP_NAME} can't read this listing's item."
PRICE_KEY_REPLACED = ("You pressed another hotkey before this item was copied. Press the price "
                      "key again.")
PRICE_CHECK_ERROR = "Couldn't read this item (details in error.log)"
UNKNOWN_ITEM_TEXT = (f"{APP_NAME} doesn't know this item yet, so there is nothing to search by. "
                     "<a href='update-trade'>Update trade data</a>, or tick a modifier.")
"""A search with no name, type, category or stat filter would find any item at all: never
sent (1.0.15.14)."""
UNKNOWN_STAT_AGAIN = (" It refused this mod more than 10 minutes ago too, so the downloaded "
                      "trade data may be out of date: <a href='update-trade'>Update trade "
                      "data</a>")
"""Added when the same stat is refused again more than UPDATE_OFFER_SECONDS after its first
refusal: one click, never started by itself."""
REJECTED_TEXT = ("The trade site didn't accept this search ({said}). Nothing more is searched "
                 "in this league for a minute. If it happens again, the league may have ended "
                 "or the downloaded trade data may be out of date: "
                 "<a href='update-trade'>Update trade data</a>")
"""Any other refusal by the site itself (a 4xx other than 429): it may be the league, so the
whole league is held (`TradeError.holds_league`)."""
REPEAT_TEXT = ("The trade site didn't accept this exact search a moment ago: it can be sent "
               "again in {seconds} s. Changing a filter makes a new search.")
"""A Search of a query refused less than REFUSED_HOLD_SECONDS ago: nothing is sent."""
KEY_HOOK_STOPPED = "Keyboard helper stopped: hotkeys may also reach the game."
"""Shown on the overlay, in the tray tooltip and on the main window's status line when the
keyboard hook helper ended by itself and isn't restarted (v0.46.7, review C-1)."""
LOG_LOOK_S = 10.0
"""No Client.txt at the start: a chosen path is looked at again this often (1.0.15.19)."""
LOG_SEARCH_S = 60.0
"""The same with no path chosen: the search reads the registry and Steam's files."""
LOG_SILENT_S = 180.0
"""The PoE2 window open this long while Client.txt hasn't grown at all since it appeared:
the game isn't writing to that file (v0.46.12, replacing v0.46.9's 2 minutes in front)."""
LOG_SILENT_NOTE = ("PoE2 isn't writing to the Client.txt chosen in Settings: "
                   "check its path there.")
OVERLAY_SHORT = {
    "key_hook": "Keyboard helper stopped",
    "hotkeys_off": "Hotkeys off",
    "hotkey_in_use": "Hotkey in use",
    "no_log": "Client.txt not found",
    "tracking_error": "Tracking error",
    "log_silent": "Check the Client.txt path",
}
"""The overlay's one-line warnings (v0.50.1); their full sentences are in the tooltips, the
tray and the main window. tests/overlay_layout.py checks each fits beside End map."""
INFO_NOTE_S = 60.0
"""An information note (the catch-up's) leaves the overlay after this long, or when the next
map starts, or with its ✕; the Runs page keeps it (v0.50.1). Warnings stay until fixed."""
HOOK_RESTART_PAUSE_MS = 2000
"""The pause before the helper is started again after it ended by itself (v0.46.8)."""
HOOK_RESTART_WINDOW_S = 60.0
"""Ended again within this time after a restart: no more restarts (v0.46.8)."""
HOOK_RESTARTS_MAX = 3
"""At most this many restarts per run of the app, however far apart."""
"""The trade site refused the query as too complex; nothing is retried or dropped."""


NO_ITEM = "No item under the mouse."
"""The price key copied nothing, on a system without a picture of the game."""


class OverlayApp:
    def __init__(self, qt_app: QApplication, *, settings_path: Path = SETTINGS_PATH,
                 db_path: Path = DATABASE_PATH, hotkey_backend: Backend | None = None,
                 startup: StartWithWindows | None = None, key_hook=None,
                 taskbar_light=app_icon.taskbar_is_light):
        """key_hook: the keyboard hook helper (system.keys.hook). By default it is
        started only with the real Windows backend on the real Windows screen, never
        offscreen (v0.56.3: test and picture copies never hook the keyboard); tests pass a
        fake or none.
        taskbar_light: whether Windows' taskbar is light (the tray icon's shade)."""
        self.qt_app = qt_app
        self.hotkey_backend = hotkey_backend
        if key_hook is None and hotkey_backend is None and system.game_windows.on_a_real_screen():
            key_hook = system.keys.hook()   # None: this system needs none
            if key_hook is not None:
                key_hook.start()
        self.key_hook = key_hook
        self.key_hook_stopped = False
        """The helper has ended and won't be restarted: the warning is shown."""
        self._quitting = False
        self._hook_restarts: list[float] = []   # when the helper was restarted (monotonic)
        self._hook_clock = time.monotonic
        self._hook_restart = QTimer(singleShot=True, interval=HOOK_RESTART_PAUSE_MS)
        self._hook_restart.timeout.connect(self._restart_key_hook)
        self._log_clock = time.monotonic   # the "isn't writing to Client.txt" note (v0.46.12)
        self._game_was_closed = False     # seen closed: its next opening is the game's start
        self._game_open_at: float | None = None
        self._log_size_at_open: int | None = None
        self._log_written = False
        self.log_quiet_note = ""
        self._game_window_open: bool | None = None
        """The PoE2 window at the last tick's lookup (_check_log_growth): False closed, None
        unknown (no hotkeys, so no backend to look with)."""
        self.discord = None
        """Discord Rich Presence (discord_presence.presence.DiscordPresence), made when its
        setting is first on (docs/discord-presence.md)."""
        if key_hook is not None and hasattr(key_hook, "stopped"):
            key_hook.stopped.connect(self._key_hook_stopped)
        self.hotkeys: HotkeyBridge | None = None
        self.hotkey_error = ""
        self.settings_path = settings_path
        self.settings = Settings.load(settings_path)
        self.classifier = AreaClassifier.from_file()
        from ..unknown_areas import UnknownAreas
        self.unknown_areas = UnknownAreas(Path(settings_path).parent / "unknown_areas.json",
                                          self.classifier)   # a small file, read once
        self.leagues = Leagues.from_file()
        self.store = Store(db_path)
        self.unknown_areas.known_maps = self.store.map_ids()   # new maps get listed (v0.71.1)
        self.db_path = Path(db_path)
        self.backup_dir = Path(db_path).parent / "backups"
        self.rebuild_job = None   # RebuildThread while Rebuild from Client.txt reads
        self.rebuild_replay = None   # what its last read found (the preview's source)
        self.catch_up = None      # catch_up.CatchUp: this start's catch-up note (v0.50.0)
        self.catch_up_job = None  # CatchUpThread while the start's catch-up (or Undo) reads
        self.character_scan_job = None   # CharacterScanThread while it reads the whole log
        self.character_scan_seconds: float | None = None   # the last scan's time, for tests
        self.character_scan_new: tuple[str, ...] = ()   # names its first pass reads whole
        self.name_scans: dict = {}   # casefolded name → CharacterScanThread("Show again")
        self.character_hint_name: str | None = None   # the main window's hint shown now
        self.screen_note_open = False   # the main window's one-time note stands there now
        self._catch_up_pending = False   # the saved point is kept until the catch-up is done
        self._catch_up_started = False
        self._point_clock = time.monotonic
        self._note_clock = time.monotonic   # the overlay's information note (INFO_NOTE_S)
        self._point_saved_at: float | None = None
        self._log_looked_at: float | None = None   # when Client.txt was last looked for
        self.live: LiveTracking | None = None
        self.status = ""
        self.startup = startup if startup is not None else StartWithWindows()
        self.main_window = None   # built on first open
        self.window_state: tuple[float, str] | None = None   # for the CPU report (cpu_watch)
        self._browser_inbox = None   # the browser extension's messages (v0.74.0)
        # feature/trade-site-compare: a Compare click in the browser places the comparison
        # at the browser's right edge (tests give a stand-in rectangle), Copy for PoB writes
        # the clipboard (tests give a stand-in writer)
        self.browser_rect_source = None
        self.clipboard_write = None
        self._clipboard_owner = None
        self._compare_near = None
        self._shipped_extension: str | None = None   # its shipped version (1.0.1.14)
        self._extension_note_shown = False   # the once-after-an-update note this session
        self._browser_install = None
        self._trade = None        # pricing clients: built on first price check
        self._trade_limiter = None   # its rate limiter (+ saved state), built to show the budget
        self._prices = None
        self._http = None
        self.price_window = None  # built on the first price check
        self._copy_waiter = None  # waits ~0.5 s for the copied item after a press
        self._runeshape = None    # the Runeshape check (1.0.1.22), built on its first press
        self._exchange_ids = None
        self._trade_stats = None  # the trade site's stat lists, loaded on first price check
        self._manual_matches = None   # lines matched to a trade stat by hand (userdata)
        self._site_leagues = False    # the trade site's league list: False = not read yet
        self._site_lists = None       # its base types and categories (read on first use)
        self.price_text = ""          # the last price check's copied text (already read)
        self.unrecognised_dir: Path | None = None   # tests: instead of samples/items/unrecognised
        self.price_item = None    # the item the price window shows
        self._catalogue = None    # the trade site's exchange catalogue (/data/static)
        self._price_generation = 0   # one per price check: older jobs' results are dropped
        self._price_check = None
        """The shown trade search (pricing.trade.PriceCheck) and the rates its prices were
        converted with: "Load 10 more" fetches the next listings of it (v0.77.0)."""
        self._price_rates = None
        from .jobs import Jobs
        self.threads = Jobs()     # owns every worker thread until Qt deleted it (v0.62.1)
        self.regex_ahead = True   # the Regex page builds its tabs ahead (1.0.0.40; tests: off)
        # the updater (v0.75.0, updater.py): only on About's click, or once at start when on
        self.update_release = None    # a newer release found by the last check
        self.update_message = ""      # the last check's or download's sentence for About
        self.update_checked = False   # a check answered in this run
        self._update_job = None
        self._update_download = None
        self._update_note_until = 0.0
        self.update_transport = None  # tests' fake transport (None: GitHub's, updater.py)
        self.on_update_changed = None # About's refresh, while it is built
        self.update_banner_closed = False   # the main window's banner's ✕ (1.0.0.1)
        self._update_notice_pending = False  # one notification, held while PoE2 is in front
        # 1.0.4.5: the check every 10 minutes (one single-shot timer, set again after each
        # check), the last answer's ETag per repository and a 403/429's "not before" time;
        # the version a notification was given for is kept in the settings (1.0.4.6)
        self._update_timer: QTimer | None = None
        self._update_etag: tuple[str, str] = ("", "")
        self._update_retry_at = 0.0
        self._update_clock = time.time
        self._search_job = None
        self._pick_search = False   # the running Search came from a picker's click (1.0.1.7)
        self._search_wait_until = 0.0   # monotonic time a waiting Search may go (countdown)
        self._pace_timer = None   # 1 s: budget / countdown, only while the window shows them
        self._refused_generation = None   # 1.0.2.4: a Search refused by a block, for the
        self._shown_blocked = False       # "Press Search to try again." after it ends
        # fix/unknown-stat: every 4xx counts toward GGG's invalid-request threshold, so a
        # query the site refused is never sent again from that window (its price check)
        self._search_key = None   # (league, query key) of the running Search
        self._own_enchants = ()   # its enchants the site can't name (1.0.16.45)
        self._rune_limits = ()   # its limits a listing must reach without runes (1.0.15.36)
        self._refused_until: dict[tuple, float] = {}   # such keys -> monotonic end of hold
        self._stat_first_refused: dict[str, float] = {}   # stat id -> monotonic time
        self._trade_update_note = False   # the price window shows the update's progress
        self._icons = None        # item icon loader for the result tooltip, built on first hover
        self._icon_job = None     # the one icon download running
        self._icon_wanted = []    # (url, tooltip) waiting: the hovered item's icon and its
        # socketed items' icons; entries the tooltip no longer shows are skipped unsent
        self._icon_links = None   # picture links from trade searches (Build page), on first use
        self._item_pictures = None   # RePoE's picture paths (Build page), on first use
        from ..config.paths import SAMPLES_DIR
        self.samples_dir = SAMPLES_DIR   # the Settings switch saves fetch samples here
        from .update_job import UpdateTask
        self.names_task = UpdateTask()       # Settings → Update item names (only on a click)
        self.trade_data_task = UpdateTask()  # Settings → Update trade data (only on a click)
        self.item_data_task = UpdateTask()   # Settings → Update item data (only on a click)
        self.regex_data_task = UpdateTask()  # Settings → Update regex data (only on a click)
        self._regex_data_update = None       # the last one; its pace is the app's
        self._regex_data_pace = None
        self._regex_data_transport = None    # tests: a fake one
        self._item_data = None               # the Ritual window's fingerprints, on first use
        self._item_data_transport = None     # tests: a fake one
        self._item_data_asks = False         # its request to the trade site is still to come
        self.names_task.changed.connect(self._names_task_changed)
        from .update_everything import UpdateEverything
        self.update_everything = UpdateEverything(self)   # the three, one after the other
        self.trade_data_task.changed.connect(self._trade_update_shown)
        self._regex_data_again = False       # it was stopped for Update everything
        self._game_data_seen = None          # (`_game_data_changed`)
        self.regex_data_task.changed.connect(self._regex_data_changed)
        for source in (self.names_task, self.trade_data_task, self.item_data_task,
                       self.update_everything):
            source.changed.connect(self._regex_data_turn)
        for source in (self.names_task, self.regex_data_task, self.update_everything):
            source.changed.connect(self._game_data_changed)
        self._cx_limiter = None   # the exchange host's pace, kept when the names reload
        self._regex_store = None  # saved regexes (Regex page, picker), loaded on first use
        self.regex_picker = None  # the Ctrl+Alt+R wheel, built on the first press
        self.exchange_window = None  # the Ctrl+Alt+E window, built on the first press
        self._exchange_generation = 0   # one per opening: older loads' results are dropped
        self._pob = None          # PobComparer (section 4g), built on the first comparison
        self._upgrade = None      # the Build page's upgrade search (v0.47.0), on first use
        self.compare_windows = None
        """The build comparison windows (compare_window.CompareWindows: the current one and
        up to five pinned, v0.45.0), built on the first press; in memory only."""
        self._compare_generation = 0   # one per item shown: older comparisons' answers are dropped
        self._compare_all: dict | None = None
        """The running "Compare all" of the shown listings (v0.41.0), None when idle."""
        self._compare_all_gen = 0
        self._listing_compares: dict[str, tuple] = {}
        """Listing id -> (its item text, the comparison payload) from Compare all, so a click
        on a value shows the comparison without calculating again."""
        self.pob_recalculated: dict | None = None
        """The Build page's last Recalculate ({"metrics", "mainSkill", "dpsMode", "key"}),
        shown while the build, working copy, sets and DPS skill are still the same."""
        self.pob_recalc_error = ""
        self._pob_job = None      # the one PoB task running (a PriceJob)
        from collections import deque
        self._pob_tasks = deque()  # PoB tasks waiting, run one at a time in order: a newer
        # comparison replaces a waiting one; equip, undo, reset and keep always run
        self.pob_worker_factory = None   # tests: a fake PoB worker
        self._pob_idle = QTimer(singleShot=True)   # stops PoB's worker after idle minutes
        self._pob_idle.timeout.connect(self._pob_idle_stop)

        themes.set_festive(self.settings.festive_decorations)   # the Yule theme's (1.0.0.44)
        self.festive = festive.Festive(lambda: self.settings, probe=self.game_in_front)
        self.window = OverlayWindow(self.settings.theme_ingame)
        self.window.end_run_clicked.connect(self.end_run)
        self.window.main_window_clicked.connect(self.open_main_window)
        self.window.hide_clicked.connect(lambda: self.set_overlay_visible(False))
        self.window.moved.connect(self._remember_position)
        x, y = self.settings.overlay_x, self.settings.overlay_y
        self.window.move(x if x is not None else DEFAULT_OVERLAY_POS[0],
                         y if y is not None else DEFAULT_OVERLAY_POS[1])
        self.window.set_collapsed(bool(self.settings.overlay_collapsed))
        self.window.collapsed_changed.connect(self._remember_collapsed)
        self.window.note_action_clicked.connect(self.note_action)
        self.window.note_closed.connect(lambda: self.close_catch_up_note("overlay"))
        self.window.set_opacity(self.settings.overlay_opacity)
        # Yule's garland over the overlay's panel (not over the collapsed ring)
        self.festive.garland(self.window, when=lambda: not self.window.collapsed)
        # and a wreath round the collapsed ring (1.0.0.48)
        self.festive.wreath(self.window, self.window.wreath_circle,
                            when=lambda: self.window.collapsed)
        self.window.collapsed_changed.connect(lambda _c: self.festive.sync())

        self.taskbar_light = taskbar_light
        self.app_icon_shade: tuple[str, bool] | None = None   # (main theme, light taskbar)
        self.tray = Tray()
        self.tray.set_theme(themes.get(self.settings.theme_main, themes.DEFAULT_MAIN))
        self.tray.open_main_window.connect(self.open_main_window)
        self.tray.quit_requested.connect(self.quit)
        self.tray.menu_opening.connect(self.refresh_app_icon)
        self.tray.menu_opening.connect(self._fill_character_menu)
        self.tray.character_picked.connect(self.pick_character)
        self.tray.message_clicked.connect(self._notification_clicked)
        self.setup_waiting = False
        self._game_matcher: GameWindowMatcher | None = None
        """1.0.0.1: the first-start setup waits for the notification's click or the main window
        (PoE2 was in front at the start, so nothing opened over it)."""
        self.refresh_app_icon()
        # Windows' colours changed (Qt sees the apps' mode; the taskbar's usually changes with it)
        qt_app.styleHints().colorSchemeChanged.connect(self.refresh_app_icon)
        # Windows is ending the session (shutdown, restart, sign-out): save as quit would
        qt_app.commitDataRequest.connect(self._session_ending)

        from .loot_mode import LootMode
        self.loot = LootMode(self)   # loot mode (v0.51.0): off until the user's click
        self.window.loot_clicked.connect(self.toggle_loot)
        self.window.costs_clicked.connect(self.open_costs)
        self.loot_flow = None        # ui/loot_flow.LootFlow, built on the first loot press

        self.start_tracking()
        self.start_hotkeys()
        self.timer = QTimer(interval=POLL_MS)
        self.timer.timeout.connect(self.refresh)
        from . import collector
        collector.install()   # Python's cycle collector only on this thread (v0.62.1)
        self._collector_on = True

    @property
    def _jobs(self) -> list:
        """The worker threads running now (price requests, icons, PoB, the reads)."""
        return self.threads.running()

    # ---- lifecycle ----

    def show(self) -> None:
        self.start_catch_up()   # reads in the background; live tracking starts right after
        # v0.79.14 (the first-install test): the overlay stays hidden at every start, the
        # first one too, until the user shows it (Ctrl+Alt+O or Settings' "Show the overlay");
        # nothing opens it by itself. In memory only: the saved choice isn't rewritten
        self.settings.overlay_visible = False
        self.refresh()
        self.tray.show()
        self.timer.start()

    def quit(self) -> None:
        from .. import crashlog
        crashlog.watch_quit()        # a quit that doesn't end in 15 s leaves its stacks
        self._quitting = True        # the keyboard helper is never restarted from here on
        setup = getattr(self, "first_setup", None)   # the first-start setup (v0.79.20)
        if setup is not None:
            setup.close()
        self.loot.on = False         # nothing more is logged (the key goes with the hotkeys)
        self.stop_discord()          # Discord forgets the presence (at most 0.5 s)
        if self.loot_flow is not None:
            self.loot_flow.close()
        self._hook_restart.stop()
        self.timer.stop()
        self.festive.stop()
        if self._update_timer is not None:   # 1.0.5: the 10-minute update check ends too
            self._update_timer.stop()
        for name in ("rebuild_job", "catch_up_job", "character_scan_job"):   # nothing stored
            job = getattr(self, name)
            if job is not None:
                job.cancel()        # waited for below with the other jobs
                setattr(self, name, None)
        for job in self.name_scans.values():   # "Show again"'s reads: nothing stored
            job.cancel()
        self.name_scans = {}
        if self.main_window is not None:   # its timer must not read the closed store
            self.main_window.hide()
            self.main_window.timer.stop()
        if self.hotkeys is not None:
            self.hotkeys.close()   # unregisters every hotkey
            self.hotkeys = None
        if self.key_hook is not None and hasattr(self.key_hook, "close"):
            self.key_hook.close()  # the helper removes its hook and exits
            self.key_hook = None
        if self._copy_waiter is not None:
            self._copy_waiter.stop()
        if self._runeshape is not None:
            self._runeshape.close("quit")
        if self.price_window is not None:
            self.price_window.close_window()
        if self.regex_picker is not None:
            self.regex_picker.close_picker()
        if self.exchange_window is not None:
            self.exchange_window.close_window()
        if self.compare_windows is not None:   # every comparison window goes (memory only)
            self.compare_windows.quit()
        self._pob_idle.stop()
        self._pob_tasks.clear()
        if self._pob is not None:   # ends PoB's worker; a comparison in flight fails at once
            self._pob.close()       # and one about to start its worker never does
        # Every job is cancelled (it stops at its next step) and its handler dropped: it
        # never runs again, nothing more is written by it, no new job starts.
        self.threads.close()
        tasks = (self.names_task, self.trade_data_task, self.item_data_task,
                 self.regex_data_task)
        for task in tasks:
            task.close()
        # Saved before any wait (v1.0.0.8, review T-2): no worker thread can write the
        # database (its connection belongs to this thread) or the settings, and no handler
        # runs any more, so nothing waited for below can change what is saved here.
        self._save_point(force=True)   # kept as it was if the catch-up didn't finish
        if self.live is not None:
            self.live.close(close_store=False)
            self.live = None
        self.store.close()
        # Then the jobs are waited for, all together at most QUIT_WAIT_S (a request in
        # flight ends within its HTTP timeout, which can be longer); a job still running
        # after that ends with the process (main()).
        until = time.monotonic() + QUIT_WAIT_S
        left = self.threads.wait_closed(until)
        for task in tasks:
            left += task.wait_closed(until)
        self.jobs_left_running = getattr(self, "jobs_left_running", 0) + len(left)
        self._pob_job = self._search_job = self._icon_job = None
        self.tray.hide()
        for signal, slot in ((self.qt_app.styleHints().colorSchemeChanged, self.refresh_app_icon),
                             (self.qt_app.commitDataRequest, self._session_ending)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        if self._collector_on:   # the last app: Python's automatic collection again
            from . import collector
            self._collector_on = False
            collector.release()
        self.qt_app.quit()

    def _session_ending(self, _manager=None) -> None:
        """Windows is ending the session (v0.46.6, review D-1: a shutdown ended the app
        without its own quit, and up to 30 s of time counters were lost). Save now what a
        normal quit saves: the tracked session's time counters (`live.flush`, as
        `LiveTracking.close` does) and the settings. Nothing is closed or stopped: the user
        can still cancel the shutdown, and then the app simply goes on."""
        try:
            self.flush()
            self._take_point(force=True)   # where the next start catches up from
        except Exception:   # a save problem must not hold up Windows
            traceback.print_exc()
        try:
            self.settings.save(self.settings_path)
        except OSError:
            traceback.print_exc()

    # ---- tracking and hotkeys ----

    @property
    def tracker(self) -> Tracker | None:
        return self.live.tracker if self.live is not None else None

    def start_tracking(self) -> None:
        """(Re)start live tracking with the current settings. Replays the log tail (idempotent)."""
        if self.live is not None:
            self.live.close(close_store=False)
            self.live = None
        path = self.settings.resolve_client_txt()
        if path is None or not path.is_file():
            self.status = ("Client.txt not found: click to choose the game's log "
                           "(Settings → Tracking).")
            return
        tracker = Tracker(self.classifier, self.settings.my_characters,
                          timedelta(minutes=self.settings.idle_timeout_minutes))
        tracker.league = self.current_league()
        tracker.pause_in_hubs = self.settings.map_timer_pauses
        self.live = LiveTracking(path, tracker, self.store, unknown_areas=self.unknown_areas,
                                 current_character=self.settings.playing_as)
        self.status = ""
        self.start_character_scan(path)

    def _look_for_log(self) -> None:
        """No Client.txt yet (the game not installed, its drive not ready at the start):
        looked for again on the refresh tick, a chosen path every LOG_LOOK_S, the automatic
        search (the registry and Steam's files) every LOG_SEARCH_S. Found: tracking starts
        as at a start, with the catch-up."""
        now = self._note_clock()
        if self._log_looked_at is None:
            self._log_looked_at = now
        wait = LOG_LOOK_S if self.settings.client_txt else LOG_SEARCH_S
        if now - self._log_looked_at < wait:
            return
        self._log_looked_at = now
        self.start_tracking()
        if self.live is not None:
            self.start_catch_up()

    def start_hotkeys(self) -> None:
        """(Re)create the hotkeys from settings. They only exist while PoE2 is in front."""
        from ..hotkeys import copy as copy_keys   # Settings → Diagnostics (1.0.0.43)
        copy_keys.RELEASE_SECONDS = self.settings.copy_release_ms / 1000
        if self.hotkeys is not None:
            self.hotkeys.close()
            self.hotkeys = None
        self.hotkey_error = ""
        bindings = self.active_hotkey_bindings()
        optional = {"loot_copy": LOOT_KEY} if self.loot_key_enabled() else {}
        if not bindings and not optional:
            if hasattr(self, "loot"):
                self.loot.hotkeys_restarted()
            return
        try:
            # loot mode's Ctrl+Alt+C is in the table but registered only while loot mode
            # is on (v0.51.0, docs/loot.md)
            manager = HotkeyManager(self._backend(), GameWindowMatcher.from_file(), bindings,
                                    on_action=self._hotkey_action_done, hook=self.key_hook,
                                    optional=optional)
            manager.on_focus = self.festive.set_game_front
            self.hotkeys = HotkeyBridge(manager, self.qt_app)
            if manager.off:   # the window in front is still looked at
                self.hotkey_error = f"Hotkeys off: {manager.off}"
        except (ValueError, OSError) as exc:
            self.hotkey_error = f"Hotkeys off: {exc}"
            if hasattr(self, "loot"):
                self.loot.hotkeys_restarted()
            return
        if hasattr(self, "loot"):
            self.loot.hotkeys_restarted()

    def hotkey_bindings(self, settings: Settings | None = None) -> dict[str, str]:
        s = settings or self.settings
        return {"hideout": s.hotkey_hideout, "price_check": s.hotkey_price_check,
                "toggle_overlay": s.hotkey_toggle_overlay,
                "regex_picker": s.hotkey_regex_picker, "exchange": s.hotkey_exchange,
                "build_compare": s.hotkey_build_compare}

    def active_hotkey_bindings(self, settings: Settings | None = None) -> dict[str, str]:
        """The hotkeys the app listens for: those with a key and not Disabled (Settings →
        Hotkeys, v0.79.15). A disabled one isn't registered or hooked at all."""
        s = settings or self.settings
        off = set(s.hotkeys_off)
        return {a: k for a, k in self.hotkey_bindings(s).items() if k and a not in off}

    def hotkeys_not_offered(self) -> dict[str, str]:
        """{action: why} of the hotkeys this system can't do safely (the keys part's `not_offered`):
        their saved keys stay as they are and aren't used (1.0.19.3)."""
        try:
            return dict(getattr(self._backend(), "not_offered", {}))
        except OSError:   # no hotkeys at all: `hotkey_error` says why
            return {}

    def hotkey_notes(self) -> dict[str, str]:
        """{action: what the player should know about it on this system} (the keys part's
        `action_notes`)."""
        try:
            return dict(getattr(self._backend(), "action_notes", {}))
        except OSError:
            return {}

    def loot_key_enabled(self, settings: Settings | None = None) -> bool:
        return "loot_copy" not in (settings or self.settings).hotkeys_off

    def check_hotkey(self, action: str, text: str,
                     bindings: dict[str, str] | None = None, enabled: bool = True) -> str | None:
        """Problem with binding `action` to `text` (reserved, used, taken by another app).
        `bindings`: all actions' keys as they would be saved (default: the current ones).
        `enabled` False (a Disabled pill): the key is kept but never registered, so another
        app holding it is no problem; the tool's own rules still apply."""
        not_offered = self.hotkeys_not_offered()
        if action in not_offered:
            return None
        bindings = bindings if bindings is not None else self.hotkey_bindings()
        problem = check_binding(text, action, {a: key for a, key in bindings.items()
                                               if a not in not_offered})
        if problem or not text or not enabled:
            return problem
        if self.hotkeys is not None:
            manager = self.hotkeys.manager
        else:   # no hotkey active right now: probe with an empty manager
            manager = HotkeyManager(self._backend(), GameWindowMatcher(frozenset(), frozenset()), {})
        if not manager.is_key_free(text):
            return f"{text} is already used by another app. Choose another key."
        return None

    def _backend(self) -> Backend:
        if self.hotkey_backend is None:
            self.hotkey_backend = system.keys.backend()
        return self.hotkey_backend

    # ---- price check (Ctrl+D): one copy, one clipboard read, the price window ----

    def price_key_note(self) -> str:
        """The one-time note after the price key moved from Ctrl+Alt+D to Ctrl+D (1.0.0.41):
        its text for the first price window after the move, then never again (saved)."""
        if self.settings.price_key_moved != "note":
            return ""
        self.settings.price_key_moved = "done"
        try:
            self.settings.save(self.settings_path)
        except OSError:
            traceback.print_exc()
        return PRICE_KEY_NOTE

    def _hotkey_action_done(self, action: str, result) -> None:
        """Called by the hotkey manager right after an action ran from a key press."""
        if self._runeshape is not None:   # the price key closes its labels
            self._runeshape.hotkey_pressed(action)
        if action in ("price_check", "build_compare", "loot_copy"):
            if action == "price_check":
                self._price_key_pressed()
            elif (self.price_window is not None and self.price_window.reading
                  and self.price_window.isVisible()):   # its press's wait ends here
                self._price_copy_failed(PRICE_KEY_REPLACED)
            # result: CopyStarted (sequence number before). One waiter for both keys: one
            # read per press at most, and the text goes to this press's window only
            self.copy_waiter().start(result, action)
        elif action == "toggle_overlay":
            self.set_overlay_visible(not self.overlay_visible)
        elif action == "regex_picker":
            self.toggle_regex_picker()
        elif action == "exchange":
            self.toggle_exchange_window()

    def _price_key_pressed(self) -> None:
        """1.0.6.5 (the user's report: the price window flashed the previous item): a press
        while the window shows an item turns it to "Reading the item…" at once, in place,
        until this press's text (or its reason) arrives; an answer still on its way for the
        previous item (a search, Load more, an exchange price) is dropped from now on."""
        window = self.price_window
        if window is None or not window.isVisible():
            return   # hidden: the next item is filled in before it shows (fresh_show)
        self._price_generation += 1
        self._price_check = None
        self.price_item, self.price_text = None, ""
        window.show_reading()

    def copy_waiter(self):
        if self._copy_waiter is None:
            from ..hotkeys.qt_bridge import CopyWaiter
            self._copy_waiter = CopyWaiter(self._backend())
            self._copy_waiter.text_ready.connect(self.show_price_check)
            self._copy_waiter.failed.connect(self._price_copy_failed)
            self._copy_waiter.compare_ready.connect(self.show_build_compare)
            self._copy_waiter.compare_failed.connect(self._compare_copy_failed)
            self._copy_waiter.compare_fallback.connect(self.compare_fallback)
            self._copy_waiter.loot_ready.connect(self.loot_copied)
            self._copy_waiter.loot_failed.connect(self.loot_copy_failed)
        return self._copy_waiter

    # ---- an unidentified unique's picker (1.0.1.7, docs/price-checker.md) ----

    def unique_picture_links(self, names, base: str) -> dict[str, str]:
        """Each possible unique's picture link, as the Build page finds them (a link a trade
        search showed, on GGG's image server, else RePoE-fork's art path); local files
        only, nothing is sent."""
        from types import SimpleNamespace
        links = {}
        for name in names:
            try:
                links[name] = self.picture_link(SimpleNamespace(name=name, base=base,
                                                                rarity="Unique"))
            except (OSError, ValueError):
                links[name] = ""
        return links

    def pick_unique(self, name: str) -> None:
        """A click on a tile of the picker: this item is searched as that unique, with one
        search (a search and its one fetch of the cheapest listings, no automatic second
        page: `_search_done`), and the normal price view shows the result. Nothing else is
        searched; a second click (after "Choose another") is a second search."""
        from .price_view import pick_unique
        window, item = self.price_window, self.price_item
        if window is None or window.view is None or item is None or not window.view.picking:
            return
        try:
            pick_unique(window.view, name)
        except ValueError:
            return
        running = self._search_job is not None   # the unique picked before this one's
        window.show_view(window.view, self.pricing_league(), search_ready=not running)
        if running:
            window.set_search_state(False, False, "The previous search is still running.")
            window.results.show_notice("The previous search is still running: press Search "
                                       "when it has finished.", calm=True)
            return
        self._pick_search = True
        self.run_search()
        if self._search_job is None:   # not started (busy, league, contact): no flag left
            self._pick_search = False

    def choose_another_unique(self) -> None:
        """"Choose another": back to the picker; nothing is sent. The picked unique's search,
        still running or done, belongs to it alone: its listings never show again."""
        from .price_view import unpick_unique
        window = self.price_window
        if window is None or window.view is None:
            return
        self._price_generation += 1
        self._price_check = None
        unpick_unique(window.view)
        window.show_view(window.view, self.pricing_league(),
                         search_ready=self._search_job is None)
        self.update_budget()

    def show_price_check(self, text: str) -> bool:
        """`_show_price_check`; an error in it is written to error.log and said in the
        window, which would otherwise stay on "Reading the item…"."""
        try:
            return self._show_price_check(text)
        except Exception:
            traceback.print_exc()
            self._price_copy_failed(PRICE_CHECK_ERROR)
            return False

    def _show_price_check(self, text: str) -> bool:
        """Parse the copied text and show it in the price window. A text that isn't an item
        opens the window with "Not recognised: <its first line>" (v0.76.12; it closed the
        window before). True if an item was shown."""
        from ..items import ItemParseError, parse_item
        from .price_view import build_price_view
        try:
            item = parse_item(text)
        except ItemParseError:
            self._price_copy_failed(not_recognised(text))
            return False
        match = self.exchange_ids().match(item.base_type)
        if match is None and (catalogue := self.exchange_catalogue()) is not None:
            match = catalogue.match(item.base_type)   # an exchange item, id not known yet
        view = build_price_view(item, match, self.trade_stats(),
                                mods_ticked=self.settings.price_mods_ticked,
                                site=self.site_lists(),
                                req_level_ticked=self.settings.price_req_level_ticked)
        self._price_generation += 1
        self._price_check = None
        self._trade_update_note = False
        self.price_item, self.price_text = item, text
        if note := self.price_key_note():
            view.notes.insert(0, note)
        view.names_missing = self._needs_names(item, view)
        window = self.price_window_widget()
        busy = self._search_job is not None
        window.show_view(view, self.pricing_league(), search_ready=not busy)
        if busy:
            window.set_search_state(False, False, "The previous search is still running.")
        self.update_budget()
        if view.exchange is not None and view.exchange.known:
            self._start_exchange_price()   # this key press: at most the price download(s)
        return True

    def _needs_names(self, item, view) -> bool:
        """This item's price waits for the item names, which aren't there (1.0.20.8): one of the
        trade site's exchange items without its id, or, while that list isn't there either, a
        currency item."""
        if view.exchange is not None:
            return not view.exchange.known and self.names_missing()
        return (item.rarity == "Currency" and self.exchange_catalogue() is None
                and not self.exchange_ids().only_on_the_trade_site(item.base_type)
                and self.names_missing())

    # ---- Path of Building: the build comparison, Ctrl+Alt+B (section 4g) ----

    @property
    def compare_window(self):
        """The current build comparison window (unpinned; None before the first press)."""
        return self.compare_windows.current if self.compare_windows is not None else None

    @property
    def compare_text(self) -> str:
        """The current window's item text (read once for its press; '' = none)."""
        window = self.compare_window
        return window.item_text if window is not None else ""

    @property
    def compare_source(self) -> str:
        """Where the current window's text came from: copy (Ctrl+Alt+B), listing (a search
        result, v0.41.0), fallback (Ctrl+Alt+B's item already on the clipboard, v0.79.17)
        or paste (the Build page's field)."""
        window = self.compare_window
        return window.source if window is not None else "copy"

    def _new_compare_item(self, text: str, source: str, price: str = "", listing=None,
                          fill: dict | None = None, ticked=None):
        """The current window (pinned ones never change) gets a new item: its text, where
        it came from, its price and a new generation. `fill`: the upgrade search's runes
        and quality assumed for a listing (v0.47.0); `ticked`: the stat ids its search
        used (else the price window's)."""
        self._compare_generation += 1
        window = self.compare_window_widget()
        near, self._compare_near = self._compare_near, None
        if near is not None:            # a Compare click in the browser
            window.place_beside_browser(near)
        elif window.from_browser:       # anything else: the usual place and close rules
            window.leave_browser(self._compare_position())
        window.gen = self._compare_generation
        window.item_text, window.source = text, source
        window.listing = listing if source == "listing" else None
        window.listing_ticked = (() if window.listing is None else tuple(ticked)
                                 if ticked is not None else self.ticked_stat_ids())
        window.price = price
        window.fill = dict(fill) if fill and source == "listing" else None
        return window

    def show_build_compare(self, text: str, source: str = "copy", listing=None,
                           fill: dict | None = None, ticked=None) -> bool:
        """The build comparison key's copied text (read once for that press), or a listing's
        text (source "listing"), or an item copied elsewhere ("fallback": Ctrl+Alt+B's one
        read of the clipboard when its copy brought nothing; "paste": pasted into the Build
        page's field): the current compare window
        at once with the item's name, then the comparison on a worker thread. Pinned windows
        keep their items (v0.45.0). Never prices anything, never sends a request, never
        touches the price window; a price in the text or the listing is only shown. A
        listing isn't the user's item: no Equip. False if the text isn't an item (a copy
        press then shows "Not recognised: <first line>", v0.79.7; the other sources say so
        themselves)."""
        from ..items import ItemParseError, parse_item
        from ..items.parser import drop_invisible
        from ..pob.rules import item_class_of, load_rules, wearable
        from .compare_window import price_of_listing, price_of_text
        text = drop_invisible(text)   # no icon characters for PoB (1.0.15.34)
        try:
            item = parse_item(text)
        except ItemParseError:
            if source == "copy":
                self._compare_copy_failed(not_recognised(text))
            return False
        price = price_of_listing(listing) if listing is not None else price_of_text(text)
        window = self._new_compare_item(text, source, price, listing, fill, ticked)
        window.show_item(item.name or item.type_line or item.base_type, item.base_type, item.rarity)
        panel = window.build
        panel.set_equip_allowed(source != "listing")
        panel.set_working(None)
        if not self.settings.pob_build:
            panel.show_message("No build chosen: pick your Path of Building build on "
                               "the Build page.", heading="YOUR BUILD")
            return True
        if not wearable(item_class_of(text), load_rules()):
            what = item.item_class or "This"
            panel.show_message(f"{what} can't be worn: Path of Building compares only "
                               "equipment, jewels, flasks and charms.",
                               heading=self._pob_heading())
            return True
        comparer, problem = self.pob_comparer()
        if comparer is None:
            panel.show_message(f"{problem} Choose it on the Build page.",
                               error=True, heading=self._pob_heading())
            return True
        self.start_pob_compare(window)
        return True

    def compare_fallback(self, text: str) -> None:
        """Ctrl+Alt+B's copy brought nothing new within the wait, so the clipboard was read
        once anyway (v0.79.17, the first-install test): an item's text there is compared,
        the window saying "From your clipboard (not the item under the mouse)"; anything
        else is the usual "Nothing was copied" (the text is neither shown nor kept)."""
        from ..hotkeys.clipboard import NOTHING_COPIED
        from ..items import ItemParseError, parse_item
        try:
            parse_item(text)
        except ItemParseError:
            self._compare_copy_failed(NOTHING_COPIED)
            return
        self.show_build_compare(text, source="fallback")

    # ---- an item copied elsewhere: the Build page's paste field (v0.42.0) ----

    def compare_pasted(self, text: str) -> bool:
        """The Build page's "Paste an item" field: what the user pasted (Ctrl+V there). True
        if it was an item (the comparison opens); the page says so otherwise."""
        return bool(text.strip()) and self.show_build_compare(text, source="paste")

    # ---- search results compared with the build (v0.41.0, docs/pob-compare.md) ----

    def listings_comparable(self) -> bool:
        """A build is chosen and the price-checked item can be worn: the results offer
        "Compare with build" and "Compare all"."""
        from ..pob.rules import item_class_of, load_rules, wearable
        return bool(self.settings.pob_build) and bool(self.price_text) and wearable(
            item_class_of(self.price_text), load_rules())

    def compare_listing(self, listing, fill: dict | None = None, ticked=None) -> None:
        """A result row's "Compare with build": that listing in the compare window (opened
        without focus). Its text comes from the listing already fetched: no request, no
        clipboard. `fill`/`ticked`: from the Build page's upgrade search (v0.47.0)."""
        from .listing_compare import listing_item_text
        cached = None if fill or ticked is not None else self._listing_compares.get(listing.id)
        if cached is not None:      # only for the build it was worked out with (another
            comparer, _problem = self.pob_comparer()    # set or DPS skill, saved in PoB)
            if comparer is not None and cached[2] == comparer.state_key():
                self._show_listing_result(listing, *cached[:2])
                return
        from .compare_window import price_of_listing
        text, why = listing_item_text(listing.item)
        if why:
            window = self._new_compare_item("", "listing", price_of_listing(listing), listing)
            window.show_item(listing.item_name or listing.item_type, listing.item_type,
                             str(listing.item.get("rarity") or ""))
            window.build.set_equip_allowed(False)
            window.build.show_message(why, heading=self._pob_heading())
            return
        self.show_build_compare(text, source="listing", listing=listing, fill=fill,
                                ticked=ticked)

    def open_listing_compare(self, listing) -> None:
        """A click on a listing's build value: its full comparison (from Compare all's
        result when there is one, else calculated now)."""
        self.compare_listing(listing)

    def _show_listing_result(self, listing, text: str, payload) -> None:
        from ..items import parse_item
        from .compare_window import price_of_listing
        item = parse_item(text)
        window = self._new_compare_item(text, "listing", price_of_listing(listing), listing)
        window.show_item(item.name or item.type_line or item.base_type, item.base_type,
                         item.rarity)
        window.build.set_equip_allowed(False)
        result, info, outdated, working = payload
        window.show_result(result, self._pob_heading(info), outdated, working)

    def toggle_compare_all(self) -> None:
        """"Compare all" (only on its click): every listing shown, one after another, in the
        PoB task queue; "Stop" while it runs. Uses only the listings already fetched: no
        search, no fetch, no clipboard. A new search, a new item or closing the price
        window stops it."""
        if self._compare_all is not None:
            self.cancel_compare_all()
            return
        window = self.price_window
        if window is None or not self.listings_comparable():
            return
        from collections import deque
        from .listing_compare import comparable
        results = window.results
        listings = comparable(results.shown_listings())
        if not listings:
            return
        comparer, problem = self.pob_comparer()
        if comparer is None:
            results.show_notice(problem or "No build chosen: pick your Path of Building build "
                                "on the Build page.")
            return
        if comparer.newer_file():
            results.show_notice(f"You saved {comparer.build_path.name} in Path of Building "
                                "after equipping items here: press Ctrl+Alt+B on an item to "
                                "choose which one comparisons use.")
            return
        results.show_notice("")
        self._compare_all_gen += 1
        self._compare_all = {"gen": self._compare_all_gen, "queue": deque(listings),
                             "total": len(listings), "done": 0, "comparer": comparer}
        results.set_compare_all_state(True, 0, len(listings))
        self._compare_all_next(self._compare_all_gen)

    def cancel_compare_all(self, forget: bool = False) -> None:
        """Stops a running Compare all (its values so far stay shown); `forget` drops the
        results kept for the listings (they are gone)."""
        state, self._compare_all = self._compare_all, None
        self._compare_all_gen += 1
        if forget:
            self._listing_compares = {}
        if state is not None and self.price_window is not None:
            results = self.price_window.results
            results.set_compare_all_state(False)
            current = state.get("current")
            if current is not None and not forget:
                results.set_cell(current, None)

    def _compare_all_next(self, gen: int) -> None:
        from .listing_compare import listing_item_text
        from .result_view import BuildCell
        state = self._compare_all
        if state is None or state["gen"] != gen or self.price_window is None:
            return
        results = self.price_window.results
        while state["queue"]:
            listing = state["queue"].popleft()
            text, why = listing_item_text(listing.item)
            if why:
                results.set_cell(listing.id, BuildCell(problem=why))
                state["done"] += 1
                results.set_compare_all_state(True, state["done"], state["total"])
                continue
            break
        else:
            self._compare_all = None
            results.set_compare_all_state(False)
            return
        state["current"] = listing.id
        results.set_cell(listing.id, BuildCell(running=True))
        comparer = state["comparer"]

        def cancelled() -> bool:
            return gen != self._compare_all_gen

        def work():
            from ..pob.engine import outdated_warning
            key = comparer.state_key()
            result = comparer.compare(text, cancelled)
            loaded = comparer.loaded
            return (result, loaded.info if loaded is not None else None,
                    outdated_warning(comparer.pob_folder), comparer.working_state()), key

        self._pob_submit("compare_all", work,
                         lambda answer: self._compare_all_done(gen, listing, text, *answer),
                         lambda exc: self._compare_all_failed(gen, listing, exc))

    def _compare_all_done(self, gen: int, listing, text: str, payload, key) -> None:
        from .listing_compare import cell_of
        state = self._compare_all
        if state is None or state["gen"] != gen or self.price_window is None:
            return
        self._listing_compares[listing.id] = (text, payload, key)
        results = self.price_window.results
        results.set_cell(listing.id, cell_of(payload[0]))
        state["done"] += 1
        state["current"] = None
        results.set_compare_all_state(True, state["done"], state["total"])
        self._compare_all_next(gen)

    def _compare_all_failed(self, gen: int, listing, exc) -> None:
        from ..pob.client import PobError
        from ..pob.engine import Cancelled
        from .result_view import BuildCell
        state = self._compare_all
        if isinstance(exc, Cancelled) or state is None or state["gen"] != gen \
                or self.price_window is None:
            return
        results = self.price_window.results
        results.set_cell(listing.id, BuildCell(problem=f"Path of Building failed: {exc}"))
        if isinstance(exc, PobError) and exc.kind != "lua":   # PoB itself stopped: no more
            self.cancel_compare_all()
            results.show_notice(f"Compare all stopped: Path of Building failed ({exc}).")
            return
        state["done"] += 1
        state["current"] = None
        results.set_compare_all_state(True, state["done"], state["total"])
        self._compare_all_next(gen)

    def _compare_copy_failed(self, reason: str) -> None:
        """A build comparison press that gave no item (v0.79.7, like the price check's
        v0.76.12): the current comparison window opens with the plain reason (before, it
        closed and the press looked as if nothing happened). A comparison still running for
        the last item is left to finish unseen (a new generation); pinned windows and the
        price window are left alone."""
        window = self._new_compare_item("", "copy")
        window.show_item("No item")
        panel = window.build
        panel.set_equip_allowed(False)
        panel.set_working(None)
        panel.show_message(plain_reason(reason), heading="NOTHING TO COMPARE")

    def compare_windows_widget(self):
        """The comparison windows' manager, built on the first press."""
        if self.compare_windows is None:
            from .compare_window import CompareWindows
            manager = self.compare_windows = CompareWindows(
                self.settings.theme_ingame, position=self._compare_position,
                avoid=self._compare_avoid)
            manager.window_built.connect(self._wire_compare_window)
            manager.current_moved.connect(self._remember_compare_window)
            manager.recalc_requested.connect(self.start_pob_compare)
            manager.open_listing_requested.connect(self._open_window_listing)
            if self.price_window is not None:   # a press on a card doesn't close it
                self.price_window.outside_clicks.extra = manager.card_rects
        return self.compare_windows

    def compare_window_widget(self):
        """The current comparison window (built when there is none; pinned ones stay)."""
        return self.compare_windows_widget().current_window()

    def _compare_position(self) -> QPoint:
        from .compare_window import default_position
        x, y = self.settings.compare_window_x, self.settings.compare_window_y
        return QPoint(x, y) if x is not None and y is not None else default_position()

    def _compare_avoid(self) -> list:
        """What a newly pinned card keeps clear of besides the others: the open price window."""
        window = self.price_window
        return [window.frameGeometry()] if window is not None and window.isVisible() else []

    def _wire_compare_window(self, window) -> None:
        """A new comparison window's buttons. Each closure holds only a weak reference, so a
        closed window is really freed."""
        import weakref
        ref = weakref.ref(window)

        def target():
            w = ref()
            return w if w is not None and not w.gone else None

        def retry():
            w = target()
            if w is not None:
                self.start_pob_compare(w)

        def equip(slot):
            w = target()
            if w is not None and w.source != "listing":
                self.pob_equip(slot, w)

        self.festive.garland(window)
        build = window.build
        build.compare_clicked.connect(retry)
        build.equip_clicked.connect(equip)
        build.undo_clicked.connect(lambda: self.pob_working("undo"))
        build.reset_clicked.connect(lambda: self.pob_working("reset"))
        build.use_file_clicked.connect(lambda: self.pob_working("file"))
        build.keep_copy_clicked.connect(lambda: self.pob_working("keep"))
        build.set_more_open(self.settings.pob_more_open)
        build.more_toggled.connect(lambda on: self.set_pob(pob_more_open=bool(on)))

    def _remember_compare_window(self, pos: QPoint) -> None:
        """The current window was dragged: new current windows open there (pinned cards are
        never remembered: they live in memory only)."""
        self.settings.compare_window_x, self.settings.compare_window_y = pos.x(), pos.y()
        self.settings.save(self.settings_path)

    def pob_working_folder(self) -> Path:
        return Path(self.settings_path).parent / "pob"

    def pob_comparer(self):
        """(PobComparer or None, the problem). None with '' = no build set."""
        if not self.settings.pob_build:
            return None, ""
        if self._pob is not None:
            return self._pob, ""
        from ..pob.engine import PobComparer, check_pob_folder
        folder = self.settings.resolve_pob_folder()
        problem = check_pob_folder(folder)
        if problem:
            return None, problem + "."
        build = Path(self.settings.pob_build)
        from ..pob.builds import check_build_file
        problem = check_build_file(build)
        if problem:
            return None, problem.rstrip(".") + "."
        self._pob = PobComparer(folder, build, self.pob_working_folder(),
                                worker_factory=self.pob_worker_factory)
        self._pob.set_dps_choice(self.pob_dps_choice())
        self._pob.set_sets(self.pob_sets())
        self._pob.rank_mode = self.settings.pob_rank_mode
        return self._pob, ""

    def pob_sets(self) -> dict | None:
        """The Build page's item set, skill set and tree for the chosen build (None = the
        ones active in the PoB file)."""
        sets = self.settings.pob_build_sets.get(self.settings.pob_build)
        return dict(sets) if isinstance(sets, dict) and sets else None

    def pob_dps_choice(self) -> dict | None:
        """The Build page's DPS skill for the chosen build (None = PoB's main skill)."""
        choice = self.settings.pob_dps_skills.get(self.settings.pob_build)
        return dict(choice) if isinstance(choice, dict) else None

    def stop_pob(self) -> None:
        """Ends PoB's worker and forgets the comparer (a setting changed)."""
        self._pob_idle.stop()
        self.cancel_compare_all(forget=True)   # its comparer is going
        if self._pob is not None:
            self._pob.close()   # dropped: a comparison still running never starts a worker
            self._pob = None

    def _pob_heading(self, info=None) -> str:
        if info is None and self._pob is not None and self._pob.loaded is not None:
            info = self._pob.loaded.info
        if info is None:
            return f"YOUR BUILD  ·  {Path(self.settings.pob_build).stem}"
        who = " ".join(p for p in (f"level {info.level}" if info.level else "",
                                    info.ascendancy or info.class_name) if p)
        skill = info.main_skill
        loaded = self._pob.loaded if self._pob is not None else None
        if loaded is not None and loaded.info is info:
            if (loaded.summary or {}).get("dpsMode") == "full":
                skill = "Full DPS"
            elif (loaded.summary or {}).get("mainSkill"):
                skill = loaded.summary["mainSkill"]   # the Build page's DPS skill
        parts = [info.name, who, skill if skill != info.name else ""]
        return "YOUR BUILD  ·  " + "  ·  ".join(p for p in parts if p)

    def start_pob_compare(self, window=None) -> None:
        """Compares a window's item (its already-read text; the current window's when none is
        given, a pinned one's on its Recalculate) on a worker thread. PoB tasks run one at a
        time: a window's newer comparison replaces its own one still waiting, and an answer
        is dropped when the window shows another item or was closed."""
        window = self.compare_window if window is None else window
        if window is None or window.gone or not window.item_text:
            return
        comparer, problem = self.pob_comparer()
        if comparer is None:
            if problem:
                window.build.show_message(problem, error=True, heading=self._pob_heading())
            return
        if comparer.newer_file():   # saved again in PoB after items were equipped here: ask
            window.build.show_question(
                f"You saved {comparer.build_path.name} in Path of Building after equipping "
                "items here. Which should comparisons use?", self._pob_heading())
            return
        window.set_stale(False)   # calculated with the build as it is now
        window.build.show_running(
            "Calculating…" if comparer.running else
            "Loading Path of Building (a few seconds the first time)…", self._pob_heading())
        gen, text = window.gen, window.item_text
        fill = getattr(window, "fill", None)
        live = self._compare_live(window, gen)

        def cancelled() -> bool:   # another item in that window, or closed: not sent at all
            return not live()

        def work():
            from ..pob.engine import outdated_warning
            result = comparer.compare(text, cancelled, fill)
            loaded = comparer.loaded
            return (result, loaded.info if loaded is not None else None,
                    outdated_warning(comparer.pob_folder), comparer.working_state())

        self._pob_submit("compare", work, lambda payload: self._pob_done(live, payload),
                         lambda exc: self._pob_failed(live, exc), key=id(window))

    @staticmethod
    def _compare_live(window, gen: int):
        """() -> the window, while it still shows that item (None once it shows another or
        was closed for good). Holds only a weak reference: a closed window is freed."""
        import weakref
        ref = weakref.ref(window)

        def live():
            w = ref()
            return w if w is not None and not w.gone and w.gen == gen else None
        return live

    def pob_equip(self, slot: str, window=None) -> None:
        """'Equip': the current window's item into the working copy (userdata/pob), never
        the PoB file. Uses the text the press already read. A pinned window's own item may
        be equipped from its full view too (v0.46.1); a trade listing never."""
        comparer = self._pob
        window = self.compare_window if window is None else window
        if (comparer is None or window is None or window.source == "listing"
                or not window.item_text):
            return
        text = window.item_text
        live = self._compare_live(window, window.gen)
        window.build.show_running("Putting it into your working copy…", self._pob_heading())

        def done(state):
            from ..pob.view import slot_label
            here = live()   # a pinned window's Equip: the open current window is compared again
            self._pob_working_changed(state, compare=here is not self.compare_window,
                                      keep=here)
            w = live()
            if w is not None:
                w.build.show_equipped(
                    f"Equipped in {slot_label({'slot': slot})} of this tool's copy of your "
                    "build; the next comparisons count it. Your PoB file is unchanged.",
                    state, self._pob_heading())

        self._pob_submit("equip", lambda: comparer.equip(text, slot), done,
                         lambda exc: self._pob_failed(live, exc))

    def pob_working(self, action: str) -> None:
        """Undo, 'Reset to PoB file', or the answer when the PoB file is newer: 'file'
        (forget the working copy) or 'keep'. From the compare window or the Build page.
        Without a usable PoB folder the copy is changed directly."""
        comparer, _problem = self.pob_comparer()
        if comparer is None:
            working = self.pob_working_copy()
            if working is not None:
                build = Path(self.settings.pob_build)
                if action in ("reset", "file"):
                    working.reset()
                elif action == "keep" and working.applies_to(build):
                    working.keep(build)
                elif action == "undo" and working.applies_to(build):
                    working.undo()
                    if not working.has_changes:
                        working.reset()
            if self.main_window is not None:
                self.main_window.build_page.refresh_pob()
            return
        work = {"undo": comparer.undo_equip, "reset": comparer.reset_working,
                "file": comparer.reset_working, "keep": comparer.keep_working}[action]
        self._pob_submit(action, work, lambda state: self._pob_working_changed(state),
                         lambda exc: self._pob_failed(self._current_live(), exc))

    def pob_undo_slot(self, slot: str) -> None:
        """The Build page's Undo on one gear slot (the working copy; never the PoB file).
        Without a usable PoB folder the copy is changed directly (nothing to wait for)."""
        comparer, _problem = self.pob_comparer()
        if comparer is None:
            working = self.pob_working_copy()
            if working is not None:
                working.undo_slot(slot)
            if self.main_window is not None:
                self.main_window.build_page.refresh_pob()
            return
        self._pob_submit("undo_slot", lambda: comparer.undo_slot(slot),
                         lambda state: self._pob_working_changed(state),
                         lambda exc: self._pob_failed(self._current_live(), exc))

    def pob_working_copy(self):
        """The chosen build's working copy, read from its file (no PoB, no lock): for the
        Build page when PoB itself isn't usable. None without a build."""
        if not self.settings.pob_build:
            return None
        if self._pob is not None and self._pob.working is not None:
            return self._pob.working
        from ..pob.build_file import WorkingCopy
        return WorkingCopy(self.pob_working_folder(), Path(self.settings.pob_build))

    def pob_recalculate(self) -> None:
        """The Build page's Recalculate (only on that click): PoB's own numbers for the build
        as comparisons use it. Starts PoB's worker if it isn't running."""
        comparer, problem = self.pob_comparer()
        page = self.main_window.build_page if self.main_window is not None else None
        if comparer is None:
            self.pob_recalc_error = problem or "No build chosen."
            if page is not None:
                page.refresh_pob()
            return
        self.pob_recalc_error = ""
        if page is not None:
            page.set_recalculating(True)

        def done(result):
            self.pob_recalculated = result
            self._compare_build_changed()   # pinned cards: "Older build"
            if self.main_window is not None:
                self.main_window.build_page.set_recalculating(False)
                self.main_window.build_page.refresh_pob()

        def failed(exc):
            self.pob_recalc_error = f"Path of Building couldn't calculate the build: {exc}"
            if self.main_window is not None:
                self.main_window.build_page.set_recalculating(False)
                self.main_window.build_page.refresh_pob()

        self._pob_submit("recalc", comparer.recalculate, done, failed)

    def pob_recalc_for_now(self) -> dict | None:
        """The last Recalculate, if the build, copy, sets and DPS skill are still the same."""
        result = self.pob_recalculated
        if not result or self._pob is None:
            return None
        return result if result.get("key") == self._pob.state_key() else None

    def _pob_working_changed(self, state, compare: bool = True, keep=None) -> None:
        """The working copy changed: the Build page shows it, and the shown item is compared
        again with the build comparisons now use. `keep`: the window whose Equip it was."""
        self._listing_compares = {}   # Compare all's results were for the build before
        self._compare_build_changed(keep)
        if self.main_window is not None:
            self.main_window.build_page.refresh_pob(state)
        window = self.compare_window
        if (compare and window is not None and window.isVisible()
                and window.build.state != "hidden"):
            self.start_pob_compare(window)

    def _compare_build_changed(self, keep=None) -> None:
        """The build comparisons use changed: pinned cards say "Older build" (v0.45.0; they
        never calculate again by themselves). The current window is compared again by the
        caller where it was before."""
        if self.compare_windows is not None:
            self.compare_windows.mark_stale(keep)

    def _current_live(self):
        """() -> the current window while it shows the item it shows now."""
        window = self.compare_window
        if window is None:
            return lambda: None
        return self._compare_live(window, window.gen)

    def _pob_submit(self, kind: str, work, on_done, on_failed, key=None) -> None:
        """Queues a PoB task. A comparison replaces the same window's comparison still
        waiting (`key`: the window shows the newer one's state already)."""
        self._pob_idle.stop()
        if kind == "compare":
            from collections import deque
            self._pob_tasks = deque(t for t in self._pob_tasks
                                    if not (t[0] == "compare" and t[4] == key))
        self._pob_tasks.append((kind, work, on_done, on_failed, key))
        if self._pob_job is None:
            self._pob_next()

    def _pob_next(self) -> None:
        from PySide6.QtCore import Qt
        from .price_job import PriceJob
        if not self._pob_tasks:
            self._pob_arm_idle()
            return
        _kind, work, on_done, on_failed, _key = self._pob_tasks.popleft()
        job = PriceJob(lambda _report: work(), self._compare_generation)
        queued = Qt.ConnectionType.QueuedConnection
        job.done.connect(on_done, queued)
        job.failed.connect(on_failed, queued)
        self._pob_job = job
        if not self.threads.start(job, self._pob_finished):
            self._pob_job = None   # the app is quitting
            self._pob_tasks.clear()

    def _pob_done(self, live, payload) -> None:
        """A comparison's answer, for the window that still shows that item (else dropped)."""
        window = live()
        if window is None:
            return   # another item is shown there now, or it was closed
        result, info, outdated, working = payload
        window.show_result(result, self._pob_heading(info), outdated, working)

    def trade_busy_reason(self) -> str:
        """One trade job at a time (v0.48.3, review R-2): the price window's Search, Update
        trade data and Find upgrades' Search and Load 10 more all ask here before they
        start; since the merge of loot logging (v0.56.0) a loot search counts too, and loot
        mode's searches wait for a Find upgrades search (`LootFlow._search_problem`). A short text when one of them is running, else "". (Compare all sends no
        trade request: it compares listings already fetched.)"""
        wait = "try again when it has finished."
        if self.trade_data_task.running:
            return f"The trade data update is running: {wait}"
        if self.item_data_task.running and self._item_data_asks:   # its one request there
            return f"The item data update is running: {wait}"
        if self._search_job is not None:
            return f"A price check search is running: {wait}"
        if self._upgrade is not None and self._upgrade.search_job is not None:
            return f"A Find upgrades search is running: {wait}"
        if self.loot_flow is not None and self.loot_flow.searching:   # loot mode's search
            return f"A loot search is running: {wait}"
        return ""

    def upgrade_service(self):
        """The Build page's upgrade search (ui/upgrade_service.py), made on first use."""
        if self._upgrade is None:
            from .upgrade_service import UpgradeService
            self._upgrade = UpgradeService(self)
        return self._upgrade

    @staticmethod
    def pob_problem_text(exc) -> str:
        """A PoB task's failure in words (the comparison window's wording)."""
        from ..pob.client import PobError
        if isinstance(exc, PobError):
            return {
                "timeout": f"{exc} Try again starts it anew.",
                "crash": f"Path of Building stopped unexpectedly: {exc}",
                "lua": f"Path of Building couldn't calculate this item: {exc}",
                "closed": "Path of Building was stopped before it answered.",
            }.get(exc.kind, f"Path of Building couldn't start: {exc}")
        return f"Path of Building failed: {exc}"

    def _pob_failed(self, live, exc) -> None:
        from ..pob.client import PobError
        from ..pob.engine import Cancelled
        window = live()
        if window is None:
            return
        if isinstance(exc, Cancelled):
            if window.pinned and window.build.state == "running":
                window.set_stale(False, not_calculated=True)   # dropped: say so, offer it again
            return
        if isinstance(exc, PobError):
            text = {
                "timeout": f"{exc} Try again starts it anew.",
                "crash": f"Path of Building stopped unexpectedly: {exc}",
                "lua": f"Path of Building couldn't calculate this item: {exc}",
                "closed": "Path of Building was stopped before it answered.",
            }.get(exc.kind, f"Path of Building couldn't start: {exc}")
        else:
            text = f"Path of Building failed: {exc}"
        window.build.show_message(text, error=True, retry=True, heading=self._pob_heading())

    def _pob_finished(self, job) -> None:
        if self._pob_job is job:
            self._pob_job = None
        if self._pob is not None and self._pob.running:
            self._pob.last_used = time.monotonic()   # the keep-loaded time counts from here
        self._pob_next()   # the job itself is deleted by self.threads

    def _pob_arm_idle(self) -> None:
        """Build page "Keep Path of Building loaded for": one single-shot timer for the time
        left since PoB's last use (no polling). Never while a task runs or waits (it is armed
        again when they are done); Unlimited (0) = no timer, the worker ends with the app.
        A time already passed (the setting was shortened) stops the worker at once."""
        self._pob_idle.stop()
        comparer = self._pob
        if comparer is None or not comparer.running:
            return
        if self._pob_job is not None or self._pob_tasks:
            return
        minutes = float(self.settings.pob_idle_minutes)
        if minutes <= 0:
            return
        left = minutes * 60.0 - (time.monotonic() - comparer.last_used)
        if left <= 0:
            comparer.stop()
            return
        self._pob_idle.start(max(1, int(left * 1000)))

    def _pob_idle_stop(self) -> None:
        """The keep-loaded time passed since PoB's last use: its worker ends (the next
        comparison starts it again; a shown result stays in the window)."""
        if self._pob_job is not None or self._pob_tasks:
            return   # the timer starts again when the tasks are done
        if self._pob is not None:
            self._pob.stop()

    # ---- step 4: exchange prices and inline trade results (worker threads) ----

    def _run_job(self, work, on_progress, on_done, on_failed):
        from PySide6.QtCore import Qt
        from .price_job import PriceJob
        job = PriceJob(work, self._price_generation)
        gen = job.generation
        queued = Qt.ConnectionType.QueuedConnection   # emitted on the worker thread: the
        # handlers run on the UI thread (the job object lives there)
        job.progress.connect(lambda text: on_progress(gen, text), queued)
        job.done.connect(lambda result: on_done(gen, result), queued)
        job.failed.connect(lambda exc: on_failed(gen, exc), queued)
        self.threads.start(job)   # owned until finished and deleted (nothing once quitting)
        return job

    def _start_exchange_price(self) -> None:
        """Currency Exchange price for the shown exchange item, started by its key press
        (decided by the maintainer 2026-12-05): the last full hour, and on a miss the look-back."""
        import math
        from ..pricing.prices import CX_TABLE
        window = self.price_window
        ex = window.view.exchange
        league, problem = self.pricing_league(), self.league_problem()
        if problem:   # nothing is sent for a league that isn't there (v0.25.0)
            ex.message = problem
            window.update_exchange()
            return
        cache = self.price_cache()
        item_id = ex.exchange_id

        def work(report):
            def progress(done, total):
                report(f"Not traded in the last full hour: looking back, "
                       f"{done} of {total} earlier hours…")
            result = cache.exchange_price(
                item_id, league, on_progress=progress,
                on_wait=lambda s: report(f"Waiting for the exchange host: {math.ceil(s)} s…"))
            rates, _ = cache.table(league, CX_TABLE)   # the latest hour, already loaded
            return result, rates

        ex.message = "Getting the exchange price…"
        window.update_exchange()
        self._run_job(work, self._exchange_progress, self._exchange_done, self._exchange_failed)

    def _current_exchange(self, generation):
        window = self.price_window
        if (generation != self._price_generation or window is None or window.view is None
                or window.view.exchange is None):
            return None
        return window.view.exchange

    def _exchange_progress(self, generation, text: str) -> None:
        ex = self._current_exchange(generation)
        if ex is not None:
            ex.message = text
            self.price_window.update_exchange()

    def _exchange_done(self, generation, payload) -> None:
        import time
        from .price_view import fill_exchange
        ex = self._current_exchange(generation)
        if ex is None:
            return   # another item is shown now
        result, rates = payload
        cache = self.price_cache()
        fill_exchange(ex, result, rates, cache.config, time.time(), cache.config.lookback_hours)
        self.price_window.update_exchange()

    def _exchange_failed(self, generation, exc) -> None:
        from ..pricing.prices import NoExchangeData
        ex = self._current_exchange(generation)
        if ex is None:
            return
        if isinstance(exc, NoExchangeData):   # the league has no markets at all yet (v0.25.2)
            ex.message = f"{exc} Exchange ↗ opens the exchange page."
        else:
            ex.message = (f"No exchange price: {self._problem_text(exc)} "
                          f"Exchange ↗ opens the exchange page.")
        self.price_window.update_exchange()

    @staticmethod
    def _problem_text(exc) -> str:
        import math
        from ..pricing.http import ContactMissing
        from ..pricing.ratelimit import RateLimited
        if isinstance(exc, RateLimited):
            from .result_view import block_text
            wait = math.ceil(exc.retry_in)
            if exc.restricted:   # a 429, Retry-After or State (1.0.2.4: one calm text, the
                return block_text(exc.block_for,   # block's length, no countdown)
                                  getattr(exc, "suggests_careful", False))   # 1.0.7.1
            from ..pricing.ratelimit import WINDOW_REASONS
            from .result_view import PAUSE_TEXT, SPACING_TEXT   # 1.0.2.6: the same calm
            text = SPACING_TEXT if exc.hold in WINDOW_REASONS else PAUSE_TEXT   # words
            return (f"{text} Nothing was sent: the next search is possible in at most "
                    f"{wait} s.")
        if isinstance(exc, ContactMissing):
            return "set a contact in Settings first (it's sent with every price request)."
        if getattr(exc, "too_complex", False):
            return TOO_COMPLEX
        text = str(exc).strip() or exc.__class__.__name__
        return text if text.endswith(".") else text + "."

    def run_search(self) -> None:
        """Search button: one search + one fetch of the 10 cheapest listings for the
        window's current filters, on a worker thread (since 1.0.2.7 nothing more: the next 10
        come only from "Load 10 more"; v0.77.0 to 1.0.2.6 a second fetch followed when the
        limit had room). Only ever started by this click; never repeated or retried by
        itself."""
        import math
        import time
        from ..pricing.prices import CX_TABLE, PriceError
        from .enchant_listings import own_enchants
        from .rune_listings import limits as rune_limits
        window, item = self.price_window, self.price_item
        busy = self.trade_busy_reason()
        if busy and window is not None and self._search_job is None:   # another trade job
            window.results.show_notice(busy)
            return
        if (window is None or window.view is None or item is None
                or window.view.exchange is not None or self._search_job is not None
                or window.view.picking):   # an unidentified unique: a tile's click first
            return
        if self.loot_flow is not None and self.loot_flow.searching:   # loot mode's search
            window.results.show_notice("A loot search is running: press Search again when "
                                       "it has finished.")
            return
        league, problem = self.pricing_league(), self.league_problem()
        if problem:
            window.results.show_notice(problem)
            return
        if self.trade_blocked():   # 1.0.2.4: a picker's click or a stale press during a
            self._refused_generation = self._price_generation   # block: nothing starts;
            window.results.show_notice("")                       # the label says why
            self.update_budget()
            return
        if window.view.range_problem():   # 1.0.3.1: a level chip's min above its max
            window.results.show_notice(window.view.range_problem())
            return
        query = self._current_query()
        if query.finds_anything:   # a new item in none of the lists, nothing ticked
            window.results.show_notice(UNKNOWN_ITEM_TEXT, rich=True, calm=True)
            return
        key = (league, query.key())
        held = self._refused_left(key)
        if held > 0:   # fix/unknown-stat: never the same refused query within its hold
            from ..pricing.trade import LEAGUE_HELD_TEXT
            text = LEAGUE_HELD_TEXT if (league, None) in self._refused_until else REPEAT_TEXT
            window.results.show_placeholder("")
            window.results.show_notice(text.format(seconds=math.ceil(held)), calm=True)
            self.update_budget()
            return
        self._search_key = key
        self._rune_limits = rune_limits(window.view)
        self._own_enchants = own_enchants(window.view)
        trade, cache = self.trade_client(), self.price_cache()
        by = "price check: picker" if self._pick_search else "price check: Search"

        def work(report):
            def wait(seconds):   # Pacing: the click waits its turn (at most max_wait_seconds)
                self._search_wait_until = time.monotonic() + seconds
                report(f"Waiting {math.ceil(seconds)} s so as not to use up the trade "
                       f"site's limit…")
            check = trade.price_check(query, league, count=trade.config.fetch_batch,
                                      on_wait=wait, by=by)
            try:   # rates to convert the prices: the cached hour, or one download
                rates, _ = cache.table(league, CX_TABLE, on_wait=wait)
            except PriceError:
                rates = None
            return check, rates

        window.set_search_state(True)
        window.results.show_notice("")
        window.results.show_progress("Searching the trade site…")
        self._search_job = self._run_job(work, self._search_progress, self._search_done,
                                         self._search_failed)

    def _search_progress(self, generation, text: str) -> None:
        if self.price_window is not None and generation == self._price_generation:
            self.price_window.results.show_progress(text)
        self.update_budget()   # the countdown on the button

    def _search_finished(self, generation) -> bool:
        """Re-enable Search; True if the result belongs to the item shown now."""
        self._search_job = None
        self._search_wait_until = 0.0
        window = self.price_window
        if window is None:
            return False
        current = generation == self._price_generation
        if window.view is not None and window.view.exchange is None:
            window.set_search_state(False, True)
        self.update_budget()
        return current

    def trade_blocked(self, kind: str | None = None) -> bool:
        """1.0.2.4: True while no trade request may start: the site's block (any kind), or
        a hold longer than a click waits (for a Search: search and fetch; else `kind`), or
        any hold from the server's count (1.0.2.6) or the request window (1.0.2.8)."""
        from ..pricing.ratelimit import WINDOW_REASONS
        from ..pricing.trade import search_hold
        limiter, config = self.trade_limiter()
        if limiter.block()[0] > 0:
            return True
        wait, reason = limiter.hold(kind) if kind else search_hold(limiter)[:2]
        return wait > config.max_wait_seconds or (
            (reason == "shared" or reason in WINDOW_REASONS) and wait > 0)

    def update_budget(self) -> None:
        """The one source of the price window's trade state (1.0.2.4): the label under
        Search (the budget, or the site's block or our pause, without numbers) and the
        Search button (disabled with the time left while blocked, or a waiting Search's
        countdown), both from the limiter. Refreshed by a 1 s timer only while the price
        window shows a trade item and has something to show; stopped otherwise. Never sends
        anything: when a block ends, "Press Search to try again." appears under a refused
        Search and the user presses Search."""
        import math
        import time
        from .result_view import TRY_AGAIN, budget_view
        window = self.price_window
        needed = False
        if (window is not None and window.isVisible() and window.view is not None
                and window.view.exchange is None):
            from ..pricing.trade import search_hold, search_usage
            limiter, config = self.trade_limiter()
            view = budget_view(search_usage(limiter), search_hold(limiter)[:2],
                               config.pacing, config.max_wait_seconds, limiter.block()[1],
                               limiter.window_usage(), config.request_window.space_from,
                               limiter.careful, limiter.unknown_scope_for() > 0)
            window.set_budget(view.text, view.level)
            needed = bool(view.text)
            held = self._shown_query_held()   # fix/unknown-stat: a refused query's minute
            wait = max(view.wait if view.blocked else 0.0, held)
            needed = needed or held > 0
            window.set_search_blocked(math.ceil(wait)
                                      if wait > 0 and self._search_job is None else 0)
            if view.blocked != self._shown_blocked:   # "Load N more" only when it may go
                self._shown_blocked = view.blocked
                if self._search_job is None:
                    self._more_state()
            if not view.blocked and self._refused_generation is not None:
                if (self._refused_generation == self._price_generation
                        and self._search_job is None and not window.results.has_results):
                    window.results.show_placeholder(TRY_AGAIN)
                self._refused_generation = None
            if self._search_job is not None:
                left = self._search_wait_until - time.monotonic()
                if left > 0:
                    window.set_search_countdown(math.ceil(left))
                    needed = True
                elif window.search_button.text().startswith("Waiting"):
                    window.set_search_state(True)   # its turn came: "Searching…"
        timer = self._pace_timer
        if needed and timer is None:
            timer = self._pace_timer = QTimer(interval=1000)
            timer.timeout.connect(self.update_budget)
        if timer is not None:
            if needed and not timer.isActive():
                timer.start()
            elif not needed and timer.isActive():
                timer.stop()

    def _search_done(self, generation, payload) -> None:
        from datetime import datetime, timezone
        from .result_view import converter, estimate_text, result_rows
        self._pick_search = False
        if not self._search_finished(generation):
            return
        check, rates = payload
        if not check.from_cache:   # each item's picture link (only the link and its name)
            self.icon_links().remember(listing.item for listing in check.listings)
        config = self.price_cache().config
        catalogue = self.exchange_catalogue()
        names = catalogue.currencies if catalogue is not None else {}
        rows = result_rows(check.listings, datetime.now(timezone.utc),
                           converter(rates, config, names), self._rune_check(),
                           self._enchant_check())
        self.price_window.results.show_results(check.search.total, rows,
                                               estimate_text(rows, rates, config),
                                               cached=check.from_cache)
        self.price_window.results.set_compare_available(self.listings_comparable())
        self._price_check, self._price_rates = check, rates
        self._more_state()   # 1.0.2.7: the next 10 only on "Load 10 more"

    def _rune_check(self):
        """What a listing has without its runes when it passes the shown search only with
        them (1.0.15.36, ui/rune_listings.py); None with the Runes switch on or not shown."""
        from .rune_listings import only_with_runes
        limits, stats = self._rune_limits, self.trade_stats()
        return (lambda listing: only_with_runes(listing.item, limits, stats)) if limits else None

    def _enchant_check(self):
        """Another enchant a found listing has, when the site can't search the item's own by
        its name (1.0.16.45, ui/enchant_listings.py); None for every other search."""
        from .enchant_listings import other_enchant
        own = self._own_enchants
        return (lambda listing: other_enchant(listing.item, own)) if own else None

    # ---- more listings of the shown search (v0.77.0) ----

    def _more_state(self, problem: str = "") -> None:
        """The line under the listings (how many are shown, or why nothing more comes) and
        the "Load 10 more" button at the end of the list (v0.79.16; since 1.0.2.10 it says
        only how many listings a click loads: the line above it gives the totals)."""
        window, check = self.price_window, self._price_check
        if window is None or check is None:
            return
        import html
        from .result_view import missing_note
        results = window.results
        shown, total = len(results.result_rows), check.search.total
        batch = self.trade_client().config.fetch_batch
        # 1.0.4.2: fetched ids that brought no listing (sold or taken down since the search)
        # are said in one line, so "Showing 8 of 246" adds up with the 10 fetched
        gone = missing_note(check.missing)

        def line(text: str) -> str:
            return f"{text}. {gone}" if gone else text

        if problem:
            results.set_more(f"{html.escape(problem, quote=False)} "
                             "<a href='more'>Try again</a>", True)
        elif check.more and self.trade_blocked("fetch"):   # 1.0.2.4: no button during a
            results.set_more(line(f"Showing {shown} of {total:,}"), False)   # block
        elif check.more:   # v0.79.16: a button at the end of the list, never a scroll
            results.set_more(line(f"Showing {shown} of {total:,}"), True,
                             f"Load {min(batch, check.more)} more")
        elif total > check.fetched and check.fetched:
            results.set_more(f"Showing {shown}: the trade site sends only the first "
                             f"{check.fetched} of {total:,}. Narrow the search for the rest."
                             + (f" {gone}" if gone else ""), False)
        elif shown >= batch:
            results.set_more(line(f"All {shown} listings shown"), False)
        else:
            results.set_more(gone, False)
        if self._filters_changed():   # while the search or the "Load 10 more" ran, or
            results.mark_stale()      # before a block's end offered the next ten again

    def _filters_changed(self) -> bool:
        """The price window's filters no longer make the search whose listings are shown."""
        from ..pricing.query_builder import RangeError
        try:
            return self._search_key != (self.pricing_league(), self._current_query().key())
        except RangeError:
            return True

    def load_more_listings(self) -> bool:
        """The next listings of the shown search, one fetch of 10, on a worker thread, only
        from the user's click on "Load 10 more" (or "Try again"; since 1.0.2.7 never by
        itself after a Search). The limit is waited for (at most max_wait_seconds) like a
        Search; a longer wait or a 429 is shown, never retried by itself. True if a fetch was
        started."""
        import math
        import time
        window, check = self.price_window, self._price_check
        if (window is None or check is None or not check.more or self._search_job is not None
                or window.view is None or window.view.exchange is not None):
            return False
        if self.trade_blocked("fetch"):   # 1.0.2.4: nothing starts during a block
            self.update_budget()
            return False
        trade = self.trade_client()
        count = trade.config.fetch_batch

        def work(report):
            def wait(seconds):
                self._search_wait_until = time.monotonic() + seconds
                report(f"Waiting {math.ceil(seconds)} s so as not to use up the trade "
                       f"site's limit…")
            return trade.fetch_more(check, count, on_wait=wait, by="price check: Load more")

        window.set_search_state(True)
        window.results.set_more(f"Loading {min(count, check.more)} more…", False)
        self._search_job = self._run_job(work, self._more_progress, self._more_done,
                                         self._more_failed)
        return True

    def _more_progress(self, generation, text: str) -> None:
        if self.price_window is not None and generation == self._price_generation:
            self.price_window.results.set_more(text, False)
        self.update_budget()

    def _more_done(self, generation, payload) -> None:
        from datetime import datetime, timezone
        from .result_view import converter, estimate_text, result_rows
        if not self._search_finished(generation) or self._price_check is None:
            return
        check, new = payload
        self._price_check = check
        if new:
            self.icon_links().remember(listing.item for listing in new)
            config = self.price_cache().config
            catalogue = self.exchange_catalogue()
            names = catalogue.currencies if catalogue is not None else {}
            rows = result_rows(new, datetime.now(timezone.utc),
                               converter(self._price_rates, config, names),
                               self._rune_check(), self._enchant_check())
            results = self.price_window.results
            everything = results.result_rows + rows
            results.append_results(rows, estimate_text(everything, self._price_rates, config))
            results.set_compare_available(self.listings_comparable())
        self._more_state()

    def _more_failed(self, generation, exc) -> None:
        from ..pricing.ratelimit import RateLimited
        if not self._search_finished(generation) or self._price_check is None:
            return
        if isinstance(exc, RateLimited):   # 1.0.2.4: the label under Search says why, and
            self._more_state()              # Load more comes back when the wait is over
            return
        self._more_state(f"Couldn't load more: {self._problem_text(exc)}")

    def _search_failed(self, generation, exc) -> None:
        self._pick_search = False
        if not self._search_finished(generation):
            return
        from ..pricing.ratelimit import RateLimited
        from .result_view import TRY_AGAIN
        results = self.price_window.results
        if isinstance(exc, RateLimited) and self.trade_blocked():   # 1.0.2.4: one
            results.show_notice("")   # message, one countdown, both from the trade limiter
            results.show_placeholder("")   # (update_budget); "Press Search to try again."
            # only once the wait is over (another host's limit keeps the notice below)
            self._refused_generation = generation
            self.update_budget()
            return
        if getattr(exc, "rejected", False):   # fix/unknown-stat: the site's own refusal
            self._search_rejected(exc)
            return
        from ..pricing.trade import RefusedRecently
        if isinstance(exc, RefusedRecently):   # 1.0.6.2: the client's hold, nothing sent
            results.show_placeholder("")
            results.show_notice(str(exc), calm=True)
            self.update_budget()
            return
        results.show_placeholder(TRY_AGAIN)
        prefix = "" if getattr(exc, "too_complex", False) else "Search failed: "
        results.show_notice(prefix + self._problem_text(exc), voice_key="lost")

    def _search_rejected(self, exc) -> None:
        """The trade site refused the Search itself (a 4xx other than 429; fix/unknown-stat).
        GGG counts every 4xx toward a threshold that can restrict access, so this exact
        query can't be sent again for REFUSED_HOLD_SECONDS (Search shows the countdown while
        the window's filters make that query; a changed search goes at once), and nothing
        invites it: no "Press Search to try again", only the site's reason. An unknown stat
        is named and its row highlighted, never unticked (a valid stat was refused for about
        half a minute: docs/price-checker.md); refused again more than UPDATE_OFFER_SECONDS
        after the first time, the notice offers Update trade data (one click). A refusal that
        names no mod and isn't "too complex" may be the league's (ended, renamed): every
        search of that league is held, with the same offer (1.0.15.15)."""
        import html
        import time
        window = self.price_window
        now = time.monotonic()
        if self._search_key is not None:
            self._refused_until[self._search_key] = now + REFUSED_HOLD_SECONDS
            if exc.holds_league:
                self._refused_until[(self._search_key[0], None)] = now + REFUSED_HOLD_SECONDS
        window.results.show_placeholder("")
        stat = exc.unknown_stat
        if stat:
            names = window.mark_refused(stat)
            stats = self.trade_stats()
            name = (names[0] if names
                    else (stats.texts_by_id.get(stat) if stats is not None else None) or stat)
            first = self._stat_first_refused.setdefault(stat, now)
            text = html.escape(UNKNOWN_STAT_TEXT.format(name=name), quote=False)
            if now - first > UPDATE_OFFER_SECONDS:
                text += UNKNOWN_STAT_AGAIN
            window.results.show_notice(text, rich=True, calm=True)
        elif exc.too_complex:
            window.results.show_notice(TOO_COMPLEX, calm=True)
        else:
            said = f"HTTP {exc.status}"
            if exc.site_message.strip():
                said += f": {exc.site_message.strip().rstrip('.')}"
            window.results.show_notice(
                REJECTED_TEXT.format(said=html.escape(said, quote=False)), rich=True, calm=True)
        self.update_budget()   # the countdown on Search

    def _refused_left(self, key) -> float:
        """Seconds until a refused query (league, query key) may be sent again, or any query
        of its league while that is held; 0 if it may. Ended holds are dropped."""
        import time
        now = time.monotonic()
        for k in [k for k, until in self._refused_until.items() if until <= now]:
            del self._refused_until[k]
        return max(0.0, self._refused_until.get(key, 0.0) - now,
                   self._refused_until.get((key[0], None), 0.0) - now)

    def _shown_query_held(self) -> float:
        """The hold left on the query the price window's filters make now (0: none)."""
        from ..pricing.query_builder import RangeError
        window = self.price_window
        if (not self._refused_until or window is None or window.view is None
                or self.price_item is None or window.view.picking
                or window.view.exchange is not None):
            return 0.0
        try:
            query = self._current_query()
        except RangeError:
            return 0.0
        return self._refused_left((self.pricing_league(), query.key()))

    def _update_trade_from_window(self) -> None:
        """The price window's "Update trade data" link (its own click): the same update as
        Settings; its progress is shown in the window's notice."""
        problem = self.start_trade_data_update()
        if self.price_window is None:
            return
        if problem:
            self.price_window.results.show_notice(problem)
            return
        self._trade_update_note = True
        self._trade_update_shown()

    def _trade_update_shown(self) -> None:
        window = self.price_window
        if not self._trade_update_note or window is None:
            return
        task = self.trade_data_task
        if task.running:
            text = f"Updating trade data: {task.text}" if task.text else "Updating trade data…"
        else:
            self._trade_update_note = False
            text = ("Trade data updated. Press the price-check key on the item again to "
                    "search with the new list." if task.ok else task.text)
        window.results.show_notice(text, voice_key="remembers" if task.running else "")

    # ---- item icons for the result tooltip (only when a row is hovered) ----

    def icon_loader(self):
        if self._icons is None:
            from ..pricing.http import user_agent
            from ..pricing.icons import IconCache, IconConfig, IconLoader
            from ..pricing.names_update import pictures_transport
            config = IconConfig.from_file()
            cache = IconCache(Path(self.settings_path).parent / "icon_cache",
                              config.cache_max_bytes, config.cache_max_files)
            # RePoE pictures only with pictures=True: the Build page's Load pictures click,
            # and a shown unidentified-unique picker (1.0.1.7)
            self._icons = IconLoader(self._transport(),
                                     lambda: user_agent(self.settings.trade_contact),
                                     cache, config, picture_transport=pictures_transport)
        return self._icons

    def request_icon(self, url: str, tooltip, pictures: bool = False) -> None:
        """A result row was hovered: its icon (or a socketed rune's) from the disk cache, or
        one download on a worker thread (one at a time; icons of an item no longer hovered
        are skipped unsent, and nothing starts once the tooltip is gone). Called only from
        the hover, and with pictures=True (RePoE pictures allowed) only from the Build
        page's Load pictures click and for a shown unidentified-unique picker (1.0.1.7)."""
        from ..pricing.icons import IconError
        try:
            data = self.icon_loader().cached(url, pictures)
        except IconError:   # not an icon URL on the image CDN: nothing is sent
            tooltip.set_icon(url, None)
            return
        if data is not None:
            tooltip.set_icon(url, data)
            return
        self._icon_wanted = [(u, t, p) for u, t, p in self._icon_wanted
                             if t.wants(u) and u != url] + [(url, tooltip, pictures)]
        if self._icon_job is None:
            self._next_icon()

    def _next_icon(self) -> None:
        from PySide6.QtCore import Qt
        from .price_job import PriceJob
        loader = self.icon_loader()
        while self._icon_wanted:
            url, tooltip, pictures = self._icon_wanted.pop(0)
            if not tooltip.wants(url):
                continue   # for an item no longer hovered: never sent
            data = loader.cached(url, pictures)   # e.g. the same rune twice, just loaded
            if data is None:
                break
            tooltip.set_icon(url, data)
        else:
            return
        job = PriceJob(lambda report: loader.download(url, pictures), self._price_generation)
        queued = Qt.ConnectionType.QueuedConnection
        job.done.connect(lambda data: tooltip.wants(url) and tooltip.set_icon(url, data), queued)
        job.failed.connect(lambda exc: self._icon_failed(url, tooltip, exc), queued)
        self._icon_job = job
        if not self.threads.start(job, self._icon_finished):
            self._icon_job = None   # the app is quitting
            self._icon_wanted = []

    # ---- item pictures on the Build page (v0.34.0) ----

    def icon_links(self):
        """The picture links trade searches have shown (userdata/icon_links.json); the saved
        format-check fetches in samples/trade_fetch are read once for theirs. A local file:
        nothing is sent."""
        if self._icon_links is None:
            from ..pricing.icon_links import IconLinks
            from ..pricing.icons import IconConfig
            links = IconLinks(Path(self.settings_path).parent / "icon_links.json",
                              IconConfig.from_file())
            links.read_samples(self.samples_dir / "trade_fetch")
            self._icon_links = links
        return self._icon_links

    def item_pictures(self):
        """RePoE's picture paths (userdata/item_pictures.json, written by Update item
        names); a local file: nothing is sent."""
        if self._item_pictures is None:
            from ..pricing.item_pictures import ItemPictures
            self._item_pictures = ItemPictures(Path(self.settings_path).parent
                                               / "item_pictures.json")
        return self._item_pictures

    def picture_link(self, item) -> str:
        """A build item's picture link (a unique by its name, others by base type): the
        one a trade search showed (GGG's image server), else RePoE's (v0.37.0), or ''."""
        return (self.icon_links().link(item.name, item.base, item.rarity)
                or self.item_pictures().link(item.name, item.base, item.rarity))

    def cached_picture(self, url: str):
        """The picture's bytes if the icon cache has it; never downloads."""
        from ..pricing.icons import IconError
        try:
            return self.icon_loader().cached(url, pictures=True)
        except IconError:
            return None

    def load_pictures(self, urls, target) -> None:
        """The Build page's "Load pictures" click: the pictures not cached yet, through the
        icon loader's queue (one download at a time, the same checks as the result
        tooltip's icons; RePoE's pictures with the picture pause between them, 0.3 s, and
        stopped by a 429 / 503). Each picture is shown as it arrives. Called only from
        that click."""
        for url in urls:
            self.request_icon(url, target, pictures=True)

    def _icon_failed(self, url: str, tooltip, exc) -> None:
        """A download failed: no picture for it. A rate limit (RePoE answered 429 / 503, or
        its Retry-After still lasts) stops the Build page's whole batch: the rest of it is
        dropped unsent and the page says why (v0.39.1)."""
        from ..pricing.ratelimit import RateLimited
        stop = getattr(tooltip, "stop", None)
        if isinstance(exc, RateLimited) and stop is not None:
            self._icon_wanted = [w for w in self._icon_wanted if w[1] is not tooltip]
            stop(str(exc))
        elif tooltip.wants(url):
            tooltip.set_icon(url, None)

    def _icon_finished(self, job) -> None:
        self._icon_job = None      # the job itself is deleted by self.threads
        self._next_icon()   # the next icon of the hovered item, if it still shows

    def _price_copy_failed(self, reason: str) -> None:
        """A price-check press that gave no item (v0.76.12): the window opens with the plain
        reason (before, it closed, and the press looked as if nothing happened)."""
        self._price_generation += 1   # a running price download's answer is for the old item
        self._price_check = None
        self.price_item, self.price_text = None, ""
        from .. import screen
        from ..hotkeys.clipboard import NOTHING_COPIED
        if self.runeshape_wanted(reason):
            window = self.price_window
            if window is not None and window.reading:   # no item for it to read (1.0.6.5)
                window.close_window()
            self.runeshape().press(reason)   # one picture instead (docs/remnant-ocr.md)
            return
        if reason == NOTHING_COPIED:
            from .runeshape import readers_off
            said = f"{reason}."
            if screen.missing():   # nothing else to look at
                hint = getattr(self._backend(), "nothing_copied_hint", None)
                said = " ".join(filter(None, (NO_ITEM, hint() if hint is not None else "")))
            reason = "\n".join(filter(None, (said, readers_off(self.settings))))
        self.price_window_widget().show_problem(plain_reason(reason), self.pricing_league(),
                                                note=self.price_key_note())

    def runeshape_wanted(self, reason: str) -> bool:
        """The Runeshape check's one condition (1.0.1.22, CLAUDE.md section 1 "Screen"; the
        Ritual window's prices are part of it, docs/ritual-prices.md): a setting is on, PoE2 is in front (1.0.1.32; the capture checks it again), and this
        press of the price key, whatever it is set to, copied nothing and read nothing (the
        clipboard's change counter never moved), so a press reads the clipboard or the
        screen, never both. Otherwise the usual "nothing copied" message shows."""
        from .. import screen
        from ..hotkeys.clipboard import NOTHING_COPIED
        hotkeys = self.hotkeys
        in_front = hotkeys is not None and bool(hotkeys.manager.game_focused)
        return (not screen.missing()
                and (bool(self.settings.runeshape_read) or bool(self.settings.ritual_read))
                and reason == NOTHING_COPIED and in_front
                and self._copy_waiter is not None and self._copy_waiter.last_reads == 0)

    def runeshape(self):
        if self._runeshape is None:
            from .runeshape import RuneshapeCheck
            self._runeshape = RuneshapeCheck(self)
        return self._runeshape

    def trade_stats(self):
        """The trade site's stat lists (userdata/trade_data/stats.json), loaded on the first
        price check after they were downloaded; None while they aren't."""
        if self._trade_stats is None:
            from ..pricing.stat_match import TradeStats
            path = self.trade_data_dir / "stats.json"
            if path.is_file():
                try:
                    self._trade_stats = TradeStats.from_file(path)
                    self._trade_stats.manual = self.manual_matches()
                except (OSError, ValueError) as exc:
                    print(f"price check: can't read {path} ({exc})", file=sys.stderr)
        return self._trade_stats

    def trade_url(self) -> str | None:
        """The browser link for the price window's current state (Trade / Exchange button).
        Builds the query from the ticked rows and chips; sends nothing."""
        window, item = self.price_window, self.price_item
        if window is None or window.view is None or item is None or window.view.picking:
            return None
        league = self.pricing_league()
        if self.league_problem():
            return None
        if window.view.exchange is not None:
            return self.trade_client().exchange_url(league)
        if window.view.range_problem():   # 1.0.3.1: never a search with min above max
            return None
        query = self._current_query()
        if query.finds_anything:
            return None
        return self.trade_client().open_in_browser_url(query, league)

    def _current_query(self):
        """The trade query for the price window's current rows, chips and buyout mode."""
        from ..pricing.query_builder import build_query
        from ..pricing.stat_match import MatchingRules
        stats = self.trade_stats()
        rules = stats.rules if stats else MatchingRules.from_file()
        return build_query(self.price_item, self.price_window.view, rules,
                           self.price_window.results.status,
                           collapse=self.settings.price_collapse_accounts)

    def open_trade(self) -> None:
        """Trade / Exchange button: open the link in the user's browser (the browser, not
        this tool, then talks to the trade site)."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        url = self.trade_url()
        if url:
            QDesktopServices.openUrl(QUrl(url))
        elif self.price_window is not None and self.league_problem():
            self.price_window.results.show_notice(self.league_problem())
        elif (self.price_window is not None and self.price_window.view is not None
              and self.price_window.view.range_problem()):
            self.price_window.results.show_notice(self.price_window.view.range_problem())
        elif (self.price_window is not None and self.price_window.view is not None
              and not self.price_window.view.picking and self.price_item is not None
              and self._current_query().finds_anything):
            self.price_window.results.show_notice(UNKNOWN_ITEM_TEXT, rich=True, calm=True)

    # ---- one listing on the trade site (v0.46.0, pricing/listing_link.py) ----

    def ticked_stat_ids(self) -> tuple[str, ...]:
        """The stat ids of the price window's ticked rows (plain stats: no property filters,
        "at least one of" groups or "Allocates" options, whose value on a listing isn't
        certain)."""
        window = self.price_window
        view = window.view if window is not None else None
        if view is None or view.exchange is not None:
            return ()
        out = []
        for row in view.rows:
            stat = row.search_id or ""
            if (row.enabled and row.searchable and row.filter is None and not row.count_group
                    and stat and "|" not in stat):
                out.append(stat)
        return tuple(out)

    def listing_trade_url(self, listing, ticked=()) -> str | None:
        """The address that finds only this listing on the trade site (its seller, base,
        unique name, item level, corrupted state and the exact values of the ticked stats,
        else of two or three certain ones). Builds it; sends nothing."""
        if listing is None or self.league_problem():
            return None
        from ..pricing.listing_link import listing_url
        try:
            return listing_url(self.trade_limiter()[1], self.pricing_league(), listing, ticked)
        except ValueError as exc:   # never opened: something about it wasn't right
            print(f"open on trade site: not opened ({exc})", file=sys.stderr)
            return None

    def open_listing(self, listing, ticked=()) -> bool:
        """A click on "↗" or "Open on trade site": that listing's search in the user's
        browser, once (the browser, not this tool, then talks to the trade site; it counts
        in the same per-address limit on GGG's side, as the Trade button's search does).
        Never automatic; nothing is whispered, bought or travelled to."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        url = self.listing_trade_url(listing, ticked)
        if not url:
            if self.price_window is not None and self.price_window.isVisible() \
                    and self.league_problem():
                self.price_window.results.show_notice(self.league_problem())
            return False
        QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii"), QUrl.ParsingMode.StrictMode))
        return True

    def open_search(self, query, marker: str = "") -> str:
        """"Open this search on the trade site" (the upgrade search, v0.51.0): the query in
        the search page's address (`?q=`), opened once in the user's browser; the browser,
        not this tool, then sends the search. `marker`: the one-time marker that lets the
        browser extension pass this search's listings back (browser/inbox.py). "" when it
        opened, else why not."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from ..pricing.upgrade_query import search_url
        problem = self.league_problem()
        if problem:
            return problem
        try:
            url = search_url(self.trade_limiter()[1], self.pricing_league(), query, marker)
        except ValueError as exc:   # never opened: something about it wasn't right
            print(f"open search on trade site: not opened ({exc})", file=sys.stderr)
            return "This search can't be opened on the trade site."
        QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii"),
                                                  QUrl.ParsingMode.StrictMode))
        return ""

    # ---- the browser extension (v0.74.0, browser/) ----------------------------------------

    def browser_inbox(self):
        """The browser extension's messages, in memory only (browser/inbox.py)."""
        if self._browser_inbox is None:
            from ..browser.inbox import Inbox
            self._browser_inbox = Inbox()
        return self._browser_inbox

    def browser_install(self):
        """Settings → Browser extension's Install / Remove (browser/install.py)."""
        if self._browser_install is None:
            from ..browser.install import HostInstall
            self._browser_install = HostInstall()
        return self._browser_install

    def browser_contact(self) -> None:
        """The extension asked whether the app runs (its popup, its status check)."""
        self.browser_inbox().touch()
        self._browser_changed(listings=False)

    def browser_bridge_on(self) -> bool:
        """The browser extension is in use (v0.74.6): its helper is installed and the
        extension has talked to this app since it started (a trade tab says hello as soon
        as it loads). Then Best mix's Search opens the search in the browser, whose answers
        the extension passes back, instead of sending the weighted search the site refuses
        this tool. Reads the registry only when asked (on a click)."""
        inbox = self._browser_inbox
        if inbox is None or inbox.last_contact is None:
            return False
        try:
            return self.browser_install().state().installed
        except Exception:   # noqa: BLE001  (unreadable: as if not installed)
            return False

    def receive_browser(self, message) -> None:
        """One message from the browser extension's native host, already checked against
        the strict format by the pipe (None: it didn't fit and was dropped). A search and
        its listings are taken only with a live marker this app issued when it opened that
        search in the browser (feature/trade-site-compare, browser/inbox.py); the listings
        go to the Find upgrades panel when it is open for that search's slot, else nowhere.
        Without such a marker they are refused (counted only). Nothing is sent anywhere
        and nothing is written to disk."""
        from ..browser import messages
        inbox = self.browser_inbox()
        if message is None:
            inbox.dropped += 1
            return
        kind = message.get("type")
        if kind == "hello":
            self.browser_contact()
            return
        if kind == "version":   # 1.0.1.14: the extension's own version ("Press Reload")
            inbox.extension_version = message["extension"]
            inbox.touch()
            self._browser_changed(listings=False)
            return
        if kind in messages.CLICK_TYPES:   # feature/trade-site-compare: a button's click
            self.browser_click(message)
            return
        if kind == "search":
            inbox.on_search(message)
            self._browser_changed(listings=False)
            return
        if kind != "listings":
            return
        found, listings = inbox.on_listings(message)
        if found is None:   # not asked for by this app: refused, counted only
            self._browser_changed(listings=False)
            return
        if listings:
            panel = self._open_upgrade_panel()
            if (panel is not None and panel.target is not None
                    and panel.target.key == found.opened.slot_key):
                panel.add_browser_listings(found, listings)
            else:
                inbox.unshown += len(listings)
        self._browser_changed(listings=False)

    def browser_click(self, message: dict) -> None:
        """The extension's Compare or Copy for PoB button, clicked on one trade listing
        (feature/trade-site-compare): the listing came with the click, from the JSON the page
        had loaded; nothing is requested. Compare: the build comparison window at the
        browser's right edge, without focus, and the listing on top of the Build page's
        Browser tab (the Compare history). Copy for PoB: its item text on the clipboard
        (one write for the click). Works with the game closed: no hotkey, no game check."""
        inbox = self.browser_inbox()
        listing = inbox.clicked_listing(message)
        failed = NOT_COPIED if message["type"] == "copy" else NOT_COMPARED
        if listing is None:
            self._browser_click_failed(failed, UNREADABLE_LISTING)
            self._browser_changed(listings=False)
            return
        if message["type"] == "copy":
            self.copy_listing_for_pob(listing)
            return
        inbox.add_history(message["league"], listing)
        self._compare_near = self.browser_window_rect()
        try:
            self.compare_listing(listing)
        except Exception as exc:   # noqa: BLE001  (odd data from the site, as for a copy)
            print(f"compare: odd data from the site ({type(exc).__name__})", file=sys.stderr)
            self._browser_click_failed(failed, UNREADABLE_LISTING)
        finally:
            self._compare_near = None
        self._browser_changed()

    def _browser_click_failed(self, title: str, text: str) -> None:
        """The extension's button already says "Copied" or "Sent" (it hears only that the
        app has the message): a Windows notification says that nothing came of it."""
        self.tray.notify("browser", title, text)

    def browser_window_rect(self):
        """The browser window in front, as a rectangle in Qt's coordinates (its size and
        position only), or None when the window in front isn't a Chromium browser's (Chrome,
        Edge and Brave share the class): then the comparison opens at its usual place."""
        if self.browser_rect_source is not None:
            return self.browser_rect_source()
        if not system.game_windows.on_a_real_screen():
            return None
        from .compare_window import BROWSER_CLASSES, logical_rect
        found = system.keys.window_in_front()
        if found is None or found[0] not in BROWSER_CLASSES:
            return None
        return logical_rect(found[1])

    def copy_listing_for_pob(self, listing) -> bool:
        """Copy for PoB: the listing's item as the game's advanced copy text, the way Path of
        Building reads it (items/from_listing.py, then pob/rules.py to_pob_text: the text the
        build comparison gives PoB), written to the clipboard once. Nothing is read. False
        when the item can't be written (unidentified) or Windows kept the clipboard busy."""
        from ..items.from_listing import ListingTextError, listing_text
        from ..pob.rules import to_pob_text
        try:
            text = to_pob_text(listing_text(listing.item))
        except ListingTextError as exc:
            print(f"copy for PoB: not copied ({exc})", file=sys.stderr)
            self._browser_click_failed(NOT_COPIED, UNREADABLE_LISTING)
            return False
        except Exception:   # noqa: BLE001  (odd data from the site, review C-1: not copied)
            print("copy for PoB: not copied (odd data from the site)", file=sys.stderr)
            self._browser_click_failed(NOT_COPIED, UNREADABLE_LISTING)
            return False
        write = self.clipboard_write
        if write is None:
            from ..hotkeys.clipboard import write_clipboard_text as write
        if self._clipboard_owner is None:   # Windows wants an owner window: ours, never shown
            from PySide6.QtWidgets import QWidget
            self._clipboard_owner = QWidget()
        if write(int(self._clipboard_owner.winId()), text):
            return True
        self._browser_click_failed(NOT_COPIED, "Another program was using the clipboard. "
                                               "Click Copy for PoB again.")
        return False

    def _open_upgrade_panel(self):
        """The Find upgrades panel when it is open (also behind the browser), else None."""
        if self.main_window is None:
            return None
        panel = getattr(self.main_window.build_page, "_upgrade_panel", None)
        return panel if panel is not None and not panel.isHidden() else None

    def _browser_changed(self, listings: bool = True) -> None:
        """`listings`: the Build page's Browser list may have changed (a hello or a search
        message changes only the contact line and the search tip, v1.0.0.7: review W-1)."""
        if self.main_window is None:
            return
        panel = self._open_upgrade_panel()
        if panel is not None:
            panel._search_tip()          # Best mix's Search may now open the browser
        if listings:
            self.main_window.build_page.refresh_browser()
        self.main_window.build_page.refresh_browser_note()
        self.main_window.settings_page.refresh_browser()

    def browser_extension_note(self, shown: bool = False) -> str:
        """"Press Reload on the extension …" when the extension the browser runs is older
        than the one this app ships, or, its version unknown, once after each app update
        while the helper is installed (1.0.1.14, browser/ext_version.py). `shown`: the
        caller shows the note to the user now (the once-kind is then marked as shown for
        this version and stays for the rest of this session). Reads the shipped manifest
        once and the registry (about 0.3 ms) per call."""
        from .. import APP_VERSION
        from ..browser import ext_version
        from ..browser.install import extension_folder
        if self._shipped_extension is None:
            self._shipped_extension = ext_version.shipped_version(extension_folder()) or ""
        try:
            installed = self.browser_install().state().installed
        except Exception:   # noqa: BLE001  (unreadable: as if not installed)
            installed = False
        note, once = ext_version.reload_note(
            self.browser_inbox().extension_version, self._shipped_extension or None,
            installed, self.settings.browser_extension_noted, APP_VERSION,
            self._extension_note_shown)
        if note and once and shown and not self._extension_note_shown:
            self._extension_note_shown = True
            self.settings.browser_extension_noted = APP_VERSION
            self.settings.save(self.settings_path)
        return note

    def open_result_listing(self, listing) -> None:
        """A result row's "↗" / menu entry: the stats ticked in the price window now."""
        self.open_listing(listing, self.ticked_stat_ids())

    def _open_window_listing(self, window) -> None:
        """A comparison window's "↗": the stats ticked when the listing was compared."""
        if window is not None and not window.gone:
            self.open_listing(window.listing, window.listing_ticked)

    def _price_window_focus(self, focused: bool) -> None:
        if self.live is not None:
            self.live.set_overlay_focus(focused)

    def exchange_catalogue(self):
        """The trade site's exchange catalogue (userdata/trade_data/static.json), loaded on
        the first price check after it was downloaded; None while it isn't."""
        if self._catalogue is None:
            from ..pricing.exchange_ids import ExchangeCatalogue
            path = self.trade_data_dir / "static.json"
            if path.is_file():
                try:
                    self._catalogue = ExchangeCatalogue.from_file(path)
                except (OSError, ValueError, KeyError) as exc:
                    print(f"price check: can't read {path} ({exc})", file=sys.stderr)
        return self._catalogue

    def exchange_ids(self):
        if self._exchange_ids is None:
            from ..pricing.exchange_ids import ExchangeIds
            self._exchange_ids = ExchangeIds.from_file(names_path=self.names_file())
        return self._exchange_ids

    def names_file(self) -> Path:
        """The Currency Exchange names in use: the user's update (userdata) when it is at
        least as new as the shipped data/currency_names.json, else the shipped one."""
        from ..pricing.names_update import names_file_in_use
        return names_file_in_use(self.shipped_names_path, self.updated_names_path)

    @property
    def shipped_names_path(self) -> Path:
        """The Flatpak and a source copy don't have it."""
        from ..config.paths import DATA_DIR
        return DATA_DIR / "currency_names.json"

    @property
    def updated_names_path(self) -> Path:
        return Path(self.settings_path).parent / "currency_names.json"

    @property
    def trade_data_dir(self) -> Path:
        return Path(self.settings_path).parent / "trade_data"

    # ---- manual matching: a line no rule matches, matched by hand (offline) ----

    def manual_matches(self):
        """userdata/stat_matches.json, loaded on first use (kept across Update trade data)."""
        if self._manual_matches is None:
            from ..pricing.manual_matches import ManualMatches
            self._manual_matches = ManualMatches(
                Path(self.settings_path).parent / "stat_matches.json")
        return self._manual_matches

    def stat_suggestions(self, row, text: str) -> list:
        """The price window's manual-match search: the downloaded trade stats of the row's
        line, most similar first. Reads files only; sends nothing."""
        from ..pricing.manual_matches import suggestions
        stats, item = self.trade_stats(), self.price_item
        if stats is None or item is None or not row.template:
            return []
        return suggestions(stats, row.template, row.kind, item.item_class, text)

    def choose_manual_match(self, row, stat_id: str, slots) -> None:
        """A stat picked for a row: saved for the line (any roll) and used at once."""
        from ..pricing.manual_matches import ManualChoice, negates
        stats, item = self.trade_stats(), self.price_item
        key = (stats.manual_key(row.template, row.kind, item.item_class)
               if stats and item else None)
        if key is None or not stats.has_id(stat_id):
            return
        text = stats.texts_by_id[stat_id]
        choice = ManualChoice(stat_id, text, None if slots is None else tuple(slots),
                              negates(row.template, text,
                                      {**stats.rules.negate, **stats.rules.opposite_exact}),
                              row.text)
        if not self.manual_matches().set(*key, choice):
            print("price check: couldn't save userdata/stat_matches.json", file=sys.stderr)
        self._rematch_row(row, tick=True)

    def remove_manual_match(self, row) -> None:
        stats, item = self.trade_stats(), self.price_item
        key = (stats.manual_key(row.template, row.kind, item.item_class)
               if stats and item else None)
        if key is not None:
            self.manual_matches().remove(*key)
            self._rematch_row(row, tick=row.enabled)   # back to the automatic match

    def _rematch_row(self, row, tick: bool) -> None:
        """The row built again with the saved choices, swapped in place (the other rows keep
        their ticks and bounds). Nothing is searched."""
        from .price_view import build_price_view
        window, item = self.price_window, self.price_item
        if window is None or window.view is None or item is None:
            return
        view = build_price_view(item, None, self.trade_stats(),
                                mods_ticked=self.settings.price_mods_ticked,
                                site=self.site_lists(),
                                req_level_ticked=self.settings.price_req_level_ticked,
                                runes=window.view.runes)
        new = next((r for r in view.rows
                    if r.section == row.section and r.text == row.text), None)
        if new is None:   # it merged with another row of the same stat: show it all anew
            window.show_view(view, self.pricing_league(), search_ready=self._search_job is None)
            return
        new.enabled = tick and new.searchable
        window.replace_row(row, new)

    def price_window_widget(self):
        if self.price_window is None:
            from .price_window import PriceWindow, default_position
            self.price_window = PriceWindow(self.settings.theme_ingame)
            self.festive.garland(self.price_window)
            if self.compare_windows is not None:   # a press on a pinned card doesn't close it
                self.price_window.outside_clicks.extra = self.compare_windows.card_rects
            x, y = self.settings.price_window_x, self.settings.price_window_y
            self.price_window.move(*(x, y) if x is not None and y is not None
                                   else default_position().toTuple())
            self.price_window.moved.connect(self._remember_price_window)
            self.price_window.trade_clicked.connect(self.open_trade)
            self.price_window.search_clicked.connect(self.run_search)
            self.price_window.results.tooltip.icon_source = self.request_icon
            self.price_window.results.tooltip.bonded_source = self.bonded_active
            self.price_window.focus_changed.connect(self._price_window_focus)
            self.price_window.set_opacity(self.settings.price_window_opacity)
            self.price_window.update_names_clicked.connect(self._update_names_from_window)
            self.price_window.game_data_clicked.connect(self.open_game_data)
            self.price_window.save_text_clicked.connect(self.save_unrecognised_text)
            self.price_window.stat_search = self.stat_suggestions
            self.price_window.picture_links = self.unique_picture_links
            self.price_window.request_picture = (
                lambda url, target: self.request_icon(url, target, pictures=True))
            self.price_window.cached_picture = self.cached_picture   # a lookup, never sent
            self.price_window.unique_picked.connect(self.pick_unique)
            self.price_window.choose_another.connect(self.choose_another_unique)
            self.price_window.manual_match_chosen.connect(self.choose_manual_match)
            self.price_window.manual_match_removed.connect(self.remove_manual_match)
            self.price_window.closed.connect(self.update_budget)   # stops the 1 s timer
            results = self.price_window.results
            results.compare_requested.connect(self.compare_listing)
            results.open_requested.connect(self.open_result_listing)
            results.cell_clicked.connect(self.open_listing_compare)
            results.compare_all_clicked.connect(self.toggle_compare_all)
            results.more_wanted.connect(self.load_more_listings)
            results.update_trade_clicked.connect(self._update_trade_from_window)
            # fix/unknown-stat: a changed filter may end a refused query's countdown at once
            self.price_window.changed.connect(self.update_budget)
            results.listings_replaced.connect(lambda: self.cancel_compare_all(forget=True))
            self.price_window.closed.connect(self.cancel_compare_all)
        if not self.price_window.isVisible():
            back_on_screen(self.price_window)
        return self.price_window

    def _update_names_from_window(self) -> None:
        """The price window's "Update now" (its own click): the same update as Settings."""
        problem = self.start_names_update()
        if problem and self.price_window is not None:
            self.price_window.set_names_update(problem, False, False)

    def _remember_price_window(self, pos: QPoint) -> None:
        self.settings.price_window_x, self.settings.price_window_y = pos.x(), pos.y()
        self.settings.save(self.settings_path)

    def hotkey_description(self) -> str:
        if self.hotkey_error:
            return self.hotkey_error
        if self.hotkeys is None:
            return "No hotkey set."
        return self.hotkeys.manager.describe()

    def _note_window_state(self) -> None:
        """What the main window shows, as plain text, once per tick: the CPU report
        (cpu_watch, its own thread) reads this and never a window (1.0.14.7)."""
        text = ("Main window: not opened yet" if self.main_window is None
                else self.main_window.state_line())
        self.window_state = (time.monotonic(), text)

    def refresh(self) -> None:
        self._note_window_state()
        if self.live is None:
            self._look_for_log()
        if self.live is not None and not self.settings.league:
            # no league chosen: runs take the dated league running when they start, also
            # after the app has been running across a league start (v0.25.0)
            self.live.tracker.league = self.current_league()
        updates = []
        if self.live is not None:
            try:
                updates = self.live.poll()
                self.status = ""
            except Exception as exc:  # keep the overlay alive; show the problem
                traceback.print_exc()
                self.status = f"Tracking error: {exc}"
            self._save_point()
            if self._runeshape is not None:   # another area: its prices are of the last one
                self._runeshape.check_area()
            # Yule's in-game garlands may twinkle over the game only in town or hideout
            self.festive.set_quiet_area(self.live.tracker.location_category
                                        in (AreaCategory.TOWN, AreaCategory.HIDEOUT))
        if updates:   # a run started, ended or changed: the Runs page, if shown (v0.51.9)
            self.runs_changed()
        self._check_log_growth()
        self._keep_current_character()   # "Playing as": saved when a line switched it
        self.refresh_discord()
        if self._update_notice_pending:
            self._notify_update()
        self._expire_info_note()
        self.loot.check()   # off by itself: game closed, a new map (v0.51.0)
        view = self.refresh_overlay()
        self.tray.set_tooltip("\n".join(t for t in (
            view.run_title if view.can_end_run else "",
            KEY_HOOK_STOPPED if self.key_hook_stopped else "", self.log_quiet_note) if t))

    def refresh_overlay(self):
        """The overlay's view now (no log poll); redraws only if something changed."""
        view = build_view(self.tracker, datetime.now(), self._overlay_notes())
        if self.window.isVisible():
            self.window.show_view(view)
        return view

    # ---- loot mode (v0.51.0, docs/loot.md) ----

    def toggle_loot(self) -> None:
        """The overlay's Loot button (a click: never takes focus from the game)."""
        self.loot.toggle()

    def loot_mode_changed(self) -> None:
        self.window.set_loot(self.loot.on, self.loot.tip())
        if not self.loot.on and self.loot_flow is not None:
            self.loot_flow.mode_off()
        self.runs_changed()   # the open run's "Log loot to this run" (v0.55.0)
        self.refresh_overlay()

    def open_costs(self) -> None:
        """The overlay's Costs button (only shown while loot mode is on, v0.54.0)."""
        self.loot_flow_widget().open_costs()

    def loot_flow_widget(self):
        if self.loot_flow is None:
            from .loot_flow import LootFlow
            self.loot_flow = LootFlow(self)
        return self.loot_flow

    def loot_copied(self, text: str) -> None:
        """Loot mode's Ctrl+Alt+C: the text its one clipboard read found."""
        if self.loot.on:
            self.loot_flow_widget().item_copied(text)

    def loot_copy_failed(self, reason: str) -> None:
        if self.loot.on:
            self.loot.say("Nothing copied", "Nothing was copied: hover an item and press "
                          "Ctrl+Alt+C again.")

    def _overlay_notes(self) -> tuple:
        """The overlay's notes, most important first (v0.50.1, the maintainer's order): warnings
        (the keyboard helper, the hotkeys, Client.txt, the league), then information (the
        start's catch-up). The overlay shows the first on its one note line, the rest as
        "+N" with their full texts in its tooltip; each line's tooltip is its full text."""
        notes = []
        if self.key_hook_stopped:
            notes.append(OverlayNote(OVERLAY_SHORT["key_hook"], KEY_HOOK_STOPPED))
        if self.hotkey_error:
            notes.append(OverlayNote(OVERLAY_SHORT["hotkeys_off"], self.hotkey_error))
        elif self.hotkeys is not None and self.hotkeys.manager.error:
            notes.append(OverlayNote(OVERLAY_SHORT["hotkey_in_use"], self.hotkeys.manager.error))
        if self.status.startswith("Client.txt not found"):   # clickable (1.0.0.1)
            notes.append(OverlayNote(OVERLAY_SHORT["no_log"], self.status, link="Set it",
                                     action="client_txt"))
        elif self.status:
            notes.append(OverlayNote(OVERLAY_SHORT["tracking_error"], self.status))
        if self.log_quiet_note:
            notes.append(OverlayNote(OVERLAY_SHORT["log_silent"], self.log_quiet_note))
        league = self._overlay_league_note()
        if league is not None:
            notes.append(league)
        notes += self.loot.notes()   # loot mode's line (information, v0.51.0)
        if self.update_release is not None and self._note_clock() < self._update_note_until:
            notes.append(OverlayNote(f"Update {self.update_release.version}",
                                     f"{APP_NAME} {self.update_release.version} is available: "
                                     "About → Updates shows what's new and installs it.",
                                     warning=False))
        cu = self.catch_up
        if cu is not None and not cu.overlay_closed:
            notes.append(OverlayNote(cu.short, cu.note, warning=False, link="Details",
                                     action="catch_up", closable=True))
        return tuple(notes)

    # ---- updates (v0.75.0, updater.py, ui/update_jobs.py) ----
    def update_repository(self) -> str:
        from ..updater import DEFAULT_REPOSITORY, OLD_REPOSITORY, repository_slug
        saved = self.settings.update_repository.strip()
        try:   # 1.0.2: the old releases repository, saved, means the built-in one
            old = saved and repository_slug(saved).lower() == repository_slug(OLD_REPOSITORY).lower()
        except ValueError:
            old = False
        return DEFAULT_REPOSITORY if old or not saved else saved

    def updates_folder(self) -> Path:
        return Path(self.settings_path).parent / "updates"

    def check_for_updates(self, from_start: bool = False, periodic: bool = False) -> bool:
        """One request to GitHub's latest release, on a worker thread. False when a check is
        already running, an update is downloading, or (periodic) GitHub's 403/429 wait isn't
        over. from_start: the check at start (a newer release then shows a note on the
        overlay for INFO_NOTE_S); periodic: the check every 10 minutes (1.0.4.5), sent with
        the last answer's ETag, so an unchanged release is GitHub's 304 and changes nothing;
        its failures change nothing shown either (the next turn tries again). A newer
        release found at start or by the periodic check gives one notification per
        version in a run."""
        if self._update_job is not None or self._update_download is not None:
            return False
        if (periodic or from_start) and self._update_clock() < self._update_retry_at:
            return False
        from .update_jobs import UpdateCheckJob
        repository = self.update_repository()
        etag = self._update_etag[1] if periodic and self._update_etag[0] == repository else ""
        job = UpdateCheckJob(repository,
                             self.update_transport, self.updates_folder(), etag=etag,
                             now=self._update_clock())
        self._update_job = job

        def finished(j) -> None:
            from datetime import timezone
            from ..updater import is_newer
            self._update_job = None
            if j.retry_at is not None:   # a 403/429: nothing before the time it gave
                self._update_retry_at = max(self._update_retry_at, j.retry_at)
                self.settings.update_retry_at = self._update_retry_at   # over a restart too
                self.settings.save(self.settings_path)
            answered = not j.message
            if answered or not periodic:
                self.update_checked = True
                self.settings.update_last_check = datetime.now(timezone.utc).isoformat(
                    timespec="seconds")
                if not periodic:   # the 10-minute check doesn't write the file each time
                    self.settings.save(self.settings_path)
            if j.not_modified or (periodic and j.message):
                self._schedule_update_check()   # unchanged, or wait for the next turn
                self._update_changed()
                return
            if j.new_etag:
                self._update_etag = (repository, j.new_etag)
            newer = j.release is not None and is_newer(j.release.version)
            self.update_release = j.release if newer else None
            if j.message:
                self.update_message = j.message
            elif newer:
                self.update_message = f"{APP_NAME} {j.release.version} is available."
            else:
                version = j.release.version if j.release else ""
                self.update_message = f"You have the latest version{f' ({version})' if version else ''}."
            if newer and from_start:
                self._update_note_until = self._note_clock() + INFO_NOTE_S
            if (newer and (from_start or periodic)
                    and j.release.version != self.settings.update_notified_version):
                # one per version, kept across restarts (1.0.4.5, 1.0.4.6)
                self.settings.update_notified_version = j.release.version
                self.settings.save(self.settings_path)
                self._update_notice_pending = True   # one notification (1.0.0.1)
                self._notify_update()
                self.refresh()
            self._schedule_update_check()
            self._update_changed()

        if not self.threads.start(job, finished):
            self._update_job = None
            return False
        self._update_changed()
        return True

    def start_daily_update_check(self) -> bool:
        """At start: with "Check for updates every 10 minutes" on (1.0.4.5, the default) one
        check now and then one every 10 minutes; with it off, as before: only with "Check for
        updates once a day at start" on and a day gone since the last check that answered."""
        from ..updater import due
        saved = self.settings.update_retry_at   # GitHub's wait from before this start
        if saved - self._update_clock() < 86400:   # (further off: a wrong clock, ignored)
            self._update_retry_at = max(self._update_retry_at, saved)
        if self.settings.update_check_periodic:
            if self.check_for_updates(from_start=True):
                return True
            self._schedule_update_check()
            return False
        if not self.settings.update_check_daily or not due(self.settings.update_last_check):
            return False
        return self.check_for_updates(from_start=True)

    def _schedule_update_check(self) -> None:
        """The next 10-minute check (1.0.4.5): one single-shot timer, set for 10 minutes, or
        until GitHub's 403/429 wait is over if that is later. Stopped while the setting is
        off; nothing else wakes for it."""
        from ..updater import PERIODIC_SECONDS
        if not self.settings.update_check_periodic:
            if self._update_timer is not None:
                self._update_timer.stop()
            return
        delay = max(float(PERIODIC_SECONDS), self._update_retry_at - self._update_clock())
        if self._update_timer is None:
            self._update_timer = QTimer(singleShot=True)
            self._update_timer.timeout.connect(self._periodic_update_check)
        self._update_timer.start(int(delay * 1000))

    def _periodic_update_check(self) -> None:
        """The timer's turn: one check, unless the setting was turned off, an update is
        downloading or installing, or a check runs (then the next turn)."""
        if not self.settings.update_check_periodic:
            return
        if not self.check_for_updates(periodic=True):
            self._schedule_update_check()

    def set_periodic_update_check(self, on: bool) -> None:
        """About's "Check for updates every 10 minutes" (the setting is saved by its page):
        on, the first check in 10 minutes; off, the timer stops."""
        self.settings.update_check_periodic = bool(on)
        self._schedule_update_check()

    def _notify_update(self) -> None:
        """The one Windows notification for a release found at start (1.0.0.1) or by the
        10-minute check (1.0.4.5, once per version in a run), never over
        the game: while PoE2 is in front it waits, checked on the refresh tick that already
        runs (only while one waits). Its click opens the main window with the banner."""
        if not self._update_notice_pending or self.update_release is None:
            self._update_notice_pending = False
            return
        if self.game_in_front():
            return
        self._update_notice_pending = False
        self.tray.notify("update", f"{APP_NAME} {self.update_release.version} is available",
                         "Click here to see what's new and install it.")

    def update_busy(self) -> bool:
        return self._update_job is not None or self._update_download is not None

    def install_update(self, progress=None) -> bool:
        """Downloads the newer release's installer, checks it against its signed manifest and
        runs it, then quits (the installer starts the app again). Only on About's click."""
        release = self.update_release
        if release is None or self._update_download is not None:
            return False
        from .update_jobs import UpdateDownloadJob
        job = UpdateDownloadJob(release, self.updates_folder(), self.update_transport)
        if progress is not None:
            job.progress.connect(progress, Qt.ConnectionType.QueuedConnection)
        self._update_download = job

        def finished(j) -> None:
            self._update_download = None
            if j.path is None:
                self.update_message = j.message or "The download didn't finish: nothing installed."
                self._update_changed()
                return
            try:
                self.run_installer(j.path)
            except OSError as exc:
                self.update_message = f"The installer couldn't be started: {exc}"
                self._update_changed()
                return
            self.quit()   # the installer waits for this copy to end, installs, starts it again

        self.update_message = f"Downloading {APP_NAME} {release.version}…"
        if not self.threads.start(job, finished):
            self._update_download = None
            return False
        self._update_changed()
        return True

    def run_installer(self, path: Path) -> None:
        """Start the checked installer; the caller quits the app right after. The browser
        extension's hosts are asked to end first (1.0.1.40): they run this
        exe too, started by the browser, and would keep it in use; the stop lasts until
        this process ends, and the installer holds it again for its whole run."""
        from ..updater import launch_installer
        stop = system.browser_host.Stop()
        try:
            launch_installer(path)
        except BaseException:
            stop.release()          # no update: the extension may run again
            raise
        self._browser_hosts_stop = stop

    def cancel_update_download(self) -> None:
        if self._update_download is not None:
            self._update_download.cancel()

    def _update_changed(self) -> None:
        if self.on_update_changed is not None:
            self.on_update_changed()
        if self.main_window is not None:
            self.main_window.refresh_update_banner()

    def _overlay_status(self) -> str:
        """Every overlay note's full text, one per line (what the tooltips hold)."""
        return "\n".join(n.full for n in self._overlay_notes())

    def _expire_info_note(self) -> None:
        """The catch-up note leaves the overlay INFO_NOTE_S after it first showed there, or
        when the next map starts, whichever comes first (v0.50.1). Checked on the refresh
        tick that already runs (POLL_MS): no timer of its own. The Runs page keeps it."""
        cu = self.catch_up
        if cu is None or cu.overlay_closed:
            return
        now = self._note_clock()
        run = self.tracker.current_run if self.tracker is not None else None
        key = (run.area_id, run.started_at) if run is not None else None
        if cu.overlay_since is None:
            cu.overlay_since, cu.overlay_run = now, key
        elif now - cu.overlay_since >= INFO_NOTE_S or (key is not None
                                                       and key != cu.overlay_run):
            cu.overlay_closed = True

    def _check_log_growth(self) -> None:
        """v0.46.12 (the maintainer's request; replaces v0.46.9's "hasn't changed for N min",
        which fired while idling in the hideout or in a long fight): the PoE2 window has
        been open for LOG_SILENT_S and Client.txt hasn't grown at all since it appeared, so
        the game isn't writing to the file chosen in Settings (1.0 may move it). Logging in
        always writes to it, so this never shows in normal play. The window's appearing
        stands in for the game's start: reading the process's start time would mean opening
        the game's process, which this tool never does (docs/hotkeys.md). A game already
        open when the app starts has an unknown start: no note until it is opened again.
        Uses the size the tick's own stat already saw and one window lookup by title and
        class per tick (POLL_MS): nothing is read from the file, no new timer. The note
        stays until the file grows or the game closes; without hotkeys there is no backend
        to look with, so no note."""
        now = self._log_clock()
        size = self.live.log_size if self.live is not None else None
        open_ = (self.hotkeys.manager.game_window_open()
                 if self.live is not None and self.hotkeys is not None else None)
        self._game_window_open = open_   # also Discord Rich Presence's "the game closed"
        if not open_:
            self._game_was_closed = open_ is False
            self._game_open_at = None
            self._log_written = False
        elif self._game_open_at is None and self._game_was_closed:
            self._game_open_at = now          # it just started
            self._log_size_at_open = size
            self._game_was_closed = False
        elif self._game_open_at is not None and size != self._log_size_at_open:
            self._log_written = True          # it writes there: no note until it restarts
        silent = (self._game_open_at is not None and not self._log_written
                  and now - self._game_open_at >= LOG_SILENT_S)
        self.log_quiet_note = LOG_SILENT_NOTE if silent else ""

    def _key_hook_stopped(self) -> None:
        """The keyboard hook helper ended by itself (v0.46.7, review C-1). It is started
        again once after a short pause (v0.46.8) while the overlay keeps running; if it
        ends again within a minute of that restart (or after HOOK_RESTARTS_MAX restarts)
        no more tries: the warning stays on the overlay, in the tray tooltip and on the main
        window's status line. Never while quitting."""
        if self._quitting or self.key_hook is None or self.key_hook_stopped:
            return   # quitting, or already given up
        now = self._hook_clock()
        recent = self._hook_restarts and now - self._hook_restarts[-1] < HOOK_RESTART_WINDOW_S
        if recent or len(self._hook_restarts) >= HOOK_RESTARTS_MAX:
            print("keyboard hook helper stopped again: not restarted", file=sys.stderr)
            self.key_hook_stopped = True
            if hasattr(self, "loot"):   # its key works through the helper only (v0.51.7)
                from .loot_mode import HELPER_STOPPED, HELPER_STOPPED_SHORT
                self.loot.switch_off(HELPER_STOPPED, HELPER_STOPPED_SHORT)
            self._show_key_hook_state()
        else:
            print("keyboard hook helper stopped by itself: restarting it", file=sys.stderr)
            self._hook_restart.start()

    def _restart_key_hook(self) -> None:
        if self._quitting or self.key_hook is None or self.key_hook_stopped:
            return
        self._hook_restarts.append(self._hook_clock())
        self.key_hook.start()   # gets the keys last asked for (only while PoE2 is in front)

    def _show_key_hook_state(self) -> None:
        self.refresh()
        if self.main_window is not None:
            self.main_window.update_status()

    def _overlay_league_note(self) -> OverlayNote | None:
        """The league warning for the overlay (runs are tagged when they start), only while
        the log is tracked (v0.25.0); a few words on the line, the sentence in its tooltip
        (v0.50.1)."""
        if self.live is None:
            return None
        from ..leagues import NO_LEAGUE, problem_short
        problem = self.league_problem()
        if not problem:
            return None
        full = ("No league chosen: pick it in Settings before your next map."
                if problem == NO_LEAGUE else problem)
        return OverlayNote(problem_short(problem), full)

    def end_run(self) -> None:
        if self.live is not None:
            self.live.end_run()
        self.refresh()
        self.runs_changed()

    def restart_session(self) -> bool:
        """Session page's Restart session, after its confirmation (v0.78.0): a new session
        from now; the old one stays in History; a map in progress moves into the new one.
        True if a session was restarted."""
        if self.live is None or self.tracker is None or self.tracker.session is None:
            return False
        self.live.restart_session()
        self.refresh()
        self.runs_changed()
        return True

    def runs_changed(self) -> None:
        """Runs, loot or costs changed: the Runs page reads them again if it is shown
        (v0.51.9; it keeps what is open, selected and scrolled to). Called only on these
        events: live tracking's updates, End map, a loot or cost change, the catch-up."""
        if self.main_window is not None:
            self.main_window.runs_page.runs_changed()

    def flush(self) -> None:
        if self.live is not None:
            self.live.flush()

    def current_session_id(self) -> int | None:
        """Stored id of the session the Session page shows (current, or last since the app
        started); None if there is none. Call flush() first so it is stored."""
        tracker = self.tracker
        session = (tracker.session or tracker.last_session) if tracker is not None else None
        return self.store.find_session_id(session) if session is not None else None

    # ---- history import (Settings → Import history; only ever on the user's click) ----

    def show_history_import(self) -> None:
        """Settings → History → Import history (1.0.1.38, the audit's finding 2): the Runs
        page's Rebuild with the whole Client.txt picked. Its preview lists what would be
        added, corrected and kept and where the backup goes; Apply backs up first, only ever
        adds or widens runs, never deletes one (also not one Client.txt no longer holds) and
        never changes a league or run type set by hand. (Until 1.0.1.37 the import replaced
        earlier imported sessions without a preview: a league set by hand went back to the
        date's, and runs no longer in a trimmed Client.txt were deleted.)"""
        self.open_main_window()
        window = self.main_window
        window.show_page("Runs")
        window.runs_page.show_history_import()

    # ---- Rebuild from Client.txt (the Runs page's menu, v0.49.0; only on the user's clicks) ----

    def rebuild_measure(self, rng):
        """Where the range lies in Client.txt and its size (a few small reads), or why it
        can't be read: (LogSpan or None, problem)."""
        from .. import rebuild
        path = self.settings.resolve_client_txt()
        if path is None or not path.is_file():
            return None, "Client.txt not found. Set its path in Settings → Tracking."
        try:
            return rebuild.measure(path, rng), ""
        except OSError as exc:
            return None, f"Client.txt can't be read: {exc}"

    def start_rebuild(self, rng) -> str | None:
        """Read the range on a worker thread. Returns why it couldn't start, or None (then
        wait for rebuild_job.finished). Nothing is written by reading."""
        if self.rebuild_job is not None:
            return "Client.txt is already being read."
        span, problem = self.rebuild_measure(rng)
        if span is None:
            return problem
        from .rebuild_job import RebuildThread
        self.rebuild_replay = None
        self.rebuild_job = RebuildThread(
            self.settings.resolve_client_txt(), span, rng, self.classifier,
            self.settings.my_characters, timedelta(minutes=self.settings.idle_timeout_minutes),
            datetime.now(), league_at=self.leagues.at)
        # owned by self.threads until deleted; the page's own finished handler plans it
        if not self.threads.start(self.rebuild_job, priority=QThread.Priority.LowestPriority):
            self.rebuild_job = None
            return "The app is quitting."
        return None

    def finish_rebuild_read(self):
        """The read finished: (the plan to preview or None, a message)."""
        job, self.rebuild_job = self.rebuild_job, None
        if job is None:
            return None, ""
        job.wait()
        if job.cancelled:
            return None, "Cancelled. Nothing was changed."
        if job.error:
            return None, f"Reading Client.txt failed, nothing was changed. ({job.error})"
        self.rebuild_replay = job.replay
        try:
            return self.rebuild_plan(), ""
        except sqlite3.Error as exc:
            return None, f"The database couldn't be read, nothing was changed. ({exc})"

    def rebuild_plan(self):
        """The last read compared with the database as it is now (the live session stored
        first)."""
        from .. import rebuild
        self.flush()
        held = self.live.held_sessions() if self.live is not None else {}
        return rebuild.plan_against(self.store, self.rebuild_replay, now=datetime.now(),
                                    tracked=held)

    def apply_rebuild(self, shown):
        """Apply what the preview `shown` listed: planned again against the database as it
        is now and written only if that is still the same (else nothing is written and the
        new plan comes back to be shown). The database is backed up first.
        Returns (ok, message, the plan now shown)."""
        from .. import rebuild
        if self.rebuild_replay is None:
            return False, "Read Client.txt first.", shown
        try:
            plan = self.rebuild_plan()
        except sqlite3.Error as exc:
            return False, f"The database couldn't be read, nothing was changed. ({exc})", shown
        if plan.signature() != shown.signature():
            return False, ("Live tracking stored new runs meanwhile, so the preview was made "
                           "again: check it and press Apply again. Nothing was changed."), plan
        if not plan.changes:
            return True, "Nothing to change.", plan
        try:
            backup = self.store.backup(self.backup_dir)
        except (OSError, sqlite3.Error) as exc:
            return False, f"The database backup failed, so nothing was changed: {exc}", plan
        try:
            if self.live is not None:
                added, corrected = self.live.apply_rebuild(plan)
            else:
                added, corrected = self.store.apply_rebuild(plan)
        except sqlite3.Error as exc:
            return False, f"Nothing was changed. ({exc})", plan
        self.last_backup = backup
        self.rebuild_replay = None    # applied: a new read is needed for another preview
        return True, rebuild.applied_message(added, corrected, backup), plan

    # ---- catch up at start (v0.50.0, Settings → Tracking; docs/tracking.md 4b) ----

    def _take_point(self, force: bool = False) -> bool:
        """Put live tracking's last handled point of Client.txt into the settings (not
        saved here). At most every POINT_SAVE_S unless forced (quit, Windows' shutdown);
        never while the start's catch-up hasn't finished: until then the saved point is
        where the next start must still catch up from. True when it changed."""
        if self.live is None or self._catch_up_pending:
            return False
        point = self.live.point()
        if not point or point == self.settings.log_point:
            return False
        now = self._point_clock()
        if (not force and self._point_saved_at is not None
                and now - self._point_saved_at < POINT_SAVE_S):
            return False
        self.settings.log_point = point
        self._point_saved_at = now
        return True

    def _save_point(self, force: bool = False) -> None:
        if self._take_point(force):
            try:
                self.settings.save(self.settings_path)
            except OSError:
                traceback.print_exc()

    def start_catch_up(self) -> None:
        """At start, before live tracking's first poll: read the part of Client.txt after
        the saved point on a worker thread (catch_up.py); _catch_up_finished writes what is
        missing. Never blocks: the check, the measuring and the read all run there."""
        if self._catch_up_started or self.live is None:   # no log yet: when it turns up
            return
        self._catch_up_started = True
        if not self.settings.catch_up_on_start:
            return
        self._run_catch_up(self.settings.log_point, None)

    def _run_catch_up(self, saved, since) -> None:
        from .rebuild_job import CatchUpThread
        now = datetime.now()
        job = CatchUpThread(self.settings.resolve_client_txt(), saved, self.classifier,
                            self.settings.my_characters,
                            timedelta(minutes=self.settings.idle_timeout_minutes), now,
                            league_at=self.leagues.at, since=since)
        self.catch_up_job = job
        self._catch_up_pending = saved is not None
        if not self.threads.start(job, self._catch_up_finished, QThread.Priority.LowestPriority):
            self.catch_up_job = None   # the app is quitting
            self._catch_up_pending = False

    def _catch_up_finished(self, job) -> None:
        if self.catch_up_job is not job:   # cancelled by quit
            return
        self.catch_up_job = None
        job.wait()
        undo = job.undo
        if not undo:
            self._catch_up_pending = False
        if job.cancelled:
            return
        from .. import catch_up
        if undo:
            self._finish_undo(job)
            return
        if job.error or job.check is None or job.check.reason:
            reason = job.check.reason if job.check is not None and job.check.reason else (
                catch_up.FAILED)
            if job.error:
                print(f"catch-up: {job.error}", file=sys.stderr)
            self._set_catch_up(catch_up.CatchUp(catch_up.not_caught_note(reason, APP_NAME),
                                                started=job.started_at))
            return
        if job.replay is None:
            return                     # nothing after the point: nothing shown
        try:
            plan = self._plan_for(job.replay)
            if not plan.changes:
                return                 # nothing missing: no backup, no note
            backup = self.store.backup(self.backup_dir)
            if self.live is not None:
                self.live.apply_rebuild(plan)
            else:
                self.store.apply_rebuild(plan)
        except (OSError, sqlite3.Error) as exc:
            print(f"catch-up: {exc}", file=sys.stderr)
            self._set_catch_up(catch_up.CatchUp(
                catch_up.not_caught_note(f"the database couldn't be written: {exc}", APP_NAME),
                started=job.started_at))
            return
        self.last_backup = backup
        self._set_catch_up(catch_up.CatchUp(catch_up.caught_note(plan, APP_NAME),
                                            short=catch_up.caught_short(plan), caught=True,
                                            plan=plan, backup=backup, edits=self.store.edits,
                                            started=job.started_at))

    def _plan_for(self, replay):
        from .. import rebuild
        self.flush()
        held = self.live.held_sessions() if self.live is not None else {}
        return rebuild.plan_against(self.store, replay, now=datetime.now(), tracked=held)

    def _set_catch_up(self, result) -> None:
        self.catch_up = result
        self._catch_up_changed()

    def _catch_up_changed(self) -> None:
        self.refresh()
        if self.main_window is not None:
            self.main_window.runs_page.show_catch_up()

    def close_catch_up_note(self, where: str) -> None:
        """✕ on the overlay's note ('overlay') or the Runs page's ('page')."""
        if self.catch_up is not None:
            setattr(self.catch_up, f"{where}_closed", True)
            self._catch_up_changed()

    def note_action(self, action: str) -> None:
        """An overlay note's link, or a click on its text (1.0.0.1)."""
        if action == "catch_up":
            self.show_catch_up_details()
        elif action == "client_txt":
            self.show_client_txt_setting()

    def show_client_txt_setting(self) -> None:
        """The main window at Settings → Tracking, the Client.txt field ready (the overlay's
        "Client.txt not found", 1.0.0.1)."""
        from .pages.settings import TRACKING
        self.open_main_window()
        window = self.main_window
        window.show_page("Settings")
        window.settings_page.show_section(TRACKING)
        window.settings_page.client_txt.setFocus()

    def show_catch_up_details(self) -> None:
        """The note's Details: the Runs page with what was caught up (as Rebuild's preview
        after Apply), or Rebuild itself when nothing could be caught up."""
        self.open_main_window()
        window = self.main_window
        window.show_page("Runs")
        window.runs_page.show_catch_up_details()

    def can_undo_catch_up(self) -> tuple[bool, str]:
        """(possible, why not)."""
        cu = self.catch_up
        if cu is None or not cu.caught or cu.undone:
            return False, ""
        if self.store.edits != cu.edits:
            return False, ("Runs were changed since (Set league, Rebuild or an import): Undo "
                           "would lose that. " + rebuild_restore_note(cu.backup, self.db_path))
        if cu.backup is None or not cu.backup.is_file():
            return False, "The backup is gone."
        if self.catch_up_job or self.rebuild_job:
            return False, "Client.txt is being read: try again in a moment."
        return True, ""

    def undo_catch_up(self) -> tuple[bool, str]:
        """Undo for this session: a copy of the database as it is now first, then the
        catch-up's backup put back in place, live tracking restarted on it, and what was
        played since the app started read again and added (in the background). Returns
        (done, message)."""
        from .. import catch_up
        ok, why = self.can_undo_catch_up()
        if not ok:
            return False, why or "Nothing to undo."
        cu = self.catch_up
        self.flush()
        try:
            before = self.store.backup(self.backup_dir, prefix=UNDO_PREFIX)
            if self.live is not None:
                self.live.close(close_store=False)
                self.live = None
            self.store.restore(cu.backup)
        except (OSError, sqlite3.Error) as exc:
            if self.live is None:
                self.start_tracking()
            return False, f"Undo failed: {exc}"
        cu.undone = True
        cu.note = catch_up.undone_note(before)
        cu.short = catch_up.UNDONE_SHORT
        cu.overlay_closed = cu.page_closed = False
        cu.overlay_since = cu.overlay_run = None
        self.start_tracking()
        self.refresh()   # live tracking starts again on the database as it was
        if self.live is not None and cu.started is not None:
            self._run_catch_up(None, cu.started)   # runs played since the start come back
        self._catch_up_changed()
        return True, cu.note

    def _finish_undo(self, job) -> None:
        cu = self.catch_up
        try:
            if job.error:
                raise OSError(job.error)
            if job.replay is not None:
                plan = self._plan_for(job.replay)
                if plan.changes and self.live is not None:
                    self.live.apply_rebuild(plan)
        except (OSError, sqlite3.Error) as exc:
            print(f"catch-up undo: {exc}", file=sys.stderr)
            if cu is not None:
                cu.note += (" The runs played since the start couldn't be read again: use "
                            "Runs → More → Rebuild (Today).")
        self._catch_up_changed()

    # ---- saved regexes and the picker (Ctrl+Alt+R) ----

    def regex_store(self):
        """Saved regexes (userdata/regex.json), loaded on first use."""
        if self._regex_store is None:
            from ..regex_store import RegexStore
            self._regex_store = RegexStore(Path(self.settings_path).parent / "regex.json")
        return self._regex_store

    def toggle_regex_picker(self) -> None:
        """The picker hotkey (sends nothing to the game): open the wheel centred on the
        mouse cursor (read once, now), or close it if it's open."""
        from PySide6.QtGui import QCursor
        if self.regex_picker is None:
            from .regex_picker import RegexPicker
            self.regex_picker = RegexPicker()
            # Yule: a wreath round the wheel, painted by the wheel under its slices (1.0.0.49)
            self.festive.wheel_wreath(self.regex_picker)
        self.regex_picker.set_theme(self.settings.theme_ingame)
        if self.regex_picker.isVisible():
            self.regex_picker.close_picker()
            return
        store = self.regex_store()
        self.regex_picker.set_scale(self.settings.picker_size)
        self.regex_picker.open_at(store.entries, store.limit, QCursor.pos())

    # ---- the currency exchange window (Ctrl+Alt+E) ----

    def toggle_exchange_window(self) -> None:
        """The exchange hotkey (sends nothing to the game): open the window, or close it if
        it's open. On this press only: the latest complete exchange hour is downloaded if it
        isn't saved yet (web.poecdn.com, the price checker's host and pace); past hours are
        used only when earlier look-backs saved them. Nothing runs in the background."""
        from PySide6.QtCore import QPoint
        window = self.exchange_window_widget()
        if window.isVisible():
            window.close_window()
            return
        self._exchange_generation += 1
        token = self._exchange_generation
        s = self.settings
        pos = (QPoint(s.exchange_window_x, s.exchange_window_y)
               if s.exchange_window_x is not None and s.exchange_window_y is not None
               else QPoint(*DEFAULT_EXCHANGE_POS))
        league, problem = self.pricing_league(), self.league_problem()
        window.open_window(league, pos)
        if problem:
            window.show_message(problem)
            return
        window.show_message("Getting the latest exchange hour…")
        cache = self.price_cache()
        contact_problem = self._contact_problem()

        def work(report):
            import math
            import time
            from ..pricing.exchange_rates import ExchangeBook
            from ..pricing.prices import CX_TABLE, PriceError
            note = ""
            if contact_problem:   # no request without a contact: the saved hour only
                table, stale = cache.cached_table(league), True
                if table is None:
                    raise PriceError(contact_problem)
                note = contact_problem + " Showing the saved hour."
            else:
                table, stale = cache.table(
                    league, CX_TABLE,
                    on_wait=lambda sec: report(f"Waiting for the exchange host: "
                                               f"{math.ceil(sec)} s…"))
            if stale and not note:
                note = "Couldn't get the latest hour: showing the saved copy."
            config = cache.config
            book = ExchangeBook([table, *cache.saved_hours(league)], config.cx_names,
                                config.low_volume_units, now=time.time(),
                                max_age_hours=config.lookback_hours,
                                reference=config.cx_reference)
            from ..pricing import money
            extra = [money.anchor_note(table, config)]
            if book.left_out_hours:   # another anchor and no rate between them (v0.25.1)
                n = book.left_out_hours
                extra.append(f"{n} earlier hour{'s' if n != 1 else ''} left out: priced in "
                             f"another currency with no rate to this hour's.")
            note = " ".join(t for t in (note, *(e + "." if e and not e.endswith(".") else e
                                                for e in extra)) if t)
            return book, table, note

        def current():
            return token == self._exchange_generation and window.isVisible()

        def progress(_gen, text):
            if current():
                window.show_message(text)

        def done(_gen, payload):
            import time
            from ..pricing import money
            if not current():
                return
            book, table, note = payload
            config = cache.config
            if not table.markets and not any(t.markets for t in book.tables):
                from ..pricing.prices import NO_EXCHANGE_DATA
                window.show_message(NO_EXCHANGE_DATA)   # v0.25.2: not one trade yet
                return
            if not book.items:
                window.show_message("No exchange prices in the last 24 h for this league.")
                return
            if s.exchange_pins:   # v0.20.0: single pins became favourite pairs
                had = list(s.exchange_pins)
                have_id, made = s.migrate_exchange_pins(config.cx_reference or "")
                s.save(self.settings_path)
                if made:
                    name = book.names.get(have_id, have_id)
                    note = (f"Your {len(made)} pinned item{'s' if len(made) != 1 else ''} "
                            f"{'are' if len(made) != 1 else 'is'} now favourite pair"
                            f"{'s' if len(made) != 1 else ''} against “{name}” (see the "
                            f"Favourites tab). " + note).strip()
                elif had:
                    note = ("Old pinned items matched your “I have” item and were dropped. "
                            + note).strip()
            window.set_book(book, lambda v: money.show(v, table, config), time.time(),
                            s.exchange_have, s.exchange_want,
                            [tuple(pair) for pair in s.exchange_favourites], note)

        def failed(_gen, exc):
            if current():
                window.show_message(f"No exchange data: {exc}")

        self._run_job(work, progress, done, failed)

    def exchange_window_widget(self):
        if self.exchange_window is None:
            from .exchange_window import ExchangeWindow
            self.exchange_window = window = ExchangeWindow(self.settings.theme_ingame)
            self.festive.garland(window)
            window.moved.connect(self._remember_exchange_position)
            window.focus_changed.connect(self._price_window_focus)
            window.pair_changed.connect(self._remember_exchange_pair)
            window.favourites_changed.connect(self._remember_exchange_favourites)
        return self.exchange_window

    def _remember_exchange_position(self, pos) -> None:
        self.settings.exchange_window_x, self.settings.exchange_window_y = pos.x(), pos.y()
        self.settings.save(self.settings_path)

    def _remember_exchange_pair(self, have: str, want: str) -> None:
        self.settings.exchange_have, self.settings.exchange_want = have, want
        self.settings.save(self.settings_path)

    def _remember_exchange_favourites(self, favourites: list) -> None:
        self.settings.exchange_favourites = [list(pair) for pair in favourites]
        self.settings.save(self.settings_path)

    # ---- game data updates (Settings buttons; only ever on the user's click) ----

    def _contact_problem(self) -> str | None:
        from ..pricing.http import ContactMissing, user_agent
        try:
            user_agent(self.settings.trade_contact)
        except ContactMissing:
            return "Set a contact in Settings first: it's sent to GGG with every price request."
        except ValueError as exc:
            return f"The contact can't be used: {exc}."
        return None

    def start_names_update(self) -> str | None:
        """Update item names: recent exchange hours (web.poecdn.com), the wiki and RePoE,
        on a worker thread. Returns why it couldn't start, or None."""
        if self.names_task.running:
            return "The item names update is already running."
        problem = self.regex_download_reason() or self._contact_problem()
        if problem:
            return problem
        from ..pricing.names_update import NameUpdate, load_names_file, names_transport
        from ..pricing.prices import PricingConfig
        from ..config.paths import DATA_DIR
        current = load_names_file(self.names_file())
        update = NameUpdate(
            names_transport(), lambda: self._user_agent(),
            cx_url=PricingConfig.from_file(names_path=DATA_DIR / "currency_names.json").cx_url,
            current=current, static_path=self.trade_data_dir / "static.json",
            rules=self.exchange_ids(),
            hours_path=Path(self.settings_path).parent / "name_update" / "traded_ids.json")
        self.names_task.start(lambda report, cancelled: update.run(report, cancelled),
                              self._names_done, "Starting…")
        return None

    # Update item data (the Ritual window's items; docs/ritual-prices.md)

    def item_data(self):
        """The fingerprints of the items a Ritual offers: the shipped ones and what Update item
        data added (userdata/item_data.json)."""
        if self._item_data is None:
            from ..ritual.item_data import ItemData
            self._item_data = ItemData(Path(self.settings_path).parent / "item_data.json")
        return self._item_data

    def start_item_data_update(self) -> str | None:
        """Two lists (the trade site's exchange items, RePoE's uniques), then the pictures of
        new items, one at a time, on a worker thread. Returns why it couldn't start, or
        None."""
        from .. import screen
        if screen.missing():   # only the Ritual prices use it
            return screen.missing()
        if self.item_data_task.running:
            return "The item data update is already running."
        busy = self.regex_download_reason() or self.trade_busy_reason()
        if busy:
            return busy
        problem = self._contact_problem()
        if problem:
            return problem
        import json
        from ..pricing.names_update import item_data_transport
        from ..ritual.item_data import ItemDataUpdate
        client = self.trade_client()
        prices = self.runeshape().ritual_prices().prices.load(self.pricing_league())
        run = self.update_everything
        fresh = self.trade_data_dir / "static.json" if (
            run.running and run.results[:1] and run.results[0][1]) else None

        def static():
            """Update everything has just downloaded this very list: not asked for twice."""
            if fresh is not None:
                return json.loads(fresh.read_text(encoding="utf-8"))
            try:
                return client.download_data("static", by="Update item data")
            finally:
                self._item_data_asks = False
        self._item_data_asks = fresh is None
        update = ItemDataUpdate(self.item_data(), static,
                                self._item_data_transport or item_data_transport(),
                                variants=prices.pictures if prices is not None else None)
        self.item_data_task.start(lambda report, cancelled: update.run(report, cancelled),
                                  self._item_data_done, "Starting…")
        return None

    def _item_data_done(self, job) -> tuple[bool, str]:
        from ..pricing.names_update import UpdateCancelled
        if isinstance(job.error, UpdateCancelled):
            return False, "Cancelled. The item data wasn't changed."
        if job.error is not None:
            return False, f"The update failed, the item data wasn't changed: {job.error}"
        return True, job.result.summary()

    def use_shipped_item_data(self) -> str:
        """Settings: back to the item data this version came with. Returns a problem or ""."""
        if self.item_data_task.running:
            return "The item data update is running."
        try:
            self.item_data().use_shipped()
        except OSError as exc:
            return f"The new items couldn't be removed: {exc}"
        self.item_data_task.forget()   # "13 new …" isn't true any more
        return ""

    # Update regex data (docs/regex.md "The player's own regex data")

    def regex_download_reason(self) -> str:
        """Why nothing else may ask RePoE-fork right now, or ""."""
        update = self._regex_data_update
        if self.regex_data_task.job is not None and update is not None and not update.building:
            return "The regex data is being downloaded. Try again in a minute."
        return ""

    def start_regex_data_update(self) -> str | None:
        """RePoE-fork's export, then the building in a helper process (regex_update.py), on a
        worker thread. Needs no contact: nothing is asked of GGG. While another update runs it
        waits for its end (1.0.20.8: the building can use the new trade data, and RePoE-fork is
        asked by one update at a time). Returns why it couldn't start, or None."""
        if self.regex_data_task.running and not self._regex_data_free():
            return "The regex data update is already running."
        if self._other_update_running():
            everything = self.update_everything.running
            self.regex_data_task.wait(
                f"Waiting until {'Update everything' if everything else 'the other update'} "
                "has ended…", f"Cancelled. {self._regex_data_kept()}")
            return None
        from .. import regex_data, regex_update
        from ..pricing.names_update import regex_data_transport
        if self._regex_data_pace is None:
            self._regex_data_pace = regex_update.limiter()
        self._regex_data_update = update = regex_update.RegexDataUpdate(
            regex_data.DATA, self._regex_data_transport or regex_data_transport(),
            self._regex_data_pace, trade_dir=self.trade_data_dir,
            copies=self.samples_dir / "items")
        self.regex_data_task.start(lambda report, cancelled: update.run(report, cancelled),
                                   self._regex_data_done, "Starting…")
        return None

    def _other_update_running(self) -> bool:
        return (self.names_task.running or self.trade_data_task.running
                or self.item_data_task.running or self.update_everything.running)

    def _regex_data_free(self) -> bool:
        """It waits, and what it waited for has ended."""
        return self.regex_data_task.waiting and not self._other_update_running()

    def _regex_data_turn(self) -> None:
        """Another update changed: when all have ended, the waiting one begins."""
        if self._quitting or not self._regex_data_free():
            return
        if self._regex_data_pace is None:
            from .. import regex_update
            self._regex_data_pace = regex_update.limiter()
        self._regex_data_pace.record_request("repoe")   # it may just have been asked
        self.start_regex_data_update()

    def regex_data_last(self) -> bool:
        """Update everything was clicked: a regex data update that runs is stopped and begins
        again after it (it can use the new trade data). False: none runs."""
        if self.regex_data_task.job is None:
            return False
        self._regex_data_again = True
        self.regex_data_task.cancel()
        return True

    def _regex_data_changed(self) -> None:
        task = self.regex_data_task
        if self._quitting or task.job is not None or not self._regex_data_again:
            return
        self._regex_data_again = False
        if not task.ok:   # stopped (else it had just ended by itself)
            self.start_regex_data_update()
        self.update_everything.go_on()

    def _regex_data_kept(self) -> str:
        from .. import regex_data
        return ("There is still no regex data." if regex_data.missing()
                else "The regex data wasn't changed.")

    # What is missing (the Flatpak and a source copy come without the game's texts, 1.0.20.8)

    def names_missing(self) -> bool:
        """Currency isn't recognised by name: there is no names file, or only a beginning."""
        from ..pricing.names_update import load_names_file, names_lacking
        return names_lacking(load_names_file(self.names_file()))

    def missing_game_data(self) -> tuple[str, ...]:
        """What the main window's line tells about: "names", "regex", both or nothing. Not
        before the first setup is over: its Game data step has the same buttons."""
        from .. import regex_data
        if not self.settings.first_notice_shown:
            return ()
        return (("names",) if self.names_missing() else ()) + (
            ("regex",) if regex_data.missing() else ())

    def refresh_game_data_line(self) -> None:
        if self.main_window is not None and not self._quitting:
            self.main_window.refresh_game_data_line()

    def _game_data_changed(self) -> None:
        """An update changed: the line looks again when one began or ended, not on every step."""
        seen = tuple((s.running, s.ok) for s in (self.names_task, self.regex_data_task,
                                                 self.update_everything))
        if seen != self._game_data_seen:
            self._game_data_seen = seen
            self.refresh_game_data_line()

    def open_game_data(self) -> None:
        """The line's button, in the main window and in the price window (a click): Settings →
        Game data, at Update everything, or at Update regex data when only that is missing."""
        if self.main_window is None or not self.main_window.isVisible():
            self.open_main_window()
        if self.missing_game_data() == ("regex",):
            self.show_regex_data_setting()
            return
        from .pages.settings import GAME_DATA
        window = self.main_window
        window.show_page("Settings")
        window.settings_page.show_section(GAME_DATA)
        window.settings_page.show_update_everything()

    def _regex_data_done(self, job) -> tuple[bool, str]:
        from ..pricing.names_update import UpdateCancelled
        kept = self._regex_data_kept()
        if isinstance(job.error, UpdateCancelled):
            return False, f"Cancelled. {kept}"
        if job.error is not None:
            return False, f"The update failed: {job.error}. {kept}"
        if job.result.made is None:
            return True, "You already have the newest regex data."
        return True, "The new regex data is ready."

    def show_regex_data_setting(self) -> None:
        """The main window at Settings → Game data, Update regex data in view: where the Regex
        page and Find upgrades lead while there is no regex data."""
        from .pages.settings import GAME_DATA
        window = self.main_window
        window.show_page("Settings")
        window.settings_page.show_section(GAME_DATA)
        window.settings_page.show_regex_data()

    def _user_agent(self) -> str:
        from ..pricing.http import user_agent
        return user_agent(self.settings.trade_contact)

    def _names_done(self, job) -> tuple[bool, str]:
        from ..pricing.names_update import UpdateCancelled, write_names_file
        if isinstance(job.error, UpdateCancelled) or job.cancelled:
            return False, "Cancelled. The names weren't changed."
        if job.error is not None:
            return False, f"The update failed, the names weren't changed: {job.error}"
        if not job.result.data["names"]:   # nothing answered, and there were none before
            return False, "\n".join(["There are still no item names. Try again later.",
                                     *job.result.problems])
        try:
            write_names_file(self.updated_names_path, job.result.data)
            if job.result.pictures:   # RePoE's picture paths, for the Build page
                pictures = self.item_pictures()
                pictures.merge(job.result.pictures, job.result.data.get("updated", ""))
                pictures.save()
        except OSError as exc:
            return False, f"Couldn't save the names: {exc}"
        self._exchange_ids = None   # the next price check uses the new names
        self._prices = None         # (the exchange host's pace is kept: _cx_limiter)
        if job.result.data.get("incomplete"):
            return False, "\n".join(["Many item names are still missing. Try again later.",
                                     *job.result.problems])
        self.names_task.brief = job.result.brief()
        return True, job.result.summary()

    def _names_task_changed(self) -> None:
        if self.price_window is not None:
            task = self.names_task
            self.price_window.set_names_update(task.text, task.running, task.ok)

    def start_trade_data_update(self) -> str | None:
        """Update trade data: the five /data/ lists through the trade client and its rate
        limiter, on a worker thread. Returns why it couldn't start, or None."""
        if self.trade_data_task.running:
            return "The trade data update is already running."
        busy = self.trade_busy_reason()
        if busy:
            return busy
        problem = self._contact_problem()
        if problem:
            return problem
        from ..pricing.trade_data import download
        client, folder, ours = self.trade_client(), self.trade_data_dir, self.leagues.names()
        self.trade_data_task.start(
            lambda report, cancelled: download(client, folder, our_leagues=ours,
                                               report=report, cancelled=cancelled),
            self._trade_data_done, "Starting…")
        return None

    def _trade_data_done(self, job) -> tuple[bool, str]:
        from ..pricing.trade_data import DataCancelled
        result = job.result
        self._trade_stats = None   # the next price check reads what arrived
        self._catalogue = None
        self._site_leagues = False   # and the league list (Settings, the league check)
        self._site_lists = None      # and the base types and categories
        if isinstance(job.error, DataCancelled):
            return False, "Cancelled. The lists downloaded before were saved."
        if job.error is not None:
            return False, f"The update failed: {job.error}"
        self.trade_data_task.brief = result.brief()
        return not result.error, result.summary()

    # ---- league ----

    def current_league(self) -> str | None:
        """The league chosen in Settings, or the dated league running now."""
        return self.settings.league or self.leagues.at(datetime.now())

    def league_choices(self) -> list[str]:
        """Leagues to pick from (Settings, the Runs page's Set league), the current one included, and every
        league of the trade site's downloaded list (v0.25.0)."""
        choices = self.leagues.choices(datetime.now(), self.site_leagues())
        current = self.current_league()
        return choices if current is None or current in choices else [current, *choices]

    def site_lists(self):
        """The trade site's base types and categories from the last Update trade data
        (pricing.site_lists.SiteLists; empty when not downloaded). Read on the first price
        check and again after the next update."""
        if self._site_lists is None:
            from ..pricing.site_lists import SiteLists
            self._site_lists = SiteLists.from_folder(self.trade_data_dir)
        return self._site_lists

    def save_unrecognised_text(self) -> str | None:
        """"Save item text" (v0.25.4): the text this price check already read is written to
        samples/items/unrecognised/ (git-ignored), for a later fix of the parser's data. No
        copy, no clipboard read, nothing sent. Returns the file's path, None on failure."""
        from ..config.paths import SAMPLES_DIR
        window, text = self.price_window, self.price_text
        if window is None or not text:
            return None
        folder = self.unrecognised_dir or SAMPLES_DIR / "items" / "unrecognised"
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        path = folder / f"{stamp}.txt"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for n in range(2, 100):   # two saves in one second: a second file
                if not path.exists():
                    break
                path = folder / f"{stamp}_{n}.txt"
            path.write_text(text, encoding="utf-8", newline="")
        except OSError as exc:
            window.show_saved_text(f"Couldn't save the item text: {exc}", False)
            return None
        window.show_saved_text(f"Saved as samples/items/unrecognised/{path.name}. "
                               f"Tell me about it when it suits you.", True)
        return str(path)

    def site_leagues(self):
        """The trade site's league list from the last Update trade data (a small file, read
        once and again after the next update), or None."""
        if self._site_leagues is False:
            from ..leagues import SiteLeagues
            self._site_leagues = SiteLeagues.from_folder(self.trade_data_dir)
        return self._site_leagues

    def league_problem(self) -> str:
        """Why the current league can't be used (none chosen, ended, not on the trade site),
        or "" (leagues.league_problem). Price checks send nothing while there is one."""
        from ..leagues import league_problem
        return league_problem(self.current_league(), datetime.now(), self.leagues,
                              self.site_leagues())

    def set_league(self, league: str) -> None:
        """Choose the current league (applies at once). Runs that start from now on get it;
        runs already stored keep theirs (fix those on the Runs page)."""
        self.settings.league = league
        self.settings.save(self.settings_path)
        if self.tracker is not None:
            self.tracker.league = league

    # ---- pricing (built on first use: nothing is loaded or sent until a price check) ----

    def pricing_league(self) -> str | None:
        """The league price checks search: the League setting (same as runs are tagged with)."""
        return self.current_league()

    def trade_limiter(self):
        """(the trade site's rate limiter, its TradeConfig): built without any network
        client, with the hits and restrictions saved before a restart (userdata/
        trade_rate_state.json; decided by the maintainer 2026-12-07). The trade client uses it."""
        if self._trade_limiter is None:
            from ..pricing.ratelimit import LimiterStateFile
            from ..pricing.trade import TradeConfig, new_limiter
            config = TradeConfig.from_file()
            limiter = new_limiter(config)
            LimiterStateFile(Path(self.settings_path).parent
                             / "trade_rate_state.json").attach(limiter)
            limiter.careful = self.settings.trade_pacing == "careful"   # 1.0.7.1
            self._trade_limiter = (limiter, config)
        return self._trade_limiter

    def trade_client(self):
        """The trade site client, created on first use. Its requests carry the contact from
        Settings (read on every request, so a change applies at once)."""
        if self._trade is None:
            from ..pricing.http import user_agent
            from ..pricing.ratelog import RateLimitLog
            from ..pricing.trade import TradeClient
            log = RateLimitLog(Path(self.settings_path).parent / "trade_rate_limits.log")
            limiter, config = self.trade_limiter()
            self._trade = TradeClient(self._transport(),
                                      lambda: user_agent(self.settings.trade_contact),
                                      config=config, limiter=limiter, log=log)
            self._trade.on_raw_fetch = self._save_fetch_sample
        return self._trade

    def price_cache(self):
        """Currency/stackable prices (poe.ninja or Currency Exchange), created on first use."""
        if self._prices is None:
            from ..pricing.http import user_agent
            from ..pricing.prices import PriceCache, PricingConfig
            self._prices = PriceCache(PricingConfig.from_file(names_path=self.names_file()),
                                      self._transport(),
                                      lambda: user_agent(self.settings.trade_contact),
                                      cache_dir=Path(self.settings_path).parent / "price_cache",
                                      limiter=self._cx_limiter)
            self._cx_limiter = self._prices.limiter
        return self._prices

    def _transport(self):
        if self._http is None:
            from ..pricing.http import UrllibTransport
            self._http = UrllibTransport()
        return self._http

    def set_trade_contact(self, contact: str) -> str | None:
        """Save the User-Agent contact (applies at once). Returns a problem, or None."""
        from ..pricing.http import ContactMissing, user_agent
        contact = " ".join(contact.split())
        if contact:
            try:
                user_agent(contact)
            except ContactMissing:
                pass
            except ValueError as exc:
                return str(exc).capitalize() + "."
        self.settings.trade_contact = contact
        self.settings.save(self.settings_path)
        return None

    def open_first_setup(self) -> None:
        """Settings → Appearance "Run the setup again" (v0.79.20), the notification's click
        and the main window's first opening while the setup waits (1.0.0.1): the setup window
        in front, or the one already open brought to the front."""
        from . import first_setup
        window = getattr(self, "first_setup", None)
        if window is not None and window.isVisible():
            first_setup.bring_to_front(window)
            return
        self.first_setup = first_setup.open_window(self)

    def game_in_front(self) -> bool:
        """Is PoE2 the window in front right now (1.0.0.1: nothing opens over the game)? Asked
        at once, by the window's title and class like the hotkeys' check, also with every
        hotkey switched off. A window lookup only: the game's process is never opened."""
        if self._game_matcher is None:
            self._game_matcher = GameWindowMatcher.from_file()
        try:
            return self._game_matcher.matches(self._backend().foreground_window())
        except OSError:
            return False

    def _notification_clicked(self, kind: str) -> None:
        """A click on one of our Windows notifications (1.0.0.1)."""
        if kind == "setup" and (self.setup_waiting or self.first_setup_open()):
            self.open_first_setup()
        elif kind == "update":
            self.open_main_window()   # its banner shows the update

    def first_setup_open(self) -> bool:
        window = getattr(self, "first_setup", None)
        return window is not None and window.isVisible()

    def set_map_timer_pauses(self, on: bool) -> None:
        """Settings → Tracking "Pause the map timer while in your hideout or a town"
        (v0.79.18): applies at once to the overlay, the Session and the Runs page; the
        stored runs don't change."""
        self.settings.map_timer_pauses = bool(on)
        self.settings.save(self.settings_path)
        if self.tracker is not None:
            self.tracker.pause_in_hubs = bool(on)
        self.refresh()

    # ---- Discord Rich Presence (feature/discord-presence, docs/discord-presence.md) ----

    FIRST_ON_PARTS = ("discord_show_area", "discord_show_time", "discord_show_button")
    """Ticked by the presence's first turn-on (the user's choice of 2026-12-17). The character
    line is left off: it needs My characters and can be stale after switching character."""

    def discord_parts(self):
        from ..discord_presence.presence import Parts
        s = self.settings
        return Parts(session_time=s.discord_show_time, character=s.discord_show_character,
                     area=s.discord_show_area, button=s.discord_show_button,
                     area_level=s.discord_show_area_level, map_count=s.discord_show_map_count)

    def discord_facts(self):
        """What the tracker already knows, for Discord: nothing is read for it. Not playing
        once the log's play session has ended (the game's "Closing game gracefully" line) or
        the tick's window lookup found PoE2's window gone (a crash writes no line)."""
        from ..discord_presence.presence import Facts
        tracker = self.tracker
        if tracker is None or tracker.session is None or self._game_window_open is False:
            return Facts()
        current = self.live.current_record() if self.live is not None else None
        level_up = current[1] if current else None
        maps = sum(1 for r in tracker.session.runs if r.run_type == "map")   # as summarize
        return Facts(playing=True, session_start=tracker.session.started_at,
                     in_area=tracker.location_category is not None,
                     area_category=tracker.location_category, area_name=tracker.location_name,
                     area_level=tracker.location_level, maps=maps,
                     level=level_up.level if level_up else None,
                     char_class=level_up.char_class if level_up else None)

    def refresh_discord(self) -> None:
        """On the existing tick (refresh) and on a change in Settings: Discord is sent the
        presence only when it differs from what was last sent (an area change, a level-up, a
        new session, a part switched, the game closed: then it is cleared). Off: nothing,
        and nothing is imported or connected."""
        if not self.settings.discord_presence:
            self.stop_discord()
            return
        if self.discord is None:
            from ..discord_presence.presence import Config, DiscordPresence
            self.discord = DiscordPresence(Config.load(), APP_NAME)
        try:
            self.discord.refresh(self.discord_facts(), self.discord_parts())
        except Exception:   # never the tracking's problem; Settings says what happened
            traceback.print_exc()

    def _keep_current_character(self) -> None:
        """Save the current character when a line or a pick changed it to another one (kept
        across restarts and logins; a line naming the same one again writes nothing)."""
        if self.live is None or self.live.current is None:
            return
        saved = self.settings.playing_as.get("name") if self.settings.playing_as else None
        if not saved or saved.casefold() != self.live.current.name.casefold():
            self.settings.playing_as = self.live.current.to_setting()
            self.settings.save(self.settings_path)

    LEVEL_UNKNOWN = "level unknown"
    """"Playing as"'s label for a character without a level-up in the log or the history
    (so it is clear why Discord's first line is empty)."""

    def character_choices(self) -> list[tuple[str, str, bool]]:
        """"Playing as" (the Session page and the tray show the same): (name, label, current)
        for each of My characters, the label with its last known level and class
        ("Kestrel · Level 31 Smith of Kitava"); empty when My characters is empty."""
        names = self.settings.my_characters
        if not names:
            return []
        if self.live is not None:
            known = self.live.characters
            current = self.live.current_record()
            chosen = current[0].casefold() if current else None
        else:   # no Client.txt: the saved choice, names only
            known = {}
            chosen = str(self.settings.playing_as.get("name", "")).casefold() or None
        from ..characters_view import ordered_for_playing_as
        out = []
        for name in ordered_for_playing_as(names, self.character_league, self.current_league()):
            record = known.get(name.casefold())
            label = (f"{name} · Level {record.level} {record.char_class}" if record
                     else f"{name} · {self.LEVEL_UNKNOWN}")
            out.append((name, label, name.casefold() == chosen))
        return out

    def pick_character(self, name: str) -> None:
        """"Playing as" (the Session page or the tray): this one of My characters is played
        from now on, until a newer level-up, death or own local chat line names another.
        Saved at once; Discord's presence and the other "Playing as" follow at once. Never a
        game action and never a focus change."""
        if not any(n.casefold() == name.casefold() for n in self.settings.my_characters):
            return
        now = datetime.now()
        if self.live is not None:
            self.live.pick_character(name, now)
            self._keep_current_character()
        else:
            from ..live import CurrentCharacter
            self.settings.playing_as = CurrentCharacter(name, now.replace(microsecond=0)) \
                .to_setting()
            self.settings.save(self.settings_path)
        self.refresh_discord()
        window = getattr(self, "main_window", None)
        if window is not None:
            window.session_page.show_playing()

    def start_character_scan(self, path) -> None:
        """My characters' last level and class, and every level-up name's level chain but
        the hidden ones, from the whole Client.txt, once per tracking start, on a worker
        thread at the lowest priority (character_scan.py): the first time all of it, later
        only what it gained since the stored point (a name new to My characters: the whole
        log for that name only). Never blocks."""
        from .rebuild_job import CharacterScanThread
        old = self.character_scan_job
        if old is not None:
            old.cancel()
            self.character_scan_job = None
        saved = self.store.scan_point()
        # names new to My characters: the scan's first pass reads the whole log for them
        # ("reading your log…"; with no saved point everything is read anyway)
        self.character_scan_new = tuple(n for n in self.settings.my_characters
                                        if saved is not None and n.casefold() not in saved.names)
        job = CharacterScanThread(path, self.settings.my_characters, saved,
                                  self.settings.hidden_characters, self.store.chain_point())
        self.character_scan_job = job
        if not self.threads.start(job, self._character_scan_finished,
                                  QThread.Priority.LowestPriority):
            self.character_scan_job = None   # the app is quitting
            self.character_scan_new = ()

    def _character_scan_finished(self, job) -> None:
        if self.character_scan_job is not job:   # replaced by a newer start, or quitting
            return
        self.character_scan_job = None
        self.character_scan_new = ()
        if job.error:
            print(f"character scan: {job.error}", file=sys.stderr)
        if job.result is None:
            self.seen_changed()
            return
        self.character_scan_seconds = job.seconds
        result = job.result
        hidden = {n.casefold() for n in self.settings.hidden_characters}
        for key in [k for k in result.chains if k in hidden]:   # hidden while it read
            del result.chains[key]
        try:
            self.store.save_character_scan(result.known, result.point, result)
        except Exception:   # the scan is a help, never the tracking's problem
            traceback.print_exc()
        if self.live is not None:
            self.live.add_known(result.known)
        self._keep_current_character()
        self.refresh_discord()
        window = self.main_window
        if window is not None:
            window.session_page.show_playing()
        self.seen_changed()

    # ---- "Seen in your log" (feature/char-suggestions, docs/discord-presence.md) ----

    def seen_characters(self) -> list:
        """Settings → Tracking's "Seen in your log": the stored level chains of names not in
        My characters and not hidden, the likeliest own characters first
        (character_scan.rank)."""
        from ..character_scan import rank
        skip = {n.casefold() for n in self.settings.my_characters}
        skip |= {n.casefold() for n in self.settings.hidden_characters}
        try:
            chains = self.store.level_chains()
        except Exception:   # a closed or damaged store: nothing to suggest
            return []
        return sorted((c for k, c in chains.items() if k not in skip and c.levels), key=rank)

    def reading_names(self) -> list[str]:
        """Names whose whole-log read runs now ("reading your log…"): "Show again"'s, and the
        names new to My characters while the start's scan reads them."""
        names = [job.only[0] for job in self.name_scans.values() if job.only]
        if self.character_scan_job is not None:
            names += list(self.character_scan_new)
        return names

    def add_character(self, name: str) -> str:
        """"Add" (the picker's Seen rows, "Add manually", the tick, the hint): the name joins
        My characters, saved at once (tracking restarts; the scan reads the whole log for
        that name only, "reading your log…" meanwhile; a hidden name is shown again). Only
        ever on the user's click. Returns why it wasn't added ("" when it was)."""
        from dataclasses import replace
        name = name.strip()
        if not name:
            return "Type the character's name first."
        if any(c.isspace() or c in ",:;" for c in name) or len(name) > 40:
            return "A character's name has no spaces or punctuation like , : ;"
        if any(n.casefold() == name.casefold() for n in self.settings.my_characters):
            return f"{name} is already one of My characters."
        new = replace(self.settings, my_characters=[*self.settings.my_characters, name],
                      hidden_characters=list(self.settings.hidden_characters))
        self.apply_settings(new)
        self.seen_changed()
        return ""

    def remove_character(self, name: str) -> None:
        """"Remove" (or unticking "mine"): out of My characters, saved at once; it goes back
        to "Seen in your log" (its stored chain stays; its league pick goes with it)."""
        from dataclasses import replace
        key = name.casefold()
        keep = [n for n in self.settings.my_characters if n.casefold() != key]
        if len(keep) == len(self.settings.my_characters):
            return
        self.apply_settings(replace(self.settings, my_characters=keep))
        self.seen_changed()

    def character_league(self, name: str) -> str:
        """A character's league: the user's pick, else the guess from its first level-up
        (leagues.guess_league)."""
        from ..characters_view import league_of
        from ..leagues import guess_league
        try:
            chains = self.store.level_chains()
        except Exception:
            chains = {}
        return league_of(name, self.settings.league_pick, chains,
                         lambda t: guess_league(t, self.leagues, datetime.now()))[0]

    def set_character_league(self, name: str, league: str) -> None:
        """The league drop-down of a row: the user's pick, kept and always winning over the
        guess ("" goes back to the guess)."""
        if league.strip() == self.settings.league_pick(name):
            return
        self.settings.set_league_pick(name, league)
        self.settings.save(self.settings_path)
        window = self.main_window
        if window is not None:
            window.session_page.show_playing()
        self._fill_character_menu()
        self.seen_changed()

    def character_view(self):
        """The character picker's content (characters_view.build), from the settings and the
        stored scan only."""
        from ..characters_view import build
        from ..leagues import guess_league
        try:
            chains = self.store.level_chains()
            named = {k: v.named_at for k, v in
                     self.store.known_characters(self.settings.my_characters).items()
                     if v.named_at is not None}
        except Exception:   # a closed store: names only
            chains, named = {}, {}
        now = datetime.now()
        return build(self.settings.my_characters, self.settings.league_pick, chains, named,
                     self.settings.hidden_characters, self.reading_names(),
                     lambda t: guess_league(t, self.leagues, now), self.league_choices(),
                     self.current_league())

    def hide_character(self, name: str) -> None:
        """"Not me": the name is never listed or hinted again, and its stored level chain is
        deleted (only the hidden name stays, in the settings)."""
        key = name.casefold()
        job = self.name_scans.pop(key, None)
        if job is not None:
            job.cancel()
        self.settings.seen_leagues.pop(key, None)   # nothing of it kept but the name
        if not any(n.casefold() == key for n in self.settings.hidden_characters):
            self.settings.hidden_characters.append(name)
        self.settings.save(self.settings_path)
        try:
            self.store.delete_level_chain(name)
        except Exception:
            traceback.print_exc()
        if self.character_hint_name is not None and self.character_hint_name.casefold() == key:
            self.character_hint_name = None
        self.seen_changed()

    def show_character_again(self, name: str) -> None:
        """"Show again" (Hidden names): the name leaves the hidden list and one read of the
        whole log for that name only, at the lowest priority, restores its level chain
        ("reading your log…" on its row until then). The only whole-log read besides the
        start's scan (docs/discord-presence.md)."""
        from .rebuild_job import CharacterScanThread
        key = name.casefold()
        self.settings.hidden_characters = [n for n in self.settings.hidden_characters
                                           if n.casefold() != key]
        self.settings.save(self.settings_path)
        path = self.settings.resolve_client_txt()
        if path is not None and path.is_file() and key not in self.name_scans:
            job = CharacterScanThread(path, (), None, only=(name,))
            self.name_scans[key] = job
            if not self.threads.start(job, self._name_scan_finished,
                                      QThread.Priority.LowestPriority):
                self.name_scans.pop(key, None)   # the app is quitting
        self.seen_changed()

    def _name_scan_finished(self, job) -> None:
        key = job.only[0].casefold()
        if self.name_scans.get(key) is not job:   # hidden again, or quitting
            return
        del self.name_scans[key]
        if job.error:
            print(f"character scan: {job.error}", file=sys.stderr)
        hidden = {n.casefold() for n in self.settings.hidden_characters}
        if job.result and key not in hidden:
            try:
                self.store.replace_level_chains(job.result)
            except Exception:
                traceback.print_exc()
        self.seen_changed()

    def character_hint(self):
        """The main window's one calm hint: the level chain of a name likely the user's own
        (complete from level 2, at least level 10), not in My characters, not hidden and not
        hinted before; the one shown now stays until answered. None: no hint."""
        seen = self.seen_characters()
        if self.character_hint_name is not None:
            key = self.character_hint_name.casefold()
            for chain in seen:
                if chain.name.casefold() == key:
                    return chain
            self.character_hint_name = None
        done = {n.casefold() for n in self.settings.character_hints_shown}
        for chain in seen:
            if chain.hint_worthy and chain.name.casefold() not in done:
                return chain
        return None

    def character_hint_shown(self, name: str) -> None:
        """The hint was on screen in the visible main window: never shown again for it."""
        self.character_hint_name = name
        if not any(n.casefold() == name.casefold() for n in self.settings.character_hints_shown):
            self.settings.character_hints_shown.append(name.casefold())
            self.settings.save(self.settings_path)

    def close_character_hint(self) -> None:
        self.character_hint_name = None
        self.seen_changed()

    def seen_changed(self) -> None:
        """The list or the hint may have changed: Settings → Tracking's list and the main
        window's hint follow (nothing is built for it while the main window isn't)."""
        window = self.main_window
        if window is not None:
            window.settings_page.refresh_characters()
            window.refresh_character_hint()

    def _fill_character_menu(self) -> None:
        if getattr(self, "tray", None) is not None:
            self.tray.set_characters(self.character_choices())

    def stop_discord(self) -> None:
        """Clear the presence and let go of Discord (the option off, the app quitting)."""
        presence, self.discord = self.discord, None
        if presence is not None:
            presence.stop()

    def discord_state(self) -> str:
        """One sentence for Settings → Discord."""
        from ..discord_presence.presence import NO_ID, OFF, Config
        if not Config.load().ready:
            return NO_ID
        if not self.settings.discord_presence:
            return OFF
        return self.discord.state if self.discord is not None else OFF

    def set_discord(self, **changes) -> None:
        """Settings → Discord's switches (applied at once). The first turn-on ever ticks
        FIRST_ON_PARTS first (`discord_defaults_given`), then the given changes apply."""
        if changes.get("discord_presence") and not self.settings.discord_defaults_given:
            for key in self.FIRST_ON_PARTS:
                setattr(self.settings, key, True)
            self.settings.discord_defaults_given = True
        for key, value in changes.items():
            setattr(self.settings, key, bool(value))
        self.settings.save(self.settings_path)
        self.refresh_discord()
        if self.discord is not None:
            self.discord.wait_idle(0.5)   # so Settings' line says how it went

    def set_catch_up_on_start(self, on: bool) -> None:
        """Settings → Tracking "Catch up on maps played while the app was closed" (v0.50.0):
        used at the next start."""
        self.settings.catch_up_on_start = bool(on)
        self.settings.save(self.settings_path)

    def set_copy_release(self, ms: int) -> None:
        """Settings → Diagnostics: when the item copy lets go of the Ctrl and Alt it pressed
        (applies at once: read at each copy; 30 ms the default, 1.0.0.41)."""
        from ..config.settings import COPY_RELEASE_CHOICES
        from ..hotkeys import copy as copy_keys
        if ms not in COPY_RELEASE_CHOICES:
            return
        self.settings.copy_release_ms = ms
        self.settings.save(self.settings_path)
        copy_keys.RELEASE_SECONDS = ms / 1000

    def set_save_trade_samples(self, on: bool) -> None:
        """Settings: save cleaned fetch responses to samples/trade_fetch (applies at once)."""
        self.settings.save_trade_samples = bool(on)
        self.settings.save(self.settings_path)

    def _save_fetch_sample(self, raw) -> None:
        """Runs on the search's worker thread, right after the fetch the user's click sent."""
        if self.settings.save_trade_samples:
            from ..pricing.fetch_samples import save_fetch
            save_fetch(self.samples_dir / "trade_fetch", raw, self.pricing_league() or "")

    def set_pob(self, **changes) -> None:
        """Build page (applies at once): pob_folder, pob_build, pob_idle_minutes,
        pob_rank_mode, pob_more_open. A new folder or build ends the worker; a new
        keep-loaded time re-arms (or fires) the idle timer of a running worker."""
        from dataclasses import replace
        from ..config.settings import pob_keep_minutes
        if "pob_idle_minutes" in changes:
            changes["pob_idle_minutes"] = pob_keep_minutes(changes["pob_idle_minutes"])
        old, self.settings = self.settings, replace(self.settings, **changes)
        self.settings.save(self.settings_path)
        if (old.pob_folder, old.pob_build) != (self.settings.pob_folder, self.settings.pob_build):
            self.stop_pob()
            self._compare_build_changed()
            return
        if self._pob is not None:
            self._pob.rank_mode = self.settings.pob_rank_mode
        if old.pob_idle_minutes != self.settings.pob_idle_minutes:
            self._pob_arm_idle()
        if old.pob_rank_mode != self.settings.pob_rank_mode:
            self._pob_rerank()

    def set_pob_sets(self, sets: dict | None) -> None:
        """Build page: the item set, skill set and tree for the chosen build ({"item_set",
        "skill_set", "spec"}; None = the PoB file's). Saved per build in our settings only;
        applied in memory before the next load. A shown item is compared again."""
        key = self.settings.pob_build
        if not key:
            return
        builds = dict(self.settings.pob_build_sets)
        if sets:
            builds[key] = dict(sets)
        else:
            builds.pop(key, None)
        self.settings.pob_build_sets = builds
        self.settings.save(self.settings_path)
        if self._pob is not None:
            self._pob.set_sets(self.pob_sets())
        self._compare_build_changed()
        window = self.compare_window
        if window is not None and window.isVisible() and window.build.state != "hidden":
            self.start_pob_compare(window)

    def pob_builds_folder(self) -> Path:
        from ..pob.builds import default_builds_folder
        folder = self.settings.pob_builds_folder
        return Path(folder) if folder else default_builds_folder()

    def pob_scan_builds(self):
        """Build page: the builds folder's PoE2 builds (subfolders too), newest first. Read
        only when the page opens or on Refresh."""
        from ..pob.builds import scan_builds
        return scan_builds(self.pob_builds_folder())

    def pob_details(self):
        """(builds.BuildDetails or None, the problem, the changed slots) for the Build page:
        the chosen build as comparisons use it (working copy, chosen sets), its stored
        numbers from the file. Read from the file only; never starts PoB."""
        from ..pob.builds import BuildFileError, read_details
        path = self.settings.pob_build
        if not path:
            return None, "", []
        if not Path(path).is_file():
            return None, f"The build file isn't there: {path}.", []
        sets = self.pob_sets()
        working = self.pob_working_copy()
        xml, changed = None, []
        try:
            if working is not None and working.applies_to(Path(path)):
                xml = working.xml(sets)
                changed = [slot for slot, _name in working.differing_slots(sets)]
            return read_details(path, sets, xml), "", changed
        except BuildFileError as exc:
            return None, str(exc), []
        except Exception as exc:   # never crash the page over a strange file
            return None, f"The build file can't be read: {exc}", []

    def bonded_active(self, details=None) -> bool | None:
        """Whether the chosen build can use Bonded rune and idol lines (Path of Building's
        rule, pob/bonded.py): the item tooltips dim them when it can't. None without a
        build or when the rule's tree nodes aren't known. Read from the files only (cached
        by the build file's time and the sets); never starts PoB."""
        from ..pob import bonded
        path = self.settings.pob_build
        if not path:
            return None
        try:
            stamp = Path(path).stat().st_mtime
        except OSError:
            return None
        working = self.pob_working_copy()
        key = (path, stamp, str(self.settings.resolve_pob_folder()), repr(self.pob_sets()),
               id(working))
        if getattr(self, "_bonded_cache", (None,))[0] == key:
            return self._bonded_cache[1]
        if details is None:
            details = self.pob_details()[0]
        value = None
        if details is not None:
            value = bonded.can_use_bonded(
                details.allocated, [l for g in details.gear for l in g.raw.splitlines()],
                self.settings.resolve_pob_folder(), details.info.tree_version)
        self._bonded_cache = (key, value)
        return value

    def set_pob_dps_skill(self, choice: dict | None) -> None:
        """Build page: the DPS skill for the chosen build ({"index","group","skill"},
        {"full": True}, or None = PoB's main skill). Saved per build; never written to the
        PoB file. Applied before the next comparison; a shown item is compared again."""
        builds = dict(self.settings.pob_dps_skills)
        key = self.settings.pob_build
        if not key:
            return
        if choice:
            builds[key] = dict(choice)
        else:
            builds.pop(key, None)
        self.settings.pob_dps_skills = builds
        self.settings.save(self.settings_path)
        if self._pob is not None:
            self._pob.set_dps_choice(self.pob_dps_choice())
        self._compare_build_changed()
        window = self.compare_window
        if window is not None and window.isVisible() and window.build.state != "hidden":
            self.start_pob_compare(window)

    def _pob_rerank(self) -> None:
        """The best-slot rule changed: shown results are ranked again (no new calculation;
        pinned cards too: the rule is how results are shown, not the build)."""
        if self.compare_windows is not None:
            self.compare_windows.rerank(self.settings.pob_rank_mode)

    def pob_build_skills(self):
        """(the build's skills (build_file.SkillChoice), whether it uses PoB's Full DPS) for
        the Build page, read from the build file (no PoB process)."""
        if not self.settings.pob_build:
            return [], False
        from ..pob.build_file import read_build
        try:
            _text, info, _fp = read_build(Path(self.settings.pob_build))
        except (OSError, ValueError, SyntaxError):
            return [], False
        return info.skills, info.uses_full_dps

    def pob_folder_status(self) -> tuple[str, bool, str]:
        """(what the folder is or what's wrong, ok, the outdated warning) for Settings."""
        from ..pob.engine import check_pob_folder, outdated_warning, pob_version
        folder = self.settings.resolve_pob_folder()
        problem = check_pob_folder(folder)
        if problem:
            return problem + ".", False, ""
        version, date = pob_version(folder)
        text = f"Path of Building {version}" + (f" ({date})" if date else "") + f" in {folder}"
        return text, True, outdated_warning(folder)

    def pob_working_state(self):
        """The working copy for the Build page (engine.WorkingState), None without a build.
        Read without waiting for a running comparison (it only reads the copy's file)."""
        comparer = self._pob   # never built just for the page
        if comparer is not None:
            return comparer._working_state()
        working = self.pob_working_copy()
        if working is None:
            return None
        from ..pob.engine import WorkingState
        build = Path(self.settings.pob_build)
        if not working.applies_to(build):
            return WorkingState([], False)
        try:
            slots = working.differing_slots(self.pob_sets())
        except Exception:
            slots = []
        return WorkingState(slots, working.source_changed(build))

    def pob_build_status(self) -> tuple[list[str], bool | None]:
        """(lines describing the build, ok); ok None = no build chosen."""
        if not self.settings.pob_build:
            return ["No build chosen: the build comparison has nothing to compare with."], None
        from ..pob.build_file import read_build
        try:
            _text, info, _fp = read_build(Path(self.settings.pob_build))
        except (OSError, ValueError, SyntaxError) as exc:   # SyntaxError: bad XML
            return [f"The build file can't be read: {exc}"], False
        return info.describe(), True

    def set_price_mods_ticked(self, ticked: bool) -> None:
        """Settings: tick all mods when the price window opens (applies to the next check)."""
        self.settings.price_mods_ticked = bool(ticked)
        self.settings.save(self.settings_path)

    def set_trade_pacing(self, value: str) -> None:
        """Settings → Trade pacing (1.0.7.1): "standard" or "careful", applied at once to the
        trade limiter (its counts are kept either way) and the price window's budget line."""
        from ..config.settings import TRADE_PACING_CHOICES
        value = value if value in TRADE_PACING_CHOICES else "standard"
        self.settings.trade_pacing = value
        self.settings.save(self.settings_path)
        if self._trade_limiter is not None:
            self._trade_limiter[0].careful = value == "careful"
        self.update_budget()

    def set_price_req_level_ticked(self, ticked: bool) -> None:
        """Settings: the Required Level chip starts ticked (1.0.2.15; the next check)."""
        self.settings.price_req_level_ticked = bool(ticked)
        self.settings.save(self.settings_path)

    def set_runeshape_read(self, on: bool) -> str:
        """Settings: read the Runeshape panel when nothing is copied (1.0.1.22). Refused
        (returns why) when Windows has no English text recognition, or this system no
        picture of the game."""
        from .. import screen
        if on and screen.runeshape_missing():
            return screen.runeshape_missing()
        if on:
            from ..screen import ocr
            if not ocr.english_available():
                return ocr.NOT_INSTALLED   # never installed by us
        self.settings.runeshape_read = bool(on)
        self.settings.save(self.settings_path)
        if not on and self._runeshape is not None:
            self._runeshape.close("setting")
        return ""

    def set_ritual_read(self, on: bool) -> None:
        """Settings: read the Ritual window when nothing is copied (docs/ritual-prices.md)."""
        from .. import screen
        self.settings.ritual_read = bool(on) and not screen.missing()
        self.settings.save(self.settings_path)
        if not on and self._runeshape is not None:
            self._runeshape.close("setting")

    def screen_note_wanted(self) -> str:
        """The main window's one-time note to players from before the two screen settings were on
        by default: "both", the one that is off ("ritual", "runeshape"), or "" (none; also
        where this system has no picture of the game)."""
        from .. import screen
        s = self.settings
        if s.screen_note_shown and not self.screen_note_open:
            return ""
        off = [name for name, on, missing in (
            ("ritual", s.ritual_read, screen.missing()),
            ("runeshape", s.runeshape_read, screen.runeshape_missing())) if not on and not missing]
        return "" if not off else "both" if len(off) == 2 else off[0]

    def screen_note_seen(self) -> None:
        """It stood in the visible main window: never at another start."""
        self.screen_note_open = True
        if not self.settings.screen_note_shown:
            self.settings.screen_note_shown = True
            self.settings.save(self.settings_path)

    def close_screen_note(self, turn_on: bool) -> str:
        """Its button (both on) or "Not now". Returns why something couldn't be turned on."""
        problem = ""
        if turn_on:
            self.set_ritual_read(True)
            if not self.settings.runeshape_read:
                problem = self.set_runeshape_read(True)
        if not problem:
            self.screen_note_open = False
        window = self.main_window
        if window is not None:
            window.settings_page.sync_immediate()
            window.refresh_screen_note()
        return problem

    def set_runeshape_close_seconds(self, seconds: int) -> None:
        """Settings: the Runeshape prices' time limit (1.0.15.41; from the next press on)."""
        self.settings.runeshape_close_seconds = int(seconds)
        self.settings.save(self.settings_path)

    def set_runeshape_save_crops(self, on: bool) -> None:
        """Settings: save each found panel's crop to userdata/ocr_debug/ (the last 20)."""
        self.settings.runeshape_save_crops = bool(on)
        self.settings.save(self.settings_path)

    def set_price_collapse_accounts(self, on: bool) -> None:
        """Settings: collapse listings by account (v0.77.0; applies to the next Search)."""
        self.settings.price_collapse_accounts = bool(on)
        self.settings.save(self.settings_path)

    def set_overlay_opacity(self, percent: int, save: bool = True) -> None:
        """Settings slider: applied at once (also while dragging); saved when `save`."""
        self.settings.overlay_opacity = theme.clamp_opacity(percent)
        self.window.set_opacity(self.settings.overlay_opacity)
        if save:
            self.settings.save(self.settings_path)

    def set_picker_size(self, percent: int, save: bool = True) -> None:
        """Settings slider: the regex picker's size, used from its next opening (an open
        picker keeps its size until then); saved when `save`."""
        from .regex_picker import clamp_scale
        self.settings.picker_size = clamp_scale(percent)
        if save:
            self.settings.save(self.settings_path)

    def set_theme(self, which: str, key: str) -> None:
        """Settings > Appearance (applies at once, also to open windows; saved): `which` is
        "main" (the main window) or "ingame" (the overlay, the price window and its item
        tooltip, the build comparison, the currency exchange and the regex picker). Each
        setting leaves the other alone."""
        from ..config.settings import THEME_KEYS
        if key not in THEME_KEYS or which not in ("main", "ingame"):
            return
        if which == "main":
            self.settings.theme_main = key
            if self.main_window is not None:
                self.main_window.set_theme(key)
            self.tray.set_theme(themes.get(key, themes.DEFAULT_MAIN))
            self.refresh_app_icon()
        else:
            self.settings.theme_ingame = key
            self.window.set_theme(key)
            for window in (self.regex_picker, self.price_window, self.compare_windows,
                           self.exchange_window):
                if window is not None:
                    window.set_theme(key)
            if self.loot_flow is not None:
                self.loot_flow.set_theme(key)
        self.festive.sync()
        self.settings.save(self.settings_path)

    def set_festive_option(self, name: str, on: bool) -> None:
        """Settings > Appearance (1.0.0.44, applies at once, saved): "festive_decorations" (the
        Yule theme's stripes, snowflakes, hat and garlands), "festive_snow" (the main window's
        snowfall), "festive_twinkle" (the lights' twinkling) or "festive_twinkle_ingame" (the
        in-game garlands' twinkling over the game in town and hideout); since 1.0.9.5 also
        "reduce_motion" (every theme's animation off, Yule's included: `Festive.motion_on`)."""
        if name not in ("festive_decorations", "festive_snow", "festive_twinkle",
                        "festive_twinkle_ingame", "reduce_motion"):
            return
        setattr(self.settings, name, bool(on))
        if name == "festive_decorations":
            themes.set_festive(bool(on))   # a new Yule theme object: every window re-applies
            self.app_icon_shade = None
            for which, key in (("main", self.settings.theme_main),
                               ("ingame", self.settings.theme_ingame)):
                self.set_theme(which, key)
        self.festive.sync()
        self.settings.save(self.settings_path)

    def set_price_window_opacity(self, percent: int, save: bool = True) -> None:
        """Settings slider: applied at once to an open/built price window; saved when `save`."""
        self.settings.price_window_opacity = theme.clamp_opacity(percent)
        if self.price_window is not None:
            self.price_window.set_opacity(self.settings.price_window_opacity)
        if save:
            self.settings.save(self.settings_path)

    # ---- settings ----

    def apply_settings(self, new: Settings) -> None:
        mine = {n.casefold() for n in new.my_characters}
        if any(n.casefold() in mine for n in new.hidden_characters):
            # a hidden name typed into My characters is shown again: the scan below reads
            # the whole log for it (a name new to My characters), its chain restored
            new.hidden_characters = [n for n in new.hidden_characters
                                     if n.casefold() not in mine]
        old, self.settings = self.settings, new
        new.save(self.settings_path)
        if (old.client_txt, old.my_characters, old.idle_timeout_minutes) != (
                new.client_txt, new.my_characters, new.idle_timeout_minutes):
            self.start_tracking()
        if (self.hotkey_bindings(old) != self.hotkey_bindings(new)
                or old.hotkeys_off != new.hotkeys_off):
            self.start_hotkeys()
        self.refresh()

    # ---- overlay and main window ----

    @property
    def overlay_visible(self) -> bool:
        return self.settings.overlay_visible

    def set_overlay_visible(self, visible: bool) -> None:
        self.settings.overlay_visible = visible
        self.settings.save(self.settings_path)
        if visible:
            shown = self.window.isVisible()
            self.window.show()
            self.refresh()
            if not shown:       # now it has its size
                back_on_screen(self.window)
        else:
            self.window.hide()
        if self.main_window is not None:
            self.main_window.settings_page.sync_immediate()

    def reset_overlay_position(self) -> QPoint:
        """Move the overlay (full panel or collapsed square, whichever is showing) back to
        its default place on the main screen, and remember it. Returns the new position."""
        screen = QApplication.primaryScreen()
        origin = screen.availableGeometry().topLeft() if screen is not None else QPoint(0, 0)
        target = QPoint(origin.x() + DEFAULT_OVERLAY_POS[0], origin.y() + DEFAULT_OVERLAY_POS[1])
        self.window.move(target)
        if self.window.isVisible():
            self.window.raise_()
        self._remember_position(self.window.pos())
        return self.window.pos()

    def refresh_app_icon(self, *_args) -> None:
        """The logo in the tray, on the taskbar button and in the title bars: the main window
        theme's accent on a dark taskbar, its darker ink on a light one (v0.40.0). Re-read at
        start, on a main theme switch, when Windows' colours change, when the tray menu or the
        main window opens; no timer. Set again only when theme or shade changed."""
        t = themes.get(self.settings.theme_main, themes.DEFAULT_MAIN)
        shade = (t.key, bool(self.taskbar_light()), t.festive)
        if shade == self.app_icon_shade:
            return
        self.app_icon_shade = shade
        # Yule (1.0.0.44): the logo wears its Santa hat (hand-drawn at 16-24 px, app_icon.HAT_PIXELS)
        hat = (t.accent, t.text) if t.festive else None
        icon = app_icon.icon(app_icon.taskbar_colour(t, shade[1]), hat=hat)
        self.tray.set_icon(icon)
        self.qt_app.setWindowIcon(icon)

    def open_main_window(self) -> None:
        self.refresh_app_icon()
        if self.main_window is None:
            from .main_window import MainWindow   # imported and built only on first open
            self.main_window = MainWindow(self)
            self.festive.main_window(self.main_window, self.main_window.garland_room)
        restore(self.main_window)
        self.main_window.show()
        system.game_windows.bring_app_to_front()
        self.main_window.raise_()
        self.main_window.activateWindow()
        if self.setup_waiting:   # 1.0.0.1: the setup the start left waiting, in front of it
            self.open_first_setup()

    def _remember_position(self, pos: QPoint) -> None:
        self.settings.overlay_x, self.settings.overlay_y = pos.x(), pos.y()
        self.settings.save(self.settings_path)

    def _remember_collapsed(self, collapsed: bool) -> None:
        self.settings.overlay_collapsed = collapsed
        self.settings.save(self.settings_path)


def start_failed(exc: BaseException, folder: Path, show=None) -> str:
    """The app could not start (v0.46.4, review C-2): write the traceback to error.log in
    `folder` and show a plain message saying what happened and where the log is. Returns
    the message. show: tests' stand-in for the message box."""
    from .. import errorlog
    log = errorlog.note(folder, f"{APP_NAME} could not start:\n"
                                + "".join(traceback.format_exception(exc)))
    text = errorlog.start_failure_text(APP_NAME, exc, log)
    if show is None:
        from PySide6.QtWidgets import QMessageBox
        show = lambda message: QMessageBox.critical(None, APP_NAME, message)  # noqa: E731
    show(text)
    return text


def bring_userdata_over(folder: Path, argv: list[str], registry=None, show=None):
    """The installed app's start (v0.73.0, userdata_move.py): a source checkout's userdata
    brought over once, or the folder given with --userdata-from. Never stops the start: a
    failure is written to error.log (and shown, for a folder the maintainer named). Returns the
    marker written now, or None."""
    import sqlite3
    from .. import errorlog, userdata_move
    from ..launcher import userdata_from
    explicit = userdata_from(argv)
    try:
        values = (registry if registry is not None else system.login.entries()).values()
        lookup = os.environ.get(userdata_move.SOURCE_ENV)   # a test install as on a new PC
        marker = userdata_move.run_at_start(folder, explicit, values,
                                            lookup=Path(lookup) if lookup else None)
    except (OSError, sqlite3.Error) as exc:
        errorlog.note(folder, f"Bringing userdata over failed: {exc}")
        if explicit:
            if show is None:
                from PySide6.QtWidgets import QMessageBox
                show = lambda m: QMessageBox.warning(None, APP_NAME, m)  # noqa: E731
            show(f"Your data couldn't be brought over from {explicit}:\n{exc}\n\n"
                 "Nothing was changed there; the app starts with the data it has.")
        return None
    if marker and marker.get("state") == "copied":
        errorlog.note(folder, f"Userdata brought over from {marker['source']} "
                              f"({marker['files']} files; nothing there was changed).")
    return marker


def quit_if_ours(app, path: str) -> bool:
    """The (un)installer asked the copy of `path` to quit (app_control.py): quits the way the
    tray's Quit does, only when `path` is this program (never a source copy)."""
    from ..app_control import same_program
    if not same_program(path):
        from .. import errorlog
        errorlog.note(Path(app.settings_path).parent,
                      f"A quit request for another program was ignored: {path}")
        return False
    app.quit()   # as the tray's Quit: helpers, PoB worker and jobs end, then the loop
    return True


def plain_reason(reason: str) -> str:
    """A failed copy's reason as the window shows it: one sentence, capital first."""
    reason = (reason or "").strip() or "Nothing was copied"
    return reason[0].upper() + reason[1:]


def not_recognised(text: str) -> str:
    """'Not recognised: <the text's first line>' (cut to 80 characters)."""
    first = next((line.strip() for line in (text or "").splitlines() if line.strip()), "")
    if not first:
        return "Not recognised: the clipboard's text is empty"
    return f"Not recognised: {first if len(first) <= 80 else first[:79] + '…'}"


def main() -> int:
    from .. import errorlog
    from ..config.paths import FROZEN
    from ..single_instance import SingleInstance

    folder = SETTINGS_PATH.parent
    app = None
    errorlog.start(folder)   # pythonw has no console: errors go to userdata/error.log
    if os.environ.get("WINDHOVER_DEBUG"):   # v0.76.12: e.g. each item copy's time
        import logging
        logging.basicConfig(level=logging.DEBUG, stream=sys.stderr,
                            format="%(asctime)s %(name)s %(message)s")
    app_icon.set_app_user_model_id()   # before any window: the taskbar shows our icon, not Python's
    system.game_windows.prepare()
    qt_app = QApplication(sys.argv)
    system.game_windows.started()
    qt_app.setApplicationName(APP_NAME)
    qt_app.setQuitOnLastWindowClosed(False)  # closing the main window hides it to the tray
    instance = SingleInstance()
    if not instance.acquire():
        if not instance.notify_running():   # the running copy opens its main window
            from ..migration import notify_old_copy
            notify_old_copy()               # or a copy of an older version does
        return 0
    from .. import APP_VERSION, crashlog
    crashlog.start(folder, APP_NAME, APP_VERSION)   # a native crash's stacks: crash.log
    from ..cpu_watch import CpuWatch
    watch = CpuWatch(folder)   # a spin above 50 % for 30 s is written to error.log, once
    try:
        try:
            if FROZEN:   # the installed app: a source checkout's userdata, once
                bring_userdata_over(folder, sys.argv)
            from .. import migration
            migration.migrate_userdata(folder)   # once: the old file names, after a backup
            app = OverlayApp(qt_app)
            watch.shown = lambda: app.window_state
            instance.activated.connect(app.open_main_window)
            instance.browser_message.connect(app.receive_browser)   # v0.74.0
            instance.browser_contact.connect(app.browser_contact)
            instance.quit_requested.connect(lambda path: quit_if_ours(app, path))
            app.show()
            migration.update_startup(app.startup)   # an old Start with Windows entry
            if FROZEN:
                app.startup.adopt()   # Start with Windows on: it starts the installed exe
            from . import first_setup
            app.first_setup = first_setup.show(app)   # once: the setup's seven steps
            app.start_daily_update_check()   # 1.0.4.5: then every 10 minutes, if on
            migration.after_start(folder)           # the old files go after the next start
        except Exception as exc:   # anything while starting: say so instead of vanishing
            start_failed(exc, folder)
            return 1
        watch.start()
        return qt_app.exec()
    finally:
        watch.stop()
        instance.release()
        crashlog.stop()   # a normal end: the run's start line comes off again
        end_if_jobs_left(app, folder)


def end_if_jobs_left(app, folder: Path, exit_=os._exit) -> None:
    """After quit() (v1.0.0.8, review T-2): when worker threads still ran after its wait,
    everything was saved and closed before it and they only read (a network answer, a file):
    one line in error.log, then the process ends here. Python's own exit would destroy the
    running QThread objects, and Qt aborts the process then (0xC0000409, after seconds)."""
    from .. import errorlog
    left = getattr(app, "jobs_left_running", 0)
    if not left:
        return
    errorlog.note(folder, f"Quit: {left} worker thread(s) still running after "
                          f"{QUIT_WAIT_S:.0f} s (a network answer or a file read) ended with "
                          "the app; everything was saved before.")
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None:
                stream.flush()
        except (OSError, ValueError):
            pass
    exit_(0)
