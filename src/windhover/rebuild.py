"""Rebuild runs from Client.txt (the Runs page's menu, v0.49.0; docs/tracking.md 4b "Rebuild
from Client.txt").

Insurance for runs live tracking missed: the app only follows the log while it runs, and its
startup replay never stores what finished before it started (4b "Live parsing"). Only ever
started by the user, for a time range they pick; nothing is written until they press Apply.
Pure Python, no Qt; read-only toward the game, like all log handling (nothing here sends
input, and the log never causes any).

1. `measure`: where the range lies in Client.txt (a binary search on the lines' timestamps:
   a few small reads) and how large it is, shown before anything is read.
2. `replay_range` (worker thread, progress, cancel): reads only that part, from the game start
   before it (so the tracker knows the session, as live tracking did) to the end of the
   session still open at its end, through a fresh Tracker with the current rules: what live
   tracking would have stored, special areas, the Reliquary Vault and the league by date
   included. Chat and other players' names never leave the parser and tracker.
3. `make_plan`: compares the replayed runs that start in the range with the stored runs
   (matched like storage does: same instance, overlapping time): to add, to correct (only
   when they clearly differ, and only ever widened: an earlier start, more time, an end the
   app never saw, league areas, a setup link, deaths), already there, only stored (kept),
   running now (left to live tracking). Never: a deletion, a league or run type change (a
   hand edit can't be told from the app's own tag, so neither is ever touched), a run ended
   with End map (only live tracking knows that press), anything outside the range.
4. `Store.apply_rebuild` writes exactly the plan in one transaction, after `Store.backup`.
"""
import bisect
import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from .logparser import AreaClassifier, parse_line
from .tracker import Session, SessionEnded, SessionStarted, Tracker
from .tracker.models import Death, EndReason, LevelUpRecord, Run, TimeBucket
from .tracker.tracker import RESTART_GRACE, TimeSegment

PROGRESS_STEP = 1024 * 1024
"""Report progress and check for Cancel every this many bytes."""
LEAD_IN_MAX = 32 * 1024 * 1024
"""At most this much log before the range is read to find the game start of the session open
at the range's start (about 38 hours of play at the sample log's rate)."""
TOLERANCE = 60.0
"""Seconds: a stored run "clearly differs" only when the log shows more than this much more
time (or a start this much earlier). Below it, rounding and the live save interval (30 s)."""
WHOLE_LOG_START = datetime(2000, 1, 1)
"""The 'all' range starts here: before any Client.txt line (the game came out in 2024)."""
_LOOKAHEAD = 256 * 1024
_TIME = re.compile(rb"^(\d{4})/(\d\d)/(\d\d) (\d\d):(\d\d):(\d\d) ")
_OPENING = b"LOG FILE OPENING"


class RebuildCancelled(Exception):
    pass


class LogChanged(Exception):
    """Client.txt was replaced or cut while it was read: nothing is shown or written."""


# ---- the range ----

@dataclass(frozen=True, slots=True)
class Range:
    start: datetime   # local time (as in Client.txt), included
    end: datetime     # excluded
    label: str

    def contains(self, t: datetime) -> bool:
        return self.start <= t < self.end


def day_range(kind: str, today: date, first: date | None = None,
              last: date | None = None) -> Range:
    """'today', 'week' (the last 7 days, today included), 'dates' (first to last, both
    included) or 'all' (the whole Client.txt: Settings → History → Import history, 1.0.1.38).
    Whole local days."""
    def midnight(d: date) -> datetime:
        return datetime(d.year, d.month, d.day)
    if kind == "all":
        return Range(WHOLE_LOG_START, midnight(today + timedelta(days=1)), "The whole Client.txt")
    if kind == "today":
        return Range(midnight(today), midnight(today + timedelta(days=1)), "Today")
    if kind == "week":
        return Range(midnight(today - timedelta(days=6)), midnight(today + timedelta(days=1)),
                     "The last 7 days")
    first = first or today
    last = max(last or first, first)
    label = (f"{first:%d %b %Y}" if first == last else f"{first:%d %b %Y} to {last:%d %b %Y}")
    return Range(midnight(first), midnight(last + timedelta(days=1)), label)


# ---- 1. where the range lies in the file ----

@dataclass(frozen=True, slots=True)
class LogSpan:
    size: int                    # the file's size when measured: nothing past it is read
    start: int                   # offset of the range's first line
    end: int                     # offset just past its last line
    first_time: datetime | None  # the log's first and last line times
    last_time: datetime | None
    file_id: tuple[int, int] = (0, 0)

    @property
    def bytes(self) -> int:
        return max(0, self.end - self.start)

    def cut_before(self, rng: Range) -> bool:
        """The log begins inside or after the range (replaced or cut): the start of the
        range can't be read again."""
        return self.first_time is not None and self.first_time > rng.start


def measure(path: Path | str, rng: Range) -> LogSpan:
    """The range's place in the file: about 2 x 30 small reads, quick on any size."""
    path = Path(path)
    st = path.stat()
    size = st.st_size
    with open(path, "rb") as fh:
        first = _dated_line_from(fh, 0, size)
        last = _last_time(fh, size)
        start = _first_at_or_after(fh, size, rng.start)
        end = _first_at_or_after(fh, size, rng.end)
    return LogSpan(size, start, max(start, end), first[1] if first else None, last,
                   (st.st_dev, st.st_ino))


def _line_time(raw: bytes) -> datetime | None:
    m = _TIME.match(raw)
    if m is None:
        return None
    try:
        return datetime(*(int(g) for g in m.groups()))
    except ValueError:
        return None


def _dated_line_from(fh, pos: int, size: int) -> tuple[int, datetime] | None:
    """The first line with a time that starts at or after pos: (offset, time)."""
    if pos > 0:
        fh.seek(pos - 1)
        if fh.read(1) != b"\n":
            fh.readline()          # the rest of the line pos falls in
    else:
        fh.seek(0)
    offset = fh.tell()
    scanned = 0
    while offset < size and scanned < _LOOKAHEAD:
        raw = fh.readline()
        if not raw:
            break
        t = _line_time(raw)
        if t is not None:
            return offset, t
        offset += len(raw)
        scanned += len(raw)
    return None


def _first_at_or_after(fh, size: int, t: datetime) -> int:
    """Offset of the first line timed at or after t (size if none): a binary search, the
    log being in time order (a clock change only moves the cut by a few lines)."""
    lo, hi = 0, size
    while lo < hi:
        mid = (lo + hi) // 2
        found = _dated_line_from(fh, mid, size)
        if found is None or found[1] >= t:
            hi = mid
        else:
            lo = mid + 1
    found = _dated_line_from(fh, lo, size)
    return found[0] if found is not None else size


def _last_time(fh, size: int) -> datetime | None:
    back = min(size, 64 * 1024)
    fh.seek(size - back)
    lines = fh.read(back).split(b"\n")
    for raw in reversed(lines[1:] if size > back else lines):
        if (t := _line_time(raw)) is not None:
            return t
    return None


def _time_before(fh, pos: int) -> datetime | None:
    """The time of the last dated line that starts before pos."""
    back = min(pos, 64 * 1024)
    fh.seek(pos - back)
    lines = fh.read(back).split(b"\n")
    for raw in reversed(lines[1:] if pos > back else lines):
        if (t := _line_time(raw)) is not None:
            return t
    return None


def _opening_before(fh, pos: int, floor: int) -> tuple[int, datetime] | None:
    """The last game start line (LOG FILE OPENING) that starts before pos, not before floor."""
    step = 1024 * 1024
    hi = pos
    while hi > floor:
        lo = max(floor, hi - step)
        fh.seek(lo)
        data = fh.read(hi - lo + 64)    # a line that starts before hi ends within 64 bytes
        at = len(data)
        while (at := data.rfind(_OPENING, 0, at)) >= 0:
            nl = data.rfind(b"\n", 0, at)
            if nl < 0 and lo > floor:
                continue                # its start lies in the next (lower) chunk
            line_start = lo + nl + 1
            if line_start < pos:
                end = data.find(b"\n", at)
                t = _line_time(data[nl + 1:end if end >= 0 else len(data)])
                if t is not None:
                    return line_start, t
        hi = lo
    return None


def lead_in(fh, start: int, size: int) -> int:
    """Where to start reading for a range starting at offset `start`: the game start of the
    session open there (going further back over a quick restart, which continues the same
    session, RESTART_GRACE), at most LEAD_IN_MAX before it."""
    floor = max(0, start - LEAD_IN_MAX)
    pos = start
    while True:
        found = _opening_before(fh, pos, floor)
        if found is None:
            if floor == 0:
                return 0
            line = _dated_line_from(fh, floor, size)
            return line[0] if line is not None else start
        offset, t = found
        before = _time_before(fh, offset) if offset > 0 else None
        if before is None or t - before > RESTART_GRACE:
            return offset
        pos = offset          # a quick restart: its session began earlier


# ---- 2. the replay ----

@dataclass(slots=True)
class Replay:
    sessions: list[Session]          # every session the read saw, oldest first
    segments: list[TimeSegment]      # session time, start to end, in order
    read_from: int
    read_to: int
    reached_end: bool                # read up to the size measured (the game may be running)
    span: LogSpan
    rng: Range
    seconds: float = 0.0             # how long the read took


def replay_range(path: Path | str, span: LogSpan, rng: Range, classifier: AreaClassifier,
                 own_characters: Iterable[str], idle_timeout: timedelta, *,
                 league_at: Callable[[datetime], str | None] | None = None,
                 now: datetime | None = None,
                 progress: Callable[[float], None] | None = None,
                 cancelled: Callable[[], bool] | None = None,
                 step: int = PROGRESS_STEP,
                 clock: Callable[[], float] | None = None) -> Replay:
    """Read the range (see the module text) as live tracking would have seen it.

    Raises RebuildCancelled when `cancelled()` turns true, LogChanged when the file was
    replaced or cut meanwhile (its id changed or it is smaller than measured)."""
    import time
    clock = clock or time.perf_counter
    began = clock()
    path = Path(path)
    _check_same(path, span)
    tracker = Tracker(classifier, own_characters, idle_timeout)   # records time segments
    sessions: dict[int, Session] = {}   # by id(): a reopened session ends twice
    if cancelled is not None and cancelled():
        raise RebuildCancelled()
    with open(path, "rb") as fh:
        read_from = lead_in(fh, span.start, span.size)
        fh.seek(read_from)
        pos, next_check = read_from, read_from + step
        total = max(1, span.end - read_from)
        open_at_end: Session | None | bool = False   # False: the range's end not reached yet
        for raw in fh:
            if pos >= span.size:
                break
            line_start = pos
            pos += len(raw)
            if not raw.endswith(b"\n"):
                break          # the game is still writing this line
            if line_start >= span.end:
                if open_at_end is False:
                    open_at_end = tracker.session   # read on until this session ends
                if open_at_end is None or tracker.session is not open_at_end:
                    break
            event = parse_line(raw.decode("utf-8", errors="replace"))
            if event is not None:
                for u in tracker.handle(event):
                    if isinstance(u, (SessionStarted, SessionEnded)):
                        sessions[id(u.session)] = u.session
            if pos >= next_check:
                next_check = pos + step
                if cancelled is not None and cancelled():
                    raise RebuildCancelled()
                if progress is not None:
                    progress(min(0.99, (pos - read_from) / total))
    _check_same(path, span)
    reached_end = pos >= span.size
    if reached_end and tracker.session is not None and now is not None:
        tracker.tick(now)     # the idle timeout, as live tracking's clock would have fired it
        tracker.count_until(now)
    if tracker.session is not None:
        sessions[id(tracker.session)] = tracker.session
    if league_at is not None:
        for session in sessions.values():
            for run in session.runs:
                run.league = league_at(run.started_at)
    if progress is not None:
        progress(1.0)
    ordered = sorted(sessions.values(), key=lambda s: s.started_at)
    segments = tracker.time_segments
    return Replay(ordered, segments, read_from, min(pos, span.size), reached_end, span, rng,
                  clock() - began)


def _check_same(path: Path, span: LogSpan) -> None:
    try:
        st = path.stat()
    except OSError as exc:
        raise LogChanged(f"Client.txt can't be read: {exc}") from exc
    if span.file_id != (0, 0) and (st.st_dev, st.st_ino) != span.file_id:
        raise LogChanged("Client.txt was replaced since it was measured.")
    if st.st_size < span.size:
        raise LogChanged("Client.txt was cut since it was measured.")


# ---- 3. the plan ----

@dataclass(slots=True)
class StoredRun:
    id: int
    session_id: int
    area_id: str
    seed: int
    run_type: str
    area_level: int
    area_name: str | None
    started_at: datetime
    ended_at: datetime | None
    end_reason: str | None
    seconds: float
    follows_run_id: int | None
    league: str | None
    sub_areas: dict = field(default_factory=dict)    # (area_id, seed) -> seconds
    sub_types: list = field(default_factory=list)    # their run types (the preview's text)

    @property
    def key(self):
        return (self.area_id, self.seed)


@dataclass(slots=True)
class StoredSession:
    id: int
    started_at: datetime
    ended_at: datetime | None
    last_event_at: datetime | None
    end_reason: str | None
    partial_start: bool
    counted: float          # its stored time, all buckets (covers start to start + counted)

    @property
    def counted_until(self) -> datetime:
        return self.started_at + timedelta(seconds=self.counted)

    def end(self, tracked: bool, now: datetime) -> datetime:
        end = self.ended_at or self.last_event_at or self.started_at
        return max(end, now) if tracked and self.ended_at is None else end


@dataclass(frozen=True, slots=True)
class Stored:
    """What the database holds around the range (Store.rebuild_view)."""
    sessions: list[StoredSession]
    runs: list[StoredRun]
    deaths: frozenset          # (time, character) of stored deaths around the range


@dataclass(slots=True)
class SessionChange:
    """A new session (stored_id None) or a stored one widened to hold runs found."""
    stored_id: int | None
    started_at: datetime
    partial_start: bool
    ended_at: datetime | None
    end_reason: str | None
    last_event_at: datetime | None
    seconds: Counter              # new session: its time; stored: time added to its own
    tracked: bool = False         # the session live tracking holds (mirrored into it on Apply)
    old_start: datetime | None = None
    deaths: list = field(default_factory=list)       # Death (replay run ids)
    level_ups: list = field(default_factory=list)    # LevelUpRecord

    def key(self) -> tuple:
        return (self.stored_id, self.started_at, self.ended_at,
                round(sum(self.seconds.values())))


@dataclass(slots=True)
class RunChange:
    run: Run                          # the replayed run (closed: an end never seen is unknown)
    stored: StoredRun | None = None   # the stored run it matches
    fixes: tuple = ()                 # what Apply corrects ("time", "end", ...)
    notes: tuple = ()                 # differences kept as they are ("league", "run type", ...)
    session: "SessionChange | int | None" = None   # where an added run goes
    deaths: list = field(default_factory=list)       # Death and LevelUpRecord to add
    level_ups: list = field(default_factory=list)

    def key(self) -> tuple:
        r = self.run
        return (r.area_id, r.seed, r.started_at, self.stored.id if self.stored else None,
                self.fixes)


FIX_LABELS = {"time": "more time", "start": "earlier start", "end": "end found",
              "league areas": "league areas", "name": "name", "setup link": "setup link",
              "deaths": "deaths"}


@dataclass(slots=True)
class Plan:
    rng: Range
    add: list[RunChange]
    correct: list[RunChange]
    same: list[RunChange]
    kept: list[StoredRun]            # stored runs in the range the log doesn't show: kept
    running: list[Run]               # the run in progress: left to live tracking
    sessions: list[SessionChange]
    notes: list[str]
    links: list[tuple[int, int]] = field(default_factory=list)
    """(replay run id of a follow-up, replay run id of its setup): links to store where the
    stored follow-up has none."""

    @property
    def changes(self) -> int:
        return len(self.add) + len(self.correct)

    def signature(self) -> tuple:
        """What Apply would write: Apply re-plans against the database as it is then and
        writes only if this is unchanged (else the new preview is shown)."""
        return (tuple(c.key() for c in self.add), tuple(c.key() for c in self.correct),
                tuple(s.key() for s in self.sessions))


def view_bounds(replay: Replay) -> tuple[datetime, datetime]:
    """The time around the range whose stored sessions and runs the plan compares with:
    the range and every replayed session that reaches into it."""
    rng = replay.rng
    lo, hi = rng.start, rng.end
    for s in replay.sessions:
        end = s.ended_at or s.last_event_at or s.started_at
        if end >= rng.start and s.started_at < rng.end:
            lo, hi = min(lo, s.started_at), max(hi, end)
    return lo, hi


def plan_against(store, replay: Replay, *, now: datetime, tracked: Iterable[int] = ()) -> Plan:
    """make_plan against what `store` holds now (Store.rebuild_view). A session still open
    at the log's end goes on up to now, so the view does too: the session live tracking
    started after the range ended (the start's catch-up, whose range ends at the app's
    start) is compared with as well."""
    lo, hi = view_bounds(replay)
    if replay.reached_end and any(s.ended_at is None for s in replay.sessions):
        hi = max(hi, now)
    return make_plan(replay, store.rebuild_view(lo, hi), now=now, tracked=tracked)


def make_plan(replay: Replay, stored: Stored, *, now: datetime,
              tracked: Iterable[int] = ()) -> Plan:
    """Compare the replay with what is stored. `tracked`: stored ids of the sessions live
    tracking holds (the current one and the last, which a quick restart may reopen)."""
    rng = replay.rng
    tracked = set(tracked)
    plan = Plan(rng, [], [], [], [], [], [], [])
    span = replay.span
    if span.size == 0 or span.first_time is None:
        plan.notes.append("Client.txt is empty.")
    if span.last_time is not None and span.last_time < rng.start:
        plan.notes.append("Client.txt has nothing in this range.")

    by_key: dict[tuple, list[StoredRun]] = {}
    for s in stored.runs:
        by_key.setdefault(s.key, []).append(s)
    used: set[int] = set()
    ids: dict[int, int] = {}            # replay run id -> stored id (matched runs)
    added_ids: set[int] = set()         # replay run ids of runs to add
    targets: dict[tuple, tuple] = {}    # (stored session id, id(R)) -> (sid, R, changes)
    seg_starts = [s[0] for s in replay.segments]

    sessions = sorted(stored.sessions, key=lambda s: s.started_at)
    for R in replay.sessions:
        r_end = R.ended_at or R.last_event_at or R.started_at
        if r_end < rng.start or R.started_at >= rng.end:
            continue
        open_now = R.ended_at is None and replay.reached_end
        # a session still open at the log's end goes on up to now as far as the log knows
        # (the app may have started after its last line)
        reach = max(r_end, now) if open_now else r_end
        near = [s for s in sessions
                if s.started_at <= reach and s.end(s.id in tracked, now) >= R.started_at]
        live_now = open_now and (any(s.id in tracked for s in near)
                                 or (R.last_event_at or R.started_at) >= now - RESTART_GRACE)
        changes: list[RunChange] = []
        for run in sorted(R.runs, key=lambda r: r.started_at):
            if not rng.contains(run.started_at):
                continue
            if run.is_open:
                if live_now:
                    plan.running.append(run)
                    continue
                run = replace(run, ended_at=run.last_seen or R.last_event_at or run.started_at,
                              end_reason=EndReason.UNKNOWN)
            change = _compare(run, by_key.get(run.key, []), used, stored.deaths, R, tracked)
            if change.stored is not None:
                used.add(change.stored.id)
                ids[run.run_id] = change.stored.id
                (plan.correct if change.fixes else plan.same).append(change)
                if change.fixes:
                    _target(targets, change.stored.session_id, R).append(change)
            else:
                plan.add.append(change)
                added_ids.add(run.run_id)
            changes.append(change)
        added = [c for c in changes if c.stored is None]
        if added:
            _place(added, R, near, tracked, now, rng, replay, seg_starts, plan, targets)
            _session_league(added, stored)
        for change in changes:
            if change.stored is None and isinstance(change.session, int):
                _target(targets, change.session, R).append(change)
    # a run the app stored without its setup link (it started after its setup ended)
    for change in list(plan.same):
        setup = change.run.follows_run_id
        if (setup is not None and (setup in ids or setup in added_ids)
                and change.stored.follows_run_id is None and not change.notes[-1:] in (
                    ["End map"], ["tracked live"])):
            plan.same.remove(change)
            change.fixes = ("setup link",)
            plan.correct.append(change)
    plan.correct.sort(key=lambda c: c.run.started_at)
    # widen stored sessions to hold what was added or corrected
    for sid, R, changes in targets.values():
        s = next(x for x in sessions if x.id == sid)
        widened = _widen(s, R, changes, sessions, tracked, now, rng, replay, seg_starts)
        if widened is not None:
            plan.sessions.append(widened)
    # setup links where the follow-up's stored link is empty (the run in progress: only
    # in the tracker, whose next save stores it)
    for change in plan.add + plan.correct:
        setup = change.run.follows_run_id
        if setup is not None and (setup in ids or setup in added_ids):
            if change.stored is None or change.stored.follows_run_id is None:
                plan.links.append((change.run.run_id, setup))
    plan.links += [(run.run_id, run.follows_run_id) for run in plan.running
                   if run.follows_run_id in ids or run.follows_run_id in added_ids]
    plan.kept = sorted((s for s in stored.runs if rng.contains(s.started_at) and s.id not in used
                        and not any(s.key == r.key for r in plan.running)),
                       key=lambda s: s.started_at)
    lost = [s for s in plan.kept if span.first_time is not None and s.started_at < span.first_time]
    if lost:   # the log was replaced (deleted, a new install) or cut after they were stored
        plan.notes.append(
            f"Client.txt begins on {span.first_time:%d %b %Y %H:%M}: it was replaced or cut "
            f"since. The {_n(len(lost), 'run')} stored before that can't be read again and "
            f"{'stay' if len(lost) > 1 else 'stays'} as {'they are' if len(lost) > 1 else 'it is'}.")
    return plan


