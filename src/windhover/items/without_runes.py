"""An item's Defences and damage numbers without what its runes and other augments give
(1.0.15.35; docs/price-checker.md "Without runes").

The item text shows a rounded number. The game's own calculation (the same as Path of
Building's, and checked against every saved trade listing and real copy) is
    defence, physical damage: round((base + flat) x (1 + increased %) x (1 + quality %))
    attacks per second:       round(base x (1 + increased %), two decimals)
    elemental, chaos damage:  the sum of the flat lines
where the lines' increases are added up first. Base plus flat is a whole number, so the shown
number gives it back: every whole number that would show exactly this is tried, and the one
without the rune's lines is worked out from it. Only one answer counts: when no whole number
fits (a line this doesn't know changes the item) or they give different answers, the shown
number stays and the property is named in `uncertain`. Nothing is guessed, no base data is
needed. No Qt, no network.
"""
import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from fractions import Fraction

from .model import Item, Property

DEFENCES = {"Armour": "Armour", "Evasion Rating": "Evasion", "Energy Shield": "Energy Shield"}
"""Property -> its word in the "% increased" lines."""
FLAT_DEFENCE = {"# to Armour": "Armour", "# to Evasion Rating": "Evasion Rating",
                "# to maximum Energy Shield": "Energy Shield"}
PHYSICAL = "Physical Damage"
SPEED = "Attacks per Second"
FLAT_DAMAGE = {f"adds # to # {kind} damage": f"{kind.title()} Damage"
               for kind in ("physical", "fire", "cold", "lightning", "chaos")}
"""Compared in lower case: the site writes a rune's 'Adds # to # Chaos damage'."""
RAISES_ELEMENTS = {f"#% increased {kind} Damage"
                   for kind in ("Elemental", "Fire", "Cold", "Lightning", "Chaos")}
"""On a weapon mostly the wearer's damage, on a few the weapon's own: which isn't said."""
INCREASED = "#% increased "
REDUCED = "#% reduced "
RUNE = "rune"


@dataclass(frozen=True)
class WithoutRunes:
    item: Item
    """The item with its properties as they would be without runes (the same object when
    runes change none of them)."""
    changed: frozenset[str] = frozenset()
    """Properties whose number is another one without runes."""
    uncertain: frozenset[str] = frozenset()
    """Properties a rune changes, or may change, by an amount that can't be worked out for
    certain: they keep the shown number."""


@dataclass
class _Lines:
    """What the item's lines give one property, all of them and the runes' alone."""
    increased: Fraction = Fraction(0)
    rune_increased: Fraction = Fraction(0)
    flat: tuple[Fraction, Fraction] = (Fraction(0), Fraction(0))
    rune_flat: tuple[Fraction, Fraction] = (Fraction(0), Fraction(0))
    touched: bool = field(default=False)
    """A rune's line is among them."""


def _exact(value: float) -> Fraction:
    return Fraction(str(value))


def _increase_of(template: str) -> tuple[tuple[str, ...], int]:
    """(the properties a "% increased" line raises on the item itself, its sign)."""
    sign = 1
    if template.startswith(REDUCED):
        sign, template = -1, INCREASED + template[len(REDUCED):]
    if not template.startswith(INCREASED):
        return (), 0
    what = template[len(INCREASED):]
    if what == PHYSICAL:
        return (PHYSICAL,), sign
    if what == "Attack Speed":
        return (SPEED,), sign
    if what in DEFENCES:   # '#% increased Evasion Rating'
        return (what,), sign
    words = what.replace(" and ", ", ").split(", ")
    names = {word: name for name, word in DEFENCES.items()}
    if words and all(w in names for w in words):
        return tuple(names[w] for w in words), sign
    return (), 0


def _collect(item: Item) -> dict[str, _Lines]:
    found: dict[str, _Lines] = {}
    for mod in item.mods:
        rune = mod.kind == RUNE
        for stat in mod.stats:
            template = stat.template.replace("+#", "#").replace("-#", "#")
            values = [_exact(v) for v in stat.values]
            if not values:
                continue
            names, sign = _increase_of(template)
            for name in names:
                lines = found.setdefault(name, _Lines())
                lines.increased += sign * values[0]
                if rune:
                    lines.rune_increased += sign * values[0]
                    lines.touched = True
            name = FLAT_DEFENCE.get(template) or FLAT_DAMAGE.get(template.lower())
            if name:
                low, high = values[0], values[-1]
                lines = found.setdefault(name, _Lines())
                lines.flat = (lines.flat[0] + low, lines.flat[1] + high)
                if rune:
                    lines.rune_flat = (lines.rune_flat[0] + low, lines.rune_flat[1] + high)
                    lines.touched = True
    return found


