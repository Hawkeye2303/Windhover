"""Turn log events into map/league/boss runs and session time (rules: CLAUDE.md 4b).

Pure state machine: no I/O, no clock of its own. Feed it parsed events with
`handle()`, call `tick(now)` periodically so the idle timeout can fire while the
log is quiet, and `end_run(now)` for the "End map" button. Each method returns
the notifications it produced.
"""
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..logparser import events as ev
from ..logparser.areas import AreaCategory, AreaClassifier, AreaInfo
from .models import (
    Activity, Death, EndReason, InstanceKey, LevelUpRecord, Run, RunEnded, RunResumed,
    RunStarted, Session, SessionEnded, SessionStarted, SubArea, SubAreaEntered, TimeBucket,
    Update,
)

DEFAULT_IDLE_TIMEOUT = timedelta(minutes=10)
RESTART_GRACE = timedelta(minutes=15)
"""A restart this soon after the last log line (crash) or the clean close continues the
session, and the interrupted run resumes if its instance is re-entered within this time."""
LOADING_DISPLAY_CAP = timedelta(minutes=2)
"""While an area's loading line hasn't arrived yet, the live view counts the time as
loading for at most this long (the longest load in the samples: 109 s)."""

TimeSegment = tuple[datetime, datetime, TimeBucket]
"""Session time from start to end spent in one bucket (recorded during the startup replay)."""

# Runs a league area (or an unknown area, v0.71.0) may join when entered directly from their
# instance.
_JOINABLE = frozenset({AreaCategory.MAP, AreaCategory.LEAGUE})
# Areas that join the run they were entered from. Otherwise a league area is its own run and
# an unknown area is like a town (v0.71.1): no run, the open run pauses.
_JOINING = frozenset({AreaCategory.LEAGUE, AreaCategory.UNKNOWN})
# Areas a setup run and its follow-up may have in between (an unknown area not joined to a
# run is handled like a town, v0.71.1).
_HUBS = frozenset({AreaCategory.HIDEOUT, AreaCategory.TOWN, AreaCategory.UNKNOWN})
# End reasons after which a run can resume; the restart ones only within RESTART_GRACE.
_RESTARTS = frozenset({EndReason.GAME_RESTARTED, EndReason.GAME_CLOSED})
_RESUMABLE = _RESTARTS | {EndReason.IDLE}


@dataclass(slots=True)
class _Location:
    """Where the player currently is."""
    key: InstanceKey
    category: AreaCategory
    run: Run | None  # run owning this instance, if any (may be ended)
    name: str | None = None  # display name from the loading screen
    level: int | None = None  # the "Generating level N area" line's level (1.0.8.3)


@dataclass(slots=True)
class _Pending:
    """A visit to an area that is a town unless its boss fight is seen there (1.0.1.17: the
    Well of Souls' arena, Abyss_Pinnacle, entered from the atlas to reveal desecrations, to
    desecrate items, or to fight Kulemak). Kept until the player leaves it."""
    entered: ev.AreaEntered
    info: AreaInfo
    """The area's info (category town, with `fight` and `speaker`)."""
    previous: "_Location | None"
    """Where the player came from (a run it may join, as a league area entered from it)."""
    mark: tuple[Counter, datetime] | None
    """The session's counted time and up to when, at the entry (for Restart session's
    split); None when it can't be trusted (the session's time replaced since)."""
    town_seconds: float = 0.0
    """Session time counted as town during the visit: league time once it is a fight."""


