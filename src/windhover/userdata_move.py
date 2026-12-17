"""The installed app's userdata, brought over once from a source checkout (v0.73.0;
docs/installer.md "Userdata").

The installed app keeps its data in %LOCALAPPDATA%\\<APP_NAME> (config/paths.py); a source
checkout keeps it in <project>\\userdata. At the installed app's start, right after the
single-instance check (so no other copy uses either folder: a running source copy makes the
exe a second copy, single_instance.py), `run_at_start` decides once:

- `--userdata-from <folder>` given: that folder is brought over (also when the new folder
  already holds data: its files are first copied to backups\\before-move-<time>\\);
- otherwise, only at the first start (no `moved.json` yet) and only when the new folder
  holds no database or settings yet: the userdata of the source checkout that Start with
  Windows points to (its "…\\.venv\\Scripts\\pythonw.exe -m windhover" entry), if any.

How it is copied: every file into a staging folder first (databases through SQLite's
backup API from a byte copy of the file and its WAL made first, so the WAL is included and
the source database is never opened: opening it, even read-only, left a -shm and an empty
-wal beside every WAL database until 1.0.0.35; the rest byte for byte), then moved into place; on an error while copying the staging folder is removed
and nothing is marked, so the next start tries again. Since v0.76.2 (review D-1) the marker
says "copying" before the first file is moved into place and "copied" after the last: a
start that finds "copying" (an error or the end of the process between two moves left half
a copy, settings without the database) copies again from the same folder instead of taking
the half copy as the user's data; a staging folder left by an ended process is removed. The source is only read: nothing in
it is changed or deleted. Not copied: the lock file, error.log and crash.log (the new
folder's own logs are open), the regex builder's cache (rebuilt) and WAL/journal files.
`moved.json` records what happened.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from .migration import OLD_PACKAGE

MARKER = "moved.json"
SOURCE_ENV = "WINDHOVER_USERDATA_SOURCE"
"""For a test install as on a new PC (v0.79.4, docs/installer.md "A new PC"): this folder
replaces the Start with Windows lookup at the first start; an empty folder brings nothing."""
STAGING = ".move-"
SKIP_NAMES = {"app.lock", "error.log", "crash.log", MARKER}
SKIP_SUFFIXES = (".part", "-wal", "-shm", "-journal")
SKIP_DIRS = {"cache"}
DB_SUFFIXES = (".db", ".sqlite", ".sqlite3")
DATA_FILES = ("windhover.db", f"{OLD_PACKAGE}.db", "settings.json", "settings.full.json")
"""A folder holding any of these has the user's data (also one from before the rename)."""
_SOURCE_COMMAND = re.compile(r'"(?P<exe>[^"]*\\)\.venv\\Scripts\\pythonw?\.exe" -m '
                             rf'(?:windhover|{OLD_PACKAGE})', re.IGNORECASE)


def has_data(folder: Path) -> bool:
    return any((folder / name).is_file() for name in DATA_FILES)


