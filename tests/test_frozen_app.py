"""The installed app (v0.73.0, docs/installer.md): paths, the one exe with its helpers,
Start with Windows pointing to the exe, the one-time userdata move and the bundle check."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import APP_NAME, APP_VERSION, launcher, userdata_move
from windhover.migration import OLD_PACKAGE
from windhover.config import paths
from windhover.config.startup import EXE_COMMAND, StartWithWindows, startup_command
from tests.test_ui import FakeRunKey

ROOT = Path(tests.__file__).resolve().parents[1]
EXE = rf"C:\Users\Friend\AppData\Local\Programs\{APP_NAME}\{APP_NAME}.exe"
SOURCE_CMD = r'"C:\Projects\Old Folder\.venv\Scripts\pythonw.exe" -m windhover'


class PathTests(unittest.TestCase):
    def test_source_tree_keeps_its_folders(self):
        self.assertFalse(paths.FROZEN)
        self.assertEqual(paths.USERDATA_DIR, paths.PROJECT_ROOT / "userdata")
        self.assertEqual(paths.DATA_DIR, paths.PROJECT_ROOT / "data")
        self.assertEqual(paths.SAMPLES_DIR, paths.PROJECT_ROOT / "samples")

    def test_installed_app_uses_local_appdata(self):
        env = {"LOCALAPPDATA": r"C:\Users\Friend\AppData\Local"}
        self.assertEqual(paths.userdata_dir(frozen=True, environ=env),
                         Path(r"C:\Users\Friend\AppData\Local") / APP_NAME)
        self.assertEqual(paths.userdata_dir(frozen=False, environ=env),
                         paths.PROJECT_ROOT / "userdata")

    def test_installed_app_reads_data_from_the_bundle(self):
        with mock.patch("sys._MEIPASS", r"C:\Prog\_internal", create=True):
            self.assertEqual(paths.bundle_root(frozen=True), Path(r"C:\Prog\_internal"))

    def test_no_module_finds_data_on_its_own(self):
        """Every module takes data/ from config/paths.py, so the exe finds its bundle."""
        found = [str(p.relative_to(ROOT)) for p in (ROOT / "src" / "windhover").rglob("*.py")
                 if 'parents[3] / "data"' in p.read_text(encoding="utf-8")]
        self.assertEqual(found, [])


class LauncherTests(unittest.TestCase):
    def test_helpers_run_from_the_exe_when_installed(self):
        cmd = launcher.helper_command(launcher.KEYBOARD_HOOK, ["12", "--lock", "L"],
                                      windowless=True, frozen=True, executable=EXE)
        self.assertEqual(cmd, [EXE, "--keyboard-hook", "12", "--lock", "L"])
        cmd = launcher.helper_command(launcher.POB_WORKER, ["--pob", "P"], windowless=False,
                                      frozen=True, executable=EXE)
        self.assertEqual(cmd, [EXE, "--pob-worker", "--pob", "P"])

    def test_helpers_run_as_modules_from_the_source_tree(self):
        cmd = launcher.helper_command(launcher.KEYBOARD_HOOK, ["12"], windowless=True,
                                      frozen=False, executable="py.exe")
        self.assertEqual(cmd, ["py.exe", "-m", "windhover.system.windows.keyboard_hook", "12"])
        from windhover.pob.client import worker_command
        cmd = worker_command(Path("C:/PoB"))
        self.assertEqual(cmd[1:4], ["-m", "windhover.pob.worker", "--pob"])

    def test_first_argument_chooses_the_helper(self):
        with mock.patch("windhover.system.windows.keyboard_hook.main", return_value=0) as hook:
            launcher.main([EXE, "--keyboard-hook", "12", "--lock", "L"])
        hook.assert_called_once_with([EXE, "12", "--lock", "L"])   # program name first
        with mock.patch("windhover.pob.worker.main", return_value=0) as worker:
            launcher.main([EXE, "--pob-worker", "--pob", "P", "--parent", "1"])
        worker.assert_called_once_with(["--pob", "P", "--parent", "1"])
        with mock.patch("windhover.browser.host.run", return_value=0) as host, \
                mock.patch("sys.stdin"), mock.patch("sys.stdout"):
            launcher.main([EXE, "--browser-host", "chrome-extension://abc/",
                           "--parent-window=0"])
        self.assertEqual(host.call_args[0][0],                    # Chrome's arguments
                         [EXE, "chrome-extension://abc/", "--parent-window=0"])
        with mock.patch("windhover.browser.host.run") as host, \
                mock.patch("sys.stdin", None):
            self.assertEqual(launcher.main([EXE, "--browser-host", "x"]), 2)
        host.assert_not_called()                                   # no pipes: ends at once
        with mock.patch("windhover.ui.app.main", return_value=0) as app:
            launcher.main([EXE, "--userdata-from", "X"])
        app.assert_called_once_with()
        self.assertEqual(launcher.userdata_from([EXE, "--userdata-from", r"C:\x"]), r"C:\x")
        self.assertIsNone(launcher.userdata_from([EXE]))


class StartupTests(unittest.TestCase):
    def test_installed_command_is_the_quoted_exe(self):
        self.assertEqual(startup_command(frozen=True, executable=EXE), f'"{EXE}"')
        self.assertTrue(EXE_COMMAND.fullmatch(f'"{EXE}"'))
        self.assertFalse(EXE_COMMAND.fullmatch('"C:\\x\\Other.exe"'))

    def test_adopt_replaces_a_source_entry_once(self):
        key = FakeRunKey({APP_NAME: SOURCE_CMD, "OtherApp": "other.exe"})
        startup = StartWithWindows(key, command=f'"{EXE}"')
        self.assertTrue(startup.enabled)
        self.assertFalse(startup.up_to_date)
        self.assertTrue(startup.adopt())
        self.assertEqual(key.values(), {APP_NAME: f'"{EXE}"', "OtherApp": "other.exe"})
        self.assertFalse(startup.adopt())                     # once

    def test_adopt_replaces_an_older_install_folder_and_never_turns_it_on(self):
        old = f'"D:\\Old\\{APP_NAME}.exe"'
        key = FakeRunKey({"Old name": old})
        StartWithWindows(key, command=f'"{EXE}"').adopt()
        self.assertEqual(key.values(), {APP_NAME: f'"{EXE}"'})
        off = FakeRunKey({"OtherApp": "other.exe"})
        self.assertFalse(StartWithWindows(off, command=f'"{EXE}"').adopt())
        self.assertEqual(off.values(), {"OtherApp": "other.exe"})


def _digest(folder: Path) -> dict:
    """Every file's hash but a WAL database's -shm (SQLite's shared-memory index, which any
    reader of a live database updates; it holds no data)."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file() and not p.name.endswith("-shm")}


