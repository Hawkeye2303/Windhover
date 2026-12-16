"""Loot per map (v0.51.0, docs/loot.md): frozen values, totals, the loot tables (not a
schema step: main still opens the file), moving, removing and Undo, costs."""
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tests.test_storage import play
from tests.test_tracker import Script
from windhover import loot
from windhover.loot import DIVINE, Rates
from windhover.pricing.prices import ItemPrice, PriceTable
from windhover.storage import Store
from windhover.storage.store import LOOT_TABLES, SCHEMA_VERSION

DISPLAY = ("Exalted Orb", "Chaos Orb", "Divine Orb")


def table(ex_per_div=400.0, chaos_per_div=12.0, hour=1_796_428_800, items=None,
          primary=DIVINE):
    """A Currency Exchange hour as the price cache keeps it (rates per 1 primary)."""
    rates = {"Exalted Orb": ex_per_div, "Chaos Orb": chaos_per_div}
    by_id = {}
    prices = {}
    for item_id, name, value in items or ():
        p = ItemPrice(name, value, 100, False)
        by_id[item_id] = p
        prices[name.casefold()] = p
    if primary != DIVINE:   # a fresh league: values in exalted, Divine has a rate
        rates = {DIVINE: 1 / ex_per_div, "Chaos Orb": chaos_per_div / ex_per_div}
    return PriceTable("currency-exchange", "Standard", "CurrencyExchange", primary, rates,
                      prices, 0.0, etag=str(hour), by_id=by_id, anchor_id="divine")


class RatesTests(unittest.TestCase):
    def test_rates_of_an_hour_per_divine(self):
        r = loot.rates_from_table(table(), DISPLAY)
        self.assertEqual(r.per_div["Exalted Orb"], 400.0)
        self.assertEqual(r.per_div[DIVINE], 1.0)
        self.assertEqual(r.hour, 1_796_428_800)
        self.assertAlmostEqual(r.value_div(23, "Exalted Orb"), 0.0575)
        self.assertEqual(r.value_div(2, DIVINE), 2.0)
        self.assertIsNone(r.value_div(5, "Mirror of Kalandra"))   # no rate: no value

    def test_a_fresh_league_without_divine_on_top_still_gives_div(self):
        r = loot.rates_from_table(table(primary="Exalted Orb"), DISPLAY)
        self.assertAlmostEqual(r.per_div["Exalted Orb"], 400.0)
        self.assertAlmostEqual(r.per_div["Chaos Orb"], 12.0)

    def test_no_divine_rate_no_rates(self):
        t = table()
        t.rates.clear()
        t.primary = "Exalted Orb"
        self.assertIsNone(loot.rates_from_table(t, DISPLAY))

    def test_rates_round_trip_as_json(self):
        r = Rates({"Exalted Orb": 400.0, DIVINE: 1.0}, 123)
        self.assertEqual(Rates.from_json(r.to_json()), r)
        self.assertIsNone(Rates.from_json("not json"))
        self.assertIsNone(Rates.from_json(None))

    def test_exchange_value_from_saved_hours_newest_first(self):
        older = table(ex_per_div=300, hour=100, items=[("alch", "Orb of Alchemy", 0.01)])
        newer = table(ex_per_div=400, hour=200, items=[])
        v = loot.exchange_value("alch", "Orb of Alchemy", [newer, older], DISPLAY)
        self.assertAlmostEqual(v.unit_div, 0.01)
        self.assertEqual(v.rates.hour, 100)                   # the hour it traded in
        self.assertAlmostEqual(v.rates.per_div["Orb of Alchemy"], 100.0)
        self.assertIsNone(loot.exchange_value("mirror", "Mirror", [newer, older], DISPLAY))

    def test_frozen_value_never_follows_a_later_rate(self):
        """The value is worked out once with the moment's rates; a correction uses the
        rates stored with the item, never newer ones."""
        then = loot.rates_from_table(table(ex_per_div=400), DISPLAY)
        later = loot.rates_from_table(table(ex_per_div=800), DISPLAY)
        stored = then.value_div(40, "Exalted Orb")
        self.assertAlmostEqual(stored, 0.1)
        # price corrected later to 60 ex: still the original 400 ex per div
        self.assertAlmostEqual(Rates.from_json(then.to_json()).value_div(60, "Exalted Orb"), 0.15)
        self.assertNotAlmostEqual(later.value_div(60, "Exalted Orb"), 0.15)


