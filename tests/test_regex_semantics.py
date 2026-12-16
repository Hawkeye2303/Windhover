"""The regex builders checked by meaning (docs/regex-engine-spec.md, tests/regex_semantics.py).

- HarnessTests: the harness itself against real item copies (tests/fixtures/items/advanced/):
  every fixed line and every mod line of a copied waystone, tablet and relic is one the
  harness can make, so the items it makes read like the game's.
- WindhoverEngineTests: the new engine (windhover.regex_engine), when present: every case
  passes, its single-mod searches find nothing outside their mod, the interface is complete,
  the lengths hold.
No Qt, no network.
"""
import re
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import regex_semantics as S

GENERATED = 25          # random cases per kind
N_RANDOM = 100          # random items per case


def _failures(engine, cases, allow=None):
    """[(case, reason or '', first failure)] for the cases that fail."""
    out = []
    for case in cases:
        result = S.run_case(engine, case, n_random=N_RANDOM)
        if result.skipped:
            out.append((case, "skipped: " + result.skipped, None))
            continue
        if result.failures:
            reason = allow(case) if allow else ""
            out.append((case, reason, next((f for f in result.failures if f), None)))
    return out


class HarnessTests(unittest.TestCase):
    """The items the harness makes read like real copies."""

    @classmethod
    def setUpClass(cls):
        cls.copies = {}
        for path in sorted((S.DATA_DIR.parent / "tests" / "fixtures" / "items" / "advanced")
                           .glob("*.txt")):
            text = path.read_text(encoding="utf-8").replace("\r", "")
            m = re.match(r"Item Class: (.+)", text)
            cls.copies.setdefault(m.group(1) if m else "", []).append((path.name, text))

    def mod_lines(self, text):
        """The lines under the modifier headers of an advanced copy."""
        lines, out, take = text.split("\n"), [], False
        for line in lines:
            if line.startswith("{"):
                take = "Prefix" in line or "Suffix" in line
                continue
            if line.startswith("--------"):
                take = False
                continue
            if take:
                out.append(line)
        return out

    def check_kind(self, item_class, kind):
        """Every mod line of a copy is a line of our data (at a roll of 1 maybe in the
        singular: "Expeditions contain 1 Vaal Relic in Map")."""
        mods = S.universe(kind)
        keys = {S.loose_key(k) for u in mods for w in u.wordings for k in w}
        copies = self.copies.get(item_class, [])
        self.assertTrue(copies, item_class)
        for name, text in copies:
            for line in self.mod_lines(text):
                self.assertIn(S.loose_key(line), keys, f"{name}: {line}")

    @tests.needs_regex_data
    def test_waystone_copies(self):
        self.check_kind("Waystones", "waystone")
        W = S.FACTS["waystone"]
        labels = {p["label"] for p in W["properties"]}
        for name, text in self.copies["Waystones"]:
            for line in text.split("\n"):
                m = re.match(r"([A-Za-z ]+): \+\d+%", line)
                if m:
                    self.assertIn(m.group(1), labels, name)
            self.assertRegex(text, r"Waystone \(Tier \d+\)")
            self.assertRegex(text, r"\nRevives Available: \d")

    @tests.needs_regex_data
    def test_tablet_copies(self):
        self.check_kind("Tablet", "tablet")
        implicits = {t["implicit"] for t in S.FACTS["tablet"]["types"]}
        bases = {t["base"] for t in S.FACTS["tablet"]["types"]}
        for name, text in self.copies["Tablet"]:
            lines = text.split("\n")
            self.assertTrue(implicits & set(lines), name)
            self.assertTrue(any(b in line for b in bases for line in lines[2:4]), name)
            self.assertTrue(re.search(r"^(10 uses|1 use) remaining$", text, re.M), name)

    @tests.needs_regex_data
    def test_relic_copies(self):
        self.check_kind("Relics", "relic")
        for name, text in self.copies["Relics"]:
            self.assertTrue(any(b in text.split("\n")[2] for b in S.FACTS["relic"]["bases"]), name)

    @tests.needs_regex_data
    def test_rendering_reads_back(self):
        """A rolled line keeps its key, and its value number reads back."""
        for u in S.universe("tablet") + S.universe("relic"):
            inst = u.instance(__import__("random").Random(1), end="hi")
            keys = {S.line_key(line) for line in inst.advanced}
            self.assertTrue(u.has(keys), u.key)
            self.assertTrue(u.has({S.line_key(line) for line in inst.plain}), u.key)
            if u.value_range:
                lo, hi = u.value_range
                one = u.instance(__import__("random").Random(1), value=hi)
                self.assertEqual(u.value(one.advanced, {S.line_key(x) for x in one.advanced}),
                                 hi, u.key)

    @tests.needs_regex_data
    def test_reversed_range_reads_as_low_to_high(self):
        u = next(u for u in S.universe("waystone") if "(35-20)% reduced" in u.templates[0][0])
        self.assertEqual(u.value_range, (20, 35))

    def test_line_key(self):
        self.assertEqual(S.line_key("Adds 16(16-24) to 28(28-42) Physical Damage"),
                         S.line_key("Adds (1-2) to (4-5) Physical Damage"))
        self.assertEqual(S.line_key("+13(7-13)% to Chaos Resistance"),
                         S.line_key("+(7-13)% to Chaos Resistance"))
        self.assertEqual(S.line_key("Instant Recovery — Unscalable Value"), "instant recovery")
        self.assertEqual(S.line_key("50% reduced Amount Recovered"),
                         S.line_key("(10-20)% increased Amount Recovered"))
        self.assertNotEqual(S.line_key("Map contains 1 additional Azmeri Spirit"),
                            S.line_key("Map contains (1-2) additional Azmeri Spirits"))
        self.assertEqual(S.loose_key("Expeditions contain 1 Vaal Relic in Map"),
                         S.loose_key("Expeditions contain (1-2) Vaal Relics in Map"))
        self.assertEqual(S.loose_key("An additional Room is revealed on the Trial Map"),
                         S.loose_key("(2-4) additional Rooms are revealed on the Trial Map"))

    def test_three_valued_logic(self):
        self.assertIs(S.or3([False, None]), None)
        self.assertIs(S.or3([None, True]), True)
        self.assertIs(S.and3([True, None]), None)
        self.assertIs(S.and3([None, False]), False)
        self.assertIs(S.not3(None), None)

    @tests.needs_regex_data
    def test_every_kind_has_cases_for_every_option(self):
        fields = {k: set() for k in S.KINDS}
        for k in S.KINDS:
            for c in S.hand_cases(k):
                fields[k] |= {f for f, v in c.fields.items() if v}
        self.assertLessEqual({"normal", "magic", "rare", "tier_min", "revives_min", "corrupted",
                              "minimums", "round10", "wanted", "wanted_mode", "unwanted"},
                             fields["waystone"])
        self.assertLessEqual({"normal", "magic", "rare", "types", "uses_min", "round10", "wanted",
                              "match", "unwanted", "values"}, fields["tablet"])
        self.assertLessEqual({"wanted", "match", "unwanted", "values"}, fields["relic"])
        self.assertLessEqual({"wanted", "unwanted", "values", "rare_mode", "magic_wanted",
                              "magic_unwanted", "only_if_both", "match_open_affix",
                              "match_similar", "base"}, fields["item"])


