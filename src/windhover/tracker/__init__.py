"""Map/session tracking.

Consumes parsed log events and maintains state: runs (maps, pinnacle bosses,
standalone league areas), time in runs vs. hideout/town/campaign, own deaths and
level-ups, sessions. Rules: CLAUDE.md 4b.
"""
from .models import (
    Activity, Death, EndReason, LevelUpRecord, Run, RunEnded, RunResumed, RunStarted, Session,
    SessionEnded, SessionStarted, SubArea, SubAreaEntered, TimeBucket, Update, time_bucket,
)
from .summary import SessionSummary, summarize
from .tracker import DEFAULT_IDLE_TIMEOUT, TimeSegment, Tracker

__all__ = [
    "Activity", "DEFAULT_IDLE_TIMEOUT", "Death", "EndReason", "LevelUpRecord", "Run", "RunEnded",
    "RunResumed", "RunStarted", "Session", "SessionEnded", "SessionStarted", "SessionSummary",
    "SubArea", "SubAreaEntered", "TimeBucket", "TimeSegment", "Tracker", "Update", "summarize",
    "time_bucket",
]
