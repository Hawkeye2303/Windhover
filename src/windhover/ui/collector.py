"""Python's cycle collector runs only on the UI thread, between events (v0.62.1).

Why (the test crash of 2026-12-09, `docs/status-notes.md` "Crash note"): Python starts its
cycle collector by itself in whichever thread happens to allocate: a worker thread running
a price request or a build comparison, a reader thread of the PoB pipe, or the UI thread
in the middle of Qt's own work (the crash's stack: inside a QThread's constructor). When the
collected garbage holds a window, a timer or a finished job, its Qt object is deleted right
there: from the wrong thread, or while Qt is busy. That can end the process with an access
violation and no Python error.

So, while the app runs, automatic collection is off and this collector runs it instead:
once a second, on the UI thread, at the top of the event loop, only when Python's own
counts say a collection is due (the same thresholds Python uses), and the oldest generation
at most once a minute (a full collection walks every object). No work otherwise: an idle
check reads three counters. The app installs it once (`install`) and releases it when it
quits (`release`); the counts are shared, so tests with several apps stay balanced, and
automatic collection comes back when the last app has quit.
"""
from __future__ import annotations

import gc
import time

from PySide6.QtCore import QObject, QTimer

INTERVAL_MS = 1000
"""How often the counts are looked at (a background timer, at least 250 ms: CLAUDE.md 2)."""
FULL_EVERY_S = 60.0
"""The oldest generation at most this often."""


class Collector(QObject):
    def __init__(self, parent: QObject | None = None, clock=time.monotonic, gc_module=gc):
        super().__init__(parent)
        self.clock = clock
        self.gc = gc_module   # tests: a stand-in
        self._last_full = clock()
        self.timer = QTimer(self)
        self.timer.setInterval(INTERVAL_MS)
        self.timer.timeout.connect(self.check)

    def check(self) -> int | None:
        """Collect the oldest generation that is due; the generation collected, or None."""
        counts, thresholds = self.gc.get_count(), self.gc.get_threshold()
        for gen in (2, 1, 0):
            if thresholds[gen] and counts[gen] > thresholds[gen]:
                if gen == 2 and self.clock() - self._last_full < FULL_EVERY_S:
                    continue   # not yet: a younger generation instead
                self.gc.collect(gen)
                if gen == 2:
                    self._last_full = self.clock()
                return gen
        return None


_users = 0
_collector: Collector | None = None
_was_enabled = True


def install(parent: QObject | None = None) -> Collector:
    """Automatic collection off, this collector on (once per process; counted)."""
    global _users, _collector, _was_enabled
    if _users == 0:
        _was_enabled = gc.isenabled()
        gc.disable()
        _collector = Collector(parent)
        _collector.timer.start()
    _users += 1
    return _collector


def release() -> None:
    """The last app quit: collect once here, then Python's automatic collection again."""
    global _users, _collector
    if _users == 0:
        return
    _users -= 1
    if _users:
        return
    if _collector is not None:
        _collector.timer.stop()
        _collector = None   # parentless: Python's reference was its only owner
    gc.collect()
    if _was_enabled:
        gc.enable()


def installed() -> bool:
    return _users > 0
