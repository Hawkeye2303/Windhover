"""The browser extension's messages: one strict, size-limited format (v0.74.0).

The extension builds its messages with extension/clean.js; the native host (host.py) and the
app (single_instance.py) check them again here and drop every message that doesn't fit:
an unknown type or key, a wrong type, an id that isn't one, a string, list, nesting or
message over the limits. Nothing is cut to fit and nothing of a dropped message is kept.

What a message may carry (FORMAT, the same as clean.js's; a test compares the two):
- {"v": 1, "type": "hello"}: the extension asks whether the app runs.
- {"v": 1, "type": "version", "extension": "1.0.1.14"} (1.0.1.14): the extension's own
  version (its manifest's), sent once per connection and only after the helper's status
  answer to a hello asked for it ("ask_version": true), so an older app, whose helper never
  asks, never gets a message it doesn't know. The app compares it with the version of the
  extension folder it ships ("Press Reload …", browser/ext_version.py).
- {"v": 1, "type": "search", "league", "search_id", "total", "marker"}: a search the page
  ran: its id and how many it found, sent only from a page the app opened with a marker
  (`feature/trade-site-compare`, 2026-12-18: `#windhover-ask=<marker>` in the address's
  fragment; the app accepts it only for a marker it issued and that is still live). Until
  then it also carried the page's `?q=` and the query the page sent; the marker replaces
  both.
- {"v": 1, "type": "dropped", "what": "search" | "fetch", "seen", "passed", "reasons":
  {code: count}} (v0.74.2): what the extension left out of one answer of the page and why,
  counts and codes of FORMAT["drop_reasons"] only; the host writes it to its log and
  forwards nothing.
- {"v": 1, "type": "listings", "league", "search_id", "marker", "listings": [...]}: up to 20
  fetched listings of the marked page's one search, each {"id", "listing": {"indexed"?, "price"?: {"type"?, "currency"?, "amount"?},
  "fee"?, "account": {"name"?, "online": null | {"status"?}}}, "item": {the item's own
  data}}. The seller's account name stays in the app's memory only (pricing/trade.py
  Listing.seller), as for the app's own searches.
- {"v": 1, "type": "compare" | "copy", "league", "listing": {one listing, as above}}
  (`feature/trade-site-compare`): the user clicked the extension's Compare or Copy for PoB
  button on that listing's row: the app compares it with the build, or writes its item text
  to the clipboard. One listing per click, on any trade search page, without a marker.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

VERSION_RE = re.compile(r"\d{1,5}(\.\d{1,5}){0,3}")
"""An extension's version as Chrome writes it: one to four numbers (1.0.1.14)."""

FORMAT: dict[str, Any] = {
    "host": "windhover.trade_bridge",
    "version": 1,
    "origin": "https://www.pathofexile.com",
    "page_prefix": "/trade2/search/poe2/",
    "item_keys": [
        "name", "typeLine", "baseType", "rarity", "frameType", "ilvl", "icon", "w", "h",
        "identified", "corrupted", "doubleCorrupted", "mirrored", "fractured", "desecrated",
        "duplicated", "sanctified", "properties", "requirements", "implicitMods",
        "explicitMods", "runeMods", "enchantMods", "utilityMods", "sockets",
        "socketedItems", "stackSize", "maxStackSize", "extended", "flavourText",
        "descrText", "grantedSkills", "pseudoMods",
    ],
    "socketed_keys": ["socket", "name", "typeLine", "baseType", "icon", "frameType"],
    "granted_keys": ["name", "values"],
    "drop_reasons": {
        "off": "switched off",
        "live": "live search",
        "not_trade2": "not a PoE2 trade search page",
        "not_json": "the answer isn't JSON",
        "odd_address": "odd address",
        "other_site": "other site",
        "no_league": "no league in the address",
        "no_search_id": "no search id",
        "no_result": "no result list in the answer",
        "gone": "listing gone from the site",
        "no_id": "no listing id",
        "no_item": "no item data",
        "too_deep": "too deep",
        "text_too_long": "a text too long",
        "list_too_long": "a list too long",
        "too_many_keys": "too many fields",
        "key_too_long": "a field name too long",
        "odd_value": "an odd value",
        "over_count": "more than 20 in one answer",
        "over_size": "message over 1 MB",
        "not_asked": "not asked for by the app",
    },
    "max_reported": 1000,
    "max_listings": 20,
    "max_listing_id": 128,
    "max_search_id": 4096,
    "max_league": 64,
    "max_string": 2000,
    "max_list": 200,
    "max_keys": 64,
    "max_key": 64,
    "max_depth": 8,
    "max_message": 1048576,
    "marker_key": "windhover-ask",
    "marker_length": [16, 64],
    "click_types": ["compare", "copy"],
}

