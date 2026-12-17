"""What a PoB comparison shows, from the worker's raw answer (pob/lua/bridge.lua `compare`).
Pure Python, no Qt: the build comparison window and tools/pob_compare.py use it.

**The stat list is PoB's own** (v0.30.0): the bridge goes through PoB's display stat list
(Modules/BuildDisplayStats.lua, the one its item tooltip compares) with PoB's own filters and
returns every line that changes, with PoB's label, number format, "lower is better" rule
and whether it shows a percentage. `StatChange.pob_text()` writes the line exactly as PoB's
tooltip does ("-4,077 Effective Hit Pool (-8.0%)"); tools/pob_compare.py --tooltip checks
that against PoB's real tooltip for every sample. Only the display is ours: the stats are
grouped (Offence, Minion, Defence, Resistances, Attributes, Other; data/pob.json
`stat_groups`), small ones go under "More" (`minor_stats`, or under `minor_percent`), and
each resistance's two PoB lines (the resistance and its "Res. Over Max") become one row.
PoB's "… Required" lines aren't rows: an unmet requirement is a warning ("Needs 15 more
Dexterity").

**Tiles:** DPS (the skill chosen on the Build page, or PoB's Full DPS), EHP, Life and Energy
Shield. **Warnings:** unmet attribute requirements, resistances pushed (further) below their
cap ("Fire, cold and lightning resistance 58 % below cap"), the item's level requirement.

**Which slot is best** (`rank`, chosen on the Build page, data/pob.json `ranking`):
  - Balanced (default; the rule up to v0.29.0): % DPS + 0.5 × % EHP;
  - DPS: % DPS, EHP only to break ties (× 0.01);
  - EHP: % EHP, DPS only to break ties (× 0.01);
then minus 100 for each attribute requirement the slot would leave unmet, and minus
(25 + 2 × the points) for each resistance it pushes below its cap or further below. The
requirement penalty only orders the slots: "No upgrade" and a slot's colour come from the
numbers alone (`SlotResult.numbers`, v0.44.5: an item the character can't wear yet still
shows its gain, with "Needs 5 more Dexterity" as the warning). A slot
PoB can't compare reliably (a Timeless, allocating or socket-adding jewel) is never ranked:
it comes after all others and is never "best".
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config.paths import DATA_DIR

MIN_CHANGE = 1e-6
ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")
ATTRIBUTES = (("Str", "Strength"), ("Dex", "Dexterity"), ("Int", "Intelligence"))
REQUIREMENT_KEYS = frozenset({"ReqStr", "ReqDex", "ReqInt", "ReqOmni"})
GROUP_ORDER = ("offence", "minion", "defence", "resistances", "attributes", "other")
GROUP_TITLES = {"offence": "Offence", "minion": "Minion", "defence": "Defence",
                "resistances": "Resistances", "attributes": "Attributes", "other": "Other"}
RANK_MODES = ("balanced", "dps", "ehp")
RANK_LABELS = {"balanced": "Balanced", "dps": "DPS", "ehp": "EHP"}
JEWEL_REASONS = {
    "timeless": "a Timeless jewel: its conquered passives are part of the tree, so PoB "
                "keeps them in the comparison",
    "allocates": "it lets passives be allocated without a connection: PoB keeps those "
                 "passives allocated in the comparison",
    "sockets": "it adds jewel sockets: PoB keeps the sockets and their jewels in the "
               "comparison",
}
DATA = DATA_DIR / "pob.json"


# ---- rules from data/pob.json ----------------------------------------------------------------

@dataclass
class ViewRules:
    groups: list = field(default_factory=list)       # [(compiled regex, group)]
    default_group: str = "offence"
    minor: re.Pattern | None = None
    minor_percent: float = 0.5
    minor_absolute: list = field(default_factory=list)   # [(compiled regex, limit)]
    defence_order: list = field(default_factory=list)    # [compiled regex]
    balanced_ehp_weight: float = 0.5
    tie_weight: float = 0.01
    requirement_penalty: float = 100.0
    resist_penalty: float = 25.0
    resist_penalty_per_point: float = 2.0
    radius_margin: float = 1.0


_RULES: ViewRules | None = None


def view_rules(path: Path = DATA) -> ViewRules:
    global _RULES
    if _RULES is not None and path == DATA:
        return _RULES
    data = json.loads(path.read_text(encoding="utf-8"))
    groups = data.get("stat_groups") or {}
    ranking = data.get("ranking") or {}
    rules = ViewRules(
        groups=[(re.compile(p), g) for p, g in groups.get("rules", [])],
        default_group=groups.get("default", "offence"),
        minor=re.compile(groups["minor"]) if groups.get("minor") else None,
        minor_percent=float(groups.get("minor_percent", 0.5)),
        minor_absolute=[(re.compile(p), float(v))
                        for p, v in (groups.get("minor_absolute") or {}).items()],
        defence_order=[re.compile(p) for p in groups.get("defence_order", [])],
        balanced_ehp_weight=float(ranking.get("balanced_ehp_weight", 0.5)),
        tie_weight=float(ranking.get("tie_weight", 0.01)),
        requirement_penalty=float(ranking.get("requirement_penalty", 100)),
        resist_penalty=float(ranking.get("resist_penalty", 25)),
        resist_penalty_per_point=float(ranking.get("resist_penalty_per_point", 2)),
        radius_margin=float(ranking.get("radius_margin_percent", 1.0)))
    if path == DATA:
        _RULES = rules
    return rules


# ---- number formatting as PoB does it --------------------------------------------------------

_NUMBER = re.compile(r"-?\d+\.?\d+")


def num_sep(text: str) -> str:
    """PoB's formatNumSep with its defaults (thousands ',' and decimal '.'): every number of
    two or more digits gets separators in its whole part."""
    def one(m: re.Match) -> str:
        s = m.group(0)
        minus = "-" if s.startswith("-") else ""
        whole, _, frac = s.lstrip("-").partition(".")
        whole = f"{int(whole):,}" if whole else whole
        return minus + whole + ("." + frac if _ else "")
    return _NUMBER.sub(one, text)


def _c_format(fmt: str, value: float, sign: bool) -> str:
    """Lua's string.format("%" .. fmt) (LuaJIT and Python's % agree: %d truncates, the same
    rounding for %f; checked with PoB's lua51.dll). fmt like 'd', '.1f', 'd%%', '.2fs',
    '+.1f%%'."""
    fmt = fmt.lstrip("+")
    spec = ("%+" if sign else "%") + fmt
    if re.match(r"^\d*d", fmt):
        value = int(value)          # %d truncates towards zero, as LuaJIT does
    return spec % value


def _minus(text: str) -> str:
    return text.replace("-", "−")


# ---- the data --------------------------------------------------------------------------------

@dataclass
class StatChange:
    """One of PoB's comparison lines (bridge `compareList`)."""
    key: str
    label: str
    before: float
    after: float
    fmt: str = "d"
    scale: float = 1.0
    comp_percent: bool = False
    lower_is_better: bool = False
    minion: bool = False
    section: int = 0
    order: int = 0
    group: str = "offence"
    minor: bool = False

    @property
    def delta(self) -> float:
        return self.after - self.before

    @property
    def pct(self) -> float | None:
        """PoB's percentage (after / before − 1), only where PoB shows one."""
        if not self.comp_percent or self.before == 0 or self.after == 0:
            return None
        return self.after / self.before * 100 - 100

    @property
    def good(self) -> bool:
        return self.delta < 0 if self.lower_is_better else self.delta > 0

    @property
    def is_percent(self) -> bool:
        return "%%" in self.fmt

    def pob_text(self) -> str:
        """The line exactly as PoB's tooltip writes it (colour codes aside)."""
        text = f"{num_sep(_c_format(self.fmt, self.delta * self.scale, True))} {self.label}"
        if self.pct is not None:
            text += f" ({self.pct:+.1f}%)"
        return text

    def value_text(self, value: float) -> str:
        return _minus(num_sep(_c_format(self.fmt, value * self.scale, False)))

    def delta_text(self) -> str:
        return _minus(num_sep(_c_format(self.fmt, self.delta * self.scale, True)))

    def short_delta_text(self) -> str:
        """The change as the window shows it (1.0.2.13): in the short format of its row's
        before and after values ('−529.0k', '+1.20M', '−840') when they are big (BIG_VALUE),
        else PoB's own format with its decimals ('+12.5', '−3 %')."""
        if max(abs(self.before), abs(self.after), abs(self.delta)) * self.scale >= BIG_VALUE:
            return signed_big(self.delta * self.scale)
        return self.delta_text()

    def pct_text(self) -> str:
        pct = self.pct
        return "" if pct is None else _minus(f"{pct:+.1f} %")

    @property
    def magnitude(self) -> float:
        """For ordering inside a group: the percentage, else percentage points for a
        percent stat, else nothing (PoB's order)."""
        if self.pct is not None:
            return abs(self.pct)
        if self.is_percent:
            return abs(self.delta * self.scale)
        return 0.0


