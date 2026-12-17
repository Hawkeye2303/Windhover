"""My characters' last level and class from the whole Client.txt (feature/discord-presence,
docs/discord-presence.md "The character").

The start replays only the log's last ~2 MB, so a character played a few days ago had no
level known on a fresh database. This scan reads the whole log once, on a worker thread at
the lowest priority (ui/app.py `start_character_scan`), and keeps for each of My characters
its latest level-up and the last time a line named it (a level-up, a death or its own local
chat line). Only My characters are kept: other players' names are never stored. The result
and the point where the scan stopped go into the database (Store.save_character_scan), so
later starts read only what the log gained since. A log that was replaced or cut (its start
differs, or it is shorter than the point), another log, or a new name in My characters
reads the whole log again.

Reads only; never the game, never input. Pure Python, no Qt, so it can be tested and timed
on its own.
"""
import hashlib
import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .logparser import parse_line
from .logparser.events import LevelUp, PlayerDied
from .tracker.models import LevelUpRecord

LOCAL_SPEAKER = re.compile(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d \d+ [0-9a-f]+ \[\w+ Client \d+\] "
                           r"(?:<[^<>]{1,40}> )?([^\s:#$%&@<][^\s:]{0,40}): ")
"""A local chat line's speaker, with or without a guild tag ("Name: text", "<TAG> Name:
text"): global, trade, party, guild and whisper lines start with a sigil and never match.
Only the speaker is looked at, and only to find one of My characters; the text is never
read or kept."""
CHUNK_BYTES = 4 * 1024 * 1024
"""Read in blocks; only lines holding one of the names are decoded and parsed."""
HEAD_BYTES = 4096
"""The log's first bytes, hashed: a replaced log starts differently."""
_LINE_TIME = re.compile(r"^(\d{4})/(\d\d)/(\d\d) (\d\d):(\d\d):(\d\d) ")


def line_time(line: str) -> datetime | None:
    m = _LINE_TIME.match(line)
    return datetime(*map(int, m.groups())) if m else None


@dataclass
class Known:
    """One of My characters: its latest level-up (None: none seen) and the last time a line
    named it."""
    name: str
    level_up: LevelUpRecord | None = None
    named_at: datetime | None = None

    def merge(self, other: "Known") -> None:
        if other.level_up is not None and (self.level_up is None
                                           or other.level_up.time >= self.level_up.time):
            self.level_up = other.level_up
        if other.named_at is not None and (self.named_at is None
                                           or other.named_at >= self.named_at):
            self.named_at, self.name = other.named_at, other.name


@dataclass(frozen=True)
class ScanPoint:
    """Where a scan stopped: the log, the end of its last whole line read, the hash of its
    first bytes and the names it looked for (casefolded, sorted)."""
    path: str
    offset: int
    head: str
    names: tuple[str, ...]


@dataclass
class ScanResult:
    known: dict[str, Known] = field(default_factory=dict)   # casefolded name → Known
    point: ScanPoint | None = None
    start: int = 0            # where this scan began (0: the whole log)
    read_bytes: int = 0


def name_keys(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted({n.casefold() for n in names if n}))


def _head(fh, length: int) -> str:
    fh.seek(0)
    return hashlib.sha256(fh.read(length)).hexdigest()


def start_offset(saved: ScanPoint | None, path: Path | str, names: Iterable[str], fh) -> int:
    """Where to begin: the saved point when it is this log, still whole, for these names;
    else 0 (the whole log). `fh` is the log opened for reading in binary."""
    if saved is None or saved.names != name_keys(names):
        return 0
    if str(Path(saved.path)).casefold() != str(Path(path)).casefold():
        return 0
    fh.seek(0, 2)
    if fh.tell() < saved.offset:
        return 0                 # cut or replaced by a shorter one
    if _head(fh, min(HEAD_BYTES, saved.offset)) != saved.head:
        return 0                 # replaced: it starts differently
    return saved.offset


def scan(path: Path | str, names: Iterable[str], saved: ScanPoint | None = None,
         cancel: threading.Event | None = None) -> ScanResult:
    """Read the log from the saved point (or all of it) up to its last whole line, for the
    given names (My characters). Cancelled: the result so far, without a point."""
    keys = name_keys(names)
    result = ScanResult()
    if not keys:
        return result
    # ASCII names (the usual case): a lowered block and a plain bytes search, 3x faster than
    # a case-blind one; other names: the block as text, searched case-blind
    plain = all(k.isascii() for k in keys)
    pattern = (re.compile(b"|".join(re.escape(k.encode("ascii")) for k in keys)) if plain
               else re.compile("|".join(re.escape(k) for k in keys), re.IGNORECASE))
    with open(path, "rb") as fh:
        start = start_offset(saved, path, names, fh)
        fh.seek(0, 2)
        end = fh.tell()
        fh.seek(start)
        offset = start               # the end of the last whole line handled
        carry = b""
        while offset < end:
            if cancel is not None and cancel.is_set():
                return result
            chunk = fh.read(min(CHUNK_BYTES, end - offset - len(carry)))
            if not chunk:
                break
            block = carry + chunk
            cut = block.rfind(b"\n") + 1   # whole lines only; the rest waits
            carry = block[cut:]
            if plain:
                _note_hits(result.known, keys, pattern, block, cut)
            else:
                text = block[:cut].decode("utf-8", "replace")
                _note_hits(result.known, keys, pattern, text, len(text))
            offset += cut
            if len(carry) >= CHUNK_BYTES:  # one line longer than a block: not a log line
                offset += len(carry)
                carry = b""
        head = _head(fh, min(HEAD_BYTES, offset))
    result.start, result.read_bytes = start, offset - start
    result.point = ScanPoint(str(path), offset, head, keys)
    return result


def _note_hits(known: dict[str, Known], keys: tuple[str, ...], pattern: re.Pattern,
               block, cut: int) -> None:
    """Each whole line of block[:cut] (bytes, searched lowered; or text) holding a name."""
    is_bytes = isinstance(block, bytes)
    newline = b"\n" if is_bytes else "\n"
    done = -1
    for m in pattern.finditer(block.lower() if is_bytes else block, 0, cut):
        if m.start() < done:
            continue               # the same line again
        first = block.rfind(newline, 0, m.start()) + 1
        done = block.index(newline, m.start()) + 1
        line = block[first:done]
        if is_bytes:
            line = line.decode("utf-8", "replace")
        _note(known, keys, line.rstrip("\r\n"))


def _note(known: dict[str, Known], keys: tuple[str, ...], line: str) -> None:
    event = parse_line(line)
    if isinstance(event, LevelUp):
        name, at = event.name, event.time
        record = LevelUpRecord(at, name, event.char_class, event.level, None)
    elif isinstance(event, PlayerDied):
        name, at, record = event.name, event.time, None
    elif event is None and (said := LOCAL_SPEAKER.match(line)):
        name, at, record = said[1], line_time(line), None
    else:
        return
    key = name.casefold()
    if key not in keys or at is None:
        return               # someone else (the names only matched inside the line)
    known.setdefault(key, Known(name)).merge(Known(name, record, at))
