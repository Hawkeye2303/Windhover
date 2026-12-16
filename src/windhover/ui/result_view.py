"""What the price window's results section shows: pure data, no Qt (tested without it).

Rows: price, item level, listed age; never the seller (pricing/trade.py drops it).
Hovering a row shows a tooltip of that exact item, drawn by us from the fetched item data
(Listing.item): name, base, properties, requirements, mods by kind with tiers, sockets,
flags.

The fetched item format is verified against real fetches (2026-12-05: a unique belt and 11
rare gloves; cleaned copies in tests/fixtures/pricing/trade_fetch_poe2_rares.json):
- mods are objects with a 'description' holding '[Tag|Shown text]' markup, a 'domain' and,
  for the item's own mods, a 'mods' list with 'tier' ('P1' prefix / 'S2' suffix);
- an item's own mods are ALL in 'explicitMods', in the order the site shows them; a
  fractured, crafted or desecrated line is marked on the line itself by
  'flags': {'fractured': true} (and 'domain': 'fractured'), likewise crafted / desecrated.
  There are no separate fracturedMods / craftedMods / desecratedMods lists;
- 'enchantMods' (domain 'enchant': the corruption enchant) and 'runeMods' (domain 'rune':
  rune / soul core lines, no tiers) are their own lists;
- the item-level 'fractured' / 'desecrated' flags only say a line is; the site shows no
  bottom flag for them. 'doubleCorrupted' = Twice Corrupted, shown instead of Corrupted;
- 'sockets' = [{'group', 'type': 'rune'}], 'socketedItems' = what sits in them, each with
  'socket' (index into sockets) and its own 'icon'.
The tooltip itself (its view and order) is ui/item_view.py since v0.36.0.
"""
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from ..pricing import money
from ..pricing.prices import PriceTable, PricingConfig
from ..pricing.trade import Listing
from .item_view import (ItemView, SocketView, TooltipLine, clean_markup,  # noqa: F401
                        from_trade)

BUILD_CELL_EMPTY = "—"

ItemTooltipView = ItemView
tooltip_view = from_trade
"""The result tooltip's view (one tooltip for the app since v0.36.0: ui/item_view.py)."""

CURRENCY_LABELS = {"exalted": "ex", "divine": "div", "chaos": "c", "annul": "annul",
                   "regal": "regal", "alch": "alch", "vaal": "vaal", "mirror": "mirror"}
FEW_LISTINGS_BELOW = 5
"""An estimate from fewer listings than this is marked 'few listings' (v0.38.1, the user's
request; until then 'low confidence' under 3)."""
FEW_LISTINGS = "few listings"


@dataclass(frozen=True)
class ResultRow:
    price: str
    """The asking price as listed: '12 ex', '~1.5 div' ('~' for 'price' listings, which
    may be negotiable)."""
    ilvl: str
    age: str
    """'3 min', '2 h', '5 d' since it was listed or last changed."""
    listing: Listing
    value: str = ""
    """The price converted to the display currency ('13 ex'); '' without an exchange rate."""
    primary: float | None = None
    """The converted price in the exchange's primary currency (for the estimate)."""
    no_rate: bool = False
    """Its currency has no exchange rate: left out of the estimate, marked in the row."""
    in_person: bool = False
    """No buyout fee: not an instant buyout, bought by whispering the seller. Marked in the
    row, so it shows whether 'Instant buyout + in person' brought any back."""

    @property
    def shown(self) -> tuple[str, str]:
        """(the price, the asking price in brackets or ''): the converted value, with the
        asking price beside it only when that is in another currency; in the same currency
        the price as listed (v0.38.1, the maintainer's request: no '3 ex (~3 ex)')."""
        if not self.value:
            return self.price, ""
        if _unit(self.value) == _unit(self.price):
            return self.price, ""
        return self.value, self.price


def _unit(text: str) -> str:
    return text.rsplit(" ", 1)[-1]


