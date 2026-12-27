"""Prices of currency and other stackables, cached locally (CLAUDE.md 4 'Loot logging').

Two interchangeable sources, chosen in data/pricing.json ("source"):
- GGG's official public Currency Exchange history (the default): hourly digests of all
  markets, verified against a real response (tests/fixtures/pricing/cx_digest_real.json);
  item names from data/currency_names.json (tools/update_currency_names.py);
- poe.ninja's public PoE2 economy data: the exchange overview per category (verified
  against recorded responses). Disabled: poe.ninja asks desktop apps to go through their
  own backend and this project runs only on the laptop, so it is not used. poe.ninja is
  not an allowed host (http.ALLOWED_HOSTS).

Network use is on demand only: a table is (re)loaded when a lookup needs it and it is
older than `refresh_minutes`. There are no timers and no background refreshes. Each
loaded table is also saved under userdata/ so a restart or a failed refresh can use the
last good copy (shown as stale with its age, up to `keep_stale_hours`). Values are
estimates: every price carries the traded volume, and thinly traded items are flagged.
"""
import json
import math
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from ..config.paths import DATA_DIR
from .http import HttpError, Transport, agent_for
from .ratelimit import Limit, RateLimited, RateLimiter, parse_limit_text

PRICING_FILE = DATA_DIR / "pricing.json"
SOURCES = ("poe.ninja", "currency-exchange")
CX_TABLE = "CurrencyExchange"
NINJA_LIMITS = (Limit(10, 60, 0),)
"""Our own ceiling for poe.ninja (it publishes no limit): at most 9 requests a minute."""
CX_LIMITS = (Limit(1, 1, 0),)
"""Default for the Currency Exchange host (it publishes no limit; static hourly files on a
CDN): with the limiter's margin, one download every 2 s (decided by the maintainer 2026-12-05).
data/pricing.json `currency-exchange.rate_limit` overrides it."""
MAX_WAIT = 8.0
MAX_HOURS = 24
"""Past-hour tables kept in memory per league (the look-back covers at most 24 h)."""
MAX_TABLES = 32
"""Price tables kept in memory (each is a few hundred items)."""


class PriceError(Exception):
    """No usable price data (network/HTTP problem and no saved copy, or bad response)."""


NO_EXCHANGE_DATA = "No exchange data for this league yet."


class NoExchangeData(PriceError):
    """The league had no Currency Exchange market at all in the hours looked at (a league
    that hasn't started trading yet, or a name the exchange doesn't use; v0.25.2)."""

    def __init__(self, message: str = NO_EXCHANGE_DATA):
        super().__init__(message)


class ExchangeGap(PriceError):
    """The look-back stopped at hours without any market for the league (an exchange
    outage, realms down) before the item was found (v0.25.2)."""

    def __init__(self, looked: int, empty: int):
        super().__init__(f"not traded in the last {looked} hours, and the {empty} oldest of "
                         f"those had no exchange trades at all for this league, so it "
                         f"looked no further.")
        self.looked, self.empty = looked, empty


@dataclass(frozen=True)
class PricingConfig:
    source: str
    refresh_minutes: float
    keep_stale_hours: float
    low_volume_units: float
    ninja_exchange_url: str
    ninja_types: tuple[str, ...]
    ninja_type_labels: Mapping[str, str]
    cx_url: str
    cx_reference: str
    cx_names: Mapping[str, str]
    """Base item id -> English name (data/currency_names.json)."""
    cx_rate_limit: str = "1:1:0"
    """'hits:period:restriction' for the exchange host (our own ceiling)."""
    lookback_hours: int = 24
    """On a miss in the last complete hour, look back hour by hour this far (one press)."""
    display: tuple[tuple[str, str], ...] = (("Exalted Orb", "ex"), ("Chaos Orb", "c"),
                                            ("Divine Orb", "div"))
    """(exchange name, label) of the small / middle / large display currency."""
    trade_currencies: Mapping[str, str] = field(default_factory=dict)
    """Trade-site currency id -> exchange name, used when /data/static isn't downloaded."""
    cx_anchors: tuple[str, ...] = ()
    """Exchange ids every price may be measured in, in order of preference (Divine Orb,
    Exalted Orb, Chaos Orb): the first with a usable market in the hour is that hour's
    anchor (v0.25.1). Empty: always `cx_reference`."""
    lookback_stop_empty: int = 2
    """The look-back stops after this many hours in a row without a single market for the
    league (the latest hour counts; v0.25.2)."""

    @classmethod
    def from_file(cls, path: Path = PRICING_FILE,
                  names_path: Path | None = None) -> "PricingConfig":
        """names_path: the names file in use (default: data/currency_names.json)."""
        data = json.loads(path.read_text(encoding="utf-8"))
        ninja, cx = data["poe.ninja"], data["currency-exchange"]
        if data["source"] not in SOURCES:
            raise ValueError(f"pricing.json: unknown source {data['source']!r}")
        names_file = names_path or path.parent / cx["names_file"]
        try:
            names = json.loads(names_file.read_text(encoding="utf-8"))["names"]
        except FileNotFoundError:   # not generated yet (a source copy without it, 1.0.1.46:
            names = {}              # tools/generate_game_data.py); the installer always has it
        display = data.get("display_currencies", {})
        return cls(data["source"], float(data["refresh_minutes"]),
                   float(data["keep_stale_hours"]), float(data["low_volume_units"]),
                   ninja["exchange_url"], tuple(ninja["exchange_types"]),
                   dict(ninja.get("type_labels", {})), cx["url"], cx["reference"], names,
                   cx.get("rate_limit", "1:1:0"), int(cx.get("lookback_hours", 24)),
                   tuple((d["name"], d["label"]) for d in display.get("order", ()))
                   or cls.display,
                   {k: v for k, v in data.get("trade_currencies", {}).items()
                    if not k.startswith("_")},
                   tuple(cx.get("anchors", ())),
                   max(1, int(cx.get("lookback_stop_after_empty_hours", 2))))


