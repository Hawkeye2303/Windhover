"""Areas no rule of data/areas.json covers (v0.25.4, Part H of 2026-12-07).

Kept so new 1.0 areas can be given a category: per area id its display name (from the
loading screen line), area level, when it was first seen and how often. Since v0.71.1 also
**new maps**: a map id (run type "map") that no stored run has had yet (`known_maps`, the
app's stored map ids): tracked and counted as a map, listed with kind "map" so a new 1.0 map
can be seen. Only game lines
feed it (the parser drops chat); no player names, no seeds, nothing else. Updated by
live tracking from new log lines only (the startup replay of the log tail doesn't count,
so a restart never counts an area twice); saved in userdata/unknown_areas.json. Read by
Settings (with a Copy button). No Qt, no network.
"""
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from .logparser import events as ev
from .logparser.areas import AreaCategory, AreaClassifier

MAX_AREAS = 500
"""At most this many ids are kept (the most recently seen). 500 since v0.76.10 (review
C-5): new map ids are listed too (v0.71.1), the history alone has 102, so 1.0's first days
could pass 100 and drop the ids seen first before the user copies them. The file stays
small (about 150 bytes an entry)."""
KIND_MAP = "map"
"""UnknownArea.kind of a new map (v0.71.1); "" for an area no rule covers."""


@dataclass
class UnknownArea:
    area_id: str
    name: str = ""
    level: int | None = None
    first_seen: str = ""
    """Local time, 'YYYY-MM-DD HH:MM'."""
    last_seen: str = ""
    count: int = 0
    kind: str = ""
    """"" an area no rule covers; KIND_MAP a new map, counted as a map (v0.71.1)."""

    def line(self) -> str:
        parts = [self.area_id, self.name or "(no name seen)"]
        if self.kind == KIND_MAP:
            parts.insert(1, "new map, counted as a map")
        if self.level is not None:
            parts.append(f"level {self.level}")
        parts.append(f"first seen {self.first_seen}")
        parts.append(f"{self.count} time{'s' if self.count != 1 else ''}")
        return " · ".join(parts)


class UnknownAreas:
    def __init__(self, path: Path | None, classifier: AreaClassifier | None = None,
                 known_maps: set[str] | None = None):
        """known_maps: map ids already stored as runs (None: new maps aren't listed)."""
        self.path = path
        self.classifier = classifier or AreaClassifier.from_file()
        self.known_maps = known_maps
        self.areas: dict[str, UnknownArea] = {}
        self._pending: str | None = None   # an unknown area entered, its name not seen yet
        self._load()

    def note(self, event: ev.LogEvent, *, record: bool = True) -> bool:
        """One log event. record=False (the startup replay): only follow along. True when
        the list changed (and was saved)."""
        if isinstance(event, ev.AreaEntered):
            self._pending = None
            kind = self._kind(event.area_id)
            if kind is None:
                return False
            self._pending = event.area_id
            if not record:
                return False
            stamp = event.time.strftime("%Y-%m-%d %H:%M")
            area = self.areas.get(event.area_id)
            if area is None:
                area = self.areas[event.area_id] = UnknownArea(event.area_id, first_seen=stamp,
                                                              kind=kind)
            area.level, area.last_seen = event.area_level, stamp
            area.count += 1
            self._trim()
            self._save()
            return True
        if isinstance(event, ev.LoadingScreenFinished) and self._pending is not None:
            area_id, self._pending = self._pending, None
            area = self.areas.get(area_id)
            if record and area is not None and event.area_name and area.name != event.area_name:
                area.name = event.area_name
                self._save()
                return True
        return False

    def entries(self) -> list[UnknownArea]:
        """Newest first."""
        return sorted(self.areas.values(), key=lambda a: a.last_seen, reverse=True)

    def text(self) -> str:
        """For the Copy button: one area per line."""
        return "\n".join(a.line() for a in self.entries())

    def _kind(self, area_id: str) -> str | None:
        """"" for an area no rule covers, KIND_MAP for a map id never stored, else None."""
        info = self.classifier.classify(area_id)
        if info.category is AreaCategory.UNKNOWN:
            return ""
        if (info.run_type == "map" and self.known_maps is not None
                and area_id not in self.known_maps):
            return KIND_MAP
        return None

    def reclassify(self) -> None:
        """Drop ids a rule now covers (after data/areas.json was updated); a new map stays
        listed while it is still a map."""
        def still(area: UnknownArea) -> bool:
            info = self.classifier.classify(area.area_id)
            if area.kind == KIND_MAP:
                return info.run_type == "map"
            return info.category is AreaCategory.UNKNOWN
        covered = [i for i, a in self.areas.items() if not still(a)]
        for area_id in covered:
            del self.areas[area_id]
        if covered:
            self._save()

    # ---- file ----

    def _trim(self) -> None:
        while len(self.areas) > MAX_AREAS:
            oldest = min(self.areas.values(), key=lambda a: a.last_seen)
            del self.areas[oldest.area_id]

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for raw in data.get("areas", []):
                area = UnknownArea(**{k: raw[k] for k in UnknownArea.__dataclass_fields__
                                      if k in raw})
                if area.area_id:
                    self.areas[area.area_id] = area
        except (OSError, ValueError, TypeError, AttributeError):
            self.areas = {}   # unreadable: start again (it's only a hint list)
        self.reclassify()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"areas": [asdict(a) for a in self.entries()]},
                                      indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass   # a hint list: never worth an error

