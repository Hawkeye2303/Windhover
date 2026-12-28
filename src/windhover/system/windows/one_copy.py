"""The running app's named mutex, which the installer checks (single_instance.py)."""
import ctypes


def take(name: str):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    return kernel32.CreateMutexW(None, False, name) or None


def drop(handle) -> None:
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel32.CloseHandle(handle)
