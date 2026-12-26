"""The Build page's upgrade search behind its panel (v0.47.0, ui/upgrade_panel.py): the PoB
measurements of a slot's stats, the trade search and its further pages, and the listings'
comparisons. One per app (`App.upgrade_service()`).

Rules (CLAUDE.md section 1, the maintainer's prompt of 2026-12-09):
- **PoB:** only through the app's one PoB task queue (`App._pob_submit`), so a Ctrl+Alt+B
  comparison is never blocked for long: the stats are measured in batches of 12 lines (one
  task each, cancelled between batches), the listings one task each. The worker's idle time
  works as for every comparison. Measurements are kept until the build changes (its state
  key: file, working copy, sets, DPS skill).
- **Trade site:** one click on Search = one search + one fetch of the first 10 listings
  (`TradeClient.price_check`, the price check's client, limiter, pacing, countdown, cache
  and User-Agent); "Load 10 more" = one fetch per click. Nothing is sent when the panel
  opens, a filter changes or the results are sorted; no repeating, no live search, no
  background loading. A trade data update or a price-window search running: refused with
  a note (one trade request at a time).
- **Best mix** (v0.51.0) is the same one search and one fetch, with a weighted query; a
  search the site refuses is said plainly (`last_refused`) and never retried.
- **Mixes** (v0.51.0): every search of a slot is kept in memory with its listings until the
  app closes, at most 10 per slot (the oldest goes first), and dropped when the build
  changes (the state key, as the measurements).
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, Signal

from ..pob import upgrade
from ..pob.goals import Measure


class _Relay(QObject):
    """Brings a worker thread's progress to the UI thread (queued by Qt)."""
    progress = Signal(int, int, int)    # generation, done, total


