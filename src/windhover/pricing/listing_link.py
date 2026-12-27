"""Open one exact trade listing on the official trade site (v0.46.0, the maintainer's prompt of
2026-12-09, feature 3; docs/price-checker.md 4d "Open on trade site").

Builds a trade search that finds only this listing and puts it into the address itself
(the site's `?q=` form, verified for PoE2 by the user on 2026-12-05 with the Trade ↗
button's queries): the browser, not this tool, then runs the search. Nothing here sends
anything, creates a search or reads anything; it never falls back to sending one.

What goes in, each only when the listing's own data makes it certain (finding the item
beats being strict):
- the seller's account name (the listing's `account.name`, kept in memory only:
  Listing.seller; the trade filter `account`, UNVERIFIED for PoE2: assumed as on the PoE1
  site, {"input": name});
- the base type; a unique's name too;
- the item level (exact) and the corrupted state (when the listing says);
- the exact values of the stats the user ticked (by their stat id), else two or three of
  the item's own lines: only lines the site itself tied to a stat id (the fetched mod's
  `hash`), with exactly one number, not worded as "reduced" or "less" (their sign on the
  site is not certain), and each stat once;
- status "any" (offline sellers too) and sale type "any" (unpriced too); never the price
  (the seller may change it).
The host and path are fixed (data/trade_api.json, an official host from http.ALLOWED_HOSTS);
the league and the query are percent-encoded whole, so nothing in a listing can change the
host or the path (checked again on the finished address).
"""
import json
import re
from collections.abc import Iterable, Mapping
from urllib.parse import quote, urlsplit

from ..items.parser import default_rules, parse_stat_line
from .http import ALLOWED_HOSTS
from .trade import Listing, StatFilter, TradeConfig, TradeQuery

STATUS_ANY = "any"
SALE_TYPE_ANY = "any"
FALLBACK_STATS = 3
"""Without ticked stats: at most this many of the item's own certain lines."""
MOD_LISTS = ("explicitMods", "implicitMods", "fracturedMods", "craftedMods",
             "desecratedMods", "enchantMods", "runeMods")
EXPLICIT_LIKE = frozenset({"explicit", "fractured", "crafted", "desecrated"})
"""Domains the price window searches as explicit (CLAUDE.md 4d): a ticked explicit stat
matches the listing's line in any of them, by the stat's number."""
UNCERTAIN_WORDS = re.compile(r"\b(reduced|less)\b", re.IGNORECASE)
MARKUP = re.compile(r"\[([^\]|]*)\|?([^\]]*)\]")
MAX_ACCOUNT = 64


def _clean(text: str) -> str:
    """'+33 to [Resistances|Cold Resistance]' -> '+33 to Cold Resistance'."""
    return MARKUP.sub(lambda m: m.group(2) or m.group(1), text)


def _no_number(mod: Mapping) -> bool:
    """The listing gives the mod's roll as empty (a corrupted Headhunter's "When stealing
    Hinder Aura, …": {"min": "", "max": ""}): the numbers in its text aren't the stat's."""
    rolls = [m for part in mod.get("mods") or () if isinstance(part, Mapping)
             for m in part.get("magnitudes") or () if isinstance(m, Mapping)]
    return bool(rolls) and all(m.get("min") == "" and m.get("max") == "" for m in rolls)


def certain_lines(item: Mapping) -> list[tuple[str, float]]:
    """(the site's stat id, the line's one value) for each line the listing itself tied to a
    stat id, in the order shown; a stat shown on two lines is left out."""
    out: list[tuple[str, float]] = []
    seen: dict[str, int] = {}
    for key in MOD_LISTS:
        for mod in item.get(key) or ():
            if not isinstance(mod, Mapping):
                continue
            stat = str(mod.get("hash") or "").removeprefix("stat.")
            group, dot, rest = stat.partition(".")
            if not dot or not rest.startswith("stat_") or not stat.isascii() or " " in stat:
                continue
            seen[stat] = seen.get(stat, 0) + 1
            if _no_number(mod):   # 1.0.16.45: "… for 20 seconds" is no value to search
                continue
            text = str(mod.get("description") or "")
            if "\n" in text:   # one stat over several lines (1.0.16.44), never a tablet's uses
                text = " ".join(part.strip() for part in text.split("\n") if part.strip())
                if default_rules().uses_remaining.search(text):
                    continue
            line = _clean(text)
            if UNCERTAIN_WORDS.search(line):
                continue
            values = parse_stat_line(line).values
            if len(values) == 1:
                out.append((stat, values[0]))
    return [(stat, value) for stat, value in out if seen[stat] == 1]