ENGINE = S.windhover_engine()


@tests.needs_regex_data
class WindhoverEngineTests(unittest.TestCase):
    """The new engine: correct everywhere by the spec."""

    engine = ENGINE

    def check(self, kind, generated=GENERATED, seed=1):
        cases = S.hand_cases(kind) + S.generated_cases(kind, generated, seed)
        bad = [(c.describe(), reason, str(f)[:1500])
               for c, reason, f in _failures(self.engine, cases)]
        self.assertEqual(bad, [])

    def test_waystone(self):
        self.check("waystone")

    def test_tablet(self):
        self.check("tablet")

    def test_relic(self):
        self.check("relic")

    def test_item(self):
        self.check("item")

    def test_every_mod_of_our_data_is_offered(self):
        for kind in ("waystone", "tablet", "relic"):
            umods = S.universe(kind)
            self.assertEqual(len(self.engine.mapping(kind, umods)), len(umods), kind)
        cat = self.engine.catalogue("item")
        items = S.universe("item")
        for name in cat.class_names(True):
            self.assertIn(name, items)
            got = self.engine.mapping("item", items[name], name)
            self.assertEqual(len(got), len(items[name]), name)
        self.assertFalse(set(cat.class_names(True)) & S.removed_classes())

    def test_single_mods_find_nothing_outside(self):
        found = []
        for kind in ("waystone", "tablet", "relic"):
            found += S.outside_hits(self.engine, kind)
        for name in ("Rings", "Amulets", "Body Armours", "Bows", "Foci", "Life Flasks",
                     "Gloves", "Jewels", "Wands"):
            found += S.outside_hits(self.engine, "item", name, sample=40)
        self.assertEqual(found, [])

    def test_nothing_picked_is_empty(self):
        for kind in ("waystone", "tablet", "relic"):
            self.assertEqual(self.engine.build(kind, {}), "", kind)
        cls = self.engine.catalogue("item").class_names(False)[0]
        self.assertEqual(self.engine.build("item", {"item_class": cls}), "")

    def test_lengths(self):
        """Spec section 4: single patterns ≤ 40; every waystone mod excluded fits 250."""
        for kind in ("waystone", "tablet", "relic"):
            for m in self.engine.mods(kind):
                self.assertLessEqual(len(m.search_regex), 40, m.text)
        ids = [m.id for m in self.engine.mods("waystone")]
        self.assertLessEqual(len(self.engine.build("waystone", {"unwanted": ids})), 250)

    def test_interface(self):
        """Spec section 6: what the Regex page reads."""
        w = self.engine.catalogue("waystone")
        self.assertEqual((w.max_tier, w.max_revives), (16, 6))
        self.assertTrue(w.data_date)
        for p in w.properties:
            for attr in ("key", "label", "short", "note"):
                self.assertIsInstance(getattr(p, attr), str)
        for m in w.mods:
            for attr in ("id", "prefix", "affix", "text", "raw_text", "regex", "search_regex",
                         "fixed"):
                getattr(m, attr)
        t = self.engine.catalogue("tablet")
        self.assertEqual({x.key for x in t.types}, {"irradiated", "ritual", "delirium", "breach",
                                                    "abyss", "temple", "overseer", "expedition"})
        self.assertGreaterEqual(t.max_uses, 10)
        for m in t.mods:
            self.assertIsInstance(t.type_of(m), list)
            for x in t.type_of(m):
                self.assertIn(x, list(t.types))       # the objects the page reads .label of
            for attr in ("id", "text", "raw_text", "prefix", "ranges", "regex", "search_regex",
                         "fixed"):
                getattr(m, attr)
        for m in self.engine.catalogue("relic").mods:
            for attr in ("id", "text", "prefix", "ranges", "regex", "search_regex", "fixed"):
                getattr(m, attr)
        i = self.engine.catalogue("item")
        self.assertIn("sections", i.rules)
        self.assertTrue(i.class_names(False))
        self.assertGreaterEqual(len(i.class_names(True)), len(i.class_names(False)))
        cls = i.classes[i.class_names(False)[0]]
        self.assertTrue(cls.shown_bases(False))
        self.assertFalse([b for b in cls.shown_bases(True) if b.startswith("[")])
        for m in cls.mods:
            for attr in ("key", "category", "desc", "text", "regex", "search_regex", "fixed",
                         "value_range", "tiers"):
                getattr(m, attr)
            for tier in m.tiers:
                self.assertIsInstance(tier.tier, int)

    def test_describe(self):
        """Spec section 3.8: a name and a note; nothing picked names just the kind."""
        name, note = self.engine.describe("waystone", {})
        self.assertEqual((name, note), ("Waystone", ""))
        w = self.engine.mods("waystone")
        name, note = self.engine.describe("waystone", {
            "tier_min": 15, "tier_max": 16, "rare": True, "corrupted": "yes",
            "wanted": [w[0].id], "unwanted": [w[1].id]})
        self.assertIn("T15–16", name)
        self.assertIn("Waystone", name)
        self.assertTrue(note.startswith("Tier 15–16"), note)
        self.assertIn("none of:", note)
        for kind, default in (("tablet", "Tablet"), ("relic", "Relic")):
            self.assertEqual(self.engine.describe(kind, {})[0], default)

    def test_more_generated_cases(self):
        """A second seed, so a fix for one set of random picks doesn't hide another."""
        for kind in S.KINDS:
            self.check(kind, generated=15, seed=2)


if __name__ == "__main__":
    unittest.main()
