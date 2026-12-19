"""The upgrade search's trade query (v0.47.0, the Build page's "Find upgrades"; the user's
prompt of 2026-12-09, Part 5). Pure: builds a TradeQuery, sends nothing.

What goes in, all in formats this app already sends or the downloaded /data/filters lists:
- the slot's trade category (data/trade_matching.json `categories`, as the price check);
- the ticked stats as one count group, "at least N of them", each with its minimum
  (the price check sends count groups since v0.21.0);
- the "Always search for" stats as required ("and"), with their minimum if one is set;
- filters: max price with its currency (`trade_filters.price`, built as Exiled Exchange 2
  sends it: {"max": n, "option": "divine"}; sent as "Exalted Orb Equivalent" since v0.48.5,
  see `price_as_equivalent`), the same armour type (`equipment_filters` ar / ev /
  es at least 1 for each defence the item has), the level requirement up to the
  character's level (`req_filters.lvl` max), rarity (`type_filters.rarity`), not corrupted
  (`misc_filters.corrupted` "false"), and the price check's instant buyout status.

**Best mix** (v0.51.0, the maintainer's prompt of 2026-12-09, Part 1): instead of the count group,
one **weighted** stat group first, `{"type": "weight", "value": {"min": <least sum>},
"filters": [{"id", "value": {"weight": w}}, …]}`, the must-have stats as the "and" group
after it, `sort: {"statgroup.0": "desc"}` (the highest weighted sum first) and `engine:
"new"`: Path of Building's own format for the PoE2 site (0.23.1, TradeQueryGenerator.lua
about line 965). UNVERIFIED for this app until the evening test (docs/pending-tests.md).
"""
from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field

from urllib.parse import quote, urlsplit

from ..number_format import grouped, plain
from .trade import StatFilter, StatGroup, TradeConfig, TradeQuery

CURRENCIES = ("divine", "exalted", "chaos")
CURRENCY_LABELS = {"divine": "div", "exalted": "ex", "chaos": "c"}
ARMOUR_CHOICES = ("same", "any")
RARITIES = ("any", "rare", "unique")
CORRUPTED = ("any", "no")
STATUSES = ("securable", "available")
DEFENCE_FILTERS = {"Armour": "ar", "Evasion": "ev", "EnergyShield": "es"}
WEAPON_FILTERS = {"DPS": "dps", "PhysicalDPS": "pdps", "ElementalDPS": "edps",
                  "CritChance": "crit", "AttackRate": "aps"}
"""v0.72.0: an attack weapon's totals, the site's equipment filters (filters.json:
"Physical DPS", "Elemental DPS", "Critical Chance", "Attacks per Second"); v1.0.0.10: its
"Damage per Second" (`dps`: physical + elemental DPS at the listing's own quality in every
saved answer, samples/trade_fetch; the price check's "Total DPS" row sends the same key).
UNVERIFIED on the site (docs/pending-tests.md): whether `dps` also holds chaos damage, and
whether it works beside a weighted stat group."""
TOTAL_FILTERS = {**DEFENCE_FILTERS, **WEAPON_FILTERS}
SOCKETS = "rune_sockets"
"""The trade site's "Augmentable Sockets" equipment filter (the downloaded filter list)."""
TOTAL_LIFE = "pseudo.pseudo_total_life"
"""The trade site's "+# total maximum Life" pseudo stat (the downloaded stat list, 2026-12)."""
MODES = ("normal", "mix")
MODE_LABELS = {"normal": "Normal", "mix": "Best mix"}
MIX_SORT = {"statgroup.0": "desc"}
MIX_ENGINE = "new"
CURRENCY_NAMES = {"divine": "Divine Orb", "exalted": "Exalted Orb", "chaos": "Chaos Orb"}
"""What each max-price currency is called in the exchange rates (pricing/prices.py)."""
EQUIVALENT = "Exalted Orb"
"""The trade site's only "... Equivalent" price option is "Exalted Orb Equivalent": the
option without an id in its filter list (`userdata/trade_data/filters.json`, read
2026-12-09: Exalted Orb Equivalent, Exalted or Divine Orbs, then single currencies:
Augmentation, Transmutation, Exalted, Regal, Chaos, Vaal, Alchemy, Divine, Annulment,
Mirror). A named currency means "listed in that currency"; this one converts. UNVERIFIED
until the evening test: that a price filter without an option is the site's default."""


