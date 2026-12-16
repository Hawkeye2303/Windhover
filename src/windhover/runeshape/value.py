"""Each row's value and how sure it is (docs/remnant-ocr.md "Confidence"), and the best row.

A row's colour is the weaker of two: how surely its text was read, and how sure its price
is. A level the panel doesn't show is never green. Rewards that aren't on the exchange get
a grey label, no price, and are never the best row. The best row is the one with the
highest total (quantity x rate); a range counts with its low end; a tie marks none (the
user's decisions of 2026-12-15).

The maintainer's second round (2026-12-15): the price text itself has the row's colour; a reward
whose level the panel doesn't show is "level ?" in red with the range only in its hover
text, never the best row (no source says how such a reward's level is decided:
docs/remnant-ocr.md "Rewards without a level"); one unit for the whole panel, divine when its
most valuable row is worth at least 1 divine, else exalted, the other unit in each hover
text (`finish`).
"""
from dataclasses import dataclass, field

from ..number_format import grouped
from ..pricing import money
from ..pricing.prices import PriceResult, PriceTable, PricingConfig, response_age_text
from .panel import Row
from .rewards import CLOSE, EXACT, NOT_ON_EXCHANGE, SUPPORT_GEM, WEAK, Reading

GOOD, WARN, BAD, NONE = "good", "warn", "bad", "none"
"""The label's colour: the theme's good / warn / bad tokens, NONE = grey (muted)."""
_ORDER = {GOOD: 0, WARN: 1, BAD: 2}
PENDING = "…"


def worse(a: str, b: str) -> str:
    return a if _ORDER[a] >= _ORDER[b] else b


@dataclass(frozen=True)
class Quote:
    """One exchange item's price, measured in the latest hour's primary currency.

    The labels have no pricing of their own (1.0.1.33): the value is the price check's
    (`PriceCache.exchange_price` / the hour's table: `prices.price_from_pairs`, every market
    of the hour converted with its base rate, the median weighted by the units traded), and
    `volume_units` is the item's total traded in that hour across all its markets."""
    value: float
    volume_units: float | None
    low_volume: bool
    age_seconds: float
    verified: bool = True
    stale: bool = False
    markets: int = 1
    """How many markets (pairs) the item traded in that hour."""

    @classmethod
    def from_result(cls, result: PriceResult, latest: PriceTable,
                    verified: bool = True) -> "Quote | None":
        """None when the price's hour has no rate that links it to the latest hour."""
        value = money.rebase(result.price.value, result.table, latest)
        if value is None:
            return None
        price = result.price
        pairs = getattr(price, "pairs", ()) or ()
        volume = sum(p.units for p in pairs) if pairs else price.volume_units
        return cls(value, volume, price.low_volume, result.age_seconds, verified,
                   result.stale, max(1, len(pairs)))


@dataclass
class RowValue:
    reading: Reading | None
    quantity: int = 1
    low: float | None = None
    """The total (quantity x unit price), in the latest hour's primary; a range's low end."""
    high: float | None = None
    text: str = PENDING
    colour: str = NONE
    reasons: list[str] = field(default_factory=list)
    best: bool = False
    each: float | None = None
    """One unit's price when the row gives several (the hover text's "x each × N = total")."""
    unknown: tuple[float, float] | None = None
    """A reward without its level: the totals of the cheapest and dearest level that traded
    (hover text only; the row has no total and is never the best)."""
    levels_traded: int = 0
    money: list[str] = field(default_factory=list)
    """The hover text's money lines, in the panel's units (set by `finish`), shown first."""

    def hover_lines(self) -> list[str]:
        return [*self.money, *self.reasons]


@dataclass(frozen=True)
class Rules:
    fresh_hours: float
    old_hours: float
    green_from: float
    """Traded in the hour for a green price (the labels' own rule, stricter than the price
    window's: the maintainer's decision of 2026-12-15)."""
    yellow_from: float

    @classmethod
    def from_settings(cls, confidence: dict, config: PricingConfig) -> "Rules":
        return cls(float(confidence["fresh_hours"]), float(confidence["old_hours"]),
                   float(confidence["green_from_traded"]),
                   float(confidence["yellow_from_traded"]))


