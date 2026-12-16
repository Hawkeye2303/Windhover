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
        self.assertIn("The screen only with the Runeshape option on", self.readme)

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
        self.assertIn("Runeshape option", first_setup.RULES)

    def test_the_reads_page_says_which_part_of_the_screen(self):
        from windhover.ui.pages import reads
        screen = next(text for _part, rows in reads.READS for title, _v, _a, text in rows
                      if title == "Screen")
        self.assertIn("where the Runeshape panel is", screen)
        self.assertIn("<b>one</b> picture", screen)


if __name__ == "__main__":
    unittest.main()
