"""The Build page's upgrade search (v0.47.0, the maintainer's prompt of 2026-12-09): which stats help
a slot most, and how the trade listings found rank for the build. No Qt, no network.

**Which stats help (Part 4).** The mods a slot's kind of item can roll come from the
bundled regex data (data/regex_own/Item.json, the item classes' prefixes and suffixes with their
tiers); hybrid mods (two lines) are left out, their parts are mods of their own, and the
local defence mods only where the base has that defence (data/upgrade_search.json
`local_defences`). Each mod is measured with a **typical roll** (the middle of the tier at
3/4 of its tiers) by Path of Building: a plain copy of the slot's item (its base type, item
level and implicits, nothing else) once alone and once with that one line, in the same side
calculation as the comparison (pob/lua/bridge.lua `probe`). The measurements are kept until
the build changes, so another goal only ranks them again. Only mods with a **certain** trade
stat id are offered (one stat, found by a verified rule, the value read the same way); the
rest are listed with the reason.

A resistance the plain item leaves below its cap, and an attribute requirement it leaves
unmet, count beside the goal (2 per point of resistance, 100 for a whole requirement: the
Build page's best-slot penalties); over the cap they count nothing.

**The listings (Part 5).** Each listing's gain for the goal, the "Never drop below" rules it
breaks (marked, sorted to the bottom), and its **value**: the gain per unit of the
exchange's primary currency (divine orbs normally). A gain under 1 % gets no value, and a
price below a tenth of the median price of the upgrades shown counts as that tenth, so a
tiny gain on a very cheap item doesn't win by itself (data/upgrade_search.json `value`).
"""
from __future__ import annotations

import json
import math
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from ..config.paths import DATA_DIR
from .builds import slot_weapon_set
from .goals import Goal, Measure, broken_floors, gain, gain_bounded
from .numbers import Catalogue, catalogue

ROOT = DATA_DIR.parent   # the source tree or the exe's bundle (config/paths.py)
DATA = ROOT / "data" / "upgrade_search.json"
ITEM_MODS = ROOT / "data" / "regex_own" / "Item.json"
ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")
ATTRIBUTES = (("Str", "Strength"), ("Dex", "Dexterity"), ("Int", "Intelligence"))
ARMOUR_CLASSES = frozenset({"Helmets", "Body Armours", "Gloves", "Boots", "Shields", "Foci",
                            "Bucklers"})


# ---- rules -----------------------------------------------------------------------------------

@dataclass
class UpgradeRules:
    pob_types: dict = field(default_factory=dict)
    gear_slots: tuple = ()
    jewels: bool = True
    empty_types: dict = field(default_factory=dict)
    local_defences: dict = field(default_factory=dict)
    typical_share: float = 0.75
    minimum_below: int = 2
    tick: int = 6
    tick_min_gain: float = 0.1
    resist_per_point: float = 2.0
    attribute_requirement: float = 100.0
    count_max: int = 3
    value_min_gain: float = 1.0
    value_floor_share: float = 0.1
    batch: int = 12
    mix_max_filters: int = 35
    mix_max_rows: int = 10
    short_names: tuple = ()
    more_without_upgrade: int = 3
    minimum_classes: tuple = ()
    life_lines: tuple = ()
    socket_classes: tuple = ()
    keep_must_loss: float = 2.0
    keep_must_max: int = 3
    keep_minimum_share: float = 0.8
    weapon_classes: tuple = ()
    weapon_lines: dict = field(default_factory=dict)
    weapon_dps_share: float = 0.8
    """v1.0.0.10: an attack weapon's DPS minimum is this share of the worn weapon's physical +
    elemental DPS (a wide net: PoB judges every listing afterwards)."""
    plain_bound_groups: tuple = ("armour", "max_hits", "pools")
    """v1.0.0.18: the number groups (data/pob_stats.json) an armour piece's own local
    defences multiply: on such a piece a suggested line counts for these numbers no more
    than on a plain copy of the base (goals.gain_bounded)."""


_RULES: UpgradeRules | None = None


def rules(path: Path = DATA) -> UpgradeRules:
    global _RULES
    if _RULES is not None and path == DATA:
        return _RULES
    d = json.loads(path.read_text(encoding="utf-8"))
    strip = lambda m: {k: v for k, v in m.items() if not k.startswith("_")}   # noqa: E731
    r = UpgradeRules(
        pob_types=strip(d["pob_types"]), gear_slots=tuple(d["slots"]["gear"]),
        jewels=bool(d["slots"].get("jewels", True)), empty_types=strip(d["empty_slot_types"]),
        local_defences=strip(d["local_defences"]),
        typical_share=float(d["roll"]["typical_tier_share"]),
        minimum_below=int(d["roll"]["minimum_tiers_below"]),
        tick=int(d["ranking"]["tick"]), tick_min_gain=float(d["ranking"]["tick_min_gain"]),
        resist_per_point=float(d["ranking"]["resist_per_point"]),
        attribute_requirement=float(d["ranking"]["attribute_requirement"]),
        count_max=int(d["ranking"]["count_max"]),
        value_min_gain=float(d["value"]["min_gain_percent"]),
        value_floor_share=float(d["value"]["floor_share"]), batch=int(d.get("batch", 12)),
        mix_max_filters=int(d["mix"]["max_filters"]), mix_max_rows=int(d["mix"]["max_rows"]),
        short_names=tuple((str(a), str(b)) for a, b in d["mix"]["short_names"]))
    r.more_without_upgrade = int((d.get("results") or {}).get("more_without_upgrade", 3))
    r.minimum_classes = tuple((d.get("minimums") or {}).get("classes") or ())
    r.life_lines = tuple((d.get("minimums") or {}).get("life_lines") or ())
    groups = (d.get("minimums") or {}).get("plain_bound_groups")
    if isinstance(groups, list):
        r.plain_bound_groups = tuple(str(g) for g in groups)
    r.socket_classes = tuple((d.get("sockets") or {}).get("classes") or ())
    keep = d.get("keep") or {}
    r.keep_must_loss = float(keep.get("must_loss", r.keep_must_loss))
    r.keep_must_max = int(keep.get("must_max", r.keep_must_max))
    r.keep_minimum_share = float(keep.get("minimum_share", r.keep_minimum_share))
    weapon = d.get("weapon_totals") or {}
    r.weapon_classes = tuple(weapon.get("classes") or ())
    r.weapon_lines = {k: tuple(v) for k, v in (weapon.get("lines") or {}).items()
                      if not k.startswith("_")}
    share = weapon.get("dps_share", r.weapon_dps_share)
    if isinstance(share, (int, float)) and not isinstance(share, bool) and 0 < share <= 1:
        r.weapon_dps_share = float(share)
    if path == DATA:
        _RULES = r
    return r


def item_class(pob_type: str, sub_type: str = "", base_name: str = "",
               upgrade_rules: UpgradeRules | None = None) -> str | None:
    """The game's item class of one of PoB's bases ('Gloves', 'Quarterstaves', 'Bucklers')."""
    r = upgrade_rules or rules()
    if pob_type == "Shield" and "Buckler" in base_name:
        return "Bucklers"
    if sub_type and f"{pob_type}/{sub_type}" in r.pob_types:
        return r.pob_types[f"{pob_type}/{sub_type}"]
    return r.pob_types.get(pob_type)


def defences_of(armour: dict) -> frozenset[str]:
    """'Armour', 'Evasion', 'EnergyShield' a base has (PoB's base data)."""
    names = {"Armour": "Armour", "ArmourBase": "Armour", "Evasion": "Evasion",
             "EvasionBase": "Evasion", "EnergyShield": "EnergyShield",
             "EnergyShieldBase": "EnergyShield"}
    return frozenset(names[k] for k, v in (armour or {}).items() if k in names and v)


def empty_slot_base(slot: str, bases: dict, level: int, defence: str = "EnergyShield",
                    upgrade_rules: UpgradeRules | None = None) -> str | None:
    """A plain base for an empty slot from PoB's own bases: the slot's type (armour of the
    build's larger defence), the highest level requirement the character meets, else the
    lowest. None for weapon and jewel slots (the build chooses those)."""
    r = upgrade_rules or rules()
    wanted = r.empty_types.get(slot)
    if not wanted:
        return None
    pool = [b for b in bases.values() if b.type == wanted
            and (wanted not in ("Helmet", "Body Armour", "Gloves", "Boots")
                 or b.sub_type == {"EnergyShield": "Energy Shield"}.get(defence, defence))]
    if not pool:
        return None
    level_of = lambda b: int((b.req or {}).get("level") or 0)   # noqa: E731
    fitting = [b for b in pool if level_of(b) <= max(1, level)]
    pick = (max(fitting, key=lambda b: (level_of(b), b.name)) if fitting
            else min(pool, key=lambda b: (level_of(b), b.name)))
    return pick.name


