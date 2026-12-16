"""Loot on the Runs page (v0.51.4, docs/loot.md): the Profit column (runs without loot show
nothing), the totals, a click opens a run's loot, edits at the stored rates, move and remove
with Undo, the costs, the item tooltip, pictures only from the cache or on "Load N
pictures"; and loot kept through Rebuild and the start's catch-up."""
import unittest

from windhover import loot
from tests.test_ui import UiTestCase, item_text

OLD = loot.Rates({"Exalted Orb": 400.0, "Chaos Orb": 10.0, "Divine Orb": 1.0}, 1_796_400_000)
NOW = loot.Rates({"Exalted Orb": 200.0, "Chaos Orb": 5.0, "Divine Orb": 1.0}, 1_796_500_000)


def play_maps(app, n: int, area: str = "MapSeepage", first_seed: int = 100) -> None:
    """n maps entered one after another in the last minute, as live play writes them."""
    from datetime import datetime, timedelta
    base = datetime.now() - timedelta(seconds=50)
    with open(app.settings.client_txt, "ab") as fh:
        for i in range(n):
            t = base + timedelta(seconds=5 * i)
            fh.write(f"{t:%Y/%m/%d %H:%M:%S} 1 a [DEBUG Client 1] Generating level 80 area "
                     f"\"{area}\" with seed {first_seed + i}\r\n".encode())
    app.refresh()


