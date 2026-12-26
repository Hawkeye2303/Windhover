"""Which search a browser message belongs to, in memory only (v0.74.0). Qt-free.

**Markers** (`feature/trade-site-compare`, the user's design of 2026-12-18): listings come
to the app only when it asked for them.
- Each "Open this search on the trade site" (Find upgrades, a mix's ↗, Best mix's Search
  with the extension in use) gets a new one-time marker (`new_marker`, 22 random characters)
  that the app puts into the address's fragment (`#windhover-ask=<marker>`: the trade site
  never receives a fragment). The opened search is noted with it: at most 10.
- The extension passes a search and its listings only from a page opened with a marker,
  and only for that page's first search; the marker rides along on every message.
- The app takes a search only with a marker it issued and that is still live: unused, its
  first search must come within `MARKER_FIRST` (2 minutes); that search binds it, and from
  then on only that search id is accepted (the site's Load more fetches the same id), for
  `MARKER_IDLE` (30 minutes) after the last listings. A second search with the same marker
  (a reload, a changed search, the address copied) is refused. A new search opened for the
  same slot, or the panel moving to another slot, retires the slot's older markers at once.
- Everything else (any trade page the user opened, an old or forged marker) is refused and
  only counted (`refused`).

**The Compare history** (the Build page's Browser tab, since `feature/trade-site-compare`):
the listings the user clicked **Compare** on in the browser, newest first, at most 50, each
reopening its comparison; gone when the app closes or on Clear. (Before, the tab held every
listing of the user's own searches.)

Listings are parsed like the app's own (pricing/trade.py parse_listing), marked "browser",
and each listing id is taken once per opened search (the page may fetch it again). Nothing here is
written to disk; the seller's name stays with the listing in memory, as for the app's own
searches.
"""
from __future__ import annotations

import secrets
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from . import messages

MAX_OPENED = 10
MARKER_FIRST = 120.0
"""Seconds an issued marker waits for its page's first search."""
MARKER_IDLE = 30 * 60.0
"""Seconds a bound marker stays live after its last listings (or its search)."""
MAX_SEARCHES = 50
MAX_HISTORY = 50
SOURCE = "browser"


@dataclass
class OpenedSearch:
    """One "Open this search on the trade site" click, with its marker."""
    query: dict
    """The TradeQuery's JSON as put into the address (`?q=`)."""
    league: str
    slot_key: str
    marker: str = ""
    """The one-time marker in the address's fragment (`Inbox.new_marker`)."""
    mode: str = "normal"
    name: str = ""
    tip: str = ""
    settings: dict = field(default_factory=dict)
    sent: object = None
    """The TradeQuery itself (the mix's ↗ opens it again)."""
    at: float = 0.0
    search_id: str | None = None
    """The trade site's id of the page's first search: the only one this marker accepts."""
    last: float = 0.0
    """When its search or listings last came (the idle time counts from here)."""


@dataclass
class BrowserSearch:
    """A search the user's trade page ran."""
    search_id: str
    league: str
    total: int = 0
    opened: OpenedSearch | None = None
    at: float = 0.0
    seen: set = field(default_factory=set)
    """Listing ids already taken since the search was last opened."""