class Tracker:
    def __init__(self, classifier: AreaClassifier, own_characters: Iterable[str],
                 idle_timeout: timedelta = DEFAULT_IDLE_TIMEOUT, *, record_segments: bool = True):
        """record_segments=False for a full-history replay: the time segments are only
        needed by the live startup replay (forget_history) and would grow without bound."""
        self.classifier = classifier
        self._link_through = classifier.setup_link_types()   # e.g. the Reliquary Vault
        self.own_characters = {name.casefold() for name in own_characters}
        self.idle_timeout = idle_timeout
        self.league: str | None = None
        """League new runs are tagged with (the app sets it from Settings)."""
        self.pause_in_hubs = True
        """Settings → Tracking "Pause the map timer while in your hideout or a town"
        (v0.79.18): off, the live timer keeps running while away from the run between
        visits. Only what is shown changes; the run's own seconds are always its time
        inside."""

        self.session: Session | None = None
        self.last_session: Session | None = None
        self.current_run: Run | None = None

        self.areas_entered = 0
        """Areas entered since the start (the same one again counts too): the Runeshape
        prices close when it moves (1.0.15.41)."""

        self._location: _Location | None = None
        # Session time is counted up to _time_since (None = no open session). While an
        # area's loading line is awaited (_loading_from = when the area was entered),
        # counting waits so the load can be put in its own bucket.
        self._time_since: datetime | None = None
        self._loading_from: datetime | None = None
        self._segments: list[TimeSegment] | None = [] if record_segments else None
        # (recorded until forget_history)
        self._run_since: datetime | None = None   # time accounting for the run, None = not counting
        self._focused = True   # unknown when starting mid-session: assume active
        self._overlay_focused = False   # our price window has focus (the game logs "Lost focus")
        self._afk = False
        self._idle_since: datetime | None = None
        self._resumable: Run | None = None         # last run ended by idle timeout or crash
        self._resumable_until: datetime | None = None  # None = until another run starts
        self._last_time: datetime | None = None
        self._next_run_id = 1
        self._only_hubs_since_run = False   # only hideout/town entered since the last run's areas
        self._run_mark: tuple[Run, Counter, datetime] | None = None
        """When the current run started: (run, the session's counted time then, counted up
        to when). Restart session (v0.78.0) splits the session's time there, so a map in
        progress moves into the new session whole. None when it can't be trusted (the
        session's time was replaced since: the app's start, a rebuild)."""
        self._pending: _Pending | None = None
        """The visit in progress to an area that becomes a run only with its fight."""
        self._out: list[Update] = []

    # ---- public API ----

    def handle(self, event: ev.LogEvent) -> list[Update]:
        t = event.time
        self._check_idle_timeout(t)

        if isinstance(event, ev.GameStarted):
            if self.session is not None:
                last = self._last_time or t
                if t - last <= RESTART_GRACE:
                    self._crash_restart(last)
                else:
                    self._close_session(last, EndReason.GAME_RESTARTED)
            elif self._closed_recently(t):
                self._reopen_session()
            self._ensure_session(t, partial=False)
            self._account(t)   # a restart's gap: no area, counted as menus
            self._focused, self._afk = True, False
        elif isinstance(event, ev.GameClosed):
            if self.session is not None:
                self._close_session(t, EndReason.GAME_CLOSED)
        else:
            self._ensure_session(t, partial=True)
            match event:
                case ev.AreaEntered():
                    self.areas_entered += 1
                    self._enter_area(event)
                case ev.LoadingScreenFinished():
                    self._set_area_name(event.area_name)
                    self._finish_loading(t, event.seconds)
                case ev.FocusChanged():
                    self._account(t)
                    self._focused = event.focused
                case ev.AfkChanged():
                    self._account(t)
                    self._afk = event.afk
                case ev.PlayerDied() if self._is_own(event.name):
                    self._record_death(event)
                case ev.LevelUp() if self._is_own(event.name):
                    self._record_level_up(event)
                case ev.BossFightLine():
                    self._fight_seen(event)

        self._maybe_resume(t)
        self._update_idle(t)
        self._last_time = max(self._last_time or t, t)
        if self.session is not None:
            self.session.last_event_at = self._last_time
        return self._flush_out()

    def tick(self, now: datetime) -> list[Update]:
        """Let the idle timeout fire while no log lines arrive."""
        self._check_idle_timeout(now)
        return self._flush_out()

    def set_overlay_focus(self, focused: bool, at: datetime) -> list[Update]:
        """This tool's own window (the price checker) gained or lost keyboard focus at `at`.

        While it has focus the game logs "Lost focus", but the player is still at the game:
        that time counts as focused (not Away, no idle timeout). Known only live: a log
        replay (startup tail, history import) can't see it."""
        self._check_idle_timeout(at)
        self._account(at)
        self._overlay_focused = focused
        self._maybe_resume(at)
        self._update_idle(at)
        return self._flush_out()

    def end_run(self, now: datetime) -> list[Update]:
        """The "End map" button. A manually ended run is never resumed."""
        if self.current_run is not None:
            self._end_current_run(now, EndReason.MANUAL)
            self._update_idle(now)
        return self._flush_out()

    def restart_session(self, now: datetime) -> list[Update]:
        """The "Restart session" button (v0.78.0, the maintainer's request of 2026-12-14): the
        session tracked now ends and a new one starts; nothing is sent to the game.

        - The old session keeps everything it has (it stays in History as it is), ended
          with reason "manual".
        - A map (or any run) in progress moves whole into the new session: the old session
          ends where that run began (its time counted up to then), the new one starts
          there with the run, its deaths and level-ups and the time since. Without a
          reliable mark of the run's start (it began before the app started) both split
          at `now`, and the run still moves whole.
        - A run ended by the idle timeout stays in the old session and no longer resumes.
        - Everything else keeps working on the new session: the idle timeout, a quick
          restart of the game continuing it, a later restart or the game's close ending it.
        Returns [SessionEnded(old), SessionStarted(new)]; nothing without a session."""
        old = self.session
        if old is None:
            return self._flush_out()
        totals = self.session_seconds_by_category(now)
        run = self.current_run
        mark = self._run_mark
        if run is not None and mark is not None and mark[0] is run and mark[2] <= now:
            split, old_times = mark[2], Counter(mark[1])
        else:
            split, old_times = now, Counter(totals)
        moved = [run] if run is not None else []
        moved_ids = {r.run_id for r in moved}
        new = Session(started_at=split, partial_start=False, last_event_at=old.last_event_at)
        new.runs = moved
        old.runs = [r for r in old.runs if r.run_id not in moved_ids]
        new.deaths = [d for d in old.deaths if d.run_id in moved_ids or d.time >= split]
        old.deaths = [d for d in old.deaths if d not in new.deaths]
        new.level_ups = [lv for lv in old.level_ups if lv.run_id in moved_ids or lv.time >= split]
        old.level_ups = [lv for lv in old.level_ups if lv not in new.level_ups]
        old.seconds_by_category = old_times
        old.ended_at, old.end_reason = split, EndReason.MANUAL
        old.last_event_at = min(old.last_event_at or split, split)
        # the new session counts on from where the old one's counting stood
        counted = self.session.seconds_by_category - old_times
        new.seconds_by_category = Counter({b: s for b, s in counted.items() if s > 0})
        if split == now:
            new.seconds_by_category = Counter()
            if self._time_since is not None:
                self._time_since = now
            if self._loading_from is not None:
                self._loading_from = now
        self._resumable = self._resumable_until = None
        # the moved run now starts the new session: a second restart splits there again
        self._run_mark = (run, Counter(), split) if run is not None else None
        self.session, self.last_session = new, None
        self._out += [SessionEnded(old), SessionStarted(new)]
        return self._flush_out()

    # ---- startup replay (CLAUDE.md 4b "Live parsing") ----

    def forget_history(self, at: datetime) -> list[TimeSegment]:
        """Called once after the startup tail replay, at `at` (when the app started).

        The replay only establishes where the player is now. Kept: the current area, the
        open run (with its full in-instance time) and a run that may still resume after a
        crash/close or idle timeout. Dropped: every run, session and event that finished
        before `at`, and the session's time so far (the session counts from `at`).
        Returns the session time segments the replay saw, for continue_session; from now
        on none are recorded.
        """
        self._account(at)
        segments, self._segments = self._segments or [], None
        self.last_session = None
        self._run_mark = None   # the session's time is replaced below
        if self._pending is not None:
            self._pending.mark = None
        if self._last_time is not None and at - self._last_time > RESTART_GRACE:
            # The log has been quiet too long for anything to continue (e.g. a crash
            # long ago without a close line): start from nothing.
            self.session = self.current_run = self._location = None
            self._resumable = self._resumable_until = None
            self._time_since = self._loading_from = self._run_since = self._idle_since = None
            return segments
        if self._resumable_until is not None and at > self._resumable_until:
            self._resumable = self._resumable_until = None
        session = self.session
        if session is None:
            return segments
        keep = self.current_run
        keep_id = keep.run_id if keep is not None else None
        session.runs = [keep] if keep is not None else []   # a resumable run re-joins on resume
        session.deaths = [d for d in session.deaths if d.time >= at or d.run_id == keep_id]
        session.level_ups = [l for l in session.level_ups if l.time >= at or l.run_id == keep_id]
        session.seconds_by_category = Counter()
        session.started_at, session.partial_start = at, True
        if self._time_since is None or self._time_since < at:
            self._time_since = at
        return segments

    def continue_session(self, stored: Session, replayed: Iterable[Run] = (),
                         segments: Iterable[TimeSegment] = ()) -> None:
        """The overlay was restarted during a session it had already stored: continue it.

        `stored` is that session as loaded from storage (runs, events, time so far); the
        current session (after forget_history) is merged into it. `replayed` are the runs
        the startup replay saw (before forget_history): they bring the stored runs up to
        date, e.g. a run that ended while the overlay wasn't running. `segments` (from
        forget_history) fill the session time between the last save and the app start.
        """
        session = self.session
        if session is None:
            return
        self._run_mark = None
        if self._pending is not None:
            self._pending.mark = None
        # Stored time covers the session from its start up to its last save.
        saved_until = stored.started_at + timedelta(seconds=sum(stored.seconds_by_category.values()))
        gap = Counter()
        for start, end, bucket in segments:
            start, end = max(start, saved_until), min(end, session.started_at)
            if end > start:
                gap[bucket] += _seconds(start, end)
        current = session.runs
        earlier = [r for r in stored.runs if not any(_same_run(r, c) for c in current)]
        replayed = [r for r in replayed if r not in current]
        new_ids = {}       # stored run id -> tracker run id
        replay_ids = {}    # replayed run id -> tracker run id of the stored run it is
        ended_by_hand = []
        for run in stored.runs:   # stored runs that are current keep the current run's id
            same = next((c for c in current if _same_run(run, c)), None)
            if same is not None:
                new_ids[run.run_id] = same.run_id
                if run.end_reason == EndReason.MANUAL:
                    ended_by_hand.append((same, run))
        for run in earlier:
            new_ids[run.run_id] = self._next_run_id
            run.run_id = self._next_run_id
            self._next_run_id += 1
            seen = next((r for r in replayed if _same_run(run, r)), None)
            if seen is not None:
                _update_from(run, seen)
                replay_ids[seen.run_id] = run.run_id
                if seen is self._resumable:
                    self._resumable = run   # resumes as the stored run, not a second copy
            elif run.is_open:   # not current and not in the replay: its end was never seen
                run.end_reason = EndReason.UNKNOWN
                run.ended_at = stored.last_event_at or run.started_at
        for run in earlier:
            run.follows_run_id = new_ids.get(run.follows_run_id)
        for run in current:
            run.follows_run_id = replay_ids.get(run.follows_run_id, run.follows_run_id)
        seen = {(d.time, d.name) for d in session.deaths}
        deaths = [Death(d.time, d.name, d.suicide, new_ids.get(d.run_id))
                  for d in stored.deaths if (d.time, d.name) not in seen]
        seen_lv = {(l.time, l.name, l.level) for l in session.level_ups}
        level_ups = [LevelUpRecord(l.time, l.name, l.char_class, l.level, new_ids.get(l.run_id))
                     for l in stored.level_ups if (l.time, l.name, l.level) not in seen_lv]
        session.runs = sorted(earlier + current, key=lambda r: r.started_at)
        session.deaths = sorted(deaths + session.deaths, key=lambda d: d.time)
        session.level_ups = sorted(level_ups + session.level_ups, key=lambda l: l.time)
        session.seconds_by_category = stored.seconds_by_category + gap + session.seconds_by_category
        session.started_at, session.partial_start = stored.started_at, stored.partial_start
        for run, stored_run in ended_by_hand:
            # Ended with End map before the restart (review C-3, v0.76.4): it stays ended
            # as stored, never adopted as the run in progress.
            run.end_reason, run.ended_at = EndReason.MANUAL, stored_run.ended_at
            run.seconds = stored_run.seconds
            if run is self.current_run:
                self.current_run = self._run_since = None
            if run is self._resumable:
                self._resumable = self._resumable_until = None

    def adopt_rebuilt(self, session: Session, *, started_at: datetime | None = None,
                      partial_start: bool | None = None, seconds: Counter | None = None,
                      runs: Iterable[Run] = (), corrected: Iterable[Run] = (),
                      deaths: Iterable[Death] = (), level_ups: Iterable[LevelUpRecord] = (),
                      links: Iterable[tuple[Run, Run]] = ()) -> None:
        """Rebuild from Client.txt (v0.49.0) stored runs and time the app missed into
        `session`, the session tracked now or the last one (a quick restart reopens it).
        Their copies go into this tracker too, so its next save, which replaces the
        session's time and updates its runs, keeps them. `runs`, `deaths`, `level_ups` and
        `links` ((follow-up, setup) runs) come from the rebuild's own replay, so their ids
        are mapped to this tracker's; `corrected` runs widen this tracker's copy of the same
        run (never the run in progress)."""
        if session is not self.session and session is not self.last_session:
            return
        self._run_mark = None
        if self._pending is not None:
            self._pending.mark = None
        if started_at is not None and started_at < session.started_at:
            session.started_at = started_at
            if partial_start is not None:
                session.partial_start = partial_start and session.partial_start
        if seconds:
            session.seconds_by_category += seconds
        ids: dict[int, int] = {}
        for seen in corrected:
            mine = next((r for r in session.runs if _same_run(r, seen)), None)
            if mine is not None:
                ids[seen.run_id] = mine.run_id
                if mine is not self.current_run:
                    mine.started_at = min(mine.started_at, seen.started_at)
                    _update_from(mine, seen)
        for seen in runs:
            mine = next((r for r in session.runs if _same_run(r, seen)), None)
            if mine is None:
                mine = Run(self._next_run_id, seen.run_type, seen.category, seen.area_id,
                           seen.area_level, seen.seed, seen.started_at, seen.area_name,
                           seen.ended_at, seen.end_reason, seen.seconds, last_seen=seen.last_seen,
                           deaths=seen.deaths, level_ups=seen.level_ups, league=seen.league)
                mine.sub_areas = dict(seen.sub_areas)
                self._next_run_id += 1
                session.runs.append(mine)
            ids[seen.run_id] = mine.run_id
        for follow_up, setup in links:
            mine = next((r for r in session.runs if _same_run(r, follow_up)), None)
            its = next((r for r in session.runs if _same_run(r, setup)), None)
            known = {r.run_id for r in session.runs}
            if mine is not None and its is not None and mine.follows_run_id not in known:
                # (a follow-up started before the app keeps its startup replay's link to a
                # setup run that replay then dropped)
                mine.follows_run_id = its.run_id
        session.runs.sort(key=lambda r: r.started_at)
        seen_d = {(d.time, d.name) for d in session.deaths}
        session.deaths += [Death(d.time, d.name, d.suicide, ids.get(d.run_id)) for d in deaths
                           if (d.time, d.name) not in seen_d]
        seen_l = {(lv.time, lv.name, lv.level) for lv in session.level_ups}
        session.level_ups += [LevelUpRecord(lv.time, lv.name, lv.char_class, lv.level,
                                            ids.get(lv.run_id))
                              for lv in level_ups if (lv.time, lv.name, lv.level) not in seen_l]
        session.deaths.sort(key=lambda d: d.time)
        session.level_ups.sort(key=lambda lv: lv.time)

    def count_until(self, now: datetime) -> None:
        """Count the open session's time up to `now`, as forget_history does at the app's
        start: the end of a rebuild's read of a log the game is still writing (v0.49.0).
        Nothing when the log has been quiet longer than RESTART_GRACE (a crash, not play)."""
        if self.session is not None and self._last_time is not None                 and now - self._last_time <= RESTART_GRACE:
            self._account(now)

    @property
    def time_segments(self) -> list[TimeSegment]:
        """The session time segments recorded so far (record_segments=True), in order."""
        return self._segments or []

    # ---- read-only views for the UI ----

    @property
    def location_category(self) -> AreaCategory | None:
        """Category of the area the player is in; None if unknown or the game is closed."""
        return self._location.category if self._location else None

    @property
    def location_in_run(self) -> bool:
        """The current area belongs to a run (its own instance or a sub-area of it)."""
        return self._location is not None and self._location.run is not None

    @property
    def location_name(self) -> str | None:
        """Display name of the current area (from its loading screen), if seen."""
        return self._location.name if self._location else None

    @property
    def location_level(self) -> int | None:
        """The current area's level, as the log's "Generating level N area" line gave it."""
        return self._location.level if self._location else None

    def session_seconds_by_category(self, now: datetime) -> Counter:
        """Current session's time per bucket up to `now` (sums to its duration so far)."""
        if self.session is None:
            return Counter()
        totals = Counter(self.session.seconds_by_category)
        if self._time_since is not None and now > self._time_since:
            loading = (self._loading_from is not None
                       and now - self._loading_from <= LOADING_DISPLAY_CAP)
            totals[Activity.LOADING if loading else self._bucket()] += _seconds(self._time_since, now)
        return totals

    def current_run_seconds(self, now: datetime) -> float:
        """Current run's time including the ongoing visit (for a live timer). With the
        timer not paused away from the run (`pause_in_hubs` off, v0.79.18): the time since
        its first entry, the time away included."""
        run, loc = self.current_run, self._location
        if run is None:
            return 0.0
        if not self.pause_in_hubs:
            return max(0.0, _seconds(run.started_at, now))
        total = run.total_seconds
        if loc is not None and loc.run is run and self._run_since is not None:
            total += _seconds(self._run_since, now)
        return total

    def current_run_paused(self, now: datetime) -> float | None:
        """The open run's time away between visits so far (v0.79.18): while inside it, the
        span less the time inside (the visit in progress counts); while away, up to the last
        exit (the time away now isn't between visits until the player comes back)."""
        run, loc = self.current_run, self._location
        if run is None:
            return None
        if loc is not None and loc.run is run and self._run_since is not None:
            inside = run.total_seconds + _seconds(self._run_since, now)
            return max(0.0, _seconds(run.started_at, now) - inside)
        return run.paused_seconds

    # ---- areas and runs ----

    def _enter_area(self, e: ev.AreaEntered) -> None:
        key = (e.area_id, e.seed)
        info = self.classifier.classify(e.area_id)
        previous = self._location
        self._leave_location(e.time)

        run = self._owning_run(key, e.time)
        if run is None and info.fight is not None:
            # a town until its fight is seen there (1.0.1.17, _fight_seen)
            mark = (self._run_mark_now(e.time) if self.session is not None else None)
            self._pending = _Pending(e, info, previous, mark)
        elif run is None and info.category in (AreaCategory.MAP, AreaCategory.BOSS):
            run = self._start_run(e, info)
        elif run is None and info.category in _JOINING:
            parent = previous.run if previous else None
            if parent is not None and parent.is_open and parent.category in _JOINABLE:
                run = parent
                sub = SubArea(e.area_id, e.seed, e.area_level, info.run_type)
                run.sub_areas[key] = sub
                self._out.append(SubAreaEntered(run, sub))
            elif info.category is AreaCategory.LEAGUE:
                run = self._start_run(e, info)
            # an unknown area from a hub or anywhere else: like a town, no run
        if run is None and info.category not in _HUBS:
            self._only_hubs_since_run = False

        self._location = _Location(key, info.category, run, level=e.area_level)
        self._loading_from = e.time
        self._run_since = e.time if run is not None and run.is_open else None

    def _run_mark_now(self, t: datetime) -> tuple[Counter, datetime]:
        return Counter(self.session.seconds_by_category), self._time_since or t

    def _fight_seen(self, e: ev.BossFightLine) -> None:
        """A fight line in an area that is a town until then (1.0.1.17): the visit becomes
        the fight's run from its entry, as if the area had been entered as one. Its time so
        far moves from town to the run's category, its deaths and level-ups join the run.
        Entered from an open map or league run, it joins that run as a sub-area, as any
        league area does; otherwise it is a run of its own."""
        pending, loc = self._pending, self._location
        if (pending is None or loc is None or loc.run is not None
                or e.speaker != pending.info.speaker
                or loc.key != (pending.entered.area_id, pending.entered.seed)):
            return
        self._account(e.time)   # the visit's time so far, as town (moved below)
        self._pending = None
        entered, fight = pending.entered, pending.info.fight
        parent = pending.previous.run if pending.previous is not None else None
        if (parent is not None and parent is self.current_run and parent.is_open
                and parent.category in _JOINABLE and fight.category in _JOINING):
            run = parent
            sub = SubArea(entered.area_id, entered.seed, entered.area_level, fight.run_type)
            run.sub_areas[loc.key] = sub
            self._out.append(SubAreaEntered(run, sub))
        else:
            run = self._start_run(entered, fight)
            self._run_mark = ((run, pending.mark[0], pending.mark[1])
                              if pending.mark is not None else None)
        loc.category, loc.run = fight.category, run
        if loc.name is not None:
            self._set_area_name(loc.name)
        self._run_since = entered.time
        session = self.session
        move = min(pending.town_seconds, session.seconds_by_category[AreaCategory.TOWN])
        if move > 0:
            session.seconds_by_category[AreaCategory.TOWN] -= move
            session.seconds_by_category[fight.category] += move
            if session.seconds_by_category[AreaCategory.TOWN] <= 0:
                del session.seconds_by_category[AreaCategory.TOWN]
        for i in range(len(self._segments or ()) - 1, -1, -1):
            start, end, bucket = self._segments[i]
            if end <= entered.time:
                break
            if bucket == AreaCategory.TOWN and start >= entered.time:
                self._segments[i] = (start, end, fight.category)
        for record in (*session.deaths, *session.level_ups):
            if record.run_id is None and record.time >= entered.time:
                record.run_id = run.run_id
                if isinstance(record, Death):
                    run.deaths += 1
                else:
                    run.level_ups += 1

    def _setup_for(self, e: ev.AreaEntered, info: AreaInfo) -> Run | None:
        """The run this new map follows up, if it matches the setup pattern (decided by the
        user, 2026-12-05): the previous run of this session, same map, a new seed, area
        level +1, and only hideout/town in between. E.g. a short setup visit that changes
        the map (irradiating it with a tablet), then the +1 level run. Both stay runs.
        Runs of a kind that keeps the link (the Reliquary Vault, v0.38.0) may sit in between:
        they are skipped here, and starting one doesn't reset "only hubs since"."""
        prev = next((r for r in reversed(self.session.runs)
                     if r.run_type not in self._link_through), None)
        if (prev is None or info.category is not AreaCategory.MAP
                or prev.category is not AreaCategory.MAP or not self._only_hubs_since_run):
            return None
        if prev.area_id == e.area_id and prev.seed != e.seed and e.area_level == prev.area_level + 1:
            return prev
        return None

    def _owning_run(self, key: InstanceKey, t: datetime) -> Run | None:
        if self.current_run is not None and self.current_run.owns(key):
            return self.current_run
        run, until = self._resumable, self._resumable_until
        if run is not None and run.owns(key) and (until is None or t <= until):
            return run
        return None

    def _start_run(self, e: ev.AreaEntered, info: AreaInfo) -> Run:
        setup = self._setup_for(e, info)
        if self.current_run is not None:
            self._end_current_run(e.time, EndReason.NEW_RUN)
        self._resumable = None
        run = Run(self._next_run_id, info.run_type, info.category, e.area_id, e.area_level,
                  e.seed, started_at=e.time,
                  follows_run_id=setup.run_id if setup is not None else None,
                  league=self.league)
        self._next_run_id += 1
        if not info.keeps_setup_link:     # a vault keeps what was true before it
            self._only_hubs_since_run = True
        self.current_run = run
        self.session.runs.append(run)
        self._run_mark = (run, Counter(self.session.seconds_by_category),
                          self._time_since or e.time)
        self._out.append(RunStarted(run))
        return run

    def _end_current_run(self, at: datetime, reason: EndReason) -> None:
        run = self.current_run
        loc = self._location
        if loc is not None and loc.run is run:
            self._add_run_time(at)
            self._run_since = None
            run.last_seen = at
        run.end_reason = reason
        # A run ends when the player was last inside it, not when the end is noticed.
        run.ended_at = run.last_seen or at
        self.current_run = None
        self._resumable = run if reason in _RESUMABLE else None
        self._resumable_until = (run.ended_at + RESTART_GRACE
                                 if reason in _RESTARTS else None)
        self._out.append(RunEnded(run))

    def _maybe_resume(self, t: datetime) -> None:
        run, loc = self._resumable, self._location
        if (run is None or self.current_run is not None or loc is None or loc.run is not run
                or not self._game_or_overlay_focused or self._afk):
            return
        run.ended_at = run.end_reason = None
        self.current_run, self._resumable = run, None
        if run not in self.session.runs:   # dropped by forget_history while it could resume
            self.session.runs.append(run)
        self._run_since = t
        self._out.append(RunResumed(run))

    # ---- time accounting ----

    @property
    def _game_or_overlay_focused(self) -> bool:
        return self._focused or self._overlay_focused

    def _bucket(self) -> TimeBucket:
        """Where session time goes right now (loading is handled by _finish_loading)."""
        if self._location is None:
            return Activity.MENUS
        if self._afk or not self._game_or_overlay_focused:
            return Activity.AWAY
        return self._location.category

    def _account(self, t: datetime) -> None:
        """Count session time up to t in the current bucket (waits while loading)."""
        since = self._time_since
        if self.session is None or since is None or self._loading_from is not None:
            return
        if t > since:
            self._add_session_time(self._bucket(), since, t)
            self._time_since = t

    def _finish_loading(self, t: datetime, seconds: float | None) -> None:
        """The area's loading line arrived (seconds = its stated duration), or a later event
        made waiting for it pointless (seconds=None: the time counts for the area)."""
        if self._loading_from is None:
            return
        self._loading_from = None
        since = self._time_since
        if seconds and self.session is not None and since is not None and t > since:
            end = min(t, since + timedelta(seconds=seconds))
            self._add_session_time(Activity.LOADING, since, end)
            self._time_since = end
        self._account(t)

    def _add_session_time(self, bucket: TimeBucket, start: datetime, end: datetime) -> None:
        self.session.seconds_by_category[bucket] += _seconds(start, end)
        if self._pending is not None and bucket == AreaCategory.TOWN:
            self._pending.town_seconds += _seconds(start, end)
        segments = self._segments
        if segments is not None:
            # one segment while the bucket stays the same (a long replay stays small; v0.49.0)
            if segments and segments[-1][2] == bucket and segments[-1][1] == start:
                segments[-1] = (segments[-1][0], end, bucket)
            else:
                segments.append((start, end, bucket))

    def _leave_location(self, t: datetime) -> None:
        self._finish_loading(t, None)
        self._account(t)
        self._pending = None   # a visit that never saw its fight stays town time
        loc = self._location
        if loc is None:
            return
        if loc.run is not None and self._run_since is not None:
            self._add_run_time(t)
            loc.run.last_seen = t
        self._location = None
        self._run_since = None

    def _add_run_time(self, until: datetime) -> None:
        loc, since = self._location, self._run_since
        if loc is None or loc.run is None or since is None or until <= since:
            return
        seconds = _seconds(since, until)
        if loc.key == loc.run.key:
            loc.run.seconds += seconds
        else:
            loc.run.sub_areas[loc.key].seconds += seconds
        self._run_since = until

    # ---- idle timeout ----

    def _update_idle(self, t: datetime) -> None:
        in_run = (self.current_run is not None and self._location is not None
                  and self._location.run is self.current_run)
        idle = self._afk or not self._game_or_overlay_focused or not in_run
        if idle and self._idle_since is None:
            self._idle_since = t
        elif not idle:
            self._idle_since = None

    def _check_idle_timeout(self, now: datetime) -> None:
        if (self.current_run is not None and self._idle_since is not None
                and now - self._idle_since >= self.idle_timeout):
            # Time spent idle inside the instance doesn't count toward the run.
            self._end_current_run(self._idle_since, EndReason.IDLE)

    # ---- session and character events ----

    def _ensure_session(self, t: datetime, *, partial: bool) -> None:
        if self.session is None:
            # A run from an earlier session only resumes within its restart window; that
            # matters only when the earlier session was forgotten (startup replay).
            if self._resumable_until is None or t > self._resumable_until:
                self._resumable = None
            self.session = Session(started_at=t, partial_start=partial)
            self._time_since, self._loading_from = t, None
            self._out.append(SessionStarted(self.session))

    def _crash_restart(self, last: datetime) -> None:
        """Client restarted soon after its last line: same session, interrupted run resumable."""
        self._leave_location(last)
        if self.current_run is not None:
            self._end_current_run(last, EndReason.GAME_RESTARTED)
        self._idle_since = None

    def _closed_recently(self, t: datetime) -> bool:
        s = self.last_session
        return (s is not None and s.end_reason is EndReason.GAME_CLOSED
                and t - s.ended_at <= RESTART_GRACE)

    def _reopen_session(self) -> None:
        """Clean close then a quick restart: same session; the closed run stays resumable."""
        session = self.last_session
        self._time_since = session.ended_at   # the time closed counts as menus
        session.ended_at = session.end_reason = None
        self.session, self.last_session = session, None

    def _close_session(self, t: datetime, reason: EndReason) -> None:
        self._leave_location(t)
        if self.current_run is not None:
            self._end_current_run(t, reason)
        if reason is not EndReason.GAME_CLOSED:   # kept for a quick restart
            self._resumable = None
        self._idle_since = None
        self._time_since = self._loading_from = None
        session = self.session
        session.ended_at, session.end_reason = t, reason
        self.session, self.last_session = None, session
        self._out.append(SessionEnded(session))

    def _set_area_name(self, name: str) -> None:
        loc = self._location
        if loc is None:
            return
        if loc.name is None:
            loc.name = name
        if loc.run is None:
            return
        target = loc.run if loc.key == loc.run.key else loc.run.sub_areas[loc.key]
        if target.area_name is None:
            target.area_name = name

    def _active_run_id(self) -> int | None:
        loc = self._location
        if loc is not None and loc.run is not None and loc.run is self.current_run:
            return loc.run.run_id
        return None

    def _record_death(self, e: ev.PlayerDied) -> None:
        run_id = self._active_run_id()
        self.session.deaths.append(Death(e.time, e.name, e.suicide, run_id))
        if run_id is not None:
            self.current_run.deaths += 1

    def _record_level_up(self, e: ev.LevelUp) -> None:
        run_id = self._active_run_id()
        self.session.level_ups.append(LevelUpRecord(e.time, e.name, e.char_class, e.level, run_id))
        if run_id is not None:
            self.current_run.level_ups += 1

    def _is_own(self, name: str) -> bool:
        return name.casefold() in self.own_characters

    def is_own(self, name: str) -> bool:
        """One of My characters (any case): the same rule as deaths and level-ups."""
        return self._is_own(name)

    def _flush_out(self) -> list[Update]:
        out, self._out = self._out, []
        return out


def _same_run(a: Run, b: Run) -> bool:
    """Same instance and overlapping time: the same run seen twice (as storage matches runs)."""
    far = datetime.max
    return (a.key == b.key and a.started_at <= (b.ended_at or far)
            and b.started_at <= (a.ended_at or far))


def _update_from(run: Run, seen: Run) -> None:
    """Bring a stored run up to date with what the replay saw of it."""
    run.seconds = max(run.seconds, seen.seconds)
    run.area_name = run.area_name or seen.area_name
    run.ended_at, run.end_reason = seen.ended_at, seen.end_reason
    run.last_seen = seen.last_seen or run.last_seen
    for key, sub in seen.sub_areas.items():
        mine = run.sub_areas.get(key)
        if mine is None:
            run.sub_areas[key] = SubArea(sub.area_id, sub.seed, sub.area_level, sub.run_type,
                                         sub.area_name, sub.seconds)
        else:
            mine.seconds = max(mine.seconds, sub.seconds)


def _seconds(start: datetime, end: datetime) -> float:
    return max(0.0, (end - start).total_seconds())
