"""Makes data/item_fingerprints.json from the pictures tools/ritual_download.py saved:

    .venv\\Scripts\\python tools\\ritual_fingerprints.py

One entry per picture, naming every unique and exchange item that has it. The pictures
themselves stay in data_raw/ (git-ignored). Works from files only, no network.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from ritual_download import RAW, ninja_icon, slug                         # noqa: E402
from windhover.item_grid import fingerprints as fp                 # noqa: E402
from windhover.item_grid.pictures import read_picture             # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "item_fingerprints.json"
def one(job):
    art, items, size = job
    path = RAW / "icons" / (slug(art) + ".png")
    if not path.exists():
        return art, None
    shape, *colours = read_picture(path.read_bytes())
    return art, fp.make(slug(art).removeprefix("Art~2DItems~"), *(size or shape), shape, items,
                        *colours)


FOLDER_SIZES = {"/WarStaves/": (2, 4), "/Foci/": (2, 3)}
"""For the few poe.ninja doesn't list: their folder's others."""


def jobs() -> tuple[dict[str, list[dict]], dict[str, tuple[int, int]]]:
    pictures = json.loads((RAW / "lists/item_pictures.json").read_text(encoding="utf-8"))
    static = json.loads((RAW / "lists/static.json").read_text(encoding="utf-8"))["result"]
    out: dict[str, dict[str, dict]] = {}
    sizes = {a: s for a in pictures["unique"].values()
             for part, s in FOLDER_SIZES.items() if part in a}
    for name, art in pictures["unique"].items():
        out.setdefault(art, {})[name] = {"name": name, "kind": "unique"}
    for f in sorted((RAW / "ninja").glob("*.json")):       # variants with their own picture
        for line in json.loads(f.read_text(encoding="utf-8"))["lines"]:
            art, sizes[art] = ninja_icon(line["icon"])
            out.setdefault(art, {})[line["name"]] = {"name": line["name"], "kind": "unique"}
    for group in static:
        for e in group["entries"]:
            art = pictures["base"].get(e["text"]) if e["id"] != "sep" else None
            if art:
                out.setdefault(art, {})[e["text"]] = {"name": e["text"], "kind": "exchange",
                                                      "group": group["id"]}
    return {a: list(v.values()) for a, v in sorted(out.items())}, sizes


def main() -> None:
    todo, sizes = jobs()
    with ProcessPoolExecutor(4) as pool:
        made = dict(pool.map(one, [(a, i, sizes.get(a)) for a, i in todo.items()],
                             chunksize=16))
    prints = [p for p in made.values() if p is not None]
    missing = [(a, [i["name"] for i in todo[a]]) for a, p in made.items() if p is None]
    meta = {"comment": "Item fingerprints for reading item grids (docs/ritual-prices.md): "
                       "light/dark patterns and coarse colours, no pictures. Made by "
                       "tools/ritual_fingerprints.py from RePoE-fork's PoE2 pictures.",
            "source": "https://repoe-fork.github.io/poe2/", "made": "2026-12-26"}
    size = fp.Library(prints, meta=meta).save(OUT)
    print(len(prints), "fingerprints,", f"{size:,} bytes;", len(missing), "without a picture:",
          missing)


if __name__ == "__main__":
    main()