class LootRunsTests(UiTestCase):
    def open(self):
        app = self.make_app()
        app.open_main_window()
        app.main_window.show_page("Runs")
        page = app.main_window.runs_page
        page.league_filter.setCurrentIndex(0)          # all leagues
        self.run_id = next(page.table.run_id(r) for r in range(page.row_count)
                           if page.table.run_id(r) is not None)
        app.loot_flow_widget().rates_now = lambda: NOW
        return app, page

    def add(self, app, kind, name, amount, price, currency, value, rates=OLD, text=""):
        return app.store.add_loot(self.run_id, kind=kind, name=name, base_type=name,
                                  rarity={"currency": "Currency", "unique": "Unique"}.get(
                                      kind, "Rare"), item_text=text, amount=amount,
                                  price=price, currency=currency,
                                  rates=rates.to_json() if rates else None,
                                  rate_hour=rates.hour if rates else None, value_div=value)

    def stocked(self):
        app, page = self.open()
        self.add(app, "currency", "Chaos Orb", 20, 1.0, "Chaos Orb", 2.0)
        self.add(app, "currency", "Chaos Orb", 5, 1.0, "Chaos Orb", 0.5)
        self.add(app, "unique", "Atziri's Rule", 1, 6.5, "Exalted Orb", 6.5 / 400,
                 text=item_text("atziris_rule"))
        self.add(app, "other", "Plague Whorl", 1, None, None, None, rates=None,
                 text=item_text("rare_ring"))
        page.refresh()
        return app, page

    def row_of_run(self, page):
        return next(r for r in range(page.row_count) if page.table.run_id(r) == self.run_id)

    # ---- the table ----

    def money(self, page, row):
        from windhover.ui.run_table import COSTS, PROFIT, REVENUE
        return tuple(page.cell(row, c) for c in (REVENUE, COSTS, PROFIT))

    def tones(self, page, row):
        from windhover.ui.run_table import COSTS, PROFIT, REVENUE
        cells = page.table.model().rows[row].tones
        return tuple(cells[c] for c in (REVENUE, COSTS, PROFIT))

    def test_revenue_costs_profit_columns_and_totals(self):
        """v0.52.0: Revenue, Costs and Profit in div; costs in the theme's bad, profit good
        or bad; nothing for a run with neither."""
        app, page = self.open()
        row = self.row_of_run(page)
        self.assertEqual(self.money(page, row), ("", "", ""))   # nothing, not zero
        self.assertEqual(page.session_money, "")
        self.assertFalse(page.loot_line.isVisibleTo(page))
        app.store.set_cost(self.run_id, "waystone", amount=1, currency="Divine Orb",
                           rates=OLD.to_json(), rate_hour=OLD.hour, value_div=1.0)
        page.refresh()                                         # costs only: the loss shows
        self.assertEqual(self.money(page, row), ("", "1.0 div", "−1.0 div"))
        self.assertEqual(self.tones(page, row)[1:], ("bad", "bad"))
        self.add(app, "currency", "Chaos Orb", 20, 1.0, "Chaos Orb", 2.0)
        app.store.set_cost(self.run_id, "waystone", amount=40, currency="Exalted Orb",
                           rates=OLD.to_json(), rate_hour=OLD.hour, value_div=0.1)
        page.refresh()
        self.assertEqual(self.money(page, row), ("2.0 div", "0.10 div", "+1.9 div"))
        self.assertEqual(self.tones(page, row), ("", "bad", "good"))
        self.assertEqual(page.session_money, "revenue 2.0 div · costs 0.10 div · profit +1.9 div")
        group = page.table.model().rows[0]
        self.assertEqual(group.extra["money"], [("revenue 2.0 div", ""),
                                                ("costs 0.10 div", "bad"),
                                                ("profit +1.9 div", "good")])
        self.assertTrue(page.loot_line.isVisibleTo(page))
        self.assertIn("profit +1.9 div · 1 run with loot or costs", page.loot_line.text())
        self.assertEqual(page.loot_line.tones(), ["", "bad", "good"])

    def test_no_league_areas_column_but_a_tag(self):
        from windhover.ui.run_table import AREAS, NAME
        app, page = self.open()
        self.assertTrue(page.table.isColumnHidden(AREAS))
        with app.store.db:
            app.store.db.executemany(
                "INSERT INTO sub_areas (run_id, area_id, seed, run_type, area_level, "
                "area_name, seconds) VALUES (?, ?, ?, 'abyss', 80, 'Abyss', ?)",
                [(self.run_id, "AbyssA", 1, 100.0), (self.run_id, "AbyssB", 2, 51.0)])
        page.refresh()
        row = self.row_of_run(page)
        self.assertEqual(page.table.model().rows[row].extra["tag"], "Abyss ×2")
        tip = page.table.model().data(page.table.model().index(row, NAME),
                                      __import__("PySide6.QtCore").QtCore.Qt.ItemDataRole.ToolTipRole)
        self.assertIn("League areas: Abyss ×2 · 2:31", tip)
        page.toggle_run(self.run_id)                            # in full in the open run
        self.assertIn("Abyss ×2 · 2:31", page.details[self.run_id].areas.text())

    def test_the_name_keeps_room_in_a_narrow_window(self):
        from tests.layout_check import settle
        from windhover.ui.run_table import NAME, PROFIT, REVENUE
        app, page = self.stocked()
        app.store.set_league([self.run_id], "HC Conquerors of Wraeclast")
        page.refresh()
        for theme in ("gold", "blue", "violet"):
            app.main_window.set_theme(theme)
            app.main_window.resize(1024, 640)
            settle()
            from PySide6.QtGui import QFontMetricsF
            body = QFontMetricsF(page.table.theme.font("body"))
            width = page.table.horizontalHeader().sectionSize(NAME)
            # "Seepage" and a little more (the columns give way first: league, bar, padding,
            # then Revenue and Costs, v0.79.19)
            self.assertGreaterEqual(width, body.horizontalAdvance("Seepage") + 8, theme)
            # nothing cut on the right: every shown column fits the table (v0.79.19; a
            # theme switch had hidden it, the columns then ran past the edge)
            header = page.table.horizontalHeader()
            self.assertLessEqual(header.length(), page.table.viewport().width(), theme)
            self.assertFalse(page.table.isColumnHidden(PROFIT), theme)
            app.main_window.resize(1280, 800)
            settle()
            self.assertGreaterEqual(page.table.horizontalHeader().sectionSize(NAME),
                                    body.averageCharWidth() * 14, theme)
            self.assertFalse(page.table.isColumnHidden(REVENUE), theme)   # back with room

    def heights(self, page):
        """Each table row's height against what its content calls for."""
        table = page.table
        wrong = []
        for i, row in enumerate(table.model().rows):
            want = (row.height if row.detail is not None else
                    (table.day_height if row.day else table.group_height) - (0 if i else 12)
                    if row.group else table.row_height)
            if table.rowHeight(i) != max(1, want):
                wrong.append((i, row.title or row.cells[1] if not row.detail else "detail",
                              table.rowHeight(i), want))
        return wrong

    def test_rows_return_to_their_height_after_closing(self):
        """v0.51.8 (the maintainer's report): after a run's loot was opened and closed, that row
        and others stayed tall. Every row's height comes from its content every time."""
        from tests.layout_check import settle
        app, page = self.stocked()
        play_maps(app, 8)
        page.refresh()
        runs = [page.table.run_id(r) for r in range(page.row_count)
                if page.table.run_id(r) is not None]
        for theme in ("gold", "blue", "violet"):
            app.main_window.set_theme(theme)
            for run_id in runs * 2:           # open and close every run, in turn, twice
                page.toggle_run(run_id)
                settle()
                self.assertEqual(self.heights(page), [], (theme, "open", run_id))
                page.toggle_run(run_id)
                settle()
                self.assertEqual(self.heights(page), [], (theme, "closed", run_id))
            for run_id in runs:                # several open at once, then all closed
                page.toggle_run(run_id)
                settle()
            self.assertEqual(self.heights(page), [], theme)
            for run_id in runs:
                page.toggle_run(run_id)
                settle()
            self.assertEqual(self.heights(page), [], theme)
            self.assertEqual(page.expanded, set())

    # ---- updates by themselves (v0.51.9) ----

    def runs_shown(self, page):
        return [page.table.run_id(r) for r in range(page.row_count)
                if page.table.run_id(r) is not None]

    def test_a_new_map_shows_at_once_keeping_what_is_open_and_selected(self):
        """The maintainer's report: a new map appeared only after switching pages. Live
        tracking's own events update the shown page; no timer."""
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        first = self.runs_shown(page)
        page.table.selectRow(self.row_of_run(page))
        play_maps(app, 1, first_seed=500)                     # one new map (app.refresh)
        now = self.runs_shown(page)
        self.assertEqual(len(now), len(first) + 1)
        self.assertIn(self.run_id, page.expanded)             # still open …
        self.assertIn(self.run_id, page.details)              # … and its block is back
        self.assertEqual(page.selected_run_ids(), [self.run_id])

    def test_scroll_position_is_kept(self):
        from tests.layout_check import settle
        app, page = self.open()
        play_maps(app, 30)
        page.refresh()
        app.main_window.resize(1024, 640)
        settle()
        bar = page.table.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        top = page._row_key(page.table.rowAt(0))
        offset = page.table.rowViewportPosition(page.table.rowAt(0))
        play_maps(app, 1, first_seed=900)                     # a new row above
        settle()
        i = page.table.rowAt(0)
        self.assertEqual(page._row_key(i), top)               # the same run at the top
        self.assertEqual(page.table.rowViewportPosition(i), offset)

    def test_at_the_top_a_new_run_shows_at_the_top(self):
        app, page = self.open()
        play_maps(app, 3)
        self.assertEqual(page.table.verticalScrollBar().value(), 0)
        newest = self.runs_shown(page)[0]
        self.assertEqual(app.store.run_row(newest)["seed"], 102)

    def test_loot_logged_in_game_shows_at_once(self):
        from windhover.ui.run_table import PROFIT
        app, page = self.open()
        before = page.cell(self.row_of_run(page), PROFIT)
        self.add(app, "currency", "Chaos Orb", 20, 1.0, "Chaos Orb", 2.0)
        app.loot.logged()                                      # what loot_flow calls
        self.assertEqual(before, "")
        self.assertEqual(page.cell(self.row_of_run(page), PROFIT), "+2.0 div")

    def test_an_edit_in_progress_is_not_thrown_away(self):
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        line = page.details[self.run_id].lines[1]
        line.start_edit()
        line.price_field.setText("13")
        n = len(self.runs_shown(page))
        play_maps(app, 1, first_seed=700)
        self.assertIs(page.details[self.run_id].lines[1], line)   # the same widgets
        self.assertEqual(line.price_field.text(), "13")
        self.assertEqual(len(self.runs_shown(page)), n)           # waits …
        line.end_edit()                                           # … until it ends
        self.assertEqual(len(self.runs_shown(page)), n + 1)

    def test_hidden_page_reads_nothing(self):
        app, page = self.open()
        app.main_window.show_page("Session")
        calls = []
        page.refresh = lambda: calls.append(1)
        play_maps(app, 1, first_seed=800)
        self.assertEqual(calls, [])

    def test_a_click_opens_the_runs_loot_grouped(self):
        app, page = self.stocked()
        n = page.row_count
        index = page.table.model().index(self.row_of_run(page), 1)
        page.table.clicked.emit(index)
        self.assertEqual(page.row_count, n + 1)
        detail = page.details[self.run_id]
        names = [(w.line.kind, w.line.name, w.amount.text(), w.value.text())
                 for w in detail.lines]
        self.assertEqual(names, [("currency", "Chaos Orb", "25", "2.5 div"),
                                 ("unique", "Atziri's Rule", "1", "0.02 div"),
                                 ("other", "Plague Whorl", "1", "no price")])
        self.assertEqual(detail.lines[0].rate.text(), "1 div = 10 c · " +
                         detail.hour_text(OLD.hour))
        self.assertEqual(detail.lines[1].price.text(), "6.5 ex")
        self.assertEqual(set(detail.costs), {"waystone", "tablets", "other"})   # a map
        self.assertTrue(detail.totals.text().startswith("revenue 2.5 div"))
        page.table.clicked.emit(page.table.model().index(self.row_of_run(page), 1))
        self.assertEqual(page.row_count, n)                    # closed again

    def test_the_run_reads_as_two_blocks_with_a_totals_row(self):
        """v0.55.3: Loot and Costs under section headings with a divider between them;
        group headings with their count and value; the column header; the buttons at the
        Loot block's end; the costs' total in red; Revenue, Costs and Profit at the end."""
        from PySide6.QtWidgets import QFrame
        from windhover.ui import kit
        app, page = self.stocked()
        app.store.set_cost(self.run_id, "waystone", amount=20, currency="Chaos Orb",
                           rates=OLD.to_json(), rate_hour=OLD.hour, value_div=2.0)
        page.refresh()
        page.toggle_run(self.run_id)
        detail = page.details[self.run_id]
        self.assertIsInstance(detail.loot_heading, kit.Heading)
        self.assertIsInstance(detail.costs_heading, kit.Heading)
        self.assertEqual((detail.loot_heading.text(), detail.costs_heading.text()),
                         ("Loot", "Costs"))
        self.assertEqual({k: h.text() for k, h in detail.group_headings.items()},
                         {"currency": "Currency · 1 · 2.5 div",
                          "unique": "Uniques · 1 · 0.02 div",
                          "other": "Other · 1 · no price"})
        self.assertEqual([detail.header.amount.text(), detail.header.price.text(),
                          detail.header.rate.text(), detail.header.value.text()],
                         ["Amount", "Price", "Rate", "Value"])
        # order: lines, then the buttons, then a divider, then the costs, then the totals
        order = [detail.layout().itemAt(i).widget() or detail.layout().itemAt(i).layout()
                 for i in range(detail.layout().count())]

        def where(w):
            return next(i for i, item in enumerate(order) if item is w or (
                hasattr(item, "indexOf") and item.indexOf(w) >= 0))
        last_line = where(detail.lines[-1])
        buttons = where(detail.log_button)
        divider = next(i for i, item in enumerate(order) if isinstance(item, QFrame)
                       and item.property("role") == "divider")
        self.assertLess(last_line, buttons)
        self.assertLess(buttons, divider)
        self.assertLess(divider, where(detail.costs_heading))
        self.assertLess(where(detail.costs["other"]), where(detail.bottom))
        self.assertEqual(detail.costs_total.text(), "2.0 div")
        self.assertEqual(detail.costs_total.property("role"), "bad")
        shown = {k: (f.text(), f.property("role")) for k, (label, f)
                 in detail.totals.parts.items() if not label.isHidden()}
        self.assertEqual(shown, {"revenue": ("2.5 div", "accent"), "costs": ("2.0 div", "bad"),
                                 "profit": ("+0.52 div", "good")})
        self.assertTrue(detail.totals.text().startswith("revenue 2.5 div"))

    def test_editing_uses_the_stored_rates(self):
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        unique = page.details[self.run_id].lines[1]
        unique.start_edit()
        unique.price_field.setText("13")
        unique.save_edit()
        row = [r for r in app.store.loot(self.run_id) if r["kind"] == "unique"][0]
        self.assertAlmostEqual(row["value_div"], 13 / 400)    # the old rate, not 13 / 200
        self.assertEqual(row["source"], "manual")
        # an item stored without rates takes the rates of now when first priced
        other = page.details[self.run_id].lines[2]
        other.start_edit()
        other.price_field.setText("2")
        other.chips.set_value("Chaos Orb")
        other.save_edit()
        row = [r for r in app.store.loot(self.run_id) if r["kind"] == "other"][0]
        self.assertAlmostEqual(row["value_div"], 2 / 5)
        self.assertEqual(row["rate_hour"], NOW.hour)

    def test_a_currency_total_changes_the_newest_addition_first(self):
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        chaos = page.details[self.run_id].lines[0]
        chaos.start_edit()
        self.assertFalse(chaos.price_field.isVisibleTo(chaos))   # currency: amount only
        chaos.amount_field.setText("18")
        chaos.save_edit()
        rows = [r for r in app.store.loot(self.run_id) if r["kind"] == "currency"]
        self.assertEqual([r["amount"] for r in rows], [18.0])   # the 5 gone, 20 → 18
        self.assertAlmostEqual(rows[0]["value_div"], 1.8)

    def test_remove_and_undo(self):
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        page.details[self.run_id].lines[1].remove_button.click()
        self.assertEqual([r["kind"] for r in app.store.loot(self.run_id)],
                         ["currency", "currency", "other"])
        self.assertEqual(page.undo_text.text(), "Removed Atziri's Rule.")
        self.assertTrue(page.undo_button.isVisibleTo(page))
        page.undo_button.click()
        self.assertEqual(len(app.store.loot(self.run_id)), 4)
        self.assertAlmostEqual(app.store.loot(self.run_id)[2]["value_div"], 6.5 / 400)
        self.assertFalse(page.undo_button.isVisibleTo(page))

    def test_move_and_undo(self):
        self._earlier_map()
        app, page = self.stocked()
        page.load_earlier(5)
        page.toggle_run(self.run_id)
        line = page.details[self.run_id].lines[1]
        targets = page.move_targets(self.run_id)
        self.assertTrue(targets)
        actions = [a.text() for a in line.move_menu().actions()]
        self.assertEqual(actions, [label for _i, label in targets])
        target = targets[0][0]
        page.move_loot(line.line, target, targets[0][1])
        self.assertEqual([r["name"] for r in app.store.loot(target)], ["Atziri's Rule"])
        self.assertTrue(page.undo_text.text().startswith("Moved Atziri's Rule to "))
        page.undo_loot()
        self.assertEqual(app.store.loot(target), [])
        self.assertEqual(len(app.store.loot(self.run_id)), 4)

    def _earlier_map(self):
        from windhover.storage import Store
        from tests.test_tracker import Script
        s = Script()
        s.start(0)
        s.enter(1, "MapBluff", seed=101)
        s.enter(5, "HideoutCanal")
        s.close(6)
        store = Store(self.db)
        store.save_session(s.tracker.last_session)
        store.close()

    def type_cost(self, page, kind, text):
        """Typed like a user: one textEdited per keystroke (QTest), the field focused."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        cost = page.details[self.run_id].costs[kind]
        cost.field.setFocus()
        cost.field.selectAll()
        if text:
            QTest.keyClicks(cost.field, text)
        else:
            QTest.keyClick(cost.field, Qt.Key.Key_Backspace)
        return cost

    def test_costs_set_changed_and_cleared(self):
        """v0.53.0: saved the moment they change, the block isn't rebuilt (the field keeps
        the keyboard), the figures update in place, "Saved" shows."""
        from windhover.ui.run_table import PROFIT
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        detail = page.details[self.run_id]
        cost = detail.costs["waystone"]
        self.assertEqual(cost.chips.value, "Chaos Orb")          # chaos is the default
        self.assertEqual(detail.saved.text(), "")
        self.type_cost(page, "waystone", "20")
        self.assertIs(page.details[self.run_id], detail)         # the same block
        stored = app.store.costs(self.run_id)["waystone"]
        self.assertEqual((stored["amount"], stored["currency"]), (20.0, "Chaos Orb"))
        self.assertAlmostEqual(stored["value_div"], 20 / 5)       # a new cost: the rates now
        self.assertEqual(detail.saved.text(), "Saved")
        self.assertEqual(cost.value.text(), "≈ 4.0 div")
        self.assertEqual(page.cell(self.row_of_run(page), PROFIT), "−1.5 div")
        self.assertIn("costs 4.0 div", detail.totals.text())
        self.assertIn("costs 4.0 div", page.session_money)
        # changed later: its own stored rates stay
        app.loot_flow_widget().rates_now = lambda: OLD
        self.type_cost(page, "waystone", "10")
        self.assertAlmostEqual(app.store.costs(self.run_id)["waystone"]["value_div"], 10 / 5)
        self.type_cost(page, "waystone", "")
        self.assertEqual(app.store.costs(self.run_id), {})
        self.assertEqual(cost.value.text(), "")
        self.assertEqual(page.cell(self.row_of_run(page), PROFIT), "+2.5 div")

    def test_costs_survive_a_restart(self):
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        self.type_cost(page, "tablets", "3")
        page.details[self.run_id].costs["tablets"].chips.group.button(1).click()   # div
        self.type_cost(page, "other", "15")
        from windhover.storage.store import Store
        again = Store(self.db)   # a second connection: what a restart would read
        try:
            costs = {k: (r["amount"], r["currency"]) for k, r in again.costs(self.run_id).items()}
        finally:
            again.close()
        self.assertEqual(costs, {"tablets": (3.0, "Divine Orb"), "other": (15.0, "Chaos Orb")})

    def test_a_currency_chosen_before_the_number_stays(self):
        """v0.53.0 (the maintainer's test: a click on c or div without a number jumped back)."""
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        cost = page.details[self.run_id].costs["waystone"]
        self.assertEqual([b.text() for b in cost.chips.group.buttons()], ["c", "div"])
        cost.chips.group.button(1).click()                       # div, no number yet
        self.assertEqual(cost.chips.value, "Divine Orb")
        self.assertEqual(app.store.costs(self.run_id), {})       # nothing to save yet
        page.refresh_keeping_view()                              # the block rebuilt
        cost = page.details[self.run_id].costs["waystone"]
        self.assertEqual(cost.chips.value, "Divine Orb")         # still chosen
        self.type_cost(page, "waystone", "2")                    # typed afterwards
        self.assertEqual(cost.chips.value, "Divine Orb")
        self.assertEqual(app.store.costs(self.run_id)["waystone"]["currency"], "Divine Orb")
        cost.chips.group.button(0).click()                       # back to chaos: saved
        self.assertEqual(app.store.costs(self.run_id)["waystone"]["currency"], "Chaos Orb")
        self.assertEqual(cost.chips.value, "Chaos Orb")

    def test_an_exalted_cost_stays_as_stored(self):
        """Costs in chaos or divine only (v0.53.0); one stored in exalted keeps it."""
        app, page = self.open()
        app.store.set_cost(self.run_id, "waystone", amount=40, currency="Exalted Orb",
                           **{k: v for k, v in loot.cost_fields(None, 40, "Exalted Orb", NOW)
                              .items() if k not in ("amount", "currency")})
        page.refresh()
        page.toggle_run(self.run_id)
        detail = page.details[self.run_id]
        waystone, tablets = detail.costs["waystone"], detail.costs["tablets"]
        self.assertEqual([b.text() for b in waystone.chips.group.buttons()],
                         ["c", "div", "ex"])
        self.assertEqual(waystone.chips.value, "Exalted Orb")
        self.assertEqual(waystone.field.text(), "40")
        self.assertEqual([b.text() for b in tablets.chips.group.buttons()], ["c", "div"])
        self.assertEqual(app.store.costs(self.run_id)["waystone"]["currency"], "Exalted Orb")

    def test_other_costs_count_in_the_costs(self):
        from windhover.ui.run_table import COSTS
        app, page = self.open()
        page.toggle_run(self.run_id)
        detail = page.details[self.run_id]
        self.assertIn("Sacred Blossoms", detail.costs["other"].title.toolTip())
        for kind, text in (("waystone", "5"), ("tablets", "10"), ("other", "15")):
            self.type_cost(page, kind, text)
        self.assertEqual(page.cell(self.row_of_run(page), COSTS), "6.0 div")   # 30 c at 5

    def test_an_update_while_typing_a_cost_waits(self):
        """Saving a cost doesn't rebuild the page; a new map while the field has the
        keyboard waits until it is left."""
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        detail = page.details[self.run_id]
        cost = self.type_cost(page, "waystone", "5")
        page.runs_changed()                                      # e.g. a run ended
        self.assertIs(page.details[self.run_id], detail)
        self.assertTrue(page._stale)
        cost.field.clearFocus()
        cost.field.editingFinished.emit()
        self.assertFalse(page._stale)

    def test_a_click_on_the_name_shows_the_item_tooltip(self):
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        unique = page.details[self.run_id].lines[1]
        unique.name.clicked.emit()
        self.assertTrue(page.tip.isVisible())
        lines = page.tip.lines()
        self.assertIn("Atziri's Rule", lines)
        self.assertTrue(any("increased Cast Speed" in l for l in lines))
        unique.name.left.emit()
        self.assertFalse(page.tip.isVisible())

    def test_pictures_from_the_cache_only_and_load_on_the_click(self):
        app, page = self.stocked()
        url = "https://repoe-fork.github.io/poe2/Art/2DItems/Currency/CurrencyRerollRare.png"
        asked = []
        app.picture_link = lambda item: url if item.name == "Chaos Orb" else ""
        app.cached_picture = lambda u: None
        app.load_pictures = lambda urls, target: asked.append((list(urls), target))
        app.request_icon = lambda *a, **k: asked.append(a)
        page.toggle_run(self.run_id)
        detail = page.details[self.run_id]
        self.assertEqual(asked, [])                            # nothing when it opens
        self.assertFalse(detail.lines[0].picture.shown)        # the plain symbol
        self.assertIn("Load 1 picture", detail.load.text())
        detail.load.linkActivated.emit("load")
        self.assertEqual(asked[0][0], [url])
        target = asked[0][1]
        self.assertTrue(target.wants(url))
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QColor, QImage
        image = QImage(8, 8, QImage.Format.Format_ARGB32)
        image.fill(QColor("red"))
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        target.set_icon(url, bytes(data))
        self.assertTrue(detail.lines[0].picture.shown)
        self.assertEqual(detail.load.text(), "")

    def test_pictures_are_one_and_a_half_times_the_text(self):
        # v0.52.1 (the maintainer's test: "far too small"): 1.5x the text, at least 24 px,
        # and the line tall enough for it (scales and themes: LootRunsLayoutTests)
        app, page = self.stocked()
        page.toggle_run(self.run_id)
        detail = page.details[self.run_id]
        from PySide6.QtGui import QFontMetricsF
        from windhover.ui.themes import theme_of
        t = theme_of(page)
        text = max(QFontMetricsF(t.font("body")).height(), QFontMetricsF(t.font("figure")).height())
        for w in detail.lines:
            side = w.picture.height()
            self.assertGreaterEqual(side, 24)
            self.assertAlmostEqual(side, max(24, round(1.5 * text)), delta=1)
            self.assertEqual(w.picture.width(), side)
            self.assertGreaterEqual(w.height(), side + 6)

    def test_runs_without_loot_that_arent_maps_dont_open(self):
        app, page = self.open()
        run = app.store.run_row(self.run_id)
        self.assertEqual(run["run_type"], "map")
        self.assertTrue(page.toggle_run(self.run_id))         # a map: its costs


class LootRunsLayoutTests(unittest.TestCase):
    def test_every_theme_and_size_with_a_run_open(self):
        """The run's loot open: nothing squeezed or cut, pictures 1.5 times the text (at
        least 24 px) and centred, in the loot window too, one resize settles; at 100, 125
        and 150 % scaling (tests/loot_runs_layout.py, real Windows fonts, a subprocess)."""
        import json
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        script = Path(__file__).resolve().parent / "loot_runs_layout.py"
        for scale in ("1", "1.25", "1.5"):
            with self.subTest(scale=scale), tempfile.TemporaryDirectory() as d:
                (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                    "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                    "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_QPA_FONTDIR="C:/Windows/Fonts", QT_SCALE_FACTOR=scale)
                done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                      text=True, env=env, timeout=240, cwd=d)
                self.assertEqual(done.returncode, 0, done.stderr[-3000:])
                result = json.loads(done.stdout.strip().splitlines()[-1])
                self.assertEqual(result["problems"], {})
                self.assertEqual(len(result["checked"]), 12)   # four themes, three sizes


