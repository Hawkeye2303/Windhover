"""Data produced by the tracker: runs, sessions and update notifications."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from ..logparser.areas import AreaCategory

InstanceKey = tuple[str, int]
"""(area_id, seed): identifies one game instance. Re-entering by portal gives the same key."""


class EndReason(StrEnum):
    NEW_RUN = "new_run"              # a different map/boss/standalone league run started
    GAME_CLOSED = "game_closed"
    GAME_RESTARTED = "game_restarted"  # client restarted without a clean close (crash, kill)
    IDLE = "idle"                    # idle timeout: out of the run, AFK or unfocused too long
    MANUAL = "manual"                # "End map" button
    UNKNOWN = "unknown"              # storage: session left open, its end was never seen


class Activity(StrEnum):
    """Session time that isn't time in an area (the other buckets are AreaCategory)."""
    LOADING = "loading"   # loading screens (the duration each loading line states)
    AWAY = "away"         # AFK or the game window unfocused
    MENUS = "menus"       # no area: login, character select, and the gap of a crash restart


TimeBucket = AreaCategory | Activity
"""Session time is split into these; every second of a session is in exactly one."""


def time_bucket(text: str) -> TimeBucket:
    """A stored bucket name back to its enum."""
    try:
        return AreaCategory(text)
    except ValueError:
        return Activity(text)


@dataclass(slots=True)
class Death:
    time: datetime
    name: str
    suicide: bool
    run_id: int | None


@dataclass(slots=True)
class LevelUpRecord:
    time: datetime
    name: str
    char_class: str
    level: int
    run_id: int | None


@dataclass(slots=True)
class SubArea:
    """A league area entered directly from a run's instance; it belongs to that run."""
    area_id: str
    seed: int
    area_level: int
    run_type: str
    area_name: str | None = None
    seconds: float = 0.0


def paused_seconds(started_at: datetime, last: datetime | None, inside: float) -> float:
    """A run's time away between visits: its span (first entry to `last`, its end or last
    exit) less the time inside it (v0.79.18). A run's seconds count only inside its own
    instances, so the rest of the span is time spent elsewhere before coming back."""
    if last is None:
        return 0.0
    return max(0.0, (last - started_at).total_seconds() - inside)


@dataclass(slots=True)
class Run:
    """One map / pinnacle boss / standalone league run, identified by its main instance."""
    run_id: int
    run_type: str
    category: AreaCategory
    area_id: str
    area_level: int
    seed: int
    started_at: datetime
    area_name: str | None = None
    ended_at: datetime | None = None
    end_reason: EndReason | None = None
    seconds: float = 0.0
    """Summed time inside the main instance (portal trips out don't count)."""
    sub_areas: dict[InstanceKey, SubArea] = field(default_factory=dict)
    last_seen: datetime | None = None
    """When the player last left one of this run's instances."""
    deaths: int = 0
    level_ups: int = 0
    follows_run_id: int | None = None
    """Set on a follow-up: the run_id of its setup run (CLAUDE.md 4b "Setup runs")."""
    league: str | None = None
    """Game league (e.g. 'Standard'); None = unknown ('Older'). Set when the run starts."""

    @property
    def key(self) -> InstanceKey:
        return (self.area_id, self.seed)

    @property
    def is_open(self) -> bool:
        return self.end_reason is None

    @property
    def sub_area_seconds(self) -> float:
        return sum(s.seconds for s in self.sub_areas.values())

    @property
    def total_seconds(self) -> float:
        return self.seconds + self.sub_area_seconds

    @property
    def paused_seconds(self) -> float:
        """The time away between two visits (portal out to the hideout or a town and back,
        v0.79.18): from the first entry to its end (or when the player last left it), less
        the time inside. 0 before the first exit."""
        return paused_seconds(self.started_at, self.ended_at or self.last_seen,
                              self.total_seconds)

    def shown_seconds(self, pause: bool = True) -> float:
        """The run's time as shown (Settings → Tracking "Pause the map timer while in your
        hideout or a town", v0.79.18): on, the time inside it (as always); off, the time
        away between visits too."""
        return self.total_seconds if pause else self.total_seconds + self.paused_seconds

    def owns(self, key: InstanceKey) -> bool:
        return key == self.key or key in self.sub_areas


@dataclass(slots=True)
class Session:
    """From game start to game close. A crash restart within the grace period continues it."""
    started_at: datetime
    partial_start: bool = False
    """True if the game start wasn't seen (tracker started mid-session, e.g. from a log tail)."""
    last_event_at: datetime | None = None
    ended_at: datetime | None = None
    end_reason: EndReason | None = None
    runs: list[Run] = field(default_factory=list)
    seconds_by_category: Counter[TimeBucket] = field(default_factory=Counter)
    """Time per area category or Activity; sums to the session's duration."""
    deaths: list[Death] = field(default_factory=list)
    level_ups: list[LevelUpRecord] = field(default_factory=list)


# ---- Notifications returned by Tracker methods ----

@dataclass(frozen=True, slots=True)
class SessionStarted:
    session: Session


@dataclass(frozen=True, slots=True)
class SessionEnded:
    session: Session


@dataclass(frozen=True, slots=True)
class RunStarted:
    run: Run


@dataclass(frozen=True, slots=True)
class RunResumed:
    """A run ended by the idle timeout became active again in its own instance."""
    run: Run


@dataclass(frozen=True, slots=True)
class RunEnded:
    run: Run


@dataclass(frozen=True, slots=True)
class SubAreaEntered:
    """A league area was attached to a run (first entry only)."""
    run: Run
    sub_area: SubArea


Update = SessionStarted | SessionEnded | RunStarted | RunResumed | RunEnded | SubAreaEntered
