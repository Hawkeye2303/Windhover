"""The licence (MIT since v0.58.1; AGPL-3.0-only before): LICENSE, THIRD_PARTY_NOTICES.md, the
notices in adapted files, the credits in the app, and the regex builder's isolation."""
import hashlib
import re
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import REPOSITORY_URL

ROOT = Path(__file__).resolve().parent.parent
OWNER_URL = REPOSITORY_URL.rsplit("/", 1)[0] + "/"
"""The repository owner's GitHub address: links to the public source copy and the releases
(README) may carry it (1.0.1.45); the account's name stays out of every other text."""
MAINTAINER_NOTES = "CLAUDE.md"
"""Checked when present: the development repository has it, the public source copy doesn't."""


def adapted(path: Path) -> bool:
    """A file whose leading comment says it adapts poe.re code."""
    head = path.read_text(encoding="utf-8").splitlines()[:3]
    return any(line.startswith("#") and "adapted from poe.re" in line.lower() for line in head)

try:
    from PySide6.QtWidgets import QApplication
except ImportError:   # pragma: no cover
    QApplication = None


PERSONAL = {'2126ee32a42735bd', 'b6f8d434a847fb0f', 'f7f468a7418ea2a9'}
"""Personal names and usernames that must not appear, as the first 16 hex digits of the
SHA-256 of the lower-case word: the test doesn't spell out what it guards (v0.61.1)."""


def personal_words(text: str) -> list[str]:
    found = set()
    for word in re.findall(r"[A-Za-z]+", text):
        lower = word.lower()
        candidates = {lower} | {lower[:n] for n in range(4, len(lower))}   # a username with digits after it
        if any(hashlib.sha256(c.encode()).hexdigest()[:16] in PERSONAL for c in candidates):
            found.add(word)
    return sorted(found)

