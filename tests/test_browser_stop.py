"""The browser extension's native host ends for an update or an uninstall (1.0.1.40, the
audit of 2026-12-16, finding 4; src/windhover/system/windows/browser_host.py, docs/installer.md "Closing
the app").

The host is the installed exe started by Chrome or Edge, not by the app, so the app's quit
never ended it and `--quit` failed while a trade tab was open: a silent update was
cancelled. These tests run real host processes (stdin held open, as Chrome does) on a copy
of the Python interpreter in a temporary folder, so `request_quit` can match "this exe"
without touching any other process; every event name carries a random tag, so the real
app's hosts are never asked to end. Nothing is installed or replaced.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from windhover import app_control
from windhover.browser import host as host_module

if sys.platform == "win32":
    from windhover.system.windows import browser_host as stop

SRC = Path(host_module.__file__).resolve().parents[2]
BASE = Path(getattr(sys, "_base_executable", "") or sys.executable).parent
DRIVER = """
import sys
from windhover.browser import host, messages
from windhover.system.windows import browser_host as stop
name, hang = sys.argv[1], sys.argv[2] == "hang"
watch = (lambda f: stop.watch((lambda: None) if hang else f, server_name=name))
print("ready", flush=True)
sys.exit(host.run(["host", messages.ALLOWED_ORIGIN], sys.stdin.buffer, sys.stdout.buffer,
                  send=lambda data: False, log=lambda *a: None, watch=watch))
"""


@unittest.skipUnless(sys.platform == "win32", "Windows events")
class BrowserHostStopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        folder = Path(cls._dir.name)
        for name in ("python.exe", "python313.dll", "python3.dll", "vcruntime140.dll",
                     "vcruntime140_1.dll"):
            if (BASE / name).is_file():
                shutil.copy2(BASE / name, folder / name)
        cls.exe = str(folder / "python.exe")
        cls.env = dict(os.environ, PYTHONHOME=str(BASE), PYTHONPATH=str(SRC),
                       PYTHONDONTWRITEBYTECODE="1")
        cls.env.pop("PYTHONSTARTUP", None)

    @classmethod
    def tearDownClass(cls):
        cls._dir.cleanup()

    def setUp(self):
        self.name = f"WindhoverTest-{uuid.uuid4().hex[:12]}"
        self.procs: list[subprocess.Popen] = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)
            for stream in (p.stdin, p.stdout):
                if stream is not None:
                    stream.close()

    def start(self, *args, host=False) -> subprocess.Popen:
        p = subprocess.Popen([self.exe, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=self.env,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), b"ready")
        if host:
            deadline = time.monotonic() + 10      # its marker exists once watch() ran
            while not stop.is_host(p.pid, self.name) and time.monotonic() < deadline:
                time.sleep(0.02)
        return p

    def host(self, hang=False) -> subprocess.Popen:
        return self.start("-c", DRIVER, self.name, "hang" if hang else "run", host=True)

    def test_a_host_ends_by_itself_with_code_0_when_asked(self):
        p = self.host()
        self.assertTrue(stop.is_host(p.pid, self.name))
        self.assertIsNone(p.poll())                       # waits for Chrome's next frame
        held = stop.Stop(self.name)
        try:
            self.assertEqual(p.wait(5), 0)
        finally:
            held.release()

    def test_a_host_started_during_the_stop_ends_at_once(self):
        held = stop.Stop(self.name)
        try:
            p = self.host()
            self.assertEqual(p.wait(5), 0)
        finally:
            held.release()
        again = self.host()                               # after it: runs as before
        time.sleep(0.3)
        self.assertIsNone(again.poll())

    def test_the_last_resort_ends_only_our_browser_hosts(self):
        hung = self.host(hang=True)                       # never ends by itself
        other = self.start("-c", "import sys, time; print('ready', flush=True); "
                                 "time.sleep(60)")        # the same exe, not a browser host
        self.assertTrue(stop.is_host(hung.pid, self.name))
        self.assertFalse(stop.is_host(other.pid, self.name))
        self.assertEqual(stop.end_hosts([hung.pid, other.pid], self.name), [hung.pid])
        hung.wait(5)
        time.sleep(0.2)
        self.assertIsNone(other.poll())

    def test_quit_closes_the_hosts_without_ending_anything_else(self):
        """`<exe> --quit` as the installer, uninstaller and update run it: a host that
        ends by itself and a hung one; exit code 0 (before: 1 after 20 s)."""
        quiet = self.host()
        hung = self.host(hang=True)
        sent = []
        began = time.monotonic()
        code = app_control.request_quit(self.exe, timeout=3, server_name=self.name,
                                        send=sent.append)
        self.assertEqual(code, 0)
        self.assertLess(time.monotonic() - began, 3 + app_control.HOST_GRACE)
        self.assertEqual(sent, [self.exe])                # the app was asked as before
        self.assertEqual(quiet.wait(5), 0)                # ended by itself
        self.assertEqual(hung.wait(5), 1)                 # the last resort
        # the stop ended with --quit: a host can run again (the extension reconnects)
        again = self.host()
        time.sleep(0.3)
        self.assertIsNone(again.poll())

    def test_quit_never_ends_a_process_that_is_not_a_browser_host(self):
        other = self.start("-c", "import sys, time; print('ready', flush=True); "
                                 "time.sleep(60)")
        code = app_control.request_quit(self.exe, timeout=1, server_name=self.name,
                                        send=lambda exe: False)
        self.assertEqual(code, 1)                         # still running: Setup asks
        self.assertIsNone(other.poll())


class HostRunTests(unittest.TestCase):
    """host.run with a stand-in watch (no Windows events, no exit of the test process)."""

    def test_a_stop_logs_and_ends_with_code_0(self):
        import io
        from windhover.browser import messages
        logged, ended, stops = [], [], []
        stdin = io.BytesIO()                              # end of input right away
        code = host_module.run(["host", messages.ALLOWED_ORIGIN], stdin, io.BytesIO(),
                               send=lambda d: False, log=lambda c, *a: logged.append(c),
                               watch=lambda f: stops.append(f) or True, end=ended.append)
        self.assertEqual(code, 0)
        stops[0]()                                        # the stop event was set
        self.assertEqual((logged, ended), (["stopped"], [0]))

    def test_started_during_a_stop_it_reads_nothing(self):
        import io
        from windhover.browser import messages
        stdin = io.BytesIO(b"\x05\x00\x00\x00hello")
        logged = []
        code = host_module.run(["host", messages.ALLOWED_ORIGIN], stdin, io.BytesIO(),
                               log=lambda c, *a: logged.append(c), watch=lambda f: False)
        self.assertEqual((code, logged, stdin.tell()), (0, ["stopped"], 0))

    def test_the_log_line_is_fixed_text(self):
        self.assertEqual(host_module.LOG_LINES["stopped"],
                         "ended: the app is being updated or removed")


if __name__ == "__main__":
    unittest.main()
