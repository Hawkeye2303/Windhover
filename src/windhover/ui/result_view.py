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
    with_rune: str = ""
    """Not '': it reaches the search's numbers only with its own runes (1.0.15.36,
    ui/rune_listings.py); its numbers without them, said on hover. Dimmed and left out of the
    estimate."""

    other_enchant: str = ""
    """Not '': found by a search that can't name the item's own enchant (1.0.16.45,
    ui/enchant_listings.py), and this listing has another: what it has. Dimmed and left out of
    the estimate too."""

    @property
    def left_out(self) -> bool:
        """Not a listing like the item: dimmed, not in the estimate."""
        return bool(self.with_rune or self.other_enchant)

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

    @property
    def high_value(self) -> bool:
        """Worth at least 1 divine, as shown (Breach marks such a row with a small spine,
        1.0.9.5)."""
        text = self.value or self.price
        if _unit(text) != "div":
            return False
        try:
            return float(text.rsplit(" ", 1)[0].lstrip("~").replace(",", "")) >= 1
        except ValueError:
            return False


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


def missing_note(missing: int) -> str:
    """The calm line for listings the trade site no longer had when they were fetched
    (1.0.4.2, `PriceCheck.missing`): "" when none."""
    if missing <= 0:
        return ""
    if missing == 1:
        return "1 listing was sold or taken down before it loaded."
    return f"{missing} listings were sold or taken down before they loaded."


def result_rows(listings: Iterable[Listing], now: datetime,
                convert: Converter | None = None,
                with_rune: Callable[[Listing], str] | None = None,
                other_enchant: Callable[[Listing], str] | None = None) -> list[ResultRow]:
    """`with_rune`: what a listing has without its runes, '' for a normal one
    (ResultRow.with_rune); `other_enchant`: another enchant than the item's, '' for the same."""
    rows = []
    for l in listings:
        primary, value = convert(l) if convert else (None, "")
        rows.append(ResultRow(price_text(l), str(l.ilvl) if l.ilvl is not None else "",
                              age_text(l.indexed, now), l, value, primary,
                              no_rate=convert is not None and l.amount is not None
                              and primary is None, in_person=not l.instant,
                              with_rune=with_rune(l) if with_rune else "",
                              other_enchant=other_enchant(l) if other_enchant else ""))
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
    never one exact price); listings without an exchange rate are left out and counted, and so
    are those that pass only with their rune: '7 of 10 listings, 3 only with their rune', and
    those with another enchant than the item's (1.0.16.45)."""
    if table is None:
        return "No exchange rates available: prices not converted, no estimate."
    normal = [r for r in rows if not r.left_out]
    apart = len(rows) - len(normal)
    enchants = sum(bool(r.other_enchant) for r in rows)
    runes = apart - enchants   # 1.0.15.36
    only = ", ".join(([f"{runes} only with {'its' if runes == 1 else 'their'} rune"] if runes else [])
                     + ([f"{enchants} with another enchant"] if enchants else []))
    est = money.estimate([r.primary for r in normal if r.listing.amount is not None],
                         table, config)
    if est is None and apart and not normal:
        return f"No estimate: 0 of {apart} listing{'s' if apart != 1 else ''}, {only} · {FEW_LISTINGS}"
    if est is None:
        return ("No estimate: no listing has a price with a known exchange rate"
                + (f", {only}." if apart else "."))
    low, high = est.low, est.high
    if low.rsplit(" ", 1)[-1] == high.rsplit(" ", 1)[-1]:
        low = low.rsplit(" ", 1)[0]   # '5–10 c', not '5 c–10 c'
    text = (f"Estimate {low}–{high} · median {est.median} · "
            + (f"{est.count} of {est.count + apart} listings, {only}" if apart
               else f"{est.count} listing{'s' if est.count != 1 else ''}"))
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

BUDGET_NOUNS = {"search": "searches", "fetch": "result fetches", "all": "requests"}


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
    """Seconds until a Search may go."""
    blocked: bool = False
    """Search can't go now (the site's block, or our pause longer than a click waits): the
    button is disabled and counts `wait` down (1.0.2.4); the text has no countdown."""


TRY_AGAIN = "Press Search to try again."
"""Under a refused Search: shown at once after a failure, but after a block only once the
block is over (1.0.2.4)."""


def duration_text(seconds: float) -> str:
    """600 -> '10 minutes', 60 -> '1 minute', 61 -> '2 minutes', 45 -> '45 seconds'."""
    import math
    seconds = max(1, math.ceil(seconds))
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    minutes = math.ceil(seconds / 60)
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


CAREFUL_HINT = "If this keeps happening, try Trade pacing: Careful in Settings."
"""1.0.7.1: added to the block's message for a 10-minute block without rate-limit headers
while on Trade pacing: Standard (`ratelimit.suggests_careful`); the user's wording."""


