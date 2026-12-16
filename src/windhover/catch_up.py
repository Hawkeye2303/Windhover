"""Catch up at start (v0.50.0; docs/tracking.md 4b "Catch up at start").

Live tracking only follows Client.txt while the app runs (4b "No catching up"). The app keeps
the last point of the log it handled (the time of the last line and the file's size, in the
settings: `Settings.log_point`), and at the next start the part after that point is read in
the background with the rebuild core (`rebuild.py`) and written with Apply's add-only rules,
after a backup, only when something is missing. Pure Python, no Qt; read-only toward the
game (nothing here sends input, and the log never causes any).
"""
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .rebuild import Plan, Range, Replay, _time_before

MAX_GAP = timedelta(days=7)
"""Caught up at most this far back; a longer gap is left to Runs → More → Rebuild."""

NO_POINT = "no saved place in Client.txt"
TOO_LONG = "closed for more than 7 days"
REPLACED = "Client.txt was replaced or cut since"
FAILED = "reading Client.txt failed"


def point(path: Path | str, time: datetime | None, size: int) -> dict:
    """The settings' form of a point: {} when nothing was handled yet."""
    if time is None or size <= 0:
        return {}
    return {"path": str(path), "time": time.isoformat(timespec="seconds"), "size": int(size)}


def valid_point(value) -> dict:
    """A point read from the settings, or {} when it isn't one (an older version's file,
    a hand edit)."""
    if not isinstance(value, dict):
        return {}
    try:
        datetime.fromisoformat(value["time"])
        ok = (isinstance(value["path"], str) and isinstance(value["size"], int)
              and not isinstance(value["size"], bool) and value["size"] > 0)
    except (KeyError, TypeError, ValueError):
        return {}
    return dict(value) if ok else {}


def _same_path(a: Path | str, b: Path | str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


@dataclass(frozen=True, slots=True)
class Check:
    """What the start can do with the saved point."""
    start: datetime | None = None   # catch up from here (the point's time)
    reason: str = ""                # why not (then the note says to use Rebuild)
    unchanged: bool = False         # the log hasn't grown since: nothing to do, no note


def check_point(saved: dict, path: Path | str, now: datetime) -> Check:
    """A few bytes read: the file's size, and the line just before the point's size must
    still carry the point's time (else the log was replaced, even by a longer one)."""
    saved = valid_point(saved)
    if not saved:
        return Check(reason=NO_POINT)
    t = datetime.fromisoformat(saved["time"])
    size = saved["size"]
    if not _same_path(saved["path"], path):
        return Check(reason=REPLACED)      # another Client.txt was chosen meanwhile
    try:
        current = os.stat(path).st_size
        if current < size:
            return Check(reason=REPLACED)
        with open(path, "rb") as fh:
            if _time_before(fh, size) != t:
                return Check(reason=REPLACED)
    except OSError:
        return Check(reason=FAILED)
    if current == size:
        return Check(unchanged=True)       # the game wrote nothing while the app was closed
    if now - t > MAX_GAP:
        return Check(reason=TOO_LONG)
    return Check(start=t)


def widen_to_session(replay: Replay, start: datetime) -> None:
    """Compare from the start of the game session the point fell in (not just the point):
    a run the app was quit during gets its end and time too. That session's earlier runs
    were tracked live: they come out as already there."""
    for s in replay.sessions:
        end = s.ended_at or s.last_event_at or s.started_at
        if s.started_at <= start <= end and s.started_at < replay.rng.start:
            replay.rng = Range(s.started_at, replay.rng.end, replay.rng.label)
            return


# ---- what the notes say ----

def _runs(plan: Plan) -> tuple[int, str]:
    n = len(plan.add)
    word = "map" if all(c.run.run_type == "map" for c in plan.add) else "run"
    return n, word + ("" if n == 1 else "s")


def caught_note(plan: Plan, app_name: str) -> str:
    """'Caught up 3 maps from while <app> was closed.' (and what was corrected)."""
    n, words = _runs(plan)
    fixed = len(plan.correct)
    if n:
        text = f"Caught up {n} {words} from while {app_name} was closed"
        return text + (f" ({fixed} corrected)." if fixed else ".")
    return (f"Corrected {fixed} run{'' if fixed == 1 else 's'} cut short when {app_name} "
            "was closed.")


def caught_short(plan: Plan) -> str:
    """The overlay's one line (v0.50.1): '+3 maps caught up', or '2 runs corrected'."""
    n, words = _runs(plan)
    if n:
        return f"+{n} {words} caught up"
    fixed = len(plan.correct)
    return f"{fixed} run{'' if fixed == 1 else 's'} corrected"


NOT_CAUGHT_SHORT = "Catch-up skipped"
UNDONE_SHORT = "Catch-up undone"


def not_caught_note(reason: str, app_name: str) -> str:
    return (f"Didn't catch up on maps from while {app_name} was closed ({reason}): use "
            "Runs → More → Rebuild.")


def undone_note(backup: Path) -> str:
    return (f"Undone: the database is back as it was before the catch-up; runs played since "
            f"the app started are kept. A copy from just before Undo: "
            f"{backup.parent.name}\\{backup.name}.")


@dataclass(slots=True)
class CatchUp:
    """This start's catch-up, for the overlay's and the Runs page's note (memory only)."""
    note: str
    short: str = NOT_CAUGHT_SHORT    # the overlay's one line (v0.50.1); `note` is its tooltip
    caught: bool = False             # something was written (Undo and Details apply)
    plan: Plan | None = None
    backup: Path | None = None       # taken before writing: what Undo restores
    edits: int = 0                   # Store.edits right after writing (Undo only while same)
    started: datetime | None = None  # the app's start: runs from then on are live tracking's
    undone: bool = False
    overlay_closed: bool = False     # ✕ on the overlay, 60 s or the next map (v0.50.1)
    overlay_since: float | None = None   # when the overlay first showed it (monotonic s)
    overlay_run: tuple | None = None     # the run it was shown during: a new one closes it
    page_closed: bool = False        # ✕ on the Runs page
