"""The Windows clipboard (stdlib ctypes): GetClipboardSequenceNumber, a counter that says nothing
about the content; OpenClipboard / GetClipboardData / CloseClipboard for the one read after a copy;
EmptyClipboard / SetClipboardData for the one write after a click. When and how often each may
run is hotkeys/clipboard.py's."""
import ctypes
import time
from ctypes import wintypes

from ...hotkeys.clipboard import MAX_TEXT_CHARS, ClipboardBusy

CF_UNICODETEXT = 13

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
    return int(_user32.GetClipboardSequenceNumber())


def read_text() -> str | None:
    """Read the clipboard's text once (None if it holds no text). Raises ClipboardBusy
    if another program has it open; then nothing was read."""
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


def write_text(hwnd: int, text: str, sleep=time.sleep) -> bool:
    """Put `text` on the clipboard (one write, for one click in the regex picker).

    hwnd: our own window (the picker): with no owner window Windows refuses
    SetClipboardData after EmptyClipboard. Nothing is read. False if the clipboard stayed
    busy or Windows refused; then nothing was changed or the old content was emptied."""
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
