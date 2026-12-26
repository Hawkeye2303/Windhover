"""Listings that reach a search's numbers only with their own runes (1.0.15.36;
docs/price-checker.md "Listings with a rune"). Pure, no Qt, no network.

The trade site filters by the numbers shown on an item, runes included (docs/research/
trade-api.md section 16), and has no filter that leaves them out. With the Runes switch off the
window searches from the item's numbers without runes, so a weak item with a strong rune passes
too, and is cheaper. Its numbers are worked out here without its runes, with the calculation
used for the item itself (items/without_runes.py, price_view.site_totals): one that passes only
with them is left out of the estimate and dimmed in the list.

Never a guess: when a number can't be worked out for certain, or ours doesn't explain why the
site found the listing, it is a normal listing.
"""
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass

from ..items.from_listing import listing_text
from ..items.parser import parse_item
from ..items.without_runes import without_runes
from .price_view import (TOTAL_SECTIONS, PriceView, _fmt, _num, defence_numbers,
                         round_half_up, rune_unknown_keys, site_totals, weapon_dps)

NEAR = {"def": 1.0, "dps": 0.011}
"""How far our number may be from the site's own figure: a defence is worked out from the
item's rounded number, DPS isn't."""


@dataclass(frozen=True)
class Limit:
    """One ticked Defences, Damage or pseudo row, as the search used it."""
    key: str
    name: str
    min: float | None
    max: float | None

    def passes(self, low: float, high: float) -> bool:
        """A number between `low` and `high` can be within the limits."""
        return ((self.min is None or high >= self.min)
                and (self.max is None or low <= self.max))


@dataclass(frozen=True)
class _Number:
    low: float
    high: float
    text: str


def limits(view: PriceView | None) -> tuple[Limit, ...]:
    """The limits a listing must reach without its runes too: the ticked rows the Runes switch
    is about, while it is shown and off; else none, and every listing counts as before."""
    if view is None or view.runes or not view.runes_matter:
        return ()
    return tuple(Limit(r.key, _name(r), r.min, r.max) for r in view.rows
                 if r.section in TOTAL_SECTIONS and r.enabled
                 and (r.min is not None or r.max is not None))


def _name(row) -> str:
    if row.section == "Pseudo":   # '+232 total maximum Life' -> 'total maximum Life'
        return re.sub(r"^[+-]?[\d.,]+%?\s+(to\s+)?", "", row.text)
    return row.text.partition(":")[0]


def only_with_runes(raw: Mapping | None, wanted: tuple[Limit, ...], stats) -> str:
    """'' for a normal listing; for one that is within the limits only with its runes, what it
    has without them, one line per number ('Armour: 214 without runes, 274 with them (min
    229)'). `raw`: Listing.item."""
    if not wanted or stats is None or not raw or not raw.get("runeMods"):
        return ""
    try:
        numbers = _numbers(raw, wanted, stats)
    except Exception:   # an odd listing (hidden mods, a format we don't know): a normal one
        return ""
    said = []
    for limit in wanted:
        pair = numbers.get(limit.key)
        if pair is None:
            continue
        own, free = pair
        if own == free or not limit.passes(own.low, own.high) or limit.passes(free.low, free.high):
            continue
        bound = (f"min {_fmt(limit.min)}" if limit.min is not None and free.high < limit.min
                 else f"max {_fmt(limit.max)}")
        said.append(f"{limit.name}: {free.text} without runes, {own.text} with them ({bound})")
    return "\n".join(said)


def _numbers(raw: Mapping, wanted, stats) -> dict[str, tuple[_Number, _Number]]:
    """Row key -> (the number with runes, the number without), only the certain ones."""
    item = parse_item(listing_text(raw))
    kinds = {limit.key.partition(":")[0] for limit in wanted}
    out: dict[str, tuple[_Number, _Number]] = {}
    if kinds & {"def", "dps"}:
        out |= _item_numbers(raw, item, stats.rules)
    if "pseudo" in kinds:
        with_runes, own, certain = site_totals(item, stats)
        if certain:
            out |= {f"pseudo:{i}": (_exact(value), _exact(own[i]))
                    for i, value in with_runes.items()}
    return out


def _exact(value: float) -> _Number:
    return _Number(value, value, _fmt(value))


def _item_numbers(raw: Mapping, item, rules) -> dict[str, tuple[_Number, _Number]]:
    result = without_runes(item, rules.weapon_damage)
    unknown = rune_unknown_keys(result, rules)
    site = raw.get("extended") if isinstance(raw.get("extended"), Mapping) else {}
    shown, free = ({**{f"def:{k}": v for k, v in defence_numbers(it, rules).items()},
                    **{f"dps:{k}": v for k, v in (weapon_dps(it, rules) or {}).items()}}
                   for it in (item, result.item))
    out = {}
    for key, pair in shown.items():
        if key in unknown:
            continue
        kind, _, name = key.partition(":")
        at = _as_compared(pair, site.get(name), NEAR[kind])
        if at is None:
            continue
        mark = (f" at Q{rules.max_quality}" if at and _text(kind, pair[0]) != _text(kind, pair[1])
                else "")
        out[key] = tuple(_number(kind, p[at], mark) for p in (pair, free.get(key, (0, 0))))
    return out


def _as_compared(pair, site, near: float) -> int | None:
    """1: the site compares the number at the maximum quality, as it does for nearly every
    item; 0: as shown (a corrupted item without quality, by the site's own figure); None: ours
    isn't the site's, so it isn't certain."""
    if not isinstance(site, (int, float)) or isinstance(site, bool):
        return 1
    return next((i for i in (1, 0) if abs(pair[i] - site) <= near), None)


def _text(kind: str, value: float) -> str:
    return _fmt(_num(round_half_up(value, 0 if kind == "def" else 1)))


def _number(kind: str, value: float, mark: str) -> _Number:
    if kind == "def":   # from a rounded number: the exact one is on either side
        return _Number(math.floor(value + 1e-9), math.ceil(value - 1e-9), _text(kind, value) + (mark if value else ""))
    value = round_half_up(value, 2)
    return _Number(value, value, _text(kind, value) + (mark if value else ""))
