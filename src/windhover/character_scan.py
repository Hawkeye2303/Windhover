"""My characters' last level and class from the whole Client.txt (feature/discord-presence,
docs/discord-presence.md "The character").

The start replays only the log's last ~2 MB, so a character played a few days ago had no
level known on a fresh database. This scan reads the whole log once, on a worker thread at
the lowest priority (ui/app.py `start_character_scan`), and keeps for each of My characters
its latest level-up and the last time a line named it (a level-up, a death or its own local
chat line); these namings are kept only for My characters. The result and the point where
the scan stopped go into the database (Store.save_character_scan), so later starts read only
what the log gained since. A log that was replaced or cut (its start differs, or it is
shorter than the point) or another log reads the whole log again; a name new to My
characters is read from the log's start for that name only, the rest from the point.

**Level chains** (feature/char-suggestions, docs/discord-presence.md "Seen in your log"): the
same pass also keeps, for every name in a level-up line except the names the user hid ("Not
me"), its level chain: the levels it reached here, its class, the game starts (`LOG FILE
OPENING`) it levelled in, and its first and last level-up. Settings → Tracking lists the ones
not in My characters, so the user can add their own characters; the user decided on
2026-12-18 that these names may be stored for it (only names, classes, levels and times;
never chat). A hidden name's chain is deleted and never kept again; showing it again reads
the whole log for that name only (`scan_names`).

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
from .logparser.events import GameStarted, LevelUp, PlayerDied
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
LEVEL_MARK = ") is now level "
GAME_START_MARK = "log file opening"
"""Searched (lowered) beside the names: every level-up line, and each game start (the
session a level-up belongs to)."""
LIKELY_FROM = 3
LIKELY_SHARE = 0.9
""""Likely yours": a chain that starts at level 2 or 3 and has a line for at least 90 % of
the levels from 2 up to its highest (the user's rule of 2026-12-18: their own characters
were levelled with them from level 1; a party member's level-ups appear only while it shares
their area, so its chain starts late or has gaps). Measured on their log of 2026-12-18:
every complete chain was 100 % from level 2, every gappy one 37 % or less. The number of
game starts it levelled in is shown but decides nothing."""
HINT_MIN_LEVEL = 10
"""The main window's hint only for a likely own character of at least this level: a
throwaway character at level 2 or 3 is listed, never hinted (the user's rule of
2026-12-18)."""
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


@dataclass
class LevelChain:
    """One name's level-ups in the log: the levels reached here, its latest class and name
    (as the line wrote it), the number of game starts it levelled in and the last one's
    key, its first and last level-up. `session_keys` are the game starts of this scan only
    (to merge it into a stored chain without counting one twice)."""
    name: str
    char_class: str = ""
    levels: set[int] = field(default_factory=set)
    sessions: int = 0
    last_session: str = ""
    first_at: datetime | None = None
    last_at: datetime | None = None
    session_keys: list[str] = field(default_factory=list, compare=False)

    def add(self, name: str, char_class: str, level: int, at: datetime, session: str) -> None:
        self.levels.add(level)
        if self.first_at is None or at < self.first_at:
            self.first_at = at
        if self.last_at is None or at >= self.last_at:
            self.last_at, self.name, self.char_class = at, name, char_class
        if self.sessions == 0 or session > self.last_session:
            self.sessions += 1
            self.last_session = session
            self.session_keys.append(session)

    def merge(self, newer: "LevelChain") -> None:
        """Add a later scan's chain of the same name (it may overlap this one: a level or a
        game start already counted counts once)."""
        self.levels |= newer.levels
        if newer.first_at is not None and (self.first_at is None
                                           or newer.first_at < self.first_at):
            self.first_at = newer.first_at
        if newer.last_at is not None and (self.last_at is None
                                          or newer.last_at >= self.last_at):
            self.last_at, self.name, self.char_class = (newer.last_at, newer.name,
                                                        newer.char_class)
        for key in newer.session_keys:
            if self.sessions == 0 or key > self.last_session:
                self.sessions += 1
                self.last_session = key

    @property
    def low(self) -> int:
        return min(self.levels)

    @property
    def high(self) -> int:
        return max(self.levels)

    @property
    def every_level(self) -> bool:
        """A line for every level from its lowest to its highest."""
        return len(self.levels) == self.high - self.low + 1

    @property
    def completeness(self) -> float:
        """The share of the levels from 2 up to its highest that have a level-up line here:
        1.0 for a character levelled with the user from level 1, low for one first seen late
        or with gaps."""
        return sum(1 for n in self.levels if n >= 2) / max(1, self.high - 1)

    @property
    def likely_yours(self) -> bool:
        return self.low <= LIKELY_FROM and self.completeness >= LIKELY_SHARE

    @property
    def hint_worthy(self) -> bool:
        """The main window may suggest it once: likely yours and at least HINT_MIN_LEVEL."""
        return self.likely_yours and self.high >= HINT_MIN_LEVEL

    def chain_text(self) -> str:
        """"levelled here from 2 to 31, every level", "levels 40–52, with gaps"."""
        if self.low == self.high:
            return f"one level-up here, to {self.high}"
        if self.every_level:
            return f"levelled here from {self.low} to {self.high}, every level"
        return f"levels {self.low}–{self.high}, with gaps"


def rank(chain: LevelChain) -> tuple:
    """"Seen in your log"'s order: the likeliest own characters first ("likely yours", then
    the most complete chain, then the most game starts, then the highest level)."""
    return (not chain.likely_yours, -chain.completeness, -chain.sessions, -chain.high,
            chain.name.casefold())


@dataclass(frozen=True)
class ScanPoint:
    """Where a scan stopped: the log, the end of its last whole line read, the hash of its
    first bytes and the names it looked for (casefolded, sorted)."""
    path: str
    offset: int
    head: str
    names: tuple[str, ...]


@dataclass(frozen=True)
class ChainPoint:
    """Where the stored level chains end (the scan point's offset when they were saved),
    and the game start in progress there. Another offset than the scan point's (the app of
    1.0.6 moved the point without the chains): the chains are read from the start again."""
    offset: int
    session: str


@dataclass
class ScanResult:
    known: dict[str, Known] = field(default_factory=dict)   # casefolded name → Known
    point: ScanPoint | None = None
    start: int = 0            # where this scan began (0: the whole log)
    read_bytes: int = 0
    chains: dict[str, LevelChain] = field(default_factory=dict)   # casefolded name → chain
    session: str = ""         # the game start in progress at the point
    fresh: tuple[str, ...] = ()   # names read from the log's start (their chains whole)

    @property
    def chain_point(self) -> ChainPoint | None:
        """Where the chains of this scan end, for the next scan (None: cancelled)."""
        return ChainPoint(self.point.offset, self.session) if self.point else None


def name_keys(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted({n.casefold() for n in names if n}))


def _head(fh, length: int) -> str:
    fh.seek(0)
    return hashlib.sha256(fh.read(length)).hexdigest()


def start_offset(saved: ScanPoint | None, path: Path | str, fh) -> int:
    """Where to begin: the saved point when it is this log, still whole; else 0 (the whole
    log). `fh` is the log opened for reading in binary. (Names new to My characters are read
    from the start by `scan`, for those names only.)"""
    if saved is None:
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
         cancel: threading.Event | None = None, hidden: Iterable[str] = (),
         chain_point: ChainPoint | None = None) -> ScanResult:
    """Read the log from the saved point (or all of it) up to its last whole line: My
    characters' (`names`) level-ups and namings, and every name's level chain but the
    `hidden` ones. Names not in the saved point are read from the log's start, for those
    names only. Cancelled: the result so far, without a point."""
    keys = name_keys(names)
    hide = frozenset(name_keys(hidden))
    result = ScanResult()
    with open(path, "rb") as fh:
        start = start_offset(saved, path, fh)
        if chain_point is None or chain_point.offset != start:
            start = 0                # the chains need the whole log
        session = chain_point.session if start and chain_point is not None else ""
        fh.seek(0, 2)
        end = fh.tell()
        fresh = tuple(k for k in keys if k not in saved.names) if start and saved else ()
        if fresh:                    # new in My characters: the whole log for them only
            first = _Pass(fresh, fresh, hide, levels=False)
            if _read(fh, 0, end, first, cancel) is None:
                return result    # cancelled (an empty log reads to 0: not cancelled)
        main = _Pass(keys, None, hide, levels=True, session=session)
        offset = _read(fh, start, end, main, cancel)
        if offset is None:
            return result
        if fresh:
            for key, known in main.known.items():
                first.known.setdefault(key, Known(known.name)).merge(known)
            for key, chain in main.chains.items():
                if key in first.chains:
                    first.chains[key].merge(chain)
                else:
                    first.chains[key] = chain
            main.known.update(first.known)
            main.chains.update(first.chains)
        head = _head(fh, min(HEAD_BYTES, offset))
    result.known, result.chains, result.session = main.known, main.chains, main.session
    result.fresh = fresh
    result.start, result.read_bytes = start, offset - start
    result.point = ScanPoint(str(path), offset, head, keys)
    return result


def scan_names(path: Path | str, names: Iterable[str],
               cancel: threading.Event | None = None) -> dict[str, LevelChain] | None:
    """The whole log's level chains of these names only (a name shown again after "Not
    me"): read once, at the lowest priority, by the app. None when cancelled."""
    keys = name_keys(names)
    if not keys:
        return {}
    one = _Pass((), keys, frozenset(), levels=False, extra=keys)
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        end = fh.tell()
        if _read(fh, 0, end, one, cancel) is None:
            return None
    return one.chains


