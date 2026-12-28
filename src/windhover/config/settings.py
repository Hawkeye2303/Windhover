"""User settings, stored as JSON in userdata/settings.json (git-ignored)."""
import json
import sys
import types
import typing
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .. import PROFILE_CONTACT
from .paths import USERDATA_DIR

SETTINGS_PATH = USERDATA_DIR / "settings.json"
DEFAULT_CONTACT = PROFILE_CONTACT
"""The User-Agent's contact until the user sets another: the repository owner's GitHub
profile (v0.71.2, the maintainer's prompt of 2026-12-10; the repository's issues page from v0.61.1
to v0.71.1, which no one else could open while the repository was private)."""
THEME_KEYS = ("gold", "blue", "violet", "yule", "breach", "cyberpunk")
"""The looks of Settings > Appearance (ui/themes.py; config has no Qt, so the keys are here)."""

# Usual Client.txt locations (Steam and standalone). Only checked for existence.


def full_copy_path(path: Path) -> Path:
    """The side copy of the settings (userdata/settings.full.json, v0.32.3), written with
    every save. An older version of this tool (e.g. the main branch before the Path of
    Building work was merged) reads settings.json, ignores the keys it doesn't know and
    drops them when it saves; the next start of this version takes them back from here,
    while every value the older version did write wins."""
    return path.with_name(path.stem + ".full" + path.suffix)


def _fit(value, kind):
    """(True, value) when `value` fits the field type `kind` (an int for a float field
    becomes a float, a whole float for an int field an int), else (False, None). Types this
    doesn't know are taken as they are."""
    origin, args = typing.get_origin(kind), typing.get_args(kind)
    if origin in (types.UnionType, typing.Union):
        for option in args:
            ok, fitted = _fit(value, option)
            if ok:
                return True, fitted
        return False, None
    if kind is type(None):
        return value is None, None
    if kind is bool:
        return isinstance(value, bool), value
    if kind is int:
        if isinstance(value, float) and value.is_integer():
            return True, int(value)
        return isinstance(value, int) and not isinstance(value, bool), value
    if kind is float:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return True, float(value)
        return False, None
    if kind is str:
        return isinstance(value, str), value
    if kind is list or origin is list:
        if not isinstance(value, list):
            return False, None
        if not args:
            return True, value
        fitted = [_fit(v, args[0]) for v in value]
        return all(ok for ok, _ in fitted), [v for _, v in fitted]
    if kind is dict or origin is dict:
        if not isinstance(value, dict):
            return False, None
        if not args:
            return True, value
        good = all(_fit(k, args[0])[0] and _fit(v, args[1])[0] for k, v in value.items())
        return good, value
    return True, value


def _wrong_types(cls, data: dict) -> list[str]:
    """Drop every value whose type doesn't fit its field (it takes the field's default:
    v0.46.4, review D-3: `"idle_timeout_minutes": "ten"` or `"overlay_x": "left"` stopped
    the start); fix ints and floats in place. Returns "name = value" of each one dropped."""
    dropped = []
    for f in fields(cls):
        if f.name in data:
            ok, fitted = _fit(data[f.name], f.type)
            if ok:
                data[f.name] = fitted
            else:
                dropped.append(f"{f.name} = {data.pop(f.name)!r}")
    return dropped


NEW_FORMAT_KEY = "log_point"
"""The newest key of the settings format (v0.50.0): a file without it was written by an
older version, and is copied to userdata/backups once before this version first saves it
(CLAUDE.md section 6, "Data format changes")."""


def _backup_before_new_format(path: Path) -> None:
    if not path.is_file():
        return
    data = _read_json(path)
    if not data or NEW_FORMAT_KEY in data:
        return
    import shutil
    from datetime import datetime
    folder = path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    for source in (path, full_copy_path(path)):
        if source.is_file():
            target = folder / f"{source.stem}-before-v0.50-{stamp}{source.suffix}"
            if not target.exists():
                shutil.copy2(source, target)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


NEW_FORMAT_KEYS = ("upgrade_goals", "upgrade_options", "pob_stars")
"""Keys of the settings format of v0.47.0 (CLAUDE.md section 6 "Data format changes"):
before the first save that adds them, settings.json and settings.full.json are copied to
userdata/backups/. Main (v0.46.x) can read the new files: it ignores these keys, and
settings.full.json keeps them for this version when main saves."""

DISCORD_KEYS = ("discord_presence", "discord_show_time", "discord_show_character",
                "discord_show_area", "discord_show_button", "discord_defaults_given",
                "playing_as")
"""Settings → Discord (feature/discord-presence): Rich Presence and its parts."""

DISCORD_AREA_KEYS = ("discord_show_area_level", "discord_show_map_count")
"""Settings → Discord's two area options (1.0.8.3): the map's area level and this session's
map count."""

CHARACTER_SUGGESTION_KEYS = ("hidden_characters", "character_hints_shown")
"""Settings → Tracking's "Seen in your log" (feature/char-suggestions,
docs/discord-presence.md "Seen in your log"): the names hidden with "Not me" and the names
the main window's hint was shown for."""

CHARACTER_PICKER_KEYS = ("characters", "seen_leagues")
"""The character picker (feature/char-suggestions, docs/discord-presence.md "The character
picker"): My characters as records with the league the user picked (`characters`; the
names are still written to `my_characters` for older versions), and league picks for names
not in My characters (`seen_leagues`)."""

