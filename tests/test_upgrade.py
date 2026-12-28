"""The upgrade search's logic (v0.47.0, docs/pob-compare.md "Find upgrades"): PoB's numbers
(data/pob_stats.json), the goal and its rules, the stats a slot can roll and their ranking,
the listings' gain, value and order, the trade query, and the settings it is saved in. No
Qt, no PoB, no network."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pob import goals, numbers, upgrade
from windhover.pob.goals import AlwaysStat, Floor, Goal, Measure, Part
from windhover.pricing import upgrade_query as uq
from windhover.pricing.stat_match import TradeStats

STATS = tests.FIXTURES / "pricing" / "trade_stats_subset.json"

BEFORE = {"CombinedDPS": 1000.0, "TotalEHP": 50_000.0, "Life": 2000.0, "EnergyShield": 3000.0,
          "FireMaximumHitTaken": 9000.0, "ColdMaximumHitTaken": 12000.0,
          "LightningMaximumHitTaken": 11000.0, "PhysicalMaximumHitTaken": 8000.0,
          "ChaosMaximumHitTaken": 7000.0, "Cooldown": 2.0, "LifeRecoup": 100.0}


def measure(after: dict, dps_after: float = 1000.0) -> Measure:
    return Measure(BEFORE, {**BEFORE, **after}, 1000.0, dps_after)


class NumbersTests(unittest.TestCase):
    def test_the_list_has_groups_goals_and_output_keys(self):
        cat = numbers.catalogue()
        self.assertEqual(cat.max_custom, 4)
        self.assertEqual(cat.importance, {"low": 0.5, "normal": 1.0, "high": 2.0})
        keys = cat.output_keys()
        for key in ("LifeRecoup", "EnergyShieldRecoup", "DeflectionRating", "AverageHit",
                    "FireMaximumHitTaken", "ChaosMaximumHitTaken", "Spirit"):
            self.assertIn(key, keys)
        self.assertNotIn("LowestMaximumHit", keys)        # derived: its parts are asked
        lowest = cat.get("LowestMaximumHit")
        self.assertTrue(lowest.goal)
        self.assertEqual(numbers.value_of(lowest, BEFORE), 7000.0)
        self.assertTrue(cat.get("Cooldown").lower)          # lower is better
        groups = [g for g, _t in cat.groups]
        self.assertEqual(groups[0], "offence")
        for n in cat.numbers:
            self.assertIn(n.group, groups, n.key)

    def test_values_read_like_pob(self):
        cat = numbers.catalogue()
        self.assertEqual(cat.get("Life").text(2345.0), "2,345")
        self.assertIsNone(numbers.value_of(cat.get("Life"), {}))
        self.assertTrue(numbers.means_something(cat.get("FireResist"), 0.0))
        self.assertFalse(numbers.means_something(cat.get("LifeRecoup"), 0.0))


class GoalTests(unittest.TestCase):
    def test_a_change_in_percent_of_a_given_base(self):
        """v1.0.0.12: `base` is the value the % is taken of (the build as it is now); for a
        lower-is-better number the sign still turns; a base of 0 or none falls back."""
        self.assertAlmostEqual(goals.pct_change(None, 400.0, 500.0, base=2000.0), 5.0)
        self.assertAlmostEqual(goals.pct_change(None, 400.0, 500.0), 25.0)
        self.assertAlmostEqual(goals.pct_change(None, 400.0, 500.0, of_after=True), 20.0)
        m = Measure({"TotalEHP": 400.0}, {"TotalEHP": 500.0}, 400.0, 500.0,
                    base={"TotalEHP": 2000.0}, dps_base=2000.0)
        self.assertAlmostEqual(m.dps_pct(), 5.0)
        self.assertAlmostEqual(m.pct("TotalEHP"), 5.0)
        self.assertAlmostEqual(m.pct("NotANumberOfPoB"), 0.0)
        m = Measure({"TotalEHP": 400.0}, {"TotalEHP": 500.0}, 400.0, 500.0,
                    base={"TotalEHP": 0.0}, dps_base=0.0)
        self.assertAlmostEqual(m.dps_pct(), 25.0)                # no base to take a % of
        self.assertAlmostEqual(m.pct("TotalEHP"), 25.0)
        catalogue = numbers.catalogue()
        lower = next((n for n in catalogue.all() if n.lower), None) if hasattr(
            catalogue, "all") else None
        if lower is not None:
            value = goals.pct_change(lower, 10.0, 8.0, base=20.0)
            self.assertAlmostEqual(value, 10.0)                  # lower is better: a gain

    def test_gain_for_each_goal(self):
        m = measure({"TotalEHP": 55_000.0}, dps_after=1100.0)        # +10 % DPS, +10 % EHP
        self.assertAlmostEqual(goals.gain(Goal("dps"), m), 10.0)
        self.assertAlmostEqual(goals.gain(Goal("ehp"), m), 10.0)
        self.assertAlmostEqual(goals.gain(Goal("both"), m), 15.0)
        custom = Goal("custom", [Part("LowestMaximumHit", "high"), Part("Cooldown", "low")])
        m = measure({"ChaosMaximumHitTaken": 7700.0, "Cooldown": 1.0})
        # lowest max hit 7000 -> 7700 (+10 % x 2), cooldown 2 -> 1 s (lower is better:
        # +50 % x 0.5)
        self.assertAlmostEqual(goals.gain(custom, m), 20.0 + 25.0)

    def test_a_number_from_zero_counts_at_most_100(self):
        self.assertEqual(goals.pct_change(None, 0.0, 3.0), 100.0)
        self.assertEqual(goals.pct_change(None, 0.0, 0.004), 0.4)
        self.assertEqual(goals.pct_change(None, None, None), 0.0)

    def test_never_drop_below(self):
        goal = Goal("both", floors=[Floor("FireMaximumHitTaken", 9000.0),
                                    Floor("Cooldown", 2.0)])
        self.assertEqual(goals.broken_floors(goal, BEFORE), [])
        broken = goals.broken_floors(goal, {**BEFORE, "FireMaximumHitTaken": 8850.0,
                                            "Cooldown": 2.5})
        self.assertEqual(len(broken), 2)
        self.assertIn("8,850, below 9,000", broken[0])
        self.assertIn("above", broken[1])
        # a number PoB doesn't deliver breaks nothing
        self.assertEqual(goals.broken_floors(goal, {}), [])
        self.assertEqual(goals.default_floor("FireMaximumHitTaken", BEFORE), 9000.0)

    def test_a_rule_at_the_builds_own_value_isnt_broken_by_the_fields_rounding(self):
        """Review finding BB-6: the rule's field keeps 6 decimals (whole numbers from a
        million up), so half of the fractional values made a rule a hair above the build:
        a listing that changes nothing then broke it."""
        for value, saved in ((49202.66666666667, 49202.666667), (50717.384615384615, 50717.384615),
                             (1234567.5678, 1234568.0), (2000000.4, 2000000.0)):
            goal = goals.Goal("dps", floors=(goals.Floor("TotalEHP", saved),))
            self.assertEqual(goals.broken_floors(goal, {"TotalEHP": value}), [], value)
        for value, saved in ((49202.6, 49202.666667), (1234567.0, 1234568.0)):   # really lower
            goal = goals.Goal("dps", floors=(goals.Floor("TotalEHP", saved),))
            self.assertEqual(len(goals.broken_floors(goal, {"TotalEHP": value})), 1, value)

    def test_settings_round_trip_and_bad_data(self):
        goal = Goal("custom", [Part("TotalEHP", "high")], [Floor("Life", 1800.0)],
                    [AlwaysStat("explicit.stat_1", "+# to maximum Life", 50.0)])
        self.assertEqual(Goal.from_dict(goal.to_dict()).to_dict(), goal.to_dict())
        bad = Goal.from_dict({"mode": "custom", "parts": [{"key": "Nope"}] + [
            {"key": k} for k in ("Life", "Mana", "Spirit", "TotalEHP", "Armour")],
            "floors": [{"key": "Life", "value": "x"}], "always": [{"id": "nodot"}]})
        self.assertEqual([p.key for p in bad.parts], ["Life", "Mana", "Spirit", "TotalEHP"])
        self.assertEqual(bad.floors, [])
        self.assertEqual(bad.always, [])
        self.assertEqual(Goal.from_dict({"mode": "custom"}).mode, "both")
        self.assertEqual(Goal.from_dict(None).mode, "both")

    def test_always_stats_are_must_have_unless_switched_off(self):
        """v0.48.1: new and older saved "Always search for" stats are must-have."""
        self.assertTrue(AlwaysStat("explicit.stat_1", "+# to maximum Life").must)
        old = Goal.from_dict({"always": [{"id": "explicit.stat_1", "text": "Life", "min": 40}]})
        self.assertTrue(old.always[0].must)
        off = Goal.from_dict({"always": [{"id": "explicit.stat_1", "text": "Life",
                                          "must": False}]})
        self.assertFalse(off.always[0].must)
        self.assertEqual(off.to_dict()["always"][0]["must"], False)
        self.assertEqual(Goal.from_dict(off.to_dict()).to_dict(), off.to_dict())

    def test_summary_is_one_short_line(self):
        self.assertEqual(Goal("dps").summary(), "Goal: DPS")
        line = Goal("custom", [Part("LowestMaximumHit", "high")],
                    [Floor("TotalEHP", 40000.0), Floor("Life", 1.0)],
                    [AlwaysStat("explicit.stat_1", "x")]).summary()
        self.assertTrue(line.startswith("Goal: Lowest Max Hit (high) · never below 40,000"),
                        line)
        self.assertIn("(+1 more)", line)
        self.assertIn("1 always searched", line)
        line = Goal("both", always=[AlwaysStat("explicit.stat_1", "x"),
                                    AlwaysStat("explicit.stat_2", "y", must=False)]).summary()
        self.assertEqual(line, "Goal: DPS and EHP · 1 always searched · 1 more to count")


class CandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats = TradeStats.from_file(STATS)

    @tests.needs_regex_data
    def test_gloves_offer_only_their_defences_and_certain_stats(self):
        es = upgrade.candidates("Gloves", frozenset({"EnergyShield"}), self.stats)
        templates = {c.template for c in es}
        self.assertIn("+# to maximum Energy Shield", templates)
        self.assertNotIn("+# to Armour", templates)           # not on an ES base
        self.assertNotIn("+# to Evasion Rating", templates)
        self.assertFalse(any("|" in t for t in templates))      # hybrids left out
        life = next(c for c in es if c.template == "+# to maximum Life")
        self.assertFalse(life.problem, life.problem)
        self.assertTrue(life.stat_id.startswith("explicit."))
        self.assertTrue(life.minimum < life.typical[0] < life.best)
        self.assertEqual(life.text, f"+{life.typical[0]:g} to maximum Life")
        self.assertTrue(all(c.problem or c.stat_id for c in es))
        reduced = [c for c in es if "reduced" in c.template]
        self.assertTrue(all(c.problem for c in reduced))

    @tests.needs_regex_data
    def test_without_the_stat_list_nothing_is_offered(self):
        cands = upgrade.candidates("Rings", frozenset(), None)
        self.assertTrue(cands)
        self.assertTrue(all("Update trade data" in c.problem or "roll range" in c.problem
                            for c in cands))

    def test_typical_roll_and_minimum(self):
        self.assertEqual(upgrade.tier_ranges("Adds (6-8) to (10-13) Fire damage"),
                         [(6.0, 8.0), (10.0, 13.0)])
        self.assertEqual(upgrade.tier_ranges("+12 to Spirit"), [(12.0, 12.0)])


class DefenceTotalsTests(unittest.TestCase):
    """v0.69.0 (the maintainer's decision of 2026-12-10): on armour slots a defence or life line
    is searched through the item's total, never as a line by default."""

    @classmethod
    def setUpClass(cls):
        cls.stats = TradeStats.from_file(STATS)

    def covered(self, cls_, defences):
        cands = upgrade.candidates(cls_, frozenset(defences), self.stats)
        return {c.template: upgrade.covered_by(c.template, cls_, frozenset(defences))
                for c in cands}

    @tests.needs_regex_data
    def test_each_armour_kind(self):
        es = self.covered("Gloves", {"EnergyShield"})                  # pure ES
        self.assertEqual(es["+# to maximum Energy Shield"], ("EnergyShield",))
        self.assertEqual(es["#% increased Energy Shield"], ("EnergyShield",))
        self.assertEqual(es["+# to maximum Life"], ("Life",))
        self.assertEqual(es["#% increased maximum Energy Shield"] if
                         "#% increased maximum Energy Shield" in es else (), ())   # global
        hybrid = self.covered("Body Armours", {"Evasion", "EnergyShield"})   # ES / Evasion
        self.assertEqual(hybrid["#% increased Evasion and Energy Shield"],
                         ("Evasion", "EnergyShield"))
        self.assertEqual(hybrid["+# to Evasion Rating"], ("Evasion",))
        for cls_ in ("Shields", "Boots", "Helmets"):                     # Armour
            armour = self.covered(cls_, {"Armour"})
            self.assertEqual(armour["+# to Armour"], ("Armour",), cls_)
            self.assertEqual(armour["#% increased Armour"], ("Armour",), cls_)
            self.assertNotIn(("EnergyShield",), armour.values())
        ring = self.covered("Rings", set())
        self.assertEqual({v for v in ring.values()}, {()})               # lines, as before
        # a local hybrid line counts for the defences the base has
        self.assertEqual(upgrade.covered_by("#% increased Armour, Evasion and Energy Shield",
                                            "Gloves", frozenset({"EnergyShield"})),
                         ("EnergyShield",))
        self.assertEqual(upgrade.covered_by("+# to Armour", "Gloves",
                                            frozenset({"EnergyShield"})), ())
        self.assertEqual(upgrade.covered_by("+# to maximum Life", "Amulets", frozenset()), ())

    @tests.needs_regex_data
    def test_attack_weapons_leave_their_local_lines_to_their_totals(self):
        # v0.72.0 (the maintainer's test, point 5): spears, bows, ... by their totals
        for cls_ in ("Spears", "Bows", "Quarterstaves", "Two Hand Maces"):
            spear = self.covered(cls_, set())
            # v1.0.0.10: the damage and speed lines add to the one DPS total first
            self.assertEqual(spear["#% increased Physical Damage"],
                             ("DPS", "PhysicalDPS"), cls_)
            self.assertEqual(spear["Adds # to # Physical Damage"],
                             ("DPS", "PhysicalDPS"), cls_)
            self.assertEqual(spear["Adds # to # Lightning Damage"],
                             ("DPS", "ElementalDPS"), cls_)
            # 0.5's crit line is no spear mod in 1.0's data any more; it still counts
            self.assertEqual(upgrade.covered_by("+#% to Critical Hit Chance", cls_, frozenset()),
                             ("CritChance",), cls_)
            # 1.0 (RePoE-fork 1.0.0.2.8) writes a weapon's crit this way; 0.5's
            # "+#% to Critical Hit Chance" still counts for older items (v0.79.6)
            self.assertEqual(spear["#% increased Critical Hit Chance"], ("CritChance",), cls_)
            self.assertEqual(spear["#% increased Attack Speed"],
                             ("DPS", "PhysicalDPS", "ElementalDPS"), cls_)
            self.assertTrue(upgrade.weapon_totals(cls_))
        # caster weapons have no weapon numbers in Path of Building: lines, as before
        for cls_ in ("Staves", "Wands", "Sceptres"):
            self.assertFalse(upgrade.weapon_totals(cls_))
            self.assertEqual({v for v in self.covered(cls_, set()).values()}, {()}, cls_)
        # a focus is an Energy Shield base: its ES lines go to the ES total
        focus = self.covered("Foci", {"EnergyShield"})
        self.assertEqual(focus["+# to maximum Energy Shield"], ("EnergyShield",))
        self.assertFalse(upgrade.weapon_totals("Foci"))

    def test_a_weapons_totals_are_the_sites_equipment_filters(self):
        from windhover.pricing import upgrade_query as uq
        search = uq.UpgradeSearch("weapon.spear", defence_min={
            "PhysicalDPS": 449.0, "CritChance": 12.14, "AttackRate": 1.4,
            "ElementalDPS": 175.0})
        q = uq.build_upgrade_query(search)
        self.assertEqual(q.to_json()["query"]["filters"]["equipment_filters"]["filters"],
                         {"aps": {"min": 1.4}, "crit": {"min": 12.14}, "edps": {"min": 175},
                          "pdps": {"min": 449}})
        self.assertEqual(uq.filter_summary(q), "5 filters: category, attacks per second, "
                                               "critical chance, elemental DPS, physical DPS")
        self.assertEqual(uq.other_filters(search), 5)

    def test_one_dps_floor_is_the_sites_dps_filter(self):
        """v1.0.0.10 (the maintainer's decision of 2026-12-11): the weapon's one floor is the trade
        site's "Damage per Second" (equipment_filters dps), counted once."""
        from windhover.pricing import upgrade_query as uq
        search = uq.UpgradeSearch("weapon.spear", defence_min={"DPS": 499.0})
        q = uq.build_upgrade_query(search)
        self.assertEqual(q.to_json()["query"]["filters"]["equipment_filters"]["filters"],
                         {"dps": {"min": 499}})
        self.assertEqual(uq.filter_count(q), 2)
        self.assertEqual(uq.filter_summary(q), "2 filters: category, DPS")
        self.assertEqual(uq.other_filters(search), 2)
        mix = uq.UpgradeSearch("weapon.spear", defence_min={"DPS": 499.0}, mode="mix",
                               weighted=[uq.Wanted("explicit.stat_1", None, "x", 12.0)],
                               min_total=30.0)
        data = uq.build_upgrade_query(mix).to_json()
        self.assertEqual(data["query"]["filters"]["equipment_filters"]["filters"],
                         {"dps": {"min": 499}})
        self.assertEqual(data["sort"], {"statgroup.0": "desc"})     # the sort is unchanged

    def test_the_dps_floor_is_a_share_of_physical_plus_elemental(self):
        """80 % of the worn weapon's physical + elemental DPS, rounded down; chaos is never
        added (whether the site's dps holds it is unverified: the floor may only be
        looser)."""
        numbers = {"physicalDps": 449.6, "elementalDps": 175.0, "critChance": 12.14,
                   "attackRate": 1.4, "chaosDps": 300.0}
        self.assertAlmostEqual(upgrade.weapon_dps(numbers), 624.6)
        self.assertEqual(upgrade.rules().weapon_dps_share, 0.8)
        self.assertEqual(upgrade.dps_floor(numbers), 499.0)          # 499.68 rounded down
        self.assertEqual(upgrade.dps_floor({"physicalDps": 100.0}), 80.0)
        for none in ({}, None, {"physicalDps": 0, "elementalDps": None},
                     {"physicalDps": "449", "elementalDps": True}):
            self.assertEqual(upgrade.dps_floor(none), 0.0, none)
        loose = upgrade.UpgradeRules(weapon_dps_share=0.5)
        self.assertEqual(upgrade.dps_floor(numbers, loose), 312.0)

    def test_floors_come_from_the_item_without_its_runes(self):
        """v1.0.0.11: the minimums' numbers are PoB's on a copy without the runes (quality
        kept); sockets and the rune count stay the worn item's."""
        worn = {"armour": 0, "evasion": 630, "energyShield": 201, "life": 0, "sockets": 2,
                "runes": 2, "physicalDps": 0, "elementalDps": 0, "critChance": 0,
                "attackRate": 0}
        bare = {**worn, "evasion": 560.4, "energyShield": 180, "sockets": 0, "runes": 0}
        numbers = upgrade.floor_numbers({"currentItem": worn, "currentItemBare": bare})
        self.assertEqual((numbers["evasion"], numbers["energyShield"]), (560.4, 180))
        self.assertEqual((numbers["sockets"], numbers["runes"]), (2, 2))    # as worn
        self.assertTrue(numbers["withoutRunes"])
        # an item without runes: the same numbers, nothing left out
        plain = upgrade.floor_numbers({"currentItem": {**worn, "runes": 0},
                                       "currentItemBare": {**worn, "runes": 0}})
        self.assertEqual(plain["evasion"], 630)
        self.assertFalse(plain["withoutRunes"])
        # no rune-less numbers (an older worker, a copy PoB couldn't build): as worn
        self.assertEqual(upgrade.floor_numbers({"currentItem": worn}), worn)
        self.assertEqual(upgrade.floor_numbers({"currentItem": worn,
                                                "currentItemBare": "x"}), worn)
        # a damaged number never replaces the worn one
        odd = upgrade.floor_numbers({"currentItem": worn,
                                     "currentItemBare": {"evasion": None, "energyShield": True}})
        self.assertEqual((odd["evasion"], odd["energyShield"]), (630, 201))
        for none in (None, {}, {"currentItem": None}, {"currentItemBare": bare}):
            self.assertEqual(upgrade.floor_numbers(none), {}, none)      # an empty slot
        # the DPS floor follows: 80 % of the weapon without its runes
        spear = upgrade.floor_numbers({
            "currentItem": {"physicalDps": 449.6, "elementalDps": 175.0, "runes": 2},
            "currentItemBare": {"physicalDps": 385.2, "elementalDps": 175.0}})
        self.assertEqual(upgrade.dps_floor(spear), 448.0)             # 0.8 x 560.2

    def test_only_the_dps_total_is_ticked_at_first_on_a_weapon(self):
        """v1.0.0.10: Physical DPS, Elemental DPS, Critical Chance and Attacks per Second
        each at the worn weapon's own number let only a near-copy through (the maintainer's test
        of 2026-12-10): never ticked at first, however much their lines lose."""
        def res(key, template, score):
            r = upgrade.StatResult(upgrade.Candidate(template, key), Measure({}, {}))
            r.score = score
            return r
        kept = [res("a", "+#% to Critical Hit Chance", 49.3),
                res("b", "#% increased Physical Damage", 30.0),
                res("c", "Adds # to # Lightning Damage", 23.0),
                res("d", "#% increased Attack Speed", 5.0)]
        covered = {r.candidate.key: upgrade.covered_by(r.candidate.template, "Spears",
                                                       frozenset()) for r in kept}
        self.assertEqual(upgrade.default_totals(kept, covered), ["DPS"])
        # a weapon whose damage lines the build doesn't use: no floor at first
        for r in kept[1:]:
            r.score = 0.5
        self.assertEqual(upgrade.default_totals(kept, covered), [])   # 1.5 together, below 2
        kept[1].score = 1.0
        self.assertEqual(upgrade.default_totals(kept, covered), ["DPS"])   # 2.0 together

    def test_a_total_is_ticked_when_its_lines_matter(self):
        def res(key, template, score, counted=True):
            r = upgrade.StatResult(upgrade.Candidate(template, key), Measure({}, {}),
                                   counted=counted)
            r.score = score
            return r
        kept = [res("a", "+# to maximum Energy Shield", 1.5),
                res("b", "#% increased Armour and Energy Shield", 1.0),
                res("c", "+# to maximum Life", 0.3),
                res("d", "+# to Armour", 5.0, counted=False)]
        covered = dict(zip((r.candidate.key for r in kept),
                           (("EnergyShield",), ("Armour", "EnergyShield"), ("Life",),
                            ("Armour",))))
        self.assertEqual(upgrade.default_totals(kept, covered), ["EnergyShield"])   # 2.5
        kept[2].score = 2.0
        self.assertEqual(upgrade.default_totals(kept, covered), ["EnergyShield", "Life"])

    def test_a_weapons_lines_are_ticked_and_an_armours_left_to_its_totals(self):
        """v0.74.7 (the maintainer's point 4): the site can't rank by a weapon's totals, so a
        weapon's local lines are ticked (weighted in Best mix), never Must; armour lines
        stay with their totals (v0.69.0)."""
        def res(template, score, kind="add"):
            r = upgrade.StatResult(upgrade.Candidate(template, kind, stat_id="id:" + template),
                                   Measure({}, {}))
            r.score, r.kind = score, kind
            return r
        kept = [res("+#% to Critical Hit Chance", 97.3, "keep0"),
                res("#% increased Physical Damage", 42.9, "keep1"),
                res("+#% to Critical Damage Bonus", 9.0, "keep2"),
                res("Adds # to # Fire Damage", 0.05, "keep3")]        # below tick_min_gain
        ranked = [res("Adds # to # Lightning Damage", 3.0), res("+# to Strength", 1.0)]
        key = lambda r: r.candidate.key
        covered = {key(r): upgrade.covered_by(r.candidate.template, "Spears", frozenset())
                   for r in kept + ranked}
        covered = {k: v for k, v in covered.items() if v}
        ticks, musts = upgrade.default_choice(kept, ranked, covered, "Spears")
        self.assertEqual(ticks, {key(kept[0]), key(kept[1]), key(kept[2]), key(ranked[0]),
                                 key(ranked[1])})
        self.assertEqual(musts, {key(kept[2])})          # not a total: Must as before
        # the same measurement gives the same choice
        self.assertEqual(upgrade.default_choice(kept, ranked, covered, "Spears"),
                         (ticks, musts))
        # armour (v0.69.0, unchanged): lines a total covers are never ticked at first
        es = [res("+# to maximum Energy Shield", 5.0, "keep0"), res("+# to Intelligence", 4.0,
                                                                    "keep1")]
        ticks, musts = upgrade.default_choice(es, [], {key(es[0]): ("EnergyShield",)}, "Gloves")
        self.assertEqual((ticks, musts), ({key(es[1])}, {key(es[1])}))


@tests.needs_regex_data
class KeepTests(unittest.TestCase):
    """Keep (v0.63.0): the current item's lines from the probe's "keep" answer."""

    @classmethod
    def setUpClass(cls):
        cls.stats = TradeStats.from_file(STATS)
        cls.cands = upgrade.candidates("Gloves", frozenset({"EnergyShield"}), cls.stats)

    def probe(self, *entries):
        base = {"metrics": dict(BEFORE), "dps": {"after": 1000.0}}
        keep = []
        for kind, text, after, dps in entries:
            keep.append({"kind": kind, "text": text, "counted": True,
                         "metrics": {**BEFORE, **after}, "dps": {"after": dps}})
        return {"keep": keep, "keepBase": base}

    def test_lines_are_matched_to_the_slots_own_stats(self):
        probe = self.probe(("explicit", "+57 to maximum Energy Shield", {"TotalEHP": 47_000.0},
                            1000.0),
                           ("explicit", "+2 to Level of all Projectile Skills", {}, 900.0),
                           ("rune", "+12% to Cold Resistance", {}, 1000.0))
        res = upgrade.keep_results(probe, self.cands)
        es, levels, rune = res
        self.assertTrue(es.candidate.stat_id.startswith("explicit."))
        self.assertEqual(es.candidate.minimum, 45.0)                # floor(57 × 0.8)
        self.assertEqual(es.candidate.typical_value, 57.0)
        # "without → with": the line's gain is positive
        self.assertGreater(es.measure.pct("TotalEHP"), 0)
        self.assertTrue(levels.candidate.problem or levels.candidate.stat_id)
        self.assertEqual(rune.kind, "rune")
        self.assertIn("a rune", rune.candidate.problem)
        self.assertEqual(len({r.candidate.key for r in res}), 3)    # each line its own key

    def test_the_large_losses_become_musts_at_most_three(self):
        lines = [("explicit", "+57 to maximum Energy Shield", {"TotalEHP": 40_000.0}, 1000.0),
                 ("explicit", "+90 to maximum Life", {"TotalEHP": 45_000.0}, 1000.0),
                 ("explicit", "+10 to maximum Life", {"TotalEHP": 49_900.0}, 1000.0)]
        ranked = upgrade.rank_keep(upgrade.keep_results(self.probe(*lines), self.cands),
                                   Goal(mode="ehp"))
        self.assertEqual([r.candidate.text for r in ranked],
                         [l[1] for l in lines])                      # the largest loss first
        musts = upgrade.default_keep_musts(ranked)
        self.assertEqual(musts, [r.candidate.key for r in ranked[:2]])   # 0.2 % is small
        r = upgrade.rules()
        old = r.keep_must_max
        r.keep_must_max = 1
        try:
            self.assertEqual(upgrade.default_keep_musts(ranked), [ranked[0].candidate.key])
        finally:
            r.keep_must_max = old

    def test_a_loss_is_a_share_of_what_the_build_has_now(self):
        """v0.74.8 (the maintainer's point 5): the real PoB on their Twister build measured The
        Ordained at 1,915,074 DPS and 970,785 without "+7.14% to Critical Hit Chance" (crit
        chance 50 % -> 23.44 %, crit multiplier 18.02 -> 15.46). The line halves the DPS: a
        loss of 49.3 %, not the 97.3 % of putting it back on the item without it."""
        BEFORE_DPS = 1_915_074.4452088
        probe = self.probe(("explicit", "+7.14% to Critical Hit Chance", {}, 970_784.60272574),
                           ("explicit", "+57 to maximum Energy Shield",
                            {"TotalEHP": BEFORE["TotalEHP"] * 0.5}, BEFORE_DPS))
        probe["keepBase"]["dps"] = {"after": BEFORE_DPS}
        crit, es = upgrade.keep_results(probe, self.cands)
        self.assertAlmostEqual(crit.measure.dps_pct(), 49.31, places=2)
        self.assertAlmostEqual(es.measure.pct("TotalEHP"), 50.0)   # half the EHP: 50 %
        ranked = upgrade.rank_keep([crit], Goal(mode="dps"))
        self.assertAlmostEqual(ranked[0].score, 49.31, places=2)
        # a line can never lose more than everything
        probe = self.probe(("explicit", "+57 to maximum Energy Shield", {}, 0.0))
        probe["keepBase"]["dps"] = {"after": 1000.0}
        (line,) = upgrade.keep_results(probe, self.cands)
        self.assertAlmostEqual(line.measure.dps_pct(), 100.0)

    def test_an_empty_slot_has_nothing_to_keep(self):
        self.assertEqual(upgrade.keep_results({}, self.cands), [])
        self.assertEqual(upgrade.keep_results({"keep": None, "keepBase": None}, self.cands), [])


class PlainBoundTests(unittest.TestCase):
    """v1.0.0.18 (the maintainer's prompt of 2026-12-14): an armour piece's own Armour, Evasion and
    Energy Shield multiply every defensive line put on top of it, so on such a piece a
    suggested line's defensive numbers count no more than on a plain copy of the base. The
    numbers are the real PoB's (0.25.0) for Morior Invictus on a copy of the maintainer's Twister
    build: EHP 186,594 as worn, 46,835 with the plain Grand Regalia."""

    NOW_EHP, PLAIN_EHP, DPS = 186_594.13536689, 46_835.35637876, 1_934_148.2
    DEFENCES = frozenset({"Armour", "Evasion", "EnergyShield"})

    def cand(self, template, text, value):
        return upgrade.Candidate(template, "suffix", text, (value,), value * 0.7, value * 1.3,
                                 "explicit." + template[:12], typical_value=float(value))

    def answer(self, plain_ehp_pct=0.0, worn_ehp_pct=0.0, plain_dps_pct=0.0,
               worn_dps_pct=0.0, **more):
        """A line's answer from its gains in % of the build as it is now."""
        now, dps = self.NOW_EHP, self.DPS
        return {"counted": True,
                "metrics": {**BEFORE, "TotalEHP": self.PLAIN_EHP + now * plain_ehp_pct / 100,
                            **more.get("plain", {})},
                "dps": {"after": dps * 0.99 + dps * plain_dps_pct / 100},
                "worn": {"metrics": {**BEFORE, "TotalEHP": now * (1 + worn_ehp_pct / 100),
                                     **more.get("worn", {})},
                         "dps": {"after": dps * (1 + worn_dps_pct / 100)}}}

    def probe(self, cands, answers):
        now = {"metrics": {**BEFORE, "TotalEHP": self.NOW_EHP}, "dps": {"after": self.DPS}}
        return {"plain": {"metrics": {**BEFORE, "TotalEHP": self.PLAIN_EHP},
                          "dps": {"after": self.DPS * 0.99}},
                "keepBase": now, "worn": now, "lines": [answers[c.key] for c in cands]}

    def ranked(self, goal, item_cls="Body Armours", defences=None, **gains):
        applies = self.cand("+#% of Armour also applies to Elemental Damage",
                            "+41% of Armour also applies to Elemental Damage", 41)
        probe = self.probe([applies], {applies.key: self.answer(**gains)})
        (res,) = upgrade.rank_stats(upgrade.stat_results(
            [applies], probe, item_cls, self.DEFENCES if defences is None else defences), goal)
        return res

    def test_which_items_have_local_defences_of_their_own(self):
        for cls in upgrade.rules().minimum_classes:
            self.assertTrue(upgrade.plain_bound(cls, {"Evasion"}), cls)
            self.assertFalse(upgrade.plain_bound(cls, ()), cls)        # a base without any
        for cls in ("Rings", "Amulets", "Belts", "Spears", "Bows", "Jewels", "Quivers", ""):
            self.assertFalse(upgrade.plain_bound(cls, self.DEFENCES), cls)
        self.assertEqual(upgrade.rules().plain_bound_groups, ("armour", "max_hits", "pools"))

    def test_moriors_lines_count_as_on_a_plain_copy_of_the_base(self):
        """ "+41% of Armour also applies to Elemental Damage": EHP +11.56 % on top of Morior
        Invictus, +0.37 % on the plain Grand Regalia (a typical rare: about +1.8 %). Goal
        DPS and EHP: 5.78 before, 0.18 now; "Gain Deflection Rating equal to 22% of Evasion
        Rating" 9.71 / 1.98 for EHP: 4.86 before, 0.99 now."""
        for worn, plain, both_before, both_now in ((11.56, 0.37, 5.78, 0.185),
                                                   (9.71, 1.98, 4.855, 0.99)):
            with self.subTest(worn=worn):
                res = self.ranked(Goal("ehp"), plain_ehp_pct=plain, worn_ehp_pct=worn)
                self.assertTrue(res.on_worn and res.plain_bound and res.limited)
                self.assertAlmostEqual(res.gain, plain, places=6)
                self.assertAlmostEqual(res.on_top, worn, places=6)
                self.assertEqual(res.note, upgrade.PLAIN_BOUND_NOTE)
                self.assertAlmostEqual(res.score, plain, places=6)     # what is weighted
                res = self.ranked(Goal("both"), plain_ehp_pct=plain, worn_ehp_pct=worn)
                self.assertAlmostEqual(res.on_top, both_before, places=6)
                self.assertAlmostEqual(res.gain, both_now, places=6)
                self.assertTrue(res.limited)

    def test_the_dps_part_stays_as_measured_on_the_worn_item(self):
        """Gloves: "12% increased Attack Speed" adds 6.00 % DPS on top of the worn gloves and
        4.31 % on a plain copy (the gloves' own damage lines multiply it): a line's DPS part
        isn't the item's defences' doing and keeps the worn measurement (v1.0.0.16)."""
        res = self.ranked(Goal("dps"), "Gloves", worn_dps_pct=6.0, plain_dps_pct=4.31,
                          worn_ehp_pct=3.0, plain_ehp_pct=1.0)
        self.assertAlmostEqual(res.gain, 6.0, places=6)
        self.assertFalse(res.limited)
        self.assertEqual(res.note, "")
        res = self.ranked(Goal("both"), "Gloves", worn_dps_pct=6.0, plain_dps_pct=4.31,
                          worn_ehp_pct=3.0, plain_ehp_pct=1.0)
        self.assertAlmostEqual(res.gain, 6.0 + 0.5 * 1.0, places=6)    # only EHP is bounded
        self.assertAlmostEqual(res.on_top, 6.0 + 0.5 * 3.0, places=6)
        self.assertTrue(res.limited)

    def test_never_raised_never_a_loss_and_quiet_when_nothing_shows(self):
        # smaller on the worn item (a resistance the item already caps): the worn number
        res = self.ranked(Goal("ehp"), worn_ehp_pct=0.0, plain_ehp_pct=0.86)
        self.assertEqual((res.gain, res.limited), (0.0, False))
        # a loss on the plain copy never turns a gain into a loss: counted as nothing
        res = self.ranked(Goal("ehp"), worn_ehp_pct=2.0, plain_ehp_pct=-1.0)
        self.assertEqual((res.gain, res.limited), (0.0, True))
        # a loss on the worn item stays what it is
        res = self.ranked(Goal("ehp"), worn_ehp_pct=-2.0, plain_ehp_pct=1.0)
        self.assertAlmostEqual(res.gain, -2.0, places=6)
        self.assertFalse(res.limited)
        # lowered by less than the shown precision: the lower number, no note
        res = self.ranked(Goal("ehp"), worn_ehp_pct=0.07, plain_ehp_pct=0.03)
        self.assertAlmostEqual(res.gain, 0.03, places=6)
        self.assertFalse(res.limited)
        self.assertEqual(res.note, "")

    def test_jewellery_and_weapons_keep_the_worn_measurement(self):
        for cls, defences in (("Rings", frozenset()), ("Belts", frozenset()),
                              ("Spears", frozenset()), ("Body Armours", frozenset())):
            with self.subTest(cls=cls):
                res = self.ranked(Goal("ehp"), cls, defences, worn_ehp_pct=11.56,
                                  plain_ehp_pct=0.37)
                self.assertFalse(res.plain_bound)
                self.assertAlmostEqual(res.gain, 11.56, places=6)
                self.assertFalse(res.limited)

    def test_a_custom_goal_bounds_its_defensive_numbers_only(self):
        """Deflection Rating (group "armour") is bounded; a recovery number isn't."""
        goal = Goal("custom", [Part("DeflectionRating"), Part("LifeRecoup")])
        base = {"DeflectionRating": 1000.0}
        applies = self.cand("Gain Deflection Rating equal to #% of Evasion Rating",
                            "Gain Deflection Rating equal to 22% of Evasion Rating", 22)
        answer = self.answer(plain={"DeflectionRating": 1036.0, "LifeRecoup": 104.0},
                             worn={"DeflectionRating": 1287.0, "LifeRecoup": 110.0})
        probe = self.probe([applies], {applies.key: answer})
        for entry in (probe["plain"], probe["keepBase"]):
            entry["metrics"].update(base)
        (res,) = upgrade.rank_stats(upgrade.stat_results(
            [applies], probe, "Body Armours", self.DEFENCES), goal)
        self.assertAlmostEqual(res.on_top, 28.7 + 10.0, places=6)
        self.assertAlmostEqual(res.gain, 3.6 + 10.0, places=6)
        self.assertTrue(res.limited)

    def test_a_cap_is_judged_by_the_measurement_on_the_worn_item(self):
        """mark_caps asks whether more of the stat on top of the item adds nothing: the
        number as measured, not the plain copy's bound (which may be 0 for another reason)."""
        cand = self.cand("+#% of Armour also applies to Elemental Damage",
                         "+41% of Armour also applies to Elemental Damage", 41)
        kept = upgrade.StatResult(cand, Measure({}, {}), kind="explicit", score=5.0,
                                  cap=upgrade.Cap(30.0, "+30% of Armour also applies"))
        add = upgrade.StatResult(cand, Measure({}, {}), on_worn=True, gain=0.0, on_top=3.0)
        upgrade.mark_caps([kept], [add])
        self.assertFalse(kept.capped)
        add.on_top = 0.0
        upgrade.mark_caps([kept], [add])
        self.assertTrue(kept.capped)


@tests.needs_regex_data
class WornAndCapTests(unittest.TestCase):
    """v1.0.0.16 (the maintainer's decision of 2026-12-11, docs/plan-find-upgrades.md section 8): a
    suggested stat is measured put on top of the item as worn, in Keep's own context; a line
    of the item at its cap is a floor at the cap's value, never a weight. The DPS numbers
    are the real PoB's for The Ordained on the maintainer's Twister build (0.5's "+7.14% to
    Critical Hit Chance", its cap at +7.09 %). Since the merge (1.0.0.30) the line is 1.0's
    "62% increased Critical Hit Chance" with its cap at 61 %, its trade stat settled as the
    user's "match…" would settle it (1.0's site lists the text twice, v0.79.6)."""

    NOW, BARE, NO_CRIT = 1_915_074.4452088, 377_885.16762869, 970_784.60272574
    CAP = 61        # "61% increased Critical Hit Chance" still reaches the cap
    CRIT = "#% increased Critical Hit Chance"

    @classmethod
    def setUpClass(cls):
        from windhover.pricing.manual_matches import ManualChoice, ManualMatches
        cls.stats = TradeStats.from_file(STATS)
        cls.stats.manual = ManualMatches(path=None)      # in memory only
        cls.stats.manual.set(*cls.stats.manual_key(cls.CRIT, "suffix", "Spears"),
                             ManualChoice("explicit.stat_2375316951", cls.CRIT))
        cls.cands = [c for c in upgrade.candidates("Spears", frozenset(), cls.stats)
                     if not c.problem]

    def by(self, template):
        return next(c for c in self.cands if c.template == template)

    def answer(self, bare_dps, worn_dps, **metrics):
        return {"metrics": {**BEFORE, **metrics}, "dps": {"after": bare_dps}, "counted": True,
                "worn": {"metrics": {**BEFORE, **metrics}, "dps": {"after": worn_dps}}}

    def probe(self, cands, answers, keep=()):
        entries = [{"kind": kind, "index": at + 1, "text": text, "counted": True,
                    "metrics": dict(BEFORE), "dps": {"after": dps}}
                   for at, (kind, text, dps) in enumerate(keep)]
        now = {"metrics": dict(BEFORE), "dps": {"after": self.NOW}}
        return {"plain": {"metrics": dict(BEFORE), "dps": {"after": self.BARE}},
                "keepBase": now, "worn": now, "keep": entries or None,
                "lines": [answers[c.key] for c in cands]}

    def test_a_suggested_stat_is_measured_on_the_item_as_worn(self):
        """21 % attack speed on the bare spear adds 78,327 DPS (4.09 % of the build now,
        what v1.0.0.12 showed); on the spear as worn, with its crit, quality and runes, it
        adds 396,612 DPS: +20.71 %, what the build really gains."""
        speed = self.by("#% increased Attack Speed")
        probe = self.probe([speed], {speed.key: self.answer(self.BARE + 78_327.0,
                                                            self.NOW + 396_612.0)})
        (res,) = upgrade.rank_stats(upgrade.stat_results([speed], probe, "Spears"),
                                    Goal("dps"))
        self.assertTrue(res.on_worn)
        self.assertAlmostEqual(res.gain, 20.71, places=2)
        self.assertAlmostEqual(res.bare.dps_pct(), 4.09, places=2)    # the plain copy's, kept
        # an empty slot, or an answer without the worn measurement: the plain copy as before
        for change in (lambda p: p.update(worn=None),
                       lambda p: p["lines"][0].pop("worn")):
            old = self.probe([speed], {speed.key: self.answer(self.BARE + 78_327.0,
                                                              self.NOW + 396_612.0)})
            change(old)
            (res,) = upgrade.rank_stats(upgrade.stat_results([speed], old, "Spears"),
                                        Goal("dps"))
            self.assertFalse(res.on_worn)
            self.assertIsNone(res.bare)
            self.assertAlmostEqual(res.gain, 4.09, places=2)

    def test_what_a_line_covers_is_still_read_on_the_plain_copy(self):
        """A replacement doesn't bring the worn item's resistances: the plain copy misses
        10 % fire resistance and the line covers it (worth 20), though on top of the worn
        item, whose own line caps it, the same line changes nothing."""
        fire = upgrade.Candidate("+#% to Fire Resistance", "suffix", "+30% to Fire Resistance",
                                 (30,), 20.0, 40.0, "explicit.fire", typical_value=30.0)
        probe = self.probe([fire], {fire.key: self.answer(self.BARE, self.NOW)})
        probe["plain"]["metrics"]["MissingFireResist"] = 10.0
        (res,) = upgrade.rank_stats(upgrade.stat_results([fire], probe, "Rings"), Goal("ehp"))
        self.assertTrue(res.on_worn)
        self.assertEqual((res.gain, res.need, res.score), (0.0, 20.0, 20.0))
        self.assertIn("covers 10 of 10 % missing fire", res.note)

    def test_an_armour_line_a_total_covers_keeps_the_plain_copys_measurement(self):
        """Morior Invictus (458 % increased defences): "+221 to Evasion Rating" on top of it
        read +24 % EHP, on the plain copy +0.7 %. The Evasion total searches that line, so
        it stays with its total and keeps the plain copy's number; a line no total covers,
        and every line of an attack weapon, is measured on the item as worn."""
        defences = frozenset({"Evasion"})
        evasion = upgrade.Candidate("+# to Evasion Rating", "prefix", "+221 to Evasion Rating",
                                    (221,), 150.0, 300.0, "explicit.ev", typical_value=221.0)
        chaos = upgrade.Candidate("+#% to Chaos Resistance", "suffix",
                                  "+22% to Chaos Resistance", (22,), 15.0, 27.0, "explicit.ch",
                                  typical_value=22.0)
        ehp = BEFORE["TotalEHP"]

        def answer(bare, worn):
            return {"metrics": {**BEFORE, "TotalEHP": ehp * bare}, "dps": {"after": self.BARE},
                    "worn": {"metrics": {**BEFORE, "TotalEHP": ehp * worn},
                             "dps": {"after": self.NOW}}}
        probe = self.probe([evasion, chaos], {evasion.key: answer(1.007, 1.24),
                                              chaos.key: answer(1.0, 1.03)})
        self.assertTrue(upgrade.left_to_total(evasion.template, "Body Armours", defences))
        self.assertFalse(upgrade.left_to_total(chaos.template, "Body Armours", defences))
        self.assertFalse(upgrade.left_to_total("#% increased Physical Damage", "Spears"))
        by = {r.candidate.key: r for r in upgrade.rank_stats(
            upgrade.stat_results([evasion, chaos], probe, "Body Armours", defences),
            Goal("ehp"))}
        self.assertFalse(by[evasion.key].on_worn)
        self.assertAlmostEqual(by[evasion.key].gain, 0.7, places=6)
        self.assertTrue(by[chaos.key].on_worn)
        self.assertAlmostEqual(by[chaos.key].on_top, 3.0, places=6)
        # v1.0.0.18: its defensive part counts no more than on the plain copy (0 here)
        self.assertEqual((by[chaos.key].gain, by[chaos.key].limited), (0.0, True))
        # on jewellery (no local defences) the worn measurement is the gain, as before
        ring = upgrade.rank_stats(upgrade.stat_results([chaos], self.probe(
            [chaos], {chaos.key: answer(1.0, 1.03)}), "Rings"), Goal("ehp"))[0]
        self.assertAlmostEqual(ring.gain, 3.0, places=6)

    def capped_probe(self, more_dps=None):
        """The spear: its crit line halves the DPS when taken away; more crit on top adds
        nothing (or `more_dps`); 145 % physical on top adds 19.28 %."""
        crit, phys = self.by(self.CRIT), self.by("#% increased Physical Damage")
        cands = [crit, phys]
        answers = {crit.key: self.answer(self.BARE + 213_166.0, more_dps or self.NOW),
                   phys.key: self.answer(self.BARE + 149_376.0, self.NOW * 1.1928)}
        return cands, self.probe(cands, answers, keep=(
            ("explicit", "227% increased Physical Damage", self.NOW * 0.70),
            ("explicit", "62% increased Critical Hit Chance", self.NO_CRIT),
            ("rune", "+12% to Cold Resistance", self.NOW)))

    def swap(self, calls):
        def run(index, texts):
            calls.append((index, list(texts)))
            value = float(texts[0].split("%")[0].lstrip("+"))
            dps = self.NOW if value >= self.CAP else self.NOW * (0.5 + 0.008 * value)
            return [{"metrics": dict(BEFORE), "dps": {"after": dps}}]
        return run

    def test_the_cap_is_found_by_walking_the_line_down(self):
        """Path of Building says where the cap is, no list does: the crit line's own number
        is walked down from 62 % until the DPS is no longer what it is now; about ten
        calculations. A line more of which still helps, and a rune, are never walked."""
        cands, probe = self.capped_probe()
        calls = []
        caps = upgrade.cap_search(probe, cands, self.swap(calls), "Spears")
        self.assertEqual([c is not None for c in caps], [False, True, False])
        cap = caps[1]
        self.assertEqual((cap.value, cap.text), (61, "61% increased Critical Hit Chance"))
        self.assertEqual(cap.metrics, ("dps",))
        self.assertLessEqual(len(calls), 11)
        self.assertEqual({index for index, _t in calls}, {2})          # the bridge's own count
        self.assertEqual(calls[0][1], ["62% increased Critical Hit Chance"])   # as worn
        self.assertTrue(all(len(texts) == 1 for _i, texts in calls))
        # more crit still adds something: no cap, nothing walked
        cands, probe = self.capped_probe(more_dps=self.NOW * 1.02)
        calls = []
        self.assertEqual(upgrade.cap_search(probe, cands, self.swap(calls), "Spears"),
                         [None, None, None])
        self.assertEqual(calls, [])
        # a probe without the worn measurement (an empty slot, an older worker): nothing
        self.assertEqual(upgrade.cap_search({"keep": probe["keep"]}, cands, self.swap(calls)), [])
        # Path of Building answers the written-out line differently from the worn one: no
        # cap is claimed
        cands, probe = self.capped_probe()
        self.assertEqual(upgrade.cap_search(
            probe, cands, lambda i, t: [{"metrics": dict(BEFORE), "dps": {"after": 1.0}}],
            "Spears"), [None, None, None])

    def ranked(self, goal, more_dps=None, caps=True):
        cands, probe = self.capped_probe(more_dps)
        if caps:
            probe["caps"] = upgrade.cap_search(probe, cands, self.swap([]), "Spears")
        ranked = upgrade.rank_stats(upgrade.stat_results(cands, probe, "Spears"), goal)
        kept = upgrade.rank_keep(upgrade.keep_results(probe, cands), goal)
        upgrade.mark_caps(kept, ranked)
        return kept, ranked

    def test_a_line_at_its_cap_is_a_floor_and_has_no_weight(self):
        kept, ranked = self.ranked(Goal("dps"))
        crit = next(r for r in kept if "Critical" in r.candidate.text)
        phys = next(r for r in kept if "Physical" in r.candidate.text)
        self.assertTrue(crit.capped)
        self.assertFalse(phys.capped)                # below any cap: it keeps its weight
        weights = upgrade.mix_weights(kept + ranked)
        self.assertNotIn(crit.candidate.key, weights.weights)
        self.assertIn("at its cap", weights.why[crit.candidate.key])
        self.assertIn(phys.candidate.key, weights.weights)
        # Keep and Add agree per point for the stat below its cap: 30 % / 227 and
        # 19.28 % / 145, one weight whichever the search sends
        add = next(r for r in ranked if "Physical" in r.candidate.text)
        self.assertAlmostEqual(weights.weights[phys.candidate.key],
                               weights.weights[add.candidate.key], delta=0.11)
        covered = {r.candidate.key: c for r in kept + ranked
                   if (c := upgrade.covered_by(r.candidate.template, "Spears", ()))}
        ticks, musts = upgrade.default_choice(kept, ranked, covered, "Spears")
        self.assertIn(crit.candidate.key, ticks)
        self.assertIn(crit.candidate.key, musts)           # a floor: required
        self.assertNotIn(phys.candidate.key, musts)        # a weapon's weighted line
        self.assertIn("61", upgrade.cap_tip(crit))
        self.assertEqual(upgrade.cap_tip(phys), "")
        more = next(r for r in ranked if "Critical" in r.candidate.text)
        self.assertIn("already reaches the cap", more.note)

    def test_a_stat_below_its_cap_or_capped_for_another_goal_keeps_its_weight(self):
        # more of it still adds 2 %: a weight, no floor
        kept, ranked = self.ranked(Goal("dps"), more_dps=self.NOW * 1.02)
        crit = next(r for r in kept if "Critical" in r.candidate.text)
        self.assertFalse(crit.capped)
        self.assertIn(crit.candidate.key, upgrade.mix_weights(kept + ranked).weights)
        # the goal doesn't count what the line gives (EHP): nothing lost, so no floor
        kept, _ranked = self.ranked(Goal("ehp"))
        self.assertFalse(next(r for r in kept if "Critical" in r.candidate.text).capped)
        # no cap found (no walk ran): never capped, whatever the numbers say
        kept, _ranked = self.ranked(Goal("dps"), caps=False)
        self.assertFalse(any(r.capped for r in kept))


class RankingTests(unittest.TestCase):
    def results(self):
        def cand(text, template):
            return upgrade.Candidate(template, "suffix", text, (1,), 1.0, 2.0, "explicit.x")
        plain = {"metrics": {**BEFORE, "MissingFireResist": 10.0, "ReqStr": 100.0,
                             "Str": 80.0}, "dps": {"after": 1000.0}}

        def line(dps=1000.0, **after):
            return {"metrics": {**plain["metrics"], **after}, "dps": {"after": dps}}
        cands = [cand("+30% to Fire Resistance", "+#% to Fire Resistance"),
                 cand("+30% to Cold Resistance", "+#% to Cold Resistance"),
                 cand("+30 to Strength", "+# to Strength"),
                 cand("30% increased Critical Damage Bonus", "#% increased Critical Damage "
                      "Bonus"),
                 cand("+80 to maximum Life", "+# to maximum Life"),
                 cand("20% increased Rarity of Items found", "#% increased Rarity")]
        probe = {"plain": plain, "lines": [
            line(MissingFireResist=0.0), line(), line(Str=110.0),
            line(1050.0), line(TotalEHP=51_000.0, Life=2080.0),
            dict(line(), counted=False)]}
        return upgrade.stat_results(cands, probe)

    def test_needs_count_beside_the_goal_and_over_cap_counts_nothing(self):
        ranked = upgrade.rank_stats(self.results(), Goal("dps"))
        by = {r.candidate.text: r for r in ranked}
        fire = by["+30% to Fire Resistance"]
        self.assertEqual(fire.need, 20.0)                    # 10 points x 2
        self.assertIn("covers 10 of 10 % missing fire", fire.note)
        cold = by["+30% to Cold Resistance"]
        self.assertEqual(cold.score, 0.0)
        self.assertIn("at the cap without it", cold.note)
        self.assertEqual(by["+30 to Strength"].need, 100.0)  # the whole requirement
        self.assertEqual(by["30% increased Critical Damage Bonus"].gain, 5.0)
        rarity = by["20% increased Rarity of Items found"]
        self.assertEqual(rarity.score, 0.0)
        self.assertIn("doesn't calculate", rarity.note)
        self.assertEqual(ranked[0].candidate.text, "+30 to Strength")

    def test_an_add_gain_is_a_share_of_the_build_as_it_is_now(self):
        """v1.0.0.12 (the maintainer's decision of 2026-12-11), with the real PoB's numbers for The
        Ordained on their Twister build: the build has 1,915,074 DPS as worn and 377,885
        with a bare spear. "+4.1% to Critical Hit Chance" on the bare spear adds 213,166
        DPS: that read +56.4 % (of the bare build) beside Keep's -49.3 % for the worn
        "+7.14%" line; it is +11.1 % of the build as it is now."""
        NOW, BARE, WITH = 1_915_074.4452088, 377_885.16762869, 591_051.19
        cand = upgrade.Candidate("+#% to Critical Hit Chance", "suffix",
                                 "+4.1% to Critical Hit Chance", (4.1,), 3.0, 5.0,
                                 "explicit.stat_518292764", typical_value=4.1)
        plain = {"metrics": dict(BEFORE), "dps": {"after": BARE}}
        line = {"metrics": {**BEFORE, "TotalEHP": BEFORE["TotalEHP"] + 1000.0},
                "dps": {"after": WITH}}
        now = {"metrics": {**BEFORE, "TotalEHP": BEFORE["TotalEHP"] * 2}, "dps": {"after": NOW}}
        old = upgrade.stat_results([cand], {"plain": plain, "lines": [line]})[0]
        self.assertAlmostEqual(old.measure.dps_pct(), 56.41, places=2)     # no base: as before
        for key in ("keepBase", "build"):        # Keep's base first, else the loaded build
            res = upgrade.stat_results([cand], {"plain": plain, "lines": [line], key: now})[0]
            self.assertAlmostEqual(res.measure.dps_pct(), 11.13, places=2, msg=key)
            # EHP likewise: +1,000 of a build that has 100,000 now is 1 %, not 2 %
            self.assertAlmostEqual(res.measure.pct("TotalEHP"), 1.0, msg=key)
            ranked = upgrade.rank_stats([res], Goal("dps"))
            self.assertAlmostEqual(ranked[0].score, 11.13, places=2)
            both = upgrade.rank_stats([res], Goal("both"))
            self.assertAlmostEqual(both[0].score, 11.13 + 0.5, places=2)
        # the worn item's own measurement wins over the loaded build's
        other = {"metrics": dict(BEFORE), "dps": {"after": 1.0}}
        res = upgrade.stat_results([cand], {"plain": plain, "lines": [line],
                                            "keepBase": now, "build": other})[0]
        self.assertAlmostEqual(res.measure.dps_pct(), 11.13, places=2)
        # a build without DPS (or a number PoB doesn't deliver): in % of the plain item
        zero = {"metrics": {"TotalEHP": 0.0}, "dps": {"after": 0.0}}
        res = upgrade.stat_results([cand], {"plain": plain, "lines": [line], "build": zero})[0]
        self.assertAlmostEqual(res.measure.dps_pct(), 56.41, places=2)
        self.assertAlmostEqual(res.measure.pct("TotalEHP"), 2.0)
        # the resistances and requirements a line covers are read on the plain item, as before
        self.assertEqual(res.measure.before, plain["metrics"])

    def test_keep_and_add_are_on_one_scale(self):
        """The same change of the same size reads the same in Keep and in Add, so Best mix
        weighs the two alike (before: Add's weight was the build-now / bare-build ratio
        larger, about five times on the maintainer's spear)."""
        now = {"metrics": dict(BEFORE), "dps": {"after": 2000.0}}
        cand = upgrade.Candidate("#% increased Attack Speed", "suffix",
                                 "10% increased Attack Speed", (10,), 8.0, 12.0, "explicit.a",
                                 typical_value=10.0)
        # Add: the bare item gives 400 DPS, the line 100 more
        add = upgrade.stat_results([cand], {
            "plain": {"metrics": dict(BEFORE), "dps": {"after": 400.0}},
            "lines": [{"metrics": dict(BEFORE), "dps": {"after": 500.0}}],
            "keepBase": now})[0]
        # Keep: the worn item's own line, worth the same 100 DPS
        keep = upgrade.keep_results({"keepBase": now, "keep": [{
            "kind": "explicit", "text": "10% increased Attack Speed", "counted": True,
            "metrics": dict(BEFORE), "dps": {"after": 1900.0}}]}, [cand])[0]
        goal = Goal("dps")
        upgrade.rank_stats([add], goal)
        upgrade.rank_keep([keep], goal)
        self.assertAlmostEqual(add.score, 5.0)
        self.assertAlmostEqual(keep.score, 5.0)
        weights = upgrade.mix_weights([keep, add])
        self.assertEqual(weights.weights[keep.candidate.key], weights.weights[add.candidate.key])

    def test_each_goal_ranks_by_its_own_numbers(self):
        for goal, best in ((Goal("dps"), "30% increased Critical Damage Bonus"),
                           (Goal("ehp"), "+80 to maximum Life"),
                           (Goal("custom", [Part("Life")]), "+80 to maximum Life")):
            ranked = [r for r in upgrade.rank_stats(self.results(), goal) if r.need == 0]
            self.assertEqual(ranked[0].candidate.text, best, goal.mode)

    def test_default_ticks_and_count(self):
        ranked = upgrade.rank_stats(self.results(), Goal("dps"))
        ticks = upgrade.default_ticks(ranked)
        self.assertEqual(len(ticks), 3)      # only stats with a real gain
        self.assertEqual(upgrade.default_count(0), 0)
        self.assertEqual(upgrade.default_count(1), 1)
        self.assertEqual(upgrade.default_count(5), 3)
        self.assertEqual(upgrade.default_count(20), 3)

    def test_must_have_stats_leave_the_count_group(self):
        """v0.48.1: N over the stats that aren't must-have; lowered with a note when must-have
        stats leave too few; the user's choice otherwise."""
        plan = upgrade.count_plan
        self.assertEqual(plan(None, 5, 0), (3, ""))            # the default
        self.assertEqual(plan(4, 5, 2), (4, ""))               # the user's choice fits
        self.assertEqual(plan(4, 2, 3),
                         (2, "At least 2: the must-have stats leave 2 other ticked stats."))
        self.assertEqual(plan(3, 1, 1),
                         (1, "At least 1: the must-have stats leave 1 other ticked stat."))
        self.assertEqual(plan(2, 0, 3),
                         (0, "Every ticked stat is a must-have: all of them are required."))
        self.assertEqual(plan(4, 2, 0), (2, ""))               # unticked, no must: quietly
        self.assertEqual(plan(None, 0, 0), (0, ""))


class ListingTests(unittest.TestCase):
    def result(self, gain_pct, price, broken=False):
        r = upgrade.ListingResult(object(), measure({}, 1000.0 * (1 + gain_pct / 100)),
                                  price=price)
        goal = Goal("dps", floors=[Floor("Life", 99999.0)] if broken else [])
        upgrade.judge(r, goal)
        return r

    def test_value_ignores_tiny_gains_and_missing_prices(self):
        cheap_tiny = self.result(0.5, 0.01)
        good = self.result(10.0, 2.0)
        great = self.result(20.0, 10.0)
        cheap = self.result(2.0, 0.05)          # under the floor: counts as the floor
        no_price = self.result(15.0, None)
        broken = self.result(30.0, 1.0, broken=True)
        loser = self.result(-5.0, 0.1)
        results = [cheap_tiny, good, great, cheap, no_price, broken, loser]
        floor = upgrade.value_rank(results)
        self.assertAlmostEqual(floor, 0.2)      # median(10, 2, 0.05) x 0.1... of upgrades
        self.assertIsNone(cheap_tiny.value)
        self.assertIsNone(no_price.value)
        self.assertIsNone(broken.value)
        self.assertIsNone(loser.value)
        self.assertAlmostEqual(good.value, 5.0)
        self.assertAlmostEqual(cheap.value, 10.0)   # 2 % / 0.2, not 2 % / 0.05
        order = upgrade.sorted_results(results, "value")
        self.assertEqual(order[0], cheap)
        self.assertEqual(order[-1], broken)        # a broken rule always last
        by_gain = upgrade.sorted_results(results, "gain")
        self.assertEqual(by_gain[0], great)
        self.assertEqual(by_gain[-1], broken)
        by_price = upgrade.sorted_results(results, "price")
        self.assertEqual(by_price[0], cheap_tiny)
        self.assertIn("doesn't win by itself", upgrade.value_tip())

    def test_upgrade_needs_a_gain_and_no_broken_rule(self):
        self.assertTrue(self.result(1.0, 1.0).upgrade)
        self.assertFalse(self.result(0.0, 1.0).upgrade)
        self.assertFalse(self.result(5.0, 1.0, broken=True).upgrade)


class QueryTests(unittest.TestCase):
    def test_gloves_query(self):
        search = uq.UpgradeSearch(
            "armour.gloves",
            [uq.Wanted("explicit.stat_3299347043", 60.0), uq.Wanted("explicit.stat_1", 31.0),
             uq.Wanted("explicit.stat_2", None)], 2,
            [uq.Wanted("pseudo.pseudo_total_life", 80.0)], frozenset({"EnergyShield"}), 88,
            uq.UpgradeFilters(5.0, "divine", "same", True, "rare", "no", "securable"))
        q = uq.build_upgrade_query(search)
        self.assertEqual(q.to_json(), {
            "query": {
                "status": {"option": "securable"},
                "stats": [
                    {"type": "and", "filters": [
                        {"id": "pseudo.pseudo_total_life", "disabled": False,
                         "value": {"min": 80.0}}]},
                    {"type": "count", "value": {"min": 2}, "filters": [
                        {"id": "explicit.stat_3299347043", "disabled": False,
                         "value": {"min": 60.0}},
                        {"id": "explicit.stat_1", "disabled": False, "value": {"min": 31.0}},
                        {"id": "explicit.stat_2", "disabled": False}]}],
                "filters": {
                    "type_filters": {"filters": {"category": {"option": "armour.gloves"},
                                                 "rarity": {"option": "rare"}}},
                    "equipment_filters": {"filters": {"es": {"min": 1}}},
                    "req_filters": {"filters": {"lvl": {"max": 88}}},
                    "misc_filters": {"filters": {"corrupted": {"option": "false"}}},
                    "trade_filters": {"filters": {"price": {"max": 5, "option": "divine"}}}}},
            "sort": {"price": "asc"}})
        from windhover.pricing.trade import TradeConfig
        q.validate(TradeConfig.from_file())
        text = uq.readable(q)
        self.assertIn("at least 2 of", text)
        self.assertIn("trade_filters.price", text)

    def test_ring_and_weapon_and_defaults(self):
        ring = uq.build_upgrade_query(uq.UpgradeSearch("accessory.ring", [uq.Wanted(
            "explicit.a", 10.0)], 5, filters=uq.UpgradeFilters(armour="same")))
        data = ring.to_json()["query"]
        self.assertNotIn("equipment_filters", data.get("filters", {}))   # rings: no defences
        self.assertEqual(data["stats"][1]["value"], {"min": 1})          # clamped to the count
        self.assertNotIn("trade_filters", data["filters"])               # no price: none
        self.assertNotIn("rarity", data["filters"]["type_filters"]["filters"])
        spear = uq.build_upgrade_query(uq.UpgradeSearch(
            "weapon.spear", [], 0, [], frozenset(), None,
            uq.UpgradeFilters(2.5, "exalted", status="available")))
        data = spear.to_json()["query"]
        self.assertEqual(data["status"], {"option": "available"})
        self.assertEqual(len(data["stats"]), 1)                          # no count group
        self.assertEqual(data["filters"]["trade_filters"]["filters"]["price"],
                         {"max": 2.5, "option": "exalted"})
        self.assertNotIn("req_filters", data["filters"])                 # no level known
        both = uq.build_upgrade_query(uq.UpgradeSearch(
            "armour.chest", [], 0, defences=frozenset({"Armour", "Evasion"})))
        self.assertEqual(both.to_json()["query"]["filters"]["equipment_filters"]["filters"],
                         {"ar": {"min": 1}, "ev": {"min": 1}})
        anyway = uq.build_upgrade_query(uq.UpgradeSearch(
            "armour.chest", [], 0, defences=frozenset({"Armour"}),
            filters=uq.UpgradeFilters(armour="any")))
        self.assertNotIn("equipment_filters", anyway.to_json()["query"].get("filters", {}))

    def price_query(self, amount, currency):
        return uq.build_upgrade_query(uq.UpgradeSearch(
            "armour.gloves", [], 0, filters=uq.UpgradeFilters(amount, currency)))

    def rates(self, **extra):
        from windhover.pricing.prices import PriceTable
        return PriceTable("ggg_exchange", "League", "currency", "Divine Orb",
                          {"Exalted Orb": 387.3, "Chaos Orb": 10.0}, {}, 0.0, **extra)

    @staticmethod
    def price_of(query):
        return query.to_json()["query"]["filters"]["trade_filters"]["filters"]["price"]

    def test_max_price_sent_as_exalted_equivalent(self):
        # v0.48.5 (review N-1): "max 5 div" counts every listing by its value in exalted
        q = self.price_query(5.0, "divine")
        sent, note = uq.price_as_equivalent(q, self.rates())
        self.assertEqual(self.price_of(sent), {"max": 1936})          # 5 × 387.3, no option
        self.assertIn("about 1,936 ex", note)
        self.assertEqual(self.price_of(q), {"max": 5.0, "option": "divine"})   # not changed
        sent, _ = uq.price_as_equivalent(self.price_query(50.0, "chaos"), self.rates())
        self.assertEqual(self.price_of(sent), {"max": 1936})          # 50 / 10 × 387.3
        sent, _ = uq.price_as_equivalent(self.price_query(0.1, "chaos"), self.rates())
        self.assertEqual(self.price_of(sent), {"max": 3.8})           # small: one decimal
        sent, note = uq.price_as_equivalent(self.price_query(2.5, "exalted"), None)
        self.assertEqual((self.price_of(sent), note), ({"max": 2.5}, ""))   # needs no rate

    def test_a_large_max_price_reads_without_an_exponent(self):
        # v0.68.2 (the maintainer's in-game test, point 9): "about 2.14312e+06 ex" before
        _sent, note = uq.price_as_equivalent(self.price_query(5000.0, "divine"), self.rates())
        self.assertIn("Max 5,000 div = about 1,936,500 ex", note)
        self.assertNotIn("e+", note)
        _sent, note = uq.price_as_equivalent(self.price_query(2000000.0, "divine"), None)
        self.assertIn("max 2,000,000 div", note)

    def test_max_price_without_a_rate_keeps_the_currency(self):
        q = self.price_query(5.0, "divine")
        for rates in (None, self.rates(reliable=frozenset({"Divine Orb"}))):
            sent, note = uq.price_as_equivalent(q, rates)
            self.assertEqual(self.price_of(sent), {"max": 5.0, "option": "divine"})
            self.assertIn("only listings priced in Divine Orbs", note)
        none = uq.build_upgrade_query(uq.UpgradeSearch("armour.gloves", [], 0))
        self.assertEqual(uq.price_as_equivalent(none, self.rates()), (none, ""))

    def test_filters_from_settings(self):
        f = uq.UpgradeFilters.from_dict({"max_price": 3, "currency": "chaos", "armour": "x",
                                         "level": False, "rarity": "unique",
                                         "corrupted": "no", "status": "nope"})
        self.assertEqual((f.max_price, f.currency, f.armour, f.level, f.rarity, f.corrupted,
                          f.status), (3.0, "chaos", "same", False, "unique", "no", "securable"))
        self.assertEqual(uq.UpgradeFilters.from_dict({"max_price": True}).max_price, None)
        self.assertEqual(uq.UpgradeFilters.from_dict(f.to_dict()), f)


class SlotTests(unittest.TestCase):
    BASES = '''itemBases["Sirenscale Gloves"] = {
	type = "Gloves",
	subType = "Energy Shield",
	armour = { EnergyShield = 54, },
	req = { level = 80, int = 101, },
}
itemBases["Silk Gloves"] = {
	type = "Gloves",
	subType = "Energy Shield",
	armour = { EnergyShield = 20, },
	req = { level = 5, },
}
itemBases["Ruby Ring"] = {
	type = "Ring",
	req = { level = 1, },
}
'''

    def test_targets(self):
        from types import SimpleNamespace
        from windhover.pob.base_data import parse_bases
        bases = parse_bases(self.BASES)
        cats = {"Gloves": "armour.gloves", "Rings": "accessory.ring"}

        def gear(slot, name="", base=""):
            return SimpleNamespace(slot=slot, label=slot, name=name, base=base,
                                   empty=not name)
        ring = upgrade.slot_target(gear("Ring 2", "Grip", "Ruby Ring"), bases, cats, 90)
        self.assertEqual((ring.item_cls, ring.category, ring.problem, ring.base_text),
                         ("Rings", "accessory.ring", "", None))
        low = upgrade.slot_target(gear("Gloves"), bases, cats, 20)
        self.assertEqual(low.base, "Silk Gloves")          # the best the level allows
        self.assertIn("Silk Gloves", low.base_text)
        self.assertEqual(low.defences, frozenset({"EnergyShield"}))
        high = upgrade.slot_target(gear("Gloves"), bases, cats, 90)
        self.assertEqual(high.base, "Sirenscale Gloves")
        weapon = upgrade.slot_target(gear("Weapon 1"), bases, cats, 90)
        self.assertIn("choose a weapon", weapon.problem)
        flask = upgrade.slot_target(gear("Flask 1", "x", "y"), bases, cats, 90)
        self.assertTrue(flask.problem)
        self.assertEqual(upgrade.slot_target(gear("Weapon 1 Swap", "x", "Ruby Ring"), bases,
                                             cats, 90).weapon_set, 2)
        # v0.79.12: every weapon slot is measured in its own set (PoB 0.25.0's third one too)
        self.assertEqual(upgrade.slot_target(gear("Weapon 1", "x", "Ruby Ring"), bases,
                                             cats, 90).weapon_set, 1)
        self.assertEqual(upgrade.slot_target(gear("Weapon 2 Set 3", "x", "Ruby Ring"), bases,
                                             cats, 90).weapon_set, 3)
        self.assertTrue(upgrade.offered_slot("Weapon 1 Set 3"))
        self.assertIsNone(upgrade.slot_target(gear("Gloves"), bases, cats, 90).weapon_set)
        self.assertTrue(upgrade.offered_slot("Jewel 61834"))     # v0.68.0: jewels too
        self.assertFalse(upgrade.offered_slot("Charm 1"))

    def test_shields_and_staves_by_the_old_and_the_new_names_of_pob(self):
        """PoB 0.28 calls a shield Targe, Crest Shield or Tower Shield and a quarterstaff
        Quarterstaff; before, they were Shield, and Staff with the sub type Warstaff."""
        from types import SimpleNamespace
        from windhover.pob.base_data import parse_bases
        cats = json.loads((tests.FIXTURES.parents[1] / "data" / "trade_matching.json").read_text(
            encoding="utf-8"))["categories"]
        shield, buckler = ("Shields", "armour.shield"), ("Bucklers", "armour.buckler")
        quarterstaff = ("Quarterstaves", "weapon.warstaff")
        armour = "{ Armour = 9, }"
        for pob, name, kind, sub_type, table, wanted in (
                ("0.27", "Test Tower Shield", "Shield", "Armour", armour, shield),
                ("0.27", "Test Targe", "Shield", "Armour/Evasion", armour, shield),
                ("0.27", "Test Buckler", "Shield", "Evasion", "{ Evasion = 9, }", buckler),
                ("0.27", "Test Quarterstaff", "Staff", "Warstaff", "", quarterstaff),
                ("0.27", "Test Staff", "Staff", "", "", ("Staves", "weapon.staff")),
                ("0.28", "Test Targe", "Targe", "Armour/Evasion", armour, shield),
                ("0.28", "Test Crest Shield", "Crest Shield", "Armour/Energy Shield", armour, shield),
                ("0.28", "Test Tower Shield", "Tower Shield", "Armour", armour, shield),
                ("0.28", "Test Buckler", "Buckler", "Evasion", "{ Evasion = 9, }", buckler),
                ("0.28", "Test Quarterstaff", "Quarterstaff", "", "", quarterstaff),
                ("0.28", "Test Staff", "Staff", "", "", ("Staves", "weapon.staff"))):
            with self.subTest(pob=pob, name=name):
                bases = parse_bases(
                    f'itemBases["Metadata/Items/Test"] = {{\n\tname = "{name}",\n\ttype = "{kind}",\n'
                    + (f'\tsubType = "{sub_type}",\n' if sub_type else "")
                    + (f"\tarmour = {table},\n" if table else "") + "\treq = { level = 5, },\n}\n")
                slot = "Weapon 1" if "taff" in name else "Weapon 2"
                target = upgrade.slot_target(
                    SimpleNamespace(slot=slot, label=slot, name="Grim Song", base=name, empty=False),
                    bases, cats, 90)
                self.assertEqual((target.item_cls, target.category, target.problem), (*wanted, ""))
                self.assertEqual(bool(target.defences), bool(table))


class JewelTests(unittest.TestCase):
    """v0.68.0 (the maintainer's in-game test, point 7): each normal jewel type with its own stats,
    from Path of Building's jewel mod data."""
    BASES = '''itemBases["Ruby"] = {
	type = "Jewel",
	tags = { default = true, jewel = true, strjewel = true, },
	req = { },
}
itemBases["Diamond"] = {
	type = "Jewel",
	tags = { default = true, dexjewel = true, intjewel = true, jewel = true, strjewel = true, },
	req = { },
}
itemBases["Time-Lost Ruby"] = {
	type = "Jewel",
	subType = "Radius",
	tags = { default = true, jewel = true, radius_jewel = true, str_radius_jewel = true, },
	req = { },
}
itemBases["Timeless Jewel"] = {
	type = "Jewel",
	subType = "Timeless",
	tags = { default = true, },
	req = { },
}
'''
    MODS = '''return {
	["JewelAccuracy"] = { type = "Prefix", affix = "Accurate", "(5-10)% increased Accuracy Rating", statOrder = { 1332 }, level = 1, group = "IncreasedAccuracyPercent", weightKey = { "dexjewel", "jewel", }, weightVal = { 1, 0 }, modTags = { "attack" }, tradeHashes = { [624954515] = { "(5-10)% increased Accuracy Rating" }, } },
	["JewelRadiusAccuracy"] = { type = "Prefix", affix = "Accurate", "(1-2)% increased Accuracy Rating", statOrder = { 1332 }, level = 1, group = "IncreasedAccuracyPercent", weightKey = { "dex_radius_jewel", "jewel", }, weightVal = { 1, 0 }, modTags = { "attack" }, },
	["JewelArmour"] = { type = "Prefix", affix = "Armoured", "(10-20)% increased Armour", statOrder = { 882 }, level = 1, group = "G", weightKey = { "strjewel", "jewel", }, weightVal = { 1, 0 }, modTags = { "defences", "armour" }, },
	["JewelRadiusArmour"] = { type = "Prefix", affix = "Armoured", "(2-3)% increased Armour", statOrder = { 882 }, level = 1, group = "G", weightKey = { "str_radius_jewel", "jewel", }, weightVal = { 1, 0 }, modTags = { }, },
	["JewelWeaponSwapSpeed"] = { type = "Suffix", affix = "of Swapping", "(15-25)% increased Weapon Swap Speed", statOrder = { 10535 }, level = 1, group = "W", weightKey = { "jewel", }, weightVal = { 0 }, modTags = { }, },
	["JewelCorruptedThing"] = { type = "Corrupted", affix = "", "+(4-6) to Strength", statOrder = { 1 }, level = 1, group = "S", weightKey = { "jewel", }, weightVal = { 1 }, modTags = { }, },
}
'''

    def setUp(self):
        from windhover.pob import jewel_mods
        from windhover.pob.base_data import parse_bases
        self.bases = parse_bases(self.BASES)
        self.mods = jewel_mods.parse_mods(self.MODS)

    def gear(self, slot, name="", base=""):
        from types import SimpleNamespace
        return SimpleNamespace(slot=slot, label=slot, name=name, base=base, empty=not name)

    def test_pob_rules_by_jewel_type(self):
        from windhover.pob import jewel_mods
        self.assertEqual(len(self.mods), 5)                    # the corrupted one left out
        self.assertEqual(self.bases["Ruby"].tags, frozenset({"default", "jewel", "strjewel"}))
        ruby = jewel_mods.rolls(self.mods, self.bases["Ruby"].tags)
        self.assertEqual(ruby[("prefix", "#% increased Armour")],
                         ["(10-20)% increased Armour"])          # not the radius twin's
        self.assertEqual(ruby[("prefix", "#% increased Accuracy Rating")], [])   # Emerald's
        self.assertEqual(ruby[("suffix", "#% increased Weapon Swap Speed")], [])  # weight 0
        diamond = jewel_mods.rolls(self.mods, self.bases["Diamond"].tags)
        self.assertEqual(diamond[("prefix", "#% increased Accuracy Rating")],
                         ["(5-10)% increased Accuracy Rating"])
        # v0.79.8: 1.0's bundled data and PoB 1.0 differ in letter case for some mods
        self.assertEqual(diamond[("prefix", "#% increased accuracy rating")],
                         ["(5-10)% increased Accuracy Rating"])
        self.assertEqual(diamond.get(("prefix", "#% Increased ACCURACY Rating")),
                         ["(5-10)% increased Accuracy Rating"])
        self.assertIsNone(diamond.get(("suffix", "#% increased accuracy rating")))

    @tests.needs_regex_data
    def test_candidates_keep_the_types_own_stats_and_ranges(self):
        from windhover.pob import jewel_mods
        stats = TradeStats.from_file(STATS)
        rolls = jewel_mods.rolls(self.mods, self.bases["Diamond"].tags)
        cands = upgrade.candidates("Jewels", frozenset(), stats, jewel_rolls=rolls,
                                   jewel_type="Diamond")
        by = {c.template: c for c in cands}
        accuracy = by["#% increased Accuracy Rating"]
        self.assertEqual(accuracy.text, "8% increased Accuracy Rating")   # (5-10), not (1-2)
        self.assertNotIn("#% increased Armour" + "x", by)
        uncertain = [c for c in cands if c.problem.startswith("uncertain")]
        self.assertTrue(uncertain)       # the bundled stats this small PoB list lacks
        self.assertIn("Diamond", uncertain[0].problem)
        self.assertFalse(any(c.template == "#% increased Weapon Swap Speed" for c in cands))
        ruby = upgrade.candidates("Jewels", frozenset(), stats,
                                  jewel_rolls=jewel_mods.rolls(self.mods,
                                                               self.bases["Ruby"].tags))
        self.assertNotIn("#% increased Accuracy Rating", {c.template for c in ruby})
        # without PoB's jewel data, nothing is offered: every stat is uncertain
        blind = upgrade.candidates("Jewels", frozenset(), stats)
        self.assertTrue(blind and all(c.problem.startswith("uncertain") for c in blind))

    def test_only_normal_jewels_are_offered(self):
        ok = self.gear("Jewel 1", "Blood Spark", "Ruby")
        self.assertTrue(upgrade.offered_gear(ok, self.bases))
        self.assertFalse(upgrade.offered_gear(self.gear("Jewel 2", "Shine", "Time-Lost Ruby"),
                                              self.bases))
        self.assertFalse(upgrade.offered_gear(self.gear("Jewel 3", "Heroic Tragedy",
                                                        "Timeless Jewel"), self.bases))
        self.assertFalse(upgrade.offered_gear(self.gear("Jewel 4"), self.bases))   # empty
        magic = self.gear("Jewel 5", "Armoured Ruby of Potency", "")
        self.assertTrue(upgrade.offered_gear(magic, self.bases))  # base inside its name
        target = upgrade.slot_target(magic, self.bases, {"Jewels": "jewel"}, 90)
        self.assertEqual((target.item_cls, target.category, target.base_type, target.problem),
                         ("Jewels", "jewel", "Ruby", ""))
        self.assertIn("strjewel", target.jewel_tags)
        self.assertTrue(upgrade.offered_gear(self.gear("Gloves"), self.bases))

    def test_a_jewel_search_keeps_to_its_type(self):
        q = uq.build_upgrade_query(uq.UpgradeSearch("jewel", base_type="Ruby"))
        self.assertEqual(q.to_json()["query"]["type"], "Ruby")
        self.assertNotIn("type", uq.build_upgrade_query(uq.UpgradeSearch(
            "armour.gloves")).to_json()["query"])


class SettingsTests(unittest.TestCase):
    def test_the_new_keys_back_up_the_old_files_once(self):
        from windhover.config.settings import Settings, full_copy_path
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        path = tmp / "settings.json"
        path.write_text(json.dumps({"league": "Standard"}), encoding="utf-8")
        s = Settings.load(path)
        s.upgrade_goals = {"b.xml": Goal("ehp").to_dict()}
        s.save(path)
        # only this format's copies (v0.56.0: catch-up's format of v0.50.0 makes its own
        # copy of an old file too, "settings-before-v0.50-…")
        def ours():
            return sorted(p.name for p in (tmp / "backups").iterdir()
                          if p.name.startswith("settings.before-v0.47.0-"))
        backups = ours()
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads((tmp / "backups" / backups[0]).read_text(
            encoding="utf-8")), {"league": "Standard"})
        s.save(path)                                    # the new format: no second copy
        self.assertEqual(ours(), backups)
        again = Settings.load(path)
        self.assertEqual(again.upgrade_goals["b.xml"]["mode"], "ehp")
        self.assertTrue(full_copy_path(path).is_file())
        path.write_text(json.dumps({"upgrade_goals": [1], "pob_stars": "x"}), encoding="utf-8")
        bad = Settings.load(path)
        self.assertEqual((bad.upgrade_goals, bad.pob_stars), ({}, {}))


