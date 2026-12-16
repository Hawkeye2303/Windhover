"""The trade site's base types and item categories, from the lists Update trade data
downloaded (userdata/trade_data/items.json and filters.json). No network: files only.

Used by the price window (v0.25.4) for items our data doesn't know yet: a base type the
site doesn't list is never sent as the search's type (the site refuses unknown types, and
GGG counts refused requests), and an item class missing from data/trade_matching.json gets
the site's category when its name is one of the site's category names.

Uniques per base (1.0.1.6, feature/unid-uniques): the same item list names every unique and
its base, so an unidentified unique's possible uniques are found without a request (the
price window's picker, docs/price-checker.md "Unidentified uniques").
"""
import json
from dataclasses import dataclass, field
from pathlib import Path


def class_key(text: str) -> str:
    """'Two Hand Maces' and 'Two-Handed Mace' -> 'two hand mace'."""
    text = text.casefold().replace("-handed", " hand").replace("-", " ")
    return " ".join(text.split())


def _singulars(key: str) -> list[str]:
    """The item class (plural, as copied) and its likely singular forms."""
    words = key.split()
    if not words:
        return []
    head, last = words[:-1], words[-1]
    forms = [last]
    if last.endswith("ves"):
        forms += [last[:-3] + "ff", last[:-3] + "f"]   # Staves, Quarterstaves
    if last.endswith("ies"):
        forms.append(last[:-3] + "y")
    if last.endswith("es"):
        forms.append(last[:-2])
    if last.endswith("s"):
        forms.append(last[:-1])
    if last.endswith("i"):
        forms.append(last[:-1] + "us")                # Foci
    return [" ".join([*head, f]) for f in dict.fromkeys(forms)]


@dataclass
class SiteLists:
    bases: frozenset[str] | None = None
    """Every base type /data/items lists (None: the list isn't downloaded)."""
    categories: dict[str, str] = field(default_factory=dict)
    """class_key(category text) -> category id, from /data/filters (e.g. 'claw' ->
    'weapon.claw'); empty when the list isn't downloaded."""
    uniques: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """Base type -> the names of the uniques on it (sorted, each once), from /data/items'
    entries with a name and the unique flag; empty when the list isn't downloaded."""

    @classmethod
    def from_folder(cls, folder: Path) -> "SiteLists":
        bases, uniques = _items(folder / "items.json")
        return cls(bases, _categories(folder / "filters.json"), uniques)

    def uniques_on(self, base: str | None) -> tuple[str, ...]:
        """The uniques the site lists on this base type (none: unknown or no list)."""
        return self.uniques.get(base or "", ())

    def knows_base(self, base: str) -> bool | None:
        """True / False when the list is there, None when it isn't (nothing to check)."""
        return None if self.bases is None else base in self.bases

    def category_for(self, item_class: str | None) -> str | None:
        """The site's category for an item class by its name ('Claws' -> 'weapon.claw'),
        or None when no category has that name."""
        if not item_class:
            return None
        for form in _singulars(class_key(item_class)):
            if form in self.categories:
                return self.categories[form]
        return None


def _items(path: Path) -> tuple[frozenset[str] | None, dict[str, tuple[str, ...]]]:
    """(every base type, base type -> its uniques' names) from /data/items."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, {}
    bases: set[str] = set()
    uniques: dict[str, set[str]] = {}
    for group in (data.get("result") or ()) if isinstance(data, dict) else ():
        for entry in group.get("entries") or ():
            base = entry.get("type")
            if not isinstance(base, str) or not base:
                continue
            bases.add(base)
            name, flags = entry.get("name"), entry.get("flags") or {}
            if isinstance(name, str) and name and flags.get("unique"):
                uniques.setdefault(base, set()).add(name)
    return (frozenset(bases) or None,
            {base: tuple(sorted(names)) for base, names in uniques.items()})


def _categories(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found: dict[str, str] = {}
    for group in data.get("result") or ():
        for flt in group.get("filters") or ():
            if flt.get("id") != "category":
                continue
            for option in (flt.get("option") or {}).get("options") or ():
                ident, text = option.get("id"), option.get("text")
                if ident and text and "." in ident:   # 'weapon.claw', not 'Any Weapon'
                    found.setdefault(class_key(text), ident)
    return found
