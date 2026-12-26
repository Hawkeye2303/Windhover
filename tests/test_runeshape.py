"""The Runeshape panel from text alone (docs/remnant-ocr.md, the maintainer's decision of
2026-12-15: every reward kind is covered by typed OCR lines, pictures only test reading and
finding the panel).

The lines are built from the reward list (data/runeshape_rewards.json and the exchange's
names in tests/fixtures/runeshape/exchange_names.json), with the misreads seen on the first
screenshot ("lx", "IX" for 1x, "Of" for "of") and rows without their level."""
import json
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.prices import ItemPrice, PriceResult, PriceTable, PricingConfig
from windhover.runeshape.panel import OcrLine, Row, find_panel, merged
from windhover.runeshape.rewards import (CLOSE, EXACT, EXCHANGE, NOT_ON_EXCHANGE, WEAK,
                                         Catalogue, Settings)
from windhover.runeshape.value import (BAD, GOOD, NONE, WARN, Quote, Rules, mark_best, priced,
                                       unpriced)

FIXTURES = Path(__file__).parent / "fixtures" / "runeshape"


def exchange_names() -> list[str]:
    groups = json.loads((FIXTURES / "exchange_names.json").read_text(encoding="utf-8"))["groups"]
    return [name for names in groups.values() for name in names]


SETTINGS = Settings.load()
CATALOGUE = Catalogue.build(exchange_names() + list(ExchangeIds.from_file().by_name), SETTINGS)

# The first screenshot (1456x819, Google's copy of a 1080p picture), as Windows OCR read it
# on 2026-12-15 at its own size: (text, x, y, w, h).
SCREENSHOT = [
    ("lx Thaumaturgic Flux (Level 20)", 206, 152, 201, 15),
    ("lx Uncut Skill Gem (Level 20)", 223, 214, 184, 14),
    ("lx Uncut Spirit Gem (Level 20)", 216, 275, 191, 15),
    ("lx Greater Orb Of Transmutation", 199, 308, 207, 12),
    ("lx Greater Orb Of Augmentation", 203, 344, 203, 15),
    ("Uncut Support Gem", 280, 381, 126, 13),
    ("Uncut Skill Gem", 304, 416, 102, 12),
]
# The same picture read at 2x (boxes given back in the picture's pixels): the title and the
# rune icons as garbage, a stray "6" after one row.
SCREENSHOT_2X = [
    ("Rvy.eskaee CoÖimtJ0Y.4", 156, 92, 128, 16),
    ("IX Thaumaturgic Flux (Level 20)", 206, 152, 200, 15),
    ("IX Uncut Skill Gem (Level 20) 6", 223, 214, 207, 14,
     (("IX", 223, 14), ("Uncut", 241, 38), ("Skill", 283, 28), ("Gem", 315, 28),
      ("(Level", 347, 38), ("20)", 389, 18), ("6", 420, 10))),
    ("IX Uncut Spirit Gem (Level 20)", 216, 274, 191, 15),
    ("lx Greater Orb of Transmutation", 198, 308, 208, 12),
    ("IX Greater Orb of Augmentation", 203, 344, 203, 16),
    ("Uncut Support Gem", 280, 380, 126, 14),
    ("Uncut Skill Gem", 304, 415, 102, 12),
    ("leilælrJ", 42, 337, 88, 26),
    ("Olii&fdi,", 25, 631, 57, 21),
]


def lines(rows) -> list[OcrLine]:
    return [OcrLine(*row) for row in rows]


