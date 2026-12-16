"""The first-start setup's logic (v0.79.20; the window is ui/first_setup.py): character
names suggested from the game's log.

The game writes ": <name> (<class>) is now level <n>" for every player in the instance, so
the names found here may include other players: they are suggestions, kept in memory only,
and only the names the user ticks are stored (Settings.my_characters). Nothing else of the
log is kept.
"""
from dataclasses import dataclass
from pathlib import Path

from .logparser import events as ev
from .logparser import parse_line

TAIL_BYTES = 2_000_000
"""How much of the end of Client.txt is read for suggestions (once, when the step shows)."""
MAX_SUGGESTIONS = 8


@dataclass(frozen=True, slots=True)
class SeenCharacter:
    name: str
    char_class: str
    level: int
    """The highest level seen in the part read."""
    level_ups: int


def characters_in_log(path: Path | None, tail_bytes: int = TAIL_BYTES,
                      limit: int = MAX_SUGGESTIONS) -> list[SeenCharacter]:
    """The characters that levelled up in the last `tail_bytes` of the log, most level-ups
    first (the user's own play levels the most). [] without a readable log."""
    if path is None:
        return []
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - tail_bytes))
            data = fh.read()
    except OSError:
        return []
    seen: dict[str, list] = {}
    for line in data.decode("utf-8", errors="replace").splitlines():
        if "is now level" not in line:
            continue
        event = parse_line(line)
        if not isinstance(event, ev.LevelUp):
            continue
        entry = seen.setdefault(event.name, [event.char_class, 0, 0])
        entry[0] = event.char_class
        entry[1] = max(entry[1], event.level)
        entry[2] += 1
    found = [SeenCharacter(name, cls, level, count)
             for name, (cls, level, count) in seen.items()]
    found.sort(key=lambda c: (-c.level_ups, -c.level, c.name.casefold()))
    return found[:limit]


def merge_names(current: list[str], ticked: list[str], typed: str) -> list[str]:
    """The characters list after the step: the ones already there, the ticked suggestions
    and the typed names (comma-separated), each once (case kept as first written)."""
    out: list[str] = []
    seen: set[str] = set()
    for name in [*current, *ticked, *typed.split(",")]:
        name = name.strip()
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out
