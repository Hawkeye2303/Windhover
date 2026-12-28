"""Presses of a mouse button outside our windows on Windows: raw mouse input while a window that
closes on them is open (ui/outside_click.py, which has the rules and decides).

Registered with RIDEV_INPUTSINK (also delivered while another window is in front), for the mouse
only (usage page 1, usage 2); no hook, nothing is blocked or changed. Of each WM_INPUT only the
button flags are looked at. Windows keeps one raw mouse target per process.
The stdlib ctypes calls here: RegisterRawInputDevices, GetRawInputData, GetCursorPos,
GetWindowRect. The only other raw input in the project is presses.py's, which shares the target.
"""
import ctypes
from ctypes import wintypes

WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIM_TYPEMOUSE = 0
RIDEV_REMOVE = 0x00000001
RIDEV_INPUTSINK = 0x00000100
USAGE_PAGE_GENERIC = 0x01
USAGE_MOUSE = 0x02
LEFT_BUTTON_DOWN = 0x0001
"""RI_MOUSE_LEFT_BUTTON_DOWN: the only press that closes the window (right 0x0004, middle
0x0010, side buttons 0x0040/0x0100 are left to the game)."""
ANY_BUTTON_DOWN = 0x0001 | 0x0004 | 0x0010 | 0x0040 | 0x0100
"""For ui/outside_click.py `listen` only."""


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT),
                ("dwFlags", wintypes.DWORD), ("hwndTarget", wintypes.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wintypes.DWORD), ("dwSize", wintypes.DWORD),
                ("hDevice", wintypes.HANDLE), ("wParam", wintypes.WPARAM)]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [("usFlags", wintypes.USHORT), ("_pad", wintypes.USHORT),
                ("usButtonFlags", wintypes.USHORT), ("usButtonData", wintypes.USHORT),
                ("ulRawButtons", wintypes.ULONG), ("lLastX", wintypes.LONG),
                ("lLastY", wintypes.LONG), ("ulExtraInformation", wintypes.ULONG)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.RegisterRawInputDevices.argtypes = (ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT,
                                            wintypes.UINT)
_user32.RegisterRawInputDevices.restype = wintypes.BOOL
_user32.GetRawInputData.argtypes = (wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p,
                                    ctypes.POINTER(wintypes.UINT), wintypes.UINT)
_user32.GetRawInputData.restype = wintypes.UINT
_user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
_user32.GetCursorPos.restype = wintypes.BOOL
_user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_user32.GetWindowRect.restype = wintypes.BOOL

_buffer = RAWINPUT()


def _register(flags: int, hwnd) -> bool:
    device = RAWINPUTDEVICE(USAGE_PAGE_GENERIC, USAGE_MOUSE, flags, hwnd)
    return bool(_user32.RegisterRawInputDevices(ctypes.byref(device), 1,
                                                ctypes.sizeof(RAWINPUTDEVICE)))


def watch(hwnd: int, elsewhere) -> bool:
    """From now on `hwnd` gets a message for each press, which `press_in` reads."""
    return _register(RIDEV_INPUTSINK, hwnd)


def unwatch() -> None:
    _register(RIDEV_REMOVE, None)


def press_in(message_address: int) -> str | None:
    """Only the button flags of the raw mouse record are used."""
    msg = wintypes.MSG.from_address(message_address)
    if msg.message != WM_INPUT:
        return None
    size = wintypes.UINT(ctypes.sizeof(_buffer))
    got = _user32.GetRawInputData(msg.lParam, RID_INPUT, ctypes.byref(_buffer),
                                  ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER))
    if got in (0, 0xFFFFFFFF) or _buffer.header.dwType != RIM_TYPEMOUSE:
        return None
    flags = _buffer.mouse.usButtonFlags
    if flags & LEFT_BUTTON_DOWN:
        return "left"
    return "other" if flags & ANY_BUTTON_DOWN else None


def cursor() -> tuple[int, int]:
    point = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def rect_of(hwnd: int) -> tuple[int, int, int, int] | None:
    """GetWindowRect."""
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom
