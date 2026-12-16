"""Text for the main window's Session and Runs sections. Pure, tested without Qt."""
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from ..logparser.areas import AreaCategory as C
from ..tracker import Activity as A
from ..tracker import Session, Tracker, summarize
from ..tracker.models import paused_seconds
from ..tracker.summary import session_paused_seconds
from .view_model import FOLLOW_UP_LABEL, format_duration, type_label

# Session time is shown in these groups, in this (fixed) order. Playing time and
# non-playing time are separate sections of the bar, so a hue never touches a grey.
TIME_GROUPS: tuple[tuple[str, str, tuple, bool], ...] = (   # key, label, parts, playing
    ("maps", "Maps", (C.MAP,), True),
    ("league", "League areas & bosses", (C.LEAGUE, C.BOSS), True),
    ("hideout", "Hideout & town", (C.HIDEOUT, C.TOWN), True),
    ("campaign", "Campaign & other", (C.CAMPAIGN, C.UNKNOWN), True),
    ("away", "AFK / unfocused", (A.AWAY,), False),
    ("loading", "Loading", (A.LOADING,), False),
    ("menus", "Menus & restarts", (A.MENUS,), False),
)
_PART_LABELS = {C.LEAGUE: "League areas", C.BOSS: "Pinnacle bosses", C.HIDEOUT: "Hideout",
                C.TOWN: "Town", C.CAMPAIGN: "Campaign", C.UNKNOWN: "Other"}

RUN_COLUMNS = ("Date", "Name", "Type", "League", "Level", "Time", "Deaths", "League areas")
NO_LEAGUE = "Older"   # runs without a league: before the first dated league, or unknown


@dataclass(frozen=True)
class Tile:
    label: str
    value: str
    note: str = ""
    icon: str = ""        # theme.tile_icon name
    alert: bool = False   # shown in the "bad" colour (e.g. deaths > 0)


@dataclass(frozen=True)
class TimeSlice:
    key: str        # TIME_GROUPS key, picks the colour
    label: str
    seconds: float
    time: str       # formatted
    percent: int
    detail: str = ""   # split of a group with more than one part, e.g. "Hideout 12:00 · Town 3:00"
    playing: bool = True
    parts: tuple[tuple[str, str], ...] = ()   # that split as (label, time), for sub-rows


@dataclass(frozen=True)
class MapRow:
    """A line of "Latest maps": name, a status ("running", "1 death"), its time and how it
    compares with the session's median (sign: 1 slower, -1 faster, 0 none)."""
    name: str
    status: str
    time: str
    delta: str
    sign: int = 0
    bad_status: bool = False   # the status is a death count


@dataclass(frozen=True)
class ListRow:
    label: str
    detail: str


@dataclass(frozen=True)
class SessionDetails:
    """What the Session page's charts and lists show (v0.33.0)."""
    map_seconds: tuple[float, ...] = ()   # every map in order, the running one last
    map_deaths: tuple[int, ...] = ()
    running: bool = False                 # the last map is still running
    median: float | None = None           # of the finished maps
    fastest: float | None = None
    slowest: float | None = None
    rate: tuple[float, ...] = ()          # maps per hour after each finished map
    playing: float = 0.0
    total: float = 0.0
    latest: tuple[MapRow, ...] = ()       # newest first
    deaths: tuple[ListRow, ...] = ()      # newest first
    deaths_more: int = 0                  # deaths not listed
    others: tuple[ListRow, ...] = ()      # bosses and league content, by kind
    league: str = ""


LATEST_ROWS = 5
DEATH_ROWS = 4
OTHER_ROWS = 4


@dataclass(frozen=True)
class SessionView:
    title: str                  # "Current session", "Last session" or an empty-state title
    badge: str = ""             # "Live", "Ended" or ""
    when: str = ""              # "Sunday 25 October 2026 · started 15:39"
    tiles: tuple[Tile, ...] = ()
    time: tuple[TimeSlice, ...] = ()
    empty: str = ""             # friendly message when there is nothing to show
    details: SessionDetails = SessionDetails()

    @property
    def is_empty(self) -> bool:
        return not self.tiles


def long_date(d: datetime) -> str:
    return f"{d:%A} {d.day} {d:%B %Y}"


def build_session_view(tracker: Tracker | None, now: datetime) -> SessionView:
    """The Session page for the live tracker: current session, last one since the app
    started, or an empty state."""
    if tracker is None:
        return SessionView("Not tracking", empty="Client.txt wasn't found. Set its location "
                           "under Settings and tracking starts right away.")
    if tracker.session is not None:
        session = tracker.session
        # partial: the game was already running when tracking started.
        since = "tracked since" if session.partial_start else "started"
        return _session_view(session, now, "Current session", "Live",
                             f"{long_date(session.started_at)} · {since} {session.started_at:%H:%M}",
                             tracker.session_seconds_by_category(now),
                             live_seconds=tracker.current_run_seconds(now),
                             pause=tracker.pause_in_hubs,
                             live_paused=tracker.current_run_paused(now))
    if tracker.last_session is not None:
        return ended_session_view(tracker.last_session, tracker.pause_in_hubs)
    return SessionView("No session yet", empty="Start Path of Exile 2 and this page fills "
                       "in by itself: maps, time and deaths, live.")


def ended_session_view(session: Session, pause: bool = True) -> SessionView:
    """A finished session (since the app started, or loaded from storage). `pause`: the
    map timer pauses away from the map (Settings → Tracking, v0.79.18)."""
    end = session.ended_at or session.last_event_at or session.started_at
    return _session_view(session, end, "Last session", "Ended",
                         f"{long_date(session.started_at)} · "
                         f"{session.started_at:%H:%M}–{end:%H:%M}, game closed",
                         session.seconds_by_category, pause=pause)


def _session_view(session: Session, now: datetime, title: str, badge: str, when: str,
                  by_bucket: Mapping, live_seconds: float | None = None, pause: bool = True,
                  live_paused: float | None = None) -> SessionView:
    s = summarize(session, now, pause, live_paused)
    slices = time_slices(by_bucket)
    return SessionView(title, badge, when, _tiles(session, s, slices, live_seconds, pause),
                       slices,
                       details=session_details(session, slices, s.median_map_seconds,
                                               live_seconds, pause))


def _signed(seconds: float) -> str:
    sign = "+" if seconds > 0 else "−" if seconds < 0 else "±"
    return f"{sign}{format_duration(abs(seconds))}"


def _deaths_text(n: int) -> str:
    return f"{n} death{'s' if n != 1 else ''}" if n else ""