class ReadingTests(unittest.TestCase):
    def read(self, text):
        return CATALOGUE.read(text)

    def test_skill_level_rows(self):
        """1.0's "Skill Level 20: <gem>" rows (1.0.1.34; the maintainer's five rewards as typed
        text, no picture): a cut skill gem at that level, traded on the trade site only, so
        not on the exchange; the Thaumaturgic Flux row beside them is priced as before."""
        r = self.read("1x Thaumaturgic Flux (Level 19)")
        self.assertEqual((r.name, r.kind, r.level, r.exchange_name),
                         ("Thaumaturgic Flux", EXCHANGE, 19, "Thaumaturgic Flux (Level 19)"))
        for gem in ("Verisium Manifestations", "Powered by Verisium", "Remnants of Kalguur",
                    "Grim Pillars", "Bitter Dead"):
            with self.subTest(gem):
                r = self.read(f"Skill Level 20: {gem}")
                self.assertEqual((r.name, r.kind, r.match, r.level, r.quantity),
                                 (gem, NOT_ON_EXCHANGE, EXACT, 20, 1))
                self.assertIsNone(r.exchange_name)
                self.assertEqual(r.gem, "skill")
                self.assertEqual(r.notes[0],
                                 "Level 20 guaranteed (the row says 'Skill Level 20').")
        r = self.read("Skill LeveI 2O: Grim Pillars")          # OCR's letters for digits
        self.assertEqual((r.name, r.level, r.level_fixed), ("Grim Pillars", 20, True))
        r = self.read("Skill Level 20: Verisium Manifestatlons")   # a misread name
        self.assertEqual((r.name, r.kind, r.match), ("Verisium Manifestations",
                                                     NOT_ON_EXCHANGE, CLOSE))
        r = self.read("Skill Level 20: Some New Gem")          # a gem not in the list yet
        self.assertEqual((r.name, r.kind, r.level), ("Some New Gem", NOT_ON_EXCHANGE, 20))

    def test_the_three_gem_formats(self):
        """1.0's three gem rows (the maintainer's correction of 2026-12-16): "Skill Level 20:"
        that skill gem guaranteed at level 20; "Skill:" that skill gem at a level not
        guaranteed; "Support:" that support gem, which has no levels (Path of Building
        0.26.0's data: every support gem's natural maximum is level 1). All three are
        specific gems, not on the exchange: grey, the kind and the level in the hover."""
        cases = [("Skill Level 20: Grim Pillars", "skill", 20,
                  "Level 20 guaranteed (the row says 'Skill Level 20')."),
                 ("Skill: Grim Pillars", "skill", None,
                  "Level not guaranteed: the row names no level (skill gems go up to level 20)."),
                 ("Support: Scouring Flame", "support", None, "Support gems have no levels.")]
        for text, kind, level, note in cases:
            with self.subTest(text):
                r = self.read(text)
                self.assertEqual((r.kind, r.match, r.gem, r.level, r.exchange_name),
                                 (NOT_ON_EXCHANGE, EXACT, kind, level, None))
                v = unpriced(Row(OcrLine(text, 0, 0, 100, 15), r))
                self.assertEqual((v.text, v.colour), ("not on exchange", NONE))
                self.assertEqual(v.reasons[:2], [f"{kind.title()} gem: traded on the trade "
                                                 "site, not the Currency Exchange.", note])
        self.assertEqual(self.read("Support: Runeforged Blades").name, "Runeforged Blades")
        self.assertEqual(self.read("Skill: Powered by Verisium").name, "Powered by Verisium")

    def test_gem_rows_as_windows_misreads_them(self):
        r = self.read("5kill; Bitter Dead 'P")        # a digit for S, a stray mark after
        self.assertEqual((r.name, r.gem, r.match, r.tail_words), ("Bitter Dead", "skill", EXACT, 1))
        r = self.read("Supp0rt: Scouring Flame")
        self.assertEqual((r.name, r.gem), ("Scouring Flame", "support"))
        r = self.read("Skill: Crim Pillars")          # 0.75x: G read as C
        self.assertEqual((r.name, r.gem), ("Grim Pillars", "skill"))
        r = self.read("Support: Some New Support")    # not in the list: kept as read
        self.assertEqual((r.name, r.gem, r.match, r.kind),
                         ("Some New Support", "support", CLOSE, NOT_ON_EXCHANGE))
        self.assertIsNone(self.read("Skill: 6"))     # no name: no reward
        r = self.read("Skill Level 20: Grim Pillars")   # not taken for "Skill:"
        self.assertEqual(r.level, 20)

    def test_skill_level_rows_in_a_panel(self):
        """The six rows as a panel: found, the Flux priced, the gems grey and never best."""
        rows = [("1x Thaumaturgic Flux (Level 19)", 206, 152, 201, 15),
                ("Skill Level 20: Verisium Manifestations", 150, 214, 257, 15),
                ("Skill Level 20: Powered by Verisium", 176, 275, 231, 15),
                ("Skill Level 20: Remnants of Kalguur", 172, 336, 235, 15),
                ("Skill Level 20: Grim Pillars", 228, 397, 179, 15),
                ("Skill Level 20: Bitter Dead", 233, 458, 174, 15)]
        panel = find_panel(lines(rows), CATALOGUE)
        self.assertIsNotNone(panel)
        self.assertEqual([r.reading.name for r in panel.rows],
                         ["Thaumaturgic Flux", "Verisium Manifestations", "Powered by Verisium",
                          "Remnants of Kalguur", "Grim Pillars", "Bitter Dead"])
        values = [priced(panel.rows[0], [quote(0.02)], table(), CONFIG, RULES)]
        values += [unpriced(r) for r in panel.rows[1:]]
        self.assertEqual(values[0].colour, GOOD)
        self.assertTrue(all((v.text, v.colour) == ("not on exchange", NONE)
                            for v in values[1:]))
        self.assertEqual(mark_best(values), [])   # the only price: nothing to choose from

    def test_the_screenshot_rows_read_as_their_rewards(self):
        expected = [("Thaumaturgic Flux", 1, 20), ("Uncut Skill Gem", 1, 20),
                    ("Uncut Spirit Gem", 1, 20), ("Greater Orb of Transmutation", 1, None),
                    ("Greater Orb of Augmentation", 1, None), ("Uncut Support Gem", 1, None),
                    ("Uncut Skill Gem", 1, None)]
        for (text, *_), (name, qty, level) in zip(SCREENSHOT, expected):
            with self.subTest(text):
                r = self.read(text)
                self.assertEqual((r.name, r.quantity, r.level, r.kind), (name, qty, level, EXCHANGE))
                self.assertEqual(r.match, EXACT)   # "Of" is only case

    def test_one_x_misreads_are_one(self):
        for prefix in ("1x", "lx", "Ix", "IX", "|x", "1 x", "l×", "tx"):
            with self.subTest(prefix):
                r = self.read(f"{prefix} Divine Orb")
                self.assertEqual((r.name, r.quantity), ("Divine Orb", 1))
                self.assertEqual(r.match, EXACT)

    def test_tx_is_one_in_a_levelled_row(self):
        """The maintainer's sample 6 at 1920x1080: 'tx Uncut Skill Gem (Level 19)'."""
        r = self.read("tx Uncut Skill Gem (Level 19)")
        self.assertEqual((r.name, r.quantity, r.level, r.match), ("Uncut Skill Gem", 1, 19, EXACT))
        self.assertIn("'tx' read as 1x", r.notes)

    def test_quantities(self):
        for text, qty in (("2x Exalted Orb", 2), ("3x Runic Alloy", 3), ("10x Divine Orb", 10),
                          ("IOx Divine Orb", 10), ("lOx Divine Orb", 10), ("Zx Exalted Orb", 2),
                          ("5x Random Currency", 5), ("Exalted Orb", 1)):
            with self.subTest(text):
                self.assertEqual(self.read(text).quantity, qty)

    def test_levels_and_their_misreads(self):
        for text, level, fixed in (("1x Thaumaturgic Flux (Level 20)", 20, False),
                                   ("1x Thaumaturgic Flux (Level 2O)", 20, True),
                                   ("1x Uncut Spirit Gem (LeveI 19)", 19, False),
                                   ("1x Uncut Skill Gem (Leve1 l9)", 19, True),
                                   ("1x Uncut Support Gem (Level 5)", 5, False)):
            with self.subTest(text):
                r = self.read(text)
                self.assertEqual((r.level, r.level_fixed), (level, fixed))
                self.assertFalse(r.level_missing)

    def test_a_missing_level_is_a_range(self):
        for text, levels in (("Uncut Support Gem", (1, 5)), ("Uncut Skill Gem", (1, 20)),
                             ("1x Uncut Spirit Gem", (4, 20)), ("Thaumaturgic Flux", (8, 20))):
            with self.subTest(text):
                r = self.read(text)
                self.assertTrue(r.level_missing)
                self.assertEqual(r.levels, levels)
                self.assertIsNone(r.exchange_name)
                self.assertEqual(len(r.level_names()), levels[1] - levels[0] + 1)

    def test_an_impossible_level_counts_as_unread(self):
        r = self.read("1x Uncut Support Gem (Level 20)")   # support gems go to 5
        self.assertTrue(r.level_missing)

    def test_exchange_names_of_levelled_rewards(self):
        r = self.read("1x Uncut Skill Gem (Level 20)")
        self.assertEqual(r.exchange_name, "Uncut Skill Gem (Level 20)")
        ids = ExchangeIds.from_file()
        self.assertEqual(ids.find(r.exchange_name), "Metadata/Items/Gems/SkillGemUncut20")
        flux = self.read("lx Thaumaturgic Flux (Level 20)")
        self.assertEqual(ids.find(flux.exchange_name),
                         "Metadata/Items/Currency/CurrencySetKalguuranSkillGemLevel20")

    def test_every_exchange_kind_from_the_reward_list(self):
        for text in ("1x Greater Orb of Transmutation", "Exalted Orb", "2x Divine Orb",
                     "Perfect Chaos Orb", "Blazing Flux", "Perfect Flux", "Runic Alloy",
                     "2x Runic Alloy", "Celestial Alloy", "The Runefather's Alloy",
                     "Lesser Body Rune", "Greater Ward Rune", "Warding Rune of Courage",
                     "Ancient Rune of Animosity", "Rune of Foundations", "Aldur's Legacy",
                     "Aldur's Saga", "Medved's Saga", "Vorana's Saga"):
            with self.subTest(text):
                r = self.read(text)
                self.assertIsNotNone(r, text)
                self.assertEqual((r.kind, r.match), (EXCHANGE, EXACT))

    def test_rewards_not_on_the_exchange(self):
        for text, name in (("Unique Body Armour", "Unique Body Armour"),
                           ("Unique Sword", "Unique Sword"),
                           ("1x Unique Talisman", "Unique Talisman"),
                           ("Rare Unique Item", "Rare Unique Item"),
                           ("Very Rare Unique item", "Very Rare Unique Item"),
                           ("5x Random Currency", "Random Currency"),
                           ("Verisium Pile", "Verisium Pile"),
                           ("Medved's Boon", "Medved's Boon"),
                           ("Bitter Dead (level 20)", "Bitter Dead"),
                           ("Verisium Manifestations (level 20)", "Verisium Manifestations"),
                           ("Animus Exchange", "Animus Exchange")):
            with self.subTest(text):
                r = self.read(text)
                self.assertIsNotNone(r, text)
                self.assertEqual((r.name, r.kind), (name, NOT_ON_EXCHANGE))
                self.assertIsNone(r.exchange_name)

    def test_random_uniques_by_class(self):
        """The maintainer's sample (2026-12-15): 'Unique Gloves' read as 'Unique Cloves' found
        its class; an unlisted class is still a random unique, as a close read."""
        for text, name, how in (("Unique Helmet", "Unique Helmet", EXACT),
                                ("Unique Cloves", "Unique Gloves", CLOSE),
                                ("Unique Body Armour", "Unique Body Armour", EXACT),
                                ("Unique Trinket", "Unique Trinket", CLOSE)):
            r = self.read(text)
            self.assertEqual((r.name, r.kind, r.match), (name, NOT_ON_EXCHANGE, how), text)

    def test_an_unknown_gem_with_a_level_is_taken_as_a_gem(self):
        r = self.read("Frost Wall (level 20)")
        self.assertEqual((r.name, r.kind, r.level), ("Frost Wall", NOT_ON_EXCHANGE, 20))

    def test_misread_letters_still_match(self):
        for text, name, how in (("lx Greater Orb of Transrnutation", "Greater Orb of Transmutation", CLOSE),
                                ("Uncut Skil Gem (Level 20)", "Uncut Skill Gem", CLOSE),
                                ("lx Greater 0rb of Augmentation", "Greater Orb of Augmentation", CLOSE),
                                ("Ancient Rune of Anirnosity", "Ancient Rune of Animosity", CLOSE)):
            with self.subTest(text):
                r = self.read(text)
                self.assertEqual(r.name, name)
                self.assertEqual(r.match, how)
                self.assertTrue(any("matched" in n for n in r.notes))

    def test_a_poor_read_is_weak(self):
        r = self.read("Thamaturgc Fiux")
        self.assertEqual((r.name, r.match), ("Thaumaturgic Flux", WEAK))

    def test_noise_reads_as_nothing(self):
        for text in ("C0'Öimt'0P.6", "Rvy.eskaee CoÖimtJ0Y.4", "leilælrJ", "Olii&fdi,", "6",
                     "Runeshape Combinations", "", "lx", "Place Explosives & Activate the Detonator",
                     "Map Objectives", "Mana 754/754"):
            with self.subTest(text):
                self.assertIsNone(self.read(text))

    def test_a_stray_mark_after_the_level_is_dropped(self):
        r = self.read("IX Uncut Skill Gem (Level 20) 6")
        self.assertEqual((r.name, r.level), ("Uncut Skill Gem", 20))


    def test_a_stray_mark_after_a_name_without_level_is_dropped(self):
        """The screenshot at 2x (a 200 % screen): 'lx Greater Orb of Augmentation O.'."""
        r = self.read("lx Greater Orb of Augmentation O.")
        self.assertEqual((r.name, r.match, r.tail_words), ("Greater Orb of Augmentation", EXACT, 1))
        r = self.read("Uncut Skill Gem <")
        self.assertEqual((r.name, r.match, r.tail_words), ("Uncut Skill Gem", EXACT, 1))
        self.assertEqual(self.read("Exalted Orb").tail_words, 0)


