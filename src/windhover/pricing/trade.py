"""PoE2 trade site client: query builder, search + fetch, short result cache.

The trade API is undocumented; request/response shapes come from Exiled Exchange 2's
source (docs/research/trade-api.md) and every path lives in data/trade_api.json.

Hard rules (CLAUDE.md section 1), enforced here or in http.py:
- a request is only ever made from an explicit call that follows a user key press or
  click; this module has no timers, threads or retries;
- X-Rate-Limit-* and Retry-After are obeyed (ratelimit.py); a refused request is reported
  as "rate limited, retry in Xs", never retried;
- identical searches within `cache_seconds` are answered from the cache;
- honest User-Agent, no cookies, never a session id (http.py).
Other players' names in results are not kept, except the seller's account name in memory
with its listing, for "Open on trade site" (v0.46.0): never stored, logged or shown.
"""
import json
import math
import re
import statistics
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..config.paths import DATA_DIR
from .cache import TTLCache
from .http import HttpError, HttpResponse, Transport
from .ratelimit import Pacing, RateLimited, RateLimiter, RequestWindow, parse_limit_text
from .ratelog import RateLimitLog

TRADE_API_FILE = DATA_DIR / "trade_api.json"
DATA_KINDS = ("stats", "items", "static", "filters", "leagues")

SEARCH_ID_RE = re.compile(r"[A-Za-z0-9+/_=-]{1,4096}")
"""A search id as the trade site returns it. PoE2's are long gzip+base64 strings (start
with 'H4sI', the gzip magic in base64, seen 2026-12-05), not PoE1's short alphanumerics:
either base64 alphabet plus padding, capped so a broken answer can't blow up the URL.
It always goes into the URL percent-encoded, so '+', '/' and '=' are safe there."""

RESULT_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
"""A listing id from a search's `result` list (hex so far). These go into the fetch path
unencoded, comma-separated, so only characters that need no escaping are accepted."""


def check_ids(ids: Iterable[str], search_id: str) -> None:
    """Refuse anything that could change the fetch URL beyond the ids themselves."""
    if not SEARCH_ID_RE.fullmatch(search_id):
        raise ValueError(f"unexpected search id ({len(search_id)} chars, starts {search_id[:8]!r})")
    for i in ids:
        if not RESULT_ID_RE.fullmatch(i):
            raise ValueError(f"unexpected result id ({len(i)} chars, starts {i[:8]!r})")


