"""Classify area IDs (e.g. 'MapAlpineRidge', 'HideoutCanal') into categories and run types.

Rules live in data/areas.json so they can be fixed after patches without code changes.
"""
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ..config.paths import DATA_DIR


class AreaCategory(StrEnum):
    MAP = "map"
    BOSS = "boss"          # pinnacle bosses (MapUberBoss_*)
    LEAGUE = "league"      # league areas (Abyss, Expedition, Sanctum, ...)
    HIDEOUT = "hideout"
    TOWN = "town"
    CAMPAIGN = "campaign"  # act zones: neither map nor hideout
    UNKNOWN = "unknown"


RUN_CATEGORIES = frozenset({AreaCategory.MAP, AreaCategory.BOSS, AreaCategory.LEAGUE})
"""Categories of data/areas.json's rules whose instances are runs. They need a run_type.
(An unknown area is tracked as a run too, with UNKNOWN_RUN_TYPE: see _UNKNOWN.)"""

UNKNOWN_RUN_TYPE = "unknown_area"
"""Run type of an area no rule covers when it joins a run as a sub-area (v0.71.0; shown as
"Unknown area"). Never a map in the statistics (only run type 'map' is)."""


@dataclass(frozen=True, slots=True)
class AreaInfo:
    category: AreaCategory
    run_type: str | None
    """Groups runs for comparison, e.g. 'map', 'pinnacle_boss', 'expedition_logbook'."""
    keeps_setup_link: bool = False
    """A run of this kind between a setup run and its +1 level run doesn't break the link
    (v0.38.0: the Reliquary Vault, opened from the hideout between two maps)."""
    fight: "AreaInfo | None" = None
    """An area that is a town unless a boss fight is seen there (1.0.1.17, the Well of
    Souls' arena, Abyss_Pinnacle): its fight line (`BossFightLine` with `speaker`) turns the
    visit into a run of this info from its entry."""
    speaker: str | None = None
    """Whose line means the fight (with `fight`), e.g. "Kulemak"."""


_UNKNOWN = AreaInfo(AreaCategory.UNKNOWN, UNKNOWN_RUN_TYPE)
"""No rule covers the id (a new area after a patch; docs/tracking.md 4b "Unknown areas",
v0.71.1): entered from a map's or league run's instance it joins that run as a sub-area;
from anywhere else it is handled like a town (no run; an open map pauses, as in the hideout)."""

_NEW_MAP = AreaInfo(AreaCategory.MAP, "map")
"""An id no rule covers that starts with "Map" (v0.71.1, the maintainer's rule): a new map, tracked
and counted as a map. data/areas.json's last rule (Map.*) already covers these; this keeps the
rule if that line is ever narrowed."""


def _info(rule: dict) -> AreaInfo:
    fight = rule.get("fight")
    return AreaInfo(AreaCategory(rule["category"]), rule.get("run_type"),
                    bool(rule.get("keeps_setup_link", False)),
                    AreaInfo(AreaCategory(fight["category"]), fight["run_type"])
                    if fight else None,
                    fight["speaker"] if fight else None)


def fight_lines(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    """The speakers whose lines can mean a boss fight, each with the starts of their lines
    that don't (a greeting), from data/areas.json's "fight" entries (1.0.1.17). Read by the
    log parser: only these speakers' lines are looked at, never chat."""
    path = path or DATA_DIR / "areas.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, tuple[str, ...]] = {}
    for rule in data["rules"]:
        fight = rule.get("fight")
        if fight:
            out[fight["speaker"]] = tuple(fight.get("not_fight_lines", ()))
    return out


class AreaClassifier:
    def __init__(self, rules: list[tuple[str, AreaInfo]]):
        self._rules = []
        for pattern, info in rules:
            for one in (info, info.fight):
                if one is not None and (one.category in RUN_CATEGORIES) != bool(one.run_type):
                    raise ValueError(f"rule {pattern!r}: run_type is required for "
                                     f"map/boss/league and not allowed for {one.category}")
            if (info.fight is None) != (info.speaker is None) or (
                    info.fight is not None and (info.category in RUN_CATEGORIES
                                                or info.fight.category not in RUN_CATEGORIES)):
                raise ValueError(f"rule {pattern!r}: a fight needs a speaker, a run category "
                                 f"and an area that isn't a run itself")
            self._rules.append((re.compile(pattern), info))

    @classmethod
    def from_file(cls, path: Path | None = None) -> "AreaClassifier":
        """Load rules from JSON. Bad categories or run_types raise ValueError."""
        path = path or DATA_DIR / "areas.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls([(r["pattern"], _info(r)) for r in data["rules"]])

    def fight_speakers(self) -> frozenset[str]:
        return frozenset(info.speaker for _, info in self._rules if info.speaker)

    def setup_link_types(self) -> frozenset[str]:
        """Run types that sit between a setup run and its follow-up without breaking it."""
        return frozenset(info.run_type for _, info in self._rules
                         if info.keeps_setup_link and info.run_type)

    def classify(self, area_id: str) -> AreaInfo:
        for pattern, info in self._rules:
            if pattern.fullmatch(area_id):
                return info
        return _NEW_MAP if area_id.startswith("Map") else _UNKNOWN

    def category(self, area_id: str) -> AreaCategory:
        return self.classify(area_id).category
