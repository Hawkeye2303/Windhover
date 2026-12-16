"""History import: replay the whole Client.txt through the tracker (CLAUDE.md 4b).

The reference full-log replay, kept for the tests that compare it with Rebuild's. Since
1.0.1.38 the app's Settings → Import history goes through Rebuild (rebuild.py, the whole
Client.txt: a preview, then Apply after a backup, never a deletion); the live app never
reads more than the log tail. Pure Python, no Qt.
Read-only toward the game, like all log handling: nothing here sends input.
"""
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from .logparser import AreaClassifier, parse_line
from .tracker import Session, SessionEnded, SessionStarted, Tracker

PROGRESS_STEP = 1024 * 1024
"""Report progress and check for cancel every this many bytes."""


class ImportCancelled(Exception):
    pass


def replay_history(path: Path | str, classifier: AreaClassifier, own_characters,
                   idle_timeout: timedelta, *, until: int | None = None,
                   progress: Callable[[float], None] | None = None,
                   cancelled: Callable[[], bool] | None = None,
                   step: int = PROGRESS_STEP,
                   league_at: Callable[[datetime], str | None] | None = None) -> list[Session]:
    """Every session in the log, oldest first, as the live tracker would have seen them.

    `league_at` tags each run with the league running when it started (Leagues.at:
    data/leagues.json); without it, runs have no league.

    Reads only the first `until` bytes (default: the size when called), so lines the game
    writes meanwhile are left to live tracking. Raises ImportCancelled if `cancelled()`
    turns true; nothing is returned or stored then.
    """
    path = Path(path)
    size = path.stat().st_size if until is None else until
    tracker = Tracker(classifier, own_characters, idle_timeout, record_segments=False)
    sessions: dict[int, Session] = {}   # by id(): a reopened session ends twice
    if cancelled is not None and cancelled():
        raise ImportCancelled()
    read, next_check = 0, step
    with open(path, "rb") as fh:
        for raw in fh:
            read += len(raw)
            if read > size:
                break
            event = parse_line(raw.decode("utf-8", errors="replace"))
            if event is not None:
                for u in tracker.handle(event):
                    if isinstance(u, (SessionStarted, SessionEnded)):
                        sessions[id(u.session)] = u.session
            if read >= next_check:
                next_check += step
                if cancelled is not None and cancelled():
                    raise ImportCancelled()
                if progress is not None:
                    progress(read / size if size else 1.0)
    if tracker.session is not None:
        sessions[id(tracker.session)] = tracker.session
    if league_at is not None:
        for session in sessions.values():
            for run in session.runs:
                run.league = league_at(run.started_at)
    if progress is not None:
        progress(1.0)
    return sorted(sessions.values(), key=lambda s: s.started_at)
