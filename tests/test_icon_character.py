"""The character the game copies where it draws an icon in a line (1.0.15.34): a zero-width
space, U+200B, with an ordinary space before it and none after (a real in-game copy of an
Expedition Tablet, 2026-12-26). It is never matched, shown, searched, stored or passed on."""
import json
import re
import unittest

import tests
from tests.test_tablet_lines import LOGBOOK_ID, LOGBOOKS, STATS, mod_row
from windhover.config.paths import DATA_DIR
from windhover.items import parse_item
from windhover.items.from_listing import listing_text
from windhover.items.parser import drop_invisible
from windhover.pob.rules import item_class_of, to_pob_text
from windhover.pricing.query_builder import build_query
from windhover.regex_store import clean_regex
from windhover.ui.item_view import from_copy, from_trade
from windhover.ui.price_view import build_price_view

ICON = "\u200b"
LINE = f"17(15-25)% increased Quantity of {ICON}" + LOGBOOKS.removeprefix(
    "increased Quantity of ")
COPY = ("Item Class: Tablet\r\nRarity: Rare\r\nTest Design\r\nExpedition Tablet\r\n--------\r\n"
        "Item Level: 82\r\n--------\r\n{ Implicit Modifier }\r\n"
        "Adds a Kalguuran Expedition to a Map\r\n10 uses remaining\r\n--------\r\n"
        '{ Suffix Modifier "of Knowledge" (Tier: 1) }\r\n' + LINE + "\r\n--------\r\n"
        "Can be used in a personal Map Device to add modifiers to a Map.\r\n")
RING = ("Item Class: Rings\nRarity: Rare\nTest Coil\nRuby Ring\n--------\nItem Level: 80\n"
        '--------\n{ Prefix Modifier "x" (Tier: 1) }\n' + "+50 to maximum " + ICON + "Life\n")
LISTING = {"rarity": "Rare", "name": "Test Coil", "typeLine": "Ruby Ring",
           "baseType": "Ruby Ring", "identified": True, "ilvl": 80,
           "explicitMods": [{"description": f"+50 to maximum {ICON}[Life|Life]"}]}


class LogbookLineTests(unittest.TestCase):
    def test_the_line_as_the_game_copies_it(self):
        item = parse_item(COPY)
        view = build_price_view(item, None, STATS)
        row = next(r for r in view.rows if r.section == "Mods")
        self.assertEqual((row.text, row.stat_id, row.value, row.min, row.enabled),
                         ("17% " + LOGBOOKS, LOGBOOK_ID, 17, 15, True))
        query = json.dumps(build_query(item, view, STATS.rules).to_json(), ensure_ascii=False)
        self.assertIn(LOGBOOK_ID, query)
        self.assertNotIn(ICON, query)

    def test_the_same_line_without_it_at_the_start_and_before_a_number(self):
        plain = f"17(15-25)% {LOGBOOKS}"
        self.assertEqual(LINE.replace(ICON, ""), plain)
        for line in (plain, ICON + plain, plain.removesuffix("Map") + ICON + "Map"):
            row = mod_row(line)
            self.assertEqual((row.text, row.stat_id, row.min), ("17% " + LOGBOOKS, LOGBOOK_ID, 15))
        for line in ("Expeditions contain 2(1-2) Vaal Relics in Map",
                     f"Expeditions contain {ICON}2(1-2) Vaal Relics in Map"):
            row = mod_row(line)
            self.assertEqual((row.text, row.stat_id, row.value),
                             ("Expeditions contain 2 Vaal Relics in Map",
                              "explicit.stat_2852112245", 2))

    def test_words_never_run_together(self):
        self.assertEqual(drop_invisible(f"Quantity of {ICON}Expedition"), "Quantity of Expedition")
        self.assertEqual(parse_item(COPY).mods[-1].stats[0].text, "17% " + LOGBOOKS)

    @unittest.skipUnless((DATA_DIR / "regex_own" / "lines.json").is_file(), "no regex data")
    def test_every_line_of_our_data_with_it_before_each_word(self):
        data = json.loads((DATA_DIR / "regex_own" / "lines.json").read_text(encoding="utf-8"))
        lines = {re.sub(r"\((-?[\d.]+)-(-?[\d.]+)\)", r"\1(\1-\2)", part)
                 for text in data["lines"] for part in text.split("\n") if part.strip()}
        self.assertGreater(len(lines), 1000)

        def read(line):
            item = parse_item("Item Class: Rings\nRarity: Magic\nRuby Ring\n--------\n"
                              f'{{ Suffix Modifier "x" (Tier: 1) }}\n{line}\n')
            return item.mods, item.unrecognised
        for line in sorted(lines):
            plain = read(line)
            for word in re.finditer(r"(?:^|(?<=\s))\S", line):
                at = word.start()
                self.assertEqual(read(line[:at] + ICON + line[at:]), plain, (line, at))


class PassedOnTests(unittest.TestCase):
    """Every place the text goes besides the price window."""

    def test_path_of_building_gets_ordinary_text(self):
        self.assertEqual(to_pob_text(RING), to_pob_text(RING.replace(ICON, "")))
        self.assertNotIn(ICON, to_pob_text(RING))
        self.assertIn("+50 to maximum Life", to_pob_text(RING))
        self.assertEqual(item_class_of(ICON + RING), "Rings")

    def test_a_listing_for_compare_and_copy_for_pob(self):
        self.assertIn("+50 to maximum Life\n", to_pob_text(listing_text(LISTING)))
        self.assertNotIn(ICON, listing_text(LISTING))

    def test_the_tooltips(self):
        for view in (from_trade(LISTING), from_copy(parse_item(RING))):
            text = [line.text for section in view.sections for line in section.lines]
            self.assertEqual(text, ["+50 to maximum Life"])

    def test_a_saved_regex(self):
        self.assertEqual(clean_regex(f'"quantity of {ICON}exp"\r\n'), '"quantity of exp"')


if __name__ == "__main__":
    unittest.main()