class MixTests(unittest.TestCase):
    """Best mix (v0.51.0, the maintainer's prompt of 2026-12-09, Part 1): weights from the measured
    gains, the weighted query (Path of Building's format), the least sum, the musts outside
    the group, the filter limit, the ?q= address and the site's weighted sum."""

    @staticmethod
    def result(key, score, typical, counted=True, minimum=None):
        cand = upgrade.Candidate(key, "prefix", key, (typical,), minimum, None, f"explicit.{key}",
                                 typical_value=typical)
        return upgrade.StatResult(cand, Measure({}, {}), counted=counted, score=score)

    def test_weights_are_the_gain_per_point_scaled_by_one_power_of_ten(self):
        results = [self.result("life", 3.0, 120),       # 0.025 per point
                   self.result("crit", 4.0, 30),        # 0.1333 per point: the largest
                   self.result("rarity", 0.0, 20),      # no gain
                   self.result("odd", 2.0, 10, counted=False),
                   self.result("there", 1.0, None)]
        w = upgrade.mix_weights(results)
        self.assertEqual(w.scale, 100.0)                # 0.1333 × 100 = 13: between 10 and 100
        self.assertEqual(w.weights, {"prefix|life": 2.5, "prefix|crit": 13.0})
        self.assertTrue(10 <= max(w.weights.values()) < 100)
        self.assertEqual(set(w.why), {"prefix|rarity", "prefix|odd", "prefix|there"})
        self.assertIn("no gain", w.why["prefix|rarity"])
        self.assertIn("doesn't calculate", w.why["prefix|odd"])
        self.assertIn("no points", w.why["prefix|there"])
        # a weighted sum read back as the goal's gain (a straight sum)
        self.assertAlmostEqual(w.gain_of(13.0 * 30 + 2.5 * 120), 6.9)
        self.assertEqual(upgrade.mix_weights([]).weights, {})
        # a tiny gain per point still gets readable weights
        tiny = upgrade.mix_weights([self.result("a", 0.05, 500), self.result("b", 0.02, 400)])
        self.assertEqual(tiny.scale, 1e5)
        self.assertEqual(tiny.weights, {"prefix|a": 10.0, "prefix|b": 5.0})

    def test_readable_numbers(self):
        self.assertEqual(upgrade.readable(0.012345), 0.012)
        self.assertEqual(upgrade.readable(3.456), 3.5)
        self.assertEqual(upgrade.readable(47.6), 48.0)
        self.assertEqual(upgrade.readable(0), 0.0)
        self.assertEqual(upgrade.readable_down(3.456), 3.4)
        self.assertEqual(upgrade.readable_down(0.0987), 0.098)
        self.assertEqual(upgrade.readable_down(123.9), 123.0)

    def test_the_least_sum_is_one_weighted_stat_at_its_minimum(self):
        self.assertEqual(upgrade.default_min_total([(13.0, 20), (2.5, 80), (5.0, None)]), 260)
        self.assertEqual(upgrade.default_min_total([(0.5, 7)]), 3.5)
        self.assertEqual(upgrade.default_min_total([(5.0, None)]), 0.0)
        self.assertEqual(upgrade.default_min_total([]), 0.0)

    def search(self, **kw):
        base = dict(category="armour.gloves", always=[uq.Wanted("explicit.must", 30.0)],
                    defences=frozenset({"EnergyShield"}), character_level=90,
                    filters=uq.UpgradeFilters(max_price=5.0), mode="mix",
                    weighted=[uq.Wanted("explicit.crit", weight=13.0),
                              uq.Wanted("explicit.life", weight=2.5)], min_total=260.0)
        base.update(kw)
        return uq.UpgradeSearch(**base)

    def test_the_weighted_query_is_path_of_buildings_format(self):
        from windhover.pricing.trade import TradeConfig
        query = uq.build_upgrade_query(self.search())
        query.validate(TradeConfig.from_file())
        body = query.to_json()
        q = body["query"]
        self.assertEqual(q["stats"][0], {
            "type": "weight", "value": {"min": 260},
            "filters": [{"id": "explicit.crit", "disabled": False, "value": {"weight": 13}},
                        {"id": "explicit.life", "disabled": False, "value": {"weight": 2.5}}]})
        # the must-have stat stays required, outside the weighted group
        self.assertEqual(q["stats"][1], {"type": "and", "filters": [
            {"id": "explicit.must", "disabled": False, "value": {"min": 30.0}}]})
        self.assertEqual(body["sort"], {"statgroup.0": "desc"})
        self.assertEqual(body["engine"], "new")
        self.assertNotIn("count", json.dumps(q["stats"]))
        # the filters are the normal search's
        self.assertEqual(q["filters"]["type_filters"]["filters"]["category"],
                         {"option": "armour.gloves"})
        self.assertEqual(q["filters"]["equipment_filters"]["filters"]["es"], {"min": 1})
        self.assertEqual(q["filters"]["req_filters"]["filters"]["lvl"], {"max": 90})
        # the normal search is unchanged: no engine, sorted by price, a count group
        normal = uq.build_upgrade_query(self.search(mode="normal", weighted=[],
                                                    ticked=[uq.Wanted("explicit.crit", 20.0)],
                                                    count=1)).to_json()
        self.assertNotIn("engine", normal)
        self.assertEqual(normal["sort"], {"price": "asc"})
        self.assertEqual([g["type"] for g in normal["query"]["stats"]], ["and", "count"])
        text = uq.readable(query)
        self.assertIn("weighted sum ≥ 260 of: explicit.crit × 13; explicit.life × 2.5", text)
        self.assertIn("all of: explicit.must ≥ 30", text)
        self.assertIn("sort: statgroup.0 desc", text)

    def test_a_changed_weight_and_the_least_sum_reach_the_query(self):
        q = uq.build_upgrade_query(self.search(
            weighted=[uq.Wanted("explicit.crit", weight=40.0),
                      uq.Wanted("explicit.life", weight=0.25)],
            min_total=None)).to_json()["query"]
        weights = {f["id"]: f["value"]["weight"] for f in q["stats"][0]["filters"]}
        self.assertEqual(weights, {"explicit.crit": 40, "explicit.life": 0.25})
        self.assertEqual(q["stats"][0]["value"], {"min": 0})     # no least sum: only sorted
        q = uq.build_upgrade_query(self.search(min_total=12.5)).to_json()["query"]
        self.assertEqual(q["stats"][0]["value"], {"min": 12.5})
        # a weight of 0 is left out of the group
        q = uq.build_upgrade_query(self.search(
            weighted=[uq.Wanted("explicit.crit", weight=13.0),
                      uq.Wanted("explicit.life", weight=0.0)])).to_json()["query"]
        self.assertEqual([f["id"] for f in q["stats"][0]["filters"]], ["explicit.crit"])

    def test_malformed_weighted_queries_are_never_sent(self):
        from windhover.pricing.trade import StatFilter, StatGroup, TradeConfig, TradeQuery
        config = TradeConfig.from_file()
        empty = uq.build_upgrade_query(self.search(weighted=[]))
        with self.assertRaises(ValueError):
            empty.validate(config)
        q = TradeQuery(stats=[StatGroup("weight", [StatFilter("explicit.a")], min=1)])
        with self.assertRaises(ValueError):                    # a stat without a weight
            q.validate(config)
        q = TradeQuery(stats=[StatGroup("weight", [StatFilter("explicit.a", weight=2)],
                                        min=-1)])
        with self.assertRaises(ValueError):                    # a negative least sum
            q.validate(config)
        q = TradeQuery(stats=[StatGroup("and", [StatFilter("explicit.a", min=1)])],
                       sort={"statgroup.0": "desc"})
        with self.assertRaises(ValueError):                    # sorted by a group that isn't one
            q.validate(config)

    def test_the_filter_limit_counts_every_filter(self):
        s = self.search()
        # category, the must, es, level, price
        self.assertEqual(uq.other_filters(s), 5)
        self.assertEqual(uq.mix_room(s, 35), 30)
        s.filters.rarity, s.filters.corrupted = "rare", "no"
        self.assertEqual(uq.other_filters(s), 7)
        self.assertEqual(uq.mix_room(s, 5), 1)

    def test_the_normal_search_sorts_by_a_searched_stat(self):
        from windhover.pricing.trade import TradeConfig, TradeQuery
        s = self.search(mode="normal", weighted=[], ticked=[uq.Wanted("explicit.crit", 10)],
                        count=1, sort_stat="explicit.crit")
        q = uq.build_upgrade_query(s)
        self.assertEqual(q.to_json()["sort"], {"stat.explicit.crit": "desc"})
        q.validate(TradeConfig.from_file())
        s.sort_stat = "explicit.elsewhere"            # not searched: never sorted by it
        self.assertEqual(uq.build_upgrade_query(s).to_json()["sort"], {"price": "asc"})
        bad = TradeQuery(sort={"stat.explicit.x": "desc"})
        bad.category("armour.gloves")
        with self.assertRaises(ValueError):
            bad.validate(TradeConfig.from_file())
        # Best mix keeps its weighted sum's order
        mix = uq.build_upgrade_query(self.search(sort_stat="explicit.crit"))
        self.assertEqual(mix.to_json()["sort"], {"statgroup.0": "desc"})

    def test_filter_count_counts_what_the_query_sends(self):
        # v0.62.5: every stat filter of every group and every filter of every filter group
        s = self.search()
        q = uq.build_upgrade_query(s)
        stats = sum(len(g["filters"]) for g in q.to_json()["query"]["stats"])
        others = sum(len(g["filters"]) for g in q.to_json()["query"]["filters"].values())
        self.assertEqual(uq.filter_count(q), stats + others)
        from windhover.pricing.trade import body_filters
        self.assertEqual(body_filters(q.to_json()), uq.filter_count(q))
        self.assertIsNone(body_filters({"nothing": 1}))
        # the weighted search is counted with the room it was given
        self.assertEqual(uq.filter_count(q), len(s.weighted) + uq.other_filters(s))

    def test_filter_summary_names_what_is_counted(self):
        # v0.71.3: "5 filters" for 2 weighted stats was category, level and price besides
        q = uq.build_upgrade_query(self.search(always=[], defences=frozenset()))
        text = uq.filter_summary(q)
        self.assertTrue(text.startswith(f"{uq.filter_count(q)} filters: 2 weighted stats"),
                        text)
        for word in ("category", "level requirement", "max price"):
            self.assertIn(word, text)
        self.assertEqual(len(uq.filter_parts(q)) - 1 + 2, uq.filter_count(q))

    def test_query_to_send_is_build_then_the_price_as_equivalent(self):
        s = self.search()
        sent, _note = uq.query_to_send(s, None)
        built, _ = uq.price_as_equivalent(uq.build_upgrade_query(s), None)
        self.assertEqual(sent.to_json(), built.to_json())
        self.assertTrue(uq.needs_rates(s) == (s.filters.currency != "exalted"))

    def test_the_address_holds_exactly_the_query(self):
        from urllib.parse import parse_qs, urlsplit
        from windhover.pricing.trade import TradeConfig
        config = TradeConfig.from_file()
        query = uq.build_upgrade_query(self.search())
        for league in ("Standard", "Rise of the Abyssal", "Odd/League?#&"):
            url = uq.search_url(config, league, query)
            parts = urlsplit(url)
            self.assertEqual((parts.scheme, parts.netloc), ("https", "www.pathofexile.com"))
            self.assertTrue(parts.path.startswith("/trade2/search/poe2/"))
            self.assertEqual(parts.path.count("/"), 4, url)
            self.assertEqual(json.loads(parse_qs(parts.query)["q"][0]), query.to_json())
        with self.assertRaises(ValueError):
            uq.search_url(config, "", query)
        from dataclasses import replace
        with self.assertRaises(ValueError):
            uq.search_url(replace(config, host="https://example.com"), "Standard", query)

    def test_the_sites_weighted_sum_is_read_from_the_listing(self):
        from windhover.pricing.trade import parse_listing
        base = {"id": "a", "listing": {"price": {"amount": 1, "currency": "divine"}},
                "item": {"name": "", "typeLine": "Gloves"}}
        for mods, want in ((["Sum: 312.5"], 312.5), ([{"description": "Sum: 1,204"}], 1204.0),
                           (["+20 to maximum Life"], None), (None, None), ([], None)):
            entry = json.loads(json.dumps(base))
            if mods is not None:
                entry["item"]["pseudoMods"] = mods
            self.assertEqual(parse_listing(entry).weight_sum, want, mods)
        self.assertNotIn("pseudoMods", parse_listing(entry).item)   # not kept in the item


