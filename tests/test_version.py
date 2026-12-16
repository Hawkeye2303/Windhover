"""The app version: one place (APP_VERSION), shown with the short git commit hash."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
import windhover
from windhover import APP_VERSION, app_version, git_commit

ROOT = Path(tests.__file__).resolve().parents[1]
HASH = "96dc3a5f00112233445566778899aabbccddeeff"


class VersionTests(unittest.TestCase):
    def test_version_follows_the_1_0_x_y_scheme(self):
        """CLAUDE.md section 6 (the maintainer, 2026-12-15): 1.0.X for a published release, 1.0.X.Y
        for the commits between; never 1.1 or 2.0 unless the user says so."""
        self.assertRegex(APP_VERSION, r"^1\.0\.\d+(\.\d+)?$")

    def test_pyproject_reads_the_one_version(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = {attr = "windhover.APP_VERSION"}', text)
        self.assertNotRegex(text, r'(?m)^version\s*=\s*"')

    def test_shown_with_the_commit_or_alone(self):
        with mock.patch.object(windhover, "git_commit", return_value="96dc3a5"):
            self.assertEqual(app_version(), f"{APP_VERSION} · 96dc3a5")
        with mock.patch.object(windhover, "git_commit", return_value=""):
            self.assertEqual(app_version(), APP_VERSION)

    def test_user_agent_has_the_plain_version(self):
        from windhover.pricing.http import user_agent
        self.assertIn(f"/{APP_VERSION} (contact: x)", user_agent("x"))
        self.assertTrue(user_agent("x").isascii())

    def test_commit_from_a_branch_ref_packed_refs_or_detached_head(self):
        with tempfile.TemporaryDirectory() as d:
            git = Path(d) / ".git"
            (git / "refs" / "heads").mkdir(parents=True)
            self.assertEqual(git_commit(d), "")                      # no HEAD
            (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            self.assertEqual(git_commit(d), "")                      # ref nowhere
            (git / "packed-refs").write_text(
                f"# pack-refs with: peeled\n{HASH} refs/heads/main\n", encoding="utf-8")
            self.assertEqual(git_commit(d), "96dc3a5")
            (git / "refs" / "heads" / "main").write_text("ABCDEF0123456789\n", encoding="utf-8")
            self.assertEqual(git_commit(d), "abcdef0")
            (git / "HEAD").write_text(HASH + "\n", encoding="utf-8")   # detached
            self.assertEqual(git_commit(d), "96dc3a5")
            (git / "HEAD").write_text("garbage\n", encoding="utf-8")
            self.assertEqual(git_commit(d), "")

    def test_this_checkout(self):
        self.assertRegex(git_commit(ROOT), r"^[0-9a-f]{7}$")


if __name__ == "__main__":
    unittest.main()