@dataclass
class UpgradeFilters:
    max_price: float | None = None
    currency: str = "divine"
    armour: str = "same"
    level: bool = True
    """Level requirement up to the character's level."""
    rarity: str = "any"
    corrupted: str = "any"
    status: str = "securable"

    def to_dict(self) -> dict:
        return {"max_price": self.max_price, "currency": self.currency,
                "armour": self.armour, "level": self.level, "rarity": self.rarity,
                "corrupted": self.corrupted, "status": self.status}

    @classmethod
    def from_dict(cls, data) -> "UpgradeFilters":
        """From the settings; anything unknown keeps its default."""
        out = cls()
        if not isinstance(data, dict):
            return out
        price = data.get("max_price")
        if isinstance(price, (int, float)) and not isinstance(price, bool) and price > 0:
            out.max_price = float(price)
        for name, allowed in (("currency", CURRENCIES), ("armour", ARMOUR_CHOICES),
                              ("rarity", RARITIES), ("corrupted", CORRUPTED),
                              ("status", STATUSES)):
            if data.get(name) in allowed:
                setattr(out, name, data[name])
        if isinstance(data.get("level"), bool):
            out.level = data["level"]
        return out


@dataclass
class Wanted:
    """One stat of the search: its trade stat id, its minimum (None: present at all)."""
    id: str
    min: float | None = None
    text: str = ""
    weight: float | None = None
    """Best mix: its weight in the weighted group."""


@dataclass
class UpgradeSearch:
    category: str
    ticked: list[Wanted] = field(default_factory=list)
    count: int = 0
    """'At least N of the ticked stats' (1 … len(ticked))."""
    always: list[Wanted] = field(default_factory=list)
    defences: frozenset = frozenset()
    character_level: int | None = None
    filters: UpgradeFilters = field(default_factory=UpgradeFilters)
    mode: str = "normal"
    """'normal' (at least N of the ticked stats) or 'mix' (Best mix: one weighted group)."""
    weighted: list[Wanted] = field(default_factory=list)
    """Best mix: the weighted stats (their `weight`), the largest first."""
    min_total: float | None = None
    """Best mix: the least weighted sum (None or 0: none)."""
    defence_min: dict = field(default_factory=dict)
    """v0.65.0: the item's least total Armour / Evasion / EnergyShield (the site's
    equipment filters ar / ev / es), only those the user ticked; since v0.72.0 also an
    attack weapon's PhysicalDPS / ElementalDPS / CritChance / AttackRate (pdps / edps /
    crit / aps), since v1.0.0.10 its DPS (dps)."""
    life_min: float | None = None
    """v0.65.0: the least "+# total maximum Life" (pseudo), when ticked."""
    sockets_min: int | None = None
    """v0.66.0: the least number of sockets (the site's "Augmentable Sockets"), ticked."""
    base_type: str = ""
    """v0.68.0: a jewel's base type (Ruby, ...): the search keeps to it."""
    sort_stat: str | None = None
    """Normal search (v0.63.1): the trade stat the site sorts by, highest first (one of the
    searched stats); None: the cheapest first, as before."""


def _tidy(value: float):
    """48.0 -> 48 (the address stays short); other numbers as they are."""
    return int(value) if float(value).is_integer() else value


def other_filters(search: UpgradeSearch) -> int:
    """The filters a search sends besides its weighted stats (category, rarity, the must-have
    stats, armour, level, corrupted, price): Path of Building counts them all against the
    site's limit of filters."""
    f = search.filters
    n = 1 + len(search.always)
    n += 1 if f.rarity in ("rare", "unique") else 0
    shared = set(search.defences) if f.armour == "same" else set()
    n += len(shared | {k for k, v in search.defence_min.items() if v})
    n += 1 if search.life_min else 0
    n += 1 if search.sockets_min else 0
    n += 1 if f.level and search.character_level else 0
    n += 1 if f.corrupted == "no" else 0
    n += 1 if f.max_price is not None and f.max_price > 0 else 0
    return n


