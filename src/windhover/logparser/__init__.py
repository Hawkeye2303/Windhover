"""Client.txt reading and parsing.

Turns raw log lines into typed events (area entered, death, level-up, ...).
Read-only: log events only ever update our own display/data, never trigger game input.
Line formats are verified against real samples (CLAUDE.md 4a).
"""
from .areas import RUN_CATEGORIES, AreaCategory, AreaClassifier, AreaInfo
from .follower import LogFollower
from .parser import parse_line

__all__ = ["RUN_CATEGORIES", "AreaCategory", "AreaClassifier", "AreaInfo", "LogFollower",
           "parse_line"]