def _make_source(folder: Path) -> None:
    folder.mkdir(parents=True)
    con = sqlite3.connect(folder / "windhover.db")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE runs (id INTEGER)")
    con.executemany("INSERT INTO runs VALUES (?)", [(i,) for i in range(50)])
    con.commit()   # left open: the rows sit in the WAL, as in a running copy
    folder.joinpath("settings.json").write_text('{"league": "X"}', encoding="utf-8")
    folder.joinpath("settings.full.json").write_text('{"league": "X"}', encoding="utf-8")
    (folder / "trade_data").mkdir()
    (folder / "trade_data" / "stats.json").write_text("{}", encoding="utf-8")
    for name in ("app.lock", "error.log", "crash.log"):
        (folder / name).write_text("x", encoding="utf-8")
    (folder / "cache" / "regex_engine").mkdir(parents=True)
    (folder / "cache" / "regex_engine" / "piece.json").write_text("{}", encoding="utf-8")
    return con


class UserdataMoveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.source = self.tmp / "project" / "userdata"
        self.target = self.tmp / "local" / APP_NAME
        self.con = _make_source(self.source)
        self.addCleanup(self.con.close)
        self.values = {APP_NAME: f'"{self.tmp / "project"}\\.venv\\Scripts\\pythonw.exe" -m windhover'}

    def _rows(self, db: Path) -> int:
        con = sqlite3.connect(db)
        try:
            return con.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        finally:
            con.close()

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_source_found_from_the_startup_entry(self):
        self.assertEqual(userdata_move.source_from_startup(self.values), self.source)
        self.assertIsNone(userdata_move.source_from_startup({APP_NAME: f'"{EXE}"'}))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_first_start_copies_everything_and_changes_nothing_in_the_source(self):
        before = _digest(self.source)
        self.target.mkdir(parents=True)
        (self.target / "error.log").write_text("", encoding="utf-8")   # opened by the app
        marker = userdata_move.run_at_start(self.target, None, self.values)
        self.assertEqual(marker["state"], "copied")
        self.assertEqual(_digest(self.source), before)              # never changed
        self.assertEqual(self._rows(self.target / "windhover.db"), 50)   # WAL included
        self.assertTrue((self.target / "trade_data" / "stats.json").is_file())
        for skipped in ("app.lock", "crash.log", "cache"):
            self.assertFalse((self.target / skipped).exists(), skipped)
        self.assertEqual((self.target / "error.log").read_text(encoding="utf-8"), "")
        self.assertEqual(json.loads((self.target / "moved.json").read_text())["state"], "copied")
        self.assertEqual([p.name for p in self.target.iterdir() if p.name.startswith(".move")], [])
        self.assertIsNone(userdata_move.run_at_start(self.target, None, self.values))  # once

    def test_the_source_keeps_its_exact_file_list_and_hashes(self):
        """1.0.0.35: no -shm or -wal appears beside a closed WAL database (the main one and
        the backups'), and no file changes; a WAL still holding rows is included."""
        self.con.close()
        for rel in ("backups/windhover-1.db", f"backups/old/{OLD_PACKAGE}.db", "other.db"):
            path = self.source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(path)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE runs (id INTEGER)")
            con.executemany("INSERT INTO runs VALUES (?)", [(i,) for i in range(7)])
            con.commit()
            con.close()
        live = sqlite3.connect(self.source / "other.db")   # rows only in its WAL, left open
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.executemany("INSERT INTO runs VALUES (?)", [(i,) for i in range(5)])
        live.commit()
        self.addCleanup(live.close)

        def files():
            return {p.relative_to(self.source).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(self.source.rglob("*")) if p.is_file()}
        before = files()
        self.assertFalse([n for n in before if n.startswith("backups/") and n.endswith(("-shm", "-wal"))])
        userdata_move.move(self.source, self.target)
        self.assertEqual(files(), before)
        self.assertEqual(self._rows(self.target / "backups" / "windhover-1.db"), 7)
        self.assertEqual(self._rows(self.target / "other.db"), 12)   # WAL included
        self.assertFalse([p for p in self.target.rglob("*") if p.name.endswith((".src", "-shm", "-wal"))])

    def test_nothing_found_or_data_already_there(self):
        marker = userdata_move.run_at_start(self.target, None, {})
        self.assertEqual(marker["state"], "none")
        other = self.tmp / "other"
        other.mkdir()
        (other / "settings.json").write_text("{}", encoding="utf-8")
        marker = userdata_move.run_at_start(other, None, self.values)
        self.assertEqual(marker["state"], "kept")                  # never mixed
        self.assertFalse((other / "windhover.db").exists())

    def test_named_folder_backs_up_the_new_folders_data_first(self):
        self.target.mkdir(parents=True)
        (self.target / "settings.json").write_text('{"league": "mine"}', encoding="utf-8")
        userdata_move.write_marker(self.target, {"state": "none"})
        marker = userdata_move.run_at_start(self.target, str(self.source), {},
                                            now=datetime(2026, 12, 10, 21, 0, 0))
        backup = self.target / "backups" / "before-move-2026-12-10-210000"
        self.assertEqual(marker["backup"], str(backup))
        self.assertEqual((backup / "settings.json").read_text(encoding="utf-8"), '{"league": "mine"}')
        self.assertEqual((self.target / "settings.json").read_text(encoding="utf-8"), '{"league": "X"}')

    def test_named_folder_without_data_is_refused(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        with self.assertRaises(OSError):
            userdata_move.run_at_start(self.target, str(empty), {})

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_a_failed_copy_leaves_nothing_behind_and_retries_next_start(self):
        real = userdata_move.shutil.copy2
        calls = []

        def failing(src, dst, *a, **k):
            calls.append(src)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(src, dst, *a, **k)

        with mock.patch.object(userdata_move.shutil, "copy2", failing):
            with self.assertRaises(OSError):
                userdata_move.run_at_start(self.target, None, self.values)
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), [])
        marker = userdata_move.run_at_start(self.target, None, self.values)
        self.assertEqual(marker["state"], "copied")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_half_a_copy_is_copied_again_never_kept(self):
        """Review D-1 (v0.76.2): the move into place fails at the database (settings already
        there): the marker says "copying", and the next start copies again instead of taking
        the half copy as the user's data ("kept")."""
        real = Path.replace

        def failing(path, dst, *a, **k):
            if Path(dst).name == "windhover.db":
                raise PermissionError("in use")
            return real(path, dst, *a, **k)

        with mock.patch.object(Path, "replace", failing):
            with self.assertRaises(OSError):
                userdata_move.run_at_start(self.target, None, self.values)
        self.assertTrue((self.target / "settings.json").is_file())     # the half copy
        self.assertFalse((self.target / "windhover.db").exists())
        self.assertEqual(userdata_move.read_marker(self.target)["state"], "copying")
        marker = userdata_move.run_at_start(self.target, None, self.values)
        self.assertEqual(marker["state"], "copied")
        self.assertEqual(self._rows(self.target / "windhover.db"), 50)
        self.assertEqual(userdata_move.read_marker(self.target)["state"], "copied")
        self.assertIsNone(userdata_move.run_at_start(self.target, None, self.values))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_an_ended_process_leaves_a_staging_folder_that_is_removed(self):
        """Review D-1: a staging folder of an ended process is removed by the next copy."""
        stale = self.target / ".move-2026-12-10-210000"
        (stale / "trade_data").mkdir(parents=True)
        (stale / "settings.json").write_text("{}", encoding="utf-8")
        marker = userdata_move.run_at_start(self.target, None, self.values)
        self.assertEqual(marker["state"], "copied")
        self.assertFalse(stale.exists())

    def test_half_a_copy_whose_source_is_gone_is_reported_not_kept(self):
        self.target.mkdir(parents=True)
        (self.target / "settings.json").write_text("{}", encoding="utf-8")
        userdata_move.write_marker(self.target, {"state": "copying",
                                                 "source": str(self.tmp / "gone")})
        with self.assertRaises(OSError):
            userdata_move.run_at_start(self.target, None, self.values)
        self.assertEqual(userdata_move.read_marker(self.target)["state"], "copying")

    def test_app_start_reports_a_named_folder_it_cannot_use(self):
        from windhover.ui.app import bring_userdata_over
        shown = []
        self.target.mkdir(parents=True)
        result = bring_userdata_over(self.target, ["x", "--userdata-from", str(self.tmp / "nope")],
                                     registry=FakeRunKey({}), show=shown.append)
        self.assertIsNone(result)
        self.assertEqual(len(shown), 1)
        self.assertIn("Nothing was changed there", shown[0])


