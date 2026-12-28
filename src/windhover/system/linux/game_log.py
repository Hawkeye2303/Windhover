"""Where Path of Exile 2's Client.txt may be on Linux: every library of every Steam (the
distribution's, Steam's own package, the Flatpak, the Snap)."""
from pathlib import Path

from ...client_txt_finder import steam_candidates

STEAM_FOLDERS = (".steam/root", ".steam/steam", ".local/share/Steam", ".steam/debian-installation",
                 ".var/app/com.valvesoftware.Steam/.local/share/Steam",
                 "snap/steam/common/.local/share/Steam")


def steam_roots(home: Path) -> list[Path]:
    """Those that are there, each once: several are links to the same folder."""
    found = [(home / name).resolve() for name in STEAM_FOLDERS]
    return list(dict.fromkeys(folder for folder in found if (folder / "steamapps").is_dir()))


def candidates() -> list[Path]:
    return steam_candidates(steam_roots(Path.home()))