class OwnSumTests(unittest.TestCase):
    """A listing's weighted sum read as a gain (v1.0.0.25, the maintainer's report of 2026-12-14:
    "Least weighted sum 343 ≈ +34.3 % for your goal" while every listing found gained 1 to
    9 %). Path of Building's numbers for The Ordained on a copy of the maintainer's Twister build
    (2026-12-14, goal DPS, 1,934,148 DPS as worn): Keep "227% increased Physical Damage"
    −30.35 %, "Adds 1 to 249 Lightning Damage" −22.81 %, "+7.14% to Critical Hit Chance"
    −48.59 % (at its cap: a floor, no weight), the rune's "40% increased Physical Damage"
    −5.35 %; Add "145% increased Physical Damage" +19.42 %, "21% increased Attack Speed"
    +20.71 %. Weights at the scale 10: 1.3 per % physical, 1.8 per point of lightning
    (the average of 1 and 249), 9.9 per % attack speed."""

    @staticmethod
    def kept(text, stat, value, score, kind="explicit"):
        cand = upgrade.Candidate(text, "keep0", text, (), None, None,
                                 stat if kind != "rune" else "", typical_value=value)
        if kind == "rune":
            cand.problem = "a rune"
        res = upgrade.StatResult(cand, Measure({}, {}), score=score)
        res.kind = kind
        return res

    def test_the_units_of_keep_and_add_agree_per_point(self):
        # the same stat taken away (Keep) and put on top (Add): one unit, % of the build now
        self.assertAlmostEqual(30.35 / 227, 19.42 / 145, places=3)       # 0.134 per %
        self.assertAlmostEqual(22.81 / 125, 12.50 / 68.5, places=3)      # 0.182 per point

    def test_a_listing_is_read_against_your_items_own_sum(self):
        phys, light, speed = "explicit.phys", "explicit.light", "explicit.speed"
        kept = [self.kept("+7.14% to Critical Hit Chance", "explicit.crit", 7.14, 48.59),
                self.kept("227% increased Physical Damage", phys, 227.0, 30.35),
                self.kept("Adds 1 to 249 Lightning Damage", light, 125.0, 22.81),
                self.kept("40% increased Physical Damage", phys, 40.0, 5.35, kind="rune")]
        weights = {phys: 1.3, light: 1.8, speed: 9.9}       # crit: a floor, not weighted
        own = upgrade.own_sum(kept, weights)
        self.assertAlmostEqual(own, 227 * 1.3 + 125 * 1.8)  # 520.1: the rune isn't counted
        w = upgrade.MixWeights(10.0, {}, {})
        # spear J (made up, PoB +24.5 %): 170 % phys, 30–50 phys, crit 7.3, +30 % crit
        # damage, 18 % attack speed: its sum on the site 958
        self.assertAlmostEqual(w.gain_of(958.0), 95.8)               # read until v1.0.0.24
        self.assertAlmostEqual(w.gain_of(958.0, own), 43.79, places=2)
        # the least sum of the maintainer's picture: an item at it is worse than the worn one
        self.assertLess(w.gain_of(343.0, own), 0)
        self.assertEqual(upgrade.own_sum([], weights), 0.0)          # an empty slot
        self.assertEqual(upgrade.own_sum(kept, {}), 0.0)             # nothing weighted