class TradeError(Exception):
    """The trade site refused the request or answered something unusable."""

    def __init__(self, message: str, status: int | None = None, code: int | None = None,
                 site_message: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code
        self.site_message = site_message
        """The trade site's own error message, if it gave one."""

    @property
    def too_complex(self) -> bool:
        """The site refused the query as too complex ("Query is too complex.", the message
        Exiled Exchange 2 special-cases): too many filters for one search."""
        return self.status == 400 and "too complex" in self.site_message.lower()

    @property
    def rejected(self) -> bool:
        """The site refused this request itself (a 4xx other than 429: a 400's invalid
        query, a 403, a 404). GGG counts every 4xx toward a threshold that can restrict
        access, so the same request is never sent again by itself nor invited
        (fix/unknown-stat); a 429 is the limiter's (RateLimited)."""
        return self.status is not None and 400 <= self.status < 500 and self.status != 429

    @property
    def unknown_stat(self) -> str | None:
        """The stat id of a 400 "Unknown stat provided: <id>" (fix/unknown-stat, a friend's
        explicit.stat_175767143 on 1.0.2, 2026-12-17: an id the site had replaced since his
        Update trade data), else None."""
        from .ratelog import unknown_stat_id
        return unknown_stat_id(self.site_message) if self.status == 400 else None

    @property
    def holds_league(self) -> bool:
        """A refusal that names no mod and isn't "too complex": the league may be gone, so
        the next item's search would be refused too (1.0.15.15)."""
        return self.rejected and not self.unknown_stat and not self.too_complex


REFUSED_HOLD_SECONDS = 60.0
"""A search the trade site refused (a 4xx other than 429) isn't sent again for this long by
any caller (price check, Find upgrades, loot mode; fix/unknown-stat, 1.0.6.2): GGG counts
every 4xx toward a threshold that can restrict access. A changed search goes at once."""

REPEAT_TEXT = ("The trade site didn't accept this exact search a moment ago: it can be sent "
               "again in {seconds} s. Changing a filter makes a new search.")
"""Said when a search is still held (nothing was sent)."""

LEAGUE_HELD_TEXT = ("The trade site didn't accept the last search in this league, so nothing "
                    "is sent there for {seconds} s.")
"""Said when the whole league is held (`TradeError.holds_league`; nothing was sent)."""


class RefusedRecently(TradeError):
    """This exact search (or, `league`, any search of its league) was refused by the site
    less than REFUSED_HOLD_SECONDS ago, so nothing was sent (1.0.6.2). Not itself a refusal:
    it adds nothing to the hold."""

    def __init__(self, seconds: float, league: bool = False):
        import math
        self.seconds = seconds
        self.league = league
        text = LEAGUE_HELD_TEXT if league else REPEAT_TEXT
        super().__init__(text.format(seconds=max(1, math.ceil(seconds))))


@dataclass(frozen=True)
class TradeConfig:
    host: str
    search_path: str
    fetch_path: str
    exchange_path: str
    data_paths: Mapping[str, str]
    browser_search_path: str
    browser_exchange_path: str
    fetch_batch: int
    cache_seconds: float
    cache_entries: int
    max_wait_seconds: float
    default_limits: Mapping[str, str]
    statuses: tuple[str, ...]
    stat_group_types: tuple[str, ...]
    filter_groups: tuple[str, ...]
    pacing: Pacing = Pacing()
    request_window: RequestWindow = RequestWindow()
    """The cap over every trade request (1.0.2.8, ratelimit.RequestWindow)."""

    @classmethod
    def from_file(cls, path: Path = TRADE_API_FILE) -> "TradeConfig":
        d = json.loads(path.read_text(encoding="utf-8"))
        limits = {k: v for k, v in d["default_limits"].items() if not k.startswith("_")}
        return cls(d["host"].rstrip("/"), d["search_path"], d["fetch_path"], d["exchange_path"],
                   dict(d["data_paths"]), d["browser_search_path"], d["browser_exchange_path"],
                   int(d["fetch_batch"]), float(d["cache_seconds"]), int(d["cache_entries"]),
                   float(d["max_wait_seconds"]), limits, tuple(d["statuses"]),
                   tuple(d["stat_group_types"]), tuple(d["filter_groups"]),
                   Pacing.from_mapping(d.get("pacing")),
                   RequestWindow.from_mapping(d.get("request_window")))


# ---- query builder ----

@dataclass
class StatFilter:
    id: str
    """Trade stat id, e.g. "explicit.stat_3372524247" or "pseudo.pseudo_total_life"."""
    min: float | None = None
    max: float | None = None
    option: str | int | None = None
    weight: float | None = None
    disabled: bool = False

    def to_json(self) -> dict:
        value = {k: v for k, v in (("min", self.min), ("max", self.max),
                                   ("option", self.option), ("weight", self.weight))
                 if v is not None}
        out: dict[str, Any] = {"id": self.id, "disabled": self.disabled}
        if value:
            out["value"] = value
        return out


@dataclass
class StatGroup:
    type: str = "and"
    filters: list[StatFilter] = field(default_factory=list)
    min: float | None = None
    """For "count"/"weight" groups."""
    max: float | None = None
    disabled: bool = False

    def to_json(self) -> dict:
        out: dict[str, Any] = {"type": self.type,
                               "filters": [f.to_json() for f in self.filters]}
        value = {k: v for k, v in (("min", self.min), ("max", self.max)) if v is not None}
        if value:
            out["value"] = value
        if self.disabled:
            out["disabled"] = True
        return out


@dataclass
class TradeQuery:
    """A trade search. Build it with the helpers below (or set fields), then to_json().

    Mods are added as StatFilters, so mod-aware pricing can be added later without
    changing this class (CLAUDE.md section 5: the mod choice itself is postponed)."""
    name: str | None = None
    """Unique name."""
    type: str | None = None
    """Base type."""
    status: str = "securable"
    stats: list[StatGroup] = field(default_factory=lambda: [StatGroup("and")])
    filters: dict[str, dict[str, Any]] = field(default_factory=dict)
    """{group: {filter: value}}, e.g. {"misc_filters": {"ilvl": {"min": 80}}}."""
    sort: dict[str, str] = field(default_factory=lambda: {"price": "asc"})
    engine: str | None = None
    """Sent as the body's "engine" when set: the upgrade search's weighted queries send
    "new", as Path of Building's weighted queries for the PoE2 site do (v0.51.0; PoB 0.23.1,
    TradeQueryGenerator.lua). Every other search leaves it out, as before."""

    # helpers

    def set_range(self, group: str, key: str, min: float | None = None,
                  max: float | None = None) -> "TradeQuery":
        value = {k: v for k, v in (("min", min), ("max", max)) if v is not None}
        if value:
            self.filters.setdefault(group, {})[key] = value
        else:
            self.filters.get(group, {}).pop(key, None)
        return self

    def set_option(self, group: str, key: str, option: str | bool | None) -> "TradeQuery":
        if option is None:
            self.filters.get(group, {}).pop(key, None)
        else:
            if isinstance(option, bool):
                option = "true" if option else "false"   # the API takes these as strings
            self.filters.setdefault(group, {})[key] = {"option": option}
        return self

    def category(self, option: str) -> "TradeQuery":
        """e.g. "armour.helmet", "accessory.ring", "weapon.onemace"."""
        return self.set_option("type_filters", "category", option)

    def rarity(self, option: str) -> "TradeQuery":
        """e.g. "nonunique", "unique", "normal", "magic", "rare"."""
        return self.set_option("type_filters", "rarity", option)

    def add_stat(self, stat: StatFilter, group: int = 0) -> "TradeQuery":
        self.stats[group].filters.append(stat)
        return self

    # output

    @property
    def finds_anything(self) -> bool:
        """Nothing here says which item is meant: no name, type, category or stat filter."""
        return not (self.name or self.type or any(g.filters for g in self.stats)
                    or "category" in self.filters.get("type_filters", {}))

    def to_json(self) -> dict:
        query: dict[str, Any] = {"status": {"option": self.status}}
        if self.name:
            query["name"] = self.name
        if self.type:
            query["type"] = self.type
        query["stats"] = [g.to_json() for g in self.stats]
        filters = {group: {"filters": dict(values)}
                   for group, values in self.filters.items() if values}
        if filters:
            query["filters"] = filters
        out: dict[str, Any] = {"query": query, "sort": dict(self.sort)}
        if self.engine:
            out["engine"] = self.engine
        return out

    def key(self) -> str:
        """Canonical text of the query, for caching."""
        return json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))

    def validate(self, config: TradeConfig) -> None:
        """Catch our own mistakes locally: GGG counts every 4xx against an
        "invalid requests" threshold, so a malformed query must never be sent."""
        if self.status not in config.statuses:
            raise ValueError(f"unknown status {self.status!r}")
        if not (self.name or self.type or any(g.filters for g in self.stats) or self.filters):
            raise ValueError("empty query")
        for g in self.stats:
            if g.type not in config.stat_group_types:
                raise ValueError(f"unknown stat group type {g.type!r}")
            for f in g.filters:
                if "." not in f.id or not f.id.isascii() or " " in f.id:
                    raise ValueError(f"not a trade stat id: {f.id!r}")
            if g.type == "count":
                bad_max = g.max is not None and g.max < (g.min or 0)
                if not g.filters or g.min is None or not 0 < g.min <= len(g.filters) or bad_max:
                    raise ValueError(f"count group needs 1 to {len(g.filters)} as its minimum")
            if g.type == "weight":   # v0.51.0, the upgrade search's "Best mix"
                if not g.filters:
                    raise ValueError("a weight group needs at least one stat")
                for f in g.filters:
                    if not isinstance(f.weight, (int, float)) or isinstance(f.weight, bool)                             or not math.isfinite(f.weight) or f.weight == 0:
                        raise ValueError(f"{f.id}: a weighted stat needs a weight")
                for bound in (g.min, g.max):
                    if bound is not None and (not math.isfinite(bound) or bound < 0):
                        raise ValueError("a weight group's sum must be 0 or more")
        for key in self.sort:
            if key.startswith("stat."):   # sorted by one searched stat's value (v0.63.1)
                if key[5:] not in {f.id for g in self.stats for f in g.filters}:
                    raise ValueError(f"sort {key!r} needs that stat in the query")
            if key.startswith("statgroup."):   # sorted by a group's weighted sum
                index = key.partition(".")[2]
                if not index.isdigit() or int(index) >= len(self.stats)                         or self.stats[int(index)].type != "weight":
                    raise ValueError(f"sort {key!r} needs a weight group there")
        for group in self.filters:
            if group not in config.filter_groups:
                raise ValueError(f"unknown filter group {group!r}")


