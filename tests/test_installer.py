"""The installer and uninstaller (v0.74.0, docs/installer.md): the one list of registry
entries, the parts the build generates from the code, the clean close through the pipe and
the first-start notice."""
import importlib.util
import re
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import APP_NAME, APP_VERSION, app_control, crashlog
from windhover.system.windows.registry_entries import ENTRIES, WRITERS

ROOT = Path(tests.__file__).resolve().parents[1]
SRC = ROOT / "src" / "windhover"
ISS = (ROOT / "packaging" / "windhover.iss").read_text(encoding="ascii")
REGISTRY_WRITES = re.compile(r"SetValue|CreateKey|DeleteValue|DeleteKey|RegSetValue")


def setUpModule():
    if sys.platform != "win32":   # here, not on import: that would end the whole group
        raise unittest.SkipTest("Windows' installer")


def _tool(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RegistryListTests(unittest.TestCase):
    def test_every_module_that_writes_the_registry_is_listed(self):
        """A new registry write needs its line in registry_entries.ENTRIES, so the
        uninstaller removes it (the maintainer's prompt of 2026-12-10)."""
        writers = sorted(str(p.relative_to(SRC)).replace("\\", "/") for p in SRC.rglob("*.py")
                         if "winreg" in (text := p.read_text(encoding="utf-8"))
                         and REGISTRY_WRITES.search(text))
        self.assertEqual(writers, sorted(WRITERS))
        for entries in WRITERS.values():
            self.assertTrue(entries)
            for entry in entries:
                self.assertIn(entry, ENTRIES)

    def test_browser_extension_keys_are_in_the_list(self):
        """v0.76.0: Settings → Browser extension → Install's two keys, removed whole by the
        uninstaller when they point into its folders."""
        from windhover.system.windows.browser_install import BROWSERS
        for key in BROWSERS.values():
            self.assertIn((key, None), [(e.key, e.value) for e in ENTRIES])
        code = _tool("installer_lists").entries()
        for key in BROWSERS.values():
            self.assertIn(f"RemoveKeyIfOurs('{key}', AppDir, DataDir);", code)

    def test_start_with_windows_is_in_the_list(self):
        from windhover.system.windows.login import RUN_KEY
        self.assertIn((RUN_KEY, APP_NAME), [(e.key, e.value) for e in ENTRIES])

    def test_uninstaller_code_is_generated_from_the_list(self):
        lists = _tool("installer_lists")
        code = lists.entries()
        for e in ENTRIES:
            self.assertIn(f"'{e.key}'", code)
            if e.value:
                self.assertIn(f"RemoveValueIfOurs('{e.key}', '{e.value}', AppDir, DataDir);", code)
        defines = lists.defines()
        self.assertIn(f'#define AppName "{APP_NAME}"', defines)
        self.assertIn(f'#define AppVersion "{APP_VERSION}"', defines)
        self.assertIn('#include AddBackslash(GenDir) + "entries.iss"', ISS)
        self.assertIn("RemoveAppEntries(ExpandConstant('{app}'), DataDir)", ISS)


class InstallerScriptTests(unittest.TestCase):
    def test_per_user_without_admin_rights(self):
        self.assertIn("PrivilegesRequired=lowest", ISS)
        self.assertIn(r"DefaultDirName={localappdata}\Programs\{#AppName}", ISS)
        self.assertIn("{userprograms}", ISS)
        self.assertNotIn("{commonprograms}", ISS)

    def test_userdata_folder_matches_the_app_and_is_kept_by_default(self):
        from windhover.config.paths import installed_userdata
        self.assertEqual(installed_userdata({"LOCALAPPDATA": "L"}), Path("L") / APP_NAME)
        self.assertIn(r"Result := ExpandConstant('{localappdata}\{#AppName}');", ISS)
        self.assertIn("if UninstallSilent then", ISS)                # silent: always kept
        self.assertIn("Labels[0] := 'Keep my data';", ISS)           # the first, default button
        self.assertIn("= IDNO then", ISS)                            # only "Delete" deletes

    def test_closes_the_app_before_installing_and_uninstalling(self):
        self.assertIn("function PrepareToInstall", ISS)
        self.assertIn("function InitializeUninstall", ISS)
        self.assertIn("Exec(Exe, '--quit'", ISS)
        self.assertIn("MB_YESNO or MB_DEFBUTTON2", ISS)     # asks; No is the default
        self.assertIn("Exec(Exe, '--end-all'", ISS)

    def test_upgrade_replaces_program_files_in_place(self):
        self.assertIn(r'Type: filesandordirs; Name: "{app}\_internal"', ISS)
        # 1.0.1.13: the browser extension's folder is replaced whole too (an update
        # overwrites it; Chrome keeps loading it from the same path)
        install = ISS.split("[InstallDelete]", 1)[1].split("\n[", 1)[0]
        self.assertIn(r'Type: filesandordirs; Name: "{app}\browser-extension"', install)
        self.assertIn("Check: IsUpdate", ISS)

    def test_always_its_own_folder_and_uninstall_deletes_only_its_own(self):
        """Review D-2 (v0.76.2): no folder page, so nobody installs into D:\\Games or a
        source checkout; uninstall removes the installed files and _internal (1.0.1.13: and
        browser-extension, the extension's folder), never the whole folder with whatever
        else is in it."""
        self.assertIn("DisableDirPage=yes", ISS)
        self.assertIn("UsePreviousAppDir=no", ISS)
        self.assertNotIn("DisableDirPage=auto", ISS)
        section = ISS.split("[UninstallDelete]", 1)[1].split("\n[", 1)[0]
        deletes = [line.strip() for line in section.splitlines()
                   if line.strip() and not line.strip().startswith(";")]
        self.assertEqual(deletes, [r'Type: filesandordirs; Name: "{app}\_internal"',
                                   r'Type: filesandordirs; Name: "{app}\browser-extension"'])
        self.assertNotIn('Name: "{app}"', ISS)

    def test_scripts_are_ascii_with_crlf(self):
        for name in ("packaging/windhover.iss", "tools/build_installer.bat",
                     "tools/installer_roundtrip.ps1"):
            data = (ROOT / name).read_bytes()
            data.decode("ascii")
            if name.endswith((".bat", ".ps1")):
                self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), name)

    def test_build_tools_are_pinned_by_hash(self):
        lines = [line for line in (ROOT / "packaging" / "build-requirements.txt").read_text(
            encoding="utf-8").splitlines() if line and not line.startswith("#")]
        self.assertTrue(lines)
        for line in lines:
            # A project name as pip reads it (capitals, "_" and "." allowed: winrt-Windows.Foundation,
            # typing_extensions) and a version with an optional epoch ("4!"); always one exact
            # version and its hash.
            self.assertRegex(line, r"^[A-Za-z0-9][A-Za-z0-9._-]*==(\d+!)?[\w.]+ "
                                   r"--hash=sha256:[0-9a-f]{64}$")
        names = {line.split("==")[0] for line in lines}
        self.assertLessEqual({"pyinstaller", "pyside6-essentials", "shiboken6"}, names)


class QuitRequestTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_same_program_ignores_case_and_separators(self):
        exe = r"C:\Users\Friend\AppData\Local\Programs\App\App.exe"
        self.assertTrue(app_control.same_program(exe.lower().replace("\\", "/"), exe))
        self.assertFalse(app_control.same_program(r"C:\Other\App.exe", exe))

    def test_processes_of_a_program_nobody_runs(self):
        self.assertEqual(app_control.processes_of(r"C:\nowhere\none.exe"), [])

    def test_quit_request_reaches_the_running_copy(self):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 not installed")
        from windhover.single_instance import SingleInstance
        qt = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d:
            name = f"PipeTest-{uuid.uuid4().hex}"
            first = SingleInstance(Path(d) / "app.lock", name)
            asked = []
            first.quit_requested.connect(asked.append)
            self.assertTrue(first.acquire())
            try:
                import os
                import subprocess
                import sys
                import time
                code = ("import sys; import tests; from windhover import app_control; "
                        "print(app_control.send_quit(sys.argv[1], server_name=sys.argv[2]))")
                sender = subprocess.Popen(   # another process, as the installer's is
                    [sys.executable, "-c", code, r"C:\Prog\App.exe", name], cwd=str(ROOT),
                    env=os.environ | {"QT_QPA_PLATFORM": "offscreen"},
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                end = time.monotonic() + 15
                while (not asked or sender.poll() is None) and time.monotonic() < end:
                    qt.processEvents()
                    time.sleep(0.01)
                out, err = sender.communicate(timeout=15)
                self.assertEqual(out.strip(), "True", err)
            finally:
                first.release()
            self.assertEqual(asked, [r"C:\Prog\App.exe"])

    def test_app_quits_only_for_its_own_program(self):
        from windhover.ui.app import quit_if_ours
        with tempfile.TemporaryDirectory() as d:
            quits = []
            app = SimpleNamespace(quit=lambda: quits.append(1),
                                  settings_path=str(Path(d) / "settings.json"))
            self.assertFalse(quit_if_ours(app, r"C:\Somewhere\Else.exe"))
            self.assertEqual(quits, [])
            self.assertIn("ignored", (Path(d) / "error.log").read_text(encoding="utf-8"))
            import sys
            self.assertTrue(quit_if_ours(app, sys.executable))
            self.assertEqual(quits, [1])

    def test_watch_quit_without_a_crash_log_does_nothing(self):
        crashlog.watch_quit(0.01)   # tests never have a crash log open


if __name__ == "__main__":
    unittest.main()
