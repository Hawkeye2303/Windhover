"""What Discord shows, and when it is sent (feature/discord-presence; docs/discord-presence.md).

`Facts` is what the tracker already knows from Client.txt; `activity()` turns it into
Discord's activity for the parts switched on in Settings; `DiscordPresence.refresh()` sends
it only when it differs from what was last sent (an area change, a level-up, a new session,
a switch changed, the game closed). The app works the facts out on its existing tick from
what it holds in memory: nothing is read for this and nothing is sent while nothing changes.
"""
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import APP_NAME, REPOSITORY_URL
from ..config.paths import DATA_DIR
from .ipc import CLEARED, TEXT_MAX, PresenceLink, clip

CONFIG_FILE = DATA_DIR / "discord.json"
PLACEHOLDER = "PUT-THE-DISCORD-APPLICATION-ID-HERE"
NO_ID = ("The Discord application id isn't set yet (data/discord.json, application_id): "
         "nothing is sent until it is.")
OFF = "Off: nothing is sent to Discord."
BUTTON_LABEL = f"Get {APP_NAME}"
BUTTON_URL = REPOSITORY_URL + "/releases"
"""The optional link button (the user's choice of 2026-12-17): the public releases page."""


@dataclass(frozen=True)
class Config:
    application_id: str = ""
    large_image: str = ""

    @property
    def ready(self) -> bool:
        """An application id is set (Discord's ids are digits only)."""
        return self.application_id.isdigit()

    @classmethod
    def load(cls, path: Path = CONFIG_FILE) -> "Config":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        return cls(str(data.get("application_id") or "").strip(),
                   str(data.get("large_image") or "").strip())


@dataclass(frozen=True)
class Parts:
    """Settings → Discord: which parts are shown (each off by default)."""
    session_time: bool = False
    character: bool = False
    area: bool = False
    button: bool = True
    """The "Get <app>" link button: on by default once the presence is on; shown only with
    at least one of the three parts."""
    area_level: bool = True
    """With the area (1.0.8.3): in a map, "Burial Chambers · Area level 79". On by default:
    it shows only while the area part is on."""
    map_count: bool = False
    """With the area (1.0.8.3): "· 12 maps", this session's maps; nothing for 0."""

    @property
    def any(self) -> bool:
        return self.session_time or self.character or self.area


@dataclass(frozen=True)
class Facts:
    """What the tracker knows now. `playing`: a play session is open in the log and the
    game's window hasn't been seen closed."""
    playing: bool = False
    session_start: datetime | None = None
    in_area: bool = False
    """Inside an area (False: logging in, character select, the game closed)."""
    area_category: str | None = None
    area_name: str | None = None
    """From the area's loading-screen line; None until it is logged."""
    area_level: int | None = None
    """The area's level from the log's "Generating level N area" line (None: not logged)."""
    maps: int = 0
    """This session's maps, counted like the Session page (Restart session starts at 0)."""
    level: int | None = None
    char_class: str | None = None
    """The current character's last level-up (one of My characters; None: none known)."""


LEVEL_CATEGORIES = frozenset({"map", "boss"})
"""Where "Map name and area level" adds the level (1.0.8.3): maps and the pinnacle boss
arenas entered like one. Towns, hideouts, campaign, league and unknown areas keep the plain
name."""
SEP = " · "


@dataclass(frozen=True)
class AreaShown:
    """The area line's facts, taken together when the area's name is known (so a new
    area's level never shows beside the last area's name)."""
    name: str
    category: str | None = None
    level: int | None = None
    maps: int = 0


def area_text(category: str | None, name: str) -> str:
    """The area as the game names it on its loading screen ("Frozen Lake Hideout")."""
    return name


def area_line(area: AreaShown, parts: Parts) -> str:
    """The second line: "Burial Chambers · Area level 79 · 12 maps" (1.0.8.3). The level
    only in a map (`LEVEL_CATEGORIES`) and only when logged; the count only when not 0.
    Within Discord's 128 characters: the count goes first, then the name is shortened."""
    name = area_text(area.category, area.name)
    level = (f"Area level {area.level}" if parts.area_level and area.level
             and area.category in LEVEL_CATEGORIES else "")
    maps = (f"{area.maps} map" + ("" if area.maps == 1 else "s")
            if parts.map_count and area.maps > 0 else "")
    tail = [t for t in (level, maps) if t]
    if len(SEP.join([name, *tail])) > TEXT_MAX and maps:
        tail.remove(maps)
    if not tail:
        return clip(name)
    rest = SEP + SEP.join(tail)
    if len(name) + len(rest) > TEXT_MAX:
        name = name[:TEXT_MAX - len(rest) - 1] + "…"
    return name + rest


def activity(facts: Facts, parts: Parts, large_image: str, large_text: str,
             area: str | None) -> dict | None:
    """Discord's activity for these facts and parts, or None for "show nothing". `area` is
    the area's text (worked out by DiscordPresence, which keeps the last one while the new
    area's name hasn't been logged yet)."""
    if not facts.playing:
        return None
    out: dict = {}
    # the first line: "Level 94 Spirit Walker" (the class as the level-up line names it: the
    # ascendancy, or the base class before one); the second: the area's name
    if parts.character and facts.char_class:
        out["details"] = clip(f"Level {facts.level} {facts.char_class}" if facts.level
                              else facts.char_class)
    if parts.area and area:
        out["state"] = clip(area)
    if parts.session_time and facts.session_start is not None:
        out["timestamps"] = {"start": int(facts.session_start.timestamp())}
    if not out:
        return None
    if large_image:
        out["assets"] = {"large_image": large_image, "large_text": large_text}
    if parts.button:
        out["buttons"] = [{"label": BUTTON_LABEL, "url": BUTTON_URL}]
    out["instance"] = False
    return out


_NOTHING = object()


class DiscordPresence:
    """Sends Discord the activity when it changes; clears it on stop()."""

    def __init__(self, config: Config, large_text: str, *, link_factory=None):
        self.config = config
        self.large_text = large_text
        self._link_factory = link_factory or (lambda: PresenceLink(config.application_id))
        self._link = None
        self._sent = _NOTHING   # what Discord was last asked to show (None: cleared)
        self._area: AreaShown | None = None   # the last area's line facts
        self.sends = 0

    @property
    def state(self) -> str:
        if not self.config.ready:
            return NO_ID
        return self._link.state if self._link is not None else CLEARED

    def refresh(self, facts: Facts, parts: Parts) -> bool:
        """Work out what is shown and send it if it changed. Returns True if it was sent."""
        if not self.config.ready:
            return False
        if not facts.playing or not facts.in_area:
            self._area = None
        elif facts.area_name:
            self._area = AreaShown(facts.area_name, facts.area_category, facts.area_level,
                                   facts.maps)
        # else: a new area whose name isn't logged yet: the last one stays until it is, with
        # its level and count, so one area change is one update
        line = area_line(self._area, parts) if self._area is not None else None
        wish = activity(facts, parts, self.config.large_image, self.large_text, line)
        if wish == self._sent or (wish is None and self._sent is _NOTHING):
            return False
        self._sent = wish
        if self._link is None:
            self._link = self._link_factory()
        self._link.show(wish)
        self.sends += 1
        return True

    def stop(self) -> None:
        """The option turned off, or the app quits: clear what is shown and let go."""
        link, self._link = self._link, None
        if link is not None:
            if self._sent is not _NOTHING and self._sent is not None:
                link.show(None)
            link.close()
        self._sent = _NOTHING
        self._area = None

    def wait_idle(self, timeout: float = 2.0) -> bool:
        return self._link.wait_idle(timeout) if self._link is not None else True
