"""The numbers of Path of Building the app shows (v0.47.0; data/pob_stats.json). No Qt.

One list for two places: the upgrade search's goals and "Never drop below" rules
(pob/goals.py) and the Build page's "All stats" tab. Each number is one of PoB's own output
values, with PoB's own label and number format (its sidebar's, or its Calcs tab's for the
numbers the sidebar doesn't list, such as recoup). Nothing here calculates a number of its
own: `value_of` reads PoB's value; the one derived entry (the lowest of PoB's five maximum
hits) is offered only as a goal and its label says what it is.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..config.paths import DATA_DIR
from .view import _c_format, _minus, num_sep

DATA = DATA_DIR / "pob_stats.json"


@dataclass(frozen=True)
class Number:
    key: str
    label: str
    group: str
    fmt: str = "d"
    lower: bool = False
    """Lower is better (a cooldown, a cost)."""
    goal: bool = False
    pc: bool = False
    mod: bool = False
    show_zero: bool = False
    over: str = ""
    """PoB's 'over the cap' value of a resistance."""
    per_skill: bool = False
    stored: bool = True
    flags: tuple = ()
    """PoB's sidebar shows it only for a main skill with one of these flags (projectile …)."""
    """PoB writes it into the build file (a PlayerStat; its sidebar's numbers). False: only
    PoB's Calcs tab has it, so All stats shows it after Recalculate only."""
    derived: tuple = ()
    """Keys of PoB's values this entry is the lowest of (goals only)."""
    note: str = ""

    def scaled(self, value: float) -> float:
        """As PoB shows it (Build.lua FormatStat): x100 for pc / mod, minus 100 for mod."""
        return value * (100 if (self.pc or self.mod) else 1) - (100 if self.mod else 0)

    def text(self, value: float | None, over: float | None = None) -> str:
        """'17,823', '75% (+12%)', '2.885s', '—' without a value."""
        if value is None:
            return "—"
        out = _minus(num_sep(_c_format(self.fmt, self.scaled(value), self.fmt.startswith("+"))))
        if over is not None and over > 0:
            out += f" (+{int(over)}%)"
        return out

    def change_text(self, before: float, after: float) -> str:
        """The change as PoB writes it: '+1,234', '−0.085s'."""
        delta = (after - before) * (100 if (self.pc or self.mod) else 1)
        return _minus(num_sep(_c_format(self.fmt, delta, True)))


@dataclass
class Catalogue:
    numbers: list[Number] = field(default_factory=list)
    groups: list[tuple[str, str]] = field(default_factory=list)
    importance: dict[str, float] = field(default_factory=dict)
    max_custom: int = 4

    def get(self, key: str) -> Number | None:
        return next((n for n in self.numbers if n.key == key), None)

    def goals(self) -> list[Number]:
        return [n for n in self.numbers if n.goal]

    def output_keys(self) -> list[str]:
        """Every PoB output value the list needs from the worker (derived parts and over-cap
        values included)."""
        keys: list[str] = []
        for n in self.numbers:
            for key in (n.derived or (n.key,)) + ((n.over,) if n.over else ()):
                if key not in keys:
                    keys.append(key)
        return keys

    def group_title(self, group: str) -> str:
        return dict(self.groups).get(group, group)


_CACHE: Catalogue | None = None


def catalogue(path: Path = DATA) -> Catalogue:
    global _CACHE
    if _CACHE is not None and path == DATA:
        return _CACHE
    data = json.loads(path.read_text(encoding="utf-8"))
    numbers = [Number(key=e["key"], label=e["label"], group=e["group"], fmt=e.get("fmt", "d"),
                      lower=bool(e.get("lower")), goal=bool(e.get("goal")),
                      pc=bool(e.get("pc")), mod=bool(e.get("mod")),
                      show_zero=bool(e.get("show_zero")), over=e.get("over", ""),
                      per_skill=bool(e.get("per_skill")),
                      stored=e.get("stored", True) is not False,
                      flags=tuple(e.get("flags") or ()),
                      derived=tuple(e.get("derived") or ()), note=e.get("note", ""))
               for e in data["numbers"]]
    out = Catalogue(numbers, [tuple(g) for g in data["groups"]],
                    {k: float(v) for k, v in data["importance"].items()},
                    int(data.get("max_custom", 4)))
    if path == DATA:
        _CACHE = out
    return out


def value_of(number: Number, metrics: dict) -> float | None:
    """PoB's value of the number in `metrics` (an output table as the worker answers it);
    a derived entry is the lowest of its parts PoB delivered; None when PoB has none."""
    if number.derived:
        parts = [metrics.get(k) for k in number.derived]
        parts = [float(v) for v in parts if isinstance(v, (int, float))]
        return min(parts) if parts else None
    value = metrics.get(number.key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) \
        else None


def means_something(number: Number, value: float | None) -> bool:
    """A row of All stats is shown: PoB delivers the value, and it isn't 0 (unless the number
    is one that is worth seeing at 0, such as a resistance)."""
    if value is None:
        return False
    return number.show_zero or abs(value) > 1e-9