class TwinTests(unittest.TestCase):
    """One trade stat, one row (v1.0.0.26): a suggested stat of the same trade stat as one of
    the worn item's searchable lines gives way to that line."""

    @staticmethod
    def res(key, stat, kind="add", problem=""):
        cand = upgrade.Candidate(key, "keep0" if kind != "add" else "suffix", key, (), None,
                                 None, stat, problem=problem)
        out = upgrade.StatResult(cand, Measure({}, {}))
        out.kind = kind
        return out

    def test_the_worn_items_line_wins(self):
        kept = [self.res("+28% to Critical Damage Bonus", "explicit.cdb", "explicit"),
                self.res("40% increased Physical Damage", "", "rune"),
                self.res("Odd line", "explicit.odd", "explicit", problem="can't be searched")]
        ranked = [self.res("+21% to Critical Damage Bonus", "explicit.cdb"),
                  self.res("21% increased Attack Speed", "explicit.speed"),
                  self.res("Another odd one", "explicit.odd")]
        self.assertEqual(upgrade.twins(kept, ranked),
                         {"suffix|+21% to Critical Damage Bonus":
                          "keep0|+28% to Critical Damage Bonus"})
        self.assertEqual(upgrade.twins([], ranked), {})


class MixSummaryTests(unittest.TestCase):
    """The Mixes table (v0.52.0, Part 2; v1.0.0.14): each kept search's row is ONE listing,
    its best by the result sort's value rule, with that listing's own gain, price and gain
    per divine; one price floor for all the searches of a slot; the largest gain and the
    cheapest real upgrade for the tooltip; the listings checked, the best mix by value, and
    short names."""

    @staticmethod
    def listing(gain, price, broken=(), measured=True):
        r = upgrade.ListingResult(object(), measure(
            {"TotalEHP": 50_000.0}, 1000.0 * (1 + gain / 100)) if measured else None,
            price=price)
        upgrade.judge(r, Goal("dps"))
        r.broken = list(broken)
        return r

    def test_a_row_is_one_listing_with_its_own_three_numbers(self):
        # the README picture's case: +11.5 % at 45 ex and +5.5 % at 12 ex (100 ex a divine)
        rows = [self.listing(11.5, 0.45), self.listing(5.5, 0.12), self.listing(0.5, 0.0001),
                self.listing(20.0, 9.0, broken=["Life 1,900, below 2,000"]),
                self.listing(3.0, None), self.listing(0.0, None, measured=False)]
        s = upgrade.mix_summary(rows)
        # value = gain / max(price, a tenth of the median of priced upgrades): 25.6 and 45.8
        self.assertIs(s.best, rows[1])
        self.assertAlmostEqual(s.gain, 5.5)                # all three from that one listing,
        self.assertAlmostEqual(s.price, 0.12)              # never +11.5 beside 12 ex
        self.assertAlmostEqual(s.value, 5.5 / 0.12)
        self.assertAlmostEqual(s.rank, 5.5 / 0.12)
        self.assertIs(s.top_gain, rows[0])                 # the broken one doesn't count
        self.assertIs(s.cheapest, rows[1])                 # 0.5 % at 0.0001 div isn't real
        self.assertEqual((s.checked, s.shown), (5, 6))
        self.assertIsNone(rows[4].value)                   # no price: no value

    def test_without_prices_the_row_is_the_listing_with_the_largest_gain(self):
        rows = [self.listing(3.0, None), self.listing(8.0, None)]
        s = upgrade.mix_summary(rows)
        self.assertIs(s.best, rows[1])
        self.assertAlmostEqual(s.gain, 8.0)
        self.assertEqual((s.price, s.value, s.rank, s.cheapest), (None, None, None, None))
        empty = upgrade.mix_summary([])
        self.assertEqual((empty.best, empty.gain, empty.value, empty.checked),
                         (None, None, None, 0))

    def test_the_floor_picks_the_listing_and_never_changes_its_number(self):
        rows = [self.listing(10.0, 10.0), self.listing(12.0, 10.0), self.listing(1.5, 0.01)]
        s = upgrade.mix_summary(rows)
        # floor: a tenth of the median of 10, 10, 0.01 = 1.0, so ranked as 1.5 % / 1 div
        self.assertAlmostEqual(rows[2].value, 1.5)
        self.assertIs(s.best, rows[2])
        self.assertAlmostEqual(s.rank, 1.5)
        self.assertAlmostEqual(s.value, 150.0)             # shown from its real price
        held = [self.listing(10.0, 10.0), self.listing(12.0, 10.0), self.listing(1.1, 0.01)]
        self.assertIs(upgrade.mix_summary(held).best, held[1])   # 1.2 beats 1.1 / floor

    def test_one_floor_for_all_the_searches_of_a_slot(self):
        a = [self.listing(20.0, 1.0), self.listing(12.0, 0.2)]
        b = [self.listing(1.1, 0.001)]
        # each by its own floor: b's 1.1 % at 0.001 div would be 1,100 %/div and win
        self.assertEqual(upgrade.best_mix([upgrade.mix_summary(a), upgrade.mix_summary(b)]), 1)
        floor = upgrade.value_floor([a, b])
        self.assertAlmostEqual(floor, 0.02)                # a tenth of the median of all three
        sa, sb = (upgrade.mix_summary(x, floor=floor) for x in (a, b))
        self.assertAlmostEqual(sa.rank, 60.0)
        self.assertAlmostEqual(sb.rank, 55.0)              # 1.1 / 0.02: like with like
        self.assertAlmostEqual(sb.value, 1100.0)           # its own number stays its own
        self.assertEqual(upgrade.best_mix([sa, sb]), 0)    # the ★: the best of the best
        self.assertAlmostEqual(a[1].value, 60.0)           # the results rank with it too
        # a listing found by two searches counts once
        again = upgrade.ListingResult(a[0].listing, a[0].measure, price=1.0)
        upgrade.judge(again, Goal("dps"))
        self.assertAlmostEqual(upgrade.value_floor([a, b, [again]]), floor)
        self.assertIsNone(upgrade.value_floor([[self.listing(5.0, None)], []]))
        self.assertIn("prices under 2 ex count as 2 ex", upgrade.value_tip(floor="2 ex"))

    def test_the_best_mix_by_value(self):
        a = upgrade.MixSummary(rank=1.2)
        b = upgrade.MixSummary(rank=3.4)
        c = upgrade.MixSummary(rank=None)
        self.assertEqual(upgrade.best_mix([a, b, c]), 1)
        self.assertIsNone(upgrade.best_mix([c, upgrade.MixSummary()]))

    def test_a_search_is_known_by_what_it_asked(self):
        """v1.0.0.15: the key of a kept search is the league, the mode and the panel's query
        with the max price as typed; numbers in one form."""
        from windhover.pricing import upgrade_query as uq

        def search(minimum=20, price=5.0, mode="normal"):
            wanted = uq.Wanted("explicit.stat_3299347043", minimum, "+# to maximum Life")
            return uq.UpgradeSearch("armour.gloves", ticked=[wanted], count=1, mode=mode,
                                    filters=uq.UpgradeFilters(max_price=price,
                                                              currency="divine"))
        key = uq.intent_key(search(), "League")
        self.assertEqual(key, uq.intent_key(search(20.0, 5), "League"))   # 20 is 20.0
        self.assertNotEqual(key, uq.intent_key(search(21), "League"))
        self.assertNotEqual(key, uq.intent_key(search(price=6.0), "League"))
        self.assertNotEqual(key, uq.intent_key(search(), "Another league"))
        self.assertIn('"max":"5"', key)                    # the price as typed, in divines
        # what is SENT changes with the rates; what was asked doesn't
        from windhover.pricing.prices import PriceTable

        def sent(exalted):
            table = PriceTable("ggg_exchange", "League", "currency", "Divine Orb",
                               {"Exalted Orb": exalted}, {}, 0.0)
            return uq.query_to_send(search(), table)[0].key()
        self.assertNotEqual(sent(400.0), sent(450.0))

    def test_names(self):
        self.assertEqual(upgrade.mix_name(["30% increased Critical Hit Chance",
                                           "+80 to maximum Energy Shield"], "max 5 div"),
                         "Crit + ES, max 5 div")
        self.assertEqual(upgrade.mix_name(["+33% to Fire Resistance", "+92 to maximum Life",
                                           "+26 to Strength", "+20% to Cold Resistance"],
                                          "any price"),
                         "Fire res + Life +2, any price")
        self.assertEqual(upgrade.mix_name([], ""), "No stats")
        self.assertEqual(upgrade.short_stat("#% increased Glory generation"),
                         "Glory generation")


