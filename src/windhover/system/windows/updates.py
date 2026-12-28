"""Starts the installer of a new version on Windows (updater.py downloaded and checked it)."""
import subprocess
from pathlib import Path

INSTALLER_ARGS = ("/SILENT", "/UPDATE=1", "/NORESTART")
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def start_installer(path: Path, popen=None) -> None:
    """Starts the checked installer on its own (outside any job of ours, so the app's quit
    doesn't end it)."""
    popen = popen or subprocess.Popen
    command = [str(path), *INSTALLER_ARGS]
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        popen(command, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, close_fds=True)
    except OSError:   # a job that doesn't allow breaking away: started inside it
        popen(command, creationflags=flags, close_fds=True)
