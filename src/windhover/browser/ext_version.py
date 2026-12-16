"""Is the browser extension the browser runs older than the one the app ships? (1.0.1.14,
docs/browser-extension.md "Shipping").

Chrome and Edge load the extension unpacked from a folder; an update of the app rewrites
that folder, but the browser keeps running the old code until the user presses Reload on
chrome://extensions. Since 1.0.1.14 the extension tells its version (messages.py
"version", once per connection, only when the helper asks). The app compares it with the
version in the manifest of the folder it ships (install.extension_folder()):

- reported and older: the note, every time, until the browser runs the new one;
- reported and the same or newer: no note;
- not reported (an extension from before 1.0.1.14 never says it, or none connected yet):
  the note once after each app update, only when the extension's helper is installed (the
  user uses the extension); "once" = in the first session it is shown, and in no later one.

Pure: no Qt, no registry; the app passes what it knows.
"""
from __future__ import annotations

import json
from pathlib import Path

from .. import APP_NAME

NOTE = f"Press Reload on the {APP_NAME} extension in chrome://extensions to update it."


def parse(version: str | None) -> tuple[int, ...] | None:
    """(1, 0, 1, 14) for "1.0.1.14"; None for anything else."""
    if not isinstance(version, str) or not version:
        return None
    try:
        numbers = tuple(int(n) for n in version.split("."))
    except ValueError:
        return None
    return numbers if 1 <= len(numbers) <= 4 and all(n >= 0 for n in numbers) else None


def older(reported: str, shipped: str) -> bool:
    """`reported` is an older version than `shipped` (missing parts count as 0)."""
    a, b = parse(reported), parse(shipped)
    if a is None or b is None:
        return False
    return a + (0,) * (4 - len(a)) < b + (0,) * (4 - len(b))


def shipped_version(folder: Path) -> str | None:
    """The version in the shipped extension's manifest, or None when it can't be read."""
    try:
        data = json.loads((Path(folder) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    return version if parse(version) is not None else None


def reload_note(reported: str | None, shipped: str | None, helper_installed: bool,
                noted_for: str, app_version: str, shown_this_session: bool) -> tuple[str, bool]:
    """(the note or "", whether it is the once-after-an-update kind)."""
    if reported is not None:
        return (NOTE, False) if shipped and older(reported, shipped) else ("", False)
    if helper_installed and (noted_for != app_version or shown_this_session):
        return NOTE, True
    return "", False
