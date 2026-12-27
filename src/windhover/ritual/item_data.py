"""Settings → "Update item data": the items a Ritual can offer, newer than the set the app came
with (docs/ritual-prices.md "Update item data").

The app comes with a full set of fingerprints (`data/item_fingerprints.json`), so the Ritual
window works at once. The button adds to it: it asks for two lists, downloads the pictures of
the items that are new or have another picture now, one at a time, makes their fingerprints on
this PC and drops each picture at once (none is ever saved). What was added is kept in a file of
its own in userdata (`ItemData.own`) and put on top of the shipped set when it is loaded, so a
newer shipped set never loses it, and deleting the file is the way back.

Sources, each at a fixed https address, never the game's files:
- www.pathofexile.com, the trade site's list of exchange items (names and picture paths);
- RePoE-fork: its list of uniques, and its pictures;
- the uniques with several pictures, from poe.ninja's prices when those are saved already.
Everything that arrives is untrusted: sizes, types, names and paths are checked. The new set
is built apart, checked, then swapped in with one rename; an error or Cancel leaves the old.
"""
import json
import math
import time
import zlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from math import sumprod
from pathlib import Path

from ..config.paths import DATA_DIR
from ..item_grid import fingerprints as fp
from ..item_grid.fingerprints import Fingerprint, Library
from ..item_grid.pictures import BadPicture, read_picture
from ..pricing.http import HttpError, Transport, project_agent
from ..pricing.names_update import (REPOE_UNIQUES_URL, UpdateCancelled, UpdateError, picture_url,
                                    unique_art)
from .estimates import LONGEST_NAME, picture_of

PAUSE_S = 0.3
"""Between two pictures (RePoE-fork's pace, CLAUDE.md section 1)."""
STOPS = (403, 429, 503)
PREFIX = "Art/2DItems/"
FOLDER_SIZES = {"/WarStaves/": (2, 4), "/Foci/": (2, 3)}
"""Items larger than their picture, when no list says their size: as the others of the folder."""
LEAST = 0.5
"""A list with fewer items than this part of what is known isn't used."""
SAME_PATTERN, SAME_COLOURS = 0.995, 0.98
"""Two pictures this alike are one: their items share it (a range of prices)."""

Report = Callable[[float, str], None]


class ItemData:
    """The fingerprints in use: the shipped set and what the button added."""

    def __init__(self, own: Path | None = None,
                 shipped: Path = DATA_DIR / "item_fingerprints.json"):
        self.shipped, self.own = Path(shipped), own
        self._library: Library | None = None
        self._stamp = None
        self._state: tuple | None = None
        self.problem = ""
        """Why the added items aren't used."""

    def _now(self):
        try:
            stat = self.own.stat() if self.own is not None else None
            return (stat.st_mtime_ns, stat.st_size) if stat else None
        except OSError:
            return None

    def library(self) -> Library:
        """Loaded on the first use, and again after an update."""
        stamp = self._now()
        if self._library is None or stamp != self._stamp:
            base, own = Library.load(self.shipped), self.added()
            self._library = merged(base, own) if own is not None else base
            self._stamp = stamp
        return self._library

    def added(self) -> Library | None:
        """What the button added; None: nothing, or the file can't be read (`problem`)."""
        self.problem = ""
        if self._now() is None:
            return None
        try:
            own = Library.load(self.own)
            sound(own.prints)
            return own
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError,
                zlib.error) as exc:
            self.problem = f"The new items can't be read ({exc}), so they aren't used."
            return None

    def state(self) -> tuple[int, int, datetime | None]:
        """(the items that can be recognised, how many of them the button added, when it last
        worked). What is added counts only when it can be used (else `problem`)."""
        stamp = self._now()
        if self._state is None or self._state[0] != stamp:
            shipped = {i["name"] for e in json.loads(self.shipped.read_text(encoding="utf-8"))[
                "items"] for i in e["items"]}
            own, when = self.added(), None
            names = {n for p in own.prints for n in p.names} if own is not None else set()
            try:
                when = datetime.fromisoformat(own.meta["updated"]) if own is not None else None
            except (KeyError, ValueError, TypeError):
                pass
            self._state = stamp, (len(shipped | names), len(names - shipped), when)
        return self._state[1]

    def write(self, prints: list[Fingerprint], now: float) -> None:
        """Swaps the added items: written beside, read back and checked, then renamed."""
        self.own.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.own.with_suffix(".tmp")
        made = datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds")
        try:
            Library(prints, meta={
                "comment": "Items added by Settings -> Update item data, on top of the shipped "
                           "fingerprints. No pictures.", "updated": made}).save(tmp)
            again = Library.load(tmp)
            sound(again.prints)
            if again.prints != prints:
                raise UpdateError("the new item data didn't read back the same")
            tmp.replace(self.own)
        except (ValueError, KeyError, TypeError, IndexError, zlib.error) as exc:
            raise UpdateError(f"the new item data didn't pass its check ({exc})") from exc
        finally:
            tmp.unlink(missing_ok=True)

    def use_shipped(self) -> None:
        """The way back: the added items go."""
        self.own.unlink(missing_ok=True)


