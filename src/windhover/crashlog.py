"""The crash log: userdata/crash.log, written by Python's faulthandler (v0.62.2).

A native crash (an access violation in Qt, say) ends the process without a Python error, so
error.log never hears of it. `start` (only in `main`, never in tests) opens crash.log for
appending, writes one line with the date, the app's name and version, and hands the file to
`faulthandler`: on a crash it adds the Python stack of every thread (file names, line
numbers and function names only: faulthandler never writes values, so no item, clipboard,
chat or network text can get in). `stop` at a normal end takes that start line back off
again when nothing followed it, so the file keeps only runs that didn't end normally.
No Qt here.
"""
from __future__ import annotations

import faulthandler
from datetime import datetime
from pathlib import Path

LOG_NAME = "crash.log"
MAX_BYTES = 200_000
"""Above this the log is cut to its newest half at the next start."""

_file = None
_start_at = 0
_header_end = 0


def log_path(folder: Path) -> Path:
    return Path(folder) / LOG_NAME


def start(folder: Path, app_name: str, version: str) -> Path | None:
    """Append the start line and turn faulthandler on for every thread. Never raises:
    None when the file couldn't be opened (the app runs on without it)."""
    global _file, _start_at, _header_end
    from .errorlog import trim
    path = log_path(folder)
    trim(path, MAX_BYTES)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a", encoding="utf-8", errors="replace")
        _start_at = fh.tell()
        fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {app_name} {version} started; "
                 "a crash of this run is written below\n")
        fh.flush()
        _header_end = fh.tell()
        faulthandler.enable(file=fh, all_threads=True)
    except (OSError, ValueError, RuntimeError):
        return None
    _file = fh
    return path


def watch_quit(seconds: float = 15.0) -> None:
    """A quit has begun (v0.74.0): if this process still runs `seconds` later, every
    thread's stack is written to crash.log once (file, line and function names only), so a
    quit that never ends leaves a trace. Nothing without a crash log (tests)."""
    if _file is None:
        return
    try:
        faulthandler.dump_traceback_later(seconds, repeat=False, file=_file, exit=False)
    except (OSError, ValueError, RuntimeError):
        pass


def stop() -> None:
    """A normal end: faulthandler off, the start line removed if nothing came after it."""
    global _file
    fh, _file = _file, None
    if fh is None:
        return
    try:
        faulthandler.cancel_dump_traceback_later()
        faulthandler.disable()
        fh.flush()
        if fh.tell() == _header_end:   # nothing was written after the start line
            fh.truncate(_start_at)
        fh.close()
    except (OSError, ValueError):
        pass
