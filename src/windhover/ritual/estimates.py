"""Price estimates for uniques, as saved from poe.ninja's published prices
(docs/ritual-prices.md "Prices of uniques"). `unique_prices` downloads and saves them.

An estimate is poe.ninja's price of the unique's name: it knows nothing of this copy's rolls.
A name listed on several bases or in several variants has a range.
"""
import base64
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ..pricing.names_update import ART_PATH

SOURCE = "poe.ninja"
DIVINE = "Divine Orb"
UPGRADED = ("Runemastered ", "Runeforged ")
"""Bases players make themselves: never what a Ritual offers."""
FRESH_HOURS, OLD_HOURS, USELESS_HOURS = 3.0, 24.0, 7 * 24.0
"""The prices' age: up to here as they are, then with their age and yellow, then red, then
unused."""
LONGEST_NAME, LARGEST = 80, 1e7


@dataclass(frozen=True)
class Estimate:
    low: float
    """In Divine Orbs."""
    high: float
    listings: int
    """Of the variant with the fewest."""


@dataclass(frozen=True)
class Estimates:
    league: str
    made: float
    """When poe.ninja was asked (epoch seconds; of several answers the oldest)."""
    rates: Mapping[str, float]
    """Units per Divine Orb by currency name: only for when no exchange hour is at hand."""
    by_name: Mapping[str, Estimate]
    source: str = SOURCE
    pictures: Mapping[str, tuple[tuple[int, int], tuple[str, ...]]] = field(default_factory=dict)
    """Art path -> (the item's size in squares, names): for "Update item data", which so knows
    the uniques that have several pictures."""

    @classmethod
    def from_saved(cls, data: Mapping) -> "Estimates | None":
        """From a league's file (`unique_prices`); None: nothing usable in it."""
        try:
            parts = list(data["categories"].values())
            if not parts:
                return None
            rates, names, arts = {}, {}, {}
            for part in parts:
                rates |= {k: float(v) for k, v in part["rates"].items()}
                names |= {n: Estimate(float(a), float(b), int(c))
                          for n, (a, b, c) in part["uniques"].items()}
                for art, (w, h, *who) in part.get("pictures", {}).items():
                    arts[art] = (int(w), int(h)), tuple(map(str, who))
            return cls(str(data["league"]), min(float(p["asked"]) for p in parts), rates, names,
                       str(data["source"]), arts)
        except (ValueError, KeyError, TypeError, AttributeError):
            return None

    @classmethod
    def load(cls, path: Path) -> "Estimates | None":
        """None: there is no file, or it isn't one of ours."""
        try:
            return cls.from_saved(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None

    def usable(self, league: str | None, now: float) -> bool:
        return self.league == league and now - self.made < USELESS_HOURS * 3600

    def of(self, names: Iterable[str]) -> tuple[Estimate | None, list[str]]:
        """The estimate for a picture's unique(s), a range over all of them, and the names
        poe.ninja has no price for."""
        known, without = [], []
        for name in names:
            found = self.by_name.get(name)
            known.append(found) if found else without.append(name)
        if not known:
            return None, without
        return Estimate(min(e.low for e in known), max(e.high for e in known),
                        min(e.listings for e in known)), without


class OtherFormat(ValueError):
    """The answer isn't in the documented shape: nothing of it is used."""


def from_ninja(answer: object) -> dict:
    """What is kept of poe.ninja's answer for one category of uniques: {"rates": currency ->
    units per divine, "uniques": name -> [low, high, listings] in divine, "pictures": art path
    -> [w, h, names …]}. The answer is untrusted: anything odd is left out, a shape that isn't
    the documented one raises OtherFormat."""
    try:
        core, found = answer["core"], answer["lines"]
        if core["primary"] != "divine":
            raise OtherFormat(f"its prices are in {str(core['primary'])[:20]}, not in divine")
        names = {str(i["id"]): _name(i["name"]) for i in core["items"]}
        rates = {names.get(k) or str(k)[:LONGEST_NAME]: _amount(v)
                 for k, v in core["rates"].items()}
        if not isinstance(found, list):
            raise OtherFormat("its list of items is missing")
    except (KeyError, TypeError, AttributeError) as exc:
        raise OtherFormat("its answer has another shape than documented") from exc
    lines: dict[str, list[tuple[Mapping, float]]] = {}
    pictures: dict[str, list] = {}
    for line in found:
        name = _name(line.get("name")) if isinstance(line, Mapping) else ""
        if not name:
            continue
        value = _amount(line.get("primaryValue"))
        if value:
            lines.setdefault(name, []).append((line, value))
        art = picture_of(line.get("icon"))
        if art is not None:
            kept = pictures.setdefault(art[0], [*art[1]])
            if name not in kept[2:]:
                kept.append(name)
    if found and not lines:
        raise OtherFormat("no item in its answer has a price")
    uniques = {}
    for name, listed in sorted(lines.items()):
        plain = [x for x in listed if not str(x[0].get("baseType", "")).startswith(UPGRADED)]
        if not plain:
            continue      # only ever seen on upgraded bases: no price for the plain one
        clean = [x for x in plain if not x[0].get("corrupted")] or plain
        values = [v for _, v in clean]
        uniques[name] = [float(f"{min(values):.4g}"), float(f"{max(values):.4g}"),
                         min(int(_amount(x.get("listingCount"))) for x, _ in clean)]
    return {"rates": {k: v for k, v in rates.items() if v}, "uniques": uniques,
            "pictures": pictures}


def _name(value: object) -> str:
    """A plain item name, or ''."""
    return value if (isinstance(value, str) and 0 < len(value) <= LONGEST_NAME
                     and value.isprintable()) else ""


def _amount(value: object) -> float:
    """A sensible number, else 0."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value) if math.isfinite(value) and 0 < value <= LARGEST else 0.0


def picture_of(link: object) -> tuple[str, tuple[int, int] | tuple[()]] | None:
    """(the art path, the item's size in squares or () when it isn't said) inside a link to
    GGG's image server, as poe.ninja's and the trade site's answers carry it. The link itself
    is never opened."""
    try:
        part = str(link).split("/image/")[1].split("/")[0]
        about = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))[2]
        art = f"Art/{about['f']}.dds"
        size = (about.get("w"), about.get("h"))
    except (IndexError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not ART_PATH.fullmatch(art) or ".." in art:
        return None
    fits = all(isinstance(n, int) and 1 <= n <= 5 for n in size)
    return art, size if fits else ()
