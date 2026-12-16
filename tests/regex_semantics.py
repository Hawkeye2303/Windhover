"""Checks a regex builder by meaning (docs/regex-engine-spec.md): given picks, the search
text must match exactly the items that satisfy them.

Engine-agnostic. The items are made here from our own data (data/regex_own/, every tier and
wording RePoE lists) and the line facts (data/regex_item_text.json); for each set of picks the
harness makes the items that decide it: every mod of the kind on its own and next to the
wanted ones, the wanted ones at and just below their minimums, every tier, revive count,
rarity, property value and type, and a few hundred random items, in the advanced form (with
and without the "{ … Modifier … }" header lines and " — Unscalable Value") and, when no
minimum value is picked, the plain form. The answer is worked out from the item's lines (an
item "has" a mod when it shows every line of one of the mod's wordings, numbers aside) and
compared with the search text under two models of the search box: search.matches (the whole
text, as tests/test_regex_*.py use it) and line by line (spec section 1.6). Both must agree.

An engine is reached through `Engine`: four modules (waystone, tablet, relic, item) with
load(), Picks, build(picks, catalogue), describe(picks, catalogue) and has_value(mod)
(spec section 6).
No Qt, no network.
"""
from __future__ import annotations

import importlib
import json
import random
import re
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from types import SimpleNamespace

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.config.paths import DATA_DIR
from windhover.regex_builder import search

OWN_DIR = DATA_DIR / "regex_own"
FACTS_FILE = DATA_DIR / "regex_item_text.json"
FACTS = json.loads(FACTS_FILE.read_text(encoding="utf-8"))
COMMON = FACTS["common"]
UNSCALABLE = COMMON["unscalable"]
KINDS = ("waystone", "tablet", "relic", "item")

NUM = r"-?\d+(?:\.\d+)?"
TOKEN = re.compile(rf"(?:{NUM})?\({NUM}-{NUM}\)|{NUM}|#")
TEMPLATE_TOKEN = re.compile(rf"\(({NUM})-({NUM})\)|({NUM})")
VALUE_TOKEN = re.compile(rf"({NUM})(?:\({NUM}-{NUM}\))?")

# Magic tablet and relic names: our data has no affix names for them; these are from copies.
TABLET_NAMES = ("Treasurer's", "of Freeze Time")
RELIC_NAMES = ("Revitalising", "of Empowerment")


# ---- lines --------------------------------------------------------------------------------

def norm(line: str) -> str:
    """A line's words with every number (and roll range) as '#': "is this the same line?"."""
    line = line.replace(UNSCALABLE, "").replace("[", "").replace("]", "")
    line = TOKEN.sub("#", line)
    line = re.sub(r"[+-]#", "#", line)
    return " ".join(line.lower().split())


def line_key(line: str) -> str:
    """"Is this the same line?" (spec section 2): the words, numbers aside, with "reduced" =
    "increased" and "less" / "fewer" = "more" (the game writes a negative roll of an
    increased stat as reduced)."""
    swap = {"reduced": "increased", "less": "more", "fewer": "more"}
    return " ".join(swap.get(w, w) for w in norm(line).split())


LOOSE = {"an": "#", "a": "#", "is": "are"}


def loose_key(line: str) -> str:
    """The line's key read as singular or plural alike: at a roll of 1 the game may write a
    line in the singular without its range ("Expeditions contain 1 Vaal Relic in Map" for
    "(1-2) Vaal Relics"), which our data doesn't always list (spec section 2)."""
    words = []
    for w in line_key(line).split():
        w = LOOSE.get(w, w)
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        words.append(w)
    return " ".join(words)


def mod_key(text: str) -> str:
    """A mod's text (lines joined by '|' or ' / ', numbers as '#' or ranges) as one key."""
    return "|".join(norm(part) for part in re.split(r"\s/\s|\|", text))


