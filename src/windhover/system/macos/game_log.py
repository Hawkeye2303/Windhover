"""Where Path of Exile 2's Client.txt may be on macOS: the native client's own folder in the user's
Library, then every Steam library, from Steam's folder in the same place."""
from pathlib import Path

from ...client_txt_finder import GAME_FOLDER, LOG_PARTS, steam_libraries

MAC_LOG_PARTS = ("Cache", "Logs", "Client.txt")
"""Where the native macOS client writes it, in its own folder."""


def mac_candidates(home: Path) -> list[Path]:
    """The native macOS client's log: in the user's Library, or in the game's folder of any
    Steam library (with either folder layout)."""
    support = home / "Library" / "Application Support"
    out = [support / GAME_FOLDER / Path(*MAC_LOG_PARTS)]
    for library in steam_libraries(support / "Steam"):
        game = library / "steamapps" / "common" / GAME_FOLDER
        out += [game / Path(*MAC_LOG_PARTS), game / Path(*LOG_PARTS)]
    return out


def candidates() -> list[Path]:
    return mac_candidates(Path.home())