class PanelTests(unittest.TestCase):
    def test_the_screenshot_panel(self):
        panel = find_panel(lines(SCREENSHOT), CATALOGUE)
        self.assertIsNotNone(panel)
        self.assertEqual([r.reading.name for r in panel.rows],
                         ["Thaumaturgic Flux", "Uncut Skill Gem", "Uncut Spirit Gem",
                          "Greater Orb of Transmutation", "Greater Orb of Augmentation",
                          "Uncut Support Gem", "Uncut Skill Gem"])
        self.assertAlmostEqual(panel.right, 406.5, delta=1)
        self.assertAlmostEqual(panel.text_height, 14, delta=1)

    def test_the_screenshot_on_a_200_percent_screen(self):
        """The app's read of the screenshot at 2x (2026-12-15): a stray "O." after a row
        without a level, a "<" after a level; all seven rows in one column."""
        words = lambda *ws: tuple(ws)
        rows = [
            ("Ruweskaee", 314, 185, 107, 31),
            ("IX Thaumaturgic Flux (Level 20)", 413, 304, 401, 30),
            ("IX Uncut Skill Gem (Level 20) <", 446, 427, 414, 29,
             words(("IX", 446, 26), ("Uncut", 482, 76), ("Skill", 566, 56), ("Gem", 630, 56),
                   ("(Level", 694, 76), ("20)", 778, 36), ("<", 846, 14))),
            ("lx Uncut Spirit Gem (Level 20)", 431, 550, 383, 29),
            ("IX Greater Orb of Transmutation", 397, 616, 416, 24),
            ("lx Greater Orb of Augmentation O.", 406, 687, 449, 31,
             words(("lx", 406, 22), ("Greater", 438, 96), ("Orb", 544, 46), ("of", 600, 24),
                   ("Augmentation", 634, 180), ("O.", 832, 23))),
            ("Uncut Support Gem", 560, 761, 253, 28),
            ("Uncut Skill Gem", 608, 831, 205, 24),
            ("1/1", 283, 1242, 26, 26),
        ]
        panel = find_panel(lines(rows), CATALOGUE)
        self.assertIsNotNone(panel)
        self.assertEqual(len(panel.rows), 7)
        self.assertTrue(all(r.reading is not None for r in panel.rows))

    def test_the_2x_read_with_its_garbage(self):
        panel = find_panel(lines(SCREENSHOT_2X), CATALOGUE)
        self.assertEqual(len(panel.rows), 7)
        self.assertTrue(all(r.reading is not None for r in panel.rows))

    def test_any_scale_finds_the_same_rows(self):
        for scale in (0.75, 1.32, 2.0, 2.64):   # 1080p, 1440p, 4K-like
            with self.subTest(scale=scale):
                scaled = [(t, x * scale, y * scale, w * scale, h * scale)
                          for t, x, y, w, h in SCREENSHOT]
                self.assertEqual(len(find_panel(lines(scaled), CATALOGUE).rows), 7)

    def test_every_row_below_or_above_the_matches_gets_a_label(self):
        """The maintainer's panel of 2026-12-16 lost its rows under the last match (1.0.1.50):
        lines in the column past the first or last match are rows too, "not read" when they match
        nothing, while they keep the rows' spacing; a line far below isn't."""
        rows = [("Unreadable Reward Text", 150, 100, 257, 15),
                ("1x Greater Orb of Transmutation", 200, 147, 207, 15),
                ("1x Greater Orb of Augmentation", 200, 194, 207, 15),
                ("Something Else Entirely", 180, 241, 227, 15),
                ("Another Unknown Reward", 185, 288, 222, 15),
                ("Far Below The Panel Text", 190, 600, 217, 15),
                ("Not In The Column Text", 120, 335, 180, 15)]
        panel = find_panel(lines(rows), CATALOGUE)
        self.assertEqual([r.line.text for r in panel.rows],
                         [r[0] for r in rows[:5]])
        self.assertEqual([r.reading is None for r in panel.rows],
                         [True, False, False, True, True])
        value = unpriced(panel.rows[4])
        self.assertEqual((value.text, value.colour), ("not read", NONE))
        self.assertEqual(value.reasons, ["Not read: 'Another Unknown Reward' matched no reward."])

    def test_an_unreadable_row_in_the_column_is_kept_as_unread(self):
        rows = list(SCREENSHOT)
        rows[3] = ("lx Grcatcr Orh ot Trnnsmulalion", 199, 308, 207, 12)
        panel = find_panel(lines(rows), CATALOGUE)
        self.assertEqual(len(panel.rows), 7)
        self.assertIsNone(panel.rows[3].reading)
        self.assertEqual(unpriced(panel.rows[3]).text, "not read")

    def test_one_row_is_not_a_panel(self):
        self.assertIsNone(find_panel(lines(SCREENSHOT[:1]), CATALOGUE))

    def test_one_row_on_the_panels_paper_is_a_panel(self):
        """1.0.15.42: a remnant with one reward showed no price. One line counts only on the
        panel's paper (tests/test_screen_capture.py looks at real paper)."""
        for text, row in (("1x Orb of Alchemy", ("Orb of Alchemy", 1)),
                          ("Unique Helmet", ("Unique Helmet", 1))):
            one = lines([(text, 290, 196, 116, 15)])
            self.assertIsNone(find_panel(one, CATALOGUE))
            self.assertIsNone(find_panel(one, CATALOGUE, lambda *a: False))
            panel = find_panel(one, CATALOGUE, lambda *a: True)
            self.assertEqual([(r.reading.name, r.reading.quantity) for r in panel.rows], [row])

    def test_two_rows_with_one_misread_keep_the_other(self):
        """1.0.15.42: one misread took both prices away. The unread row says so."""
        for bad in (0, 1):
            texts = ["2x Runic Alloy", "1x Orb of Alchemy"]
            texts[bad] = "7x 0rhnf Alcbqmy"
            rows = lines([(texts[0], 290, 160, 116, 15), (texts[1], 290, 196, 116, 15)])
            self.assertIsNone(find_panel(rows, CATALOGUE))
            panel = find_panel(rows, CATALOGUE, lambda *a: True)
            self.assertEqual([r.reading is None for r in panel.rows], [bad == 0, bad == 1])

    def test_text_off_the_paper_never_joins_a_short_panel(self):
        rows = lines([("2x Runic Alloy", 290, 160, 116, 15), ("1x Orb of Alchemy", 290, 196, 116, 15)])
        panel = find_panel(rows, CATALOGUE, lambda right, middle, h: middle < 180)
        self.assertEqual(len(panel.rows), 2)               # two that line up: as before
        rows = lines([("2x Runic Alloy", 290, 160, 116, 15), ("Some other words", 290, 196, 116, 15)])
        panel = find_panel(rows, CATALOGUE, lambda right, middle, h: middle < 180)
        self.assertEqual(len(panel.rows), 1)
        self.assertIsNone(find_panel(lines([("Some other words", 290, 196, 116, 15)]), CATALOGUE,
                                     lambda *a: True))    # no known reward: no panel

    def test_two_readings_keep_each_rows_better_one(self):
        first = find_panel(lines([("Greater Orb of Transmutation", 222, 124, 184, 12),
                                  ("1x Mind Rune", 321, 232, 85, 12)]), CATALOGUE)
        second = find_panel(lines([("3x Greater Orb of Transmutation", 204, 124, 202, 12),
                                   ("lx Ward Rune", 320, 196, 86, 12),
                                   ("Mind Rnne", 335, 232, 71, 12)]), CATALOGUE)
        for a, b in ((first, second), (second, first)):
            both = merged(a, b)
            self.assertEqual([(r.reading.name, r.reading.quantity) for r in both.rows],
                             [("Greater Orb of Transmutation", 3), ("Ward Rune", 1),
                              ("Mind Rune", 1)])
        self.assertIs(merged(None, second), second)
        self.assertIs(merged(first, None), first)
        self.assertIsNone(merged(None, None))

    def test_rewards_not_lined_up_are_not_a_panel(self):
        scattered = [("Divine Orb", 900, 300, 80, 15), ("Exalted Orb", 1200, 520, 85, 15),
                     ("Chaos Orb", 640, 700, 70, 15)]
        self.assertIsNone(find_panel(lines(scattered), CATALOGUE))

    def test_no_text_no_panel(self):
        self.assertIsNone(find_panel([], CATALOGUE))
        self.assertIsNone(find_panel(lines([("Mana 754/754", 1300, 620, 90, 14)]), CATALOGUE))

    def test_two_columns_take_the_longer(self):
        other = [("Divine Orb", 1100, 152, 80, 15), ("Exalted Orb", 1100, 214, 80, 15)]
        panel = find_panel(lines(SCREENSHOT + other), CATALOGUE)
        self.assertEqual(len(panel.rows), 7)

    def test_the_rows_box(self):
        panel = find_panel(lines(SCREENSHOT), CATALOGUE)
        left, top, right, bottom = panel.box(SETTINGS.layout)
        self.assertLess(left, 60)     # the parchment starts about x = 38
        self.assertLess(top, 152)
        self.assertGreater(bottom, 428)
        self.assertGreater(right, 406)


