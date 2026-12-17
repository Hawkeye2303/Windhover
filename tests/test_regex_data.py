"""The search box model and the item classes of the Items tab (CLAUDE.md section 4e).

- SearchModelTests: our model of the game's search box (regex_builder/search.py), which the
  regex tests judge search texts with.
- ItemClassTests: data/regex_item.json's removed and unreleased classes and bases, applied by
  the regex builder's Items catalogue (regex_engine/item.py) to our data (data/regex_own/), and
  re-checked against the trade site's item list when it is downloaded.
- TabTests: the four Regex tabs reach the builder code only through engines.module().
No Qt, no network.
"""
import json
import re
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.regex_builder.search import matches, split_terms
from windhover.regex_engine import item

ROOT = Path(__file__).resolve().parent.parent
ADVANCED = ROOT / "tests" / "fixtures" / "items" / "advanced"


class SearchModelTests(unittest.TestCase):
    def test_terms(self):
        self.assertEqual(split_terms(r'"er 1[56]\)" "le: 0" corr "!a|b" !corr'),
                         [(False, r"er 1[56]\)"), (False, "le: 0"), (False, "corr"),
                          (True, "a|b"), (True, "corr")])
        with self.assertRaises(ValueError):
            split_terms('"open')

    def test_and_or_not_case_and_lines(self):
        text = "Rarity: Rare\nPack Size: +22% (augmented)\nCorrupted"
        self.assertTrue(matches('"y: r" corr', text))
        self.assertFalse(matches('"y: r" !corr', text))
        self.assertTrue(matches('"zzz|PACK"', text))
        self.assertFalse(matches('"rare.*pack"', text))       # "." doesn't cross lines
        self.assertTrue(matches('"rare$"', text))             # "$" ends a line


@tests.needs_regex_data
class ItemClassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = item.load()
        cls.rules = json.loads((ROOT / "data" / "regex_item.json").read_text(encoding="utf-8"))

    def test_removed_content_is_left_out_and_unreleased_is_marked(self):
        for gone in self.rules["removed_classes"]["names"]:
            self.assertNotIn(gone, self.data.classes)
        unreleased = sorted(n for n, c in self.data.classes.items() if not c.released)
        expected = sorted(n for n in self.rules["unreleased_classes"]["names"]
                          if n in self.data.classes)
        self.assertEqual(unreleased, expected)
        self.assertIn("Daggers", unreleased)
        shown = self.data.class_names()
        self.assertFalse(set(shown) & set(unreleased))
        self.assertEqual(self.data.class_names(True), list(self.data.classes))
        for name in ("Rings", "Amulets", "Body Armours", "Bows", "Wands", "Charms"):
            self.assertIn(name, shown)
        daggers = self.data.classes["Daggers"]                # unreleased: all its own bases
        self.assertEqual(daggers.shown_bases(), daggers.bases)
        for cls in self.data.classes.values():
            self.assertFalse(set(cls.shown_bases()) & cls.unreleased_bases, cls.name)

    def test_unreleased_matches_the_trade_sites_list_when_downloaded(self):
        """Re-checks data/regex_item.json against the downloaded /data/items (e.g. after
        1.0): a released class's shown bases are on the list, an unreleased base isn't, and
        a class is unreleased iff the list has none of its bases or at least half of the
        uniques it lists for the class are placeholders named INCOMPLETE."""
        path = ROOT / "userdata" / "trade_data" / "items.json"
        if not path.exists():
            self.skipTest("the trade site's item list isn't downloaded (git-ignored)")
        entries = [e for g in json.loads(path.read_text(encoding="utf-8"))["result"]
                   for e in g["entries"]]
        types = {e.get("type") for e in entries if not e.get("flags", {}).get("unique")}
        for cls in self.data.classes.values():
            if cls.released:
                self.assertEqual([b for b in cls.shown_bases() if b not in types], [],
                                 f"{cls.name}: {tests.GAME_DATA_CHANGED}")
            self.assertFalse([b for b in cls.unreleased_bases if b in types],
                             f"{cls.name}: {tests.GAME_DATA_CHANGED}")
            if not cls.bases:
                continue
            uniques = [e.get("name") for e in entries
                       if e.get("flags", {}).get("unique") and e.get("type") in cls.bases]
            placeholders = uniques.count("INCOMPLETE")
            no_base = not any(b in types for b in cls.bases)
            unreleased = no_base or (bool(uniques) and placeholders * 2 >= len(uniques))
            if cls.name in self.rules["unreleased_classes"]["names"] or cls.released:
                self.assertEqual(not cls.released, unreleased,
                                 f"{cls.name}: {placeholders} of {len(uniques)} uniques are "
                                 f"placeholders; update data/regex_item.json. "
                                 f"{tests.GAME_DATA_CHANGED}")

    def test_every_sampled_class_is_known(self):
        for path in sorted(ADVANCED.glob("*.txt")):
            text = path.read_text(encoding="utf-8")
            m = re.search(r"^Item Class: (.+)$", text, re.M)
            name = m.group(1).strip() if m else ""
            if name in ("Rings", "Amulets", "Boots", "Bows", "Gloves", "Helmets", "Quivers",
                        "Wands", "Two Hand Maces", "Charms"):
                self.assertIn(name, self.data.classes, path.name)


class TabTests(unittest.TestCase):
    def test_tabs_use_the_engine_interface_only(self):
        pages = ROOT / "src" / "windhover" / "ui" / "pages"
        for name in ("regex_waystone.py", "regex_tablet.py", "regex_relic.py", "regex_item.py"):
            text = (pages / name).read_text(encoding="utf-8")
            self.assertIn("engines.module(", text, name)
            self.assertIsNone(re.search(r"regex_engine\.(waystone|tablet|relic|item)", text),
                              name)

    @tests.needs_regex_data
    def test_one_builder_code_for_every_tab(self):
        from windhover.regex_builder import engines
        for kind in engines.KINDS:
            code = engines.module(kind)
            self.assertTrue(code.Picks.__module__.startswith("windhover.regex_engine"), kind)
            data = code.load()
            if kind == "item":
                self.assertEqual(code.build(code.Picks(item_class=data.class_names()[0]), data),
                                 "")
            else:
                self.assertEqual(code.build(code.Picks(), data), "")

    def test_old_builder_code_and_data_are_gone(self):
        for path in ("src/windhover/regex_builder/numbers.py",
                     "src/windhover/regex_builder/waystone.py",
                     "src/windhover/regex_builder/tablet.py",
                     "src/windhover/regex_builder/relic.py",
                     "src/windhover/regex_builder/affixes.py",
                     "src/windhover/regex_builder/item.py",
                     "src/windhover/regex_builder/regex_fixes.py",
                     "data/poe2re", "data/regex_waystone.json", "data/regex_tablet.json",
                     "data/regex_fixes.json"):
            self.assertFalse((ROOT / path).exists(), path)


if __name__ == "__main__":
    unittest.main()