# ---- the mods a slot can roll ----------------------------------------------------------------

_POOL: dict[str, list[dict]] | None = None


def mod_pool(item_cls: str, path: Path = ITEM_MODS) -> list[dict]:
    """The bundled data's prefixes and suffixes of an item class (read once)."""
    global _POOL
    if _POOL is None:
        pool: dict[str, list[dict]] = {}
        for entry in json.loads(path.read_text(encoding="utf-8")):
            mods = []
            for group in entry.get("categoryRegex") or []:
                if group.get("category") in ("prefix", "suffix"):
                    mods += group.get("modifiers") or []
            pool[entry.get("basetype")] = mods
        _POOL = pool
    return list(_POOL.get(item_cls) or [])


_TIER_NUMBER = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(-?\d+(?:\.\d+)?)")


def tier_ranges(name: str) -> list[tuple[float, float]]:
    """'Adds (6-8) to (10-13) Fire damage' -> [(6, 8), (10, 13)]; a fixed number is (n, n)."""
    out = []
    for m in _TIER_NUMBER.finditer(name):
        if m.group(3) is not None:
            v = float(m.group(3))
            out.append((v, v))
        else:
            out.append((float(m.group(1)), float(m.group(2))))
    return out


def _round(value: float, decimals: bool) -> float:
    if decimals:
        return round(value, 1)
    return float(math.floor(value + 0.5))


def _fill(template: str, numbers) -> str:
    """'+# to maximum Life' with (127,) -> '+127 to maximum Life'."""
    parts = template.split("#")
    out = parts[0]
    for i, rest in enumerate(parts[1:]):
        n = numbers[i] if i < len(numbers) else 0
        out += (f"{n:g}" if n != int(n) else str(int(n))) + rest
    return out


@dataclass
class Candidate:
    template: str                 # poe2.re's text with '#' ('+# to maximum Life')
    affix: str                    # 'prefix' or 'suffix'
    text: str = ""                # the typical roll's line ('+127 to maximum Life')
    typical: tuple = ()           # the typical roll's numbers
    minimum: float | None = None  # the search's minimum (the trade value), well below the best
    best: float | None = None     # the best roll's trade value
    stat_id: str = ""
    stat_text: str = ""
    problem: str = ""             # why it isn't offered ('' = offered)
    typical_value: float | None = None
    """The typical roll's value as the trade site counts it (v0.51.0, Best mix: the gain
    per point is the measured gain divided by this); None for a stat searched for being
    there at all."""
    value_slots: tuple | None = None
    """Which of the line's numbers the trade site's value is made of (the matched stat's
    `value_slots`; () = none, None = all): a current item's line is read the same way
    (v0.63.0, Keep)."""

    @property
    def key(self) -> str:
        return f"{self.affix}|{self.template}"


def _trade_value(numbers, slots) -> float | None:
    if not numbers:
        return None
    picked = [numbers[i] for i in slots] if slots else list(numbers)
    return sum(picked) / len(picked) if picked else None


def candidates(item_cls: str, defences: frozenset[str], stats,
               upgrade_rules: UpgradeRules | None = None,
               jewel_rolls: dict | None = None, jewel_type: str = "") -> list[Candidate]:
    """Every prefix and suffix the class can roll, with its typical roll, search minimum and
    trade stat. `stats` is the downloaded trade stat list (pricing.stat_match.TradeStats) or
    None (then nothing is offered: 'no trade stat list'). Those with a `problem` aren't
    offered (the report lists them).

    Jewels (v0.68.0): the bundled list is one for every jewel type (and mixes the Time-Lost
    jewels' smaller tiers into a mod's tiers), so `jewel_rolls` ((affix, template) -> the
    roll ranges this type rolls, pob/jewel_mods.rolls) keeps the type's own stats with
    their own ranges: a stat this type can't roll is left out; one PoB doesn't list is
    uncertain, left out and listed (its problem says so); without PoB's data every jewel
    stat is uncertain."""
    from ..items.parser import parse_stat_line
    r = upgrade_rules or rules()
    out: list[Candidate] = []
    seen: set[str] = set()
    for mod in mod_pool(item_cls):
        template = str(mod.get("desc") or "")
        affix = "prefix" if str(mod.get("affixtype")).upper() == "PREFIX" else "suffix"
        cand = Candidate(template, affix)
        if not template or cand.key in seen:
            continue
        seen.add(cand.key)
        tier_names = [a.get("name") or "" for a in mod.get("affixes") or []]
        if "|" in template:
            joined = template.replace("|", " ")
            if stats is None or stats.match(joined, affix, item_cls) is None:
                continue   # a hybrid: two lines, its parts are mods of their own
            template = cand.template = joined   # one stat over two lines (1.0.16.44)
            tier_names = [name.replace("|", " ") for name in tier_names]
        if item_cls == "Jewels":
            rolls = None if jewel_rolls is None else jewel_rolls.get((affix, template))
            if rolls is not None and not rolls:
                continue   # PoB's data: this jewel type can't roll it
            if rolls:
                tier_names = sorted(rolls, key=lambda t: [lo for lo, _hi in tier_ranges(t)])
            if rolls is None:
                cand.problem = (f"uncertain: Path of Building's jewel data doesn't say whether "
                                f"{jewel_type or 'this jewel'} can roll it")
                out.append(cand)
                continue
        need = r.local_defences.get(template)
        if need is not None and item_cls in ARMOUR_CLASSES and not set(need) <= set(defences):
            continue   # a local defence this base doesn't have: it can't roll here
        tiers = [tier_ranges(name) for name in tier_names]
        tiers = [t for t in tiers if t and len(t) == template.count("#")]
        if not tiers:
            cand.problem = "no roll range in the data"
            out.append(cand)
            continue
        decimals = any(lo != int(lo) or hi != int(hi) for t in tiers for lo, hi in t)
        top = len(tiers) - 1
        typical_at = int(math.floor(r.typical_share * top + 0.5))
        typical = tuple(_round((lo + hi) / 2, decimals) for lo, hi in tiers[typical_at])
        floor_at = max(0, typical_at - r.minimum_below)
        cand.typical = typical
        cand.text = _fill(template, typical)
        line = parse_stat_line(cand.text)
        if stats is None:
            cand.problem = "no trade stat list (Settings → Update trade data)"
            out.append(cand)
            continue
        match = stats.match(line.template, affix, item_cls, line.values)
        if match is None:
            cand.problem = "no trade stat known for it"
        elif match.ids:
            cand.problem = "its text fits several trade stats"
        elif not match.verified:
            cand.problem = f"its trade stat was found by an unverified rule ({match.rule})"
        elif match.negate:
            cand.problem = "the site counts it the other way round ('reduced')"
        elif match.const_value is not None:
            cand.problem = "the site writes its number as a word"
        else:
            cand.stat_id, cand.stat_text = match.id, match.text
            slots = match.value_slots
            cand.value_slots = slots
            if slots == ():
                cand.minimum = cand.best = None   # searched for presence
            else:
                cand.typical_value = _trade_value(list(typical), slots)
                cand.minimum = _trade_value([lo for lo, _hi in tiers[floor_at]], slots)
                cand.best = _trade_value([hi for _lo, hi in tiers[-1]], slots)
                if cand.minimum is not None and not decimals:
                    cand.minimum = float(math.floor(cand.minimum))
        out.append(cand)
    return out


# ---- the stat ranking ------------------------------------------------------------------------

