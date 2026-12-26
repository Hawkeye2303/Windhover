"""Each row's value and how sure it is (docs/remnant-ocr.md "Confidence"), and the best row.

A row's colour is the weaker of two: how surely its text was read, and how sure its price
is. A level the panel doesn't show is never green. Rewards that aren't on the exchange get
a grey label, no price, and are never the best row. The best row is the one with the
highest total (quantity x rate); a range counts with its low end; a tie marks none (the
user's decisions of 2026-12-15).

The maintainer's second round (2026-12-15): the price text itself has the row's colour; a reward
whose level the panel doesn't show is "level ?" in red with the range only in its hover
text, never the best row (no source says how such a reward's level is decided:
docs/remnant-ocr.md "Rewards without a level"). Each price is in the currency the price window
picks for it (`finish`, `money.show`; the maintainer's request of 2026-12-25, in place of one unit
for the whole panel).
"""
from dataclasses import dataclass, field

from ..pricing import money
from ..pricing.prices import PriceResult, PriceTable, PricingConfig, response_age_text
from .panel import Row
from .rewards import CLOSE, EXACT, NOT_ON_EXCHANGE, SUPPORT_GEM, WEAK, Reading

GOOD, WARN, BAD, NONE = "good", "warn", "bad", "none"
"""How sure a row is: sure, not quite, not at all (never the best row), or without a price.
On the panel the price is green, yellow or red."""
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
    why: list[str] = field(default_factory=list)
    """Those of the reasons that make the row yellow or red, first in the hover text."""
    best: bool = False
    age: str = ""
    """"5 h ago" when the price isn't a recent one (1.0.15.43): shown on the label itself."""
    each: float | None = None
    """One unit's price when the row gives several (the hover text's "x each × N = total")."""
    each_text: str = ""
    """"3.3 each" beside a total for several (1.0.15.45; "12 ex each" when the total is in
    another currency), set by `finish`."""
    unknown: tuple[float, float] | None = None
    """A reward without its level: the totals of the cheapest and dearest level that traded
    (hover text only; the row has no total and is never the best)."""
    levels_traded: int = 0
    money: list[str] = field(default_factory=list)
    """The hover text's money lines, set by `finish`, shown first."""

    def hover_lines(self) -> list[str]:
        name = {WARN: "Yellow", BAD: "Red"}.get(self.colour)
        first = [f"{name}: {' '.join(self.why)}"] if name and self.why else []
        return [*first, *self.money, *(r for r in self.reasons if r not in self.why)]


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
    if reading.quantity_missing:
        colour = worse(colour, WARN)
        reasons.append("The quantity wasn't read: priced as 1, check it on the panel.")
    elif reading.quantity_unsure:
        colour = worse(colour, WARN)
        reasons.append(f"The quantity was read poorly: taken as {reading.quantity}, check it on "
                       "the panel.")
    if reading.level_fixed:
        colour = worse(colour, WARN)
        reasons.append("A letter in the level was read as a digit.")
    return colour, reasons


def price_colour(quote: Quote, rules: Rules,
                 anchor_note: str) -> tuple[str, list[str], list[str]]:
    """How sure one exchange price is, what is known about it, and which of that makes it
    yellow or red."""
    colour, known, why = GOOD, [], []
    hours = quote.age_seconds / 3600
    if quote.volume_units is not None:
        across = f" across {quote.markets} markets" if quote.markets > 1 else ""
        known.append(f"{quote.volume_units:,.0f} traded in that hour{across}.")
    if hours > rules.old_hours:
        colour = BAD
        why.append(f"The price is old: from {response_age_text(quote.age_seconds)}.")
    elif hours > rules.fresh_hours:
        colour = worse(colour, WARN)
        why.append(f"The price is from {response_age_text(quote.age_seconds)}.")
    traded = quote.volume_units
    if traded is None or traded < rules.yellow_from:
        colour = BAD
        why.append(f"Very thin market: under {rules.yellow_from:.0f} traded in that hour, "
                   "the price may be far off.")
    elif traded < rules.green_from:
        colour = worse(colour, WARN)
        why.append(f"Thin market: under {rules.green_from:.0f} traded in that hour.")
    if not quote.verified:
        colour = worse(colour, WARN)
        why.append("Its exchange id follows a rule that wasn't checked for this level.")
    if quote.stale:
        colour = worse(colour, WARN)
        why.append("Offline copy: the latest prices couldn't be loaded.")
    if anchor_note:
        colour = worse(colour, WARN)
        why.append(anchor_note + ".")
    return colour, [*known, *why], why


