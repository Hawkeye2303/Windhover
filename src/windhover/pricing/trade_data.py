"""Download the trade site's public /data/ lists and say what changed.

Used by Settings → "Update trade data" (only on that click, on a worker thread; decided by
the user 2026-12-06) and by tools/trade_data.py. Exactly one GET per list (filters, stats,
items, static, leagues) through the app's TradeClient: honest User-Agent with the contact,
host check, no cookies, and the trade rate limiter (short waits are waited out and shown;
a longer one stops the run). Never retried: at the first error the rest isn't requested,
and what already arrived stays saved.

The lists are what the price checker builds queries from (stat ids, base types,
categories, searchable properties, the exchange catalogue) and, for leagues, which league
names the site uses. They come from GGG's own trade API, not from game files. Saved as
<dir>/<kind>.json (userdata/trade_data, git-ignored) plus meta.json with when each was
downloaded.
"""
import json
import shutil
import tempfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .http import HttpError
from .ratelimit import RateLimited
from .trade import TradeClient, TradeError, parse_leagues

KINDS = ("filters", "stats", "items", "static", "leagues")
LABELS = {"filters": "Filters", "stats": "Stats", "items": "Item types", "static": "Exchange items",
          "leagues": "Leagues"}


class DataCancelled(Exception):
    """Cancelled before the next list was requested: the lists saved so far stay."""


def entries(kind: str, data: Mapping) -> dict[str, str]:
    """key -> readable text for one list, to compare an old and a new download."""
    out: dict[str, str] = {}
    groups = data.get("result") or []
    if kind == "leagues":
        return {name: name for name in parse_leagues(data)}
    for g in groups:
        if not isinstance(g, Mapping):
            continue
        if kind == "filters":
            for f in g.get("filters") or ():
                if f.get("id"):
                    out[f"{g.get('id')}.{f['id']}"] = str(f.get("text") or f["id"])
            continue
        for e in g.get("entries") or ():
            if not isinstance(e, Mapping):
                continue
            if kind == "stats" and e.get("id"):
                out[e["id"]] = str(e.get("text") or e["id"])
            elif kind == "items" and (e.get("type") or e.get("name")):
                text = " ".join(t for t in (e.get("name"), e.get("type")) if t)
                out[f"{e.get('name') or ''}|{e.get('type') or ''}"] = text
            elif kind == "static" and e.get("id") and e.get("id") != "sep":
                out[f"{g.get('id')}.{e['id']}"] = str(e.get("text") or e["id"])
    return out


@dataclass
class ListChange:
    kind: str
    total: int
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    first: bool = False
    """No earlier download to compare with."""

    def line(self) -> str:
        label = LABELS[self.kind]
        if self.first:
            return f"{label}: {self.total} (first download)."
        if not self.added and not self.removed:
            return f"{label}: no change ({self.total})."
        parts = []
        if self.added:
            parts.append(f"{len(self.added)} new ({_some(self.added)})")
        if self.removed:
            parts.append(f"{len(self.removed)} removed ({_some(self.removed)})")
        return f"{label}: {', '.join(parts)}; {self.total} in all."


def _some(items: Iterable[str], n: int = 3) -> str:
    items = sorted(items)
    return ", ".join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "")


def _count(kind: str, data) -> int:
    """How many entries of a list the app can use, read with the loaders the price checks
    use; 0 when it is empty or they can't read it (another shape)."""
    from .exchange_ids import ExchangeCatalogue
    from .site_lists import SiteLists
    from .stat_match import TradeStats
    try:
        if kind == "stats":
            TradeStats.from_data(data)
        elif kind == "static":
            ExchangeCatalogue.from_data(data)
        elif kind in ("items", "filters"):
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / f"{kind}.json").write_text(json.dumps(data), encoding="utf-8")
                SiteLists.from_folder(Path(folder))
        return len(entries(kind, data))
    except (AttributeError, TypeError, ValueError, KeyError):
        return 0


def _refused(kind: str, had: int, count: int) -> str:
    """Why a list that arrived isn't used ("" = it is): nothing usable in it, or under half
    of the one before (leagues do end, so not for them)."""
    if count and (kind == "leagues" or count * 2 >= had):
        return ""
    what = f"only {count} of {had} arrived" if count else "what arrived can't be used"
    return (f"{LABELS[kind]}: {what}. "
            + ("The list from before is kept" if had else "It wasn't saved")
            + "; try the update again later.")