if __name__ == "__main__":
    unittest.main()


try:
    from tests.test_pob import HAVE_POB, REAL_BUILD, REAL_POB
except Exception:   # pragma: no cover
    HAVE_POB = False


@unittest.skipUnless(HAVE_POB, "Path of Building (PoE2) and a saved build aren't installed")
class RealPobTests(unittest.TestCase):
    """Every gear slot of the user's build, measured by the real PoB (read only), ranked for
    each kind of goal; the fair comparison's runes and quality on a normal, a corrupted and
    a socketless item."""

    @classmethod
    def setUpClass(cls):
        from windhover.pob.base_data import load_bases
        from windhover.pob.builds import read_details
        from windhover.pob.engine import PobComparer
        from windhover.pricing.stat_match import MatchingRules
        cls.engine = PobComparer(REAL_POB, REAL_BUILD, working_folder=None)
        cls.details = read_details(REAL_BUILD)
        cls.bases = load_bases(REAL_POB)
        cls.categories = MatchingRules.from_file().categories
        cls.stats = TradeStats.from_file(STATS)

    @classmethod
    def tearDownClass(cls):
        cls.engine.close()

    @tests.needs_regex_data
    def test_every_gear_slot_and_goal(self):
        goals_ = [Goal("dps"), Goal("ehp"), Goal("both"),
                  Goal("custom", [Part("LowestMaximumHit", "high"), Part("Cooldown", "low")])]
        from windhover.pob import jewel_mods
        mods = jewel_mods.load_mods(REAL_POB)
        measured = 0
        for gear in self.details.gear:
            if not upgrade.offered_gear(gear, self.bases):
                continue
            target = upgrade.slot_target(gear, self.bases, self.categories,
                                         int(self.details.info.level or 1))
            if target.problem:
                self.assertTrue(gear.empty or target.item_cls == "", (gear.slot,
                                                                         target.problem))
                continue
            rolls = jewel_mods.rolls(mods, target.jewel_tags) if target.jewel_tags else None
            offered = [c for c in upgrade.candidates(target.item_cls, target.defences,
                                                     self.stats, jewel_rolls=rolls,
                                                     jewel_type=target.base_type)
                       if not c.problem]
            probe = self.engine.probe(gear.slot, [c.text for c in offered],
                                      target.weapon_set, target.base_text)
            self.assertTrue(probe.get("known"), (gear.slot, probe.get("error")))
            self.assertEqual(len(probe["lines"]), len(offered), gear.slot)
            results = upgrade.stat_results(offered, probe)
            for goal in goals_:
                ranked = upgrade.rank_stats(results, goal)
                self.assertEqual(len(ranked), len(offered))
                scores = [r.score for r in ranked]
                self.assertEqual(scores, sorted(scores, reverse=True))
            measured += 1
        self.assertGreater(measured, 3)

    def test_runes_and_quality(self):
        normal = ("Item Class: Gloves\nRarity: Rare\nGrim Grip\nSirenscale Gloves\n--------\n"
                  "Quality: +5% (augmented)\n--------\nSockets: S S\n--------\n"
                  "Item Level: 80\n--------\n+80 to maximum Life\n")
        plain = self.engine.compare_in(normal, "Gloves")["results"][0]
        filled = self.engine.compare_in(normal, "Gloves", extra={"fill": {
            "runes": True, "quality": 20}})["results"][0]
        self.assertIn("quality 5 % -> 20 %", filled["fair"]["assumed"])
        self.assertIsNone(plain.get("fair"))
        corrupted = self.engine.compare_in(normal + "--------\nCorrupted\n", "Gloves",
                                           extra={"fill": {"runes": True, "quality": 20}})
        self.assertIn("can't be modified", corrupted["results"][0]["fair"]["notes"][0])
        socketless = normal.replace("Sockets: S S\n--------\n", "")
        res = self.engine.compare_in(socketless, "Gloves",
                                     extra={"fill": {"runes": True}})["results"][0]
        self.assertFalse((res.get("fair") or {}).get("assumed"))   # no socket is added
        # v0.66.0 (point 5): a listing with one socket gets at most one of your runes
        one = normal.replace("Sockets: S S", "Sockets: S")
        res = self.engine.compare_in(one, "Gloves", extra={"fill": {"runes": True}})
        for line in (res["results"][0].get("fair") or {}).get("assumed") or []:
            if line.startswith("your runes in its empty sockets: "):
                put = line.split(": ", 1)[1].split(", ")
                self.assertLessEqual(len(put), 1, line)

    @tests.needs_regex_data
    def test_jewels_offer_their_types_stats_and_keep_measures_them(self):
        # v0.68.0 (point 7): each normal jewel of the user's build: the bundled stats all
        # known to PoB's jewel data, the ones offered within the type's own ranges, and the
        # current jewel's lines measured (Keep) in its tree socket
        from windhover.pob import jewel_mods
        mods = jewel_mods.load_mods(REAL_POB)
        self.assertGreater(len(mods), 100)
        jewels = [g for g in self.details.gear
                  if upgrade.is_jewel_slot(g.slot) and upgrade.offered_gear(g, self.bases)]
        if not jewels:
            self.skipTest("the build has no normal jewel")
        for gear in jewels:
            with self.subTest(slot=gear.slot, name=gear.name):
                target = upgrade.slot_target(gear, self.bases, self.categories, 90)
                self.assertEqual((target.item_cls, target.category, target.problem),
                                 ("Jewels", "jewel", ""))
                rolls = jewel_mods.rolls(mods, target.jewel_tags)
                cands = upgrade.candidates("Jewels", frozenset(), self.stats,
                                           jewel_rolls=rolls, jewel_type=target.base_type)
                # v0.79.8: only the stats PoB's jewel data really doesn't list (in any
                # letter case) are uncertain: 1.0's new jewel mods (Ambushing, Impale, Shades,
                # Sand Disks, ...) are in the bundled data of 1.0 but not yet in PoB 1.0's
                known = {(m.affix, m.template.lower()) for m in mods}
                self.assertFalse([c.template for c in cands
                                  if c.problem.startswith("uncertain")
                                  and (c.affix, c.template.lower()) in known])
                for c in cands:
                    if not c.problem.startswith("uncertain"):
                        self.assertTrue(rolls[(c.affix, c.template)], c.template)
        rare = next((g for g in jewels if g.rarity == "Rare"), None)
        if rare is None:
            return
        target = upgrade.slot_target(rare, self.bases, self.categories, 90)
        probe = self.engine.probe(target.slot, [], keep=True)
        self.assertTrue(probe.get("known"), probe.get("error"))
        self.assertTrue(probe.get("keep"))
        self.assertTrue(all("metrics" in k for k in probe["keep"]))

    @tests.needs_regex_data
    def test_armour_lines_are_left_to_the_items_totals(self):
        # v0.69.0: each armour slot of the user's build, Keep measured by the real PoB: its
        # defence and life lines are covered by the item's totals, and a total whose lines
        # lose real value is ticked at first; jewellery and quivers keep their lines
        from windhover.pob.goals import Goal
        seen = 0
        for gear in self.details.gear:
            if gear.empty or not upgrade.offered_gear(gear, self.bases):
                continue
            target = upgrade.slot_target(gear, self.bases, self.categories, 90)
            if target.problem or target.item_cls not in upgrade.rules().minimum_classes:
                continue
            with self.subTest(slot=gear.slot, name=gear.name):
                cands = upgrade.candidates(target.item_cls, target.defences, self.stats)
                probe = self.engine.probe(target.slot, [], target.weapon_set, keep=True)
                kept = upgrade.rank_keep(upgrade.keep_results(probe, cands), Goal("both"))
                covered = {r.candidate.key: c for r in kept
                           if (c := upgrade.covered_by(r.candidate.template, target.item_cls,
                                                       target.defences))}
                for r in kept:
                    if r.candidate.key in covered:
                        self.assertLessEqual(set(covered[r.candidate.key]),
                                             set(target.defences) | {"Life"})
                totals = upgrade.default_totals(kept, covered)
                big = sum(r.score for r in kept if "EnergyShield" in covered.get(
                    r.candidate.key, ()) and r.counted)
                self.assertEqual("EnergyShield" in totals,
                                 big >= upgrade.rules().keep_must_loss)
                seen += 1
        if not seen:
            self.skipTest("the build wears no armour")


    @tests.needs_regex_data
    def test_an_armour_pieces_defensive_lines_never_count_above_the_plain_copy(self):
        """v1.0.0.18: each armour slot of the real build, every suggested line measured by
        the real PoB: for the goal EHP no line counts for more than on the plain copy of
        the base (nor more than on the item as worn); for the goal DPS every line keeps
        the worn measurement; jewellery is never bounded."""
        from windhover.pob.goals import Goal, gain
        seen = 0
        for gear in self.details.gear:
            if gear.empty or not upgrade.offered_gear(gear, self.bases):
                continue
            target = upgrade.slot_target(gear, self.bases, self.categories, 90)
            if target.problem or upgrade.weapon_totals(target.item_cls) \
                    or target.item_cls == "Jewels":
                continue
            armour = upgrade.plain_bound(target.item_cls, target.defences)
            with self.subTest(slot=gear.slot, name=gear.name):
                cands = [c for c in upgrade.candidates(target.item_cls, target.defences,
                                                       self.stats) if not c.problem]
                probe = self.engine.probe(target.slot, [c.text for c in cands],
                                          target.weapon_set, keep=True)
                results = upgrade.stat_results(cands, probe, target.item_cls,
                                               target.defences)
                for goal in (Goal("ehp"), Goal("dps")):
                    for res in upgrade.rank_stats(results, goal):
                        if not res.on_worn:
                            continue
                        self.assertEqual(res.plain_bound, armour, res.candidate.text)
                        worn = gain(goal, res.measure)
                        if not armour or goal.mode == "dps" or worn <= 0:
                            self.assertAlmostEqual(res.gain, worn, places=9,
                                                   msg=res.candidate.text)
                            self.assertFalse(res.limited)
                        else:
                            plain = max(0.0, gain(goal, res.bare))
                            self.assertAlmostEqual(res.gain, min(worn, plain), places=9,
                                                   msg=res.candidate.text)
                seen += 1
        if not seen:
            self.skipTest("the build wears no armour or jewellery")


