"""1.0.16.45: a corrupted Headhunter's enchant. The trade site has one stat per result ("When
stealing #, instead gain a random Shrine buff for 20 seconds") whose number stands for the stolen
monster modifier and is listed nowhere, so the enchant is searched with any modifier and the
listings are told apart by their text. Before, it was grey, "fixed on this unique, not
searchable", with a minimum of 18 from its "20 seconds".

`BELT` is the maintainer's in-game copy (Ctrl+Alt+C, 2026-12-27; item text only); the other
items are made from it. The stats are the site's own /data/stats entries (ids and texts), the
listing's enchant is as the site sends it (a search of 2026-12-27; prices made up)."""
import json
import unittest
from datetime import datetime, timezone

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import test_loot_flow, test_ui
from tests.test_money import CONFIG, RATES
from tests.test_pob import HAVE_POB_ENGINE, REAL_POB
from windhover.items import parse_item
from windhover.items.fixed_lines import always_there
from windhover.items.from_listing import listing_text
from windhover.pob.rules import to_pob_text
from windhover.pricing.listing_link import certain_lines
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import parse_listing
from windhover.ui.enchant_listings import other_enchant, own_enchants
from windhover.ui.loot_flow import enchants
from windhover.ui.price_view import CANT_SEARCH, FIXED_UNIQUE, build_price_view
from windhover.ui.result_view import converter, estimate_text, result_rows

SHRINE = "When stealing Trail of Lightning, instead gain a random Shrine buff for 20 seconds"
ABYSS = "When stealing Hinder Aura, instead gain a random Abyss Modifier for 20 seconds"
BELT = (tests.FIXTURES / "items" / "unique_named_enchant.txt").read_text(encoding="utf-8")
HINDER = BELT.replace(SHRINE, ABYSS)
NO_ENCHANT = BELT.replace("{ Enhancement }\n" + SHRINE + "\n--------\n", "")
UNCORRUPTED = NO_ENCHANT.replace("--------\nCorrupted\n", "")
RESULTS = {   # the site's five
    "enchant.stat_1263439668": "When stealing #, instead gain a random Shrine buff for 20 seconds",
    "enchant.stat_3139889462": "When stealing #, instead gain a random Abyss Modifier for 20 seconds",
    "enchant.stat_4029996157": "When stealing #, instead become possessed by a random Azmerian "
                               "Spirit for 20 seconds",
    "enchant.stat_1030618737": "When stealing #, instead gain a random Rare Monster Modifier for "
                               "20 seconds",
    "enchant.stat_507999380": "When stealing #, instead gain a random Runic Modifier for 20 seconds",
}
OTHERS = [
    ("enchant", "enchant.stat_3299347043", "# to maximum Life"),
    ("enchant", "enchant.stat_2923486259", "#% to Chaos Resistance"),
    ("implicit", "implicit.stat_680068163", "#% increased Stun Threshold"),
    ("implicit", "implicit.stat_1416292992", "Has # Charm Slot"),
    ("explicit", "explicit.stat_3299347043", "# to maximum Life"),
    ("explicit", "explicit.stat_4080418644", "# to Strength"),
    ("explicit", "explicit.stat_3261801346", "# to Dexterity"),
    ("explicit", "explicit.stat_2913235441", "When you kill a Rare monster, you gain its "
                                             "Modifiers for 60 seconds"),
]


def site_data() -> dict:
    groups: dict[str, list] = {}
    for group, stat, text in [("enchant", i, t) for i, t in RESULTS.items()] + OTHERS:
        groups.setdefault(group, []).append({"id": stat, "text": text, "type": group})
    return {"result": [{"id": g, "label": g, "entries": e} for g, e in groups.items()]}


STATS = TradeStats.from_data(site_data())


def view_of(text, **kw):
    return build_price_view(parse_item(text), None, STATS, **kw)


def mods(text, **kw):
    return [r for r in view_of(text, **kw).rows
            if r.key.startswith("stat:") and r.section != "Pseudo"]


