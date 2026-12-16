"""A saved regex's builder picks worked out from the regex (v0.71.6,
regex_builder/reverse.py): only offered when our engine writes the saved regex again from
them; otherwise the reason, never a guess."""
import random
import unittest

import tests  # noqa: F401  (src on the path, the engine cache in a temporary folder)
from windhover.regex_builder import reverse
from windhover.regex_engine import relic, tablet, waystone


@tests.needs_regex_data
class RoundTripTests(unittest.TestCase):
    """Picks -> our engine's regex -> picks found -> the same regex again."""

    @classmethod
    def setUpClass(cls):
        cls.cats = {"waystone": waystone.load(), "tablet": tablet.load(),
                    "relic": relic.load()}

    def check(self, tab, engine, picks, kind):
        cat = self.cats[tab]
        text = engine.build(picks, cat)
        if not text:
            return None
        found = reverse.rebuild(text, kind, dict(self.cats))
        self.assertIsNotNone(found.state, (text, found.reason))
        self.assertEqual(found.tab, tab)
        self.assertTrue(reverse.same_terms(found.written, text), (found.written, text))
        return found

    def test_waystones(self):
        rng = random.Random(7)
        cat = self.cats["waystone"]
        ids = [m.id for m in cat.mods]
        props = [p.key for p in cat.properties]
        done = 0
        for _ in range(60):
            lo = rng.randint(1, 16)
            hi = rng.randint(lo, 16)
            rlo = rng.randint(0, 6)
            picks = waystone.Picks(
                tier_min=lo, tier_max=hi, revives_min=rlo, revives_max=rng.randint(rlo, 6),
                corrupted=rng.choice(["any", "yes", "no"]),
                minimums={k: rng.randint(10, 200) for k in rng.sample(props, rng.randint(0, 2))},
                wanted=rng.sample(ids, rng.randint(0, 2)), wanted_mode=rng.choice(["any", "all"]),
                unwanted=[])
            picks.unwanted = [i for i in rng.sample(ids, rng.randint(0, 2))
                              if i not in picks.wanted]
            done += self.check("waystone", waystone, picks, "Waystone") is not None
        self.assertGreater(done, 50)

    def test_tablets(self):
        rng = random.Random(11)
        cat = self.cats["tablet"]
        mods = list(cat.mods)
        done = 0
        for _ in range(40):
            wanted = rng.sample(mods, rng.randint(1, 2))
            values = {}
            for m in wanted:
                if tablet.has_value(m) and rng.random() < 0.5:
                    lo, hi = int(m.value_range[0]), int(m.value_range[1])
                    values[m.id] = rng.randint(lo, hi)
            picks = tablet.Picks(uses_min=rng.choice([0, 0, 5, 10]),
                                 wanted=[m.id for m in wanted],
                                 match=rng.choice(["any", "all"]), values=values)
            done += self.check("tablet", tablet, picks, "Tablet") is not None
        self.assertGreater(done, 30)

    def test_relics(self):
        rng = random.Random(3)
        mods = list(self.cats["relic"].mods)
        done = 0
        for _ in range(30):
            wanted = rng.sample(mods, rng.randint(1, 2))
            values = {m.id: int(m.value_range[0]) + 1 for m in wanted
                      if relic.has_value(m) and m.value_range[1] > m.value_range[0]
                      and rng.random() < 0.5}
            picks = relic.Picks(wanted=[m.id for m in wanted], match=rng.choice(["any", "both"]),
                                values=values)
            done += self.check("relic", relic, picks, "Relic") is not None
        self.assertGreater(done, 20)

    def test_the_kind_is_found_when_the_entry_has_none(self):
        cat = self.cats["waystone"]
        text = waystone.build(waystone.Picks(tier_min=15, tier_max=16, corrupted="yes",
                                             minimums={"monster_effectiveness": 86}), cat)
        found = reverse.rebuild(text, "", dict(self.cats))
        self.assertEqual(found.tab, "waystone")
        self.assertEqual(found.state["options"]["min.monster_effectiveness"], 86)
        self.assertEqual((found.state["options"]["tier_min"], found.state["options"]["tier_max"]),
                         (15, 16))


class NeverGuessedTests(unittest.TestCase):

    @tests.needs_regex_data
    def test_an_older_builders_regex_says_what_the_builder_would_write(self):
        # the user's "103 MR Waystones" (made by the builders before v0.58.0)
        old = '"er 1[56]\\)" "le: 0" ^corrupted$ "r rar.*(1(0[3-9]|[1-9].)|[2-9]..)%"'
        found = reverse.rebuild(old, "")
        self.assertIsNone(found.state)
        self.assertEqual(found.tab, "waystone")
        self.assertIn("Monster Rarity ≥ 103 %", found.reason)
        self.assertIn("tier 15–16", found.reason)
        self.assertIn(found.written, found.reason)
        self.assertFalse(reverse.same_terms(found.written, old))

    @tests.needs_regex_data
    def test_a_hand_written_regex_and_broken_ones_say_why(self):
        for text in ('"vendor this"', '"unclosed', "(", "zzzzqqq"):
            found = reverse.rebuild(text, "")
            self.assertIsNone(found.state, text)
            self.assertTrue(found.reason, text)
        self.assertIn("Item entries aren't worked out",
                      reverse.rebuild('"life"', "Item").reason)

    @tests.needs_regex_data
    def test_a_range_with_gaps_is_not_a_tier_range(self):
        found = reverse.rebuild('"ier (1|16)\\)"', "Waystone")
        self.assertIsNone(found.state)

    def test_same_terms_allows_only_the_spaces_between_terms(self):
        self.assertTrue(reverse.same_terms('"a b"   c', '"a b" c'))
        self.assertFalse(reverse.same_terms('"a  b" c', '"a b" c'))
        self.assertFalse(reverse.same_terms('c "a b"', '"a b" c'))


if __name__ == "__main__":
    unittest.main()
