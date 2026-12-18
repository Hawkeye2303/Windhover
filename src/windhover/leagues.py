"""Game leagues (Standard, Hardcore, the current challenge/event league) for tagging runs.

The log never names the league (checked against samples/Client.txt, 2026-12-05), so:
live runs get the league chosen in Settings when they start, and imported history is
tagged by date from data/leagues.json. Mistakes are fixed on the Runs page.
"""
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .config.paths import DATA_DIR

LEAGUES_FILE = DATA_DIR / "leagues.json"
HC_PREFIX = "HC "
OFFER_BEFORE_START = timedelta(days=7)
"""A dated league is offered in Settings this long before its start, so it can be picked on
launch day (or just before) without editing files."""


@dataclass(frozen=True, slots=True)
class DatedLeague:
    name: str
    start: datetime          # local wall-clock time, like Client.txt
    end: datetime | None     # None: until the next dated league starts
    variants: tuple[str, ...] = ()
    """Other names of the same league (e.g. its hardcore version): offered in Settings,
    never used to tag history by date (the log can't tell them apart)."""
    provisional: bool = False
    """The start time isn't confirmed yet (data/leagues.json says so)."""


class Leagues:
    def __init__(self, permanent: list[str], dated: list[DatedLeague]):
        self.permanent = tuple(permanent)
        self.dated = tuple(sorted(dated, key=lambda d: d.start))

    @classmethod
    def from_file(cls, path: Path = LEAGUES_FILE) -> "Leagues":
        data = json.loads(path.read_text(encoding="utf-8"))
        dated = [DatedLeague(d["name"], _local(d["start"]),
                             _local(d["end"]) if d.get("end") else None,
                             tuple(d.get("variants", ())), bool(d.get("provisional")))
                 for d in data.get("dated", [])]
        return cls(list(data.get("permanent", [])), dated)

    def at(self, t: datetime) -> str | None:
        """The dated league running at local time t (for imported history), or None."""
        found = None
        for league in self.dated:
            if league.start <= t:
                found = league
        if found is None or (found.end is not None and t >= found.end):
            return None
        return found.name

    def choices(self, now: datetime, site: "SiteLeagues | None" = None) -> list[str]:
        """Leagues to pick from: dated ones that have started or start within
        OFFER_BEFORE_START and haven't ended (newest first, each followed by its variants),
        then every league of the trade site's downloaded list we don't know (e.g. the
        permanent Early Access leagues, v0.25.0), then permanent."""
        offered = [name for d in reversed(self.dated)
                   if d.start - OFFER_BEFORE_START <= now and (d.end is None or now < d.end)
                   for name in (d.name, *d.variants)]
        from_site = [n for n in (site.names if site else ()) if self.ended(n, now) is None]
        return list(dict.fromkeys(offered + from_site + list(self.permanent)))

    def find(self, name: str) -> DatedLeague | None:
        """The dated league with this name or variant name; "HC <name>" counts as a variant
        (the trade site names hardcore leagues so, e.g. HC Forbidden Rites)."""
        found = next((d for d in self.dated if name == d.name or name in d.variants), None)
        if found is None and name.startswith(HC_PREFIX):
            found = next((d for d in self.dated if d.name == name[len(HC_PREFIX):]), None)
        return found

    def names(self) -> list[str]:
        """Every league name in the file (dated, their variants, permanent)."""
        return list(dict.fromkeys([n for d in self.dated for n in (d.name, *d.variants)]
                                  + list(self.permanent)))

    def ended(self, name: str, now: datetime) -> DatedLeague | None:
        """The dated league with this name (or variant name) if it has ended by `now`."""
        league = self.find(name)
        return league if league is not None and league.end is not None and now >= league.end \
            else None


@dataclass(frozen=True, slots=True)
class SiteLeagues:
    """The trade site's league list as last downloaded (Settings → Update trade data)."""
    names: tuple[str, ...]
    downloaded: datetime | None   # local time; None: unknown

    @classmethod
    def from_folder(cls, folder: Path) -> "SiteLeagues | None":
        """userdata/trade_data/leagues.json + its time in meta.json; None if never downloaded
        or unreadable."""
        try:
            data = json.loads((folder / "leagues.json").read_text(encoding="utf-8"))
            names = tuple(e["id"] for e in data.get("result") or ()
                          if e.get("id") and e.get("realm", "poe2") == "poe2")
        except (OSError, ValueError, TypeError, KeyError):
            return None
        downloaded = None
        try:
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            downloaded = _local(meta["leagues"]["downloaded"])
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return cls(names, downloaded)


NO_LEAGUE = ("No league chosen: runs are stored without a league and prices can't be "
             "checked. Pick it in Settings → League.")


def league_problem(league: str | None, now: datetime, leagues: Leagues,
                   site: SiteLeagues | None = None) -> str:
    """Why `league` (the League setting, or the dated league running now) shouldn't be used
    to tag runs or search prices, or "" if it's fine (v0.25.0).

    - none chosen and no dated league running (between leagues);
    - a dated league that hasn't started yet (picked ahead of a launch);
    - a dated league from data/leagues.json whose end has passed (Forbidden Rites after
      2026-12-08 08:00 UTC);
    - a league the trade site's downloaded list doesn't have, when that list was downloaded
      after the league started (a list from before a launch never holds the new league
      against it; a list of unknown age counts as current)."""
    if not league:
        return NO_LEAGUE
    dated = leagues.find(league)
    if dated is not None and now < dated.start:
        return (f"{league} starts {dated.start:%Y-%m-%d %H:%M} (your time). Until then "
                f"pick the league you play in Settings → League.")
    ended = leagues.ended(league, now)
    if ended is not None:
        return (f"{league} has ended ({ended.end:%Y-%m-%d %H:%M}). "
                f"Pick the league you play in Settings → League.")
    if site is not None and site.names and league not in site.names:
        stale = (site.downloaded is not None and dated is not None
                 and site.downloaded < dated.start)
        if not stale:
            when = f" of {site.downloaded:%Y-%m-%d}" if site.downloaded else ""
            return (f"The trade site's league list{when} doesn't have {league}. Pick the "
                    f"league in Settings → League, or Update trade data there.")
    return ""


def problem_short(problem: str) -> str:
    """league_problem's text in a few words, for the overlay's one note line (v0.50.1; its
    tooltip has the full text)."""
    if not problem:
        return ""
    if problem == NO_LEAGUE:
        return "Pick a league in Settings"
    if " starts " in problem and "Until then" in problem:
        return "League not started yet"
    if " has ended (" in problem:
        return "League has ended"
    if "league list" in problem:
        return "League not on trade site"
    return "Check the league"


EARLIER = "Standard or an earlier league"
"""The guess for a character first seen before the running dated league started (its old
league has ended, so it is in Standard or an Early Access league; the log can't tell)."""


def guess_league(first_seen: datetime | None, leagues: Leagues, now: datetime) -> str:
    """A character's league guessed from when it was first seen (its first level-up in the
    log; feature/char-suggestions): the dated league running then, if it is still running;
    else EARLIER. "" when it was never seen. No line of Client.txt names the league or realm
    (checked on the user's log, 2026-12-18), so this is only a guess: the user's pick in the
    character picker always wins."""
    if first_seen is None:
        return ""
    name = leagues.at(first_seen)
    if name is None or leagues.ended(name, now) is not None:
        return EARLIER
    return name


def _local(text: str) -> datetime:
    """'2026-09-04T20:00:00Z' -> naive local time (Client.txt times are local)."""
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t
