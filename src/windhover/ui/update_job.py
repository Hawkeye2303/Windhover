"""Settings → "Update trade data" / "Update item names": one run on a worker thread.

Started only by the user's click (Settings, or the price window's "Update now"); never by a
timer, the log, a hover or the app starting. The work runs once at the lowest thread
priority and ends; nothing is retried. Cancel stops it before its next request. The
pricing modules stay free of threads and timers (tests/test_pricing_rules.py): the thread
lives here, in the UI.

UpdateTask keeps the state the pages show (running, progress, the last result) so the
Settings page and the price window show the same run, whichever started it.
"""
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal


class UpdateJob(QThread):
    progressed = Signal(float, str)

    def __init__(self, work: Callable[[Callable[[float, str], None], Callable[[], bool]], Any]):
        """work(report, cancelled) runs on the worker thread."""
        super().__init__()
        self.work = work
        self._cancel = threading.Event()
        self.result = None
        self.error: Exception | None = None

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:
        self.setPriority(QThread.Priority.LowestPriority)
        try:
            self.result = self.work(self.progressed.emit, self._cancel.is_set)
        except Exception as exc:   # shown to the user as text; never retried
            self.error = exc


class UpdateTask(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        from .jobs import Jobs
        self._threads = Jobs(self)   # owns the job until Qt deleted it (v0.62.1)
        self.job: UpdateJob | None = None
        self.fraction = 0.0
        self.text = ""
        self.brief = ""
        """The result in a few words, for Settings (`text` then in the tooltip); on_done sets
        it."""
        self.ok: bool | None = None
        """None while running or before the first run; then whether it worked."""
        self._on_done = None
        self.waiting = False
        """Clicked while something else has to end first: nothing runs yet (`wait`)."""
        self._taken_back = ""

    @property
    def running(self) -> bool:
        """Its run, or its turn in the queue: the button is off and Cancel works."""
        return self.job is not None or self.waiting

    def wait(self, text: str, taken_back: str) -> None:
        """Queued by a click: shows `text` until `start`; `taken_back` after Cancel."""
        if self.running or self._threads.closed:
            return
        self.waiting, self._taken_back = True, taken_back
        self.fraction, self.text, self.brief, self.ok = 0.0, text, "", None
        self.changed.emit()

    def start(self, work, on_done: Callable[[UpdateJob], tuple[bool, str]],
              first_text: str) -> None:
        """on_done(job) runs on the UI thread when the work ended (also when it failed or
        was cancelled) and returns (ok, text) to show."""
        if self.job is not None or self._threads.closed:
            return
        self.waiting = False
        self.job = UpdateJob(work)
        self._on_done = on_done
        queued = Qt.ConnectionType.QueuedConnection
        self.job.progressed.connect(self._progress, queued)
        self.fraction, self.text, self.brief, self.ok = 0.0, first_text, "", None
        self._threads.start(self.job, self._finished, QThread.Priority.LowestPriority)
        self.changed.emit()

    def cancel(self) -> None:
        if self.job is not None:
            self.job.cancel()
            self.text = "Cancelling…"
            self.changed.emit()
        elif self.waiting:
            self.waiting, self.ok, self.text = False, False, self._taken_back
            self.changed.emit()

    def forget(self) -> None:
        """The last result is taken back (what it brought was removed)."""
        if not self.running:
            self.fraction, self.text, self.brief, self.ok = 0.0, "", "", None
            self.changed.emit()

    def stop(self, wait_ms: int = 20000) -> None:
        """For quitting: cancel and wait (a request in flight ends within its timeout); the
        result is never handled, the job is deleted the Qt way, no new one starts."""
        self._threads.shutdown(wait_ms)

    def close(self) -> None:
        """Quitting, first part (v1.0.0.8): cancel; the result is never handled."""
        self.waiting = False
        self._threads.close()

    def wait_closed(self, until: float) -> list:
        """Quitting, second part: wait until `until` (time.monotonic(), shared); returns
        the job if it still runs."""
        return self._threads.wait_closed(until)

    def _progress(self, fraction: float, text: str) -> None:
        if self.job is None:
            return
        self.fraction, self.text = fraction, text
        self.changed.emit()

    def _finished(self, job: UpdateJob) -> None:
        """The thread has ended (self._threads deletes the job afterwards)."""
        if job is not self.job:
            return
        self.job = None
        self.ok, self.text = self._on_done(job)
        self.fraction = 1.0
        self.changed.emit()