NEWER_FORMATS = (("v0.47.0", NEW_FORMAT_KEYS), ("v0.59.0", ("regex_layouts",)),
                 ("v0.64.0", ("upgrade_show_worse",)), ("v0.74.0", ("first_notice_shown",)),
                 ("v0.75.0", ("update_check_daily", "update_last_check", "update_repository")),
                 ("v0.77.0", ("price_collapse_accounts",)), ("v0.79.15", ("hotkeys_off",)),
                 ("v0.79.18", ("map_timer_pauses",)),
                 ("1.0.0.41", ("price_key_moved", "copy_release_ms")),
                 ("1.0.0.44", ("festive_decorations", "festive_snow", "festive_twinkle",
                               "festive_twinkle_ingame")),
                 ("1.0.1.14", ("browser_extension_noted",)),
                 ("1.0.1.22", ("runeshape_read", "runeshape_save_crops")),
                 ("1.0.2.15", ("price_req_level_ticked",)),
                 ("1.0.4.5", ("update_check_periodic",)),
                 ("1.0.4.6", ("update_notified_version",)),
                 ("1.0.5.2", DISCORD_KEYS),
                 ("1.0.6.8", CHARACTER_SUGGESTION_KEYS + CHARACTER_PICKER_KEYS),
                 ("1.0.7.1", ("trade_pacing",)),
                 ("1.0.8.3", DISCORD_AREA_KEYS),
                 ("1.0.9.5", ("reduce_motion",)),
                 ("1.0.15.16", ("update_retry_at",)),
                 ("1.0.15.41", ("runeshape_close_seconds",)),
                 ("1.0.16.20", ("ritual_read",)),
                 ("1.0.16.26", ("screen_note_shown",)))
"""Each settings format that added keys, with its keys: before the first save that adds
them the settings files are copied to userdata/backups/ once (`backup_before_new_format`).
v0.59.0: `regex_layouts`; v0.64.0: `upgrade_show_worse`; main (v0.56.x) ignores both keys
and keeps them when it saves (settings.json and settings.full.json). v0.74.0:
`first_notice_shown` (the installer's first-start notice); v0.75.0: the three `update_` keys
(the updater); main ignores and keeps them too. v0.77.0: `price_collapse_accounts`
(main v0.76.1 ignores and keeps it). v0.79.15: `hotkeys_off` (main ignores and keeps it: there
every hotkey is enabled). v0.79.18: `map_timer_pauses` (main ignores and keeps it; there the
map timer pauses as always and maps per hour count the whole session). 1.0.0.41:
`price_key_moved` and `copy_release_ms` (main 1.0.0.3 ignores and keeps both, and takes the
moved key Ctrl+D as the user's own). 1.0.0.44: the three `festive_` keys of the Yule theme
(main ignores and keeps them; a saved "yule" theme falls back to Gold there). 1.0.1.14:
`browser_extension_noted` (main 1.0.1 ignores and keeps it). 1.0.1.22 (1.0.0.38 on
`feature/remnant-ocr`): `runeshape_read` and `runeshape_save_crops` (the Runeshape check,
docs/remnant-ocr.md; main 1.0.1 ignores and keeps them, and never reads the screen).
1.0.2.15: `price_req_level_ticked` (the Required Level chip; main 1.0.2 ignores and keeps
it, and has no such chip). 1.0.4.5: `update_check_periodic` (the update check every 10
minutes; main 1.0.4 ignores and keeps it, and checks only at start). 1.0.4.6:
`update_notified_version` (the version the tray notification was last shown for; main
1.0.4 ignores and keeps it). 1.0.5.2 (`feature/discord-presence`, merged for 1.0.6;
its label was `discord-presence`): the six `discord_` keys and `playing_as` (Settings →
Discord and "Playing as", docs/discord-presence.md; main 1.0.5 ignores and keeps them,
and never talks to Discord). 1.0.6.8 (`feature/char-suggestions`, merged for 1.0.7; its labels were
`char-suggestions` and `char-picker`): `hidden_characters` and `character_hints_shown` ("Seen
in your log"; main 1.0.6 ignores and keeps them, and lists no names), `characters` and
`seen_leagues` (the character picker; `my_characters` is still written with the names, so
main 1.0.6 reads My characters as before and ignores and keeps the two keys; an edit 1.0.6
makes to My characters wins at the next load here, the leagues kept by name). 1.0.7.1:
`trade_pacing` (Trade pacing; main 1.0.7 ignores and keeps it, and always paces as
Careful). 1.0.8.3: `discord_show_area_level` and `discord_show_map_count` (Settings →
Discord's area options; main 1.0.8 ignores and keeps them, and shows the plain area name).
1.0.9.5: `reduce_motion` (Settings > Appearance "Reduce motion"; main 1.0.9 ignores and
keeps it, and animates as before; a saved "breach" theme falls back to Gold there and is
kept in the file only until main saves the settings). 1.0.15.16: `update_retry_at`
(GitHub's wait over a restart; main 1.0.15 ignores and keeps it). 1.0.15.41:
`runeshape_close_seconds` (the Runeshape prices' time limit; main 1.0.15 ignores and keeps
it, and closes them after 60 s). 1.0.16.20 (`feature/ritual-prices`): `ritual_read` (the
Ritual window's prices, docs/ritual-prices.md; main 1.0.16 ignores and keeps it). 1.0.16.26:
`screen_note_shown` (the note to players from before the two screen settings were on by default;
main 1.0.16 ignores and keeps it)."""
SCREEN_KEYS = ("runeshape_read", "ritual_read")
"""On by default for a new install only (1.0.16.26): settings that are there but don't hold them,
or can't be read, take them as off, so an update never turns the screen reading on."""


def _screen_off_where_missing(settings: "Settings") -> "Settings":
    """What this system can't do (`windhover.screen`) is off, also in a new install; the one-time
    note about it still comes once this system can."""
    from .. import screen
    if screen.missing():
        settings.ritual_read = False
    if screen.runeshape_missing():
        settings.runeshape_read = settings.screen_note_shown = False
    return settings


PRICE_KEY_OLD, PRICE_KEY = "Ctrl+Alt+D", "Ctrl+D"
"""The price key's old and new default (1.0.0.41, the maintainer's report of 2026-12-15): while
Ctrl+Alt is held over a small item (a currency, a rune) the game shows its own "ALT Inspect /
Use" prompt under the cursor, and the copy arrived over the prompt: nothing was copied. With
Ctrl+D the app presses Alt itself, only around its one C (`hotkeys/copy.py`)."""
PRICE_KEY_NOTE = ("The price key is now Ctrl+D (Ctrl+Alt+D made the game's Inspect prompt "
                  "cover small items).")
