"""Where Windows keeps an installed program's data for this user."""
from pathlib import Path


def packaged() -> bool:
    return False   # the installed app is the exe


def app_data(environ) -> Path:
    return Path(environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
