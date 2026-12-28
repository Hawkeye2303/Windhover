"""'Start with Windows': the registry command, tested with the real project path."""
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import system_fakes
from windhover import APP_NAME
from windhover.config.paths import PROJECT_ROOT
from windhover.config.startup import StartWithWindows, gui_interpreter, startup_command
from windhover.system.macos.login import LaunchAgents
from tests.test_ui import FakeRunKey


def windows_argv(command: str) -> list[str]:
    """Split a command line exactly as Windows programs do (CommandLineToArgvW)."""
    import ctypes
    from ctypes import wintypes
    shell32 = ctypes.WinDLL("shell32")
    kernel32 = ctypes.WinDLL("kernel32")
    shell32.CommandLineToArgvW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    kernel32.LocalFree.argtypes = (wintypes.HLOCAL,)
    n = ctypes.c_int()
    argv = shell32.CommandLineToArgvW(command, ctypes.byref(n))
    try:
        return [argv[i] for i in range(n.value)]
    finally:
        kernel32.LocalFree(ctypes.cast(argv, wintypes.HLOCAL))


class StartupCommandTests(unittest.TestCase):
    def test_command_quotes_the_interpreter(self):
        cmd = startup_command(r"C:\Projects\Old Folder's Name\.venv\Scripts\pythonw.exe")
        self.assertEqual(cmd, '"C:\\Projects\\Old Folder\'s Name\\.venv\\Scripts\\pythonw.exe" '
                              '-m windhover')

    def test_enable_disable_uses_the_registry_value(self):
        key = FakeRunKey({"OtherApp": "other.exe"})
        startup = StartWithWindows(key, command='"C:\\a b\\pythonw.exe" -m windhover')
        self.assertEqual(startup.name, APP_NAME)                   # Task Manager shows this
        self.assertFalse(startup.enabled)
        startup.set_enabled(True)
        self.assertEqual(key.value, '"C:\\a b\\pythonw.exe" -m windhover')
        self.assertTrue(startup.enabled and startup.up_to_date)
        key.entries[APP_NAME] = '"D:\\old\\pythonw.exe" -m windhover'   # project moved since
        self.assertFalse(startup.up_to_date)
        startup.set_enabled(False)
        self.assertEqual(key.entries, {"OtherApp": "other.exe"})    # other apps untouched

    def test_renamed_app_replaces_its_old_entry(self):
        cmd = '"C:\\a b\\pythonw.exe" -m windhover'
        key = FakeRunKey({"Old Name": cmd, "OtherApp": "other.exe"})
        startup = StartWithWindows(key, command=cmd, name="New Name")
        self.assertTrue(startup.enabled)                            # found by its command
        self.assertFalse(startup.up_to_date)
        startup.set_enabled(True)
        self.assertEqual(key.entries, {"New Name": cmd, "OtherApp": "other.exe"})
        startup.set_enabled(False)
        self.assertEqual(key.entries, {"OtherApp": "other.exe"})

    def test_entry_of_the_old_name_in_the_old_folder_is_replaced_not_doubled(self):
        # v0.40.0: the app was renamed and its folder moves afterwards, so the old entry has
        # neither our name nor our command; it is still ours (it runs -m windhover)
        old = startup_command(r"C:\Projects\Old Folder's Name\.venv\Scripts\pythonw.exe")
        new = startup_command(r"C:\Projects\Windhover\.venv\Scripts\pythonw.exe")
        others = {"OtherApp": "other.exe",
                  "SomePythonTool": '"C:\\py\\pythonw.exe" -m some_tool',
                  "Lookalike": '"C:\\x\\pythonw.exe" -m windhover_extra'}
        key = FakeRunKey({"Old Name": old, **others})
        startup = StartWithWindows(key, command=new)
        self.assertEqual(startup.name, APP_NAME)
        self.assertTrue(startup.enabled)                     # the box shows ticked
        self.assertFalse(startup.up_to_date)                 # "points to an older location"
        startup.set_enabled(True)                            # untick and tick, or tick again
        self.assertEqual(key.entries, {APP_NAME: new, **others})
        self.assertTrue(startup.up_to_date)
        startup.set_enabled(False)
        self.assertEqual(key.entries, others)

    def test_only_our_own_command_is_recognised(self):
        from windhover.config.startup import OUR_COMMAND
        ours = ['"C:\\Projects\\Old Folder\'s Name\\.venv\\Scripts\\pythonw.exe" -m windhover',
                '"D:\\Windhover\\.venv\\Scripts\\python.exe" -m windhover',
                '"C:\\X\\PYTHONW.EXE" -m windhover']
        not_ours = ['"C:\\x\\other.exe" -m windhover', '"C:\\x\\mypythonw.exe" -m windhover',
                    '"C:\\x\\pythonw.exe" -m windhover_x', '"C:\\x\\pythonw.exe" -m other',
                    'C:\\x\\pythonw.exe -m windhover --flag']
        self.assertEqual([c for c in ours if not OUR_COMMAND.fullmatch(c)], [])
        self.assertEqual([c for c in not_ours if OUR_COMMAND.fullmatch(c)], [])


