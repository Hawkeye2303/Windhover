"""Loot mode's Ctrl+Alt+C (v0.51.3, the maintainer's prompt of 2026-12-09; docs/loot.md): what
happens with the copied item. The copy and its one clipboard read are the hotkey's
(hotkeys/, the price check's rules); this module only gets the text.

- **Currency** (anything traded on the Currency Exchange, by the price window's rule:
  magic, rare and unique items only when mapped by hand for every rarity): the loot window
  in its currency form, the stack size filled in. Add stores it; the same currency on the
  same map is shown merged (each addition keeps its own value). Its value comes from the
  exchange hours the app already has (`PriceCache.cached_table`, `saved_hours`): never a
  download.
- **Uniques** (identified): stored at once, then priced by one trade search for the name
  (the price window's query: `build_query`), through the trade client's limiter and pacing,
  only when no other trade job runs (the price window's Search, Update trade data, another
  loot search). A name priced in the last hour is not searched again (`UNIQUE_TTL`). A
  failed or skipped search leaves the item without a price; nothing is retried.
- **Everything else:** the loot window in its item form: a price (optional) with its
  currency, "Price it" (one trade search, only on that click), Add.

Every addition is one row in `loot_items` with the rates of that moment and its value in
div (loot.py), and one note on the overlay's note line ("+23 Exalted → Crypt, ≈ 0.06 div").
Nothing is sent to the game; no picture is downloaded (the window shows a cached one).
"""
from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass
from datetime import datetime

from .. import loot
from ..loot import DIVINE, Rates

ENCHANT_KINDS = ("enchant", "enhancement", "corruption_enhancement")
UNIQUE_TTL = 3600.0
"""A unique's price found by a loot search is used again for the same name and league for
an hour (the maintainer's rule): no second search."""

BUSY = "another trade search is running"
UNID_PICK_NOTE = ("Unidentified unique, one of {n} on this base: not searched here (a search "
                  "would mix them). Price it with the price key (pick which one there), or "
                  "type a price.")
"""Loot mode's note on an unidentified unique whose base carries several (1.0.1.8)."""
REPLACED = "Previous item not added"
LOOT_REFUSED = ("the trade site didn't accept this search ({said}); the same search isn't "
                "sent again for a minute")
"""A loot search the site refused itself (a 4xx but 429; 1.0.6.2): calm, never resent at once."""
LOOT_HELD = ("the trade site didn't accept this search a moment ago, so it wasn't sent "
             "again; it can go in {seconds} s")
"""The same search within its minute (pricing.trade.RefusedRecently): nothing was sent."""
LOOT_LEAGUE = ("the trade site didn't accept this search ({said}); nothing more is searched in "
               "this league for a minute. If it happens again: Settings → Update trade data")
"""A refusal that may be the league's (`TradeError.holds_league`): the whole league is held."""


def refused_reason(exc) -> str | None:
    """A refused or held loot search in calm words (1.0.6.2), or None for any other error."""
    from ..pricing.trade import RefusedRecently
    if isinstance(exc, RefusedRecently):
        return LOOT_HELD.format(seconds=max(1, math.ceil(exc.seconds)))
    if getattr(exc, "rejected", False):
        said = f"HTTP {exc.status}"
        if (exc.site_message or "").strip():
            said += f": {exc.site_message.strip().rstrip('.')}"
        return (LOOT_LEAGUE if exc.holds_league else LOOT_REFUSED).format(said=said)
    return None


@dataclass
class Pending:
    """The item in the loot window, not added yet."""
    item: object
    text: str
    kind: str                       # "currency" or "other"
    run: object                     # loot_mode.LootRun at the press
    value: loot.ExchangeValue | None = None
    rates: Rates | None = None      # the display currencies' rates at the press
    generation: int = 0
    later: object = None
    """Added afterwards from the Runs page (v0.55.0): a callback (item id, label) for its
    Undo; None for a press in loot mode."""
    near: object = None             # where the window opens (QPoint) for a later addition


@dataclass(frozen=True)
class FoundPrice:
    """A trade search's price for one item: the median of the cheapest listings, in a
    display currency, with the rates of that moment."""
    price: float
    currency: str
    rates: Rates | None
    value_div: float | None
    listings: int
    text: str


