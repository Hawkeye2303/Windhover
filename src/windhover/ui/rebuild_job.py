"""Runs Rebuild from Client.txt's read on a worker thread (the Runs page, v0.49.0), the
start's catch-up (v0.50.0, `CatchUpThread`) and the start's character scan
(feature/discord-presence, `CharacterScanThread`).

Rebuild is started only by the user's click; the catch-up by the app's start (the switch in
Settings → Tracking). The read runs at the lowest thread priority so it never
competes with the game; the plan and anything written happen on the main thread afterwards
(SQLite connections stay on their own thread), and only Apply writes.
"""
import threading
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..logparser import AreaClassifier
from ..rebuild import LogChanged, LogSpan, Range, RebuildCancelled, replay_range


class RebuildThread(QThread):
    progressed = Signal(float)   # 0..1, about once per MB read

    def __init__(self, path: Path, span: LogSpan, rng: Range, classifier: AreaClassifier,
                 own_characters, idle_timeout: timedelta, now: datetime, league_at=None):
        super().__init__()
        self._args = (path, span, rng, classifier, list(own_characters), idle_timeout)
        self._now = now
        self._league_at = league_at
        self._cancel = threading.Event()
        self.replay = None        # the result, set when the thread finished without error
        self.error: str = ""
        self.cancelled = False

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            self.replay = replay_range(*self._args, league_at=self._league_at, now=self._now,
                                       progress=self.progressed.emit,
                                       cancelled=self._cancel.is_set)
        except RebuildCancelled:
            self.cancelled = True
        except LogChanged as exc:
            self.error = f"{exc} Nothing was changed; read it again."
        except Exception as exc:   # shown to the user; nothing is stored
            self.error = f"{type(exc).__name__}: {exc}"


class CatchUpThread(QThread):
    """The start's catch-up (v0.50.0): checks the saved point, finds the part after it and
    reads it, all here, so the start never waits (catch_up.py). With `saved` None the part
    from `since` on is read without a point to check (Undo adds back what was played since
    the app started)."""

    def __init__(self, path: Path, saved: dict | None, classifier: AreaClassifier,
                 own_characters, idle_timeout: timedelta, now: datetime, league_at=None,
                 since: datetime | None = None):
        super().__init__()
        self._path = Path(path)
        self._saved = saved
        self._since = since
        self.undo = saved is None   # Undo's read of what was played since the start
        self.started_at = now
        self._args = (classifier, list(own_characters), idle_timeout)
        self._now = now
        self._league_at = league_at
        self._cancel = threading.Event()
        self.check = None         # catch_up.Check
        self.replay = None        # set when there is something to compare
        self.error: str = ""
        self.cancelled = False

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        from .. import catch_up
        from ..rebuild import measure
        try:
            if self._saved is None:
                self.check = catch_up.Check(start=self._since)
            else:
                self.check = catch_up.check_point(self._saved, self._path, self._now)
            if self.check.start is None:
                return
            rng = Range(self.check.start, self._now, "Since the app was closed")
            span = measure(self._path, rng)
            if span.bytes == 0 and self._saved is not None:
                return            # nothing after the point up to now
            replay = replay_range(self._path, span, rng, *self._args,
                                  league_at=self._league_at, now=self._now,
                                  cancelled=self._cancel.is_set)
            if self._saved is not None:
                catch_up.widen_to_session(replay, rng.start)
            self.replay = replay
        except RebuildCancelled:
            self.cancelled = True
        except Exception as exc:   # the note says so; nothing is stored
            self.error = f"{type(exc).__name__}: {exc}"


class CharacterScanThread(QThread):
    """My characters' last level and class, and every level-up name's level chain but the
    hidden ones, from the whole Client.txt (character_scan.py), once per tracking start, from
    where the last scan stopped. Reads only; the result is merged and stored on the main
    thread (`OverlayApp._character_scan_finished`). With `only` instead: the whole log's
    chains of those names only (a name shown again after "Not me", `scan_names`)."""

    def __init__(self, path: Path, names, saved, hidden=(), chain_point=None, only=None):
        super().__init__()
        self._path = Path(path)
        self._names = list(names)
        self._saved = saved
        self._hidden = list(hidden)
        self._chain_point = chain_point
        self.only = tuple(only) if only is not None else None
        self._cancel = threading.Event()
        self.result = None        # character_scan.ScanResult (or, with `only`, its chains)
        self.seconds = 0.0
        self.error: str = ""
        self.cancelled = False

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        import time
        from ..character_scan import scan, scan_names
        started = time.perf_counter()
        try:
            if self.only is not None:
                result = scan_names(self._path, self.only, self._cancel)
            else:
                result = scan(self._path, self._names, self._saved, self._cancel,
                              self._hidden, self._chain_point)
            if self._cancel.is_set():
                self.cancelled = True
            else:
                self.result = result
        except Exception as exc:   # e.g. the log went away: nothing changes
            self.error = f"{type(exc).__name__}: {exc}"
        self.seconds = time.perf_counter() - started
