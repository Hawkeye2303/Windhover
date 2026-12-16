"""One advanced item copy (Ctrl+Alt+C) as keyboard events, for the price-check hotkey.

Only the modifiers the user isn't holding at the moment of sending are pressed here, and
released again right after C. Which ones are held is read from the keyboard right before
the send (v0.76.12, `Backend.modifiers_held`): before, the hotkey's own modifiers (Ctrl+Alt
for the default Ctrl+Alt+D) were assumed still held, so a quick tap released before the
app sent C gave the game a bare C and nothing was copied. Held keys are never released on
the user's behalf. Bindings with Shift are refused for this action (hotkeys/bindings.py): Shift held
would turn the copy into Ctrl+Alt+Shift+C.
"""
from .chat import KEYEVENTF_KEYUP, KeyEvent

VK_CONTROL, SCAN_CONTROL = 0x11, 0x1D
VK_MENU, SCAN_MENU = 0x12, 0x38        # Alt
VK_C, SCAN_C = 0x43, 0x2E


RELEASE_SECONDS = 0.03
"""How long after C the modifiers the app pressed itself are released (1.0.0.41, the user's
report of 2026-12-15): with the press and the release in one SendInput (up to 1.0.0.40) the
game copied, but its Alt stayed "held" (the advanced tooltip stayed up until the user pressed
Alt; clicks could arrive as Alt+clicks). The release was sent, with the same key, scan code
and flags as the press; most likely the game missed it because it came in the same instant
as the press. Exiled Exchange 2 releases its modifiers a moment later for that reason ("Game
was dropping the release inputs for some reason"). The app sets it from Settings → Diagnostics'
`copy_release_ms` (30 ms the default since the maintainer's in-game test of 2026-12-15; 0: one
SendInput, as before)."""


def item_copy_batches(ctrl_held: bool, alt_held: bool) -> tuple[list[KeyEvent], list[KeyEvent]]:
    """Exactly one Ctrl+Alt+C, as (press, release): the press holds the modifiers the user
    isn't holding, going down, then C down and up; the release lifts those same modifiers, in
    reverse order, with the same key, scan code and flags (only KEYUP added). Held keys are
    never pressed or released on the user's behalf; the release is empty when the user holds
    both."""
    pressed = [KeyEvent(vk, scan, 0) for held, vk, scan in
               ((ctrl_held, VK_CONTROL, SCAN_CONTROL), (alt_held, VK_MENU, SCAN_MENU)) if not held]
    copy = [KeyEvent(VK_C, SCAN_C, 0), KeyEvent(VK_C, SCAN_C, KEYEVENTF_KEYUP)]
    released = [KeyEvent(e.vk, e.scan, e.flags | KEYEVENTF_KEYUP) for e in reversed(pressed)]
    return pressed + copy, released


def item_copy_events(ctrl_held: bool, alt_held: bool) -> list[KeyEvent]:
    """All events of one Ctrl+Alt+C in order (press, then release)."""
    press, release = item_copy_batches(ctrl_held, alt_held)
    return press + release
