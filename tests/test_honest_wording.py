"""What the app and the README say about GGG's rules (1.0.1.37, the audit of 2026-12-16; the
calm wording of 1.0.1.54, the maintainer's decision of 2026-12-16).

Every place a player reads about it gives the same calm facts: the tool acts only on a key
press or click, one action per press, no automated gameplay, the trade site's rate limits
kept, the trade site's own search like other price-check tools, and no official endorsement by
GGG. None promises that the tool keeps within GGG's rules, and none uses "at your own risk"
wording (every overlay is in the same position).
"""
import inspect
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CALM = ("only acts when you press a key or click: one action per key press, no automated "
        "gameplay, and it keeps to the trade site's rate limits. Like other price-check tools, "
        "it uses the trade site's own search. As with every third-party tool, GGG doesn't "
        "officially endorse it.")

FORBIDDEN = (
    # the overpromise
    r"stays? within (?:Grinding Gear Games'|GGG's) (?:Terms|rules)",
    r"staying within (?:Grinding Gear Games'|GGG's) (?:Terms|rules)",
    r"keeps? (?:to|within) (?:Grinding Gear Games'|GGG's) (?:Terms|rules)",
    r"(?:allowed|approved|permitted) by (?:Grinding Gear Games|GGG)",
    r"built around (?:Grinding Gear Games'|GGG's) rules",
    r"(?:is|are) (?:100 ?% )?safe to use",
    r"never reads the screen",
    # the heavy risk wording
    r"own risk",
    r"no tool can promise",
    r"GGG approves no",
    r"can change its position",
)


