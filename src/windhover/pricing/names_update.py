"""Update the Currency Exchange item names: base item id -> English name.

GGG's Currency Exchange digest (pricing/prices.py) names items only by base item id
("Metadata/Items/Currency/CurrencyModValues"). The names come from community data sources
(CLAUDE.md section 1: established community data, never datamined by us):
- the community wiki (poe2wiki.net, its public Cargo API);
- RePoE-fork's PoE2 base item list (repoe-fork.github.io), which also cross-checks the wiki.

Used by Settings → "Update item names" and the price window's "Update now" (only on that
click, on a worker thread; decided by the maintainer 2026-12-06) and by
tools/update_currency_names.py. The app writes userdata/currency_names.json, used whenever
it is newer than data/currency_names.json (names_file_in_use); it never changes the files
in data/. The tool writes data/currency_names.json.

Steps, as the tool always did them:
1. the ids traded in recent exchange hours: one hour every STEP_HOURS over the last DAYS
   days from web.poecdn.com (an allowed host, one download every 2 s); only each hour's
   traded ids are kept (userdata/name_update/traded_ids.json), so a later update downloads
   only the hours it hasn't seen;
2. ids without a name: looked up on the wiki by id (batches, one request every 2 s);
3. names in the trade site's exchange list (userdata/trade_data/static.json) without an id:
   looked up on the wiki by name, accepted only when exactly one item under the exchange's
   metadata folders has that name;
4. RePoE names what is still missing and is cross-checked against the wiki (apply_repoe).
5. (v0.37.0) RePoE's picture paths: each base item's and unique's art path (`visual_identity`
   in base_items.json and uniques.json, one more request), for the Build page's pictures
   (pricing/item_pictures.py; only the paths are kept, nothing is downloaded here).
Existing names are kept, except an id that never traded whose name RePoE gives to an id
that does (the wiki still lists some old ids).

Network rules: every request carries the tool's User-Agent (the contact from Settings for GGG's
exchange hours only, the project's page for the wiki and RePoE),
goes through pricing/http.py with the extra hosts NAME_SOURCE_HOSTS (only this module
builds such a transport), is paced by a rate limiter and never retried.
"""
import html
import json
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from .exchange_ids import ExchangeIds
from .http import (ALLOWED_HOSTS, NAME_SOURCE_HOSTS, PICTURE_HOSTS, TIMEOUT_SECONDS,
                   HttpError, Transport, UrllibTransport, agent_for)
from .ratelimit import RateLimited, RateLimiter, parse_limit_text

EXCHANGE_FOLDERS = ("Metadata/Items/Currency/", "Metadata/Items/SoulCores/",
                    "Metadata/Items/Gems/", "Metadata/Items/Gem/", "Metadata/Items/MapFragments/",
                    "Metadata/Items/Expedition/", "Metadata/Items/Pinnacle/",
                    "Metadata/Items/Ultimatum/", "Metadata/Items/Breach/",
                    "Metadata/Items/Delirium/", "Metadata/Items/Ritual/",
                    "Metadata/Items/Brequel/")
"""Where exchange items' ids live (seen in the digests; Brequel = Breach Wombgifts, from the
wiki 2026-12-05); a by-name match must be under one."""
WIKI_API = "https://www.poe2wiki.net/w/api.php"
REPOE_URL = "https://repoe-fork.github.io/poe2/base_items.json"
"""RePoE-fork's PoE2 export (community data, every base item id -> name), decided by the maintainer
2026-12-06 as a second source; contacted only on the update button (and by the tool)."""
REPOE_UNIQUES_URL = "https://repoe-fork.github.io/poe2/uniques.json"
"""RePoE-fork's PoE2 uniques (name, class, art path; ~170 kB), for the picture paths only
(v0.37.0, decided by the maintainer 2026-12-08); fetched on the same button, after base_items."""
REPOE_ART = "https://repoe-fork.github.io/poe2/"
"""RePoE-fork serves each art file's picture as a PNG under the same path (checked
2026-12-08 with Widowhail: Art/2DItems/…/Widowhail.png, the same picture the trade site
shows)."""
ART_PATH = re.compile(r"Art/2DItems/[A-Za-z0-9_/ '-]+\.dds")
"""An art path as RePoE writes it; anything else is ignored."""
BATCH = 40
DAYS = 7
STEP_HOURS = 6
KEEP_DAYS = 14
"""Traded ids of hours older than this are forgotten (the hours list stays small)."""
PACE = "1:1:0"
"""One request every 2 s per host (with the limiter's margin), like the tool's pace."""
MAX_WAIT = 8.0
NAMES_TIMEOUT = 60.0
ITEM_DATA_BYTES = 12_000_000
"""RePoE's list is ~8 MB: a longer timeout than the price requests' 15 s."""