def ticked(text, only=None):
    """The search's ticked stats; `only`: the one section left ticked."""
    view = view_of(text)
    for row in view.rows:
        if only and row.section != only:
            row.enabled = False
    query = build_query(parse_item(text), view, STATS.rules).to_json()["query"]
    return query, [f for g in query["stats"] for f in g["filters"] if not f.get("disabled")]


def listed(name="Hinder Aura", key="MonsterHinderAura1", price=300, id_="a", enchant=True) -> dict:
    """A fetch answer's entry."""
    line = f"When stealing [{key}|{name}], instead gain a random [Abyss] Modifier for 20 seconds"
    mod = {"description": line, "domain": "enchant", "hash": "stat.enchant.stat_3139889462",
           "mods": [{"magnitudes": [{"min": "", "max": ""}]}]}
    return {"id": id_, "listing": {"indexed": "2026-12-26T10:00:00Z",
                                   "account": {"name": "ExampleSeller#0001"},
                                   "price": {"type": "~b/o", "amount": price, "currency": "chaos"}},
            "item": {"name": "Headhunter", "typeLine": "Heavy Belt", "baseType": "Heavy Belt",
                     "rarity": "Unique", "frameType": 3, "ilvl": 80, "identified": True,
                     "corrupted": True, "properties": [{"name": "[Belt]", "values": []}],
                     "enchantMods": [mod] if enchant else [],
                     "implicitMods": [{"description": "27% increased [StunThreshold|Stun Threshold]",
                                       "domain": "implicit", "hash": "stat.implicit.stat_680068163",
                                       "mods": [{"magnitudes": [{"min": "20", "max": "30"}]}]}]}}


class RowTests(unittest.TestCase):
    def test_both_examples_are_one_ticked_row(self):
        for text, line, stat in ((BELT, SHRINE, "enchant.stat_1263439668"),
                                 (HINDER, ABYSS, "enchant.stat_3139889462")):
            with self.subTest(line):
                row, = [r for r in mods(text) if r.section == "Enchants"]
                self.assertEqual((row.text, row.stat_id, row.exact_line), (line, stat, line))
                self.assertTrue(row.enabled and row.default_on and row.searchable)
                self.assertEqual((row.value, row.min, row.max, row.fixed_unique),
                                 (None, None, None, False))
                self.assertEqual(row.searched_as,
                                 RESULTS[stat].replace("#", "any modifier"))

    def test_the_search_asks_for_the_enchant_without_a_number(self):
        for text, stat in ((BELT, "enchant.stat_1263439668"), (HINDER, "enchant.stat_3139889462")):
            query, filters = ticked(text, only="Enchants")
            self.assertEqual(filters, [{"id": stat, "disabled": False}])
            self.assertEqual((query["name"], query["type"]), ("Headhunter", "Heavy Belt"))

    def test_every_result_has_its_own_stat(self):
        for stat, text in RESULTS.items():
            row = mods(BELT.replace(SHRINE, text.replace("#", "Hinder Aura")))[0]
            self.assertEqual((row.stat_id, row.enabled, row.min), (stat, True, None))

    def test_another_result_or_time_is_never_guessed(self):
        for line in ("When stealing Hinder Aura, instead gain a random Pinnacle Modifier for 20 seconds",
                     SHRINE.replace("20 seconds", "30 seconds")):
            row = mods(BELT.replace(SHRINE, line))[0]
            self.assertEqual((row.note, row.searchable, row.enabled, row.min),
                             (CANT_SEARCH, False, False, None))

    def test_without_the_enchant_and_uncorrupted(self):
        for text in (NO_ENCHANT, UNCORRUPTED):
            rows = mods(text)
            self.assertEqual([r.section for r in rows if r.section == "Enchants"], [])
            self.assertEqual(len(rows), 6)
            self.assertTrue(all(r.searchable and not r.exact_line for r in rows))
            self.assertEqual(own_enchants(view_of(text)), ())
        # the rest of the item is the same with and without it
        same = lambda t: [(r.text, r.stat_id, r.min, r.enabled) for r in mods(t)
                          if r.section != "Enchants"]
        self.assertEqual(same(BELT), same(NO_ENCHANT))

    def test_an_ordinary_enchant_is_as_before(self):
        rare = "\n".join(["Item Class: Belts", "Rarity: Rare", "Test Coil", "Heavy Belt", "--------",
                          "Item Level: 80", "--------", "{ Enhancement }", "+25(20-30) to maximum Life",
                          "--------", '{ Suffix Modifier "Test" (Tier: 3) — Attribute }',
                          "+15(13-16) to Strength", "--------", "Corrupted"]) + "\n"
        row = mods(rare)[0]
        self.assertEqual((row.section, row.stat_id, row.value, row.enabled, row.exact_line),
                         ("Enchants", "enchant.stat_3299347043", 25, False, ""))
        self.assertIsNotNone(row.min)

    def test_nothing_under_enhancement_is_called_fixed(self):
        """Not even a line that is fixed on that unique as its own mod."""
        text = BELT.replace("Headhunter\nHeavy Belt", "Skysliver\nWinged Spear")
        own = text.replace("{ Unique Modifier }\nWhen you kill a Rare monster, you gain its "
                           "Modifiers for 60 seconds", "{ Unique Modifier }\nNo Physical Damage")
        self.assertEqual([r.note for r in mods(own) if r.text == "No Physical Damage"],
                         [FIXED_UNIQUE])
        for header in ("{ Enhancement }", "{ Corruption Enhancement }"):
            row = mods(text.replace("{ Enhancement }", header)
                       .replace(SHRINE, "No Physical Damage"))[0]
            self.assertEqual((row.note, row.fixed_unique), (CANT_SEARCH, False))

    def test_fixed_only_as_path_of_building_knows_it(self):
        self.assertTrue(always_there("Skysliver", "No Physical Damage"))
        self.assertFalse(always_there("Headhunter", "No Physical Damage"))
        self.assertFalse(always_there(None, "No Physical Damage"))
        data = json.loads((tests.FIXTURES.parents[1] / "data" / "fixed_unique_lines.json")
                          .read_text(encoding="utf-8"))["uniques"]
        for name, lines in data.items():
            for line in lines:
                self.assertNotRegex(line, r"\(-?[\d.]+-", name)   # nothing that rolls


