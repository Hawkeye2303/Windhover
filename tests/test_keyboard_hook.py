"""The keyboard hook helper (system/windows/keyboard_hook.py): it swallows only this tool's
hotkeys, passes everything else at once, never keeps or sends key data, and its callback
stays far under 1 ms."""
import ast
import queue
import random
import statistics
import subprocess
import sys
import time
import unittest
import uuid
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.system.windows import keyboard_hook as kh
from windhover.hotkeys.game_window import GameWindowMatcher
from windhover.system.windows.keyboard_hook import HotkeyMatcher, format_on, parse_on
from windhover.hotkeys.manager import MOD_ALT, MOD_CONTROL, HotkeyManager
from tests.hook_wait import HELPER_LIMIT_S, read_line, read_ready, wait_ready, wait_signal
from tests.test_hotkeys import GAME, OTHER, FakeBackend

D, F5, C = ord("D"), 0x74, ord("C")
CTRL_ALT = MOD_CONTROL | MOD_ALT
HOOK_FILE = Path(kh.__file__)


def matcher():
    return HotkeyMatcher({(CTRL_ALT, D): "price_check", (0, F5): "hideout"})


class MatcherTests(unittest.TestCase):
    def test_hotkey_press_is_swallowed_and_reported_once(self):
        m = matcher()
        mods = lambda: CTRL_ALT
        self.assertEqual(m.decide(D, True, False, mods), (True, "price_check"))
        self.assertEqual(m.decide(D, True, False, mods), (True, None))    # auto-repeat
        self.assertEqual(m.decide(D, False, False, mods), (True, None))   # its key-up
        self.assertEqual(m.held, set())
        self.assertEqual(m.decide(F5, True, False, lambda: 0), (True, "hideout"))

    def test_other_keys_pass_untouched_without_reading_anything(self):
        m = matcher()
        def never():
            raise AssertionError("modifiers read for a key that isn't a hotkey key")
        for vk in (ord("W"), ord("A"), ord("S"), C, 0x0D, 0x20):
            self.assertEqual(m.decide(vk, True, False, never), (False, None))
            self.assertEqual(m.decide(vk, False, False, never), (False, None))

    def test_same_key_with_other_modifiers_passes(self):
        m = matcher()
        self.assertEqual(m.decide(D, True, False, lambda: 0), (False, None))          # plain D: moving
        self.assertEqual(m.decide(D, True, False, lambda: MOD_CONTROL), (False, None))
        self.assertEqual(m.decide(D, True, False, lambda: -1), (False, None))         # Win held
        self.assertEqual(m.decide(D, False, False, lambda: 0), (False, None))
        self.assertEqual(m.held, set())

    def test_injected_keys_never_trigger(self):
        """Only real key presses: another tool's (or our own) SendInput passes through."""
        m = matcher()
        self.assertEqual(m.decide(D, True, True, lambda: CTRL_ALT), (False, None))
        self.assertEqual(m.held, set())

    def test_our_marker_or_the_injected_flag_is_not_a_real_press(self):
        """v0.51.7: our own keys are known by Windows' injected flag and by our marker."""
        self.assertFalse(kh.not_a_real_press(0, 0))
        self.assertTrue(kh.not_a_real_press(kh.LLKHF_INJECTED, 0))
        self.assertTrue(kh.not_a_real_press(0, kh.OWN_INPUT_MARKER))
        self.assertTrue(kh.not_a_real_press(kh.LLKHF_INJECTED, kh.OWN_INPUT_MARKER))
        self.assertFalse(kh.not_a_real_press(0x01, 12345))   # an extended key, someone's info

    def test_own_copy_passes_while_the_loot_key_is_held(self):
        """v0.51.0: loot mode's hotkey is Ctrl+Alt+C itself. The user's real C is swallowed
        and held; the app's injected C (its one copy) must reach the game, down and up, and
        the real C's key-up is still swallowed. Before, the injected C counted as a repeat
        of the held key and was swallowed, so the game never copied."""
        C = ord("C")
        m = HotkeyMatcher({(CTRL_ALT, C): "loot_copy"})
        self.assertEqual(m.decide(C, True, False, lambda: CTRL_ALT), (True, "loot_copy"))
        self.assertEqual(m.decide(C, True, True, lambda: CTRL_ALT), (False, None))   # our copy
        self.assertEqual(m.decide(C, False, True, lambda: CTRL_ALT), (False, None))
        self.assertEqual(m.held, {C})
        self.assertEqual(m.decide(C, False, False, lambda: CTRL_ALT), (True, None))  # real up
        self.assertEqual(m.held, set())

    def test_no_key_data_is_kept(self):
        """After any amount of typing, the only state is the hotkey keys held right now."""
        m = matcher()
        rnd = random.Random(1)
        for _ in range(5000):
            m.decide(rnd.randrange(1, 255), rnd.random() < 0.5, rnd.random() < 0.1,
                     lambda: rnd.choice((0, MOD_CONTROL, CTRL_ALT, -1)))
        self.assertLessEqual(m.held, {D, F5})
        self.assertEqual(set(vars(m)), {"keys", "vks", "held"})
        self.assertEqual(m.keys, {(CTRL_ALT, D): "price_check", (0, F5): "hideout"})

    def test_protocol_lines(self):
        line = format_on({"price_check": (3, 68), "hideout": (0, 116)})
        self.assertEqual(line, "on hideout:0:116 price_check:3:68")
        self.assertEqual(parse_on(line), {(0, 116): "hideout", (3, 68): "price_check"})
        with self.assertRaises(ValueError):
            parse_on("on rm -rf:0:1")