@dataclass
class StatResult:
    candidate: Candidate
    measure: Measure
    counted: bool = True
    """False when PoB reads the line but doesn't calculate it."""
    gain: float = 0.0
    need: float = 0.0
    note: str = ""
    score: float = 0.0
    kind: str = "add"
    """'add' (a suggested stat), 'explicit' or 'rune' (a line of the current item: Keep)."""
    bare: Measure | None = None
    """A suggested stat measured on the item as worn (v1.0.0.16): its measurement on the plain
    copy, which still says what the line covers of a missing resistance or requirement (a
    replacement doesn't bring the worn item's resistances). None: `measure` is the plain
    copy's (an empty slot, a line one of the item's totals searches, an older worker)."""
    on_worn: bool = False
    """`measure` is "the item as worn" against "the item as worn with this line on top"."""
    plain_bound: bool = False
    """The slot's item is an armour piece with local defences (v1.0.0.18, plain_bound()): the
    defensive part of this suggested line's gain is bounded by its measurement on the plain
    copy (`bare`), because the worn item's own defences multiply it."""
    on_top: float | None = None
    """For the goal ranked last: the gain exactly as measured (on the item as worn when
    `on_worn`), before the plain copy's bound; None before any ranking."""
    limited: bool = False
    """For the goal ranked last: the plain copy's bound lowered `gain` visibly below `on_top`."""
    cap: "Cap | None" = None
    """A line of the current item: where more of it stops helping, when Path of Building
    shows such a point (cap_search); None otherwise."""
    capped: bool = False
    """For the goal ranked last: the line is at its cap (mark_caps): more of it adds nothing,
    less of it loses. Searched as a floor at `cap.value`, never weighted."""


@dataclass
class Cap:
    """Where a line of the worn item stops helping (v1.0.0.16, the maintainer's decision of
    2026-12-11): found with Path of Building, never from a list."""
    value: float
    """The least value (as the trade site counts the line) that still reaches the cap."""
    text: str = ""
    """The line at that value ('+7.04% to Critical Hit Chance')."""
    metrics: tuple = ()
    """PoB's numbers that more of the stat no longer moves and less of it does."""


def needs(candidate: Candidate, plain: dict, after: dict,
          upgrade_rules: UpgradeRules | None = None) -> tuple[float, str]:
    """(the extra worth, a note) of covering what the plain item leaves missing: resistance
    below its cap, an attribute requirement; 'already at the cap' for a resistance that
    can't help."""
    r = upgrade_rules or rules()
    worth, notes = 0.0, []
    for elem in ELEMENTS:
        before = float(plain.get(f"Missing{elem}Resist") or 0)
        now = float(after.get(f"Missing{elem}Resist") or 0)
        if before - now > 0.5:
            covered = before - now
            worth += r.resist_per_point * covered
            notes.append(f"covers {covered:.0f} of {before:.0f} % missing {elem.lower()} "
                         "resistance")
    if not notes and "Resistance" in candidate.template:
        notes.append("your resistances are at the cap without it")
    for key, name in ATTRIBUTES:
        missing = float(plain.get(f"Req{key}") or 0) - float(plain.get(key) or 0)
        if missing > 0.5:
            added = float(after.get(key) or 0) - float(plain.get(key) or 0)
            if added > 0.5:
                covered = min(missing, added)
                worth += r.attribute_requirement * covered / missing
                notes.append(f"covers {covered:.0f} of {missing:.0f} missing {name}")
    return worth, "; ".join(notes)


def measure_of(build: dict, point: dict, now: dict | None = None) -> Measure:
    """A Measure from the probe's 'plain' (or 'build') and one line's answer; `now`
    (v1.0.0.12): the build as it is, the base its % are taken of."""
    measure = Measure(build.get("metrics") or {}, point.get("metrics") or {},
                      float((build.get("dps") or {}).get("after") or 0),
                      float((point.get("dps") or {}).get("after") or 0))
    if now and isinstance(now.get("metrics"), dict) and now["metrics"]:
        measure.base = now["metrics"]
        dps = (now.get("dps") or {}).get("after")
        measure.dps_base = float(dps) if isinstance(dps, (int, float)) and dps else None
    return measure


def build_now(probe: dict) -> dict | None:
    """The build as it is now in a probe's answer: with the worn item measured the way the
    lines are ("keepBase", Keep's own base), else the loaded build ("build": an empty slot,
    a probe without Keep). None when the probe has neither."""
    for key in ("keepBase", "build"):
        entry = probe.get(key)
        if isinstance(entry, dict) and entry.get("metrics"):
            return entry
    return None


def left_to_total(template: str, item_cls: str, defences=(),
                  upgrade_rules: UpgradeRules | None = None) -> bool:
    """An armour or jewellery line one of the item's totals searches (a local defence, life:
    covered_by): it stays with its total and keeps the plain copy's measurement (v1.0.0.16,
    the maintainer's decision of 2026-12-11). Put on top of a worn item with a huge local line
    (Morior Invictus, 458 % increased defences) "+221 to Evasion Rating" read +24 % against
    +3.5 % on a typical rare. An attack weapon's lines are never left: they are weighted."""
    r = upgrade_rules or rules()
    return item_cls not in r.weapon_classes and bool(covered_by(template, item_cls, defences, r))


def plain_bound(item_cls: str, defences=(), upgrade_rules: UpgradeRules | None = None) -> bool:
    """The slot's item has local defences of its own (an armour piece, shield or focus: the
    classes with defence totals, on a base that has a defence), so they multiply every
    defensive line put on top of it (v1.0.0.18, the maintainer's prompt of 2026-12-14). Measured
    with Path of Building on a copy of the user's build, goal DPS and EHP: "+41% of Armour
    also applies to Elemental Damage" +5.78 on top of Morior Invictus (458 % increased
    defences), +0.92 on a typical rare of the base, +0.18 on the plain copy; "Gain
    Deflection Rating equal to 22% of Evasion Rating" +4.86 / +1.68 / +0.99. The safe side:
    such a line never counts for more than on the plain copy, which every replacement of
    that base reaches; it can then be under-weighted (a rare worn, a rare wanted), never
    over-weighted. Jewellery has no local defences and attack weapons are weighted by their
    own lines: both keep the measurement on the item as worn."""
    r = upgrade_rules or rules()
    return item_cls in r.minimum_classes and bool(defences)


PLAIN_BOUND_NOTE = "counted as on a plain base"
PLAIN_BOUND_SHOWN = 0.05
"""The note is shown when the bound lowers the gain by at least this (the shown precision)."""


def stat_results(cands: list[Candidate], probe: dict, item_cls: str = "",
                 defences=()) -> list[StatResult]:
    """The probe's answer for the offered candidates (in the order they were sent).

    v1.0.0.16 (the maintainer's decision of 2026-12-11, docs/plan-find-upgrades.md section 8): a
    line's gain is what it adds **to the item as worn, put on top of it** ("worn" → the
    line's "worn"), in % of the build as it is now: Keep's own context, so a stat has one
    weight whether the item has it (taken away) or not (added). The plain copy (v1.0.0.12)
    lacked the item's other lines, quality and runes, which multiply a weapon's lines: every
    gain was too small, by another factor per stat. The plain copy's measurement stays as
    `bare` (what the line covers of a missing resistance or requirement), and stays the
    gain itself for a line one of the item's totals searches (left_to_total), for an empty
    slot and for an answer without the worn measurement.

    v1.0.0.18: on an armour piece (plain_bound) a line measured on the worn item is marked
    `plain_bound`: rank_stats then counts its defensive numbers at the smaller of the two
    measurements."""
    plain = probe.get("plain") or {}
    now = build_now(probe)
    bound = plain_bound(item_cls, defences)
    worn = probe.get("worn")
    worn = worn if isinstance(worn, dict) and worn.get("metrics") else None
    out = []
    for cand, answer in zip(cands, probe.get("lines") or []):
        if not isinstance(answer, dict) or answer.get("error"):
            out.append(StatResult(cand, Measure({}, {}), counted=False,
                                  note="Path of Building couldn't read this line"))
            continue
        res = StatResult(cand, measure_of(plain, answer, now),
                         counted=bool(answer.get("counted", True)))
        on = answer.get("worn")
        if worn is not None and isinstance(on, dict) and on.get("metrics") \
                and not left_to_total(cand.template, item_cls, defences):
            res.bare, res.measure, res.on_worn = res.measure, measure_of(worn, on), True
            res.plain_bound = bound
        out.append(res)
    return out