class ListingTests(unittest.TestCase):
    def test_a_listing_with_another_enchant_is_told_apart(self):
        own = own_enchants(view_of(HINDER))
        self.assertEqual(own, (ABYSS,))
        self.assertEqual(other_enchant(listed()["item"], own), "")
        self.assertEqual(other_enchant(listed("Armoured", "MonsterExtraArmour1")["item"], own),
                         ABYSS.replace("Hinder Aura", "Armoured"))
        self.assertEqual(other_enchant(listed(enchant=False)["item"], own), "none")
        self.assertEqual(other_enchant(listed(enchant=False)["item"], ()), "")

    def test_unticked_it_is_an_ordinary_search(self):
        view = view_of(HINDER)
        for row in view.rows:
            row.enabled = False
        self.assertEqual(own_enchants(view), ())

    def test_the_estimate_counts_only_the_same_enchant(self):
        entries = ([listed(price=300 + i, id_=f"s{i}") for i in range(3)]
                   + [listed("Armoured", "MonsterExtraArmour1", 5, f"o{i}") for i in range(2)])
        rows = result_rows([parse_listing(e) for e in entries], datetime(2026, 12, 27, tzinfo=timezone.utc),
                           converter(RATES, CONFIG, {}), None,
                           lambda l: other_enchant(l.item, (ABYSS,)))
        self.assertEqual([r.left_out for r in rows], [False] * 3 + [True] * 2)
        text = estimate_text(rows, RATES, CONFIG)
        self.assertIn("3 of 5 listings, 2 with another enchant", text)
        self.assertNotIn("Estimate 5", text)

    def test_the_listings_text_keeps_the_enchant(self):
        """Compare, Copy for PoB and the item tooltip all read this text."""
        text = listing_text(listed()["item"])
        self.assertIn(ABYSS + " (enchant)", text.splitlines())
        self.assertEqual(enchants(parse_item(text)), (ABYSS,))
        self.assertIn(ABYSS, to_pob_text(text))
        self.assertIn(ABYSS, to_pob_text(HINDER))

    def test_its_seconds_are_no_number_for_the_listings_link(self):
        self.assertEqual(certain_lines(listed()["item"]), [("implicit.stat_680068163", 27.0)])


