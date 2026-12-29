"""Run by tests/test_ui.py in a subprocess (Windows fonts and QT_SCALE_FACTOR set before Qt
starts): the price window with a rare's stat rows and ten results, in every in-game theme.
Prints one JSON line: per theme the window's height, the screen's height, and whether the
stat rows or the result rows had to scroll."""
import dataclasses
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

import tests  # noqa: E402
from windhover.items import parse_item  # noqa: E402
from windhover.pricing.exchange_ids import ExchangeIds  # noqa: E402
from windhover.pricing.prices import PriceTable, PricingConfig  # noqa: E402
from windhover.pricing.stat_match import TradeStats  # noqa: E402
from windhover.pricing.trade import parse_fetch  # noqa: E402
from windhover.ui.price_view import build_price_view  # noqa: E402
from windhover.ui.price_window import PriceWindow  # noqa: E402
from windhover.ui.result_view import converter, estimate_text, result_rows  # noqa: E402
from tests.pricing_fakes import fixture  # noqa: E402

ITEM = sys.argv[1] if len(sys.argv) > 1 else "rare_ring"
stats = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
text = (tests.FIXTURES / "items" / "advanced" / f"{ITEM}.txt").read_text(encoding="utf-8")
item = parse_item(text)
view = build_price_view(item, ExchangeIds.from_file().match(item.base_type), stats)

now = datetime(2026, 12, 5, 21, 0, tzinfo=timezone.utc)
config = PricingConfig.from_file()
rates = PriceTable("currency-exchange", "L", "CurrencyExchange", "Divine Orb",
                   {"Chaos Orb": 11.4, "Exalted Orb": 420.0}, {}, 0.0, etag="0")
base = [l for l in parse_fetch(fixture("trade_fetch.json")) if l.item]
prices = [(3, "exalted"), (5, "exalted"), (8, "exalted"), (12, "exalted"), (1, "chaos"),
          (25, "exalted"), (2, "chaos"), (60, "exalted"), (1, "divine"), (2, "mirror")]
listings = [dataclasses.replace(base[i % len(base)], id=f"x{i}", amount=a, currency=c,
                                indexed=now - timedelta(minutes=17 * (i + 1) ** 2))
            for i, (a, c) in enumerate(prices)]
rows = result_rows(listings, now, converter(rates, config, {}))
estimate = estimate_text(rows, rates, config)

out = {"rows": len(view.rows), "screen": app.primaryScreen().availableGeometry().height()}
for key in ("gold", "blue", "violet", "breach", "cyberpunk"):
    w = PriceWindow(key)
    w.show_view(view, "Standard", search_ready=True)
    w.results.show_results(37, rows, estimate)
    for _ in range(4):
        app.processEvents()
    w._fit()
    body = w.scroll.widget()
    out[key] = {"height": w.height(), "content": w._content_height(),
                "rows_scroll": w.scroll.height() < body.layout().totalHeightForWidth(body.width()),
                "results_scroll": w.results.list.height() < w.results.list_height()}
    w.close()
print(json.dumps(out))
