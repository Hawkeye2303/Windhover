"""Loot logging per map (v0.51.0, the maintainer's prompt of 2026-12-09; docs/loot.md): the values.

Pure (no Qt, no network, no files): what an item is worth in Divine Orbs at the moment it
was added, worked out from GGG's hourly Currency Exchange data the app already has
(pricing/prices.py `cached_table` and `saved_hours`: never a download for loot).

Every added item and every cost keeps:
- its amount, its price per one in its own currency ("12" "Exalted Orb"; a currency's price
  is 1 of itself),
- the rates of that moment (`Rates`: units of each currency per 1 Divine Orb, and the
  exchange hour they come from),
- its value in div, worked out once and stored.

Totals are sums of the stored values: a later hour's rates never change them. A price
corrected later is converted with the rates stored with the item (`Rates.value_div`), so a
correction never brings in a newer rate either. Only an item stored without any rates (no
exchange data at all when it was added) takes the rates of the moment it is first priced.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

DIVINE = "Divine Orb"
CHAOS = "Chaos Orb"
KINDS = ("currency", "unique", "other")
KIND_TITLES = {"currency": "Currency", "unique": "Uniques", "other": "Other"}
COST_KINDS = ("waystone", "tablets", "other")
"""v0.53.0: 'other' (omens, Sacred Blossoms and the like); a free text in run_costs.kind,
so older versions read it as they read the two before."""
COST_TITLES = {"waystone": "Waystone", "tablets": "Tablets", "other": "Other"}
COST_TIPS = {"waystone": "What the waystone cost", "tablets": "What the tablets cost",
             "other": "Other costs: omens, Sacred Blossoms and the like"}
COST_CURRENCIES = (CHAOS, DIVINE)
"""Costs are entered in chaos or divine, chaos first (v0.53.0, the user's choice); a cost
stored in another currency keeps it, and its field shows that currency too."""


def cost_display(display: Sequence[tuple[str, str]], stored: str | None = None
                 ) -> list[tuple[str, str]]:
    """[(currency, label)] for a cost's chips: chaos, divine, plus a stored cost's own
    currency when it is another one (the labels of the price display, else short names)."""
    labels = dict(display)
    shorts = {CHAOS: "c", DIVINE: "div", "Exalted Orb": "ex"}
    names = list(COST_CURRENCIES) + ([stored] if stored and stored not in COST_CURRENCIES
                                     else [])
    return [(n, labels.get(n) or shorts.get(n) or n) for n in names]


@dataclass(frozen=True)
class Rates:
    """The rates of one moment: units of a currency per 1 Divine Orb, by exchange name,
    and the exchange hour they come from (epoch seconds of the hour's start; None when
    unknown)."""
    per_div: Mapping[str, float]
    hour: int | None = None

    def value_div(self, amount: float, currency: str | None) -> float | None:
        """`amount` of `currency` in div at these rates; None without a rate."""
        if not currency:
            return None
        if currency == DIVINE:
            return float(amount)
        rate = self.per_div.get(currency)
        return amount / rate if rate else None

    def has(self, currency: str) -> bool:
        return currency == DIVINE or bool(self.per_div.get(currency))

    def to_json(self) -> str:
        return json.dumps({"per_div": dict(self.per_div), "hour": self.hour},
                          sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_json(cls, text: str | None) -> "Rates | None":
        if not text:
            return None
        try:
            data = json.loads(text)
            per_div = {str(k): float(v) for k, v in dict(data.get("per_div", {})).items()
                       if float(v) > 0}
            hour = data.get("hour")
            return cls(per_div, int(hour) if hour is not None else None)
        except (TypeError, ValueError, AttributeError):
            return None


def _per_div(table, name: str) -> float | None:
    """Units of `name` per 1 Divine Orb from a PriceTable (rates are per 1 primary)."""
    divine = table.rate_of(DIVINE)
    own = table.rate_of(name)
    if not divine or not own:
        return None
    return own / divine


def table_hour(table) -> int | None:
    """The exchange hour a Currency Exchange table is from (its etag), or None."""
    try:
        return int(table.etag)
    except (TypeError, ValueError, AttributeError):
        return None


def rates_from_table(table, names: Iterable[str]) -> Rates | None:
    """The rates of `names` (the display currencies, a currency item's own name) from one
    hour's table; None when the hour has no Divine Orb rate (a fresh league: no value in div
    can be given then)."""
    if table is None or not table.rate_of(DIVINE):
        return None
    per_div = {}
    for name in names:
        rate = _per_div(table, name)
        if rate:
            per_div[name] = rate
    per_div[DIVINE] = 1.0
    return Rates(per_div, table_hour(table))


@dataclass(frozen=True)
class ExchangeValue:
    """One exchange item's value from the saved hours: div per one, the rates of that
    hour (the display currencies and the item itself) and the hour."""
    unit_div: float
    rates: Rates


def exchange_value(item_id: str, name: str, tables: Sequence, display: Iterable[str]
                   ) -> ExchangeValue | None:
    """The newest saved hour (latest table first, then the saved past hours, newest first)
    in which the item traded and Divine Orb has a rate. Reads only what is in memory or on
    disk: the caller passes the tables (never a download)."""
    display = tuple(display)
    for table in tables:
        if table is None:
            continue
        price = table.by_id.get(item_id) if item_id else None
        if price is None and name:
            price = table.get(name)
        divine = table.rate_of(DIVINE)
        if price is None or not divine or price.value <= 0:
            continue
        unit_div = price.value * divine   # value is in the primary; divine = div per primary
        rates = rates_from_table(table, display)
        per_div = dict(rates.per_div) if rates else {DIVINE: 1.0}
        per_div[name] = 1.0 / unit_div
        return ExchangeValue(unit_div, Rates(per_div, table_hour(table)))
    return None


def latest_rates(tables: Sequence, display: Iterable[str]) -> Rates | None:
    """The display currencies' rates from the newest table that has a Divine Orb rate."""
    display = tuple(display)
    for table in tables:
        rates = rates_from_table(table, display)
        if rates is not None:
            return rates
    return None


# ---- what is shown ----

def short_name(name: str) -> str:
    """'Exalted Orb' -> 'Exalted' for the overlay's short notes."""
    return name.removesuffix(" Orb") if name.endswith(" Orb") else name


def amount_text(amount: float) -> str:
    return f"{amount:,.0f}" if float(amount).is_integer() else f"{amount:,.2f}".rstrip("0")


def div_text(value: float | None, sign: bool = False) -> str:
    """'0.35 div', '2.4 div', '1,234 div'; '' for None. sign: '+0.35 div' / '−0.4 div'."""
    if value is None:
        return ""
    v = abs(value)
    if v >= 99.95:
        number = f"{round(v):,}"
    elif v >= 1:
        number = f"{v:.1f}"
    elif v >= 0.005 or v == 0:
        number = f"{v:.2f}"
    else:
        number = "<0.01"
    prefix = "−" if value < 0 and number not in ("0.00",) else ("+" if sign and value > 0 else "")
    return f"{prefix}{number} div"


def price_text(price: float | None, currency: str | None,
               labels: Mapping[str, str]) -> str:
    """'12 ex', '1.5 div', '' without a price."""
    if price is None or not currency:
        return ""
    label = labels.get(currency, currency)
    return f"{amount_text(round(price, 2))} {label}"


def rate_text(rates: Rates | None, currency: str | None, labels: Mapping[str, str],
              hour_text=None) -> str:
    """'1 div = 387 ex · 14:00'; '' without a rate."""
    if rates is None or not currency:
        return ""
    if currency == DIVINE:
        rate = ""
    else:
        per = rates.per_div.get(currency)
        if not per:
            return ""
        label = labels.get(currency, short_name(currency))
        rate = (f"1 div = {per:,.0f} {label}" if per >= 10 else
                f"1 div = {per:.2f} {label}".replace(".00 ", " "))
    when = hour_text(rates.hour) if hour_text is not None and rates.hour else ""
    return " · ".join(p for p in (rate, when) if p)


@dataclass
class Line:
    """One line of a run's loot as the Runs page shows it: one item, or one currency with
    every addition of it merged (each addition keeps its own frozen value)."""
    kind: str
    name: str
    ids: list[int] = field(default_factory=list)
    amount: float = 0.0
    value_div: float | None = None
    unpriced: int = 0          # additions without a value
    row: Mapping | None = None
    """The item's stored row (the last addition of a currency)."""


def lines(rows: Iterable[Mapping]) -> dict[str, list[Line]]:
    """The stored rows of one run grouped as the Runs page shows them: currency (merged by
    name), uniques and other (one line each), each in the order they were added."""
    out: dict[str, list[Line]] = {k: [] for k in KINDS}
    currency: dict[str, Line] = {}
    for row in rows:
        kind = row["kind"] if row["kind"] in KINDS else "other"
        if kind == "currency":
            line = currency.get(row["name"])
            if line is None:
                line = currency[row["name"]] = Line(kind, row["name"])
                out[kind].append(line)
        else:
            line = Line(kind, row["name"])
            out[kind].append(line)
        line.ids.append(int(row["id"]))
        line.amount += float(row["amount"])
        line.row = row
        if row["value_div"] is None:
            line.unpriced += 1
        else:
            line.value_div = (line.value_div or 0.0) + float(row["value_div"])
    return out


@dataclass(frozen=True)
class Totals:
    """Revenue (the loot's value), costs and profit in div for one run or a set of runs.
    A run counts when it has loot or costs (v0.52.0: a map with costs and nothing found
    yet shows its loss); a run with neither shows nothing, not zero (the maintainer's rule)."""
    loot: float | None = None
    costs: float | None = None
    runs: int = 0

    @property
    def revenue(self) -> float | None:
        return self.loot

    @property
    def profit(self) -> float | None:
        if self.loot is None and self.costs is None:
            return None
        return (self.loot or 0.0) - (self.costs or 0.0)


def run_totals(loot_values: Iterable[float | None], cost_values: Iterable[float | None]
               ) -> Totals:
    """One run: the sum of its items' stored values (None without any item) and of its
    costs' stored values (None without any cost with a value)."""
    loot = list(loot_values)
    costs = [c for c in cost_values if c is not None]
    if not loot and not costs:
        return Totals()
    return Totals(sum(v for v in loot if v is not None) if loot else None,
                  sum(costs) if costs else None, 1)


def add_totals(parts: Iterable[Totals]) -> Totals:
    loot = costs = None
    runs = 0
    for t in parts:
        if t.loot is None and t.costs is None:
            continue
        runs += t.runs
        if t.loot is not None:
            loot = (loot or 0.0) + t.loot
        if t.costs is not None:
            costs = (costs or 0.0) + t.costs
    return Totals(loot, costs, runs)


def money_parts(t: Totals) -> list[tuple[str, str]]:
    """[(text, tone)]: 'revenue 3.2 div', 'costs 0.40 div' ('bad'), 'profit +2.8 div'
    ('good' or 'bad' by its sign); [] without loot or costs. Each only when there is one."""
    if t.loot is None and t.costs is None:
        return []
    parts = []
    if t.loot is not None:
        parts.append((f"revenue {div_text(t.loot)}", ""))
    if t.costs:
        parts.append((f"costs {div_text(t.costs)}", "bad"))
    profit = t.profit
    parts.append((f"profit {div_text(profit, sign=True)}", profit_tone(profit)))
    return parts


def profit_tone(profit: float | None) -> str:
    if profit is None or abs(profit) < 0.005:
        return "muted"
    return "good" if profit > 0 else "bad"


def totals_text(t: Totals) -> str:
    """'revenue 3.2 div · costs 0.40 div · profit +2.8 div'; '' without loot or costs."""
    return " · ".join(text for text, _tone in money_parts(t))


def classify(item, exchange_known: bool) -> str:
    """'currency' for anything traded on the Currency Exchange (its stack goes to the
    currency window), 'unique' for an identified unique (priced by its name), else 'other'."""
    if exchange_known:
        return "currency"
    if item.rarity == "Unique" and item.name and "unidentified" not in item.flags:
        return "unique"
    return "other"


# ---- corrections on the Runs page ----

def currency_total_changes(rows: Sequence[Mapping], new_total: float
                           ) -> list[tuple[int, float]]:
    """A merged currency line's total changed to `new_total`: what each addition becomes,
    as (id, new amount; 0 = removed). More: the newest addition grows. Less: the newest
    additions shrink first (each keeps its own rates, so the older values stay)."""
    rows = sorted(rows, key=lambda r: int(r["id"]))
    if not rows:
        return []
    delta = float(new_total) - sum(float(r["amount"]) for r in rows)
    if abs(delta) < 1e-9:
        return []
    if delta > 0:
        last = rows[-1]
        return [(int(last["id"]), float(last["amount"]) + delta)]
    changes = []
    for row in reversed(rows):
        if delta >= -1e-9:
            break
        amount = float(row["amount"])
        take = min(amount, -delta)
        changes.append((int(row["id"]), amount - take))
        delta += take
    return changes


def repriced(row: Mapping, amount: float, price: float | None, currency: str | None,
             now: Rates | None) -> dict:
    """The stored fields of an item after its amount or price was corrected: converted at
    the item's own stored rates (never a newer hour's); only an item stored without rates
    takes `now`, the rates of the moment it is first priced. A currency's price stays 1 of
    itself."""
    if row["kind"] == "currency":
        price, currency = 1.0, row["name"]
    rates = Rates.from_json(row["rates"])
    if rates is None and price is not None:
        rates = now
    value = None
    if price is not None and currency:
        value = (float(price) * amount if currency == DIVINE else
                 rates.value_div(float(price) * amount, currency) if rates else None)
    return {"amount": float(amount), "price": price, "currency": currency,
            "rates": rates.to_json() if rates else None,
            "rate_hour": rates.hour if rates else None, "value_div": value}


def cost_fields(old: Mapping | None, amount: float, currency: str, now: Rates | None) -> dict:
    """A run cost set or corrected: the rates stored with the cost when there are any
    (frozen like an item's), else the rates of now."""
    rates = Rates.from_json(old["rates"]) if old is not None else None
    if rates is None or not rates.has(currency):
        rates = now
    value = (float(amount) if currency == DIVINE else
             rates.value_div(float(amount), currency) if rates else None)
    return {"amount": float(amount), "currency": currency,
            "rates": rates.to_json() if rates else None,
            "rate_hour": rates.hour if rates else None, "value_div": value}
