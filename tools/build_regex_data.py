"""Build our own regex data from RePoE-fork's PoE2 export (CLAUDE.md section 4e, docs/regex.md
"Own regex data"). One command after a patch:

    .venv\\Scripts\\python tools\\build_regex_data.py --download    fetch the export (asks first)
    .venv\\Scripts\\python tools\\build_regex_data.py               build data/regex_own/
    .venv\\Scripts\\python tools\\build_regex_data.py --check       build and compare with the
                                                                  committed files (exit 1 if
                                                                  they differ)

Reads data_raw/repoe-poe2/ (git-ignored: RePoE's data belongs to Grinding Gear Games and is
never committed), the trade site's texts (userdata/trade_data/ when downloaded with Settings ->
Update trade data, else the committed snapshot), data/regex_check.json and the item copies
(tests/fixtures/items/, samples/items/ when present). The same input gives the same output.

--download is the only network use: the three files of data/regex_generate.json "repoe" and
the export's index page (for its version), from repoe-fork.github.io, one request every 2 s,
no retries, an honest User-Agent; it lists the URLs and asks before it starts (--yes skips the
question). Then run the tests: tests.test_regex_own, tests.test_regex_collisions.
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover import APP_NAME, APP_VERSION  # noqa: E402
from windhover.regex_builder import collisions as C  # noqa: E402
from windhover.regex_builder import generator as G  # noqa: E402

RAW_DIR = ROOT / "data_raw" / "repoe-poe2"
TRADE_DIR = ROOT / "userdata" / "trade_data"
SNAPSHOT = ROOT / "tests" / "fixtures" / "regex" / "trade_texts.json"
SOURCE_INFO = "SOURCE.json"


def trade_texts(trade_dir: Path = TRADE_DIR) -> tuple[list[str], list[str], str]:
    """(stat texts, item names, where from), as tools/check_regex_collisions.py reads them.
    trade_dir: the downloaded trade lists (tools/launch_refresh.py passes its staged ones)."""
    stats, items = trade_dir / "stats.json", trade_dir / "items.json"
    if stats.exists() and items.exists():
        return (C.stat_texts(json.loads(stats.read_text(encoding="utf-8"))),
                C.item_names(json.loads(items.read_text(encoding="utf-8"))),
                "userdata/trade_data")
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    return snap["stats"], snap["names"], "tests/fixtures/regex/trade_texts.json"


def sample_files(extra: Path | None) -> list[Path]:
    files = sorted((ROOT / "tests" / "fixtures" / "items").rglob("*.txt"))
    folder = extra if extra is not None else ROOT / "samples" / "items"
    if folder.exists():
        files += sorted(folder.rglob("*.txt"))
    return files


def download(raw_dir: Path, config: dict, assume_yes: bool, contact: str) -> int:
    repoe = config["repoe"]
    base = repoe["base_url"]
    urls = [base + name for name in repoe["files"]]
    agent = f"{APP_NAME}-regex-generator/{APP_VERSION} ({contact or 'local tool'})"
    print("Will download, one every", repoe.get("pause_seconds", 2), "s, no retries:")
    for url in [base] + urls:
        print("  ", url)
    print("User-Agent:", agent)
    print("Into:", raw_dir)
    if not assume_yes and input("Go ahead? [y/N] ").strip().lower() != "y":
        print("Nothing downloaded.")
        return 1
    raw_dir.mkdir(parents=True, exist_ok=True)
    info = {"from": base, "downloaded": datetime.date.today().isoformat(), "files": {}}
    pause = max(2.0, float(repoe.get("pause_seconds", 2)))
    for n, url in enumerate([base] + urls):
        if n:
            time.sleep(pause)
        request = urllib.request.Request(url, headers={"User-Agent": agent})
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read()
            modified = response.headers.get("Last-Modified", "")
        if url == base:
            title = re.search(rb"<title>([^<]*)</title>", body)
            version = re.search(r"version ([\w.]+)", title.group(1).decode("utf-8", "replace")) \
                if title else None
            info["repoe_version"] = version.group(1) if version else "unknown"
            print(f"  index: version {info['repoe_version']}")
            continue
        name = url.rsplit("/", 1)[1]
        (raw_dir / name).write_bytes(body)
        info["files"][name] = {"bytes": len(body), "last_modified": modified}
        print(f"  {name}: {len(body):,} bytes, {modified}")
    (raw_dir / SOURCE_INFO).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    return 0


def build(raw_dir: Path, samples: Path | None, quiet: bool = False,
          workers: int = 1, trade_dir: Path = TRADE_DIR) -> dict[str, str]:
    config = G.load_config()
    raw = G.Raw.load(raw_dir)
    stats, names, origin = trade_texts(trade_dir)
    files = sample_files(samples)
    base = C.build_corpus(stat_text_list=stats, names=names, sample_files=files)
    try:
        info = json.loads((raw_dir / SOURCE_INFO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    source = {
        "_comment": [
            "Our own regex data (CLAUDE.md section 4e, docs/regex.md 'Own regex data'), written",
            "by tools/build_regex_data.py from RePoE-fork's PoE2 export. The regexes are ours;",
            "the mod texts and names are game text and belong to Grinding Gear Games. Rebuild",
            "after a patch: --download, then the tool, then the tests."],
        "source": "RePoE-fork PoE2 export (https://repoe-fork.github.io/poe2/, "
                  "https://github.com/repoe-fork/repoe)",
        "repoe_version": info.get("repoe_version", "unknown"),
        "repoe_last_modified": (info.get("files", {}).get("mods.min.json", {})
                                .get("last_modified", "unknown")),
        "inputs": raw.checksums,
        "corpus": {"trade_texts": origin, "item_copies": len(files)},
    }
    log = (lambda text: None) if quiet else print
    built = G.build(raw, config, base, log=log, workers=workers)
    return G.outputs(built, source)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--raw", type=Path, default=RAW_DIR, help="the downloaded export")
    parser.add_argument("--out", type=Path, default=G.OUT_DIR, help="where to write")
    parser.add_argument("--samples", type=Path, default=None,
                        help="a folder of item copies (default samples/items when present)")
    parser.add_argument("--check", action="store_true",
                        help="build and compare with the files in --out; write nothing")
    parser.add_argument("--download", action="store_true", help="fetch the export first")
    parser.add_argument("--yes", action="store_true", help="don't ask before downloading")
    parser.add_argument("--contact", default="", help="contact for the User-Agent")
    parser.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 2)),
                        help="processes for the search (the result is the same with any number)")
    args = parser.parse_args()

    if args.download:
        result = download(args.raw, G.load_config(), args.yes, args.contact)
        if result:
            return result
    missing = [n for n in G.RAW_FILES if not (args.raw / n).exists()]
    if missing:
        print(f"Missing in {args.raw}: {', '.join(missing)}. Run with --download first.")
        return 2
    started = time.time()
    texts = build(args.raw, args.samples, quiet=args.check, workers=args.workers)
    if args.check:
        differ = [name for name, text in texts.items()
                  if not (args.out / name).exists()
                  or (args.out / name).read_text(encoding="utf-8") != text]
        print("Same as committed." if not differ else f"Differ: {', '.join(differ)}")
        return 1 if differ else 0
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (args.out / name).write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {len(texts)} files to {args.out} in {time.time() - started:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
