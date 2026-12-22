"""Does a trade listing, written as item text (items/from_listing.py), arrive in Path of
Building as the listing shows it? Used by tools/listing_pob_check.py and the real-PoB tests.

For one listing: the text goes through `to_pob_text` and PoB's own parser (the worker's
`parse_item`); then every line of the listing (enchants, runes, implicits, the item's own
mods) must be one of PoB's lines of the same kind with the same numbers, and the quality,
item level, augment sockets and the corrupted, twice corrupted and mirrored flags must be
what the listing says. PoB lines it reads but doesn't calculate are listed separately (not
a conversion error: PoB doesn't support them). No Qt, no network.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from ..items.from_listing import _lines, granted_skills, listing_text
from .rules import to_pob_text

NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
KINDS = (("enchantMods", "enchant"), ("runeMods", "rune"), ("implicitMods", "implicit"),
         ("explicitMods", "explicit"))


def _template(text: str) -> str:
    return NUMBER.sub("#", text.replace("+", "")).strip()


def _numbers(text: str) -> list[float]:
    return [float(x) for x in NUMBER.findall(text.replace("+", ""))]


@dataclass
class ListingCheck:
    name: str
    lines: int = 0
    """Listing lines checked."""
    problems: list[str] = field(default_factory=list)
    not_counted: list[str] = field(default_factory=list)
    """Lines PoB reads but doesn't calculate."""
    known: bool = True


def check_listing(worker, item: Mapping, name: str = "") -> ListingCheck:
    """worker: anything with request(kind, params) answering like pob/client.PobWorker."""
    text = listing_text(item)
    raw = worker.request("parse_item", {"raw": to_pob_text(text)})
    result = ListingCheck(name or str(item.get("name") or item.get("typeLine") or ""))
    if not raw.get("known"):
        result.known = False
        result.problems.append("PoB doesn't know the base type "
                               f"{item.get('baseType') or item.get('typeLine')}")
        return result
    pob = [(line.get("kind"), _template(line.get("text") or ""),
            _numbers(line.get("text") or "")) for line in raw.get("lines") or ()]
    used = [False] * len(pob)
    wanted = [(kind, line) for key, kind in KINDS for mod in item.get(key) or ()
              for line in _lines(mod)]
    # the skills the item grants (1.0.12.4): PoB files them as implicits, or, as in a game
    # copy with an implicit of its own, with the item's mods; it calculates them alike
    wanted += [("granted", line) for line in granted_skills(item)]
    kinds = {"granted": ("implicit", "explicit")}
    for kind, line in wanted:
        result.lines += 1
        want_t, want_v = _template(line), _numbers(line)
        hit = next((i for i, (k, t, v) in enumerate(pob) if not used[i] and k in kinds.get(kind, (kind,))
                    and t == want_t and len(v) == len(want_v)
                    and all(abs(a - b) < 0.01 for a, b in zip(v, want_v))), None)
        if hit is None:   # PoB may join a multi-line mod into one line
            hit = next((i for i, (k, t, v) in enumerate(pob) if not used[i]
                        and k in kinds.get(kind, (kind,)) and want_t in t), None)
        if hit is None:
            near = [t for k, t, _ in pob if t == want_t]
            result.problems.append(f"'{line}' ({kind}): " + (
                f"PoB has it as another kind or value" if near else "not read by PoB"))
        else:
            used[hit] = True
    quality = next((v[0] for v in _property_values(item, "Quality")), None)
    if quality is not None and abs(float(raw.get("quality") or 0) - quality) > 0.01:
        result.problems.append(f"quality {quality:g} %, PoB {raw.get('quality')}")
    if isinstance(item.get("ilvl"), int) and item["ilvl"] != raw.get("itemLevel"):
        result.problems.append(f"item level {item['ilvl']}, PoB {raw.get('itemLevel')}")
    sockets = len([s for s in item.get("sockets") or () if isinstance(s, Mapping)])
    if sockets != (raw.get("sockets") or 0):
        result.problems.append(f"{sockets} sockets, PoB {raw.get('sockets')}")
    for flag, key in (("corrupted", "corrupted"), ("doubleCorrupted", "doubleCorrupted"),
                      ("mirrored", "mirrored")):
        want = bool(item.get(flag)) or (flag == "corrupted" and bool(item.get("doubleCorrupted")))
        if want != bool(raw.get(key)):
            result.problems.append(f"{flag}: listing {want}, PoB {bool(raw.get(key))}")
    result.not_counted = list(raw.get("unsupported") or ())
    return result


def _property_values(item: Mapping, name: str):
    from ..items.from_listing import clean
    for prop in item.get("properties") or ():
        if isinstance(prop, Mapping) and clean(prop.get("name") or "") == name:
            for value in prop.get("values") or ():
                numbers = _numbers(str(value[0])) if value else []
                if numbers:
                    yield numbers
