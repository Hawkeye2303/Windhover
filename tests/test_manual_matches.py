"""Manual matching (pricing/manual_matches.py, the price window's inline stat search, the
app's userdata/stat_matches.json): a line no rule matches, matched to a trade stat by hand.
Committed fixtures only; nothing is sent."""
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import tests
from windhover.items import parse_item
from windhover.items.parser import parse_stat_line
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.manual_matches import (
    ManualChoice, ManualMatches, any_fit, class_group, default_slots, fits, needs_value_choice,
    suggestions,
)
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.ui.price_view import build_price_view
from tests.test_ui import QApplication, UiTestCase, item_text

SUBSET = tests.FIXTURES / "pricing" / "trade_stats_subset.json"
STATS = TradeStats.from_file(SUBSET)
IDS = ExchangeIds.from_file()
GOLD_PILES = "explicit.stat_1276056105"
FLYING = "#% increased Gold found while in Maps"


def flying_tablet(roll="25(25-35)"):
    """A real tablet copy with its gold line reworded so no rule matches it (1.0.1.19: worded
    close to the site's stat, as a real rewording is; a made-up word fits no stat)."""
    return item_text("rare_irradiated_tablet").replace(
        "25(25-35)% increased Gold found in Map", f"{roll}% increased Gold found while in Maps")


ORO = "oros_sacrifice_built"
"""Oro's Sacrifice, a 1.0 unique Twilight Longsword: BUILT from a player's trade-site
screenshot (2026-12-16), not copied from the game (tests/fixtures/README.md)."""
NO_PHYS = "No Physical Damage"
ORO_STATS = [   # the real ids and texts of the downloaded stat list (2026-12-16)
    {"id": "explicit.stat_157422034", "type": "explicit",
     "text": "Hits with this Weapon always Ignite targets that are on Full Life"},
    {"id": "explicit.stat_3197803470", "type": "explicit",
     "text": "Gain #% of Damage as Extra Fire Damage per Sacrificial Flame"},
    {"id": "explicit.stat_1572579203", "type": "explicit",
     "text": "Gain 1 Frenzy Charge every # second while at maximum Sacrificial Flame"},
    {"id": "explicit.stat_2998305364", "type": "explicit", "text": "Deal no Elemental Damage"},
    {"id": "explicit.stat_4058681894", "type": "explicit",
     "text": "You have no Critical Damage Bonus"},
]


def oro_data() -> dict:
    """The committed subset plus Oro's stats and two number-less 'no …' stats (near misses
    for 'No Physical Damage'); the site has no stat for that line."""
    data = json.loads(SUBSET.read_text(encoding="utf-8"))
    explicit = next(g for g in data["result"] if g["id"] == "explicit")
    explicit["entries"] += ORO_STATS
    return data


ORO_STATS_LIST = TradeStats.from_data(oro_data(), STATS.rules)


def stats_with(manual: ManualMatches) -> TradeStats:
    stats = TradeStats(STATS.by_group, STATS.rules, STATS.entries)
    stats.manual = manual
    return stats


def row_of(view, text):
    return next(r for r in view.rows if r.text == text)


