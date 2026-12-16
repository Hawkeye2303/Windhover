"""The app's side of the keyboard hook helper (hotkeys/keyboard_hook.py).

Starts the helper process once, tells it which hotkeys to swallow while PoE2 is in front
("on ...") and to remove the hook otherwise ("off"), and turns its "hit <action>" lines
into the `hit` signal. Event-driven (QProcess signals): no polling, no timer.
Closing the helper's input ends it, which removes the hook.

One helper per app, and none left behind (v0.56.3, the maintainer's Task Manager showed two
helper processes):
- it runs on the real pythonw.exe, not the virtual environment's launcher, which would
  start the real interpreter as a second process that a kill of the launcher leaves running;
- it sits in its own job object (winjob.py) that Windows ends with the app, also after a
  crash or an End task; close() and a restart end the old job before anything new starts;
- it holds a lock named after the user (`lock_name`) and refuses to run while another
  helper holds it, and it watches the app's process and ends with it (keyboard_hook.py).
"""
import os
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal

from ..config.paths import FROZEN
from ..launcher import KEYBOARD_HOOK, helper_command
from ..single_instance import SERVER_NAME
from ..winjob import KillOnCloseJob, base_interpreter
from .keyboard_hook import format_on

LOCK_NAME = f"{SERVER_NAME}-keyboard-helper"
"""The helper's lock (a named mutex in the user's session, named after the app's pipe):
one helper at a time."""


def _python_for_helper() -> str:
    """The real windowless interpreter (pythonw.exe), never the venv's launcher (v0.56.3)."""
    return base_interpreter(windowless=True)


class KeyboardHookProcess(QObject):
    hit = Signal(str)
    """A configured hotkey was pressed (its action name)."""
    became_ready = Signal()
    """The helper said "ready" (`ready` is True from then on): tests wait for it instead
    of a fixed time (1.0.0.4)."""
    error = Signal(str)
    stopped = Signal()
    """The helper ended by itself (ended in Task Manager, crashed, failed to start), never
    after close() (v0.46.7, review C-1). The hotkeys still work through RegisterHotKey,
    but their keys are no longer swallowed, so they may also reach the game."""

    def __init__(self, parent: QObject | None = None, *, lock_name: str = LOCK_NAME):
        """lock_name: the helpers' shared lock; tests pass their own."""
        super().__init__(parent)
        self.lock_name = lock_name
        self._proc: QProcess | None = None
        self._job: KillOnCloseJob | None = None
        self._buffer = b""
        self._sent: str | None = None
        self._wanted: str | None = None   # the last set_keys line, for a restart
        self._actions: frozenset[str] = frozenset()
        self.ready = False

    def start(self) -> None:
        """Starts the helper unless one of ours is running (never a second one); whatever
        is left of an earlier helper is ended first."""
        if self._proc is not None:
            return
        self._end_job()
        proc = QProcess(self)
        env = proc.processEnvironment()
        if env.isEmpty():
            from PySide6.QtCore import QProcessEnvironment
            env = QProcessEnvironment.systemEnvironment()
        if not FROZEN:
            src = str(Path(__file__).resolve().parents[2])   # works without an install, too
            env.insert("PYTHONPATH", src + os.pathsep + env.value("PYTHONPATH", ""))
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._read)
        proc.errorOccurred.connect(lambda _e: self.error.emit("keyboard hook helper failed"))
        proc.errorOccurred.connect(lambda _e, p=proc: self._ended(p))
        proc.finished.connect(lambda *_a, p=proc: self._ended(p))
        program, *args = helper_command(KEYBOARD_HOOK, [str(os.getpid()), "--lock",
                                                        self.lock_name], windowless=True)
        proc.start(program, args)   # the installed exe runs it as <APP_NAME>.exe --keyboard-hook
        self._proc = proc
        if proc.waitForStarted(5000):
            job = KillOnCloseJob()
            job.add_pid(proc.processId())
            self._job = job
        if self._wanted is not None and self._wanted != "off":
            # a restarted helper (v0.46.8): the keys last asked for, i.e. PoE2 is in front
            # right now (the manager sends None the moment it isn't)
            self._sent = self._wanted
            proc.write((self._wanted + "\n").encode("ascii"))

    def set_keys(self, keys: dict[str, tuple[int, int]] | None) -> None:
        """keys = {action: (MOD_* flags, vk)} to swallow while the game is in front, or
        None to remove the hook. Sent only when it changes; remembered for a restart."""
        line = format_on(keys) if keys else "off"
        self._actions = frozenset(keys or ())
        self._wanted = line
        if line == self._sent or self._proc is None:
            return
        self._sent = line
        self._proc.write((line + "\n").encode("ascii"))

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        proc.readyReadStandardOutput.disconnect(self._read)
        proc.closeWriteChannel()            # the helper removes its hook and exits
        if not proc.waitForFinished(1500):
            proc.kill()
            proc.waitForFinished(500)
        self._end_job()

    def helper_pid(self) -> int:
        """The running helper's process id, 0 when none (tests, diagnostics)."""
        return int(self._proc.processId()) if self._proc is not None else 0

    def _end_job(self) -> None:
        """Ends every process left in the last helper's job and lets the job go."""
        job, self._job = self._job, None
        if job is not None:
            job.terminate()
            job.close()

    def _ended(self, proc: QProcess) -> None:
        """The helper process `proc` is no longer running and wasn't closed by us: forget it
        (so a later start() makes a new one) and say so once."""
        if self._proc is not proc or proc.state() != QProcess.ProcessState.NotRunning:
            return   # closed by us (close() cleared _proc first), handled, or still running
        self._proc = None
        self.ready = False
        self._sent = None
        self._buffer = b""
        self._end_job()
        proc.deleteLater()
        self.stopped.emit()

    def _read(self) -> None:
        if self._proc is None:
            return
        self._buffer += bytes(self._proc.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        for raw in lines:
            line = raw.decode("ascii", "replace").strip()
            if line == "ready":
                self.ready = True
                self.became_ready.emit()
            elif line.startswith("hit "):
                action = line[4:]
                if action in self._actions:    # only actions we configured
                    self.hit.emit(action)
            elif line.startswith("error "):
                self.error.emit(line[6:])