class LootFlow:
    def __init__(self, app, clock=time.monotonic):
        from ..pricing.cache import TTLCache
        self.app = app
        self.clock = clock
        self.window = None
        self.costs_window = None
        self.costs_run = None          # the loot run the Costs window was opened for
        self.costs_rates: Rates | None = None
        self.pending: Pending | None = None
        self.unique_prices: TTLCache = TTLCache(UNIQUE_TTL, 500, clock)
        self.search_job = None
        self._generation = 0

    @property
    def searching(self) -> bool:
        return self.search_job is not None

    # ---- the key press ----

    def item_copied(self, text: str) -> None:
        from ..items import ItemParseError, parse_item
        from ..items.parser import drop_invisible
        mode = self.app.loot
        text = drop_invisible(text)   # stored as shown, no icon characters (1.0.15.34)
        if not mode.on or mode.run is None:
            return
        try:
            item = parse_item(text)
        except ItemParseError:
            mode.say("Not an item", "The copied text isn't an item: nothing was logged.")
            return
        replaced = self.pending is not None
        self._take(item, text, mode.run)
        if replaced:
            mode.say(REPLACED, "The item shown before wasn't added: the new copy replaced it.")

    def _take(self, item, text: str, run, later=None, near=None) -> None:
        """A unique is stored and priced at once; anything else opens the loot window."""
        self._close_window()
        self._generation += 1
        kind = loot.classify(item, self._exchange_known(item))
        if kind == "unique":
            self._add_unique(item, text, run, later)
            return
        pending = Pending(item, text, kind, run, generation=self._generation, later=later,
                          near=near)
        tables = self._tables()
        pending.rates = loot.latest_rates(tables, self._display_names())
        if kind == "currency":
            match = self._exchange_match(item)
            pending.value = loot.exchange_value(match.id if match else "", item.base_type,
                                                tables, self._display_names())
        self.pending = pending
        self._open(pending)

    # ---- adding afterwards, from the Runs page (v0.55.0) ----

    def add_later(self, text: str, run, on_added, near=None) -> str:
        """An item pasted into a run's "Add item" (the user's own Ctrl+V; nothing here reads
        the clipboard): as a loot mode press would, but for that run, valued at the rates of
        now. on_added(item id, label) after it is stored (its Undo). '' or why not."""
        from ..items import ItemParseError, parse_item
        from ..items.parser import drop_invisible
        text = drop_invisible(text)
        try:
            item = parse_item(text)
        except ItemParseError:
            return "That isn't an item's text: copy an item, then paste it here."
        self.pending = None
        self._take(item, text, run, on_added, near)
        return ""

    def add_currency_later(self, name: str, amount: float, run, on_added) -> str:
        """A currency picked by name with its amount, valued from the newest exchange hour
        on hand (never a download). '' or why not."""
        match = self.app.exchange_ids().match(name)
        value = loot.exchange_value(match.id if match else "", name, self._tables(),
                                    self._display_names())
        rates = value.rates if value else None
        item_id = self.app.store.add_loot(
            run.run_id, kind="currency", name=name, base_type=name, rarity="Currency",
            item_text="", amount=float(amount), price=1.0, currency=name,
            rates=rates.to_json() if rates else None, rate_hour=rates.hour if rates else None,
            value_div=value.unit_div * amount if value else None, source="exchange")
        self.app.loot.logged()
        on_added(item_id, f"{loot.amount_text(amount)} {loot.short_name(name)}")
        return ""

    def currency_names(self) -> list[str]:
        """What the currency picker offers: the price currencies first, then every name
        the Currency Exchange is known to trade (from the bundled and updated names)."""
        first = self._display_names()
        others = sorted(n for n in self.app.exchange_ids().by_name if n not in first)
        return first + others

    def _exchange_match(self, item):
        app = self.app
        match = app.exchange_ids().match(item.base_type)
        if match is None and (catalogue := app.exchange_catalogue()) is not None:
            match = catalogue.match(item.base_type)
        return match

    def _exchange_known(self, item) -> bool:
        """The price window's rule (price_view.build_price_view): an exchange item, unless it
        is magic, rare or unique and wasn't mapped by hand for every rarity."""
        match = self._exchange_match(item)
        return bool(match and (match.any_rarity
                               or item.rarity not in ("Magic", "Rare", "Unique")))

    # ---- what the app has on hand (never a download) ----

    def _config(self):
        return self.app.price_cache().config

    def _display(self) -> list[tuple[str, str]]:
        return list(self._config().display[:3])

    def _display_names(self) -> list[str]:
        return [name for name, _ in self._display()]

    def _labels(self) -> dict[str, str]:
        return dict(self._display())

    def _tables(self) -> list:
        """The latest exchange hour and the saved past hours, newest first: only what is in
        memory or on disk."""
        league = self.app.pricing_league()
        if not league:
            return []
        cache = self.app.price_cache()
        tables = [cache.cached_table(league)]
        try:
            tables += cache.saved_hours(league)
        except OSError:
            pass
        return [t for t in tables if t is not None]

    def rates_now(self) -> Rates | None:
        """The display currencies' rates from the newest exchange hour on hand (the Runs
        page: a cost, or an item priced for the first time); never a download."""
        return loot.latest_rates(self._tables(), self._display_names())

    def labels(self) -> dict[str, str]:
        return self._labels()

    def display(self) -> list[tuple[str, str]]:
        return self._display()

    def _hour_text(self, hour: int | None) -> str:
        return datetime.fromtimestamp(hour).strftime("%H:%M") if hour else ""

    # ---- the window ----

    def window_widget(self):
        if self.window is None:
            from .loot_window import LootWindow
            self.window = window = LootWindow(self.app.settings.theme_ingame, self._display())
            window.add_clicked.connect(self._add_clicked)
            window.cancelled.connect(self._cancelled)
            window.price_it_clicked.connect(self.price_it)
            window.amount_changed.connect(self._amount_changed)
            window.price_changed.connect(self._price_changed)
            window.focus_changed.connect(self.app._price_window_focus)
        return self.window

    def _open(self, pending: Pending) -> None:
        window = self.window_widget()
        item, run = pending.item, pending.run
        data = self._picture(item)
        if pending.kind == "currency":
            amount = float(item.stack_size[0]) if item.stack_size else 1.0
            window.show_currency(run.name, item.base_type, amount, "", "", data)
            self._amount_changed(amount)
        else:
            window.show_item(run.name, item.name or item.base_type, item.base_type,
                             item.rarity, data)
            note = self._unidentified_note(item)
            if note:
                window.set_status(note)
            if self.searching or self.app._search_job is not None:
                window.set_status(f"Price it waits: {BUSY}.")
        window.open_at(pending.near if pending.near is not None else self._position(window))

    def _unidentified_uniques(self, item) -> tuple[str, ...] | None:
        """An unidentified unique's possible uniques (the trade site's downloaded item list,
        by its base; no request); None for any other item (1.0.1.8)."""
        if item.rarity != "Unique" or "unidentified" not in item.flags:
            return None
        return self.app.site_lists().uniques_on(item.base_type)

    def _unidentified_note(self, item) -> str:
        """Loot mode keeps an unidentified unique as "other" (1.0.1.8, the simpler of the
        user's two choices): this note says how it is priced."""
        names = self._unidentified_uniques(item)
        if names is None:
            return ""
        if len(names) == 1:
            return (f"Unidentified {names[0]} (the only unique on this base): Price it "
                    f"searches its unidentified copies.")
        if names:
            return UNID_PICK_NOTE.format(n=len(names))
        return ("Unidentified unique: Price it searches any unique of this base (the trade "
                "site's item list names none on it).")

    def _picture(self, item) -> bytes | None:
        """The item's picture from the icon cache only (never downloaded here)."""
        from .loot_picture import picture_item
        try:
            url = self.app.picture_link(picture_item({
                "name": item.name or item.base_type, "base_type": item.base_type,
                "rarity": item.rarity}))
        except (OSError, ValueError):
            return None
        return self.app.cached_picture(url) if url else None

    def _position(self, window):
        """Beside the overlay: to its right, or to its left when the right has no room."""
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication
        overlay = self.app.window.frameGeometry()
        screen = (QGuiApplication.screenAt(overlay.center())
                  or QGuiApplication.primaryScreen())
        right = overlay.right() + 8
        if screen is not None and right + window.width() > screen.availableGeometry().right():
            return QPoint(overlay.left() - 8 - window.width(), overlay.top())
        return QPoint(right, overlay.top())

    def _amount_changed(self, amount) -> None:
        pending = self.pending
        if pending is None or pending.kind != "currency" or self.window is None:
            return
        name = pending.item.base_type
        so_far = self._so_far(pending.run.run_id, name)
        label = loot.short_name(name)
        if so_far:
            after = so_far + (amount or 0)
            self.window.set_so_far(f"On this map so far: {loot.amount_text(so_far)} {label} → "
                                   f"{loot.amount_text(after)} after adding")
        else:
            self.window.set_so_far(f"First {label} on this map.")
        value = self._currency_value(pending, amount)
        self.window.set_amount_value(f"≈ {loot.div_text(value)}" if value is not None
                                     else "no exchange price")

    def _so_far(self, run_id: int, name: str) -> float:
        return sum(float(r["amount"]) for r in self.app.store.loot(run_id)
                   if r["kind"] == "currency" and r["name"] == name)

    @staticmethod
    def _currency_value(pending: Pending, amount) -> float | None:
        if amount is None or pending.value is None:
            return None
        return pending.value.unit_div * amount

    def _price_changed(self, price, currency) -> None:
        pending = self.pending
        if pending is None or pending.kind != "other" or self.window is None:
            return
        if price is None:
            self.window.set_value("")
            return
        value = self._value(price, currency, pending.rates)
        rate = loot.rate_text(pending.rates, currency, self._labels(), self._hour_text)
        text = f"≈ {loot.div_text(value)}" if value is not None else "no exchange rate: no value"
        self.window.set_value(f"{text}  ·  {rate}" if value is not None and rate else text)

    @staticmethod
    def _value(price, currency, rates: Rates | None) -> float | None:
        if price is None or not currency:
            return None
        if currency == DIVINE:
            return float(price)
        return rates.value_div(price, currency) if rates is not None else None

    # ---- adding ----

    def _add_clicked(self, amount, price, currency) -> None:
        pending = self.pending
        if pending is None:
            return
        item, run = pending.item, pending.run
        store = self.app.store
        if pending.kind == "currency":
            rates = pending.value.rates if pending.value else None
            value = self._currency_value(pending, amount)
            item_id = store.add_loot(run.run_id, kind="currency", name=item.base_type,
                           base_type=item.base_type, rarity=item.rarity,
                           item_text=pending.text, amount=amount, price=1.0,
                           currency=item.base_type,
                           rates=rates.to_json() if rates else None,
                           rate_hour=rates.hour if rates else None, value_div=value,
                           source="exchange")
            label = f"+{loot.amount_text(amount)} {loot.short_name(item.base_type)}"
            total = self._so_far(run.run_id, item.base_type)
            full_more = (f" ({loot.amount_text(total)} on this map)"
                         if total != amount else "")
        else:
            rates = pending.rates
            value = self._value(price, currency, rates)
            name = item.name or item.base_type
            item_id = store.add_loot(run.run_id, kind="other", name=name, base_type=item.base_type,
                           rarity=item.rarity, item_text=pending.text, amount=1.0,
                           price=price, currency=currency,
                           rates=rates.to_json() if rates and price is not None else None,
                           rate_hour=rates.hour if rates and price is not None else None,
                           value_div=value, source="manual" if price is not None else None)
            label, full_more = f"+{name}", ""
        self.pending = None
        self._close_window()
        if pending.later is not None:   # from the Runs page: its Undo, no overlay note
            self.app.loot.logged()
            pending.later(item_id, label.lstrip("+"))
            return
        self._added(label, run, value, full_more)

    def _added(self, label: str, run, value: float | None, more: str = "") -> None:
        mode = self.app.loot
        worth = f", ≈ {loot.div_text(value)}" if value is not None else ""
        mode.logged()
        mode.say(f"{label} → {run.name}{worth}",
                 f"{label} logged to {run.name}{more}{worth}." +
                 ("" if value is not None else " No price: set one on the Runs page."))

    def _cancelled(self) -> None:
        self.pending = None

    # ---- uniques: priced by themselves ----

    def _add_unique(self, item, text: str, run, later=None) -> None:
        app = self.app
        league = app.pricing_league()
        # copies with unrevealed mods have a price of their own (a Heart of the Well)
        # and so does each enchant (a corrupted Headhunter's, 1.0.16.45)
        key = (league, item.name, item.unrevealed_count(), enchants(item))
        found = self.unique_prices.get(key) if league else None
        row = dict(kind="unique", name=item.name, base_type=item.base_type,
                   rarity=item.rarity, item_text=text, amount=1.0)
        if found is not None:   # priced in the last hour: no second search
            item_id = app.store.add_loot(run.run_id, **row, **self._price_fields(found))
            if later is not None:
                app.loot.logged()
                later(item_id, item.name)
                return
            self._added(f"+{item.name}", run, found.value_div)
            return
        item_id = app.store.add_loot(run.run_id, **row)
        if later is not None:
            later(item_id, item.name)
        reason = self._search_problem()
        if reason:
            self._added_unpriced(item.name, run, reason)
            return
        self._start_search(item, league, lambda found: self._unique_priced(
            item_id, key, item.name, run, found), lambda exc: self._unique_failed(
            item.name, run, exc))
        app.loot.logged()
        app.loot.say(f"+{item.name} → {run.name}, pricing…",
                     f"{item.name} logged to {run.name}; one trade search for its price.")

    def _price_fields(self, found: FoundPrice) -> dict:
        return dict(price=found.price, currency=found.currency,
                    rates=found.rates.to_json() if found.rates else None,
                    rate_hour=found.rates.hour if found.rates else None,
                    value_div=found.value_div, source="trade")

    def _unique_priced(self, item_id: int, key, name: str, run, found: FoundPrice | None):
        if found is None:
            self._added_unpriced(name, run, "no listing like it with a price"
                                 if key[-1] else "no listing with a price")
            return
        self.unique_prices.put(key, found)
        if self.app.store.loot_item(item_id) is not None:   # not removed meanwhile
            self.app.store.update_loot(item_id, **self._price_fields(found))
        self.app.loot.logged()
        self.app.loot.say(f"{name} → {run.name}, ≈ {loot.div_text(found.value_div)}"
                          if found.value_div is not None else f"{name} → {run.name}, "
                          f"{loot.price_text(found.price, found.currency, self._labels())}",
                          f"{name} on {run.name}: {found.text}.")

    def _unique_failed(self, name: str, run, exc) -> None:
        self._added_unpriced(name, run, refused_reason(exc)
                             or self.app._problem_text(exc).rstrip("."))

    def _added_unpriced(self, name: str, run, reason: str) -> None:
        self.app.loot.logged()
        self.app.loot.say(f"+{name} → {run.name}, no price",
                          f"{name} logged to {run.name} without a price: {reason}. "
                          "Set one on the Runs page.")

    # ---- trade searches (a unique, or "Price it") ----

    def _search_problem(self) -> str:
        """Why no trade search can be sent now, or ''."""
        app = self.app
        if self.searching or app._search_job is not None:
            return BUSY
        upgrade = getattr(app, "_upgrade", None)   # Find upgrades (merged in v0.56.0)
        if upgrade is not None and upgrade.search_job is not None:
            return BUSY
        if app.trade_data_task.running:
            return "the trade data update is running"
        if app.league_problem():
            return app.league_problem().rstrip(".")
        if app._contact_problem():
            return "no contact set in Settings"
        return ""

    def _view(self, item):
        from .price_view import build_price_view
        app = self.app
        return build_price_view(item, None, app.trade_stats(),
                                mods_ticked=app.settings.price_mods_ticked,
                                site=app.site_lists(),
                                req_level_ticked=app.settings.price_req_level_ticked)

    def _query(self, item, view=None):
        from ..pricing.query_builder import build_query
        from ..pricing.stat_match import MatchingRules
        stats = self.app.trade_stats()
        rules = stats.rules if stats else MatchingRules.from_file()
        return build_query(item, view or self._view(item), rules)

    def _start_search(self, item, league: str, on_found, on_failed) -> None:
        """One trade search (search + one fetch of the cheapest listings) on a worker
        thread, through the trade client's limiter and pacing. Converted with the exchange
        hours on hand (worked out here, before the thread starts: never a download)."""
        app = self.app
        from .enchant_listings import other_enchant, own_enchants
        view = self._view(item)
        query, own = self._query(item, view), own_enchants(view)
        if query is None:
            on_failed(ValueError("this item can't be searched"))
            return
        trade = app.trade_client()
        tables, config = self._tables(), self._config()
        catalogue = app.exchange_catalogue()
        names = catalogue.currencies if catalogue is not None else {}

        def work(report):
            def wait(seconds):
                report(f"Waiting {math.ceil(seconds)} s for the trade site's limit…")
            check = trade.price_check(query, league, on_wait=wait, by="loot mode")
            like_it = [l for l in check.listings if not other_enchant(l.item, own)]
            return price_from_listings(like_it, tables, config, names)

        def progress(_gen, text):
            if self.window is not None and self.window.isVisible():
                self.window.set_status(text)

        def done(_gen, found):
            self.search_job = None
            on_found(found)

        def failed(_gen, exc):
            self.search_job = None
            on_failed(exc)

        self.search_job = app._run_job(work, progress, done, failed)

    def price_it(self) -> None:
        """The loot window's "Price it": one search for the shown item, only on this click."""
        pending = self.pending
        window = self.window
        if pending is None or pending.kind != "other" or window is None:
            return
        names = self._unidentified_uniques(pending.item)
        if names is not None and len(names) > 1:   # never a search that mixes them
            window.set_status(UNID_PICK_NOTE.format(n=len(names)), bad=True)
            return
        problem = self._search_problem()
        if problem:
            window.set_status(f"Not searched: {problem}.", bad=True)
            return
        generation = pending.generation
        window.price_it.setEnabled(False)
        window.set_status("Searching the trade site…")

        def found(price: FoundPrice | None):
            if self.pending is None or self.pending.generation != generation:
                return   # another item is shown now, or it was added or cancelled
            window.price_it.setEnabled(True)
            if price is None:
                window.set_status("No listing with a price: type one, or add it without.")
                return
            if price.rates is not None:
                self.pending.rates = price.rates
            window.set_status(price.text)
            window.set_price(price.price, price.currency)

        def failed(exc):
            if self.pending is None or self.pending.generation != generation:
                return
            window.price_it.setEnabled(True)
            calm = refused_reason(exc)   # 1.0.6.2: a refusal or its minute, said calmly
            if calm:
                window.set_status(f"Not priced: {calm}.")
                return
            window.set_status(f"Search failed: {self.app._problem_text(exc)}", bad=True)

        self._start_search(pending.item, self.app.pricing_league(), found, failed)

    # ---- the overlay's Costs window (v0.54.0) ----

    def costs_widget(self):
        if self.costs_window is None:
            from .costs_window import CostsWindow
            self.costs_window = window = CostsWindow(self.app.settings.theme_ingame,
                                                     self._display())
            window.saved.connect(self._costs_saved)
            window.changed.connect(self._cost_changed)
            window.focus_changed.connect(self.app._price_window_focus)
        return self.costs_window

    def open_costs(self) -> bool:
        """The Costs button: the loot run's costs as stored, else the last map's (so the
        same setup is one click on Save). False without loot mode."""
        mode = self.app.loot
        if not mode.on or mode.run is None:
            return False
        store, run = self.app.store, mode.run
        window = self.costs_widget()
        if window.isVisible():
            window.close_window()
            return False   # a second click closes it
        stored = store.costs(run.run_id)
        if stored:
            values = {k: (r["amount"], r["currency"]) for k, r in stored.items()}
            note = "Stored for this map: change them and Save."
        elif (last := store.last_costs(run.run_id)) is not None:
            row, costs = last
            started = datetime.fromisoformat(row["started_at"])
            values = {k: (r["amount"], r["currency"]) for k, r in costs.items()}
            note = (f"From the last map with costs ({row['area_name'] or row['area_id']} "
                    f"{started:%H:%M}): Save if this one was the same.")
        else:
            values, note = {}, "No costs stored yet."
        self.costs_run = run
        self.costs_rates = self.rates_now()
        window.show_costs(run.name, values, note)
        for kind in loot.COST_KINDS:
            self._cost_changed(kind)
        position = self._position(window)
        if self.window is not None and self.window.isVisible():   # under the loot window
            position.setY(self.window.frameGeometry().bottom() + 8)
        window.open_at(position)
        return True

    def _cost_changed(self, kind: str) -> None:
        window = self.costs_window
        if window is None:
            return
        amount, currency = window.amount(kind), window.currency[kind]
        if amount is None:
            window.set_value_text(kind, "")
            return
        old = self.app.store.costs(self.costs_run.run_id).get(kind) if self.costs_run else None
        value = loot.cost_fields(old, amount, currency, self.costs_rates)["value_div"]
        window.set_value_text(kind, f"≈ {loot.div_text(value)}" if value is not None
                              else "no rate")

    def _costs_saved(self, values: dict) -> None:
        """Save: every cost as shown, frozen at the rates of now (a cost already stored
        keeps its own rates while they cover its currency); an empty one is removed."""
        run = self.costs_run
        if run is None:
            return
        store, now = self.app.store, self.rates_now()
        for kind, (amount, currency) in values.items():
            if amount is None:
                store.clear_cost(run.run_id, kind)
            else:
                old = store.costs(run.run_id).get(kind)
                store.set_cost(run.run_id, kind, **loot.cost_fields(old, amount, currency, now))
        costs = [r["value_div"] for r in store.costs(run.run_id).values()]
        known = [c for c in costs if c is not None]
        total = loot.div_text(sum(known)) if known else ("no rate" if costs else "none")
        mode = self.app.loot
        mode.say(f"Costs → {run.name} · {total}",
                 f"Costs saved for {run.name}: {total}.")
        mode.logged()

    # ---- closing ----

    def _close_window(self) -> None:
        if self.window is not None and self.window.isVisible():
            self.window.close_window()

    def mode_off(self) -> None:
        """Loot mode went off: an item not added yet is dropped (a running search still
        prices a unique already stored); the Costs window closes without saving."""
        self.pending = None
        self._close_window()
        if self.costs_window is not None and self.costs_window.isVisible():
            self.costs_window.close_window()

    def close(self) -> None:
        self.mode_off()
        for window in (self.window, self.costs_window):
            if window is not None:
                window.outside_clicks.stop()

    def set_theme(self, key: str) -> None:
        for window in (self.window, self.costs_window):
            if window is not None:
                window.set_theme(key)


