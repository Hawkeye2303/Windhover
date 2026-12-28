"""Finding Client.txt (1.0.0.1, docs/tracking.md "Finding Client.txt"): Steam from the
registry and every library it lists, Epic's manifests, the standalone folders; any Windows
language and folder names in any script. Folders are made in a temporary directory; the
registry is a fake (one test reads a key that doesn't exist, read only)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import system_fakes
from windhover import client_txt_finder as finder
from windhover.config.settings import Settings
from windhover.system.macos import game_log as macos
from windhover.system.windows import game_log as windows

USER = "测试用户"          # a made-up user name in Chinese ("test user")
DOWNLOADS = "下载"         # Chinese Windows' Downloads folder
LIBRARY = "游戏库 Spiele"   # a second Steam library, two scripts


def registry(values: dict):
    """A fake registry: {(hive, key, value): text}."""
    return lambda hive, key, value: values.get((hive, key, value))


def find(read, env) -> Path | None:
    """What the finder takes on Windows, with this registry and these folders."""
    return finder.newest(windows.candidates(read, env))


class FinderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.env = {"ProgramData": str(self.root / "ProgramData"),
                    "ProgramFiles(x86)": str(self.root / "Program Files (x86)"),
                    "ProgramFiles": str(self.root / "Program Files"),
                    "ProgramW6432": str(self.root / "Program Files")}

    def log(self, folder: Path, mtime: float | None = None) -> Path:
        path = folder / "logs" / "Client.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("2026/12/15 21:00:00 1 2 [INFO Client 1] log\n", encoding="utf-8")
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def steam_in_downloads(self) -> Path:
        steam = self.root / "Users" / USER / DOWNLOADS / "Steam"
        (steam / "steamapps").mkdir(parents=True)
        return steam

    def test_steam_inside_a_users_downloads_folder_is_found_from_the_registry(self):
        """One player's case: Steam itself in the Downloads folder of a user with a Chinese
        name. Steam writes SteamPath with forward slashes and in lower case."""
        steam = self.steam_in_downloads()
        want = self.log(steam / "steamapps" / "common" / "Path of Exile 2")
        read = registry({("HKCU", r"Software\Valve\Steam", "SteamPath"):
                         str(steam).replace("\\", "/").lower()})
        found = find(read, self.env)
        self.assertIsNotNone(found)
        self.assertTrue(found.samefile(want))
        # the three fixed Program Files paths of 1.0.0 knew nothing of it
        self.assertIsNone(find(registry({}), self.env))

    def test_every_library_in_libraryfolders_vdf_is_looked_at(self):
        steam = self.steam_in_downloads()
        library = self.root / LIBRARY / "SteamLibrary"
        want = self.log(library / "steamapps" / "common" / "Path of Exile 2")
        escaped = str(library).replace("\\", "\\\\")
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t\t"label"\t\t""\n\t}\n'
            '\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t\t"apps"\n\t\t{\n\t\t\t"2694490"\t\t"1"\n'
            '\t\t}\n\t}\n}\n' % (str(steam).replace("\\", "\\\\"), escaped), encoding="utf-8")
        read = registry({("HKCU", r"Software\Valve\Steam", "SteamPath"): str(steam)})
        self.assertEqual(finder.steam_libraries(steam), [steam, library])
        self.assertTrue(find(read, self.env).samefile(want))

    def test_the_app_manifests_install_folder_is_used(self):
        steam = self.steam_in_downloads()
        (steam / "steamapps" / "appmanifest_2694490.acf").write_text(
            '"AppState"\n{\n\t"appid"\t\t"2694490"\n\t"installdir"\t\t"PoE2 游戏"\n}\n',
            encoding="utf-8")
        want = self.log(steam / "steamapps" / "common" / "PoE2 游戏")
        read = registry({("HKCU", r"Software\Valve\Steam", "SteamPath"): str(steam)})
        self.assertTrue(find(read, self.env).samefile(want))

    def test_steam_from_the_machine_wide_key(self):
        steam = self.root / "游戏" / "Steam"
        want = self.log(steam / "steamapps" / "common" / "Path of Exile 2")
        read = registry({("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"): str(steam)})
        self.assertTrue(find(read, self.env).samefile(want))

    def test_epic_manifest(self):
        game = self.root / "Epic Games" / "流放之路 2"
        want = self.log(game)
        manifests = self.root / "ProgramData" / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
        manifests.mkdir(parents=True)
        (manifests / "other.item").write_text(json.dumps(
            {"DisplayName": "Another Game", "InstallLocation": str(self.root)}), encoding="utf-8")
        (manifests / "broken.item").write_text("{not json", encoding="utf-8")
        (manifests / "poe2.item").write_text(json.dumps(
            {"DisplayName": "Path of Exile 2", "InstallLocation": str(game)},
            ensure_ascii=False), encoding="utf-8")
        self.assertTrue(find(registry({}), self.env).samefile(want))

    def test_standalone_folders_under_this_windows_program_files(self):
        want = self.log(Path(self.env["ProgramFiles"]) / "Grinding Gear Games" / "Path of Exile 2")
        self.assertTrue(find(registry({}), self.env).samefile(want))

    def test_the_one_written_to_last_wins(self):
        steam = self.steam_in_downloads()
        self.log(Path(self.env["ProgramFiles(x86)"]) / "Grinding Gear Games" / "Path of Exile 2",
                 mtime=1_700_000_000)
        want = self.log(steam / "steamapps" / "common" / "Path of Exile 2", mtime=1_800_000_000)
        read = registry({("HKCU", r"Software\Valve\Steam", "SteamPath"): str(steam)})
        self.assertTrue(find(read, self.env).samefile(want))

    def test_nothing_anywhere_and_odd_files_give_none(self):
        steam = self.steam_in_downloads()
        (steam / "steamapps" / "libraryfolders.vdf").write_bytes(b"\xff\xfe garbage \"path\"")
        read = registry({("HKCU", r"Software\Valve\Steam", "SteamPath"): str(steam),
                         ("HKLM", r"SOFTWARE\Valve\Steam", "InstallPath"): "  "})
        self.assertIsNone(find(read, self.env))

    def test_each_place_is_listed_once(self):
        steam = self.steam_in_downloads()
        read = registry({("HKCU", r"Software\Valve\Steam", "SteamPath"): str(steam).lower(),
                         ("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"): str(steam)})
        keys = [os.path.normcase(str(p)) for p in windows.candidates(read, self.env)]
        self.assertEqual(len(keys), len(set(keys)))

    def test_a_missing_registry_key_reads_as_none(self):
        self.assertIsNone(windows.read_registry(
            "HKCU", r"Software\NoSuchVendor-1f3a\NoSuchKey", "SteamPath"))


class MacFinderTests(unittest.TestCase):
    """The native macOS client (`mac_candidates`), in a made-up home folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.support = self.home / "Library" / "Application Support"

    def log(self, folder: Path, *parts: str) -> Path:
        path = folder.joinpath(*parts, "Client.txt")
        path.parent.mkdir(parents=True)
        path.write_text("log", encoding="utf-8")
        return path

    def found(self) -> Path | None:
        return finder.newest(macos.mac_candidates(self.home))

    def test_the_clients_own_folder(self):
        self.assertIsNone(self.found())
        want = self.log(self.support / "Path of Exile 2", "Cache", "Logs")
        self.assertEqual(self.found(), want)

    def test_a_steam_library_on_another_disk(self):
        library = self.home / "Volumes" / "Jeux é"
        steamapps = self.support / "Steam" / "steamapps"
        steamapps.mkdir(parents=True)
        (steamapps / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' % library.as_posix(),
            encoding="utf-8")
        want = self.log(library / "steamapps" / "common" / "Path of Exile 2", "Cache", "Logs")
        self.assertEqual(self.found(), want)

    def test_path_of_exile_1_is_never_taken(self):
        self.log(self.support / "Path of Exile", "Cache", "Logs")
        self.assertIsNone(self.found())


