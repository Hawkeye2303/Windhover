"""What starts when the player logs in on Linux: one small file, ~/.config/autostart/<name>.desktop;
unticking deletes it (config/startup.py)."""
import os
from pathlib import Path

from ... import APP_NAME
from .folders import FLATPAK_ID

_COMMAND = "X-Command="
"""The app's own command, also where the desktop must start another one (the Flatpak's)."""


class Autostart:
    """This app's one file in the desktop's autostart folder. No other program's is opened."""

    def __init__(self, folder: Path | None = None, flatpak: str = FLATPAK_ID, environ=os.environ):
        # in a Flatpak XDG_CONFIG_HOME is the app's own, not the desktop's
        config = (not flatpak and environ.get("XDG_CONFIG_HOME")) or Path.home() / ".config"
        self.folder = folder or Path(config) / "autostart"
        self.flatpak = flatpak

    def _file(self, name: str) -> Path:
        return self.folder / f"{name.lower()}.desktop"

    def values(self) -> dict[str, str]:
        try:
            lines = self._file(APP_NAME).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return {}
        found = next((line for line in lines if line.startswith(_COMMAND)), None)
        return {APP_NAME: found.removeprefix(_COMMAND)} if found else {}

    def set(self, name: str, command: str) -> None:
        start = f"flatpak run {self.flatpak}" if self.flatpak else command.replace("%", "%%")
        self.folder.mkdir(parents=True, exist_ok=True)
        self._file(name).write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={start}\n"
                                    f"{_COMMAND}{command}\n", encoding="utf-8")

    def delete(self, name: str) -> None:
        self._file(name).unlink(missing_ok=True)


entries = Autostart