class LicenceFileTests(unittest.TestCase):
    def test_licence_is_mit_with_the_contributors_line(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("MIT License\n\nCopyright (c) 2026 The Windhover "
                                        "contributors\n"))
        self.assertIn("Permission is hereby granted, free of charge", text)
        self.assertIn('THE SOFTWARE IS PROVIDED "AS IS"', text)

    def test_pyproject_names_the_licence(self):
        self.assertIn('license = {text = "MIT"}',
                      (ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_no_agpl_and_no_personal_name_where_the_licence_is_stated(self):
        """v0.58.1 (the maintainer's request): MIT, and no personal name or username in LICENSE,
        pyproject, README, the notices or About."""
        from windhover.ui.pages import about
        texts = {name: (ROOT / name).read_text(encoding="utf-8")
                 for name in ("LICENSE", "pyproject.toml", "README.md",
                              "THIRD_PARTY_NOTICES.md")}
        texts["About"] = about.LICENCE + about.CREDITS + about.WHAT
        for name, text in texts.items():
            for word in ("AGPL", "Affero"):
                self.assertNotIn(word, text, (name, word))
            self.assertEqual(personal_words(text.replace(OWNER_URL, "")), [], name)
        self.assertIn("Copyright (c) 2026 The Windhover contributors", texts["README.md"])
        self.assertIn("Copyright (c) 2026 The Windhover contributors", about.LICENCE)
        notices = texts["THIRD_PARTY_NOTICES.md"]
        for kept in ("Path of Building", "ExileLens", "PySide6", "LGPL", "RePoE-fork",
                     "Grinding Gear Games",
                     "isn't affiliated with or endorsed by Grinding Gear Games"):
            self.assertIn(kept, notices)

    def test_no_personal_name_anywhere_but_the_repository_address(self):
        """v0.61.1 (the maintainer's prompt of 2026-12-10, Part 7): neutral texts everywhere. The
        repository's address (its owner's account) and the old default contact the
        migration replaces are the only places allowed to carry it."""
        allowed = {"src/windhover/__init__.py", "src/windhover/migration.py"}
        found = {}
        files = [ROOT / n for n in ("README.md", "LICENSE", "pyproject.toml",
                                    "THIRD_PARTY_NOTICES.md")]
        if (ROOT / MAINTAINER_NOTES).exists():
            files.append(ROOT / MAINTAINER_NOTES)
        for folder in ("src", "tests", "tools", "docs"):
            files += [p for p in (ROOT / folder).rglob("*")
                      if p.suffix in (".py", ".md", ".toml", ".txt", ".json", ".lua")
                      and "__pycache__" not in p.parts]
        for path in files:
            rel = str(path.relative_to(ROOT)).replace("\\", "/")
            words = personal_words(path.read_text(encoding="utf-8", errors="replace")
                                   .replace(OWNER_URL, ""))
            if words and rel not in allowed:
                found[rel] = words
        self.assertEqual(found, {})

    def test_no_poe_re_code_or_data_is_left(self):
        """v0.58.0: poe.re's code and poe2.re's data were removed; nothing says it adapts
        them and the notices list none of their files."""
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        marked = sorted(str(p.relative_to(ROOT)).replace("\\", "/")
                        for folder in ("src", "tests", "tools")
                        for p in (ROOT / folder).rglob("*.py")
                        if adapted(p))
        self.assertEqual(marked, [])
        self.assertFalse((ROOT / "data" / "poe2re").exists())
        self.assertNotIn("poe.re", notices.lower().replace("data.poe.re", ""))
        listed = re.findall(r"^\| `([^`]+)`", notices, re.MULTILINE)
        for path in listed:
            self.assertTrue((ROOT / path).is_file(), path)

    def test_mit_adapted_files_are_marked_and_listed(self):
        """The PoB comparison (2026-12-07): PoB's headless wrapper and ExileLens's Lua host,
        each with its source, commit, licence, copyright and what changed; both in the
        notices with their licence text. No other file says it adapts PoB or ExileLens."""
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        expected = {
            "src/windhover/pob/lua/headless.lua": ("PathOfBuilding-PoE2", "7d6f530cbdab",
                                                      "David Gowor"),
            "src/windhover/pob/lua_host.py": ("ExileLens", "d606045ddc61", "ExileLens contributors"),
        }
        marked = set()
        for folder in ("src", "tests", "tools"):
            for p in (ROOT / folder).rglob("*"):
                if p.suffix in (".py", ".lua") and p.is_file():
                    head = "\n".join(p.read_text(encoding="utf-8").splitlines()[:3])
                    if "Adapted from Path of Building" in head or "Adapted from ExileLens" in head:
                        marked.add(str(p.relative_to(ROOT)).replace("\\", "/"))
        self.assertEqual(marked, set(expected))
        for path, parts in expected.items():
            head = (ROOT / path).read_text(encoding="utf-8")[:900]
            for part in (*parts, "MIT", "Changed for this project (windhover) on 2026-12-07"):
                self.assertIn(part, head, (path, part))
            self.assertIn(f"| `{path}` |", notices)
        for line in ("Copyright (c) 2016 David Gowor", "Copyright (c) 2026 ExileLens contributors",
                     "Permission is hereby granted, free of charge"):
            self.assertIn(line, notices)


class BuilderIsolationTests(unittest.TestCase):
    def test_builder_has_no_network_clipboard_or_input(self):
        """The builders' logic and tabs import nothing that sends, reads or writes: their
        Copy button calls a function the Regex page passes in (ui/pages/regex.py)."""
        package = ROOT / "src" / "windhover" / "regex_builder"
        tabs = sorted((ROOT / "src" / "windhover" / "ui" / "pages").glob("regex_*.py"))
        self.assertGreaterEqual(len(tabs), 2)    # regex_builder.py and the tab files
        forbidden = ("urllib", "socket", "http", "pricing", "hotkeys", "clipboard", "ctypes",
                     "QClipboard", "QNetwork", "subprocess")
        for path in [*package.glob("*.py"), *tabs]:
            code = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                             if line.startswith(("import ", "from ")))
            for word in forbidden:
                self.assertNotIn(word, code, (path.name, word))


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class CreditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_about_and_reads_pages_credit_the_regex_data_with_a_link(self):
        from PySide6.QtWidgets import QLabel
        from windhover.ui.pages.about import AboutPage
        from windhover.ui.pages.reads import ReadsPage
        about = AboutPage()
        text = " ".join(l.text() for l in about.findChildren(QLabel))
        self.assertIn("MIT", text)
        self.assertIn("WITHOUT WARRANTY", text)
        # the link in the theme's link colour (kit.LinkText adds a style to the anchor)
        link = r'<a href="https://github\.com/repoe-fork/repoe"[^>]*>RePoE-fork</a>'
        self.assertRegex(about.credits.text(), link)
        self.assertTrue(about.credits.openExternalLinks())
        reads = ReadsPage()
        self.assertRegex(reads.credit.text(), link)
        self.assertTrue(reads.credit.openExternalLinks())
        text = " ".join(l.text() for l in reads.findChildren(QLabel))
        self.assertNotIn("never contacts RePoE-fork", text)   # since 1.0.20.4, on a click
        self.assertIn("<b>Update regex data</b> (Settings; not part of Update everything)", text)
        self.assertIn("repoe-fork.github.io", text)
        for page_text in (text, about.credits.text()):
            self.assertNotIn("poe2.re", page_text)
            self.assertNotIn("Vegard", page_text)


if __name__ == "__main__":
    unittest.main()
