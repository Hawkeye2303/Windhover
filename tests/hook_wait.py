"""Waiting for real keyboard helper processes in tests (1.0.0.4).

The tests that start a real helper (tests/test_keyboard_hook.py, tests/test_ui.py) once
waited a fixed 10 s for it; a busy laptop (the full suite's three processes, a game) can take
longer to start a Python process, and the wait ran out. Now they wait for the helper's own
signals: its "ready" line (`KeyboardHookProcess.became_ready`, or the line itself on a raw
process), its error, its end. The limit is only a guard against a hang and is generous: a
helper that is ready after 1 s still passes after 1 s. What the tests check is unchanged.

A helper refused because another helper holds its lock (`keyboard_hook.LOCK_REFUSED`) skips
the test with the reason: that is another Windhover on this PC, not a fault in the code.
The tests use their own lock names, so this should never happen.
"""
import queue
import threading
import time
import unittest

HELPER_LIMIT_S = 120.0
"""At most this long for a helper to start, end or be noticed: a guard, never a pause."""

LOCK_SKIP = ("another Windhover's keyboard helper holds the lock {lock!r} (quit that "
             "Windhover, or give the test its own lock): not a fault of the code")


def wait_signal(qt, done, signals, limit: float = HELPER_LIMIT_S) -> bool:
    """Runs Qt's event loop until done() is true, waking on each of `signals` (and on the
    limit, which only ends a hang). Returns done()."""
    from PySide6.QtCore import QEventLoop, QTimer
    end = time.monotonic() + limit
    loop = QEventLoop()
    guard = QTimer(singleShot=True)
    guard.timeout.connect(loop.quit)
    for sig in signals:
        sig.connect(loop.quit)
    try:
        while not done():
            left = end - time.monotonic()
            if left <= 0:
                break
            guard.start(max(1, min(int(left * 1000), 1000)))   # done() re-checked each second
            loop.exec()
    finally:
        guard.stop()
        for sig in signals:
            try:
                sig.disconnect(loop.quit)
            except (RuntimeError, TypeError):
                pass
    qt.processEvents()
    return done()


def wait_ready(test: unittest.TestCase, qt, client, limit: float = HELPER_LIMIT_S) -> None:
    """Waits for a KeyboardHookProcess's helper to say "ready"; skips if another helper holds
    its lock; fails with the reason if it ended or didn't answer within the limit."""
    from windhover.system.windows.keyboard_hook import LOCK_REFUSED
    errors: list[str] = []
    stopped: list[bool] = []
    on_error, on_stop = errors.append, (lambda: stopped.append(True))
    client.error.connect(on_error)
    client.stopped.connect(on_stop)
    t0 = time.monotonic()
    try:
        ok = wait_signal(qt, lambda: client.ready or LOCK_REFUSED in errors or bool(stopped),
                         [client.became_ready, client.error, client.stopped], limit)
    finally:
        client.error.disconnect(on_error)
        client.stopped.disconnect(on_stop)
    if LOCK_REFUSED in errors:
        test.skipTest(LOCK_SKIP.format(lock=client.lock_name))
    test.assertTrue(ok and client.ready,
                    f"keyboard helper not ready after {time.monotonic() - t0:.1f} s "
                    f"(limit {limit:.0f} s; ended: {bool(stopped)}; errors: {errors})")


def read_line(test: unittest.TestCase, proc, limit: float = HELPER_LIMIT_S) -> str:
    """The next line a raw helper process (subprocess.Popen, text mode) writes, waiting for
    it at most `limit` seconds; "" when its output ended. Fails on the limit."""
    lines: queue.SimpleQueue = queue.SimpleQueue()
    threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()
    try:
        return lines.get(timeout=limit).strip()
    except queue.Empty:
        test.fail(f"no line from the helper within {limit:.0f} s")


def read_ready(test: unittest.TestCase, proc, lock: str = "",
               limit: float = HELPER_LIMIT_S) -> None:
    """A raw helper's first line must be "ready"; skips if another helper holds `lock`."""
    from windhover.system.windows.keyboard_hook import LOCK_REFUSED
    line = read_line(test, proc, limit)
    if line == f"error {LOCK_REFUSED}":
        test.skipTest(LOCK_SKIP.format(lock=lock))
    test.assertEqual(line, "ready")
