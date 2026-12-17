"""Live tracking: follow Client.txt, feed the tracker, persist to SQLite.

The UI calls `poll()` on a timer (e.g. every second) and `end_run()` for the
"End map" button. The first poll replays the log tail (STARTUP_BACKLOG) so the
current area and run are known right away. Read-only toward the game: log events
only update our own data, never send input (CLAUDE.md section 1).
"""
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .character_scan import LOCAL_SPEAKER as _LOCAL_SPEAKER, Known
from .logparser import LogFollower, parse_line
from .logparser.events import LevelUp, PlayerDied
from .logparser.follower import STARTUP_BACKLOG
from .storage import Store
from .tracker import Session, SessionEnded, SessionStarted, Tracker, Update
from .tracker.models import LevelUpRecord
from .unknown_areas import UnknownAreas

SAVE_INTERVAL = timedelta(seconds=30)
"""Save at least this often while time accumulates, even without notifications."""
_LINE_TIME = re.compile(r"^(\d{4})/(\d\d)/(\d\d) (\d\d):(\d\d):(\d\d) ")


@dataclass(frozen=True)
class CurrentCharacter:
    """The character being played, as far as the log and the tray's "Playing as" tell: its
    name and when it was last named (a line's time, or the tray pick's)."""
    name: str
    at: datetime

    def to_setting(self) -> dict:
        return {"name": self.name, "at": self.at.isoformat(timespec="seconds")}

    @classmethod
    def from_setting(cls, value) -> "CurrentCharacter | None":
        try:
            return cls(str(value["name"]), datetime.fromisoformat(str(value["at"])))
        except (TypeError, KeyError, ValueError):
            return None


def _line_time(line: str) -> datetime | None:
    m = _LINE_TIME.match(line)
    if m is None:
        return None
    try:
        return datetime(*(int(g) for g in m.groups()))
    except ValueError:
        return None


