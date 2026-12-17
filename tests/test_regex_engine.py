"""Fast checks of the regex builder (windhover.regex_engine), written from
docs/regex-engine-spec.md: the number patterns (every "n or more" from 0 to 999, sets of
tiers and revives) and each builder's special cases, read with the search model of
regex_builder.search (terms, quotes, "!", "|", line by line, case ignored).

The full check of what the picks mean is tests.test_regex_semantics; these stay short.
"""
import tests  # noqa: F401  (the suite's network block)

import bisect
import random
import re
import unittest

from windhover.regex_builder.search import matches, split_terms
from windhover.regex_engine import item, numbers, relic, tablet, waystone
from windhover.regex_engine.common import Template, facts, group
from windhover.regex_engine.magic import space

COMMON = facts()["common"]


def _hits(pattern: str, before: str, values, after: str = "") -> set[int]:
    """The values whose line "<before><value><after>" the pattern (after `before`) finds."""
    lines = [f"{before}{v}{after}" for v in values]
    text = "\n".join(lines)
    starts = []
    pos = 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    rx = re.compile("^" + re.escape(before) + group(pattern), re.M)
    return {values[bisect.bisect_right(starts, m.start()) - 1] for m in rx.finditer(text)}


class NumberTests(unittest.TestCase):
    def test_at_least_every_number_to_999(self):
        values = list(range(1000))
        for n in range(1000):
            got = _hits(numbers.at_least(n, 3), "x", values, "%")
            self.assertEqual(got, set(range(n, 1000)), f"n={n}")

    def test_at_least_two_digits(self):
        values = list(range(100))
        for n in range(100):
            self.assertEqual(_hits(numbers.at_least(n, 2), "x", values), set(range(n, 100)))

    def test_at_least_is_short(self):
        self.assertEqual(numbers.at_least(37, 3), r"([4-9]|\d\d)\d|3[7-9]")
        self.assertEqual(numbers.at_least(5, 2), r"[5-9]|\d\d")
        self.assertEqual(numbers.at_least(10, 2), r"\d\d")
        self.assertEqual(numbers.at_least(0, 3), r"\d")
        for n in range(1000):
            self.assertLessEqual(len(numbers.at_least(n, 3)), 30, n)

    def test_at_least_within_a_known_range(self):
        # "n or more" where only lo..hi can be there: every n of small ranges, checked on
        # every number that exists, and never longer than the plain "n or more"
        for lo, hi in ((1, 9), (5, 25), (6, 20), (15, 40), (1, 100), (10, 300), (80, 120)):
            values = list(range(lo, hi + 1))
            for n in range(lo, hi + 1):
                got = _hits(numbers.at_least_within(n, lo, hi), "x", values, "%")
                self.assertEqual(got, set(range(n, hi + 1)), (n, lo, hi))
                self.assertLessEqual(len(numbers.at_least_within(n, lo, hi)),
                                     len(numbers.at_least(n, len(str(hi)))), (n, lo, hi))
        self.assertEqual(numbers.at_least_within(35, 15, 40), "3[5-9]|4")

    def test_class_text(self):
        self.assertEqual(numbers.class_text(range(10)), r"\d")
        self.assertEqual(numbers.class_text([7]), "7")
        self.assertEqual(numbers.class_text([5, 6]), "[56]")
        self.assertEqual(numbers.class_text([4, 5, 6, 7, 8, 9]), "[4-9]")

    def _check_set(self, target, domain, end):
        target, domain = frozenset(target), frozenset(domain)
        options = numbers.in_set(target, domain)
        self.assertTrue(options, (sorted(target), sorted(domain)))
        values = sorted(domain)
        for pattern, exact in options:
            got = _hits(group(pattern) + (re.escape(end) if exact else ""), "Tier ", values, end)
            self.assertEqual(got, set(target), (pattern, exact, sorted(target)))

    def test_tier_ranges(self):
        domain = range(1, 17)
        for lo in domain:
            for hi in range(lo, 17):
                self._check_set(range(lo, hi + 1), domain, ")")

    def test_random_tier_sets(self):
        rng = random.Random(7)
        for _ in range(300):
            target = {v for v in range(1, 17) if rng.random() < 0.4} or {16}
            self._check_set(target, range(1, 17), ")")

    def test_every_revives_set(self):
        domain = range(0, 7)
        for mask in range(1, 1 << 7):
            self._check_set({v for v in domain if mask >> v & 1}, domain, "\n")