def rank_stats(results: list[StatResult], goal: Goal, numbers: Catalogue | None = None,
               upgrade_rules: UpgradeRules | None = None) -> list[StatResult]:
    """The stats best first for `goal` (no PoB: the kept measurements)."""
    numbers = numbers or catalogue()
    r = upgrade_rules or rules()
    for res in results:
        res.gain = gain(goal, res.measure, numbers) if res.counted else 0.0
        if abs(res.gain) < 1e-9:
            res.gain = 0.0
        res.on_top, res.limited = res.gain, False
        if res.counted and res.plain_bound and res.bare is not None and res.gain > 0:
            # an armour piece's own defences multiply the line (v1.0.0.18): its defensive
            # numbers count no more than on the plain copy of the base
            low, lowered = gain_bounded(goal, res.measure, res.bare, r.plain_bound_groups,
                                        numbers)
            if lowered:
                # said only when the shown number changes (one decimal: 0.05)
                res.limited = res.gain - low >= PLAIN_BOUND_SHOWN
                res.gain = 0.0 if abs(low) < 1e-9 else low
        plain = res.bare or res.measure     # what it covers: read on the plain copy
        res.need, note = (needs(res.candidate, plain.before, plain.after,
                                upgrade_rules) if res.counted else (0.0, ""))
        if not res.counted:
            note = "Path of Building doesn't calculate this line"
        elif res.limited:
            note = "; ".join(n for n in (note, PLAIN_BOUND_NOTE) if n)
        res.note = note
        res.score = res.gain + res.need
    return sorted(results, key=lambda r: (-r.score, r.candidate.template))


def default_ticks(ranked: list[StatResult], upgrade_rules: UpgradeRules | None = None) -> list[str]:
    """The keys ticked at first: the best few with a real gain."""
    r = upgrade_rules or rules()
    return [res.candidate.key for res in ranked if res.score >= r.tick_min_gain][:r.tick]


def default_count(ticked: int, upgrade_rules: UpgradeRules | None = None) -> int:
    """'At least N of the ticked stats': half of them rounded up, at most count_max, at
    least 1 (0 without ticks)."""
    r = upgrade_rules or rules()
    if ticked <= 0:
        return 0
    return max(1, min(r.count_max, math.ceil(ticked / 2)))


def count_plan(choice: int | None, group: int, musts: int,
               upgrade_rules: UpgradeRules | None = None) -> tuple[int, str]:
    """'At least N' for the count group (v0.48.1, "Must"): `group` ticked stats that aren't
    must-have, `musts` must-have ones (always searched, never counted). N is the user's
    choice (else the default), lowered to what the group has; the note says when the
    must-have stats made it lower or left no group."""
    want = choice if isinstance(choice, int) and choice >= 1 else default_count(group,
                                                                               upgrade_rules)
    if group <= 0:
        return 0, ("Every ticked stat is a must-have: all of them are required."
                   if musts else "")
    if want > group and musts:
        others = f"{group} other ticked stat" + ("s" if group != 1 else "")
        return group, f"At least {group}: the must-have stats leave {others}."
    return max(1, min(want, group)), ""


# ---- caps (v1.0.0.16) --------------------------------------------------------------------------
#
# A weighted sum can't say "enough": the worn spear's "+7.14% to Critical Hit Chance" just
# reaches 100 % critical hit chance, so taking it away halves the DPS (a large weight per
# point) while more of it adds nothing. Such a line is searched as a floor at the value that
# reaches the cap, without a weight (the maintainer's decision of 2026-12-11). The cap is found
# with Path of Building, never from a list: (1) the line is on the worn item and the probe
# measured the same stat put on top of it; (2) some of PoB's numbers move when the line is
# taken away and don't when more is added: those are at a cap; (3) the line's own numbers are
# walked down (swap_line) to the least value at which those numbers are still what they are
# now.

CAP_STEPS = 1024
"""The walk's finest step: the line's value in its own smallest unit, at most this many."""
CAP_GAIN = 0.005
"""More of the stat "adds nothing" for the goal below this many % points (shown as +0.0)."""
CAP_LOSS = 0.05
"""… and the line "loses" from this many % points on."""


def _figures(entry) -> dict:
    """An answer's numbers, PoB's own plus the chosen DPS."""
    out = {}
    if not isinstance(entry, dict):
        return out
    for key, value in (entry.get("metrics") or {}).items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = float(value)
    dps = (entry.get("dps") or {}).get("after")
    if isinstance(dps, (int, float)) and not isinstance(dps, bool):
        out["dps"] = float(dps)
    return out


def _same(a: float | None, b: float | None) -> bool:
    """Two of PoB's numbers are the same; a number PoB doesn't give counts as 0 (as in
    goals.pct_change)."""
    a, b = a or 0.0, b or 0.0
    return abs(a - b) <= 1e-7 * max(1.0, abs(a), abs(b))


def saturated(worn, more, without) -> tuple[str, ...]:
    """PoB's numbers at a cap for one line of the worn item: those that change without the
    line (`without`) and don't with more of it (`more`); `worn`: the item as it is."""
    w, m, o = _figures(worn), _figures(more), _figures(without)
    return tuple(sorted(k for k in set(w) | set(m) | set(o)
                        if _same(w.get(k), m.get(k)) and not _same(w.get(k), o.get(k))))


def _places(value: float) -> int:
    for d in range(4):
        if abs(round(value, d) - value) < 1e-9:
            return d
    return 3


def cap_search(probe: dict, offered: list[Candidate], swap, item_cls: str = "",
               defences=(), cancelled=lambda: False) -> list:
    """For each of the probe's Keep entries a Cap or None (the list goes into the probe as
    "caps"). `offered`: the candidates in the order their lines were sent; `swap(index,
    [line texts]) -> [answers]` measures the worn item with that explicit line replaced
    (PobComparer.swap_line). Only an explicit line the slot's own list offers with a value,
    with positive numbers, that isn't left to a total; a walk of at most about ten steps,
    one Path of Building calculation each. Assumes more of a stat is never worse."""
    from ..items.parser import parse_stat_line
    worn, entries = probe.get("worn"), probe.get("keep")
    if not isinstance(worn, dict) or not isinstance(entries, list):
        return []
    more_of: dict[str, tuple] = {}
    for cand, answer in zip(offered, probe.get("lines") or []):
        if cand.text and isinstance(answer, dict) and isinstance(answer.get("worn"), dict):
            more_of.setdefault(parse_stat_line(cand.text).template, (cand, answer["worn"]))
    out: list = [None] * len(entries)
    for at, entry in enumerate(entries):
        if not isinstance(entry, dict) or entry.get("kind") == "rune" or entry.get("error") \
                or not isinstance(entry.get("index"), (int, float)):
            continue
        line = parse_stat_line(str(entry.get("text") or ""))
        cand, more = more_of.get(line.template) or (None, None)
        values = [float(v) for v in line.values]
        if cand is None or cand.value_slots == () or not values \
                or cand.template.count("#") != len(values) or min(values) < 0 \
                or max(values) <= 0 or left_to_total(cand.template, item_cls, defences):
            continue
        keys = saturated(worn, more, entry)
        if not keys:
            continue
        places = [_places(v) for v in values]
        top = int(min(CAP_STEPS, max(round(v * 10 ** d) for v, d in zip(values, places))))
        if top < 1:
            continue

        def numbers(step: int) -> list[float]:
            return [round(v * step / top, d) for v, d in zip(values, places)]

        def measured(step: int) -> dict:
            if cancelled():
                from .engine import Cancelled
                raise Cancelled()
            answers = swap(int(entry["index"]), [_fill(cand.template, numbers(step))])
            return _figures(answers[0]) if answers else {}

        now = measured(top)
        w = _figures(worn)
        if not now or any(not _same(now.get(k), w.get(k)) for k in keys):
            continue        # the line written out isn't the line as worn: no cap claimed
        low, high = 0, top  # `low` is below the cap (nothing of the line), `high` reaches it
        while high - low > 1:
            mid = (low + high) // 2
            got = measured(mid)
            if got and all(_same(got.get(k), now.get(k)) for k in keys):
                high = mid
            else:
                low = mid
        value = _trade_value(numbers(high), cand.value_slots)
        if value is not None and value > 0:
            out[at] = Cap(value, _fill(cand.template, numbers(high)), keys)
    return out


def mark_caps(kept: list[StatResult], ranked: list[StatResult]) -> None:
    """After both rankings for a goal: which of the item's lines are at their cap for it
    (`capped`). A line with a found cap, that loses when taken away (CAP_LOSS; its score:
    the goal, and a resistance or requirement it covers), and whose stat put on top of the
    item adds nothing for the goal (CAP_GAIN). A stat below its cap, or capped only for a
    number the goal doesn't count, keeps its weight. The suggested stat of the same trade
    stat says why it shows no gain."""
    more = {r.candidate.stat_id: r for r in ranked
            if r.on_worn and r.counted and r.candidate.stat_id}
    for res in kept:
        res.capped = False
        add = more.get(res.candidate.stat_id) if res.candidate.stat_id else None
        if res.cap is None or add is None or not res.counted or res.candidate.problem:
            continue
        on_top = add.gain if add.on_top is None else add.on_top   # as measured (v1.0.0.18)
        if abs(on_top) < CAP_GAIN and res.score >= CAP_LOSS:
            res.capped = True
            if not add.note:
                add.note = "your item's own line already reaches the cap: more adds nothing"


