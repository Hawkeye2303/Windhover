"""Suggested names read well (v0.59.0, the maintainer's prompt of 2026-12-10, Part 3.3): every mod
of every builder gets a short label (data/regex_labels.json or the rules in
regex_builder/naming.py), never with a placeholder, a cut or a gap where a number was."""
import json
import re
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.regex_builder import naming
from windhover.regex_engine import item, relic, tablet, waystone

GAP = re.compile(r"\b(deal|have|has|gain|take|grant|are|is|of|to|as|by|for|with|from|and|"
                 r"the|a|an|in|on|per|than)\s+(of|as|to|by|for|with|from|per|than)\b", re.I)
DANGLING = re.compile(r"(^(of|to|as|by|for|with|and|the|a|an|in|on|per)\b|"
                      r"\b(of|to|as|by|for|with|from|and|the|a|an|in|on|per|have|deal|gain|"
                      r"take|grant)$)", re.I)
CHANGED = ("The game's data changed (a mod without a label): add a short label for it to "
           "data/regex_labels.json.")


def every_mod() -> dict[str, list[str]]:
    """{builder: [mod texts]} from our data (data/regex_own/)."""
    found = {"waystone": [m.text for m in waystone.load().mods],
             "tablet": [m.text for m in tablet.load().mods],
             "relic": [m.text for m in relic.load().mods], "item": []}
    for cls in item.load().classes.values():
        found["item"] += [m.text for m in getattr(cls, "mods", [])]
    return found


class LabelTests(unittest.TestCase):
    @tests.needs_regex_data
    def test_every_mod_has_a_short_readable_label(self):
        problems = []
        for builder, texts in every_mod().items():
            for text in sorted(set(texts)):
                label = naming.short_mod(text)
                why = []
                if not label:
                    why.append("empty")
                if "#" in label or "…" in label:
                    why.append("placeholder or cut")
                if len(label) > naming.LIMIT:
                    why.append(f"{len(label)} characters")
                if GAP.search(label) or DANGLING.search(label) or "  " in label:
                    why.append("a gap")
                if label[:1].islower():
                    why.append("lower case start")
                if why:
                    problems.append(f"{builder}: {text!r} -> {label!r} ({', '.join(why)})")
        self.assertEqual(problems, [], CHANGED)

    @tests.needs_regex_data
    def test_every_waystone_tablet_and_relic_mod_has_its_own_label(self):
        known = naming.labels()
        missing = [f"{builder}: {text}" for builder, texts in every_mod().items()
                   if builder != "item" for text in texts
                   if text.split(" / ")[0].strip() not in known]
        self.assertEqual(missing, [], CHANGED)

    def test_the_users_examples(self):
        self.assertEqual(naming.short_mod("Monsters deal #% of Damage as Extra Cold"),
                         "Extra Cold")
        self.assertEqual(naming.short_mod("Monsters have #% increased Accuracy Rating"),
                         "Monster Accuracy")
        self.assertEqual(naming.short_mod("+# to maximum Life"), "+Maximum Life")
        self.assertEqual(naming.short_mod("#% increased Attack Speed while holding a Shield"),
                         "Attack Speed (Shield)")
        self.assertEqual(naming.lead_mods(["Monsters deal #% of Damage as Extra Cold",
                                           "Monsters are Armoured"]),
                         "Extra Cold (+1 more)")

    def test_a_new_mod_without_a_label_still_gets_a_clean_one(self):
        label = naming.short_mod("Monsters have #% increased Frobnication of Wibbles in Map "
                                 "while on Fire and Cold")
        self.assertNotIn("#", label)
        self.assertLessEqual(len(label), naming.LIMIT)

    def test_the_labels_file(self):
        data = json.loads(naming.LABELS_FILE.read_text(encoding="utf-8"))
        self.assertIn("about", data)
        for key, label in data["labels"].items():
            self.assertLessEqual(len(label), naming.LIMIT, key)
            self.assertNotIn("#", label, key)


if __name__ == "__main__":
    unittest.main()