def block_text(length: float, careful_hint: bool = False) -> str:
    """The one message about the trade site's block (1.0.2.4; the user's wording of
    2026-12-17): calm, its whole length, no countdown (that is on the Search button), and
    no other tool named. careful_hint (1.0.7.1): ends with CAREFUL_HINT."""
    from .. import APP_NAME
    text = (f"The trade site is limiting requests right now. {APP_NAME} will wait "
            f"{duration_text(length)} before searching again. Other trade tools running at "
            f"the same time share this limit. Your browser may still work.")
    return f"{text} {CAREFUL_HINT}" if careful_hint else text


def pause_text() -> str:
    """Our own hold (1.0.2.6: the server's last count one under a maximum, or our stop at
    Pacing.stop_at): calm, no countdown (that is on the Search button), no tool named."""
    from .. import APP_NAME
    return (f"The trade site's limit for this connection is nearly used up, so {APP_NAME} "
            f"is waiting before searching again. Other trade tools running at the same time "
            f"share this limit.")


PAUSE_TEXT = pause_text()


def spacing_text() -> str:
    """The request window's hold (1.0.2.8, ratelimit.WINDOW_REASONS): calm, no countdown
    (that is on the Search button); the user's wording."""
    from .. import APP_NAME
    return (f"{APP_NAME} is spacing out searches to stay well within the trade site's "
            f"limits.")


SPACING_TEXT = spacing_text()


def countdown_text(seconds: float) -> str:
    """The disabled Search button during a block or pause: 'Wait 9:45', 'Wait 45 s'."""
    import math
    seconds = max(0, math.ceil(seconds))
    if seconds < 60:
        return f"Wait {seconds} s"
    return f"Wait {seconds // 60}:{seconds % 60:02d}"


def usage_text(usage) -> str:
    """'18 of 30 searches in 5 min', '12 of 30 requests in 10 min', and since 1.0.2.9
    '27 of 30 requests in 10 min (8 from other tools)'."""
    noun = BUDGET_NOUNS.get(usage.kind, usage.kind)
    text = f"{usage.used} of {usage.hits} {noun} in {period_text(usage.period)}"
    others = getattr(usage, "others", 0)
    return f"{text} ({others} from other tools)" if others else text


def budget_view(usage, hold: tuple[float, str | None], pacing, max_wait: float,
                block_length: float = 0.0, window=None, space_from: int = 0,
                careful: bool = True, unknown_scope: bool = False) -> BudgetView:
    """What the label under Search says: the site's block (block_text) or our pause
    (PAUSE_TEXT) in red, or the request window's spacing (SPACING_TEXT and its count, 1.0.2.8)
    in amber, blocked, the countdown left to the button; else the request window's count
    ("12 of 30 requests in 10 min", from 1 request; amber from `space_from`), or, when it is
    fuller, the busiest rule's use from Pacing.show_from ("18 of 30 searches in 5 min", amber
    from Pacing.amber_from); else nothing.
    usage, window: ratelimit.Usage or None; hold: (seconds, ratelimit.HOLD_REASONS or None);
    block_length: the block's whole length (ratelimit.RateLimiter.block()).
    careful (1.0.7.1, Trade pacing): False ("Standard") shows no request window and the
    busiest published rule from its first request ("9 of 30 searches in 5 min"); a block of
    unknown scope (`unknown_scope`) of about 10 minutes then ends with CAREFUL_HINT."""
    from ..pricing.ratelimit import WINDOW_REASONS, suggests_careful
    wait, reason = hold
    if not careful:
        window = None
    if reason in ("unknown", "restricted") and wait > 0:
        length = max(block_length, wait)
        return BudgetView(block_text(length, suggests_careful(not careful, unknown_scope,
                                                              length)), "red", wait, True)
    if reason in WINDOW_REASONS and wait > 0:   # 1.0.2.8: our own even pace, calm
        count = f" {usage_text(window)}." if window is not None and window.used else ""
        return BudgetView(SPACING_TEXT + count, "amber", wait, True)
    if wait > max_wait or (reason == "shared" and wait > 0):   # 1.0.2.6: the server's count
        return BudgetView(PAUSE_TEXT, "red", wait, True)        # holds Search, even briefly
    show_from = pacing.show_from if careful else 0.0   # Standard: from the first request
    rule = (usage if usage is not None and usage.hits and usage.used
            and usage.fraction >= show_from else None)
    shown = window if window is not None and window.hits and window.used else None
    if rule is not None and (shown is None or rule.fraction > shown.fraction):
        level = "amber" if rule.fraction >= pacing.amber_from else "neutral"
        return BudgetView(usage_text(rule), level, wait)
    if shown is not None:
        level = "amber" if space_from and shown.used >= space_from else "neutral"
        return BudgetView(usage_text(shown), level, wait)
    return BudgetView(wait=wait)
