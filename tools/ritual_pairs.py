"""Compares all item fingerprints of the same size with each other, in grey and in colour
(docs/ritual-prices.md "What was checked"):

    .venv\\Scripts\\python tools\\ritual_pairs.py [part/parts]

Prints every pair at least 0.75 alike in grey, and the fingerprints that several items share.
No network, no screenshots.
"""
import math
import sys
from math import sumprod
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.item_grid import fingerprints as fp   # noqa: E402

SHOW = 0.75


def main() -> None:
    part, parts = map(int, (sys.argv[1] if len(sys.argv) > 1 else "1/1").split("/"))
    library = fp.Library.load(ROOT / "data/item_fingerprints.json")
    if part == 1:
        for p in library.prints:
            if len(p.items) > 1:
                print("SAME PICTURE |", f"{p.w}x{p.h} |", " / ".join(p.names))
    sizes, compared = {}, 0
    for p in library.prints:
        sizes.setdefault((p.w, p.h, p.picture), []).append(p)
    for (w, h, _), prints in sorted(sizes.items()):
        rows = []
        for p in prints:
            v = p.values()
            size = math.sqrt(sumprod(v, v)) or 1.0
            rows.append((p, [a / size for a in v]))
        for i in range(part - 1, len(rows), parts):
            p, a = rows[i]
            for q, b in rows[i + 1:]:
                compared += 1
                score = sumprod(a, b)
                if score >= SHOW:
                    ca, cb = ([c - 128 for c in x.colours] for x in (p, q))
                    colour = fp._alike(ca, cb)
                    print(f"{score:.3f} | {colour:.2f} | {w}x{h} | {' / '.join(p.names)} | "
                          f"{' / '.join(q.names)}")
    print("compared", compared, file=sys.stderr)


if __name__ == "__main__":
    main()