class NoLoginEntriesTests(unittest.TestCase):
    def test_a_system_without_them_is_off_and_says_why(self):
        system_fakes.use(self, "login")
        startup = StartWithWindows(command="x")
        self.assertFalse(startup.enabled)
        startup.set_enabled(False)                          # nothing to do, no error
        with self.assertRaisesRegex(OSError, "Not available"):
            startup.set_enabled(True)                       # Settings shows it


class LaunchAgentsTests(unittest.TestCase):
    """macOS' "Start at login": one file, in a temporary folder here."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "LaunchAgents"      # not there on a new Mac
        self.agents = LaunchAgents(self.folder)

    def startup(self, python="/Users/me/Path's Tools/.venv/bin/python"):
        return StartWithWindows(self.agents, command=startup_command(python, frozen=False))

    def test_on_and_off(self):
        startup = self.startup()
        self.assertFalse(startup.enabled)
        startup.set_enabled(True)
        self.assertTrue(startup.enabled and startup.up_to_date)
        file, = self.folder.iterdir()
        agent = plistlib.loads(file.read_bytes())
        self.assertEqual(agent["ProgramArguments"],
                         ["/Users/me/Path's Tools/.venv/bin/python", "-m", "windhover"])
        self.assertTrue(agent["RunAtLoad"])
        self.assertEqual(file.name, agent["Label"] + ".plist")
        startup.set_enabled(False)
        self.assertFalse(startup.enabled)
        self.assertEqual(list(self.folder.iterdir()), [])
        startup.set_enabled(False)                          # already off

    def test_a_moved_folder_is_noticed(self):
        self.startup("/old/.venv/bin/python").set_enabled(True)
        startup = self.startup()
        self.assertTrue(startup.enabled)
        self.assertFalse(startup.up_to_date)
        startup.set_enabled(True)
        self.assertTrue(startup.up_to_date)

    def test_a_damaged_file_counts_as_off(self):
        self.folder.mkdir()
        for content in (b"not a plist", plistlib.dumps({"Label": "x"}), plistlib.dumps([1])):
            self.agents._file(APP_NAME).write_bytes(content)
            self.assertEqual(self.agents.values(), {})


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class RealPathTests(unittest.TestCase):
    """The real project path (until v0.40.0 it contained spaces and an apostrophe:
    test_command_quotes_the_interpreter keeps that case)."""

    def setUp(self):
        venv = PROJECT_ROOT / ".venv" / "Scripts"
        if not (venv / "pythonw.exe").is_file():
            self.skipTest("project .venv not found")
        self.pythonw = venv / "pythonw.exe"
        self.command = startup_command(self.pythonw)

    def test_real_command_splits_into_the_exact_interpreter_path(self):
        argv = windows_argv(self.command)
        self.assertEqual(argv, [str(self.pythonw), "-m", "windhover"])
        self.assertTrue(Path(argv[0]).is_file())

    def test_gui_interpreter_is_pythonw_of_the_project_venv(self):
        self.assertEqual(gui_interpreter(self.pythonw.with_name("python.exe")), self.pythonw)

    def test_real_command_line_starts_the_interpreter(self):
        # Same quoted interpreter path, handed to CreateProcess as one string like Windows
        # does at login; a tiny script instead of the app proves the path resolves and runs.
        probe = self.command.replace(" -m windhover", ' -c "import sys; sys.exit(42)"')
        result = subprocess.run(probe, timeout=30)
        self.assertEqual(result.returncode, 42)

    def test_module_resolves_from_another_working_directory(self):
        # At login the working directory isn't the project: the module must still be found.
        python = self.pythonw.with_name("python.exe")
        cmd = f'"{python}" -c "import windhover.ui.app, sys; print(windhover.__file__)"'
        result = subprocess.run(cmd, cwd=str(Path.home()), capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(Path(result.stdout.strip()).is_relative_to(PROJECT_ROOT))


if __name__ == "__main__":
    unittest.main()