def _target(targets: dict, sid: int, R: Session) -> list:
    return targets.setdefault((sid, id(R)), (sid, R, []))[2]


def _compare(run: Run, candidates: list[StoredRun], used: set[int], stored_deaths,
             R: Session, tracked: set) -> RunChange:
    far = datetime.max
    end = run.ended_at or run.last_seen or far
    matches = [s for s in candidates if s.id not in used
               and s.started_at <= end and (s.ended_at or far) >= run.started_at]
    deaths = [d for d in R.deaths if d.run_id == run.run_id]
    level_ups = [lv for lv in R.level_ups if lv.run_id == run.run_id]
    if not matches:
        return RunChange(run, deaths=deaths, level_ups=level_ups)
    s = min(matches, key=lambda s: abs((s.started_at - run.started_at).total_seconds()))
    notes = []
    if s.league != run.league:
        notes.append("league")
    if s.run_type != run.run_type:
        notes.append("run type")
    if s.end_reason == str(EndReason.MANUAL):
        return RunChange(run, s, (), tuple(notes + ["End map"]))
    if s.end_reason is None and s.session_id in tracked:   # live tracking holds it open
        return RunChange(run, s, (), tuple(notes + ["tracked live"]))
    fixes = []
    if (s.end_reason in (None, str(EndReason.UNKNOWN))
            and run.end_reason not in (None, EndReason.UNKNOWN)):
        fixes.append("end")
    if run.seconds > s.seconds + TOLERANCE:
        fixes.append("time")
    if (s.started_at - run.started_at).total_seconds() > TOLERANCE:
        fixes.append("start")
    if any(key not in s.sub_areas or sub.seconds > s.sub_areas[key] + TOLERANCE
           for key, sub in run.sub_areas.items()):
        fixes.append("league areas")
    if s.area_name is None and run.area_name:
        fixes.append("name")
    new_deaths = [d for d in deaths if (d.time, d.name) not in stored_deaths]
    if new_deaths:
        fixes.append("deaths")
    return RunChange(run, s, tuple(fixes), tuple(notes),
                     deaths=new_deaths if fixes else [],
                     level_ups=level_ups if fixes else [])


def _clipped(replay: Replay, seg_starts: list, start: datetime, end: datetime) -> Counter:
    """Session time per bucket between start and end, from the replay's segments."""
    out: Counter = Counter()
    if end <= start:
        return out
    i = max(0, bisect.bisect_right(seg_starts, start) - 1)
    for a, b, bucket in replay.segments[i:]:
        if a >= end:
            break
        lo, hi = max(a, start), min(b, end)
        if hi > lo:
            out[bucket] += (hi - lo).total_seconds()
    return out