def read_marker(target: Path) -> dict | None:
    """moved.json's content, or None when there is none or it can't be read."""
    try:
        data = json.loads((Path(target) / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _remove_staging(target: Path) -> None:
    """Staging folders an ended process left behind (never the user's files)."""
    if target.is_dir():
        for path in target.iterdir():
            if path.is_dir() and path.name.startswith(STAGING):
                shutil.rmtree(path, ignore_errors=True)


def source_from_startup(values: dict[str, str]) -> Path | None:
    """The userdata of the source checkout a Start with Windows entry runs, if any."""
    for command in values.values():
        m = _SOURCE_COMMAND.fullmatch(command.strip())
        if m:
            folder = Path(m.group("exe")) / "userdata"
            if has_data(folder):
                return folder
    return None


def _wanted(source: Path) -> list[Path]:
    files = []
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        if not path.is_file() or rel.parts[0] in SKIP_DIRS:
            continue
        if path.name in SKIP_NAMES or path.name.endswith(SKIP_SUFFIXES):
            continue
        files.append(rel)
    return files


_SIDE_FILES = ("-wal", "-journal")
"""Files beside a database that hold some of its data: copied with it when not empty."""


def _copy_db(src: Path, dst: Path) -> None:
    """A database copied without ever opening the source (1.0.0.35): SQLite opening a WAL
    database, even read-only, leaves a -shm and an empty -wal beside it. The file and its
    non-empty -wal or -journal are copied byte for byte to a temporary name beside `dst`;
    only that copy is opened (SQLite applies the WAL or rolls back the journal there) and
    written into `dst` through the backup API, then the temporary files are deleted."""
    tmp = dst.with_name(dst.name + ".src")
    try:
        shutil.copyfile(src, tmp)
        for suffix in _SIDE_FILES:
            side = src.with_name(src.name + suffix)
            if side.is_file() and side.stat().st_size:
                shutil.copyfile(side, tmp.with_name(tmp.name + suffix))
        con = sqlite3.connect(tmp)
        try:
            out = sqlite3.connect(dst)
            try:
                con.backup(out)
            finally:
                out.close()
        finally:
            con.close()
    finally:
        for suffix in ("", "-wal", "-shm", "-journal"):
            tmp.with_name(tmp.name + suffix).unlink(missing_ok=True)


def _is_sqlite(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _backup_target(target: Path, stamp: str) -> Path | None:
    """The new folder's own files (if any) copied to backups/before-move-<stamp>/ first."""
    existing = _wanted(target)
    existing = [rel for rel in existing if rel.parts[0] != "backups"]
    if not existing:
        return None
    folder = target / "backups" / f"before-move-{stamp}"
    for rel in existing:
        dst = folder / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel.suffix in DB_SUFFIXES and _is_sqlite(target / rel):
            _copy_db(target / rel, dst)
        else:
            shutil.copy2(target / rel, dst)
    return folder


def move(source: Path, target: Path, now: datetime | None = None) -> dict:
    """Copies `source` into `target` (see the module's text). Returns the marker's content.
    Raises OSError / sqlite3.Error when something can't be copied (nothing is changed then,
    apart from the backup of the new folder's files)."""
    now = now or datetime.now()
    stamp = f"{now:%Y-%m-%d-%H%M%S}"
    source, target = Path(source), Path(target)
    if source.resolve() == target.resolve():
        raise OSError("the source is the app's own userdata folder")
    target.mkdir(parents=True, exist_ok=True)
    _remove_staging(target)
    backup = _backup_target(target, stamp)
    staging = target / f"{STAGING}{stamp}"
    files = _wanted(source)
    try:
        for rel in files:
            dst = staging / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if rel.suffix in DB_SUFFIXES and _is_sqlite(source / rel):
                _copy_db(source / rel, dst)
            else:
                shutil.copy2(source / rel, dst)
        write_marker(target, {"state": "copying", "source": str(source),
                              "at": now.isoformat(timespec="seconds")})
        for rel in files:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            for extra in ("-wal", "-shm"):   # an old WAL beside a replaced database
                stale = dst.with_name(dst.name + extra)
                if rel.suffix in DB_SUFFIXES and stale.exists():
                    stale.unlink()
            (staging / rel).replace(dst)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    marker = {"state": "copied", "source": str(source), "at": now.isoformat(timespec="seconds"),
              "files": len(files), "backup": str(backup) if backup else None}
    write_marker(target, marker)
    return marker


def write_marker(target: Path, content: dict) -> None:
    part = target / (MARKER + ".part")
    part.write_text(json.dumps(content, indent=2), encoding="utf-8")
    part.replace(target / MARKER)


def run_at_start(target: Path, explicit: str | None, startup_values: dict[str, str],
                 now: datetime | None = None, lookup: Path | None = None) -> dict | None:
    """The installed app's start (see the module's text). Returns the marker written now, or
    None when nothing was decided (the marker was already there). Raises like `move` for an
    explicit folder that can't be copied; an automatic move that fails is retried next start.
    `lookup` (v0.79.4, SOURCE_ENV) replaces the Start with Windows lookup: that folder is
    brought over when it holds data, else nothing is (a new PC, with an empty folder)."""
    now = now or datetime.now()
    target = Path(target)
    if explicit:
        source = Path(explicit)
        if not has_data(source):
            raise OSError(f"no database or settings in {source}")
        return move(source, target, now)
    if (target / MARKER).exists():
        marker = read_marker(target)
        if not marker or marker.get("state") != "copying":
            return None
        source = Path(str(marker.get("source") or ""))
        if not marker.get("source") or not has_data(source):
            raise OSError(f"the copy from {source} was left half done and that folder "
                          "holds no data any more")
        return move(source, target, now)    # half a copy: copied again, never kept
    when = now.isoformat(timespec="seconds")
    if has_data(target):
        marker = {"state": "kept", "at": when}   # already in use: never mixed
    else:
        if lookup is not None:
            source = Path(lookup) if has_data(Path(lookup)) else None
        else:
            source = source_from_startup(startup_values)
        if source is None:
            marker = {"state": "none", "at": when}
        else:
            return move(source, target, now)
    target.mkdir(parents=True, exist_ok=True)
    write_marker(target, marker)
    return marker
