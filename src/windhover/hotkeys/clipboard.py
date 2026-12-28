"""The one way to the clipboard (docs/rules.md): what may be read and written, and when. The
system's own calls are in its part, system/<system>/clipboard.py, used only here.

Rules, enforced by how this is used (hotkeys/manager.py, hotkeys/qt_bridge.py):
- Only after an item-copy key press, and only during WAIT_SECONDS after it, the
  clipboard's *sequence number* (a counter Windows raises on every change; it says
  nothing about the content) is compared with the one from just before the copy.
- When it has changed, the clipboard text is read exactly once. If no change arrives in
  time (nothing was hovered), nothing is read.
- The previous clipboard contents are never read, saved or restored: the item text stays
  on the clipboard (decided by the maintainer, 2026-12-05).
- Nothing watches the clipboard at any other time: no listener, no viewer, no timer.
  Qt's QClipboard is only used by the Linux part, for the write (tests/test_hotkeys.py checks).
- Writing (v0.10.0, the regex picker, decided by the maintainer 2026-12-06):
  write_clipboard_text puts one text on the clipboard, only when the user clicks an entry
  in the regex picker, once per click. It never reads the clipboard first and never sends a paste or any key to the
  game: the user pastes the text themselves. Only ui/regex_picker.py calls it (tests check).
- The one exception (the maintainer's decision, 2026-12-29): on Linux a press of the hideout key pastes
  /hideout (system/linux/paste.py). It clears what was copied, without reading it.
"""
from collections.abc import Callable
from dataclasses import dataclass

from .. import system

WAIT_SECONDS = 0.75
"""How long a press waits for the game's copy (v0.76.12: 0.5 s before, which a busy game
sometimes missed: the press then looked as if nothing happened)."""
POLL_MS = 15
"""How often the sequence number is compared during the WAIT_SECONDS after a press (at
most 50 checks). Not a background timer: it runs only right after a key press."""
NOTHING_COPIED = "Nothing was copied (the game didn't respond in time)"
MAX_TEXT_CHARS = 32_768
"""Item text is ~1-2 KB; anything longer isn't an item copy and is cut off."""


class ClipboardBusy(Exception):
    """Another program has the clipboard open right now; try again on the next check."""


@dataclass(frozen=True)
class CopyStarted:
    """A copy keystroke was sent; `sequence` is the clipboard's number just before it.
    `error` (v0.76.12): the keystroke couldn't be sent (SendInput refused it); the wait then
    ends at its first check with this reason and reads nothing."""
    sequence: int
    error: str = ""


class ClipboardWait:
    """After one copy: wait for the clipboard to change, then read it once.

    poll() returns ("waiting", None), ("text", <str>), ("fallback", <str>) or ("failed",
    <reason>). After any but "waiting" it is finished and never reads again.

    `fallback` (Ctrl+Alt+B only, v0.79.17, the first-install test): when nothing new
    arrived within the wait, the clipboard is read once anyway and its text comes back as
    ("fallback", text): the item already there (e.g. copied with the game's trade window's
    copy button). Still at most one read: a read made while waiting finishes the wait, so
    the fallback read happens only when none was made."""

    def __init__(self, started: CopyStarted, sequence: Callable[[], int],
                 read_text: Callable[[], str | None], clock: Callable[[], float],
                 timeout: float = WAIT_SECONDS, fallback: bool = False):
        self._before = started.sequence
        self._error = started.error
        self._sequence = sequence
        self._read_text = read_text
        self._clock = clock
        self._deadline = clock() + timeout
        self._fallback = fallback
        self.finished = False
        self.reads = 0

    def poll(self) -> tuple[str, str | None]:
        if self.finished:
            return "failed", "already finished"
        if self._error:
            self.finished = True
            return "failed", self._error
        if self._sequence() != self._before:
            try:
                text = self._read_text()
            except ClipboardBusy:
                pass   # couldn't open it this time: nothing was read, check again
            else:
                self.reads += 1
                self.finished = True
                if text is None:
                    return "failed", "the clipboard doesn't hold text"
                return "text", text
        if self._clock() >= self._deadline:
            self.finished = True
            if self._fallback and self.reads == 0:
                try:
                    text = self._read_text()   # the one read of this press
                except ClipboardBusy:
                    return "failed", NOTHING_COPIED   # nothing read; never retried
                self.reads += 1
                if text:
                    return "fallback", text
            return "failed", NOTHING_COPIED
        return "waiting", None


# ---- the system's calls ----

def sequence_number() -> int:
    """A counter the system raises on every change, not the content."""
    return system.clipboard.sequence_number()


def read_text() -> str | None:
    """Read the clipboard's text once (None if it holds no text). Raises ClipboardBusy
    if another program has it open; then nothing was read."""
    return system.clipboard.read_text()


def write_clipboard_text(window: int, text: str) -> bool:
    """Put `text` on the clipboard (one write, for one click). `window`: our own window's id
    (Windows wants to know who writes). Nothing is read. False if it couldn't be written."""
    return system.clipboard.write_text(window, text)
