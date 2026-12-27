"""What each item of the Favours window is worth (docs/ritual-prices.md "Prices").

Omens and currency: the Currency Exchange price a price check shows, through the Runeshape
check's own pricing (`runeshape.value`: colours, currency, wording). Uniques: poe.ninja's
estimate, never green, with "~" before it. An item that wasn't recognised has "?", never a
price; one picture shared by several items has the range of all of them.

What the overlay writes (`_words`): under 1 exalted "<1 ex" (the hover text has the amount),
and "each" beside the price of one when the stack number couldn't be read.
"""
from dataclasses import dataclass, field
from types import SimpleNamespace

from ..pricing import money
from ..pricing.prices import PriceTable, PricingConfig, response_age_text
from ..runeshape.rewards import EXCHANGE
from ..runeshape.value import (BAD, GOOD, NONE, PENDING, WARN, Quote, RowValue, Rules, finish,
                               mark_best, price_colour, worse)
from .estimates import DIVINE, FRESH_HOURS, OLD_HOURS, Estimates

UNKNOWN = "?"
EXALTED = "Exalted Orb"
ALMOST_ONE = 0.995
"""From here on it is written as 1."""
FEW_LISTINGS, ENOUGH_LISTINGS = 3, 10
"""Fewer listings than the first: red; fewer than the second and a wide range: red too."""


@dataclass
class Priced:
    """One item with its value."""
    item: object
    """`item_grid.tiles.Item`."""
    value: RowValue
    estimate: bool = False
    title: str = ""
    small: bool = False
    """Worth less than 1 exalted: shown fainter."""
    divine: bool = False
    """The price is in divine: shown so that it stands out."""
    each: bool = False
    """The price of one, because the stack number wasn't read."""

    @property
    def known(self) -> bool:
        return bool(self.item.names)


@dataclass
class Line:
    """One row of the list: an item, or several of the same."""
    title: str
    price: str
    priced: Priced
    """The first of them."""
    greyed: bool
    """None of them can be afforded."""


@dataclass
class Shown:
    """Everything the overlay shows."""
    items: list[Priced] = field(default_factory=list)
    note: str = ""
    """One line under the list."""


def title(item) -> str:
    """The item's name; of a shared picture the first two and how many more."""
    names = item.names
    if not names:
        return "Not recognised"
    text = " / ".join(names[:2]) + (f" / +{len(names) - 2}" if len(names) > 2 else "")
    return f"{item.stack}x {text}" if (item.stack or 1) > 1 else text


def is_unique(item) -> bool:
    best = item.match.best
    return best is not None and any(i["kind"] == "unique" for i in best.items)


def wanted(items: list) -> SimpleNamespace:
    """The exchange items as rows for `ui.runeshape.price_rows`: one name, or, of a shared
    picture, every name's price of the latest hour."""
    rows = []
    for item in items:
        names = item.names if not is_unique(item) else []
        one = names[0] if len(names) == 1 else None
        rows.append(SimpleNamespace(reading=SimpleNamespace(
            kind=EXCHANGE, exchange_name=one, level_names=lambda names=tuple(names): names)
            if names else None))
    return SimpleNamespace(rows=rows)


def pending(items: list) -> list[Priced]:
    """Before the prices are in: "?" for what stays unknown, "…" for the rest."""
    return [_unknown(i) if not i.names else
            Priced(i, RowValue(None, i.stack or 1, text=PENDING), is_unique(i), title(i))
            for i in items]


def _unknown(item) -> Priced:
    why = item.match.why or "nothing known is close enough"
    return Priced(item, RowValue(None, text=UNKNOWN, reasons=[f"Not recognised: {why}."]),
                  title="Not recognised")


def price(items: list, quotes: dict, problems: dict, table: PriceTable, config: PricingConfig,
          rules: Rules, estimates: Estimates | None, now: float) -> list[Priced]:
    """`quotes` and `problems`: `price_rows`' answer for `wanted(items)`."""
    out = []
    for i, item in enumerate(items):
        if not item.names:
            out.append(_unknown(item))
        elif is_unique(item):
            out.append(_unique(item, table, config, estimates, now))
        else:
            out.append(_exchange(item, quotes.get(i, []), problems.get(i), table, config, rules))
    mark_best([p.value for p in out])
    for p in out:
        _words(p, table, config)
    return out


def _words(p: Priced, table: PriceTable, config: PricingConfig) -> None:
    """The short words for small amounts, after `mark_best` (which compares the texts)."""
    v = p.value
    if v.low is None:
        return
    high = v.high if v.high is not None else v.low
    p.divine = money.unit_for(v.low, table, config).large
    ends = [_exalted(x, table, config) for x in (v.low, high)]
    if ends[0] is None or ends[0] >= ALMOST_ONE:
        return
    v.money.append(f"About {v.text.removeprefix('~')}.")
    if ends[1] is not None and ends[1] < ALMOST_ONE:
        p.small, v.text = True, "<1 ex"
        return
    last = money.show(high, table, config)
    rough = "~" if v.text.startswith("~") else ""
    v.text = f"{rough}<1–{last}" if last.endswith(" ex") else f"{rough}<1 ex – {last}"


def _exalted(value: float, table: PriceTable, config: PricingConfig) -> float | None:
    """The amount in exalted when that is how it is shown, else None."""
    unit = money.unit_for(value, table, config)
    return table.convert(value, EXALTED) if unit.name == EXALTED else None

