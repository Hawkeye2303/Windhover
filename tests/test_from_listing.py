"""A fetched trade listing written as item text (items/from_listing.py, v0.41.0): every line
of the listing arrives in our parser with its kind and value, runes once, the flags and
header right; unidentified items are refused; a catalyst bonus isn't counted twice. With the
user's own PoB installed (or WINDHOVER_POB_FOLDER), every listing also goes through PoB's parser
(pob/listing_check.py)."""
import json
import os
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

import tests
from windhover.items import parse_item
from windhover.items.from_listing import (ListingTextError, UNIDENTIFIED, item_class,
                                             listing_text)
from windhover.pricing.trade import parse_fetch

PRICING = tests.FIXTURES / "pricing"
SAMPLES = Path(tests.__file__).resolve().parents[1] / "samples" / "trade_fetch"
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
KINDS = {"enchantMods": {"enchant"}, "runeMods": {"rune"}, "implicitMods": {"implicit"},
         "explicitMods": {"prefix", "suffix", "unique", None}}


def fixture_listings():
    out = []
    for name in ("trade_fetch_wearable.json", "trade_fetch_poe2_rares.json"):
        data = json.loads((PRICING / name).read_text(encoding="utf-8"))
        out += [(name, l) for l in parse_fetch(data)]
    return out


def saved_listings():
    """The maintainer's own saved fetches (git-ignored samples/), when they are there."""
    out = []
    for path in sorted(SAMPLES.glob("*.json")) if SAMPLES.exists() else ():
        out += [(path.name, l) for l in parse_fetch(json.loads(path.read_text(encoding="utf-8")))]
    return out


LAUNCH = datetime(2026, 12, 11, 19, 0, tzinfo=timezone.utc)
"""PoE2 1.0's launch: a saved listing from before it can word a line as the Early Access
game did, which PoB's 1.0 data may not read (1.0.0.33: PoB 0.26.0 drops a rune it can't
trace, such as the pre-1.0 "Idols socketed in this item gain …" of a Fox Idol)."""


