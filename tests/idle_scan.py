"""Does any page of the main window keep laying itself out while nothing happens? Run by
tests/test_idle_pages.py, one subprocess per theme, with Windows' fonts and offscreen:

    idle_scan.py <theme>

Opens every page and tab (each regex builder in both layouts, each Settings section, the Build
page's tabs with a build), lets it settle and counts the layout requests that
still arrive; then the same with the window minimised, where a page goes on working like a
shown one (Qt calls a minimised window visible). The window's and the app's own refresh timers
are stopped first: what is left asks for the next pass by itself (fix/regex-cpu, 2026-12-23:
three builder tabs did, a full processor core as long as they were open). Prints one JSON line:
what was opened, and what never got quiet."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402,F401  (adds src/ to sys.path, blocks the network)
from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

SETTLE, WATCH = 30, 12
"""Event passes: to settle (a first show places itself in a few), then to watch."""
SIZES = {
    "violet": [(1856, 640), (1872, 644), (1888, 640), (1888, 644)],
    "yule": [(1208, 656), (1216, 656)],
}
"""Where the Waystones tab's options went tight and open without end (1.0.14.3)."""


class Requests(QObject):
    """Counts the layout requests of the whole app, by the class that got them."""

    def __init__(self, qt):
        super().__init__()
        self.found: dict[str, int] = {}
        self.on = False
        qt.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:   # noqa: N802
        if self.on and event.type() == QEvent.Type.LayoutRequest:
            name = type(obj).__name__
            self.found[name] = self.found.get(name, 0) + 1
        return False


def still_working(qt, requests) -> dict:
    """The layout requests that keep arriving after settling ({} for a quiet window)."""
    requests.on = False
    for _ in range(SETTLE):
        qt.processEvents()
    requests.found, requests.on = {}, True
    for _ in range(WATCH):
        qt.processEvents()
    requests.on = False
    return requests.found


def tabs_of(name: str, page):
    """(label, function that opens it) for each tab of a page; one entry without tabs."""
    if name == "Regex":
        from windhover.ui.pages.regex import VIEWS
        for key, _, _ in VIEWS:
            yield key, lambda key=key: page.show_view(key)
            if key != "saved" and page.builders[key].options_panel is not None:
                yield f"{key}, other layout", page.builders[key].toggle_layout
    elif name == "Settings":
        for key in page.sections:
            yield key, lambda key=key: page.show_section(key, remember=False)
    elif name == "Build":
        for i, key in enumerate(("overview", "all stats", "browser")):
            yield key, lambda i=i: page.tabs.buttons()[i].click()
    else:
        yield "", lambda: None


def main(theme: str) -> None:
    from windhover.config.settings import Settings
    from windhover.config.startup import StartWithWindows
    from windhover.ui.app import OverlayApp
    from tests.test_build_page import gear_build
    from tests.test_hotkeys import FakeBackend
    from tests.test_ui import FakeRunKey, recent_log
    qt = QApplication.instance() or QApplication([])
    requests = Requests(qt)
    opened, busy = [], {}
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        log = folder / "Client.txt"
        log.write_bytes(recent_log())
        builds = folder / "builds"            # never the user's own Documents folder
        builds.mkdir()
        build = builds / "Test.xml"           # every slot filled, eleven jewels, no PoB started
        build.write_text(gear_build(jewels=11), encoding="utf-8")
        settings = folder / "settings.json"
        Settings(client_txt=str(log), league="Standard", pob_builds_folder=str(builds),
                 pob_build=str(build), theme_main=theme, festive_snow=False,
                 festive_twinkle=False).save(settings)
        app = OverlayApp(qt, settings_path=settings, db_path=folder / "test.db",
                         hotkey_backend=FakeBackend(),
                         startup=StartWithWindows(FakeRunKey(), command="x"))
        app.timer.stop()
        app.regex_ahead = False
        app.samples_dir = folder / "samples"   # never the real samples/
        for i in range(3):
            app.regex_store().add(f"Saved entry {i} with a long name that wraps", "a note",
                                  '"pack siz" "!ele weak"')
        app.open_main_window()
        window = app.main_window
        window.timer.stop()

        def check(label: str) -> None:
            opened.append(label)
            found = still_working(qt, requests)
            if found:
                busy[label] = found

        for name, _, page in window.pages:
            window.show_page(name)
            for tab, open_tab in tabs_of(name, page):
                open_tab()
                label = f"{name} / {tab}" if tab else name
                check(label)
                window.showMinimized()
                check(f"{label}, minimised")
                window.showNormal()
        window.show_page("Regex")
        regex = next(page for name, _, page in window.pages if name == "Regex")
        regex.show_view("waystone")
        if not regex.builders["waystone"].expanded:
            regex.builders["waystone"].toggle_layout()
        for size in SIZES.get(theme, []):
            window.resize(*size)
            check(f"Regex / waystone at {size[0]}x{size[1]}")
        app.quit()
    print(json.dumps({"theme": theme, "opened": opened, "busy": busy}))


if __name__ == "__main__":
    main(sys.argv[1])
