"""The Build page settles at every window size (v0.44.2; the maintainer's report of 2026-12-08:
maximised, the jewels flickered without end, and once the app crashed). Run by hand, or by
tests/test_build_page.py on a small sample:

    .venv\\Scripts\\python -m tests.build_page_sweep [--scale 1.25] [--step 4] [--jewels 0,1,5,6,11,20]

It starts itself again in a subprocess with the offscreen platform, a 2560×1600 screen,
Windows' fonts and QT_SCALE_FACTOR (Windows display scaling: set before Qt starts). For
every jewel count it builds the page once, then for every window width from the minimum
(1024) to the screen's logical width (2560 / scale) in `--step` px and heights from the
minimum (640) to the screen's logical height it checks:
- one window resize makes at most one calculation (`BuildPage.plan`);
- it settles: Qt hands layout requests up one level per event pass, so events are processed
  until a pass brings the page none (at most 50 passes; the most needed is reported), then
  five more passes bring no LayoutRequest or Resize to the page or anything in it, and no
  calculation;
- the calculation gives the same result twice in a row, equal to the one applied;
- a grown inventory still fits the visible height.
Prints one JSON line: sizes checked, problems (the first 20), the most calculations one
resize made, the time taken.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCREEN = (2560, 1600)


def _child(scale: float, step: int, jewel_counts: list[int], heights_step: int) -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication, QWidget

    from windhover.ui import kit
    from windhover.ui.inventory import UNIT_MAX
    from windhover.ui.pages import build as build_mod
    from tests import test_build_page as tb

    calls = {"n": 0}
    original = build_mod.BuildPage.plan

    def counted(self):
        calls["n"] += 1
        return original(self)
    build_mod.BuildPage.plan = counted

    class Work(QObject):
        """LayoutRequest and Resize events that reach the page or anything in it."""
        def __init__(self, page):
            super().__init__()
            self.page, self.n, self.seen = page, 0, []

        def eventFilter(self, obj, event):   # noqa: N802
            if (event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize)
                    and isinstance(obj, QWidget)
                    and (obj is self.page or self.page.isAncestorOf(obj))):
                self.n += 1
                self.seen.append(f"{type(obj).__name__}:{obj.objectName()}:{event.type().name}")
            return False

    tb.InventoryTests.setUpClass()
    qt = QApplication.instance()
    screen = qt.primaryScreen().geometry()
    widths = list(range(1024, screen.width() + 1, step))
    if widths[-1] != screen.width():
        widths.append(screen.width())
    heights = list(range(640, screen.height() + 1, heights_step))
    if heights[-1] != screen.height():
        heights.append(screen.height())
    problems, checked, most, settle = [], 0, 0, 0
    started = time.perf_counter()
    for jewels in jewel_counts:
        case = tb.InventoryTests("test_seventeen_jewels_all_fit_at_every_size")
        case.setUp()
        page = case.page_for(tb.gear_build(jewels=jewels), size=(1024, 640))
        window = case.app.main_window
        work = Work(page)
        for height in heights:
            for width in widths:
                calls["n"] = 0
                window.resize(width, height)
                # Qt hands a layout request up one level per event pass: wait until a pass
                # brings none (a page that never settles fails below)
                qt.installEventFilter(work)
                for passes in range(1, 51):
                    work.n = 0
                    qt.processEvents()
                    if not work.n:
                        break
                qt.removeEventFilter(work)
                settle = max(settle, passes)
                made = calls["n"]
                most = max(most, made)
                where = f"{jewels} jewels, {width}x{height}"
                if made > 1:
                    problems.append(f"{where}: {made} calculations for one resize")
                calls["n"] = 0
                qt.installEventFilter(work)
                work.n, work.seen = 0, []
                for _ in range(5):
                    qt.processEvents()
                qt.removeEventFilter(work)
                if work.n or calls["n"]:
                    problems.append(f"{where}: still working after the resize "
                                    f"({work.n} layout events: {sorted(set(work.seen))}, {calls['n']} calculations)")
                applied = page.last_plan
                first, second = page.plan(), page.plan()
                if not first == second == applied:
                    problems.append(f"{where}: {applied} / {first} / {second}")
                page._apply(applied)   # measuring tried other sizes: back to the chosen
                kit.refresh_layouts(page.gear_card)   # nested layouts' cached sizes too
                gear = page.gear_card.layout()
                if applied.unit > UNIT_MAX and gear.heightForWidth(applied.gear) > page.scroll.height():
                    problems.append(f"{where}: grown gear taller than the page")
                checked += 1
        case.app.quit()
        case.app = None
    return {"scale": scale, "screen": [screen.width(), screen.height()], "checked": checked,
            "most_calculations_per_resize": most, "most_event_passes_to_settle": settle, "problems": problems[:20],
            "problem_count": len(problems), "seconds": round(time.perf_counter() - started, 1)}


def run(scale: float, step: int = 4, jewels=(0, 1, 5, 6, 11, 20), heights_step: int = 40,
        timeout: int = 3600) -> dict:
    """The sweep at one scale, in a subprocess; returns its JSON result."""
    with tempfile.TemporaryDirectory() as d:
        # the config path must be relative (a 'C:' breaks the platform argument)
        (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
            "name": "s", "x": 0, "y": 0, "width": SCREEN[0], "height": SCREEN[1],
            "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                   QT_SCALE_FACTOR=str(scale), QT_QPA_FONTDIR="C:/Windows/Fonts",
                   PYTHONPATH=str(ROOT))
        done = subprocess.run([sys.executable, "-m", "tests.build_page_sweep", "--child",
                               "--scale", str(scale), "--step", str(step),
                               "--heights-step", str(heights_step),
                               "--jewels", ",".join(str(j) for j in jewels)],
                              capture_output=True, text=True, env=env, timeout=timeout, cwd=d)
        lines = done.stdout.strip().splitlines()
        if not lines or not lines[-1].startswith("{"):
            raise RuntimeError(f"exit {done.returncode}: {done.stdout[-1500:]} {done.stderr[-3000:]}")
        return json.loads(lines[-1])


def main(argv: list[str]) -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--step", type=int, default=4)
    parser.add_argument("--heights-step", type=int, default=40)
    parser.add_argument("--jewels", default="0,1,5,6,11,20")
    parser.add_argument("--child", action="store_true")
    args = parser.parse_args(argv)
    jewels = [int(j) for j in args.jewels.split(",") if j != ""]
    if args.child:
        result = _child(args.scale, args.step, jewels, args.heights_step)
    else:
        result = run(args.scale, args.step, jewels, args.heights_step)
    print(json.dumps(result))
    return 0 if not result["problems"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