def compare(kind: str, old: Mapping | None, new: Mapping) -> ListChange:
    new_entries = entries(kind, new)
    if old is None:
        return ListChange(kind, len(new_entries), first=True)
    old_entries = entries(kind, old)
    return ListChange(kind, len(new_entries),
                      [new_entries[k] for k in new_entries.keys() - old_entries.keys()],
                      [old_entries[k] for k in old_entries.keys() - new_entries.keys()])


@dataclass
class DataResult:
    changes: list[ListChange] = field(default_factory=list)
    error: str = ""
    """Why the run stopped early, or which list wasn't used ('' = all lists are in place)."""
    leagues: list[str] = field(default_factory=list)
    """The site's PoE2 league ids (empty if that list didn't arrive)."""
    league_check: list[str] = field(default_factory=list)

    @property
    def saved(self) -> list[str]:
        return [c.kind for c in self.changes]

    def brief(self) -> str:
        """For a player: whether anything is new."""
        new = sum(len(c.added) for c in self.changes)
        return ("Downloaded." if any(c.first for c in self.changes) else
                f"Up to date, {new} new entr{'y' if new == 1 else 'ies'}." if new else
                "Up to date, nothing new.")

    def summary(self) -> str:
        lines = [c.line() for c in self.changes] + self.league_check
        if self.error:
            lines.append(self.error)
        return "\n".join(lines)


def league_check(site: list[str], ours: Iterable[str]) -> list[str]:
    """Which of data/leagues.json's names the trade site lists, and which site leagues the
    file doesn't name (e.g. a hardcore variant to add on launch day)."""
    ours = list(dict.fromkeys(ours))
    missing = [n for n in ours if n not in site]
    unknown = [n for n in site if n not in ours]
    lines = [f"Trade site leagues: {', '.join(site) or 'none'}."]
    if missing:
        lines.append("Not on the trade site (yet): " + ", ".join(missing) + ".")
    if unknown:
        lines.append("Not in data/leagues.json: " + ", ".join(unknown) + ".")
    return lines


def download(client: TradeClient, save_dir: Path, *,
             our_leagues: Iterable[str] = (),
             report: Callable[[float, str], None] = lambda f, t: None,
             cancelled: Callable[[], bool] = lambda: False,
             now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> DataResult:
    """One GET per list, in KINDS order; each is saved as soon as it arrives, the list it
    replaces kept as <kind>.prev.json. One the app couldn't use is not saved (`_refused`)."""
    save_dir.mkdir(parents=True, exist_ok=True)
    meta_path = save_dir / "meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    result = DataResult()
    kept: list[str] = []
    for n, kind in enumerate(KINDS):
        if cancelled():
            raise DataCancelled()
        report(n / len(KINDS), f"{LABELS[kind]} ({n + 1} of {len(KINDS)})…")

        def waiting(seconds, kind=kind):
            report(n / len(KINDS), f"{LABELS[kind]}: waiting {seconds:.0f} s for the rate limit…")
        try:
            data = client.download_data(kind, on_wait=waiting)
        except (RateLimited, TradeError, HttpError) as exc:
            result.error = (f"Stopped at {LABELS[kind].lower()}: {exc}. The lists before it "
                            "were saved; the rest weren't requested.")
            break
        path = save_dir / f"{kind}.json"
        try:
            old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, ValueError):
            old = None
        had = _count(kind, old) if old is not None else 0
        if problem := _refused(kind, had, _count(kind, data)):
            kept.append(problem)
            continue
        if not had:
            old = None   # nothing usable in it: as if there were none
        elif old != data:
            shutil.copyfile(path, save_dir / f"{kind}.prev.json")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        meta[kind] = {"downloaded": now().isoformat(timespec="seconds"),
                      "groups": len(data.get("result") or [])}
        meta_tmp = meta_path.with_suffix(".tmp")   # whole or not at all (v1.0.0.8: a quit
        meta_tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")   # may end it)
        meta_tmp.replace(meta_path)
        result.changes.append(compare(kind, old, data))
        if kind == "leagues":
            result.leagues = parse_leagues(data)
            result.league_check = league_check(result.leagues, our_leagues)
    result.error = "\n".join([*kept, *([result.error] if result.error else [])])
    report(1.0, "Done.")
    return result