class UpgradeService:
    def __init__(self, app):
        self.app = app
        self._measures: dict = {}
        """(build state key, slot target key) -> (offered candidates, skipped, probe)."""
        self._rank_gen = 0
        self._compare_gen = 0
        self._relay = _Relay()
        self._progress_to = None
        self._relay.progress.connect(self._progress)
        self.search_job = None
        self._search_wait_until = 0.0
        self.timings: dict[str, float] = {}
        self.price_note = ""
        self.last_sent = None
        """The query the last search sent (the max price converted): its ?q= address."""
        self.last_key = ""
        """The panel's query (before the price conversion) of that search."""
        self.last_refused = False
        """The last search was refused by the site (an HTTP 4xx other than a rate limit)."""
        self.last_error = None
        """The last search's error (the site's code and message for the panel)."""
        self._mixes: dict = {}
        """(build state key, slot target key) -> [upgrade.Mix], the oldest first."""

    # ---- context ----------------------------------------------------------------------

    def targets(self, details) -> dict[str, upgrade.SlotTarget]:
        """The slots that offer Find upgrades, as SlotTargets (from the files only)."""
        from ..pob import base_data
        from ..pricing.stat_match import MatchingRules
        if details is None:
            return {}
        bases = base_data.load_bases(self.app.settings.resolve_pob_folder())
        categories = MatchingRules.from_file().categories
        level = int(details.info.level or 1)
        defence = self.build_defence(details)
        out = {}
        for gear in details.gear:
            if upgrade.offered_gear(gear, bases):
                out[gear.slot] = upgrade.slot_target(gear, bases, categories, level, defence)
        return out

    @staticmethod
    def build_defence(details) -> str:
        """The build's larger defence ('EnergyShield', 'Evasion', 'Armour') from its stored
        numbers: an empty armour slot is measured with a base of that kind."""
        stats = details.stats or {}
        values = {"EnergyShield": stats.get("EnergyShield") or 0,
                  "Evasion": stats.get("Evasion") or 0, "Armour": stats.get("Armour") or 0}
        best = max(values, key=lambda k: float(values[k] or 0))
        return best if float(values[best] or 0) > 0 else "EnergyShield"

    def measured(self, target: upgrade.SlotTarget):
        """The kept measurement of this slot for the build as it is now, or None."""
        comparer, _problem = self.app.pob_comparer()
        if comparer is None:
            return None
        return self._measures.get((comparer.state_key(), target.key))

    # ---- measuring the stats (Part 4) -------------------------------------------------

    def rank(self, target: upgrade.SlotTarget, on_progress, on_done, on_failed) -> int:
        """Measures every offered stat of the slot with PoB (in the PoB queue). Returns the
        generation; cancel_rank() drops it. on_done((offered, skipped, probe))."""
        comparer, problem = self.app.pob_comparer()
        if comparer is None:
            on_failed(problem or "No build chosen: pick your Path of Building build first.")
            return self._rank_gen
        rolls = None
        if target.item_cls == "Jewels":   # the jewel type's own stats (v0.68.0)
            from ..pob import jewel_mods
            mods = jewel_mods.load_mods(self.app.settings.resolve_pob_folder())
            rolls = jewel_mods.rolls(mods, target.jewel_tags) if mods else None
        cands = upgrade.candidates(target.item_cls, target.defences, self.app.trade_stats(),
                                   jewel_rolls=rolls, jewel_type=target.base_type)
        offered = [c for c in cands if not c.problem]
        skipped = [c for c in cands if c.problem]
        self._rank_gen += 1
        gen = self._rank_gen
        self._progress_to = (gen, on_progress)
        key = comparer.state_key()
        lines = [c.text for c in offered]
        relay = self._relay

        def cancelled() -> bool:
            return gen != self._rank_gen

        def work():
            t = time.perf_counter()
            probe = comparer.probe(target.slot, lines, target.weapon_set, target.base_text,
                                   cancelled, lambda done, total: relay.progress.emit(
                                       gen, done, total), upgrade.rules().batch,
                                   keep=target.base_text is None)
            if probe.get("known") and probe.get("keep") and probe.get("worn"):
                # v1.0.0.16: where a line of the worn item is at a cap (a few more PoB
                # calculations, only for a line that more of doesn't help)
                probe["caps"] = upgrade.cap_search(
                    probe, offered,
                    lambda index, texts: comparer.swap_line(target.slot, index, texts,
                                                            target.weapon_set, cancelled),
                    target.item_cls, target.defences, cancelled)
            self.timings[target.slot] = time.perf_counter() - t
            return probe

        def done(probe) -> None:
            if gen != self._rank_gen:
                return
            if not probe.get("known"):
                on_failed(probe.get("error") or "Path of Building couldn't measure this slot")
                return
            self._measures = {k: v for k, v in self._measures.items() if k[0] == key}
            self._measures[(key, target.key)] = (offered, skipped, probe)
            on_done((offered, skipped, probe))

        def failed(exc) -> None:
            from ..pob.engine import Cancelled
            if gen != self._rank_gen or isinstance(exc, Cancelled):
                return
            on_failed(self.app.pob_problem_text(exc))

        self.app._pob_submit("upgrade_probe", work, done, failed)
        return gen

    def cancel_rank(self) -> None:
        self._rank_gen += 1
        self._progress_to = None

    def _progress(self, gen: int, done: int, total: int) -> None:
        target = self._progress_to
        if target is not None and target[0] == gen:
            target[1](done, total)

    # ---- the trade search (Part 5) ----------------------------------------------------

    def busy_reason(self) -> str:
        """Why a search can't start now: the app's one check for every trade job
        (`OverlayApp.trade_busy_reason`, v0.48.3)."""
        return self.app.trade_busy_reason()

    def too_many(self, search) -> str:
        """Why this search isn't sent at all: more filters than Path of Building ever sends
        in one search (data/upgrade_search.json "mix" `max_filters`, 35, all filters counted
        as PoB counts them; the trade site itself documents no limit). "" when it may go.
        v0.71.3 (the maintainer's report of 2026-12-10): a search the site refused earlier is
        never blocked from memory: the site's limit for searches without a login depends on
        the search, so the next click sends it and shows the site's real answer."""
        from ..pricing import upgrade_query as uq
        query = uq.build_upgrade_query(search)
        count = uq.filter_count(query)
        limit = upgrade.rules().mix_max_filters
        if count > limit:
            return (f"Not sent: this search has {uq.filter_summary(query)}; Path of "
                    f"Building never sends more than {limit} in one search. Untick "
                    f"{count - limit} or more.")
        return ""

    def search(self, search, on_progress, on_done, on_failed) -> bool:
        """One search + one fetch of 10 (and the exchange rates, cached or one download):
        only from the Search click. `search` is the panel's UpgradeSearch; the query sent is
        upgrade_query.query_to_send's, the same function the ?q= link uses. on_done((check,
        convert))."""
        import math
        from ..pricing import upgrade_query as uq
        from ..pricing.prices import CX_TABLE, PriceError
        app = self.app
        self.price_note = ""
        self.last_refused = False
        self.last_error = None
        busy = self.busy_reason()
        if busy:
            on_failed(busy)
            return False
        league, problem = app.pricing_league(), app.league_problem()
        if problem:
            on_failed(problem)
            return False
        too_many = self.too_many(search)
        if too_many:
            on_failed(too_many)
            return False
        trade, cache = app.trade_client(), app.price_cache()
        summary = uq.filter_summary(uq.build_upgrade_query(search))
        panel_key = uq.build_upgrade_query(search).key()

        def work(report):
            def wait(seconds):
                self._search_wait_until = time.monotonic() + seconds
                report(f"Waiting {math.ceil(seconds)} s so as not to use up the trade "
                       "site's limit…")
            def table():
                try:
                    return cache.table(league, CX_TABLE, on_wait=wait)[0]
                except PriceError:
                    return None
            # a max price in another currency is converted with the rates (v0.48.5), so
            # they come first then; otherwise after the search, as before
            early = uq.needs_rates(search)
            rates = table() if early else None
            sent, note = uq.query_to_send(search, rates)
            check = trade.price_check(sent, league, on_wait=wait, by="Find upgrades: Search")
            if not early:   # asked once per search, never twice
                rates = table()
            return check, rates, note, sent

        def done(_gen, payload) -> None:
            self.search_job = None
            check, rates, self.price_note, self.last_sent = payload
            self.last_key = panel_key
            if not check.from_cache:
                app.icon_links().remember(listing.item for listing in check.listings)
            on_done((check, self.converter(rates)))

        def failed(_gen, exc) -> None:
            self.search_job = None
            self.last_refused = refused(exc)   # a held search (RefusedRecently) isn't one:
            self.last_error = exc              # nothing was sent, _problem_text says why
            held = LEAGUE_HELD_NOTE if getattr(exc, "holds_league", False) else HELD_NOTE
            on_failed(refusal_text(exc, summary) + held if self.last_refused
                      else app._problem_text(exc))

        self.search_job = app._run_job(work, lambda _g, text: on_progress(text), done, failed)
        return True

    def address_query(self, search):
        """The query "Open this search on the trade site" puts into the address: the one the
        last search sent when the panel's search is still that one, else
        upgrade_query.query_to_send's (the function Search uses) with the saved exchange
        rates (never downloaded here)."""
        from ..pricing import upgrade_query as uq
        if self.last_sent is not None and \
                uq.build_upgrade_query(search).key() == self.last_key:
            return self.last_sent
        app = self.app
        rates = None
        if not app.league_problem():
            try:
                rates = app.price_cache().cached_table(app.pricing_league())
            except Exception:   # noqa: BLE001  (no saved rates: the price stays as it is)
                rates = None
        return uq.query_to_send(search, rates)[0]

    # ---- the mixes (Part 2 of v0.51.0) ------------------------------------------------

    def _mix_key(self, target):
        comparer, _problem = self.app.pob_comparer()
        if comparer is None or target is None:
            return None
        return (comparer.state_key(), target.key)

    def mixes(self, target) -> list:
        """The kept searches of this slot for the build as it is now, the oldest first."""
        key = self._mix_key(target)
        if key is None:
            return []
        self._mixes = {k: v for k, v in self._mixes.items() if k[0] == key[0]}
        return self._mixes.get(key, [])

    def remember(self, target, mix) -> None:
        """Keeps a search; at most the data file's number per slot, the oldest goes first.
        The same search again (the same thing asked: Mix.query_key, v1.0.0.15) takes its old
        row's place as the newest, with the new run's listings, and counts the runs."""
        key = self._mix_key(target)
        if key is None:
            return
        old = next((m for m in self.mixes(target)
                    if m.query_key == mix.query_key and m is not mix), None)
        if old is not None:
            mix.runs = old.runs + 1
        kept = [m for m in self.mixes(target) if m.query_key != mix.query_key] + [mix]
        self._mixes[key] = kept[-upgrade.rules().mix_max_rows:]

    def converter(self, rates):
        from .result_view import converter
        catalogue = self.app.exchange_catalogue()
        names = catalogue.currencies if catalogue is not None else {}
        return converter(rates, self.app.price_cache().config, names)

    def more(self, check, start: int, on_done, on_failed) -> bool:
        """"Load 10 more": one fetch of the next 10 ids of the search (only on its click)."""
        app = self.app
        busy = self.busy_reason()
        if busy:
            on_failed(busy)
            return False
        ids = list(check.search.ids[start:start + 10])
        if not ids:
            on_failed("No more listings.")
            return False
        trade = app.trade_client()

        def work(report):
            return trade.fetch(ids, check.search.id, by="Find upgrades: Load more")

        def done(_gen, listings) -> None:
            self.search_job = None
            app.icon_links().remember(listing.item for listing in listings)
            on_done(listings)

        def failed(_gen, exc) -> None:
            self.search_job = None
            on_failed(app._problem_text(exc))

        self.search_job = app._run_job(work, lambda _g, _t: None, done, failed)
        return True

    # ---- comparing the listings -------------------------------------------------------

    def compare(self, target: upgrade.SlotTarget, listings: list, fill: dict | None,
                on_one, on_end) -> int:
        """Each listing compared with the build in the target slot, one PoB task each (the
        queue stays free for Ctrl+Alt+B between them). on_one(listing, measure or None,
        assumed, notes, problem). A new call (a new search) or cancel_compare() drops the
        rest."""
        from collections import deque
        from .listing_compare import listing_item_text
        self._compare_gen += 1
        gen = self._compare_gen
        comparer, problem = self.app.pob_comparer()
        queue = deque(listings)

        def cancelled() -> bool:
            return gen != self._compare_gen

        def next_one() -> None:
            if cancelled():
                return
            while queue:
                listing = queue.popleft()
                if comparer is None:
                    on_one(listing, None, [], [], problem or "No build chosen")
                    continue
                text, why = listing_item_text(listing.item)
                if why:
                    on_one(listing, None, [], [], why)
                    continue
                break
            else:
                on_end()
                return

            def work(text=text):
                return comparer.compare_in(text, target.slot, target.weapon_set,
                                           {"fill": fill} if fill else None, cancelled)

            def done(raw, listing=listing) -> None:
                if cancelled():
                    return
                on_one(listing, *measure_of_compare(raw))
                next_one()

            def failed(exc, listing=listing) -> None:
                from ..pob.engine import Cancelled
                if cancelled() or isinstance(exc, Cancelled):
                    return
                on_one(listing, None, [], [], self.app.pob_problem_text(exc))
                next_one()

            self.app._pob_submit("upgrade_compare", work, done, failed)

        next_one()
        return gen

    def cancel_compare(self) -> None:
        self._compare_gen += 1