def before_launch(source: str, listing) -> bool:
    """A saved listing indexed (or, without that, saved: the file name starts with the date)
    before the 1.0 launch. The fixtures are ours and kept in 1.0's wording: never."""
    if not source[:8].isdigit():
        return False
    when = listing.indexed
    if when is None:
        when = datetime.strptime(source[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)
    elif when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when < LAUNCH


def lines_of(mod) -> list[str]:
    from windhover.items.from_listing import _lines
    return _lines(mod)


class ListingTextTests(unittest.TestCase):
    def check_one(self, source, listing):
        item = listing.item
        if item.get("identified") is False:
            with self.assertRaises(ListingTextError) as caught:
                listing_text(item)
            self.assertEqual(str(caught.exception), UNIDENTIFIED)
            return 0
        text = listing_text(item)
        parsed = parse_item(text)
        self.assertFalse(parsed.unrecognised, (source, text))
        from windhover.items.from_listing import FRAME_RARITY
        rarity = item.get("rarity") or FRAME_RARITY.get(item.get("frameType"), "Normal")
        self.assertEqual(parsed.rarity, rarity)
        self.assertEqual(parsed.base_type, item["baseType"])
        if rarity in ("Rare", "Unique"):
            self.assertEqual(parsed.name, item["name"])
        self.assertEqual(parsed.item_class, item_class(item))
        self.assertEqual(parsed.item_level, item.get("ilvl"))
        checked = 0
        mods = [(m.kind, s.text) for m in parsed.mods for s in m.stats]
        for key, kinds in KINDS.items():
            for mod in item.get(key) or ():
                for line in lines_of(mod):
                    checked += 1
                    self.assertTrue(any(k in kinds and t == line for k, t in mods),
                                    (source, key, line, mods))
        # runes once: the rune lines as listed, nothing for the runes themselves
        runes = [t for k, t in mods if k == "rune"]
        self.assertEqual(len(runes), sum(len(lines_of(m)) for m in item.get("runeMods") or ()))
        self.assertNotIn("Rune:", text)
        sockets = len(item.get("sockets") or ())
        self.assertEqual(text.count("Sockets: "), 1 if sockets else 0)
        if sockets:
            self.assertIn("Sockets: " + " ".join(["S"] * sockets), text)
        flags = text.rstrip().split("\n")
        if item.get("doubleCorrupted"):
            self.assertIn("Twice Corrupted", flags)
        elif item.get("corrupted"):
            self.assertIn("Corrupted", flags)
        else:
            self.assertNotIn("Corrupted", flags)
        if item.get("fractured"):
            self.assertIn("Fractured Item", flags)
        return checked

    def test_every_fixture_listing(self):
        checked = sum(self.check_one(s, l) for s, l in fixture_listings())
        self.assertGreater(checked, 140)

    @unittest.skipUnless(SAMPLES.exists(), "no saved Format check fetches (samples/)")
    def test_every_saved_listing(self):
        listings = [(s, l) for s, l in saved_listings()
                    if item_class(l.item) not in ("Tablet", "Relics")]
        self.assertGreater(len(listings), 50)
        for source, listing in listings:
            with self.subTest(source, item=listing.item_name or listing.item_type):
                self.check_one(source, listing)

    def test_gloves_as_the_game_writes_them(self):
        """The fractured, crafted and desecrated gloves with runes, Bonded lines, an enchant and
        Twice Corrupted: the advanced copy's headers, (rune) and (enchant) markers."""
        data = json.loads((PRICING / "trade_fetch_wearable.json").read_text(encoding="utf-8"))
        item = next(r["item"] for r in data["result"] if r["item"].get("name") == "Viper Hold")
        self.assertEqual(listing_text(item), """Item Class: Gloves
Rarity: Rare
Viper Hold
Sirenscale Gloves
--------
Quality: +24% (augmented)
Energy Shield: 307 (augmented)
--------
Requires: Level 80, 89 (augmented) Int
--------
Sockets: S S
--------
Item Level: 80
--------
11% reduced Attribute Requirements (enchant)
--------
20% increased Armour, Evasion and Energy Shield (rune)
Can roll Marksman modifiers (rune)
Bonded: +20 to maximum Life (rune)
Bonded: +20 to maximum Mana (rune)
Bonded: 20% increased Projectile Damage (rune)
--------
{ Fractured Prefix Modifier "Kolr's" (Tier: 1) }
39% increased Projectile Speed
{ Prefix Modifier "Blazing" (Tier: 1) }
+59 to maximum Energy Shield
{ Suffix Modifier "of the Hunt" (Tier: 1) }
+2 to Level of all Projectile Skills
{ Crafted Suffix Modifier "of Archaeology" (Tier: 1) }
17% increased Rarity of Items found
{ Crafted Suffix Modifier "of Fury" (Tier: 2) }
28% increased Critical Damage Bonus
{ Desecrated Prefix Modifier "Unassailable" (Tier: 1) }
99% increased Energy Shield
--------
Twice Corrupted
--------
Fractured Item
""")

    def test_a_unique_a_charm_and_special_mods(self):
        data = json.loads((PRICING / "trade_fetch_wearable.json").read_text(encoding="utf-8"))
        items = {r["item"].get("name") or r["item"]["typeLine"]: r["item"] for r in data["result"]}
        sacro = listing_text(items["Sacrosanctum"])
        self.assertRegex(sacro, r"\{ Unique Modifier \}\n\d+% increased Armour and Energy Shield")
        self.assertRegex(sacro, r"\{ Implicit Modifier \}\n\+\d+ to Spirit")
        self.assertTrue(sacro.startswith("Item Class: Body Armours\nRarity: Unique\n"
                                         "Sacrosanctum\nCorvus Mantle\n"))
        charm = listing_text(items["Analyst's Sapphire Charm of the Wide"])
        self.assertIn("Lasts 4.90 (augmented) Seconds", charm)
        self.assertIn("+25% to Cold Resistance", charm)   # the charm's buff, with its properties
        self.assertIn("Rarity: Magic\nAnalyst's Sapphire Charm of the Wide\n", charm)
        bow = listing_text(items["Widowhail"])
        self.assertIn("Item Class: Bows", bow)            # the category line '[Bow]'
        self.assertIn("Physical Damage: 7-11 (augmented)", bow)
        ring = next(listing_text(i) for i in items.values() if i["baseType"] == "Breach Ring"
                    and any((m.get("mods") or [{}])[0].get("tier", "").endswith("0")
                            for m in i.get("explicitMods") or ()))
        self.assertNotIn("(Tier: 0)", ring)   # a Breach mod has no tier in the game

    def test_granted_skills_after_the_implicits_above_the_mods(self):
        """1.0.12.4: every granted skill, where the game's copy has them (the Absent Amulet
        and Withered Wand of tests/fixtures/items), at the site's level: the staff's +4 to
        Level of all Chaos Spell Skills adds nothing. Our own parser reads them back."""
        from tests.test_item_view import granting_staff
        for texts in (["Level 18 Soulrend"], ["Level 18 Soulrend", "Shrapnel Trap"]):
            with self.subTest(skills=texts):
                text = listing_text(granting_staff(*texts))
                block = "\n".join(f"Grants Skill: {t}" for t in texts)
                self.assertIn("{ Implicit Modifier }\n12% increased Test Speed\n--------\n"
                              + block + "\n--------\n{ Prefix Modifier", text)
                self.assertEqual(parse_item(text).granted_skills, texts)
        plain = listing_text(granting_staff())
        self.assertNotIn("Grants Skill", plain)
        for odd in ([], None, "text", [{}], ["text"], [{"name": "Grants Skill"}],
                    [{"name": "Grants Skill", "values": 5}]):
            with self.subTest(field=odd):
                self.assertEqual(listing_text({**granting_staff(), "grantedSkills": odd}), plain)

    def test_unidentified_and_empty_are_refused(self):
        with self.assertRaises(ListingTextError):
            listing_text({"baseType": "Gold Ring", "rarity": "Rare", "identified": False})
        with self.assertRaises(ListingTextError):
            listing_text({})

    def test_a_catalyst_bonus_is_never_counted_twice(self):
        """The site's values always hold the typed quality's bonus (1.0.12.2, a real search of
        2026-12-22), so the "Quality (… Modifiers)" line is always left out, also when the
        raised value lies inside the mod's roll range (30 here); PoB would add it again."""
        def ring(shown):
            return {"rarity": "Rare", "name": "Dread Whorl", "baseType": "Breach Ring",
                    "typeLine": "Breach Ring", "ilvl": 82, "identified": True,
                    "properties": [{"name": "Ring", "values": [], "type": 109},
                                   {"name": "[Quality] (Cold Modifiers)",
                                    "values": [["+60%", 1]], "displayMode": 0}],
                    "explicitMods": [{"description": f"{shown}% increased [Cold] Damage",
                                      "domain": "explicit",
                                      "mods": [{"name": "Crystalline", "tier": "P1",
                                                "magnitudes": [{"min": "27", "max": "30"}]}]}]}
        for shown in (48, 30):
            text = listing_text(ring(shown))
            self.assertNotIn("Quality", text)
            self.assertIn(f"{shown}% increased Cold Damage", text)

    def test_only_saved_listings_from_before_the_launch_are_reported(self):
        """1.0.0.33: a saved listing from Early Access may word a line as the old game did;
        PoB's problems with it are reported, not a failure. The fixtures always count."""
        from types import SimpleNamespace as NS
        before = datetime(2026, 12, 7, 21, 33, tzinfo=timezone.utc)
        after = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        self.assertTrue(before_launch("20261207-213311_0.json", NS(indexed=before)))
        self.assertTrue(before_launch("20261207-213311_0.json", NS(indexed=None)))
        self.assertFalse(before_launch("20261213-090000_0.json", NS(indexed=after)))
        self.assertFalse(before_launch("20261213-090000_0.json", NS(indexed=None)))
        self.assertFalse(before_launch("trade_fetch_wearable.json", NS(indexed=before)))

    def test_no_seller_or_note_in_the_text(self):
        for source, listing in fixture_listings():
            if listing.item.get("identified") is False:
                continue
            text = listing_text(listing.item)
            for word in ("account", "whisper", "note", "ExampleSeller", "~b/o", "~price"):
                self.assertNotIn(word, text, source)


POB = Path(os.environ.get("WINDHOVER_POB_FOLDER") or
           Path(os.environ.get("APPDATA", "")) / "Path of Building Community (PoE2)")


@unittest.skipUnless((POB / "Launch.lua").exists(), "Path of Building (PoE2) isn't installed")
class RealPobListingTests(unittest.TestCase):
    """Every fixture listing (and the saved ones, when there) through the user's own PoB
    parser: each line with its kind and value, quality, item level, sockets and flags."""

    def test_a_granted_skill_arrives_in_pob(self):
        """1.0.12.4: PoB reads each granted skill's line, with and without an implicit on the
        item, at the listing's level, and calculates it (nothing "not supported")."""
        from tests.test_item_view import granting_staff
        from windhover.pob.client import PobWorker
        from windhover.pob.listing_check import check_listing
        worker = PobWorker(POB)
        worker.start()
        try:
            for implicit in (True, False):
                for texts in (["Level 18 Soulrend"],
                              ["Level 18 Soulrend", "Level 15 Ember Fusillade"], []):
                    item = granting_staff(*texts)
                    item["implicitMods"] = (["+10 to maximum Life"] if implicit else [])
                    with self.subTest(implicit=implicit, skills=texts):
                        check = check_listing(worker, item)
                        self.assertEqual((check.problems, check.not_counted), ([], []))
                        self.assertEqual(check.lines, implicit + len(texts) + 2)
        finally:
            worker.close()

    def test_every_listing_arrives_in_pob(self):
        from windhover.pob.client import PobWorker
        from windhover.pob.listing_check import check_listing
        from windhover.pob.rules import load_rules, wearable
        worker = PobWorker(POB)
        worker.start()
        saved = saved_listings()
        report = []
        try:
            lines = 0
            for source, listing in fixture_listings() + saved:
                if listing.item.get("identified") is False or not wearable(
                        item_class(listing.item), load_rules()):
                    continue
                check = check_listing(worker, listing.item)
                if check.problems and before_launch(source, listing):
                    # the listing's wording, not the app: reported, not a failure (1.0.0.33)
                    report += [f"{source} {listing.item_name}: {p}" for p in check.problems]
                else:
                    self.assertEqual(check.problems, [], (source, listing.item_name))
                lines += check.lines
        finally:
            worker.close()
        if report:
            sys.stderr.write(f"\nListings from before 1.0 that PoB reads differently "
                             f"({len(report)} lines, a report, not a failure):\n  "
                             + "\n  ".join(report) + "\n")
        # Review K-3 (v0.76.11): every line found must arrive (above); the fixtures alone
        # hold 147 lines, so the bound of more than 150 needs the git-ignored samples/.
        self.assertGreater(lines, 100)
        if not saved:
            self.skipTest(f"no saved Format check fetches (samples/): the fixtures' {lines} "
                          "lines all arrived; the saved ones weren't checked")
        self.assertGreater(lines, 150)


if __name__ == "__main__":
    unittest.main()