class HookCodeRulesTests(unittest.TestCase):
    """The hook code never stores, logs or transmits key data (checked in the source)."""

    def setUp(self):
        self.tree = ast.parse(HOOK_FILE.read_text(encoding="utf-8"))

    def test_only_stdlib_basics_are_imported(self):
        names = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        self.assertEqual(names, {"os", "queue", "sys", "threading", "ctypes",
                                 "hotkeys"})   # hotkeys/own_input.py: three numbers and a marker
        # os: only the test switch (v0.56.3)
        uses = {n.attr for n in ast.walk(self.tree) if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name) and n.value.id == "os"}
        self.assertEqual(uses, {"environ"})

    def test_no_files_logging_or_printing(self):
        calls = {getattr(n.func, "id", getattr(n.func, "attr", None))
                 for n in ast.walk(self.tree) if isinstance(n, ast.Call)}
        for banned in ("open", "print", "log", "info", "debug", "warning", "dump", "dumps",
                       "send", "sendall", "urlopen", "connect"):
            self.assertNotIn(banned, calls)

    def test_output_is_only_the_protocol(self):
        """stdout is written in _send only, and _send gets fixed text or 'hit <action>'."""
        writers = [n for n in ast.walk(self.tree) if isinstance(n, ast.FunctionDef)
                   and any(isinstance(c, ast.Attribute) and c.attr == "write"
                           for c in ast.walk(n))]
        self.assertEqual([f.name for f in writers], ["_send"])
        for call in ast.walk(self.tree):
            if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "_send":
                names = {n.id for n in ast.walk(call.args[0]) if isinstance(n, ast.Name)}
                self.assertLessEqual(names, {"action"}, ast.unparse(call))

    def test_the_hook_lives_only_in_keyboard_hook_py_and_is_keyboard_only(self):
        from tests.test_hotkeys import SRC, IsolationTests
        for path in SRC.rglob("*.py"):
            code = IsolationTests.code_only(path)
            if path != HOOK_FILE:
                for word in ("SetWindowsHookEx", "CallNextHookEx", "WH_KEYBOARD_LL", "WH_MOUSE"):
                    self.assertNotIn(word, code, path)
        code = IsolationTests.code_only(HOOK_FILE)
        self.assertIn("WH_KEYBOARD_LL = 13", code)
        self.assertEqual(code.count("SetWindowsHookExW(WH_KEYBOARD_LL"), 1)
        self.assertNotIn("WH_MOUSE", code)

    def test_no_foreground_permission_on_a_press(self):
        """1.0.2.14: the helper no longer lets the app take the front on a hotkey press
        (nothing used it; the windows a press opens never activate), and no code of ours
        gives or takes the front through Windows' foreground calls."""
        from tests.test_hotkeys import SRC, IsolationTests
        for path in SRC.rglob("*.py"):
            code = IsolationTests.code_only(path)
            for word in ("AllowSetForegroundWindow", "SetForegroundWindow"):
                self.assertNotIn(word, code, path)

    def test_hits_carry_only_configured_action_names(self):
        """What the callback reports comes from the matcher's own key table."""
        m = matcher()
        reported = set()
        rnd = random.Random(2)
        for _ in range(3000):
            _, action = m.decide(rnd.choice((D, F5, C, 65)), rnd.random() < 0.6, False,
                                 lambda: rnd.choice((0, CTRL_ALT)))
            if action:
                reported.add(action)
        self.assertLessEqual(reported, {"price_check", "hideout"})