def _place(added: list[RunChange], R: Session, near: list[StoredSession], tracked: set,
           now: datetime, rng: Range, replay: Replay, seg_starts: list, plan: Plan,
           targets: dict) -> None:
    """Choose the session each run to add goes into: a stored session whose time holds its
    start; else the first one after it when that is the session tracked now (the game
    session goes on there: the app was started again later in it, v0.50.0, so the runs show
    under "This session"); else the stored session before it (one game session the app
    stored in parts); else the first one after it (the app started late); with none, a new
    session made from the replayed one (only the part inside the range)."""
    if near:
        for change in added:
            t = change.run.started_at
            inside = [s for s in near if s.started_at <= t <= s.end(s.id in tracked, now)]
            before = [s for s in near if s.started_at <= t]
            after = [s for s in near if s.started_at > t]
            if inside:
                target = inside[-1]
            elif after and after[0].id in tracked:
                target = after[0]
            else:
                target = before[-1] if before else near[0]
            change.session = target.id
        return
    r_end = R.ended_at or R.last_event_at or R.started_at
    start = max(R.started_at, rng.start)
    last_run = max((c.run.ended_at or c.run.started_at) for c in added)
    end = min(r_end, max(rng.end, last_run))
    first_run = min(c.run.started_at for c in added)
    start = min(start, first_run)
    whole_end = R.ended_at is not None and end >= r_end
    session = SessionChange(
        None, start, R.partial_start or start > R.started_at,
        R.ended_at if whole_end else end,
        str(R.end_reason) if whole_end and R.end_reason else str(EndReason.UNKNOWN),
        min(R.last_event_at or end, end), _clipped(replay, seg_starts, start, end),
        deaths=[d for d in R.deaths if start <= d.time <= end],
        level_ups=[lv for lv in R.level_ups if start <= lv.time <= end])
    plan.sessions.append(session)
    for change in added:
        change.session = session
        change.deaths, change.level_ups = [], []   # the session's own lists hold them


def _session_league(added: list[RunChange], stored: Stored) -> None:
    """A run added to a stored session takes the league its stored runs share: live
    tracking tagged them with the league chosen in Settings at the time, which the log
    doesn't show. With none stored, or leagues that differ, the league by date stays."""
    for change in added:
        if not isinstance(change.session, int):
            continue
        leagues = {s.league for s in stored.runs if s.session_id == change.session}
        if len(leagues) == 1:
            change.run = replace(change.run, league=leagues.pop())


def _widen(s: StoredSession, R: Session, changes: list[RunChange], sessions: list,
           tracked: set, now: datetime, rng: Range, replay: Replay,
           seg_starts: list) -> SessionChange | None:
    """A stored session that gets runs found in the log: widened to hold them (its start
    to the game's start, or its end to where the log shows the session went on), with the
    log's time for the part it didn't count. Never past the range, never over the stored
    session before or after it; the session tracked now only ever gets an earlier start."""
    first = min(c.run.started_at for c in changes)
    last = max(c.run.ended_at or c.run.started_at for c in changes)
    r_end = R.ended_at or R.last_event_at or R.started_at
    i = sessions.index(s)
    prev_end = sessions[i - 1].end(sessions[i - 1].id in tracked, now) if i > 0 else None
    next_start = sessions[i + 1].started_at if i + 1 < len(sessions) else None
    is_tracked = s.id in tracked
    start = s.started_at
    if first < s.started_at:
        start = max(R.started_at, rng.start, prev_end or datetime.min)
        start = min(start, first)
    covered = s.counted_until
    end = covered
    open_end = s.ended_at is None or s.end_reason in (None, str(EndReason.UNKNOWN))
    if last > covered + timedelta(seconds=1) and open_end and not (is_tracked and s.ended_at is None):
        end = min(r_end, next_start or datetime.max, max(rng.end, last))
    added = _clipped(replay, seg_starts, start, s.started_at)
    added += _clipped(replay, seg_starts, covered, end)
    if start >= s.started_at and end <= covered:
        return None
    if not added and start >= s.started_at:
        return None
    if end > covered:
        whole_end = R.ended_at is not None and end >= r_end
        ended_at = R.ended_at if whole_end else max(end, s.ended_at or end)
        reason = str(R.end_reason) if whole_end and R.end_reason else str(EndReason.UNKNOWN)
        last_event = max(s.last_event_at or end, min(R.last_event_at or end, end))
    else:
        ended_at, reason, last_event = s.ended_at, s.end_reason, s.last_event_at
    partial = s.partial_start and not (start == R.started_at and not R.partial_start)
    in_gap = (lambda t: start <= t < s.started_at or covered <= t <= end)
    change = SessionChange(
        s.id, start, partial, ended_at, reason, last_event, added, tracked=is_tracked,
        old_start=s.started_at,
        deaths=[d for d in R.deaths if in_gap(d.time)],
        level_ups=[lv for lv in R.level_ups if in_gap(lv.time)])
    return change