def unique_query(name: str, base_type: str) -> TradeQuery:
    """CLAUDE.md 4: uniques are priced by name only (plus base type, which the name implies)."""
    return TradeQuery(name=name, type=base_type)


def base_type_query(base_type: str) -> TradeQuery:
    """CLAUDE.md 4: rares are priced by base type only, shown as a "base price"."""
    return TradeQuery(type=base_type).rarity("nonunique")


# ---- results ----

@dataclass(frozen=True)
class SearchResult:
    id: str
    total: int
    ids: tuple[str, ...]
    inexact: bool = False


@dataclass(frozen=True)
class Listing:
    id: str
    amount: float | None
    currency: str | None
    """Trade currency id, e.g. "exalted", "divine", "chaos"."""
    price_type: str | None
    """e.g. "~b/o", "~price"."""
    indexed: datetime | None
    online: bool
    afk: bool
    instant: bool
    """Has a buyout fee: can be bought without the seller."""
    item_name: str
    item_type: str
    ilvl: int | None
    stack_size: int | None
    corrupted: bool
    item: Mapping = field(default_factory=dict, compare=False, hash=False, repr=False)
    """The fetched item's own data (name, base, properties, mods, ...) for the result
    tooltip. It comes from the response's `item` part only."""
    seller: str = field(default="", compare=False, hash=False, repr=False)
    """The seller's account name (the `listing` part's account.name), only for "Open on
    trade site" (v0.46.0, pricing/listing_link.py): kept in memory with the listing, never
    stored, logged or shown (not in repr either). Character names, whisper and stash are
    never kept."""
    weight_sum: float | None = field(default=None, compare=False, hash=False)
    """The site's weighted sum for a weighted search (the upgrade search's Best mix,
    v0.51.0), from the item's first pseudo line "Sum: …"; None otherwise."""
    source: str = field(default="", compare=False, hash=False)
    """"browser" for a listing the browser extension passed on (v0.74.0, browser/inbox.py:
    found by the maintainer's own browser, not by this tool); "" for the app's own searches."""


