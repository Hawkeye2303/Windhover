"""Saved regexes for the game's search boxes (Regex page, Ctrl+Alt+R picker).

Each entry has a name, a note (what it finds) and the regex text. Stored locally in
userdata/regex.json (git-ignored), written via a temp file. The search box's character
limit comes from data/regex.json: 250 characters, verified in game by the user (stash
search, 2026-12-06). A longer text pastes nothing at all (the game rejects the whole
paste), so an entry over the limit is an error: it may be saved, but the list marks it
and the picker shows it greyed out and won't copy it (decided by the maintainer 2026-12-06).
Each entry may also have a "wheel label" (shown on the picker's slice instead of the name;
empty = the name) and a "kind" (the builder that made it: Waystone, Tablet, Relic, Item;
the picker shows it as a small tag, not in the label). Builder-generated names put what
tells entries apart first and the kind last ("Expedition bosses in ice · Tablet"), so the
label shortcut falls back to the name without that last part (v0.19.0).
Since v0.60.0 an entry made by a builder also keeps that builder's picks and options
(`builder`: {"tab": "waystone", "state": {…}}), so the Saved page can open it in the builder
again; older entries have none. The file's "version" is 2 from then on; before the first
save of a version 1 file it is copied once to userdata/backups/ (CLAUDE.md section 6 "Data
format changes"). Main (v0.56.x) reads a version 2 file (it ignores the new key), but drops
the builder states when it saves.
Since 1.0.20.5 `builder` also holds "texts", the picked mods' texts in the order of the state's
"mods": the picks are positions in the regex data, which other data numbers differently. Entries
without them are read as before; 1.0.20 keeps the key and doesn't use it. The file is copied once
before the first save that writes them.
No Qt, no network, no clipboard here.
"""
import json
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from .config.paths import DATA_DIR, USERDATA_DIR
from .items.parser import drop_invisible

LIMITS_FILE = DATA_DIR / "regex.json"
STORE_PATH = USERDATA_DIR / "regex.json"
DEFAULT_LIMIT = 250
FORMAT = 2
"""The file format written (v0.60.0: entries may carry a builder state)."""


def search_box_limit(path: Path = LIMITS_FILE) -> int:
    """The game's search box limit in characters (data/regex.json)."""
    try:
        return int(json.loads(path.read_text(encoding="utf-8"))["search_box_chars"])
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_LIMIT


def clean_regex(text: str) -> str:
    """The text as it would be pasted: line breaks removed (a search box takes one line;
    a regex copied from a web page often ends with one) and characters nobody sees (an item
    line's icon character, 1.0.15.34). Nothing else is changed."""
    return drop_invisible(text).replace("\r", "").replace("\n", "")


KIND_SEPARATOR = " · "


def name_with_kind(lead: str, kind: str) -> str:
    """A builder's suggested name: what tells it apart first, the kind last."""
    lead = lead.strip()
    return f"{lead}{KIND_SEPARATOR}{kind}" if lead and kind else (lead or kind)


def strip_kind(name: str, kind: str) -> str:
    """The name without its trailing " · <kind>" (the picker shows the kind as a tag)."""
    suffix = KIND_SEPARATOR + kind
    if kind and name.endswith(suffix) and len(name) > len(suffix):
        return name[:-len(suffix)].rstrip()
    return name


def too_long_text(length: int, limit: int) -> str:
    return (f"Too long: {length} of {limit} characters. The game rejects a paste longer "
            f"than {limit} characters completely (nothing is pasted, no message).")


@dataclass
class RegexEntry:
    id: str
    name: str
    note: str = ""
    regex: str = ""
    label: str = ""
    """Wheel label: shown on the picker's slice instead of the name (empty = the name)."""
    kind: str = ""
    """Which builder made it (Waystone, Tablet, Relic, Item); empty for hand-made entries."""
    builder: dict = field(default_factory=dict)
    """The builder's picks and options when it was saved ({"tab": "waystone", "state": …};
    v0.60.0); empty for hand-made entries and those saved before."""

    @property
    def builder_tab(self) -> str:
        """The builder tab that can open it again ("" when none)."""
        tab = self.builder.get("tab") if isinstance(self.builder, dict) else None
        state = self.builder.get("state") if isinstance(self.builder, dict) else None
        return tab if isinstance(tab, str) and isinstance(state, dict) else ""

    @property
    def wheel_label(self) -> str:
        """What the picker's slice shows: the wheel label, else the name without its kind."""
        return self.label.strip() or strip_kind(self.name, self.kind)

    @property
    def length(self) -> int:
        return len(self.regex)

    def usable(self, limit: int) -> bool:
        """Can be copied by the picker: not empty and within the search box limit."""
        return 0 < self.length <= limit

    def problem(self, limit: int) -> str:
        """Why the picker won't copy it ('' when usable)."""
        if not self.regex:
            return "Empty: add the regex text on the Regex page."
        if self.length > limit:
            return too_long_text(self.length, limit)
        return ""


