"""Typed events produced from Client.txt lines.

Only what the tracker needs. Chat, IP addresses and other players' presence
are deliberately not represented (see CLAUDE.md 4b).
"""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class LogEvent:
    time: datetime
    """Local wall-clock time from the line (1 s resolution)."""
    tick_ms: int | None
    """Client millisecond tick; None for lines without the standard prefix."""


@dataclass(frozen=True, slots=True)
class GameStarted(LogEvent):
    """`***** LOG FILE OPENING *****`: the client was launched."""


@dataclass(frozen=True, slots=True)
class GameClosed(LogEvent):
    """`Closing game gracefully`. Crashes produce no such line."""


@dataclass(frozen=True, slots=True)
class Disconnected(LogEvent):
    reason: str


@dataclass(frozen=True, slots=True)
class AreaEntered(LogEvent):
    """An instance was generated/joined. Same area_id + seed = same instance."""
    area_id: str
    area_level: int
    seed: int


@dataclass(frozen=True, slots=True)
class LoadingScreenFinished(LogEvent):
    area_name: str
    """Display name, e.g. 'Alpine Ridge'."""
    seconds: float


@dataclass(frozen=True, slots=True)
class PlayerDied(LogEvent):
    """Any player in the instance; the tracker filters by own characters."""
    name: str
    suicide: bool


@dataclass(frozen=True, slots=True)
class LevelUp(LogEvent):
    """Any player in the instance; the tracker filters by own characters."""
    name: str
    char_class: str
    level: int


@dataclass(frozen=True, slots=True)
class BossFightLine(LogEvent):
    """A line a fight boss speaks (1.0.1.17: "Kulemak: …" in the Well of Souls' arena),
    other than his greeting. Only the speaker is kept, never the text; the speakers come
    from data/areas.json's "fight" entries."""
    speaker: str


@dataclass(frozen=True, slots=True)
class FocusChanged(LogEvent):
    focused: bool


@dataclass(frozen=True, slots=True)
class AfkChanged(LogEvent):
    afk: bool