def table(rates=None, reliable=None) -> PriceTable:
    rates = rates or {"Exalted Orb": 400.0, "Chaos Orb": 40.0}
    return PriceTable("currency-exchange", "League", "cx", "Divine Orb", rates, {}, 0.0,
                      etag="0", reliable=frozenset(reliable if reliable is not None else rates))


CONFIG = PricingConfig.from_file()
RULES = Rules.from_settings(SETTINGS.confidence, CONFIG)
LOTS = 100   # traded in the hour: green (from 50; yellow from 10)


def quote(div, volume=LOTS, hours=0.5, **kw) -> Quote:
    return Quote(div, volume, volume < CONFIG.low_volume_units, hours * 3600, **kw)


class ValueTests(unittest.TestCase):
    def setUp(self):
        self.panel = find_panel(lines(SCREENSHOT), CATALOGUE)
        self.rows = self.panel.rows

    def value(self, row, quotes, t=None):
        return priced(row, quotes, t or table(), CONFIG, RULES)

    def test_a_sure_read_and_a_good_market_are_green(self):
        v = self.value(self.rows[1], [quote(0.5)])   # Uncut Skill Gem (Level 20)
        self.assertEqual(v.colour, GOOD)
        self.assertEqual(v.text, "20 c")               # under 1 div: chaos
        self.assertEqual(v.money, ["= 200 ex"])

    def test_a_missing_level_is_level_unknown_in_red(self):
        """The maintainer's decision (2026-12-15, second round): no source says how such a
        reward's level is decided, so "level ?" in red, no total, the range only in the
        hover text."""
        row = self.rows[6]   # "Uncut Skill Gem": no level
        for quotes in ([quote(0.01), quote(0.5)], [quote(0.3)]):
            with self.subTest(len(quotes)):
                v = self.value(row, quotes)
                self.assertEqual((v.text, v.colour, v.low), ("level ?", BAD, None))
                self.assertTrue(any("doesn't show the level" in r for r in v.reasons))
                self.assertFalse(any("level isn't shown" in r for r in v.reasons))   # once
        v = self.value(row, [quote(0.002), quote(0.05), quote(0.5)])
        self.assertEqual(v.unknown, (0.002, 0.5))
        self.assertEqual(v.money, ["Levels that traded (3): 0.8 ex – 20 c."])
        support = self.value(self.rows[5], [quote(0.0019), quote(0.0525)])
        self.assertEqual(support.text, "level ?")
        self.assertIn("1–5", " ".join(support.reasons))

    def test_confidence_counts_the_volume_of_every_market(self):
        """1.0.1.33: the labels use the price check's shared exchange price (every market,
        volume-weighted) and its total volume across the markets: 30 traded against Divine
        and 30 against Exalted is 60 in the hour, green (50 / 10); 30 alone is yellow."""
        from tests.test_exchange_median import BASES, DIV, EX, ITEM, table as cx_table
        from tests.test_exchange_rates import market
        from windhover.pricing.prices import PriceResult
        both = cx_table(BASES + [market(ITEM, DIV, 30, 3), market(ITEM, EX, 30, 1200)])
        one = cx_table(BASES + [market(ITEM, DIV, 30, 3)])
        for t, traded, colour in ((both, 60, GOOD), (one, 30, WARN)):
            with self.subTest(traded):
                q = Quote.from_result(PriceResult(t.by_id[ITEM], t, 1800, False), t)
                self.assertEqual(q.volume_units, traded)
                self.assertAlmostEqual(q.value, t.by_id[ITEM].value)   # the shared price
                v = self.value(self.rows[1], [q], t)
                self.assertEqual(v.colour, colour)
        q = Quote.from_result(PriceResult(both.by_id[ITEM], both, 1800, False), both)
        self.assertIn("60 traded in that hour across 2 markets.",
                      self.value(self.rows[1], [q], both).reasons)

    def test_the_weaker_colour_wins(self):
        thin = self.value(self.rows[1], [quote(0.5, volume=18)])   # Cyclonic Alloy's 18
        self.assertEqual(thin.colour, WARN)
        very_thin = self.value(self.rows[1], [quote(0.5, volume=1)])
        self.assertEqual(very_thin.colour, BAD)
        old = self.value(self.rows[1], [quote(0.5, hours=20)])
        self.assertEqual(old.colour, BAD)
        oldish = self.value(self.rows[1], [quote(0.5, hours=5)])
        self.assertEqual(oldish.colour, WARN)
        unverified = self.value(self.rows[1], [quote(0.5, verified=False)])
        self.assertEqual(unverified.colour, WARN)
        stale = self.value(self.rows[1], [quote(0.5, stale=True)])
        self.assertEqual(stale.colour, WARN)
        # a fresh league: the hour is measured in exalted, the Divine Orb market is thin
        exalted = PriceTable("currency-exchange", "League", "cx", "Exalted Orb",
                             {"Chaos Orb": 0.1, "Divine Orb": 1 / 400}, {}, 0.0, etag="0",
                             reliable=frozenset({"Chaos Orb"}))
        no_divine = self.value(self.rows[1], [quote(200)], exalted)
        self.assertEqual(no_divine.colour, WARN)
        self.assertTrue(any("No reliable Divine" in r for r in no_divine.reasons))

    def test_a_close_read_is_at_most_yellow(self):
        row = find_panel(lines([("lx Greater Orb of Transrnutation", 199, 308, 207, 12),
                                ("lx Greater Orb Of Augmentation", 203, 344, 203, 15)]),
                         CATALOGUE).rows[0]
        self.assertEqual(self.value(row, [quote(0.001)]).colour, WARN)

    def test_a_quantity_not_read_surely_is_at_most_yellow_and_says_so(self):
        """1.0.15.42: "3x" was lost beside a rune icon, or read as "sx" and taken for 5x, and
        the total looked sure. "lx" for 1x is this font's ordinary misread."""
        cases = [("Greater Orb of Transmutation", 1, "wasn't read: priced as 1"),
                 ("sx Greater Orb of Transmutation", 5, "read poorly: taken as 5"),
                 ("3x Greater Orb of Transmutation", 3, ""), ("lx Ward Rune", 1, "")]
        for text, quantity, words in cases:
            with self.subTest(text):
                row = Row(OcrLine(text, 0, 0, 200, 14), CATALOGUE.read(text))
                self.assertEqual(row.reading.quantity, quantity)
                self.assertEqual(row.reading.sure, not words)
                v = self.value(row, [quote(0.01)])
                self.assertEqual(v.colour, WARN if words else GOOD)
                self.assertIn(words, " ".join(v.reasons))
        self.assertFalse(CATALOGUE.read("Uncut Skill Gem").quantity_missing)   # never "1x"

    def test_a_quantity_multiplies(self):
        row = find_panel(lines([("3x Exalted Orb", 199, 308, 100, 14),
                                ("2x Divine Orb", 199, 344, 100, 14)]), CATALOGUE).rows
        three = self.value(row[0], [quote(1 / 400)])
        self.assertAlmostEqual(three.low, 3 / 400)
        self.assertEqual(three.text, "3 ex")
        self.assertEqual(three.money[0], "1 ex each × 3 = 3 ex")

    def test_not_on_exchange_is_grey_and_never_best(self):
        row = find_panel(lines([("Unique Body Armour", 199, 308, 130, 14),
                                ("Exalted Orb", 229, 344, 100, 14)]), CATALOGUE).rows[0]
        v = self.value(row, [])
        self.assertEqual((v.text, v.colour, v.low), ("not on exchange", NONE, None))
        self.assertFalse(mark_best([v]))

    def test_no_recent_trade(self):
        v = self.value(self.rows[0], [])
        self.assertEqual((v.text, v.colour), ("no price", NONE))

    def test_the_best_row_has_the_highest_total(self):
        values = [self.value(self.rows[0], [quote(0.2)]), self.value(self.rows[1], [quote(0.5)]),
                  self.value(self.rows[3], [quote(0.001)])]
        self.assertEqual(mark_best(values), [values[1]])
        self.assertEqual([v.best for v in values], [False, True, False])

    def test_a_row_without_its_level_is_never_best(self):
        unknown = self.value(self.rows[6], [quote(3.0), quote(5.0)])   # dearer than any
        single = self.value(self.rows[1], [quote(0.5)])
        cheap = self.value(self.rows[3], [quote(0.001)])
        self.assertEqual(mark_best([unknown, single, cheap]), [single])
        self.assertEqual(mark_best([unknown]), [])

    def test_every_price_is_shown_as_the_price_window_shows_it(self):
        """1.0.15.44 (the maintainer's request): each price in the currency the price window
        picks for it (under 1 chaos in exalted, from 1 divine in divine, else chaos), with
        its numbers; before, one unit for the whole panel, exalted or divine only."""
        from windhover.pricing import money
        from windhover.ui.price_view import ExchangeView, fill_exchange
        for t in (table(), table({"Exalted Orb": 400.0, "Chaos Orb": 40.0}, ["Exalted Orb"])):
            for div in (0.0001, 0.00114, 0.0055, 0.0251, 0.35, 0.99, 1.0, 2.04, 31.0, 150.0):
                with self.subTest(div=div, reliable=sorted(t.reliable)):
                    ex = ExchangeView("x", None)
                    fill_exchange(ex, PriceResult(ItemPrice("x", div, 100.0, False), t, 1800.0,
                                                  False), t, CONFIG, 0.0)
                    v = self.value(self.rows[1], [quote(div)], t)
                    self.assertEqual(v.text, ex.unit_price)
                    self.assertEqual(v.text, money.show(div, t, CONFIG))

    def test_a_masterwork_rune_is_in_chaos_beside_exalted_and_divine_rows(self):
        """The maintainer's example: 140 ex is 14 c here (10 ex per chaos)."""
        values = [self.value(self.rows[0], [quote(140 / 400)]),
                  self.value(self.rows[1], [quote(2.0)]),
                  self.value(self.rows[3], [quote(2.2 / 400)])]
        self.assertEqual([v.text for v in values], ["14 c", "2.0 div", "2.2 ex"])
        # the hover text has it in exalted too, so rows in two currencies can be compared
        self.assertEqual([v.money for v in values], [["= 140 ex"], ["= 800 ex"], []])

    def test_without_a_reliable_divine_rate_it_is_chaos_and_exalted(self):
        exalted = PriceTable("currency-exchange", "League", "cx", "Exalted Orb",
                             {"Chaos Orb": 0.1, "Divine Orb": 1 / 400}, {}, 0.0, etag="0",
                             reliable=frozenset({"Chaos Orb"}))
        self.assertEqual(self.value(self.rows[1], [quote(800)], exalted).text, "80 c")
        self.assertEqual(self.value(self.rows[1], [quote(4)], exalted).text, "4 ex")

    def test_best_goes_by_the_total_not_the_price_of_one(self):
        """The maintainer's words: 3 × 2 beats 1 × 5."""
        rows = find_panel(lines([("3x Ward Rune", 199, 308, 150, 14),
                                 ("1x Greater Orb of Transmutation", 109, 344, 240, 14)]),
                          CATALOGUE).rows
        three, one = (self.value(rows[0], [quote(2 / 400)]),
                      self.value(rows[1], [quote(5 / 400)]))
        self.assertEqual(mark_best([three, one]), [three])
        self.assertEqual((three.text, three.each_text), ("6 ex", "2 each"))
        self.assertEqual((one.text, one.each_text), ("5 ex", ""))

    def test_rewards_worth_the_same_are_both_best(self):
        """1.0.15.48 (the maintainer's request: both or neither): the same total, or one that
        reads the same ("20 c" and 20.1)."""
        for other in (0.5, 0.5025):
            with self.subTest(other):
                values = [self.value(self.rows[1], [quote(0.5)]),
                          self.value(self.rows[2], [quote(other)]),
                          self.value(self.rows[3], [quote(0.001)])]
                self.assertEqual(values[0].text, values[1].text)
                mark_best(values)
                self.assertEqual([v.best for v in values], [True, True, False])

    def test_no_best_without_a_choice(self):
        """One reward, or all worth the same."""
        one, same = (self.value(self.rows[k], [quote(0.5)]) for k in (1, 2))
        self.assertEqual(mark_best([one]), [])
        self.assertEqual(mark_best([one, same]), [])
        self.assertFalse(one.best or same.best)

    def test_why_it_is_yellow_or_red_is_said_first(self):
        """The hover text's first line (1.0.15.48); a green price has none."""
        sure = self.value(self.rows[1], [quote(0.5)])
        self.assertEqual((sure.why, sure.hover_lines()[0]), ([], "= 200 ex"))
        for kw, first in ((dict(volume=18), "Yellow: Thin market: under 50 traded in that hour."),
                          (dict(hours=5), "Yellow: The price is from 5 h ago."),
                          (dict(volume=1), "Red: Very thin market: under 10 traded in that "
                                           "hour, the price may be far off. Never marked best."),
                          (dict(hours=20), "Red: The price is old: from 20 h ago. "
                                           "Never marked best.")):
            with self.subTest(kw):
                lines_ = self.value(self.rows[1], [quote(0.5, **kw)]).hover_lines()
                self.assertEqual(lines_[0], first)
                self.assertEqual(sum("market" in s or "The price is" in s for s in lines_), 1)
        misread = find_panel(lines([("3x Greater Orb of Transrnutation", 199, 308, 207, 12),
                                    ("lx Greater Orb Of Augmentation", 203, 344, 203, 15)]),
                             CATALOGUE).rows[0]
        self.assertIn("read with small differences", self.value(misread, [quote(0.5)])
                      .hover_lines()[0])

    def test_traded_in_the_hour(self):
        """The labels' own rule (the maintainer's decision of 2026-12-15; the price window keeps
        its own): green from 50 traded, yellow from 10 ("thin market"), red under 10."""
        for traded, colour in ((50, GOOD), (200, GOOD), (49, WARN), (10, WARN), (9, BAD),
                               (1, BAD)):
            with self.subTest(traded):
                v = self.value(self.rows[1], [quote(0.5, volume=traded)])
                self.assertEqual(v.colour, colour)
        thin = self.value(self.rows[1], [quote(0.5, volume=18)])
        self.assertIn("Thin market: under 50 traded in that hour.", thin.reasons)
        none = self.value(self.rows[1], [Quote(0.5, None, True, 1800)])   # volume unknown
        self.assertEqual(none.colour, BAD)
        close = find_panel(lines([("lx Greater Orb of Transrnutation", 199, 308, 207, 12),
                                  ("lx Greater Orb Of Augmentation", 203, 344, 203, 15)]),
                           CATALOGUE).rows[0]
        self.assertEqual(self.value(close, [quote(0.5, volume=500)]).colour, WARN)   # weaker

    def test_a_red_row_is_never_best(self):
        values = [self.value(self.rows[1], [quote(0.5, volume=1)]),
                  self.value(self.rows[3], [quote(0.001)])]
        self.assertEqual(mark_best(values), [values[1]])
        self.assertEqual(values[0].colour, BAD)
        self.assertEqual(mark_best([values[0]]), [])

    def test_a_yellow_row_is_best_only_when_no_green_row_is_worth_more(self):
        yellow = self.value(self.rows[1], [quote(0.5, volume=18)])
        green_less = self.value(self.rows[2], [quote(0.3)])
        self.assertEqual(mark_best([yellow, green_less]), [yellow])
        green_more = self.value(self.rows[2], [quote(0.8)])
        self.assertEqual(mark_best([yellow, green_more]), [green_more])

    def test_quote_from_a_price_result(self):
        latest = table()
        result = PriceResult(ItemPrice("x", 0.5, 300.0, False), latest, 1800.0, False)
        q = Quote.from_result(result, latest)
        self.assertEqual((q.value, q.volume_units, q.age_seconds), (0.5, 300.0, 1800.0))


if __name__ == "__main__":
    unittest.main()
