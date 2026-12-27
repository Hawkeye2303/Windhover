"""Draws the Ritual prices over the maintainer's screenshots, as the app would show them
(docs/ritual-prices.md "What was checked"):

    .venv\\Scripts\\python tools\\ritual_preview.py <userdata copy> <out folder> <theme> [numbers]

The userdata copy holds price_cache/ and ritual_prices/. Offscreen, no network, no window
on the desktop; nothing of the running app is touched. Prints the times and prices.
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
FOLDER = Path(sys.argv[2]).resolve()
FOLDER.mkdir(parents=True, exist_ok=True)
os.chdir(FOLDER)
Path("offscreen.json").write_text(json.dumps({"screens": [
    {"name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080, "dpr": 1}]}), encoding="utf-8")
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=offscreen.json"
os.environ["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"

from PySide6.QtCore import QPoint, QRectF                       # noqa: E402
from PySide6.QtGui import QImage, QPainter                      # noqa: E402
from PySide6.QtWidgets import QApplication                      # noqa: E402

import ritual_check                                             # noqa: E402
from windhover.pricing.exchange_ids import ExchangeIds   # noqa: E402
from windhover.pricing.prices import PriceCache, PricingConfig, PriceError   # noqa: E402
from windhover.ritual.unique_prices import UniquePrices   # noqa: E402
from windhover.runeshape.rewards import Settings         # noqa: E402
from windhover.runeshape.value import Rules              # noqa: E402
from windhover.screen.capture import Frame               # noqa: E402
from windhover.ui import ritual                          # noqa: E402

LEAGUE = "Conquerors of Wraeclast"


def offline(*_args, **_kw):
    raise PriceError("no network here")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    app = QApplication([])
    userdata, theme = Path(sys.argv[1]), sys.argv[3]
    numbers = [int(n) for n in sys.argv[4:]] or list(range(1, 8))
    config = PricingConfig.from_file()
    hours = sorted((userdata / "price_cache/currency-exchange").rglob("hours_*.json"))
    now = float(hours[-1].stem.split("_")[1]) + 3600 + 600      # ten minutes after it closed
    cache = PriceCache(config, offline, lambda: "preview", userdata / "price_cache",
                       clock=lambda: now)
    ids, files = ExchangeIds.from_file(), ritual.Files()
    start = time.perf_counter()
    files.get()
    print(f"fingerprints loaded once: {time.perf_counter() - start:.2f} s")
    prices = UniquePrices(userdata / ritual.PRICES_FOLDER, None, clock=lambda: now)
    rules = Rules.from_settings(Settings.load().confidence, config)
    labels = ritual.RitualLabels(theme)
    for n in numbers:
        shot = QImage(str(ritual_check.SAMPLES / f"Ritual_{n}.png")).convertToFormat(
            QImage.Format.Format_RGB32)
        w = max(int(0.45 * shot.width()), ritual.picture_width(shot.width(), shot.height()))
        h = int(0.8 * shot.height())
        part = shot.copy(0, 0, w, h)
        frame = Frame(w, h, bytes(part.constBits()), 0, 0, (0, 0, shot.width(), shot.height()))
        t0 = time.perf_counter()
        reading = ritual.read_ritual(frame, files)
        t1 = time.perf_counter()
        shown = ritual.load_prices(reading.items, cache, ids, LEAGUE,
                                   prices.load(LEAGUE), rules, now)
        t2 = time.perf_counter()
        labels.show_items(ritual.place(reading, 0, 0, screen=QRectF(0, 0, 1920, 1080)),
                          shown.items, shown.note)
        app.processEvents()
        painter = QPainter(shot)
        painter.drawPixmap(QPoint(labels.x(), labels.y()), labels.grab())
        painter.end()
        t3 = time.perf_counter()
        out = FOLDER / f"Ritual_{n}_{theme}.png"
        shot.save(str(out))
        print(f"== {n}: read {t1 - t0:.2f} s, prices {t2 - t1:.2f} s, drawn {t3 - t2:.2f} s, {out}")
        for p in ritual.rv.by_value(shown.items):
            print(f"   {p.title} | {p.value.text} {p.value.each_text} | {p.value.colour}"
                  f"{' BEST' if p.value.best else ''} | {'; '.join(p.value.hover_lines())}")
        print("  ", shown.note.replace("\n", " / "))
    labels.close_labels("done")


if __name__ == "__main__":
    main()