CAP_LABEL = "at cap: floor"


def cap_tip(res: StatResult) -> str:
    """Why a capped line is a floor, for its tooltip."""
    if not res.capped or res.cap is None:
        return ""
    return (f"At its cap: Path of Building measures no gain for your goal from more of this "
            f"stat on your item, and a loss below {grouped_value(res.cap.value)} "
            f"({res.cap.text}). A weighted sum can't say “enough”, so it is searched as a "
            f"floor, at least {grouped_value(res.cap.value)} (Must), and has no weight in "
            "Best mix. Untick Must to stop requiring it.")


def grouped_value(value: float) -> str:
    return f"{value:g}" if value != int(value) else f"{int(value):,}"


# ---- Keep: what the current item is worth (v0.63.0) ------------------------------------------
#
# The search only measured what a stat adds to a plain item, never what the current item's
# own mods give, so a search could suggest items that lose the mods that matter (the user's
# in-game test of 2026-12-10: every glove found was about 33 % worse than their own). PoB
# measures the current item once per explicit and rune line without that line (bridge probe
# `keep`); a line's worth is what the build loses without it, in the same terms as a
# suggested stat's gain (the goal, plus resistances and requirements it covers). A line is
# searchable when the slot's own list offers the same stat (the same template, a certain
# trade stat id): then its minimum is a share of its value now (`keep.minimum_share`).


def _positive(template: str) -> str:
    """'-#% to Fire Resistance' -> '+#% to Fire Resistance', '#% reduced …' -> '#% increased …'."""
    return re.sub(r"\breduced\b", "increased", re.sub(r"^-#", "+#", template))


def keep_results(probe: dict, cands: list[Candidate]) -> list[StatResult]:
    """The current item's lines as StatResults, measured as "without it → with it" (so the
    gain is what the line gives), each with the slot's own candidate's trade stat when
    there is one; rune lines are never searched (they are runes, not stats). [] for an
    empty slot, or a probe without the measurement."""
    from ..items.parser import parse_stat_line
    r = rules()
    base = probe.get("keepBase") or {}
    entries = probe.get("keep") or []
    if not base or not isinstance(entries, list):
        return []
    by_template: dict[str, Candidate] = {}
    for cand in cands:
        if cand.text:
            by_template.setdefault(parse_stat_line(cand.text).template, cand)
    out = []
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "")
        kind = "rune" if entry.get("kind") == "rune" else "explicit"
        line = parse_stat_line(text)
        cand = Candidate(line.template or text, f"keep{i}", text=text)
        found = by_template.get(line.template) if kind == "explicit" else None
        if kind == "rune":
            cand.problem = "a rune: it goes with “Use my runes”, not into the search"
        elif found is None and _positive(line.template) in by_template:   # 1.0.17
            cand.problem = "a negative roll: nothing to keep"
        elif found is None:
            cand.problem = ("not one of the slot's own stats (a hybrid, special or "
                            "unknown mod): can't be searched safely")
        elif found.problem:
            cand.problem = found.problem
        else:
            cand.stat_id, cand.stat_text = found.stat_id, found.stat_text
            cand.value_slots = found.value_slots
            if found.value_slots == ():
                cand.minimum = cand.best = None
            else:
                value = _trade_value(list(line.values), found.value_slots)
                cand.typical_value = cand.best = value
                if value is not None:
                    low = value * r.keep_minimum_share
                    decimals = any(v != int(v) for v in line.values)
                    cand.minimum = round(low, 1) if decimals else float(math.floor(low))
        if entry.get("error"):
            out.append(StatResult(cand, Measure({}, {}), counted=False,
                                  note="Path of Building couldn't read this line"))
            continue
        # "before" is the item without the line, "after" the item as it is: the line's gain,
        # in % of the build as it is now (v0.74.8, the maintainer's point 5: "+7.14% to Critical
        # Hit Chance" halved DPS, 1,915,074 -> 970,785, and read -97.3 %, the gain of putting
        # it back on the item without it; now -49.3 %)
        measure = Measure((entry.get("metrics") or {}), (base.get("metrics") or {}),
                          float((entry.get("dps") or {}).get("after") or 0),
                          float((base.get("dps") or {}).get("after") or 0), of_after=True)
        res = StatResult(cand, measure, counted=bool(entry.get("counted", True)))
        res.kind = kind
        caps = probe.get("caps")
        if isinstance(caps, list) and i < len(caps) and isinstance(caps[i], Cap):
            res.cap = caps[i]
        out.append(res)
    return out


def rank_keep(results: list[StatResult], goal: Goal, numbers: Catalogue | None = None,
              upgrade_rules: UpgradeRules | None = None) -> list[StatResult]:
    """The current item's lines, the one the build would miss most first (the suggested
    stats' rule: rank_stats)."""
    ranked = rank_stats(results, goal, numbers, upgrade_rules)
    for res in ranked:
        if res.counted and res.note and not res.note.startswith("your resistances"):
            res.note = "this line " + res.note
    return ranked


WEAPON_TOTALS = ("DPS", "PhysicalDPS", "ElementalDPS", "CritChance", "AttackRate")
"""An attack weapon's totals (v0.72.0), as the trade site's equipment filters dps / pdps /
edps / crit / aps search them. "DPS" (v1.0.0.10) is the weapon's one floor at first."""
WEAPON_OPTIONAL = ("PhysicalDPS", "ElementalDPS", "CritChance", "AttackRate")
"""Offered at the worn weapon's own numbers, never ticked at first (v1.0.0.10, the user's
decision of 2026-12-11): each ticked beside the others let only a near-copy of the worn
weapon through. Ticked on purpose, each is a floor of its own."""


BARE_NUMBERS = ("armour", "evasion", "energyShield", "life", "physicalDps", "elementalDps",
                "critChance", "attackRate")
"""The worn item's numbers the minimums take from the copy without its runes (v1.0.0.11)."""


def floor_numbers(probe: dict | None) -> dict:
    """The worn item's numbers the "At least" row is pre-filled from (v1.0.0.11, the user's
    decision of 2026-12-11): PoB's totals on a copy of the item **without its runes, its own
    quality kept** (the bridge's `currentItemBare`). The trade site counts a listing as it
    is listed, and "Use my runes" puts the user's runes into it for the comparison, so a
    floor holding them was stricter than "as good as mine". Sockets and the rune count stay
    those of the item as worn. `withoutRunes`: runes were left out of these numbers. Without
    the rune-less numbers (an older worker, a copy PoB couldn't build) the item as worn."""
    probe = probe or {}
    worn = probe.get("currentItem")
    out = dict(worn) if isinstance(worn, dict) else {}
    bare = probe.get("currentItemBare")
    if not out or not isinstance(bare, dict):
        return out
    for key in BARE_NUMBERS:
        value = bare.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = value
    runes = out.get("runes")
    out["withoutRunes"] = isinstance(runes, (int, float)) and runes > 0
    return out


def weapon_dps(numbers: dict | None) -> float:
    """The worn weapon's DPS as the trade site's `dps` filter counts it in every saved
    answer: physical + elemental DPS (PoB's numbers from the bridge's `itemNumbers`). Chaos
    damage is left out on purpose: whether the site's `dps` holds it is unverified, and
    without it the floor can only be looser than the site's number, never stricter."""
    numbers = numbers or {}
    total = 0.0
    for key in ("physicalDps", "elementalDps"):
        value = numbers.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            total += float(value)
    return total


def dps_floor(numbers: dict | None, upgrade_rules: UpgradeRules | None = None) -> float:
    """The DPS minimum's pre-filled value: `weapon_totals.dps_share` (0.8) of weapon_dps(),
    rounded down to a whole number; 0 for a weapon without damage numbers."""
    r = upgrade_rules or rules()
    return float(math.floor(weapon_dps(numbers) * r.weapon_dps_share + 1e-9))


def weapon_totals(item_cls: str, upgrade_rules: UpgradeRules | None = None) -> bool:
    """The class is an attack weapon judged by its totals (v0.72.0)."""
    return item_cls in (upgrade_rules or rules()).weapon_classes