@unittest.skipUnless(HAVE_POB, "Path of Building (PoE2) and a saved build aren't installed")
class RealWeaponNumbersTests(RealPobTests):
    """v0.72.0: the bridge reports an attack weapon's own numbers (the totals' pre-fill) from
    the real PoB, for each attack weapon the user's build holds."""

    def test_every_attack_weapon_has_its_numbers(self):
        seen = 0
        for gear in self.details.gear:
            if gear.empty or not gear.slot.startswith("Weapon"):
                continue
            target = upgrade.slot_target(gear, self.bases, self.categories, 90)
            if target.problem or not upgrade.weapon_totals(target.item_cls):
                continue
            with self.subTest(slot=gear.slot, name=gear.name):
                probe = self.engine.probe(target.slot, [], target.weapon_set)
                numbers = probe.get("currentItem") or {}
                self.assertGreater(numbers.get("attackRate", 0), 0)
                self.assertGreater(numbers.get("critChance", 0), 0)
                self.assertGreater(numbers.get("physicalDps", 0)
                                   + numbers.get("elementalDps", 0), 0)
                seen += 1
        if not seen:
            self.skipTest("the build holds no attack weapon")

    def test_add_gains_are_measured_on_the_weapon_as_worn(self):
        """v1.0.0.16: for every attack weapon of the real build, each suggested line's DPS
        gain is PoB's difference between the weapon as worn and the weapon with the line on
        top, in % of the build as worn (Keep's own base); the plain copy's measurement
        (v1.0.0.12: its difference divided by the DPS as worn) stays beside it; a cap found
        is a value of the worn line or below it; the worn weapon is the same afterwards."""
        seen = 0
        for gear in self.details.gear:
            if gear.empty or not gear.slot.startswith("Weapon"):
                continue
            target = upgrade.slot_target(gear, self.bases, self.categories, 90)
            if target.problem or not upgrade.weapon_totals(target.item_cls):
                continue
            with self.subTest(slot=gear.slot, name=gear.name):
                cands = [c for c in upgrade.candidates(target.item_cls, target.defences,
                                                       self.stats) if not c.problem][:6]
                probe = self.engine.probe(target.slot, [c.text for c in cands],
                                          target.weapon_set, keep=True)
                worn = float(probe["keepBase"]["dps"]["after"] or 0)
                bare = float(probe["plain"]["dps"]["after"] or 0)
                self.assertEqual(probe["worn"], probe["keepBase"])
                results = upgrade.stat_results(cands, probe, target.item_cls,
                                               target.defences)
                for res, answer in zip(results, probe["lines"]):
                    self.assertTrue(res.on_worn, res.candidate.text)
                    self.assertIs(res.measure.before, probe["worn"]["metrics"])
                    self.assertIs(res.bare.base, probe["keepBase"]["metrics"])
                    change = float(answer["dps"]["after"] or 0) - bare
                    on_top = float(answer["worn"]["dps"]["after"] or 0) - worn
                    if worn > 0:
                        self.assertAlmostEqual(res.measure.dps_pct(), on_top / worn * 100.0,
                                               places=6, msg=res.candidate.text)
                        self.assertAlmostEqual(res.bare.dps_pct(), change / worn * 100.0,
                                               places=6, msg=res.candidate.text)
                swaps = []

                def swap(index, texts, slot=target.slot, weapon_set=target.weapon_set):
                    swaps.append(texts)
                    return self.engine.swap_line(slot, index, texts, weapon_set)
                caps = upgrade.cap_search(probe, cands, swap, target.item_cls,
                                          target.defences)
                self.assertEqual(len(caps), len(probe["keep"]))
                self.assertLessEqual(len(swaps), 12 * len(caps))
                kept = upgrade.keep_results(dict(probe, caps=caps), cands)
                for res in kept:
                    if res.cap is not None:
                        self.assertGreater(res.cap.value, 0)
                        self.assertLessEqual(res.cap.value,
                                             res.candidate.typical_value + 1e-9)
                again = self.engine.probe(target.slot, [], target.weapon_set, keep=True)
                self.assertEqual(again["currentItem"], probe["currentItem"])
                self.assertEqual(again["keepBase"]["dps"], probe["keepBase"]["dps"])
                seen += 1
        if not seen:
            self.skipTest("the build holds no attack weapon")

    def test_the_floors_numbers_are_the_items_without_its_runes(self):
        """v1.0.0.11: for every weapon and armour piece of the real build, PoB's numbers on
        the copy without runes are never above the worn item's, equal without runes, and
        the worn item itself is unchanged afterwards (the same numbers twice)."""
        seen = lower = 0
        for gear in self.details.gear:
            if gear.empty or gear.slot.startswith("Jewel"):
                continue
            target = upgrade.slot_target(gear, self.bases, self.categories, 90)
            if target.problem:
                continue
            with self.subTest(slot=gear.slot, name=gear.name):
                probe = self.engine.probe(target.slot, [], target.weapon_set)
                worn, bare = probe.get("currentItem"), probe.get("currentItemBare")
                self.assertIsInstance(bare, dict)
                for key in upgrade.BARE_NUMBERS:
                    self.assertLessEqual(bare[key], worn[key] + 1e-6, key)
                if not worn.get("runes"):
                    for key in upgrade.BARE_NUMBERS:
                        self.assertAlmostEqual(bare[key], worn[key], places=6, msg=key)
                elif any(bare[key] < worn[key] - 1e-6 for key in upgrade.BARE_NUMBERS):
                    lower += 1
                numbers = upgrade.floor_numbers(probe)
                self.assertEqual(numbers["sockets"], worn["sockets"])
                self.assertEqual(numbers["withoutRunes"], bool(worn.get("runes")))
                again = self.engine.probe(target.slot, [], target.weapon_set)
                self.assertEqual(again.get("currentItem"), worn)      # the worn item intact
                seen += 1
        if not seen:
            self.skipTest("the build holds no weapon or armour")

    # the inherited tests run once, in RealPobTests
    test_every_gear_slot_and_goal = test_runes_and_quality = None
    test_jewels_offer_their_types_stats_and_keep_measures_them = None
    test_armour_lines_are_left_to_the_items_totals = None
    test_an_armour_pieces_defensive_lines_never_count_above_the_plain_copy = None
