"""The Build page's "All stats" tab (v0.48.0; docs/pob-compare.md "All stats"). No Qt.

Which of Path of Building's numbers the tab shows, with PoB's own names and values, from the
one list the upgrade search's goals use (data/pob_stats.json, pob/numbers.py). Nothing is
calculated here: a value is PoB's, either as it stored it in the build file (its sidebar's
numbers, written as PlayerStat whenever PoB has a value) or as it answered the Build page's
Recalculate. The numbers PoB never stores (only its Calcs tab has them: recoup, ES recharge,
the stun and ailment thresholds) show a dash until Recalculate. A number PoB has no value
for, or a 0 that means nothing for the build, isn't shown.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .numbers import Number, catalogue, means_something

MAX_STARS = 6
"""Starred numbers shown on the Overview tab."""

ELEMENTAL = ("FireMaximumHitTaken", "ColdMaximumHitTaken", "LightningMaximumHitTaken")
ELEMENTAL_LABEL = "Elemental Max Hit"
CALCS, SKILL = "calcs", "skill"
CALCS_TIP = ("Path of Building doesn't store this number in the build file (only its Calcs "
             "tab has it): Recalculate asks it.")
"""PoB's sidebar shows one "Elemental Max Hit" (its Lightning value) instead of the three when
the fire, cold and lightning maximum hits are equal (BuildDisplayStats.lua)."""


def _num(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


@dataclass
class StatRow:
    number: Number
    label: str
    value: float | None = None
    over: float | None = None
    pending: bool = False
    """Not known yet: known after Recalculate."""
    why: str = ""
    """Why it is pending: CALCS (PoB never stores it) or SKILL (the file stores it for its
    main skill, not for the DPS skill chosen on the page)."""

    @property
    def key(self) -> str:
        return self.number.key

    def text(self) -> str:
        return "—" if self.pending else self.number.text(self.value, self.over)


@dataclass
class StatGroup:
    key: str
    title: str
    rows: list[StatRow] = field(default_factory=list)


def stat_rows(stored: dict | None, metrics: dict | None,
              skill_flags=None, skill_pending: bool = False) -> list[StatRow]:
    """The rows in the list's order. `metrics`: PoB's answer to Recalculate (None: not
    calculated for the build as it is now) and `skill_flags` the main skill's flags it
    answered with; `stored`: the build file's PlayerStat values. `skill_pending`: the page's
    DPS skill isn't the file's main skill, so the file's per-skill numbers belong to another
    skill: they wait for Recalculate too (v0.48.2)."""
    fresh = metrics is not None
    flags = set(skill_flags) if isinstance(skill_flags, (list, tuple)) else None
    source = (metrics if fresh else stored) or {}
    rows: list[StatRow] = []
    for n in catalogue().numbers:
        if n.derived:          # worked out by the app (a goal only), never shown as PoB's
            continue
        if not fresh and not n.stored:
            rows.append(StatRow(n, n.label, pending=True, why=CALCS))
            continue
        if not fresh and skill_pending and n.per_skill:
            rows.append(StatRow(n, n.label, pending=True, why=SKILL))
            continue
        if fresh and n.flags and flags is not None and not flags & set(n.flags):
            continue           # PoB's sidebar doesn't show it for this skill
        value = _num(source.get(n.key))
        if not means_something(n, value) or (not n.show_zero and _shows_zero(n, value)):
            continue
        over = _num(source.get(n.over)) if n.over else None
        rows.append(StatRow(n, n.label, value, over))
    return _elemental(rows)


def _shows_zero(number: Number, value: float) -> bool:
    """PoB's value is so small that its format shows 0 ("0.0" Ignite DPS from a stray
    ignite chance): nothing for the build, like a 0."""
    return not any(c in "123456789" for c in number.text(value))


def _elemental(rows: list[StatRow]) -> list[StatRow]:
    by_key = {r.key: r for r in rows}
    hits = [by_key.get(k) for k in ELEMENTAL]
    if any(r is None or r.pending for r in hits) or len({r.value for r in hits}) != 1:
        return rows
    keep = by_key["LightningMaximumHitTaken"]
    keep.label = ELEMENTAL_LABEL
    gone = {"FireMaximumHitTaken", "ColdMaximumHitTaken"}
    return [r for r in rows if r.key not in gone]


def matches(row: StatRow, group_title: str, query: str) -> bool:
    """The search field: every word in the number's name or its group's title."""
    words = query.casefold().split()
    hay = f"{row.label} {row.number.label} {group_title}".casefold()
    return all(w in hay for w in words)


def grouped(rows: list[StatRow], query: str = "") -> list[StatGroup]:
    """The rows under their group headings (the list's order), only those the search finds;
    empty groups left out."""
    cat = catalogue()
    out: list[StatGroup] = []
    for key, title in cat.groups:
        found = [r for r in rows if r.number.group == key and matches(r, title, query)]
        if found:
            out.append(StatGroup(key, title, found))
    return out


def clean_stars(keys) -> list[str]:
    """A build's starred numbers as saved: known, shown in All stats, no repeats, at most
    MAX_STARS (anything else is dropped)."""
    cat = catalogue()
    out: list[str] = []
    for key in keys if isinstance(keys, list) else []:
        n = cat.get(key) if isinstance(key, str) else None
        if n is not None and not n.derived and key not in out:
            out.append(key)
    return out[:MAX_STARS]


def toggled(stars: list[str], key: str) -> list[str] | None:
    """The stars after a click on `key`'s star; None when it would be a seventh."""
    if key in stars:
        return [k for k in stars if k != key]
    if len(stars) >= MAX_STARS:
        return None
    return stars + [key]


@dataclass
class Starred:
    """A starred number on the Overview: its value, or why there is none (a short note under
    it and a tooltip), never a bare dash."""
    key: str
    label: str
    text: str
    note: str = ""
    tip: str = ""


def starred(rows: list[StatRow], stars: list[str], stored: dict | None = None,
            metrics: dict | None = None, skill_flags=None, skill: str = "",
            main_skill: str = "") -> list[Starred]:
    """The Overview's starred numbers, in the order starred. A fire or cold maximum hit
    shown as PoB's "Elemental Max Hit" shows that row. One All stats doesn't list says why:
    0 for this build, not given for this skill, or known after Recalculate."""
    cat = catalogue()
    by_key = {r.key: r for r in rows}
    out = []
    for key in stars:
        row = by_key.get(key)
        if row is None and key in ELEMENTAL:
            merged = by_key.get("LightningMaximumHitTaken")
            row = merged if merged is not None and merged.label == ELEMENTAL_LABEL else None
        n = cat.get(key)
        if n is None:
            continue
        if row is not None and not row.pending:
            out.append(Starred(key, row.label, row.text()))
        elif row is not None:
            out.append(Starred(key, row.label, "—", "after Recalculate",
                               pending_tip(row, skill, main_skill)))
        else:
            out.append(_absent(n, stored, metrics, skill_flags, skill))
    return out


def pending_tip(row: StatRow, skill: str = "", main_skill: str = "") -> str:
    if row.why == SKILL:
        return (f"The PoB file stores it for {main_skill or 'its main skill'}, not for "
                f"{skill or 'the DPS skill chosen here'}: Recalculate asks Path of Building.")
    return CALCS_TIP


def _absent(n: Number, stored, metrics, skill_flags, skill: str) -> Starred:
    fresh = metrics is not None
    source = (metrics if fresh else stored) or {}
    value = _num(source.get(n.key))
    flags = set(skill_flags) if isinstance(skill_flags, (list, tuple)) else None
    if fresh and n.flags and flags is not None and not flags & set(n.flags):
        return Starred(n.key, n.label, "—", "not for this skill",
                       f"Path of Building doesn't give {n.label} for "
                       f"{skill or 'this skill'} (its sidebar hides it for this kind of skill).")
    if value is None:
        if fresh:
            return Starred(n.key, n.label, "—", "not given",
                           f"Path of Building gives no {n.label} for this build.")
        return Starred(n.key, n.label, "—", "after Recalculate",
                       f"The PoB file has no {n.label} for this build: Recalculate asks "
                       "Path of Building.")
    return Starred(n.key, n.label, n.text(0.0), "none in this build",
                   f"Path of Building calculates {n.label} as 0 for this build: nothing in "
                   "it gives any.")


SET_NAMES = {1: "I", 2: "II", 3: "III"}
SET_TIP = ("Path of Building stores and calculates the numbers with the weapon set active in "
           "its file only, so they don't follow the weapon set shown on the left.")


def set_name(n: int) -> str:
    return SET_NAMES.get(n, "I")


def weapon_note(numbers_set: int, shown_set: int) -> str:
    """'' while the page shows the weapon set the numbers are for (PoB stores and
    recalculates the build with the set active in its file only, so the numbers never
    follow the page's Weapon set I / II); else a warning naming both."""
    if shown_set in (1, 2, 3) and shown_set != numbers_set:
        return (f"These are weapon set {set_name(numbers_set)}'s numbers (active in the PoB "
                f"file), not set {set_name(shown_set)}'s shown on the left.")
    return ""