class StoreTests(unittest.TestCase):
    def test_save_load_remove(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "stat_matches.json"
            store = ManualMatches(path)
            self.assertEqual(len(store), 0)
            choice = ManualChoice(GOLD_PILES, "#% increased Gold found in Map (Gold Piles)",
                                  (0,), False, "25% increased Gold found while in Maps")
            self.assertTrue(store.set("explicit", "map", FLYING, choice))
            again = ManualMatches(path)
            self.assertEqual(again.get("explicit", "map", FLYING), choice)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn(f"explicit|map|{FLYING}", data["matches"])
            again.remove("explicit", "map", FLYING)
            self.assertIsNone(ManualMatches(path).get("explicit", "map", FLYING))

    def test_unreadable_file_starts_empty(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "stat_matches.json"
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(len(ManualMatches(path)), 0)
            self.assertEqual(path.read_text(encoding="utf-8"), "{broken")   # left as it was

    def test_class_groups(self):
        cats = STATS.rules.categories
        self.assertEqual(class_group("Gloves", cats), "armour")
        self.assertEqual(class_group("Tablet", cats), "map")
        self.assertEqual(class_group("Waystones", cats), "map")
        self.assertEqual(class_group("Something new", cats), "Something new")

    def test_value_slots(self):
        self.assertIsNone(default_slots(1, 1))
        self.assertIsNone(default_slots(2, 2))           # 'Adds # to #': the average
        self.assertEqual(default_slots(1, 0), ())        # the site writes the number in
        self.assertEqual(default_slots(2, 1), (0,))
        self.assertFalse(needs_value_choice(1, 1))
        self.assertTrue(needs_value_choice(2, 2))
        self.assertTrue(needs_value_choice(1, 0))
        self.assertFalse(needs_value_choice(0, 0))


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.manual = ManualMatches(None)
        self.manual.set("explicit", "map", FLYING,
                        ManualChoice(GOLD_PILES, "#% increased Gold found in Map (Gold Piles)"))
        self.stats = stats_with(self.manual)

    def match(self, line, item_class="Tablet", stats=None):
        stat = parse_stat_line(line)
        return (stats or self.stats).match(stat.template, "prefix", item_class, stat.values)

    def test_used_for_every_roll_of_the_line(self):
        for line in ("25% increased Gold found while in Maps", "31(25-35)% increased Gold "
                                                               "found while in Maps"):
            m = self.match(line)
            self.assertEqual((m.id, m.rule, m.verified), (GOLD_PILES, "manual", True))
        self.assertIsNone(self.match("25% increased Gold found while in Maps", stats=STATS))

    def test_only_in_its_class_group(self):
        self.assertIsNotNone(self.match("25% increased Gold found while in Maps", "Waystones"))
        self.assertIsNone(self.match("25% increased Gold found while in Maps", "Rings"))

    def test_a_missing_stat_id_is_ignored(self):
        self.manual.set("explicit", "map", FLYING, ManualChoice("explicit.stat_1", "gone"))
        self.assertIsNone(self.match("25% increased Gold found while in Maps"))

    def test_survives_new_trade_data(self):
        """Update trade data loads a new stat list; the saved choice is separate."""
        fresh = TradeStats.from_file(SUBSET)
        fresh.manual = self.manual
        self.assertEqual(self.match("25% increased Gold found while in Maps", stats=fresh).id,
                         GOLD_PILES)

    def test_suggestions_most_similar_first(self):
        found = suggestions(STATS, FLYING, "prefix", "Tablet")
        self.assertEqual([s.id for s in found], [GOLD_PILES])   # only what fits (1.0.1.19)
        typed = suggestions(STATS, FLYING, "prefix", "Tablet", "gold piles")
        self.assertEqual([s.id for s in typed], [GOLD_PILES])
        self.assertEqual(suggestions(STATS, FLYING, "prefix", "Tablet", "pack size"), [])
        self.assertEqual(suggestions(STATS, FLYING, "prefix", "Tablet", "zzzz"), [])


class FitTests(unittest.TestCase):
    """1.0.1.19: only stats that fit a line are offered (the same count of numbers, a
    negation on both sides or neither, the same damage types and attributes, most words)."""

    def offered(self, line, kind="prefix", item_class="Two Hand Swords", query="",
                stats=ORO_STATS_LIST):
        stat = parse_stat_line(line)
        return [s.text for s in suggestions(stats, stat.template, kind, item_class, query)]

    def test_no_physical_damage_is_offered_nothing(self):
        """A player's report: 'Adds # to # Physical Damage', '#% increased Physical
        Damage', … were offered; the site has no stat for the line."""
        self.assertIn("Adds # to # Physical Damage", self.offered("Adds 3 to 7 Physical Damage"))
        self.assertEqual(self.offered(NO_PHYS), [])
        self.assertEqual(self.offered(NO_PHYS, query="physical"), [])   # typing never widens
        self.assertFalse(any_fit(ORO_STATS_LIST, NO_PHYS, "prefix", "Two Hand Swords"))

    def test_numbers_must_agree(self):
        for line in ("Adds 3 to 7 Cold Damage to your Attacks", "25% increased Gold found "
                     "while in Maps", "12% reduced Attack Speed"):
            stat = parse_stat_line(line)
            found = suggestions(ORO_STATS_LIST, stat.template, "prefix", "Two Hand Swords")
            self.assertTrue(found, line)
            self.assertTrue(all(s.text.count("#") == len(stat.values) for s in found), line)
        self.assertFalse(fits(ORO_STATS_LIST, "Hits always Ignite", "#% chance to Ignite"))
        self.assertFalse(fits(ORO_STATS_LIST, "#% chance to Ignite", "Hits always Ignite"))
        # a number the site writes into its text counts: two numbers on both sides
        self.assertTrue(fits(ORO_STATS_LIST, "Gain # Frenzy Charge every # second while at "
                             "maximum Sacrificial Flame", ORO_STATS[2]["text"]))

    def test_negation_and_kind_words_must_agree(self):
        self.assertFalse(fits(ORO_STATS_LIST, "Deal no Physical Damage",
                              "Deal no Elemental Damage"))      # another damage type
        self.assertFalse(fits(ORO_STATS_LIST, NO_PHYS, "Physical Damage is Pinning"))
        self.assertFalse(fits(ORO_STATS_LIST, "Adds # to # Fire Damage to Attacks",
                              "Adds # to # Cold damage to Attacks"))
        self.assertTrue(fits(ORO_STATS_LIST, "Deal no Elemental Damage",
                             "Deal no Elemental Damage"))

    def test_similar_words_still_offered(self):
        """A 1.0 rewording keeps its stat on offer: 'reduced' for 'increased', '(Local)'."""
        self.assertIn("#% increased Attack Speed", self.offered("12% reduced Attack Speed"))
        self.assertIn("#% increased Attack Speed (Local)", self.offered("12% increased Attack "
                                                                         "Speed"))

    def test_every_automatic_match_of_the_fixtures_still_fits(self):
        """The stat the rules pick for a fixture's line would also be offered for it (only
        two rules differ, by their own match: 'count for one' ('an additional' vs '#') and
        'named' (a name vs '#', 1.0.16.45))."""
        for path in sorted((tests.FIXTURES / "items").rglob("*.txt")):
            item = parse_item(path.read_text(encoding="utf-8"))
            for mod in item.mods if item else ():
                for stat in mod.stats:
                    m = STATS.match(stat.template, mod.kind, item.item_class, stat.values)
                    if m is None or m.rule in ("count for one", "named"):
                        continue
                    for text in m.texts or (m.text,):
                        self.assertTrue(fits(STATS, stat.template, text),
                                        f"{path.name}: {stat.template!r} / {text!r}")


class CorruptedUniqueValueTests(unittest.TestCase):
    """1.0.4.3 (the maintainer's screenshots of a corrupted Oro's Sacrifice): the game writes a
    unique's changed fixed value as "13(12)" (now 13, normally 12). That form made the line's
    template "Gain #(#)% ...", which fitted no trade stat, so it fell to "fixed on this
    unique, not searchable". Now it is the value 13 with the fixed range 12-12; "every 1.2(1)
    seconds" reaches the site's "every # second" through the plural rule. A line is fixed
    only when no trade stat fits it (No Physical Damage). The fixture is REBUILT from the
    screenshot, not a real copy (tests/fixtures/README.md)."""
    CORRUPTED = "oros_sacrifice_corrupted_built"
    GAIN = "explicit.stat_3197803470"
    FRENZY = "explicit.stat_1572579203"

    def view(self, name):
        item = parse_item(item_text(name))
        return item, build_price_view(item, None, ORO_STATS_LIST)

    def test_the_value_with_its_fixed_value_in_brackets(self):
        line = parse_stat_line("Gain 13(12)% of Damage as Extra Fire Damage per Sacrificial Flame")
        self.assertEqual((line.text, line.template, line.values, line.ranges),
                         ("Gain 13% of Damage as Extra Fire Damage per Sacrificial Flame",
                          "Gain #% of Damage as Extra Fire Damage per Sacrificial Flame",
                          (13,), ((12, 12),)))
        line = parse_stat_line(
            "Gain 1 Frenzy Charge every 1.2(1) seconds while at maximum Sacrificial Flame")
        self.assertEqual((line.values, line.ranges), ((1, 1.2), (None, (1, 1))))
        # the other forms read as before
        self.assertEqual(parse_stat_line("+113(100-119) to maximum Life").ranges,
                         ((100, 119),))
        self.assertEqual(parse_stat_line("29(30-25)% reduced Flask Charges used").ranges,
                         ((30, 25),))
        self.assertEqual(parse_stat_line("Adds 313 to 465 Fire Damage").values, (313, 465))

    def test_the_corrupted_lines_are_searchable_with_their_new_values(self):
        item, view = self.view(self.CORRUPTED)
        self.assertIn("corrupted", item.flags)
        gain = row_of(view, "Gain 13% of Damage as Extra Fire Damage per Sacrificial Flame")
        frenzy = row_of(view, "Gain 1 Frenzy Charge every 1.2 seconds while at maximum "
                              "Sacrificial Flame")
        for row, stat, value in ((gain, self.GAIN, 13), (frenzy, self.FRENZY, 1.2)):
            with self.subTest(stat):
                self.assertEqual((row.stat_id, row.value, row.searchable, row.fixed_unique,
                                  row.note), (stat, value, True, False, ""))
                self.assertTrue(row.enabled)    # ticked like the uncorrupted ones
                # which way is better isn't in the stat data: the boxes as for any stat,
                # a min just under the value and no max (the maintainer's rule)
                self.assertIsNotNone(row.min)
                self.assertLessEqual(row.min, value)
                self.assertIsNone(row.max)
        self.assertEqual(frenzy.rule, "singular")   # "seconds" -> the site's "second"
        no_phys = row_of(view, NO_PHYS)            # the site has no stat for it
        self.assertEqual((no_phys.note, no_phys.fixed_unique, no_phys.searchable),
                         ("the trade site can't search this", False, False))
        q = json.dumps(build_query(item, view, STATS.rules).to_json()["query"])
        self.assertIn(self.GAIN, q)
        self.assertIn(self.FRENZY, q)
        self.assertNotIn(NO_PHYS, q)

    def test_the_uncorrupted_oros_is_unchanged(self):
        item, view = self.view(ORO)
        gain = row_of(view, "Gain 12% of Damage as Extra Fire Damage per Sacrificial Flame")
        frenzy = row_of(view, "Gain 1 Frenzy Charge every 1 second while at maximum "
                              "Sacrificial Flame")
        self.assertEqual((gain.stat_id, gain.value, frenzy.stat_id, frenzy.value),
                         (self.GAIN, 12, self.FRENZY, 1))
        self.assertTrue(gain.searchable and frenzy.searchable)
        # 1.0.6.1 (fix/unknown-stat): a line every copy of the unique has with the same
        # value starts unticked (the search by its name covers it); still searchable
        self.assertFalse(gain.enabled or frenzy.enabled)
        self.assertEqual(row_of(view, NO_PHYS).note, "the trade site can't search this")


class UniqueLineTests(unittest.TestCase):
    """1.0.1.19: a unique's line no trade stat fits: grey, unticked, no 'match…', no right-click
    choice; the search by its name covers it. Since 1.0.16.45 it is only called fixed on the
    unique when Path of Building's data says so, and that has no Oro's Sacrifice."""

    def view(self, text, stats=ORO_STATS_LIST):
        item = parse_item(text)
        return item, build_price_view(item, None, stats)

    def test_oros_sacrifice(self):
        item, view = self.view(item_text(ORO))
        self.assertEqual((item.rarity, item.name), ("Unique", "Oro's Sacrifice"))
        row = row_of(view, NO_PHYS)
        self.assertEqual((row.note, row.fixed_unique, row.enabled, row.searchable),
                         ("the trade site can't search this", False, False, False))
        self.assertFalse(row.can_match_by_hand)
        self.assertFalse(row.can_choose_stat)
        others = [r for r in view.rows if r.section == "Mods" and r is not row]
        self.assertEqual(len(others), 5)
        self.assertTrue(all(r.searchable and not r.fixed_unique for r in others))
        q = build_query(item, view, STATS.rules).to_json()["query"]
        self.assertEqual(q["name"], "Oro's Sacrifice")   # the name search covers the line
        self.assertNotIn(NO_PHYS, json.dumps(q))

    def test_a_unique_with_every_line_searchable(self):
        text = item_text(ORO).replace("{ Unique Modifier }\nNo Physical Damage\n", "")
        item, view = self.view(text)
        mods = [r for r in view.rows if r.section == "Mods"]
        self.assertEqual(len(mods), 5)
        self.assertTrue(all(r.searchable and r.note in ("", "unverified match")
                            and not r.fixed_unique for r in mods))

    def test_a_rare_keeps_the_manual_match(self):
        """On a rare an unmatched line stays 'no match known · match…', with only stats
        that fit it; one no stat fits still says so (nothing to pick)."""
        text = item_text("rare_irradiated_tablet").replace(
            "25(25-35)% increased Gold found in Map", "25% increased Gold found while in Maps")
        _, view = self.view(text)
        row = row_of(view, "25% increased Gold found while in Maps")
        self.assertEqual((row.note, row.can_match_by_hand, row.fixed_unique),
                         ("no match known", True, False))
        self.assertEqual([s.id for s in suggestions(ORO_STATS_LIST, row.template, row.kind,
                                                    "Tablet")], [GOLD_PILES])
        rare = item_text(ORO).replace("Rarity: Unique\nOro's Sacrifice\n",
                                      "Rarity: Rare\nDoom Edge\n")
        item, view = self.view(rare)
        row = row_of(view, NO_PHYS)
        self.assertEqual((item.rarity, row.note, row.fixed_unique, row.can_match_by_hand),
                         ("Rare", "no match known", False, True))


class CoverageListTests(unittest.TestCase):
    def test_the_tool_lists_saved_choices(self):
        from windhover.pricing.stat_coverage import manual_report
        manual = ManualMatches(None)
        manual.set("explicit", "map", FLYING, ManualChoice(GOLD_PILES, "gold piles"))
        manual.set("explicit", "map", "Map has #% increased chance to contain Shrines",
                   ManualChoice("explicit.stat_1", "gone"))
        report = {r.key.split("|")[2]: r for r in manual_report(STATS, manual)}
        self.assertTrue(report[FLYING].exists)
        self.assertEqual(report[FLYING].rules, ())
        shrines = report["Map has #% increased chance to contain Shrines"]
        self.assertFalse(shrines.exists)
        self.assertTrue(shrines.rules)   # a rule matches it anyway


class PriceViewTests(unittest.TestCase):
    def view(self, text, stats=STATS):
        item = parse_item(text)
        return item, build_price_view(item, IDS.match(item.base_type), stats)

    def test_no_match_known_and_manual_rows(self):
        _, view = self.view(flying_tablet())
        row = row_of(view, "25% increased Gold found while in Maps")
        self.assertEqual((row.note, row.searchable, row.can_match_by_hand),
                         ("no match known", False, True))
        self.assertEqual((row.template, row.values, row.kind), (FLYING, (25,), "prefix"))
        manual = ManualMatches(None)
        manual.set("explicit", "map", FLYING, ManualChoice(GOLD_PILES, ""))
        item, view = self.view(flying_tablet(), stats_with(manual))
        row = row_of(view, "25% increased Gold found while in Maps")
        self.assertEqual((row.note, row.searchable, row.manual, row.stat_id),
                         ("matched by you", True, True, GOLD_PILES))
        self.assertTrue(row.can_match_by_hand)   # to change or remove it
        row.enabled = True
        q = build_query(item, view, STATS.rules).to_json()["query"]
        filters = {f["id"]: f.get("value") for g in q["stats"] for f in g["filters"]}
        self.assertEqual(filters[GOLD_PILES], {"min": row.min})

    def test_not_on_the_trade_site_only_when_confirmed(self):
        """A saved listing showed the line without a stat id (data/stat_evidence.json)."""
        rules = replace(STATS.rules, evidence={("explicit", "Tablet", FLYING): {"": 1}})
        stats = TradeStats(STATS.by_group, rules, STATS.entries)
        _, view = self.view(flying_tablet(), stats)
        row = row_of(view, "25% increased Gold found while in Maps")
        self.assertEqual((row.note, row.not_on_site, row.can_match_by_hand),
                         ("the trade site can't search this", True, False))


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class WindowTests(UiTestCase):
    """The app with the committed stat subset as its downloaded trade data."""

    def setUp(self):
        super().setUp()
        folder = self.settings_path.parent / "trade_data"
        folder.mkdir()
        shutil.copy(SUBSET, folder / "stats.json")
        self.matches_file = self.settings_path.parent / "stat_matches.json"

    def open(self, text, needle="while in Maps"):
        app = self.app or self.make_app()
        app.show_price_check(text)
        w = app.price_window
        widget = next(r for r in w.row_widgets.values() if needle in r.row.text)
        return app, w, widget

    def no_request_was_built(self, app):
        self.assertIsNone(app._http)
        self.assertIsNone(app._trade)

    def test_pick_saves_and_uses_it_at_once(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        app, w, widget = self.open(flying_tablet())
        self.assertIn("match…", widget.text.text())
        others = {k: (r.row.enabled, r.row.min) for k, r in w.row_widgets.items()
                  if r is not widget}
        widget._link("match")
        picker = w.picker
        self.assertIsNotNone(picker)
        self.assertTrue(picker.isVisible())
        self.assertIs(picker.parent(), w.scroll.widget())   # inline, no window of its own
        self.assertFalse(w.typing)                            # opened without focus
        self.assertIn("Gold found", picker.rows[0].suggestion.text)
        QTest.mouseClick(picker.field, Qt.MouseButton.LeftButton)
        self.assertTrue(w.typing)                             # the click takes the keyboard
        picker.field.setText("gold piles")
        picker.search("gold piles")
        self.assertEqual(picker.rows[0].suggestion.id, GOLD_PILES)
        QTest.keyClick(picker.field, Qt.Key.Key_Return)       # Enter picks the first
        self.assertIsNone(w.picker)
        self.assertFalse(w.typing)                            # and gives the keyboard up
        new = next(r for r in w.row_widgets.values() if "while in Maps" in r.row.text)
        self.assertEqual((new.row.stat_id, new.row.rule, new.row.enabled, new.row.searchable),
                         (GOLD_PILES, "manual", True, True))
        self.assertIn("matched&nbsp;by&nbsp;you", new.text.text())
        self.assertTrue(new.box.isEnabled())
        self.assertEqual(others, {k: (r.row.enabled, r.row.min) for k, r in
                                  w.row_widgets.items() if r is not new})   # kept as they were
        data = json.loads(self.matches_file.read_text(encoding="utf-8"))
        self.assertEqual(data["matches"][f"explicit|map|{FLYING}"]["id"], GOLD_PILES)
        self.no_request_was_built(app)

        class NoRequests:
            def request(self, *a, **kw):
                raise AssertionError("no request may be sent")
            send = request
        app._http = NoRequests()
        self.assertIn(GOLD_PILES, app.trade_url())   # the Trade link uses it, sends nothing

    def test_reused_with_another_roll_then_removed(self):
        app, w, widget = self.open(flying_tablet())
        widget._link("match")
        w.picker.pick(next(r.suggestion for r in w.picker.rows))   # most similar
        chosen = next(r for r in w.row_widgets.values() if "while in Maps" in r.row.text)
        stat_id = chosen.row.stat_id
        self.assertTrue(stat_id)
        app, w, widget = self.open(flying_tablet("31(25-35)"))     # the next item, another roll
        self.assertEqual((widget.row.stat_id, widget.row.rule, widget.row.value),
                         (stat_id, "manual", 31))
        widget._link("match")
        self.assertTrue(w.picker.remove_button.isVisibleTo(w.picker))
        w.picker.remove_button.click()
        back = next(r for r in w.row_widgets.values() if "while in Maps" in r.row.text)
        self.assertEqual((back.row.note, back.row.searchable), ("no match known", False))
        data = json.loads(self.matches_file.read_text(encoding="utf-8"))
        self.assertEqual(data["matches"], {})
        self.no_request_was_built(app)

    def test_choosing_which_number_is_the_value(self):
        text = flying_tablet().replace("25(25-35)% increased Gold found while in Maps",
                                       "Adds 3 to 7 Fire Damage in Maps")
        app, w, widget = self.open(text, "Fire Damage in Maps")
        widget._link("match")
        found = app.stat_suggestions(widget.row, "")
        self.assertTrue(found and all(s.numbers == 2 for s in found))   # never one '#'
        w.picker.pick(found[0])
        self.assertIsNotNone(w.picker)                    # asks first: two numbers
        labels = [b.text() for b, _ in w.picker.value_buttons]
        self.assertEqual(labels, ["3", "7", "all (average)", "none"])
        w.picker.value_buttons[1][0].click()              # the 7
        w.picker.use_button.click()
        new = next(r for r in w.row_widgets.values() if "Fire Damage in Maps" in r.row.text)
        self.assertEqual((new.row.stat_id, new.row.value), (found[0].id, 7))
        saved = json.loads(self.matches_file.read_text(encoding="utf-8"))["matches"]
        self.assertEqual(next(iter(saved.values()))["value_slots"], [1])

    def test_a_saved_id_the_list_lacks_is_no_match_known(self):
        self.matches_file.write_text(json.dumps({"matches": {f"explicit|map|{FLYING}": {
            "id": "explicit.stat_1", "text": "gone"}}}), encoding="utf-8")
        _, _, widget = self.open(flying_tablet())
        self.assertEqual(widget.row.note, "no match known")

    def right_click(self, widget):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QContextMenuEvent
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5),
                                  widget.text.mapToGlobal(QPoint(5, 5)))
        QApplication.sendEvent(widget.text, event)   # on the text: handled by the row

    def test_right_click_overrides_an_automatic_match_and_remove_restores_it(self):
        """v0.24.0: any single-line row can get another stat by hand; it wins over the rules,
        count groups and evidence, and "Remove my match" gives the automatic one back."""
        gold_line = "25% increased Gold found in Map"
        area = "explicit.stat_1133965702"   # '#% increased Gold found in this Area'
        app = self.app or self.make_app()

        class NoRequests:
            def request(self, *a, **kw):
                raise AssertionError("no request may be sent")
            send = request
        app._http = NoRequests()   # the Trade link below builds a client, never sends
        app.show_price_check(item_text("rare_irradiated_tablet"))
        w = app.price_window
        widget = next(r for r in w.row_widgets.values() if r.row.text == gold_line)
        auto = (widget.row.stat_id, widget.row.rule)
        self.assertEqual(auto, (GOLD_PILES, "evidence"))   # saved listings picked it
        self.assertIn("Right-click", widget.text.toolTip())
        self.right_click(widget)
        picker = w.picker
        self.assertIsNotNone(picker)
        self.assertIs(picker.parent(), w.scroll.widget())   # inline, no popup window
        self.assertFalse(w.typing)                            # opened without focus
        self.assertIn("Choose another stat", picker.title.text())
        self.assertIn("Gold Piles", picker.title.text())      # shows the current match
        self.assertFalse(picker.remove_button.isVisibleTo(picker))
        chosen = next(s for s in app.stat_suggestions(widget.row, "gold found in this area")
                      if s.id == area)
        picker.pick(chosen)
        new = next(r for r in w.row_widgets.values() if r.row.text == gold_line)
        self.assertEqual((new.row.stat_id, new.row.rule, new.row.stat_ids, new.row.enabled),
                         (area, "manual", (), True))
        self.assertIn("matched&nbsp;by&nbsp;you", new.text.text())
        self.assertIn(area, app.trade_url())
        self.assertNotIn(GOLD_PILES, app.trade_url())
        # the next item with that line (another roll) uses it too
        app.show_price_check(item_text("rare_irradiated_tablet").replace(
            "25(25-35)% increased Gold", "31(25-35)% increased Gold"))
        w = app.price_window
        again = next(r for r in w.row_widgets.values() if "Gold found in Map" in r.row.text)
        self.assertEqual((again.row.stat_id, again.row.rule, again.row.value), (area, "manual", 31))
        # right-click again: remove -> the automatic match is back
        self.right_click(again)
        self.assertTrue(w.picker.remove_button.isVisibleTo(w.picker))
        w.picker.remove_button.click()
        back = next(r for r in w.row_widgets.values() if "Gold found in Map" in r.row.text)
        self.assertEqual((back.row.stat_id, back.row.rule), auto)
        self.assertTrue(back.row.enabled)                     # its tick kept
        data = json.loads(self.matches_file.read_text(encoding="utf-8"))
        self.assertEqual(data["matches"], {})

    def test_right_click_on_a_summed_or_pseudo_row_does_nothing(self):
        app = self.app or self.make_app()
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        total = next(r for r in w.row_widgets.values() if r.row.section == "Pseudo")
        self.assertFalse(total.row.can_choose_stat)
        self.right_click(total)
        self.assertIsNone(w.picker)

    def test_oros_fixed_line_in_the_window(self):
        """No 'match…' link, no picker on a click or right-click, the tooltip says why."""
        (self.settings_path.parent / "trade_data" / "stats.json").write_text(
            json.dumps(oro_data()), encoding="utf-8")
        app, w, widget = self.open(item_text(ORO), NO_PHYS)
        self.assertNotIn("match…", widget.text.text())
        self.assertIn("the trade site can&#x27;t search this", widget.text.text())
        self.assertIn("no stat for this line, so it can't be searched", widget.text.toolTip())
        self.assertNotIn("Right-click", widget.text.toolTip())
        self.assertFalse(widget.box.isEnabled())
        self.right_click(widget)
        self.assertIsNone(w.picker)
        self.no_request_was_built(app)

    def test_closing_the_picker_changes_nothing(self):
        app, w, widget = self.open(flying_tablet())
        widget._link("match")
        w.picker.cancel()
        self.assertIsNone(w.picker)
        self.assertFalse(self.matches_file.exists())
        widget._link("match")
        widget._link("match")                             # the same link again closes it
        self.assertIsNone(w.picker)


class SourceTests(unittest.TestCase):
    def test_no_network_code(self):
        for path in (Path(tests.__file__).resolve().parents[1] / "src" / "windhover" /
                     "pricing" / "manual_matches.py",):
            text = path.read_text(encoding="utf-8")
            for banned in ("urllib", "http", "socket", "requests"):
                self.assertNotIn(f"import {banned}", text)
                self.assertNotIn(f"from .{banned}", text)


if __name__ == "__main__":
    unittest.main()
