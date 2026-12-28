"""What the browser extension's native host (browser/host.py) needs from Windows: the app's pipe
(`open_app`), and stopping it cleanly for an update or an uninstall
(1.0.1.40, the audit of 2026-12-16, finding 4; docs/installer.md "Closing the app").

The host (browser/host.py, `<APP_NAME>.exe --browser-host` when installed) is started by
Chrome or Edge, not by the app, and lives as long as a trade tab keeps the extension
connected: the app's quit doesn't end it, so it kept the installed exe in use and an
update or an uninstall could not replace or remove it.

Two named Windows events, in this Windows session only ("Local\\"), named after the app's
pipe (local_pipe.SERVER_NAME: the app's name and this Windows user):

- the stop event, `<pipe name>-browser-host-stop`, manual reset. Every host opens (or
  makes) it at start and waits on it in a thread; when it is set, the host ends by itself
  with code 0 (it keeps nothing, so there is nothing to save). A host that starts while it
  is set ends at once. Whoever sets it (`--quit` for the installer and uninstaller, the
  installer itself for its whole run, the app right before it starts an update) keeps
  its handle: the event, and with it the stop, lasts until the last handle closes.
- a marker per host, `<pipe name>-browser-host-<process id>`, held by that host only, for
  its life. It tells our own browser host apart from the app and its other helpers (same
  exe): the last resort (`end_hosts`) ends only processes of this exe that hold a marker,
  never the app, the keyboard helper, the PoB worker or any other program.

The extension reconnects by itself at its next message once a host can run again.
Stdlib only (ctypes), no Qt: the host imports it and must start fast.
"""
from __future__ import annotations

import ctypes
import os
import threading
from collections.abc import Callable
from ctypes import wintypes

SYNCHRONIZE = 0x00100000
EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0
INFINITE = 0xFFFFFFFF

_held: list[int] = []
"""Handles this process keeps open for its whole life (a host's stop event and marker)."""


def open_app(name: str):
    """The running app's pipe, for writing (QLocalServer's full name on Windows). Raises
    FileNotFoundError when the app isn't running, another OSError when it is busy."""
    return open("\\\\.\\pipe\\" + name, "wb", buffering=0)


def _pipe_name() -> str:
    from ...local_pipe import SERVER_NAME
    return SERVER_NAME


def stop_event_name(server_name: str | None = None) -> str:
    return f"Local\\{server_name or _pipe_name()}-browser-host-stop"


def marker_name(pid: int, server_name: str | None = None) -> str:
    return f"Local\\{server_name or _pipe_name()}-browser-host-{int(pid)}"


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateEventW.restype = ctypes.c_void_p
    k.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    k.OpenEventW.restype = ctypes.c_void_p
    k.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    k.SetEvent.argtypes = (ctypes.c_void_p,)
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.WaitForSingleObject.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.TerminateProcess.argtypes = (ctypes.c_void_p, wintypes.UINT)
    return k


def watch(on_stop: Callable[[], None], server_name: str | None = None) -> bool:
    """For the host, at its start: hold this host's marker, and call `on_stop` (from a
    thread) when the stop event is set. Returns False when it is already set (an update or
    an uninstall is under way): the host should end at once. True also when the events
    can't be made: the host then runs as before."""
    k = _kernel32()
    event = k.CreateEventW(None, True, False, stop_event_name(server_name))
    if not event:
        return True
    _held.append(event)
    marker = k.CreateEventW(None, True, False, marker_name(os.getpid(), server_name))
    if marker:
        _held.append(marker)
    if k.WaitForSingleObject(event, 0) == WAIT_OBJECT_0:
        return False

    def wait() -> None:
        if k.WaitForSingleObject(event, INFINITE) == WAIT_OBJECT_0:
            on_stop()

    threading.Thread(target=wait, name="browser-host-stop", daemon=True).start()
    return True


class Stop:
    """The stop event, set and held: every host ends, and one started meanwhile ends at
    once, until `release()` (or this process's end) closes the handle."""

    def __init__(self, server_name: str | None = None):
        self.handle = None
        k = _kernel32()
        handle = k.CreateEventW(None, True, True, stop_event_name(server_name))
        if handle:
            k.SetEvent(handle)       # it may have existed unset (a host made it)
            self.handle = handle

    @property
    def held(self) -> bool:
        return self.handle is not None

    def release(self) -> None:
        if self.handle is not None:
            _kernel32().CloseHandle(self.handle)
            self.handle = None


def is_host(pid: int, server_name: str | None = None) -> bool:
    """True while process `pid` is one of our browser hosts (it holds its marker)."""
    k = _kernel32()
    handle = k.OpenEventW(SYNCHRONIZE, False, marker_name(pid, server_name))
    if not handle:
        return False
    k.CloseHandle(handle)
    return True


def end_hosts(pids, server_name: str | None = None) -> list[int]:
    """The last resort: ends those of `pids` that are our browser hosts (is_host), nothing
    else. Returns the ids ended."""
    k = _kernel32()
    ended = []
    for pid in pids:
        if not is_host(pid, server_name):
            continue
        handle = k.OpenProcess(0x0001 | 0x1000, False, int(pid))   # terminate, query
        if not handle:
            continue
        try:
            if k.TerminateProcess(handle, 1):
                ended.append(int(pid))
        finally:
            k.CloseHandle(handle)
    return ended
