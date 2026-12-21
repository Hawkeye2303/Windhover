"""Run by tests/test_theme_breach.py in a subprocess (the Windows fonts set before Qt starts):
the price window's heading for every league in every in-game theme, at the window's one width.
Prints one JSON line: per theme and league the heading's text, its indent, its text's width
and the room beside the close button."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QFontInfo, QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

import tests  # noqa: E402
from tests.test_theme_breach import league_names  # noqa: E402
from windhover.items import parse_item  # noqa: E402
from windhover.pricing.exchange_ids import ExchangeIds  # noqa: E402
from windhover.pricing.stat_match import TradeStats  # noqa: E402
from windhover.ui import ingame, themes  # noqa: E402
from windhover.ui.price_view import build_price_view  # noqa: E402
from windhover.ui.price_window import PriceWindow  # noqa: E402

stats = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
text = (tests.FIXTURES / "items" / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
item = parse_item(text)
view = build_price_view(item, ExchangeIds.from_file().match(item.base_type), stats)

out = {}
for key in themes.THEMES:
    w = PriceWindow(key)
    w.show_view(view, "Standard", search_ready=True)
    w.show()
    app.processEvents()
    font = ingame.cached_font("heading", w.window_theme)
    found = {"_family": QFontInfo(font).family()}
    for league in league_names():
        w.league = league
        w._set_heading()
        app.processEvents()
        found[league] = {"text": w.window_title.text(), "indent": w.title_indent(),
                         "width": QFontMetrics(font).horizontalAdvance(w.window_title.text()),
                         "room": w.title_room(), "label": w.window_title.width()}
    out[key] = found
    w.close()
print(json.dumps(out))
