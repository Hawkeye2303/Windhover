"""Closing the installed app from outside, for its installer and uninstaller (v0.74.0;
docs/installer.md "Closing the app").

    <APP_NAME>.exe --quit      asks the running copy of this very exe to quit (its normal
                               quit: the keyboard helper and the PoB worker end with it),
                               then waits up to 20 s until no other process runs this exe.
                               Exit code 0: nothing left; 1: something still runs.
    <APP_NAME>.exe --end-all   ends every other process that runs this exe (the app, its
                               helpers). Only after the maintainer said yes in the (un)installer,
                               or the one-shot roundtrip test. Exit code like --quit.

Since 1.0.1.40 (the audit of 2026-12-16, finding 4) --quit first sets the browser host's
stop event (browser/stop.py) and holds it while it waits: the extension's native host, the
same exe started by Chrome or Edge, not by the app, ends by itself, and one started
meanwhile ends at once (before, it kept the exe in use, so --quit failed after 20 s and a
silent update was cancelled). Only if a browser host is still there at the end, it is
ended (the last resort: only processes of this exe holding a browser host's marker, never
the app or its other helpers), and the wait goes on a few seconds.

The request goes through the single-instance pipe as "quit <path of the exe>"; a copy runs
it only when that path is its own program (single_instance.py, ui/app.py), so a copy run
from a source checkout (same pipe name) never quits because an installer asked. Processes
are matched by their program's full path, this exe only: never another program (not the
uninstaller beside it), never the game.
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes

QUIT = "quit"
QUERY_LIMITED = 0x1000
TERMINATE = 0x0001
SYNCHRONIZE = 0x00100000


def same_program(path: str, executable: str | None = None) -> bool:
    """True when `path` names the running program (case and separators ignored)."""
    mine = executable or sys.executable
    return os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(mine))


def _program_path(pid: int) -> str:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.QueryFullProcessImageNameW.argtypes = (ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD))
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k.OpenProcess(QUERY_LIMITED, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        k.CloseHandle(handle)


def processes_of(exe: str, exclude: int | None = None) -> list[int]:
    """Ids of the processes that run the program `exe` (not `exclude`): the app, its
    keyboard helper and its PoB worker. Never other programs of the folder (the
    uninstaller runs from it too)."""
    if sys.platform != "win32":
        return []
    psapi = ctypes.WinDLL("psapi")
    ids = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(needed)):
        return []
    wanted = os.path.normcase(os.path.abspath(exe))
    found = []
    for pid in ids[:needed.value // ctypes.sizeof(wintypes.DWORD)]:
        if not pid or pid == exclude:
            continue
        program = _program_path(pid)
        if program and os.path.normcase(program) == wanted:
            found.append(int(pid))
    return found


def _wait_until_gone(exe: str, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while True:
        if not processes_of(exe, exclude=os.getpid()):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.25)   # a short-lived command, never the app


def send_quit(exe: str, server_name: str | None = None) -> bool:
    """Sends "quit <exe>" to the running copy; False when none answers."""
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtNetwork import QLocalSocket
    from .single_instance import SERVER_NAME
    QCoreApplication.instance() or QCoreApplication([])
    socket = QLocalSocket()
    socket.connectToServer(server_name or SERVER_NAME)
    if not socket.waitForConnected(1000):
        return False
    socket.write(f"{QUIT} {exe}\n".encode("utf-8"))
    socket.flush()
    socket.waitForBytesWritten(1000)
    socket.disconnectFromServer()
    return True


def _say(text: str) -> None:
    """A line for whoever reads our stderr (the installer's log, the roundtrip test)."""
    if sys.stderr is not None:
        print(text, file=sys.stderr, flush=True)


HOST_GRACE = 5.0
"""Seconds to wait after the last resort ended a browser host."""


def request_quit(exe: str | None = None, timeout: float = 20.0, *,
                 server_name: str | None = None, send=None) -> int:
    """`server_name` (the pipe's, and with it the browser host's events) and `send` are the
    tests' stand-ins; the installer runs it with neither."""
    from .browser import stop
    exe = exe or sys.executable
    hosts_stop = stop.Stop(server_name)   # browser hosts end now; held until we return
    try:
        running = processes_of(exe, exclude=os.getpid())
        _say(f"running {exe}: {running}; browser hosts asked to end: {hosts_stop.held}")
        if running:
            _say(f"quit request sent: {(send or send_quit)(exe)}")
        gone = _wait_until_gone(exe, timeout)
        if not gone:
            ended = stop.end_hosts(processes_of(exe, exclude=os.getpid()), server_name)
            if ended:
                _say(f"browser hosts that did not end by themselves, ended: {ended}")
                gone = _wait_until_gone(exe, HOST_GRACE)
        _say("all closed" if gone else
             f"still running: {processes_of(exe, exclude=os.getpid())}")
        return 0 if gone else 1
    finally:
        hosts_stop.release()


def end_all(exe: str | None = None, timeout: float = 10.0) -> int:
    exe = exe or sys.executable
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.TerminateProcess.argtypes = (ctypes.c_void_p, wintypes.UINT)
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    for pid in processes_of(exe, exclude=os.getpid()):
        handle = k.OpenProcess(TERMINATE | QUERY_LIMITED, False, pid)
        if handle:
            try:
                k.TerminateProcess(handle, 1)
            finally:
                k.CloseHandle(handle)
    return 0 if _wait_until_gone(exe, timeout) else 1
