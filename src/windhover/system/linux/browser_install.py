"""Where the browsers look for the browser extension's helper on Linux, and the file they start
(browser/install.py, which writes and removes both, only on the player's click).

Each browser has a folder for descriptions of helpers. Ours stays in the app's own data; the browser's
folder gets one link to it, which is all that is ever made or removed there."""
import os
import shlex
from pathlib import Path

from ...browser import messages
from .folders import FLATPAK_ID


def _config() -> Path:
    # in a Flatpak XDG_CONFIG_HOME is the app's own, not the browsers'
    return Path((not FLATPAK_ID and os.environ.get("XDG_CONFIG_HOME")) or Path.home() / ".config")


def _places() -> dict[str, str]:
    config, name = _config(), messages.HOST_NAME + ".json"
    folders = {"Chrome": config / "google-chrome/NativeMessagingHosts",
               "Chromium": config / "chromium/NativeMessagingHosts",
               "Edge": config / "microsoft-edge/NativeMessagingHosts",
               "Brave": config / "BraveSoftware/Brave-Browser/NativeMessagingHosts",
               "Firefox": Path.home() / ".mozilla/native-messaging-hosts"}
    return {browser: str(folder / name) for browser, folder in folders.items()}


BROWSERS = _places()
SHARED_KEYS = {"Zen": "Firefox"}
"""Zen looks where Firefox does (its NativeManifests.sys.mjs)."""
FIREFOX = True
"""Install also makes the add-on's file for Firefox and Zen (browser/firefox.py)."""
BAT_NAME = "host.sh"
BAD_PATH_CHARS = "\r\n"
INSTALL_NOTE = ("<b>Install</b> writes a small start file, the helper's description and the add-on for "
                "Firefox into this tool's data folder, and one link to that description into the folder of each browser "
                "found: " + "; ".join(str(Path(place).parent).replace(str(Path.home()), "~", 1)
                                      for place in BROWSERS.values()) + ". Zen uses Firefox's. <b>Remove</b> "
                "takes all of it away again. If you install another browser later, restart this tool and "
                "click Install again.")


class Links:
    """The links in the browsers' folders: `get` and `set` are where one points to."""

    @staticmethod
    def _link(place: str) -> Path:
        if place not in BROWSERS.values():
            raise ValueError("not one of the browser extension's places")
        return Path(place)

    def get(self, place: str) -> str | None:
        link = self._link(place)
        try:
            return os.readlink(link)
        except OSError:   # not there, or a file of somebody else's
            return str(link) if link.exists() else None

    def set(self, place: str, value: str) -> None:
        link = self._link(place)
        if place != BROWSERS["Firefox"] and not (link.parent.is_dir() or link.parent.parent.is_dir()):
            return   # that browser isn't here
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to(value)

    def delete(self, place: str) -> None:
        self._link(place).unlink(missing_ok=True)


registry = Links


def start_file(command: list, pythonpath: str = "") -> str:
    """The shell script that runs `command` with the browser's arguments after it. The browser is
    outside the Flatpak, so there it starts the Flatpak, which knows the way (packaging/flatpak/windhover.sh)."""
    if FLATPAK_ID:
        command, pythonpath = ["flatpak", "run", FLATPAK_ID, "--browser-host"], ""
    return ("#!/bin/sh\n"
            "# The browser extension's helper: the browser starts it. Written by Settings > Browser\n"
            "# extension > Install.\n"
            + (f"export PYTHONPATH={shlex.quote(pythonpath)}\n" if pythonpath else "")
            + f'exec {shlex.join(map(str, command))} "$@"\n')
