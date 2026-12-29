"""Our helper processes on Linux: Path of Building's worker and the regex data's builder."""
import os
import subprocess
import sys
import threading
import time

PARENT_CHECK_S = 2.0


def base_interpreter(windowless: bool = False) -> str:
    return getattr(sys, "_base_executable", "") or sys.executable


def start_quietly(command: list, **popen):
    return subprocess.Popen(command, **popen)   # the helper lowers its own priority


class KillOnCloseJob:
    """The helpers it was given. After a crash of the app they end by themselves
    (`exit_with_parent`)."""

    def __init__(self):
        self._processes: list[subprocess.Popen] = []

    def add(self, proc) -> bool:
        self._processes.append(proc)
        return True

    def add_pid(self, pid: int) -> bool:
        return False   # a number alone could be another program's by the time it is ended

    def active(self) -> int:
        return sum(proc.poll() is None for proc in self._processes)

    def terminate(self) -> None:
        for proc in self._processes:
            if proc.poll() is None:
                proc.kill()

    def close(self) -> None:
        self.terminate()
        self._processes.clear()


def lower_priority() -> None:
    os.nice(5)


def exit_with_parent(parent_pid: int) -> None:
    if not parent_pid:
        return

    def watch() -> None:
        while os.getppid() == parent_pid:
            time.sleep(PARENT_CHECK_S)
        os._exit(0)
    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def thread_cpu_seconds(native_id: int) -> float | None:
    try:
        with open(f"/proc/self/task/{native_id}/stat", encoding="ascii", errors="replace") as file:
            fields = file.read().rpartition(")")[2].split()   # the name before may hold anything
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def processes_of(exe: str, exclude: int | None = None) -> list:
    return []   # only an installer or uninstaller asks


def end(pids: list) -> None:
    pass