# ---- waystones ------------------------------------------------------------------------------

W = facts()["waystone"]


def waystone_text(tier=15, rarity="Rare", revives=3, props=None, mods=(), corrupted=False):
    lines = [COMMON["class_line"].format(item_class=W["item_class"]),
             COMMON["rarity_line"].format(rarity=rarity)]
    if rarity == "Rare":
        lines.append(COMMON["rare_names"][0])
    lines += [W["base"].format(tier=tier), COMMON["separator"],
              W["revives_line"].format(revives=revives)]
    labels = {p["key"]: p["label"] for p in W["properties"]}
    for key, value in (props or {}).items():
        lines.append(W["property_line"].format(label=labels[key], value=value))
    lines += [COMMON["separator"], COMMON["item_level_line"].format(level=79),
              COMMON["separator"], *mods, COMMON["separator"], W["footer"]]
    if corrupted:
        lines += [COMMON["separator"], COMMON["corrupted_line"]]
    return "\n".join(lines)


@tests.needs_regex_data
class WaystoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = waystone.load()

    def build(self, **fields):
        return waystone.build(waystone.Picks(**fields), self.cat)

    def test_nothing_picked(self):
        self.assertEqual(self.build(), "")
        self.assertEqual(waystone.describe(waystone.Picks(), self.cat)[0], "Waystone")

    def test_tier_range(self):
        q = self.build(tier_min=15, tier_max=16)
        for tier in range(1, 17):
            self.assertEqual(matches(q, waystone_text(tier=tier)), tier >= 15, (q, tier))
        q = self.build(tier_min=1, tier_max=1)    # "1" must not find 10-16
        for tier in range(1, 17):
            self.assertEqual(matches(q, waystone_text(tier=tier)), tier == 1, (q, tier))

    def test_revives_and_corrupted(self):
        q = self.build(revives_max=3, corrupted="yes")
        for r in range(7):
            for c in (False, True):
                self.assertEqual(matches(q, waystone_text(revives=r, corrupted=c)),
                                 r <= 3 and c, (q, r, c))
        q = self.build(corrupted="no")
        self.assertTrue(matches(q, waystone_text()))
        self.assertFalse(matches(q, waystone_text(corrupted=True)))

    def test_rarity(self):
        q = self.build(normal=True, rare=True)
        self.assertTrue(matches(q, waystone_text(rarity="Normal")))
        self.assertTrue(matches(q, waystone_text(rarity="Rare")))
        self.assertFalse(matches(q, waystone_text(rarity="Magic")))

    def test_property_minimum(self):
        q = self.build(minimums={"pack_size": 20})
        for v, want in ((5, False), (19, False), (20, True), (25, True), (100, True),
                        (215, True)):
            self.assertEqual(matches(q, waystone_text(props={"pack_size": v})), want, (q, v))
        # another property with a large value doesn't count
        self.assertFalse(matches(q, waystone_text(props={"item_rarity": 80, "pack_size": 9})))
        self.assertTrue(matches(self.build(minimums={"pack_size": 25}, round10=True),
                                waystone_text(props={"pack_size": 21})))

    def test_wanted_and_unwanted_mod(self):
        accuracy = next(m for m in self.cat.mods if "Accuracy Rating" in m.text)
        line = "Monsters have 40(10-50)% increased Accuracy Rating"
        q = self.build(wanted=[accuracy.id])
        self.assertTrue(matches(q, waystone_text(mods=[line])))
        self.assertTrue(matches(q, waystone_text(mods=[line.replace("(10-50)", "")])))
        self.assertFalse(matches(q, waystone_text()))
        q = self.build(unwanted=[accuracy.id])
        self.assertFalse(matches(q, waystone_text(mods=[line])))
        self.assertTrue(matches(q, waystone_text()))

    def test_shortened_mod_still_finds_only_its_lines(self):
        # a picked mod gets its own shortest piece (mods.shorten), checked on every line
        accuracy = next(m for m in self.cat.mods if "Accuracy Rating" in m.text)
        self.build(wanted=[accuracy.id])
        self.assertLessEqual(len(accuracy.search_regex), len(accuracy.regex))
        own = [line for line, k in self.cat.lines.key_of.items()
               if "accuracy rating" in k and k.startswith("monsters have")]
        self.assertTrue(own)
        rx = re.compile(accuracy.search_regex, re.I)
        self.assertTrue(all(rx.search(line) for line in own))

    def test_lengths(self):
        everything = self.build(unwanted=[m.id for m in self.cat.mods])
        self.assertLessEqual(len(everything), 250, everything)
        self.assertEqual(sum(1 for neg, _ in split_terms(everything) if neg), 1)
        for m in self.cat.mods:
            self.assertLessEqual(len(self.build(wanted=[m.id])), 40, m.text)