@dataclass(frozen=True)
class PriceEstimate:
    """A range, never one exact number (CLAUDE.md 4): per currency, from the listings."""
    currency: str
    low: float
    median: float
    high: float
    count: int


@dataclass(frozen=True)
class PriceCheck:
    search: SearchResult
    listings: tuple[Listing, ...]
    estimates: tuple[PriceEstimate, ...]
    browser_url: str
    from_cache: bool = False
    fetched: int = 0
    """How many of the search's ids were fetched so far (v0.77.0; a listing the site sent
    oddly is dropped, so this can be more than len(listings))."""
    key: tuple = field(default=(), compare=False)
    """Its cache key: fetch_more keeps the cached entry up to date."""
    missing: int = 0
    """Ids fetched that brought no listing (1.0.4.2): the site's answer had `null` for them
    or marked them `gone` (sold or taken down between the search and the fetch), or left
    them out. `fetched - missing == len(listings)`; the next page still starts at
    `fetched`, so nothing is skipped or fetched twice."""

    @property
    def more(self) -> int:
        """Ids the search returned that weren't fetched yet."""
        return max(0, len(self.search.ids) - self.fetched)


def parse_search(data: Mapping) -> SearchResult:
    try:
        return SearchResult(str(data["id"]), int(data.get("total") or 0),
                            tuple(str(i) for i in data.get("result") or ()),
                            bool(data.get("inexact", False)))
    except (KeyError, TypeError, ValueError) as exc:
        raise TradeError(f"unexpected search response ({exc!r})") from exc


def _parse_time(text: Any) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


ITEM_KEYS = frozenset({
    "name", "typeLine", "baseType", "rarity", "frameType", "ilvl", "icon", "w", "h",
    "identified", "corrupted", "doubleCorrupted", "mirrored", "fractured", "desecrated",
    "duplicated", "sanctified", "properties", "requirements", "implicitMods", "explicitMods",
    "runeMods", "enchantMods", "utilityMods", "sockets", "socketedItems", "stackSize",
    "maxStackSize", "extended", "flavourText", "descrText", "grantedSkills", "veiledMods",
})
"""Parts of a fetched item kept for its tooltip: what the item itself shows (since 1.0.12.3
the skills it grants, since 1.0.16.40 its unrevealed mods). Anything
else (notes, ids, verification flags, unknown future fields) is dropped."""
SOCKETED_KEYS = frozenset({"socket", "name", "typeLine", "baseType", "icon", "frameType"})
"""Kept of each socketed rune / soul core: which socket, its name and its own icon (its
'socketedIcon' is GGG's filled-socket artwork, which we don't use)."""
GRANTED_KEYS = frozenset({"name", "values"})
"""Kept of each granted skill: "Grants Skill" and "Level 17 Impurity" (its icon isn't used)."""


