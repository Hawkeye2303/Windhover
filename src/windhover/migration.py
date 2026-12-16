"""What older versions left behind, brought up to date: the one module that names the old
identifiers (the old package's alias was removed in 1.0.1.42: nothing imported it).

v0.61.1 (the maintainer's prompt of 2026-12-10, Part 7): the User-Agent's default contact became
the repository's issues page. v0.71.2 (the maintainer's later prompt of 2026-12-10): it is the
owner's GitHub profile again (the repository was private then: its issues page opened for no one else),
and a saved contact that is the issues page (the v0.61.1 default, never typed by the user)
becomes the profile at the next start. Only a value changes, no key; main's default is the
same profile.

v0.62.0 (Part 8): the package is `windhover` (until 1.0.1.42 the old name was a tiny alias
that started the app; the first start of any version since v0.62.0 rewrote an old Start
with Windows entry), the pipe and the keyboard helper's lock are
"<APP_NAME>-<user>…", the database is userdata/windhover.db and its backups
backups/windhover-<time>.db. No settings key ever carried the old name, so the settings
files keep their names and keys.

The userdata files are migrated once, at the first start of this version, right after the
single-instance lock is taken (so no other copy uses the folder):
1. every affected file is backed up first, into userdata/backups/before-rename-<date>/
   (the database through SQLite's online backup, consistent even with a WAL file);
2. each file whose name starts with the old name gets a copy under the new name (the
   database through SQLite again); nothing is moved or deleted;
3. userdata/rename.json records what was copied ("copied").
The old files stay until the next start succeeds: a start that finishes after the
migrating one has succeeded deletes them (their copies in before-rename-<date>/ stay), and
rename.json says "done". Run once: with rename.json present nothing is copied again.

Going back to an older version after that: it looks for the old database name, which is
then gone; copy userdata/windhover.db to userdata/hawk_overlay.db first (docs/architecture.md
"Data formats").

Start with Windows: an entry that runs the old module with this very interpreter is
replaced by the new command under the app's name, at most one entry, never doubled. An
entry pointing elsewhere (another folder) is left for Settings' "untick and tick", as
before.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import date, datetime
from pathlib import Path

def _bare_address(text: str) -> str:
    """An address without its scheme, "www." and trailing slashes, case ignored."""
    text = text.strip().lower()
    for prefix in ("https://", "http://", "www."):
        text = text.removeprefix(prefix)
    return text.rstrip("/")
OLD_PACKAGE = "hawk_overlay"
"""The package's name until v0.61.1 (also the database's file name and backup prefix)."""
NEW_PREFIX = "windhover"
OLD_SERVER_PREFIX = "HawksPoE2Overlay-"
"""The single-instance pipe's old name (+ the Windows user name)."""
OLD_COMMAND = re.compile(r'"[^"]*\\pythonw?\.exe" -m hawk_overlay', re.IGNORECASE)
"""A Start with Windows command an older version wrote (any folder)."""
MARKER = "rename.json"
STATE_COPIED, STATE_STARTED, STATE_DONE = "copied", "started", "done"


# ---- settings values (v0.61.1) ----

def update_settings(settings) -> bool:
    """Bring values an older version saved up to date. True when something changed."""
    from . import ISSUES_URL
    from .config.settings import DEFAULT_CONTACT
    if (settings.trade_contact != DEFAULT_CONTACT
            and _bare_address(settings.trade_contact) == _bare_address(ISSUES_URL)):
        settings.trade_contact = DEFAULT_CONTACT   # the v0.61.1 default, never typed
        return True
    return False


# ---- userdata file names (v0.62.0) ----

def _new_name(name: str) -> str:
    return NEW_PREFIX + name[len(OLD_PACKAGE):]


def _old_files(folder: Path) -> list[Path]:
    """The files an older version named after the old package: in userdata/ and in
    userdata/backups/ (not in subfolders of backups/, which hold copies made for a reason).
    SQLite's side files (-wal, -shm) go with their database."""
    found = []
    for where in (folder, folder / "backups"):
        if not where.is_dir():
            continue
        for path in sorted(where.iterdir()):
            if (path.is_file() and path.name.startswith(OLD_PACKAGE)
                    and not path.name.endswith(("-wal", "-shm", "-journal"))):
                found.append(path)
    return found