# ---- tablets --------------------------------------------------------------------------------

T = facts()["tablet"]


def tablet_text(kind="breach", rarity="Magic", uses=10, mods=()):
    t = next(x for x in T["types"] if x["key"] == kind)
    lines = [COMMON["class_line"].format(item_class=T["item_class"]),
             COMMON["rarity_line"].format(rarity=rarity)]
    if rarity in ("Rare", "Unique"):
        lines.append(COMMON["rare_names"][1])
    lines += [t["base"], COMMON["separator"], COMMON["item_level_line"].format(level=70),
              COMMON["separator"], t["implicit"],
              T["uses_line_one"] if uses == 1 else T["uses_line"].format(uses=uses),
              COMMON["separator"], *mods, COMMON["separator"], T["footer"]]
    return "\n".join(lines)


@tests.needs_regex_data
class TabletTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = tablet.load()

    def build(self, **fields):
        return tablet.build(tablet.Picks(**fields), self.cat)

    def test_nothing_picked(self):
        self.assertEqual(self.build(), "")

    def test_uses(self):
        q = self.build(uses_min=5)
        for uses in range(1, 19):
            self.assertEqual(matches(q, tablet_text(uses=uses)), uses >= 5, (q, uses))
        q = self.build(uses_min=2)
        self.assertFalse(matches(q, tablet_text(uses=1)))
        self.assertTrue(matches(q, tablet_text(uses=12)))

    def test_types(self):
        keys = [t.key for t in self.cat.types]
        q = self.build(types=["breach"])
        for k in keys:
            self.assertEqual(matches(q, tablet_text(kind=k)), k == "breach", (q, k))
        q = self.build(types=[k for k in keys if k != "breach"])
        for k in keys:
            self.assertEqual(matches(q, tablet_text(kind=k)), k != "breach", (q, k))

    def test_unique_rarity(self):
        q = self.build(rare=True)
        self.assertTrue(matches(q, tablet_text(rarity="Rare")))
        self.assertFalse(matches(q, tablet_text(rarity="Unique")))
        self.assertFalse(matches(q, tablet_text(rarity="Magic")))


# ---- relics ---------------------------------------------------------------------------------

@tests.needs_regex_data
class RelicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = relic.load()

    def text(self, *mod_lines):
        R = facts()["relic"]
        return "\n".join([COMMON["class_line"].format(item_class=R["item_class"]),
                          COMMON["rarity_line"].format(rarity="Magic"), "Urn Relic",
                          COMMON["separator"], *mod_lines, COMMON["separator"],
                          R["footer"]])

    def line(self, mod, value):
        return Template(mod.lines[0]).render([str(value)] * len(mod.ranges), True)

    def test_value_minimum(self):
        mod = next(m for m in self.cat.mods if m.value_range and len(m.ranges) == 1)
        lo, hi = mod.value_range
        mid = (lo + hi + 1) // 2
        q = relic.build(relic.Picks(wanted=[mod.id], values={mod.id: mid}), self.cat)
        for v in range(lo, hi + 1):
            self.assertEqual(matches(q, self.text(self.line(mod, v))), v >= mid, (q, v))
        plain = Template(mod.lines[0]).render([str(hi)], False)
        self.assertTrue(matches(q, self.text(plain)), (q, plain))

    def test_both(self):
        a = next(m for m in self.cat.mods if m.prefix and len(m.lines) == 1)
        b = next(m for m in self.cat.mods if not m.prefix and len(m.lines) == 1)
        la = self.line(a, a.ranges[0][1]) if a.ranges else a.lines[0]
        lb = self.line(b, b.ranges[0][1]) if b.ranges else b.lines[0]
        q = relic.build(relic.Picks(wanted=[a.id, b.id], match="both"), self.cat)
        self.assertTrue(matches(q, self.text(la, lb)))
        self.assertFalse(matches(q, self.text(la)))
        self.assertFalse(matches(q, self.text(lb)))
        q = relic.build(relic.Picks(wanted=[a.id, b.id]), self.cat)
        self.assertTrue(matches(q, self.text(la)))
        self.assertTrue(matches(q, self.text(lb)))


