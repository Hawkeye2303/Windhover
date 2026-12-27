"""Writes data/fixed_unique_lines.json: the lines of each unique that every copy has, always the
same, and that the trade site has no stat for (1.0.16.45, items/fixed_lines.py). The price window
says "fixed on this unique" only of these.

    .venv\\Scripts\\python tools\\fixed_unique_lines.py            # shows the differences
    .venv\\Scripts\\python tools\\fixed_unique_lines.py --write

Reads the installed Path of Building for PoE2 (Data/Uniques/*.lua) and the trade stats the app
downloaded (userdata/trade_data/stats.json); sends nothing and changes neither. A line counts
when it has no roll range and belongs to no variant and no group of choices. Run it after Path of
Building or the trade data was updated.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.items.parser import parse_stat_line, plain_spaces  # noqa: E402
from windhover.pricing.stat_match import TradeStats  # noqa: E402

OUT = ROOT / "data" / "fixed_unique_lines.json"
POB = Path(os.environ.get("APPDATA", "")) / "Path of Building Community (PoE2)"
COMMENT = ("Per unique, the lines every copy has, always the same, that the trade site has no stat "
           "for: from Path of Building's unique items and the trade site's stat list, by "
           "tools/fixed_unique_lines.py (1.0.16.45). Never edited by hand.")
BLOCK = re.compile(r"\[\[\n(.*?)\]\]", re.S)
TAG = re.compile(r"\{([^}]*)\}")
RANGE = re.compile(r"\((-?[\d.]+)-+[\d.]+\)")
MOD_ID = re.compile(r"\w+\d+_*")
"""A unique's own mod written by its id, not its text."""


def fixed_lines(block: list[str], stats: TradeStats) -> set[str]:
    start = next((i for i, l in enumerate(block) if l.startswith("Implicits:")), None)
    if start is None:
        return set()
    lines, free = [], []
    for raw in block[start + 1:]:
        tags = {t.partition(":")[0] for t in TAG.findall(raw)}
        text = plain_spaces(TAG.sub("", raw)).strip()
        if not text or MOD_ID.fullmatch(text) or text.startswith("Grants Skill:"):
            continue
        lines.append(parse_stat_line(RANGE.sub(r"\1", text)))
        free.append(not tags & {"variant", "group"} and not RANGE.search(text))
    found = stats.mod_lines(lines, "unique")
    out = set()
    for (at, line), (end, _) in zip(found, [*found[1:], (len(lines), None)]):
        if end - at == 1 and free[at] and not any(
                stats.match(line.template, kind, None, line.values) for kind in ("unique", "implicit")):
            out.add(line.text)
    return out


def collect(pob: Path, stats: TradeStats) -> dict[str, list[str]]:
    uniques: dict[str, set[str]] = {}
    for path in sorted((pob / "Data" / "Uniques").glob("*.lua")):
        for text in BLOCK.findall(path.read_text(encoding="utf-8")):
            block = text.strip().split("\n")
            lines = fixed_lines(block, stats)
            uniques[block[0]] = uniques[block[0]] & lines if block[0] in uniques else lines
    return {name: sorted(lines) for name, lines in sorted(uniques.items()) if lines}


def main() -> int:
    parser = argparse.ArgumentParser(description="The fixed lines of uniques the site can't search.")
    parser.add_argument("--pob", type=Path, default=POB)
    parser.add_argument("--stats", type=Path, default=ROOT / "userdata" / "trade_data" / "stats.json")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    new = collect(args.pob, TradeStats.from_file(args.stats))
    if not new:
        print("Nothing found: is Path of Building installed there?")
        return 1
    old = json.loads(OUT.read_text(encoding="utf-8"))["uniques"] if OUT.exists() else {}
    for name in sorted(old.keys() | new.keys()):
        for sign, lines in (("-", set(old.get(name, ())) - set(new.get(name, ()))),
                            ("+", set(new.get(name, ())) - set(old.get(name, ())))):
            for line in sorted(lines):
                print(f"{sign} {name}: {line}")
    print(f"{sum(map(len, new.values()))} lines on {len(new)} uniques")
    if args.write:
        OUT.write_text(json.dumps({"_comment": COMMENT, "uniques": new}, ensure_ascii=False,
                                  indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