HOST_NAME = FORMAT["host"]
"""The native messaging host's name, as the extension asks for it."""
EXTENSION_ID = "effgooeklckonhfgdcfkcnaobadhgdld"
"""The extension's id, fixed by the public key in extension/manifest.json (a test checks
it); the private key was never kept."""
ALLOWED_ORIGIN = f"chrome-extension://{EXTENSION_ID}/"
"""The only caller the host accepts (Chrome passes it as the host's first argument)."""
FIREFOX_ID = "trade-bridge@windhover"
"""The add-on's id in Firefox and Zen (browser/firefox.py), which they pass as the second argument."""
MAX_MESSAGE = FORMAT["max_message"]
ITEM_KEYS = frozenset(FORMAT["item_keys"])
SOCKETED_KEYS = frozenset(FORMAT["socketed_keys"])
GRANTED_KEYS = frozenset(FORMAT["granted_keys"])
DROP_REASONS: dict[str, str] = FORMAT["drop_reasons"]

ITEM_TYPES: dict[str, str] = {
    **dict.fromkeys(("name", "typeLine", "baseType", "rarity", "icon", "descrText"), "text"),
    **dict.fromkeys(("frameType", "ilvl", "w", "h", "stackSize", "maxStackSize"), "whole"),
    **dict.fromkeys(("identified", "corrupted", "doubleCorrupted", "mirrored", "fractured",
                     "desecrated", "duplicated", "sanctified"), "flag"),
    **dict.fromkeys(("properties", "requirements", "sockets", "socketedItems",
                     "grantedSkills"), "objects"),
    **dict.fromkeys(("implicitMods", "explicitMods", "runeMods", "enchantMods", "utilityMods",
                     "flavourText", "pseudoMods"), "list"),
    "extended": "object",
}
"""The type the app reads each kept item field as (review C-1, v0.76.7). Taken from the
real listings in samples/trade_fetch and the tests' fixtures (2026-12-11): every one fits;
lists of mods hold text or objects (both seen), so either is accepted. Checked in the app
only (Inbox.on_listings), one listing at a time: the host and the extension keep the
format above unchanged, so a listing that fails here is skipped alone, never its message."""

_KINDS = {
    "text": lambda v: isinstance(v, str),
    "whole": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "flag": lambda v: isinstance(v, bool),
    "objects": lambda v: isinstance(v, list) and all(isinstance(e, dict) for e in v),
    "list": lambda v: isinstance(v, list) and all(isinstance(e, (str, dict)) for e in v),
    "object": lambda v: isinstance(v, dict),
}


def item_problem(item: Any) -> str | None:
    """Why the app can't use a listing's item (a kept field of another type than the app
    reads it as), or None. Fixed words and a field name of ITEM_KEYS only."""
    if not isinstance(item, dict):
        return "no item data"
    for key, value in item.items():
        kind = ITEM_TYPES.get(key)
        if kind is not None and not _KINDS[kind](value):
            return f"an odd field ({key})"
    return None
HOST_REASONS = {
    "too_big": "over the size limit",
    "not_json": "not JSON",
    "version": "not version 1",
    "unknown_type": "an unknown type",
    "listing": "a listing that doesn't fit",
    "fields": "fields that don't fit",
}
"""Why the host dropped a message (why()): fixed codes, told to the extension and logged."""

