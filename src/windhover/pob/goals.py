"""What counts for the build in the upgrade search (v0.47.0, the maintainer's prompt of 2026-12-09,
Part 3). No Qt.

PoB's DPS and EHP are not always the truth for a build (a damage loop that ramps up, recoup
that makes it tougher than EHP says), so the user chooses what counts:

- **Goal:** DPS, EHP, both (the Build page's Balanced rule: % DPS + 0.5 × % EHP), or
  Custom: up to four of PoB's numbers (data/pob_stats.json, `goal`), each with an
  importance (low 0.5, normal 1, high 2). A custom goal's gain is the weighted sum of each
  number's change in % of its value before (sign turned for "lower is better" numbers); a
  number that was 0 before counts its change as 100 % per unit of its own size, at most
  ±100 % (it can't be put in % of 0).
- **Never drop below:** a minimum for any of these numbers ("at most" for lower-is-better
  ones); an item that breaks one is marked with the reason and sorted to the bottom, never
  hidden.
- **Always search for:** trade stats the user adds themselves, which are always required in
  the search and count even when PoB sees no gain.

Saved per build in the settings (`Settings.upgrade_goals`, keyed by the build file's
path), never in the database.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .numbers import Catalogue, Number, catalogue, value_of

MODES = ("dps", "ehp", "both", "custom")
MODE_LABELS = {"dps": "DPS", "ehp": "EHP", "both": "DPS and EHP", "custom": "Custom"}
IMPORTANCE = ("low", "normal", "high")
BALANCED_EHP_WEIGHT = 0.5
"""'Both': the Build page's Balanced rule (data/pob.json ranking.balanced_ehp_weight)."""


@dataclass
class Part:
    key: str
    importance: str = "normal"


@dataclass
class Floor:
    key: str
    value: float


@dataclass
class AlwaysStat:
    id: str           # the trade stat id
    text: str         # the site's text ('+# to maximum Life')
    min: float | None = None
    must: bool = True
    """Must-have (v0.48.1): always in the search with its minimum. Off: one of the "at
    least N" group with the ticked stats. New and older saved stats start as must-have."""


@dataclass
class Goal:
    mode: str = "both"
    parts: list[Part] = field(default_factory=list)
    floors: list[Floor] = field(default_factory=list)
    always: list[AlwaysStat] = field(default_factory=list)

    # ---- settings ----

    def to_dict(self) -> dict:
        return {"mode": self.mode,
                "parts": [{"key": p.key, "importance": p.importance} for p in self.parts],
                "floors": [{"key": f.key, "value": f.value} for f in self.floors],
                "always": [{"id": a.id, "text": a.text, "min": a.min, "must": a.must}
                           for a in self.always]}

    @classmethod
    def from_dict(cls, data, numbers: Catalogue | None = None) -> "Goal":
        """A goal from the settings; anything unknown or malformed is left out (a number the
        list no longer has, an importance that isn't one, more than four parts)."""
        numbers = numbers or catalogue()
        goal = cls()
        if not isinstance(data, dict):
            return goal
        if data.get("mode") in MODES:
            goal.mode = data["mode"]
        for p in data.get("parts") or []:
            if isinstance(p, dict) and _goal_number(numbers, p.get("key")) \
                    and len(goal.parts) < numbers.max_custom \
                    and all(x.key != p["key"] for x in goal.parts):
                goal.parts.append(Part(p["key"], p.get("importance") if p.get("importance")
                                       in IMPORTANCE else "normal"))
        for f in data.get("floors") or []:
            if isinstance(f, dict) and _goal_number(numbers, f.get("key")) \
                    and isinstance(f.get("value"), (int, float)) \
                    and all(x.key != f["key"] for x in goal.floors):
                goal.floors.append(Floor(f["key"], float(f["value"])))
        for a in data.get("always") or []:
            if isinstance(a, dict) and isinstance(a.get("id"), str) and "." in a["id"] \
                    and all(x.id != a["id"] for x in goal.always):
                low = a.get("min")
                goal.always.append(AlwaysStat(a["id"], str(a.get("text") or a["id"]),
                                              float(low) if isinstance(low, (int, float))
                                              else None, a.get("must") is not False))
        if goal.mode == "custom" and not goal.parts:
            goal.mode = "both"
        return goal

    # ---- words ----

    def summary(self, numbers: Catalogue | None = None) -> str:
        """The one short line: 'Goal: DPS and EHP · never below 40,000 EHP · +1 always'."""
        numbers = numbers or catalogue()
        if self.mode == "custom":
            names = []
            for p in self.parts:
                n = numbers.get(p.key)
                word = {"low": " (low)", "high": " (high)"}.get(p.importance, "")
                names.append((n.label if n else p.key) + word)
            head = "Goal: " + ", ".join(names)
        else:
            head = "Goal: " + MODE_LABELS[self.mode]
        bits = [head]
        if self.floors:
            first = self.floors[0]
            n = numbers.get(first.key)
            word = "above" if n and n.lower else "below"
            text = f"never {word} {n.text(first.value) if n else first.value} " \
                   f"{n.label if n else first.key}"
            if len(self.floors) > 1:
                text += f" (+{len(self.floors) - 1} more)"
            bits.append(text)
        musts = sum(1 for a in self.always if a.must)
        if musts:
            bits.append(f"{musts} always searched")
        if len(self.always) > musts:        # not must-have: counted with the ticked stats
            bits.append(f"{len(self.always) - musts} more to count")
        return " · ".join(bits)


