"""tools/release.py's name check (1.0.0.1: four-part versions were refused as "not an
installer name")."""
import importlib.util
import unittest
from pathlib import Path

from windhover import APP_NAME

_PATH = Path(__file__).resolve().parents[1] / "tools" / "release.py"
_spec = importlib.util.spec_from_file_location("release_tool", _PATH)
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)


class InstallerNameTests(unittest.TestCase):
    def test_three_and_four_part_versions(self):
        self.assertEqual(release.installer_version(f"{APP_NAME}-1.0.0-setup.exe"), "1.0.0")
        self.assertEqual(release.installer_version(f"{APP_NAME}-1.0.0.1-setup.exe"), "1.0.0.1")
        self.assertEqual(release.installer_version(f"{APP_NAME}-1.0.12.3-setup.exe"), "1.0.12.3")

    def test_other_names(self):
        for name in (f"{APP_NAME}-1.0-setup.exe", f"{APP_NAME}-1.0.0.1.2-setup.exe",
                     f"{APP_NAME}-1.0.0-setup.exe.part", "Other-1.0.0-setup.exe",
                     f"{APP_NAME}-1.0.0-release.json"):
            self.assertIsNone(release.installer_version(name), name)



class ExtensionAssetTests(unittest.TestCase):
    """1.0.1.13: signing a release also writes the browser extension's zip beside the
    installer, and the publish command uploads it with the three update files."""

    def test_the_zip_is_written_beside_the_installer_and_published(self):
        import json
        import tempfile
        import zipfile
        from windhover import APP_VERSION
        with tempfile.TemporaryDirectory() as d:
            installer = Path(d) / f"{APP_NAME}-{APP_VERSION}-setup.exe"
            installer.write_bytes(b"x")
            made = release.extension_zip(installer, APP_VERSION)
            self.assertEqual(made, Path(d) / f"{APP_NAME}-extension-{APP_VERSION}.zip")
            with zipfile.ZipFile(made) as z:
                self.assertEqual(json.loads(z.read("manifest.json"))["version"], APP_VERSION)
            line = release.publish_command(APP_VERSION, "owner/releases",
                                           [installer, Path("m.json"), Path("m.json.sig"), made])
            self.assertTrue(line.startswith(f"gh release create v{APP_VERSION} "))
            self.assertIn(f'"{made}"', line)
            self.assertIn(f'"{installer}"', line)
            self.assertIn("--repo owner/releases", line)


class ChecksumFileTests(unittest.TestCase):
    """1.0.1.49: signing also writes <installer>.sha256 in sha256sum's format (the earlier
    releases' files: hash, two spaces, the name, LF) and uploads it with the other assets."""

    def test_the_file_and_its_format(self):
        import hashlib
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            installer = Path(d) / f"{APP_NAME}-1.0.2-setup.exe"
            installer.write_bytes(b"installer bytes")
            made = release.sha256_file(installer)
            self.assertEqual(made, Path(d) / f"{APP_NAME}-1.0.2-setup.exe.sha256")
            digest = hashlib.sha256(b"installer bytes").hexdigest()
            self.assertEqual(made.read_bytes(),
                             f"{digest}  {APP_NAME}-1.0.2-setup.exe\n".encode("ascii"))
            line = release.publish_command("1.0.2", "owner/releases", [installer, made])
            self.assertIn(f'"{made}"', line)


class PublishTests(unittest.TestCase):
    """Since 1.0.2 (the maintainer's decision of 2026-12-16) a release goes to the public source
    repository, its tag v<version> on the exported public commit, all five files; 1.0.2 also
    to the old releases repository, for 1.0.0 to 1.0.1."""
    FILES = [Path(n) for n in ("setup.exe", "release.json", "release.json.sig", "ext.zip",
                               "setup.exe.sha256")]

    def commands(self, version, **kw):
        return [line for line in release.publish_lines(version, release.DEFAULT_REPO,
                                                       self.FILES, **kw)
                if line.startswith("gh ")]

    def test_the_public_repository_by_default(self):
        from windhover import REPOSITORY_URL, updater
        self.assertEqual(release.DEFAULT_REPO, updater.repository_slug(REPOSITORY_URL))
        (line,) = self.commands("1.0.3")
        self.assertTrue(line.startswith("gh release create v1.0.3 "))
        self.assertIn(f"--repo {release.DEFAULT_REPO} --target main ", line)
        for f in self.FILES:
            self.assertIn(f'"{f}"', line)
        (line,) = self.commands("1.0.3", target="abc1234")
        self.assertIn("--target abc1234 ", line)

    def test_1_0_2_also_in_the_old_releases_repository(self):
        from windhover import OLD_UPDATE_REPOSITORY, updater
        public, old = self.commands("1.0.2")
        self.assertIn(f"--repo {release.DEFAULT_REPO} ", public)
        old_slug = updater.repository_slug(OLD_UPDATE_REPOSITORY)
        self.assertIn(f"--repo {old_slug} ", old)
        self.assertNotIn("--target", old)
        for f in self.FILES:
            self.assertIn(f'"{f}"', old)
        lines = release.publish_lines("1.0.2", release.DEFAULT_REPO, self.FILES)
        self.assertIn("must already be public", lines[0])


if __name__ == "__main__":
    unittest.main()