from tests import test_catch_up, test_rebuild   # noqa: E402  (their harness, not their tests)


def _loot_everywhere(store) -> dict:
    """One item and one cost on every stored run; {(area, seed): run id}."""
    runs = {}
    for r in store.db.execute("SELECT id, area_id, seed FROM runs"):
        store.add_loot(r["id"], kind="currency", name="Chaos Orb", amount=r["id"],
                       value_div=0.1 * r["id"])
        store.set_cost(r["id"], "waystone", amount=1, currency="Divine Orb", rates=None,
                       rate_hour=None, value_div=1.0)
        runs[(r["area_id"], r["seed"])] = r["id"]
    return runs


def _loot_where(store) -> dict:
    return {(r["area_id"], r["seed"]): (r["amount"], r["n"]) for r in store.db.execute(
        "SELECT r.area_id, r.seed, l.amount, (SELECT count(*) FROM run_costs c "
        "WHERE c.run_id = r.id) AS n FROM loot_items l JOIN runs r ON r.id = l.run_id")}


class LootKeptThroughRebuildTests(test_rebuild.Base):
    def test_rebuild_adds_and_corrects_runs_and_the_loot_stays(self):
        log = test_rebuild.two_days()
        log.write(self.log_path)
        store = self.live_truth(log, "quit.db", stop=test_rebuild.Log.at(19))
        before = _loot_everywhere(store)
        expected = {k: (float(i), 1) for k, i in before.items()}
        plan = self.apply(store, test_rebuild.both_days())
        self.assertTrue(plan.add and plan.correct)        # runs added and one corrected
        self.assertEqual(_loot_where(store), expected)    # every item on its own run
        self.assertEqual(store.db.execute("SELECT count(*) FROM loot_items").fetchone()[0],
                         len(before))


class LootKeptThroughCatchUpTests(test_catch_up.CatchUpBase):
    def test_the_catch_up_corrects_the_run_and_the_loot_stays(self):
        from windhover.storage import Store
        self.first_session()                       # the Crypt tracked live, then quit
        store = Store(self.db)
        before = _loot_everywhere(store)
        store.close()
        self.assertIn(("MapCrypt", 11), before)
        self.log_data.append(self.log, since=12)   # played while the app was closed
        app = self.start()
        self.assertTrue(app.catch_up.caught)
        self.assertEqual([c.run.area_id for c in app.catch_up.plan.correct], ["MapCrypt"])
        found = _loot_where(app.store)
        self.assertEqual(found, {k: (float(i), 1) for k, i in before.items()})
        # loot logged after the catch-up: its Undo is off (it would lose the loot)
        ok, _why = app.can_undo_catch_up()
        self.assertTrue(ok)
        app.store.add_loot(before[("MapCrypt", 11)], kind="other", name="Ring", amount=1)
        ok, why = app.can_undo_catch_up()
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
