"""The way to macOS' own calls (macOS port): Objective-C messages and system frameworks through
stdlib ctypes, no extra dependency, like the Windows calls in hotkeys/win32.py.

Only plumbing here: nothing is read, sent or changed by this module itself. What the app asks
macOS for is in the modules that use it: hotkeys/macos.py (the window in front, the hotkeys, the
copy key), hotkeys/clipboard.py (the clipboard), ui/macos_window.py (how the in-game windows
behave) and ui/macos_mouse.py (a click outside them).

Importing it is harmless on any system; the libraries are loaded at the first call. All calls
are made from the app's main thread, as AppKit wants.
"""
import ctypes
from contextlib import contextmanager
from ctypes import c_bool, c_char_p, c_void_p
from functools import lru_cache


@lru_cache(maxsize=None)
def framework(name: str) -> ctypes.CDLL:
    """A system framework by its name ("AppKit", "Carbon", …)."""
    return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


@lru_cache(maxsize=None)
def _objc() -> ctypes.CDLL:
    framework("AppKit")   # its classes (NSWorkspace, NSPasteboard, …) exist once it is loaded
    lib = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    lib.objc_getClass.argtypes, lib.objc_getClass.restype = (c_char_p,), c_void_p
    lib.sel_registerName.argtypes, lib.sel_registerName.restype = (c_char_p,), c_void_p
    lib.objc_autoreleasePoolPush.argtypes, lib.objc_autoreleasePoolPush.restype = (), c_void_p
    lib.objc_autoreleasePoolPop.argtypes, lib.objc_autoreleasePoolPop.restype = (c_void_p,), None
    return lib


@lru_cache(maxsize=None)
def _message(returns, takes: tuple):
    """objc_msgSend with one method's exact types: on Apple silicon it can't be called as a
    variadic function."""
    address = ctypes.cast(_objc().objc_msgSend, c_void_p).value
    return ctypes.CFUNCTYPE(returns, c_void_p, c_void_p, *takes)(address)


@lru_cache(maxsize=None)
def cls(name: str) -> int:
    """An Objective-C class by its name."""
    found = _objc().objc_getClass(name.encode("ascii"))
    if not found:
        raise OSError(f"macOS has no class {name}")
    return found


@lru_cache(maxsize=None)
def selector(name: str) -> int:
    return _objc().sel_registerName(name.encode("ascii"))


def send(target: int | None, name: str, *args, returns=c_void_p, takes: tuple = ()):
    """[target name:args…]. `takes` are the arguments' ctypes types, `returns` the result's
    (an object unless said otherwise). A message to nil gives an empty result, as in
    Objective-C."""
    return _message(returns, takes)(target, selector(name), *args)


def responds(target: int, name: str) -> bool:
    return bool(send(target, "respondsToSelector:", selector(name), returns=c_bool,
                     takes=(c_void_p,)))


def is_a(target: int | None, class_name: str) -> bool:
    return bool(target) and bool(send(target, "isKindOfClass:", cls(class_name), returns=c_bool,
                                      takes=(c_void_p,)))


def nsstring(text: str) -> int:
    return send(cls("NSString"), "stringWithUTF8String:", text.encode("utf-8"), takes=(c_char_p,))


def text_of(string: int | None) -> str | None:
    """An NSString's text, None for nil."""
    if not string:
        return None
    data = send(string, "UTF8String", returns=c_char_p)
    return None if data is None else data.decode("utf-8", "replace")


@contextmanager
def pool():
    """An autorelease pool: what the calls inside hand back is freed at its end."""
    lib = _objc()
    token = lib.objc_autoreleasePoolPush()
    try:
        yield
    finally:
        lib.objc_autoreleasePoolPop(token)