class UpdateCancelled(Exception):
    """The user cancelled (or the app is quitting): nothing is written."""


class UpdateError(Exception):
    """The update couldn't run at all (e.g. no contact set)."""


def names_transport() -> UrllibTransport:
    """The only transport that may contact the wiki and RePoE (tests/test_pricing_rules.py)."""
    return UrllibTransport(NAMES_TIMEOUT, ALLOWED_HOSTS | NAME_SOURCE_HOSTS)


def pictures_transport() -> UrllibTransport:
    """The only transport that may fetch RePoE's pictures (PICTURE_HOSTS): the icon loader's,
    used for the Build page's "Load pictures" click only (tests/test_pricing_rules.py)."""
    return UrllibTransport(TIMEOUT_SECONDS, PICTURE_HOSTS)


def item_data_transport() -> UrllibTransport:
    """The only transport of "Update item data" (ritual/item_data.py): RePoE's list of uniques
    and its pictures, nothing larger than ITEM_DATA_BYTES."""
    return UrllibTransport(NAMES_TIMEOUT, PICTURE_HOSTS, ITEM_DATA_BYTES)


def regex_data_transport() -> UrllibTransport:
    """The only transport of "Update regex data" (regex_update.py): RePoE-fork's export."""
    return UrllibTransport(NAMES_TIMEOUT, PICTURE_HOSTS, 1_000_000)   # its index page


def picture_url(art_path: object) -> str:
    """RePoE's picture for an art path ('Art/2DItems/…/X.dds' -> its .png), or ''."""
    if not isinstance(art_path, str) or not ART_PATH.fullmatch(art_path) or ".." in art_path:
        return ""
    from urllib.parse import quote
    return REPOE_ART + quote(art_path[:-4] + ".png")


def _art(entry: Mapping) -> str:
    ident = entry.get("visual_identity")
    path = ident.get("dds_file") if isinstance(ident, Mapping) else None
    return path if isinstance(path, str) and ART_PATH.fullmatch(path) else ""


def base_art(data: Mapping) -> dict[str, str]:
    """base_items.json -> base name -> art path (released bases first; one per name)."""
    out: dict[str, str] = {}
    for released in (True, False):
        for entry in data.values():
            if not isinstance(entry, Mapping) or not isinstance(entry.get("name"), str):
                continue
            if (entry.get("release_state") == "released") != released:
                continue
            path = _art(entry)
            if path:
                out.setdefault(html.unescape(entry["name"]), path)
    return out


def unique_art(data: Mapping) -> dict[str, str]:
    """uniques.json -> unique name -> art path (the normal art; an alternate art only when
    it is the only one)."""
    out: dict[str, str] = {}
    entries = [e for e in (data.values() if isinstance(data, Mapping) else ())
               if isinstance(e, Mapping) and isinstance(e.get("name"), str)]
    for alternate in (False, True):
        for entry in entries:
            if bool(entry.get("is_alternate_art")) != alternate:
                continue
            path = _art(entry)
            if path:
                out.setdefault(html.unescape(entry["name"]), path)
    return out


# ---- the names files ----

def load_names_file(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("names"), dict) else {}


def names_lacking(data: Mapping) -> bool:
    """A names file's content without names, or one begun while neither the wiki nor RePoE
    answered to the end: currency isn't recognised by name (1.0.20.8; the Flatpak and a source
    copy come without the shipped file)."""
    return not data.get("names") or bool(data.get("incomplete"))


def names_file_in_use(shipped: Path, updated: Path | None) -> Path:
    """The names file the app uses: the user's update (userdata) when its 'updated' stamp is
    at least as new as the shipped copy's (data/), else the shipped one."""
    if updated is None or not load_names_file(updated):
        return shipped
    mine = str(load_names_file(updated).get("updated", ""))
    theirs = str(load_names_file(shipped).get("updated", ""))
    return updated if mine >= theirs else shipped


# ---- pure helpers (tested without the network) ----

