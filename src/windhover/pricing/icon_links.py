"""Picture links remembered from trade search results, for the Build page (v0.34.0).

When a Search returns listings, each item's picture link (its `icon` URL on GGG's image
server) is remembered by the unique's name, or by the base type for other items, in
userdata/icon_links.json. Nothing else of a listing is kept: no seller, price, note, id,
mods or time. The file is size-limited (the links seen longest ago go first). The saved
format-check files in samples/trade_fetch are read once for their links (a local read).

Only links that pass the icon loader's own check (HTTPS, the image host in ALLOWED_HOSTS, an
image path, a .png) are kept. Nothing here downloads: a picture is fetched only when you click
"Load pictures" on the Build page, through the icon loader (pricing/icons.py).
"""
import json
import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from .icons import IconConfig, IconError, check_icon_url

LIMIT = 600
"""Links kept per kind (uniques, base types); the oldest seen go first."""
MAX_NAME = 120


def _name(value) -> str:
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    if not value or len(value) > MAX_NAME or not value.isprintable():
        return ""
    return value


class IconLinks:
    def __init__(self, path: Path, config: IconConfig | None = None, limit: int = LIMIT):
        self.path = Path(path)
        self.config = config or IconConfig()
        self.limit = limit
        self.unique: dict[str, str] = {}
        self.base: dict[str, str] = {}
        self.samples_read = False
        self._load()

    # ---- the file ----
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for kind in ("unique", "base"):
            entries = data.get(kind)
            if isinstance(entries, dict):
                for name, url in entries.items():
                    self._put(kind, name, url)
        self.samples_read = bool(data.get("samples_read"))

    def save(self) -> None:
        data = {"version": 1, "samples_read": self.samples_read,
                "unique": self.unique, "base": self.base}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass   # a convenience: the pictures just stay symbols

    # ---- remembering ----
    def _put(self, kind: str, name, url) -> bool:
        name = _name(name)
        try:
            url = check_icon_url(url, self.config)
        except IconError:
            return False
        if not name:
            return False
        table = self.unique if kind == "unique" else self.base
        old = table.pop(name, None)
        table[name] = url                    # newest last
        while len(table) > self.limit:
            table.pop(next(iter(table)))
        return old != url

    def remember_item(self, item: Mapping) -> bool:
        """One listing's item part (trade.Listing.item or a fetch's "item"): its picture
        link by unique name, or by base type. True if something new was learnt."""
        if not isinstance(item, Mapping):
            return False
        url = item.get("icon")
        if item.get("rarity") == "Unique" or item.get("frameType") == 3:
            return self._put("unique", item.get("name"), url)
        return self._put("base", item.get("baseType") or item.get("typeLine"), url)

    def remember(self, items: Iterable[Mapping]) -> int:
        """Items of one Search's listings; saved when something changed. Returns how many
        links are new or changed."""
        changed = sum(1 for item in items if self.remember_item(item))
        if changed:
            self.save()
        return changed

    def read_samples(self, folder: Path) -> int:
        """The saved format-check fetches (samples/trade_fetch/*.json), once: only their
        picture links are taken. Returns how many links were new."""
        if self.samples_read:
            return 0
        found = 0
        for file in sorted(Path(folder).glob("*.json")) if Path(folder).is_dir() else ():
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for entry in (data.get("result") or ()) if isinstance(data, dict) else ():
                if isinstance(entry, Mapping):
                    found += self.remember_item(entry.get("item") or {})
        self.samples_read = True
        self.save()
        return found

    # ---- looking up ----
    def link(self, name: str, base: str, rarity: str) -> str:
        """The picture link for a build's item: a unique by its name, anything else by its
        base type; '' when no Search has shown one yet."""
        if rarity == "Unique":
            return self.unique.get(_name(name), "")
        return self.base.get(_name(base), "")
