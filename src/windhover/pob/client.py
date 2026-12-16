"""The app's side of the PoB worker (pob/worker.py): starts it, sends one request at a time
and waits for its answer with a timeout. No Qt, so the comparison job, the command-line tool
and the tests use it the same way.

- Started only when something asks for it (the first comparison), at below-normal priority,
  without a console window.
- A request that takes longer than its timeout kills the worker ("PoB took too long"); a
  worker that dies (a crash inside PoB) fails the pending request ("PoB stopped"); a Lua
  error comes back as an error answer. None of them can block or crash the app.
- Windows ends the worker with the app, also when the app crashes: it runs in a job object
  that kills its processes when the app's handle to it closes. The worker also watches the
  app's process itself and ends when its stdin closes.
- Its stderr (PoB's own messages) is kept in memory, the last 40 lines, for error messages.
"""
import collections
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..config.paths import FROZEN
from ..winjob import KillOnCloseJob, base_interpreter

CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x4000

START_TIMEOUT = 60.0       # boot PoB (cold disk cache: several seconds)
LOAD_TIMEOUT = 60.0        # load a build
REQUEST_TIMEOUT = 30.0     # one comparison


class PobError(RuntimeError):
    """kind: "start" (PoB couldn't start), "timeout", "crash", "lua" (PoB or the bridge
    raised an error), "closed" (the worker was stopped while waiting) or "cancelled"."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def python_for_worker() -> str:
    """The real interpreter, not a virtual environment's python.exe: on Windows that one is
    only a launcher that starts the interpreter as a child process, so killing it would leave
    the worker running. The worker needs only the standard library (and our src/).
    Never pythonw: the worker needs its pipes (winjob.base_interpreter)."""
    return base_interpreter(windowless=False)


def worker_command(pob_folder: Path) -> list[str]:
    """From the source tree: python.exe -m windhover.pob.worker …; from the installed app:
    <APP_NAME>.exe --pob-worker … (launcher.py, v0.73.0)."""
    from ..launcher import POB_WORKER, helper_command
    args = ["--pob", str(pob_folder), "--parent", str(os.getpid())]
    if FROZEN:
        return helper_command(POB_WORKER, args, windowless=False)
    return helper_command(POB_WORKER, args, windowless=False, executable=python_for_worker())


_KillOnCloseJob = KillOnCloseJob
"""Moved to winjob.py (v0.56.3, shared with the keyboard helper)."""


class PobWorker:
    """One worker process. `command` replaces the real worker in tests."""

    def __init__(self, pob_folder: Path | None = None, command: list[str] | None = None,
                 env: dict | None = None):
        if command is None and pob_folder is None:
            raise ValueError("a PoB folder or a command is needed")
        self.command = command or worker_command(Path(pob_folder))
        self.env = env
        self.proc: subprocess.Popen | None = None
        self._job: _KillOnCloseJob | None = None
        self.info: dict = {}
        self.stderr_tail: collections.deque[str] = collections.deque(maxlen=40)
        self._answers: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._next_id = 0
        self._closing = False
        self.last_used = time.monotonic()
        self.started_at = 0.0

    # --- lifecycle ---------------------------------------------------------------------
    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    def start(self, timeout: float = START_TIMEOUT) -> dict:
        if self.alive:
            return self.info
        env = dict(os.environ if self.env is None else self.env)
        if not FROZEN:
            src = str(Path(__file__).resolve().parents[2])
            env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        flags = (CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS) if sys.platform == "win32" else 0
        self._closing = False
        self._answers = queue.Queue()
        self.started_at = time.monotonic()
        self.proc = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, creationflags=flags, close_fds=True)
        self._job = _KillOnCloseJob()
        self._job.add(self.proc)
        proc = self.proc
        threading.Thread(target=self._read_stdout, args=(proc, self._answers),
                         name="pob-out", daemon=True).start()
        threading.Thread(target=self._read_stderr, args=(proc,), name="pob-err",
                         daemon=True).start()
        first = self._wait(None, timeout, "start")
        if not first.get("ready"):
            self.close()
            raise PobError("start", "Path of Building could not start: "
                           + str(first.get("error") or "no answer"))
        self.info = {k: v for k, v in first.items() if k != "ready"}
        self.last_used = time.monotonic()
        return self.info

    def close(self) -> None:
        """Ends the worker: closes its stdin, then kills it if it doesn't end at once."""
        proc, self.proc = self.proc, None
        if proc is None:
            return
        self._closing = True
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass
        self._end_job(proc)
        self._answers.put({"_closed": True})

    def kill(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        self._closing = True
        if self._job:
            self._job.terminate()
        try:
            proc.kill()
            proc.wait(timeout=2.0)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self._end_job(proc)
        self._answers.put({"_closed": True})

    def _end_job(self, proc: subprocess.Popen | None = None) -> None:
        job, self._job = self._job, None
        if job:
            job.close()          # kills whatever is still in it
        for pipe in (proc.stdin, proc.stdout, proc.stderr) if proc else ():
            try:
                pipe.close()
            except (OSError, ValueError):
                pass

    # --- requests ----------------------------------------------------------------------
    def request(self, method: str, params: dict | None = None,
                timeout: float = REQUEST_TIMEOUT):
        """Sends one request and returns its result. Raises PobError."""
        with self._lock:
            if not self.alive:
                raise PobError("closed", "Path of Building isn't running")
            self._next_id += 1
            ident = self._next_id
            line = json.dumps({"id": ident, "method": method, "params": params or {}})
            try:
                self.proc.stdin.write((line + "\n").encode("utf-8"))
                self.proc.stdin.flush()
            except (OSError, ValueError):
                raise self._died()
            answer = self._wait(ident, timeout, method)
            self.last_used = time.monotonic()
            if not answer.get("ok"):
                raise PobError("lua", str(answer.get("error") or "unknown error"))
            return answer.get("result")

    def _wait(self, ident, timeout: float, what: str) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                self.kill()
                raise PobError("timeout", f"Path of Building took longer than {timeout:.0f} s "
                                          f"({what}); it was stopped")
            try:
                answer = self._answers.get(timeout=left)
            except queue.Empty:
                continue
            if answer.get("_closed"):
                if self._closing:
                    raise PobError("closed", "Path of Building was stopped")
                raise self._died()
            if ident is None or answer.get("id") == ident:
                return answer

    def _died(self) -> PobError:
        code = None
        if self.proc is not None:
            try:
                code = self.proc.wait(timeout=2.0)      # it is exiting: wait for its code
            except subprocess.TimeoutExpired:
                code = None
        time.sleep(0.05)            # let the stderr reader take PoB's last words
        tail = " | ".join(list(self.stderr_tail)[-3:])
        proc, self.proc = self.proc, None
        self._end_job(proc)
        message = "Path of Building stopped unexpectedly"
        if code is not None:
            message += f" (exit code {code})"
        if tail:
            message += f": {tail}"
        return PobError("crash", message)

    # --- reader threads ------------------------------------------------------------------
    @staticmethod
    def _read_stdout(proc: subprocess.Popen, answers: queue.Queue) -> None:
        try:
            for raw in proc.stdout:
                try:
                    answers.put(json.loads(raw.decode("utf-8", "replace")))
                except ValueError:
                    continue
        except (OSError, ValueError):       # the pipe was closed after the worker ended
            pass
        answers.put({"_closed": True})

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        try:
            for raw in proc.stderr:
                text = raw.decode("utf-8", "replace").rstrip()
                if text:
                    self.stderr_tail.append(text[:300])
        except (OSError, ValueError):
            pass
