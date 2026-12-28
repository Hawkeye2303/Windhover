"""Where a packaged copy keeps its data on Linux. Loaded at every start: nothing but this."""
import os
from pathlib import Path

FLATPAK_ID = os.environ.get("FLATPAK_ID", "")
"""The Flatpak's id when the app runs from one, else empty."""


def packaged() -> bool:
    return bool(FLATPAK_ID)


def app_data(environ) -> Path:
    return Path(environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
