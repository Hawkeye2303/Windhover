"""Which keys a hotkey may be bound to (checked when the user rebinds one).

Refused: keys the game or this tool relies on, keys of this tool's other hotkeys
(including the planned price-check and loot-log keys), and plain letters/digits
(they would swallow typing in the game's chat). Whether another app already owns
the key is checked separately with Windows (HotkeyManager.is_key_free).
"""
from .manager import MOD_ALT, MOD_CONTROL, MOD_SHIFT, parse_hotkey

ACTION_LABELS = {"hideout": "Go to hideout", "price_check": "Price check",
                 "toggle_overlay": "Show/hide overlay", "regex_picker": "Regex picker",
                 "exchange": "Currency exchange", "build_compare": "Build comparison",
                 "loot_copy": "Log loot (loot mode)"}

COPY_ACTIONS = frozenset({"price_check", "build_compare", "loot_copy"})
"""Actions that send Ctrl+Alt+C while the user still holds the hotkey: Shift held would
make it Ctrl+Alt+Shift+C, so bindings with Shift are refused for them."""

# Keys the game or the tool relies on -> why.
RESERVED = {
    "Ctrl+C": "the game's item copy",
    "Ctrl+Alt+C": "the game's advanced item copy, used by the price check (and by "
                  "loot mode, which logs the copied item)",
    "Ctrl+V": "paste",
    "Ctrl+F": "the game's search box",
    "Alt+F4": "closing the game",
}
# This tool's default keys (CLAUDE.md section 3): reserved for every other action.
TOOL_KEYS = {
    "Ctrl+D": ("price_check", "this tool's price check"),
    "Ctrl+Alt+L": ("loot_log", "this tool's loot log"),
    "Ctrl+Alt+O": ("toggle_overlay", "this tool's overlay show/hide"),
    "Ctrl+Alt+R": ("regex_picker", "this tool's regex picker"),
    "Ctrl+Alt+E": ("exchange", "this tool's currency exchange window"),
    "Ctrl+Alt+B": ("build_compare", "this tool's build comparison"),
}
_UNSUPPORTED_RESERVED = {"enter", "return", "esc", "escape"}

KEY_HELP = "Use F1–F24, or a letter or digit together with Ctrl or Alt."


def _key_id(text: str) -> tuple[int, int]:
    key = parse_hotkey(text)
    return key.modifiers, key.vk


def _is_key(text: str, key_id: tuple[int, int]) -> bool:
    """False for a text that is no usable key: that one is refused at its own check."""
    try:
        return bool(text) and _key_id(text) == key_id
    except ValueError:
        return False


_RESERVED_IDS = {_key_id(text): why for text, why in RESERVED.items()}
_TOOL_KEY_IDS = {_key_id(text): owner for text, owner in TOOL_KEYS.items()}


def check_binding(text: str, action: str, bindings: dict[str, str]) -> str | None:
    """Problem with binding `action` to `text`, or None if it may be used.

    `bindings` are the current bindings of all actions (the action's own is ignored).
    An empty text means "no hotkey" and is always allowed.
    """
    text = text.strip()
    if not text:
        return None
    last = text.split("+")[-1].strip().lower()
    if last in _UNSUPPORTED_RESERVED:
        return f"{text}: Enter and Esc are used by the game."
    try:
        modifiers, vk = _key_id(text)
    except ValueError:
        return f"{text} can't be used. {KEY_HELP}"
    is_char = vk < 0x70   # A-Z / 0-9 (F-keys start at 0x70)
    if is_char and not modifiers & (MOD_CONTROL | MOD_ALT):
        return f"{text} would block typing in the game's chat. {KEY_HELP}"
    why = _RESERVED_IDS.get((modifiers, vk))
    if why:
        return f"{text} is reserved for {why}."
    owner, why = _TOOL_KEY_IDS.get((modifiers, vk), (action, ""))
    if owner != action:
        return f"{text} is reserved for {why}."
    if action in COPY_ACTIONS and modifiers & MOD_SHIFT:
        return f"{text}: Shift can't be part of this key (it would change the item copy)."
    for other, other_text in bindings.items():
        if other != action and _is_key(other_text, (modifiers, vk)):
            return f"{text} is already used by this tool for “{ACTION_LABELS.get(other, other)}”."
    return None