def _goal_number(numbers: Catalogue, key) -> Number | None:
    n = numbers.get(key) if isinstance(key, str) else None
    return n if n is not None and n.goal else None


# ---- the gain ------------------------------------------------------------------------------

def pct_change(number: Number | None, before: float | None, after: float | None,
               of_after: bool = False, base: float | None = None) -> float:
    """The change in % of the value before (`of_after`: of the value after, v0.74.8;
    `base`: of this value, v1.0.0.12: the build as it is now), turned for lower-is-better
    numbers; 0 when PoB has neither value. From 0 the change counts 100 % per unit, at
    most ±100 %."""
    if before is None and after is None:
        return 0.0
    before, after = before or 0.0, after or 0.0
    if base is None:
        base = after if of_after else before
    if abs(base) < 1e-9:
        value = max(-100.0, min(100.0, (after - before) * 100.0))
    else:
        value = (after - before) / abs(base) * 100.0
    return -value if number is not None and number.lower else value


@dataclass
class Measure:
    """PoB's numbers for the build before and with one change (a mod, a listing)."""
    before: dict
    after: dict
    dps_before: float = 0.0
    dps_after: float = 0.0
    of_after: bool = False
    """The change in % of the numbers after, not before (v0.74.8, Keep: "before" is the
    item without a line, "after" the item as worn, and a loss is a share of what the
    build has now: a line that halves DPS loses 50 %, not 100 %)."""
    base: dict | None = None
    dps_base: float | None = None
    """The build as it is now (v1.0.0.12, Add): a suggested stat is measured on a plain copy
    of the slot's item ("before") and on it with the line ("after"), and its gain is that
    difference in % of the build *as worn* (`base`, `dps_base`), the scale Keep and every
    listing use. Before, it was in % of the build with the bare item: on a weapon that
    build has a fraction of the DPS, so Add's numbers, and Best mix's weights from them,
    were several times Keep's for the same change. None: in % of "before" (or "after")."""

    def dps_pct(self) -> float:
        base = self.dps_after if self.of_after else self.dps_before
        if self.dps_base is not None and abs(self.dps_base) >= 1e-9:
            base = self.dps_base
        if abs(base) < 1e-9:
            return 0.0
        return (self.dps_after - self.dps_before) / abs(base) * 100.0

    def pct(self, key: str, numbers: Catalogue | None = None) -> float:
        numbers = numbers or catalogue()
        n = numbers.get(key)
        if n is None:
            return pct_change(None, self.before.get(key), self.after.get(key), self.of_after,
                              self._base_of(self.base.get(key) if self.base else None))
        return pct_change(n, value_of(n, self.before), value_of(n, self.after),
                          self.of_after,
                          self._base_of(value_of(n, self.base) if self.base else None))

    @staticmethod
    def _base_of(value) -> float | None:
        """The build's own value as the base, when PoB has one that a % can be taken of."""
        if isinstance(value, (int, float)) and not isinstance(value, bool) \
                and abs(value) >= 1e-9:
            return float(value)
        return None