def session_details(session: Session, slices, median: float | None,
                    live_seconds: float | None = None, pause: bool = True) -> SessionDetails:
    """The Session page's charts and lists: map times with deaths and the median, the maps
    per hour after each finished map, the latest maps against the median, where the deaths
    were, the bosses and league content by kind, and the league played."""
    maps = [r for r in session.runs if r.run_type == "map"]
    running = bool(maps) and maps[-1].is_open and live_seconds is not None
    seconds = [r.shown_seconds(pause) for r in maps]
    if running:
        seconds[-1] = live_seconds
    finished = [r for r in maps if not r.is_open]
    times = [r.shown_seconds(pause) for r in finished]

    rate = []
    for i, r in enumerate(finished):
        end = r.ended_at or r.last_seen
        hours = (end - session.started_at).total_seconds() / 3600 if end else 0
        if end and pause:   # the time away between visits left out (v0.79.18)
            hours -= session_paused_seconds(session, until=end) / 3600
        if hours > 0:
            rate.append(round((i + 1) / hours, 2))

    latest = []
    for r, secs in list(zip(maps, seconds))[::-1][:LATEST_ROWS]:
        now = running and r is maps[-1]
        delta = secs - median if median and not now and not r.is_open else None
        latest.append(MapRow(
            r.area_name or r.area_id, "running" if now else _deaths_text(r.deaths),
            format_duration(secs), "–" if delta is None else _signed(delta),
            0 if delta is None or abs(delta) < 1 else (1 if delta > 0 else -1),
            bad_status=not now and r.deaths > 0))

    runs = {r.run_id: r for r in session.runs}
    number = {r.run_id: i + 1 for i, r in enumerate(maps)}
    deaths = []
    for d in reversed(session.deaths):
        run = runs.get(d.run_id)
        if run is None:
            deaths.append(ListRow("Outside a map", f"{d.time:%H:%M}"))
        elif run.run_id in number:
            deaths.append(ListRow(run.area_name or run.area_id, f"map {number[run.run_id]}"))
        else:
            deaths.append(ListRow(run.area_name or run.area_id, type_label(run.run_type)))

    by_kind: dict[str, list[float]] = {}
    for r in session.runs:
        if r.run_type != "map":
            by_kind.setdefault(r.run_type, []).append(r.shown_seconds(pause))
    kinds = sorted(by_kind.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    others = tuple(ListRow(type_label(kind) + (f" ×{len(v)}" if len(v) > 1 else ""),
                           format_duration(sum(v))) for kind, v in kinds)
    if len(others) > OTHER_ROWS:   # the rest in one line
        rest = kinds[OTHER_ROWS - 1:]
        others = others[:OTHER_ROWS - 1] + (ListRow(
            f"{len(rest)} more kinds", format_duration(sum(sum(v) for _, v in rest))),)

    leagues = Counter(r.league for r in session.runs if r.league)
    return SessionDetails(
        tuple(seconds), tuple(r.deaths for r in maps), running, median,
        min(times) if times else None, max(times) if times else None, tuple(rate),
        sum(t.seconds for t in slices if t.playing), sum(t.seconds for t in slices),
        tuple(latest), tuple(deaths[:DEATH_ROWS]), max(0, len(deaths) - DEATH_ROWS), others,
        leagues.most_common(1)[0][0] if leagues else "")


def _tiles(session: Session, s, slices, live_seconds, pause: bool = True
           ) -> tuple[Tile, ...]:
    maps = [r for r in session.runs if r.run_type == "map"]
    finished = [r.shown_seconds(pause) for r in maps if not r.is_open]
    total = sum(t.seconds for t in slices) or 1
    playing = sum(t.seconds for t in slices if t.playing)
    in_maps = sum(t.seconds for t in slices if t.key == "maps")
    others = {t: n for t, n in s.runs_by_type.items() if t != "map"}

    last_map = ""
    if maps:
        last = maps[-1]
        name = last.area_name or last.area_id
        if last.is_open and live_seconds is not None:
            last_map = f"now: {name} · {format_duration(live_seconds)}"
        else:
            last_map = f"last: {name} · {format_duration(last.shown_seconds(pause))}"
    spread = (f"fastest {format_duration(min(finished))} · slowest {format_duration(max(finished))}"
              if len(finished) >= 2 else "finished maps only" if finished else "")
    return (
        Tile("Duration", format_duration(s.duration_seconds),
             f"{format_duration(playing)} playing" if playing else "", "clock"),
        Tile("Maps", str(s.maps), last_map, "map"),
        Tile("Maps per hour", f"{s.maps_per_hour:.1f}" if s.maps else "–",
             f"{int(100 * in_maps / total + 0.5)}% of the time in maps" if in_maps else "", "pace"),
        Tile("Median map", format_duration(s.median_map_seconds) if s.median_map_seconds else "–",
             spread, "hourglass"),
        Tile("Deaths", str(s.deaths),
             (f"{s.deaths / s.maps:.2f} per map" if s.deaths else
              f"none in {s.maps} map{'s' if s.maps != 1 else ''}") if s.maps else "",
             "skull", alert=s.deaths > 0),
        Tile("Bosses & league", str(sum(others.values())),
             ", ".join(f"{n} {type_label(t)}"
                       for t, n in sorted(others.items(), key=lambda x: (-x[1], x[0]))), "crown"),
    )


def time_slices(by_bucket: Mapping) -> tuple[TimeSlice, ...]:
    total = sum(by_bucket.values())
    out = []
    for key, label, parts, playing in TIME_GROUPS:
        seconds = sum(by_bucket.get(p, 0) for p in parts)
        if seconds < 1:
            continue
        shown = [p for p in parts if by_bucket.get(p, 0) >= 1]
        # a split only when it adds something (two parts or more, each with its time); a
        # group with one part present is named after it ("League areas", not "League
        # areas & bosses"; v0.33.1)
        split = tuple((_PART_LABELS[p], format_duration(by_bucket[p])) for p in shown)             if len(shown) > 1 else ()
        detail = " · ".join(f"{name} {time}" for name, time in split)
        if len(shown) == 1 and len(parts) > 1:
            label = _PART_LABELS[shown[0]]
        out.append(TimeSlice(key, label, seconds, format_duration(seconds),
                             int(100 * seconds / total + 0.5), detail, playing, split))
    return tuple(out)


def last_session_line(row: Mapping | None) -> str:
    """Empty state: 'Last session: Sunday 25 October 2026 · 8 maps · 2:40:45'
    (row from Store.latest_session)."""
    if row is None:
        return ""
    start = datetime.fromisoformat(row["started_at"])
    end_text = row["ended_at"] or row["last_event_at"]
    duration = (datetime.fromisoformat(end_text) - start).total_seconds() if end_text else 0
    maps = row["maps"]
    return (f"Last session: {long_date(start)} · {maps} map{'s' if maps != 1 else ''} · "
            f"{format_duration(duration)}")


class Role:
    """A run's place in a setup → +1 level pair (CLAUDE.md 4b "Setup runs") on the Runs page."""
    PLAIN = ""
    SETUP = "setup"            # a run that a +1 level run followed
    UNDER = "under"            # a follow-up shown directly under its setup
    FOLLOW_UP = "follow_up"    # a follow-up whose setup isn't shown (not loaded)


def arrange_runs(rows: list[Mapping], pause: bool = True
                 ) -> list[tuple[Mapping, str, float | None]]:
    """Rows newest first, each follow-up moved directly under its setup.

    Returns (row, Role, pair seconds); pair seconds (setup + follow-up) only for UNDER rows.
    Rows are Store.recent_runs rows (with follows_run_id and follow_up_id).
    """
    by_id = {r["id"]: r for r in rows}
    out = []

    def emit(row, role, pair=None):
        out.append((row, role, pair))
        follow_up = by_id.get(row["follow_up_id"])
        if follow_up is not None:
            emit(follow_up, Role.UNDER,
                 stored_run_seconds(row, pause) + stored_run_seconds(follow_up, pause))

    for row in rows:
        if row["follows_run_id"] in by_id:
            continue   # shown under its setup
        emit(row, Role.SETUP if row["follow_up_id"] else
             Role.FOLLOW_UP if row["follows_run_id"] else Role.PLAIN)
    return out


def stored_run_seconds(run: Mapping, pause: bool = True) -> float:
    """A stored run's time as shown (a row with started_at, ended_at, seconds and
    sub_area_seconds): the time inside it; with the map timer not paused away from it
    (v0.79.18), its whole span from the first entry to when the player last left it."""
    inside = run["seconds"] + run["sub_area_seconds"]
    if pause or not run["ended_at"]:
        return inside
    return inside + paused_seconds(datetime.fromisoformat(run["started_at"]),
                                   datetime.fromisoformat(run["ended_at"]), inside)


def run_row(run: Mapping, role: str = Role.PLAIN, pair_seconds: float | None = None,
            pause: bool = True) -> tuple[str, ...]:
    """One stored run (a row from Store.recent_runs) as table cells."""
    started = datetime.fromisoformat(run["started_at"])
    time = format_duration(stored_run_seconds(run, pause)) + (
        " (ongoing)" if run["end_reason"] is None else "")
    name = run["area_name"] or run["area_id"]
    if role == Role.SETUP:
        name = f"{name} · setup"
    elif role == Role.UNDER:
        name = f"    ↳ {FOLLOW_UP_LABEL}"
        time += f" (pair {format_duration(pair_seconds or 0)})"
    elif role == Role.FOLLOW_UP:
        name = f"{name} · {FOLLOW_UP_LABEL}"
    return (f"{started:%Y-%m-%d %H:%M}", name, type_label(run["run_type"]),
            run["league"] or "–", str(run["area_level"]), time, str(run["deaths"]),
            sub_area_text(run))


def sub_area_kinds(run: Mapping) -> str:
    """The league areas' kinds alone: 'Abyss', 'Abyss ×2, Breach domain'; '' without."""
    if not run["sub_area_count"]:
        return ""
    counts = Counter((run["sub_area_types"] or "").split(","))
    return ", ".join(type_label(t) + (f" ×{n}" if n > 1 else "")
                     for t, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])) if t)


def sub_area_text(run: Mapping) -> str:
    """League areas entered from the run: 'Abyss · 3:20', 'Abyss ×2, Breach domain · 9:05'."""
    if not run["sub_area_count"]:
        return "–"
    counts = Counter((run["sub_area_types"] or "").split(","))
    kinds = ", ".join(type_label(t) + (f" ×{n}" if n > 1 else "")
                      for t, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])) if t)
    return f"{kinds} · {format_duration(run['sub_area_seconds'])}"
