"""The PoB comparison's game-dependent rules from data/pob.json: how a copied item is cleaned
for PoB's parser and which slots an item class goes in. Pure Python, no Qt, no PoB."""
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..config.paths import DATA_DIR
from ..items.parser import (ItemParseError, drop_invisible, parse_item, plain_ranges, plain_spaces,
                            without_ranges)

DATA = DATA_DIR / "pob.json"
SEPARATOR = "--------"
JEWEL_SOCKETS = "Jewel*"


@dataclass(frozen=True)
class PobRules:
    drop_lines: tuple[re.Pattern, ...]
    help_text: tuple[re.Pattern, ...]
    description_only_classes: frozenset[str]
    not_mods: frozenset[str]
    slots: dict[str, tuple[str, ...]]
    two_handed: frozenset[str]
    not_wearable: frozenset[str]
    worker: dict = field(default_factory=dict)
    patches: tuple[tuple[str, str], ...] = ()
    continued_line: re.Pattern = re.compile("^[a-z]")


@lru_cache(maxsize=1)
def load_rules(path: Path = DATA) -> PobRules:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    text = raw["item_text"]
    slots = {k: tuple(v) for k, v in raw["slots"].items() if not k.startswith("_")}
    patches = tuple((p["version"], p["start"]) for p in raw["game_versions"]["patches"])
    return PobRules(
        drop_lines=tuple(re.compile(p) for p in text["drop_lines"]),
        help_text=tuple(re.compile(p) for p in text["help_text"]),
        description_only_classes=frozenset(text["description_only_classes"]),
        not_mods=frozenset(text["not_mods"]),
        slots=slots,
        two_handed=frozenset(raw["two_handed"]),
        not_wearable=frozenset(raw["not_wearable"]),
        worker=dict(raw["worker"]),
        patches=patches,
        continued_line=re.compile(text["continued_line"]),
    )


def item_class_of(text: str) -> str | None:
    for line in drop_invisible(text).replace("\r", "").split("\n")[:3]:
        if line.startswith("Item Class: "):
            return line[len("Item Class: "):].strip()
    return None


def _flavour_of(text: str) -> list[str]:
    if "Rarity: Unique" not in text:
        return []
    try:
        return list(parse_item(text).flavour)
    except ItemParseError:
        return []


def to_pob_text(text: str, rules: PobRules | None = None) -> str:
    """The copied item text as PoB's item parser (Item:ParseRaw) expects it.

    PoB reads the game's advanced copy itself: the `{ Prefix Modifier "…" (Tier: 1) — … }`
    headers, roll ranges ("45(40-50)"), "(rune)"/"(implicit)" markers and the flags. This
    only removes what PoB would wrongly read as a modifier or as the item's name: the
    "You cannot use this item" warning, help sentences, a unique's flavour text (1.0.15.55:
    PoB took a line with a colon in it for a modifier), on flasks and charms the lines
    describing what they do, and the roll range on a mod's continued line (1.0.16.44: PoB read
    "to 18(10-15)% of …" as 1813%), and rewrites a range with a plus sign inside, "(-40-+40)",
    as PoB knows it, "(-40-40)" (1.0.17: it dropped the whole line). The header dashes are left as the game writes them (" — "):
    PoB then reads the affix name but no tags, so it applies no catalyst bonus on top of a
    value that already has it (checked in tests: PoB's values equal the copy's)."""
    rules = rules or load_rules()
    # 1.0.15.34: without the game's icon characters, which PoB wouldn't match
    lines = [plain_spaces(line) for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    sections: list[list[str]] = [[]]
    for line in lines:
        if line.strip() == SEPARATOR:
            sections.append([])
        elif line.strip():
            sections[-1].append(line.strip())
    item_class = item_class_of(text)
    flavour = _flavour_of(text)
    cleaned: list[list[str]] = []
    for section in sections:
        if flavour and section == flavour:
            continue
        kept = [l for l in section if not any(p.search(l) for p in rules.drop_lines)]
        kept = [plain_ranges(l) for l in kept]
        kept[1:] = [without_ranges(l) if rules.continued_line.search(l) else l
                    for l in kept[1:]]
        if kept and all(any(p.search(l) for p in rules.help_text) for l in kept):
            continue
        if kept:
            cleaned.append(kept)
    # A header left with only "Item Class:" / "Rarity:" (the warning stood there) takes the
    # name lines that followed it, as in a normal copy
    if len(cleaned) > 1 and all(l.startswith(("Item Class:", "Rarity:")) for l in cleaned[0]):
        cleaned[0:2] = [cleaned[0] + cleaned[1]]
    if item_class in rules.description_only_classes and len(cleaned) > 1:
        props = [l for l in cleaned[1] if ": " in l]
        if props:
            cleaned[1] = props
        else:
            del cleaned[1]
    return f"\n{SEPARATOR}\n".join("\n".join(s) for s in cleaned) + "\n"


def wearable(item_class: str | None, rules: PobRules | None = None) -> bool:
    """False for things no character can wear (currency, waystones, tablets, gems, …): the
    build comparison window says so instead of comparing. An unknown class counts as
    wearable: PoB decides from the base."""
    rules = rules or load_rules()
    if not item_class:
        return False
    return item_class not in rules.not_wearable


def slots_for(item_class: str | None, rules: PobRules | None = None) -> tuple[str, ...] | None:
    """The PoB slots to try for an item class; None = let PoB try every slot."""
    rules = rules or load_rules()
    if not item_class:
        return None
    return rules.slots.get(item_class)


def is_two_handed(item_class: str | None, rules: PobRules | None = None) -> bool:
    rules = rules or load_rules()
    return item_class in rules.two_handed