@dataclass(frozen=True)
class PairPrice:
    """One market an item traded in during the hour (Currency Exchange, 1.0.0.42)."""
    other: str
    """The exchange id it was traded against."""
    units: float
    """Units of the item traded in this market."""
    rate: float
    """Units of `other` per 1 item, volume-weighted over the hour."""
    value: float | None
    """One item in the table's primary through this market; None: `other` has no base
    rate that hour, so the market wasn't counted."""
    far: bool = False
    """Counted, but this many times off the price (FAR_OFF): named in the hover text."""


@dataclass(frozen=True)
class ItemPrice:
    name: str
    value: float
    """In the table's `primary` currency."""
    volume_units: float | None
    """How many of this item were traded in the source's window (None: unknown)."""
    low_volume: bool
    low: float | None = None
    high: float | None = None
    """Range of the traded ratios, in `primary` (Currency Exchange only; since 1.0.0.42
    over the markets counted and not far off)."""
    pairs: tuple[PairPrice, ...] = ()
    """Currency Exchange (1.0.0.42): every market the item traded in, busiest first."""
    via: str | None = None
    """Currency Exchange: priced through this item, because none of its markets was against
    a currency with a base rate (the rule before 1.0.0.42, kept as the last resort)."""


@dataclass
class PriceTable:
    source: str
    league: str
    category: str
    primary: str
    """Name of the currency values are in, e.g. "Divine Orb"."""
    rates: dict[str, float]
    """Units of a currency per 1 primary, by name, e.g. {"Exalted Orb": 387.3}."""
    prices: dict[str, ItemPrice]
    """By lower-cased item name."""
    fetched_at: float
    """Wall-clock time (epoch s) the data was last confirmed current."""
    etag: str | None = None
    raw: Any = field(default=None, repr=False)
    by_id: dict[str, ItemPrice] = field(default_factory=dict)
    """Currency Exchange: every traded item by its exchange id, named or not (uncut gems
    are per level and have no name in currency_names.json)."""
    markets: dict[str, dict[str, tuple[float, float, float | None, float | None]]] = field(
        default_factory=dict, repr=False)
    """Currency Exchange: markets[x][y] = (units of x traded, units of y traded, lowest and
    highest completed trade ratio as units of y per 1 x) for every pair traded that hour,
    both directions. Used by the exchange window (pricing/exchange_rates.py)."""
    anchor_id: str | None = None
    """Currency Exchange: the id every value is measured in (`primary` is its name)."""
    preferred: str | None = None
    """The name of the anchor wanted when its market is usable (Divine Orb); `primary`
    differs from it when that hour had no usable Divine Orb market (v0.25.1)."""
    reliable: frozenset[str] | None = None
    """Names whose rate comes from a market that isn't thin (and `primary`); None = every
    rate (poe.ninja). Display currencies are chosen among these (pricing/money.py)."""

    def get(self, name: str) -> ItemPrice | None:
        return self.prices.get(name.casefold())

    def usable(self, name: str) -> bool:
        """A reliable rate to show values in this currency (the anchor always is)."""
        if name == self.primary:
            return True
        if name not in self.rates:
            return False
        return self.reliable is None or name in self.reliable

    def rate_of(self, name: str) -> float | None:
        """Units of `name` per 1 primary, from this hour's data (1 for the primary)."""
        return 1.0 if name == self.primary else self.rates.get(name)

    def convert(self, value: float, currency: str) -> float | None:
        """A value in `primary` expressed in another currency (by name), if its rate is known."""
        if currency == self.primary:
            return value
        rate = self.rates.get(currency)
        return value * rate if rate else None


