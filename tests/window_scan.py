"""Every top-level window the app shows while each page, tab, settings section, sheet and
in-game window is built for the first time (v0.37.1, the user's "flashing windows").

Run by tests/test_ui.py `FlashingWindowTests` (offscreen) and by hand on the real Windows
platform (`python -m tests.window_scan`): it starts the app on a temporary settings folder
(never the user's), logs every Show of a widget that is a window at that moment, and prints
the log as JSON on the last line. A widget shown without a parent becomes its own top-level
window for an instant (on Windows: a small window flashing up) even if it is put into a
layout right after; that is what this finds.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

EXPECTED = {"OverlayWindow", "MainWindow", "PriceWindow", "ItemTooltip", "CompareWindow", "Garland", "Wreath",
            "SnowLayer", "RegexPicker", "ExchangeWindow", "SetupWindow"}
"""The app's own windows (class names). Anything else shown as a window is a flash."""


def scan(look=None) -> list[dict]:
    """`look(app)`: the app starts with the system's own parts instead of the tests' hotkeys and
    login entry, and is looked at before it quits (tests/test_system_parts.py: no parts at all)."""
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtWidgets import QApplication, QWidget
    qt = QApplication.instance() or QApplication([])
    shown: list[dict] = []
    step = ["start"]

    class Spy(QObject):
        def eventFilter(self, obj, event):   # noqa: N802
            if (event.type() == QEvent.Type.Show and isinstance(obj, QWidget)
                    and obj.isWindow()):
                g = obj.geometry()
                shown.append({"step": step[0], "class": type(obj).__name__,
                              "object": obj.objectName(), "size": [g.width(), g.height()],
                              "popup": obj.windowType() in (Qt.WindowType.Popup,
                                                            Qt.WindowType.ToolTip)})
                if os.environ.get("WINDOW_SCAN_STACKS"):   # where it came from (by hand)
                    import traceback
                    shown[-1]["stack"] = [f"{f.filename.rsplit(chr(92), 1)[-1]}:{f.lineno} "
                                          f"{f.line}" for f in traceback.extract_stack()[-8:-1]]
            return False

    spy = Spy()
    qt.installEventFilter(spy)

    def settle(n: int = 4) -> None:
        for _ in range(n):
            qt.processEvents()

    from windhover.config.settings import Settings
    from windhover.config.startup import StartWithWindows
    from windhover.ui.app import OverlayApp
    from tests.test_hotkeys import FakeBackend
    from tests.test_ui import FakeRunKey, item_text, recent_log
    from tests.test_build_page import gear_build
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        log = d / "Client.txt"
        log.write_bytes(recent_log())
        builds = d / "PoB builds"
        builds.mkdir()
        (builds / "Test.xml").write_text(gear_build(), encoding="utf-8")
        settings = d / "settings.json"
        Settings(client_txt=str(log), league="Standard", pob_builds_folder=str(builds),
                 pob_build=str(builds / "Test.xml")).save(settings)
        fakes = {} if look else {"hotkey_backend": FakeBackend(),
                                 "startup": StartWithWindows(FakeRunKey(), command='"x" -m y')}
        app = OverlayApp(qt, settings_path=settings, db_path=d / "test.db", **fakes)
        app.samples_dir = d / "samples"
        from tests.pricing_fakes import OfflineTransport
        app._http = OfflineTransport()   # the tooltip's pictures, the exchange file: offline
        try:
            step[0] = "app start"
            app.show()
            app.timer.stop()
            settle()
            step[0] = "overlay shown (Ctrl+Alt+O; v0.79.14: hidden at start)"
            app._hotkey_action_done("toggle_overlay", True)
            settle()
            step[0] = "main window"
            app.open_main_window()
            window = app.main_window
            settle()
            for name, _icon, _page in window.pages:
                step[0] = f"page {name}"
                window.show_page(name)
                settle()
            regex = window.regex_page
            from windhover.ui.pages.regex import VIEWS
            for key, label, _icon in VIEWS:
                step[0] = f"regex tab {label}"
                window.show_page("Regex")
                regex.show_view(key)
                settle()
            window.show_page("Settings")
            from windhover.ui.pages.settings import SECTIONS
            for name, _sub, _how in SECTIONS:
                step[0] = f"settings {name}"
                window.settings_page.show_section(name)
                settle()
            build = window.build_page
            window.show_page("Build")
            settle()
            for label, sheet in (("All builds", build.builds_sheet),):
                step[0] = f"build sheet {label}"
                sheet.open_sheet()
                settle()
                sheet.close_sheet()
                settle()
            step[0] = "build item tooltip"
            slot = next(e["name"] for e in build.gear_rows.values()
                        if e["name"].item is not None and not e["name"].item.empty)
            build._hovered(slot)
            settle()
            build._hovered(None)
            from windhover.ui import themes
            for key in themes.THEMES:
                step[0] = f"theme {key}"
                app.set_theme("main", key)
                app.set_theme("ingame", key)
                settle()
            step[0] = "first-start setup"
            app.open_first_setup()   # Settings → Appearance "Run the setup again"
            settle()
            from windhover.ui.first_setup import STEPS
            for index, name in enumerate(STEPS):
                step[0] = f"setup step {name}"
                app.first_setup.go(index)
                settle()
            app.first_setup.close()
            settle()
            step[0] = "price check"
            app.show_price_check(item_text("rare_ring"))
            settle()
            step[0] = "result item tooltip"
            tooltip = app.price_window.results.tooltip
            from tests.test_item_view import trade_item
            tooltip.show_item(trade_item("Bramble Mitts"), app.price_window)
            settle()
            tooltip.hide()
            step[0] = "build comparison"
            app.show_build_compare(item_text("rare_ring"))
            settle()
            step[0] = "regex picker"
            app.toggle_regex_picker()
            settle()
            step[0] = "exchange window"
            app.toggle_exchange_window()
            settle()
            if look:
                look(app)
        finally:
            app.quit()
            settle()
    qt.removeEventFilter(spy)
    return shown


def unexpected(shown: list[dict]) -> list[dict]:
    return [s for s in shown if s["class"] not in EXPECTED and not s["popup"]]


def main() -> None:
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    shown = scan()
    print(json.dumps({"shown": shown, "unexpected": unexpected(shown)}))


if __name__ == "__main__":
    main()
