"""The Linux Flatpak's files (packaging/flatpak/): one id everywhere, the same Qt as the Windows
build, no more access than it needs. Only reads the files; nothing is built."""
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "packaging" / "flatpak"
ID = next(FOLDER.glob("*.yml")).stem


def read(name: str) -> str:
    return (FOLDER / name).read_text(encoding="utf-8")


class FlatpakTests(unittest.TestCase):
    def test_one_id(self):
        self.assertIn(f"\nid: {ID}\n", read(f"{ID}.yml"))
        self.assertIn(f"\nIcon={ID}\n", read(f"{ID}.desktop"))
        about = ET.fromstring(read(f"{ID}.metainfo.xml"))
        self.assertEqual(about.findtext("id"), ID)
        self.assertEqual(about.findtext("launchable"), f"{ID}.desktop")
        self.assertIn(f"id={ID}\n", (ROOT / "tools/linux/build_flatpak.sh").read_text(encoding="utf-8"))

    def test_the_same_packages_as_the_windows_build(self):
        windows = dict(re.findall(r"^([\w.-]+)==([\w.]+)", (ROOT / "packaging/build-requirements.txt")
                                  .read_text(encoding="utf-8").lower().replace("-", "_"), re.M))
        ours = dict(re.findall(r"/(\w+?)-([\d.]+)-[\w.-]+\.whl", read(f"{ID}.yml").lower()))
        self.assertEqual(set(ours), {"pyside6_essentials", "shiboken6", "truststore"})
        for name, version in ours.items():
            self.assertEqual(version, windows[name], name)

    def test_other_folders_are_only_read(self):
        """All but the one for "Start at login" and the browsers' own for helpers."""
        folders = re.findall(r"^  - --filesystem=(\S+)", read(f"{ID}.yml"), re.M)
        self.assertGreater(len(folders), 1)
        for folder in folders:
            if not re.fullmatch(r"xdg-config/autostart:create|\S+/(NativeMessagingHosts|native-messaging-hosts:create)",
                                folder):
                self.assertTrue(folder.endswith(":ro"), folder)
                self.assertNotIn(folder.removesuffix(":ro"), ("home", "host", "~", "/"))


if __name__ == "__main__":
    unittest.main()