class LinesAndTotalsTests(unittest.TestCase):
    def rows(self):
        return [
            {"id": 1, "kind": "currency", "name": "Exalted Orb", "amount": 10, "value_div": 0.025},
            {"id": 2, "kind": "unique", "name": "Widowhail", "amount": 1, "value_div": 1.5},
            {"id": 3, "kind": "currency", "name": "Exalted Orb", "amount": 13, "value_div": 0.026},
            {"id": 4, "kind": "other", "name": "Plague Whorl", "amount": 1, "value_div": None},
        ]

    def test_currency_lines_merge_by_name_and_keep_each_value(self):
        groups = loot.lines(self.rows())
        (ex,) = groups["currency"]
        self.assertEqual((ex.ids, ex.amount), ([1, 3], 23))
        self.assertAlmostEqual(ex.value_div, 0.051)
        self.assertEqual([l.name for l in groups["unique"]], ["Widowhail"])
        (other,) = groups["other"]
        self.assertIsNone(other.value_div)
        self.assertEqual(other.unpriced, 1)

    def test_profit_is_revenue_minus_costs_and_runs_without_either_show_nothing(self):
        t = loot.run_totals([0.5, 1.5, None], [0.2])
        self.assertAlmostEqual(t.profit, 1.8)
        costs_only = loot.run_totals([], [0.2])                   # v0.52.0: its loss shows
        self.assertIsNone(costs_only.revenue)
        self.assertAlmostEqual(costs_only.profit, -0.2)
        self.assertEqual(loot.money_parts(costs_only),
                         [("costs 0.20 div", "bad"), ("profit −0.20 div", "bad")])
        self.assertEqual(loot.totals_text(loot.run_totals([], [])), "")   # neither: nothing
        self.assertIsNone(loot.run_totals([], []).profit)
        both = loot.add_totals([t, loot.run_totals([1.0], []), loot.Totals(), costs_only])
        self.assertAlmostEqual(both.loot, 3.0)
        self.assertAlmostEqual(both.costs, 0.4)
        self.assertEqual(both.runs, 3)
        self.assertEqual(loot.totals_text(both),
                         "revenue 3.0 div · costs 0.40 div · profit +2.6 div")
        self.assertEqual([tone for _t, tone in loot.money_parts(both)], ["", "bad", "good"])

    def test_texts(self):
        self.assertEqual(loot.div_text(0.9), "0.90 div")
        self.assertEqual(loot.div_text(2.44), "2.4 div")
        self.assertEqual(loot.div_text(1234.4), "1,234 div")
        self.assertEqual(loot.div_text(-0.4), "−0.40 div")
        self.assertEqual(loot.div_text(0.001), "<0.01 div")
        self.assertEqual(loot.div_text(None), "")
        self.assertEqual(loot.short_name("Exalted Orb"), "Exalted")
        self.assertEqual(loot.price_text(12, "Exalted Orb", {"Exalted Orb": "ex"}), "12 ex")
        r = Rates({"Exalted Orb": 387.2, DIVINE: 1.0}, 3600 * 14)
        self.assertEqual(loot.rate_text(r, "Exalted Orb", {"Exalted Orb": "ex"},
                                        lambda h: "14:00"), "1 div = 387 ex · 14:00")


class LootStoreTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "db.db"
        self.store = Store(self.path)
        s = Script()
        play(s)
        self.sid = self.store.save_session(s.tracker.session)
        self.crypt, self.bluff = (r["id"] for r in self.store.runs(self.sid))
        self.script = s

    def tearDown(self):
        self.store.close()
        self._dir.cleanup()

    def add(self, run, name="Exalted Orb", kind="currency", amount=10, value=0.025, **kw):
        return self.store.add_loot(run, kind=kind, name=name, amount=amount, value_div=value,
                                   price=1, currency=name, **kw)

    def test_loot_is_stored_on_its_run_with_its_run_key(self):
        i = self.add(self.crypt, rates=Rates({"Exalted Orb": 400.0}, 7).to_json(), rate_hour=7)
        row = self.store.loot_item(i)
        self.assertEqual((row["run_area"], row["run_seed"]), ("MapCrypt", 111))
        self.assertEqual(Rates.from_json(row["rates"]).per_div["Exalted Orb"], 400.0)
        self.assertEqual([r["id"] for r in self.store.loot(self.crypt)], [i])
        self.assertEqual(self.store.loot(self.bluff), [])

    def test_totals_per_run(self):
        self.add(self.crypt, value=0.5)
        self.add(self.crypt, name="Widowhail", kind="unique", amount=1, value=None)
        self.store.set_cost(self.crypt, "waystone", amount=20, currency="Exalted Orb",
                            rates=None, rate_hour=None, value_div=0.05)
        totals = self.store.loot_totals()
        self.assertEqual(totals[self.crypt], (0.5, 2, 1, 0.05))
        self.assertNotIn(self.bluff, totals)                  # no loot: not listed
        self.assertEqual(self.store.loot_totals(run_ids=[self.bluff]), {})
        self.assertEqual(set(self.store.loot_totals(session_id=self.sid)), {self.crypt})
        self.assertEqual(self.store.loot_totals(league="Somewhere"), {})

    def test_move_remove_and_undo(self):
        a = self.add(self.crypt)
        b = self.add(self.crypt, name="Widowhail", kind="unique", amount=1, value=1.5)
        self.store.move_loot([b], self.bluff)
        moved = self.store.loot_item(b)
        self.assertEqual((moved["run_id"], moved["run_area"]), (self.bluff, "MapBluff"))
        self.assertEqual(moved["value_div"], 1.5)             # values stay as they were
        removed = self.store.remove_loot([a])
        self.assertIsNone(self.store.loot_item(a))
        self.assertEqual(self.store.restore_loot(removed), 1)
        back = self.store.loot_item(a)
        self.assertEqual(dict(back), removed[0])               # the same id and values

    def test_costs_replace_and_clear(self):
        self.store.set_cost(self.crypt, "tablets", amount=3, currency="Chaos Orb",
                            rates=None, rate_hour=None, value_div=0.25)
        self.store.set_cost(self.crypt, "tablets", amount=4, currency="Chaos Orb",
                            rates=None, rate_hour=None, value_div=0.33)
        self.assertEqual(self.store.costs(self.crypt)["tablets"]["amount"], 4)
        self.assertEqual(self.store.clear_cost(self.crypt, "tablets")["amount"], 4)
        self.assertEqual(self.store.costs(self.crypt), {})

    def test_every_loot_change_counts_as_an_edit(self):
        """So the start's catch-up offers no Undo after loot was logged (its backup is
        older than the loot)."""
        before = self.store.edits
        i = self.add(self.crypt)
        self.store.update_loot(i, amount=12)
        self.store.set_cost(self.crypt, "waystone", amount=1, currency=DIVINE, rates=None,
                            rate_hour=None, value_div=1.0)
        self.assertEqual(self.store.edits, before + 3)
        with self.assertRaises(ValueError):
            self.store.update_loot(i, run_id=5)                # only loot fields

    def test_later_live_saves_keep_the_loot(self):
        i = self.add(self.crypt)
        self.store.save_session(self.script.tracker.session)   # the live save, again
        self.assertEqual(self.store.loot_item(i)["run_id"], self.crypt)

    def test_loot_follows_its_run_when_the_run_gets_a_new_id(self):
        """main's history import deletes and re-inserts imported runs: the loot goes back
        on the stored run of the same area and seed holding its run's start."""
        i = self.add(self.crypt)
        self.store.set_cost(self.crypt, "waystone", amount=1, currency=DIVINE, rates=None,
                            rate_hour=None, value_div=1.0)
        db = self.store.db
        row = dict(db.execute("SELECT * FROM runs WHERE id = ?", (self.crypt,)).fetchone())
        db.execute("UPDATE sub_areas SET run_id = run_id")   # nothing; keep it simple
        db.execute("DELETE FROM runs WHERE id = ?", (self.crypt,))
        row["id"] = 999
        db.execute(f"INSERT INTO runs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                   list(row.values()))
        db.commit()
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.loot_reattached, 2)
        self.assertEqual(self.store.loot_item(i)["run_id"], 999)
        self.assertEqual(self.store.costs(999)["waystone"]["amount"], 1)