def read_colour(reading: Reading) -> tuple[str, list[str]]:
    """How surely the row's text was read."""
    reasons = []
    colour = {EXACT: GOOD, CLOSE: WARN, WEAK: BAD}[reading.match]
    if reading.match == CLOSE:
        reasons.append("Name read with small differences.")
    elif reading.match == WEAK:
        reasons.append("Name read poorly: check it against the panel.")
    if reading.level_fixed:
        colour = worse(colour, WARN)
        reasons.append("A letter in the level was read as a digit.")
    return colour, reasons


def price_colour(quote: Quote, rules: Rules, anchor_note: str) -> tuple[str, list[str]]:
    """How sure one exchange price is."""
    colour, reasons = GOOD, []
    hours = quote.age_seconds / 3600
    if quote.volume_units is not None:
        across = f" across {quote.markets} markets" if quote.markets > 1 else ""
        reasons.append(f"{quote.volume_units:,.0f} traded in that hour{across}.")
    if hours > rules.old_hours:
        colour = BAD
        reasons.append(f"The price is old: from {response_age_text(quote.age_seconds)}.")
    elif hours > rules.fresh_hours:
        colour = worse(colour, WARN)
        reasons.append(f"The price is from {response_age_text(quote.age_seconds)}.")
    traded = quote.volume_units
    if traded is None or traded < rules.yellow_from:
        colour = BAD
        reasons.append(f"Very thin market: under {rules.yellow_from:.0f} traded in that hour, "
                       "the price may be far off.")
    elif traded < rules.green_from:
        colour = worse(colour, WARN)
        reasons.append(f"Thin market: under {rules.green_from:.0f} traded in that hour.")
    if not quote.verified:
        colour = worse(colour, WARN)
        reasons.append("Its exchange id follows a rule that wasn't checked for this level.")
    if quote.stale:
        colour = worse(colour, WARN)
        reasons.append("Offline copy: the latest prices couldn't be loaded.")
    if anchor_note:
        colour = worse(colour, WARN)
        reasons.append(anchor_note + ".")
    return colour, reasons


def unpriced(row: Row) -> RowValue:
    """A row before (or without) its price: '?' for text that matched nothing, the grey
    'not on exchange' label, else '…' until the price arrives."""
    r = row.reading
    if r is None:
        return RowValue(None, text="?", colour=NONE,
                        reasons=[f"Not read: '{row.line.text.strip()}' matched no reward."])
    if r.kind == NOT_ON_EXCHANGE:
        what = (f"{'Support' if r.gem == SUPPORT_GEM else 'Skill'} gem: traded on the trade "
                "site, not the Currency Exchange." if r.gem
                else f"{r.name} isn't traded on the Currency Exchange.")
        return RowValue(r, r.quantity, text="not on exchange", colour=NONE,
                        reasons=[what, *r.notes])
    return RowValue(r, r.quantity, text=PENDING, colour=NONE, reasons=list(r.notes))


def priced(row: Row, quotes: list[Quote], table: PriceTable, config: PricingConfig,
           rules: Rules) -> RowValue:
    """A row with its price: one quote, or several for a level the panel doesn't show."""
    value = unpriced(row)
    r = row.reading
    if r is None or r.kind == NOT_ON_EXCHANGE:
        return value
    if not quotes:
        value.text, value.colour = "no price", NONE
        value.reasons.insert(0, "Not traded recently on the Currency Exchange.")
        return value
    colour, reasons = read_colour(r)
    if r.level_missing:   # "level ?": red, no total, the range in the hover text only
        units = sorted(q.value for q in quotes)
        value.unknown = (units[0] * r.quantity, units[-1] * r.quantity)
        value.levels_traded = len(quotes)
        value.colour = BAD
        low, high = r.levels
        value.reasons = [*reasons,
                         f"The panel doesn't show the level (levels {low}–{high} exist), and "
                         "no source says how this reward's level is decided: not priced, "
                         "never the best row.",
                         *[n for n in r.notes if not n.startswith("the level isn't shown")]]
        finish([value], table, config)
        return value
    note = money.anchor_note(table, config)
    prices = [price_colour(quote, rules, note) for quote in quotes]
    if len(quotes) == 1:
        p_colour, p_reasons = prices[0]
    else:   # several quotes for one row: never sure
        p_colour = BAD if all(c == BAD for c, _ in prices) else WARN
        p_reasons = [f"{len(quotes)} prices for this row."]
    units = [q.value for q in quotes]
    value.low, value.high = min(units) * r.quantity, max(units) * r.quantity
    if r.quantity > 1:
        value.each = min(units)
    value.colour = worse(colour, p_colour)
    value.reasons = [*reasons, *p_reasons, *r.notes]
    finish([value], table, config)
    return value