def covered_by(template: str, item_cls: str, defences,
               upgrade_rules: UpgradeRules | None = None) -> tuple[str, ...]:
    """Which of the item's totals a line adds to, when the slot searches totals (v0.69.0,
    the maintainer's decision: any mix of lines that reaches the total, not one line): ('Armour',
    'Evasion', 'EnergyShield' for a local defence line the base can have, flat, % or
    hybrid; ('Life',) for a life line); () when the line is searched as itself. An attack
    weapon's local lines (v0.72.0; the data file's `weapon_totals.lines`): the damage and
    speed lines add to 'DPS' (v1.0.0.10, the total ticked at first) and to 'PhysicalDPS' or
    'ElementalDPS' (attack speed to both), the crit line to 'CritChance'."""
    r = upgrade_rules or rules()
    if item_cls in r.weapon_classes:
        return tuple(r.weapon_lines.get(template) or ())
    if item_cls not in r.minimum_classes:
        return ()
    if template in r.life_lines:
        return ("Life",)
    need = r.local_defences.get(template) or ()
    # a local line raises the totals the base has ("32% increased Armour, Evasion and
    # Energy Shield" on an Energy Shield base raises only its Energy Shield)
    return tuple(d for d in need if d in defences)


def default_totals(kept: list[StatResult], covered: dict,
                   upgrade_rules: UpgradeRules | None = None) -> list[str]:
    """The totals ticked at first: those whose lines on the current item lose at least
    `keep.must_loss` % points for the goal together (a hybrid line counts for each of its
    totals). `covered`: line key -> covered_by(). An attack weapon (v1.0.0.10): only its one
    DPS total, when its damage and speed lines lose that much; Physical DPS, Elemental DPS,
    Critical Chance and Attacks per Second are never ticked at first (WEAPON_OPTIONAL)."""
    r = upgrade_rules or rules()
    loss: dict[str, float] = {}
    for res in kept:
        if not res.counted:
            continue
        for total in covered.get(res.candidate.key, ()):
            loss[total] = loss.get(total, 0.0) + max(0.0, res.score)
    return sorted(k for k, v in loss.items()
                  if v >= r.keep_must_loss and k not in WEAPON_OPTIONAL)


def default_choice(kept: list[StatResult], ranked: list[StatResult], covered: dict,
                   item_cls: str, upgrade_rules: UpgradeRules | None = None
                   ) -> tuple[set[str], set[str]]:
    """(the keys ticked at first, the keys made Must at first), the same every time for the
    same measurement. Lines a total covers (`covered`: key -> covered_by()):
    - armour, life (v0.69.0): left to the total, never ticked at first;
    - an attack weapon's local lines (v0.74.7, the maintainer's point 4): ticked like any other
      line, so Best mix weighs them (the site ranks only by the weighted sum: its dps /
      pdps / edps / crit filters are minimums, never a ranking) and the normal search
      counts them; never Must: the ticked DPS total is their minimum, and the crit line
      (v1.0.0.10) is only a weighted line, its Critical Chance total unticked at first. A
      kept one is ticked when it loses at least `tick_min_gain` for the goal, a suggested
      one competes for the `tick` places with the others;
    - a kept line at its cap for the goal (v1.0.0.16, mark_caps): ticked and Must, on a
      weapon too and beside `keep.must_max`: a floor at the cap's value, never a weight."""
    r = upgrade_rules or rules()
    weapon = weapon_totals(item_cls, r)
    left = set() if weapon else set(covered)
    picked = set(default_ticks([x for x in ranked if x.candidate.key not in left], r))
    musts = set(default_keep_musts([x for x in kept if x.candidate.key not in covered
                                    and not x.capped], r))
    # a line at its cap (v1.0.0.16): a floor at the cap's value, so ticked and Must, on a
    # weapon too, beside the others (the panel pre-fills its minimum with the cap's value)
    musts |= {x.candidate.key for x in kept
              if x.capped and x.counted and x.candidate.stat_id and not x.candidate.problem
              and x.score >= r.tick_min_gain}
    ticks = picked | musts
    if weapon:
        ticks |= {x.candidate.key for x in kept
                  if x.candidate.key in covered and x.counted and x.candidate.stat_id
                  and not x.candidate.problem and x.score >= r.tick_min_gain}
    return ticks, musts


def twins(kept: list[StatResult], ranked: list[StatResult]) -> dict[str, str]:
    """{a suggested stat's key: the key of the worn item's line of the same trade stat}
    (v1.0.0.26, the maintainer's report of 2026-12-14: Keep's "+28% to Critical Damage Bonus" was
    Must while Add's "+21% to Critical Damage Bonus" read weighted, one trade stat shown two
    ways and sent one way). The worn item's line wins: it is measured at your own roll
    (taken away from the item as worn, the same gain per point as on top below a cap and
    the right one at a cap), its minimum comes from that roll, and its tick and Must are
    what keeps your item's value in the search. Only lines that can be searched (a trade
    stat, no problem; runes never) take a suggested stat's place."""
    own: dict[str, str] = {}
    for res in kept:
        cand = res.candidate
        if res.kind != "rune" and cand.stat_id and not cand.problem:
            own.setdefault(cand.stat_id, cand.key)
    return {res.candidate.key: own[res.candidate.stat_id] for res in ranked
            if res.candidate.stat_id in own}


def default_keep_musts(ranked: list[StatResult],
                       upgrade_rules: UpgradeRules | None = None) -> list[str]:
    """The current item's lines ticked and made Must at first: those the build loses at least
    `keep.must_loss` % points for the goal without (resistances and requirements counted),
    that can be searched, at most `keep.must_max`, the largest loss first."""
    r = upgrade_rules or rules()
    return [res.candidate.key for res in ranked
            if res.counted and res.candidate.stat_id and not res.candidate.problem
            and res.score >= r.keep_must_loss][:r.keep_must_max]


# ---- the listings ----------------------------------------------------------------------------

@dataclass
class ListingResult:
    listing: object
    measure: Measure | None = None
    gain: float | None = None
    broken: list[str] = field(default_factory=list)
    price: float | None = None
    """The price in the exchange's primary currency (None: no price or no rate)."""
    value: float | None = None
    assumed: list[str] = field(default_factory=list)
    """What the fair comparison assumed (runes put in, quality raised): an estimate."""
    notes: list[str] = field(default_factory=list)
    """Why it wasn't changed ("not changed: the item can't be modified")."""
    problem: str = ""
    payload: object = None
    """The full comparison (for "Compare with build" without recalculating)."""

    @property
    def upgrade(self) -> bool:
        return self.gain is not None and self.gain >= 0.05 and not self.broken


def judge(result: ListingResult, goal: Goal, numbers: Catalogue | None = None) -> None:
    """The goal's gain and the broken rules of one compared listing."""
    if result.measure is None:
        result.gain, result.broken = None, []
        return
    result.gain = gain(goal, result.measure, numbers)
    result.broken = broken_floors(goal, result.measure.after, numbers)


OWN_FLOOR = object()
"""value_rank's floor when none is given: worked out from the results themselves."""


def _real_upgrade(x: ListingResult, r: UpgradeRules) -> bool:
    """An upgrade the value rule counts: the rule's gain at least, no rule broken, a price."""
    return bool(x.upgrade and x.gain >= r.value_min_gain and x.price and x.price > 0)


def value_floor(groups, upgrade_rules: UpgradeRules | None = None) -> float | None:
    """The value rule's price floor over several lists of results together (v1.0.0.14: all
    the searches of one slot, so their values compare like with like): a share of the
    median price of their real upgrades, a listing found by several searches counted once.
    None when no upgrade has a price."""
    r = upgrade_rules or rules()
    seen, priced = set(), []
    for results in groups:
        for x in results:
            if not _real_upgrade(x, r):
                continue
            key = getattr(x.listing, "id", None) or id(x.listing)
            if key in seen:
                continue
            seen.add(key)
            priced.append(x.price)
    return statistics.median(priced) * r.value_floor_share if priced else None


def value_rank(results: list[ListingResult], upgrade_rules: UpgradeRules | None = None,
               floor=OWN_FLOOR) -> float | None:
    """Fills each result's value (gain per unit of the primary currency); returns the price
    floor used (None when no upgrade has a price). `floor`: the slot's (value_floor over
    all its searches); left out, the results' own."""
    r = upgrade_rules or rules()
    if floor is OWN_FLOOR:
        floor = value_floor([results], r)
    for x in results:
        x.value = None
        if floor is None or not _real_upgrade(x, r):
            continue
        x.value = x.gain / max(x.price, floor)
    return floor