def _copy(source: Path, target: Path) -> None:
    """A database through SQLite's online backup (its WAL included), anything else as is."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix == ".db":
        src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(target)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    else:
        shutil.copy2(source, target)


def read_marker(folder: Path) -> dict:
    try:
        data = json.loads((folder / MARKER).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_marker(folder: Path, data: dict) -> None:
    path = folder / MARKER
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(path)


def migrate_userdata(folder: Path, today: date | None = None) -> dict | None:
    """Copy the old-named files to their new names after a backup, once. Returns the marker
    written (None when there was nothing to do). Raises OSError/sqlite3.Error when a copy
    fails; the old files are then untouched and the next start tries again."""
    if (folder / MARKER).exists():
        return None
    old = _old_files(folder)
    if not old:
        return None
    day = (today or date.today()).isoformat()
    backup = folder / "backups" / f"before-rename-{day}"
    n = 2
    while backup.exists():
        backup = folder / "backups" / f"before-rename-{day}-{n}"
        n += 1
    # 1. the backup: every file that is copied, and the settings files beside them
    for path in old:
        _copy(path, backup / path.relative_to(folder))
    for name in ("settings.json", "settings.full.json"):
        if (folder / name).is_file():
            _copy(folder / name, backup / name)
    # 2. the copies under the new names (into temporary names first: a half copy is never
    #    taken for the real one)
    made = []
    try:
        for path in old:
            target = path.with_name(_new_name(path.name))
            if target.exists():
                continue
            temp = target.with_name(target.name + ".part")
            _copy(path, temp)
            temp.replace(target)
            made.append(target)
    except Exception:
        for target in made:
            target.unlink(missing_ok=True)
        raise
    data = {"version": 1, "state": STATE_COPIED,
            "migrated": datetime.now().isoformat(timespec="seconds"),
            "backup": str(backup.relative_to(folder)).replace("\\", "/"),
            "old": [str(p.relative_to(folder)).replace("\\", "/") for p in old],
            "new": [str(p.relative_to(folder)).replace("\\", "/") for p in made]}
    _write_marker(folder, data)
    return data


def after_start(folder: Path) -> str:
    """The app has started (its windows are up). The start that migrated marks the marker
    "started"; the next one deletes the old files and marks it "done". Returns the state."""
    data = read_marker(folder)
    state = data.get("state")
    if state == STATE_COPIED:
        data["state"] = STATE_STARTED
        data["started"] = datetime.now().isoformat(timespec="seconds")
        _write_marker(folder, data)
        return STATE_STARTED
    if state == STATE_STARTED:
        for rel in data.get("old", []):
            path = folder / rel
            if path.name.startswith(OLD_PACKAGE) and path.parent in (folder, folder / "backups"):
                for side in (path, path.with_name(path.name + "-wal"),
                             path.with_name(path.name + "-shm")):
                    try:
                        side.unlink(missing_ok=True)
                    except OSError:
                        pass   # in use or read-only: left, harmless
        data["state"] = STATE_DONE
        data["done"] = datetime.now().isoformat(timespec="seconds")
        _write_marker(folder, data)
        return STATE_DONE
    return state or ""


# ---- the pipe and Start with Windows ----

def old_server_name() -> str:
    import getpass
    return OLD_SERVER_PREFIX + getpass.getuser()


def notify_old_copy() -> bool:
    """Another copy holds the lock but doesn't answer on the new pipe: an older version.
    Ask it to show its main window, as a second copy of it would."""
    from .single_instance import SingleInstance
    return SingleInstance(server_name=old_server_name()).notify_running(timeout_ms=1000)


def is_old_command(command: str) -> bool:
    return bool(OLD_COMMAND.fullmatch(command.strip()))


def update_startup(startup) -> bool:
    """Replace an entry that runs the old module with this interpreter by the new command
    under the app's name (one entry, never two). True when the registry was changed."""
    current = startup.command
    suffix = f" -m {NEW_PREFIX}"
    if not current.endswith(suffix):
        return False
    old_command = current[:-len(suffix)] + f" -m {OLD_PACKAGE}"
    entries = startup.registry.values()
    stale = [name for name, command in entries.items()
             if command.strip().lower() == old_command.lower()]
    if not stale:
        return False
    startup.set_enabled(True)   # deletes every entry of ours, writes the one current entry
    return True
