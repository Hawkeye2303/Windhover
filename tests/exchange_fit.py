"""Run by tests/test_exchange_window.py in a subprocess (Windows fonts and QT_SCALE_FACTOR set
before Qt starts): the currency exchange window (layout 2) in every in-game theme and state:
a direct rate, an implied one, a thin market, a rate under 1, suggestions while typing, no
data yet, the favourites with a pair that has no price, and no favourites. Prints one JSON
line: per theme and state the window's height, the height its content wants, and the widgets
that overlap or are squeezed (made-up exchange data, no network)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

from windhover.pricing.prices import NO_EXCHANGE_DATA  # noqa: E402
from windhover.ui.exchange_window import ExchangeWindow  # noqa: E402
from tests.layout_check import squeezed  # noqa: E402
from tests.test_exchange_rates import ANNUL, CHAOS, DIV, EX, NOW, OLD, OMEN, book  # noqa: E402
from tests.test_ui import overlapping_widgets  # noqa: E402

FAVOURITES = [(DIV, CHAOS), (ANNUL, EX), (OMEN, CHAOS), (CHAOS, DIV), (DIV, OLD)]
NOTE = ("Couldn't get the latest hour: showing the saved copy. Priced in Divine Orb (the "
        "exchange's anchor this hour).")


def settle():
    for _ in range(4):
        app.processEvents()


out = {"screen": app.primaryScreen().availableGeometry().height()}
for key in ("gold", "blue", "violet"):
    for case in ("direct", "implied", "thin", "under one", "suggestions", "no data",
                 "favourites", "no favourites"):
        w = ExchangeWindow(key)
        w.move(10, 10)
        w.open_window("Standard")
        if case == "no data":
            w.show_message(NO_EXCHANGE_DATA)
        else:
            pairs = {"direct": (DIV, CHAOS), "implied": (ANNUL, EX), "thin": (OMEN, CHAOS),
                     "under one": (CHAOS, DIV)}.get(case, (DIV, CHAOS))
            w.set_book(book(), lambda v: f"{v:.2f} div", NOW, *pairs,
                       [] if case == "no favourites" else FAVOURITES,
                       NOTE if case == "direct" else "")
            if case == "suggestions":
                w.have_field.setText("orb")
                w.suggest(w.have_field, "orb")
            if case in ("favourites", "no favourites"):
                w.tab_buttons["favourites"].click()
        first = w.height()   # as measured by the window itself, before any event pass
        settle()
        w._fit()
        settle()
        needed = w.panel.layout().totalHeightForWidth(w.width())
        out[f"{key}/{case}"] = {"height": w.height(), "needed": needed, "first": first,
                                "overlap": [str(x) for x in overlapping_widgets(w)],
                                "squeezed": [str(x) for x in squeezed(w)]}
        w.close_window()
        w.deleteLater()
        settle()
print(json.dumps(out))
