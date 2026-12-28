"""Is the window in front the PoE2 game? Decided from its title and class only; on macOS from
the bundle id of its app, which system/macos/keys.py gives as the class (the title stays empty).

Values live in data/game_window.json so they can be fixed after a patch.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from ..config.paths import DATA_DIR

GAME_WINDOW_FILE = DATA_DIR / "game_window.json"


@dataclass(frozen=True)
class GameWindowMatcher:
    titles: frozenset[str]
    classes: frozenset[str]
    bundle_ids: frozenset[str] = frozenset()

    @classmethod
    def from_file(cls, path: Path = GAME_WINDOW_FILE) -> "GameWindowMatcher":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(frozenset(data["titles"]), frozenset(data["classes"]),
                   frozenset(data.get("bundle_ids", ())))

    def matches(self, window: tuple[str, str] | None) -> bool:
        """Both the title and the window class must match exactly; a bundle id by itself."""
        if window is None:
            return False
        title, cls = window
        return (title in self.titles and cls in self.classes) or cls in self.bundle_ids