def mix_room(search: UpgradeSearch, max_filters: int) -> int:
    """How many weighted stats fit beside the other filters (at least 1)."""
    return max(1, max_filters - other_filters(search))


def build_upgrade_query(search: UpgradeSearch) -> TradeQuery:
    f = search.filters
    query = TradeQuery(status=f.status if f.status in STATUSES else "securable")
    query.category(search.category)
    if search.base_type:      # a jewel: its type's stats were offered (v0.68.0)
        query.type = search.base_type
    if f.rarity in ("rare", "unique"):
        query.rarity(f.rarity)
    if search.mode == "mix":
        # the weighted group first: the sort's "statgroup.0" is its sum
        low = float(search.min_total) if search.min_total and search.min_total > 0 else 0.0
        query.stats = [StatGroup("weight", [StatFilter(w.id, weight=_tidy(w.weight))
                                            for w in search.weighted
                                            if w.weight is not None and w.weight > 0],
                                 min=int(low) if low.is_integer() else low),
                       StatGroup("and", [StatFilter(w.id, min=w.min) for w in search.always])]
        if search.life_min:
            query.stats[1].filters.append(StatFilter(TOTAL_LIFE, min=_tidy(search.life_min)))
        query.sort = dict(MIX_SORT)
        query.engine = MIX_ENGINE
    else:
        for stat in search.always:
            query.add_stat(StatFilter(stat.id, min=stat.min))
        if search.life_min:
            query.add_stat(StatFilter(TOTAL_LIFE, min=_tidy(search.life_min)))
    if search.mode != "mix" and search.ticked:
        count = max(1, min(len(search.ticked), int(search.count or 1)))
        query.stats.append(StatGroup("count", [StatFilter(w.id, min=w.min)
                                               for w in search.ticked], min=count))
    if search.mode != "mix" and search.sort_stat and search.sort_stat in {
            f.id for group in query.stats for f in group.filters}:
        # the most valuable searched stat, highest first (v0.63.1, the maintainer's report: the
        # cheapest-first order brought the cheapest junk); the site's "stat.<id>" sort
        query.sort = {f"stat.{search.sort_stat}": "desc"}
    if f.armour == "same":
        for defence in sorted(search.defences):
            key = DEFENCE_FILTERS.get(defence)
            if key:
                query.set_range("equipment_filters", key, min=1)
    for defence, least in sorted(search.defence_min.items()):
        key = TOTAL_FILTERS.get(defence)
        if key and least:     # the item's total, as the site counts it (v0.65.0, v0.72.0)
            query.set_range("equipment_filters", key, min=_tidy(least))
    if search.sockets_min:     # room for runes (v0.66.0)
        query.set_range("equipment_filters", SOCKETS, min=int(search.sockets_min))
    if f.level and search.character_level:
        query.set_range("req_filters", "lvl", max=int(search.character_level))
    if f.corrupted == "no":
        query.set_option("misc_filters", "corrupted", False)
    if f.max_price is not None and f.max_price > 0:
        currency = f.currency if f.currency in CURRENCIES else "divine"
        amount = int(f.max_price) if float(f.max_price).is_integer() else float(f.max_price)
        query.filters.setdefault("trade_filters", {})["price"] = {"max": amount,
                                                                  "option": currency}
    return query


def filter_count(query: TradeQuery) -> int:
    """Every filter a query sends, as Path of Building counts them against the site's limit
    (v0.62.5): each stat filter in every group, each filter of every filter group (category,
    rarity, armour, level, corrupted, price, …)."""
    stats = sum(len(group.filters) for group in query.stats)
    return stats + sum(len(values) for values in query.filters.values())


