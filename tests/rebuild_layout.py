"""Run by tests/test_rebuild_ui.py in a subprocess (real Windows fonts): the Runs page's
Rebuild from Client.txt with a preview and the start's catch-up note, in each theme at 1024x640 and 1280x800. Checks that
nothing is squeezed or overlaps (tests/layout_check.py), that the window keeps its size
when the panel opens and shows the preview, and that after one resize the layout settles:
further event passes move nothing. Prints one JSON line. Offscreen; sends nothing."""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402,F401  (adds src/ to sys.path)
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

SIZES = [(1024, 640), (1280, 800)]
THEMES = ("gold", "blue", "violet", "yule")


def geometry(root: QWidget) -> dict:
    return {id(w): (type(w).__name__, w.geometry().getRect())
            for w in root.findChildren(QWidget) if w.isVisible()}


def main() -> None:
    from windhover.config.settings import Settings
    from windhover.config.startup import StartWithWindows
    from windhover.ui.app import OverlayApp
    from tests.layout_check import settle, squeezed
    from tests.test_hotkeys import FakeBackend
    from tests.test_rebuild_ui import FIXED_NOW, evening_log, fixed_clock
    from tests.test_ui import FakeRunKey
    qt = QApplication.instance() or QApplication([])
    problems: dict[str, list[str]] = {}
    checked = []
    with tempfile.TemporaryDirectory() as d, fixed_clock():   # any hour: a fixed evening
        folder = Path(d)
        log = folder / "Client.txt"
        log.write_bytes(evening_log(FIXED_NOW))
        settings = folder / "settings.json"
        builds = folder / "builds"            # never the user's own Documents folder
        builds.mkdir()
        Settings(client_txt=str(log), league="Standard",
                 pob_builds_folder=str(builds)).save(settings)
        app = OverlayApp(qt, settings_path=settings, db_path=folder / "test.db",
                         hotkey_backend=FakeBackend(),
                         startup=StartWithWindows(FakeRunKey(), command="x"))
        app.samples_dir = folder / "samples"   # never the real samples/
        app.show()
        app.timer.stop()
        app.open_main_window()
        window = app.main_window
        window.show_page("Runs")
        page = window.runs_page
        settle()
        page.show_rebuild(True)
        page.rebuild.read()
        end = time.monotonic() + 60
        while page.rebuild.reading and time.monotonic() < end:
            qt.processEvents()
            time.sleep(0.005)
        settle()
        if page.rebuild.plan is None or not page.rebuild.plan.add:
            problems["preview"] = ["no runs to add in the preview"]
        # the start's catch-up note above it all (v0.50.0), with Details, Undo and ✕
        from windhover import APP_NAME, catch_up
        while app.catch_up_job is not None and time.monotonic() < end:
            qt.processEvents()
            time.sleep(0.005)
        app.catch_up = catch_up.CatchUp(
            f"Caught up 12 maps from while {APP_NAME} was closed (2 corrected).", caught=True,
            plan=page.rebuild.plan, backup=folder / "backups" / "x.db")
        page.show_catch_up()
        if not page.catch_up_undo.isVisibleTo(page):
            problems["note"] = ["no Undo on the catch-up note"]
        page.show_rebuild(False)
        for theme_key in THEMES:
            window.set_theme(theme_key)
            settle()
            for size in SIZES:
                label = f"{theme_key} {size[0]}x{size[1]}"
                found = []
                window.resize(*size)
                settle()
                before = window.size().toTuple()
                page.show_rebuild(True)
                settle()
                found += squeezed(window)
                if window.size().toTuple() != before:
                    found.append(f"window resized {before} -> {window.size().toTuple()}")
                    window.resize(*before)
                    settle()
                # one resize, then the layout settles: more passes move nothing
                window.resize(size[0] + 37, size[1] + 23)
                settle()
                placed = geometry(window)
                settle()
                if geometry(window) != placed:
                    found.append("still moving after one resize")
                found += [f"after resize: {p}" for p in squeezed(window)]
                window.resize(*size)
                settle()
                page.show_rebuild(False)
                settle()
                if window.size().toTuple() != before:
                    found.append(f"back to runs resized {before} -> {window.size().toTuple()}")
                if found:
                    problems[label] = found
                checked.append(label)
        app.quit()
    print(json.dumps({"problems": problems, "checked": checked}))


if __name__ == "__main__":
    main()