class LiveTracking:
    def __init__(self, log_path: Path | str, tracker: Tracker, store: Store, *,
                 backlog_bytes: int = STARTUP_BACKLOG,
                 save_interval: timedelta = SAVE_INTERVAL,
                 clock: Callable[[], datetime] = datetime.now,
                 unknown_areas: UnknownAreas | None = None,
                 current_character: dict | None = None):
        self.tracker = tracker
        self.store = store
        self.unknown_areas = unknown_areas
        """Areas no rule covers, from new lines only (v0.25.4); None: not kept."""
        self._follower = LogFollower(log_path, backlog_bytes=backlog_bytes)
        self._save_interval = save_interval
        self._clock = clock
        self._last_save: datetime | None = None
        self.started_at: datetime | None = None   # set by the first poll (the startup replay)
        self._point_time: datetime | None = None   # the last dated line handled (catch-up)
        self.characters: dict[str, LevelUpRecord] = store.last_level_ups(tracker.own_characters)
        """Each of My characters' latest level-up (casefolded name → record): the stored
        history's and the character scan's (the whole log, `add_known`), then every own
        level-up line read (the start's replay of the log tail too, which stores nothing).
        Discord Rich Presence's level and class, "Playing as"'s labels."""
        known = store.known_characters(tracker.own_characters)
        for key, k in known.items():
            if k.level_up is not None:
                self._note_record(key, k.level_up)
        self.current = CurrentCharacter.from_setting(current_character or {})
        if self.current is not None and not tracker.is_own(self.current.name):
            self.current = None   # no longer one of My characters
        """The character being played (docs/discord-presence.md "The character"): the saved
        one (the tray's pick or the last named), else the one of the latest stored level-up;
        then whoever of My characters a newer level-up, death or local chat line names. A
        line older than the current choice (the start's replay after a tray pick) changes
        nothing. None: My characters empty, or nothing known yet."""
        if self.current is None:
            self._name_latest(known)

    @property
    def log_size(self) -> int | None:
        """Client.txt's size at the last poll (no extra read; None: missing or not polled)."""
        return self._follower.size

    def poll(self) -> list[Update]:
        """Process new log lines and the idle clock. Returns tracker notifications."""
        now = self._clock()
        updates: list[Update] = []
        replaying = self.started_at is None   # the first poll: the log tail before start
        lines = self._follower.poll()
        for line in lines:
            if (event := parse_line(line)) is not None:
                updates += self.tracker.handle(event)
                if isinstance(event, LevelUp) and self.tracker.is_own(event.name):
                    self._note_level_up(event)
                    self._named(event.name, event.time)
                elif isinstance(event, PlayerDied) and self.tracker.is_own(event.name):
                    self._named(event.name, event.time)
                if self.unknown_areas is not None:
                    self.unknown_areas.note(event, record=not replaying)
            elif self.tracker.own_characters and (said := _LOCAL_SPEAKER.match(line)):
                # own local chat: only the speaker, only to know who is played (never stored)
                if self.tracker.is_own(said[1]) and (t := _line_time(line)) is not None:
                    self._named(said[1], t)
        for line in reversed(lines):
            if (t := _line_time(line)) is not None:
                self._point_time = t
                break
        updates += self.tracker.tick(now)
        if self.started_at is None:
            self._finish_startup_replay(now, updates)
            self._save([], now, force=True)   # nothing that finished before now is stored
        else:
            self._save(updates, now)
        return updates

    def _finish_startup_replay(self, now: datetime, updates: list[Update]) -> None:
        """The first poll replayed the log tail only to find where the player is now.

        Everything that finished before the app started is forgotten (older history comes
        only from the explicit history import). If the overlay was restarted during a
        session it had already stored, that session continues where it left off.
        """
        self.started_at = now
        sessions = [u.session for u in updates if isinstance(u, (SessionStarted, SessionEnded))]
        sessions += [s for s in (self.tracker.session, self.tracker.last_session) if s is not None]
        replayed = list({id(r): r for s in sessions for r in s.runs}.values())
        segments = self.tracker.forget_history(now)
        session = self.tracker.session
        if session is not None:
            sid = self.store.find_session_id(session)
            if sid is not None:
                self.tracker.continue_session(self.store.load_session(sid), replayed, segments)

    def _note_level_up(self, e: LevelUp) -> None:
        self._note_record(e.name.casefold(), LevelUpRecord(e.time, e.name, e.char_class,
                                                           e.level, None))

    def _note_record(self, key: str, record: LevelUpRecord) -> None:
        last = self.characters.get(key)
        if last is None or record.time >= last.time:
            self.characters[key] = record

    def _name_latest(self, known: dict[str, Known], strictly: bool = False) -> None:
        """The last of My characters any known line named (a level-up of the history, or a
        level-up, death or own local chat line the scan found), as the current one when it
        is newer than the current choice."""
        times = [(r.time, r.name) for r in self.characters.values()]
        times += [(k.named_at, k.name) for k in known.values() if k.named_at is not None]
        if times:
            at, name = max(times)
            self._named(name, at, strictly)

    def add_known(self, known: dict[str, Known]) -> None:
        """A finished character scan of the whole log (character_scan.py): older level-ups
        fill in characters not seen lately; a line newer than the current choice names the
        current character, as a line read live would."""
        for key, k in known.items():
            if self.tracker.is_own(key) and k.level_up is not None:
                self._note_record(key, k.level_up)
        self._name_latest({key: k for key, k in known.items() if self.tracker.is_own(key)},
                          strictly=True)

    def _named(self, name: str, at: datetime, strictly: bool = False) -> None:
        """A line named one of My characters as the one being played. `strictly`: only a
        line newer than the current choice (the scan's history lines; a line read live in
        the same second as a pick came after it)."""
        if self.current is None or at > self.current.at or (at == self.current.at
                                                             and not strictly):
            self.current = CurrentCharacter(name, at)

    def pick_character(self, name: str, at: datetime) -> None:
        """The tray's "Playing as": the current character from now on (until a newer line
        names another; whole seconds, like the log's lines)."""
        self.current = CurrentCharacter(name, at.replace(microsecond=0))

    def current_record(self) -> tuple[str, LevelUpRecord | None] | None:
        """(name, its latest level-up or None) of the current character, if it is one of My
        characters; else None."""
        if self.current is None or not self.tracker.is_own(self.current.name):
            return None
        return self.current.name, self.characters.get(self.current.name.casefold())

    def point(self) -> dict:
        """The last point of Client.txt handled: the time of its last dated line and the
        bytes read up to its end (the start's catch-up, v0.50.0); {} before any line."""
        from . import catch_up
        return catch_up.point(self._follower.path, self._point_time, self._follower.handled)

    def set_overlay_focus(self, focused: bool) -> list[Update]:
        """This tool's price window gained/lost focus (not Away time, see Tracker)."""
        now = self._clock()
        updates = self.tracker.set_overlay_focus(focused, now)
        self._save(updates, now)
        return updates

    def end_run(self) -> list[Update]:
        now = self._clock()
        updates = self.tracker.end_run(now)
        self._save(updates, now, force=True)
        return updates

    def restart_session(self) -> list[Update]:
        """The main window's Restart session (v0.78.0): the tracked session ends and a new one
        starts (Tracker.restart_session); both are stored at once (Store.split_session).
        Nothing is sent to the game; the log is only read, as always."""
        now = self._clock()
        old = self.tracker.session
        updates = self.tracker.restart_session(now)
        new = self.tracker.session
        if old is None or new is None or new is old:
            return updates
        self.store.split_session(old, new, self.tracker.session_seconds_by_category(now))
        self._last_save = now
        return updates

    def held_sessions(self) -> dict[int, Session]:
        """{stored id: session} for the sessions this tracker holds: the current one and the
        last (a quick restart reopens it). Rebuild from Client.txt (v0.49.0) never widens
        their end and mirrors what it adds into them (apply_rebuild)."""
        out = {}
        for session in (self.tracker.session, self.tracker.last_session):
            if session is not None and (sid := self.store.find_session_id(session)) is not None:
                out[sid] = session
        return out

    def apply_rebuild(self, plan) -> tuple[int, int]:
        """Write a rebuild plan (made with held_sessions() as its tracked sessions), mirror
        what it wrote into the sessions this tracker holds, and save at once. Returns (runs
        added, runs corrected)."""
        from . import rebuild
        held = self.held_sessions()
        counts = self.store.apply_rebuild(plan)
        for sid, session in held.items():
            rebuild.mirror(self.tracker, session, plan, sid)
        self._save([], self._clock(), force=True)
        return counts

    def flush(self) -> None:
        """Save the current state now (e.g. before the main window reads the runs)."""
        self._save([], self._clock(), force=True)

    def close(self, *, close_store: bool = True) -> None:
        self.flush()
        if close_store:
            self.store.close()

    def _save(self, updates: list[Update], now: datetime, force: bool = False) -> None:
        due = self._last_save is None or now - self._last_save >= self._save_interval
        if not (updates or force or due):
            return
        # Ended sessions first, so the current one is never mistaken for a stale one.
        sessions: list[Session] = []
        for u in updates:
            if isinstance(u, (SessionStarted, SessionEnded)) and u.session not in sessions:
                sessions.append(u.session)
        current = self.tracker.session
        if current is not None and current in sessions:
            sessions.remove(current)
        if current is not None:
            sessions.append(current)
        for session in sessions:
            # the open session's time includes the ongoing visit, up to now
            times = self.tracker.session_seconds_by_category(now) if session is current else None
            self.store.save_session(session, times)
        self._last_save = now