FILTER_WORDS = {"category": "category", "rarity": "rarity", "ar": "armour",
                "ev": "evasion", "es": "energy shield", SOCKETS: "sockets",
                "dps": "DPS",
                "pdps": "physical DPS", "edps": "elemental DPS", "crit": "critical chance",
                "aps": "attacks per second",
                "lvl": "level requirement", "corrupted": "not corrupted",
                "price": "max price"}
"""What each filter of a filter group is called in the count's breakdown (v0.71.3)."""


def filter_parts(query: TradeQuery) -> list[str]:
    """What filter_count counted, in plain words, in the query's order (v0.71.3, the user's
    question of 2026-12-10: "5 filters" for a search with 2 weighted stats): "2 weighted
    stats", "1 must-have stat", "3 counted stats", then each filter: "category", "level
    requirement", "max price". Path of Building counts the same (TradeQueryGenerator.lua:
    category and rarity, mirrored, price, level, sockets, required mods, then the
    weights)."""
    parts = []
    kinds = {"weight": "weighted stat", "and": "must-have stat", "count": "counted stat",
             "not": "excluded stat"}
    for group in query.stats:
        n = len(group.filters)
        if n:
            word = kinds.get(group.type, "stat")
            parts.append(f"{n} {word}{'' if n == 1 else 's'}")
    for values in query.filters.values():
        for name in values:
            parts.append(FILTER_WORDS.get(name, name.replace("_", " ")))
    return parts


def filter_summary(query: TradeQuery) -> str:
    """"5 filters: 2 weighted stats, category, level requirement, max price"."""
    count = filter_count(query)
    parts = filter_parts(query)
    head = f"{count} filter{'' if count == 1 else 's'}"
    return f"{head}: {', '.join(parts)}" if parts else head


def query_to_send(search: UpgradeSearch, rates) -> tuple[TradeQuery, str]:
    """THE query of a search (v0.62.5, the maintainer's report of 2026-12-10): the one Search sends
    and the one "Open this search on the trade site" puts into the address both come from
    here, so they can't differ: the panel's search built (build_upgrade_query), then its max
    price as the site's Exalted Orb Equivalent with `rates` (price_as_equivalent). Returns
    (the query, the price note)."""
    return price_as_equivalent(build_upgrade_query(search), rates)