def _round(value: Fraction) -> int:
    return math.floor(value + Fraction(1, 2))


def _solve(shown: Fraction, flat: Fraction, scale: Fraction, new_scale: Fraction) -> int | None:
    """The shown whole number without `flat` and at `new_scale`; None when it isn't certain."""
    if scale <= 0 or new_scale <= 0 or shown.denominator != 1:
        return None
    half = Fraction(1, 2)
    answers = set()
    for base in range(math.ceil((shown - half) / scale), math.floor((shown + half) / scale) + 1):
        if _round(base * scale) == shown:
            answers.add(_round((base - flat) * new_scale) if base >= flat else None)
    return answers.pop() if len(answers) == 1 else None


def without_runes(item: Item, damage: Mapping[str, str]) -> WithoutRunes:
    """The item as it would be without its runes and other augments. `damage`: the damage
    property lines and their kinds (MatchingRules.weapon_damage)."""
    if not any(m.kind == RUNE for m in item.mods):
        return WithoutRunes(item)
    lines = _collect(item)
    quality = 1 + _exact(item.quality or 0) / 100 if item.quality_kind is None else Fraction(1)
    raised = any(s.template in RAISES_ELEMENTS for m in item.mods for s in m.stats)
    changed, uncertain, properties = set(), set(), []
    for prop in item.properties:
        found = lines.get(prop.name)
        if prop.name == "Elemental Damage" and any(
                lines[n].touched for n in ("Fire Damage", "Cold Damage", "Lightning Damage")
                if n in lines):
            uncertain.add(prop.name)   # several elements on one line: which is whose isn't said
        if found is None or not found.touched or not prop.values:
            properties.append(prop)
            continue
        values = _values(prop, found, quality, raised)
        if values is None:
            uncertain.add(prop.name)
            properties.append(prop)
        elif values != tuple(prop.values):
            changed.add(prop.name)
            if any(values):   # a number only runes gave: the item has none of its own
                properties.append(_with(prop, values))
        else:
            properties.append(prop)
    if not changed:
        return WithoutRunes(item, uncertain=frozenset(uncertain))
    return WithoutRunes(replace(item, properties=properties), frozenset(changed),
                        frozenset(uncertain))


def _values(prop: Property, lines: _Lines, quality: Fraction,
            raised: bool) -> tuple[float, ...] | None:
    shown = [_exact(v) for v in prop.values]
    scale = 1 + lines.increased / 100
    new_scale = 1 + (lines.increased - lines.rune_increased) / 100
    if prop.name == SPEED:   # two decimals: whole hundredths
        found = _solve(shown[0] * 100, Fraction(0), scale, new_scale) if len(shown) == 1 else None
        return None if found is None else (_plain(Fraction(found, 100)),)
    if prop.name in DEFENCES:
        found = (_solve(shown[0], lines.rune_flat[0], scale * quality, new_scale * quality)
                 if len(shown) == 1 else None)
        return None if found is None else (found,)
    if len(shown) != 2:
        return None
    if prop.name == PHYSICAL:
        pair = [_solve(v, flat, scale * quality, new_scale * quality)
                for v, flat in zip(shown, lines.rune_flat)]
    else:   # elemental and chaos damage: quality doesn't raise it
        if any(v < flat for v, flat in zip(shown, lines.flat)):
            return None   # the lines give more than is shown: something else is at work
        if raised and any(v != flat for v, flat in zip(shown, lines.flat)):
            return None   # the rest may be the weapon's own damage or an increase
        pair = [_plain(v - flat) for v, flat in zip(shown, lines.rune_flat)]
    if None in pair or pair[0] > pair[1]:
        return None
    return tuple(pair)


def _plain(value: Fraction) -> float:
    return int(value) if value.denominator == 1 else float(value)


def _with(prop: Property, values: tuple[float, ...]) -> Property:
    return replace(prop, values=values)
