"""The Windows API calls this tool makes (via stdlib ctypes, no extra dependency), together
with hotkeys/clipboard.py, the only place that touches the clipboard.

Exactly these, nothing else:
- GetForegroundWindow, GetWindowTextW, GetClassNameW: which window is in front
  (title and class only; the game process is never opened or touched).
- GetWindowRect (feature/trade-site-compare): the size and position of the window in front,
  only right after a Compare click in the browser, so the build comparison opens at the
  browser's right edge (`foreground_window_rect`). Nothing of its content is read.
- RegisterHotKey / UnregisterHotKey: bind one key combination while PoE2 is in front.
  Not a keyboard hook: Windows only reports that one combination, never other keys.
- SendInput: keyboard input for one chat command or one item copy (Ctrl+Alt+C), called
  only from a hotkey press (see hotkeys/chat.py, hotkeys/copy.py, hotkeys/manager.py).
- GetAsyncKeyState, for Ctrl and Alt only (v0.76.12): whether the user still holds them at
  the moment the item copy is sent, so a quick tap gets the Ctrl and Alt it needs. Our own
  keyboard's state; nothing is read from the game. And for Esc only (1.0.1.22), only while
  the Runeshape labels are shown (ui/runeshape.py, every 250 ms): Esc closes them. No other
  key is ever looked at.
- In hotkeys/clipboard.py: GetClipboardSequenceNumber, and OpenClipboard /
  GetClipboardData / CloseClipboard to read the copied item once after a price-check press.
"""
import ctypes
from ctypes import wintypes

from . import clipboard
from .chat import KeyEvent
from .keyboard_hook import OWN_INPUT_MARKER

_user32 = ctypes.WinDLL("user32", use_last_error=True)

WM_HOTKEY = 0x0312
INPUT_KEYBOARD = 1
_ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _MOUSEINPUT(ctypes.Structure):
    """Only here so INPUT has the size Windows expects; mouse input is never sent."""
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_user32.GetForegroundWindow.argtypes = ()
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.GetClassNameW.restype = ctypes.c_int
_user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.UnregisterHotKey.restype = wintypes.BOOL
_user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_user32.SendInput.restype = wintypes.UINT
_user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
_user32.FindWindowW.restype = wintypes.HWND
_user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
_user32.GetAsyncKeyState.restype = ctypes.c_short
_VK_CONTROL, _VK_MENU, _VK_ESCAPE = 0x11, 0x12, 0x1B


def to_inputs(events: list[KeyEvent]) -> ctypes.Array:
    """Keyboard events -> the INPUT array SendInput takes (keyboard entries only). Each
    carries OWN_INPUT_MARKER (v0.51.7), so the keyboard hook knows it as ours."""
    array = (INPUT * len(events))()
    for slot, e in zip(array, events):
        slot.type = INPUT_KEYBOARD
        slot.ki = KEYBDINPUT(wVk=e.vk, wScan=e.scan, dwFlags=e.flags, time=0,
                             dwExtraInfo=OWN_INPUT_MARKER)
    return array


def foreground_window_rect() -> tuple[str, tuple[int, int, int, int]] | None:
    """(window class, (left, top, right, bottom) in screen pixels) of the window in front,
    or None. Its size and position only: never its title, content or process."""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    cls = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(hwnd, cls, len(cls))
    rect = wintypes.RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return cls.value, (rect.left, rect.top, rect.right, rect.bottom)


class Win32Backend:
    """The real Windows calls behind HotkeyManager (tests use a fake with the same methods)."""

    def foreground_window(self) -> tuple[str, str] | None:
        """(title, window class) of the window in front, or None."""
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return None
        title = ctypes.create_unicode_buffer(256)
        cls = ctypes.create_unicode_buffer(256)
        _user32.GetWindowTextW(hwnd, title, len(title))
        _user32.GetClassNameW(hwnd, cls, len(cls))
        return title.value, cls.value

    def find_window(self, window_class: str, title: str) -> bool:
        """Is a top-level window with exactly this class and title open (v0.46.12, the
        "isn't writing to Client.txt" note)? A window lookup only: the game's process is
        never opened."""
        return bool(_user32.FindWindowW(window_class, title))

    def register_hotkey(self, hotkey_id: int, modifiers: int, vk: int) -> bool:
        # hWnd None: WM_HOTKEY goes to this (the GUI) thread's message queue.
        return bool(_user32.RegisterHotKey(None, hotkey_id, modifiers, vk))

    def unregister_hotkey(self, hotkey_id: int) -> None:
        _user32.UnregisterHotKey(None, hotkey_id)

    def send_inputs(self, events: list[KeyEvent]) -> int:
        """One SendInput call for all events (Windows inserts them without interleaving)."""
        array = to_inputs(events)
        return _user32.SendInput(len(array), array, ctypes.sizeof(INPUT))

    def modifiers_held(self) -> tuple[bool, bool]:
        """(Ctrl held, Alt held) on the keyboard right now (v0.76.12, the item copy)."""
        return (bool(_user32.GetAsyncKeyState(_VK_CONTROL) & 0x8000),
                bool(_user32.GetAsyncKeyState(_VK_MENU) & 0x8000))

    def escape_pressed(self) -> bool:
        """Esc held now or pressed since the last look (1.0.1.22: closes the Runeshape
        labels; asked only while they are shown)."""
        return bool(_user32.GetAsyncKeyState(_VK_ESCAPE) & 0x8001)

    def clipboard_sequence(self) -> int:
        return clipboard.sequence_number()

    def read_clipboard_text(self) -> str | None:
        return clipboard.read_text()