class LootKeyTests(unittest.TestCase):
    def test_every_enchant_has_a_price_of_its_own(self):
        keys = [enchants(parse_item(t)) for t in (BELT, HINDER, NO_ENCHANT, UNCORRUPTED)]
        self.assertEqual(keys, [(SHRINE,), (ABYSS,), (), ()])


class LootTests(test_ui.UiTestCase):
    # the loot tests' helpers (not their tests: the class isn't imported by name)
    CX, REF = test_loot_flow.LootFlowTests.CX, test_loot_flow.LootFlowTests.REF
    market = test_loot_flow.LootFlowTests.market
    digest = test_loot_flow.LootFlowTests.digest
    app_with = test_loot_flow.LootFlowTests.app_with
    wait_jobs = test_loot_flow.LootFlowTests.wait_jobs
    ready, rows = test_loot_flow.LootFlowTests.ready, test_loot_flow.LootFlowTests.rows

    def press(self, app, text):
        self.backend.hovered = text
        self.now += 2
        self.backend.press(app.hotkeys.manager, "Ctrl+Alt+C")
        app.copy_waiter().check()
        self.wait_jobs(app)

    def start(self, entries):
        from unittest import mock
        from tests.pricing_fakes import fixture, ok
        search = dict(fixture("trade_search.json"), result=[e["id"] for e in entries],
                      total=len(entries))
        app = self.ready(ok(search), ok({"result": entries}))
        patch = mock.patch.object(app, "trade_stats", lambda: STATS)
        patch.start()
        self.addCleanup(patch.stop)
        return app

    def test_a_price_is_never_shared_between_enchants(self):
        app = self.start([listed(price=300)])
        self.press(app, HINDER)
        self.press(app, HINDER)            # the same enchant: from the loot cache
        self.assertEqual(self.transport.count("/search/"), 1)
        self.press(app, BELT)              # another one
        self.press(app, NO_ENCHANT)        # none
        self.assertEqual(self.transport.count("/search/"), 3)
        prices = [r["price"] for r in self.rows(app)]
        self.assertEqual(prices[:2], [prices[0]] * 2)
        self.assertIsNotNone(prices[0])
        self.assertIsNone(prices[2])       # the only listing has the other enchant

    @tests.needs_item_names
    def test_only_listings_with_the_same_enchant_count(self):
        app = self.start([listed("Armoured", "MonsterExtraArmour1", 5, "a"),
                          listed(price=300, id_="b")])
        self.press(app, HINDER)
        row, = self.rows(app)
        self.assertAlmostEqual(row["value_div"], 30)   # 10 chaos = 1 div; not the cheap one

    def test_no_listing_like_it_says_so(self):
        app = self.start([listed("Armoured", "MonsterExtraArmour1", 5, "a")])
        self.press(app, HINDER)
        self.assertIsNone(self.rows(app)[0]["value_div"])
        self.assertIn("no listing like it", app.window.note_line.notes[0].full)


@unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
class RealPobTests(unittest.TestCase):
    def test_pob_reads_the_belt_and_keeps_the_line(self):
        from windhover.pob.client import PobWorker
        worker = PobWorker(REAL_POB)
        worker.start()
        try:
            for text in (HINDER, listing_text(listed()["item"])):
                raw = worker.request("parse_item", {"raw": to_pob_text(text)})
                self.assertTrue(raw["known"])
                self.assertIn(ABYSS, [line["text"] for line in raw["lines"]])
        finally:
            worker.close()


if __name__ == "__main__":
    unittest.main()
