"""Rates between two Currency Exchange items, for the exchange window (CLAUDE.md section 4f).

Pure: no Qt, no network. Works on the hourly tables pricing/prices.py already loaded (the
latest complete hour, plus past hours an earlier look-back left on disk); nothing here
downloads anything.

GGG's hourly digest holds only COMPLETED trades of that hour (amounts traded and the
lowest/highest trade ratio per market), never live offers, so everything shown is labelled
as such:
- typical rate = the volume-weighted rate of the hour (units of "want" per 1 "have");
- traded range = the hour's lowest and highest completed trade ratio. For someone who has
  X and wants Y, the high end (most Y per X) was the best trade for buyers of Y, the low end
  the best for sellers of Y;
- volume = how much of each side traded (liquidity);
- a direct market (X traded against Y) is used when one exists; otherwise the rate is
  IMPLIED through the busiest currency both traded against in the same hour, and labelled
  so; with no such market it is implied from both items' values in the anchor (Divine Orb,
  or in a fresh league's first hours Exalted or Chaos Orb: pricing/prices.py).
Items without a price in the last 24 h (no table that lists them) are left out. Hours whose
anchor differs from the latest hour's are used only through a rate one of them has
(v0.25.1); without one they are left out, never mixed.
"""
import math
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from . import money
from .prices import ItemPrice, PriceTable

LIQUID_COUNT = 12
"""How many of the most traded items the list shows."""


@dataclass(frozen=True)
class ExchangeItem:
    id: str
    name: str
    price: ItemPrice
    """In the hour it was last traded, value in the book's anchor (the latest hour's)."""
    hour: int
    """Start of that hour (epoch s)."""

    @property
    def traded_value(self) -> float:
        """Value traded in that hour, in the anchor (for "most traded")."""
        return (self.price.volume_units or 0.0) * self.price.value


@dataclass(frozen=True)
class Leg:
    have: str
    want: str
    have_units: float
    want_units: float


@dataclass(frozen=True)
class Rate:
    have: str
    want: str
    """Exchange ids."""
    typical: float
    """Units of want per 1 have (volume-weighted over the hour)."""
    low: float | None
    high: float | None
    """Lowest / highest completed trade ratio, units of want per 1 have."""
    kind: str
    """"direct", "implied" (through `via`) or "values" (from both Divine Orb values)."""
    via: str | None
    legs: tuple[Leg, ...]
    """The markets used (one for direct, two for implied, none for values)."""
    hour: int
    """Start of the (oldest) hour the data is from."""
    thin: bool
    """Fewer than the low-volume threshold traded on a market used."""


