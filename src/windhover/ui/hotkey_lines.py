"""One line per hotkey, for the user (v0.79.22): the first-start setup's tools step shows
them, and Ctrl+Alt+B's line is also Settings → Hotkeys' and the reads page's (the README
says it the same way). Text only: no Qt, no hotkey code."""

BUILD_COMPARE_LINE = ("Compares an item with your Path of Building build: the item under the "
                      "mouse, or, if nothing can be copied there, the item you last copied "
                      "(for example from the trade site).")
"""Ctrl+Alt+B (the maintainer's words, v0.79.22): its clipboard fallback (v0.79.17) took the
place of Ctrl+Alt+V's Compare copied item."""

TOOL_LINES = {
    "price_check": "Copies the item under the mouse and shows what it sells for.",
    "build_compare": BUILD_COMPARE_LINE,
    "toggle_overlay": "Shows or hides the map overlay (hidden at every start).",
    "regex_picker": "Opens the wheel of your saved search regexes; a click copies one.",
    "exchange": "Opens the currency exchange rates.",
    "hideout": "Sends /hideout to the game's chat.",
    "loot_copy": "In loot mode only: logs the item under the mouse to the map's loot.",
}
"""One line per tool, in the setup's order (every hotkey of Settings → Hotkeys)."""