class FakeHook:
    def __init__(self):
        self.calls = []

    def set_keys(self, keys):
        self.calls.append(keys)


class ManagerHookTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.hook = FakeHook()
        self.now = 100.0
        self.manager = HotkeyManager(self.backend, GameWindowMatcher(frozenset({GAME[0]}),
                                                                     frozenset({GAME[1]})),
                                     {"hideout": "F5", "price_check": "Ctrl+Alt+D"},
                                     clock=lambda: self.now, hook=self.hook)

    def focus(self, window):
        self.backend.window = window
        self.manager.update_focus()

    def test_hook_only_while_game_in_front_and_only_registered_keys(self):
        self.manager.update_focus()
        self.assertEqual(self.hook.calls, [])
        self.focus(GAME)
        self.assertEqual(self.hook.calls[-1], {"hideout": (0, F5), "price_check": (CTRL_ALT, D)})
        self.focus(OTHER)
        self.assertIsNone(self.hook.calls[-1])
        self.backend.refuse = True                      # another app owns the keys
        self.focus(GAME)
        self.assertEqual(self.hook.calls[-1], {})      # so the hook leaves them alone
        self.manager.shutdown()
        self.assertIsNone(self.hook.calls[-1])

    def test_loot_key_is_given_to_the_hook_only_while_enabled(self):
        from windhover.hotkeys.manager import LOOT_KEY
        manager = HotkeyManager(self.backend, GameWindowMatcher(frozenset({GAME[0]}),
                                                                frozenset({GAME[1]})),
                                {"hideout": "F5", "price_check": "Ctrl+Alt+D"},
                                clock=lambda: self.now, hook=self.hook,
                                optional={"loot_copy": LOOT_KEY})
        self.backend.window = GAME
        manager.update_focus()
        self.assertNotIn("loot_copy", self.hook.calls[-1])
        manager.set_enabled("loot_copy", True)
        self.assertEqual(self.hook.calls[-1]["loot_copy"], (CTRL_ALT, ord("C")))
        self.assertEqual(self.hook.calls[-1]["price_check"], (CTRL_ALT, D))
        manager.set_enabled("loot_copy", False)
        self.assertNotIn("loot_copy", self.hook.calls[-1])

    def test_hook_hit_runs_the_single_action_with_focus_recheck(self):
        from windhover.hotkeys.copy import item_copy_events
        self.focus(GAME)
        self.assertTrue(self.manager.on_hook_hit("price_check"))
        self.assertEqual(self.backend.sent, [item_copy_events(ctrl_held=True, alt_held=True)])
        self.assertFalse(self.manager.on_hook_hit("price_check"))   # within 1 s
        self.now += 2
        self.backend.window = OTHER                     # focus moved, poll not run yet
        self.assertFalse(self.manager.on_hook_hit("price_check"))
        self.assertFalse(self.manager.on_hook_hit("loot_log"))     # not configured
        self.assertEqual(len(self.backend.sent), 1)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class HookCallbackTimingTests(unittest.TestCase):
    def test_callback_takes_well_under_a_millisecond(self):
        """The real callback (ctypes, as Windows calls it), for ordinary keys and for a
        hotkey press. Measured: median ~10 µs, p99 6–22 µs; the bound is 1 ms at the median
        (review K-1, v0.76.11: a busy thread elsewhere in the test process holds Python's
        lock up to 5 ms per switch, which raised single callbacks to 19 ms and the p99 with
        them; the helper's own process has one thread). The modifier keys are read from the
        real keyboard as in the helper (the same calls), but taken as none held, so Shift,
        Ctrl or Alt held by the user (another window, a remote session) can't fail it."""
        import ctypes
        from unittest import mock
        real_read = kh.held_modifiers
        patcher = mock.patch.object(kh, "held_modifiers", lambda: real_read() and 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        hits = queue.SimpleQueue()
        ref = [matcher()]
        proc = kh.make_hook_proc(ref, hits)
        info = kh.KBDLLHOOKSTRUCT(vkCode=ord("W"), scanCode=0x11, flags=0, time=0, dwExtraInfo=0)
        ptr = ctypes.addressof(info)
        times = {}
        for label, vk in (("ordinary key", ord("W")), ("hotkey key", F5)):
            info.vkCode = vk
            samples = []
            for i in range(2000):
                start = time.perf_counter_ns()
                proc(0, kh.WM_KEYDOWN if i % 2 == 0 else kh.WM_KEYUP, ptr)
                samples.append(time.perf_counter_ns() - start)
            samples.sort()
            times[label] = (statistics.median(samples) / 1000, samples[int(len(samples) * 0.99)] / 1000)
            self.assertLess(statistics.median(samples), 1_000_000, label)
        print(f"\nhook callback µs (median, p99): {times}", file=sys.stderr)
        self.assertFalse(hits.empty())   # the hotkey presses were reported (F5 without modifiers)


def _alive(pid: int) -> bool:
    """Whether the process `pid` is still running (only looks, never touches it)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.WaitForSingleObject.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k.OpenProcess(0x00100000, False, pid)   # SYNCHRONIZE
    if not handle:
        return False
    try:
        return k.WaitForSingleObject(handle, 0) == 0x102   # WAIT_TIMEOUT: still running
    finally:
        k.CloseHandle(handle)


def _image(pid: int) -> str:
    """The program file of the process `pid`."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.QueryFullProcessImageNameW.argtypes = (ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD))
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    try:
        k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
    finally:
        k.CloseHandle(handle)
    return buf.value


def _wait_gone(pid: int, seconds: float = HELPER_LIMIT_S) -> bool:
    """True once the process is gone (at once if it is); False only after the limit."""
    end = time.monotonic() + seconds
    while _alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not _alive(pid)


def _test_lock() -> str:
    """A lock of the test's own: never the running app's helper's."""
    return f"windhover-test-{uuid.uuid4().hex}"


SRC = str(HOOK_FILE.parents[3])


def _helper(parent_pid: int, lock: str | None = None) -> subprocess.Popen:
    args = [sys.executable, "-m", "windhover.system.windows.keyboard_hook", str(parent_pid)]
    if lock:
        args += ["--lock", lock]
    return subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                            cwd=SRC)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class HelperProcessTests(unittest.TestCase):
    """Real helper processes, never hooking: tests/__init__.py sets WINDHOVER_KEY_HOOK_OFF."""

    def setUp(self):
        self.assertEqual(kh.os.environ.get(kh.NO_HOOK_ENV), "1")

    def test_helper_starts_hooks_unhooks_and_exits_when_the_app_closes_its_input(self):
        proc = _helper(0)
        try:
            read_ready(self, proc)
            proc.stdin.write("on price_check:3:68\n")
            proc.stdin.flush()
            time.sleep(0.3)
            proc.stdin.write("off\n")
            proc.stdin.flush()
            proc.stdin.close()                  # the app quits: the helper must end
            self.assertEqual(proc.wait(HELPER_LIMIT_S), 0)
            self.assertEqual(proc.stdout.read(), "")   # no error, no output at all
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.stdout.close()

    def started_client(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # as the UI tests
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 not installed")
        from windhover.system.windows.hook_client import KeyboardHookProcess
        app = QApplication.instance() or QApplication([])
        client = KeyboardHookProcess(lock_name=_test_lock())
        self.addCleanup(client.close)
        stopped = []
        client.stopped.connect(lambda: stopped.append(True))
        client.start()
        wait_ready(self, app, client)
        return app, client, stopped

    def test_a_helper_ended_from_outside_is_noticed_once(self):
        # v0.46.7 (review C-1): as if ended in Task Manager; before, nothing noticed it,
        # `ready` stayed True and start() did nothing because the dead process was kept
        app, client, stopped = self.started_client()
        client.set_keys({"price_check": (CTRL_ALT, D)})
        proc = client._proc
        proc.kill()
        self.assertTrue(wait_signal(app, lambda: stopped, [client.stopped]))
        app.processEvents()
        self.assertEqual(stopped, [True])
        self.assertIsNone(client._proc)
        self.assertFalse(client.ready)
        client.set_keys(None)        # writes nothing to a dead process, no error
        client.close()               # nothing left to close
        self.assertEqual(stopped, [True])

    def test_a_normal_close_is_not_a_stop(self):
        app, client, stopped = self.started_client()
        client.close()
        for _ in range(20):
            app.processEvents()
        self.assertEqual(stopped, [])

    def test_app_client_starts_the_helper_and_closes_it(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # as the UI tests
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 not installed")
        from windhover.system.windows.hook_client import KeyboardHookProcess
        app = QApplication.instance() or QApplication([])   # the UI tests reuse it
        client = KeyboardHookProcess(lock_name=_test_lock())
        self.addCleanup(client.close)
        errors = []
        client.error.connect(errors.append)
        client.start()
        wait_ready(self, app, client)
        client.set_keys({"price_check": (CTRL_ALT, D)})
        client.set_keys(None)
        proc = client._proc
        client.close()
        # ended: by its own quit, or on a slow machine after 1.5 s by its handle, which gives
        # another exit code (review K-2, v0.76.11): how doesn't matter, only that it ended
        self.assertEqual(proc.state(), proc.ProcessState.NotRunning)
        self.assertEqual(errors, [])

    # --- one helper per app, none left behind (v0.56.3) ---------------------------------

    def test_the_helper_is_one_process_on_the_real_interpreter_in_a_job(self):
        # before: the venv's pythonw.exe is a launcher, so each helper was two processes
        # and a kill of the launcher (close()'s last step, End task) left the real one
        from windhover.system.windows.processes import base_interpreter
        app, client, _stopped = self.started_client()
        pid = client.helper_pid()
        self.assertEqual(Path(_image(pid)).resolve(),
                         Path(base_interpreter(windowless=True)).resolve())
        self.assertEqual(client._job.active(), 1)      # nothing else started with it
        client.close()
        self.assertTrue(_wait_gone(pid))
        self.assertIsNone(client._job)

    def test_a_second_helper_with_the_same_lock_refuses_to_run(self):
        lock = _test_lock()
        first = _helper(0, lock)
        try:
            read_ready(self, first, lock)
            second = _helper(0, lock)
            try:
                self.assertEqual(read_line(self, second), f"error {kh.LOCK_REFUSED}")
                self.assertEqual(second.wait(HELPER_LIMIT_S), 3)
            finally:
                if second.poll() is None:
                    second.kill()
                second.stdin.close()
                second.stdout.close()
            self.assertIsNone(first.poll())             # the first one keeps running
        finally:
            first.stdin.close()
            self.assertEqual(first.wait(HELPER_LIMIT_S), 0)
            first.stdout.close()
        third = _helper(0, lock)                        # the lock is free again
        try:
            read_ready(self, third, lock)
        finally:
            third.stdin.close()
            third.wait(HELPER_LIMIT_S)
            third.stdout.close()

    def test_a_lock_held_by_another_helper_skips_with_the_reason(self):
        # 1.0.0.4: another Windhover's helper holding the lock is not a fault of the code:
        # the waiting test is skipped, saying why, instead of failing after a fixed time
        lock = _test_lock()
        holder = _helper(0, lock)
        try:
            read_ready(self, holder, lock)
            import os
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from PySide6.QtWidgets import QApplication
            from windhover.system.windows.hook_client import KeyboardHookProcess
            app = QApplication.instance() or QApplication([])
            client = KeyboardHookProcess(lock_name=lock)
            self.addCleanup(client.close)
            client.start()
            with self.assertRaises(unittest.SkipTest) as skipped:
                wait_ready(self, app, client)
            self.assertIn("another Windhover's keyboard helper holds the lock",
                          str(skipped.exception))
            self.assertIn(lock, str(skipped.exception))
        finally:
            holder.stdin.close()
            holder.wait(HELPER_LIMIT_S)
            holder.stdout.close()

    def test_the_helper_ends_when_its_app_ends_even_with_its_input_open(self):
        # an app that crashed or was ended in Task Manager: its end of the pipe may stay
        # open (here we keep it open), the helper must end anyway
        app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            proc = _helper(app.pid, _test_lock())
            try:
                read_ready(self, proc)
                app.kill()
                app.wait(HELPER_LIMIT_S)
                self.assertEqual(proc.wait(HELPER_LIMIT_S), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.stdin.close()
                proc.stdout.close()
        finally:
            if app.poll() is None:
                app.kill()
                app.wait(5)

    def test_no_helper_survives_a_crashed_app(self):
        # a whole app process with its client, ended without any clean-up
        script = (
            "import os, sys, time\n"
            "os.environ['QT_QPA_PLATFORM'] = 'offscreen'\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from PySide6.QtWidgets import QApplication\n"
            "from windhover.system.windows.hook_client import KeyboardHookProcess\n"
            "app = QApplication([])\n"
            "client = KeyboardHookProcess(lock_name=sys.argv[2])\n"
            "client.start()\n"
            "from PySide6.QtCore import QEventLoop\n"
            "loop = QEventLoop()\n"
            "client.became_ready.connect(loop.quit)\n"
            "client.stopped.connect(loop.quit)\n"
            "if not client.ready:\n"
            "    loop.exec()\n"                         # until "ready" or its end, no fixed time
            "print(client.helper_pid() if client.ready else 'not ready', flush=True)\n"
            "time.sleep(600)\n")
        fake_app = subprocess.Popen([sys.executable, "-c", script, SRC, _test_lock()],
                                    stdout=subprocess.PIPE, text=True)
        try:
            line = read_line(self, fake_app)             # the guard ends a hang
            self.assertTrue(line.isdigit(), f"the test app's helper: {line!r}")
            pid = int(line)
            self.assertTrue(pid and _alive(pid))
            fake_app.kill()                              # the crash
            fake_app.wait(HELPER_LIMIT_S)
            self.assertTrue(_wait_gone(pid))
        finally:
            if fake_app.poll() is None:
                fake_app.kill()
                fake_app.wait(HELPER_LIMIT_S)
            fake_app.stdout.close()

    def test_a_restart_leaves_no_old_helper_and_never_a_second_one(self):
        app, client, stopped = self.started_client()
        old = client.helper_pid()
        client.start()                                   # already running: nothing new
        self.assertEqual(client.helper_pid(), old)
        client._proc.kill()                              # ends by itself
        self.assertTrue(wait_signal(app, lambda: stopped, [client.stopped]))
        self.assertTrue(_wait_gone(old))
        self.assertIsNone(client._job)                   # the old job was ended
        client.start()                                   # the app's restart
        wait_ready(self, app, client)
        new = client.helper_pid()
        self.assertNotEqual(new, old)
        self.assertTrue(_alive(new))
        self.assertEqual(client._job.active(), 1)
        client.close()
        self.assertTrue(_wait_gone(new))


if __name__ == "__main__":
    unittest.main()