# ---- items ----------------------------------------------------------------------------------

def magic_text(cls_name, p, base, s, headers=True):
    lines = [COMMON["class_line"].format(item_class=cls_name),
             COMMON["rarity_line"].format(rarity="Magic" if (p or s) else "Normal"),
             " ".join(x for x in (p, base, s) if x), COMMON["separator"],
             COMMON["item_level_line"].format(level=80), COMMON["separator"]]
    for kind, name in (("Prefix", p), ("Suffix", s)):
        if name and headers:
            lines.append(f'{{ {kind} Modifier "{name}" (Tier: 1) }}')
    return "\n".join(lines)


def magic_meaning(picks, p, b, s, fits) -> bool:
    """What the magic picks mean (spec 3.5), written again here."""
    bad = set(picks.magic_unwanted)
    if (p and ("prefix", p) in bad) or (s and ("suffix", s) in bad):
        return False
    wp = {n for c, n in picks.magic_wanted if c == "prefix"}
    ws = {n for c, n in picks.magic_wanted if c == "suffix"}
    fit = b in fits
    both, open_ = picks.only_if_both, picks.match_open_affix
    if not (wp or ws):
        return fit and (not p or not s) if open_ and not both else True
    if not both and not open_:
        return p in wp or s in ws
    if both and not open_:
        return fit and (not wp or p in wp) and (not ws or s in ws)
    if open_ and not both:
        return p in wp or s in ws or (fit and (not p or not s))
    return fit and (not wp or not p or p in wp) and (not ws or not s or s in ws)


