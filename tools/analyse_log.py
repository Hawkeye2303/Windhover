"""Survey a Client.txt copy: group lines into patterns, count them, keep examples.

Use after game patches to spot new or changed log lines.

    python tools/analyse_log.py [samples/Client.txt] [samples/log_patterns.txt]

The output contains raw log text (chat, player names), so it is written to
samples/ by default, which is git-ignored. Never point it at a tracked folder.
"""
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFIX = re.compile(r"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) (\d+) ([0-9a-f]+) \[(\w+) Client (\d+)\] ?(.*)$")
TAG = re.compile(r"^(\[[^\]]+\](?:\[[^\]]+\])?)")
AREA = re.compile(r'^Generating level (\d+) area "([^"]+)" with seed (\d+)')


def shape(msg: str) -> str:
    """Reduce a message to a pattern key: numbers masked, long text shortened."""
    if msg.startswith(": "):
        body = re.sub(r"\d+", "N", msg[2:])
        words = body.split()
        if len(words) > 6:
            return ": " + " ".join(words[:2]) + " ... " + " ".join(words[-4:])
        return ": " + body
    if msg[:1] in "#@$&%":
        return "CHAT " + msg[:1]
    m = TAG.match(msg)
    if m:
        rest = re.sub(r"\d+", "N", msg[m.end():]).strip()
        return m.group(1) + " " + " ".join(rest.split()[:3])
    return re.sub(r"\d+", "N", " ".join(msg.split()[:4]))


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "samples" / "Client.txt"
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "samples" / "log_patterns.txt"

    counts: Counter[str] = Counter()
    examples: dict[str, list[str]] = defaultdict(list)
    levels: Counter[str] = Counter()
    areas: Counter[str] = Counter()
    n = 0
    first = last = None

    with open(src, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            n += 1
            line = line.rstrip("\r\n")
            m = PREFIX.match(line)
            if m:
                date, _, _, level, _, msg = m.groups()
                first = first or date
                last = date
                levels[level] += 1
                key = f"{level:5} {shape(msg)}"
                if a := AREA.match(msg):
                    areas[a.group(2)] += 1
            else:
                msg = line
                key = "NOPREFIX " + re.sub(r"\d+", "N", line[:40])
            counts[key] += 1
            ex = examples[key]
            if len(ex) < 2:
                ex.append(msg[:220])
            else:
                ex[1] = msg[:220]  # keep the most recent as second example

    with open(dst, "w", encoding="utf-8") as out:
        out.write(f"lines={n} first={first} last={last}\nlevels: {dict(levels)}\n\n")
        out.write(f"== area ids ({len(areas)} distinct) ==\n")
        for area, c in sorted(areas.items()):
            out.write(f"{c:>7}  {area}\n")
        out.write("\n== line patterns ==\n")
        for key, c in sorted(counts.items(), key=lambda x: -x[1]):
            out.write(f"{c:>9}  {key}\n")
            for e in examples[key]:
                out.write(f"             ex: {e}\n")
    print(f"{n} lines, {len(counts)} patterns, {len(areas)} areas -> {dst}")


if __name__ == "__main__":
    main()
