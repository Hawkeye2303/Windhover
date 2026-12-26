"""Loot mode's Ctrl+Alt+C (v0.51.3, docs/loot.md): one copy and one clipboard read per press;
currency in its small window, merged per map; uniques priced by themselves (one search per
name and hour, never while another trade job runs, unpriced when it fails); other items
with an optional price and "Price it" only on its click; values frozen at the rates of the
moment; nothing downloaded for loot but the searches."""
import tests
import unittest
from unittest import mock

from tests import test_ui
from tests.test_loot_mode import CTRL_ALT_C
from tests.test_ui import RoutingTransport, UiTestCase, item_text



class LootFlowTests(UiTestCase):
    # the price tests' helpers (not their tests: the class isn't imported by name)
    CX, REF = test_ui.PriceResultsTests.CX, test_ui.PriceResultsTests.REF
    market = test_ui.PriceResultsTests.market
    digest = test_ui.PriceResultsTests.digest          # 1 div = 10 chaos = 400 exalted
    app_with = test_ui.PriceResultsTests.app_with
    wait_jobs = test_ui.PriceResultsTests.wait_jobs

    def ready(self, search=None, fetch=None, rates=True):
        from windhover.pricing.prices import CX_TABLE
        from tests.pricing_fakes import fixture, ok
        from tests.test_hotkeys import GAME
        self.transport = RoutingTransport(
            search if search is not None else ok(fixture("trade_search.json")),
            fetch if fetch is not None else ok(fixture("trade_fetch.json")),
            ok(self.digest()) if rates else None)
        app = self.app_with(self.transport)
        if rates:   # an exchange hour already on hand (a price check made it earlier)
            app.price_cache().table("Standard", CX_TABLE)
        self.before = list(self.transport.requests)
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        self.now = 1000.0
        app.copy_waiter()._clock = lambda: self.now
        app.hotkeys.manager._clock = lambda: self.now
        app.toggle_loot()
        self.assertTrue(app.loot.on)
        return app

    def sent_since(self):
        return self.transport.requests[len(self.before):]

    def press(self, app, name):
        """The user's Ctrl+Alt+C in loot mode, through the keyboard hook (v0.51.7: never a
        WM_HOTKEY), the copy reaching the game, the one clipboard read."""
        self.backend.hovered = item_text(name)
        self.now += 2   # past the 1 s repeat guard
        ran = self.backend.press(app.hotkeys.manager, "Ctrl+Alt+C")
        app.copy_waiter().check()
        return ran == [("loot_copy", True)]

    def rows(self, app):
        return [dict(r) for r in app.store.loot(app.loot.run.run_id)]

    # ---- the key ----

    def test_loot_and_find_upgrades_searches_wait_for_each_other(self):
        """v0.56.0 (the merge of loot logging and Find upgrades): one trade job at a time
        across the app (review R-2): a running loot search stops the others starting, and a
        loot search waits for a Find upgrades search."""
        from types import SimpleNamespace
        from windhover.ui import loot_flow
        app = self.make_app()
        flow = app.loot_flow_widget()
        self.assertEqual(app.trade_busy_reason(), "")
        flow.search_job = object()                        # a loot search running
        self.assertEqual(app.trade_busy_reason(),
                         "A loot search is running: try again when it has finished.")
        self.assertEqual(app.upgrade_service().busy_reason(), app.trade_busy_reason())
        flow.search_job = None
        app._upgrade = SimpleNamespace(search_job=object())   # a Find upgrades search
        self.assertEqual(flow._search_problem(), loot_flow.BUSY)
        app._upgrade = SimpleNamespace(search_job=None)
        self.assertNotEqual(flow._search_problem(), loot_flow.BUSY)

    def test_one_copy_and_one_read_per_press(self):
        from windhover.hotkeys.copy import item_copy_events
        app = self.ready()
        self.assertTrue(self.press(app, "chaos"))
        self.assertEqual(self.backend.sent, [item_copy_events(ctrl_held=True, alt_held=True)])
        # the user's C swallowed by the hook, our one copy reached the game (v0.51.7)
        self.assertEqual(self.backend.game_keys, [CTRL_ALT_C])
        self.assertEqual(self.backend.posted, [])
        self.assertEqual(self.backend.reads, 1)
        self.assertTrue(app.loot_flow.window.isVisible())
        self.assertIsNone(app.price_window)                   # not a price check

    def test_ctrl_alt_c_unchanged_outside_loot_mode(self):
        """Off: Ctrl+Alt+C isn't registered or hooked, so the game alone gets it; a stray
        message for its id does nothing (no copy, no read)."""
        app = self.ready()
        app.toggle_loot()
        self.assertFalse(app.loot.on)
        registered = {(m & ~0x4000, v) for m, v in self.backend.registered.values()}
        self.assertNotIn(CTRL_ALT_C, registered)
        self.assertNotIn("loot_copy", app.hotkeys.manager.hook_keys())
        self.assertFalse(self.press(app, "chaos"))
        self.assertEqual((self.backend.sent, self.backend.reads), ([], 0))
        self.assertEqual(self.backend.game_keys, [CTRL_ALT_C])   # the game's own copy
        self.assertIsNone(app.loot_flow)

    # ---- currency ----

    @tests.needs_item_names
    def test_currency_window_adds_the_stack_and_merges_per_map(self):
        app = self.ready()
        self.press(app, "chaos")                              # Chaos Orb, stack of 20
        w = app.loot_flow.window
        self.assertEqual(w.kind, "currency")
        self.assertEqual(w.amount_field.text(), "20")
        self.assertEqual(w.amount_value.text(), "≈ 2.0 div")
        self.assertEqual(w.so_far.text(), "First Chaos on this map.")
        w.add_button.click()
        self.assertFalse(w.isVisible())
        rows = self.rows(app)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["kind"], r["name"], r["amount"], r["price"], r["currency"]),
                         ("currency", "Chaos Orb", 20.0, 1.0, "Chaos Orb"))
        self.assertAlmostEqual(r["value_div"], 2.0)
        self.assertIsNotNone(r["rate_hour"])
        self.assertIn("Rarity: Currency", r["item_text"])
        self.assertEqual(app.window.note_line.notes[0].short, "+20 Chaos → Crypt, ≈ 2.0 div")
        # a second stack: typed down to 5 first; the window shows the total so far
        self.press(app, "chaos")
        self.assertEqual(w.so_far.text(), "On this map so far: 20 Chaos → 40 after adding")
        w.amount_field.setText("5")
        w.amount_field.textEdited.emit("5")
        self.assertEqual(w.so_far.text(), "On this map so far: 20 Chaos → 25 after adding")
        w.add()
        from windhover import loot
        merged = loot.lines(app.store.loot(app.loot.run.run_id))["currency"]
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].amount, 25.0)
        self.assertAlmostEqual(merged[0].value_div, 2.5)
        self.assertAlmostEqual(app.loot.total_div, 2.5)
        self.assertEqual(self.sent_since(), [])               # nothing downloaded for loot

    def test_esc_and_cancel_add_nothing(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        app = self.ready()
        self.press(app, "chaos")
        w = app.loot_flow.window
        w.amount_field.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                               Qt.KeyboardModifier.NoModifier))
        self.assertFalse(w.isVisible())
        self.press(app, "chaos")
        w.cancel_button.click()
        self.assertEqual(self.rows(app), [])

    @tests.needs_item_names
    def test_enter_in_the_field_adds(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        app = self.ready()
        self.press(app, "chaos")
        w = app.loot_flow.window
        w.amount_field.setText("7")
        w.amount_field.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                                               Qt.KeyboardModifier.NoModifier))
        self.assertEqual([r["amount"] for r in self.rows(app)], [7.0])

    @tests.needs_item_names
    def test_currency_without_exchange_data_is_added_without_a_value(self):
        app = self.ready(rates=False)
        self.press(app, "chaos")
        w = app.loot_flow.window
        self.assertEqual(w.amount_value.text(), "no exchange price")
        w.add()
        r = self.rows(app)[0]
        self.assertIsNone(r["value_div"])
        self.assertEqual(self.sent_since(), [])               # never a download for loot

    # ---- uniques ----

    @tests.needs_item_names
    def test_unique_is_added_at_once_and_priced_by_one_search(self):
        app = self.ready()
        self.press(app, "atziris_rule")
        self.assertIsNone(app.loot_flow.window)               # no window for a unique
        rows = self.rows(app)
        self.assertEqual((rows[0]["kind"], rows[0]["name"], rows[0]["value_div"]),
                         ("unique", "Atziri's Rule", None))
        self.wait_jobs(app)
        r = self.rows(app)[0]
        self.assertEqual((r["price"], r["currency"], r["source"]), (6.5, "Exalted Orb", "trade"))
        self.assertAlmostEqual(r["value_div"], 6.5 / 400)
        self.assertEqual([u for u in self.sent_since() if "currency-exchange" in u], [])
        self.assertEqual((self.transport.count("/search/"), self.transport.count("/fetch/")),
                         (1, 1))
        # the same name within the hour: priced from the loot cache, no second search
        self.press(app, "atziris_rule")
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertAlmostEqual(self.rows(app)[1]["value_div"], 6.5 / 400)
        self.assertIn("Atziri's Rule", app.window.note_line.notes[0].short)

    def test_unique_price_kept_an_hour_only(self):
        app = self.ready()
        clock = [0.0]
        from windhover.pricing.cache import TTLCache
        flow = app.loot_flow_widget()
        flow.unique_prices = TTLCache(3600, 500, lambda: clock[0])
        self.press(app, "atziris_rule")
        self.wait_jobs(app)
        clock[0] = 3601
        app.trade_client().cache.clear()   # the trade client's own short cache, too
        self.press(app, "atziris_rule")
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 2)

    def test_unique_not_searched_while_another_trade_job_runs(self):
        app = self.ready()
        app._search_job = object()                            # the price window's Search
        self.press(app, "atziris_rule")
        self.wait_jobs(app)
        app._search_job = None
        self.assertEqual(self.transport.count("/search/"), 0)
        r = self.rows(app)[0]
        self.assertIsNone(r["value_div"])
        self.assertIn("another trade search is running", app.window.note_line.notes[0].full)

    def test_unique_search_failure_leaves_it_unpriced(self):
        from tests.pricing_fakes import ok
        failed = ok({"error": {"code": 3, "message": "Rate limit exceeded"}},
                    {"Retry-After": "600"}, status=429)
        app = self.ready(search=failed)
        self.press(app, "atziris_rule")
        self.wait_jobs(app)
        r = self.rows(app)[0]
        self.assertIsNone(r["value_div"])
        self.assertEqual(app.window.note_line.notes[0].short, "+Atziri's Rule → Crypt, no price")
        self.press(app, "atziris_rule")                       # never retried by itself
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 1)

    def test_search_and_trade_data_wait_for_a_loot_search(self):
        app = self.ready()
        app.loot_flow_widget().search_job = object()
        self.assertEqual(app.start_trade_data_update(),
                         "A loot search is running: try again when it has finished.")
        app.show_price_check(item_text("rare_ring"))
        app.price_window.search_button.click()
        self.assertIn("A loot search is running", app.price_window.results.notice.text())
        app.loot_flow.search_job = None
        self.assertEqual(self.transport.count("/search/"), 0)

    # ---- other items ----

    @tests.needs_item_names
    def test_other_item_with_a_typed_price(self):
        app = self.ready()
        self.press(app, "rare_ring")
        w = app.loot_flow.window
        self.assertEqual(w.kind, "item")
        self.assertEqual(w.item_name.text(), "Plague Whorl")
        self.assertEqual(self.transport.count("/search/"), 0)  # nothing before the click
        w.choose_currency("Chaos Orb")
        w.price_field.setText("5")
        w.price_field.textEdited.emit("5")
        self.assertTrue(w.value.text().startswith("≈ 0.50 div"))
        self.assertIn("1 div = 10 c", w.value.text())
        w.add_button.click()
        r = self.rows(app)[0]
        self.assertEqual((r["kind"], r["price"], r["currency"]), ("other", 5.0, "Chaos Orb"))
        self.assertAlmostEqual(r["value_div"], 0.5)
        self.assertEqual(app.window.note_line.notes[0].short,
                         "+Plague Whorl → Crypt, ≈ 0.50 div")

    def test_other_item_without_a_price(self):
        app = self.ready()
        self.press(app, "rare_ring")
        app.loot_flow.window.add_button.click()
        r = self.rows(app)[0]
        self.assertEqual((r["price"], r["value_div"], r["rates"]), (None, None, None))

    REFUSED = {"error": {"code": 2, "message": "Unknown stat provided: explicit.stat_1"}}

    def test_the_games_icon_character_is_never_stored(self):   # 1.0.15.34
        from tests.test_icon_character import COPY, ICON
        app = self.ready()
        flow = app.loot_flow_widget()
        kept = []
        with mock.patch.object(flow, "_take", lambda item, text, *a: kept.append(text)):
            flow.item_copied(COPY)
            flow.add_later(COPY, object(), None)
        self.assertEqual(kept, [COPY.replace(ICON, "")] * 2)

    def test_a_search_counts_runes(self):   # 1.0.15.51 (left out from 1.0.15.32)
        from tests.test_pseudo_totals import GLOVES, LIFE, STATS
        from windhover.items import parse_item
        app = self.ready()
        with mock.patch.object(app, "trade_stats", lambda: STATS):
            query = app.loot_flow_widget()._query(parse_item(GLOVES)).to_json()
        self.assertIn({"id": LIFE, "disabled": False, "value": {"min": 235}},
                      query["query"]["stats"][0]["filters"])

    def test_a_refused_unique_search_is_said_calmly_and_held_for_a_minute(self):
        """1.0.6.2: the site's own refusal (a 400) leaves the unique unpriced with a calm
        reason; the same unique again within the minute sends nothing (the trade client's
        hold, the price window's rule) and says so."""
        from tests.pricing_fakes import ok
        app = self.ready(search=ok(self.REFUSED, status=400))
        self.press(app, "atziris_rule")
        self.wait_jobs(app)
        note = app.window.note_line.notes[0]
        self.assertEqual(note.short, "+Atziri's Rule → Crypt, no price")
        self.assertIn("the trade site didn't accept this search (HTTP 400: Unknown stat "
                      "provided: explicit.stat_1); the same search isn't sent again for a "
                      "minute", note.full)
        self.assertNotIn("Search failed", note.full)
        self.press(app, "atziris_rule")
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 1)   # held: nothing sent
        self.assertIn("didn't accept this search a moment ago, so it wasn't sent again",
                      app.window.note_line.notes[0].full)
        self.assertEqual([r["value_div"] for r in self.rows(app)], [None, None])

    def test_a_refused_price_it_is_said_calmly_and_held_for_a_minute(self):
        from tests.pricing_fakes import ok
        app = self.ready(search=ok(self.REFUSED, status=400))
        self.press(app, "rare_ring")
        w = app.loot_flow.window
        w.price_it.click()
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertTrue(w.status.text().startswith("Not priced: the trade site didn't accept "
                                                   "this search (HTTP 400"), w.status.text())
        self.assertNotEqual(w.status.property("tone"), "bad")   # calm, not red
        self.assertTrue(w.price_it.isEnabled())
        w.price_it.click()                                      # within the minute
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertIn("a moment ago, so it wasn't sent again; it can go in",
                      w.status.text())

    @tests.needs_item_names
    def test_price_it_searches_only_on_its_click(self):
        app = self.ready()
        self.press(app, "rare_ring")
        w = app.loot_flow.window
        self.assertEqual(self.transport.count("/search/"), 0)
        w.price_it.click()
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertEqual(w.price_field.text(), "6.5")
        self.assertEqual(w.currency, "Exalted Orb")
        self.assertIn("Median of the 4 cheapest listings", w.status.text())
        w.add()
        self.assertAlmostEqual(self.rows(app)[0]["value_div"], 6.5 / 400)

    def unidentified_unique(self, app, base):
        """An unidentified unique on `base`, with the trade site's item list saved."""
        import json
        from tests.test_unidentified import DIAMOND_UNIQUES, UNID_UNIQUE_DIAMOND
        entries = [{"name": n, "type": "Diamond", "flags": {"unique": True}}
                   for n in DIAMOND_UNIQUES]
        entries.append({"name": "Against the Darkness", "type": "Time-Lost Diamond",
                        "flags": {"unique": True}})
        (app.trade_data_dir / "items.json").write_text(json.dumps(
            {"result": [{"id": "jewel", "entries": entries}]}), encoding="utf-8")
        app._site_lists = None
        self.backend.hovered = UNID_UNIQUE_DIAMOND.replace("\nDiamond\n", f"\n{base}\n")
        self.now += 2
        self.backend.press(app.hotkeys.manager, "Ctrl+Alt+C")
        app.copy_waiter().check()

    def test_an_unidentified_unique_stays_other_with_a_note(self):
        """1.0.1.8: loot mode doesn't show the picker; several possible uniques: a note,
        and Price it sends nothing (a search would mix them); one: Price it searches it."""
        from windhover.ui.loot_flow import UNID_PICK_NOTE
        app = self.ready()
        self.unidentified_unique(app, "Diamond")
        w = app.loot_flow.window
        self.assertEqual(app.loot_flow.pending.kind, "other")
        self.assertEqual(w.status.text(), UNID_PICK_NOTE.format(n=8))
        w.price_it.click()
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 0)
        w.add()   # logged as other, without a value
        self.assertEqual(self.rows(app)[0]["kind"], "other")
        self.unidentified_unique(app, "Time-Lost Diamond")
        self.assertIn("Against the Darkness", w.status.text())
        w.price_it.click()
        self.wait_jobs(app)
        self.assertEqual(self.transport.count("/search/"), 1)

    @tests.needs_item_names
    def test_a_new_press_replaces_the_item_not_added(self):
        app = self.ready()
        self.press(app, "rare_ring")
        self.press(app, "chaos")
        self.assertEqual(app.loot_flow.window.kind, "currency")
        self.assertEqual(app.window.note_line.notes[0].short, "Previous item not added")
        self.assertEqual(self.rows(app), [])

    def test_loot_mode_off_closes_the_window_unadded(self):
        app = self.ready()
        self.press(app, "rare_ring")
        app.toggle_loot()
        self.assertFalse(app.loot_flow.window.isVisible())
        self.assertIsNone(app.loot_flow.pending)
        self.assertEqual(self.rows(app) if app.loot.run else [], [])

    def test_window_never_takes_focus_when_it_opens(self):
        from PySide6.QtCore import Qt
        app = self.ready()
        self.press(app, "chaos")
        w = app.loot_flow.window
        self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertFalse(w.typing)
        for button in (w.add_button, w.cancel_button, w.price_it):
            self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_logging_never_downloads_a_picture(self):
        """The window shows a cached picture or the plain symbol; nothing is requested."""
        app = self.ready()
        asked = []
        app.request_icon = lambda *a, **k: asked.append(a)
        app.load_pictures = lambda *a, **k: asked.append(a)
        for name in ("chaos", "rare_ring", "atziris_rule"):
            self.press(app, name)
            if app.loot_flow.window is not None and app.loot_flow.window.isVisible():
                self.assertFalse(app.loot_flow.window.picture.shown)   # the plain symbol
                app.loot_flow.window.add()
        self.wait_jobs(app)
        self.assertEqual(asked, [])
        self.assertIsNone(app._icons)                          # the loader isn't even built

    @tests.needs_item_names
    def test_the_rates_are_frozen(self):
        """A later exchange hour never changes a stored value; a corrected price uses the
        stored rates."""
        from windhover import loot
        app = self.ready()
        self.press(app, "rare_ring")
        w = app.loot_flow.window
        w.price_field.setText("40")
        w.add()
        r = self.rows(app)[0]
        self.assertAlmostEqual(r["value_div"], 0.1)
        rates = loot.Rates.from_json(r["rates"])
        self.assertAlmostEqual(rates.value_div(80, "Exalted Orb"), 0.2)   # the old rate


    # ---- the overlay's Costs window (v0.54.0) ----

    def other_run(self, app):
        """The loot run becomes the earlier map: a new map is played (loot mode goes off
        by itself) and loot mode is switched on again for it."""
        from tests.test_loot_runs import play_maps
        earlier = app.loot.run.run_id
        play_maps(app, 1, first_seed=900)
        app.flush()
        self.assertFalse(app.loot.on)
        app.toggle_loot()
        self.assertTrue(app.loot.on)
        self.assertNotEqual(app.loot.run.run_id, earlier)
        return earlier

    def test_costs_button_only_while_loot_mode_is_on(self):
        app = self.ready()
        self.assertTrue(app.window.costs_button.isVisibleTo(app.window))
        app.toggle_loot()
        self.assertFalse(app.window.costs_button.isVisibleTo(app.window))
        self.assertFalse(app.loot_flow_widget().open_costs())   # nothing without loot mode

    @tests.needs_item_names
    def test_costs_start_with_the_last_maps_and_save_at_once(self):
        from windhover import loot
        app = self.ready()
        other = self.other_run(app)
        rates = loot.Rates({"Exalted Orb": 400.0, "Chaos Orb": 10.0, "Divine Orb": 1.0}, 1)
        for kind, amount, currency in (("waystone", 20, "Chaos Orb"),
                                       ("other", 1, "Divine Orb")):
            app.store.set_cost(other, kind, **loot.cost_fields(None, amount, currency, rates))
        app.window.costs_button.click()
        w = app.loot_flow.costs_window
        self.assertTrue(w.isVisible())
        self.assertEqual(w.window_title.text(), f"Costs · {app.loot.run.name}")
        self.assertIn("From the last map with costs", w.note.text())
        self.assertEqual(w.entries(), {"waystone": (20.0, "Chaos Orb"),
                                       "tablets": (None, "Chaos Orb"),
                                       "other": (1.0, "Divine Orb")})
        self.assertEqual(w.values["waystone"].text(), "≈ 2.0 div")   # 1 div = 10 c now
        w.save_button.click()                                       # the same setup: Save
        self.assertFalse(w.isVisible())
        stored = app.store.costs(app.loot.run.run_id)
        self.assertEqual({k: (r["amount"], r["currency"]) for k, r in stored.items()},
                         {"waystone": (20.0, "Chaos Orb"), "other": (1.0, "Divine Orb")})
        self.assertAlmostEqual(stored["waystone"]["value_div"], 2.0)
        note = app.loot.notes()[0]
        self.assertEqual(note.short, f"Costs → {app.loot.run.name} · 3.0 div")
        # opened again: what is stored for this map, changed and saved
        app.window.costs_button.click()
        self.assertIn("Stored for this map", w.note.text())
        w.fields["tablets"].setText("5")
        w.fields["tablets"].textEdited.emit("5")
        self.assertEqual(w.values["tablets"].text(), "≈ 0.50 div")
        w.chips["tablets"]["Divine Orb"].click()
        self.assertEqual(w.values["tablets"].text(), "≈ 5.0 div")
        w.fields["other"].setText("")
        w.add()                                                     # Enter does the same
        stored = app.store.costs(app.loot.run.run_id)
        self.assertEqual(sorted(stored), ["tablets", "waystone"])
        self.assertEqual(stored["tablets"]["currency"], "Divine Orb")

    def test_costs_esc_cancel_and_outside_save_nothing(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        app = self.ready()
        app.window.costs_button.click()
        w = app.loot_flow.costs_window
        w.fields["waystone"].setText("3")
        w.fields["waystone"].keyPressEvent(QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertFalse(w.isVisible())
        app.window.costs_button.click()
        self.assertEqual(w.entries()["waystone"], (None, "Chaos Orb"))   # nothing kept
        w.fields["waystone"].setText("3")
        w.cancel_button.click()
        self.assertEqual(app.store.costs(app.loot.run.run_id), {})
        app.window.costs_button.click()
        w.fields["waystone"].setText("3")
        app.toggle_loot()                                           # loot mode off: closed
        self.assertFalse(w.isVisible())
        self.assertEqual(app.store.costs(app.loot.run.run_id if app.loot.run else 0), {})

    def test_costs_enter_saves(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        app = self.ready()
        app.window.costs_button.click()
        w = app.loot_flow.costs_window
        w.fields["waystone"].setText("4")
        w.fields["waystone"].keyPressEvent(QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        self.assertFalse(w.isVisible())
        self.assertEqual(app.store.costs(app.loot.run.run_id)["waystone"]["amount"], 4.0)

    def test_costs_window_never_takes_focus_when_it_opens(self):
        from PySide6.QtCore import Qt
        app = self.ready()
        app.window.costs_button.click()
        w = app.loot_flow.costs_window
        self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertFalse(w.typing)
        for button in (w.save_button, w.cancel_button,
                       *[b for chips in w.chips.values() for b in chips.values()]):
            self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.NoFocus)
        for field in w.fields.values():
            self.assertEqual(field.focusPolicy(), Qt.FocusPolicy.ClickFocus)
        self.assertEqual([b.text() for b in w.chips["waystone"].values()
                          if b.isVisibleTo(w)], ["c", "div"])


    # ---- loot added afterwards, from the Runs page (v0.55.0) ----

    def runs_page_with_an_earlier_map(self):
        """Loot mode off; a second map played, so the first is an earlier run; the Runs
        page open with the earlier map's block open."""
        from tests.test_loot_runs import play_maps
        app = self.ready()
        earlier = app.loot.run.run_id
        app.toggle_loot()
        play_maps(app, 1, first_seed=900)
        app.flush()
        app.open_main_window()
        app.main_window.show_page("Runs")
        page = app.main_window.runs_page
        page.league_filter.setCurrentIndex(0)
        page.refresh()
        self.assertTrue(page.toggle_run(earlier))
        return app, page, earlier

    def test_log_loot_to_an_earlier_run(self):
        from windhover.ui.loot_mode import run_label
        app, page, earlier = self.runs_page_with_an_earlier_map()
        detail = page.details[earlier]
        self.assertEqual(detail.log_button.text(), "Log loot to this run")
        detail.log_button.click()
        self.assertTrue(app.loot.on)
        self.assertEqual(app.loot.run.run_id, earlier)
        label = run_label(app.store.run_row(earlier))
        self.assertRegex(label, r"^.+ \d\d:\d\d$")                  # today: "Seepage 18:56"
        self.assertEqual(app.loot.notes()[0].short.split(" · ")[0], f"Loot → {label}")
        self.assertIn(label, app.window.loot_button.toolTip())
        app.loot.check()                       # the map being played isn't the loot run
        self.assertTrue(app.loot.on)
        self.assertEqual(page.details[earlier].log_button.text(), "Stop logging loot")
        self.press(app, "rare_ring")           # Ctrl+Alt+C logs to the earlier run
        app.loot_flow.window.add()
        self.assertEqual([r["name"] for r in app.store.loot(earlier)], ["Plague Whorl"])
        page.details[earlier].log_button.click()   # the button switches it off again
        self.assertFalse(app.loot.on)

    def test_logging_to_an_earlier_run_ends_at_a_new_map(self):
        from tests.test_loot_runs import play_maps
        app, page, earlier = self.runs_page_with_an_earlier_map()
        page.details[earlier].log_button.click()
        self.assertTrue(app.loot.on)
        play_maps(app, 1, first_seed=950)
        app.loot.check()
        self.assertFalse(app.loot.on)

    def test_log_loot_needs_the_game(self):
        app, page, earlier = self.runs_page_with_an_earlier_map()
        self.backend.window = None                 # the game closed
        app.hotkeys.manager.update_focus()
        page.details[earlier].log_button.click()
        self.assertFalse(app.loot.on)
        self.assertIn("isn't running", page.details[earlier].note.text())

    @tests.needs_item_names
    def test_add_a_pasted_item_and_undo(self):
        app, page, earlier = self.runs_page_with_an_earlier_map()
        reads = self.backend.reads if hasattr(self.backend, "reads") else None
        detail = page.details[earlier]
        detail.add_button.click()
        self.assertTrue(detail.add_panel.isVisibleTo(detail))
        detail.add_panel.paste.pasted.emit(item_text("chaos"))      # the user's Ctrl+V
        w = app.loot_flow.window
        self.assertTrue(w.isVisible())
        self.assertIn(app.store.run_row(earlier)["area_name"] or "", w.window_title.text())
        w.amount_field.setText("12")
        w.add()
        rows = [dict(r) for r in app.store.loot(earlier)]
        self.assertEqual([(r["name"], r["amount"]) for r in rows], [("Chaos Orb", 12.0)])
        self.assertIsNotNone(rows[0]["value_div"])                  # the rates of now
        self.assertTrue(page.undo_button.isVisibleTo(page))
        self.assertIn("Added", page.undo_text.text())
        page.undo_loot()
        self.assertEqual(app.store.loot(earlier), [])
        if reads is not None:
            self.assertEqual(self.backend.reads, reads)             # no clipboard read

    def test_add_a_pasted_rare_with_a_price(self):
        app, page, earlier = self.runs_page_with_an_earlier_map()
        page.details[earlier].add_panel.paste.pasted.emit(item_text("rare_ring"))
        w = app.loot_flow.window
        w.price_field.setText("40")
        w.add()
        row = app.store.loot(earlier)[0]
        self.assertEqual((row["name"], row["price"]), ("Plague Whorl", 40.0))
        self.assertEqual(self.sent_since(), [])                      # no search unasked

    @tests.needs_item_names
    def test_add_a_currency_by_name(self):
        app, page, earlier = self.runs_page_with_an_earlier_map()
        panel = page.details[earlier].add_panel
        panel.currency.setCurrentText("Divine Orb")
        panel.amount.setText("2")
        panel.add.click()
        row = app.store.loot(earlier)[0]
        self.assertEqual((row["name"], row["amount"], row["value_div"]),
                         ("Divine Orb", 2.0, 2.0))
        panel = page.details[earlier].add_panel                     # the block was rebuilt
        panel.currency.setCurrentText("Divine Orb")
        panel.add.click()                                            # no amount
        self.assertEqual(page.details[earlier].note.text(), "Type how many.")

    def test_not_an_item_says_so(self):
        app, page, earlier = self.runs_page_with_an_earlier_map()
        page.details[earlier].add_panel.paste.pasted.emit("hello")
        self.assertIn("isn't an item", page.details[earlier].note.text())
        self.assertEqual(app.store.loot(earlier), [])

    def test_a_rate_from_after_the_map_is_marked(self):
        from datetime import datetime, timedelta
        from windhover import loot
        app, page, earlier = self.runs_page_with_an_earlier_map()
        run = app.store.run_row(earlier)
        self.assertIsNotNone(run["ended_at"])
        end = datetime.fromisoformat(run["ended_at"])
        for name, hour in (("Exalted Orb", end - timedelta(hours=2)),
                           ("Chaos Orb", end + timedelta(days=1))):
            rates = loot.Rates({"Exalted Orb": 400.0, "Chaos Orb": 10.0, "Divine Orb": 1.0,
                                name: {"Exalted Orb": 400.0, "Chaos Orb": 10.0}[name]},
                               int(hour.timestamp()))
            app.store.add_loot(earlier, kind="currency", name=name, base_type=name,
                               rarity="Currency", amount=10, price=1.0, currency=name,
                               rates=rates.to_json(), rate_hour=rates.hour, value_div=0.5,
                               source="exchange")
        page.refresh_keeping_view()
        lines = {w.line.name: w for w in page.details[earlier].lines}
        self.assertFalse(lines["Exalted Orb"].later)
        self.assertTrue(lines["Chaos Orb"].later)
        self.assertTrue(lines["Chaos Orb"].rate.text().endswith("· later"))
        later = end + timedelta(days=1)
        self.assertIn(f"{later.day} {later:%b}", lines["Chaos Orb"].rate._tip)
        self.assertIn("later than the map", lines["Chaos Orb"].rate._tip)


if __name__ == "__main__":
    unittest.main()
