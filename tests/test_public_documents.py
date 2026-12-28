"""The documents for contributors: CLAUDE.md, docs/porting.md and the list of known failures.

The private repository has its own CLAUDE.md, which never goes public: the public one's source is
docs/public/CLAUDE-public.md there, and the export puts it in place."""
import re
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import run_all
from tests.test_licence import personal_words
from tests.test_system_parts import SYSTEMS, table
from windhover import system
from windhover.ui.themes import THEMES

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "public" / "CLAUDE-public.md"
"""Only in the private repository."""
FORMS = (ROOT / "docs" / "public" if SOURCE.exists() else ROOT / ".github") / "ISSUE_TEMPLATE"
PRIVATE_MARK = "WINDHOVER-PRIVATE" + "-NOTES"
"""The first line of the private CLAUDE.md holds it (split here, so that this file doesn't)."""


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class ClaudeFileTests(unittest.TestCase):
    def test_the_private_notes_are_only_in_the_private_repository(self):
        notes = ROOT / "CLAUDE.md"
        if SOURCE.exists():
            self.assertIn(PRIVATE_MARK, read(notes).splitlines()[0])
            self.assertNotIn(PRIVATE_MARK, read(SOURCE))
        elif notes.exists():
            self.assertNotIn(PRIVATE_MARK, read(notes))

    def test_the_public_one_is_short_and_true(self):
        text = read(SOURCE if SOURCE.exists() else ROOT / "CLAUDE.md")
        self.assertLess(len(text.splitlines()), 200)
        self.assertEqual(personal_words(text), [])
        self.assertNotRegex(text, r"[A-Z]:\\|Windhover-(?:private|dev|ext)|@\w+\.\w")
        src = ROOT / "src" / "windhover"
        for name in re.findall(r"`([\w/]+(?:/|\.py))`", text):
            with self.subTest(name):
                self.assertTrue(any((base / name).exists() for base in (ROOT, src, src / "system")))
        for part in ("rules.md", "porting.md"):
            self.assertIn(f"docs/{part}", text)


class PortingTableTests(unittest.TestCase):
    """docs/porting.md says for every part what the layer's tables say."""

    def test_every_part_and_its_state(self):
        rows = re.findall(r"^\| `(\w+)`(?:: [^|]+)? \|[^|]+\|([^|]+)\|([^|]+)\|([^|]+)\|",
                          read(ROOT / "docs" / "porting.md"), re.M)
        self.assertEqual({name for name, *_ in rows}, set(system.PARTS))
        for name, *states in rows:
            for folder, state in zip(SYSTEMS, states):
                with self.subTest(part=name, system=folder):
                    if name not in table(folder):
                        self.assertRegex(state, "Missing|ot needed")
                    elif state.strip() == "Missing":   # one ability of a part that is there
                        self.assertGreater(sum(n == name for n, *_ in rows), 1)

    def test_its_links(self):
        for link in re.findall(r"\]\(([^)#]+)\)", read(ROOT / "docs" / "porting.md")):
            if not SOURCE.exists():   # rules.md and CONTRIBUTING.md are only in the public copy
                self.assertTrue((ROOT / "docs" / link).exists(), link)


class IssueFormTests(unittest.TestCase):
    """The public repository's issue forms, whose lists follow the app."""

    @staticmethod
    def options(form: str, field: str) -> list[str]:
        after = read(FORMS / form).split(f"    id: {field}\n")[1].split("      options:\n")[1]
        lines = after.split("    validations:")[0].splitlines()
        return [line.strip().removeprefix("- ").strip('"') for line in lines]

    def test_the_bug_report_knows_every_theme_and_system(self):
        self.assertEqual(self.options("bug_report.yml", "theme"),
                         [*(t.name for t in THEMES.values()), "Don't know"])
        self.assertEqual(self.options("bug_report.yml", "system"), ["Windows", "macOS", "Linux"])

    def test_the_porting_form_has_the_guides_parts(self):
        rows = re.findall(r"^\| `(\w+)`(: [^|]+)? \|", read(ROOT / "docs" / "porting.md"), re.M)
        self.assertEqual(self.options("porting.yml", "part")[:-1],
                         [(name + ability).strip() for name, ability in rows])

    def test_their_links_and_words(self):
        for form in FORMS.glob("*.yml"):
            text = read(form)
            with self.subTest(form.name):
                for page in re.findall(r"/blob/main/([^\s)]+)", text):
                    self.assertIn(page, ("docs/porting.md", "docs/rules.md"))
                self.assertNotIn("\t", text)
                self.assertNotRegex(text, r"[A-Z]:\\Users|Windhover-(?:private|dev|ext)|@\w+\.\w")
        self.assertEqual(len(list(FORMS.glob("*.yml"))), 4)


class KnownFailuresTests(unittest.TestCase):
    def test_every_name_is_a_test(self):
        for name in run_all.known_failures():
            with self.subTest(name):
                module, case, test = name.rsplit(".", 2)
                source = read(ROOT / (module.replace(".", "/") + ".py"))
                self.assertIn(f"class {case}(", source)
                self.assertIn(f"def {test}(", source)

    def test_only_the_known_ones_are_let_through(self):
        def output(*names, end="failures=1"):
            return "\n".join([*(f"FAIL: x ({name})" for name in names), f"FAILED ({end})"])
        known = {"tests.test_a.B.x"}
        for text, fine in ((output("tests.test_a.B.x"), True),
                           (output("tests.test_a.B.x", end="failures=1, skipped=2"), True),
                           (output("tests.test_a.B.y"), False),
                           (output("tests.test_a.B.x", "tests.test_a.B.y", end="failures=2"), False),
                           (output("tests.test_a.B.x", end="failures=1, errors=1"), False),
                           ("Windows fatal exception: access violation", False)):
            with self.subTest(text):
                self.assertIs(run_all.only_known(text, known), fine)


if __name__ == "__main__":
    unittest.main()
