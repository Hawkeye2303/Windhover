"""How the parts that catch and send keys name them (hotkeys/, system/<system>/keys.py)."""

MOD_ALT, MOD_CONTROL, MOD_SHIFT = 0x0001, 0x0002, 0x0004
"""A hotkey's modifiers, with Windows' values on every system."""
OWN_INPUT_MARKER = 0x57484F56
"""The extra information ("WHOV") of every key event this tool sends, so a part that sees keys can
tell our own keystrokes from the player's (v0.51.7)."""