def _same_stat(ticked: str, listed: str) -> bool:
    """A ticked stat id and the listing's line id name the same stat."""
    t_group, _, t_rest = ticked.partition(".")
    l_group, _, l_rest = listed.partition(".")
    if t_rest != l_rest:
        return False
    return t_group == l_group or (t_group in EXPLICIT_LIKE and l_group in EXPLICIT_LIKE)


def listing_query(listing: Listing, ticked: Iterable[str] = ()) -> TradeQuery | None:
    """The search that finds only this listing; None without the seller's name."""
    seller = (listing.seller or "").strip()
    item = listing.item or {}
    if not seller or len(seller) > MAX_ACCOUNT:
        return None
    query = TradeQuery(status=STATUS_ANY)
    base = str(item.get("baseType") or "").strip()
    if not base and str(item.get("rarity") or "") in ("Normal", "Rare", "Unique"):
        base = str(item.get("typeLine") or "").strip()   # the base itself for these
    query.type = base or None   # a magic item's type line holds its affixes: left out
    name = str(item.get("name") or "").strip()
    if str(item.get("rarity") or "") == "Unique" and name and item.get("identified", True):
        query.name = name
    if isinstance(item.get("ilvl"), int) and not isinstance(item.get("ilvl"), bool):
        query.set_range("type_filters", "ilvl", min=item["ilvl"], max=item["ilvl"])
    if isinstance(item.get("corrupted"), bool):
        query.set_option("misc_filters", "corrupted", item["corrupted"])
    trade = query.filters.setdefault("trade_filters", {})
    trade["account"] = {"input": seller}
    trade["sale_type"] = {"option": SALE_TYPE_ANY}
    lines = certain_lines(item)
    ticked = [t for t in ticked if t]
    picked: list[tuple[str, float]] = []
    if ticked:
        for stat, value in lines:
            if any(_same_stat(t, stat) for t in ticked):
                picked.append((stat, value))
    if not picked:   # none ticked (or none of them certain on this listing)
        explicit = [line for line in lines if line[0].partition(".")[0] in EXPLICIT_LIKE]
        others = [line for line in lines if line not in explicit]
        picked = (explicit + others)[:FALLBACK_STATS]
    for stat, value in picked:
        query.add_stat(StatFilter(stat, min=value, max=value))
    return query


def official_base(config: TradeConfig) -> str:
    """The trade site's host (it must be an official one) and search path, without a league."""
    host = urlsplit(config.host)
    if host.scheme != "https" or host.hostname not in ALLOWED_HOSTS or host.path not in ("", "/"):
        raise ValueError(f"not the official trade site: {config.host!r}")
    return config.host.rstrip("/")


def listing_url(config: TradeConfig, league: str, listing: Listing,
                ticked: Iterable[str] = ()) -> str | None:
    """The address that opens this one listing on the trade site; None when the listing
    can't be found that way (no seller, no league)."""
    league = (league or "").strip()
    query = listing_query(listing, ticked)
    if query is None or not league:
        return None
    query.validate(config)
    path = config.browser_search_path.format(league=quote(league, safe=""))
    text = json.dumps(query.to_json(), separators=(",", ":"), ensure_ascii=False)
    url = f"{official_base(config)}{path}?q={quote(text, safe='')}"
    parts = urlsplit(url)   # nothing from the listing may change the host or the path
    expected = urlsplit(official_base(config) + path)
    if (parts.scheme, parts.netloc, parts.path, parts.fragment) != (
            expected.scheme, expected.netloc, expected.path, ""):
        raise ValueError("the listing's address left the trade site")
    return url
