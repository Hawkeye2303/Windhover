"""Which search a browser message belongs to, in memory only (v0.74.0). Qt-free.

- **Opened searches:** each click on "Open this search on the trade site" (Find upgrades)
  is noted with the query it put into the address, the league, the slot and the panel's
  settings: at most 10, for 3 hours.
- **A search the page ran** belongs to an opened one when the page was opened with that
  exact query (`?q=`, the extension reads it once at the page's start: the JSON this app
  wrote), else when the query the page sent has the same stats, groups, weights, type and
  category (the page may write the same query a little differently). Otherwise it is one of
  the user's own searches.
- **Listings** of a search are parsed like the app's own (pricing/trade.py parse_listing),
  marked "browser", and each listing id is taken once per search (the page may fetch it
  again). Those that don't go to the Find upgrades panel are kept in the Build page's
  "From the browser" list: at most 50, newest first, gone when the app closes or on Clear.

Nothing here is written to disk; the seller's name stays with the listing in memory, as
for the app's own searches.
"""
from __future__ import annotations

import json
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from . import messages

MAX_OPENED = 10
OPENED_FOR = 3 * 3600.0
MAX_SEARCHES = 50
MAX_LOOSE = 50
SOURCE = "browser"


def canonical(query: Any) -> str:
    return json.dumps(query, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(body: Any) -> tuple | None:
    """What makes a search this search, however the page writes it: the base type and
    name, the category and rarity, and each stat group's type with its stats (and
    weights). None when there is nothing to tell it by."""
    if not isinstance(body, dict):
        return None
    query = body.get("query")
    if not isinstance(query, dict):
        return None
    filters = query.get("filters") if isinstance(query.get("filters"), dict) else {}
    type_filters = (filters.get("type_filters") or {}).get("filters") or {} \
        if isinstance(filters.get("type_filters"), dict) else {}

    def option(name: str):
        value = type_filters.get(name) if isinstance(type_filters, dict) else None
        return value.get("option") if isinstance(value, dict) else None

    groups = []
    for group in query.get("stats") or []:
        if not isinstance(group, dict) or group.get("disabled") is True:
            continue
        stats = []
        for f in group.get("filters") or []:
            if not isinstance(f, dict) or f.get("disabled") is True or "id" not in f:
                continue
            value = f.get("value") if isinstance(f.get("value"), dict) else {}
            weight = value.get("weight")
            stats.append((str(f["id"]), round(float(weight), 4)
                          if isinstance(weight, (int, float)) else None))
        if stats:
            groups.append((str(group.get("type")), tuple(sorted(stats))))
    print_ = (query.get("type"), query.get("name"), option("category"), option("rarity"),
              tuple(sorted(groups)))
    return print_ if any(print_[:4]) or groups else None


@dataclass
class OpenedSearch:
    """One "Open this search on the trade site" click."""
    query: dict
    """The TradeQuery's JSON as put into the address (`?q=`)."""
    league: str
    slot_key: str
    mode: str = "normal"
    name: str = ""
    tip: str = ""
    settings: dict = field(default_factory=dict)
    sent: object = None
    """The TradeQuery itself (the mix's ↗ opens it again)."""
    at: float = 0.0


@dataclass
class BrowserSearch:
    """A search the user's trade page ran."""
    search_id: str
    league: str
    total: int = 0
    opened: OpenedSearch | None = None
    at: float = 0.0
    seen: set = field(default_factory=set)
    """Listing ids already taken."""


class Inbox:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.opened: list[OpenedSearch] = []
        self.searches: OrderedDict[str, BrowserSearch] = OrderedDict()
        self.loose: list[tuple[BrowserSearch, object]] = []
        """The Build page's list: (search, Listing), newest first."""
        self.last_contact: float | None = None
        self.received = 0
        """Listings received since the app started."""
        self.dropped = 0
        """Messages that didn't fit the format."""
        self.extension_version: str | None = None
        """The version the running extension told (1.0.1.14, messages.py "version"); None
        until it does (an extension from before 1.0.1.14 never does)."""
        self.skipped: Counter[str] = Counter()
        """Listings skipped because the app can't read their item (review C-1): reason ->
        count (messages.item_problem's words)."""

    # ---- opened from the app ----

    def note_opened(self, opened: OpenedSearch) -> None:
        opened.at = self.clock()
        text = canonical(opened.query)
        self.opened = [o for o in self.opened if canonical(o.query) != text
                       or o.slot_key != opened.slot_key] + [opened]
        self.opened = self.opened[-MAX_OPENED:]

    def _live_opened(self) -> list[OpenedSearch]:
        now = self.clock()
        self.opened = [o for o in self.opened if now - o.at <= OPENED_FOR]
        return list(reversed(self.opened))   # the newest first

    def match(self, league: str, page_q: str | None, body: Any) -> OpenedSearch | None:
        candidates = [o for o in self._live_opened()
                      if o.league.casefold() == (league or "").casefold()]
        if page_q:
            try:
                text = canonical(json.loads(page_q))
            except ValueError:
                text = None
            for o in candidates:
                if text is not None and canonical(o.query) == text:
                    return o
        mark = fingerprint(body)
        if mark is not None:
            for o in candidates:
                if fingerprint(o.query) == mark:
                    return o
        return None

    # ---- messages ----

    def touch(self) -> None:
        self.last_contact = time.time()

    def on_search(self, message: dict) -> BrowserSearch:
        self.touch()
        found = self.searches.get(message["search_id"])
        opened = self.match(message["league"], message.get("page_q"), message.get("query"))
        if found is None:
            found = BrowserSearch(message["search_id"], message["league"])
            self.searches[found.search_id] = found
        found.total = int(message["total"])
        found.opened = opened or found.opened
        found.at = self.clock()
        self.searches.move_to_end(found.search_id)
        while len(self.searches) > MAX_SEARCHES:
            self.searches.popitem(last=False)
        return found

    def on_listings(self, message: dict) -> tuple[BrowserSearch, list]:
        """The search (known, or a new one without a match: the extension may have missed
        its start) and its listings not taken before, as Listings marked "browser"."""
        from ..pricing.trade import parse_listing
        self.touch()
        found = self.searches.get(message["search_id"])
        if found is None:
            found = BrowserSearch(message["search_id"], message["league"], at=self.clock())
            self.searches[found.search_id] = found
            while len(self.searches) > MAX_SEARCHES:
                self.searches.popitem(last=False)
        new = []
        for entry in message["listings"]:
            if entry["id"] in found.seen:
                continue
            problem = messages.item_problem(entry.get("item"))
            if problem is not None:   # skipped alone; the rest of the page is kept
                found.seen.add(entry["id"])
                self.skipped[problem] += 1
                continue
            listing = parse_listing(entry)
            if listing is None:
                continue
            found.seen.add(entry["id"])
            new.append(replace(listing, source=SOURCE))
        self.received += len(new)
        return found, new

    # ---- the Build page's list ----

    def keep_loose(self, found: BrowserSearch, listings: list) -> None:
        self.loose = [(found, l) for l in listings] + self.loose   # the site's order kept
        del self.loose[MAX_LOOSE:]

    def clear_loose(self) -> None:
        self.loose = []

    def skipped_text(self) -> str:
        """"2 listings skipped: odd data from the site (an odd field (name))", or ""."""
        n = sum(self.skipped.values())
        if not n:
            return ""
        reasons = ", ".join(f"{why} ×{count}" if count > 1 else why
                            for why, count in self.skipped.most_common(3))
        return f"{n} listing{'s' if n != 1 else ''} skipped: odd data from the site ({reasons})"
