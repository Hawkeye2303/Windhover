"""Showing prices in one currency, converted with Currency Exchange rates (pure, no network).

Rule (decided by the maintainer 2026-12-05, data/pricing.json `display_currencies`): a value
under 1 of the middle currency (Chaos Orb) is shown in the small one (Exalted Orb); from 1
middle up to 1 large (Divine Orb) in the middle one; 1 large and above in the large one
with one decimal. Used for exchange prices, stack values and trade results. Trade listings
in a currency without a known rate are left out of the estimate and marked. From 100 up a
number has no decimals and thousands separators ("11,337 div", v0.38.1, the maintainer's request).
"""
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .prices import PriceTable, PricingConfig
from ..number_format import grouped


def to_primary(amount: float, currency: str, table: PriceTable) -> float | None:
    """An amount of a currency (exchange name) in the table's primary (Divine Orb)."""
    if currency == table.primary:
        return amount
    rate = table.rates.get(currency)   # units of `currency` per 1 primary
    return amount / rate if rate else None


def _number(value: float, large: bool) -> str:
    if round(value, 1) >= 100:   # "11,337 div", never "11337.0 div" (v0.38.1)
        return f"{round(value):,}"
    if large:
        return f"{value:.1f}"
    if value >= 10:
        return str(round(value))
    if value >= 1:
        return f"{value:.1f}".removesuffix(".0")
    return grouped(value, 2)     # 0.012, never 1.2e-02 (v0.68.2)


@dataclass(frozen=True)
class Unit:
    name: str
    label: str
    large: bool


def unit_for(value: float, table: PriceTable, config: PricingConfig) -> Unit:
    """The display currency for a value in the primary currency: the largest one the value
    is at least 1 of, among those with a reliable rate in the hour (`PriceTable.usable`;
    v0.25.1: no thin Divine Orb rate), else the smallest of those. With every rate reliable
    this is the rule above: under 1 chaos in exalted, under 1 divine in chaos, else divine."""
    units = [Unit(name, label, i == 2) for i, (name, label) in enumerate(config.display[:3])]
    usable = [u for u in units if table.usable(u.name)]
    if not usable:   # none of the display currencies has a rate: the primary itself
        return units[-1]
    for unit in reversed(usable):
        converted = table.convert(value, unit.name)
        if converted is not None and converted >= 1:
            return unit
    return usable[0]


def anchor_note(table: PriceTable | None, config: PricingConfig) -> str:
    """'No reliable Divine rate yet: shown in chaos and exalted' when the hour's Divine Orb
    market was missing or thin (a fresh league), else ''."""
    if table is None:
        return ""
    large = config.display[2][0] if len(config.display) > 2 else table.preferred
    if large is None or table.usable(large):
        return ""
    shown = [name for name, _ in reversed(config.display[:2]) if table.usable(name)]
    words = " and ".join(_word(name) for name in shown) or _word(table.primary)
    return f"No reliable {_word(large).title()} rate yet: shown in {words}"


def _word(name: str) -> str:
    """'Exalted Orb' -> 'exalted'."""
    return name.removesuffix(" Orb").casefold()


def rebase(value: float, source: PriceTable, target: PriceTable) -> float | None:
    """A value in `source`'s primary expressed in `target`'s primary, through a rate one of
    the two hours really has (v0.25.1); None when neither links the two anchors. Hours with
    the same anchor need no rate."""
    if source.primary == target.primary:
        return value
    rate = target.rates.get(source.primary)   # units of source's anchor per 1 target's
    if rate:
        return value / rate
    back = source.rates.get(target.primary)   # units of target's anchor per 1 source's
    return value * back if back else None


def show(value: float, table: PriceTable, config: PricingConfig,
         unit: Unit | None = None) -> str:
    """'12 ex', '3.5 c', '1.5 div' for a value in the primary currency."""
    unit = unit or unit_for(value, table, config)
    converted = table.convert(value, unit.name)
    if converted is None:   # no rate for the chosen unit: the primary itself
        return f"{value:.2f} {table.primary}"
    return f"{_number(converted, unit.large)} {unit.label}"


def trade_currency_name(currency: str | None, static_names: Mapping[str, str],
                        config: PricingConfig) -> str | None:
    """Trade-site currency id ('exalted') -> exchange name ('Exalted Orb')."""
    if not currency:
        return None
    return static_names.get(currency) or config.trade_currencies.get(currency)


@dataclass(frozen=True)
class Estimate:
    low: str
    median: str
    high: str
    count: int
    """Listings with a converted price (those without a rate are left out)."""
    left_out: int
    far_lower: int = 0
    far_higher: int = 0
    """Listings far from the median (FAR_FACTOR): left out of low and high, counted."""


FAR_FACTOR = 20.0
"""A listing over 20 times the median (or under a twentieth of it) is "far": kept off the
range and the price strip's scale and counted instead (v0.38.1, the maintainer's request: one
listing at 2 mirrors made "3–9523080 ex")."""


def split_far(values: Iterable[float]) -> tuple[list[float], int, int]:
    """(the values within FAR_FACTOR of their median, how many far lower, far higher)."""
    known = sorted(v for v in values if v is not None and v > 0)
    if len(known) < 3:   # too few to call one of them far
        return known, 0, 0
    median = statistics.median(known)
    kept = [v for v in known if median / FAR_FACTOR <= v <= median * FAR_FACTOR]
    lower = sum(1 for v in known if v < median / FAR_FACTOR)
    return kept, lower, len(known) - len(kept) - lower


def estimate(values: Iterable[float | None], table: PriceTable,
             config: PricingConfig) -> Estimate | None:
    """Low / median / high of converted prices (in the primary), all in the currency the
    median calls for; low and high leave far listings out (split_far), the median doesn't
    need to. None if no listing could be converted."""
    values = list(values)
    known = sorted(v for v in values if v is not None)
    if not known:
        return None
    median = statistics.median(known)
    unit = unit_for(median, table, config)
    kept, lower, higher = split_far(known)
    kept = kept or known
    return Estimate(show(kept[0], table, config, unit), show(median, table, config, unit),
                    show(kept[-1], table, config, unit), len(known),
                    len(values) - len(known), lower, higher)