@dataclass(frozen=True)
class PriceResult:
    price: ItemPrice
    table: PriceTable
    age_seconds: float
    stale: bool
    """True when a refresh failed and an older saved copy is used."""

    def value_in(self, currency: str) -> float | None:
        return self.table.convert(self.price.value, currency)

    def total(self, stack_size: int, currency: str | None = None) -> float | None:
        """Price × stack size, in `primary` or the given currency."""
        value = self.price.value if currency is None else self.value_in(currency)
        return None if value is None else value * max(1, stack_size)


# ---- parsing ----

def _thin(volume_units: float | None, low_volume_units: float) -> bool:
    return volume_units is None or volume_units < low_volume_units


def parse_ninja_exchange(data: Mapping, league: str, category: str,
                         low_volume_units: float) -> PriceTable:
    """poe.ninja /poe2/api/economy/exchange/current/overview response -> PriceTable.

    lines[].primaryValue is the price in core.primary (e.g. 1 Chaos Orb = 0.088 divine);
    core.rates[x] is units of currency x per 1 primary; names come from items[] (and
    core.items for the reference currencies). volumePrimaryValue is volume in primary,
    so units traded = volumePrimaryValue / primaryValue."""
    try:
        core = data["core"]
        names = {i["id"]: i["name"] for i in [*core.get("items", []), *data.get("items", [])]}
        primary_id = core["primary"]
        primary = names.get(primary_id, primary_id)
        rates = {names.get(k, k): float(v) for k, v in core.get("rates", {}).items() if v}
        prices = {}
        for line in data["lines"]:
            name = names.get(line["id"])
            value = line.get("primaryValue")
            if name is None or not value or value <= 0:
                continue
            volume = line.get("volumePrimaryValue")
            units = volume / value if volume is not None else None
            prices[name.casefold()] = ItemPrice(name, float(value), units,
                                                _thin(units, low_volume_units))
    except (KeyError, TypeError, ValueError) as exc:
        raise PriceError(f"poe.ninja {category}: unexpected response ({exc!r})") from exc
    return PriceTable("poe.ninja", league, category, primary, rates, prices, 0.0)


def _ratio(market: Mapping, field_name: str, x: str, y: str) -> float | None:
    """Units of y per 1 x in one of a market's ratio fields ({x: a, y: b} = a x for b y)."""
    r = market.get(field_name) or {}
    rx, ry = r.get(x) or 0, r.get(y) or 0
    return ry / rx if rx > 0 and ry > 0 else None


FAR_OFF = 1.5
"""A counted market whose price is at least this many times above or below the item's
price is named in the hover text ("2 traded at 1 div ignored")."""


def weighted_median(points: Iterable[tuple[float, float]]) -> float | None:
    """(value, weight) -> the median by weight: the value where half the weight lies on
    each side; exactly half on each side: the middle of the two values there."""
    points = sorted((v, w) for v, w in points if w > 0)
    if not points:
        return None
    total = sum(w for _v, w in points)
    half, run = total / 2, 0.0
    for i, (value, weight) in enumerate(points):
        run += weight
        if abs(run - half) <= total * 1e-12 and i + 1 < len(points):
            return (value + points[i + 1][0]) / 2
        if run > half:
            return value
    return points[-1][0]


def price_from_pairs(markets: Mapping[str, tuple[float, float, list[float]]],
                     base_values: Mapping[str, float], far_off: float = FAR_OFF
                     ) -> tuple[float | None, float | None, float | None, tuple[PairPrice, ...]]:
    """An item's price from every market it traded in that hour (1.0.0.42, the maintainer's rule):
    each market's volume-weighted rate is converted to the primary with the hour's base
    rate of the currency on the other side; the price is the median weighted by the units
    of the item traded. A market against something without a base rate isn't counted.
    markets: other id -> (units of the item, units of other, trade ratios as other per 1
    item). Returns (price, low, high, pairs busiest first); the range covers the counted
    markets that aren't far off."""
    pairs = []
    for other, (vx, vy, _ratios) in markets.items():
        base = base_values.get(other)
        pairs.append((other, vx, vy / vx, vy / vx * base if base else None))
    value = weighted_median((v, units) for _o, units, _r, v in pairs if v is not None)
    found, lows, highs = [], [], []
    for other, units, rate, v in sorted(pairs, key=lambda p: -p[1]):
        far = bool(value and v is not None and max(v / value, value / v) >= far_off)
        found.append(PairPrice(other, units, rate, v, far))
        if v is not None and not far:
            ratios = markets[other][2]
            base = base_values[other]
            lows.append((min(ratios) if ratios else rate) * base)
            highs.append((max(ratios) if ratios else rate) * base)
    return (value, min(lows) if lows else None, max(highs) if highs else None,
            tuple(found))


