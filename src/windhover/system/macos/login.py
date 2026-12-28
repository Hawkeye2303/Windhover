"""What starts when the player logs in to macOS: a small file, ~/Library/LaunchAgents/<name>.plist,
listed in System Settings → General → Login Items; unticking deletes it (config/startup.py)."""
import plistlib
import shlex
from pathlib import Path

from ... import APP_NAME


class LaunchAgents:
    """macOS' list of programs started at login: this app's one file in the user's
    LaunchAgents folder. Other programs' files are never opened."""

    def __init__(self, folder: Path | None = None):
        self.folder = folder or Path.home() / "Library" / "LaunchAgents"

    def _file(self, name: str) -> Path:
        return self.folder / f"{name.lower()}.plist"

    def values(self) -> dict[str, str]:
        try:
            agent = plistlib.loads(self._file(APP_NAME).read_bytes())
            program, *arguments = agent["ProgramArguments"]
        except (OSError, plistlib.InvalidFileException, ValueError, KeyError, TypeError):
            return {}
        return {APP_NAME: " ".join([f'"{program}"', *arguments])}   # as startup_command writes it

    def set(self, name: str, command: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._file(name).write_bytes(plistlib.dumps({
            "Label": name.lower(), "ProgramArguments": shlex.split(command), "RunAtLoad": True,
            "ProcessType": "Interactive"}))

    def delete(self, name: str) -> None:
        self._file(name).unlink(missing_ok=True)


entries = LaunchAgents