def _fmt(amount: float | None) -> str:
    """The asking amount as listed, with thousands separators: '11,337', '1.5'."""
    if amount is None:
        return "?"
    if amount == int(amount):
        return f"{int(amount):,}"
    return f"{amount:,.2f}".rstrip("0").rstrip(".")


def price_text(listing: Listing) -> str:
    if listing.amount is None or not listing.currency:
        return "no price"
    tilde = "~" if listing.price_type == "~price" else ""
    unit = CURRENCY_LABELS.get(listing.currency, listing.currency)
    return f"{tilde}{_fmt(listing.amount)} {unit}"


def age_text(indexed: datetime | None, now: datetime) -> str:
    if indexed is None:
        return ""
    if indexed.tzinfo is None:
        indexed = indexed.replace(tzinfo=timezone.utc)
    seconds = max(0, (now - indexed).total_seconds())
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{int(seconds // size)} {unit}"
    return "now"


Converter = Callable[[Listing], tuple[float | None, str]]
"""Listing -> (price in the primary currency or None, converted text or '')."""


def converter(table: PriceTable | None, config: PricingConfig,
              currency_names: Mapping[str, str]) -> Converter | None:
    """Converts asking prices with the Currency Exchange rates (pricing/money.py); None
    without rates (prices are then shown as listed)."""
    if table is None:
        return None

    def convert(listing: Listing) -> tuple[float | None, str]:
        if listing.amount is None:
            return None, ""
        name = money.trade_currency_name(listing.currency, currency_names, config)
        primary = money.to_primary(listing.amount, name, table) if name else None
        if primary is None:
            return None, ""
        return primary, money.show(primary, table, config)
    # an amount in the primary currency in words ("0.12 div", "12 ex"), e.g. for a note
    convert.words = lambda primary: money.show(primary, table, config)
    return convert


def result_rows(listings: Iterable[Listing], now: datetime,
                convert: Converter | None = None) -> list[ResultRow]:
    rows = []
    for l in listings:
        primary, value = convert(l) if convert else (None, "")
        rows.append(ResultRow(price_text(l), str(l.ilvl) if l.ilvl is not None else "",
                              age_text(l.indexed, now), l, value, primary,
                              no_rate=convert is not None and l.amount is not None
                              and primary is None, in_person=not l.instant))
    return rows


@dataclass(frozen=True)
class BuildCell:
    """What "Compare all" found for one listing: the change in DPS and EHP (%) for its best
    slot in the user's build, shown in the results' build column. The app fills it from the
    comparison (ui/listing_compare.py); the price window only shows it."""
    dps: float | None = None
    ehp: float | None = None
    slot: str = ""
    """The best slot in words ('Ring 2 · replaces Plague Whorl')."""
    problem: str = ""
    """Why there is no value ('can't be compared: unidentified', 'failed: …')."""
    running: bool = False
    """Being calculated right now."""

    @property
    def score(self) -> tuple[float, float]:
        return (self.dps if self.dps is not None else float("-inf"),
                self.ehp if self.ehp is not None else float("-inf"))


SORTS = ("price", "dps", "ehp")
SORT_LABELS = {"price": "Price", "dps": "DPS change", "ehp": "EHP change"}


PRICE_SORT_TIP = ("Sorted by {app}'s exchange rates; the trade site may order them "
                  "differently.")
"""The Price column's tooltip (v0.77.1; {app}: the app's name)."""


def price_order(rows: list[ResultRow]) -> list[int]:
    """Indices of `rows` cheapest first by the app's own converted price (v0.77.1, the
    user's request: the site orders by its own rates, which can differ from the exchange's);
    equal prices keep the site's order; a price in a currency without a rate (or no price)
    comes last, in the site's order."""
    order = list(range(len(rows)))
    known = [i for i in order if rows[i].primary is not None]
    known.sort(key=lambda i: rows[i].primary)   # stable: ties stay in the site's order
    return known + [i for i in order if rows[i].primary is None]


def sort_order(rows: list[ResultRow], cells: dict[str, BuildCell], by: str) -> list[int]:
    """Indices of `rows` in the order to show them: by price (cheapest first by the app's
    converted price, `price_order`), or by the DPS or EHP change for the best slot, largest
    first; rows without a value keep their price order after the others."""
    order = price_order(rows)
    if by not in ("dps", "ehp"):
        return order

    def value(i: int) -> float | None:
        cell = cells.get(rows[i].listing.id)
        if cell is None:
            return None
        return cell.dps if by == "dps" else cell.ehp

    known = [i for i in order if value(i) is not None]
    known.sort(key=lambda i: -value(i))   # stable: equal changes stay in price order
    return known + [i for i in order if value(i) is None]


def estimate_text(rows: list[ResultRow], table: PriceTable | None,
                  config: PricingConfig) -> str:
    """'Estimate 12–15 ex · median 13 ex · 9 listings' from the converted prices (a range,
    never one exact price); listings without an exchange rate are left out and counted."""
    if table is None:
        return "No exchange rates available: prices not converted, no estimate."
    est = money.estimate([r.primary for r in rows if r.listing.amount is not None],
                         table, config)
    if est is None:
        return "No estimate: no listing has a price with a known exchange rate."
    low, high = est.low, est.high
    if low.rsplit(" ", 1)[-1] == high.rsplit(" ", 1)[-1]:
        low = low.rsplit(" ", 1)[0]   # '5–10 c', not '5 c–10 c'
    text = (f"Estimate {low}–{high} · median {est.median} · "
            f"{est.count} listing{'s' if est.count != 1 else ''}")
    if est.left_out:
        text += f" ({est.left_out} without an exchange rate left out)"
    if est.far_lower:
        text += f" · {est.far_lower} far lower"
    if est.far_higher:
        text += f" · {est.far_higher} far higher"
    if est.count < FEW_LISTINGS_BELOW:
        text += f" · {FEW_LISTINGS}"
    note = money.anchor_note(table, config)
    if note:
        text += f" · {note}"
    return text


# ---- the trade budget next to Search (Pacing, pricing/ratelimit.py) ----

BUDGET_NOUNS = {"search": "searches", "fetch": "result fetches"}


def period_text(seconds: float) -> str:
    """10 -> '10 s', 60 -> '1 min', 300 -> '5 min', 21600 -> '6 h'."""
    if seconds < 60:
        return f"{seconds:g} s"
    if seconds < 3600:
        return f"{seconds / 60:g} min"
    return f"{seconds / 3600:g} h"


@dataclass(frozen=True)
class BudgetView:
    text: str = ""
    level: str = ""
    """'' (hidden), 'neutral', 'amber' or 'red'."""
    wait: float = 0.0
    """Seconds until a Search may go (shown as a countdown while red)."""


def budget_view(usage, hold: tuple[float, str | None], pacing, max_wait: float) -> BudgetView:
    """What the label next to Search says: a refusal or our pause in red with its countdown;
    else, from Pacing.show_from of the busiest window (search or fetch), its use ("18 of 30
    searches in 5 min"), amber from Pacing.amber_from; else nothing.
    usage: ratelimit.Usage or None; hold: (seconds, ratelimit.HOLD_REASONS or None)."""
    import math
    wait, reason = hold
    seconds = math.ceil(wait)
    if reason == "unknown":
        return BudgetView(f"The trade site refused our requests: next search in {seconds} s",
                          "red", wait)
    if reason == "restricted":
        return BudgetView(f"Rate-limited by the trade site: next search in {seconds} s",
                          "red", wait)
    if wait > max_wait:
        return BudgetView(f"Pausing to avoid a trade site lockout: next search in {seconds} s",
                          "red", wait)
    if usage is not None and usage.hits and usage.fraction >= pacing.show_from:
        noun = BUDGET_NOUNS.get(usage.kind, usage.kind)
        level = "amber" if usage.fraction >= pacing.amber_from else "neutral"
        return BudgetView(f"{usage.used} of {usage.hits} {noun} in {period_text(usage.period)}",
                          level, wait)
    return BudgetView(wait=wait)