def cargo_rows(data: Mapping) -> list[dict]:
    """The wiki's Cargo answer -> [{'id', 'name'}]. Cargo returns wiki text: apostrophes come
    as &#039; etc."""
    if "error" in data:
        raise HttpError(f"wiki: {data['error']}")
    return [{"id": row["title"].get("id") or "", "name": html.unescape(row["title"]["name"])}
            for row in data.get("cargoquery", []) if row.get("title", {}).get("name")]


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def where_ids(ids: Iterable[str]) -> str:
    return "items.metadata_id IN (" + ",".join(_quote(i) for i in ids) + ")"


def where_names(names: Iterable[str]) -> str:
    # The wiki stores apostrophes escaped (Kalisa&#039;s): ask for both spellings.
    spellings = sorted({s for n in names for s in (n, n.replace("'", "&#039;"))})
    return "items.name IN (" + ",".join(_quote(n) for n in spellings) + ")"


def ids_by_name(rows: Iterable[dict]) -> dict[str, str]:
    """name -> id, only for names with exactly one item under EXCHANGE_FOLDERS."""
    found: dict[str, set[str]] = {}
    for r in rows:
        if r["id"].startswith(EXCHANGE_FOLDERS):
            found.setdefault(r["name"], set()).add(r["id"])
    return {name: next(iter(ids)) for name, ids in found.items() if len(ids) == 1}


def static_names(path: Path) -> list[str]:
    """Item names in the trade site's exchange list (group headers and waystones left out)."""
    if not path.is_file():
        return []
    groups = json.loads(path.read_text(encoding="utf-8"))["result"]
    return sorted({e["text"] for g in groups if g.get("id") != "Waystones"
                   for e in g.get("entries", []) if e.get("text") and e.get("id") != "sep"})


def repoe_names(data: Mapping, current_only: bool = True) -> dict[str, str]:
    """id -> name. current_only: released items, not an old class ('..._OLD', e.g.
    PinnacleKey1, the old Crisis Fragment, replaced by BurningMonolithKey1)."""
    out = {}
    for item_id, entry in data.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            continue
        if current_only and (entry.get("release_state") != "released"
                             or str(entry.get("item_class", "")).endswith("_OLD")):
            continue
        out[item_id] = html.unescape(entry["name"])
    return out


def rule_ids(rules: ExchangeIds) -> list:
    """Patterns of the ids the per-level rules build (uncut gems, flux): never named."""
    return [re.compile(re.escape(r.template).replace(re.escape("{1}"), r"\d+"))
            for r in rules.rules]


def apply_repoe(names: dict[str, str], traded: set[str], wanted: list[str],
                repoe_current: dict[str, str], repoe_all: dict[str, str],
                skip=lambda item_id: False) -> dict:
    """Fill names from RePoE (changes `names`) and cross-check it against the wiki's.

    - a traded id without a name gets RePoE's name, unless another traded id has the same
      name (uncut gem levels all share one: never named, the app needs one id per name);
      an id the file has for that name that never traded (an older id the wiki still
      lists) is replaced, since the app must find the id that trades;
    - an exchange-list name still without an id: RePoE's one current item of that name
      under the exchange folders (the traded one if there are several, else unique only);
    - every id both have a name for is compared; differences are reported, ours kept.
    Returns {'named': [...ids], 'replaced': [(old id, new id, name)], 'by_name': {name: id},
    'ambiguous': [...], 'differs': [(id, ours, RePoE's)]}."""
    report = {"named": [], "replaced": [], "by_name": {}, "ambiguous": [], "differs": []}
    traded_by_name: dict[str, set[str]] = {}
    for item_id in traded:
        if item_id in repoe_current:
            traded_by_name.setdefault(repoe_current[item_id], set()).add(item_id)
    for item_id in sorted(traded):
        if item_id in names or skip(item_id) or item_id not in repoe_current:
            continue
        name = repoe_current[item_id]
        others = [i for i, n in names.items() if n == name and i != item_id]
        if len(traded_by_name[name]) > 1 or any(i in traded for i in others):
            report["ambiguous"].append(item_id)
            continue
        for old in others:
            del names[old]
            report["replaced"].append((old, item_id, name))
        names[item_id] = name
        report["named"].append(item_id)
    known = set(names.values())
    for name in wanted:
        if name in known:
            continue
        found = sorted(i for i, n in repoe_current.items()
                       if n == name and i.startswith(EXCHANGE_FOLDERS) and not skip(i))
        traded_found = [i for i in found if i in traded]
        pick = traded_found if traded_found else found
        if len(pick) == 1:
            names[pick[0]] = name
            report["by_name"][name] = pick[0]
            report["named"].append(pick[0])
    for item_id, ours in sorted(names.items()):
        theirs = repoe_all.get(item_id)
        if theirs is not None and theirs.casefold() != ours.casefold():
            report["differs"].append((item_id, ours, theirs))
    return report


