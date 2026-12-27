"""One price request on a worker thread, started by the user's key press or click.

The pricing clients are blocking (and must stay free of threads and timers, see
tests/test_pricing_rules.py), so the UI runs each request here: the window stays
responsive while the trade site or the Currency Exchange answers. A job runs one piece of
work once and ends; nothing is repeated or retried, and nothing starts a job except a
price-check key press or the Search click.
"""
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QThread, Signal


class JobCancelled(Exception):
    """The app is quitting: the work stops at its next progress report."""


class PriceJob(QThread):
    progress = Signal(str)
    """A short status line from the work (rate-limit wait, look-back progress)."""
    done = Signal(object)
    failed = Signal(object)
    """The exception the work raised (shown in the window; never retried)."""

    def __init__(self, work: Callable[[Callable[[str], None]], Any], generation: int):
        """work(report) runs on the worker thread; report(text) sends a progress line."""
        super().__init__()
        self.work = work
        self.generation = generation
        """The price check this job belongs to: a newer check makes its result stale."""
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    def _report(self, text: str) -> None:
        if self.cancelled:
            raise JobCancelled()
        self.progress.emit(text)

    def run(self) -> None:
        self.setPriority(QThread.Priority.LowPriority)
        # not kept after the run: it may hold the game's picture (ui/runeshape.py), and an
        # ended job is only let go when the next one starts (ui/jobs.py)
        work, self.work = self.work, None
        try:
            result = work(self._report)
        except Exception as exc:   # shown to the user as text
            self.failed.emit(exc)
        else:
            self.done.emit(result)