_LISTING_ID = re.compile(r"[A-Za-z0-9]+")
_SEARCH_ID = re.compile(r"[A-Za-z0-9+/_=-]+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_MARKER = re.compile(r"[A-Za-z0-9_-]+")
CLICK_TYPES = tuple(FORMAT["click_types"])
TYPES = ("hello", "version", "search", "listings", "dropped") + CLICK_TYPES


def _plain(value: Any, depth: int) -> bool:
    """A JSON value within the limits (clean.js cleanValue)."""
    if depth > FORMAT["max_depth"]:
        return False
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    if isinstance(value, str):
        return len(value) <= FORMAT["max_string"]
    if isinstance(value, list):
        return len(value) <= FORMAT["max_list"] and all(_plain(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return (len(value) <= FORMAT["max_keys"]
                and all(isinstance(k, str) and len(k) <= FORMAT["max_key"]
                        and _plain(v, depth + 1) for k, v in value.items()))
    return False


def _text(value: Any, longest: int) -> bool:
    return isinstance(value, str) and 0 < len(value) <= longest


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def valid_league(value: Any) -> bool:
    return _text(value, FORMAT["max_league"]) and not _CONTROL.search(value)


def valid_marker(value: Any) -> bool:
    """A marker as the app issues them (secrets.token_urlsafe): letters, digits, - and _."""
    low, high = FORMAT["marker_length"]
    return isinstance(value, str) and low <= len(value) <= high \
        and bool(_MARKER.fullmatch(value))


def valid_search_id(value: Any) -> bool:
    return _text(value, FORMAT["max_search_id"]) and bool(_SEARCH_ID.fullmatch(value))


def _keys(value: Any, allowed: set[str], required: set[str] = frozenset()) -> bool:
    return isinstance(value, dict) and set(value) <= allowed and required <= set(value)


def _listing_entry(entry: Any) -> bool:
    if not _keys(entry, {"id", "listing", "item"}, {"id", "listing", "item"}):
        return False
    if not (_text(entry["id"], FORMAT["max_listing_id"])
            and _LISTING_ID.fullmatch(entry["id"])):
        return False
    listing = entry["listing"]
    if not _keys(listing, {"indexed", "price", "fee", "account"}, {"account"}):
        return False
    if "indexed" in listing and not _text(listing["indexed"], 40):
        return False
    if "fee" in listing and not _number(listing["fee"]):
        return False
    price = listing.get("price")
    if price is not None:
        if not _keys(price, {"type", "currency", "amount"}):
            return False
        if "type" in price and not _text(price["type"], 20):
            return False
        if "currency" in price and not _text(price["currency"], 40):
            return False
        if "amount" in price and not _number(price["amount"]):
            return False
    elif "price" in listing:
        return False
    account = listing["account"]
    if not _keys(account, {"name", "online"}, {"online"}):
        return False
    if "name" in account and not _text(account["name"], 64):
        return False
    online = account["online"]
    if online is not None:
        if not _keys(online, {"status"}):
            return False
        if "status" in online and not _text(online["status"], 20):
            return False
    item = entry["item"]
    if not (_keys(item, set(ITEM_KEYS)) and all(_plain(v, 1) for v in item.values())):
        return False
    # grantedSkills since 1.0.12.4: an older extension doesn't send it, which is fine
    for key, allowed in (("socketedItems", SOCKETED_KEYS), ("grantedSkills", GRANTED_KEYS)):
        entries = item.get(key)
        if entries is not None and not (isinstance(entries, list)
                                        and all(_keys(e, set(allowed)) for e in entries)):
            return False
    return True


def clean(message: Any) -> dict | None:
    """The message when it fits the format exactly, else None (dropped whole)."""
    if not isinstance(message, dict) or message.get("v") != FORMAT["version"] \
            or isinstance(message.get("v"), bool):
        return None
    kind = message.get("type")
    if kind == "hello":
        return message if set(message) == {"v", "type"} else None
    if kind == "version":
        version = message.get("extension")
        return (message if set(message) == {"v", "type", "extension"}
                and isinstance(version, str) and VERSION_RE.fullmatch(version) else None)
    if kind == "search":
        keys = {"v", "type", "league", "search_id", "total", "marker"}
        if not _keys(message, keys, keys):
            return None
        total = message["total"]
        if not (isinstance(total, int) and not isinstance(total, bool) and total >= 0):
            return None
        if not (valid_league(message["league"]) and valid_search_id(message["search_id"])
                and valid_marker(message["marker"])):
            return None
        return message
    if kind in CLICK_TYPES:
        keys = {"v", "type", "league", "listing"}
        if not _keys(message, keys, keys):
            return None
        if not (valid_league(message["league"]) and _listing_entry(message["listing"])):
            return None
        return message
    if kind == "listings":
        keys = {"v", "type", "league", "search_id", "marker", "listings"}
        if not _keys(message, keys, keys):
            return None
        if not (valid_league(message["league"]) and valid_search_id(message["search_id"])
                and valid_marker(message["marker"])):
            return None
        listings = message["listings"]
        if not (isinstance(listings, list) and 0 < len(listings) <= FORMAT["max_listings"]):
            return None
        if not all(_listing_entry(e) for e in listings):
            return None
        return message
    if kind == "dropped":
        if not _keys(message, {"v", "type", "what", "seen", "passed", "reasons"},
                     {"v", "type", "what", "seen", "passed", "reasons"}):
            return None
        if message["what"] not in ("search", "fetch"):
            return None
        if not (_count(message["seen"]) and _count(message["passed"])):
            return None
        reasons = message["reasons"]
        if not (isinstance(reasons, dict) and reasons and set(reasons) <= set(DROP_REASONS)
                and all(_count(n) and n > 0 for n in reasons.values())):
            return None
        return message
    return None


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) \
        and 0 <= value <= FORMAT["max_reported"]


def why(data: Any) -> str:
    """Why parse() refused these bytes: a key of HOST_REASONS (only for a dropped message)."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_MESSAGE:
        return "too_big"
    try:
        message = json.loads(bytes(data).decode("utf-8"), parse_constant=_no_constants)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return "not_json"
    if not isinstance(message, dict) or message.get("v") != FORMAT["version"] \
            or isinstance(message.get("v"), bool):
        return "version"
    if message.get("type") not in TYPES:
        return "unknown_type"
    listings = message.get("listings")
    if message["type"] == "listings" and isinstance(listings, list) \
            and not all(_listing_entry(e) for e in listings):
        return "listing"
    if message["type"] in CLICK_TYPES and "listing" in message \
            and not _listing_entry(message["listing"]):
        return "listing"
    return "fields"


def dropped_text(message: dict) -> str:
    """The log's words for a "dropped" note: fixed texts and numbers only."""
    reasons = ", ".join(f"{DROP_REASONS[code]} ({n})"
                        for code, n in sorted(message["reasons"].items()))
    if message["what"] == "fetch" and message["seen"]:
        return (f"{message['seen']} listings seen, {message['passed']} passed on; "
                f"left out: {reasons}")
    return f"a {message['what']} answer not passed on: {reasons}"

def _no_constants(name: str):
    raise ValueError(f"not JSON: {name}")


def parse(data: bytes) -> dict | None:
    """Bytes of one message (UTF-8 JSON) -> the message, or None when it is too big, not
    JSON (NaN and Infinity aren't) or doesn't fit the format."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_MESSAGE:
        return None
    try:
        message = json.loads(bytes(data).decode("utf-8"), parse_constant=_no_constants)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    return clean(message)


def encode(message: dict) -> bytes:
    """One message as compact UTF-8 JSON (ASCII only, so its length is its byte count)."""
    return json.dumps(message, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")