def _item_part(item: Mapping) -> dict:
    kept = {k: v for k, v in item.items() if k in ITEM_KEYS}
    for key, keys in (("socketedItems", SOCKETED_KEYS), ("grantedSkills", GRANTED_KEYS)):
        if isinstance(kept.get(key), list):
            kept[key] = [{k: v for k, v in s.items() if k in keys}
                         for s in kept[key] if isinstance(s, Mapping)]
    return kept


def parse_listing(entry: Mapping) -> Listing | None:
    """One fetch result -> Listing, or None for a missing/gone entry."""
    if not entry or entry.get("gone"):
        return None
    listing = entry.get("listing") or {}
    item = entry.get("item") or {}
    price = listing.get("price") or {}
    online = (listing.get("account") or {}).get("online")
    amount = price.get("amount")
    return Listing(
        id=str(entry.get("id", "")),
        amount=float(amount) if isinstance(amount, (int, float)) else None,
        currency=price.get("currency"),
        price_type=price.get("type"),
        indexed=_parse_time(listing.get("indexed")),
        online=online is not None,
        afk=isinstance(online, Mapping) and online.get("status") == "afk",
        instant=listing.get("fee") is not None,
        item_name=item.get("name") or "",
        item_type=item.get("typeLine") or item.get("baseType") or "",
        ilvl=item.get("ilvl") if isinstance(item.get("ilvl"), int) else None,
        stack_size=item.get("stackSize") if isinstance(item.get("stackSize"), int) else None,
        corrupted=bool(item.get("corrupted", False)),
        item=_item_part(item),
        seller=_seller(listing),
        weight_sum=_weight_sum(item),
    )


_SUM = re.compile(r"^\s*Sum:\s*(-?\d[\d,]*(?:\.\d+)?)\s*$")


def _weight_sum(item: Mapping) -> float | None:
    """The site's weighted sum of a listing found by a weighted search (v0.51.0): the first
    of the item's `pseudoMods`, "Sum: 123.4", as Path of Building reads it (0.23.1,
    TradeQueryRequests.lua; a plain string or an entry with a description). UNVERIFIED for
    this app until the evening test; None when it isn't there."""
    mods = item.get("pseudoMods")
    if not isinstance(mods, list) or not mods:
        return None
    first = mods[0]
    text = first.get("description") if isinstance(first, Mapping) else first
    match = _SUM.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def _seller(listing: Mapping) -> str:
    """The seller's account name, or '' when it isn't a plain short name."""
    account = listing.get("account")
    name = account.get("name") if isinstance(account, Mapping) else None
    if not isinstance(name, str):
        return ""
    name = name.strip()
    return name if 0 < len(name) <= 64 and name.isprintable() else ""


def parse_fetch(data: Mapping) -> list[Listing]:
    try:
        entries = data["result"]
    except (KeyError, TypeError) as exc:
        raise TradeError(f"unexpected fetch response ({exc!r})") from exc
    return [l for l in (parse_listing(e) for e in entries or ()) if l is not None]


def estimate(listings: Iterable[Listing]) -> tuple[PriceEstimate, ...]:
    """Low / median / high per currency, most-listed currency first."""
    by_currency: dict[str, list[float]] = {}
    for l in listings:
        if l.amount is not None and l.amount > 0 and l.currency:
            by_currency.setdefault(l.currency, []).append(l.amount)
    out = [PriceEstimate(c, min(v), statistics.median(v), max(v), len(v))
           for c, v in by_currency.items()]
    return tuple(sorted(out, key=lambda e: -e.count))


def error_from(resp: HttpResponse) -> TradeError:
    """The trade site's {"error": {"code", "message"}} (or a non-JSON refusal) -> TradeError."""
    try:
        err = resp.json()["error"]
        message = str(err.get("message", "") or "")
        return TradeError(f"trade site: {message or 'error'} (HTTP {resp.status})",
                          resp.status, err.get("code"), message)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        hint = " (blocked by the site's bot check?)" if resp.status in (403, 503) else ""
        return TradeError(f"trade site refused the request: HTTP {resp.status}{hint}",
                          resp.status)


def body_filters(body) -> int | None:
    """A search body's number of filters, as Path of Building counts them (every stat filter
    of every group, every filter of every filter group): the trade log keeps this number
    only (v0.62.5)."""
    try:
        query = body["query"]
        stats = sum(len(g.get("filters") or []) for g in query.get("stats") or [])
        return stats + sum(len((g or {}).get("filters") or {})
                           for g in (query.get("filters") or {}).values())
    except (KeyError, TypeError, AttributeError):
        return None


# ---- client ----