def measure_of_compare(raw: dict):
    """(Measure or None, assumed, notes, problem) of the bridge's compare answer for one
    slot."""
    if not raw.get("known"):
        return None, [], [], raw.get("error") or "Path of Building doesn't know this item"
    results = raw.get("results") or []
    if not results:
        return None, [], [], "It doesn't fit this slot"
    res = results[0]
    bases = raw.get("bases") or {}
    before = (bases.get(str(res.get("base"))) or {}).get("metrics") or raw.get(
        "base_metrics") or {}
    d = res.get("dps") or {}
    fair = res.get("fair") or {}
    measure = Measure(before, res.get("metrics") or {}, float(d.get("before") or 0),
                      float(d.get("after") or 0))
    return measure, list(fair.get("assumed") or []), list(fair.get("notes") or []), ""


HELD_NOTE = " The same search isn't sent again for a minute; changing a filter makes a new one."
"""Added to a refusal (1.0.6.2): the trade client holds a refused search for a minute
(pricing.trade.REFUSED_HOLD_SECONDS), so a Search of it within that minute sends nothing."""
LEAGUE_HELD_NOTE = (" Nothing more is searched in this league for a minute. If it happens "
                    "again, the league may have ended or the trade data may be out of date: "
                    "Settings → Update trade data.")