class SettingsUseTheFinderTests(unittest.TestCase):
    def test_auto_detection_asks_the_finder(self):
        found = Path("D:/游戏/Steam/steamapps/common/Path of Exile 2/logs/Client.txt")
        with mock.patch.object(finder, "find", return_value=found) as find:
            self.assertEqual(Settings(client_txt="").resolve_client_txt(), found)
            self.assertEqual(Settings(client_txt="E:/x/Client.txt").resolve_client_txt(),
                             Path("E:/x/Client.txt"))
        self.assertEqual(find.call_count, 1)

    def test_the_suite_never_looks_in_the_real_places(self):
        """A test with an empty Client.txt field never reaches the player's own log."""
        self.assertEqual(os.environ.get(finder.FIND_OFF_ENV), "1")
        self.assertIsNone(Settings(client_txt="").resolve_client_txt())
        self.assertIsNone(finder.find())
        looked = mock.Mock()
        system_fakes.use(self, game_log=looked)
        self.assertIsNone(finder.find())
        looked.candidates.assert_not_called()
        with mock.patch.dict(os.environ):   # without the switch the system's places are asked
            del os.environ[finder.FIND_OFF_ENV]
            looked.candidates.return_value = [Path("nowhere") / "Client.txt", Path(__file__)]
            self.assertEqual(finder.find(), Path(__file__))


if __name__ == "__main__":
    unittest.main()