def new_limiter(config: TradeConfig, clock: Callable[[], float] = time.monotonic) -> RateLimiter:
    """The trade site's limiter: the cautious defaults until the server's headers arrive."""
    return RateLimiter({k: parse_limit_text(v) for k, v in config.default_limits.items()},
                       clock=clock, pacing=config.pacing, window=config.request_window)


SEARCH_REQUESTS = 2
"""A Search's requests: one search and one fetch of 10 (since 1.0.2.7 never a second)."""


def search_hold(limiter: RateLimiter) -> tuple[float, str | None, str]:
    """(seconds until a Search, i.e. a search and its fetch, may go; why (ratelimit.
    HOLD_REASONS or None); the kind that holds it: "search", "fetch" or, for the request
    window's cap and spacing (1.0.2.8), "all")."""
    holds = [(*limiter.hold(k), k) for k in ("search", "fetch")]
    holds.append((*limiter.window_hold(SEARCH_REQUESTS, spaced=True), "all"))
    return max(holds, key=lambda h: h[0])


def search_usage(limiter: RateLimiter):
    """The busiest window of the search and fetch limits (ratelimit.Usage), or None."""
    windows = limiter.usage("search") + limiter.usage("fetch")
    return max(windows, key=lambda u: u.fraction, default=None)


