"""The error log: error.log beside the settings file (userdata/error.log in the app; a test's
own folder in tests). v0.46.4, review C-2 and D-3.

The app runs under pythonw: no console, `sys.stderr` is None, so a traceback or a printed
warning went nowhere and a failure at start ended the process without a trace. Now:
- `start` (only in `main`): the log is cut to its last half when larger than MAX_BYTES,
  stderr goes into it when there is no console (tracking errors, `traceback.print_exc`,
  Qt's errors in slots, threads), and an uncaught error is written there;
- `note`: one dated entry (a setting that fell back to its default, a start failure);
- `start_failure_text`: the plain message the start failure's box shows.
No Qt here (config/ uses it). Only text the app made itself is written: tracebacks and
setting names with their values; no chat, no clipboard, nothing from the network.
"""
from __future__ import annotations

import sqlite3
import sys
import traceback
from datetime import datetime
from pathlib import Path

LOG_NAME = "error.log"
MAX_BYTES = 200_000
"""Above this the log is cut to its newest half at the next start."""


def log_path(folder: Path) -> Path:
    return Path(folder) / LOG_NAME


def trim(path: Path, limit: int = MAX_BYTES) -> None:
    """Keep the newest half of a log larger than `limit` (cut at a line start)."""
    try:
        if path.stat().st_size <= limit:
            return
        data = path.read_bytes()[-(limit // 2):]
        cut = data.find(b"\n")
        path.write_bytes(data[cut + 1:] if cut >= 0 else data)
    except OSError:
        pass


def note(folder: Path, text: str) -> Path | None:
    """Append one dated entry to the log in `folder`. Never raises; returns the log's path,
    or None when it couldn't be written."""
    path = log_path(folder)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text.rstrip()}\n")
    except OSError:
        return None
    return path


def start(folder: Path) -> Path:
    """At the app's start (main only, never in tests): trim the log, send stderr there when
    there is no console, write uncaught errors there."""
    path = log_path(folder)
    trim(path)
    to_console = sys.stderr is not None
    if not to_console:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            sys.stderr = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
        except OSError:
            pass

    def hook(kind, value, tb):
        note(folder, "Uncaught error:\n" + "".join(traceback.format_exception(kind, value, tb)))
        if to_console:
            sys.__excepthook__(kind, value, tb)
    sys.excepthook = hook
    return path


def start_failure_text(app_name: str, exc: BaseException, log: Path | None) -> str:
    """The message box's text when the app could not start."""
    from .storage.store import NewerDatabase
    if isinstance(exc, NewerDatabase):
        reason = str(exc)
    elif isinstance(exc, sqlite3.DatabaseError):
        reason = f"The database could not be opened: {exc}."
    else:
        reason = f"{type(exc).__name__}: {exc}"
    where = (f"The details are in the error log:\n{log}" if log is not None
             else "The error log could not be written.")
    return f"{app_name} could not start.\n\n{reason}\n\n{where}"