# ---- what the preview shows ----

def summary(plan: Plan, applied: bool = False) -> str:
    """'3 runs to add · 1 to correct · 12 already there' ('3 runs added · 1 corrected · …'
    once applied)."""
    parts = ([f"{_n(len(plan.add), 'run')} added", f"{len(plan.correct):,} corrected"]
             if applied else
             [f"{_n(len(plan.add), 'run')} to add", f"{len(plan.correct):,} to correct"])
    parts.append(f"{len(plan.same):,} already there")
    if plan.kept:
        parts.append(f"{len(plan.kept):,} only in your data (kept)")
    if plan.running:
        parts.append("1 running now (left to live tracking)" if len(plan.running) == 1
                     else f"{len(plan.running):,} running now")
    return " · ".join(parts)


def fix_text(change: RunChange) -> str:
    return ", ".join(FIX_LABELS.get(f, f) for f in change.fixes)


def _n(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def mb(n: int) -> str:
    return f"{n / (1024 * 1024):,.1f} MB" if n >= 100 * 1024 else f"{max(n, 0) / 1024:,.0f} KB"


def mirror(tracker: Tracker, session: Session, plan: Plan, stored_id: int) -> bool:
    """After Apply: what it wrote into a session live tracking holds (stored as
    `stored_id`) goes into the tracker's copy too, so the tracker's next save, which
    replaces the session's time and updates its runs, keeps it (Tracker.adopt_rebuilt).
    Returns whether anything was mirrored."""
    change = next((s for s in plan.sessions if s.stored_id == stored_id), None)
    added = [c for c in plan.add if c.session == stored_id]
    corrected = [c for c in plan.correct if c.stored.session_id == stored_id]
    if change is None and not added and not corrected:
        return False
    runs = {c.run.run_id: c.run for c in plan.add + plan.correct + plan.same}
    runs.update((run.run_id, run) for run in plan.running)
    links = [(runs[f], runs[s]) for f, s in plan.links if f in runs and s in runs]
    tracker.adopt_rebuilt(
        session, started_at=change.started_at if change else None,
        partial_start=change.partial_start if change else None,
        seconds=change.seconds if change else None,
        runs=[c.run for c in added], corrected=[c.run for c in corrected],
        deaths=[d for c in added + corrected for d in c.deaths] + (change.deaths if change else []),
        level_ups=[lv for c in added + corrected for lv in c.level_ups]
        + (change.level_ups if change else []),
        links=links)
    return True


def applied_message(added: int, corrected: int, backup: Path) -> str:
    """What Apply did and where the backup went (how to go back: restore_note)."""
    return (f"Added {_n(added, 'run')}, corrected {corrected:,}. The database was backed up "
            f"first to {backup.parent.name}\\{backup.name}.")


def restore_note(backup: Path | None, database: Path) -> str:
    """How to undo an Apply with its backup (the database runs in WAL mode, so its -wal and
    -shm files must go too, or SQLite would replay them onto the restored copy)."""
    name = backup.name if backup is not None else "the backup"
    return (f"To undo: quit the app (tray → Quit), copy {name} over {database.name} in "
            f"{database.parent.name}, delete {database.name}-wal and {database.name}-shm if "
            "they are there, and start the app again.")