@dataclass
class Row:
    """One row of the window: a stat, or a resistance's two PoB lines joined."""
    label: str
    values: str            # '17,823 → 14,747'
    delta: str             # '−3,076'
    pct: str               # '−17.3 %'
    good: bool
    group: str
    minor: bool
    magnitude: float
    keys: tuple = ()
    position: tuple = ()
    """Where it goes inside its group (rows_for)."""


@dataclass
class DpsChange:
    stat: str = "CombinedDPS"
    before: float = 0.0
    after: float = 0.0
    full: bool = False
    minion: bool = False

    @property
    def pct(self) -> float | None:
        if abs(self.before) < MIN_CHANGE:
            return None
        return (self.after - self.before) / abs(self.before) * 100

    @property
    def changed(self) -> bool:
        return abs(self.after - self.before) > max(MIN_CHANGE, abs(self.before) * 1e-9)


@dataclass
class Tile:
    caption: str
    value: str           # '−8.0 %', '+91', '—'
    tone: str            # good, bad, ''
    note: str = ""       # under the caption (the DPS skill's name)
    tip: str = ""        # the tile's tooltip
    hint: bool = False   # a word, not a number ('Pick a skill'): drawn smaller


@dataclass
class JewelInfo:
    unique: bool = False
    radius: bool = False
    reasons: list = field(default_factory=list)    # timeless, allocates, sockets
    not_counted: list = field(default_factory=list)

    @property
    def special(self) -> bool:
        return bool(self.reasons)

    @classmethod
    def of(cls, raw: dict | None) -> "JewelInfo | None":
        if not raw:
            return None
        nc = raw.get("notCounted") or []
        return cls(bool(raw.get("unique")), bool(raw.get("radius")),
                   list(raw.get("reasons") or []), list(nc) if isinstance(nc, list) else [])