def _hour(table: PriceTable) -> int:
    try:
        return int(table.etag)
    except (TypeError, ValueError):
        return int(table.fetched_at // 3600 * 3600 - 3600)


class ExchangeBook:
    """The hourly tables of one league, newest first, for rates between named items."""

    def __init__(self, tables: Sequence[PriceTable], names: dict[str, str],
                 low_volume_units: float = 5.0, now: float | None = None,
                 max_age_hours: float = 24.0, reference: str | None = None):
        """reference: the id prices are measured in when the latest hour doesn't say (its
        anchor), left out of the most-traded list."""
        now = time.time() if now is None else now
        oldest = now - max_age_hours * 3600
        seen: set[int] = set()
        self.tables: list[PriceTable] = []
        self.left_out_hours = 0
        """Hours left out: another anchor and no rate between the two (v0.25.1)."""
        latest = None
        for table in sorted(tables, key=_hour, reverse=True):
            hour = _hour(table)
            if hour in seen or hour + 3600 < oldest:
                continue
            seen.add(hour)
            if latest is None:
                latest = table
            elif money.rebase(1.0, table, latest) is None:
                self.left_out_hours += 1
                continue
            self.tables.append(table)
        self.names = names
        self.reference = (latest.anchor_id if latest is not None and latest.anchor_id
                          else reference)
        self.anchor_name = latest.primary if latest is not None else names.get(
            reference or "", "Divine Orb")
        self.low_volume_units = low_volume_units
        self.items: dict[str, ExchangeItem] = {}
        for table in self.tables:   # newest first: an item's newest price wins
            factor = money.rebase(1.0, table, latest)
            for item_id, price in table.by_id.items():
                name = names.get(item_id)
                if name and item_id not in self.items:
                    if factor != 1.0:
                        price = replace(price, value=price.value * factor,
                                        low=price.low * factor if price.low else price.low,
                                        high=price.high * factor if price.high else price.high)
                    self.items[item_id] = ExchangeItem(item_id, name, price, _hour(table))
        self._by_name = {item.name.casefold(): item for item in self.items.values()}

    @property
    def latest(self) -> PriceTable | None:
        return self.tables[0] if self.tables else None

    def find(self, name: str) -> ExchangeItem | None:
        return self._by_name.get(name.strip().casefold())

    def sorted_names(self) -> list[str]:
        return sorted((item.name for item in self.items.values()), key=str.casefold)

    def suggest(self, text: str, limit: int = 8) -> list[ExchangeItem]:
        """Items whose name contains every word typed: names starting with the text first,
        then by most traded."""
        words = text.casefold().split()
        if not words:
            return []
        start = text.strip().casefold()
        hits = [item for item in self.items.values()
                if all(word in item.name.casefold() for word in words)]
        hits.sort(key=lambda i: (not i.name.casefold().startswith(start), -i.traded_value,
                                 i.name.casefold()))
        return hits[:limit]

    def most_traded(self, count: int = LIQUID_COUNT,
                    skip: Iterable[str] = ()) -> list[ExchangeItem]:
        """The items with the largest value traded in the latest hour (the anchor,
        everything's measure, left out)."""
        latest = self.latest
        if latest is None:
            return []
        skip = set(skip)
        hour = _hour(latest)
        items = [i for i in self.items.values()
                 if i.hour == hour and i.id not in skip and i.id != self.reference]
        items.sort(key=lambda i: (-i.traded_value, i.name.casefold()))   # a tie: by name
        return items[:count]

    def rate(self, have: str, want: str) -> Rate | None:
        """The rate between two items (ids), or None when either has no price in the
        book's hours or both are the same."""
        if have == want or have not in self.items or want not in self.items:
            return None
        for table in self.tables:   # the newest hour with a direct or a bridged market
            found = self._direct(table, have, want) or self._bridged(table, have, want)
            if found is not None:
                return found
        return self._from_values(have, want)

    # ---- the three ways ----

    def _thin(self, *units: float) -> bool:
        return any(u < self.low_volume_units for u in units)

    def _direct(self, table: PriceTable, have: str, want: str) -> Rate | None:
        market = table.markets.get(have, {}).get(want)
        if market is None:
            return None
        vh, vw, low, high = market
        return Rate(have, want, vw / vh, low, high, "direct", None,
                    (Leg(have, want, vh, vw),), _hour(table), self._thin(vh, vw))

    def _bridged(self, table: PriceTable, have: str, want: str) -> Rate | None:
        """Through the currency both traded against with the largest smaller leg (in the
        hour's anchor)."""
        first, second = table.markets.get(have, {}), table.markets.get(want, {})
        best = None
        for via in first.keys() & second.keys():
            value = table.by_id.get(via)
            if value is None:
                continue
            leg_value = min(first[via][1], second[via][1]) * value.value
            if best is None or leg_value > best[0]:
                best = (leg_value, via)
        if best is None:
            return None
        via = best[1]
        h_units, v1_units, low1, high1 = first[via]    # via per have
        w_units, v2_units, low2, high2 = second[via]   # via per want
        typical = (v1_units / h_units) * (w_units / v2_units)
        low = high = None
        if None not in (low1, high1, low2, high2):
            low, high = low1 / high2, high1 / low2
        return Rate(have, want, typical, low, high, "implied", via,
                    (Leg(have, via, h_units, v1_units), Leg(via, want, v2_units, w_units)),
                    _hour(table), self._thin(h_units, v1_units, w_units, v2_units))

    def _from_values(self, have: str, want: str) -> Rate:
        h, w = self.items[have], self.items[want]
        a, b = h.price, w.price
        low = high = None
        if None not in (a.low, a.high, b.low, b.high) and b.low and b.high:
            low, high = a.low / b.high, a.high / b.low
        return Rate(have, want, a.value / b.value, low, high, "values", None, (),
                    min(h.hour, w.hour), a.low_volume or b.low_volume)


# ---- text ----

def amount(value: float) -> str:
    """A rate or an amount, readable: 1,234 · 387 · 12.5 · 3.25 · 0.0026 · 0.0000097."""
    if value >= 1000:
        return f"{value:,.0f}"
    if value >= 100:
        return f"{value:.0f}"
    if value >= 10:
        return f"{value:.1f}".removesuffix(".0")
    if value >= 1:
        return f"{value:.2f}".rstrip("0").removesuffix(".")
    if value <= 0:
        return "0"
    digits = 1 - math.floor(math.log10(value))   # two significant digits, never 1e-06
    return f"{value:.{digits}f}".rstrip("0").removesuffix(".")


def pair_notes(price: ItemPrice, names, labels=None, most: int = 2) -> list[str]:
    """What the hover text says about how an exchange price was found (1.0.0.42): how many
    markets the median came from, the markets far off it ("2 traded at 1 div ignored"),
    the markets not counted for want of a base rate, and a price found through another
    item. names: id -> name (the exchange names); labels: name -> short unit ("div")."""
    labels = labels or {}

    def unit(other: str) -> str:
        name = names.get(other, other)
        return labels.get(name, name)
    notes = []
    counted = [p for p in price.pairs if p.value is not None]
    if price.via is not None:
        notes.append(f"priced through {names.get(price.via, price.via)}: no trade against a "
                     "base currency that hour")
    elif len(counted) > 1:
        notes.append(f"median of {len(counted)} markets")
    far = [p for p in counted if p.far]
    for p in far[:most]:
        notes.append(f"{p.units:,.0f} traded at {amount(p.rate)} {unit(p.other)} ignored")
    if len(far) > most:
        notes.append(f"{len(far) - most} more far off")
    skipped = [p for p in price.pairs if p.value is None and price.via is None]
    if len(skipped) == 1:
        p = skipped[0]
        notes.append(f"{p.units:,.0f} traded for {names.get(p.other, p.other)} not counted "
                     "(no rate for it that hour)")
    elif skipped:
        notes.append(f"{len(skipped)} markets against other items not counted "
                     "(no rate for them that hour)")
    return notes


def hour_text(hour: int, now: float) -> str:
    """'the hour 14:00–15:00 (local), 35 min ago' / '… 3 h ago'."""
    start = time.strftime("%H:%M", time.localtime(hour))
    end = time.strftime("%H:%M", time.localtime(hour + 3600))
    age = max(0.0, now - (hour + 3600))
    ago = f"{round(age / 60)} min ago" if age < 3570 else f"{round(age / 3600)} h ago"
    return f"the hour {start}–{end}, {ago}"


@dataclass(frozen=True)
class RateText:
    headline: str
    inverse: str
    range_title: str
    range_lines: tuple[str, ...]
    volume: str
    source: str
    age: str


def describe(rate: Rate, book: ExchangeBook, now: float) -> RateText:
    """The lines the exchange window shows for a rate."""
    name = lambda item_id: book.names.get(item_id, item_id)   # noqa: E731
    have, want = name(rate.have), name(rate.want)
    if rate.typical >= 1:
        headline = f"1 {have} = {amount(rate.typical)} {want}"
        inverse = f"1 {want} = {amount(1 / rate.typical)} {have}"
    else:
        headline = f"{amount(1 / rate.typical)} {have} = 1 {want}"
        inverse = f"1 {have} = {amount(rate.typical)} {want}"
    implied = rate.kind != "direct"
    title = ("Implied range of completed trades (not live offers)" if implied
             else "Completed trades in that hour (not live offers)")
    lines: tuple[str, ...] = ("no traded range in the data",)
    if rate.low is not None and rate.high is not None and rate.low > 0:
        # in the headline's direction; the "you" side is always the buyer of `want`
        if rate.typical >= 1:   # want per have: more is better for you
            unit, low, high = f"{want} per {have}", rate.low, rate.high
            low_side, high_side = f"sellers of {want}", f"buyers of {want} (your side)"
        else:                   # have per want: less is better for you
            unit, low, high = f"{have} per {want}", 1 / rate.high, 1 / rate.low
            low_side, high_side = f"buyers of {want} (your side)", f"sellers of {want}"
        if amount(low) == amount(high):
            lines = (f"all at {amount(low)} {unit}",)
        else:
            lines = (f"low end {amount(low)} {unit} · best for {low_side}",
                     f"high end {amount(high)} {unit} · best for {high_side}")
    if rate.kind == "direct":
        leg = rate.legs[0]
        volume = (f"Traded: {amount(leg.have_units)} {have} for {amount(leg.want_units)} "
                  f"{want}")
        source = "Direct market"
    elif rate.kind == "implied":
        via = name(rate.via)
        first, second = rate.legs
        volume = (f"Traded: {amount(first.have_units)} {have} ↔ {amount(first.want_units)} "
                  f"{via}; {amount(second.have_units)} {via} ↔ "
                  f"{amount(second.want_units)} {want}")
        source = f"IMPLIED via {via}: no direct {have} ↔ {want} market in that hour"
    else:
        h, w = book.items[rate.have].price, book.items[rate.want].price
        volume = (f"Traded: {amount(h.volume_units or 0)} {have}, "
                  f"{amount(w.volume_units or 0)} {want} (each against other currencies)")
        source = (f"IMPLIED from each item's {book.anchor_name} value: no market links "
                  f"{have} and {want} in any one hour")
    if rate.thin:
        volume += " · thin market"
    return RateText(headline, inverse, title, lines, volume, source,
                    f"From {hour_text(rate.hour, now)}")