def sound(prints: Iterable[Fingerprint]) -> None:
    """Raises ValueError unless every fingerprint is a whole one."""
    for p in prints:
        n = math.prod(fp.points(*p.picture))
        if not (1 <= p.w <= 3 and 1 <= p.h <= 5 and p.items and len(p.pattern) == n
                and max(p.pattern) <= 2 * p.levels
                and len(p.colours) == 2 * fp.CELLS ** 2 * p.w * p.h
                and all(_name(i.get("name")) and i.get("kind") in ("unique", "exchange")
                        for i in p.items)):
            raise ValueError(f"{str(p.key)[:60]} is damaged")


def merged(base: Library, own: Library) -> Library:
    """The shipped set with the added items: every picture of either, a picture both have with
    the items of both."""
    extra = {p.key: p for p in own.prints}
    prints = [_with(p, extra.pop(p.key).items) if p.key in extra else p for p in base.prints]
    return Library([*prints, *extra.values()], base.rules, base.meta)


def _with(p: Fingerprint, items: list[dict]) -> Fingerprint:
    """The fingerprint naming `items` too (another size of detail when that changes)."""
    known = {i["name"] for i in p.items}
    more = [i for i in items if i["name"] not in known]
    if not more:
        return p
    if fp.small(p.w, p.h, p.items) != fp.small(p.w, p.h, [*p.items, *more]):
        return p              # an omen's picture never becomes a unique's
    return Fingerprint(p.key, p.w, p.h, p.picture, p.levels, [*p.items, *more], p.pattern,
                       p.colours)


# ---- the update ----

@dataclass
class Result:
    """What one run found."""
    uniques: list[str] = field(default_factory=list)
    omens: list[str] = field(default_factory=list)
    others: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    """Known items with another picture now."""
    missing: list[str] = field(default_factory=list)
    """Items without a picture yet."""
    broken: list[str] = field(default_factory=list)
    """Items whose picture can't be used."""
    alike: list[str] = field(default_factory=list)
    """New ones that look the same as another item, or nearly."""
    prints: list[Fingerprint] = field(default_factory=list)
    requests: int = 0
    received: int = 0
    """Bytes, as unpacked."""

    def summary(self) -> str:
        new = [f"{len(names)} new {one if len(names) == 1 else many}" for names, one, many in (
            (self.uniques, "unique", "uniques"), (self.omens, "omen", "omens"),
            (self.others, "other item", "other items")) if names]
        parts = [", ".join(new) if new else "Nothing new"]
        for names, one, many in (
                (self.changed, "has a new picture", "have new pictures"),
                (self.missing, "has no picture yet", "have no picture yet"),
                (self.broken, "has a picture that can't be used",
                 "have pictures that can't be used")):
            if names:
                parts.append(f"{len(names)} {one if len(names) == 1 else many}")
        text = ", ".join(parts) + "."
        if self.alike:
            text += (f" Hard to tell from another item, so shown as a price range or \"?\": "
                     f"{', '.join(self.alike[:4])}{', …' if len(self.alike) > 4 else ''}.")
        return text


@dataclass
class _Wanted:
    items: dict[str, dict]
    size: tuple[int, int] | None = None


def key_of(art: str) -> str:
    return art.removesuffix(".dds").replace("/", "~").removeprefix(PREFIX.replace("/", "~"))


def _name(value: object) -> str:
    return value if (isinstance(value, str) and 0 < len(value) <= LONGEST_NAME
                     and value.isprintable()) else ""


