"""Write the browser extension's icons (extension/icons/icon-16/32/48/128.png) from the logo
files in src/windhover/ui/assets, with the app's own renderer (ui/app_icon.py), in the
logo's own gold, and the grey toolbar icons (icon-grey-16/32.png, v0.74.3: shown on every
page but the PoE2 trade site). Offscreen Qt, no network. Never edit the PNGs by hand: run
this again.

    .venv\\Scripts\\python tools\\logo\\extension_icons.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIZES = (16, 32, 48, 128)
"""The sizes Chrome and Edge ask for: toolbar 16/32, the extensions page 48, the store 128."""
GREY = "#8a8f98"
"""The toolbar icon away from the trade site: a neutral grey, readable on light and dark
toolbars."""


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT / "src"))
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])   # noqa: F841 (Qt needs one)
    from windhover.ui import app_icon
    folder = ROOT / "extension" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    for n in SIZES:
        path = folder / f"icon-{n}.png"
        path.write_bytes(app_icon._png(app_icon.image(n, app_icon.ICO_COLOUR)))
        print(f"wrote {path.relative_to(ROOT)}: {path.stat().st_size:,} bytes")
    for n in (16, 32):
        path = folder / f"icon-grey-{n}.png"
        path.write_bytes(app_icon._png(app_icon.image(n, GREY)))
        print(f"wrote {path.relative_to(ROOT)}: {path.stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
