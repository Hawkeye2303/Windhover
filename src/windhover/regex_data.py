"""Which regex data is used (docs/regex.md "The player's own regex data"). No Qt, no network.

Two places can hold it, each with the same FILES:
- the shipped data, data/regex_own/ (the public source copy and the Flatpak have none);
- the player's own, made by Settings → Game data → "Update regex data" (regex_update.py),
  in <userdata>/regex_data/set-<id>/, named by current.json beside it.

The player's own is used when it is whole and newer than the shipped one, else the shipped one: so
an app update with newer data wins. "Newer": RePoE-fork's export is, then the generator's version.

Every reader asks here (`path`), never a folder of its own (tests/test_regex_data_choice.py). The
choice is made at the first read and kept until the app ends: the readers keep what they worked
out from several files, so two sets are never mixed. While there is no data at all nothing is
kept, so the first set made is used at once.
"""
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from .config.paths import DATA_DIR, USERDATA_DIR

FILES = ("Basetypes.json", "Item.json", "Relic.json", "Tablet.json", "Waystone.json",
         "lines.json", "source.json")
"""What a whole set holds (regex_builder/generator.py writes it)."""
CURRENT = "current.json"
FORMAT = 1
"""Raise it when the readers can no longer use a set the player made with an older version: such a
set is then left alone, and the page asks for a new one."""
ENV = "WINDHOVER_REGEX_DATA"
"""Tests: a folder in place of <userdata>/regex_data."""
SET_NAME = re.compile(r"set-[0-9a-f]{8,64}")
NEVER = datetime.min.replace(tzinfo=timezone.utc)


def exported(source: dict) -> datetime:
    """When RePoE-fork's export of a source.json was made."""
    try:
        when = parsedate_to_datetime(source.get("repoe_last_modified", ""))
    except (TypeError, ValueError, IndexError):
        return NEVER
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def rank(source: dict) -> tuple:
    """The higher, the newer."""
    version = source.get("generator_version")
    return exported(source), version if isinstance(version, int) else 0


@dataclass(frozen=True)
class RegexSet:
    folder: Path
    own: bool
    source: dict = field(compare=False)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _patiently(step) -> None:
    """A virus scanner may hold a new file for a moment."""
    for pause in (0.1, 0.3, 1.0, None):
        try:
            return step()
        except PermissionError:
            if pause is None:
                raise
            time.sleep(pause)


class RegexData:
    def __init__(self, shipped: Path, own: Path):
        self.shipped, self.own = Path(shipped), Path(own)
        self._used: RegexSet | None = None
        self._lock = threading.Lock()

    # ---- what is on the disk ----

    def shipped_set(self) -> RegexSet | None:
        if not all((self.shipped / name).is_file() for name in FILES):
            return None
        source = _read(self.shipped / "source.json")
        return RegexSet(self.shipped, False, source) if source else None

    def own_set(self) -> RegexSet | None:
        """The player's own, only when every file is there as it was written."""
        current = _read(self.own / CURRENT)
        name, files = current.get("folder"), current.get("files")
        if (current.get("format") != FORMAT or not isinstance(name, str)
                or not SET_NAME.fullmatch(name) or not isinstance(files, dict)):
            return None
        folder = self.own / name
        try:
            if any(digest(folder / part) != files.get(part) for part in FILES):
                return None
        except OSError:
            return None
        source = _read(folder / "source.json")
        return RegexSet(folder, True, source) if source else None

    def newest(self) -> RegexSet | None:
        """The one a start now would use; None: there is no data."""
        own, shipped = self.own_set(), self.shipped_set()
        if own is None or shipped is None:
            return own or shipped
        return own if rank(own.source) > rank(shipped.source) else shipped

    # ---- what is used ----

    @property
    def used(self) -> RegexSet | None:
        """The set something has read from in this run; None: nothing yet."""
        return self._used

    def _choose(self) -> RegexSet | None:
        with self._lock:
            if self._used is None:
                self._used = self.newest()
            return self._used

    def folder(self) -> Path:
        """The folder to read from: from now on this one, until the app ends."""
        chosen = self._choose()
        return chosen.folder if chosen is not None else self.shipped   # reading there says why

    def path(self, name: str) -> Path:
        return self.folder() / name

    def shown(self) -> RegexSet | None:
        """The one to tell about, without choosing it."""
        return self._used or self.newest()

    def missing(self) -> bool:
        return self.shown() is None

    def restart_needed(self) -> bool:
        """Something newer waits, and the older one has been read."""
        newest = self.newest()
        return self._used is not None and newest is not None and newest != self._used

    # ---- a new set ----

    def put_in_place(self, made: Path, set_id: str, files: dict[str, str]) -> RegexSet:
        """Makes the checked folder `made` (in `own`, so on the same drive) the player's own data;
        `files`: each file's checksum. The one step that counts is replacing current.json: before
        it the old data is used, after it the new. The set in use is kept until the next update."""
        if set(files) != set(FILES) or any(digest(made / n) != files[n] for n in FILES):
            raise OSError("the new files aren't as they were written")
        folder = self.own / f"set-{set_id}"
        _patiently(lambda: made.rename(folder))
        temp = self.own / (CURRENT + ".tmp")
        with open(temp, "w", encoding="utf-8", newline="\n") as out:
            json.dump({"format": FORMAT, "folder": folder.name, "files": files}, out, indent=1)
            out.flush()
            os.fsync(out.fileno())
        _patiently(lambda: os.replace(temp, self.own / CURRENT))
        return RegexSet(folder, True, _read(folder / "source.json"))

    def leftovers(self) -> list[Path]:
        """What an update that was cut off, or a replaced set, left in `own`."""
        keep = {_read(self.own / CURRENT).get("folder"), CURRENT}
        if self._used is not None and self._used.own:
            keep.add(self._used.folder.name)
        try:
            return [p for p in self.own.iterdir() if p.name not in keep]
        except OSError:
            return []


DATA = RegexData(DATA_DIR / "regex_own", Path(os.environ.get(ENV) or USERDATA_DIR / "regex_data"))
"""The app's."""


def folder() -> Path:
    return DATA.folder()


def path(name: str) -> Path:
    return DATA.path(name)


def missing() -> bool:
    return DATA.missing()
