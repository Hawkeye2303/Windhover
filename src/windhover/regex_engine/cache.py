"""The engine's computed pieces kept between runs (v0.71.5, the maintainer's report of 2026-12-10:
each builder tab was slow to open the first time, and again after the main window had
been hidden 10 minutes).

Measured offscreen at 1280x800 before this (2026-12-10): Waystones 767 ms, Tablets 752 ms,
Relics 244 ms, Items 294 ms to open; 85 to 95 % of it in the engine's `load()`, finding
the shortest snippet that only its line has (waystones 0.95 s, tablets 1.15 s) and adding
the other text a search meets (0.32 s per kind). The rows themselves took about 0.1 s.

What a kind's `_snippets` finds depends only on the data files and the engine's code, so
it is written once to `userdata/cache/regex_engine/<kind>.json` with a key: a hash of
every input (the engine's .py files, data/regex*.json, the regex data in use, and the item
copies and trade texts beside the tests that `lines.outside_templates` reads). A changed
file gives another key and the pieces are worked out again (and written again); an
unreadable or foreign file is ignored and replaced. Nothing else is written; no network.

`WINDHOVER_ENGINE_CACHE` (tests): a folder to use instead, or "off" for none.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Callable

from .. import regex_data
from ..config.paths import DATA_DIR, FROZEN, USERDATA_DIR

ENV = "WINDHOVER_ENGINE_CACHE"
FORMAT = 1


def folder() -> Path | None:
    """Where the pieces are kept (None: not kept)."""
    value = os.environ.get(ENV, "")
    if value.lower() == "off":
        return None
    return Path(value) if value else USERDATA_DIR / "cache" / "regex_engine"


def inputs() -> list[Path]:
    """Every file the engine's pieces are made from, in a fixed order."""
    engine = Path(__file__).resolve().parent
    files = sorted(engine.glob("*.py"))
    files += sorted(DATA_DIR.glob("regex*.json"))
    own = regex_data.folder()
    files += sorted(p for p in own.rglob("*") if p.is_file()) if own.is_dir() else []
    fixtures = DATA_DIR.parent / "tests" / "fixtures"
    items = fixtures / "items"
    files += sorted(items.rglob("*.txt")) if items.is_dir() else []
    trade = fixtures / "regex" / "trade_texts.json"
    files += [trade] if trade.is_file() else []
    return files


def key() -> str:
    """A hash of every input's path and bytes (once per run and set of regex data: they don't
    change while the app runs; the cache is per process)."""
    return _key(regex_data.folder(), regex_data.missing())


@lru_cache(maxsize=2)
def _key(_folder: Path, _missing: bool) -> str:
    digest = hashlib.sha256(f"format {FORMAT}".encode())
    if FROZEN:   # the installed exe has no engine .py files to hash: its version stands in
        from .. import APP_VERSION
        digest.update(f"app {APP_VERSION}".encode())
    root = DATA_DIR.parent
    for path in inputs():
        try:
            name = path.relative_to(root).as_posix()
        except ValueError:
            name = path.name
        digest.update(name.encode("utf-8") + b"\0")
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"(unreadable)")
        digest.update(b"\0")
    return digest.hexdigest()


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_LOCK = threading.Lock()


def _lock(kind: str) -> threading.Lock:
    with _LOCKS_LOCK:
        return _LOCKS.setdefault(kind, threading.Lock())


def pieces(kind: str, compute: Callable[[], dict]) -> dict:
    """The kind's pieces from the cache when its key matches, else computed and written.
    One kind at a time (1.0.0.40: the Regex page warms them on a worker thread; a tab
    opened meanwhile waits for that work instead of doing it twice)."""
    with _lock(kind):
        return _pieces(kind, compute)


def _pieces(kind: str, compute: Callable[[], dict]) -> dict:
    where = folder()
    if where is None:
        return compute()
    path = where / f"{kind}.json"
    want = key()
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(stored, dict) and stored.get("key") == want \
                and isinstance(stored.get("pieces"), dict):
            return stored["pieces"]
    except (OSError, ValueError):
        pass
    found = compute()
    try:
        where.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
        temp.write_text(json.dumps({"key": want, "kind": kind, "pieces": found},
                                   ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        pass   # not kept: worked out again next time
    return found