@dataclass(frozen=True)
class Slot:
    lo: str
    hi: str
    ranged: bool

    @property
    def decimal(self) -> bool:
        return "." in self.lo or "." in self.hi

    @property
    def low(self) -> float:
        return min(float(self.lo), float(self.hi))

    @property
    def high(self) -> float:
        return max(float(self.lo), float(self.hi))

    def values(self) -> list[str]:
        """Rolls to try: both ends and one in between."""
        if not self.ranged:
            return [self.lo]
        if self.decimal:
            return [self.lo, self.hi]
        lo, hi = int(self.low), int(self.high)
        return [str(v) for v in dict.fromkeys((lo, (lo + hi) // 2, hi))]


def slots(template: str) -> list[Slot]:
    out = []
    for m in TEMPLATE_TOKEN.finditer(template):
        if m.group(3) is not None:
            out.append(Slot(m.group(3), m.group(3), False))
        else:
            out.append(Slot(m.group(1), m.group(2), m.group(1) != m.group(2)))
    return out


def render_line(template: str, values: list[str], ranged: bool) -> str:
    """The template with each range at its value: "13(7-13)" (ranged) or "13" (plain)."""
    it = iter(values)

    def one(m):
        v = next(it)
        if m.group(3) is not None:
            return m.group(0)
        return f"{v}{m.group(0)}" if ranged else v
    return TEMPLATE_TOKEN.sub(one, template)


def line_values(line: str) -> list[float]:
    return [float(m.group(1)) for m in VALUE_TOKEN.finditer(line)]


# ---- the mods of a kind (from our data) ------------------------------------------------------

@dataclass
class UMod:
    uid: str
    key: str                      # mod_key of its text: how an engine's mod is found
    group: str                    # prefix / suffix / other (tablets) / the item category
    templates: list[list[str]]    # each tier's lines, with roll ranges
    names: tuple[str, ...] = ()   # affix names (waystones: one; items: per tier)
    tags: tuple[str, ...] = ()
    remaining: tuple[str, ...] = ()

    @cached_property
    def wordings(self) -> dict[tuple[str, ...], list[list[str]]]:
        out: dict[tuple[str, ...], list[list[str]]] = {}
        for t in self.templates:
            out.setdefault(tuple(line_key(line) for line in t), []).append(t)
        return out

    @cached_property
    def value_pos(self) -> dict[tuple[str, ...], tuple[int, int] | None]:
        """Per wording: (line, number) of the value number: the first number that rolls."""
        out = {}
        for wkey, temps in self.wordings.items():
            pos = None
            for j in range(len(wkey)):
                count = len(slots(temps[0][j]))
                for k in range(count):
                    if any(slots(t[j])[k].ranged for t in temps if len(slots(t[j])) == count):
                        pos = (j, k)
                        break
                if pos:
                    break
            out[wkey] = pos
        return out

    @cached_property
    def value_range(self) -> tuple[int, int] | None:
        """(lowest, highest) of the value number over all tiers, or None: no minimum value
        by the spec (no rolling number, or a decimal one)."""
        lows, highs = [], []
        for wkey, temps in self.wordings.items():
            pos = self.value_pos[wkey]
            if pos is None:
                return None
            for t in temps:
                ss = slots(t[pos[0]])
                if pos[1] >= len(ss) or ss[pos[1]].decimal:
                    return None
                lows.append(ss[pos[1]].low)
                highs.append(ss[pos[1]].high)
        return (int(min(lows)), int(max(highs))) if lows else None

    def has(self, keys: set[str]) -> bool:
        return any(all(k in keys for k in wkey) for wkey in self.wordings)

    def partly(self, keys: set[str], loose: set[str] = frozenset()) -> bool:
        """Shows some of the lines of a mod of several lines, or a line that reads like one
        of the mod's in the singular or plural (spec sections 2 and 3.1)."""
        return (any(k in keys for wkey in self.wordings for k in wkey)
                or any(loose_key(k) in loose for wkey in self.wordings for k in wkey))

    def value(self, lines: list[str], keys: set[str]) -> float | None:
        best = None
        for wkey in self.wordings:
            if not all(k in keys for k in wkey):
                continue
            pos = self.value_pos[wkey]
            if pos is None:
                continue
            for line in lines:
                if line_key(line) == wkey[pos[0]]:
                    vals = line_values(line.replace(UNSCALABLE, ""))
                    if pos[1] < len(vals):
                        best = vals[pos[1]] if best is None else max(best, vals[pos[1]])
        return best

    def instance(self, rng: random.Random, value: int | None = None, end: str | None = None):
        """One roll of the mod: (advanced lines, plain lines). value: the value number's roll
        (a tier that can roll it is chosen); end: "lo"/"hi" for every number."""
        choices = []
        for wkey, temps in self.wordings.items():
            for t in temps:
                if value is not None:
                    pos = self.value_pos[wkey]
                    if pos is None:
                        continue
                    s = slots(t[pos[0]])[pos[1]]
                    if not (s.low <= value <= s.high):
                        continue
                choices.append((wkey, t))
        if not choices:
            return None
        wkey, t = rng.choice(choices)
        pos = self.value_pos[wkey]
        adv, plain = [], []
        for j, line in enumerate(t):
            vals = []
            for k, s in enumerate(slots(line)):
                if value is not None and pos == (j, k):
                    vals.append(str(value))
                elif end == "lo":
                    vals.append(s.values()[0])
                elif end == "hi":
                    vals.append(s.values()[-1])
                else:
                    vals.append(rng.choice(s.values()))
            adv.append(render_line(line, vals, True))
            plain.append(render_line(line, vals, False))
        return Inst(self, adv, plain)


@dataclass
class Inst:
    mod: UMod
    advanced: list[str]
    plain: list[str]


def _split(raw: str) -> list[str]:
    return [line for line in re.split(r"[|\n]", raw) if line]


def _relic_template(name: str, ranges) -> list[str]:
    it = iter(ranges)

    def one(_m):
        lo, hi = next(it, (1, 1))
        lo, hi = (int(lo) if float(lo).is_integer() else lo), (int(hi) if float(hi).is_integer() else hi)
        return str(lo) if lo == hi else f"({lo}-{hi})"
    return _split(re.sub("#", one, name))


def _load(name: str):
    return json.loads((OWN_DIR / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def universe(kind: str) -> list[UMod] | dict[str, list[UMod]]:
    """Every mod of the kind from data/regex_own/ (items: by class name)."""
    if kind == "waystone":
        return [UMod(f"w{t['id']}", mod_key(t["rawText"]),
                     "prefix" if t["options"].get("prefix") else "suffix", [_split(t["rawText"])],
                     (t["options"].get("name", ""),), tuple(t["options"].get("tags", ())),
                     tuple(t.get("remaining", ())))
                for t in _load("Waystone.json")["tokens"]]
    if kind == "tablet":
        groups = {True: "prefix", False: "suffix", None: "other"}
        return [UMod(f"t{t['id']}", mod_key(t["rawText"]), groups[t["options"].get("prefix")],
                     [_split(t["rawText"])], (), tuple(t["options"].get("tags", ())))
                for t in _load("Tablet.json")["tokens"]]
    if kind == "relic":
        out = []
        for i, e in enumerate(_load("Relic.json")):
            t = _relic_template(e["name"], e.get("ranges", []))
            others = [_split(w) for w in FACTS["relic"]["other_wordings"].get(e["name"], [])]
            out.append(UMod(f"r{i}", mod_key(e["name"]),
                            "prefix" if e.get("affix") == "PREFIX" else "suffix", [t] + others))
        return out
    classes = {}
    for entry in _load("Item.json"):
        mods = []
        for cat in entry["categoryRegex"]:
            for m in cat["modifiers"]:
                temps = [_split(a["name"]) for a in m.get("affixes", [])] or [_split(m["desc"])]
                names = tuple(a.get("desc", "") for a in m.get("affixes", []))
                mods.append(UMod(f"{entry['basetype']}|{cat['category']}|{m['desc']}",
                                 mod_key(m["desc"]), cat["category"], temps, names))
        classes[entry["basetype"]] = mods
    return classes


@lru_cache(maxsize=None)
def removed_classes() -> frozenset[str]:
    rules = json.loads((DATA_DIR / "regex_item.json").read_text(encoding="utf-8"))
    return frozenset(rules["removed_classes"]["names"])


@lru_cache(maxsize=None)
def item_bases() -> dict[str, list[str]]:
    """Bases by class; RePoE's placeholders ("[DNT] …", "[UNUSED] …") never drop: left out."""
    return {e["name"]: [b for b in e["items"] if not b.startswith("[")]
            for e in _load("Basetypes.json")}


# ---- engines ------------------------------------------------------------------------------

def _group_of(kind: str, mod) -> str:
    if kind == "item":
        return mod.category
    p = getattr(mod, "prefix", None)
    if kind == "tablet":
        return {True: "prefix", False: "suffix"}.get(p, "other")
    return "prefix" if p else "suffix"


class Engine:
    """An engine as the harness uses it. modules: kind -> module (spec section 6)."""

    def __init__(self, name: str, modules: dict, tolerate_remaining: bool = False):
        self.name = name
        self.modules = modules
        self.tolerate_remaining = tolerate_remaining
        self._cat = {}
        self._maps = {}

    def catalogue(self, kind: str):
        if kind not in self._cat:
            self._cat[kind] = self.modules[kind].load()
        return self._cat[kind]

    def mods(self, kind: str, item_class: str = ""):
        cat = self.catalogue(kind)
        if kind == "item":
            cls = cat.classes.get(item_class)
            return list(cls.mods) if cls else []
        return list(cat.mods)

    @staticmethod
    def mod_id(kind: str, mod):
        return mod.key if kind == "item" else mod.id

    def mapping(self, kind: str, umods: list[UMod], item_class: str = "") -> dict:
        """uid -> the engine's mod (found by text and group)."""
        k = (kind, item_class)
        if k not in self._maps:
            by_key = {}
            for m in self.mods(kind, item_class):
                by_key.setdefault((mod_key(m.text), _group_of(kind, m)), []).append(m)
            self._maps[k] = {u.uid: by_key[(u.key, u.group)][0] for u in umods
                             if (u.key, u.group) in by_key}
        return self._maps[k]

    def has_value(self, kind: str, mod) -> bool:
        if kind == "item":
            return getattr(mod, "value_range", None) is not None
        fn = getattr(self.modules[kind], "has_value", None)
        return bool(fn and fn(mod))

    def remaining(self, mod) -> tuple:
        return tuple(getattr(mod, "remaining", ()) or ())

    def build(self, kind: str, fields: dict) -> str:
        mod = self.modules[kind]
        return mod.build(mod.Picks(**fields), self.catalogue(kind))

    def describe(self, kind: str, fields: dict) -> tuple[str, str]:
        mod = self.modules[kind]
        return mod.describe(mod.Picks(**fields), self.catalogue(kind))


def windhover_engine() -> Engine | None:
    """The new engine (windhover.regex_engine), or None while it doesn't exist."""
    try:
        modules = {k: importlib.import_module(f"windhover.regex_engine.{k}") for k in KINDS}
    except ImportError:
        return None
    return Engine("windhover", modules)


# ---- the search box, two ways --------------------------------------------------------------

def matches_by_line(query: str, text: str) -> bool:
    lines = text.replace("\r", "").split("\n")
    for negated, regex in search.split_terms(query):
        pattern = re.compile(regex, re.IGNORECASE)
        found = any(pattern.search(line) for line in lines)
        if found == negated:
            return False
    return True


# ---- picks in the harness's terms ----------------------------------------------------------

@dataclass
class Case:
    """One set of picks: fields as the spec names them, mods as universe ids."""
    kind: str
    fields: dict
    item_class: str = ""
    label: str = ""

    def describe(self) -> str:
        return self.label or json.dumps(self.fields, default=str)[:300]


def _effective(minimum: int, round10: bool) -> int:
    return minimum // 10 * 10 if round10 else minimum


@dataclass
class Item:
    attrs: dict
    insts: list
    text_adv: str = ""
    text_plain: str = ""


class Kind:
    """What one item kind looks like and what its picks mean."""
    name = ""
    max_prefix = {"Normal": 0, "Magic": 1, "Rare": 3}

    def __init__(self, umods, case: Case):
        self.umods = umods
        self.by_uid = {u.uid: u for u in umods}
        self.case = case
        self.f = case.fields

    # rendering -----------------------------------------------------------------------
    def head(self, attrs, insts) -> list[str]:
        raise NotImplementedError

    def tail(self, attrs) -> list[str]:
        return []

    def implicit(self, attrs, headers: bool) -> list[str]:
        return []

    def mod_lines(self, attrs, insts, form: str, headers: bool, unscalable: bool) -> list[str]:
        out = []
        for inst in insts:
            lines = inst.advanced if form == "advanced" else inst.plain
            if headers and form == "advanced":
                kind = {"prefix": "Prefix", "suffix": "Suffix"}.get(inst.mod.group)
                name = inst.mod.names[0] if inst.mod.names else ""
                out.append(f'{{ {kind} Modifier "{name}" (Tier: 1) }}' if kind
                           else "{ Implicit Modifier }")
            for line in lines:
                if unscalable and form == "advanced" and not TOKEN.search(line):
                    line += UNSCALABLE
                out.append(line)
        return out

    def render(self, item: Item, headers: bool, unscalable: bool) -> None:
        for form in ("advanced", "plain"):
            h = headers and form == "advanced"
            lines = self.head(item.attrs, item.insts) + [COMMON["separator"]]
            lines += self.implicit(item.attrs, h)
            lines += ["Item Level: 80", COMMON["separator"]]
            lines += self.mod_lines(item.attrs, item.insts, form, h,
                                    unscalable and form == "advanced")
            lines += self.tail(item.attrs)
            text = "\n".join(lines)
            if form == "advanced":
                item.text_adv = text
            else:
                item.text_plain = text

    # meaning --------------------------------------------------------------------------
    def fits(self, attrs, insts) -> bool:
        rarity = attrs.get("rarity", "Rare")
        cap = self.max_prefix.get(rarity, 3)
        pre = sum(1 for i in insts if i.mod.group == "prefix")
        suf = sum(1 for i in insts if i.mod.group == "suffix")
        uids = [i.mod.uid for i in insts]
        return pre <= cap and suf <= cap and len(set(uids)) == len(uids)

    def allowed(self, attrs) -> list[UMod]:
        return self.umods

    def oracle(self, item: Item, text: str) -> bool:
        raise NotImplementedError

    def mods_ok(self, lines: list[str], wanted_mode: str) -> bool | None:
        """True / False, or None when only some lines of a mod of several lines decide it:
        then either answer is right (spec section 3.1)."""
        keys = {line_key(line) for line in lines}
        loose = {loose_key(line) for line in lines}
        values = self.f.get("values", {})
        round10 = self.f.get("round10", False)

        def state(uid):
            u = self.by_uid[uid]
            if u.has(keys):
                if uid in values:
                    v = u.value(lines, keys)
                    return v is not None and v >= _effective(values[uid], round10)
                return True
            return None if u.partly(keys, loose) else False
        no_unwanted = not3(or3(state(u) for u in self.f.get("unwanted", [])))
        wanted = self.f.get("wanted", [])
        if not wanted:
            return no_unwanted
        if wanted_mode == "all":
            got = and3(state(u) for u in wanted)
        elif wanted_mode == "any":
            got = or3(state(u) for u in wanted)
        else:
            groups = {}
            for u in wanted:
                g = self.by_uid[u].group
                groups.setdefault(g if g in ("prefix", "suffix") else "other", []).append(u)
            got = and3(or3(state(u) for u in us) for us in groups.values())
        return and3([no_unwanted, got])

    # attributes -----------------------------------------------------------------------
    def base_attrs(self) -> dict:
        raise NotImplementedError

    def variants(self) -> list[dict]:
        return []

    def random_attrs(self, rng) -> dict:
        return self.base_attrs()


def or3(xs):
    xs = list(xs)
    return True if True in xs else (None if None in xs else False)


def and3(xs):
    xs = list(xs)
    return False if False in xs else (None if None in xs else True)


def not3(x):
    return None if x is None else not x


def _rarity_ok(f, rarity) -> bool:
    ticked = [r for r in ("normal", "magic", "rare") if f.get(r)]
    return not ticked or len(ticked) == 3 or rarity.lower() in ticked


def _first_rarity(f) -> str:
    for r in ("rare", "magic", "normal"):
        if f.get(r):
            return r.capitalize()
    return "Rare"


class Waystone(Kind):
    name = "waystone"
    W = FACTS["waystone"]

    def head(self, a, insts):
        base = self.W["base"].format(tier=a["tier"])
        lines = [COMMON["class_line"].format(item_class=self.W["item_class"]),
                 COMMON["rarity_line"].format(rarity=a["rarity"])]
        if a["rarity"] == "Magic":
            p = next((i.mod.names[0] for i in insts if i.mod.group == "prefix"), "")
            s = next((i.mod.names[0] for i in insts if i.mod.group == "suffix"), "")
            lines.append(" ".join(x for x in (p, base, s) if x))
        elif a["rarity"] == "Rare":
            lines += [a.get("name", COMMON["rare_names"][0]), base]
        else:
            lines.append(base)
        aug = COMMON["augmented"] if a.get("aug") else ""
        lines += [COMMON["separator"], self.W["revives_line"].format(revives=a["revives"]) + aug]
        for p in self.W["properties"]:
            v = a["props"].get(p["key"], 0)
            if v > 0:
                lines.append(self.W["property_line"].format(label=p["label"], value=v) + aug)
        return lines

    def tail(self, a):
        out = [COMMON["separator"], self.W["footer"]]
        if a["corrupted"]:
            out += [COMMON["separator"], COMMON["corrupted_line"]]
        return out

    def fits(self, a, insts):
        return super().fits(a, insts)

    def oracle(self, item, text):
        a, f = item.attrs, self.f
        if not _rarity_ok(f, a["rarity"]):
            return False
        if not f.get("tier_min", 1) <= a["tier"] <= f.get("tier_max", 16):
            return False
        if not f.get("revives_min", 0) <= a["revives"] <= f.get("revives_max", 6):
            return False
        c = f.get("corrupted", "any")
        if (c == "yes" and not a["corrupted"]) or (c == "no" and a["corrupted"]):
            return False
        for key, minimum in f.get("minimums", {}).items():
            if minimum <= 0:
                continue
            need = _effective(minimum, f.get("round10", False))
            v = a["props"].get(key, 0)
            if v <= 0 or v < need:
                return False
        lines = text.split("\n")
        return self.mods_ok(lines, f.get("wanted_mode", "any"))

    def base_attrs(self):
        f = self.f
        props = {k: max(m, 1) for k, m in f.get("minimums", {}).items() if m > 0}
        return dict(rarity=_first_rarity(f), tier=f.get("tier_max", 16),
                    revives=f.get("revives_min", 0), corrupted=f.get("corrupted") == "yes",
                    props=props, aug=True)

    def variants(self):
        base = self.base_attrs()
        out = [dict(base, rarity=r) for r in ("Normal", "Magic", "Rare")]
        out += [dict(base, tier=t) for t in range(1, 17)]
        out += [dict(base, revives=r) for r in range(0, 7)]
        out += [dict(base, corrupted=c) for c in (True, False)]
        out += [dict(base, aug=False)]
        for p in self.W["properties"]:
            k = p["key"]
            m = self.f.get("minimums", {}).get(k, 0)
            e = _effective(m, self.f.get("round10", False))
            for v in {0, 1, 5, 9, 10, 11, 19, 20, 99, 100, 105, 199, 200, 300,
                      m - 1, m, m + 1, e - 1, e, e + 1}:
                if 0 <= v <= self.W["property_max"]:
                    out.append(dict(base, props=dict(base["props"], **{k: v})))
        return out

    def random_attrs(self, rng):
        props = {p["key"]: rng.choice([0, 0, rng.randint(1, 150)]) for p in self.W["properties"]}
        return dict(rarity=rng.choice(["Normal", "Magic", "Rare", "Rare"]), tier=rng.randint(1, 16),
                    revives=rng.randint(0, 6), corrupted=rng.random() < 0.3, props=props,
                    aug=rng.random() < 0.5, name=rng.choice(COMMON["rare_names"]))


class Tablet(Kind):
    name = "tablet"
    T = FACTS["tablet"]
    max_prefix = {"Normal": 0, "Magic": 1, "Rare": 3, "Unique": 0}
    TYPES = {t["key"]: t for t in FACTS["tablet"]["types"]}

    def head(self, a, insts):
        t = self.TYPES[a["type"]]
        lines = [COMMON["class_line"].format(item_class=self.T["item_class"]),
                 COMMON["rarity_line"].format(rarity=a["rarity"])]
        if a["rarity"] == "Magic":
            p = TABLET_NAMES[0] if any(i.mod.group == "prefix" for i in insts) else ""
            s = TABLET_NAMES[1] if any(i.mod.group == "suffix" for i in insts) else ""
            lines.append(" ".join(x for x in (p, t["base"], s) if x))
        elif a["rarity"] in ("Rare", "Unique"):
            lines += [a.get("name", COMMON["rare_names"][1]), t["base"]]
        else:
            lines.append(t["base"])
        return lines

    def implicit(self, a, headers):
        t = self.TYPES[a["type"]]
        out = ["{ Implicit Modifier }"] if headers else []
        uses = (self.T["uses_line_one"] if a["uses"] == 1
                else self.T["uses_line"].format(uses=a["uses"]))
        return out + [t["implicit"], uses, COMMON["separator"]]

    def tail(self, a):
        return [COMMON["separator"], self.T["footer"]]

    def allowed(self, a):
        tag = self.TYPES[a["type"]]["tag"]
        return [u for u in self.umods if self.T["any_type_tag"] in u.tags or (tag and tag in u.tags)]

    def fits(self, a, insts):
        ok = {u.uid for u in self.allowed(a)}
        return super().fits(a, insts) and all(i.mod.uid in ok for i in insts)

    def oracle(self, item, text):
        a, f = item.attrs, self.f
        if not _rarity_ok(f, a["rarity"]):
            return False
        types = f.get("types", [])
        if types and len(set(types)) < len(self.TYPES) and a["type"] not in types:
            return False
        if a["uses"] < f.get("uses_min", 0):
            return False
        return self.mods_ok(text.split("\n"), f.get("match", "any"))

    def base_attrs(self):
        f = self.f
        types = f.get("types") or []
        wanted_tags = {t for u in f.get("wanted", []) for t in self.by_uid[u].tags}
        pick = next((k for k in types if self.TYPES[k]["tag"] in wanted_tags), None)
        pick = pick or (types[0] if types else next(
            (k for k, t in self.TYPES.items() if t["tag"] in wanted_tags), "breach"))
        return dict(rarity=_first_rarity(f), type=pick,
                    uses=max(f.get("uses_min", 0), self.T["uses_new"]))

    def variants(self):
        base = self.base_attrs()
        out = [dict(base, rarity=r) for r in ("Normal", "Magic", "Rare", "Unique")]
        out += [dict(base, type=k) for k in self.TYPES]
        lo, hi = self.T["uses"]
        out += [dict(base, uses=u) for u in range(lo, hi + 1)]
        return out

    def random_attrs(self, rng):
        lo, hi = self.T["uses"]
        return dict(rarity=rng.choice(["Normal", "Magic", "Rare", "Rare"]),
                    type=rng.choice(list(self.TYPES)), uses=rng.choice([10, 10, rng.randint(lo, hi)]),
                    name=rng.choice(COMMON["rare_names"]))


class Relic(Kind):
    name = "relic"
    R = FACTS["relic"]
    max_prefix = {"Normal": 0, "Magic": 1, "Rare": 1}

    def head(self, a, insts):
        p = RELIC_NAMES[0] if any(i.mod.group == "prefix" for i in insts) else ""
        s = RELIC_NAMES[1] if any(i.mod.group == "suffix" for i in insts) else ""
        rarity = "Magic" if insts else "Normal"
        return [COMMON["class_line"].format(item_class=self.R["item_class"]),
                COMMON["rarity_line"].format(rarity=rarity),
                " ".join(x for x in (p, a["base"], s) if x)]

    def tail(self, a):
        return [COMMON["separator"], self.R["footer"]]

    def oracle(self, item, text):
        mode = "groups" if self.f.get("match") == "both" else "any"
        return self.mods_ok(text.split("\n"), mode)

    def base_attrs(self):
        return dict(base=self.R["bases"][0], rarity="Magic")

    def variants(self):
        return [dict(base=b, rarity="Magic") for b in self.R["bases"]]

    def random_attrs(self, rng):
        return dict(base=rng.choice(self.R["bases"]), rarity="Magic")


class RareItem(Kind):
    name = "item"

    def __init__(self, umods, case, bases):
        super().__init__(umods, case)
        self.bases = bases or ["Item"]

    def head(self, a, insts):
        lines = [COMMON["class_line"].format(item_class=self.case.item_class),
                 COMMON["rarity_line"].format(rarity=a["rarity"])]
        if a["rarity"] == "Rare":
            lines += [a.get("name", COMMON["rare_names"][2]), a["base"]]
        elif a["rarity"] == "Magic":
            p = next((i.mod.names[0] for i in insts if i.mod.group == "prefix" and i.mod.names), "")
            s = next((i.mod.names[0] for i in insts if i.mod.group == "suffix" and i.mod.names), "")
            lines.append(" ".join(x for x in (p, a["base"], s) if x))
        else:
            lines.append(a["base"])
        return lines

    def tail(self, a):
        return [COMMON["separator"], COMMON["corrupted_line"]] if a.get("corrupted") else []

    def oracle(self, item, text):
        mode = {"prefix_suffix": "groups"}.get(self.f.get("rare_mode", "all"),
                                               self.f.get("rare_mode", "all"))
        return self.mods_ok(text.split("\n"), mode)

    def base_attrs(self):
        return dict(rarity="Rare", base=self.bases[0], corrupted=False)

    def variants(self):
        base = self.base_attrs()
        return [dict(base, rarity=r) for r in ("Normal", "Magic", "Rare")] + [
            dict(base, corrupted=True)] + [dict(base, base=b) for b in self.bases[:5]]

    def random_attrs(self, rng):
        return dict(rarity=rng.choice(["Rare", "Rare", "Magic"]), base=rng.choice(self.bases),
                    corrupted=rng.random() < 0.2, name=rng.choice(COMMON["rare_names"]))


# ---- magic items (names) ---------------------------------------------------------------------

def similar(a: str, b: str) -> bool:
    wa, wb = a.split(), b.split()
    return len(wa) == len(wb) and (len(wa) == 1 or wa[-1].lower() == wb[-1].lower())


class MagicItem:
    """Magic mode: the name line "[p ]base[ s]" decides (spec section 3.5)."""

    def __init__(self, umods, case, bases):
        self.case = case
        self.f = case.fields
        self.bases = bases
        self.names = {"prefix": {}, "suffix": {}}
        for u in umods:
            if u.group in self.names:
                for name, temp in zip(u.names, u.templates):
                    if name:
                        self.names[u.group].setdefault(name, temp)

    def text(self, p, base, s, form, headers) -> str:
        rarity = "Magic" if (p or s) else "Normal"
        lines = [COMMON["class_line"].format(item_class=self.case.item_class),
                 COMMON["rarity_line"].format(rarity=rarity),
                 " ".join(x for x in (p, base, s) if x), COMMON["separator"], "Item Level: 80",
                 COMMON["separator"]]
        for kind, name in (("Prefix", p), ("Suffix", s)):
            if not name:
                continue
            temp = self.names[kind.lower()][name]
            if headers and form == "advanced":
                lines.append(f'{{ {kind} Modifier "{name}" (Tier: 1) }}')
            lines += [render_line(t, [sl.values()[0] for sl in slots(t)], form == "advanced")
                      for t in temp]
        return "\n".join(lines)

    def oracle(self, p, base, s) -> bool:
        f = self.f
        wp = {n for c, n in f.get("magic_wanted", []) if c == "prefix"}
        ws = {n for c, n in f.get("magic_wanted", []) if c == "suffix"}
        bad = {n for _c, n in f.get("magic_unwanted", [])}
        if (p and p in bad) or (s and s in bad):
            return False
        chosen = f.get("base", "")
        fits = base == chosen or bool(f.get("match_similar") and similar(base, chosen))
        both, open_ = f.get("only_if_both"), f.get("match_open_affix")
        if not (wp or ws):
            if open_ and not both:
                return fits and (not p or not s)
            return True
        if not both and not open_:
            return (p in wp) or (s in ws)
        if both and not open_:
            return fits and (not wp or p in wp) and (not ws or s in ws)
        if open_ and not both:
            return (p in wp) or (s in ws) or (fits and (not p or not s))
        return fits and (not wp or not p or p in wp) and (not ws or not s or s in ws)

    def items(self, rng: random.Random, n_random: int):
        f = self.f
        chosen = f.get("base") or self.bases[0]
        P, S = sorted(self.names["prefix"]), sorted(self.names["suffix"])
        wp = [n for c, n in f.get("magic_wanted", []) if c == "prefix" and n in self.names["prefix"]]
        ws = [n for c, n in f.get("magic_wanted", []) if c == "suffix" and n in self.names["suffix"]]
        bad = [(c, n) for c, n in f.get("magic_unwanted", []) if n in self.names.get(c, {})]
        sim = [b for b in self.bases if similar(b, chosen) and b != chosen]
        other = [b for b in self.bases if not similar(b, chosen)]
        bases = [chosen] + sim[:3] + other[:3]
        out = set()
        for b in self.bases:
            out |= {(None, b, None), (wp[0] if wp else None, b, None),
                    (None, b, ws[0] if ws else None),
                    (wp[0] if wp else None, b, ws[0] if ws else None)}
            # every base also with other affixes: a piece of a wanted name must not be
            # found in another base's name next to them ("Strong-Willed Adherent …")
            p_any, s_any = rng.choice(P) if P else None, rng.choice(S) if S else None
            out |= {(p_any, b, None), (None, b, s_any), (p_any, b, s_any)}
        for p in P:
            for b in bases[:3]:
                out |= {(p, b, None), (p, b, ws[0] if ws else None)}
            out.add((p, chosen, rng.choice(S) if S else None))
        for s in S:
            for b in bases[:3]:
                out |= {(None, b, s), (wp[0] if wp else None, b, s)}
            out.add((rng.choice(P) if P else None, chosen, s))
        for c, n in bad:
            for b in bases[:2]:
                if c == "prefix":
                    out |= {(n, b, None), (n, b, ws[0] if ws else None)}
                else:
                    out |= {(None, b, n), (wp[0] if wp else None, b, n)}
        for _ in range(n_random):
            out.add((rng.choice([None] + P + wp * 5), rng.choice(bases + [rng.choice(self.bases)]),
                     rng.choice([None] + S + ws * 5)))
        return sorted(out, key=lambda t: (t[0] or "", t[1], t[2] or ""))


# ---- running a case ---------------------------------------------------------------------------

@dataclass
class Failure:
    case: str
    query: str
    expected: bool
    model: str
    text: str

    def __str__(self) -> str:
        return (f"{self.case}\n  query: {self.query}\n  expected "
                f"{'a match' if self.expected else 'no match'} ({self.model}) on:\n    "
                + self.text.replace("\n", "\n    "))


@dataclass
class Result:
    engine: str
    case: Case
    query: str
    checked: int = 0
    failures: list = field(default_factory=list)
    skipped: str = ""


def _engine_fields(engine: Engine, case: Case, umods, result: Result) -> dict | None:
    """The case's fields with universe ids turned into the engine's ids; values only for
    mods the engine offers a value for (the page shows no field otherwise)."""
    kind = case.kind
    f = dict(case.fields)
    if kind == "item" and f.get("rarity") == "magic":
        return f
    mapping = engine.mapping(kind, umods, case.item_class)
    missing = [u for u in f.get("wanted", []) + f.get("unwanted", []) if u not in mapping]
    if missing:
        result.skipped = f"{engine.name} has no mod for {missing[:3]}"
        return None
    to_id = lambda u: engine.mod_id(kind, mapping[u])  # noqa: E731
    out = dict(f)
    out["wanted"] = [to_id(u) for u in f.get("wanted", [])]
    out["unwanted"] = [to_id(u) for u in f.get("unwanted", [])]
    if "values" in f:
        out["values"] = {to_id(u): v for u, v in f["values"].items()
                         if engine.has_value(kind, mapping[u])}
        case.fields = dict(case.fields, values={u: v for u, v in f["values"].items()
                                                if engine.has_value(kind, mapping[u])})
    return out


def _tolerated(engine: Engine, case: Case, umods, text: str) -> bool:
    """A miss caused by a line the mod is known to share (its "remaining" lines)."""
    if not (case.fields.get("wanted") or case.fields.get("unwanted")):
        return False
    keys = {line_key(line) for line in text.split("\n")}
    mapping = engine.mapping(case.kind, umods, case.item_class)
    for uid in case.fields.get("wanted", []) + case.fields.get("unwanted", []):
        rem = engine.remaining(mapping[uid]) if uid in mapping else ()
        if not rem and engine.tolerate_remaining:
            rem = next((u.remaining for u in umods if u.uid == uid), ())
        if any(line_key(r) in keys for r in rem):
            return True
    return False


def run_case(engine: Engine, case: Case, seed: int = 0, n_random: int = 150,
             limit: int = 5) -> Result:
    case = Case(case.kind, dict(case.fields), case.item_class, case.label)
    rng = random.Random(f"{seed}|{case.kind}|{case.item_class}|{case.describe()}")
    umods_all = universe(case.kind)
    umods = umods_all[case.item_class] if case.kind == "item" else umods_all
    result = Result(engine.name, case, "")
    fields = _engine_fields(engine, case, umods, result)
    if fields is None:
        return result
    try:
        query = engine.build(case.kind, fields)
    except Exception as exc:  # noqa: BLE001  (an engine error is a failure, not a crash)
        result.failures.append(Failure(case.describe(), f"<{exc!r}>", True, "build", ""))
        return result
    result.query = query
    if case.kind == "item" and case.fields.get("rarity") == "magic":
        kind = MagicItem(umods, case, item_bases().get(case.item_class, []))
        for p, b, s in kind.items(rng, n_random):
            want = kind.oracle(p, b, s)
            for form, headers in (("advanced", True), ("plain", False)):
                text = kind.text(p, b, s, form, headers)
                _check(result, case, query, text, want, f"{form}", limit)
        return result
    kind = {"waystone": Waystone, "tablet": Tablet, "relic": Relic}.get(case.kind)
    kind = kind(umods, case) if kind else RareItem(umods, case,
                                                   item_bases().get(case.item_class, []))
    with_plain = not case.fields.get("values") and not any(
        v > 0 for v in case.fields.get("minimums", {}).values())
    for n, item in enumerate(_items(kind, rng, n_random)):
        kind.render(item, headers=n % 2 == 0, unscalable=n % 3 == 0)
        want = kind.oracle(item, item.text_adv)
        _check(result, case, query, item.text_adv, want, "advanced", limit, engine, umods)
        if with_plain:
            want_p = kind.oracle(item, item.text_plain)
            _check(result, case, query, item.text_plain, want_p, "plain", limit, engine, umods)
    return result


def _check(result, case, query, text, want, form, limit, engine=None, umods=None):
    if want is None:
        return
    result.checked += 1
    for model, fn in (("whole text", search.matches), ("line by line", matches_by_line)):
        got = fn(query, text)
        if got != want:
            if engine is not None and _tolerated(engine, case, umods, text):
                return
            if len(result.failures) < limit:
                result.failures.append(Failure(case.describe(), query, want,
                                               f"{form}, {model}", text))
            else:
                result.failures.append(None)
            return


def _items(kind: Kind, rng: random.Random, n_random: int):
    f = kind.f
    wanted = [kind.by_uid[u] for u in f.get("wanted", []) if u in kind.by_uid]
    unwanted = [kind.by_uid[u] for u in f.get("unwanted", []) if u in kind.by_uid]
    values = f.get("values", {})
    round10 = f.get("round10", False)

    def inst(u, value=None, end=None):
        if value is None and u.uid in values:
            value = max(_effective(values[u.uid], round10), u.value_range[0]) \
                if u.value_range else None
        return u.instance(rng, value, end) or u.instance(rng, None, end)

    base = kind.base_attrs()
    core = [i for i in (inst(u) for u in wanted) if i]
    sets = [core, []] + [[c] for c in core]
    out = []

    def add(attrs, insts):
        insts = [i for i in insts if i]
        if kind.fits(attrs, insts):
            out.append(Item(attrs, insts))
        elif insts and kind.fits(dict(attrs, rarity="Rare"), insts) and "rarity" in attrs:
            out.append(Item(dict(attrs, rarity="Rare"), insts))

    for attrs in [base] + kind.variants():
        add(attrs, core)
        add(attrs, [])
    for u in kind.allowed(base):
        for end in ("lo", "hi"):
            x = inst(u, end=end) if u.uid not in values else u.instance(rng, None, end)
            add(base, [x])
            add(base, core + [x])
            if core:
                add(base, core[:1] + [x])
    for u in wanted:
        add(base, [c for c in core if c.mod is not u])
        if u.uid in values and u.value_range:
            e = _effective(values[u.uid], round10)
            for v in (e - 1, e, e + 1, u.value_range[1]):
                if u.value_range[0] <= v <= u.value_range[1]:
                    add(base, [c for c in core if c.mod is not u] + [u.instance(rng, v)])
    for u in unwanted:
        add(base, core + [inst(u)])
    for _ in range(n_random):
        attrs = kind.random_attrs(rng)
        pool = kind.allowed(attrs)
        picked = wanted + unwanted
        insts = []
        for _ in range(rng.randint(0, 5)):
            if picked and rng.random() < 0.4:
                u = rng.choice(picked)
            elif pool:
                u = rng.choice(pool)
            else:
                continue
            if u.uid in values and u.value_range and rng.random() < 0.5:
                lo, hi = u.value_range
                insts.append(u.instance(rng, rng.randint(lo, hi)))
            else:
                insts.append(inst(u))
        seen, uniq = set(), []
        for i in insts:
            if i and i.mod.uid not in seen:
                seen.add(i.mod.uid)
                uniq.append(i)
        add(attrs, uniq)
    return out


# ---- beyond the kind: every other text a search box meets -------------------------------------

@lru_cache(maxsize=1)
def corpus():
    """The lines a stash search can meet besides the kind's own items (spec section 2): the
    trade site's stat texts and names (snapshot, plus the user's trade data when present),
    the item copies in tests/fixtures/, and every line RePoE lists for the four kinds."""
    from windhover.regex_builder import collisions as C
    from windhover.regex_builder import generator as G
    root = DATA_DIR.parent
    snap = json.loads((root / "tests" / "fixtures" / "regex" / "trade_texts.json")
                      .read_text(encoding="utf-8"))
    stats, names = list(snap["stats"]), list(snap["names"])
    trade = root / "userdata" / "trade_data"
    if (trade / "stats.json").exists() and (trade / "items.json").exists():
        stats += C.stat_texts(json.loads((trade / "stats.json").read_text(encoding="utf-8")))
        names += C.item_names(json.loads((trade / "items.json").read_text(encoding="utf-8")))
    samples = sorted((root / "tests" / "fixtures" / "items").rglob("*.txt"))
    out = C.build_corpus(stat_text_list=stats, names=names, sample_files=samples)
    lines = _load("lines.json")
    G.add_lines(out, lines["lines"], lines["names"], C.load_check_rules())
    return out


def own_keys(u: UMod) -> set[str]:
    from windhover.regex_builder import collisions as C
    return {C.key(form) for t in u.templates for line in t for form in C.render(line)}


def outside_hits(engine: Engine, kind: str, item_class: str = "", sample: int = 0) -> list:
    """Each mod wanted on its own: the lines outside its own that its search text finds
    (besides its known "remaining" lines). [(mod key, query, [lines])]."""
    umods = universe(kind)
    umods = umods[item_class] if kind == "item" else umods
    if sample and len(umods) > sample:
        umods = random.Random(f"outside|{kind}|{item_class}").sample(umods, sample)
    mapping = engine.mapping(kind, umods, item_class)
    found = []
    for u in umods:
        if u.uid not in mapping:
            continue
        fields = {"wanted": [engine.mod_id(kind, mapping[u.uid])]}
        if kind == "item":
            fields.update(item_class=item_class, rarity="rare", rare_mode="any")
        query = engine.build(kind, fields)
        allowed = {line_key(r) for r in engine.remaining(mapping[u.uid])}
        if engine.tolerate_remaining:
            allowed |= {line_key(r) for r in u.remaining}
        keys = own_keys(u)
        loose = {loose_key(k) for k in keys}       # spec 3.1: singular/plural either way
        hits = []
        for negated, term in search.split_terms(query):
            if not negated:
                hits += [line for line, _src in corpus().hits(term, keys)
                         if line_key(line) not in allowed and loose_key(line) not in loose]
        if hits:
            found.append((u.key, query, sorted(set(hits))[:3]))
    return found


# ---- picks: hand-written and generated --------------------------------------------------------

def _mods_with_value(umods):
    return [u for u in umods if u.value_range and u.value_range[0] < u.value_range[1]]


def hand_cases(kind: str) -> list[Case]:
    """Every option of the builder at least once (spec section 3)."""
    U = universe(kind)
    if kind == "waystone":
        m = U
        val = [p["key"] for p in FACTS["waystone"]["properties"]]
        cases = [Case(kind, {}, label="nothing picked")]
        for r in ("normal", "magic", "rare"):
            cases.append(Case(kind, {r: True}, label=f"only {r}"))
        cases += [Case(kind, {"normal": True, "rare": True}, label="normal or rare"),
                  Case(kind, {"normal": True, "magic": True, "rare": True}, label="all rarities")]
        for lo, hi in ((15, 16), (1, 1), (16, 16), (5, 10), (1, 15), (2, 16), (9, 12)):
            cases.append(Case(kind, {"tier_min": lo, "tier_max": hi}, label=f"tier {lo}-{hi}"))
        for lo, hi in ((0, 0), (0, 3), (6, 6), (2, 5), (1, 6)):
            cases.append(Case(kind, {"revives_min": lo, "revives_max": hi},
                              label=f"revives {lo}-{hi}"))
        cases += [Case(kind, {"corrupted": "yes"}, label="corrupted"),
                  Case(kind, {"corrupted": "no"}, label="not corrupted")]
        for k, v, r in ((val[0], 1, False), (val[1], 10, False), (val[2], 25, True),
                        (val[3], 5, True), (val[4], 100, False), (val[4], 105, False),
                        (val[0], 37, False), (val[1], 99, True), (val[2], 150, False)):
            cases.append(Case(kind, {"minimums": {k: v}, "round10": r},
                              label=f"{k} >= {v}{' (round)' if r else ''}"))
        cases.append(Case(kind, {"minimums": {val[0]: 30, val[1]: 20}}, label="two minimums"))
        cases += [Case(kind, {"wanted": [m[0].uid]}, label="one wanted"),
                  Case(kind, {"wanted": [u.uid for u in m[:3]]}, label="any of 3"),
                  Case(kind, {"wanted": [u.uid for u in m[3:6]], "wanted_mode": "all"},
                       label="all of 3"),
                  Case(kind, {"unwanted": [m[6].uid]}, label="one excluded"),
                  Case(kind, {"unwanted": [u.uid for u in m]}, label="every mod excluded"),
                  Case(kind, {"wanted": [m[7].uid], "unwanted": [u.uid for u in m[8:14]],
                              "rare": True, "tier_min": 15, "tier_max": 16, "corrupted": "no",
                              "minimums": {val[1]: 20}}, label="mixed")]
        shocked = [u for u in m if u.remaining]
        for u in shocked:
            cases += [Case(kind, {"wanted": [u.uid]}, label="shared-words mod wanted"),
                      Case(kind, {"unwanted": [u.uid]}, label="shared-words mod excluded")]
        return cases
    if kind == "tablet":
        types = [t["key"] for t in FACTS["tablet"]["types"]]
        vm = _mods_with_value(U)
        cases = [Case(kind, {}, label="nothing picked"),
                 Case(kind, {"rare": True}, label="rare"),
                 Case(kind, {"magic": True, "normal": True}, label="magic or normal")]
        for t in types:
            cases.append(Case(kind, {"types": [t]}, label=f"type {t}"))
        cases += [Case(kind, {"types": types[:3]}, label="three types"),
                  Case(kind, {"types": types}, label="all types")]
        for n in (1, 2, 9, 10, 11, 18):
            cases.append(Case(kind, {"uses_min": n}, label=f"uses >= {n}"))
        cases += [Case(kind, {"wanted": [U[0].uid]}, label="one wanted"),
                  Case(kind, {"wanted": [u.uid for u in U[1:4]]}, label="any of 3"),
                  Case(kind, {"wanted": [u.uid for u in U[4:6]], "match": "all"}, label="all of 2"),
                  Case(kind, {"unwanted": [u.uid for u in U[6:12]]}, label="six excluded")]
        for u in vm[:6]:
            lo, hi = u.value_range
            for v, r in ((lo, False), ((lo + hi) // 2, False), (hi, False), ((lo + hi) // 2, True)):
                cases.append(Case(kind, {"wanted": [u.uid], "values": {u.uid: v}, "round10": r},
                                  label=f"{u.key} >= {v}{' (round)' if r else ''}"))
        if len(vm) >= 2:
            a, b = vm[0], vm[1]
            cases.append(Case(kind, {"wanted": [a.uid, b.uid], "match": "all",
                                     "values": {a.uid: a.value_range[1], b.uid: b.value_range[0] + 1}},
                              label="all of 2 with minimums"))
        return cases
    if kind == "relic":
        pre = [u for u in U if u.group == "prefix"]
        suf = [u for u in U if u.group == "suffix"]
        vm = _mods_with_value(U)
        cases = [Case(kind, {}, label="nothing picked"),
                 Case(kind, {"wanted": [pre[0].uid]}, label="one prefix"),
                 Case(kind, {"wanted": [pre[0].uid, suf[0].uid]}, label="any of a prefix and a suffix"),
                 Case(kind, {"wanted": [pre[0].uid, pre[1].uid, suf[0].uid, suf[1].uid],
                             "match": "both"}, label="prefix + suffix"),
                 Case(kind, {"wanted": [pre[2].uid, pre[3].uid], "match": "both"},
                      label="prefix + suffix, prefixes only"),
                 Case(kind, {"wanted": [suf[2].uid], "match": "both"},
                      label="prefix + suffix, one suffix only"),
                 Case(kind, {"unwanted": [u.uid for u in suf[:5]]}, label="five excluded")]
        for u in vm[:6]:
            lo, hi = u.value_range
            cases.append(Case(kind, {"wanted": [u.uid], "values": {u.uid: (lo + hi + 1) // 2}},
                              label=f"{u.key} >= mid"))
        return cases
    return item_hand_cases()


def item_hand_cases(classes=("Rings", "Body Armours", "Bows", "Amulets", "Foci")) -> list[Case]:
    U = universe("item")
    B = item_bases()
    cases = []
    for c in classes:
        if c not in U:
            continue
        mods = U[c]
        pre = [u for u in mods if u.group == "prefix"]
        suf = [u for u in mods if u.group == "suffix"]
        oth = [u for u in mods if u.group not in ("prefix", "suffix")]
        vm = _mods_with_value(pre + suf)
        def R(label, **f):
            return Case("item", dict(rarity="rare", item_class=c, **f), c, label)
        cases += [R(label=f"{c}: nothing picked"),
                  R(wanted=[pre[0].uid, suf[0].uid, pre[1].uid], rare_mode="all",
                    label=f"{c}: all of 3"),
                  R(wanted=[pre[0].uid, suf[0].uid, pre[1].uid], rare_mode="any",
                    label=f"{c}: any of 3"),
                  R(wanted=[pre[0].uid, pre[1].uid, suf[0].uid, suf[1].uid],
                    rare_mode="prefix_suffix", label=f"{c}: prefix + suffix"),
                  R(wanted=[pre[2].uid, pre[3].uid], rare_mode="prefix_suffix",
                    label=f"{c}: prefix + suffix, prefixes only"),
                  R(unwanted=[u.uid for u in suf[:4]], label=f"{c}: four excluded"),
                  R(wanted=[pre[0].uid], unwanted=[suf[1].uid], label=f"{c}: one in, one out")]
        if oth:
            cases.append(R(wanted=[pre[0].uid, oth[0].uid], rare_mode="prefix_suffix",
                           label=f"{c}: prefix + other"))
        for u in vm[:3]:
            lo, hi = u.value_range
            cases.append(R(wanted=[u.uid], values={u.uid: (lo + hi + 1) // 2},
                           label=f"{c}: {u.key} >= mid"))
        names = {"prefix": sorted({n for u in pre for n in u.names if n}),
                 "suffix": sorted({n for u in suf for n in u.names if n})}
        bases = B.get(c, [])
        if not bases or not names["prefix"] or not names["suffix"]:
            continue
        base = bases[len(bases) // 2]
        def M(label, **f):
            return Case("item", dict(rarity="magic", item_class=c, base=base, **f), c, label)
        p, s = names["prefix"], names["suffix"]
        wanted2 = [("prefix", p[0]), ("prefix", p[1]), ("suffix", s[0])]
        for both in (False, True):
            for open_ in (False, True):
                for sim in (False, True):
                    tag = f"both={both} open={open_} similar={sim}"
                    cases.append(M(magic_wanted=wanted2, only_if_both=both, match_open_affix=open_,
                                   match_similar=sim, label=f"{c}: magic {tag}"))
                    cases.append(M(magic_wanted=[("suffix", s[1])], only_if_both=both,
                                   match_open_affix=open_, match_similar=sim,
                                   label=f"{c}: magic suffix only, {tag}"))
        cases += [M(magic_unwanted=[("prefix", p[2]), ("suffix", s[2])], label=f"{c}: magic excluded"),
                  M(label=f"{c}: magic nothing picked"),
                  M(match_open_affix=True, label=f"{c}: magic open affix, nothing wanted")]
    return cases


def generated_cases(kind: str, count: int, seed: int = 1) -> list[Case]:
    """Random picks (deterministic for a seed)."""
    rng = random.Random(f"cases|{kind}|{seed}")
    out = []
    if kind == "item":
        U, B = universe("item"), item_bases()
        classes = sorted(c for c in U if U[c] and B.get(c) and c not in removed_classes())
        for n in range(count):
            c = rng.choice(classes)
            mods = U[c]
            if rng.random() < 0.6:
                w = rng.sample(mods, min(len(mods), rng.randint(0, 4)))
                rest = [u for u in mods if u not in w]
                uw = rng.sample(rest, min(len(rest), rng.randint(0, 2)))
                values = {u.uid: rng.randint(*u.value_range) for u in w
                          if u.value_range and u.value_range[0] < u.value_range[1]
                          and rng.random() < 0.4}
                out.append(Case("item", dict(rarity="rare", item_class=c, wanted=[u.uid for u in w],
                                             unwanted=[u.uid for u in uw], values=values,
                                             rare_mode=rng.choice(["all", "any", "prefix_suffix"])),
                                c, f"gen {n}: rare {c}"))
            else:
                names = [(u.group, nm) for u in mods if u.group in ("prefix", "suffix")
                         for nm in u.names if nm]
                names = sorted(set(names))
                if not names or not B.get(c):
                    continue
                w = rng.sample(names, min(len(names), rng.randint(0, 3)))
                uw = rng.sample([x for x in names if x not in w], min(len(names) - len(w),
                                                                       rng.randint(0, 2)))
                out.append(Case("item", dict(rarity="magic", item_class=c, base=rng.choice(B[c]),
                                             magic_wanted=w, magic_unwanted=uw,
                                             only_if_both=rng.random() < 0.5,
                                             match_open_affix=rng.random() < 0.5,
                                             match_similar=rng.random() < 0.4),
                                c, f"gen {n}: magic {c}"))
        return out
    U = universe(kind)
    for n in range(count):
        w = rng.sample(U, rng.randint(0, 4))
        rest = [u for u in U if u not in w]
        uw = rng.sample(rest, rng.randint(0, 3))
        f = {"wanted": [u.uid for u in w], "unwanted": [u.uid for u in uw]}
        if kind in ("tablet", "relic"):
            f["values"] = {u.uid: rng.randint(*u.value_range) for u in w
                           if u.value_range and u.value_range[0] < u.value_range[1]
                           and rng.random() < 0.4}
        if kind in ("waystone", "tablet"):
            for r in ("normal", "magic", "rare"):
                f[r] = rng.random() < 0.3
            f["round10"] = rng.random() < 0.3
        if kind == "waystone":
            if rng.random() < 0.5:
                lo = rng.randint(1, 16)
                f["tier_min"], f["tier_max"] = lo, rng.randint(lo, 16)
            if rng.random() < 0.4:
                lo = rng.randint(0, 6)
                f["revives_min"], f["revives_max"] = lo, rng.randint(lo, 6)
            f["corrupted"] = rng.choice(["any", "any", "yes", "no"])
            f["wanted_mode"] = rng.choice(["any", "all"])
            props = [p["key"] for p in FACTS["waystone"]["properties"]]
            f["minimums"] = {k: rng.randint(1, 150) for k in rng.sample(props, rng.randint(0, 2))}
        if kind == "tablet":
            types = [t["key"] for t in FACTS["tablet"]["types"]]
            f["types"] = rng.sample(types, rng.choice([0, 0, 1, 2, 3]))
            f["uses_min"] = rng.choice([0, 0, rng.randint(1, 18)])
            f["match"] = rng.choice(["any", "all"])
        if kind == "relic":
            f["match"] = rng.choice(["any", "both"])
        out.append(Case(kind, f, label=f"gen {n}: {kind}"))
    return out
