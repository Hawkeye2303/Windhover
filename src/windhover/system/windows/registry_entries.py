"""Every entry the app writes under HKEY_CURRENT_USER, in one list (v0.74.0; docs/installer.md
"Uninstall").

The uninstaller removes exactly these: tools/installer_lists.py writes them into the
installer's code at each build (packaging/windhover.iss), and tools/installer_roundtrip.ps1
checks they are gone after an uninstall. An entry is removed only when its data points into
the program folder or the userdata folder, so an entry of a source checkout (same name,
another folder) stays.

Any new place the app writes to the registry gets its line here first; tests/test_installer.py
fails when code writes to the registry outside the modules named in WRITERS. The browser
extension's native messaging hosts (v0.76.0, browser_install.py) are whole keys: value None.
"""
from dataclasses import dataclass

from ... import APP_NAME
from .browser_install import BROWSERS
from .login import RUN_KEY


@dataclass(frozen=True)
class Entry:
    key: str
    """The key's path under HKEY_CURRENT_USER."""
    value: str | None
    """The value's name; None: the whole key is ours (its default value decides)."""
    what: str
    """What it is for (the docs and the reads page)."""


ENTRIES = (
    Entry(RUN_KEY, APP_NAME, "Start with Windows, only when ticked in Settings"),
    *(Entry(key, None, f"Browser extension helper for {browser}, only after Settings → "
                       "Browser extension → Install")
      for browser, key in BROWSERS.items()),
)

WRITERS = {"system/windows/login.py": ENTRIES[:1], "system/windows/browser_install.py": ENTRIES[1:]}
"""The modules that write registry entries, each with its entries."""
