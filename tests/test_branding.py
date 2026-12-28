"""The user-visible app name lives in one constant (windhover.APP_NAME). Since v0.62.0 the
internal identifiers follow it too; only the migration names the old ones (the old package's
alias was removed in 1.0.1.42)."""
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
import windhover
from windhover import APP_NAME, migration

SRC = Path(windhover.__file__).parent
ROOT = SRC.parents[1]
OLD_WORD = migration.OLD_PACKAGE.split("_")[0]
"""The old name's first word, as migration.py spells it (the one place that may)."""
ALIAS = SRC.parent / migration.OLD_PACKAGE
ALLOWED = {"migration.py"}
"""The one module of the package that may name the old identifiers."""


class AppNameTests(unittest.TestCase):
    def test_name_is_windhover(self):
        self.assertEqual(APP_NAME, "Windhover")

    def test_name_is_written_only_in_the_constant(self):
        found = [str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                 if APP_NAME in p.read_text(encoding="utf-8")]
        self.assertEqual(found, ["__init__.py"])

    def test_old_names_only_in_the_migration(self):
        """v0.62.0 (Part 8): afterwards only the migration may say the old name (the
        repository's address names its owner's account, so __init__.py's REPOSITORY_URL is
        the one exception, checked exactly); since 1.0.1.42 the old package's alias is gone."""
        found = {}
        for p in SRC.rglob("*"):
            if p.suffix not in (".py", ".lua", ".json", ".svg") or "__pycache__" in p.parts:
                continue
            rel = str(p.relative_to(SRC)).replace("\\", "/")
            lines = [line for line in p.read_text(encoding="utf-8").splitlines()
                     if OLD_WORD in line.lower()]
            if rel == "__init__.py":
                lines = [line for line in lines if not line.startswith("REPOSITORY_URL = ")]
            if lines and rel not in ALLOWED:
                found[rel] = lines
        self.assertEqual(found, {})
        self.assertFalse(ALIAS.exists())

    def test_user_agent_carries_the_new_name(self):
        from windhover.pricing.http import tool_token, user_agent
        self.assertEqual(tool_token(), "Windhover")
        self.assertTrue(user_agent("someone@example.com").startswith(
            f"Windhover/{windhover.APP_VERSION} (contact: someone@example.com)"))

    def test_internal_identifiers_follow_the_name(self):
        from windhover.config import paths
        from windhover.system.windows.hook_client import LOCK_NAME
        from windhover.single_instance import SERVER_NAME
        self.assertEqual(windhover.__name__, "windhover")
        self.assertTrue(SERVER_NAME.startswith("Windhover-"))
        self.assertTrue(LOCK_NAME.startswith("Windhover-"))
        self.assertEqual(paths.DATABASE_PATH.name, "windhover.db")
        self.assertEqual(paths.USERDATA_DIR.name, "userdata")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('name = "windhover"', pyproject)

    def test_project_documents_carry_the_new_name(self):
        for name in ("README.md", "CLAUDE.md", "THIRD_PARTY_NOTICES.md"):
            if name == "CLAUDE.md" and not (ROOT / name).exists():
                continue   # the maintainer's notes: not in the public source copy
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn(APP_NAME, text, name)
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(APP_NAME, pyproject.split("description", 1)[1].splitlines()[0])


if __name__ == "__main__":
    unittest.main()
