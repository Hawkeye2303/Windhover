"""The X11 clipboard. X11 has no change counter, so one is kept here from XFixes' "it has a new
owner", which says nothing of the content. That is listened to only while someone asks for the number,
right after a key press, and ends with the read or LISTEN_MS after the last question. When and how
often each call may run is hotkeys/clipboard.py's.

`holds` and `clear` are for paste.py (/hideout) alone: they only look at and take away our own text.

A write goes through Qt's clipboard, the one Ctrl+V in our own text fields asks: on X11 the text stays with
the program that wrote it, so a second owner in this process would have to answer while Qt waits for it."""
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication

from ...hotkeys.clipboard import MAX_TEXT_CHARS, ClipboardBusy
from .x11 import X11

LISTEN_MS = 1000
"""Longer than two questions are apart (hotkeys/clipboard.py POLL_MS)."""
READ_SECONDS = 0.3
"""How long the program that has the text may take to give it."""


class X11Clipboard:
    def __init__(self, x: X11 | None = None, qt=None):
        self.x = x if x is not None else X11.shared()
        self.qt = qt if qt is not None else QGuiApplication.clipboard()
        self._end = QTimer(self.x, singleShot=True, interval=LISTEN_MS)
        self._end.timeout.connect(self.stop)

    @property
    def listening(self) -> bool:
        return self._end.isActive()

    def sequence_number(self) -> int:
        if not self.listening:
            self.x.count_copies(True)
        self._end.start()
        self.x.read_events()
        return self.x.copies

    def stop(self) -> None:
        self._end.stop()
        self.x.count_copies(False)

    def read_text(self) -> str | None:
        if self.qt.ownsClipboard():   # ours: asking the X server would be asking ourselves
            self.stop()
            return self.qt.text()[:MAX_TEXT_CHARS] or None
        try:
            data = self.x.ask_for_text(READ_SECONDS, time.monotonic)
        except TimeoutError:
            raise ClipboardBusy from None
        if self.listening:
            self.stop()
        if data is None:
            return None
        return data.decode("utf-8", "replace").split("\0", 1)[0][:MAX_TEXT_CHARS]

    def write_text(self, text: str) -> bool:
        self.qt.setText(text)
        return self.qt.ownsClipboard()

    def holds(self, text: str) -> bool:
        """Whether the clipboard is ours and has this text. Another program's is never read for it."""
        return self.qt.ownsClipboard() and self.qt.text() == text

    def clear(self) -> None:
        self.qt.clear()


_clipboard: X11Clipboard | None = None


def shared() -> X11Clipboard:
    global _clipboard
    if _clipboard is None:
        _clipboard = X11Clipboard()
    return _clipboard


def sequence_number() -> int:
    return shared().sequence_number()


def read_text() -> str | None:
    return shared().read_text()


def write_text(window: int, text: str) -> bool:
    return shared().write_text(text)
