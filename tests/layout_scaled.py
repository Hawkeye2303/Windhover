"""Run by tests/test_ui.py in a subprocess with QT_SCALE_FACTOR set: builds the app with a
temporary settings folder, opens the main window and checks every page at its default and
minimum size and at 1280x800 and 1920x1080, in each theme (tests/layout_check.py). Prints one JSON line: the problems found, the window
size and the screen's free area. Offscreen; sends nothing."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402,F401  (adds src/ to sys.path)
from PySide6.QtWidgets import QApplication  # noqa: E402


def main() -> None:
    from windhover.config.settings import Settings
    from windhover.config.startup import StartWithWindows
    from windhover.ui.app import OverlayApp
    from windhover.ui.main_window import MIN_SIZE
    from tests.layout_check import check_every_page
    from tests.test_hotkeys import FakeBackend
    from tests.test_ui import FakeRunKey, recent_log
    qt = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        log = folder / "Client.txt"
        log.write_bytes(recent_log())
        settings = folder / "settings.json"
        builds = folder / "builds"            # never the user's own Documents folder
        builds.mkdir()
        build = builds / "Twister.xml"        # the Build page with a build, its gear and sets
        build.write_bytes((Path(__file__).parent / "fixtures" / "pob" / "small_build.xml")
                          .read_bytes())
        Settings(client_txt=str(log), league="Standard", pob_builds_folder=str(builds),
                 pob_build=str(build)).save(settings)
        app = OverlayApp(qt, settings_path=settings, db_path=folder / "test.db",
                         hotkey_backend=FakeBackend(),
                         startup=StartWithWindows(FakeRunKey(), command="x"))
        app.timer.stop()
        app.samples_dir = folder / "samples"   # never the real samples/
        store = app.regex_store()
        for i in range(3):
            store.add(f"Saved entry {i} with a long name that wraps in the list", "a note",
                      '"pack siz" "!ele weak"')
        app.open_main_window()
        window = app.main_window
        qt.processEvents()
        size = window.size().toTuple()
        free = qt.primaryScreen().availableGeometry().size().toTuple()
        # every theme, at the default, the minimum and three more sizes (v0.33.0, v0.33.1)
        found = check_every_page(window, [None, MIN_SIZE, (1140, 720), (1280, 800), (1920, 1080)],
                                 themes=("gold", "blue", "violet", "yule", "breach",
                                         "cyberpunk"))
        app.quit()
    print(json.dumps({"problems": {" ".join(map(str, k)): v for k, v in found.items()},
                      "window": size, "screen": free, "minimum": MIN_SIZE}))


if __name__ == "__main__":
    main()