class LootTablesFormatTests(unittest.TestCase):
    """The data format rule (2026-12-09): a backup first, no schema step, main can read it."""

    def make_old(self, path: Path) -> None:
        """A database as v0.50.1 (feature/rebuild-runs, main tonight) leaves it: schema 3,
        no loot tables."""
        store = Store(path)
        s = Script()
        play(s)
        store.save_session(s.tracker.session)
        for name in LOOT_TABLES:
            store.db.execute(f"DROP TABLE {name}")
        store.db.commit()
        store.close()

    def test_the_tables_come_after_a_backup_and_the_schema_stays_3(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "windhover.db"
            self.make_old(path)
            old = sqlite3.connect(path)
            before = sorted(old.execute("SELECT type, name, sql FROM sqlite_master"))
            old.close()
            store = Store(path)
            self.assertTrue(store.loot_tables_added)
            backups = list((Path(d) / "backups").glob("windhover-*.db"))
            self.assertEqual(len(backups), 1)
            copy = sqlite3.connect(backups[0])                  # the copy has no loot tables
            self.assertEqual(copy.execute("SELECT count(*) FROM sqlite_master WHERE name = "
                                          "'loot_items'").fetchone()[0], 0)
            copy.close()
            store.add_loot(store.recent_runs()[0]["id"], kind="other", name="Plague Whorl",
                           amount=1, item_text="Rarity: Rare\nPlague Whorl\n")
            store.close()
            store = Store(path)                                 # the next start: nothing more
            self.assertFalse(store.loot_tables_added)
            store.close()
            self.assertEqual(len(list((Path(d) / "backups").glob("windhover-*.db"))), 1)
            db = sqlite3.connect(path)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(SCHEMA_VERSION, 3)                 # main knows up to 3
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            after = sorted(db.execute("SELECT type, name, sql FROM sqlite_master"))
            db.close()
            # main's tables exactly as they were: main sees its own schema plus two tables
            # it never reads
            self.assertEqual([r for r in after if r[1] not in LOOT_TABLES
                              and r[1] != "loot_items_run"
                              and not r[1].startswith("sqlite_autoindex_run_costs")], before)

    def test_a_new_database_gets_the_tables_without_a_backup(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "new.db")
            self.assertTrue(store.loot_tables_added)
            store.close()
            self.assertFalse((Path(d) / "backups").exists())

    def test_main_still_opens_the_file_and_its_writes_leave_the_loot_alone(self):
        """What main (schema 3, the newer-database check of v0.46.4) does with the file: the
        header check passes; its live saves, Set league and history import run; the loot
        stays (an imported run deleted by main's import is found again at the next start of
        this version)."""
        from windhover.storage.store import _refuse_newer
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "windhover.db"
            store = Store(path)
            s = Script()
            play(s)
            sid = store.save_session(s.tracker.session)
            run = store.runs(sid)[0]["id"]
            item = store.add_loot(run, kind="currency", name="Exalted Orb", amount=3,
                                  value_div=0.01, price=1, currency="Exalted Orb")
            store.close()
            _refuse_newer(path)                                  # main's check: no error
            db = sqlite3.connect(path)
            db.execute("PRAGMA foreign_keys = ON")               # as main opens it
            db.execute("UPDATE runs SET league = 'Standard' WHERE id = ?", (run,))
            db.execute("DELETE FROM sessions WHERE id = ?", (sid,))   # main's import replacing
            db.commit()
            self.assertEqual(db.execute("SELECT count(*) FROM loot_items").fetchone()[0], 1)
            db.close()
            store = Store(path)
            self.assertEqual(store.loot_item(item)["name"], "Exalted Orb")   # kept, not lost
            store.close()


if __name__ == "__main__":
    unittest.main()
