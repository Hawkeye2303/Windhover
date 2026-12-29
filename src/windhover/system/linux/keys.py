"""The window in front, the hotkeys and the keys of one action on X11. The rules are
hotkeys/manager.py's.

- The window in front: the window manager's _NET_ACTIVE_WINDOW, its title and class only.
- The hotkeys: XGrabKey on exactly the registered combinations, which the manager registers only
  while the game is in front. The X server keeps those from the game and tells of no other key.
- One item copy: XTest key events. They go to the window with the keyboard (programs
  may ignore XSendEvent's, and the game under Proton does), so that is looked at right before: it must
  be the window `foreground_window` told of, or one inside it. A taken combination would catch these too
  (loot mode's is the game's own Ctrl+Alt+C), so one with a key we are about to send is given back
  first and taken again right after.
- The chat command /hideout is pasted (paste.py): its letters would be real key presses, and if the
  chat didn't open each could do something in the game. Typed text is never sent.
- Presses while the Ritual or Runeshape prices show: XInput2's raw events, a copy of each press; the
  press goes where it always goes (ui/press_watch.py decides, nothing is stored).
"""
import logging
from collections.abc import Callable

from ...hotkeys.chat import KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, VK_RETURN, KeyEvent
from ...hotkeys.own_input import MOD_ALT, MOD_CONTROL, MOD_SHIFT, OWN_INPUT_MARKER
from . import clipboard
from .paste import PastedCommand
from .x11 import ALT, CONTROL, SHIFT, X11

log = logging.getLogger("windhover.x11")

_SHIFT_L, _CONTROL_L, _ALT_L, _RETURN, _F1 = 0xFFE1, 0xFFE3, 0xFFE9, 0xFF0D, 0xFFBE
_KEYSYMS = {0x10: _SHIFT_L, 0x11: _CONTROL_L, 0x12: _ALT_L, VK_RETURN: _RETURN}
_MODIFIER_VKS = {0xFFE1: 0xA0, 0xFFE2: 0xA1, 0xFFE3: 0xA2, 0xFFE4: 0xA3, 0xFFE9: 0xA4, 0xFFEA: 0xA5,
                 0xFE03: 0xA5, 0xFFEB: 0x5B, 0xFFEC: 0x5C}
"""Shift, Ctrl, Alt (0xFE03: AltGr) and the Super keys, left and right: keysym -> Windows key code."""
ON_WAYLAND = ("they need an X11 session. Log out and choose one on the login screen (its name often has "
              "\"X11\" or \"Xorg\" in it).")
HIDEOUT_NOTE = ("On Linux it is pasted into the chat, so a press clears what you had copied. It doesn't "
                "work while Windows programs run in a second Wine or Proton.")
_MODIFIERS = ((MOD_CONTROL, CONTROL), (MOD_ALT, ALT), (MOD_SHIFT, SHIFT))


def keysym_of(vk: int) -> int:
    """The X keysym of a Windows key code (those of the hotkeys and the copy)."""
    if vk in _KEYSYMS:
        return _KEYSYMS[vk]
    if 0x70 <= vk <= 0x87:
        return _F1 + vk - 0x70
    return ord(chr(vk).lower())      # A-Z and 0-9: the character


def vk_of(keysym: int, keycode: int) -> int:
    """The other way. A key that is none of these gets a number of its own below 0."""
    if keysym in _MODIFIER_VKS:
        return _MODIFIER_VKS[keysym]
    if _F1 <= keysym < _F1 + 24:
        return 0x70 + keysym - _F1
    if keysym < 0x80 and chr(keysym).isalnum():
        return ord(chr(keysym).upper())
    return -keycode


class Presses:
    """`press_window` of parts.py: from `open` to `close`."""

    def __init__(self, x: X11):
        self.x = x
        self._send = None

    def open(self, send, button) -> None:
        self.close()
        self._send = send
        self.x.any_pressed.connect(self._came)
        self.x.watch_all(True)

    def close(self) -> None:
        if self._send is None:
            return
        self._send = None
        self.x.any_pressed.disconnect(self._came)
        self.x.watch_all(False)

    def _came(self, keycode: int, down: bool, ours: bool) -> None:
        self._send([(vk_of(self.x.keysym(keycode), keycode), down, OWN_INPUT_MARKER if ours else 0)
                    if keycode else None])


