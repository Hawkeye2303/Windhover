"""One picture of the game window's left part, in memory (docs/remnant-ocr.md "Rules it
keeps"). The only place in this project that reads the screen.

Called only by the app's price check (ui/runeshape.py) after a press of the price key (Ctrl+D unless changed) whose
copy brought nothing, once per press, with the setting on. Windows calls through stdlib
ctypes only:
- GetForegroundWindow, GetWindowTextW, GetClassNameW: the window in front must be PoE2
  (its title and class, as the hotkeys check; the game's process is never opened);
- GetClientRect, ClientToScreen: where its client area is on the screen;
- GetDC(NULL) / CreateCompatibleDC / CreateDIBSection / BitBlt / ReleaseDC / DeleteDC /
  DeleteObject: copy that area's left part into memory, as the screen shows it.
Never another window, never the desktop beyond the game's area, never PrintWindow on the
game (it would ask the game to draw).
"""
import ctypes
import sys
from collections.abc import Callable
from dataclasses import dataclass

SUPPORTED = sys.platform != "darwin"
"""False on macOS: the calls above are Windows', and a picture would need the Screen Recording
permission. Then the price key never comes here, whatever the settings say."""
NOT_IN_FRONT = "Path of Exile 2 isn't the window in front."
TOO_SMALL = "The game window is too small to read."
BLACK = ("Couldn't read the game's picture: it came back black (exclusive fullscreen isn't "
         "supported; use windowed fullscreen).")
FAILED = "Couldn't read the game's picture."


class CaptureError(Exception):
    """No picture: the reason is shown to the user as it is."""


@dataclass(frozen=True)
class Frame:
    """A picture in memory: 32-bit BGRA rows, top to bottom, no padding."""
    width: int
    height: int
    bgra: bytes = b""
    left: int = 0
    top: int = 0
    """Where the picture's top-left pixel is on the screen (physical pixels)."""
    window: tuple[int, int, int, int] = (0, 0, 0, 0)
    """The game window's client area on the screen: x, y, width, height (physical pixels)."""

    def is_black(self) -> bool:
        """True when (nearly) every sampled pixel is black: nothing was captured."""
        data = self.bgra
        if not data:
            return True
        step = max(4, (len(data) // 4 // 4000) * 4)
        return max(max(data[i], data[i + 1], data[i + 2]) for i in range(0, len(data) - 3, step)) < 12


def capture_game_left(is_game: Callable[[tuple[str, str] | None], bool], width_part: float,
                      height_part: float,
                      reach: Callable[[int, int], int] | None = None) -> Frame:
    """One picture of the PoE2 window's client area, its left `width_part` and top
    `height_part`; at least `reach(width, height)` pixels wide (for the Ritual window).
    `is_game` gets (title, class) of the window in front (the hotkeys'
    GameWindowMatcher.matches). Raises CaptureError with the reason."""
    if sys.platform != "win32":
        raise CaptureError(FAILED)
    hwnd = _user32.GetForegroundWindow()
    if not hwnd or not is_game(_title_and_class(hwnd)):
        raise CaptureError(NOT_IN_FRONT)
    rect = _RECT()
    origin = _POINT(0, 0)
    if not _user32.GetClientRect(hwnd, ctypes.byref(rect)) or not _user32.ClientToScreen(
            hwnd, ctypes.byref(origin)):
        raise CaptureError(FAILED)
    full_w, full_h = rect.right - rect.left, rect.bottom - rect.top
    w, h = int(full_w * width_part), int(full_h * height_part)
    if reach is not None:
        w = min(max(w, reach(full_w, full_h)), full_w)
    if w < 64 or h < 64:
        raise CaptureError(TOO_SMALL)
    frame = Frame(w, h, _copy_screen(origin.x, origin.y, w, h), origin.x, origin.y,
                  (origin.x, origin.y, full_w, full_h))
    if frame.is_black():
        raise CaptureError(BLACK)
    return frame


def _title_and_class(hwnd) -> tuple[str, str]:
    title = ctypes.create_unicode_buffer(256)
    cls = ctypes.create_unicode_buffer(256)
    _user32.GetWindowTextW(hwnd, title, len(title))
    _user32.GetClassNameW(hwnd, cls, len(cls))
    return title.value, cls.value


def _copy_screen(x: int, y: int, w: int, h: int) -> bytes:
    """The screen's pixels in (x, y, w, h), as 32-bit BGRA top-down rows."""
    screen = _user32.GetDC(None)
    if not screen:
        raise CaptureError(FAILED)
    memory = bitmap = old = None
    try:
        memory = _gdi32.CreateCompatibleDC(screen)
        info = _BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        info.bmiHeader.biWidth = w
        info.bmiHeader.biHeight = -h          # top-down rows
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0      # BI_RGB
        bits = ctypes.c_void_p()
        bitmap = _gdi32.CreateDIBSection(memory, ctypes.byref(info), 0, ctypes.byref(bits),
                                         None, 0)
        if not memory or not bitmap or not bits.value:
            raise CaptureError(FAILED)
        old = _gdi32.SelectObject(memory, bitmap)
        if not _gdi32.BitBlt(memory, 0, 0, w, h, screen, x, y, _SRCCOPY):
            raise CaptureError(FAILED)
        return ctypes.string_at(bits.value, w * h * 4)
    finally:
        if memory:
            if old:
                _gdi32.SelectObject(memory, old)
            _gdi32.DeleteDC(memory)
        if bitmap:
            _gdi32.DeleteObject(bitmap)
        _user32.ReleaseDC(None, screen)


# ---- the Windows calls (stdlib ctypes) ----

if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _SRCCOPY = 0x00CC0020

    class _RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                    ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    _user32.GetForegroundWindow.argtypes = ()
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(_RECT))
    _user32.GetClientRect.restype = wintypes.BOOL
    _user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(_POINT))
    _user32.ClientToScreen.restype = wintypes.BOOL
    _user32.GetDC.argtypes = (wintypes.HWND,)
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
    _user32.ReleaseDC.restype = ctypes.c_int
    _gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateDIBSection.argtypes = (wintypes.HDC, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
                                        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE,
                                        wintypes.DWORD)
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.BitBlt.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int,
                              wintypes.DWORD)
    _gdi32.BitBlt.restype = wintypes.BOOL
    _gdi32.DeleteDC.argtypes = (wintypes.HDC,)
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
    _gdi32.DeleteObject.restype = wintypes.BOOL
