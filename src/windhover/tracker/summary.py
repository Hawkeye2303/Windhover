"""Session summary: maps/hour, average and median map time, deaths, runs per type."""
from collections import Counter
from statistics import median
from dataclasses import dataclass
from datetime import datetime

from .models import Session


@dataclass(frozen=True, slots=True)
class SessionSummary:
    duration_seconds: float
    maps: int
    maps_per_hour: float
    avg_map_seconds: float | None
    """Average over finished maps only (an open map's time is still growing)."""
    median_map_seconds: float | None
    """Median of the finished maps: one very long map doesn't distort it."""
    deaths: int
    runs_by_type: dict[str, int]


def summarize(session: Session, now: datetime, pause: bool = True,
              live_paused: float | None = None) -> SessionSummary:
    """`pause` (Settings → Tracking "Pause the map timer while in your hideout or a town",
    v0.79.18): on, the runs' time away between visits is left out of the map times and of
    maps per hour (it still counts in the session's duration); off, it is in both.
    `live_paused`: the open run's time away so far, from the tracker (it knows the visit in
    progress)."""
    end = session.ended_at or now
    duration = max(0.0, (end - session.started_at).total_seconds())
    maps = [r for r in session.runs if r.run_type == "map"]
    finished = [r.shown_seconds(pause) for r in maps if not r.is_open]
    active = duration
    if pause:
        active -= session_paused_seconds(session, live_paused)
    hours = max(0.0, active) / 3600
    return SessionSummary(
        duration_seconds=duration,
        maps=len(maps),
        maps_per_hour=len(maps) / hours if hours > 0 else 0.0,
        avg_map_seconds=sum(finished) / len(finished) if finished else None,
        median_map_seconds=median(finished) if finished else None,
        deaths=len(session.deaths),
        runs_by_type=dict(Counter(r.run_type for r in session.runs)),
    )


def session_paused_seconds(session: Session, live_paused: float | None = None,
                           until: datetime | None = None) -> float:
    """The session's maps' time away between visits (v0.79.18): left out of maps per hour
    while the map timer pauses (other runs' time away stays in: it is time between maps).
    `live_paused` replaces the open map's figure; `until`: only maps that ended by then
    (the per-map rate chart)."""
    total = 0.0
    for run in session.runs:
        if run.run_type != "map":
            continue
        if until is not None and (run.ended_at is None or run.ended_at > until):
            continue
        if run.is_open and live_paused is not None:
            total += live_paused
        else:
            total += run.paused_seconds
    return total
