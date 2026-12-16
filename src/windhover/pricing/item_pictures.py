"""Picture paths from RePoE-fork, for the Build page (v0.37.0, decided by the maintainer 2026-12-08).

"Update item names" (pricing/names_update.py) also reads each base item's and unique's art
path from RePoE-fork's PoE2 data and the app keeps them in userdata/item_pictures.json
(names and paths only). A build item without a picture link from a trade search gets
RePoE's picture of its art path (a unique by its name, anything else by its base type).
Nothing here downloads: a picture is fetched only when the user clicks "Load pictures" on
the Build page, through the icon loader (pricing/icons.py), one at a time, then cached.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path

from .names_update import picture_url

MAX_NAME = 120


def _clean(table: object) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(table, Mapping):
        for name, path in table.items():
            if (isinstance(name, str) and 0 < len(name) <= MAX_NAME and name.isprintable()
                    and picture_url(path)):
                out[name] = path
    return out


class ItemPictures:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.unique: dict[str, str] = {}
        self.base: dict[str, str] = {}
        self.updated = ""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self.unique = _clean(data.get("unique"))
            self.base = _clean(data.get("base"))
            self.updated = str(data.get("updated", ""))

    def merge(self, pictures: Mapping, updated: str) -> None:
        """The paths one update found (a kind it couldn't load keeps the saved paths)."""
        if "unique" in pictures:
            self.unique = _clean(pictures["unique"])
        if "base" in pictures:
            self.base = _clean(pictures["base"])
        self.updated = updated

    def save(self) -> None:
        data = {"_comment": "Picture paths from RePoE-fork's PoE2 data (names and art paths "
                            "only), written by Update item names; pictures are downloaded "
                            "only from the Build page's Load pictures.",
                "updated": self.updated, "unique": dict(sorted(self.unique.items())),
                "base": dict(sorted(self.base.items()))}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(tmp, self.path)

    def link(self, name: str, base: str, rarity: str) -> str:
        """RePoE's picture link for a build's item: a unique by its name (else its base),
        anything else by its base type; '' when not known."""
        name, base = " ".join(str(name or "").split()), " ".join(str(base or "").split())
        if rarity == "Unique" and name in self.unique:
            return picture_url(self.unique[name])
        return picture_url(self.base.get(base) or self.base.get(name) or "")

    def __len__(self) -> int:
        return len(self.unique) + len(self.base)
