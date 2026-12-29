"""The one button "Update everything" (Settings → Game data, and the setup's Game data step):
the trade data, the item names and the item data, one after the other, only on its click.

Owned by the app, so it goes on while its page or the setup is closed. Each part is the same
update as its own button's (`UpdateTask`s of the app): this only starts the next one when one
has ended. A part that fails doesn't stop the others; Cancel stops at once, and what had arrived
whole before it stays. Quitting ends it with the running part.

"Update regex data" isn't one of them: it takes minutes (regex_update.py). It runs after this,
because it can use the new trade data (1.0.20.8): clicked while this runs it waits, and when it
runs already it is stopped first and begins again afterwards (`OverlayApp.regex_data_last`).
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .. import screen

PARTS = (("Trade data", "trade_data_task", "start_trade_data_update", 0.2),
         ("Item names", "names_task", "start_names_update", 0.6),
         ("Item data", "item_data_task", "start_item_data_update", 0.2))
"""(name, the app's task, what starts it, its part of the bar)."""
SCREEN_PARTS = ("item_data_task",)
"""Only the Ritual prices use these: left out where this system has no picture of the game."""
CANCELLED = "Cancelled. What had arrived before stays."


class UpdateEverything(QObject):
    changed = Signal()

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.parts = tuple(p for p in PARTS if p[1] not in SCREEN_PARTS or not screen.missing())
        self.at: int | None = None
        """The part that runs; None: not running."""
        self.results: list[tuple[str, bool, str]] = []
        """(name, whether it worked, its own message) of the parts that ended."""
        self.text = ""
        self.ok: bool | None = None
        """As `UpdateTask.ok`."""
        self._cancelled = self._starting = False
        self._held = False
        """Clicked while the regex data update ran: begins as soon as that has stopped."""
        for _name, task, _start, _share in self.parts:
            getattr(app, task).changed.connect(self._task_changed)

    @property
    def running(self) -> bool:
        return self.at is not None or self._held

    @property
    def fraction(self) -> float:
        if self.at is None:
            return 1.0 if self.results else 0.0
        whole = sum(share for *_, share in self.parts)
        done = sum(share for *_, share in self.parts[:self.at])
        return (done + self.parts[self.at][3] * self._task().fraction) / whole

    def _task(self):
        return getattr(self.app, self.parts[self.at][1])

    def start(self) -> str | None:
        """Why it couldn't start, or None."""
        if self.running or any(getattr(self.app, task).running for _, task, *_ in self.parts):
            return "An update is already running."
        problem = self.app._contact_problem() or self.app.trade_busy_reason()
        if problem:
            return problem
        self.results, self.ok, self._cancelled = [], None, False
        self._held = True
        if self.app.regex_data_last():
            self.text = "Starting…"
            self.changed.emit()
        else:
            self.go_on()
        return None

    def go_on(self) -> None:
        """The first part, now that nothing is in the way."""
        if self._held:
            self._held, self.at = False, 0
            self._begin()

    def cancel(self) -> None:
        if self._held:
            self._held, self.ok, self.text = False, False, CANCELLED
            self.changed.emit()
        elif self.running and not self._cancelled:
            self._cancelled = True
            self._task().cancel()

    def _begin(self) -> None:
        """Starts the part at `self.at`; the ones that can't start are noted and passed."""
        while self.at is not None:
            name, _task, start, _share = self.parts[self.at]
            self._starting = True       # it tells its start at once
            problem = getattr(self.app, start)()
            self._starting = False
            if self._task().running:
                self._show()
                return
            self._ended(False, problem or "It couldn't start.")

    def _task_changed(self) -> None:
        if self.at is None or self._starting or self.sender() is not self._task():
            return
        task = self._task()
        if task.running:
            self._show()
            return
        # its own Cancel button stops the rest too
        self._cancelled = self._cancelled or task.text.startswith("Cancelled")
        self._ended(bool(task.ok), task.text)
        self._begin()

    def _ended(self, ok: bool, text: str) -> None:
        """The part at `self.at` is over: the next one, or the end."""
        self.results.append((self.parts[self.at][0], ok, text))
        self.at = None if (self._cancelled or self.app._quitting
                           or self.at + 1 == len(self.parts)) else self.at + 1
        if self.at is None:
            self.ok = not self._cancelled and all(ok for _, ok, _ in self.results)
            self.text = CANCELLED if self._cancelled else self.summary()
        self.changed.emit()

    def _show(self) -> None:
        self.text = f"{self.at + 1} of {len(self.parts)}, {self.parts[self.at][0].lower()}: " + (
            self._task().text or "starting…")
        self.changed.emit()

    def summary(self) -> str:
        """In one line; each part's own message stands under its own button."""
        failed = [(name, text) for name, ok, text in self.results if not ok]
        if not failed:
            return "Everything is up to date."
        done = len(self.results) - len(failed)
        return (f"{done} of {len(self.results)} updates worked. "
                + " ".join(f"{name}: {text}" for name, text in failed))
