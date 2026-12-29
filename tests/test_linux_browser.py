"""The browser extension on Linux: the links in the browsers' folders, the start file, the app's socket
and the add-on for Firefox and Zen (system/linux/browser_*.py, browser/firefox.py)."""
import io
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import system_fakes
from windhover import system
from windhover.browser import firefox, host, install, messages
from windhover.system.linux import browser_host, browser_install

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(sys.platform == "win32", "links and sockets of a Unix system")
class BrowserTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="wh")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / ".config/google-chrome").mkdir(parents=True)
        environ = mock.patch.dict(os.environ, HOME=str(self.home), TMPDIR=str(self.home))
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop("XDG_CONFIG_HOME", None)
        places = mock.patch.object(browser_install, "BROWSERS", browser_install._places())
        places.start()
        self.addCleanup(places.stop)
        system_fakes.use(self, browser_install=browser_install, browser_host=browser_host)
        self.install = install.HostInstall(folder=self.home / "it's data" / "browser_host",
                                           python=Path(sys.executable))

    def test_install_and_remove(self):
        state = self.install.install()
        self.assertEqual(state.covered, ("Chrome", "Firefox", "Zen"))   # only browsers that are here
        links = [Path(browser_install.BROWSERS[b]) for b in ("Chrome", "Firefox")]
        chrome, fox = (json.loads(link.read_text(encoding="utf-8")) for link in links)
        self.assertEqual(chrome["allowed_origins"], [messages.ALLOWED_ORIGIN])
        self.assertEqual(fox["allowed_extensions"], [messages.FIREFOX_ID])
        self.assertNotIn("allowed_origins", fox)   # Firefox would refuse the whole description
        self.assertEqual(chrome["path"], fox["path"])
        self.assertFalse((self.home / ".config/chromium").exists())
        self.assertTrue(self.install.install().installed)   # again is fine
        self.assertFalse(self.install.remove().installed)
        self.assertEqual([p for p in links if os.path.lexists(p)], [])
        self.assertEqual(list(self.install.folder.iterdir()), [])

    def test_somebody_elses_entry_stays(self):
        self.install.install()
        link = Path(browser_install.BROWSERS["Chrome"])
        link.unlink()
        link.write_text("{}", encoding="utf-8")
        self.install.remove()
        self.assertEqual(link.read_text(encoding="utf-8"), "{}")
        with self.assertRaises(ValueError):
            browser_install.registry().delete(str(self.home / "other.json"))

    def test_the_start_file_runs_the_helper_for_our_extension_only(self):
        self.install.install()
        hello = json.dumps({"v": 1, "type": "hello"}).encode()
        frame = struct.pack("<I", len(hello)) + hello
        manifest = browser_install.BROWSERS["Firefox"]
        for arguments, code in (([messages.ALLOWED_ORIGIN], 0), ([manifest, messages.FIREFOX_ID], 0),
                                ([manifest, "other@somebody"], 2), ([messages.FIREFOX_ID], 2), ([], 2)):
            with self.subTest(arguments):
                done = subprocess.run([self.install.bat_path, *arguments], input=frame,
                                      capture_output=True, timeout=30,
                                      env={**os.environ, "FLATPAK_ID": "a.test",   # its log: not the real one
                                           "XDG_DATA_HOME": str(self.home / "data")})
                self.assertEqual(done.returncode, code, done.stderr)
                if code == 0:
                    self.assertEqual(json.loads(done.stdout[4:]), {
                        "v": 1, "type": "status", "app": False, "accepted": 0, "dropped": False,
                        "ask_version": True})

    def test_the_flatpaks_start_file(self):
        with mock.patch.object(browser_install, "FLATPAK_ID", "an.app"):
            text = browser_install.start_file(["/app/python", "-m", "x"], "/app/src")
        self.assertEqual(text.splitlines()[-1], 'exec flatpak run an.app --browser-host "$@"')
        self.assertNotIn("PYTHONPATH", text)

    def test_the_apps_socket(self):
        from windhover.local_pipe import SERVER_NAME
        self.assertFalse(host.send_to_app(b"x"))   # the app isn't running
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(self.home / SERVER_NAME))
        self.assertFalse(host.send_to_app(b"x"))   # left over from a crash: at once, no retries
        server.listen(1)
        self.assertTrue(host.send_to_app(b"listing"))
        client, _ = server.accept()
        with client:
            self.assertEqual(client.makefile("rb").read(), b"listing")

    def test_the_flatpaks_copy_of_the_extension_follows_an_update(self):
        shipped, copy = self.home / "shipped", self.home / "copy"
        (shipped / "icons").mkdir(parents=True)
        (shipped / "icons/a.png").write_bytes(b"1")
        install._copy_files(shipped, copy)
        self.assertEqual((copy / "icons/a.png").read_bytes(), b"1")
        (shipped / "icons/a.png").rename(shipped / "b.png")
        install._copy_files(shipped, copy)
        self.assertEqual([p.name for p in copy.rglob("*") if p.is_file()], ["b.png"])


class FirefoxTests(unittest.TestCase):
    def test_the_manifest_is_chromes_in_firefoxs_terms(self):
        chrome = json.loads((ROOT / "extension/manifest.json").read_text(encoding="utf-8"))
        ours = firefox.manifest(chrome)
        self.assertEqual(ours["background"], {"scripts": ["background.js"], "type": "module"})
        self.assertEqual(ours["browser_specific_settings"]["gecko"]["id"], messages.FIREFOX_ID)
        for key in ("permissions", "content_scripts", "version", "action", "icons"):
            self.assertEqual(ours[key], chrome[key])   # nothing more allowed than in Chrome
        self.assertEqual(set(ours) - set(chrome), {"browser_specific_settings"})

    def test_the_xpi_holds_the_extensions_files(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "x.xpi")
            firefox.write_xpi(ROOT / "extension", target)
            data = target.read_bytes()
            firefox.write_xpi(ROOT / "extension", target)
            self.assertEqual(target.read_bytes(), data)
        with zipfile.ZipFile(io.BytesIO(data)) as xpi:
            names = {p.relative_to(ROOT / "extension").as_posix()
                     for p in (ROOT / "extension").rglob("*") if p.is_file()}
            self.assertEqual(set(xpi.namelist()), names)
            self.assertEqual(xpi.read("background.js"), (ROOT / "extension/background.js").read_bytes())

    def test_only_a_system_with_firefox_accepts_it(self):
        system_fakes.use(self, "browser_install")
        self.assertFalse(system.browser_install.FIREFOX)
        self.assertEqual(host.run(["host", "/a.json", messages.FIREFOX_ID], io.BytesIO(), io.BytesIO(),
                                  log=lambda *a: None), 2)


if __name__ == "__main__":
    unittest.main()
