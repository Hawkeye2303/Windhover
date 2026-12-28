"""The pixels of the game's window on Windows. The only Windows code in this project that reads the
screen, called by screen/capture.py alone, which has the rules. Windows calls through stdlib
ctypes only:
- GetForegroundWindow, GetWindowTextW, GetClassNameW: which window is in front (its title and
  class; its process is never opened);
- GetClientRect, ClientToScreen: where its client area is on the screen;
- GetDC(NULL) / CreateCompatibleDC / CreateDIBSection / BitBlt / ReleaseDC / DeleteDC /
  DeleteObject: copy an area into memory, as the screen shows it.
Never PrintWindow on the game (it would ask the game to draw).
"""
import ctypes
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


def window_in_front() -> tuple[int, str, str] | None:
    hwnd = _user32.GetForegroundWindow()
    return (hwnd, *_title_and_class(hwnd)) if hwnd else None


def client_area(window: int) -> tuple[int, int, int, int] | None:
    rect = _RECT()
    origin = _POINT(0, 0)
    if not _user32.GetClientRect(window, ctypes.byref(rect)) or not _user32.ClientToScreen(
            window, ctypes.byref(origin)):
        return None
    return origin.x, origin.y, rect.right - rect.left, rect.bottom - rect.top


def _title_and_class(hwnd) -> tuple[str, str]:
    title = ctypes.create_unicode_buffer(256)
    cls = ctypes.create_unicode_buffer(256)
    _user32.GetWindowTextW(hwnd, title, len(title))
    _user32.GetClassNameW(hwnd, cls, len(cls))
    return title.value, cls.value


def pixels(window: int, x: int, y: int, w: int, h: int) -> bytes:
    screen = _user32.GetDC(None)
    if not screen:
        raise OSError("no picture")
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
            raise OSError("no picture")
        old = _gdi32.SelectObject(memory, bitmap)
        if not _gdi32.BitBlt(memory, 0, 0, w, h, screen, x, y, _SRCCOPY):
            raise OSError("no picture")
        return ctypes.string_at(bits.value, w * h * 4)
    finally:
        if memory:
            if old:
                _gdi32.SelectObject(memory, old)
            _gdi32.DeleteDC(memory)
        if bitmap:
            _gdi32.DeleteObject(bitmap)
        _user32.ReleaseDC(None, screen)