@dataclass
class SlotResult:
    slot: str
    label: str
    replaces: str = ""
    replaces_base: str = ""
    """The base type of what the slot holds now ('Time-Lost Emerald')."""
    also_replaces: str = ""
    changes: list[StatChange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # unmet requirements
    resist_warnings: list[tuple[str, float]] = field(default_factory=list)
    """Resistances pushed below their cap or further below: (element, points below)."""
    score: float = 0.0
    numbers: float = 0.0
    """The score without the requirement penalty: what the item's numbers do (v0.44.5)."""
    socket: bool = False    # a passive tree jewel socket ("Equip" isn't offered)
    weapon_set: int | None = None
    dps: DpsChange = field(default_factory=DpsChange)
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    jewel: JewelInfo | None = None
    """The jewel now in the socket (sockets only)."""
    unreliable: str = ""
    """Why PoB can't compare this slot reliably ('' = it can)."""
    dps_off: str = ""
    """Why this weapon set's DPS doesn't show how the build is played (1.0.2.12, '' = it
    does): the DPS skill isn't used with the set, or the set holds no weapon in PoB while
    the build's own set does. Its DPS shows "—", counts for nothing and never gets the ★."""
    dps_off_short: str = ""
    """The same reason short enough for the slot's button (1.0.2.13): 'set II is empty',
    'skill not used here'."""

    @property
    def rankable(self) -> bool:
        """May be the best slot (★): PoB compares it reliably and its numbers apply."""
        return not self.unreliable and not self.dps_off

    @property
    def unchanged(self) -> bool:
        return not self.changes and not self.warnings and not self.dps.changed

    @property
    def hand(self) -> str:
        if self.slot.startswith("Weapon 1"):
            return "Main hand"
        if self.slot.startswith("Weapon 2"):
            return "Off-hand"
        return ""

    def pct_of(self, key: str) -> float | None:
        if key == "dps":
            return None if self.dps_off else self.dps.pct
        b, a = self.before.get(key), self.after.get(key)
        if b is None or a is None or abs(b) < MIN_CHANGE:
            return None
        return (a - b) / abs(b) * 100

    def delta_of(self, key: str) -> float:
        return (self.after.get(key) or 0.0) - (self.before.get(key) or 0.0)


@dataclass
class CompareResult:
    status: str                       # ok, unknown_base, no_slot, error, not_wearable
    message: str = ""
    item_name: str = ""
    base: str = ""
    item_type: str = ""
    slots: list[SlotResult] = field(default_factory=list)
    not_counted: list[str] = field(default_factory=list)
    level_warning: str = ""
    elapsed: float = 0.0
    dps_skill: str = ""
    dps_full: bool = False
    rank_mode: str = "balanced"
    jewel: JewelInfo | None = None
    """The compared item itself, when it is a jewel."""
    weapon: bool = False
    """Compared in weapon slots (both weapon sets)."""
    assumed: list[str] = field(default_factory=list)
    """What the upgrade search's fair comparison assumed (runes put in, quality raised):
    the numbers are an estimate (v0.47.0)."""

    @property
    def best(self) -> SlotResult | None:
        for slot in self.slots:
            if slot.rankable:
                return slot
        return None

    @property
    def dps_never_changes(self) -> bool:
        """A weapon that changes nobody's DPS: the DPS skill probably doesn't use weapons."""
        return self.weapon and bool(self.slots) and not any(s.dps.changed for s in self.slots)


# ---- building the view -----------------------------------------------------------------------

def _group_of(key: str, minion: bool, rules: ViewRules) -> str:
    if minion:
        return "minion"
    for pattern, group in rules.groups:
        if pattern.search(key):
            return group
    return rules.default_group


def stat_changes(lines: list[dict], rules: ViewRules | None = None) -> list[StatChange]:
    rules = rules or view_rules()
    out = []
    for line in lines or []:
        change = StatChange(
            key=line.get("stat") or "", label=line.get("label") or "",
            before=float(line.get("before") or 0), after=float(line.get("after") or 0),
            fmt=line.get("fmt") or "d", scale=float(line.get("scale") or 1),
            comp_percent=bool(line.get("compPercent")),
            lower_is_better=bool(line.get("lowerIsBetter")),
            minion=bool(line.get("minion")), section=int(line.get("section") or 0),
            order=int(line.get("order") or 0))
        change.group = _group_of(change.key, change.minion, rules)
        pct = change.pct
        change.minor = bool(rules.minor and rules.minor.search(change.key)) or (
            pct is not None and abs(pct) < rules.minor_percent
            and change.group not in ("resistances",)) or _rounds_to_zero(change) or (
            not change.minion and _small_absolute(change, rules))
        out.append(change)
    return out


def _small_absolute(change: StatChange, rules: ViewRules) -> bool:
    """A change smaller than its stat's minor_absolute limit (Evasion 56 → 87: +55 %, but
    only 31 rating): under "More" however big its percentage."""
    for pattern, limit in rules.minor_absolute:
        if pattern.search(change.key):
            return abs(change.delta * change.scale) < limit
    return False


_ZERO = re.compile(r"[+−-]?0(\.0+)?(%|m)?")


def _rounds_to_zero(change: StatChange) -> bool:
    """A change too small to show in PoB's format ("+0.0 Ignite DPS (+107.9%)": a tiny
    number doubled): under "More", never at the top of its group."""
    return bool(_ZERO.fullmatch(change.delta_text().replace(",", "")))


def _resist_rows(changes: list[StatChange]) -> list[Row]:
    """A resistance and its 'Res. Over Max' line as one row: the resistance's own values and
    change when it moves (the over-cap buffer it lost isn't repeated; a shortfall is a
    warning), else how far over the cap it is."""
    rows = []
    for elem in ELEMENTS:
        res = next((c for c in changes if c.key == f"{elem}Resist"), None)
        over = next((c for c in changes if c.key == f"{elem}ResistOverCap"), None)
        if res is None and over is None:
            continue
        keys = tuple(c.key for c in (res, over) if c is not None)
        if res is not None:
            values = f"{res.value_text(res.before)} → {res.value_text(res.after)}"
        else:
            def over_text(v: float) -> str:
                text = over.value_text(v)
                return text if text.startswith(("0", "−")) else "+" + text
            values = f"{over_text(over.before)} → {over_text(over.after)} over cap"
        delta = res.delta if res is not None else over.delta
        rows.append(Row(elem, values, _minus(f"{delta:+.0f}%"), "", delta > 0, "resistances",
                        False, abs(delta), keys, (0, ELEMENTS.index(elem))))
    return rows


BIG_VALUE = 100_000
"""From here a row's values are shown short ('1.05M', '312.4k'), and so is its change."""


def _compact(change: StatChange, value: float) -> str:
    """A row's before/after value: PoB's format, big numbers short ('1.05M', '312.4k') so
    the row fits the window; its change follows (StatChange.short_delta_text, 1.0.2.13)."""
    if abs(value * change.scale) >= BIG_VALUE:
        return fmt_big(value * change.scale)
    return change.value_text(value)


def _position(change: StatChange, rules: ViewRules) -> tuple:
    """Defence: the fixed order of data/pob.json defence_order first; then, and in every
    other group, PoB's own order of its display stats (never the size of the change)."""
    fixed = len(rules.defence_order)
    if change.group == "defence" and not change.minion:
        fixed = next((i for i, p in enumerate(rules.defence_order) if p.search(change.key)),
                     fixed)
    return (fixed, change.section, change.order)


def rows_for(slot: SlotResult) -> list[Row]:
    """The slot's rows in window order: groups in GROUP_ORDER, inside a group the fixed
    defence order, then PoB's own order."""
    rules = view_rules()
    resist_keys = {f"{e}Resist" for e in ELEMENTS} | {f"{e}ResistOverCap" for e in ELEMENTS}
    rows = []
    for c in slot.changes:
        if c.key in REQUIREMENT_KEYS or (c.key in resist_keys and not c.minion):
            continue
        label = ("Minion " + c.label[0].lower() + c.label[1:]) if c.minion and c.group != "minion" \
            else c.label
        rows.append(Row(label, f"{_compact(c, c.before)} → {_compact(c, c.after)}",
                        c.short_delta_text(), c.pct_text(), c.good, c.group, c.minor, c.magnitude,
                        (c.key,), _position(c, rules)))
    rows += _resist_rows([c for c in slot.changes if not c.minion])
    order = {g: i for i, g in enumerate(GROUP_ORDER)}
    return sorted(rows, key=lambda r: (order.get(r.group, len(order)), r.position))


def fmt_big(value: float) -> str:
    v = abs(value)
    if v >= 1e6:
        return _minus(f"{value / 1e6:.2f}M")
    if v >= 1e4:
        return _minus(f"{value / 1e3:.1f}k")
    return _minus(f"{value:,.0f}")


def _signed(value: float, digits: int = 0, unit: str = "") -> str:
    return _minus(f"{value:+,.{digits}f}{unit}")


def signed_big(value: float) -> str:
    """A change in fmt_big's short format with its sign: '−529.0k', '+1.20M', '−840'."""
    text = fmt_big(value)
    return "+" + text if value > 0 and not text.startswith("0") else text


def signed_amount(value: float) -> str:
    """A whole-number change (Life, ES) for a tile or a cell: '+1,234', short from
    BIG_VALUE on ('+152.3k'), like the rows (1.0.2.13)."""
    return signed_big(value) if abs(value) >= BIG_VALUE else _signed(value)


def tiles(slot: SlotResult | None, result: CompareResult) -> list[Tile]:
    """DPS, EHP, Life, ES: each coloured by its own change ('' = no change)."""
    if slot is None:
        return [Tile("DPS", "—", ""), Tile("EHP", "—", ""), Tile("Life", "—", ""),
                Tile("ES", "—", "")]
    note = "Full DPS" if result.dps_full else result.dps_skill

    def tone(v: float | None) -> str:
        if v is None or abs(v) < 0.05:
            return ""
        return "good" if v > 0 else "bad"

    dps = slot.dps
    if slot.dps_off:   # 1.0.2.12: not how the build is played; never a gain or a loss
        return [Tile("DPS", "—", "", note, tip=slot.dps_off)] + _defence_tiles(slot, tone)
    if dps.changed and dps.pct is not None:
        dps_tile = Tile("DPS", _signed(dps.pct, 1, " %"), tone(dps.pct), note)
    elif dps.changed:
        dps_tile = Tile("DPS", "+" + fmt_big(dps.after), "good" if dps.after > 0 else "", note)
    elif abs(dps.before) < MIN_CHANGE and abs(dps.after) < MIN_CHANGE:
        # the DPS skill does no damage at all (a trigger such as On Kill Monster Explosion)
        who = f"{note} has" if note else "The DPS skill has"
        dps_tile = Tile("DPS", "Pick a skill", "", tip=(
            f"{who} no DPS in Path of Building, so no item changes it. Choose the skill for "
            "DPS on the Build page."), hint=True)
    else:
        dps_tile = Tile("DPS", "—", "", note)
    return [dps_tile] + _defence_tiles(slot, tone)


def _defence_tiles(slot: SlotResult, tone) -> list[Tile]:
    """EHP, Life, ES: each coloured by its own change."""
    ehp = slot.pct_of("TotalEHP")
    out = [Tile("EHP", _signed(ehp, 1, " %") if ehp is not None and abs(ehp) >= 0.05
                else "—", tone(ehp))]
    for key, caption in (("Life", "Life"), ("EnergyShield", "ES")):
        d = slot.delta_of(key)
        out.append(Tile(caption, signed_amount(d) if abs(d) >= 0.5 else "—",
                        "" if abs(d) < 0.5 else ("good" if d > 0 else "bad")))
    return out


def _requirement_warnings(after: dict) -> list[str]:
    out = []
    for key, label in ATTRIBUTES:
        have, need = after.get(key), after.get(f"Req{key}")
        if have is not None and need is not None and need > have:
            out.append(f"Needs {need - have:.0f} more {label}")
    return out


def _resist_warnings(before: dict, after: dict) -> list[tuple[str, float]]:
    out = []
    elements = ELEMENTS[:3] if after.get("ChaosInoculation") else ELEMENTS
    for elem in elements:
        miss_after = after.get(f"Missing{elem}Resist") or 0.0
        miss_before = before.get(f"Missing{elem}Resist") or 0.0
        if miss_after > 0.5 and miss_after > miss_before + 0.5:
            out.append((elem, miss_after))
    return out


def resist_warning_texts(items: list[tuple[str, float]]) -> list[str]:
    """'Fire, cold and lightning resistance 58 % below cap' (elements with the same
    shortfall share a line)."""
    by_amount: dict[int, list[str]] = {}
    for elem, amount in items:
        by_amount.setdefault(round(amount), []).append(elem)
    out = []
    for amount, elems in sorted(by_amount.items(), key=lambda kv: -kv[0]):
        names = [e.lower() for e in elems]
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        out.append(f"{joined[0].upper() + joined[1:]} resistance {amount} % below cap")
    return out


def slot_warnings(slot: SlotResult) -> list[str]:
    return slot.warnings + resist_warning_texts(slot.resist_warnings)


def score(slot: SlotResult, mode: str = "balanced", rules: ViewRules | None = None,
          requirements: bool = True) -> float:
    """The ranking score; `requirements` False leaves the unmet requirements' penalty out
    (the numbers alone: the verdict and the slot's colour)."""
    rules = rules or view_rules()
    dps = slot.pct_of("dps") or 0.0   # 1.0.2.12: none where it doesn't apply (dps_off)
    ehp = slot.pct_of("TotalEHP") or 0.0
    if mode == "dps":
        value = dps + rules.tie_weight * ehp
    elif mode == "ehp":
        value = ehp + rules.tie_weight * dps
    else:
        value = dps + rules.balanced_ehp_weight * ehp
    if requirements:
        value -= rules.requirement_penalty * len(slot.warnings)
    for _elem, points in slot.resist_warnings:
        value -= rules.resist_penalty + rules.resist_penalty_per_point * points
    return value


def replaces_radius_jewel(slot: SlotResult) -> bool:
    """A jewel socket whose jewel has a radius (Time-Lost jewels and others): its value
    depends on the passives around the socket."""
    return bool(slot.socket and slot.jewel and slot.jewel.radius)


def radius_note(slot: SlotResult) -> str:
    """'Replaces a Time-Lost jewel: check its radius bonuses' under the tiles ('' = none)."""
    if not replaces_radius_jewel(slot) or slot.unreliable:
        return ""
    kind = "a Time-Lost jewel" if jewel_base(slot).startswith("Time-Lost") else "a radius jewel"
    return f"Replaces {kind}: check its radius bonuses"


TIE = 0.05
"""Scores closer than this (the shown precision, one decimal of a percent) are a tie."""


def socket_kind(slot: SlotResult) -> int:
    """For a tie between slots: 0 an empty slot, 1 a normal jewel (or any non-socket item),
    2 a radius jewel, 3 a unique jewel; the lower is preferred."""
    if not slot.replaces:
        return 0
    if not slot.socket or slot.jewel is None:
        return 1
    if slot.jewel.unique:
        return 3
    return 2 if slot.jewel.radius else 1


def holds_unique_jewel(slot: SlotResult) -> bool:
    return bool(slot.socket and slot.jewel and slot.jewel.unique)


def rank(result: CompareResult, mode: str = "balanced") -> None:
    """Sorts the slots best first by `mode`; unreliable slots last, never best.
    - A socket holding a unique jewel is suggested only when it beats the best other socket
      by more than `radius_margin_percent` (EHP %, DPS % when ranking by DPS).
    - On a tie (scores within TIE), an empty slot is preferred, then a normal jewel, then a
      radius jewel, then a unique one (`socket_kind`).
    - When the best socket holds a radius jewel and a socket without one is within
      `radius_margin_percent` of it, that one is suggested instead."""
    rules = view_rules()
    result.rank_mode = mode if mode in RANK_MODES else "balanced"
    for slot in result.slots:
        slot.score = score(slot, result.rank_mode)
        slot.numbers = score(slot, result.rank_mode, requirements=False)
    result.slots.sort(key=lambda s: (bool(s.unreliable), bool(s.dps_off), -s.score,
                                     socket_kind(s)))
    best = result.best
    if best is None:
        return

    def key(slot: SlotResult) -> float:
        value = slot.pct_of("dps") if result.rank_mode == "dps" else slot.pct_of("TotalEHP")
        return value or 0.0

    def to_front(slot: SlotResult) -> None:
        result.slots.remove(slot)
        result.slots.insert(0, slot)

    # a unique jewel's socket only with a clear lead over the best other socket
    if holds_unique_jewel(best):
        other = next((s for s in result.slots
                      if s.rankable and not holds_unique_jewel(s)), None)
        if other is not None and key(best) <= key(other) + rules.radius_margin:
            to_front(other)
            best = other
    # a tie: the plainest slot
    tied = [s for s in result.slots if s.rankable and s.score >= best.score - TIE
            and (s is best or not holds_unique_jewel(s))]
    plainest = min(tied, key=socket_kind)
    if socket_kind(plainest) < socket_kind(best):
        to_front(plainest)
        best = plainest
    if not replaces_radius_jewel(best):
        return
    for slot in result.slots:
        if slot is best or not slot.rankable or replaces_radius_jewel(slot) \
                or holds_unique_jewel(slot):
            continue
        if key(slot) >= key(best) - rules.radius_margin and slot.score > -MIN_CHANGE \
                and not slot.warnings and not slot.resist_warnings:
            to_front(slot)
        return     # only the next best plain socket is considered


def headline(slot: SlotResult, mode: str = "balanced") -> str:
    """The slot's short result for its button: '−31.6 % EHP', '+4.1 % DPS', 'no change'
    (1.0.2.12: never DPS where it doesn't apply; 1.0.2.13: such a weapon set says so,
    'no DPS · set II is empty', instead of a defence change or "small changes")."""
    if slot.dps_off:
        return f"no DPS · {slot.dps_off_short}" if slot.dps_off_short else "no DPS"
    dps, ehp = slot.pct_of("dps"), slot.pct_of("TotalEHP")
    dps = dps if dps is not None and abs(dps) >= 0.05 else None
    ehp = ehp if ehp is not None and abs(ehp) >= 0.05 else None
    if mode == "dps":
        pick = ("DPS", dps) if dps is not None else ("EHP", ehp)
    elif mode == "ehp":
        pick = ("EHP", ehp) if ehp is not None else ("DPS", dps)
    else:   # the larger part of the balanced score
        parts = [p for p in (("DPS", dps), ("EHP", ehp)) if p[1] is not None]
        weight = {"DPS": 1.0, "EHP": view_rules().balanced_ehp_weight}
        pick = max(parts, key=lambda p: abs(p[1]) * weight[p[0]]) if parts else ("", None)
    if pick[1] is None:
        return "no change" if slot.unchanged else "small changes"
    return f"{_signed(pick[1], 1, ' %')} {pick[0]}"


NO_UPGRADE = "No upgrade"
MIRRORWORTHY = "Mirrorworthy"


def verdict(result: CompareResult) -> tuple[str, str]:
    """A short word above the slots (the maintainer's wish of 2026-12-08), with its note:
    - "No upgrade" when every slot PoB compares reliably is worse in the chosen ranking
      by its numbers (below the shown precision, TIE; resistances pushed below their cap
      count against it, unmet level or attribute requirements don't: v0.44.5, the user's
      wish; they are warnings);
    - "Mirrorworthy" when the best slot is better in DPS, EHP, life and energy shield at
      once (each at least the shown precision) with no warning;
    - ("", "") otherwise."""
    reliable = [s for s in result.slots if s.rankable]   # 1.0.2.12: only what applies
    if not reliable:
        return "", ""
    if all(s.numbers < -TIE for s in reliable):
        return NO_UPGRADE, no_upgrade_note(reliable, result.rank_mode)
    best = result.best
    if best is not None and not slot_warnings(best):
        dps, ehp = best.pct_of("dps"), best.pct_of("TotalEHP")
        if (dps is not None and dps >= TIE and ehp is not None and ehp >= TIE
                and best.delta_of("Life") >= 0.5 and best.delta_of("EnergyShield") >= 0.5):
            return MIRRORWORTHY, "Better in DPS, EHP, life and energy shield."
    return "", ""


def _trend(value: float | None) -> int:
    """-1 a drop, +1 a rise, 0 no change at the shown precision."""
    if value is None or abs(value) < TIE:
        return 0
    return 1 if value > 0 else -1


def no_upgrade_note(slots: list[SlotResult], mode: str = "balanced") -> str:
    """What the numbers of the slots behind "No upgrade" really do (v0.46.1, the user's
    report: "Every slot is worse by DPS and EHP" while DPS didn't change at all). Each of
    DPS and EHP gets its own words: 'drops', 'doesn't change', 'drops or stays the same',
    'rises in some slots'; the ranking's main number first."""
    every = " in every slot" if len(slots) > 1 else ""
    some = " in some slots" if len(slots) > 1 else ""
    order = ("ehp", "dps") if mode == "ehp" else ("dps", "ehp")
    parts = []
    for key in order:
        name = "DPS" if key == "dps" else "EHP"
        trends = {_trend(s.pct_of("dps") if key == "dps" else s.pct_of("TotalEHP"))
                  for s in slots}
        if trends == {-1}:
            parts.append(f"{name} drops{every}")
        elif trends == {0}:
            parts.append(f"{name} doesn't change")
        elif 1 not in trends:
            parts.append(f"{name} drops or stays the same")
        else:
            parts.append(f"{name} rises{some}")
    if any(s.resist_warnings for s in slots):
        parts.append("resistances fall below their cap")
    text = "; ".join(parts)
    return text[0].upper() + text[1:] + "."


def slot_tone(slot: SlotResult) -> str:
    """'good', 'bad' or '' for the slot overall, by its numbers (v0.44.5: an unmet
    requirement is a warning, not a colour)."""
    if slot.unreliable:
        return ""
    if slot.resist_warnings or slot.numbers < -MIN_CHANGE:
        return "bad"
    if slot.numbers > MIN_CHANGE:
        return "good"
    return ""


def slot_label(res: dict) -> str:
    slot = res.get("slot") or ""
    if res.get("socket"):
        current = (res.get("replaces") or {}).get("name")
        return current.split(",")[0] if current else "Empty socket"
    if res.get("set"):
        from .builds import set_numeral
        hand = "Main hand" if slot.startswith("Weapon 1") else "Off-hand"
        return f"{set_numeral(res['set'])} · {hand}"
    from .builds import base_slot
    return base_slot(slot)


def jewel_base(slot: SlotResult) -> str:
    """The base type of the slot's current item: 'Time-Lost Emerald', 'Timeless Jewel'."""
    if slot.replaces_base:
        return slot.replaces_base
    return slot.replaces.split(",", 1)[1].strip() if "," in slot.replaces else ""


def short_name(name: str) -> str:
    """'Onslaught Pace' from PoB's 'Onslaught Pace, Sekhema Sandals'."""
    return name.split(",")[0].strip() if name else name


def slot_heading(slot: SlotResult, also: bool = True) -> str:
    """'replaces Onslaught Pace', or 'the slot is empty now'; with `also` (tooltips, tools)
    followed by the off-hand it empties: '… · also removes Bone Buckler'."""
    text = (f"replaces {short_name(slot.replaces)}" if slot.replaces
            else "the slot is empty now")
    if also and slot.also_replaces:
        text += f" · {also_removes(slot)}"
    return text


def also_removes(slot: SlotResult) -> str:
    """'also removes Bone Buckler': the off-hand PoB's own rule says can't stay with the new
    main hand (a quiver stays with a bow, a focus with a staff under Instruments of Power, …);
    empty when nothing else is removed."""
    return f"also removes {short_name(slot.also_replaces)}" if slot.also_replaces else ""


def _unreliable(jewel: JewelInfo | None, new: JewelInfo | None, socket: bool) -> str:
    if not socket:
        return ""
    for which, info in (("The jewel in this socket", jewel), ("This jewel", new)):
        if info and info.reasons:
            return f"{which} can't be compared reliably: {JEWEL_REASONS[info.reasons[0]]}."
    return ""


_RUNE_MARK = re.compile(r"\s*\(rune\)\s*$")
_RANGE = re.compile(r"\(\s*[+-]?\d+(?:\.\d+)?\s*-\s*[+-]?\d+(?:\.\d+)?\s*\)")
_ANY_NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")


def _wording(line: str) -> str:
    return " ".join(_ANY_NUMBER.sub("#", _RANGE.sub("", line)).lower().split())


def dropped_rune_lines(sent: str, lines) -> list[str]:
    """The rune lines of the text PoB got that PoB didn't keep (1.0.0.33): PoB 0.26.0 works
    out an item's runes and idols from its rune lines and rebuilds those lines from its own
    rune data, dropping a rune it can't trace (an older wording, a rune it doesn't know yet)
    with every line of it. Compared by wording with the numbers masked, so a line PoB keeps
    with another value or joined with a twin is not counted as dropped."""
    kept = {_wording(str(line.get("text") or "")) for line in lines or ()
            if isinstance(line, dict) and line.get("kind") == "rune"}
    out = []
    for line in sent.splitlines():
        if _RUNE_MARK.search(line):
            text = _RUNE_MARK.sub("", line).strip()
            if text and _wording(text) not in kept and text not in out:
                out.append(text)
    return out


def dps_off_reason(weapon_set, base: dict, own: dict | None, own_set,
                   result: CompareResult) -> str:
    return dps_off_reasons(weapon_set, base, own, own_set, result)[0]


def dps_off_reasons(weapon_set, base: dict, own: dict | None, own_set,
                    result: CompareResult) -> tuple[str, str]:
    """Why weapon set `weapon_set`'s DPS doesn't show how the build is played (1.0.2.12, ''
    = it does), from the bridge's per-set base (`mainUsed`, `weapons`, `skill`; an older
    answer without them: '').
    - The DPS skill's socket group is switched off for the set in Path of Building: PoB then
      calculates it in another set, so the set's DPS is that set's.
    - The set holds no weapon in PoB while the build's own set does: the comparison would
      be against no weapon at all, which isn't how the build is played (the player uses the
      skill with the own set's weapon).
    -> (the reason for the tile's tip and the panel, the short one for the slot's button)."""
    from .builds import set_numeral
    skill = base.get("skill") or result.dps_skill or "The DPS skill"
    if not result.dps_full and base.get("mainUsed") is False:
        return f"{skill} isn't used with this weapon set", "skill not used here"
    own = own or {}
    if (own_set is not None and weapon_set != own_set and base.get("weapons") == 0
            and (own.get("weapons") or 0) > 0):
        return (f"Weapon set {set_numeral(weapon_set)} is empty in your Path of Building "
                f"build: {skill} is played with set {set_numeral(own_set)}",
                f"set {set_numeral(weapon_set)} is empty")
    return "", ""


def from_raw(raw: dict, not_mods: frozenset[str] = frozenset(),
             mode: str = "balanced", sent: str = "") -> CompareResult:
    """The view of the worker's `compare` answer. `sent`: the item text PoB got; its rune
    lines PoB dropped join "Not counted by PoB" (1.0.0.33) instead of being lost."""
    if not raw.get("known"):
        return CompareResult("unknown_base", raw.get("error")
                             or "Path of Building doesn't know this item's base type")
    result = CompareResult("ok", item_name=raw.get("name") or "", base=raw.get("base") or "",
                           item_type=raw.get("type") or "",
                           dps_skill=raw.get("dps_skill") or "",
                           dps_full=raw.get("dps_mode") == "full",
                           jewel=JewelInfo.of(raw.get("jewel")))
    result.not_counted = [line for line in raw.get("unsupported") or []
                          if line.strip() and line.strip() not in not_mods]
    if sent:
        result.not_counted += [line for line in dropped_rune_lines(sent, raw.get("lines"))
                               if line not in result.not_counted and line not in not_mods]
    need, have = raw.get("levelReq") or 0, raw.get("characterLevel") or 0
    if need and have and need > have:
        result.level_warning = f"Requires level {need:.0f}; the build is level {have:.0f}"
    bases = raw.get("bases") or {}
    own_set = raw.get("active_set")
    default_before = raw.get("base_metrics") or {}
    rules = view_rules()
    for res in raw.get("results") or []:
        base = bases.get(str(res.get("base"))) or {}
        before = base.get("metrics") or default_before
        after = res.get("metrics") or {}
        d = res.get("dps") or {}
        replaces = res.get("replaces") or {}
        slot = SlotResult(
            slot=res.get("slot") or "", label=slot_label(res),
            replaces=replaces.get("name") or "",
            replaces_base=replaces.get("base") or "",
            also_replaces=(res.get("alsoReplaces") or {}).get("name") or "",
            changes=stat_changes(res.get("stats") or [], rules),
            socket=bool(res.get("socket")), weapon_set=res.get("set"),
            dps=DpsChange(d.get("stat") or "CombinedDPS", float(d.get("before") or 0),
                          float(d.get("after") or 0), bool(d.get("full")),
                          bool(d.get("minion"))),
            before=before, after=after, jewel=JewelInfo.of(replaces.get("jewel")))
        # requirements and resistances the build already misses don't count against the item
        slot.warnings = [w for w in _requirement_warnings(after)
                         if w not in _requirement_warnings(before)]
        slot.resist_warnings = _resist_warnings(before, after)
        slot.unreliable = _unreliable(slot.jewel, result.jewel, slot.socket)
        if res.get("set"):
            result.weapon = True
            slot.dps_off, slot.dps_off_short = dps_off_reasons(
                res.get("set"), base, bases.get(str(own_set)), own_set, result)
            if slot.dps_off:   # its offence lines are the unused skill's: not shown either
                hidden = {"offence", "minion"} if slot.dps.minion else {"offence"}
                slot.changes = [c for c in slot.changes if c.group not in hidden]
        for words in ((res.get("fair") or {}).get("assumed") or []):
            if words not in result.assumed:
                result.assumed.append(str(words))
        result.slots.append(slot)
    rank(result, mode)
    if not result.slots:
        result.status = "no_slot"
        result.message = "No slot for it in the build's weapon sets and tree"
    return result


def is_jewel_result(result: CompareResult) -> bool:
    return bool(result.slots) and all(s.socket for s in result.slots)


def jewel_groups(result: CompareResult) -> tuple[list[SlotResult], list[SlotResult]]:
    """(normal sockets best to worst, unique or special sockets): a socket whose jewel is
    unique or that PoB can't compare reliably goes in the second group."""
    normal, special = [], []
    for slot in result.slots:
        if slot.unreliable or (slot.jewel and slot.jewel.unique):
            special.append(slot)
        else:
            normal.append(slot)
    return normal, special


def jewel_cells(slot: SlotResult) -> tuple[str, str, str, str]:
    """(DPS, Life, ES, EHP) for a socket's table row; '—' for no change."""
    if slot.unreliable:
        return ("", "", "", "")
    dps = slot.dps.pct
    ehp = slot.pct_of("TotalEHP")
    life, es = slot.delta_of("Life"), slot.delta_of("EnergyShield")
    return (_signed(dps, 1, "%") if dps is not None and abs(dps) >= 0.05 else "—",
            signed_amount(life) if abs(life) >= 0.5 else "—",
            signed_amount(es) if abs(es) >= 0.5 else "—",
            _signed(ehp, 1, "%") if ehp is not None and abs(ehp) >= 0.05 else "—")


def change_texts(change: StatChange) -> tuple[str, str]:
    """('2,079 → 1,959', '−120  −5.8 %') for one row (tools/pob_compare.py)."""
    values = f"{change.value_text(change.before)} → {change.value_text(change.after)}"
    pct = change.pct_text()
    return values, f"{change.delta_text()}  {pct}" if pct else change.delta_text()


def summary_line(slot: SlotResult, limit: int = 4) -> str:
    """'−8.0 % EHP, +91 Total Life, …' for the tool's output."""
    parts = []
    if slot.dps_off:   # 1.0.2.12
        parts.append("DPS doesn't apply")
    elif slot.dps.changed and slot.dps.pct is not None:
        parts.append(f"{_signed(slot.dps.pct, 1, ' %')} DPS")
    ehp = slot.pct_of("TotalEHP")
    if ehp is not None and abs(ehp) >= 0.05:
        parts.append(f"{_signed(ehp, 1, ' %')} EHP")
    for key, label in (("Life", "life"), ("EnergyShield", "energy shield"), ("Mana", "mana")):
        d = slot.delta_of(key)
        if abs(d) >= 0.5:
            parts.append(f"{signed_amount(d)} {label}")
    parts += [w.lower() for w in slot_warnings(slot)]
    return ", ".join(parts[:limit]) if parts else "No change"
