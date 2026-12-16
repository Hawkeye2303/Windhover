"""Run by tests/test_pob_window.py in a subprocess (Windows fonts and QT_SCALE_FACTOR set
before Qt starts; v0.56.1, the maintainer's report: a ring compared with a build with three ring
slots cut the window's whole right side). Every slot type with the most slots it can have
(three rings, a weapon in both weapon sets, two flasks, three charms, twenty jewel sockets,
an item offered to every slot), with the longest item names we have (from the trade site's
item list) and long stat names, "No upgrade" with its longest note, big numbers, in every
in-game theme, as the current window, a pinned card and a pinned window's full view. Prints
one JSON line: per case the window's width and what is cut (tests/cut_check.py). Made-up
numbers, no PoB."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

from windhover.pob.view import from_raw  # noqa: E402
from windhover.ui.compare_window import CompareWindow  # noqa: E402
from tests.cut_check import cut_widgets, inside_screen  # noqa: E402
from tests.compare_cases import CASES, HEADING  # noqa: E402


def settle(w):
    for _ in range(4):
        app.processEvents()
    w._fit()
    app.processEvents()


out = {"screen": [app.primaryScreen().availableGeometry().width(),
                  app.primaryScreen().availableGeometry().height()]}
for key in ("gold", "blue", "violet"):
    for case, raw in CASES.items():
        for mode in ("current", "card", "pinned_full"):
            w = CompareWindow(key)
            w.move(40, 10)
            w.price = "~b/o 1,250 divine"
            w.show_item(raw["name"], raw["base"], "Unique")
            w.build.set_more_open(True)
            w.show_result(from_raw(raw), HEADING)
            settle(w)
            if mode != "current":
                w.set_pinned(True)
                w.set_card(True)
                settle(w)
                if mode == "pinned_full":
                    w.toggle_card()
                    settle(w)
            slots = [s for s in range(len(w.build.result.slots))] if mode != "card" else [0]
            found: list[str] = []
            widths = set()
            for index in slots:   # every slot shown in turn
                if mode != "card" and index:
                    w.build.select(index)
                    settle(w)
                found += [f"slot {index}: {x}" for x in cut_widgets(w)]
                if not inside_screen(w):
                    found.append(f"slot {index}: off the screen {w.geometry()}")
                widths.add(w.width())
            out[f"{key}/{case}/{mode}"] = {"widths": sorted(widths), "cut": found[:12]}
            w.close_window()
            w.deleteLater()
            app.processEvents()
print(json.dumps(out))