def _one_form(value):
    """A query's numbers in one form: 20 and 20.0 are one minimum."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return plain(value)
    if isinstance(value, dict):
        return {k: _one_form(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_one_form(v) for v in value]
    return value


def intent_key(search: UpgradeSearch, league: str = "") -> str:
    """What a search ASKED for, as one text (v1.0.0.15): the league, the mode and the panel's
    query as built (build_upgrade_query: the stats with their minimums, musts and weights,
    the floors, the filters, the sort, and the max price as typed, amount and currency),
    numbers in one form. Not what was sent: query_to_send turns the max price into exalted
    orbs with the hour's rates, so the same search an hour later was sent as another query.
    Two searches with the same key are the same search to the user: the Mixes table keeps
    one row for them."""
    asked = {"league": league, "mode": search.mode,
             "query": _one_form(build_upgrade_query(search).to_json())}
    return json.dumps(asked, sort_keys=True, separators=(",", ":"))


def needs_rates(search: UpgradeSearch) -> bool:
    """A max price in another currency than exalted is converted with the rates, so a Search
    reads them before it sends (they are read after it otherwise)."""
    f = search.filters
    return (f.max_price is not None and f.max_price > 0
            and (f.currency if f.currency in CURRENCIES else "divine") != "exalted")


def readable(query: TradeQuery) -> str:
    """The query in a few plain lines (the report and the panel's "what is searched")."""
    data = query.to_json()["query"]
    lines = [f"status: {data['status']['option']}"]
    for group in data.get("stats") or []:
        if not group.get("filters"):
            continue
        parts = []
        for flt in group["filters"]:
            value = flt.get("value") or {}
            low = f" ≥ {grouped(value['min'], 6)}" if "min" in value else ""
            weight = f" × {grouped(value['weight'], 6)}" if "weight" in value else ""
            parts.append(flt["id"] + low + weight)
        least = (group.get("value") or {}).get("min")
        head = {"and": "all of",
                "weight": f"weighted sum ≥ {grouped(least or 0, 6)} of"}.get(
            group["type"], f"at least {least} of")
        lines.append(f"{head}: " + "; ".join(parts))
    for group, values in (data.get("filters") or {}).items():
        for key, value in values["filters"].items():
            lines.append(f"{group}.{key} = {value}")
    sort = query.to_json().get("sort") or {}
    if sort and sort != {"price": "asc"}:
        lines.append("sort: " + ", ".join(f"{k} {v}" for k, v in sort.items()))
    return "\n".join(lines)


def search_url(config: TradeConfig, league: str, query: TradeQuery, marker: str = "") -> str:
    """The trade site's search page with this query in its address (`?q=`, v0.51.0: "Open
    this search on the trade site"), as the Trade ↗ link and Path of Building build it: the
    official host only (https and a host in ALLOWED_HOSTS), the league and the query's JSON
    percent-encoded, then split again and checked, so nothing in a stat or league can change
    the host or the path. Builds it; sends nothing. ValueError when anything is off.

    `marker` (feature/trade-site-compare): the one-time marker the browser extension needs
    to pass this search's listings back (browser/inbox.py), as the address's fragment
    `#windhover-ask=<marker>`; a browser never sends a fragment to the site."""
    from .listing_link import official_base
    league = (league or "").strip()
    if not league:
        raise ValueError("no league")
    query.validate(config)
    path = config.browser_search_path.format(league=quote(league, safe=""))
    text = json.dumps(query.to_json(), separators=(",", ":"), ensure_ascii=False)
    url = f"{official_base(config)}{path}?q={quote(text, safe='')}"
    fragment = ""
    if marker:
        from ..browser.messages import FORMAT, valid_marker
        if not valid_marker(marker):
            raise ValueError("not a marker")
        fragment = f"{FORMAT['marker_key']}={marker}"
        url += "#" + fragment
    parts, expected = urlsplit(url), urlsplit(official_base(config) + path)
    if (parts.scheme, parts.netloc, parts.path, parts.fragment) != (
            expected.scheme, expected.netloc, expected.path, fragment):
        raise ValueError("the search's address left the trade site")
    return url


def price_as_equivalent(query: TradeQuery, rates) -> tuple[TradeQuery, str]:
    """The max price as the site's "Exalted Orb Equivalent" (v0.48.5, review N-1; the
    user's decision of 2026-12-09): a named currency on the site means "listed in that
    currency", so "max 5 div" hid every upgrade listed in exalted or chaos. The maximum is
    converted to exalted with this app's exchange rates (`rates`: a PriceTable, only
    reliable rates) and sent without an option, so the site counts every listing by its
    value in exalted. Without a usable rate the query stays as it was (listed in that
    currency only: the cap is never dropped) and the note says so. Returns (the query to
    send, a short note for the panel; "" when nothing needs saying)."""
    price = (query.filters.get("trade_filters") or {}).get("price")
    if not price or price.get("max") is None:
        return query, ""
    currency = price.get("option") or "exalted"
    amount = float(price["max"])
    label = CURRENCY_LABELS.get(currency, currency)
    name = CURRENCY_NAMES.get(currency)
    if currency == "exalted":
        exalted = amount
    else:
        exalted = None
        if rates is not None and name and rates.usable(name) and rates.usable(EQUIVALENT):
            per, ex_rate = rates.rate_of(name), rates.rate_of(EQUIVALENT)
            if per and ex_rate:
                exalted = amount / per * ex_rate
        if exalted is None:
            return query, (f"No exchange rate yet: max {grouped(amount, 6)} {label} counts only "
                           f"listings priced in {name or currency}s.")
    cap = math.floor(exalted) if exalted >= 10 else max(0.1, math.floor(exalted * 10) / 10)
    out = copy.deepcopy(query)
    out.filters["trade_filters"]["price"] = {"max": cap}   # no option: Exalted Orb Equivalent
    note = "" if currency == "exalted" else (
        f"Max {grouped(amount, 6)} {label} = about {grouped(cap, 6)} ex: listings in any "
        "currency, by value.")
    return out, note