SORTS = ("gain", "price", "value")


def sorted_results(results: list[ListingResult], by: str = "gain") -> list[ListingResult]:
    """Gain (largest first), price (cheapest first, unknown last) or value (largest first,
    none last); a result that breaks a 'Never drop below' rule always goes to the bottom,
    then those without a gain."""
    def key(x: ListingResult):
        bottom = (1 if x.broken else 0, 1 if x.gain is None else 0)
        if by == "price":
            return bottom + (x.price is None, x.price or 0.0)
        if by == "value":
            return bottom + (x.value is None, -(x.value or 0.0), -(x.gain or 0.0))
        return bottom + (-(x.gain if x.gain is not None else -1e9),)
    return sorted(results, key=key)


VALUE_TIP = ("Value: the gain for your goal per divine orb (or the exchange's main currency) "
             "of the price, converted with the Currency Exchange's rates.\n"
             "• Only real upgrades get one: a gain of at least {min_gain:g} %, no 'never drop "
             "below' rule broken, a known price.\n"
             "• A price below {share:.0%} of the median price of the upgrades found by all "
             "this slot's searches counts as that much, so a tiny gain on a very cheap item "
             "doesn't win by itself.\n"
             "• Shown to two significant digits (0.0093, 0.67, 12): % gain per divine, the "
             "same unit at any price.")
VALUE_FLOOR_TIP = "\n• Right now: prices under {floor} count as {floor} when ranking."


def value_text(value: float | None) -> str:
    """A value (gain % per divine) to two significant digits, without an exponent and the
    same unit at any price: 0.0093 for 14 % at 1,500 div, 0.67, 12, 1,234 (v0.74.4: at
    hundreds of divines every row read 0.00 or 0.01). '–' for none."""
    if value is None:
        return "–"
    if value == 0:
        return "0"
    value = float(f"{value:.2g}")             # 9.96 -> 10, never "10.0"
    size = math.floor(math.log10(abs(value)))
    decimals = min(max(0, 1 - size), 6)
    return f"{value:,.{decimals}f}"


def value_tip(upgrade_rules: UpgradeRules | None = None, floor: str = "") -> str:
    """`floor`: the slot's price floor in words ("0.12 div"), named when given."""
    r = upgrade_rules or rules()
    tip = VALUE_TIP.format(min_gain=r.value_min_gain, share=r.value_floor_share)
    return tip + (VALUE_FLOOR_TIP.format(floor=floor) if floor else "")


# ---- the slot searched -----------------------------------------------------------------------

@dataclass
class SlotTarget:
    """A Build page slot the upgrade search works on."""
    slot: str                       # PoB's slot name ('Gloves', 'Weapon 1 Swap')
    label: str = ""                 # shown ('Gloves', 'Weapon II · main hand')
    name: str = ""                  # the item in it ('' = empty)
    base: str = ""                  # its base type (or the plain base used for an empty slot)
    item_cls: str = ""              # the game's item class ('Gloves')
    category: str = ""              # the trade category ('armour.gloves')
    defences: frozenset = frozenset()
    weapon_set: int | None = None   # a weapon slot's own set (1 to 3; v0.79.12: set 1 too,
                                    # so a set I weapon isn't measured in a set II build)
    base_text: str | None = None    # an empty slot: the plain base's text for the probe
    problem: str = ""               # why it can't be searched ('' = it can)
    jewel_tags: frozenset = frozenset()
    """A jewel's PoB base tags ('strjewel', ...): which stats its type rolls (v0.68.0)."""
    base_type: str = ""
    """A jewel's base type (Ruby, ...): the search keeps to it, since the offered stats are
    that type's (v0.68.0); '' for gear (the trade category is enough)."""

    @property
    def key(self) -> str:
        return f"{self.slot}|{self.base}"


def offered_slot(slot: str, upgrade_rules: UpgradeRules | None = None) -> bool:
    """The slot offers Find upgrades (gear and, since v0.68.0, tree jewel sockets; no flasks
    or charms: data file). Which jewels: offered_gear."""
    r = upgrade_rules or rules()
    return slot in r.gear_slots or (r.jewels and slot.startswith("Jewel "))


def is_jewel_slot(slot: str) -> bool:
    return slot.startswith("Jewel ")


def offered_gear(gear, bases: dict, upgrade_rules: UpgradeRules | None = None) -> bool:
    """A Build page entry the slot list shows: gear slots always (an empty one is measured
    with a plain base); a jewel socket only with a normal jewel in it (Ruby, Emerald,
    Sapphire, Diamond: no Time-Lost or Timeless jewel, no empty socket: the maintainer's wish)."""
    r = upgrade_rules or rules()
    if not offered_slot(gear.slot, r):
        return False
    if not is_jewel_slot(gear.slot):
        return True
    if gear.empty:
        return False
    base = jewel_base(gear, bases)
    return base is not None and base.type == "Jewel" and not base.sub_type \
        and "Timeless" not in base.name and "Time-Lost" not in base.name


def jewel_base(gear, bases: dict):
    """A jewel's PoB base (a magic jewel's base is part of its name)."""
    base = bases.get(gear.base or "")
    if base is None:
        found = [n for n in bases if n and n in (gear.name or "")]
        base = bases[max(found, key=len)] if found else None
    return base


def slot_target(gear, bases: dict, categories: dict, character_level: int = 1,
                defence: str = "EnergyShield",
                upgrade_rules: UpgradeRules | None = None) -> SlotTarget:
    """The SlotTarget of one of the Build page's gear entries (pob.builds.GearItem).
    `bases`: PoB's base data (pob.base_data.load_bases); `categories`: item class -> trade
    category (data/trade_matching.json)."""
    r = upgrade_rules or rules()
    target = SlotTarget(gear.slot, getattr(gear, "label", "") or gear.slot,
                        "" if gear.empty else (gear.name or ""),
                        weapon_set=slot_weapon_set(gear.slot))
    if not offered_slot(gear.slot, r):
        target.problem = "Find upgrades is for gear slots only"
        return target
    base_name = gear.base or ""
    if is_jewel_slot(gear.slot) and not gear.empty:
        found = jewel_base(gear, bases)
        base_name = found.name if found is not None else base_name
    if gear.empty:
        base_name = empty_slot_base(gear.slot, bases, character_level, defence, r) or ""
        if not base_name:
            target.problem = ("The slot is empty: choose a weapon in Path of Building first"
                              if gear.slot.startswith("Weapon") else
                              "The slot is empty and Path of Building has no base for it")
            return target
        target.base_text = (f"Rarity: RARE\nUpgrade Probe\n{base_name}\n"
                            f"Item Level: 82")
    base = bases.get(base_name)
    target.base = base_name
    if base is None:
        target.problem = f"Path of Building doesn't know the base type {base_name or '?'}"
        return target
    cls = item_class(base.type, base.sub_type, base_name, r)
    if not cls:
        target.problem = f"Find upgrades doesn't search for {base.type or 'this'} items"
        return target
    target.item_cls = cls
    if cls == "Jewels":
        target.jewel_tags = frozenset(base.tags)
        target.base_type = base_name
    target.defences = defences_of(base.armour) if cls in ARMOUR_CLASSES else frozenset()
    target.category = categories.get(cls, "")
    if not target.category:
        target.problem = f"No trade category is known for {cls}"
    return target


# ---- Best mix: one weighted stat group (v0.51.0, the maintainer's prompt of 2026-12-09, Part 1) ----
#
# The trade site can rank listings by a weighted sum of their stats ("weight" group, sorted
# by "statgroup.0"; Path of Building's "Find best" sends this, TradeQueryGenerator.lua). Each
# weight is the gain PoB measured for the goal per point of that stat (the typical roll's
# score divided by its value), times one power of ten so the largest weight is between 10
# and 100: easy to read. A weighted sum divided by that power of ten is what the item's
# weighted stats are worth for the goal, in % of the build now, as a straight sum; a listing
# REPLACES the worn item, so its gain is that minus the worn item's own sum with the same
# weights (v1.0.0.25, own_sum; until then the sum alone was read as the gain). Resistance caps,
# requirements, runes and quality aren't straight: the local comparison afterwards is the
# exact one.


@dataclass
class MixWeights:
    scale: float = 1.0
    """The readable weights are the gain per point times this (a power of ten)."""
    weights: dict = field(default_factory=dict)
    """Stat key -> its readable weight (only stats with a measured gain)."""
    why: dict = field(default_factory=dict)
    """Stat key -> why it has no weight."""

    def gain_of(self, total: float | None, own: float = 0.0) -> float | None:
        """A listing's weighted sum as its gain for the goal in % points against the worn
        item, whose own sum with the same weights is `own` (own_sum; 0 for an empty slot),
        as a straight sum."""
        return None if total is None else (total - own) / self.scale