def choose_anchor(units: Mapping[str, float], anchors: Sequence[str],
                  low_volume_units: float) -> str:
    """The first anchor with a usable market in the hour (at least `low_volume_units`
    traded), else the first traded at all (thin), else the first (an empty hour)."""
    for anchor in anchors:
        if units.get(anchor, 0.0) >= low_volume_units:
            return anchor
    return next((a for a in anchors if units.get(a, 0.0) > 0), anchors[0])


def parse_currency_exchange(data: Mapping, league: str, reference: str,
                            names: Mapping[str, str], low_volume_units: float,
                            anchors: Sequence[str] = (), far_off: float = FAR_OFF) -> PriceTable:
    """GGG Currency Exchange hourly digest -> PriceTable for one league.

    Verified with a real digest (2026-12-05): markets[] of all leagues, each with
    market_pair [x, y], volume_traded {x: amount of x, y: amount of y} and the hour's
    lowest/highest trade ratios {x: a, y: b} (a of x traded for b of y). Markets with no
    trades have zero volume (and zero ratios) and are skipped.
    - Base rates (1.0.0.42): the anchor is 1; each other currency of `anchors` (Exalted,
      then Chaos) is priced like any item below, from its markets against the bases
      already known (Exalted: its Divine market).
    - Price of any other item (1.0.0.42, the maintainer's rule; before, the market against the
      reference alone decided, so 2 sold at 1 div outweighed 300 at 1 ex): every market it
      traded in against a base, each converted with that base's rate, and the median
      weighted by the units of the item traded (`price_from_pairs`). Markets against
      anything else aren't counted (and are listed in `pairs` with no value).
    - Range = the lowest and highest trade ratio of the markets counted, far-off ones left
      out.
    - An item with no market against a base is priced through the other item with the
      largest traded value (one hop, `via`; the rule before 1.0.0.42).
    Ids without a name in data/currency_names.json are only in `by_id`.
    - The anchor (v0.25.1): `reference` (Divine Orb) when it traded at least
      `low_volume_units` that hour, else the next of `anchors` that did (Exalted Orb, then
      Chaos Orb; a fresh league's first hours), else the first traded at all. Every value of
      the table is in the anchor; nothing is converted with a rate the hour doesn't have."""
    markets: dict[str, dict[str, tuple[float, float, list[float]]]] = {}
    units: dict[str, float] = {}
    try:
        for market in data["markets"]:
            if market.get("league") != league:
                continue
            a, b = market["market_pair"]
            vol = market["volume_traded"]
            va, vb = float(vol.get(a) or 0), float(vol.get(b) or 0)
            if va <= 0 or vb <= 0:
                continue
            units[a] = units.get(a, 0.0) + va
            units[b] = units.get(b, 0.0) + vb
            for x, y, vx, vy in ((a, b, va, vb), (b, a, vb, va)):
                ratios = [r for r in (_ratio(market, "lowest_ratio", x, y),
                                      _ratio(market, "highest_ratio", x, y)) if r]
                old = markets.setdefault(x, {}).get(y, (0.0, 0.0, []))
                markets[x][y] = (old[0] + vx, old[1] + vy, old[2] + ratios)
    except (KeyError, TypeError, ValueError) as exc:
        raise PriceError(f"Currency Exchange: unexpected response ({exc!r})") from exc

    order = list(dict.fromkeys([reference, *anchors]))
    anchor = choose_anchor(units, order, low_volume_units)
    found: dict[str, tuple] = {anchor: (1.0, 1.0, 1.0, (), None)}
    bases = {anchor: 1.0}
    for b in order:                                      # the hour's base rates
        if b in bases or b not in markets:
            continue
        known = {y: m for y, m in markets[b].items() if y in bases}
        value, low, high, pairs = price_from_pairs(known, bases, far_off)
        if value:
            bases[b] = value
            found[b] = (value, low, high, pairs, None)
    for x, others in markets.items():                    # every market against a base
        if x in found:
            continue
        value, low, high, pairs = price_from_pairs(others, bases, far_off)
        if value:
            found[x] = (value, low, high, pairs, None)
    for x, others in markets.items():                    # none: one hop, the busiest bridge
        if x in found:
            continue
        bridges = [(vy * found[y][0], y) for y, (vx, vy, _) in others.items() if y in found]
        if bridges:
            y = max(bridges)[1]
            vx, vy, ratios = others[y]
            value_y = found[y][0]
            pairs = tuple(PairPrice(o, ux, uy / ux, None) for o, (ux, uy, _r) in
                          sorted(others.items(), key=lambda kv: -kv[1][0]))
            found[x] = (vy / vx * value_y, min(ratios) * value_y if ratios else None,
                        max(ratios) * value_y if ratios else None, pairs, y)
    primary = names.get(anchor, anchor)
    prices, rates, by_id, reliable = {}, {}, {}, {primary}
    for x, (v, low, high, pairs, via) in found.items():
        if v <= 0:
            continue
        name = names.get(x)
        u = units.get(x)
        price = ItemPrice(name or x, v, u, _thin(u, low_volume_units), low, high, pairs, via)
        by_id[x] = price
        if name is not None:
            prices[name.casefold()] = price
            rates[name] = 1.0 / v
            if not price.low_volume:
                reliable.add(name)
    pairs = {x: {y: (vx, vy, min(r) if r else None, max(r) if r else None)
                 for y, (vx, vy, r) in others.items()} for x, others in markets.items()}
    return PriceTable("currency-exchange", league, CX_TABLE, primary, rates, prices, 0.0,
                      by_id=by_id, markets=pairs, anchor_id=anchor,
                      preferred=names.get(reference, reference), reliable=frozenset(reliable))


