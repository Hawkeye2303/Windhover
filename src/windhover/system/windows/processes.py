"""Our own processes on Windows. Helpers are started on the real interpreter and kept in a job
object that Windows ends with the app (the PoB worker since v0.26.0, the keyboard helper
since v0.56.3).

Why the real interpreter: a virtual environment's python.exe / pythonw.exe is only a
launcher that starts the real interpreter as a child process with the same command line
(checked 2026-12-10: Task Manager shows two processes per program). Killing the launcher
leaves the child running, and the pair looks like two copies of the program. Our helpers
need only the standard library and our src/, so they run on the real interpreter: one
process each.

Why a job object: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE makes Windows end every process in
the job when the app's handle to it closes, which also happens when the app crashes or is
ended in Task Manager. `terminate()` ends them at once.

Only our own processes are ever put in a job or ended: never another program's, never the
game's. `processes_of` finds the ones that run one program, by its full path (app_control.py).
"""
import ctypes
import os
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path

PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
QUERY_LIMITED = 0x1000
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF
CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x4000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000


def base_interpreter(windowless: bool = False) -> str:
    """The real interpreter behind a virtual environment: python.exe, or pythonw.exe (no
    console window) when `windowless`; the running one when neither is found."""
    base = Path(getattr(sys, "_base_executable", "") or sys.executable)
    wanted = base.with_name("pythonw.exe" if windowless else "python.exe")
    return str(wanted if wanted.is_file() else base)


def start_quietly(command: list[str], **popen) -> subprocess.Popen:
    """Below normal priority, without a console window."""
    return subprocess.Popen(command, creationflags=CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS,
                            **popen)


class KillOnCloseJob:
    """A Windows job object that kills its processes when the app's handle closes (also when
    the app crashes) and on `terminate()`. One per helper, so a kill ends all of it."""

    def __init__(self):
        self.handle = None
        k = ctypes.WinDLL("kernel32", use_last_error=True)

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", ctypes.c_uint32),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", ctypes.c_uint32),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", ctypes.c_uint32),
                        ("SchedulingClass", ctypes.c_uint32)]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        class ACCOUNTING(ctypes.Structure):
            _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                        ("ThisPeriodTotalUserTime", ctypes.c_int64),
                        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                        ("TotalPageFaultCount", ctypes.c_uint32),
                        ("TotalProcesses", ctypes.c_uint32),
                        ("ActiveProcesses", ctypes.c_uint32),
                        ("TotalTerminatedProcesses", ctypes.c_uint32)]

        self._accounting = ACCOUNTING
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                                              ctypes.c_uint32]
        k.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                                                ctypes.c_uint32, ctypes.c_void_p]
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k.CreateJobObjectW(None, None)
        if not handle:
            return
        info = EXTENDED()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            k.CloseHandle(handle)
            return
        self.handle = handle
        self._k = k

    def add(self, proc) -> bool:
        """A subprocess.Popen started by us."""
        if not self.handle:
            return False
        return bool(self._k.AssignProcessToJobObject(self.handle, int(proc._handle)))

    def add_pid(self, pid: int) -> bool:
        """A process started by us, by its id (a QProcess's processId())."""
        if not self.handle or not pid:
            return False
        process = self._k.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
        if not process:
            return False
        try:
            return bool(self._k.AssignProcessToJobObject(self.handle, process))
        finally:
            self._k.CloseHandle(process)

    def active(self) -> int:
        """How many processes in the job are still running."""
        if not self.handle:
            return 0
        info = self._accounting()
        if not self._k.QueryInformationJobObject(self.handle, 1, ctypes.byref(info),
                                                 ctypes.sizeof(info), None):
            return 0
        return int(info.ActiveProcesses)

    def terminate(self) -> None:
        if self.handle:
            self._k.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        """Closes our handle: Windows ends whatever is still in the job."""
        handle, self.handle = self.handle, None
        if handle:
            self._k.CloseHandle(handle)


def lower_priority() -> None:
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)


def exit_with_parent(parent_pid: int) -> None:
    """Ends this process as soon as the app's process ends (also after a crash)."""
    if not parent_pid:
        return
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)
    if not handle:
        os._exit(3)          # the app is already gone

    def wait() -> None:
        kernel32.WaitForSingleObject(handle, INFINITE)
        os._exit(0)

    threading.Thread(target=wait, name="parent-watch", daemon=True).start()


def thread_cpu_seconds(native_id: int) -> float | None:
    """A thread's CPU time so far (None when it can't be read)."""
    if not native_id:
        return None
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


def _program_path(pid: int) -> str:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.QueryFullProcessImageNameW.argtypes = (ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD))
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k.OpenProcess(QUERY_LIMITED, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        k.CloseHandle(handle)


def processes_of(exe: str, exclude: int | None = None) -> list[int]:
    """Ids of the processes that run the program `exe` (not `exclude`): the app, its
    keyboard helper and its PoB worker. Never other programs of the folder (the
    uninstaller runs from it too)."""
    psapi = ctypes.WinDLL("psapi")
    ids = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(needed)):
        return []
    wanted = os.path.normcase(os.path.abspath(exe))
    found = []
    for pid in ids[:needed.value // ctypes.sizeof(wintypes.DWORD)]:
        if not pid or pid == exclude:
            continue
        program = _program_path(pid)
        if program and os.path.normcase(program) == wanted:
            found.append(int(pid))
    return found


def end(pids: list[int]) -> None:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.TerminateProcess.argtypes = (ctypes.c_void_p, wintypes.UINT)
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    for pid in pids:
        handle = k.OpenProcess(PROCESS_TERMINATE | QUERY_LIMITED, False, pid)
        if handle:
            try:
                k.TerminateProcess(handle, 1)
            finally:
                k.CloseHandle(handle)
