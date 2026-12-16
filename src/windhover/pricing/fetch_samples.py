"""Saving trade fetch responses for checking the item data format (a switch in Settings,
off by default; decided by the maintainer 2026-12-05 to find where PoE2 marks fractured,
crafted, desecrated, enchant and rune lines and how sockets look).

Only what describes the item and its price is kept: each result's id, the listing's price,
listed time, method and buyout fee (instant buyout or in person), and the item data. Everything about the seller or written by the
seller is removed, wherever it appears: account and character names, whisper text and
tokens, stash tab names, price notes. Files go to samples/ (git-ignored, never committed),
one per fetch, the newest MAX_FILES kept.
"""
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

MAX_FILES = 100
LISTING_KEYS = ("indexed", "price", "method", "fee")
"""'fee' = the gold fee of an instant buyout (absent: an in-person listing)."""
PERSONAL_KEYS = frozenset({
    "account", "whisper", "whisper_token", "lastCharacterName", "stash", "note",
    "forum_note", "hideout_token", "seller", "online", "language", "realm_account",
})
"""Removed at any depth: seller identity, seller-written text and contact tokens."""


def scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if k not in PERSONAL_KEYS}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def clean_fetch(raw: Any) -> dict:
    """The fetch response with only item data, price and listed time per result."""
    results = []
    for entry in (raw or {}).get("result") or ():
        if not isinstance(entry, dict):
            results.append(None)   # the site answers null for listings gone meanwhile
            continue
        listing = entry.get("listing") or {}
        results.append({
            "id": entry.get("id"),
            "listing": scrub({k: listing[k] for k in LISTING_KEYS if k in listing}),
            "item": scrub(entry.get("item") or {}),
        })
    return {"result": results}


def save_fetch(directory: Path, raw: Any, league: str,
               clock: Callable[[], float] = time.time) -> Path | None:
    """Write one cleaned fetch to directory; None if it couldn't be written."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock()))
    data = {"saved": stamp, "league": league, **clean_fetch(raw)}
    try:
        directory.mkdir(parents=True, exist_ok=True)
        n = 0
        while (path := directory / f"{stamp}_{n}.json").exists():
            n += 1
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        for old in sorted(directory.glob("*.json"))[:-MAX_FILES]:
            old.unlink()
        return path
    except OSError:
        return None
