"""1.0.14.6: a release's notes as About and the update banner show them (`release_notes`):
without the download block and Markdown's marks."""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import APP_NAME, release_notes

BLOCK = (f"**Download: [{APP_NAME}-1.0.15-setup.exe](https://github.com/someone/{APP_NAME}/releases/"
         f"download/v1.0.15/{APP_NAME}-1.0.15-setup.exe)**\n"
         "This is the only file you need: download it, open it and follow the steps. You can "
         "ignore the other files in the list below.\n")
REST = (f"\n{APP_NAME} 1.0.15\n\nThe Regex page is calmer.\n\n## Fixes\n\n"
        "- **Tabs**: `Waystones` and *Items* stay quiet.\n"
        "  - 5 * 3 stays, max_life_x too\n"
        "* See [the guide](https://example.com/a \"b\").\n\n---\n\n\n1. Update from About.\n")


class PlainTests(unittest.TestCase):
    def test_the_block_the_title_and_the_marks_are_gone(self):
        self.assertEqual(release_notes.plain(BLOCK + REST), (
            "The Regex page is calmer.\n\nFixes\n\n"
            "• Tabs: Waystones and Items stay quiet.\n"
            "  • 5 * 3 stays, max_life_x too\n"
            "• See the guide.\n\n1. Update from About."))

    def test_github_sends_windows_line_ends(self):
        notes = BLOCK + REST
        self.assertEqual(release_notes.plain(notes.replace("\n", "\r\n")),
                         release_notes.plain(notes))

    def test_a_block_set_in_two_paragraphs(self):
        self.assertEqual(release_notes.plain(BLOCK.replace("**\n", "**\n\n") + REST),
                         release_notes.plain(BLOCK + REST))

    def test_notes_without_the_block_lose_nothing(self):
        self.assertEqual(release_notes.plain("New things.\n\nDownload: faster now."),
                         "New things.\n\nDownload: faster now.")   # only at the very top
        self.assertEqual(release_notes.plain(f"{APP_NAME} 1.0.15 is calmer."),
                         f"{APP_NAME} 1.0.15 is calmer.")          # a sentence, no title

    def test_nothing_left(self):
        for notes in ("", None, "\n\n", BLOCK, f"## {APP_NAME} 1.0.15\n---\n"):
            with self.subTest(notes=notes):
                self.assertEqual(release_notes.plain(notes), "")
                self.assertEqual(release_notes.first_line(notes), "")


class FirstLineTests(unittest.TestCase):
    def test_the_first_real_line_after_the_block(self):
        self.assertEqual(release_notes.first_line(BLOCK + REST), "The Regex page is calmer.")

    def test_headings_and_marks_are_skipped(self):
        self.assertEqual(release_notes.first_line(BLOCK + "\n## New\n\n- **Setup** first.\n- x"),
                         "Setup first.")


if __name__ == "__main__":
    unittest.main()