# ---- one unit for the panel ----

def panel_units(values: list[RowValue], table: PriceTable,
                config: PricingConfig) -> tuple[money.Unit, money.Unit | None]:
    """(the panel's unit, the other one for the hover texts): divine when the most valuable
    priced row is worth at least 1 divine, else exalted (data/pricing.json's large and small
    display currencies). Without a reliable divine rate everything is in exalted; without
    an exalted rate, in the hour's own currency."""
    names = list(config.display)
    small = money.Unit(*names[0], False) if names else None
    large = money.Unit(*names[-1], True) if len(names) > 1 else None
    small = small if small is not None and table.usable(small.name) else None
    large = large if large is not None and table.usable(large.name) else None
    if small is None and large is None:
        return money.Unit(table.primary, table.primary, True), None
    if small is None:
        return large, None
    if large is None:
        return small, None
    totals = [v.low for v in values if v.low is not None]
    top = table.convert(max(totals), large.name) if totals else None
    return (large, small) if top is not None and top >= 1 else (small, large)


def amount(value: float, table: PriceTable, unit: money.Unit) -> str:
    """'2.0 div', '0.15 div', '344 ex', '0.76 ex': whole numbers from 10 up (thousands
    grouped from 100), one decimal from 1 up, two significant digits below 1."""
    converted = table.convert(value, unit.name)
    if converted is None:
        converted = value
    if converted >= 10:
        number = f"{round(converted):,}"
    elif converted >= 1:
        number = f"{converted:.1f}"
    else:
        number = grouped(converted, 2)
    return f"{number} {unit.label}"


def finish(values: list[RowValue], table: PriceTable, config: PricingConfig) -> None:
    """Every priced row's text in the panel's one unit, and the money lines of its hover
    text ("x each × N = total", the other unit, a missing level's range). Rows without a price
    keep their text. Call it again after all rows are priced: the unit is the panel's."""
    unit, other = panel_units(values, table, config)
    for v in values:
        lines = []
        if v.unknown is not None:
            low, high = v.unknown
            span = (amount(low, table, unit) if _same(low, high)
                    else f"{_strip_unit(amount(low, table, unit))}–{amount(high, table, unit)}")
            if other is not None:
                span += (f" ({amount(low, table, other)})" if _same(low, high) else
                         f" ({_strip_unit(amount(low, table, other))}–"
                         f"{amount(high, table, other)})")
            lines.append(f"Levels that traded ({v.levels_traded}): {span}.")
            v.text = "level ?"
        elif v.low is not None:
            if v.high is not None and not _same(v.low, v.high):
                v.text = (f"{_strip_unit(amount(v.low, table, unit))}–"
                          f"{amount(v.high, table, unit)}")
            else:
                v.text = amount(v.low, table, unit)
            if v.each is not None and v.reading is not None:
                lines.append(f"{amount(v.each, table, unit)} each × {v.reading.quantity} = "
                             f"{amount(v.low, table, unit)}")
            if other is not None:
                lines.append(f"= {amount(v.low, table, other)}")
        v.money = lines


def _strip_unit(text: str) -> str:
    """'0.4 ex' -> '0.4' (the range shows its unit once)."""
    return text.rsplit(" ", 1)[0] if " " in text else text


def mark_best(values: list[RowValue]) -> RowValue | None:
    """The row with the highest total is marked best; none when no row has a price or two
    share the highest total. A red row is never best, so a yellow row is best only when no
    green row is worth more (the maintainer's decision of 2026-12-15)."""
    for v in values:
        v.best = False
    candidates = [v for v in values if v.low is not None and v.colour != BAD]
    if not candidates:
        return None
    top = max(v.low for v in candidates)
    leaders = [v for v in candidates if _same(v.low, top)]
    if len(leaders) != 1:
        return None
    leaders[0].best = True
    return leaders[0]


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1e-12)