class RegexStore:
    def __init__(self, path: Path = STORE_PATH, limit: int | None = None):
        self.path = path
        self.limit = limit if limit is not None else search_box_limit()
        self.entries: list[RegexEntry] = []
        self.load_error = ""
        self.file_format = FORMAT
        """The format of the file as it was read (1 before v0.60.0)."""
        self.load()
        self._texts = self._with_texts()
        """The file holds texts of picked mods (since 1.0.20.5)."""

    def _with_texts(self) -> bool:
        return any("texts" in entry.builder for entry in self.entries)

    def load(self) -> None:
        self.entries, self.load_error = [], ""
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            version = data.get("version", 1)
            self.file_format = version if isinstance(version, int) else 1
            for e in data.get("entries", []):
                builder = e.get("builder")
                self.entries.append(RegexEntry(str(e.get("id") or uuid.uuid4().hex),
                                               str(e.get("name", "")), str(e.get("note", "")),
                                               clean_regex(str(e.get("regex", ""))),
                                               str(e.get("label", "")), str(e.get("kind", "")),
                                               builder if isinstance(builder, dict) else {}))
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            # Never overwrite a file we couldn't read: keep a copy before the next save.
            self.load_error = f"Couldn't read {self.path.name} ({exc})."
            self.entries = []

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.load_error and self.path.is_file():
            self.path.replace(self.path.with_suffix(".unreadable.json"))
            self.load_error = ""
        if self.file_format < FORMAT and self.path.is_file():
            self.backup_old_format()
        elif not self._texts and self._with_texts() and self.path.is_file():
            self.backup_old_format("1.0.20.5")
        self.file_format, self._texts = FORMAT, self._with_texts()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": FORMAT,
                                   "entries": [asdict(e) for e in self.entries]},
                                  indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def backup_old_format(self, version: str = "0.60.0") -> Path | None:
        """Copy the file as an older version wrote it to backups/ beside it, once
        ("regex.before-v0.60.0-<date>.json"; a copy already there is kept)."""
        folder = self.path.parent / "backups"
        target = folder / f"{self.path.stem}.before-v{version}-{date.today().isoformat()}.json"
        if target.exists():
            return None
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.path, target)
        return target

    def get(self, entry_id: str) -> RegexEntry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    def find_duplicate(self, regex: str, exclude_id: str | None = None) -> RegexEntry | None:
        """An existing entry with exactly this regex text (empty text never counts)."""
        text = clean_regex(regex)
        if not text:
            return None
        return next((e for e in self.entries if e.regex == text and e.id != exclude_id), None)

    def add(self, name: str = "New regex", note: str = "", regex: str = "",
            label: str = "", kind: str = "", builder: dict | None = None) -> RegexEntry:
        entry = RegexEntry(uuid.uuid4().hex, name, note, clean_regex(regex), label.strip(), kind,
                           dict(builder or {}))
        self.entries.append(entry)
        self.save()
        return entry

    def update(self, entry_id: str, *, name: str, note: str, regex: str,
               label: str | None = None, builder: dict | None = None) -> RegexEntry:
        """Change an entry. Its builder state stays unless a new one is given; a regex
        edited by hand (not the builder's any more) drops it (`forget_builder`)."""
        entry = self.get(entry_id)
        if entry is None:
            raise KeyError(entry_id)
        entry.name = name.strip() or "Untitled"
        entry.note = note.strip()
        new_regex = clean_regex(regex)
        if builder is not None:
            entry.builder = dict(builder)
        elif new_regex != entry.regex:
            entry.builder = {}      # edited by hand: the builder would make the old one
        entry.regex = new_regex
        if label is not None:
            entry.label = label.strip()
        self.save()
        return entry

    def set_builder(self, entry_id: str, builder: dict) -> RegexEntry:
        """Give an entry its builder state and nothing else (v0.71.6: picks worked out from
        an older entry's regex, regex_builder/reverse.py)."""
        entry = self.get(entry_id)
        if entry is None:
            raise KeyError(entry_id)
        entry.builder = dict(builder)
        self.save()
        return entry

    def delete(self, entry_id: str) -> None:
        self.entries = [e for e in self.entries if e.id != entry_id]
        self.save()

    def move_to(self, entry_id: str, index: int) -> bool:
        """Put an entry at this place in the order (the picker's order: 8 per wheel page);
        False when it is already there or unknown."""
        old = next((i for i, e in enumerate(self.entries) if e.id == entry_id), None)
        if old is None:
            return False
        index = max(0, min(index, len(self.entries) - 1))
        if index == old:
            return False
        entry = self.entries.pop(old)
        self.entries.insert(index, entry)
        self.save()
        return True

    def move(self, entry_id: str, step: int) -> bool:
        """Move one place up (-1) or down (+1); False at the edge."""
        index = next((i for i, e in enumerate(self.entries) if e.id == entry_id), None)
        if index is None or not 0 <= index + step < len(self.entries):
            return False
        entries = self.entries
        entries[index], entries[index + step] = entries[index + step], entries[index]
        self.save()
        return True