def recent_hours(now: float, days: int = DAYS, step_hours: int = STEP_HOURS) -> list[int]:
    """One hour every step_hours over the last `days` days, newest first (the last complete
    hour first)."""
    last = math.floor(now / 3600) * 3600 - 3600
    return [last - i * step_hours * 3600 for i in range(days * 24 // step_hours)]


# ---- the update ----

@dataclass
class UpdateResult:
    data: dict
    """The new names file's content (the caller writes it)."""
    before: dict[str, str]
    hours_downloaded: int = 0
    hours_known: int = 0
    problems: list[str] = field(default_factory=list)
    replaced: list[tuple[str, str, str]] = field(default_factory=list)
    pictures: dict[str, dict[str, str]] = field(default_factory=dict)
    """RePoE's art paths: {'base': {name: path}, 'unique': {name: path}} (empty when RePoE
    didn't answer; the caller then keeps the saved ones)."""

    @property
    def new_names(self) -> list[str]:
        """Names of ids that had none before (or a different one), sorted."""
        return sorted({n for i, n in self.data["names"].items() if self.before.get(i) != n})

    def brief(self) -> str:
        """For a player: what is new, and what went wrong."""
        return "\n".join([self.summary().split("\n")[0], *self.problems])

    def summary(self) -> str:
        """A few lines for the user (Settings, the price window)."""
        names, new = self.data["names"], self.new_names
        lines = [f"{len(new)} new name{'s' if len(new) != 1 else ''}"
                 + (f" ({_some(new)})" if new else "")
                 + f", {len(names)} in all."]
        if self.replaced:
            lines.append(f"{len(self.replaced)} old id(s) replaced by the traded one: "
                         + _some(n for _, _, n in self.replaced) + ".")
        unnamed, still = self.data["unnamed"], self.data["static_without_id"]
        lines.append(f"{len(unnamed)} traded id(s) without a name (uncut gem levels are priced "
                     "by level, not by name).")
        if still:
            lines.append(f"{len(still)} exchange item(s) still without an id: {_some(still)}. "
                         "New items may take a few days to appear on the wiki and RePoE.")
        differs = self.data.get("wiki_repoe_differs") or []
        if differs:
            lines.append(f"{len(differs)} name(s) differ between the wiki and RePoE (the "
                         "wiki's kept).")
        lines.append(f"Exchange hours: {self.hours_downloaded} downloaded, "
                     f"{self.hours_known} already known.")
        if self.pictures:
            lines.append(f"Picture paths: {len(self.pictures.get('unique', {}))} uniques, "
                         f"{len(self.pictures.get('base', {}))} base types (the Build page's "
                         "Load pictures downloads them, only on that click).")
        lines.extend(self.problems)
        return "\n".join(lines)


def _some(items: Iterable[str], n: int = 5) -> str:
    items = list(items)
    return ", ".join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "")


Report = Callable[[float, str], None]


class NameUpdate:
    """One run of the update. Blocking: run it on a worker thread started by a click."""

    def __init__(self, transport: Transport, user_agent: Callable[[], str], *,
                 cx_url: str, current: dict, static_path: Path, rules: ExchangeIds,
                 hours_path: Path | None = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep,
                 monotonic: Callable[[], float] = time.monotonic):
        """current: the names file in use now (its names are kept and extended);
        hours_path: where each hour's traded ids are kept (None: not kept)."""
        self.transport = transport
        self.user_agent = user_agent
        self.cx_url = cx_url.rstrip("/")
        self.current = current
        self.static_path = static_path
        self.rules = rules
        self.hours_path = hours_path
        self.clock = clock
        self.sleep = sleep
        pace = parse_limit_text(PACE)
        self.limiter = RateLimiter({"cx": pace, "wiki": pace, "repoe": pace}, clock=monotonic)

    # network

    def _get(self, kind: str, url: str) -> object:
        try:
            self.limiter.acquire(kind, MAX_WAIT, sleep=self.sleep)
        except RateLimited as exc:
            raise HttpError(f"{kind}: {exc}") from exc
        resp = self.transport.send("GET", url, {"User-Agent": agent_for(url, self.user_agent),
                                                "Accept": "application/json"}, None)
        self.limiter.update(kind, resp.status, resp.headers)
        if resp.status != 200:
            raise HttpError(f"HTTP {resp.status}")
        try:
            return resp.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise HttpError("the answer is not JSON") from exc

    def _cargo(self, where: str, limit: int) -> list[dict]:
        params = {"action": "cargoquery", "format": "json", "tables": "items",
                  "fields": "items.name=name,items.metadata_id=id", "where": where,
                  "limit": str(limit)}
        data = self._get("wiki", f"{WIKI_API}?{urlencode(params)}")
        if not isinstance(data, Mapping):
            raise HttpError("wiki: unexpected answer")
        return cargo_rows(data)

    def wiki_names(self, ids: list[str]) -> dict[str, str]:
        rows = self._cargo(where_ids(ids), len(ids) * 2)
        return {r["id"]: r["name"] for r in rows if r["id"]}

    def wiki_ids_by_name(self, names: list[str]) -> dict[str, str]:
        return ids_by_name(self._cargo(where_names(names), len(names) * 8))

    def fetch_repoe(self) -> Mapping:
        data = self._get("repoe", REPOE_URL)
        if not isinstance(data, Mapping):
            raise HttpError("RePoE: unexpected format")
        return data

    def fetch_repoe_uniques(self) -> Mapping:
        data = self._get("repoe", REPOE_UNIQUES_URL)
        if not isinstance(data, Mapping):
            raise HttpError("RePoE: unexpected format")
        return data

    # traded ids of recent hours

    def _load_hours(self) -> dict[int, list[str]]:
        if self.hours_path is None:
            return {}
        try:
            saved = json.loads(self.hours_path.read_text(encoding="utf-8"))
            return {int(h): list(ids) for h, ids in saved.get("hours", {}).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def _save_hours(self, hours: dict[int, list[str]]) -> None:
        if self.hours_path is None:
            return
        self.hours_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.hours_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"_comment": "Ids traded on the Currency Exchange per hour "
                                   "(all leagues), for Update item names. No prices.",
                                   "hours": {str(h): ids for h, ids in sorted(hours.items())}}),
                       encoding="utf-8")
        tmp.replace(self.hours_path)

    def traded_ids(self, report: Report, cancelled: Callable[[], bool],
                   result: UpdateResult) -> set[str]:
        """Ids traded in the recent hours; downloads the hours not seen yet."""
        now = self.clock()
        hours = {h: ids for h, ids in self._load_hours().items()
                 if h >= now - KEEP_DAYS * 86400}
        wanted = recent_hours(now)
        todo = [h for h in wanted if h not in hours]
        result.hours_known = len(wanted) - len(todo)
        for n, hour in enumerate(todo):
            if cancelled():
                raise UpdateCancelled()
            report(0.6 * n / len(todo), f"Exchange hours: {n + 1} of {len(todo)}…")
            try:
                raw = self._get("cx", f"{self.cx_url}/{hour}")
                ids = sorted({i for m in raw.get("markets", []) for i in m.get("market_pair", [])})
            except (HttpError, AttributeError, TypeError) as exc:
                result.problems.append(f"Exchange hours stopped early ({exc}); the next update "
                                       "continues where this one stopped.")
                break
            hours[hour] = ids
            result.hours_downloaded += 1
            self._save_hours(hours)   # kept even if the update is cancelled later
        return {i for ids in hours.values() for i in ids}

    # the whole update

    def run(self, report: Report = lambda f, t: None,
            cancelled: Callable[[], bool] = lambda: False, *,
            traded: set[str] | None = None, use_repoe: bool = True) -> UpdateResult:
        """traded: ids from saved digests (the tool); None = the recent hours (the app)."""
        before = {i: html.unescape(n) for i, n in self.current.get("names", {}).items()}
        names = dict(before)
        result = UpdateResult({}, before)
        if traded is None:
            traded = self.traded_ids(report, cancelled, result)
        ids = sorted(traded)
        todo = [i for i in ids if i not in names]
        steps = math.ceil(len(todo) / BATCH)
        wiki_failed = repoe_failed = False
        for n, start in enumerate(range(0, len(todo), BATCH)):
            if cancelled():
                raise UpdateCancelled()
            report(0.6 + 0.15 * n / max(1, steps), "Wiki: looking up new ids…")
            try:
                names.update(self.wiki_names(todo[start:start + BATCH]))
            except HttpError as exc:
                result.problems.append(f"The wiki didn't answer ({exc}); RePoE was still used.")
                wiki_failed = True
                break
        # Exchange items that never traded in the hours seen: by name, from the trade list.
        known = set(names.values())
        wanted = [n for n in static_names(self.static_path)
                  if n not in known and not self.rules.match(n)]
        by_name: dict[str, str] = {}
        steps = math.ceil(len(wanted) / BATCH)
        for n, start in enumerate(range(0, len(wanted), BATCH)):
            if wiki_failed:
                break
            if cancelled():
                raise UpdateCancelled()
            report(0.75 + 0.1 * n / max(1, steps), "Wiki: looking up exchange items by name…")
            try:
                by_name.update(self.wiki_ids_by_name(wanted[start:start + BATCH]))
            except HttpError as exc:
                result.problems.append(f"The wiki didn't answer ({exc}); RePoE was still used.")
                wiki_failed = True
                break
        for name, item_id in by_name.items():
            names.setdefault(item_id, name)
        # Traded = in the hours seen; the earlier unnamed ids still count.
        traded = set(ids) | set(self.current.get("unnamed", []))
        from_repoe = set(self.current.get("sources", {}).get("repoe", []))
        differs: list = []
        if use_repoe:
            if cancelled():
                raise UpdateCancelled()
            report(0.85, "RePoE: downloading the item list (about 8 MB)…")
            try:
                data = self.fetch_repoe()
            except HttpError as exc:
                result.problems.append(f"RePoE didn't answer ({exc}): only the wiki was used.")
                repoe_failed = True
            else:
                current, everything = repoe_names(data), repoe_names(data, current_only=False)
                bases = base_art(data)
                del data   # ~8 MB parsed: only the names and picture paths are kept
                patterns = rule_ids(self.rules)
                rep = apply_repoe(names, traded, wanted, current, everything,
                                  skip=lambda i: any(p.fullmatch(i) for p in patterns))
                from_repoe = (from_repoe | set(rep["named"])) - {o for o, _, _ in rep["replaced"]}
                by_name.update(rep["by_name"])
                differs = rep["differs"]
                result.replaced = rep["replaced"]
                if cancelled():
                    raise UpdateCancelled()
                report(0.95, "RePoE: the uniques' picture paths…")
                try:
                    uniques = unique_art(self.fetch_repoe_uniques())
                except HttpError as exc:
                    result.problems.append(f"RePoE's uniques didn't load ({exc}): the "
                                           "uniques' picture paths weren't updated.")
                    result.pictures = {"base": bases}
                else:
                    result.pictures = {"base": bases, "unique": uniques}
        if cancelled():
            raise UpdateCancelled()
        report(1.0, "Writing…")
        result.data = names_file(names, traded, sorted(set(wanted) - set(by_name)),
                                 from_repoe, differs,
                                 datetime.fromtimestamp(self.clock()).strftime("%Y-%m-%dT%H:%M"))
        # either of the two names nearly everything alone; only a start without both is a gap
        if wiki_failed and repoe_failed and names_lacking(self.current):
            result.data["incomplete"] = True
        return result


def names_file(names: dict[str, str], traded: set[str], still: list[str], from_repoe: set[str],
               differs: list, updated: str) -> dict:
    return {
        "_comment": [
            "Currency Exchange base item id -> English name, for pricing/prices.py.",
            "Names from poe2wiki.net's Cargo API and RePoE-fork's PoE2 export (community",
            "data; 'sources.repoe' lists the ids named from RePoE), written by",
            "tools/update_currency_names.py (data/) or Settings -> Update item names",
            "(userdata/). Ids still missing a name are listed in 'unnamed' and are not",
            "priced by name."],
        "updated": updated,
        "names": dict(sorted(names.items())),
        "unnamed": sorted(i for i in traded if i not in names),
        "static_without_id": still,
        "sources": {"repoe": sorted(i for i in from_repoe if i in names)},
        "wiki_repoe_differs": [{"id": i, "wiki": o, "repoe": t} for i, o, t in differs],
    }


def write_names_file(path: Path, data: dict) -> None:
    """Write via a temp file, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