class NewPcTests(unittest.TestCase):
    """v0.79.4 (the first-install test): a fresh install with nothing to bring over starts cleanly
    with the defaults; WINDHOVER_USERDATA_SOURCE points the lookup at a folder, so an install
    on this laptop can be tried as on a new PC."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.target = self.tmp / "local" / APP_NAME
        self.empty = self.tmp / "empty"
        self.empty.mkdir()
        self.source = self.tmp / "project" / "userdata"
        con = _make_source(self.source)
        con.close()
        # a Start with Windows entry pointing to a checkout with data: what the lookup replaces
        self.values = {APP_NAME: f'"{self.tmp / "project"}\\.venv\\Scripts\\pythonw.exe" -m windhover'}

    def test_an_empty_lookup_folder_brings_nothing_even_with_a_checkout_entry(self):
        marker = userdata_move.run_at_start(self.target, None, self.values, lookup=self.empty)
        self.assertEqual(marker["state"], "none")
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), ["moved.json"])

    def test_a_lookup_folder_with_data_is_brought_over(self):
        marker = userdata_move.run_at_start(self.target, None, {}, lookup=self.source)
        self.assertEqual(marker["state"], "copied")
        self.assertTrue((self.target / "windhover.db").is_file())

    def test_the_app_reads_the_lookup_from_the_environment(self):
        from windhover.ui.app import bring_userdata_over
        with mock.patch.dict(os.environ, {userdata_move.SOURCE_ENV: str(self.empty)}):
            marker = bring_userdata_over(self.target, ["x"], registry=FakeRunKey(self.values))
        self.assertEqual(marker["state"], "none")
        self.assertFalse((self.target / "windhover.db").exists())
        self.assertFalse((self.target / "error.log").exists())       # nothing went wrong

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_without_the_variable_the_startup_entry_is_used(self):
        from windhover.ui.app import bring_userdata_over
        env = {k: v for k, v in os.environ.items() if k != userdata_move.SOURCE_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            marker = bring_userdata_over(self.target, ["x"], registry=FakeRunKey(self.values))
        self.assertEqual(marker["state"], "copied")

    def test_a_fresh_folder_gives_the_defaults(self):
        from windhover.config.settings import Settings
        from windhover.storage.store import Store
        userdata_move.run_at_start(self.target, None, {}, lookup=self.empty)
        settings = Settings.load(self.target / "settings.json")
        self.assertEqual(settings, Settings())
        self.assertFalse(settings.first_notice_shown)            # the setup shows once
        store = Store(self.target / "windhover.db")
        self.addCleanup(store.close)
        self.assertEqual(store.run_types(None), [])


class SecondCopyWithOtherUserdataTests(unittest.TestCase):
    def test_a_copy_with_another_lock_file_is_still_a_second_copy(self):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 not installed")
        import uuid
        from windhover.single_instance import SingleInstance
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            name = f"PipeTest-{uuid.uuid4().hex}"
            first = SingleInstance(Path(d) / "source.lock", name)
            self.assertTrue(first.acquire())
            try:
                second = SingleInstance(Path(d) / "installed.lock", name)
                self.assertFalse(second.acquire())
            finally:
                first.release()
            third = SingleInstance(Path(d) / "installed.lock", name)
            self.assertTrue(third.acquire())
            third.release()


class BundleCheckTests(unittest.TestCase):
    @staticmethod
    def load(name):
        import importlib.util
        spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_forbidden_files_are_found(self):
        check, package = self.load("check_bundle"), self.load("extension_package")
        with tempfile.TemporaryDirectory() as d:
            dist = Path(d)
            # 1.0.1.13: both shipped copies of the extension, as the build makes them
            for folder in ("browser-extension", "_internal/extension"):
                package.make_folder(dist / folder, APP_VERSION)
            good = ["_internal/windhover/ui/assets/logo.svg", "_internal/data/areas.json",
                    "_internal/tests/fixtures/items/a.txt", f"{APP_NAME}.exe"]
            bad = ["_internal/userdata/settings.json", "_internal/samples/x.txt",
                   "_internal/data_raw/a.json", "_internal/icons/Art/x.png",
                   "_internal/data/extra.json", "_internal/x.db", "_internal/tests/test_ui.py",
                   "_internal/.venv/pyvenv.cfg", "_internal/extension/extra.js",
                   "browser-extension/extra.js"]
            for rel in good + bad:
                (dist / rel).parent.mkdir(parents=True, exist_ok=True)
                (dist / rel).write_text("x", encoding="utf-8")
            found = check.problems(dist, ROOT)
            self.assertEqual(len(found), len(bad), found)
            self.assertTrue(all(any(b in f for f in found) for b in bad))
            (dist / "_internal/extension/manifest.json").unlink()   # the extension missing
            self.assertIn("browser extension missing: _internal/extension/manifest.json",
                          check.problems(dist, ROOT))

    def test_the_built_bundle_holds_the_extension_with_the_apps_version(self):
        """1.0.1.13: <program folder>/browser-extension (Settings shows it) and the older
        _internal/extension, each every file of the repository's extension/ and nothing
        else, the manifest carrying APP_VERSION; an unstamped copy fails the build."""
        import json
        check, package = self.load("check_bundle"), self.load("extension_package")
        repo_files = package.files(ROOT / "extension")
        with tempfile.TemporaryDirectory() as d:
            dist = Path(d)
            for folder in check.EXTENSIONS:
                made = package.make_folder(dist / folder, APP_VERSION)
                self.assertEqual(package.files(made), repo_files)
                manifest = json.loads((made / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["version"], APP_VERSION)
                source = json.loads((ROOT / "extension" / "manifest.json")
                                    .read_text(encoding="utf-8"))
                self.assertEqual({k: v for k, v in manifest.items() if k != "version"},
                                 {k: v for k, v in source.items() if k != "version"})
                for rel in repo_files:   # every other file byte for byte
                    if rel.as_posix() != "manifest.json":
                        self.assertEqual((made / rel).read_bytes(),
                                         (ROOT / "extension" / rel).read_bytes(), rel)
            self.assertEqual(check.problems(dist, ROOT), [])
            # a copy with another version (an old 0.1.2, or one not stamped): the build stops
            package.make_folder(dist / "browser-extension", "0.1.2")
            self.assertEqual(check.problems(dist, ROOT),
                             [f"browser extension browser-extension/ is version 0.1.2, the "
                              f"app {APP_VERSION}"])

    def test_the_release_zip_is_the_stamped_extension(self):
        import json
        import zipfile
        package = self.load("extension_package")
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / package.zip_name(APP_VERSION)
            self.assertEqual(target.name, f"{APP_NAME}-extension-{APP_VERSION}.zip")
            package.make_zip(target, APP_VERSION)
            with zipfile.ZipFile(target) as z:
                names = sorted(z.namelist())
                self.assertEqual(names, [p.as_posix() for p in package.files(ROOT / "extension")])
                self.assertIn("manifest.json", names)   # at the top: pick the unpacked folder
                self.assertEqual(json.loads(z.read("manifest.json"))["version"], APP_VERSION)
            first = target.read_bytes()
            package.make_zip(target, APP_VERSION)
            self.assertEqual(target.read_bytes(), first)   # the same bytes every time

    def test_versions_chrome_refuses_are_refused(self):
        package = self.load("extension_package")
        for bad in ("1.0.1.13.2", "1.0.x", "70000.0", "", "v1.0"):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    package.check_version(bad)
        self.assertEqual(package.check_version(APP_VERSION), APP_VERSION)

    def test_the_repositorys_manifest_follows_the_release(self):
        """The source tree's extension says the app's release (1.0.1 for 1.0.1.Y); the
        shipped copies carry the full APP_VERSION. A release bump (1.0.2) fails this until
        extension/manifest.json follows."""
        import json
        manifest = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], ".".join(APP_VERSION.split(".")[:3]))


if __name__ == "__main__":
    unittest.main()
