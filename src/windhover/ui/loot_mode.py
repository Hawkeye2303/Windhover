"""Loot mode (v0.51.0, the maintainer's prompt of 2026-12-09; docs/loot.md): the switch and what
the overlay says about it.

- **On only by the user's click** on the overlay's Loot button; never by itself (not at
  start, not after a restart: it lives in memory only).
- **Off by itself** when the game window closes (the same window lookup by title and class
  the app already does once a second), when the tracked game session ends, or when a new run
  starts (a new map, and also a boss or league area entered as its own run: its loot isn't
  the map's; the map's own league areas don't count). Going to the hideout or town and back
  into the same map keeps it on.
- **The loot run:** the most recent map at the moment it is switched on: the map being run,
  or in the hideout, a town or any other area, the session's last map. No map yet in this
  session: it says so and stays off. Or (v0.55.0, the Runs page's "Log loot to this run")
  any stored map run, for loot forgotten earlier: its name then carries its start ("Loot →
  Seepage 18:56"); it ends the same way (a new map after the switch, the game closing, the
  button), and needs the game running (Ctrl+Alt+C works only there).
- **What it changes:** only Ctrl+Alt+C. It enables the hotkey manager's optional key
  (hotkeys/manager.py `set_enabled`), so the keyboard hook catches the user's own
  Ctrl+Alt+C only while it is on; every other hotkey is untouched. The key is never
  registered with Windows (v0.51.7: Windows would hand our own copy's C back to us), so it
  needs the keyboard helper: without it loot mode stays off, and it goes off when the
  helper stops for good. Off: the key is released at once and the game alone gets
  Ctrl+Alt+C again.

Nothing here sends input, reads the clipboard or the screen, or makes a request: the copy
and its one clipboard read are the hotkey's (hotkeys/), the pricing is ui/loot_flow.py's.
"""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass

from ..hotkeys.manager import LOOT_KEY
from .view_model import OverlayNote

NOTE_S = 60.0
"""A loot note (an item added, loot mode off by itself) shows this long on the overlay, or
until the next one; then the loot line again (while on) or nothing."""

NO_MAP = "No map yet in this session: loot mode stays off."
NO_MAP_SHORT = "No map yet: loot off"
NO_HOTKEYS = "Hotkeys are off, so Ctrl+Alt+C can't log loot: loot mode stays off."
NO_HOTKEYS_SHORT = "Hotkeys off: loot off"
NOT_STORED = "The map isn't stored yet: try again in a moment."
KEY_OFF = ("Loot mode's key (Ctrl+Alt+C) is Disabled in Settings → Hotkeys: loot mode stays "
           "off.")
KEY_OFF_SHORT = "Loot key disabled: loot off"
KEY_TAKEN = ("Loot mode needs the keyboard helper, which isn't running: loot mode stays "
             "off. Restart the app.") if sys.platform != "darwin" else (
    "Loot mode isn't available on macOS yet: its key is the game's own Ctrl+Alt+C, which macOS "
    "would keep from the game.")
KEY_TAKEN_SHORT = ("No key helper: loot off" if sys.platform != "darwin"
                   else "Not on macOS yet: loot off")
HELPER_STOPPED = "Loot mode off: the keyboard helper stopped. Restart the app."
HELPER_STOPPED_SHORT = "Key helper stopped: loot off"
OFF_NEW_RUN = "Loot mode off: a new map started."
OFF_NEW_RUN_SHORT = "Loot off: new map"
OFF_GAME_CLOSED = "Loot mode off: the game was closed."
OFF_GAME_CLOSED_SHORT = "Loot off: game closed"
NO_GAME = "The game isn't running: Ctrl+Alt+C logs loot only in the game. Loot mode stays off."
NO_GAME_SHORT = "Game not running: loot off"
NOT_A_MAP = "Loot can be logged only to a map run."
NOTE_SHORTS = (NO_MAP_SHORT, NO_HOTKEYS_SHORT, KEY_TAKEN_SHORT, HELPER_STOPPED_SHORT,
               OFF_NEW_RUN_SHORT, NO_GAME_SHORT,
               "Loot → Untainted Paradise 8 Dec 18:56 · 12.3 div",
               OFF_GAME_CLOSED_SHORT, "Loot → Untainted Paradise · 12.3 div",
               "+999 Exalted → Untainted Paradise, ≈ 0.90 div",
               "Costs → Untainted Paradise · 12.3 div")
