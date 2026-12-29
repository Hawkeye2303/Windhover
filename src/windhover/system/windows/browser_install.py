"""Where Chrome and Edge look for the browser extension's helper on Windows, and the file they start
(browser/install.py, which writes and removes both, only on the player's click)."""
from __future__ import annotations

from ...browser import messages

BROWSERS = {
    "Chrome": "Software\\Google\\Chrome\\NativeMessagingHosts\\" + messages.HOST_NAME,
    "Edge": "Software\\Microsoft\\Edge\\NativeMessagingHosts\\" + messages.HOST_NAME,
}
"""The per-user keys each browser reads (HKCU); the key's default value is the manifest's
path."""
SHARED_KEYS = {"Brave": "Chrome"}
"""Browsers without a key of their own on Windows, and whose key they read (1.0.1.16).
Brave: Chromium's Windows lookup (chrome/browser/extensions/api/messaging/
launch_context_win.cc) reads only Software\\Chromium\\NativeMessagingHosts (in
Chromium-branded builds) and Software\\Google\\Chrome\\NativeMessagingHosts, brave-core
changes the lookup only on Linux and macOS (app/brave_main_delegate.cc), and a test of Brave
158 on Windows found the host through Chrome's key and not through
Software\\BraveSoftware\\Brave-Browser (devlanes-run/devlanes pull request 279, 2026-11).
Vivaldi and Opera: not confirmed, so not named."""
FIREFOX = False   # not tried on Windows yet
INSTALL_NOTE = ("<b>Install</b> writes a small start file and the helper's description into "
                "userdata/browser_host and one registry entry per browser for your Windows user: "
                + "; ".join(f"HKCU\\{key}" for key in BROWSERS.values()) + ". Brave reads Chrome's "
                "entry. No administrator rights. <b>Remove</b> takes all of it away again. If you "
                "move this tool's folder, click Install again.")
BAT_NAME = "host.bat"
BAD_PATH_CHARS = '%"\r\n'
"""A batch file can't hold these safely in a path: such a folder is refused."""


class WinUserRegistry:
    """The current user's registry (stdlib winreg), only the keys under BROWSERS."""

    @staticmethod
    def _check(path: str) -> None:
        if path not in BROWSERS.values():
            raise ValueError("not one of the browser extension's keys")

    def get(self, path: str) -> str | None:
        import winreg
        self._check(path)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                value, kind = winreg.QueryValueEx(key, "")
        except OSError:
            return None
        return value if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else None

    def set(self, path: str, value: str) -> None:
        import winreg
        self._check(path)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0,
                                winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)

    def delete(self, path: str) -> None:
        import winreg
        self._check(path)
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            pass


registry = WinUserRegistry


def start_file(command: list[str], pythonpath: str = "") -> str:
    """The batch file that runs `command` with the browser's arguments. With other than ASCII
    letters in a path (a Windows user's folder) cmd.exe must first be told that the file is UTF-8,
    or it looks for another folder."""
    program, *arguments = command
    text = ("@echo off\r\n"
            "rem The trade bridge's native messaging host: Chrome or Edge starts it for the\r\n"
            "rem browser extension. Written by Settings > Browser extension > Install.\r\n"
            + (f'set "PYTHONPATH={pythonpath}"\r\n' if pythonpath else "")
            + f'"{program}" {" ".join(arguments)} %*\r\n')
    return text if text.isascii() else text.replace(
        "@echo off\r\n", "@echo off\r\nchcp 65001 >nul <nul\r\n", 1)