class Inbox:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.opened: list[OpenedSearch] = []
        self.searches: OrderedDict[str, BrowserSearch] = OrderedDict()
        self.history: list[tuple[str, object]] = []
        """The Build page's Browser tab: (league, Listing) compared from the browser,
        newest first."""
        self.last_contact: float | None = None
        self.received = 0
        """Listings received since the app started."""
        self.dropped = 0
        """Messages that didn't fit the format."""
        self.refused = 0
        """Search and listings messages without a live marker of this app's (refused)."""
        self.unshown = 0
        """Listings of a marked search that came while its Find upgrades panel was closed
        or on another slot (dropped: the app asked for them for that panel only)."""
        self.extension_version: str | None = None
        """The version the running extension told (1.0.1.14, messages.py "version"); None
        until it does (an extension from before 1.0.1.14 never does)."""
        self.skipped: Counter[str] = Counter()
        """Listings skipped because the app can't read their item (review C-1): reason ->
        count (messages.item_problem's words)."""

    # ---- opened from the app: the markers ----

    @staticmethod
    def new_marker() -> str:
        """A one-time marker for the address's fragment (22 random URL-safe characters)."""
        return secrets.token_urlsafe(16)

    def note_opened(self, opened: OpenedSearch) -> None:
        """A search was opened in the browser with `opened.marker`: the slot's older
        markers are retired (the panel moved on to this search)."""
        opened.at = opened.last = self.clock()
        opened.search_id = None
        self.opened = [o for o in self.opened if o.slot_key != opened.slot_key
                       and o.marker != opened.marker] + [opened]
        self.opened = self.opened[-MAX_OPENED:]

    def retire_slot(self, slot_key: str) -> None:
        """The Find upgrades panel moved to another slot (or closed): that slot's markers
        accept nothing more."""
        self.opened = [o for o in self.opened if o.slot_key != slot_key]

    def _alive(self, o: OpenedSearch, now: float) -> bool:
        if o.search_id is None:
            return now - o.at <= MARKER_FIRST
        return now - o.last <= MARKER_IDLE

    def _live_opened(self) -> list[OpenedSearch]:
        now = self.clock()
        self.opened = [o for o in self.opened if self._alive(o, now)]
        return list(self.opened)

    def asked(self, marker: str, league: str, search_id: str,
              bind: bool = False) -> OpenedSearch | None:
        """The opened search this marker belongs to when the app issued it, it is still
        live, the league is the same and the search is its own (`bind`: a search message
        binds an unused marker to its search id). None: refused."""
        if not marker:
            return None
        for o in self._live_opened():
            if not secrets.compare_digest(o.marker, marker):
                continue
            if o.league.casefold() != (league or "").casefold():
                return None
            if o.search_id is None:
                if not bind:
                    return None
                o.search_id = search_id
            elif o.search_id != search_id:
                return None
            o.last = self.clock()
            return o
        return None

    # ---- messages ----

    def touch(self) -> None:
        self.last_contact = time.time()

    def on_search(self, message: dict) -> BrowserSearch | None:
        """A marked page's search: noted for its opened search, or None (refused)."""
        self.touch()
        unbound = {o.marker for o in self.opened if o.search_id is None}
        opened = self.asked(message.get("marker", ""), message["league"],
                            message["search_id"], bind=True)
        if opened is None:
            self.refused += 1
            return None
        found = self.searches.get(message["search_id"])
        if found is None:
            found = BrowserSearch(message["search_id"], message["league"])
            self.searches[found.search_id] = found
        if opened.marker in unbound:   # opened again: its listings are wanted again (the
            found.seen = set()         # first ones may be dropped by now, or never shown)
        found.total = int(message["total"])
        found.opened = opened
        found.at = self.clock()
        self.searches.move_to_end(found.search_id)
        while len(self.searches) > MAX_SEARCHES:
            self.searches.popitem(last=False)
        return found

    def on_listings(self, message: dict) -> tuple[BrowserSearch | None, list]:
        """The marked search and its listings not taken before, as Listings marked
        "browser"; (None, []) when the marker isn't a live one of this app's for this
        search (refused)."""
        from ..pricing.trade import parse_listing
        self.touch()
        opened = self.asked(message.get("marker", ""), message["league"],
                            message["search_id"])
        if opened is None:
            self.refused += 1
            return None, []
        found = self.searches.get(message["search_id"])
        if found is None:   # the extension's search message was missed: the marker says it
            found = BrowserSearch(message["search_id"], message["league"], at=self.clock())
            self.searches[found.search_id] = found
            while len(self.searches) > MAX_SEARCHES:
                self.searches.popitem(last=False)
        found.opened = opened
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

    def clicked_listing(self, message: dict):
        """A Compare or Copy for PoB click's listing as a Listing marked "browser", or None
        when the app can't read its item."""
        from ..pricing.trade import parse_listing
        self.touch()
        entry = message["listing"]
        problem = messages.item_problem(entry.get("item"))
        if problem is not None:
            self.skipped[problem] += 1
            return None
        listing = parse_listing(entry)
        return None if listing is None else replace(listing, source=SOURCE)

    # ---- the Build page's list: the Compare history ----

    def add_history(self, league: str, listing) -> None:
        """A listing compared from the browser goes to the top (once: a second Compare of
        the same listing moves it up)."""
        self.history = [(league, listing)] + [
            (lg, l) for lg, l in self.history if l.id != listing.id]
        del self.history[MAX_HISTORY:]

    def clear_history(self) -> None:
        self.history = []

    def skipped_text(self) -> str:
        """"2 listings skipped: odd data from the site (an odd field (name))", or ""."""
        n = sum(self.skipped.values())
        if not n:
            return ""
        reasons = ", ".join(f"{why} ×{count}" if count > 1 else why
                            for why, count in self.skipped.most_common(3))
        return f"{n} listing{'s' if n != 1 else ''} skipped: odd data from the site ({reasons})"