class _Pass:
    """One read's state: which names' namings (`keys`) and chains (`only`, None: every name
    but `hide`) it keeps, the patterns it searches and the game start in progress."""

    def __init__(self, keys, only, hide, levels: bool, session: str = "", extra=()):
        self.keys = tuple(keys)
        self.only = frozenset(only) if only is not None else None
        self.hide = hide
        self.session = session
        self.known: dict[str, Known] = {}
        self.chains: dict[str, LevelChain] = {}
        words = sorted(set(self.keys) | set(extra) | (self.only or set()))
        marks = [GAME_START_MARK] + ([LEVEL_MARK] if levels else [])
        # ASCII names (the usual case): a lowered block and a plain bytes search, 3x faster
        # than a case-blind one; other names: the block as text, searched case-blind
        self.plain = all(w.isascii() for w in words)
        if self.plain:
            self.pattern = re.compile(b"|".join(re.escape(w.encode("ascii"))
                                                for w in marks + words))
        else:
            self.pattern = re.compile("|".join(re.escape(w) for w in marks + words),
                                      re.IGNORECASE)

    def note(self, line: str) -> None:
        event = parse_line(line)
        if isinstance(event, GameStarted):
            self.session = event.time.isoformat(sep=" ")
            return
        if isinstance(event, LevelUp):
            name, at = event.name, event.time
            record = LevelUpRecord(at, name, event.char_class, event.level, None)
            key = name.casefold()
            if key not in self.hide and (self.only is None or key in self.only):
                self.chains.setdefault(key, LevelChain(name)).add(
                    name, event.char_class, event.level, at, self.session)
        elif isinstance(event, PlayerDied):
            name, at, record = event.name, event.time, None
        elif event is None and (said := LOCAL_SPEAKER.match(line)):
            name, at, record = said[1], line_time(line), None
        else:
            return
        key = name.casefold()
        if key not in self.keys or at is None:
            return               # someone else (the names only matched inside the line)
        self.known.setdefault(key, Known(name)).merge(Known(name, record, at))


