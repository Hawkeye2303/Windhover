"""'Start with Windows': one value in the user's Run key, only when the user ticks the box.

HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\\<APP_NAME> =
    "<project>\\.venv\\Scripts\\pythonw.exe" -m windhover

Per user, no admin rights, listed under APP_NAME in Task Manager's Startup tab. Unticking
deletes the value. The registry is the source of truth (nothing is kept in settings.json).
The interpreter path is quoted: the project path may contain spaces and an apostrophe.
Our value is recognised by name or by its command: any value that runs a Python interpreter
with "-m windhover", or with the package's old name (migration.is_old_command, v0.62.0), is
ours. So after the app or its package is renamed and after the project folder moves, the old
entry is replaced rather than left behind or doubled.

The installed app (v0.73.0, docs/installer.md) writes "<install folder>\\<APP_NAME>.exe" (quoted)
instead, and any "…\\<APP_NAME>.exe" command is ours too. At its start it replaces an entry of
ours that points elsewhere (a source checkout's interpreter, an older install folder) by its
own (`StartWithWindows.adopt`), so the login starts the installed app, once.

On macOS (`LaunchAgents`) the same one entry is a small file, ~/Library/LaunchAgents/<name>.plist,
listed in System Settings → General → Login Items; unticking deletes it.
"""
import plistlib
import re
import shlex
import sys
from pathlib import Path
from typing import Protocol

from .. import APP_NAME
from .paths import FROZEN

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
OUR_COMMAND = re.compile(r'"[^"]*\\pythonw?\.exe" -m windhover', re.IGNORECASE)
"""The command startup_command writes, from any folder (only what this app ever wrote)."""
EXE_COMMAND = re.compile(r'"[^"]*\\' + re.escape(APP_NAME) + r'\.exe"', re.IGNORECASE)
"""The installed app's command, from any install folder (v0.73.0)."""


def gui_interpreter(executable: str | Path = sys.executable) -> Path:
    """pythonw.exe next to the running interpreter (no console window at login)."""
    exe = Path(executable)
    pythonw = exe.with_name("pythonw.exe")
    return pythonw if pythonw.is_file() else exe


def startup_command(interpreter: str | Path | None = None, *, frozen: bool = FROZEN,
                    executable: str | Path | None = None) -> str:
    """'"<pythonw.exe>" -m windhover' from the source tree; '"<install folder>\\<APP_NAME>.exe"'
    from the installed app (executable: tests' stand-in for sys.executable)."""
    if frozen and interpreter is None:
        path = str(executable if executable is not None else sys.executable)
        if '"' in path:
            raise ValueError(f"program path can't be quoted: {path}")
        return f'"{path}"'
    path = str(interpreter if interpreter is not None else gui_interpreter())
    if '"' in path:
        raise ValueError(f"interpreter path can't be quoted: {path}")
    return f'"{path}" -m windhover'


class Registry(Protocol):
    def values(self) -> dict[str, str]: ...
    def set(self, name: str, command: str) -> None: ...
    def delete(self, name: str) -> None: ...


class WinRunKey:
    """The real HKCU Run key (stdlib winreg)."""

    def values(self) -> dict[str, str]:
        import winreg
        found = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    name, value, kind = winreg.EnumValue(key, i)
                    if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        found[name] = value
        except FileNotFoundError:
            pass
        return found

    def set(self, name: str, command: str) -> None:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete(self, name: str) -> None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass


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


def login_entries() -> Registry:
    """Where this system keeps what starts at login."""
    return LaunchAgents() if sys.platform == "darwin" else WinRunKey()


class StartWithWindows:
    def __init__(self, registry: Registry | None = None, command: str | None = None,
                 name: str = APP_NAME):
        self.registry = registry if registry is not None else login_entries()
        self.command = command if command is not None else startup_command()
        self.name = name

    def _ours(self) -> dict[str, str]:
        from ..migration import is_old_command
        return {n: c for n, c in self.registry.values().items()
                if n == self.name or c == self.command or OUR_COMMAND.fullmatch(c.strip())
                or EXE_COMMAND.fullmatch(c.strip()) or is_old_command(c)}

    @property
    def enabled(self) -> bool:
        return bool(self._ours())

    @property
    def up_to_date(self) -> bool:
        """False if our entry points elsewhere (the project folder moved), has an old name
        or there is more than one."""
        ours = self._ours()
        return not ours or ours == {self.name: self.command}

    def set_enabled(self, enabled: bool) -> None:
        for name in self._ours():
            if not (enabled and name == self.name):
                self.registry.delete(name)
        if enabled:
            self.registry.set(self.name, self.command)

    def adopt(self) -> bool:
        """The installed app's start (v0.73.0): when Start with Windows is on but our entry
        points elsewhere (a source checkout, another install folder, an old name), replace
        it by this program's command, one entry. Never turns it on. True when changed."""
        if not self.enabled or self.up_to_date:
            return False
        self.set_enabled(True)   # deletes every entry of ours, writes the one current entry
        return True