class X11Backend:
    """HotkeyManager's backend (the methods of ../windows/keys.py Win32Backend)."""
    send_refused = "The copy key couldn't be sent (nothing was sent to the game)"
    action_notes = {"hideout": HIDEOUT_NOTE}
    own_keys_pass = True   # send_to gives a taken key back while we send it

    def __init__(self, x: X11 | None = None):
        self.x = x if x is not None else X11.shared()
        self._keys: dict[int, tuple[int, int, int]] = {}   # id -> (keycode, MOD_*, vk)
        self._on_hotkey: Callable[[int, int, int], object] | None = None
        self._front = 0   # the window foreground_window told of last
        self._pasted: PastedCommand | None = None
        self.hotkeys_off = ON_WAYLAND if self.x.wayland else ""
        self.x.key_pressed.connect(self._pressed)

    # ---- windows ----

    def foreground_window(self) -> tuple[str, str] | None:
        front = self.x.windows("_NET_ACTIVE_WINDOW")
        self._front = front[0] if front else 0
        return self.x.title_and_class(front[0]) if front else None

    def find_window(self, window_class: str, title: str) -> bool:
        return any(self.x.title_and_class(w) == (title, window_class)
                   for w in self.x.windows("_NET_CLIENT_LIST"))

    # ---- hotkeys ----

    def listen(self, on_hotkey: Callable[[int, int, int], object] | None) -> None:
        """on_hotkey(id, vk, modifiers) at each press of a registered hotkey; None stops it."""
        self._on_hotkey = on_hotkey
        if on_hotkey is None and self._pasted is not None:
            self._pasted.stop()

    def register_hotkey(self, hotkey_id: int, modifiers: int, vk: int) -> bool:
        modifiers &= MOD_CONTROL | MOD_ALT | MOD_SHIFT
        keycode = self.x.keycode(keysym_of(vk))
        self.unregister_hotkey(hotkey_id)
        if not keycode or not self.x.grab(keycode, _state(modifiers)):
            return False
        self._keys[hotkey_id] = keycode, modifiers, vk
        return True

    def unregister_hotkey(self, hotkey_id: int) -> None:
        entry = self._keys.pop(hotkey_id, None)
        if entry is not None:
            self.x.ungrab(entry[0], _state(entry[1]))

    def _pressed(self, keycode: int, state: int) -> None:
        """The press holds the whole keyboard until the key is up, so the item copy sent next would
        come to us and not to the game: let go at once. But first the key goes up, while only we
        can see it: when the keyboard is free again Wine looks up which keys are down, and the game
        took the hotkey's key for held (Ctrl+D walked right). That also ends its repeating."""
        self.x.send_key(keycode, False)
        self.x.free_keyboard()
        for hotkey_id, (code, modifiers, vk) in list(self._keys.items()):
            if (code, _state(modifiers)) == (keycode, state) and self._on_hotkey is not None:
                self._on_hotkey(hotkey_id, vk, modifiers)
                return

    # ---- keys to the game ----

    def send_inputs(self, events: list[KeyEvent]) -> int:
        """The events of one copy, in order, to the window in front."""
        return self.send_to(self._front, events)

    def send_command(self, command: str) -> bool:
        """The chat command, pasted (paste.py). False: nothing happens, also while one still runs."""
        if self._pasted is None:
            self._pasted = PastedCommand(self.x, clipboard.shared(), self.send_to, self.modifier_down)
        return self._pasted.start(command, self._front)

    def send_to(self, window: int, events: list[KeyEvent], first: Callable[[], object] | None = None) -> int:
        """The events in order, right after `first()`. 0, and nothing was sent: there is typed text
        among them, this keyboard lacks one of the keys, or `window` doesn't have the keyboard."""
        if any(e.flags & KEYEVENTF_UNICODE for e in events):
            log.info("nothing sent: typed text would arrive as key presses")
            return 0
        strokes = [(self.x.keycode(keysym_of(e.vk)), not e.flags & KEYEVENTF_KEYUP) for e in events]
        if not all(keycode for keycode, _ in strokes):
            return 0
        # Letting our own keys go again (Ctrl and Alt) is never held back.
        if any(down for _, down in strokes) and not (window and self.x.has_keyboard(window)):
            log.info("nothing sent: the window in front doesn't have the keyboard")
            return 0
        if first is not None:
            first()
        sent = {keycode for keycode, _ in strokes}
        ours = [(code, _state(modifiers)) for code, modifiers, _ in self._keys.values() if code in sent]
        for key in ours:
            self.x.ungrab(*key)
        for stroke in strokes:
            self.x.send_key(*stroke)
        for key in ours:
            if not self.x.grab(*key):
                log.warning("a hotkey was taken by another program while the copy was sent")
        self.x.flush()
        return len(events)

    def modifiers_held(self) -> tuple[bool, bool]:
        """(Ctrl held, Alt held) on the keyboard right now."""
        return self.x.is_down(_CONTROL_L, 0xFFE4), self.x.is_down(_ALT_L, 0xFFEA)

    def modifier_down(self) -> bool:
        """Any of Ctrl, Alt, AltGr, Shift and Super."""
        return self.x.is_down(*_MODIFIER_VKS)

    def press_window(self, listen, unlisten) -> Presses:
        return Presses(self.x)

    # ---- the clipboard (hotkeys/clipboard.py) ----

    def clipboard_sequence(self) -> int:
        return clipboard.sequence_number()

    def read_clipboard_text(self) -> str | None:
        return clipboard.read_text()


def _state(modifiers: int) -> int:
    return sum(state for modifier, state in _MODIFIERS if modifiers & modifier)


def backend() -> X11Backend:
    return X11Backend()


NO_SHARED_KEY = ("Loot mode's key, Ctrl+Alt+C, is in use by another program: loot mode stays off.",
                 "Ctrl+Alt+C in use: loot off")


def hook() -> None:
    """None is needed: a taken key never reaches the game."""


def pressed_hotkey(event_type, message) -> None:
    """Never: `X11Backend.listen` reports the hotkeys."""


def window_in_front() -> None:
    """Not asked for: only the browser extension needs it, which isn't available here yet."""
