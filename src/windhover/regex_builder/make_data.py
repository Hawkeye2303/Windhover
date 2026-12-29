"""From RePoE-fork's export to the regex data's files: what tools/build_regex_data.py and the app's
"Update regex data" (../regex_update.py, worker.py) share, so the same input gives both the same files.
No Qt, no network.

The input: the export's three files with SOURCE.json beside them (where they came from), the trade
site's texts (the downloaded trade lists when there are any, else the snapshot beside the tests)
and the item copies (the ones beside the tests, and a folder of the player's own).
"""
import json
import re
from pathlib import Path

from ..config.paths import BUNDLE_ROOT
from . import collisions as C
from . import generator as G

ITEM_COPIES = BUNDLE_ROOT / "tests" / "fixtures" / "items"
SNAPSHOT = BUNDLE_ROOT / "tests" / "fixtures" / "regex" / "trade_texts.json"
"""Both also lie beside the installed app's and the Flatpak's data/ (packaging/)."""
SOURCE_INFO = "SOURCE.json"


def trade_texts(trade_dir: Path | None) -> tuple[list[str], list[str], str]:
    """(stat texts, item names, where from), as tools/check_regex_collisions.py read them.
    trade_dir: the downloaded trade lists."""
    if trade_dir is not None:
        stats, items = trade_dir / "stats.json", trade_dir / "items.json"
        if stats.exists() and items.exists():
            return (C.stat_texts(json.loads(stats.read_text(encoding="utf-8"))),
                    C.item_names(json.loads(items.read_text(encoding="utf-8"))),
                    "userdata/trade_data")
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    return snap["stats"], snap["names"], "tests/fixtures/regex/trade_texts.json"


def item_copies(own: Path | None) -> list[Path]:
    files = sorted(ITEM_COPIES.rglob("*.txt"))
    if own is not None and own.exists():
        files += sorted(own.rglob("*.txt"))
    return files


def index_version(html: bytes) -> str:
    """The export's version from its index page's title ("… version 0.5.5.10 …")."""
    title = re.search(rb"<title>([^<]*)</title>", html)
    found = re.search(r"version ([\w.]+)", title.group(1).decode("utf-8", "replace")) \
        if title else None
    return found.group(1) if found else "unknown"


def write_source_info(raw_dir: Path, base_url: str, day: str, version: str,
                      files: dict[str, dict]) -> None:
    """files: name -> {"bytes", "last_modified"}."""
    info = {"from": base_url, "downloaded": day, "files": files, "repoe_version": version}
    (raw_dir / SOURCE_INFO).write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")


def build(raw_dir: Path, own_copies: Path | None, trade_dir: Path | None, *, workers: int = 1,
          log=lambda text: None, progress=lambda done, total: None) -> dict[str, str]:
    """File name -> text."""
    config = G.load_config()
    raw = G.Raw.load(raw_dir)
    stats, names, origin = trade_texts(trade_dir)
    files = item_copies(own_copies)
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
        "source": config["repoe"]["source"],
        "repoe_version": info.get("repoe_version", "unknown"),
        "repoe_last_modified": (info.get("files", {}).get("mods.min.json", {})
                                .get("last_modified", "unknown")),
        "inputs": raw.checksums,
        "corpus": {"trade_texts": origin, "item_copies": len(files)},
    }
    built = G.build(raw, config, base, log=log, workers=workers, progress=progress)
    return G.outputs(built, source)


def write(texts: dict[str, str], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