def _exchange(item, quotes: list[Quote], problem, table, config, rules) -> Priced:
    count = item.stack or 1
    value = RowValue(None, count)
    names = item.names
    if not quotes:
        value.text = "no price"
        value.reasons = [f"No exchange price: {problem}" if problem is not None else
                         "Not traded recently on the Currency Exchange."]
        return Priced(item, value, title=title(item))
    looks = [price_colour(q, rules, money.anchor_note(table, config)) for q in quotes]
    value.colour, value.reasons, why = looks[0]
    value.why = list(why)
    if len(names) > 1:
        value.colour = WARN if any(c != BAD for c, *_ in looks) else BAD
        text = (f"{len(names)} items share this picture ({', '.join(names[:4])}"
                f"{', …' if len(names) > 4 else ''}): the range of the {len(quotes)} that "
                "traded.")
        value.reasons, value.why = [text], [text]
    units = [q.value for q in quotes]
    value.low, value.high = min(units) * count, max(units) * count
    if count > 1:
        value.each = min(units)
    if item.numbered and item.stack is None:
        text = "The stack size wasn't read: the price is for one."
        value.colour = worse(value.colour, WARN)
        value.reasons.append(text)
        value.why.append(text)
    oldest = max(q.age_seconds for q in quotes)
    if any(q.stale for q in quotes) or oldest > rules.fresh_hours * 3600:
        value.age = response_age_text(oldest)
    finish(value, table, config)
    return Priced(item, value, title=title(item), each=item.numbered and item.stack is None)


def _unique(item, table, config, estimates: Estimates | None, now: float) -> Priced:
    value = RowValue(None)
    out = Priced(item, value, True, title(item))
    if estimates is None:
        value.text = "no price"
        value.reasons = ["No price estimates for uniques in this league."]
        return out
    found, without = estimates.of(item.names)
    low = high = None
    if found is not None:
        low, high = (_in_primary(v, estimates, table) for v in (found.low, found.high))
    if low is None or high is None:
        value.text = "no price"
        value.reasons = [f"{estimates.source} has no price for it." if found is None else
                         "No Divine Orb rate to convert its estimate with."]
        return out
    value.low, value.high, value.colour = low, high, WARN
    why = [f"An estimate from {estimates.source} for the name alone: it ignores this copy's "
           "rolls."]
    known = [f"{found.listings} listed there."]
    if len(item.names) > 1:
        why.append(f"{' and '.join(item.names)} share this picture: the range of both.")
        if without:
            why.append(f"No price for {' and '.join(without)}.")
            value.colour = BAD
    elif found.high > found.low * 1.001:
        known.append("Listed in several variants: the cheapest to the dearest.")
    if found.listings < FEW_LISTINGS or (found.listings < ENOUGH_LISTINGS
                                         and found.high > 5 * found.low):
        value.colour = BAD
        why.append("Very few are listed: the price may be far off.")
    age = (now - estimates.made) / 3600
    if age > FRESH_HOURS:
        why.append(f"The estimates are from {response_age_text(age * 3600)}.")
        value.age = response_age_text(age * 3600)
    if age > OLD_HOURS:
        value.colour = BAD
    value.why, value.reasons = why, [*known, *why]
    finish(value, table, config)
    value.text = f"~{value.text}"
    return out


def _in_primary(divines: float, estimates: Estimates, table: PriceTable) -> float | None:
    """Under 1 divine through exalted, as such uniques are listed: poe.ninja's divine rate
    and this hour's differ a little."""
    rate = estimates.rates.get(EXALTED)
    if divines < 1 and rate and table.usable(EXALTED):
        return money.to_primary(divines * rate, EXALTED, table)
    return money.to_primary(divines, DIVINE, table)


def by_value(items: list[Priced]) -> list[Priced]:
    """The list's order: the dearest first (a range by its low end, as the Runeshape check's
    best), then without a price, then not recognised."""
    return sorted(items, key=lambda p: (p.value.low is None, not p.known, -(p.value.low or 0.0),
                                        p.title))


def lines(items: list[Priced]) -> list[Line]:
    """The list's rows: the recognised items, the same ones together ("2x Omen of Light",
    "4 ex each", in its place by the price of one). An unread stack is never counted."""
    groups: dict[tuple, list[Priced]] = {}
    for i, p in enumerate(by_value([p for p in items if p.known])):
        key = (i,) if p.each else (tuple(p.item.names), p.item.stack or 1)
        groups.setdefault(key, []).append(p)
    out = []
    for same in groups.values():
        first, count = same[0], len(same)
        name = first.title
        if count > 1:
            name = f"{count} × {name}" if (first.item.stack or 1) > 1 else f"{count}x {name}"
        each = first.value.low is not None and (count > 1 or first.each)
        out.append(Line(name, first.value.text + (" each" if each else ""), first,
                        all(p.item.greyed for p in same)))
    return out


def table_from(estimates: Estimates | None) -> PriceTable:
    """The estimates' own rates, for showing them when no exchange hour could be loaded."""
    if estimates is None:
        return PriceTable("", "", "uniques", DIVINE, {}, {}, 0.0)
    return PriceTable(estimates.source, estimates.league, "uniques", DIVINE,
                      dict(estimates.rates), {}, estimates.made)


__all__ = ["BAD", "GOOD", "Line", "NONE", "Priced", "Shown", "UNKNOWN", "by_value",
           "is_unique", "lines", "pending", "price", "table_from", "title", "wanted"]
