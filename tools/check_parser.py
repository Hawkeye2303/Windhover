"""Run the log parser over a Client.txt copy and print event counts.

Use after patches to confirm the parser still recognises the log.

    python tools/check_parser.py [samples/Client.txt]

Prints counts and area IDs only (no player names, no chat).
Lines that look like tracked events but didn't parse are counted as "near misses".
"""
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from windhover.logparser import AreaClassifier, parse_line  # noqa: E402
from windhover.logparser import events as ev  # noqa: E402

# Loose keywords for lines we intend to parse; a miss means a format may have changed.
NEAR = re.compile(r"Generating level|LOADING SCREEN|has been slain|committed suicide|"
                  r"is now level|AFK mode is now|\[WINDOW\] (?:Gained|Lost) focus|"
                  r"Closing game|Abnormal disconnect|LOG FILE OPENING")
CHAT = re.compile(r"\] [#$%&@]")


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "samples" / "Client.txt"
    classifier = AreaClassifier.from_file()
    counts: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    unknown_areas: Counter[str] = Counter()
    near_misses = 0

    with open(src, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            event = parse_line(line)
            if event is None:
                if NEAR.search(line) and not CHAT.search(line):
                    near_misses += 1
                continue
            counts[type(event).__name__] += 1
            if isinstance(event, ev.AreaEntered):
                cat = classifier.category(event.area_id)
                categories[cat] += 1
                if cat == "unknown":
                    unknown_areas[event.area_id] += 1

    print("events:")
    for name, c in counts.most_common():
        print(f"  {c:>8}  {name}")
    print("area entries by category:")
    for cat, c in categories.most_common():
        print(f"  {c:>8}  {cat}")
    print(f"unknown area ids: {dict(unknown_areas) or 'none'}")
    print(f"near misses (non-chat lines with event keywords that didn't parse): {near_misses}")


if __name__ == "__main__":
    main()
