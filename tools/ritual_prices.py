"""Makes a league's file of unique price estimates from the poe.ninja answers that
tools/ritual_download.py saved (docs/ritual-prices.md "Prices of uniques"):

    .venv\\Scripts\\python tools\\ritual_prices.py <league> <folder>

<folder>: where the app looks, <userdata>/ritual_prices. Files only, no network.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from ritual_download import RAW                              # noqa: E402
from windhover.ritual.estimates import SOURCE, from_ninja    # noqa: E402
from windhover.ritual.unique_prices import CATEGORIES, UniquePrices   # noqa: E402


def main() -> None:
    league, folder = sys.argv[1], Path(sys.argv[2])
    kept = {}
    for name in CATEGORIES:
        path = RAW / "ninja" / f"{name}.json"
        kept[name] = {**from_ninja(json.loads(path.read_text(encoding="utf-8"))),
                      "asked": path.stat().st_mtime, "fresh_until": 0, "etag": ""}
    prices = UniquePrices(folder, None)
    out = prices.path(league)
    prices._write(out, {"source": SOURCE, "league": league, "categories": kept})
    print(sum(len(c["uniques"]) for c in kept.values()), "uniques,", out.stat().st_size,
          "bytes,", datetime.fromtimestamp(min(c["asked"] for c in kept.values()),
                                           timezone.utc).isoformat(), out)


if __name__ == "__main__":
    main()
