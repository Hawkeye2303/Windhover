"""Listings with the item's own enchant, told from those with another (1.0.16.45;
docs/price-checker.md "Enchants with a name the site can't search"). Pure, no Qt, no network.

A corrupted Headhunter's "When stealing Hinder Aura, instead gain a random Abyss Modifier for 20
seconds" can only be searched with any modifier in place of Hinder Aura. A listing shows its
whole line, so it is compared here: another one is dimmed and left out of the estimate, and
loot mode never takes its price.
"""
from collections.abc import Iterable, Mapping

from ..items.from_listing import _lines
from .price_view import PriceView


def _same(text: str) -> str:
    return " ".join(text.split()).casefold()


def own_enchants(view: PriceView | None) -> tuple[str, ...]:
    """The ticked lines the search could only ask for with any name in them."""
    return tuple(r.exact_line for r in view.rows if r.enabled and r.exact_line) if view else ()


def other_enchant(raw: Mapping | None, own: Iterable[str]) -> str:
    """'' for a listing with every one of `own` (or without data to compare); else the enchants
    it has. `raw`: Listing.item."""
    own = tuple(own)
    if not own or not raw:
        return ""
    has = [" ".join(_lines(mod)) for mod in raw.get("enchantMods") or ()]
    if {_same(line) for line in own} <= {_same(line) for line in has}:
        return ""
    return "\n".join(has) or "none"