def enchants(item) -> tuple[str, ...]:
    """The item's enchant lines, as part of the key its price is kept under (1.0.16.45)."""
    return tuple(sorted(s.text for m in item.mods if m.kind in ENCHANT_KINDS for s in m.stats))


def price_from_listings(listings, tables, config, names) -> FoundPrice | None:
    """The median price of the fetched listings (the price window's estimate's median: far
    listings count, as they do there), in the display currency the median calls for, with the rates of the
    newest exchange hour on hand that has a Divine Orb rate. Without any such hour: the
    median of the listings in their most common currency, unconverted."""
    from ..pricing import money
    priced = [l for l in listings if l.amount is not None and l.currency]
    if not priced:
        return None
    table = next((t for t in tables if t is not None and t.rate_of(DIVINE)), None)
    display = [name for name, _ in config.display[:3]]
    labels = dict(config.display[:3])
    if table is not None:
        primary = []
        for l in priced:
            name = money.trade_currency_name(l.currency, names, config)
            value = money.to_primary(l.amount, name, table) if name else None
            if value is not None:
                primary.append(value)
        if primary:
            median = statistics.median(primary)
            unit = money.unit_for(median, table, config)
            price = table.convert(median, unit.name)
            rates = loot.rates_from_table(table, display)
            if price is not None and rates is not None:
                value = rates.value_div(price, unit.name)
                return FoundPrice(price, unit.name, rates, value, len(primary),
                                  _found_text(price, unit.name, labels, len(primary)))
    counts: dict[str, int] = {}
    for l in priced:
        counts[l.currency] = counts.get(l.currency, 0) + 1
    currency_id = max(counts, key=counts.get)
    amounts = [l.amount for l in priced if l.currency == currency_id]
    price = statistics.median(amounts)
    name = money.trade_currency_name(currency_id, names, config) or currency_id
    value = float(price) if name == DIVINE else None
    return FoundPrice(price, name, None, value, len(amounts),
                      _found_text(price, name, labels, len(amounts)) + " (no exchange rate)")


def _found_text(price: float, currency: str, labels, count: int) -> str:
    return (f"Median of the {count} cheapest listing{'s' if count != 1 else ''}: "
            f"{loot.price_text(price, currency, labels)}")
