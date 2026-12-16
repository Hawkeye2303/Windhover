"""The built exe checks certificates with Windows too (1.0.0.2; docs/pricing.md 4c
"Certificates"): `<APP_NAME>.exe --tls-check` (tls_check.py) run on the PyInstaller build in
.build-tools/dist, which tools/build_installer.bat makes. Skipped without a build, or with a
build of another version.

The online part (a handshake with api.github.com, as the updater's) runs only with
WINDHOVER_ONLINE_TESTS=1, since the suite never reaches the network by default (CLAUDE.md
section 6), and is skipped with the reason when the machine is offline."""
import ctypes
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.tls_server import LoopbackServer
from windhover import APP_NAME, APP_VERSION

ROOT = Path(tests.__file__).resolve().parents[1]
EXE = ROOT / ".build-tools" / "dist" / APP_NAME / f"{APP_NAME}.exe"
ONLINE = os.environ.get("WINDHOVER_ONLINE_TESTS") == "1"


def exe_version(path: Path) -> str:
    """The ProductVersion packaging/windhover.spec writes into the exe, read from the file
    without running it: a build older than 1.0.0.2 has no --tls-check and would start the
    app instead (and wake a running copy's main window)."""
    version = ctypes.WinDLL("version")
    version.GetFileVersionInfoSizeW.argtypes = (ctypes.c_wchar_p, ctypes.c_void_p)
    version.GetFileVersionInfoW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint,
                                            ctypes.c_void_p)
    version.VerQueryValueW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p,
                                       ctypes.c_void_p)
    size = version.GetFileVersionInfoSizeW(str(path), None)
    data = ctypes.create_string_buffer(size)
    if not size or not version.GetFileVersionInfoW(str(path), 0, size, data):
        return ""
    text, length = ctypes.c_wchar_p(), ctypes.c_uint()
    if not version.VerQueryValueW(data, r"\StringFileInfo\040904B0\ProductVersion",
                                  ctypes.byref(text), ctypes.byref(length)):
        return ""
    return text.value or ""


def tls_check(target: str) -> tuple[int, dict]:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "tls.json"
        done = subprocess.run([str(EXE), "--tls-check", target, "--out", str(out)],
                              timeout=90, check=False)
        return done.returncode, json.loads(out.read_text(encoding="utf-8"))


class FrozenTlsTests(unittest.TestCase):
    def setUp(self):
        if not EXE.is_file():
            self.skipTest(f"no frozen build at {EXE} (tools\\build_installer.bat makes one)")
        built = exe_version(EXE)
        if built != APP_VERSION:
            self.skipTest(f"the frozen build is {built or 'of unknown version'}, this source is "
                          f"{APP_VERSION}: run tools\\build_installer.bat first")

    def run_check(self, target: str) -> tuple[int, dict]:
        code, report = tls_check(target)
        self.assertEqual(report.get("version"), APP_VERSION)
        return code, report

    def assert_windows_context(self, report: dict) -> None:
        self.assertTrue(report["frozen"])
        self.assertEqual(report["context"], "truststore._api.SSLContext")
        self.assertEqual((report["verify_mode"], report["check_hostname"]), ("CERT_REQUIRED", True))

    def test_the_built_exe_asks_windows_and_refuses_an_unknown_root(self):
        with LoopbackServer() as server:
            code, report = self.run_check(f"localhost:{server.port}")
        self.assert_windows_context(report)
        self.assertEqual((code, report["result"]), (1, "refused"), report)
        self.assertIn("isn't trusted by Windows", report["detail"])

    @unittest.skipUnless(ONLINE, "online part: set WINDHOVER_ONLINE_TESTS=1 (the suite stays "
                                 "offline by default, CLAUDE.md section 6)")
    def test_the_built_exe_reaches_github(self):
        code, report = self.run_check("api.github.com")
        if report["result"] == "network":
            self.skipTest(f"offline: {report['detail']}")
        self.assert_windows_context(report)
        self.assertEqual((code, report["result"]), (0, "ok"), report)


if __name__ == "__main__":
    unittest.main()