@tests.needs_regex_data
class ItemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = item.load()

    def test_nothing_picked(self):
        self.assertEqual(item.build(item.Picks(), self.cat), "")
        self.assertEqual(item.describe(item.Picks(), self.cat), ("Item", ""))

    def test_removed_classes_left_out(self):
        names = self.cat.class_names(show_unreleased=True)
        self.assertEqual(names, sorted(names))
        self.assertTrue(set(self.cat.class_names()) <= set(names))

    def test_rare_value_minimum(self):
        cls = self.cat.classes["Rings"]
        mod = next(m for m in cls.mods if m.value_range and len(m.tier_lines[0]) == 1
                   and len(Template(m.tier_lines[0][0]).slots) == 1)
        lo, hi = mod.value_range
        want = (lo + hi) // 2
        q = item.build(item.Picks(item_class="Rings", wanted=[mod.key],
                                  values={mod.key: want}), self.cat)

        def text(v, ranged=True):
            tier = mod.tier_lines[0][0]
            return "\n".join([COMMON["class_line"].format(item_class="Rings"),
                              COMMON["rarity_line"].format(rarity="Rare"),
                              COMMON["rare_names"][2], cls.bases[0], COMMON["separator"],
                              Template(tier).render([str(v)], ranged)])

        for v in sorted({lo, want - 1, want, want + 1, hi}):
            if lo <= v <= hi:
                self.assertEqual(matches(q, text(v)), v >= want, (q, v))
                self.assertEqual(matches(q, text(v, False)), v >= want, (q, v))

    def check_magic(self, cls_name, picks, prefixes=4, suffixes=4):
        cls = self.cat.classes[cls_name]
        sp = space(cls)
        q = item.build(picks, self.cat)
        base = picks.base or cls.bases[0]
        if picks.match_similar:
            fits = {b for b in cls.bases if len(b.split()) == len(base.split()) and (
                len(base.split()) == 1 or b.split()[-1] == base.split()[-1])}
        else:
            fits = {base}
        named = {n for _c, n in picks.magic_wanted + picks.magic_unwanted}
        pre = [None] + sorted(set(sp.prefixes[:prefixes]) | (named & set(sp.prefixes)))
        suf = [None] + sorted(set(sp.suffixes[:suffixes]) | (named & set(sp.suffixes)))
        for b in cls.bases:
            for p in pre:
                for s in suf:
                    want = magic_meaning(picks, p, b, s, fits)
                    for headers in (True, False):
                        self.assertEqual(matches(q, magic_text(cls_name, p, b, s, headers)),
                                         want, (q, p, b, s, headers))
        return q

    def test_magic_modes(self):
        cls = self.cat.classes["Rings"]
        sp = space(cls)
        wanted = [("prefix", sp.prefixes[0]), ("suffix", sp.suffixes[0])]
        for both in (False, True):
            for open_ in (False, True):
                for similar in (False, True):
                    self.check_magic("Rings", item.Picks(
                        item_class="Rings", rarity="magic", base=cls.bases[1],
                        magic_wanted=wanted, magic_unwanted=[("suffix", sp.suffixes[1])],
                        only_if_both=both, match_open_affix=open_, match_similar=similar))

    def test_magic_base_named_like_its_class(self):
        # the class line "Item Class: Inscribed Ultimatum" holds the base's name too
        cls = self.cat.classes.get("Inscribed Ultimatum")
        if cls is None or not cls.bases:
            self.skipTest("no Inscribed Ultimatum class")
        sp = space(cls)
        q = self.check_magic("Inscribed Ultimatum", item.Picks(
            item_class="Inscribed Ultimatum", rarity="magic",
            magic_wanted=[("prefix", sp.prefixes[0]), ("suffix", sp.suffixes[0])],
            only_if_both=True, match_open_affix=True))
        self.assertTrue(q)

    def test_magic_suffix_piece_after_a_prefix(self):
        # " ad" (of Adamantite Skin) would also find "Strong-Willed Adherent Leggings"
        cls = self.cat.classes["Boots"]
        sp = space(cls)
        q = self.check_magic("Boots", item.Picks(
            item_class="Boots", rarity="magic",
            magic_wanted=[("prefix", sp.prefixes[0]), ("suffix", sp.suffixes[0])],
            match_open_affix=True), prefixes=60, suffixes=2)
        self.assertTrue(q)

    def test_magic_longer_base_ending_alike(self):
        cls = self.cat.classes["Bows"]
        sp = space(cls)
        short = min(cls.bases, key=lambda b: (len(b.split()), len(b)))
        self.check_magic("Bows", item.Picks(
            item_class="Bows", rarity="magic", base=short,
            magic_wanted=[("prefix", sp.prefixes[0])], only_if_both=True))

    def test_magic_prefix_named_like_a_base(self):
        # "Edged" is a prefix and "Edged Buckler" a base: a search must still come out
        cls = self.cat.classes["Bucklers"]
        if "Edged" not in space(cls).prefixes:
            self.skipTest("no Edged prefix")
        for both in (False, True):
            q = self.check_magic("Bucklers", item.Picks(
                item_class="Bucklers", rarity="magic", base="Wooden Buckler",
                magic_wanted=[("prefix", "Edged")], only_if_both=both,
                match_similar=True), prefixes=2, suffixes=2)
            self.assertTrue(q)

    def test_magic_similar_bases_not_another_word(self):
        # with "similar bases" for a Greathammer, a Polar Felled Greatclub is not one
        cls = self.cat.classes["Two Hand Maces"]
        sp = space(cls)
        if "Polar" not in sp.prefixes or "of Dazing" not in sp.suffixes:
            self.skipTest("no Polar / of Dazing")
        self.check_magic("Two Hand Maces", item.Picks(
            item_class="Two Hand Maces", rarity="magic", base="Oak Greathammer",
            magic_wanted=[("prefix", sp.prefixes[0])],
            magic_unwanted=[("prefix", "Polar"), ("suffix", "of Dazing")],
            match_similar=True, match_open_affix=True), prefixes=3, suffixes=2)


if __name__ == "__main__":
    unittest.main()
