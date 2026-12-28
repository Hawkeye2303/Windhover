"""Install and remove the native messaging host for the current user (v0.74.0, Settings →
Browser extension; only on the user's click).

Install writes:
- userdata/browser_host/host.bat: starts the host with this app's Python and source
  folder (`python -m windhover.browser.host`), or, in the installed app (v1.0.0.5), with
  the installed exe and its `--browser-host` argument (launcher.py);
- userdata/browser_host/<host name>.json: Chrome's host manifest (name, path to host.bat,
  "stdio", and our extension's id as the only allowed origin);
- one value in the current user's registry for each browser, the manifest's path as the
  default value of
  HKCU\\Software\\Google\\Chrome\\NativeMessagingHosts\\<host name> and
  HKCU\\Software\\Microsoft\\Edge\\NativeMessagingHosts\\<host name>.
Remove deletes those two keys and the two files. Nothing else is written, nothing needs
administrator rights, nothing is written outside userdata/ except the two keys. The start file's
form and the browsers' entries are the system's `browser_install` part.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .. import system
from . import messages

MANIFEST_NAME = messages.HOST_NAME + ".json"


def host_folder() -> Path:
    from ..config.paths import USERDATA_DIR
    return USERDATA_DIR / "browser_host"


EXTENSION_FOLDER = "browser-extension"
"""The installed app's extension folder, beside the app's exe (1.0.1.13)."""


def extension_folder(frozen: bool | None = None, executable: str | Path | None = None) -> Path:
    """The unpacked extension the user loads in Chrome or Edge: extension/ in the source
    tree; in the installed app <program folder>\\browser-extension (1.0.1.13, made by
    tools/build_installer.bat, replaced by every update), else the older
    <program folder>\\_internal\\extension (v1.0.0.5, still shipped for anyone who
    loaded it from there)."""
    from ..config.paths import BUNDLE_ROOT, FROZEN
    if FROZEN if frozen is None else frozen:
        shipped = Path(executable or sys.executable).parent / EXTENSION_FOLDER
        if (shipped / "manifest.json").is_file():
            return shipped
    return BUNDLE_ROOT / "extension"


def source_folder() -> Path:
    """The `src` folder this app runs from (the host runs the same code)."""
    return Path(__file__).resolve().parents[2]


def console_python(executable: str | Path = sys.executable) -> Path:
    """python.exe beside the app's interpreter (pythonw.exe has no standard streams of its
    own to start with; Chrome starts the host hidden either way)."""
    exe = Path(executable)
    console = exe.with_name("python.exe")
    return console if console.is_file() else exe


class Registry(Protocol):
    def get(self, path: str) -> str | None: ...
    def set(self, path: str, value: str) -> None: ...
    def delete(self, path: str) -> None: ...


@dataclass(frozen=True)
class State:
    files: bool
    """host.bat and the manifest are there and are what Install writes now."""
    browsers: tuple[str, ...]
    """The browsers whose key points at our manifest."""
    problem: str = ""

    @property
    def installed(self) -> bool:
        return self.files and bool(self.browsers)

    @property
    def covered(self) -> tuple[str, ...]:
        """The browsers that find the helper: those with our key, then those reading one
        of them (Brave reads Chrome's, 1.0.1.16)."""
        return self.browsers + tuple(name for name, key in system.browser_install.SHARED_KEYS.items()
                                     if key in self.browsers)


class HostInstall:
    def __init__(self, registry: Registry | None = None, folder: Path | None = None,
                 python: Path | None = None, src: Path | None = None,
                 exe: Path | None = None, frozen: bool | None = None):
        from ..config.paths import FROZEN
        if registry is None:
            registry = system.browser_install.registry()
        self.registry = registry
        self.folder = folder or host_folder()
        self.frozen = FROZEN if frozen is None else frozen
        """The installed app (v1.0.0.5): host.bat starts `exe --browser-host`, no Python."""
        self.exe = Path(exe or sys.executable)
        self.python = python or console_python()
        self.src = src or source_folder()

    @property
    def bat_path(self) -> Path:
        return self.folder / system.browser_install.BAT_NAME

    @property
    def manifest_path(self) -> Path:
        return self.folder / MANIFEST_NAME

    def problem(self) -> str:
        """Why Install can't write a working host here, or ""."""
        if system.browser_install.missing:
            return system.browser_install.missing
        bad = system.browser_install.BAD_PATH_CHARS
        if self.frozen:
            for path in (self.exe, self.bat_path):
                if any(c in str(path) for c in bad):
                    return (f"The folder {path} contains % or a quote, which the host's "
                            "start file can't hold.")
            if not self.exe.is_file():
                return f"The app wasn't found at {self.exe}."
            return ""
        for path in (self.python, self.src, self.bat_path):
            if any(c in str(path) for c in bad):
                return (f"The folder {path} contains % or a quote, which the host's start "
                        "file can't hold: move the project to a folder without them.")
        if not self.python.is_file():
            return f"Python wasn't found at {self.python}."
        if not (self.src / "windhover" / "browser" / "host.py").is_file():
            return f"The app's source wasn't found in {self.src}."
        return ""

    def bat_text(self) -> str:
        """The start file."""
        if self.frozen:
            from ..launcher import BROWSER_HOST
            return system.browser_install.start_file([str(self.exe), BROWSER_HOST])
        return system.browser_install.start_file(
            [str(self.python), "-m", "windhover.browser.host"], pythonpath=str(self.src))

    def manifest(self) -> dict:
        return {"name": messages.HOST_NAME,
                "description": "Passes trade-site listings from the browser to the app",
                "path": str(self.bat_path),
                "type": "stdio",
                "allowed_origins": [messages.ALLOWED_ORIGIN]}

    def state(self) -> State:
        problem = self.problem()
        try:
            files = (self.bat_path.read_bytes().decode("utf-8") == self.bat_text()
                     and json.loads(self.manifest_path.read_text(encoding="utf-8"))
                     == self.manifest())
        except (OSError, ValueError):
            files = False
        browsers = []
        for name, key in system.browser_install.BROWSERS.items():
            value = self.registry.get(key)
            if value and Path(value) == self.manifest_path:
                browsers.append(name)
        return State(files, tuple(browsers), problem)

    def install(self) -> State:
        """Writes the two files and both browsers' keys. Raises OSError or ValueError
        (with the reason) when it can't."""
        problem = self.problem()
        if problem:
            raise ValueError(problem)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.bat_path.write_text(self.bat_text(), encoding="utf-8", newline="")
        self.manifest_path.write_text(json.dumps(self.manifest(), indent=2),
                                      encoding="utf-8")
        for key in system.browser_install.BROWSERS.values():
            self.registry.set(key, str(self.manifest_path))
        return self.state()

    def remove(self) -> State:
        """Deletes both keys (only when they point at our manifest) and the two files."""
        for key in system.browser_install.BROWSERS.values():
            value = self.registry.get(key)
            if value is not None and Path(value) == self.manifest_path:
                self.registry.delete(key)
        for path in (self.bat_path, self.manifest_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        return self.state()
