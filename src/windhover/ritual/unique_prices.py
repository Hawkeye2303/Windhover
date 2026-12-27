"""The prices of uniques from poe.ninja, downloaded on this PC and saved
(docs/ritual-prices.md "Prices of uniques").

poe.ninja's documentation advises against calls from users' PCs but doesn't forbid them (the
maintainer's decision of 2026-12-26), so the app is careful:
- asked only when a price-key press found a Ritual window with a unique in it and the league's
  saved prices are over an hour old (`due`): never on a timer, at start or in the background;
- six requests, one per category of uniques, one at a time with a pause between two; no cookies;
  the User-Agent names the app, its version and the project's page, never the player's contact;
- its ETag and Cache-Control are followed: an unchanged list comes as "304 Not Modified", and
  a list it calls fresh for longer isn't asked for;
- no retries: after any error nothing is asked for at least an hour, also after a restart, and
  as long as its Retry-After says.
What arrived before an error is kept. The answers are untrusted: size, type and shape are
checked, only names, prices, listing counts and picture paths are taken over.

Where the prices come from is one object, SOURCE below. To take them from a file of our own
instead: another `Source` there, and its host in `http.UNIQUE_PRICE_HOSTS` (and the words about
it on "What this tool reads"). Nothing else knows the source.
"""
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from ..pricing.http import (UNIQUE_PRICE_HOSTS, HttpError, Transport, UrllibTransport,
                            project_agent)
from ..pricing.ratelimit import parse_retry_after
from .estimates import Estimates, OtherFormat, from_ninja


@dataclass(frozen=True)
class Source:
    """One place the prices come from."""
    name: str
    """Who is asked, for the notes under the prices."""
    credit: str
    """Whose prices they are."""
    parts: tuple[str, ...]
    """What is asked for one by one, each saved with its own age and ETag."""
    address: Callable[[str, str], str]
    """(league, part) -> the whole address."""
    read: Callable[[object], dict]
    """The answer's JSON -> what is kept of it, in the shape of `estimates.from_ninja`."""


URL = "https://poe.ninja/poe2/api/economy/stash/current/item/overview"
CATEGORIES = ("UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks",
              "UniqueCharms", "UniqueJewels")
SOURCE = Source("poe.ninja", "poe.ninja", CATEGORIES,
                lambda league, part: f"{URL}?{urlencode({'league': league, 'type': part})}",
                from_ninja)
FRESH_S = WAIT_S = 3600.0
"""Asked again when older than this; the shortest wait after an error."""
LONGEST_WAIT_S = 24 * 3600.0
PAUSE_S = 0.25
MOST_BYTES = 8_000_000
"""The largest list is about 0.8 MB unpacked (2026-12-26)."""
LEAGUES_KEPT = 4


class UpdateFailed(Exception):
    """Why the prices couldn't be updated, in a few words."""


def transport() -> UrllibTransport:
    """The only transport that may contact the source."""
    return UrllibTransport(allowed=UNIQUE_PRICE_HOSTS, max_bytes=MOST_BYTES)