def exchange_items(static: object) -> dict[str, tuple[str, str]]:
    """The trade site's list of exchange items: name -> (picture path, group)."""
    out = {}
    try:
        for group in static["result"]:
            for entry in group["entries"]:
                name, found = _name(entry.get("text")), picture_of(entry.get("image"))
                if entry.get("id") != "sep" and name and found:
                    out[name] = found[0], str(group["id"])[:LONGEST_NAME]
    except (KeyError, TypeError, AttributeError) as exc:
        raise UpdateError("the trade site's list has another format than expected") from exc
    return out


class ItemDataUpdate:
    """One run. Blocking: on a worker thread, started by the click."""

    def __init__(self, data: ItemData, static: Callable[[], object], transport: Transport, *,
                 variants: Mapping[str, tuple[tuple[int, int], tuple[str, ...]]] | None = None,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep):
        """static: asks the trade site for its list of exchange items. variants: art path ->
        (size, names), from the saved prices of uniques."""
        self.data, self.static, self.transport = data, static, transport
        self.variants = variants or {}
        self.clock, self.sleep = clock, sleep

    def run(self, report: Report = lambda part, text: None,
            cancelled: Callable[[], bool] = lambda: False) -> Result:
        """Builds the new set and swaps it in; raises UpdateCancelled, or UpdateError with why,
        and then nothing has changed."""
        def check():
            if cancelled():
                raise UpdateCancelled()
        result = Result()
        shipped = Library.load(self.data.shipped)
        old = self.data.added()
        known = merged(shipped, old) if old is not None else shipped
        report(0.0, "The list of currency and omens…")
        try:
            static = self.static()
        except Exception as exc:       # the trade client's own errors, in its words
            raise UpdateError(f"the trade site: {exc}") from exc
        result.requests += 1
        result.received += len(json.dumps(static))
        check()
        report(0.05, "The list of uniques…")
        wanted = self._wanted(static, self._uniques(result), known)
        check()
        prints = {p.key: p for p in known.prints}
        todo = [a for a in wanted if key_of(a) not in prints]
        added: dict[str, Fingerprint] = {}
        names = {n for p in known.prints for n in p.names}
        for n, art in enumerate(todo):
            check()
            report(0.1 + 0.8 * n / len(todo), f"Picture {n + 1} of {len(todo)}…")
            if n:
                self.sleep(PAUSE_S)
            want = wanted[art]
            found = self._picture(art, want, result)
            fresh = [i for i in want.items.values() if i["name"] not in names]
            if isinstance(found, Fingerprint):
                added[found.key] = found
                self._count(fresh, result)
                result.changed += [i["name"] for i in want.items.values() if i not in fresh]
            else:
                # an item that has another picture already isn't missing
                (result.missing if found is None else result.broken).extend(
                    i["name"] for i in fresh)
        for art, want in wanted.items():       # a new item with a picture that is known
            p = prints.get(key_of(art))
            if p is not None:
                more = _with(p, list(want.items.values()))
                if more is not p:
                    added[p.key] = more
                    self._count([i for i in more.items if i["name"] not in names], result)
        check()
        report(0.92, "Looking for items that look alike…")
        self._lookalikes(added, prints, result)
        base = {p.key: p for p in shipped.prints}
        keep = {p.key: p for p in old.prints} if old is not None else {}
        keep |= added
        result.prints = [p for p in keep.values() if p != base.get(p.key)]
        report(0.96, "Checking the new set…")
        whole = merged(shipped, Library(result.prints))
        if len(whole.prints) < len(known.prints) or not names <= {
                n for p in whole.prints for n in p.names}:
            raise UpdateError("the new set would lose items")
        check()
        self.data.write(result.prints, self.clock())
        return result

    @staticmethod
    def _count(items: list[dict], result: Result) -> None:
        for i in items:
            where = result.uniques if i["kind"] == "unique" else (
                result.omens if i["name"].startswith("Omen ") else result.others)
            if i["name"] not in where:
                where.append(i["name"])

    # ---- the lists ----

    def _get(self, url: str, kind: str):
        return self.transport.send("GET", url, {"User-Agent": project_agent(), "Accept": kind}, None)

    def _uniques(self, result: Result) -> dict[str, str]:
        try:
            answer = self._get(REPOE_UNIQUES_URL, "application/json")
        except HttpError as exc:
            raise UpdateError(f"the list of uniques didn't load ({exc})") from exc
        result.requests += 1
        result.received += len(answer.body)
        if answer.status != 200:
            raise UpdateError(f"the list of uniques didn't load (HTTP {answer.status})")
        try:
            found = unique_art(answer.json())
        except (ValueError, TypeError, AttributeError, RecursionError) as exc:
            raise UpdateError("the list of uniques has another format than expected") from exc
        return {_name(n): a for n, a in found.items() if _name(n) and ".." not in a}

    def _wanted(self, static: object, uniques: dict[str, str], known: Library
                ) -> dict[str, _Wanted]:
        """Every picture with its items, by art path."""
        others = exchange_items(static)
        for what, found, kind in (("the trade site's list", others, "exchange"),
                                  ("the list of uniques", uniques, "unique")):
            had = len({i["name"] for p in known.prints for i in p.items if i["kind"] == kind})
            if len(found) < max(1, LEAST * had):
                raise UpdateError(f"{what} came back with only {len(found)} items ({had} are "
                                  "known)")
        out: dict[str, _Wanted] = {}
        for name, art in uniques.items():
            size = next((s for part, s in FOLDER_SIZES.items() if part in art), None)
            out.setdefault(art, _Wanted({}, size)).items[name] = {"name": name, "kind": "unique"}
        for art, (size, names) in self.variants.items():
            for name in filter(_name, names):
                out.setdefault(art, _Wanted({})).items[name] = {"name": name, "kind": "unique"}
            if art in out and size:
                out[art].size = size
        for name, (art, group) in others.items():
            want = out.setdefault(art, _Wanted({}, (1, 1)))
            want.items[name] = {"name": name, "kind": "exchange", "group": group}
        return dict(sorted(out.items()))

    # ---- one picture ----

    def _picture(self, art: str, want: _Wanted, result: Result) -> Fingerprint | str | None:
        """Its fingerprint; None: there is no picture yet; else why it can't be used."""
        url = picture_url(art)
        if not url:
            return "its path isn't one"
        try:
            answer = self._get(url, "image/png")
        except HttpError as exc:
            raise UpdateError(f"a picture didn't load ({exc})") from exc
        result.requests += 1
        result.received += len(answer.body)
        if answer.status in STOPS:
            raise UpdateError(f"the picture source asked to stop (HTTP {answer.status}): try "
                              "again later")
        if answer.status != 200:
            return None
        try:
            shape, *colours = read_picture(answer.body)
        except BadPicture as exc:
            return str(exc)
        size = want.size or shape
        if size[0] < shape[0] or size[1] < shape[1]:
            size = shape
        return fp.make(key_of(art), *size, shape, list(want.items.values()), *colours)

    # ---- lookalikes ----

    @staticmethod
    def _lookalikes(added: dict[str, Fingerprint], prints: dict[str, Fingerprint],
                    result: Result) -> None:
        """New pictures that are another's twin: the same one twice -> its items are shared (a
        range of prices); nearly the same -> the reader's own rule for twins says "?" where
        nothing tells them apart. Both are named in the result."""
        for key in [k for k in added if k not in prints]:
            new = added[key]
            for other in [*prints.values(), *(p for k, p in added.items() if k != key)]:
                other = added.get(other.key, other)
                if (other.w, other.h, other.picture, other.levels) != (
                        new.w, new.h, new.picture, new.levels):
                    continue
                pattern = alike(new.values(), other.values())
                if pattern < fp.Rules().twins:
                    continue
                result.alike += [n for n in new.names if n not in result.alike]
                if pattern >= SAME_PATTERN and alike(new.colours, other.colours) >= SAME_COLOURS:
                    if other.key in added or other.key in prints:
                        shared = _with(other, new.items)
                        added[other.key] = shared
                        new = added[key] = _with(new, other.items)


def alike(a, b) -> float:
    """1 = the same pattern."""
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    size = (sumprod(a, a) - n * ma * ma) * (sumprod(b, b) - n * mb * mb)
    return (sumprod(a, b) - n * ma * mb) / math.sqrt(size) if size > 0 else 0.0


__all__ = ["ItemData", "ItemDataUpdate", "Result", "UpdateCancelled", "UpdateError", "merged"]