"""Short texts the overlay may show (tests/overlay_layout.py checks they fit or elide)."""


@dataclass
class LootRun:
    run_id: int
    area_id: str
    seed: int
    name: str


def run_label(row, today=None) -> str:
    """A stored run named with its start: 'Seepage 18:56' today, else 'Seepage 8 Dec
    18:56' (v0.55.0: loot logged to an earlier run)."""
    from datetime import datetime
    started = datetime.fromisoformat(row["started_at"])
    today = today or datetime.now().date()
    when = f"{started:%H:%M}" if started.date() == today else (
        f"{started.day} {started:%b %H:%M}")
    return f"{row['area_name'] or row['area_id']} {when}"


def run_of(row) -> LootRun:
    return LootRun(int(row["id"]), row["area_id"], int(row["seed"]), run_label(row))


class LootMode:
    """The switch, the loot run and the overlay's loot note. Owned by the app."""

    def __init__(self, app, clock=time.monotonic):
        self.app = app
        self.clock = clock
        self.on = False
        self.run: LootRun | None = None
        self.total_div: float | None = None
        """The loot run's stored total (refreshed after each change)."""
        self._note: OverlayNote | None = None
        self._note_at = 0.0
        self.since: tuple | None = None
        """The run being played when it was switched on (area, seed): loot mode stays on
        while it lasts, also when the loot run is an earlier one (v0.55.0)."""
        self.message = ""
        """The last full sentence said (the Runs page shows why it didn't switch on)."""

    # ---- the switch ----

    def toggle(self) -> bool:
        """The overlay's Loot button. True if loot mode is on afterwards."""
        if self.on:
            self.switch_off("Loot mode off.", "Loot off")
            return False
        return self.switch_on()

    def switch_on(self, run_id: int | None = None) -> bool:
        """On for the last map, or (run_id, the Runs page) for that stored map run."""
        app = self.app
        hotkeys = app.hotkeys
        if not app.loot_key_enabled():   # v0.79.15: the user switched the key off
            self.say(KEY_OFF_SHORT, KEY_OFF)
            return False
        if hotkeys is None:
            self.say(NO_HOTKEYS_SHORT, NO_HOTKEYS)
            return False
        if run_id is not None:
            row = app.store.run_row(run_id)
            if row is None or row["run_type"] != "map":
                self.say("Not a map run", NOT_A_MAP)
                return False
            tracker = app.tracker
            if (tracker is None or tracker.session is None
                    or hotkeys.manager.game_window_open() is False):
                self.say(NO_GAME_SHORT, NO_GAME)
                return False
            loot_run = run_of(row)
        else:
            run = self._last_map()
            if run is None:
                self.say(NO_MAP_SHORT, NO_MAP)
                return False
            app.flush()   # the live session (and the map) goes to SQLite first
            run_id = app.store.run_id_of(run)
            if run_id is None:
                self.say("Map not stored yet", NOT_STORED)
                return False
            loot_run = LootRun(run_id, run.area_id, run.seed, run.area_name or run.area_id)
        if self.on:   # on for another run: moved to this one
            self.switch_off()
        if (getattr(app, "key_hook_stopped", False)
                or not hotkeys.manager.set_enabled("loot_copy", True)):
            hotkeys.manager.set_enabled("loot_copy", False)
            self.say(KEY_TAKEN_SHORT, KEY_TAKEN)
            return False
        self.on = True
        self.run = loot_run
        current = app.tracker.current_run if app.tracker is not None else None
        self.since = (current.area_id, current.seed) if current is not None else None
        self._note = None
        self.refresh_total()
        app.loot_mode_changed()
        return True

    def switch_off(self, full: str = "", short: str = "") -> None:
        if not self.on:
            return
        self.on = False
        hotkeys = self.app.hotkeys
        if hotkeys is not None:
            try:
                hotkeys.manager.set_enabled("loot_copy", False)
            except ValueError:
                pass
        if full:
            self.say(short or full, full)
        self.app.loot_mode_changed()

    def hotkeys_restarted(self) -> None:
        """The app made its hotkey manager again (a changed binding): loot mode's key goes
        with it, so it is enabled again if loot mode is on."""
        if self.on and not self.app.loot_key_enabled():
            self.switch_off(KEY_OFF, KEY_OFF_SHORT)
        elif self.on and self.app.hotkeys is not None:
            if not self.app.hotkeys.manager.set_enabled("loot_copy", True):
                self.switch_off(KEY_TAKEN, KEY_TAKEN_SHORT)
        elif self.on:
            self.switch_off(NO_HOTKEYS, NO_HOTKEYS_SHORT)

    def _last_map(self):
        """The map being run, else the session's last map; None without one."""
        tracker = self.app.tracker
        if tracker is None or tracker.session is None:
            return None
        current = tracker.current_run
        if current is not None and current.run_type == "map":
            return current
        maps = [r for r in tracker.session.runs if r.run_type == "map"]
        return max(maps, key=lambda r: r.started_at) if maps else None

    def check(self) -> None:
        """Every refresh tick (the app's existing 1 s poll, no timer of its own): off by
        itself when the game window closed, the tracked session ended or a new run began."""
        if not self.on:
            return
        app = self.app
        tracker = app.tracker
        if app.hotkeys is None:
            self.switch_off(NO_HOTKEYS, NO_HOTKEYS_SHORT)
            return
        if app.hotkeys.manager.game_window_open() is False or tracker is None \
                or tracker.session is None:
            self.switch_off(OFF_GAME_CLOSED, OFF_GAME_CLOSED_SHORT)
            return
        current = tracker.current_run
        if current is not None and (current.area_id, current.seed) not in (
                (self.run.area_id, self.run.seed), self.since):
            self.switch_off(OFF_NEW_RUN, OFF_NEW_RUN_SHORT)

    # ---- the overlay's loot note ----

    def say(self, short: str, full: str) -> None:
        """A loot note on the overlay for NOTE_S (replacing the previous one)."""
        self._note = OverlayNote(short, full, warning=False)
        self._note_at = self.clock()
        self.message = full
        self.app.refresh_overlay()

    def logged(self) -> None:
        """Loot was logged or priced (loot_flow): the overlay's total, and the Runs page
        if it is open (v0.51.9)."""
        self.refresh_total()
        self.app.runs_changed()

    def refresh_total(self) -> None:
        if self.run is None:
            self.total_div = None
            return
        totals = self.app.store.loot_totals(run_ids=[self.run.run_id])
        self.total_div = totals[self.run.run_id][0] if totals else None

    def notes(self) -> tuple:
        """The loot note for the overlay's note line: the last thing said (for NOTE_S),
        else while on "Loot → <map> · <total so far>"."""
        from ..loot import div_text
        if self._note is not None and self.clock() - self._note_at < NOTE_S:
            return (self._note,)
        self._note = None
        if self.on and self.run is not None:
            total = div_text(self.total_div) if self.total_div else "nothing yet"
            short = f"Loot → {self.run.name} · {total}"
            full = (f"Loot mode is on: Ctrl+Alt+C logs the hovered item to {self.run.name}. "
                    f"Logged so far: {total}.")
            return (OverlayNote(short, full, warning=False),)
        return ()

    def tip(self) -> str:
        if self.on and self.run is not None:
            return (f"Loot mode is on: {LOOT_KEY} logs the hovered item to {self.run.name}. "
                    "Click to switch it off.")
        return ""