"""Shown once, in the first price window after the move (the maintainer's words)."""
RUNESHAPE_CLOSE_RANGE = (5, 120)
"""`runeshape_close_seconds`: the shortest and longest time limit (s)."""
TRADE_PACING_CHOICES = ("standard", "careful")
"""`trade_pacing`'s values (1.0.7.1); anything else reads as "standard"."""
COPY_RELEASE_CHOICES = (0, 30, 80)
"""`copy_release_ms`'s choices (ms; Settings → Diagnostics, for troubleshooting)."""


def _key_parts(text) -> frozenset[str]:
    """A key's parts, order and case ignored: "Alt+Ctrl+D" == "ctrl+alt+d"."""
    return frozenset(part.strip().lower() for part in str(text).split("+") if part.strip())


def price_key_alt_warning(text: str) -> str:
    """The warning beside a price key with Alt in it (Settings → Hotkeys, the setup's tools
    step); "" for a key without Alt."""
    if "alt" not in _key_parts(text):
        return ""
    return ("This key includes Alt: held over a small item, the game's Inspect prompt can "
            "cover the item and nothing is copied. Ctrl+D avoids that.")


def _move_price_key(settings: "Settings") -> str:
    """The one-time move (1.0.0.41): a price key still on the old default Ctrl+Alt+D becomes
    Ctrl+D ("note"); a key the user chose stays ("done"), and so does Ctrl+Alt+D when another
    hotkey of this tool already uses Ctrl+D."""
    if _key_parts(settings.hotkey_price_check) != _key_parts(PRICE_KEY_OLD):
        return "done"
    others = [getattr(settings, f.name) for f in fields(settings)
              if f.name.startswith("hotkey_") and f.name != "hotkey_price_check"]
    if any(_key_parts(key) == _key_parts(PRICE_KEY) for key in others):
        return "done"
    settings.hotkey_price_check = PRICE_KEY
    return "note"


REMOVED_KEYS = {"hotkey_compare_clipboard": "Ctrl+Alt+V, Compare copied item, removed in v0.79.22",
                "price_total_runes": "the price window's Runes switch isn't remembered since "
                                     "1.0.15.51; the key was never in a release"}
"""Settings of features that were removed, with why (1.0.0.36, the maintainer's request): dropped
when the settings load, with a line in error.log beside the file, and no longer written
back by `save` (the files are copied to userdata/backups/ once before the first save without
them). Keys this version doesn't know for any other reason (a newer version's) are still
kept. Going back: main 1.0.0.3 doesn't know these keys either; v0.76.1 takes its default
Ctrl+Alt+V again."""
REMOVED_DISABLED_PILLS = ("compare_clipboard",)
"""Hotkey actions of removed features: dropped from `hotkeys_off` at load."""
REMOVED_FORMAT = "1.0.0.36"


def _removed_keys(path: Path) -> list[str]:
    """The REMOVED_KEYS in settings.json or its side copy."""
    on_disk = {**_read_json(full_copy_path(path)), **_read_json(path)}
    return [key for key in REMOVED_KEYS if key in on_disk]


def backup_before_new_format(path: Path, version: str = "v0.47.0") -> list[Path]:
    """Copies the settings files into backups/ beside them (once per new format; a copy
    already there is kept). Returns the copies made."""
    import shutil
    from datetime import date
    folder = path.parent / "backups"
    made = []
    for source in (path, full_copy_path(path)):
        if not source.is_file():
            continue
        target = folder / f"{source.stem}.before-{version}-{date.today().isoformat()}{source.suffix}"
        if target.exists():
            continue
        try:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            made.append(target)
        except OSError as exc:
            print(f"settings: backup of {source} failed ({exc})", file=sys.stderr)
    return made


def _keep_broken(path: Path) -> Path | None:
    """Move a damaged file aside as <name>.broken-<date> (a time is added when that name is
    taken), so no later save can overwrite it. Returns where it went, None if it couldn't."""
    from datetime import datetime
    now = datetime.now()
    target = path.with_name(f"{path.name}.broken-{now:%Y-%m-%d}")
    if target.exists():
        target = path.with_name(f"{path.name}.broken-{now:%Y-%m-%d-%H%M%S}")
    try:
        path.replace(target)
    except OSError:
        return None
    return target


def _read_waiting(path: Path) -> str:
    """The file's text; one another program holds right now is tried again for a second."""
    import time
    for _ in range(10):
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise
        except OSError:
            time.sleep(0.1)
    return path.read_text(encoding="utf-8")


def _main_or_side_copy(path: Path) -> dict | None:
    """The data of settings.json; when it is missing or damaged, that of settings.full.json
    (which holds the same values: v0.46.5, review D-2; before, defaults were used and the
    next save wrote them over both files). A damaged file (not JSON, not an object) is
    kept as <name>.broken-<date>, never overwritten; one that can't be read for another
    reason (locked) is left where it is. None = neither readable: the defaults. When the
    side copy is damaged too it is also moved aside, so a save of the defaults never
    replaces it. Each step leaves a line in error.log beside the file."""
    from ..errorlog import note
    folder, side = path.parent, full_copy_path(path)
    problem = None
    try:
        data = json.loads(_read_waiting(path))
        if isinstance(data, dict):
            return data
        problem = "is not a settings object"
    except FileNotFoundError:
        if not side.is_file():
            return None   # a first start: nothing saved yet
        problem = "is missing"
    except ValueError as exc:   # not JSON (UnicodeDecodeError is a ValueError too)
        problem = f"could not be read ({exc})"
    except OSError as exc:
        note(folder, f"settings: {path.name} could not be opened ({exc}); "
                     f"using {side.name}")
        problem = None
    if problem is not None and problem != "is missing":
        kept = _keep_broken(path)
        problem += f"; kept as {kept.name}" if kept else "; could not move it aside"
    try:
        data = json.loads(_read_waiting(side))
        if isinstance(data, dict):
            if problem:
                note(folder, f"settings: {path.name} {problem}; using {side.name}")
            return data
        side_problem = "is not a settings object"
    except FileNotFoundError:
        side_problem = "is missing"
    except (OSError, ValueError) as exc:
        side_problem = f"could not be read ({exc})"
    if side.is_file():
        kept = _keep_broken(side)
        side_problem += f"; kept as {kept.name}" if kept else "; could not move it aside"
    note(folder, f"settings: {path.name} {problem or 'could not be opened'} and "
                 f"{side.name} {side_problem}; using the defaults")
    return None