"""The same when the refusal may be the league's (`TradeError.holds_league`, 1.0.15.15)."""


def refusal_text(exc, filters: str) -> str:
    """A refused search in the site's own words (v0.62.5, the maintainer's report of 2026-12-10:
    "Too many filters for one search" hid what the site said): its message, the HTTP status
    and its error code, and what was sent, counted (`upgrade_query.filter_summary`: "5
    filters: 2 weighted stats, category, level requirement, max price"). For "too complex":
    the site's limit without a login depends on the search, and the browser (logged in)
    can take it. Nothing about it is remembered (v0.71.3)."""
    status = getattr(exc, "status", None)
    code = getattr(exc, "code", None)
    message = " ".join(str(getattr(exc, "site_message", "") or "").split())
    said = f"“{message}”" if message else "no reason given"
    where = f"HTTP {status}" + (f", code {code}" if code is not None else "")
    text = f"The trade site said: {said} ({where}). Sent: {filters}."
    if getattr(exc, "too_complex", False):
        text += (" Its limit for searches without a login depends on the search, and your "
                 "browser is logged in, which raises it: “Open in browser” works there; "
                 "this tool never logs in.")
    return text


def refused(exc) -> bool:
    """The trade site refused the query itself (HTTP 4xx other than a rate limit): a Best mix
    search may not be accepted by the PoE2 site (unverified), so the panel offers the normal
    search instead. Never retried."""
    from ..pricing.ratelimit import RateLimited
    from ..pricing.trade import TradeError
    status = getattr(exc, "status", None)
    return (isinstance(exc, TradeError) and not isinstance(exc, RateLimited)
            and isinstance(status, int) and 400 <= status < 500 and status != 429)