def unpriced(row: Row) -> RowValue:
    """A row before (or without) its price: 'not read' for text that matched nothing, the grey
    'not on exchange' label, else '…' until the price arrives."""
    r = row.reading
    if r is None:
        return RowValue(None, text="not read", colour=NONE,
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
        value.why = [*reasons,
                         f"The panel doesn't show the level (levels {low}–{high} exist), and "
                         "no source says how this reward's level is decided: not priced, "
                         "never the best row."]
        value.reasons = [*value.why, *[n for n in r.notes
                                       if not n.startswith("the level isn't shown")]]
        finish(value, table, config)
        return value
    note = money.anchor_note(table, config)
    prices = [price_colour(quote, rules, note) for quote in quotes]
    if len(quotes) == 1:
        p_colour, p_reasons, p_why = prices[0]
    else:   # several quotes for one row: never sure
        p_colour = BAD if all(c == BAD for c, *_ in prices) else WARN
        p_reasons = p_why = [f"{len(quotes)} prices for this row."]
    units = [q.value for q in quotes]
    value.low, value.high = min(units) * r.quantity, max(units) * r.quantity
    if r.quantity > 1:
        value.each = min(units)
    value.colour = worse(colour, p_colour)
    value.reasons = [*reasons, *p_reasons, *r.notes]
    value.why = [*reasons, *p_why]
    if value.colour == BAD:   # else a dearer row without "Best" looks like a mistake
        value.why.append("Never marked best.")
    oldest = max(quotes, key=lambda q: q.age_seconds)
    if oldest.stale or oldest.age_seconds > rules.fresh_hours * 3600:
        value.age = response_age_text(oldest.age_seconds)
    finish(value, table, config)
    return value


# ---- the price in words ----

def finish(value: RowValue, table: PriceTable, config: PricingConfig) -> None:
    """A priced row's text and the money lines of its hover text ("x each × N = total", the
    same in exalted, a missing level's range), every amount as the price window shows it
    (`money.show`: exalted under 1 chaos, chaos under 1 divine, else divine; 1.0.15.44)."""
    lines = []
    if value.unknown is not None:
        low, high = value.unknown
        lines.append(f"Levels that traded ({value.levels_traded}): "
                     f"{_span(low, high, table, config)}.")
        value.text = "level ?"
    elif value.low is not None:
        high = value.high if value.high is not None else value.low
        value.text = _span(value.low, high, table, config)
        if value.each is not None:
            each = money.show(value.each, table, config)
            same = (money.unit_for(value.each, table, config)
                    == money.unit_for(value.low, table, config))
            value.each_text = f"{each.rsplit(' ', 1)[0] if same else each} each"
            lines.append(f"{each} each × {value.quantity} = "
                         f"{money.show(value.low, table, config)}")
        exalted = _in_smallest(value.low, table, config)
        if exalted:   # rows in two currencies can still be compared
            lines.append(f"= {exalted}")
    value.money = lines


def _span(low: float, high: float, table: PriceTable, config: PricingConfig) -> str:
    """'2.0 div', or a range: '3–8 ex', '0.8 ex – 20 c' (each end in its own currency)."""
    first, last = money.show(low, table, config), money.show(high, table, config)
    if _same(low, high) or first == last:
        return first
    if money.unit_for(low, table, config) == money.unit_for(high, table, config):
        return f"{first.rsplit(' ', 1)[0]}–{last}"
    return f"{first} – {last}"


def _in_smallest(value: float, table: PriceTable, config: PricingConfig) -> str:
    """The amount in the small display currency (exalted), "" when it is shown in it already
    or the hour has no reliable rate for it."""
    if not config.display:
        return ""
    small = money.Unit(*config.display[0], False)
    if not table.usable(small.name) or money.unit_for(value, table, config).name == small.name:
        return ""
    return money.show(value, table, config, small)


def mark_best(values: list[RowValue]) -> list[RowValue]:
    """Marks the row with the highest total, and every row that shows the same price (1.0.15.48:
    two rewards worth the same are both the best). None when no other priced row is worth
    less: a single reward, or all alike, leaves nothing to choose. A red row (BAD) is never
    best, so an unsure one is best only when no surer row is worth more (the maintainer's decision
    of 2026-12-15)."""
    for v in values:
        v.best = False
    known = [v for v in values if v.low is not None]
    candidates = [v for v in known if v.colour != BAD]
    if not candidates:
        return []
    top = max(candidates, key=lambda v: v.low)
    best = [v for v in candidates if _same(v.low, top.low) or v.text == top.text]
    if len(best) == len(known):
        return []
    for v in best:
        v.best = True
    return best


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1e-12)
