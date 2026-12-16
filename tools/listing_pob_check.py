"""Check that saved trade listings arrive in Path of Building with every line and value.

Usage: .venv\\Scripts\\python tools\\listing_pob_check.py [--pob <folder>] [--build <xml>]
       [--time] [fetch.json ...]

Reads the saved Format check fetches (samples/trade_fetch/, default) and, for every listing
an item a character can wear, writes it as item text (items/from_listing.py), lets the user's
own PoB parse it (the worker, as comparisons do; nothing is sent anywhere) and compares each
line, the quality, item level, sockets and flags (pob/listing_check.py). Prints the lines PoB
doesn't understand. With --time it also compares the first ten listings with the build, one
after another as "Compare all" does, and prints how long that took.
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.items.from_listing import ListingTextError, item_class, listing_text  # noqa: E402
from windhover.pob.engine import PobComparer, check_pob_folder  # noqa: E402
from windhover.pob.listing_check import check_listing  # noqa: E402
from windhover.pob.rules import load_rules, wearable  # noqa: E402
from windhover.pricing.trade import parse_fetch  # noqa: E402

DEFAULT_POB = Path(os.environ.get("APPDATA", "")) / "Path of Building Community (PoE2)"


def saved_listings(paths: list[Path]):
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for listing in parse_fetch(data):
            yield path.name, listing


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pob", type=Path, default=DEFAULT_POB)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--time", action="store_true")
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    problem = check_pob_folder(args.pob)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    files = args.files or sorted((ROOT / "samples" / "trade_fetch").glob("*.json"))
    build = args.build
    if build is None:
        settings = json.loads((ROOT / "userdata" / "settings.json").read_text(encoding="utf-8"))
        build = Path(settings.get("pob_build") or "")
    comparer = PobComparer(args.pob, build, working_folder=None)
    rules = load_rules()
    try:
        comparer.ensure_build()
        listings, lines, refused, unknown = 0, 0, Counter(), 0
        problems: list[str] = []
        not_counted: Counter = Counter()
        wearable_listings = []
        for name, listing in saved_listings(files):
            cls = item_class(listing.item)
            if not wearable(cls, rules):
                continue
            try:
                check = check_listing(comparer.worker, listing.item, listing.item_name)
            except ListingTextError as exc:
                refused[str(exc)] += 1
                continue
            wearable_listings.append(listing)
            listings += 1
            lines += check.lines
            unknown += not check.known
            problems += [f"{name} {check.name or listing.item_type}: {p}" for p in check.problems]
            not_counted.update(check.not_counted)
        print(f"{listings} listings, {lines} lines checked, {len(problems)} problems")
        for text, count in refused.items():
            print(f"  refused ({count}): {text}")
        for p in problems:
            print("  PROBLEM", p)
        print(f"Lines PoB reads but doesn't calculate ({len(not_counted)}):")
        for text, count in not_counted.most_common():
            print(f"  {count:3} × {text}")
        if args.time:
            batch = wearable_listings[:10]
            started = time.perf_counter()
            for listing in batch:
                comparer.compare(listing_text(listing.item))
            took = time.perf_counter() - started
            print(f"Compared {len(batch)} listings with the build in {took:.2f} s "
                  f"({took / max(1, len(batch)):.3f} s each; PoB already running)")
        return 1 if problems else 0
    finally:
        comparer.stop()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
