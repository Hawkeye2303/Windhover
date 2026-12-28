"""The Windows calls behind the hotkeys (stdlib ctypes, no extra dependency): which window is in
front, a few registered keys, one copy or one chat command to the game.

Exactly these, nothing else:
- GetForegroundWindow, GetWindowTextW, GetClassNameW: which window is in front
  (title and class only; the game process is never opened or touched).
- GetWindowRect (feature/trade-site-compare): the size and position of the window in front,
  only right after a Compare click in the browser, so the build comparison opens at the
  browser's right edge (`window_in_front`). Nothing of its content is read.
- RegisterHotKey / UnregisterHotKey: bind one key combination while PoE2 is in front.
  Not a keyboard hook: Windows only reports that one combination, never other keys.
- SendInput: keyboard input for one chat command or one item copy (Ctrl+Alt+C), called
  only from a hotkey press (see hotkeys/chat.py, hotkeys/copy.py, hotkeys/manager.py).
- GetAsyncKeyState, for Ctrl and Alt only (v0.76.12): whether the user still holds them at
  the moment the item copy is sent, so a quick tap gets the Ctrl and Alt it needs. Our own
  keyboard's state; nothing is read from the game. (1.0.15.47 also asked it for every key
  while the Runeshape prices show; since 1.0.15.49 that is raw input, presses.py.)
- GetGUIThreadInfo for our own thread only (1.0.17.2): whether one of our windows is being
  moved or resized by its edge right now (`in_move_size`, ui/live_resize.py).
- WM_HOTKEY: the message Windows sends for a registered key (`pressed_hotkey`).
The clipboard's calls are clipboard.py's, the keyboard hook's keyboard_hook.py's.
"""
import ctypes
from ctypes import wintypes

from ...hotkeys import clipboard
from ...hotkeys.chat import KeyEvent
from ...hotkeys.own_input import OWN_INPUT_MARKER

_user32 = ctypes.WinDLL("user32", use_last_error=True)

WM_HOTKEY = 0x0312
_MSG_TYPES = (b"windows_dispatcher_MSG", b"windows_generic_MSG")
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


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
                ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT)]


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
_user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(_GUITHREADINFO))
_user32.GetGUIThreadInfo.restype = wintypes.BOOL
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.GetCurrentThreadId.argtypes = ()
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD
_VK_CONTROL, _VK_MENU = 0x11, 0x12
_GUI_INMOVESIZE = 0x2


def to_inputs(events: list[KeyEvent]) -> ctypes.Array:
    """Keyboard events -> the INPUT array SendInput takes (keyboard entries only). Each
    carries OWN_INPUT_MARKER (v0.51.7), so the keyboard hook knows it as ours."""
    array = (INPUT * len(events))()
    for slot, e in zip(array, events):
        slot.type = INPUT_KEYBOARD
        slot.ki = KEYBDINPUT(wVk=e.vk, wScan=e.scan, dwFlags=e.flags, time=0,
                             dwExtraInfo=OWN_INPUT_MARKER)
    return array


def in_move_size() -> bool:
    """Whether the calling (GUI) thread is in Windows' move or resize loop: the user holds
    one of our own windows by its title bar or edge. No key or mouse state is read."""
    info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    return bool(_user32.GetGUIThreadInfo(_kernel32.GetCurrentThreadId(), ctypes.byref(info))
                and info.flags & _GUI_INMOVESIZE)


def window_in_front() -> tuple[str, tuple[int, int, int, int]] | None:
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

    def press_window(self, listen, unlisten):
        """Raw input while the Runeshape prices show (ui/press_watch.py)."""
        from .presses import RawWindow
        return RawWindow(listen, unlisten)

    def clipboard_sequence(self) -> int:
        return clipboard.sequence_number()

    def read_clipboard_text(self) -> str | None:
        return clipboard.read_text()


NO_SHARED_KEY = ("Loot mode needs the keyboard helper, which isn't running: loot mode stays "
                 "off. Restart the app.", "No key helper: loot off")


def backend() -> Win32Backend:
    return Win32Backend()


def hook():
    """The keyboard hook helper (hook_client.py), not started yet."""
    from .hook_client import KeyboardHookProcess
    return KeyboardHookProcess()


def pressed_hotkey(event_type, message) -> tuple[int, int, int] | None:
    """(hotkey id, virtual key, modifiers) of a WM_HOTKEY among the app's native messages."""
    if bytes(event_type) in _MSG_TYPES:
        msg = wintypes.MSG.from_address(int(message))
        # Our hotkeys are registered without a window: their WM_HOTKEY has no hWnd.
        if msg.message == WM_HOTKEY and not msg.hWnd:
            return int(msg.wParam), (msg.lParam >> 16) & 0xFFFF, msg.lParam & 0xFFFF
    return None
