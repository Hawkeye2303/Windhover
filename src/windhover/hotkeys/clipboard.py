"""The only place that touches the Windows clipboard (CLAUDE.md sections 1 and 3).

Rules, enforced by how this is used (hotkeys/manager.py, hotkeys/qt_bridge.py):
- Only after an item-copy key press, and only during WAIT_SECONDS after it, the
  clipboard's *sequence number* (a counter Windows raises on every change; it says
  nothing about the content) is compared with the one from just before the copy.
- When it has changed, the clipboard text is read exactly once. If no change arrives in
  time (nothing was hovered), nothing is read.
- The previous clipboard contents are never read, saved or restored: the item text stays
  on the clipboard (decided by the maintainer, 2026-12-05).
- Nothing watches the clipboard at any other time: no listener, no viewer, no timer.
  Qt's QClipboard is not used anywhere (tests/test_hotkeys.py checks).
- Writing (v0.10.0, the regex picker, decided by the maintainer 2026-12-06):
  write_clipboard_text puts one text on the clipboard, only when the user clicks an entry
  in the regex picker, once per click. It never reads the clipboard first and never sends a paste or any key to the
  game: the user pastes the text themselves. Only ui/regex_picker.py calls it (tests check).
- macOS: the same three steps with NSPasteboard; its changeCount is the sequence number.
"""
import sys
from collections.abc import Callable
from ctypes import c_bool, c_long, c_void_p
from dataclasses import dataclass

from .. import macos

WAIT_SECONDS = 0.75
"""How long a press waits for the game's copy (v0.76.12: 0.5 s before, which a busy game
sometimes missed: the press then looked as if nothing happened)."""
POLL_MS = 15
"""How often the sequence number is compared during the WAIT_SECONDS after a press (at
most 50 checks). Not a background timer: it runs only right after a key press."""
NOTHING_COPIED = "Nothing was copied (the game didn't respond in time)"
MAX_TEXT_CHARS = 32_768
"""Item text is ~1-2 KB; anything longer isn't an item copy and is cut off."""

CF_UNICODETEXT = 13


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


# ---- the macOS calls (stdlib ctypes, windhover/macos.py) ----

MAC_TEXT = "public.utf8-plain-text"
"""NSPasteboardTypeString."""


class MacPasteboard:
    """NSPasteboard's general pasteboard: the same three steps as the Windows calls below."""

    @staticmethod
    def _general() -> int:
        return macos.send(macos.cls("NSPasteboard"), "generalPasteboard")

    def sequence_number(self) -> int:
        """changeCount: a counter, not the content."""
        with macos.pool():
            return int(macos.send(self._general(), "changeCount", returns=c_long))

    def read_text(self) -> str | None:
        """The text, None when the clipboard holds something else. An app empties the
        clipboard first (which already counts as a change) and puts its text there a moment
        later: in between nothing is there to read, so that is ClipboardBusy (look again)."""
        with macos.pool():
            board, kind = self._general(), macos.nsstring(MAC_TEXT)
            types = macos.send(board, "types")
            if types and macos.send(types, "count", returns=c_long) and not macos.send(
                    types, "containsObject:", kind, returns=c_bool, takes=(c_void_p,)):
                return None
            text = macos.text_of(macos.send(board, "stringForType:", kind, takes=(c_void_p,)))
        if text is None:
            raise ClipboardBusy()
        return text[:MAX_TEXT_CHARS]

    def write_text(self, text: str) -> bool:
        with macos.pool():
            board = self._general()
            macos.send(board, "clearContents", returns=c_long)
            return bool(macos.send(board, "setString:forType:", macos.nsstring(text),
                                   macos.nsstring(MAC_TEXT), returns=c_bool,
                                   takes=(c_void_p, c_void_p)))


_mac = MacPasteboard() if sys.platform == "darwin" else None

# ---- the Windows calls (stdlib ctypes) ----

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetClipboardSequenceNumber.argtypes = ()
    _user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    _user32.OpenClipboard.argtypes = (wintypes.HWND,)
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.argtypes = ()
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.GetClipboardData.argtypes = (wintypes.UINT,)
    _user32.GetClipboardData.restype = wintypes.HANDLE
    _kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    _kernel32.GlobalLock.restype = wintypes.LPVOID
    _kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalSize.argtypes = (wintypes.HGLOBAL,)
    _kernel32.GlobalSize.restype = ctypes.c_size_t
    _user32.EmptyClipboard.argtypes = ()
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    _kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    _kernel32.GlobalFree.restype = wintypes.HGLOBAL

GMEM_MOVEABLE = 0x0002
WRITE_ATTEMPTS = 3
"""Opening the clipboard fails while another program holds it open: try at most this
often, 10 ms apart, then report it (the user clicks again)."""


def sequence_number() -> int:
    """GetClipboardSequenceNumber: a counter, not the content."""
    if _mac is not None:
        return _mac.sequence_number()
    return int(_user32.GetClipboardSequenceNumber())


def read_text() -> str | None:
    """Read the clipboard's text once (None if it holds no text). Raises ClipboardBusy
    if another program has it open; then nothing was read."""
    if _mac is not None:
        return _mac.read_text()
    if not _user32.OpenClipboard(None):
        raise ClipboardBusy()
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        pointer = _kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            chars = min(_kernel32.GlobalSize(handle) // 2, MAX_TEXT_CHARS)
            return ctypes.wstring_at(pointer, chars).split("\0", 1)[0]
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def write_clipboard_text(hwnd: int, text: str, sleep=None) -> bool:
    """Put `text` on the clipboard (one write, for one click in the regex picker).

    hwnd: our own window (the picker): with no owner window Windows refuses
    SetClipboardData after EmptyClipboard. Nothing is read. False if the clipboard stayed
    busy or Windows refused; then nothing was changed or the old content was emptied."""
    if _mac is not None:
        return _mac.write_text(text)
    import time
    sleep = sleep or time.sleep
    for attempt in range(WRITE_ATTEMPTS):
        if _user32.OpenClipboard(hwnd):
            break
        if attempt + 1 < WRITE_ATTEMPTS:
            sleep(0.01)
    else:
        return False
    try:
        if not _user32.EmptyClipboard():
            return False
        data = text.encode("utf-16-le") + b"\0\0"
        handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        pointer = _kernel32.GlobalLock(handle)
        if not pointer:
            _kernel32.GlobalFree(handle)
            return False
        try:
            ctypes.memmove(pointer, data, len(data))
        finally:
            _kernel32.GlobalUnlock(handle)
        if not _user32.SetClipboardData(CF_UNICODETEXT, handle):
            _kernel32.GlobalFree(handle)   # not handed over: still ours to free
            return False
        return True   # Windows owns the memory now
    finally:
        _user32.CloseClipboard()
