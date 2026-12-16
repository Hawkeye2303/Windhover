"""Who owns the app's worker threads (v0.62.1): every QThread the app starts (a price
request, an icon download, a build comparison, Find upgrades and loot searches, the history
import, Rebuild's read, the start's catch-up, the two Update buttons) is started here and
owned here until Qt has really deleted it.

Why (the test crash of 2026-12-09, `docs/status-notes.md` "Crash note"): a QThread whose
only reference was a Python variable or a lambda could be freed by Python's collector at
any moment, and a finished job's queued "finished" could reach an app that had already
quit and start a new thread for it. Here:
- a job is held from `start` until its queued `finished` was handled on the UI thread,
  and after that until Qt's `deleteLater` has deleted it (checked with `shiboken6.isValid`),
  so Python never frees a thread object Qt still uses;
- `on_finished(job)` runs once on the UI thread after the thread has really ended (`wait`);
- `shutdown` (quitting) cancels and waits for every job, hands each to `deleteLater` and
  drops their `on_finished`: nothing of a quit app runs later, and `start` refuses new ones.
  Since v1.0.0.8 (review T-2) in two parts, so the app can save between them: `close`
  (cancel, drop the handlers, refuse new jobs) and `wait_closed(until)` (wait until a
  shared deadline of time.monotonic()).
No timer, nothing repeated: a job runs once and ends, as before.
"""
from __future__ import annotations

import time
import traceback
from collections.abc import Callable

import shiboken6
from PySide6.QtCore import QObject, Qt, QThread


class Jobs(QObject):
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._running: dict[QThread, Callable[[QThread], None] | None] = {}
        self._ending: list[QThread] = []
        """deleteLater asked; kept until Qt has deleted them."""
        self._closing: list[QThread] = []
        """Cancelled by close(), not yet waited for by wait_closed()."""
        self.closed = False

    def running(self) -> list[QThread]:
        """The jobs started and not yet handled as finished, oldest first."""
        return list(self._running)

    def start(self, job: QThread, on_finished: Callable[[QThread], None] | None = None,
              priority: QThread.Priority = QThread.Priority.InheritPriority) -> bool:
        """Starts `job` and owns it. False (nothing started) once the app is quitting."""
        self._prune()
        if self.closed:
            self._release(job)
            return False
        self._running[job] = on_finished
        # queued: `finished` comes from the worker thread; the handler runs on this one
        job.finished.connect(lambda j=job: self._finished(j), Qt.ConnectionType.QueuedConnection)
        job.start(priority)
        return True

    def _finished(self, job: QThread) -> None:
        if job not in self._running:
            return   # already handled by shutdown
        on_finished = self._running.pop(job)
        job.wait()   # `finished` is sent just before the thread has fully ended
        try:
            if on_finished is not None:
                on_finished(job)
        except Exception:   # one handler's error must not keep the job alive
            traceback.print_exc()
        finally:
            self._release(job)

    def _release(self, job: QThread) -> None:
        self._ending.append(job)
        job.deleteLater()

    def _prune(self) -> None:
        self._ending = [j for j in self._ending if shiboken6.isValid(j)]

    def shutdown(self, wait_ms: int = 20000) -> list[QThread]:
        """Quitting: cancel every job, wait for each (all together at most `wait_ms`), hand
        them to deleteLater. Their `on_finished` never runs. Returns the jobs still running
        after the wait (kept referenced, so they are never freed while they run)."""
        self.close()
        return self.wait_closed(time.monotonic() + wait_ms / 1000)

    def close(self) -> None:
        """Quitting, first part: no new job starts, every running job is cancelled and its
        `on_finished` dropped (it never runs). Nothing is waited for here."""
        self.closed = True
        self._closing += list(self._running)
        self._running.clear()
        for job in self._closing:
            cancel = getattr(job, "cancel", None)
            if cancel is not None:
                cancel()

    def wait_closed(self, until: float) -> list[QThread]:
        """Quitting, second part: wait for the closed jobs until `until` (time.monotonic(),
        shared with other waits), hand the ended ones to deleteLater. Returns the jobs still
        running (kept referenced, so they are never freed while they run)."""
        jobs, self._closing = self._closing, []
        left = []
        for job in jobs:
            if job.wait(max(0, int((until - time.monotonic()) * 1000))):
                self._release(job)
            else:
                left.append(job)
                self._ending.append(job)   # never deleted while it runs
        return left