class TradeClient:
    """Search/fetch against the trade site, for one user action at a time.

    Blocking calls: run them on a worker thread started by the user's key press/click.
    `on_wait(seconds)` is called before a short wait for the rate limit, so the UI can
    show it; waits longer than `max_wait_seconds` raise RateLimited instead."""

    def __init__(self, transport: Transport, user_agent: Callable[[], str],
                 config: TradeConfig | None = None, limiter: RateLimiter | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 log: RateLimitLog | None = None):
        """log: keeps each response's rate-limit headers and every request held back."""
        self.config = config or TradeConfig.from_file()
        self.log = log
        self.on_raw_fetch: Callable[[Any], None] | None = None
        """Called with each raw fetch response (the Settings switch that saves cleaned
        copies to samples/ for checking the item format); None = off."""
        self.transport = transport
        self.user_agent = user_agent
        self.limiter = limiter or new_limiter(self.config, clock)
        self.sleep = sleep
        self.cache: TTLCache[PriceCheck] = TTLCache(self.config.cache_seconds,
                                                    self.config.cache_entries, clock)
        self._search_ids: TTLCache[str] = TTLCache(self.config.cache_seconds,
                                                   self.config.cache_entries, clock)
        """(league, query key) -> id of the last successful search, for open_in_browser_url."""
        self.clock = clock
        self._refused: dict[tuple, float] = {}
        """(league, query key) -> clock time until which that search isn't sent again: the
        site refused it (1.0.6.2: one hold for every caller, `REFUSED_HOLD_SECONDS`);
        (league, None): no search of that league (`TradeError.holds_league`)."""

    # a refused search's hold (1.0.6.2)

    def refused_left(self, league: str, query: TradeQuery) -> float:
        """Seconds until this search may be sent again after the site refused it (or its
        whole league); 0 if it may (ended holds are dropped)."""
        now = self.clock()
        for key in [k for k, until in self._refused.items() if until <= now]:
            del self._refused[key]
        return max(0.0, self._refused.get((league, query.key()), 0.0) - now,
                   self._refused.get((league, None), 0.0) - now)

    # urls

    @staticmethod
    def _league(league: str) -> str:
        league = (league or "").strip()
        if not league:
            raise TradeError("No league chosen: set the league in Settings.")
        return quote(league, safe="")

    def browser_url(self, league: str, search_id: str | None = None,
                    query: TradeQuery | None = None) -> str:
        """The same search on the official trade site (opened in the user's browser)."""
        base = self.config.host + self.config.browser_search_path.format(
            league=self._league(league))
        if search_id:
            return f"{base}/{quote(search_id, safe='')}"
        if query is not None:
            text = json.dumps(query.to_json(), separators=(",", ":"))
            return f"{base}?q={quote(text, safe='')}"
        return base

    def exchange_url(self, league: str) -> str:
        """The trade site's Currency Exchange page for the league (the browser link for
        exchange items; it opens the page, without choosing the item). Never sends anything."""
        return self.config.host + self.config.browser_exchange_path.format(
            league=self._league(league))

    def open_in_browser_url(self, query: TradeQuery, league: str) -> str:
        """The "Open in browser" link for this query. Never sends anything.

        After a successful inline search of the same query (within cache_seconds, even if
        its fetch then failed) this is the search-id link, so the browser shows the same
        results; otherwise (no search sent, or it failed) the ?q= link with the query
        itself. Both forms verified in a browser by the user, 2026-12-05."""
        search_id = self._search_ids.get((league, query.key()))
        if search_id:
            return self.browser_url(league, search_id)
        return self.browser_url(league, query=query)

    # requests

    def _send(self, kind: str, method: str, path: str, body: dict | None,
              on_wait: Callable[[float], None] | None, endpoint: str = "",
              by: str = "", asked: int | None = None) -> Any:
        """endpoint: the path's template for the log (1.0.2.3: "/api/trade2/fetch/{ids}",
        never the league, ids or query); by: the user's action that sent it, for the log
        (1.0.2.5: "price check: Search", "Find upgrades: Load more", ...); asked: a fetch's
        number of ids, so its log line counts what came back (1.0.4.4)."""
        headers = {"User-Agent": self.user_agent(), "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
        try:
            self.limiter.acquire(kind, self.config.max_wait_seconds, sleep=self.sleep,
                                 on_wait=on_wait)
        except RateLimited as exc:
            self._log_held_back(kind, exc, by)
            raise
        try:
            resp = self.transport.send(method, self.config.host + path, headers, data)
        except HttpError as exc:   # sent, but no answer: logged too (1.0.2.5)
            if self.log is not None:
                self.log.no_answer(kind, f"{method} {endpoint or path}", str(exc), by=by)
            raise TradeError(str(exc)) from exc
        block = self.limiter.update(kind, resp.status, resp.headers)
        if self.log is not None:   # the 429's own line carries its block (1.0.2.3)
            self.log.response(kind, resp.status, resp.headers,
                              ip_version=getattr(resp, "ip_version", ""), body=resp.body,
                              filters=body_filters(body) if kind == "search" else None,
                              endpoint=f"{method} {endpoint or path}", block=block, by=by,
                              others=self.limiter.others_seen(kind), asked=asked)
        if resp.status == 429:
            raise RateLimited(self.limiter.wait_time(kind), restricted=True,
                              unknown_scope=self.limiter.unknown_scope_for() > 0,
                              block_for=self.limiter.block()[1],
                              standard=not self.limiter.careful)
        if resp.status != 200:
            raise error_from(resp)
        try:
            return resp.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise TradeError("trade site answered with something that isn't JSON") from exc

    def _log_held_back(self, kind: str, exc: RateLimited, by: str = "") -> None:
        if self.log is not None:
            self.log.held_back(kind, exc, by=by)

    def search(self, query: TradeQuery, league: str, *,
               on_wait: Callable[[float], None] | None = None, by: str = "") -> SearchResult:
        query.validate(self.config)
        path = self.config.search_path.format(league=self._league(league))
        held = self.refused_left(league, query)
        if held > 0:   # 1.0.6.2: never the same refused search within its hold, any caller
            raise RefusedRecently(held, league=(league, None) in self._refused)
        try:
            answer = self._send("search", "POST", path, query.to_json(), on_wait,
                                self.config.search_path, by)
        except TradeError as exc:
            if exc.rejected:   # the site's own refusal (a 4xx but 429): held, not resent
                until = self.clock() + REFUSED_HOLD_SECONDS
                self._refused[(league, query.key())] = until
                if exc.holds_league:
                    self._refused[(league, None)] = until
            raise
        result = parse_search(answer)
        if SEARCH_ID_RE.fullmatch(result.id):   # an odd id falls back to the ?q= link
            self._search_ids.put((league, query.key()), result.id)
        return result

    def fetch(self, ids: Iterable[str], search_id: str, *,
              on_wait: Callable[[float], None] | None = None, by: str = "") -> list[Listing]:
        ids = [i for i in ids if i]
        if not ids:
            return []
        if len(ids) > self.config.fetch_batch:
            raise ValueError(f"at most {self.config.fetch_batch} ids per fetch")
        check_ids(ids, search_id)   # never send something malformed
        path = (self.config.fetch_path.format(ids=",".join(ids))
                + f"?query={quote(search_id, safe='')}")
        raw = self._send("fetch", "GET", path, None, on_wait, self.config.fetch_path, by,
                         asked=len(ids))
        if self.on_raw_fetch is not None:
            self.on_raw_fetch(raw)
        return parse_fetch(raw)

    def price_check(self, query: TradeQuery, league: str, *, count: int = 10,
                    on_wait: Callable[[float], None] | None = None,
                    by: str = "") -> PriceCheck:
        """Search, then fetch the cheapest `count` listings. One user action = this call.

        Answered from the cache when the same query was checked within cache_seconds."""
        key = (league, query.key(), count)
        cached = self.cache.get(key)
        if cached is not None:
            return PriceCheck(cached.search, cached.listings, cached.estimates,
                              cached.browser_url, from_cache=True, fetched=cached.fetched,
                              key=key, missing=cached.missing)
        # One Search = one search + one fetch: neither is sent unless both can go within
        # max_wait_seconds (a search whose fetch couldn't follow would be wasted)
        wait, reason, kind = self.search_hold()
        if wait > self.config.max_wait_seconds:
            exc = self.limiter.refusal(kind, wait, reason)
            self._log_held_back("search" if kind == "all" else kind, exc, by)
            raise exc
        spaced, _ = self.limiter.window_hold(SEARCH_REQUESTS, spaced=True)
        if spaced > 0:   # 1.0.2.8: the request window's spacing, waited out like a short
            if on_wait is not None:   # hold (the price window never starts one: its Search
                on_wait(spaced)       # is disabled while any of it lasts)
            self.sleep(spaced)
        result = self.search(query, league, on_wait=on_wait, by=by)
        listings: list[Listing] = []
        wanted = list(result.ids[:max(0, count)])
        for start in range(0, len(wanted), self.config.fetch_batch):
            listings += self.fetch(wanted[start:start + self.config.fetch_batch], result.id,
                                   on_wait=on_wait, by=by)
        check = PriceCheck(result, tuple(listings), estimate(listings),
                           self.open_in_browser_url(query, league), fetched=len(wanted),
                           key=key, missing=max(0, len(wanted) - len(listings)))
        self.cache.put(key, check)
        return check

    def fetch_more(self, check: PriceCheck, count: int | None = None, *,
                   on_wait: Callable[[float], None] | None = None,
                   by: str = "") -> tuple[PriceCheck, list[Listing]]:
        """The next `count` (fetch_batch) ids of the same search, one fetch per batch
        (v0.77.0), only for the user's click on "Load 10 more" (since 1.0.2.7 never by
        itself after a Search: docs/ee2-trade-study.md). Returns the whole check with them
        added (also put in the cache, so the same item checked again shows them) and the new
        listings alone. A wait longer than max_wait_seconds raises RateLimited, as for a
        Search."""
        count = self.config.fetch_batch if count is None else count
        ids = list(check.search.ids[check.fetched:check.fetched + max(0, count)])
        if not ids:
            return check, []
        new: list[Listing] = []
        for start in range(0, len(ids), self.config.fetch_batch):
            new += self.fetch(ids[start:start + self.config.fetch_batch], check.search.id,
                              on_wait=on_wait, by=by)
        listings = check.listings + tuple(new)
        more = PriceCheck(check.search, listings, estimate(listings), check.browser_url,
                          fetched=check.fetched + len(ids), key=check.key,
                          missing=check.missing + max(0, len(ids) - len(new)))
        if check.key:
            self.cache.put(check.key, more)
        return more, new

    def search_hold(self) -> tuple[float, str | None, str]:
        return search_hold(self.limiter)

    def search_usage(self):
        return search_usage(self.limiter)

    def download_data(self, kind: str, *,
                      on_wait: Callable[[float], None] | None = None,
                      by: str = "Update trade data") -> Any:
        """One of the trade site's /data/ lists (stats, items, static, filters, leagues),
        for an explicit "Update trade data" click. Never called on a timer."""
        if kind not in DATA_KINDS:
            raise ValueError(f"unknown data kind {kind!r}")
        data = self._send("data", "GET", self.config.data_paths[kind], None, on_wait, by=by)
        if not isinstance(data, Mapping) or not isinstance(data.get("result"), list):
            raise TradeError(f"unexpected /data/{kind} response")
        return data


# ---- /data/ parsing ----

@dataclass(frozen=True)
class TradeStat:
    id: str
    text: str
    type: str
    group: str
    """e.g. "explicit", "implicit", "pseudo"."""


def parse_stats(data: Mapping) -> list[TradeStat]:
    """/data/stats -> flat list (the item parser will map mod text to these ids)."""
    out = []
    for group in data.get("result") or ():
        for entry in group.get("entries") or ():
            if entry.get("id") and entry.get("text"):
                out.append(TradeStat(entry["id"], entry["text"], entry.get("type", ""),
                                     group.get("id", "")))
    return out


def parse_leagues(data: Mapping) -> list[str]:
    """/data/leagues -> league ids (realm poe2 only when the realm is given)."""
    return [e["id"] for e in data.get("result") or ()
            if e.get("id") and e.get("realm", "poe2") == "poe2"]
