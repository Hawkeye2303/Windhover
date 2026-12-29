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
(tests/fixtures/items/, samples/items/ when present). The same input gives the same output. The
building itself is src/windhover/regex_builder/make_data.py, which the app's "Update regex data"
(Settings -> Game data) uses too, for a player's own copy.

--download is the only network use: the three files of data/regex_generate.json "repoe" and
the export's index page (for its version), from repoe-fork.github.io, one request every 2 s,
no retries, an honest User-Agent; it lists the URLs and asks before it starts (--yes skips the
question). Then run the tests: tests.test_regex_own, tests.test_regex_collisions.
"""
import argparse
import datetime
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover import APP_NAME, APP_VERSION  # noqa: E402
from windhover.regex_builder import generator as G  # noqa: E402
from windhover.regex_builder import make_data as M  # noqa: E402

RAW_DIR = ROOT / "data_raw" / "repoe-poe2"
TRADE_DIR = ROOT / "userdata" / "trade_data"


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
    info = {"downloaded": datetime.date.today().isoformat(), "files": {}}
    pause = max(2.0, float(repoe.get("pause_seconds", 2)))
    for n, url in enumerate([base] + urls):
        if n:
            time.sleep(pause)
        request = urllib.request.Request(url, headers={"User-Agent": agent})
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read()
            modified = response.headers.get("Last-Modified", "")
        if url == base:
            info["repoe_version"] = M.index_version(body)
            print(f"  index: version {info['repoe_version']}")
            continue
        name = url.rsplit("/", 1)[1]
        (raw_dir / name).write_bytes(body)
        info["files"][name] = {"bytes": len(body), "last_modified": modified}
        print(f"  {name}: {len(body):,} bytes, {modified}")
    M.write_source_info(raw_dir, base, info["downloaded"], info["repoe_version"], info["files"])
    return 0


def build(raw_dir: Path, samples: Path | None, quiet: bool = False,
          workers: int = 1, trade_dir: Path = TRADE_DIR) -> dict[str, str]:
    """samples: a folder of item copies (default samples/items when present); trade_dir: the
    downloaded trade lists (tools/launch_refresh.py passes its staged ones)."""
    return M.build(raw_dir, samples if samples is not None else ROOT / "samples" / "items",
                   trade_dir, workers=workers, log=(lambda text: None) if quiet else print)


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
    M.write(texts, args.out)
    print(f"Wrote {len(texts)} files to {args.out} in {time.time() - started:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
