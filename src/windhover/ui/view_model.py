"""What the overlay shows, as plain strings. Pure, so it can be tested without Qt."""
from dataclasses import dataclass
from datetime import datetime

from ..logparser.areas import RUN_CATEGORIES, AreaCategory
from ..tracker import Tracker, summarize


FOLLOW_UP_LABEL = "+1 level run"
"""A map run that followed a setup visit of the same map (CLAUDE.md 4b). Generic on
purpose: irradiated maps and any other setup strategy with the same pattern."""


@dataclass(frozen=True, slots=True)
class OverlayNote:
    """One note for the overlay's note line (v0.50.1): a short text that fits on one line
    beside End map, the full sentence for its tooltip (the main window and the Runs page
    show the full texts). Warnings stay until fixed; information ("caught up") goes by
    itself (the app decides when) or with its ✕. A note with an `action` has a link after
    its text, and a click on its text does the same (1.0.0.1)."""
    short: str
    full: str
    warning: bool = True
    link: str = ""             # the link's words ("Details", "Set it")
    action: str = ""           # what the link does: "catch_up" (the Runs page), "client_txt"
    closable: bool = False     # a ✕ (information only)


@dataclass(frozen=True, slots=True)
class OverlayView:
    run_title: str
    run_detail: str = ""
    run_timer: str = ""
    sub_detail: str = ""
    location: str = ""
    session: str = ""
    can_end_run: bool = False
    stats: tuple = ()
    """The session's figures for the overlay's row (v0.35.0): (value, label, tone) with tone
    '' or 'bad'; the same facts as `session`."""
    progress: float | None = None
    """The running map's time as a share of the session's median map (the ring around the
    timer); None without a running map or a median."""
    notes: tuple = ()
    """The overlay's notes, most important first (OverlayNote; v0.50.1): the first is shown
    on the note line, the rest only counted ("+1") and listed in its tooltip."""


def build_view(tracker: Tracker | None, now: datetime, notes: tuple = ()) -> OverlayView:
    if tracker is None:
        return OverlayView(run_title="Not tracking", notes=tuple(notes))

    run = tracker.current_run
    if run is None:
        title, detail, timer, sub = "No active run", "", "", ""
    else:
        title = run.area_name or run.area_id
        detail = f"{type_label(run.run_type)} · level {run.area_level}"
        if run.follows_run_id is not None:
            detail += f" · {FOLLOW_UP_LABEL}"
        timer = format_duration(tracker.current_run_seconds(now))
        sub = (f"incl. {format_duration(run.sub_area_seconds)} in league areas"
               if run.sub_areas else "")

    stats, median = _session_stats(tracker, now)
    progress = None
    if run is not None and median and run.run_type == "map":   # never a vault or a boss
        progress = round(tracker.current_run_seconds(now) / median, 3)
    return OverlayView(
        run_title=title, run_detail=detail, run_timer=timer, sub_detail=sub,
        location=_location_text(tracker), session=_session_text(tracker, now),
        can_end_run=run is not None, stats=stats, progress=progress, notes=tuple(notes),
    )


def type_label(run_type: str) -> str:
    """'pinnacle_boss' -> 'Pinnacle boss'. Run types come from data/areas.json."""
    text = run_type.replace("_", " ")
    return text[:1].upper() + text[1:]


def format_duration(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _location_text(tracker: Tracker) -> str:
    category = tracker.location_category
    if category is None:
        return "Game not running" if tracker.session is None else "Waiting for the next area"
    if category in RUN_CATEGORIES or tracker.location_in_run:   # incl. an unknown area's run
        if tracker.current_run is None:
            return "In an ended run's area"
        return ""  # the run lines already say where the player is
    label = {AreaCategory.HIDEOUT: "Hideout", AreaCategory.TOWN: "Town",
             AreaCategory.CAMPAIGN: "Campaign", AreaCategory.UNKNOWN: "Area"}[category]
    name = tracker.location_name
    return f"{label}: {name}" if name else label


def _session_stats(tracker: Tracker, now: datetime) -> tuple[tuple, float | None]:
    """The overlay's row of figures and the median map time (for the ring)."""
    if tracker.session is None:
        return (), None
    s = summarize(tracker.session, now, tracker.pause_in_hubs, tracker.current_run_paused(now))
    stats = [(format_duration(s.duration_seconds), "session"),
             (f"{s.maps}", "map" if s.maps == 1 else "maps")]
    if s.maps:
        stats.append((f"{s.maps_per_hour:.1f}", "per hour"))
    if s.median_map_seconds is not None:
        stats.append((format_duration(s.median_map_seconds), "median"))
    stats.append((f"{s.deaths}", "death" if s.deaths == 1 else "deaths"))
    tones = tuple((v, label, "bad" if label.startswith("death") and v != "0" else "")
                  for v, label in stats)
    return tones, s.median_map_seconds


def _session_text(tracker: Tracker, now: datetime) -> str:
    if tracker.session is None:
        return ""
    s = summarize(tracker.session, now, tracker.pause_in_hubs, tracker.current_run_paused(now))
    parts = [f"Session {format_duration(s.duration_seconds)}",
             f"{s.maps} map{'s' if s.maps != 1 else ''}"]
    if s.maps:
        parts.append(f"{s.maps_per_hour:.1f}/h")
    if s.median_map_seconds is not None:
        parts.append(f"median {format_duration(s.median_map_seconds)}")
    parts.append(f"{s.deaths} death{'s' if s.deaths != 1 else ''}")
    return " · ".join(parts)