# ---- the cache ----

class PriceCache:
    """Loads price tables on demand, keeps them in memory and on disk, and looks up items.

    Thread-safe. Two locks (1.0.1.39, the audit's finding 5: the UI thread's
    `cached_table` waited for a whole download): `_lock` guards the tables in memory and
    their disk copies and is never held across a network request, so `cached_table` and
    `saved_hours` (the UI thread) return the last good data at once; `_fetch_lock`
    serialises the downloads (one at a time, the rate limiter's pace, no table fetched twice
    by two workers). Order: `_fetch_lock` before `_lock`, never the other way. Downloads are
    meant to run on a worker thread started by a price check or loot log, never a timer."""

    def __init__(self, config: PricingConfig, transport: Transport,
                 user_agent: Callable[[], str], cache_dir: Path | None = None,
                 clock: Callable[[], float] = time.time,
                 limiter: RateLimiter | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 monotonic: Callable[[], float] = time.monotonic):
        """clock: wall time, for table ages; monotonic: for rate-limit waits."""
        self.config = config
        self.transport = transport
        self.user_agent = user_agent
        self.cache_dir = cache_dir
        self.clock = clock
        self.sleep = sleep
        self.limiter = limiter or RateLimiter(
            {"ninja": NINJA_LIMITS, "cx": parse_limit_text(config.cx_rate_limit) or CX_LIMITS},
            clock=monotonic)
        self._tables: dict[tuple[str, str, str], PriceTable] = {}
        self._hours: dict[tuple[str, int], PriceTable] = {}
        """(league, hour) -> a past hour's table, for the look-back (parsed, no raw data)."""
        self._lock = threading.Lock()
        """Guards _tables, _hours and the disk copies; never held during a download."""
        self._fetch_lock = threading.Lock()
        """One download at a time (taken before _lock, never inside it)."""

    # public

    def lookup(self, name: str, league: str, categories: Iterable[str] | None = None,
               *, on_wait: Callable[[float], None] | None = None) -> PriceResult | None:
        """The price of an item by its exact English name, or None if no table lists it.

        poe.ninja: `categories` are overview types to search in order (default: all, from
        data/pricing.json); each is loaded only if needed and not cached. Raises PriceError
        only when a needed table can't be loaded at all."""
        if not league:
            raise PriceError("No league chosen: set the league in Settings.")
        if self.config.source == "currency-exchange":
            cats: Iterable[str] = (CX_TABLE,)
        else:
            cats = categories if categories is not None else self.config.ninja_types
        errors = []
        for category in cats:
            try:
                table, stale = self.table(league, category, on_wait=on_wait)
            except PriceError as exc:
                errors.append(str(exc))
                continue
            price = table.get(name)
            if price is not None:
                age = max(0.0, self.clock() - table.fetched_at)
                return PriceResult(price, table, age, stale)
        if errors:
            raise PriceError(errors[0])
        return None

    def exchange_price(self, item_id: str, league: str, *,
                       on_wait: Callable[[float], None] | None = None,
                       on_progress: Callable[[int, int], None] | None = None
                       ) -> PriceResult | None:
        """The Currency Exchange price of one item by its exchange id, for one key press.

        Looks in the last complete hour first; on a miss, goes back one hour at a time until
        the item traded or `lookback_hours` are covered (decided by the maintainer 2026-12-05).
        Each past hour is downloaded at most once (kept on disk for keep_stale_hours, only
        this league's markets) at the exchange host's pace; on_progress(done, total) is
        called before each one. None = no trade in that time. The result's table is the hour
        it was found in; its age is counted from the end of that hour.

        Stops after `lookback_stop_empty` hours in a row without a single market for the
        league, counting the latest hour (v0.25.2: a league that hasn't started trading yet
        isn't looked back through for 24 downloads). When no hour looked at had any market:
        NoExchangeData; when it stopped there after hours with markets: ExchangeGap."""
        if not league:
            raise PriceError("No league chosen: set the league in Settings.")
        latest, stale = self.table(league, CX_TABLE, on_wait=on_wait)
        price = latest.by_id.get(item_id)
        if price is not None:
            return PriceResult(price, latest, max(0.0, self.clock() - latest.fetched_at), stale)
        try:
            newest = int(latest.etag)
        except (TypeError, ValueError):
            return None
        total = max(0, self.config.lookback_hours - 1)
        stop = self.config.lookback_stop_empty
        empty_run = 0 if latest.markets else 1
        any_market = bool(latest.markets)
        looked = 1
        for back in range(1, total + 1):
            if empty_run >= stop:
                break
            looked += 1
            hour = newest - back * 3600
            if on_progress is not None:
                on_progress(back, total)
            table = self._hour_table(league, hour, on_wait)
            price = table.by_id.get(item_id)
            if price is not None:
                return PriceResult(price, table, max(0.0, self.clock() - (hour + 3600)), False)
            if table.markets:
                empty_run, any_market = 0, True
            else:
                empty_run += 1
        if not any_market:
            raise NoExchangeData()
        if empty_run >= stop:
            raise ExchangeGap(looked, empty_run)
        return None

    def _hour_table(self, league: str, hour: int, on_wait) -> PriceTable:
        """One past hour's table: from memory, the disk copy, or one download (made
        without holding _lock: see the class)."""
        key = (league, hour)
        disk_key = (self.config.source, league, f"hours/{hour}")

        def known() -> PriceTable | None:   # under _lock
            table = self._hours.get(key)
            if table is None:
                table = self._load_hour(disk_key)
                if table is not None:
                    self._keep_hour(key, table)
            return table

        with self._lock:
            table = known()
        if table is not None:
            return table
        with self._fetch_lock:
            with self._lock:     # another worker may have downloaded it meanwhile
                table = known()
            if table is not None:
                return table
            table = self._fetch_hour(league, hour, on_wait)      # the network: no _lock
            with self._lock:
                self._save(disk_key, table)
                table.raw = None
                self._keep_hour(key, table)
            return table

    def _keep_hour(self, key, table: PriceTable) -> None:
        """Remember a past hour in memory, dropping old and surplus ones (under _lock)."""
        self._hours[key] = table
        limit = self.clock() - self.config.keep_stale_hours * 3600
        for old in [k for k in self._hours if k[1] + 3600 < limit]:
            del self._hours[old]
        while len(self._hours) > MAX_HOURS:
            del self._hours[min(self._hours, key=lambda k: k[1])]

    def cached_table(self, league: str) -> PriceTable | None:
        """The latest Currency Exchange table from memory or the disk copy, never downloaded
        (None when there is none younger than keep_stale_hours)."""
        key = (self.config.source, league, CX_TABLE)
        with self._lock:
            return self._tables.get(key) or self._load_saved(key)

    def needs_download(self, league: str) -> bool:
        """Whether `table` would ask the exchange host now: the last full hour isn't here yet."""
        table = self.cached_table(league)
        if table is None:
            return True
        hour = math.floor(self.clock() / 3600) * 3600 - 3600
        return (self.clock() - table.fetched_at >= self.config.refresh_minutes * 60
                and table.etag != str(hour))

    def saved_hours(self, league: str) -> list[PriceTable]:
        """Past hours already in memory or on disk (from earlier look-backs), newest first;
        never downloads. Hours older than keep_stale_hours are left out."""
        limit = self.clock() - self.config.keep_stale_hours * 3600
        with self._lock:
            hours = {h: t for (lg, h), t in self._hours.items() if lg == league}
            base = self._path((self.config.source, league, "hours/0"))
            if base is not None and base.parent.is_dir():
                for path in base.parent.glob("hours_*.json"):
                    try:
                        hour = int(path.stem.removeprefix("hours_"))
                    except ValueError:
                        continue
                    if hour in hours or hour + 3600 < limit:
                        continue
                    table = self._load_hour((self.config.source, league, f"hours/{hour}"))
                    if table is not None:
                        hours[hour] = self._hours[(league, hour)] = table
            while len(self._hours) > MAX_HOURS:
                del self._hours[min(self._hours, key=lambda k: k[1])]
            return [hours[h] for h in sorted(hours, reverse=True) if h + 3600 >= limit]

    def _load_hour(self, key) -> PriceTable | None:
        path = self._path(key)
        if path is None or not path.is_file():
            return None
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            table = self._parse(key[0], key[1], CX_TABLE, saved["data"])
        except (OSError, ValueError, KeyError, PriceError):
            return None
        table.fetched_at = float(saved.get("fetched_at", 0))
        table.etag = saved.get("etag")
        return table

    def _fetch_hour(self, league: str, hour: int, on_wait) -> PriceTable:
        try:
            self.limiter.acquire("cx", MAX_WAIT, sleep=self.sleep, on_wait=on_wait)
        except RateLimited as exc:
            raise PriceError(f"currency-exchange: {exc}") from exc
        headers = {"User-Agent": self.user_agent(), "Accept": "application/json"}
        try:
            resp = self.transport.send("GET", f"{self.config.cx_url}/{hour}", headers, None)
        except HttpError as exc:
            raise PriceError(f"currency-exchange: {exc}") from exc
        self.limiter.update("cx", resp.status, resp.headers)
        if resp.status != 200:
            raise PriceError(f"currency-exchange hour {hour}: HTTP {resp.status}")
        try:
            raw = resp.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise PriceError("currency-exchange: response is not JSON") from exc
        raw = {"next_change_id": raw.get("next_change_id"),
               "markets": [m for m in raw.get("markets", []) if m.get("league") == league]}
        table = self._parse("currency-exchange", league, CX_TABLE, raw)
        table.fetched_at = self.clock()
        table.etag = str(hour)
        table.raw = raw
        return table

    def table(self, league: str, category: str, *,
              on_wait: Callable[[float], None] | None = None) -> tuple[PriceTable, bool]:
        """(table, stale): a fresh table, loading it if needed; on failure the last good copy.
        The download runs without holding _lock (see the class)."""
        key = (self.config.source, league, category)

        def current():   # under _lock: (the table known now, fresh enough?)
            table = self._tables.get(key) or self._load_saved(key)
            fresh = (table is not None
                     and self.clock() - table.fetched_at < self.config.refresh_minutes * 60)
            return table, fresh

        with self._lock:
            table, fresh = current()
        if fresh:
            return table, False
        with self._fetch_lock:
            with self._lock:     # another worker may have downloaded it meanwhile
                table, fresh = current()
            if fresh:
                return table, False
            now = self.clock()
            try:
                table = self._fetch(key, table, on_wait)          # the network: no _lock
            except PriceError:
                if table is not None and now - table.fetched_at < self.config.keep_stale_hours * 3600:
                    return table, True
                raise
            with self._lock:
                self._tables[key] = table
                self._forget_old(now)
                if table.raw is not None:   # new data (not a 304 / same hour): the disk copy
                    self._save(key, table)
                    if source_hour := self._cx_hour(key, table):
                        # also kept as a past hour, so a later look-back never downloads it
                        # again (v0.25.2; before, the hour that had been the latest was)
                        self._save((key[0], league, f"hours/{source_hour}"), table)
                        self._hours[(league, source_hour)] = table
                    table.raw = None        # only needed for the disk copy
            return table, False

    @staticmethod
    def _cx_hour(key, table: PriceTable) -> int | None:
        """The hour of a freshly downloaded latest Currency Exchange table, else None."""
        if key[0] != "currency-exchange" or key[2] != CX_TABLE:
            return None
        try:
            return int(table.etag)
        except (TypeError, ValueError):
            return None

    def _forget_old(self, now: float) -> None:
        """Keep memory bounded: drop tables past keep_stale_hours, then the oldest beyond
        MAX_TABLES (one league's categories fit with room to spare)."""
        limit = now - self.config.keep_stale_hours * 3600
        for key in [k for k, t in self._tables.items() if t.fetched_at < limit]:
            del self._tables[key]
        while len(self._tables) > MAX_TABLES:
            del self._tables[min(self._tables, key=lambda k: self._tables[k].fetched_at)]

    # network

    def _fetch(self, key, old: PriceTable | None, on_wait) -> PriceTable:
        source, league, category = key
        version = None   # Currency Exchange: the digest's hour (a past hour never changes)
        if source == "poe.ninja":
            kind = "ninja"
            url = f"{self.config.ninja_exchange_url}?" + urlencode(
                {"league": league, "type": category}, quote_via=quote)
        else:
            kind = "cx"
            hour = math.floor(self.clock() / 3600) * 3600 - 3600   # last complete hour
            version = str(hour)
            if old is not None and old.etag == version:
                old.fetched_at = self.clock()
                return old
            url = f"{self.config.cx_url}/{hour}"
        headers = {"User-Agent": agent_for(url, self.user_agent), "Accept": "application/json"}
        if old is not None and old.etag:
            headers["If-None-Match"] = old.etag
        try:
            self.limiter.acquire(kind, MAX_WAIT, sleep=self.sleep, on_wait=on_wait)
        except RateLimited as exc:
            raise PriceError(f"{source}: {exc}") from exc
        try:
            resp = self.transport.send("GET", url, headers, None)
        except HttpError as exc:
            raise PriceError(f"{source}: {exc}") from exc
        self.limiter.update(kind, resp.status, resp.headers)
        if resp.status == 304 and old is not None:
            old.fetched_at = self.clock()
            return old
        if resp.status != 200:
            raise PriceError(f"{source} {category}: HTTP {resp.status}"
                             + (f", {self.limiter.status(kind)}" if resp.status == 429 else ""))
        try:
            raw = resp.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise PriceError(f"{source} {category}: response is not JSON") from exc
        if source == "currency-exchange":   # keep only this league's markets (1.5 MB -> less)
            raw = {"next_change_id": raw.get("next_change_id"),
                   "markets": [m for m in raw.get("markets", []) if m.get("league") == league]}
        table = self._parse(source, league, category, raw)
        table.fetched_at = self.clock()
        table.etag = version or resp.header("etag")
        table.raw = raw
        return table

    def _parse(self, source: str, league: str, category: str, raw: Any) -> PriceTable:
        if source == "poe.ninja":
            return parse_ninja_exchange(raw, league, category, self.config.low_volume_units)
        return parse_currency_exchange(raw, league, self.config.cx_reference,
                                       self.config.cx_names, self.config.low_volume_units,
                                       self.config.cx_anchors)

    # disk copy (userdata/price_cache/<source>/<league>/<category>.json)

    def _path(self, key) -> Path | None:
        if self.cache_dir is None:
            return None
        safe = ["".join(c if c.isalnum() or c in "-_" else "_" for c in part) for part in key]
        return self.cache_dir.joinpath(*safe[:-1], safe[-1] + ".json")

    def _load_saved(self, key) -> PriceTable | None:
        path = self._path(key)
        if path is None or not path.is_file():
            return None
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            table = self._parse(key[0], key[1], key[2], saved["data"])
            table.fetched_at = float(saved["fetched_at"])
            table.etag = saved.get("etag")
        except (OSError, ValueError, KeyError, PriceError):
            return None
        if self.clock() - table.fetched_at >= self.config.keep_stale_hours * 3600:
            return None
        self._tables[key] = table
        return table

    def _save(self, key, table: PriceTable) -> None:
        path = self._path(key)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"fetched_at": table.fetched_at, "etag": table.etag,
                                       "data": table.raw}), encoding="utf-8")
            tmp.replace(path)
            self._prune()
        except OSError:
            pass   # the disk copy is a convenience; the in-memory table still works

    def _prune(self) -> None:
        """Delete saved tables older than keep_stale_hours (keeps the folder bounded)."""
        limit = self.clock() - self.config.keep_stale_hours * 3600
        for old in self.cache_dir.rglob("*.json"):
            try:
                if old.stat().st_mtime < limit:
                    old.unlink()
            except OSError:
                pass


def response_age_text(seconds: float) -> str:
    """'just now', '12 min ago', '3 h ago' for showing how old a price is."""
    if seconds < 90:
        return "just now"
    if seconds < 3570:
        return f"{round(seconds / 60)} min ago"
    return f"{round(seconds / 3600)} h ago"
