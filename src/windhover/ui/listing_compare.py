"""Search results compared with the user's build (v0.41.0, CLAUDE.md 4g "Listings").

The price window shows only plain values (ui/result_view.py `BuildCell`); this module turns a
PoB comparison (pob/view.py `CompareResult`) into one, and holds what "Compare all" needs:
which listings to go through. The comparisons themselves run in the app's PoB task queue
(ui/app.py), one listing after another, only after the click; nothing here sends anything,
reads the clipboard or starts a search.
"""
from collections.abc import Iterable

from ..items.from_listing import ListingTextError, item_class, listing_text
from ..pob.rules import load_rules, wearable
from ..pob.view import CompareResult, slot_heading
from .result_view import BuildCell

CANT_BE_WORN = "Can't be worn: Path of Building compares only equipment, jewels, flasks and charms."


def listing_item_text(item) -> tuple[str, str]:
    """(the listing as item text, '') or ('', why it can't be compared)."""
    try:
        text = listing_text(item)
    except ListingTextError as exc:
        return "", str(exc)
    if not wearable(item_class(item), load_rules()):
        return "", CANT_BE_WORN
    return text, ""


def comparable(listings: Iterable) -> list:
    """The listings Compare all goes through, in the order given (every one: those that can't
    be compared get their reason in their cell)."""
    return [l for l in listings if getattr(l, "item", None)]


def cell_of(result: CompareResult) -> BuildCell:
    """The best slot's change in DPS and EHP (%), or why there is none."""
    if result.status != "ok":
        return BuildCell(problem=result.message or "Can't be compared.")
    best = result.best
    if best is None:
        reason = (result.slots[0].unreliable or result.slots[0].dps_off
                  if result.slots else "")
        return BuildCell(problem=reason or "No slot of your build can hold it.")
    # None when the DPS skill has no DPS at all (shown as "—", sorted last)
    from ..pob.builds import set_numeral
    where = best.label if not best.weapon_set else (
        f"Weapon set {set_numeral(best.weapon_set)} · {best.hand}")
    return BuildCell(dps=best.dps.pct, ehp=best.pct_of("TotalEHP"),
                     slot=f"{where} · {slot_heading(best)}")
