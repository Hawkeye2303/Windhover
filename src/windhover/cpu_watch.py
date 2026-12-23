"""A safety log for a CPU spin (v0.46.11, review C-4: one test process once used a full core
for minutes; never reproduced, cause unknown).

A daemon thread wakes every INTERVAL_S (5 s; nothing faster) and compares this process's
CPU time with the wall time. When the app has used more than THRESHOLD (50 %) of one core
for SUSTAIN_S (30 s) in a row, it writes once per run of the app, to error.log in the
userdata folder: every Python thread's name and CPU time so far, and every thread's stack
taken three times half a second apart (where the busy part keeps being). Then it ends.
A thread, not a Qt timer, so it still reports when the UI thread itself is stuck.
Only this process's own numbers and code locations are written, and since 1.0.14.7 what the
main window showed (page, tab, theme, size, state: `MainWindow.state_line`, words of the app
itself): no game data, no input, no names, no item text.
Started only by `ui/app.main`, stopped when the app quits.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
import traceback
from pathlib import Path

INTERVAL_S = 5.0
THRESHOLD = 0.5
"""Share of one core."""
SUSTAIN_S = 30.0


class BusyCheck:
    """The decision alone (tests drive it): feed (process CPU seconds, wall seconds) every
    interval; True once, when the share stayed above THRESHOLD for SUSTAIN_S."""

    def __init__(self, cpu: float, now: float):
        self.last_cpu, self.last_now = cpu, now
        self.busy_since: float | None = None
        self.fired = False

    def step(self, cpu: float, now: float) -> bool:
        elapsed = now - self.last_now
        share = (cpu - self.last_cpu) / elapsed if elapsed > 0 else 0.0
        start = self.last_now
        self.last_cpu, self.last_now = cpu, now
        if self.fired:
            return False
        if share <= THRESHOLD:
            self.busy_since = None
            return False
        if self.busy_since is None:
            self.busy_since = start
        if now - self.busy_since >= SUSTAIN_S:
            self.fired = True
            return True
        return False


def _thread_cpu_seconds(native_id: int) -> float | None:
    """A thread's CPU time so far (Windows; None elsewhere or when it can't be read)."""
    if sys.platform != "win32" or not native_id:
        return None
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    k32.OpenThread.restype = wintypes.HANDLE
    k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.GetThreadTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenThread(0x0800, False, native_id)   # THREAD_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetThreadTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        kernel, user = times[2], times[3]
        ticks = ((kernel.dwHighDateTime << 32) + kernel.dwLowDateTime
                 + (user.dwHighDateTime << 32) + user.dwLowDateTime)
        return ticks / 1e7
    finally:
        k32.CloseHandle(handle)


def busy_report(samples: int = 3, pause: float = 0.5) -> str:
    """Which part of the app is busy: each Python thread's CPU time and its stacks."""
    names = {t.ident: t for t in threading.enumerate()}
    lines = ["Threads (CPU seconds since they started):"]
    for ident, thread in names.items():
        seconds = _thread_cpu_seconds(getattr(thread, "native_id", 0) or 0)
        shown = "?" if seconds is None else f"{seconds:.1f}"
        lines.append(f"  {thread.name}: {shown}")
    me = threading.get_ident()
    for n in range(samples):
        if n:
            time.sleep(pause)
        lines.append(f"Stacks, sample {n + 1} of {samples}:")
        for ident, frame in sys._current_frames().items():
            if ident == me:
                continue
            thread = names.get(ident)
            lines.append(f"  Thread {thread.name if thread else ident}:")
            lines.extend("    " + entry.rstrip().replace("\n", "\n    ")
                         for entry in traceback.format_stack(frame)[-12:])
    return "\n".join(lines)


class CpuWatch:
    def __init__(self, folder: Path, *, cpu=time.process_time, clock=time.monotonic,
                 interval: float = INTERVAL_S, report=busy_report, shown=None):
        """shown: () -> (clock time, text) or None: what the main window showed, noted by the
        UI thread itself (`OverlayApp.window_state`), so this thread never touches Qt."""
        self.folder = Path(folder)
        self._cpu, self._clock, self.interval = cpu, clock, max(INTERVAL_S, interval)
        self._report = report
        self.shown = shown
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.written: Path | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="cpu-watch", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(1.0)

    def _run(self) -> None:
        check = BusyCheck(self._cpu(), self._clock())
        while not self._stop.wait(self.interval):
            if check.step(self._cpu(), self._clock()):
                self.write()
                return   # once per run of the app

    def _shown_line(self) -> str:
        state = self.shown() if self.shown is not None else None
        if not state:
            return ""
        noted, text = state   # older than a tick or two: the UI thread itself is stuck
        return f"{text} (noted {max(0.0, self._clock() - noted):.0f} s before)\n"

    def write(self) -> Path | None:
        from .errorlog import note
        try:
            report = self._shown_line() + self._report()
        except Exception:   # the report must never take the app down
            report = "".join(traceback.format_exc())
        self.written = note(self.folder, f"CPU above {THRESHOLD:.0%} of one core for "
                                         f"{SUSTAIN_S:.0f} s: which part is busy\n{report}")
        return self.written