def flat(text: str) -> str:
    """The text as a player reads it: tags dropped, every run of spaces and line breaks one
    space (the README wraps its lines)."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text))


class HonestWordingTests(unittest.TestCase):
    def setUp(self):
        self.readme = flat((ROOT / "README.md").read_text(encoding="utf-8"))

    def player_texts(self):
        from windhover.ui import first_setup
        from windhover.ui.pages import reads
        texts = {"README": self.readme, "the note": reads.TRADE_SITE_NOTE,
                 "setup WHAT": first_setup.WHAT, "setup RULES": first_setup.RULES,
                 "About": inspect.getsource(__import__("windhover.ui.pages.about",
                                                       fromlist=["x"]))}
        for _part, rows in reads.READS:
            for title, _v, _a, text in rows:
                texts[f"reads {title}"] = text
        for title, text in reads.SUMMARIES.items():
            texts[f"reads summary {title}"] = text
        return {name: flat(text) for name, text in texts.items()}

    def test_the_readme_says_it_calmly(self):
        self.assertIn("Windhover " + CALM, self.readme)
        self.assertIn("isn't an official, documented API", self.readme)
        self.assertIn("sends no login cookie", self.readme)

    def test_no_overpromise_and_no_own_risk_wording_anywhere(self):
        for name, text in self.player_texts().items():
            for pattern in FORBIDDEN:
                with self.subTest(where=name, pattern=pattern):
                    self.assertIsNone(re.search(pattern, text, re.IGNORECASE))
        self.assertIn("One picture of the game window, only for the Ritual and Runeshape prices.", self.readme)

    def test_the_pages_carry_the_same_note(self):
        from windhover import APP_NAME
        from windhover.ui import first_setup
        from windhover.ui.pages import about, reads
        note = reads.TRADE_SITE_NOTE
        self.assertEqual(note, f"{APP_NAME} {CALM}")
        self.assertIn("TRADE_SITE_NOTE", inspect.getsource(about.AboutPage))
        self.assertIn("TRADE_SITE_NOTE", inspect.getsource(first_setup))
        network = next(text for _part, rows in reads.READS for title, _v, _a, text in rows
                       if title == "Network")
        self.assertIn(note, network)
        self.assertIn("isn't one of GGG's documented APIs", network)
        self.assertIn("no login cookie", network)
        self.assertIn("not an official API", reads.SUMMARIES["Network"])

    def test_the_setup_no_longer_says_it_never_reads_the_screen(self):
        from windhover.ui import first_setup
        self.assertNotIn("network traffic or your screen", first_setup.RULES)
        self.assertIn("takes one picture of the game window on a press of the price key with no "
                      "item under the mouse", first_setup.RULES)

    def reads(self, title: str) -> str:
        """An entry as a player reads it: its verdict, summary and full text."""
        from windhover.ui.pages import reads
        return flat(" ".join(f"{verdict} {reads.SUMMARIES.get(title, '')} {text}"
                             for _part, rows in reads.READS
                             for what, verdict, _a, text in rows if what == title))

    def test_the_reads_page_names_what_happens_by_itself(self):
        """Review finding IA-4: the page said nothing happens without a click, while the
        update check is on by default."""
        from windhover.config.settings import Settings
        from windhover.ui import first_setup
        from windhover.ui.pages import about, reads
        self.assertTrue(Settings().update_check_periodic)     # the defaults the texts describe
        self.assertTrue(Settings().update_check_daily)
        network = self.reads("Network")
        for wrong in ("Only on your press or click", "Only right after your press",
                      "nothing else in the background", "if you tick it"):
            self.assertNotIn(wrong, network)
        self.assertIn("update check", dict((g[0], g[1]) for g in reads.GLANCE)["Network"])
        self.assertIn("every 10 minutes", reads.SUMMARIES["Network"])
        self.assertIn("looks for a new version", first_setup.RULES)
        self.assertNotIn("nothing is checked but on the click", inspect.getsource(about))

    def test_the_reads_page_names_the_trade_pacing_in_use(self):
        from windhover.config.settings import Settings
        self.assertEqual(Settings().trade_pacing, "standard")
        network = self.reads("Network")
        self.assertIn("Standard, the normal choice, keeps to the limits the trade site publishes",
                      network)
        self.assertRegex(network, "Careful .{0,60}at most 30 requests in any 10 minutes")

    def test_the_reads_page_names_every_host_of_a_price_check(self):
        """The list of an unidentified unique's pictures comes from RePoE-fork."""
        network = self.reads("Network")
        self.assertNotIn("Price checks contact only GGG's two hosts.", network)
        self.assertNotIn("community data sites, contacted only by this button", network)
        self.assertIn("pictures from repoe-fork.github.io", network)

    def test_the_reads_page_names_the_level_up_names_it_keeps(self):
        log = self.reads("Game log (Client.txt)")
        self.assertNotRegex(log, "other players' names are (not|never) stored")
        self.assertNotIn("is read only when you click", log)
        self.assertIn("names in level-up lines", log)
        self.assertIn("every minute", log)                    # no Client.txt: looked for again

    def test_the_reads_page_names_every_watched_window_and_file(self):
        from windhover.ui import runeshape
        from windhover.ui.pages import reads
        mouse = self.reads("Mouse")
        for window in ("loot window", "costs window", "Runeshape prices"):
            self.assertIn(window, mouse)
        self.assertEqual(runeshape.TICK_MS, 250)
        keyboard = self.reads("Keyboard")                     # 1.0.15.49: any press closes them
        self.assertIn("a copy of every key press and release", keyboard)
        self.assertIn("never shown, stored or logged", keyboard)
        self.assertIn("movement in it is thrown away at once", mouse)
        self.assertIn("sends the tool every key", reads.SUMMARIES["Keyboard"])
        self.assertNotIn("Esc", keyboard)
        self.assertNotIn("×", mouse)
        written = self.reads("Clipboard (written)")
        self.assertIn("Unknown areas", written)
        files = self.reads("Files written")
        for name in ("settings.full.json", "userdata/cache/regex_engine", ".prev.json",
                     "userdata/pob", "ocr_debug"):
            self.assertIn(name, files)

    def test_the_reads_page_says_which_part_of_the_screen(self):
        from windhover.ui.pages import reads
        screen = next(text for _part, rows in reads.READS for title, _v, _a, text in rows
                      if title == "Screen")
        self.assertIn("where the Ritual window and the Runeshape panel are", screen)
        self.assertIn("<b>one</b> picture", screen)
        self.assertIn("paper in that same picture is checked", screen)
        self.assertIn("an update never turns them on", screen)
        self.assertIn("never sent anywhere", screen)
        self.assertIn("Save panel pictures", screen)          # the box's name in Settings


if __name__ == "__main__":
    unittest.main()