def readable(value: float) -> float:
    """Two significant digits, whole numbers from 10 on (0.01234 -> 0.012, 47.6 -> 48)."""
    if value <= 0 or not math.isfinite(value):
        return 0.0
    if value >= 10:
        return float(round(value))
    digits = 1 - math.floor(math.log10(value))
    return round(value, digits)


def readable_down(value: float) -> float:
    """Like readable(), never above the value (a minimum total)."""
    if value <= 0 or not math.isfinite(value):
        return 0.0
    if value >= 10:
        return float(math.floor(value))
    digits = 1 - math.floor(math.log10(value))
    step = 10.0 ** -digits
    return round(math.floor(value / step + 1e-9) * step, digits)


def mix_weights(results: list[StatResult]) -> MixWeights:
    """The measured weights of the ranked stats (no PoB: the kept measurements)."""
    raw, why = {}, {}
    for res in results:
        key, cand = res.candidate.key, res.candidate
        if not res.counted:
            why[key] = "Path of Building doesn't calculate it"
        elif res.capped:
            # v1.0.0.16: a weight per point would pay for points beyond the cap
            why[key] = "at its cap: more of it adds nothing, so it is a floor, not a weight"
        elif not cand.typical_value or cand.typical_value <= 0:
            why[key] = "searched for being there: no points to weigh"
        elif res.score <= 0:
            why[key] = "no gain measured for your goal"
        else:
            raw[key] = res.score / cand.typical_value
    if not raw:
        return MixWeights(1.0, {}, why)
    scale = 10.0 ** (1 - math.floor(math.log10(max(raw.values()))))
    return MixWeights(scale, {k: readable(v * scale) for k, v in raw.items()}, why)


def own_sum(kept: list[StatResult], weights: dict) -> float:
    """The worn item's own weighted sum (v1.0.0.25): weight × value of each of its lines whose
    trade stat is weighted (`weights`: trade stat id -> weight, the ones sent), its value
    read as the site reads a listing's line (Candidate.typical_value). Rune lines and lines
    that can't be searched have no trade stat: the site's sum doesn't count them either."""
    total = 0.0
    for res in kept:
        cand = res.candidate
        if res.kind == "rune" or cand.problem or not cand.stat_id:
            continue
        weight = weights.get(cand.stat_id)
        if weight and cand.typical_value:
            total += weight * cand.typical_value
    return total


def default_min_total(pairs) -> float:
    """The least weighted sum at first: what one weighted stat at its search minimum adds,
    the largest of them (an item must hold at least about that much). `pairs`: (weight,
    minimum) of the weighted stats; 0 when none has a minimum."""
    best = max((w * m for w, m in pairs if w and m and w > 0 and m > 0), default=0.0)
    return readable_down(best)


# ---- the mixes: every search of a slot, kept until the app closes (Part 2) ----------------

@dataclass
class Mix:
    """One search run in the panel, in memory only (v0.51.0): what was searched (mode, the
    stats with their ticks, minimums, musts and weights, the filters), the query sent, and
    the listings fetched with their comparisons. `listings` and `rows` are the lists the
    panel shows, so later comparisons and "Load 10 more" land here too."""
    name: str
    tip: str
    mode: str
    query_key: str
    """The search's identity: what was ASKED (upgrade_query.intent_key, v1.0.0.15), so the
    same search again, at another hour's rates or run by the browser, is the same row.
    (Until v1.0.0.14 the key of the query as sent.)"""
    sent: object = None
    """The TradeQuery as sent (its ?q= address), of the latest run."""
    settings: dict = field(default_factory=dict)
    """The panel's state to copy back: ticks, musts, minimums, weights, min_total, count,
    filters, runes, quality."""
    check: object = None
    convert: object = None
    listings: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    more_fetches: int = 0
    """"Load 10 more" fetches made for this search (v0.64.0)."""
    browser: str = ""
    """The trade site's search id when the user's browser ran this search (its latest run)
    and the browser extension passed its listings on (v0.74.0); "" for the app's own
    searches. Only routes the site's later "Load more" pages to this mix."""
    at: str = ""
    """The latest run's time of day ("14:32"), for the row's tooltip."""
    runs: int = 1
    """How often this search was run (UpgradeService.remember counts); the row shows the
    latest run's listings."""


@dataclass
class MixSummary:
    """A mix's row in the Mixes table (v1.0.0.14): ONE listing, its best, with that listing's
    own gain, price and gain per divine. Before, the row's three numbers came from three
    different listings (the largest gain, the best value, the cheapest upgrade)."""
    best: ListingResult | None = None
    """The listing with the best value by the result sort's rule (the slot's price floor
    included); without any value (no price or no rate yet, no real upgrade) the listing
    with the largest gain, rules kept. None: nothing compared yet."""
    value: float | None = None
    """The best listing's gain per unit of the primary currency from its REAL price: the
    floor only picks the listing, it never changes this number. None without a value."""
    rank: float | None = None
    """The best listing's value as ranked (the price floor applied): what the ★ compares."""
    top_gain: ListingResult | None = None
    """The listing with the largest gain, rules kept (for the row's tooltip)."""
    cheapest: ListingResult | None = None
    """The cheapest real upgrade (the value rule's: at least the value's gain, a price)."""
    checked: int = 0
    shown: int = 0

    @property
    def gain(self) -> float | None:
        return self.best.gain if self.best is not None else None

    @property
    def price(self) -> float | None:
        return self.best.price if self.best is not None else None


def mix_summary(listings: list[ListingResult], upgrade_rules: UpgradeRules | None = None,
                floor=OWN_FLOOR) -> MixSummary:
    """A mix's row in the Mixes table: its best listing by the result sort's value rule
    (value_rank; `floor` is the slot's price floor, so every mix of a slot is judged with
    the same one)."""
    r = upgrade_rules or rules()
    value_rank(listings, r, floor)
    out = MixSummary(shown=len(listings))
    out.checked = sum(1 for x in listings if x.measure is not None or x.problem)
    kept = [x for x in listings if x.gain is not None and not x.broken]
    out.top_gain = max(kept, key=lambda x: x.gain) if kept else None
    real = [x for x in listings if _real_upgrade(x, r)]
    out.cheapest = min(real, key=lambda x: (x.price, -(x.gain or 0))) if real else None
    valued = [x for x in listings if x.value is not None]
    if valued:
        out.best = max(valued, key=lambda x: (x.value, x.gain, -x.price))
        out.rank = out.best.value
        out.value = out.best.gain / out.best.price
    else:
        out.best = out.top_gain
    return out


def best_mix(summaries: list[MixSummary]) -> int | None:
    """The index of the mix whose best listing has the best value as ranked (gain per
    divine, the slot's price floor applied), None when none has one."""
    best = None
    for i, s in enumerate(summaries):
        if s.rank is not None and (best is None or s.rank > summaries[best].rank):
            best = i
    return best


_FILLER = re.compile(r"[+#%\d().,-]+|\b(?:to|of|an?|the|increased|reduced|more|less|"
                     r"maximum|adds|added|with|for|your|you|on|in|and|per)\b", re.I)


def short_stat(text: str, upgrade_rules: UpgradeRules | None = None) -> str:
    """A stat's short name for a mix's name ('Crit', 'ES', 'Fire res'): the data file's
    list first, else its last two plain words."""
    r = upgrade_rules or rules()
    low = text.lower()
    for words, short in r.short_names:
        if words.lower() in low:
            return short
    words = _FILLER.sub(" ", text).split()
    return " ".join(words[-2:]).capitalize() if words else text[:12]


def mix_name(stats: list[str], max_text: str,
             upgrade_rules: UpgradeRules | None = None) -> str:
    """'Crit + ES +2, max 5 div': the first two stats' short names (the strongest first),
    how many more, the max price. The mode isn't in the name: the Mixes table shows it as a
    tag before the name (v0.52.1)."""
    shorts: list[str] = []
    for text in stats:
        short = short_stat(text, upgrade_rules)
        if short not in shorts:
            shorts.append(short)
    head = " + ".join(shorts[:2]) or "No stats"
    if len(shorts) > 2:
        head += f" +{len(shorts) - 2}"
    return f"{head}, {max_text}" if max_text else head
