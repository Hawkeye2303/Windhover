"""Write the app's .ico (16, 20, 24, 32, 40, 48, 64, 128 and 256 px: `ICO_SIZES`) for the .exe, from the
logo files in src/windhover/ui/assets, with the app's own renderer (ui/app_icon.py), in the
logo's own gold. Offscreen Qt, no network.

    .venv\\Scripts\\python tools\\logo\\make_ico.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT / "src"))
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])   # noqa: F841 (Qt needs one)
    from windhover.ui import app_icon
    path = app_icon.write_ico()
    print(f"wrote {path.relative_to(ROOT)}: {path.stat().st_size:,} bytes, sizes "
          f"{', '.join(str(n) for n in app_icon.ICO_SIZES)} px, colour {app_icon.ICO_COLOUR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