POB_KEEP_CHOICES: list[tuple[str, float]] = [
    ("30 seconds", 0.5), ("1 minute", 1.0), ("2 minutes", 2.0), ("5 minutes", 5.0),
    ("10 minutes", 10.0), ("30 minutes", 30.0), ("Unlimited", 0.0)]
"""Build page "Keep Path of Building loaded for" (minutes; 0 = until the app quits)."""
POB_KEEP_DEFAULT = 5.0


def pob_keep_minutes(value) -> float:
    """A saved keep-loaded time, or 5 minutes when it isn't one of the choices (an older
    version's free number, e.g. 25)."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return POB_KEEP_DEFAULT
    return value if any(value == v for _, v in POB_KEEP_CHOICES) else POB_KEEP_DEFAULT


@dataclass
class Settings:
    client_txt: str = ""
    """Path to the game's Client.txt; empty = found by `client_txt_finder` (Steam's libraries,
    Epic, the standalone folders; 1.0.0.1)."""
    my_characters: list[str] = field(default_factory=list)
    idle_timeout_minutes: float = 10.0
    overlay_x: int | None = None
    overlay_y: int | None = None
    overlay_collapsed: bool = False
    overlay_visible: bool = True
    hotkey_hideout: str = "F5"
    """Sends /hideout. Active only while PoE2 is the window in front; empty = off."""
    hotkey_price_check: str = "Ctrl+D"
    """Copies the hovered item (one Ctrl+Alt+C) and opens the price window. Active only while
    PoE2 is the window in front; empty = off. Ctrl+D since 1.0.0.41 (before: Ctrl+Alt+D,
    `PRICE_KEY_OLD`)."""
    price_key_moved: str = "done"
    """The move from Ctrl+Alt+D to Ctrl+D (1.0.0.41): "note" = moved at this load, the first
    price window says so once; "done" = nothing (more) to say. A file without this key is
    from before the move: `load` decides (`_move_price_key`)."""
    copy_release_ms: int = 30
    """How long after the copy's C the modifiers the app pressed itself (Alt for Ctrl+D) are
    released, in a second send: 30 ms, settled by the maintainer's in-game test of 2026-12-15;
    Settings → Diagnostics keeps the choice for troubleshooting (1.0.0.43). 0 = in the same
    send, as up to 1.0.0.40 (the game then kept Alt "held"). One of `COPY_RELEASE_CHOICES`."""
    overlay_opacity: int = 100
    """Background opacity of the overlay panel and its collapsed square, 30–100 (%)."""
    price_window_opacity: int = 100
    """Background opacity of the price window and its result tooltip, 30–100 (%)."""
    hotkey_toggle_overlay: str = "Ctrl+Alt+O"
    """Shows/hides the overlay (like Settings' "Show the overlay"); sends nothing to the game.
    Active only while PoE2 is the window in front; empty = off."""
    hotkey_regex_picker: str = "Ctrl+Alt+R"
    """Opens the regex picker wheel at the mouse cursor (choosing an entry copies its regex);
    sends nothing to the game. Active only while PoE2 is the window in front; empty = off."""
    hotkey_exchange: str = "Ctrl+Alt+E"
    """Opens the Currency Exchange window (rates between two exchange items); sends nothing
    to the game. Active only while PoE2 is the window in front; empty = off."""
    hotkey_build_compare: str = "Ctrl+Alt+B"
    """Copies the hovered item (one Ctrl+Alt+C) and compares it with the Path of Building
    build in its own window; if nothing new is copied, the item already on the clipboard
    (v0.79.17). Nothing is priced or sent. Only while PoE2 is in front; empty = off.
    (v0.79.22: `hotkey_compare_clipboard`, Ctrl+Alt+V, was removed; since 1.0.0.36 a saved
    value is dropped at load and gone from the files at the next save: `REMOVED_KEYS`.)"""
    hotkeys_off: list[str] = field(default_factory=list)
    """Settings → Hotkeys' Disabled pills (v0.79.15, the first-install test): the actions
    (the hotkey action names: "price_check", ..., "loot_copy" for loot mode's key) the app
    doesn't listen for at all; their chosen keys are kept for when they are enabled again."""
    compare_window_pinned: bool = False
    """The build comparison window's pin as v0.43.0–v0.44.5 remembered it. Unused since
    v0.45.0 (the maintainer's wish: a new comparison always opens unpinned; pinned windows live in
    memory only); kept so older settings files still load."""
    compare_window_x: int | None = None
    compare_window_y: int | None = None
    exchange_window_x: int | None = None
    exchange_window_y: int | None = None
    exchange_have: str = ""
    exchange_want: str = ""
    """The exchange window's last "I have" / "I want" (exchange ids; empty = defaults)."""
    exchange_pins: list[str] = field(default_factory=list)
    """Legacy (before v0.20.0): single items pinned in the exchange window. They are turned
    into favourite pairs against the remembered "I have" item the next time the window opens
    (`migrate_exchange_pins`), then this list stays empty."""
    exchange_favourites: list[list[str]] = field(default_factory=list)
    """Favourite pairs in the exchange window, [[have id, want id], ...] in the order they
    were added (v0.20.0)."""
    picker_size: int = 100
    """Size of the regex picker wheel, 60–150 (% of 620 px; before v0.37.4 % of 460 px)."""
    picker_scale: int = 620
    """What picker_size 100 % means in pixels (v0.37.4). A file without it (or with 460)
    is from before: its size is set to the new 100 % once (the maintainer's request)."""
    price_window_x: int | None = None
    price_window_y: int | None = None
    price_mods_ticked: bool = True
    price_req_level_ticked: bool = False
    """Settings → League and price checks: the price window's Required Level chip starts
    ticked (1.0.2.15; off by default)."""
    runeshape_read: bool = True
    """Settings → Hotkeys, under the price key → "Read the Runeshape panel" (1.0.1.22; there since
    1.0.1.53, before under League, contact, price window; docs/remnant-ocr.md, CLAUDE.md section 1 "Screen").
    On by default in a new install since 1.0.16.26 (`SCREEN_KEYS`; the setup says so)."""
    ritual_read: bool = True
    """Under it → "Read the Ritual window" (1.0.16.20, docs/ritual-prices.md): the same one
    picture; on by default as above."""
    screen_note_shown: bool = True
    """The main window's note that both can be turned on was shown (ui/screen_note.py). A new
    install needs none: its setup has both boxes."""
    runeshape_close_seconds: int = 20
    """Under it: the prices close by themselves this long after they are in (1.0.15.41)."""
    runeshape_save_crops: bool = False
    """Its debug setting ("Save panel pictures", below it): each press that finds the panel saves the panel's crop to
    userdata/ocr_debug/ (the last 20; never in the repository)."""
    """Price window: tick all mods when it opens (like Exiled Exchange 2). False = all
    mods start unticked."""
    price_collapse_accounts: bool = True
    """Price check searches ask the trade site to collapse listings by account (its own
    "Collapse Listings by Account", v0.77.0): one listing per seller."""
    save_trade_samples: bool = False
    """Save each Search's fetch response (item data, price and listed time only; nothing
    about the seller) to samples/trade_fetch/, to check the item data format."""
    league: str = ""
    """Current game league: new runs are tagged with it, and price checks search it.
    Empty = the dated league running now (data/leagues.json)."""
    trade_contact: str = DEFAULT_CONTACT
    """Contact sent in the User-Agent of price requests (trade site, GGG's CDN), as GGG
    asks tools to identify themselves. Empty = no price requests are sent."""
    trade_pacing: str = "standard"
    """Settings → League and price checks → Trade pacing (1.0.7.1, for 1.0.8): "standard"
    (the default, also for installs from before it) follows only the trade site's published
    limits; "careful" adds 1.0.7's own pacing and its cap of 30 trade requests in 10 minutes
    (`ratelimit.RateLimiter.careful`). One of `TRADE_PACING_CHOICES`."""
    pob_folder: str = ""
    """The installed Path of Building (PoE2) folder; empty = its usual place
    ("Path of Building Community (PoE2)" in %APPDATA%). Only ever read."""
    pob_build: str = ""
    """The PoB build file (.xml) the build comparison (Ctrl+Alt+B) uses; empty = none.
    Only ever read (changes go to the overlay's working copy in userdata/pob/)."""
    pob_idle_minutes: float = 5.0
    """Build page "Keep Path of Building loaded for": PoB's worker process is stopped this
    many minutes after its last use (started again by the next comparison). One of
    `POB_KEEP_CHOICES`; 0 = Unlimited (until the app quits). Another value becomes 5."""
    pob_keep_chosen: bool = False
    """The keep-loaded time was picked on the Build page (v0.30.0). Before, the file always
    held the old default 10: unpicked, it becomes the new default 5."""
    pob_dps_skills: dict[str, dict] = field(default_factory=dict)
    """The DPS skill chosen on the Build page, per build file (its path): {"index", "group",
    "skill"} or {"full": true} for PoB's Full DPS. Missing = PoB's own main skill. Ours
    only: never written to the PoB file."""
    pob_rank_mode: str = "balanced"
    """Build page "Best slot": balanced, dps or ehp (pob.view.RANK_MODES)."""
    pob_more_open: bool = False
    """Build comparison window: the "More" group of small changes is open."""
    pob_builds_folder: str = ""
    """Build page: the folder whose PoE2 builds (subfolders too) are listed; empty = PoB's
    usual "Documents\\Path of Building (PoE2)\\Builds". Only ever read."""
    pob_build_sets: dict[str, dict] = field(default_factory=dict)
    """Build page: the item set, skill set and tree to compare with, per build file (its
    path): {"item_set": id, "skill_set": id, "spec": 1-based index}; missing = the ones
    active in the PoB file. Ours only: applied in memory, never written to the PoB file."""

    theme_main: str = "gold"
    """Settings > Appearance "Main window": gold, blue, violet, yule, breach or cyberpunk (ui/themes.py,
    v0.33.0; yule since 1.0.0.44, breach since 1.0.9.5)."""
    theme_ingame: str = "gold"
    """Settings > Appearance "In-game windows": the same six."""
    reduce_motion: bool = False
    """Settings > Appearance "Reduce motion" (1.0.9.5): every theme animation off: Yule's
    snowfall and twinkling and Breach's opening and search glow; each is drawn still, in its
    final state."""
    festive_decorations: bool = True
    """The Yule theme's decorations (1.0.0.44): the velvet sidebar's fur trim, gift tag, lights
    and snowdrift, the candy-cane stripes, snow caps, presents, holly, the Santa hat on the
    logo, the garlands. Off: Yule's colours only. Other themes have none."""
    festive_snow: bool = True
    """Snowfall over every page of the main window (Yule only; 1.0.0.44). On by default (the
    user's round 2 of 2026-12-15); its timer (about 30 frames a second) runs only while the
    window is shown, not minimised, and PoE2 isn't in front."""
    festive_twinkle: bool = True
    """The lights twinkle: the garlands' and the sidebar's fur trim's (Yule only, 2 changes a
    second; 1.0.0.44). On by default (the maintainer's round 3); stopped while PoE2 is in front."""
    festive_twinkle_ingame: bool = False
    """"Twinkle over the game in town and hideout" (Yule only; 1.0.0.44, the maintainer's round 3):
    the in-game windows' garlands also twinkle while PoE2 is in front, but only while the
    tracked area (from Client.txt) is a town or hideout; static in maps and anywhere else.
    Off by default."""
    browser_extension_noted: str = ""
    """The app version whose "Press Reload on the extension" note was shown once because the
    extension's own version wasn't known (1.0.1.14, browser/ext_version.py): the note shows
    again after the next update. "" = never shown."""
    main_width: int | None = None
    main_height: int | None = None
    """The main window's size when you resized it yourself (v0.33.1); None = the default,
    1280x800 or as large as the screen allows."""
    settings_section: str = "Appearance"
    """The Settings page's section shown last (v0.34.0): shown again next time."""
    build_weapon_set: int = 0
    """The Build page's weapon set shown (1, 2, or 3 for a build with PoB 0.25.0's third set;
    0 = the one active in the PoB file). Main v0.76.1 reads a 3 as 0."""
    map_timer_pauses: bool = True
    """Settings → Tracking "Pause the map timer while in your hideout or a town" (v0.79.18,
    the first-install test): on, a run's time away between visits (portal out to the
    hideout, a town or the Well of Souls and back) is left out of its time and of maps per
    hour, still counting in the session; off, the timer runs on through it. Only what is
    shown changes: the stored runs are the same either way."""
    discord_presence: bool = False
    """Settings → Discord "Show what I'm playing in Discord" (feature/discord-presence; off by
    default: it shows things to the user's Discord friends; docs/discord-presence.md)."""
    discord_show_time: bool = False
    """Its part: how long the play session has run (Discord counts from the session's start)."""
    discord_show_character: bool = False
    """Its part: "Level 94 Spirit Walker", the current character's last level-up (one of My
    characters)."""
    discord_show_area: bool = False
    """Its part: the area's name, as its loading screen says."""
    discord_show_area_level: bool = True
    """With the area (1.0.8.3): in a map, "Burial Chambers · Area level 79" (the log's area
    level). On by default: shown only while the area part is on."""
    discord_show_map_count: bool = False
    """With the area (1.0.8.3): "· 12 maps", this session's maps (as the Session page counts
    them; Restart session starts at 0); nothing for 0. Off by default."""
    discord_show_button: bool = True
    """Its "Get <app>" link button (the user's choice: on once the presence is on)."""
    discord_defaults_given: bool = False
    """The presence was turned on once: its first turn-on ticks the area, the timer and the
    button (FIRST_ON_PARTS in ui/app.py); from then on the parts stay as the user set them."""
    hidden_characters: list[str] = field(default_factory=list)
    """Names hidden from "Seen in your log" with "Not me", as the log wrote them: never listed
    or hinted again, their level chain deleted from the database; "Show again" undoes it
    (feature/char-suggestions). Never in an export or a diagnostics copy."""
    character_hints_shown: list[str] = field(default_factory=list)
    """Casefolded names the main window's "New character seen" hint was shown for: once per
    name."""
    characters: list[dict] = field(default_factory=list)
    """My characters as records, {"name", "league"} (the league the user picked in the
    character picker; "" = the app's guess from when it was first seen): the storage of the
    picker (feature/char-suggestions). `my_characters` stays the list of names the rest of
    the app reads and is written beside it for older versions; `sync_characters` keeps the
    two the same (an older version's edit of `my_characters` wins, leagues kept by name)."""
    seen_leagues: dict = field(default_factory=dict)
    """League picks for names not in My characters (casefolded name → league): moved into
    `characters` on Add, back here on Remove, dropped on Not me."""
    playing_as: dict = field(default_factory=dict)
    """The character being played, {"name", "at"} (live.CurrentCharacter): the pick in the
    Session page's or the tray's "Playing as", or the last of My characters a level-up, death
    or own local chat line named; kept across restarts and logins (docs/discord-presence.md
    "The character"). Only stored and shown for now: runs aren't split by it (postponed)."""
    catch_up_on_start: bool = True
    """Settings → Tracking (v0.50.0): at start, add the runs played while the app was
    closed, from `log_point` on (catch_up.py)."""
    log_point: dict = field(default_factory=dict)
    """The last point of Client.txt live tracking handled ({"path", "time", "size"}; {}
    unknown), saved at most every 30 s while the log grows, at quit and at Windows' shutdown
    (v0.50.0). An older version ignores it and keeps it when it saves."""
    upgrade_goals: dict[str, dict] = field(default_factory=dict)
    """Build page "Find upgrades" (v0.47.0): the goal, "Never drop below" rules and "Always
    search for" stats, per build file (its path); pob.goals.Goal.to_dict. Main (v0.46.x)
    ignores the key and settings.full.json keeps it."""
    upgrade_options: dict = field(default_factory=dict)
    """Build page "Find upgrades": its filters (pricing.upgrade_query.UpgradeFilters) and
    the switches "Use my runes" and "20 % quality" ({"runes": bool, "quality": bool})."""
    upgrade_show_worse: bool = False
    """Build page "Find upgrades" (v0.64.0): listings that aren't upgrades are shown at
    first (True) or hidden behind "N worse listings hidden" (False, the default)."""
    pob_stars: dict[str, list] = field(default_factory=dict)
    """Build page "All stats" (v0.48.0): the starred numbers (data/pob_stats.json keys, at
    most 6, shown on Overview) per build file (its path)."""
    regex_layouts: dict[str, str] = field(default_factory=dict)
    """Regex builders (v0.59.0): each builder's last layout, "expanded" (the default) or
    "compact", by the builder's kind ("waystone", "tablet", "relic", "item")."""
    first_notice_shown: bool = False
    """The first-start setup (v0.79.20, ui/first_setup.py; before it the first-start notice
    of v0.74.0) was shown once: set when it closes in any way. The name stays, so a userdata
    folder that saw the notice doesn't get the setup at its next start (Settings → Appearance
    "Run the setup again" shows it)."""
    update_check_daily: bool = True
    """About → Updates (v0.75.0, updater.py): check GitHub for a newer release once a day
    when the app starts: one request for the public repository's latest release. On by
    default since 1.0.0 (off from v0.75.0 to v0.79.27; a saved value is kept); off, nothing
    is checked but on the click."""
    update_check_periodic: bool = True
    """About → Updates "Check for updates every 10 minutes" (1.0.4.5, the maintainer's request
    for 1.0.5): while the app runs, one request for the latest release at start and then
    every 10 minutes (with GitHub's ETag: an unchanged answer is a 304; a 403/429's reset
    time obeyed). On by default; off, only the check at start (update_check_daily) remains.
    1.0.4 ignores the key and keeps it."""
    update_last_check: str = ""
    """When the last check answered (ISO time, UTC), for the daily check."""
    update_retry_at: float = 0.0
    """The time (epoch seconds) before which GitHub asked for no more checks (a 403/429's
    reset time, 1.0.15.16), so the check at the next start obeys it too. 1.0.15 ignores the
    key and keeps it."""
    update_notified_version: str = ""
    """The last version the tray notification "<app> <version> is available" was shown for
    (1.0.4.6), so a restart doesn't notify again for the same version; a newer one notifies
    once. 1.0.4 ignores the key and keeps it."""
    update_repository: str = ""
    """The GitHub repository whose releases are the updates; "" = the built-in one
    (windhover.UPDATE_REPOSITORY; since 1.0.2 the public source repository, and a saved
    1.0.0-1.0.1 releases repository is read as "")."""

    @classmethod
    def load(cls, path: Path = SETTINGS_PATH) -> "Settings":
        """Missing file -> defaults. Unknown keys are ignored (those of removed features,
        `REMOVED_KEYS`, with a line in error.log); a missing or damaged file is read
        from the side copy (`_main_or_side_copy`; defaults only when neither can be read);
        a value of the wrong type takes its default, with a line in error.log beside the file.
        A setting the file lacks but the side copy has (an older version of this tool saved
        the file and dropped what it didn't know) comes from the side copy."""
        # (a broken one is moved aside, and is still there at the next start)
        there = path.is_file() or full_copy_path(path).is_file() or any(
            path.parent.glob(f"{path.stem}*.broken-*"))
        data = _main_or_side_copy(path)
        if data is None:
            settings = cls()
            settings._unread = path.is_file() or full_copy_path(path).is_file()
            if there:   # not a new install: nobody was asked
                settings.runeshape_read = settings.ritual_read = False
            return _screen_off_where_missing(settings)
        known = {f.name for f in fields(cls)}
        for key, value in _read_json(full_copy_path(path)).items():
            if key in known and key not in data:
                data[key] = value
        data = {k: v for k, v in data.items() if k in known}
        removed = [f"{key} ({REMOVED_KEYS[key]})" for key in _removed_keys(path)]
        off = data.get("hotkeys_off")
        if isinstance(off, list) and any(a in REMOVED_DISABLED_PILLS for a in off):
            data["hotkeys_off"] = [a for a in off if a not in REMOVED_DISABLED_PILLS]
            removed += [f"hotkeys_off: {a}" for a in REMOVED_DISABLED_PILLS if a in off]
        if removed:   # gone from the files at the next save
            from ..errorlog import note
            note(path.parent, "settings: dropped what removed features left: " + "; ".join(removed))
        dropped = _wrong_types(cls, data)
        if dropped:   # the app still starts; the log (beside the file) says what was reset
            from ..errorlog import note
            note(path.parent, f"settings: wrong type in {path.name}, using the default for: "
                              + "; ".join(dropped))
        for key in (*SCREEN_KEYS, "screen_note_shown"):   # settings from before 1.0.16.26
            data.setdefault(key, False)
        moved = "price_key_moved" not in data   # a file from before 1.0.0.41
        if moved:
            data.setdefault("hotkey_price_check", PRICE_KEY_OLD)   # its default then
        settings = cls(**data)
        if moved:
            settings.price_key_moved = _move_price_key(settings)
        elif settings.price_key_moved not in ("note", "done"):
            settings.price_key_moved = "done"
        if settings.copy_release_ms not in COPY_RELEASE_CHOICES:
            settings.copy_release_ms = 30
        _screen_off_where_missing(settings)
        low, high = RUNESHAPE_CLOSE_RANGE
        settings.runeshape_close_seconds = min(high, max(low, settings.runeshape_close_seconds))
        if settings.trade_pacing not in TRADE_PACING_CHOICES:
            settings.trade_pacing = "standard"
        from ..migration import update_settings
        update_settings(settings)   # values of older versions (a saved issues-page contact)
        settings.my_characters = [str(n).strip() for n in settings.my_characters if str(n).strip()]
        if "characters" not in data:   # the comma list's names, into the new storage
            settings.characters = [{"name": n, "league": ""} for n in settings.my_characters]
        settings.sync_characters()
        for key in CHARACTER_SUGGESTION_KEYS:   # a hand-edited file: names only
            value = getattr(settings, key)
            setattr(settings, key, [str(n).strip() for n in value if str(n).strip()]
                    if isinstance(value, list) else [])
        settings.pob_idle_minutes = pob_keep_minutes(settings.pob_idle_minutes)
        if not settings.pob_keep_chosen and settings.pob_idle_minutes == 10.0:
            settings.pob_idle_minutes = POB_KEEP_DEFAULT   # the old default, never picked
        if not isinstance(settings.pob_dps_skills, dict):
            settings.pob_dps_skills = {}
        if not isinstance(settings.pob_build_sets, dict):
            settings.pob_build_sets = {}
        if settings.pob_rank_mode not in ("balanced", "dps", "ehp"):
            settings.pob_rank_mode = "balanced"
        if data.get("picker_scale") != 620:   # v0.37.4: 100 % became 620 px; once
            settings.picker_size, settings.picker_scale = 100, 620
        if settings.theme_main not in THEME_KEYS:
            settings.theme_main = "gold"
        if settings.theme_ingame not in THEME_KEYS:
            settings.theme_ingame = "gold"
        size = (settings.main_width, settings.main_height)
        if not all(isinstance(v, int) and not isinstance(v, bool) and 200 <= v <= 20000
                   for v in size):
            settings.main_width = settings.main_height = None
        if not isinstance(settings.hotkeys_off, list):
            settings.hotkeys_off = []
        settings.hotkeys_off = sorted({a for a in settings.hotkeys_off if isinstance(a, str)})
        if not isinstance(settings.settings_section, str):
            settings.settings_section = "Appearance"
        if settings.build_weapon_set not in (0, 1, 2, 3):   # 3: PoB 0.25.0's third set
            settings.build_weapon_set = 0
        from ..catch_up import valid_point
        settings.log_point = valid_point(settings.log_point)
        for name in ("upgrade_goals", "upgrade_options", "pob_stars"):
            if not isinstance(getattr(settings, name), dict):
                setattr(settings, name, {})
        if not isinstance(settings.upgrade_show_worse, bool):
            settings.upgrade_show_worse = False
        return settings

    def migrate_exchange_pins(self, default_have: str) -> tuple[str, list[str]]:
        """Turn old single-item pins into favourite pairs (decided by the maintainer 2026-12-06):
        each pinned item becomes (the remembered "I have" item, the pin). A pin equal to
        that item can't pair with itself and is dropped, as are duplicates. Returns (the
        "I have" id used, the pinned ids that became pairs); nothing happens without pins."""
        have = self.exchange_have or default_have
        made = []
        for pin in self.exchange_pins:
            pair = [have, pin]
            if pin and pin != have and pair not in self.exchange_favourites:
                self.exchange_favourites.append(pair)
                made.append(pin)
        converted = bool(self.exchange_pins)
        self.exchange_pins = []
        return (have, made) if converted else (have, [])

    def save(self, path: Path = SETTINGS_PATH) -> None:
        """Writes the settings and the same into the side copy (`full_copy_path`). Keys this
        version doesn't know (from a newer version) are kept, not dropped; those of removed
        features (`REMOVED_KEYS`) are dropped."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.sync_characters()   # My characters' records and names the same on disk
        data = asdict(self)
        if getattr(self, "_unread", False):   # not a field: never in the file
            backup_before_new_format(path, "unread")   # they couldn't be opened at the start
        _backup_before_new_format(path)   # v0.50 (log_point)
        on_disk, full = _read_json(path), _read_json(full_copy_path(path))
        for version, keys in NEWER_FORMATS:   # v0.47 (upgrade search), v0.59 (builders)
            if on_disk and not all(key in on_disk or key in full for key in keys):
                backup_before_new_format(path, version)
        if _removed_keys(path):   # 1.0.0.36: the first save without them
            backup_before_new_format(path, REMOVED_FORMAT)
        for source in (path, full_copy_path(path)):
            for key, value in _read_json(source).items():
                if key not in REMOVED_KEYS:
                    data.setdefault(key, value)
        text = json.dumps(data, indent=2)
        for target in (path, full_copy_path(path)):
            tmp = target.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(target)
        self._unread = False   # only now: a save that failed copies again

    def sync_characters(self) -> None:
        """`characters` (records) follows `my_characters` (names, the list the app and older
        versions edit): a name's league is kept by name; a new name takes its pick from
        `seen_leagues`; a removed name's pick goes back there. Hand-edited values are cleaned
        (a record needs a name; leagues are text)."""
        leagues: dict[str, str] = {}
        for record in self.characters if isinstance(self.characters, list) else []:
            if isinstance(record, dict) and str(record.get("name", "")).strip():
                leagues[str(record["name"]).strip().casefold()] = str(record.get("league") or "")
        given = self.seen_leagues if isinstance(self.seen_leagues, dict) else {}
        seen = {str(k).casefold(): str(v) for k, v in given.items() if v}
        mine = [str(n).strip() for n in self.my_characters if str(n).strip()]
        keys = {n.casefold() for n in mine}
        records = []
        for name in mine:
            key = name.casefold()
            picked_while_seen = seen.pop(key, "")   # a mine name never stays in Seen's picks
            records.append({"name": name, "league": leagues.get(key) or picked_while_seen})
        for key, league in leagues.items():   # removed from My characters: back to Seen
            if key not in keys and league:
                seen[key] = league
        self.my_characters, self.characters, self.seen_leagues = mine, records, seen

    def league_pick(self, name: str) -> str:
        """The league the user picked for a character ("" = none: the app guesses)."""
        key = name.casefold()
        for record in self.characters:
            if record["name"].casefold() == key:
                return record["league"]
        return self.seen_leagues.get(key, "")

    def set_league_pick(self, name: str, league: str) -> None:
        key, league = name.casefold(), league.strip()
        for record in self.characters:
            if record["name"].casefold() == key:
                record["league"] = league
                return
        if league:
            self.seen_leagues[key] = league
        else:
            self.seen_leagues.pop(key, None)

    def resolve_pob_folder(self) -> Path | None:
        """The chosen PoB folder, or its usual place if that exists."""
        if self.pob_folder:
            return Path(self.pob_folder)
        from ..pob.engine import default_pob_folder
        folder = default_pob_folder()
        return folder if folder is not None and folder.is_dir() else None

    def resolve_client_txt(self) -> Path | None:
        """The configured Client.txt, or the one found in Steam's libraries, Epic's or the
        standalone client's folder (`client_txt_finder.find`, 1.0.0.1)."""
        if self.client_txt:
            return Path(self.client_txt)
        from ..client_txt_finder import find
        return find()