def gain(goal: Goal, measure: Measure, numbers: Catalogue | None = None) -> float:
    """The goal's gain in % points: DPS %, EHP %, % DPS + 0.5 × % EHP, or the weighted sum
    of the custom numbers' % changes."""
    numbers = numbers or catalogue()
    if goal.mode == "dps":
        return measure.dps_pct()
    if goal.mode == "ehp":
        return measure.pct("TotalEHP", numbers)
    if goal.mode == "custom" and goal.parts:
        return sum(numbers.importance.get(p.importance, 1.0) * measure.pct(p.key, numbers)
                   for p in goal.parts)
    return measure.dps_pct() + BALANCED_EHP_WEIGHT * measure.pct("TotalEHP", numbers)


def gain_bounded(goal: Goal, measure: Measure, plain: Measure, groups,
                 numbers: Catalogue | None = None) -> tuple[float, bool]:
    """gain(), with each of the goal's numbers in `groups` (the number groups of
    data/pob_stats.json: the defensive ones) counted at the smaller of its change in
    `measure` and in `plain`, never below 0; the DPS and every other number stay
    `measure`'s. Answers (the gain, whether a number was lowered).

    v1.0.0.18 (the maintainer's prompt of 2026-12-14): a suggested line measured on top of the worn
    armour piece (`measure`) is multiplied by that item's own Armour, Evasion and Energy
    Shield; a replacement rarely has as much (Morior Invictus). `plain`: the same line on a
    plain copy of the base, which every replacement of that base reaches."""
    numbers = numbers or catalogue()
    lowered = False

    def part(key: str) -> float:
        nonlocal lowered
        on_top = measure.pct(key, numbers)
        n = numbers.get(key)
        if n is None or n.group not in groups or on_top <= 0:
            return on_top
        low = max(0.0, plain.pct(key, numbers))
        if low < on_top - 1e-9:
            lowered = True
            return low
        return on_top

    if goal.mode == "dps":
        value = measure.dps_pct()
    elif goal.mode == "ehp":
        value = part("TotalEHP")
    elif goal.mode == "custom" and goal.parts:
        value = sum(numbers.importance.get(p.importance, 1.0) * part(p.key)
                    for p in goal.parts)
    else:
        value = measure.dps_pct() + BALANCED_EHP_WEIGHT * part("TotalEHP")
    return value, lowered


def broken_floors(goal: Goal, after: dict, numbers: Catalogue | None = None) -> list[str]:
    """The 'Never drop below' rules a result breaks, as reasons: 'Fire Max Hit 9,850, below
    10,000'. A number PoB doesn't deliver breaks nothing."""
    numbers = numbers or catalogue()
    out = []
    for floor in goal.floors:
        n = numbers.get(floor.key)
        if n is None:
            continue
        value = value_of(n, after)
        if value is None:
            continue
        # as much as the rule's field rounds (6 decimals, whole from a million up): a rule
        # at the build's own value isn't broken by an item that changes nothing
        slack = 0.5 if abs(floor.value) >= 1e6 else 1e-6
        if (n.lower and value > floor.value + slack) or (not n.lower
                                                         and value < floor.value - slack):
            word = "above" if n.lower else "below"
            out.append(f"{n.label} {n.text(value)}, {word} {n.text(floor.value)}")
    return out


def default_floor(key: str, metrics: dict, numbers: Catalogue | None = None) -> float | None:
    """A new rule's value: the build's current value (the maintainer's wish)."""
    numbers = numbers or catalogue()
    n = numbers.get(key)
    return value_of(n, metrics) if n is not None else None