def _read(fh, start: int, end: int, one: _Pass, cancel) -> int | None:
    """Read [start, end) in blocks, whole lines only, feeding `one` the lines that hold a
    name or a mark. The end of the last whole line handled; None when cancelled."""
    fh.seek(start)
    offset = start               # the end of the last whole line handled
    carry = b""
    while offset < end:
        if cancel is not None and cancel.is_set():
            return None
        chunk = fh.read(min(CHUNK_BYTES, end - offset - len(carry)))
        if not chunk:
            break
        block = carry + chunk
        cut = block.rfind(b"\n") + 1   # whole lines only; the rest waits
        carry = block[cut:]
        if one.plain:
            _note_hits(one, block, cut)
        else:
            text = block[:cut].decode("utf-8", "replace")
            _note_hits(one, text, len(text))
        offset += cut
        if len(carry) >= CHUNK_BYTES:  # one line longer than a block: not a log line
            offset += len(carry)
            carry = b""
    if cancel is not None and cancel.is_set():
        return None
    return offset


def _note_hits(one: _Pass, block, cut: int) -> None:
    """Each whole line of block[:cut] (bytes, searched lowered; or text) holding a name or
    a mark."""
    is_bytes = isinstance(block, bytes)
    newline = b"\n" if is_bytes else "\n"
    done = -1
    for m in one.pattern.finditer(block.lower() if is_bytes else block, 0, cut):
        if m.start() < done:
            continue               # the same line again
        first = block.rfind(newline, 0, m.start()) + 1
        done = block.index(newline, m.start()) + 1
        line = block[first:done]
        if is_bytes:
            line = line.decode("utf-8", "replace")
        one.note(line.rstrip("\r\n"))
