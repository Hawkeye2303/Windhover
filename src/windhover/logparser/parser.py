"""Parse single Client.txt lines into events.

Stateless: one line in, one event (or None) out. Formats were verified against
samples/Client.txt (see CLAUDE.md 4a); patterns assume an English client.
"""
import re
from collections.abc import Callable
from datetime import datetime

from . import events as ev
from .areas import fight_lines

_PREFIX = re.compile(
    r"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) (\d+) [0-9a-f]+ \[\w+ Client \d+\] (.*)$"
)
_LOG_OPENING = re.compile(r"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \*+ LOG FILE OPENING \*+$")
_TIME_FORMAT = "%Y/%m/%d %H:%M:%S"

# Chat channel sigils: global, trade, party, guild, whisper. Chat is never parsed.
_CHAT_SIGILS = frozenset("#$%&@")

_Factory = Callable[[datetime, int, re.Match[str]], ev.LogEvent]

# All patterns are anchored at both ends so chat-like text can't match by accident.
_MATCHERS: list[tuple[re.Pattern[str], _Factory]] = [
    (
        re.compile(r'^Generating level (\d+) area "([^"]+)" with seed (\d+)$'),
        lambda t, k, m: ev.AreaEntered(t, k, m[2], int(m[1]), int(m[3])),
    ),
    (
        re.compile(r"^\[LOADING SCREEN\] \((.+)\) Duration = ([\d.]+) seconds$"),
        lambda t, k, m: ev.LoadingScreenFinished(t, k, m[1], float(m[2])),
    ),
    (
        re.compile(r"^: (\S+) has been slain\.$"),
        lambda t, k, m: ev.PlayerDied(t, k, m[1], suicide=False),
    ),
    (
        re.compile(r"^: (\S+) has committed suicide\.$"),
        lambda t, k, m: ev.PlayerDied(t, k, m[1], suicide=True),
    ),
    (
        re.compile(r"^: (\S+) \(([^()]+)\) is now level (\d+)$"),
        lambda t, k, m: ev.LevelUp(t, k, m[1], m[2], int(m[3])),
    ),
    (
        re.compile(r"^\[WINDOW\] (Gained|Lost) focus$"),
        lambda t, k, m: ev.FocusChanged(t, k, focused=m[1] == "Gained"),
    ),
    (
        re.compile(r"^: AFK mode is now (ON|OFF)\.(?: .*)?$"),
        lambda t, k, m: ev.AfkChanged(t, k, afk=m[1] == "ON"),
    ),
    (
        re.compile(r"^Closing game gracefully$"),
        lambda t, k, m: ev.GameClosed(t, k),
    ),
    (
        re.compile(r"^Abnormal disconnect: (.*)$"),
        lambda t, k, m: ev.Disconnected(t, k, m[1]),
    ),
]


_FIGHT_LINES = fight_lines()
"""Speaker -> starts of their lines that aren't a fight (1.0.1.17, data/areas.json)."""
_SPEAKER = re.compile(r"^([^:]{1,40}): (.+)$")


def _boss_line(t: datetime, k: int, msg: str) -> ev.LogEvent | None:
    """A fight boss's line: only speakers listed in data/areas.json, never other text (a
    chat line has a sigil or another speaker and stays unparsed)."""
    found = _SPEAKER.match(msg)
    if found is None or found[1] not in _FIGHT_LINES:
        return None
    if found[2].startswith(_FIGHT_LINES[found[1]]):
        return None
    return ev.BossFightLine(t, k, found[1])


def parse_line(line: str) -> ev.LogEvent | None:
    """Return the event for one log line, or None if the line isn't one we track."""
    line = line.rstrip()
    m = _PREFIX.match(line)
    if m is None:
        if o := _LOG_OPENING.match(line):
            return ev.GameStarted(_time(o[1]), None)
        return None

    msg = m[3]
    if not msg or msg[0] in _CHAT_SIGILS:
        return None
    for pattern, factory in _MATCHERS:
        if found := pattern.match(msg):
            return factory(_time(m[1]), int(m[2]), found)
    if _FIGHT_LINES:
        return _boss_line(_time(m[1]), int(m[2]), msg)
    return None


def _time(text: str) -> datetime:
    return datetime.strptime(text, _TIME_FORMAT)