class UniquePrices:
    """One saved file per league in `folder`, and state.json with the wait after an error."""

    def __init__(self, folder: Path, transport: Transport,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, source: Source = SOURCE):
        self.folder, self.transport, self.source = Path(folder), transport, source
        self.clock, self.sleep = clock, sleep
        self._leave: tuple[float, str] = (0.0, "")
        """As state.json, kept here too: it counts also when the folder can't be written."""

    # ---- what is saved ----

    def path(self, league: str) -> Path:
        return self.folder / f"{re.sub(r'[^a-z0-9]+', '-', league.casefold()).strip('-')}.json"

    def _saved(self, league: str) -> dict:
        try:
            data = json.loads(self.path(league).read_text(encoding="utf-8"))
            if (data["league"] == league and set(data["categories"]) <= set(self.source.parts)
                    and Estimates.from_saved(data) is not None):
                return data
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return {"source": self.source.credit, "league": league, "categories": {}}

    def load(self, league: str | None) -> Estimates | None:
        found = Estimates.from_saved(self._saved(league)) if league else None
        return found if found is not None and found.usable(league, self.clock()) else None

    def old(self, league: str) -> list[str]:
        """The categories to ask for: not saved, or over an hour old and no longer called
        fresh by the source."""
        now, kept = self.clock(), self._saved(league)["categories"]
        return [c for c in self.source.parts if c not in kept or not (
            kept[c]["asked"] <= now              # else: the PC's clock was ahead then
            and now < max(kept[c]["asked"] + FRESH_S, kept[c].get("fresh_until", 0)))]

    def wait(self) -> tuple[float, str]:
        """(seconds until the source may be asked again after an error, what happened)."""
        waits = [self._leave]
        try:
            state = json.loads((self.folder / "state.json").read_text(encoding="utf-8"))
            waits.append((float(state["until"]), str(state["why"])))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        until, why = max(waits)
        left = until - self.clock()      # longer than the longest: the clock was ahead then
        return (left, why) if 0 < left <= LONGEST_WAIT_S else (0.0, "")

    def due(self, league: str | None) -> bool:
        return bool(league) and not self.wait()[0] and bool(self.old(league))

    # ---- the update ----

    def update(self, league: str, report: Callable[[int, int], None] = lambda done, total: None
               ) -> None:
        """Asks for what is old, one after the other; each answer is saved as it comes.
        report(done, total) before each. Raises UpdateFailed."""
        todo = self.old(league) if not self.wait()[0] else []
        for n, category in enumerate(todo):
            report(n, len(todo))
            if n:
                self.sleep(PAUSE_S)
            self._one(league, category)

    def _one(self, league: str, category: str) -> None:
        data = self._saved(league)
        old = data["categories"].get(category)
        headers = {"User-Agent": project_agent(), "Accept": "application/json"}
        if old is not None and old.get("etag"):
            headers["If-None-Match"] = old["etag"]
        try:
            answer = self.transport.send("GET", self.source.address(league, category), headers,
                                         None)
        except HttpError as exc:
            raise self._stop(f"no connection ({exc})") from exc
        now = self.clock()
        if answer.status == 304 and old is not None:
            kept = dict(old)
        elif answer.status != 200:
            raise self._stop(f"it answered HTTP {answer.status}", answer.header("retry-after"))
        elif "json" not in (answer.header("content-type") or "json"):
            raise self._stop("its answer isn't a price list")
        else:
            try:
                kept = self.source.read(answer.json())
            except OtherFormat as exc:
                raise self._stop(str(exc)) from exc
            except (ValueError, RecursionError) as exc:
                raise self._stop("its answer isn't a price list") from exc
            if old is not None and len(old["uniques"]) >= 5 and not kept["uniques"]:
                raise self._stop("its list came back empty")
            etag = answer.header("etag") or ""
            kept["etag"] = etag if len(etag) <= 200 and etag.isprintable() else ""
        kept["asked"] = now
        kept["fresh_until"] = now + _fresh_for(answer)
        data["categories"][category] = kept
        try:
            self._write(self.path(league), data)
            self._forget_old_leagues()
        except OSError as exc:           # else every press would ask for them again
            raise self._stop(f"they couldn't be saved ({exc.strerror or exc})") from exc

    def _stop(self, why: str, retry_after: str | None = None) -> UpdateFailed:
        """Remembers to leave the source alone for at least an hour."""
        until = self.clock() + min(max(WAIT_S, parse_retry_after(retry_after) or 0.0),
                                   LONGEST_WAIT_S)
        self._leave = until, why
        try:
            self._write(self.folder / "state.json", {"until": until, "why": why})
        except OSError:
            pass                         # it holds until the app closes
        return UpdateFailed(why)

    def _write(self, path: Path, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8", newline="\n")
        tmp.replace(path)

    def _forget_old_leagues(self) -> None:
        files = sorted((p for p in self.folder.glob("*.json") if p.name != "state.json"),
                       key=lambda p: p.stat().st_mtime)
        for path in files[:-LEAGUES_KEPT]:
            path.unlink(missing_ok=True)


def _fresh_for(answer) -> float:
    """How long the source calls this answer fresh: Cache-Control's max-age less its Age."""
    found = re.search(r"max-age=(\d+)", answer.header("cache-control") or "")
    age = answer.header("age") or ""
    left = (float(found.group(1)) if found else 0.0) - (float(age) if age.isdigit() else 0.0)
    return min(max(0.0, left), LONGEST_WAIT_S)
