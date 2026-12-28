"""Well-known paths, from the source tree or from the installed app (v0.73.0).

From the source tree (`python -m windhover`): everything under the project folder, as
always: data/, userdata/, samples/.

From the installed app (<APP_NAME>.exe, made by PyInstaller, docs/installer.md): the program
folder is replaced by every update, so
- the shipped data is the bundle's data/ (`sys._MEIPASS`, the exe's _internal folder);
- the user's data lives in %LOCALAPPDATA%\\<APP_NAME> (settings, database, caches, logs),
  brought over once from a source checkout's userdata/ (userdata_move.py);
- samples written by Format check and Save item text go to <userdata>\\samples.

From a package that isn't the exe (the system's `folders.packaged`, a Flatpak): the program is laid out
as the source tree is, but can't be written to, so the user's data goes where the installed app's does.
"""
import os
import sys
from pathlib import Path

from .. import APP_NAME, system

FROZEN = bool(getattr(sys, "frozen", False))
"""True when running from the installed exe (PyInstaller sets sys.frozen)."""

INSTALLED = FROZEN or system.folders.packaged()
"""True when the program's own folder isn't the place for the user's data."""

PROJECT_ROOT = Path(__file__).resolve().parents[3]
"""The source tree's root (in the exe: use BUNDLE_ROOT)."""


def bundle_root(frozen: bool = FROZEN) -> Path:
    """Where data/ (and the item copies beside the tests that the regex builder reads) are."""
    if frozen:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent / "_internal"))
    return PROJECT_ROOT


def installed_userdata(environ=None) -> Path:
    """The installed app's userdata, on Windows %LOCALAPPDATA%\\<APP_NAME> (the system's `folders`)."""
    return system.folders.app_data(os.environ if environ is None else environ) / APP_NAME


def userdata_dir(frozen: bool = INSTALLED, environ=None) -> Path:
    return installed_userdata(environ) if frozen else PROJECT_ROOT / "userdata"


BUNDLE_ROOT = bundle_root()
DATA_DIR = BUNDLE_ROOT / "data"
USERDATA_DIR = userdata_dir()  # git-ignored in the source tree: database, settings
SAMPLES_DIR = USERDATA_DIR / "samples" if INSTALLED else PROJECT_ROOT / "samples"
DATABASE_PATH = USERDATA_DIR / "windhover.db"
