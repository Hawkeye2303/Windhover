"""Hotkeys that exist only while PoE2 is the window in front (CLAUDE.md sections 1 and 3).

- Each hotkey has one fixed action from ACTIONS and performs at most one game action.
- Keys are registered with Windows only while the game window is in front, and
  unregistered as soon as another window is, so other apps keep their keys.
- An action runs only from a real key press: the keyboard hook helper's "hit" for that
  hotkey (system/windows/keyboard_hook.py; it swallows the key so the game never sees it), or a
  WM_HOTKEY message when the hook isn't there. Only if the game is still in front at that
  moment, and at most once per DEBOUNCE_SECONDS. The hook swallows only keys Windows
  let us register (a key another app owns is left alone).
- Nothing else in the app can trigger an action: log handling never imports this package.
- Actions: "hideout" sends the chat command /hideout (typed, or in the backend's own way where typing
  isn't safe: `send_command`); "price_check" and "build_compare"
  each send one Ctrl+Alt+C (the game's advanced item copy). The clipboard is then read once
  for that press (hotkeys/clipboard.py through the app's one CopyWaiter, started through
  on_action), never by anything else; the text goes to the window of that press.
  "toggle_overlay" sends nothing to the game: the app shows/hides its overlay.
  "regex_picker" sends nothing to the game either: the app opens its picker wheel (a
  click there writes the clipboard; nothing is ever pasted or typed into the game).
  "exchange" sends nothing to the game either: the app opens its currency exchange window
  (no clipboard; the latest exchange hour is downloaded only if it isn't saved yet).
  (v0.79.22: "compare_clipboard", Ctrl+Alt+V, was removed: Ctrl+Alt+B's clipboard fallback
  compares an item copied elsewhere.)
  "loot_copy" (v0.51.0, loot mode, docs/loot.md) sends the same one Ctrl+Alt+C as the price
  check and the app reads the clipboard once for it. It is an *optional* key: it exists
  in the table but is given to the keyboard hook only while the app enables it, i.e. while
  loot mode is on (`set_enabled`). Its key is the game's own Ctrl+Alt+C: outside loot mode
  nothing of this tool hooks it, so the game alone gets it, exactly as before.
- **Our own keystrokes never trigger a hotkey of ours** (v0.51.7, the maintainer's bug report of
  2026-12-09). RegisterHotKey also takes *injected* input: with loot mode's Ctrl+Alt+C
  registered, the C of our own item copy (for Ctrl+Alt+D, B or the loot key) came back to
  us as a WM_HOTKEY and never reached the game ("Nothing copied"). So a hotkey whose key is
  one this tool sends itself (SENT_VKS: C, Enter, Ctrl, Alt) is **never registered with
  Windows**: it is caught only by the keyboard hook, which ignores injected events and those
  carrying our marker (system/windows/keyboard_hook.py). Without the hook such a key doesn't work
  (`set_enabled` says so) rather than catch our own copy.
"""
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .chat import VK_RETURN, KeyEvent, send_chat_command
from .clipboard import CopyStarted
from . import copy as copy_mod
from .copy import VK_C, VK_CONTROL, VK_MENU, item_copy_batches
from .game_window import GameWindowMatcher
from .own_input import MOD_ALT, MOD_CONTROL, MOD_SHIFT

MOD_NOREPEAT = 0x4000
_MODIFIERS = {"ctrl": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT}
DEBOUNCE_SECONDS = 1.0
_PROBE_ID = 0xBFFF   # spare id for is_key_free (app hotkey ids must be 0x0000-0xBFFF)
HIDEOUT_COMMAND = "/hideout"
SENT_VKS = frozenset({VK_C, VK_CONTROL, VK_MENU, VK_RETURN})
"""Virtual keys this tool itself sends to the game (the item copy's Ctrl, Alt and C; the
chat command's Enter; its text goes as VK_PACKET, which no binding can name). A hotkey on
one of them is hook-only: never registered with Windows (v0.51.7, module docstring)."""


class Backend(Protocol):
    """What system.keys.backend() gives. More only where a system needs them: `listen(callback)`
    (hotkeys/qt_bridge.py), `hotkeys_off`, why it has no hotkeys yet, `not_offered`, {action: why}
    for those it can't do safely, `send_command(command)`, its own way to send a chat command, and
    `action_notes`, {action: what the player should know about it here}."""
    def foreground_window(self) -> tuple[str, str] | None: ...
    def find_window(self, window_class: str, title: str) -> bool: ...
    def register_hotkey(self, hotkey_id: int, modifiers: int, vk: int) -> bool: ...
    def unregister_hotkey(self, hotkey_id: int) -> None: ...
    def send_inputs(self, events: list[KeyEvent]) -> int: ...
    def modifiers_held(self) -> tuple[bool, bool] | None: ...
    def clipboard_sequence(self) -> int: ...
    def read_clipboard_text(self) -> str | None: ...


@dataclass(frozen=True)
class Hotkey:
    text: str        # as written in settings, e.g. "F5" or "Ctrl+Alt+D"
    modifiers: int   # MOD_* flags (without MOD_NOREPEAT)
    vk: int


SEND_REFUSED = "Windows refused the copy key (nothing was sent to the game)"


def copy_item(backend: Backend, key: Hotkey) -> CopyStarted:
    """One advanced item copy (Ctrl+Alt+C). Notes the clipboard's sequence number first
    (a counter, not the content) so the price check can tell when the copy has arrived.

    Ctrl and Alt are pressed only if the user doesn't hold them *now* (v0.76.12: read from
    the keyboard right before the send; a quick tap is often released by then). A backend
    that can't tell (None, or a test stand-in without it) keeps the hotkey's own modifiers
    as held.
    Always returns a CopyStarted, so the press always ends in the window with a reason: a
    send Windows refused carries `error` and is read as nothing (v0.76.12).
    The modifiers the app pressed are released `copy.RELEASE_SECONDS` after C, in a second
    SendInput (1.0.0.41: the game missed a release sent together with its press, and kept
    Alt "held"); the wait blocks this thread only for that moment (the keyboard hook runs in
    its own process, so no key waits for it)."""
    before = backend.clipboard_sequence()
    read_held = getattr(backend, "modifiers_held", None)
    held = read_held() if read_held is not None else None
    ctrl, alt = held if held is not None else (bool(key.modifiers & MOD_CONTROL),
                                               bool(key.modifiers & MOD_ALT))
    press, release = item_copy_batches(ctrl_held=ctrl, alt_held=alt)
    pause = copy_mod.RELEASE_SECONDS
    if pause <= 0:   # the test switch's "at once": one SendInput, as up to 1.0.0.40
        press, release = press + release, []
    sent = backend.send_inputs(press)
    if release and sent:   # whatever went down comes up again, also after a short send
        getattr(backend, "pause", time.sleep)(pause)
        backend.send_inputs(release)
    if sent != len(press):
        return CopyStarted(before, error=getattr(backend, "send_refused", SEND_REFUSED))
    return CopyStarted(before)


def go_to_hideout(backend: Backend, key: Hotkey) -> bool:
    """The one chat command, in the backend's own way if it has one."""
    own = getattr(backend, "send_command", None)
    return own(HIDEOUT_COMMAND) if own is not None else send_chat_command(backend, HIDEOUT_COMMAND)


# The fixed function of each hotkey. Each performs at most one game action.
ACTIONS: dict[str, Callable[[Backend, Hotkey], object]] = {
    "hideout": go_to_hideout,
    "price_check": copy_item,
    # The same one copy; the app compares the item with the user's PoB build (no network).
    "build_compare": copy_item,
    # No game action at all: the app shows/hides its own overlay (on_action).
    "toggle_overlay": lambda backend, key: True,
    # No game action: the app opens or closes its regex picker (on_action).
    "regex_picker": lambda backend, key: True,
    # No game action: the app opens or closes its currency exchange window (on_action).
    "exchange": lambda backend, key: True,
    # Loot mode only (v0.51.0): the same one copy; the app logs the item to the loot run.
    "loot_copy": copy_item,
}
LOOT_KEY = "Ctrl+Alt+C"
"""Loot mode's key: the game's own advanced copy (the user's choice, 2026-12-09). Fixed,
not rebindable; hooked only while loot mode is on, never registered with Windows."""


def parse_hotkey(text: str) -> Hotkey:
    """'F5', 'Ctrl+Alt+D', 'Shift+7' -> Hotkey. Supports F1-F24, A-Z and 0-9."""
    *mods, key = [part.strip() for part in text.split("+")]
    modifiers = 0
    for mod in mods:
        if mod.lower() not in _MODIFIERS:
            raise ValueError(f"unknown modifier {mod!r} in hotkey {text!r}")
        modifiers |= _MODIFIERS[mod.lower()]
    upper = key.upper()
    if len(upper) == 1 and (upper.isascii() and upper.isalnum()):
        vk = ord(upper)                                  # VK codes of A-Z / 0-9 are their ASCII
    elif upper.startswith("F") and upper[1:].isdigit() and 1 <= int(upper[1:]) <= 24:
        vk = 0x70 + int(upper[1:]) - 1                   # VK_F1 = 0x70
    else:
        raise ValueError(f"unsupported key {key!r} in hotkey {text!r}")
    return Hotkey(text, modifiers, vk)


class KeyHook(Protocol):
    def set_keys(self, keys: dict[str, tuple[int, int]] | None) -> None: ...


class HotkeyManager:
    def __init__(self, backend: Backend, matcher: GameWindowMatcher, bindings: dict[str, str],
                 clock: Callable[[], float] = time.monotonic,
                 on_action: Callable[[str, object], None] | None = None,
                 hook: KeyHook | None = None, optional: dict[str, str] | None = None):
        """on_action(action, result) is called after an action ran (e.g. with the
        CopyStarted of a price check, so the UI can wait for the copied text).
        hook: the keyboard hook helper, told which keys to swallow while the game is in front.
        optional: keys that exist but are registered only while enabled (`set_enabled`;
        loot mode's Ctrl+Alt+C). Their ids follow the others', so no other id moves."""
        optional = dict(optional or {})
        unknown = (set(bindings) | set(optional)) - set(ACTIONS)
        if unknown:
            raise ValueError(f"no such hotkey action: {sorted(unknown)}")
        self.backend = backend
        self.matcher = matcher
        self._clock = clock
        self.on_action = on_action
        self.hook = hook
        self.off = getattr(backend, "hotkeys_off", "")
        """Why this system has no hotkeys (system/missing.py), "" when it has: then none is
        registered, and only the window in front is looked at."""
        self.not_offered: dict[str, str] = dict(getattr(backend, "not_offered", {}))
        """{action: why} this system can't do: such a hotkey doesn't exist here, so the game gets its
        key (1.0.19.3)."""
        bindings = {a: key for a, key in bindings.items() if a not in self.not_offered}
        optional = {a: key for a, key in optional.items() if a not in self.not_offered}
        # hotkey id (1, 2, ...) -> (action name, key)
        self._hotkeys = {i: (action, parse_hotkey(key))
                         for i, (action, key) in enumerate(sorted(bindings.items()), start=1)}
        first = len(self._hotkeys) + 1
        for i, (action, key) in enumerate(sorted(optional.items()), start=first):
            self._hotkeys[i] = (action, parse_hotkey(key))
        self._optional = {i for i in range(first, first + len(optional))}
        self._hook_only = {i for i, (_, key) in self._hotkeys.items()
                           if key.vk in SENT_VKS and not getattr(backend, "own_keys_pass", False)}
        """Keys we send ourselves: caught by the keyboard hook only (SENT_VKS), unless the backend
        can register them and still let our own through to the game (`own_keys_pass`)."""
        self._enabled: set[int] = set()
        self._registered: set[int] = set()
        self._hooked: set[int] = set()
        """Hook-only keys active right now (the game in front; optional ones enabled)."""
        self._failed: set[int] = set()
        self.last_failed: list[str] = []   # keys Windows refused at the last registration
        self._last_run: dict[int, float] = {}
        self.on_own_press = None
        """Called at each press of one of our keys, also one that comes too soon to run
        (1.0.15.49: the Runeshape prices tell it from any other press)."""
        self.game_focused = False
        self.on_focus: Callable[[bool], None] | None = None
        """Told when the game comes to or leaves the front (1.0.0.44: the Yule theme's moving
        decorations stop while it is in front)."""

    def game_window_open(self) -> bool | None:
        """Is the PoE2 window open (in front or not)? By its title and class only, like the
        focus check; None when the backend can't tell (v0.46.12)."""
        find = getattr(self.backend, "find_window", None)
        if find is None:
            return None
        return (any(find(c, t) for c in sorted(self.matcher.classes)
                    for t in sorted(self.matcher.titles))
                or any(find(b, "") for b in sorted(self.matcher.bundle_ids)))

    # ---- called by the Qt bridge ----

    def update_focus(self) -> None:
        """Poll which window is in front; register keys while it's the game, else unregister."""
        focused = self.matcher.matches(self.backend.foreground_window())
        if focused == self.game_focused:
            return
        self.game_focused = focused
        if focused:
            self._register_all()
        else:
            self._unregister_all()
        if self.hook is not None:
            self.hook.set_keys(self.hook_keys() if focused else None)
        if self.on_focus is not None:
            self.on_focus(focused)

    def set_enabled(self, action: str, on: bool) -> bool:
        """Turn an optional key on or off (loot mode). While the game is in front it is
        taken (and the hook told) at once, or released at once; otherwise it is taken the
        next time the game comes to the front. True if it could be taken (or it was turned
        off): a hook-only key (loot mode's Ctrl+Alt+C) needs the keyboard hook."""
        if action in self.not_offered:
            return not on
        ids = [i for i in self._optional if self._hotkeys[i][0] == action]
        if not ids:
            raise ValueError(f"no optional hotkey {action!r}")
        if self.off and on:
            return False
        hotkey_id = ids[0]
        ok = True
        if on:
            if hotkey_id in self._hook_only and self.hook is None:
                return False   # never registered with Windows: it would catch our own copy
            self._enabled.add(hotkey_id)
            if self.game_focused and hotkey_id not in self._active():
                ok = self._register(hotkey_id)
                self.last_failed = [self._hotkeys[i][1].text for i in sorted(self._failed)]
        else:
            self._enabled.discard(hotkey_id)
            self._failed.discard(hotkey_id)
            self._hooked.discard(hotkey_id)
            if hotkey_id in self._registered:
                self.backend.unregister_hotkey(hotkey_id)
                self._registered.discard(hotkey_id)
            self.last_failed = [self._hotkeys[i][1].text for i in sorted(self._failed)]
        if self.game_focused and self.hook is not None:
            self.hook.set_keys(self.hook_keys())
        return ok

    def enabled(self, action: str) -> bool:
        return any(self._hotkeys[i][0] == action for i in self._enabled)

    def hook_keys(self) -> dict[str, tuple[int, int]]:
        """{action: (modifiers, vk)} of the hotkeys active right now (registered with
        Windows, or hook-only): the only keys the keyboard hook may swallow."""
        return {self._hotkeys[i][0]: (self._hotkeys[i][1].modifiers, self._hotkeys[i][1].vk)
                for i in sorted(self._active())}

    def _active(self) -> set[int]:
        return self._registered | self._hooked

    def on_hotkey(self, hotkey_id: int, vk: int, modifiers: int) -> bool:
        """A WM_HOTKEY message arrived. Runs the hotkey's one action; True if it ran.
        Only for keys registered with Windows: a hook-only key never has a WM_HOTKEY."""
        entry = self._hotkeys.get(hotkey_id)
        if entry is None or hotkey_id not in self._registered:
            return False
        _, key = entry
        if (vk, modifiers & ~MOD_NOREPEAT) != (key.vk, key.modifiers):
            return False
        self._own_press()
        return self._run(hotkey_id)

    def on_hook_hit(self, action: str) -> bool:
        """The keyboard hook swallowed a real press of `action`'s key. Same path as WM_HOTKEY."""
        active = self._active()
        for hotkey_id, (name, _) in self._hotkeys.items():
            if name == action and hotkey_id in active:
                self._own_press()
                return self._run(hotkey_id)
        return False

    def _own_press(self) -> None:
        if self.on_own_press is not None:
            self.on_own_press()

    def _run(self, hotkey_id: int) -> bool:
        action, key = self._hotkeys[hotkey_id]
        # Re-check right before acting: never send input to any other window.
        if not self.matcher.matches(self.backend.foreground_window()):
            return False
        now = self._clock()
        last = self._last_run.get(hotkey_id)
        if last is not None and now - last < DEBOUNCE_SECONDS:
            return False
        self._last_run[hotkey_id] = now
        result = ACTIONS[action](self.backend, key)
        if result and self.on_action is not None:
            self.on_action(action, result)
        return bool(result)

    def shutdown(self) -> None:
        self._unregister_all()
        self.game_focused = False
        if self.hook is not None:
            self.hook.set_keys(None)

    def is_key_free(self, text: str) -> bool:
        """Ask Windows whether another app already owns this key: register it briefly
        under a spare id and release it at once. Keys this manager holds count as free."""
        key = parse_hotkey(text)
        if self.off or any((k.modifiers, k.vk) == (key.modifiers, key.vk) for _, k in self._hotkeys.values()):
            return True
        if not self.backend.register_hotkey(_PROBE_ID, key.modifiers | MOD_NOREPEAT, key.vk):
            return False
        self.backend.unregister_hotkey(_PROBE_ID)
        return True

    # ---- state for the overlay ----

    @property
    def error(self) -> str:
        """Problem to show on the overlay while the game is in front, else ''."""
        if self.game_focused and self._failed:
            return f"{', '.join(self.last_failed)} in use by another app"
        return ""

    def describe(self) -> str:
        """Hotkey state in words, for the main window."""
        if self.game_focused and not self._failed:
            return "Active (Path of Exile 2 is in front)."
        if self.last_failed:
            return (f"{', '.join(self.last_failed)} was refused by Windows the last time the game "
                    "was in front: another app uses it. Choose another key.")
        return "Ready: active whenever Path of Exile 2 is the window in front."

    # ---- internals ----

    def _register_all(self) -> None:
        self._failed.clear()
        for hotkey_id in self._hotkeys if not self.off else ():
            if hotkey_id in self._optional and hotkey_id not in self._enabled:
                continue   # loot mode's key only while loot mode is on
            self._register(hotkey_id)
        self.last_failed = [self._hotkeys[i][1].text for i in sorted(self._failed)]

    def _register(self, hotkey_id: int) -> bool:
        key = self._hotkeys[hotkey_id][1]
        if hotkey_id in self._hook_only:
            # never RegisterHotKey: Windows would hand our own injected copy back to us
            if self.hook is None:
                return False
            self._hooked.add(hotkey_id)
            return True
        if self.backend.register_hotkey(hotkey_id, key.modifiers | MOD_NOREPEAT, key.vk):
            self._registered.add(hotkey_id)
            return True
        self._failed.add(hotkey_id)
        return False

    def _unregister_all(self) -> None:
        for hotkey_id in sorted(self._registered):
            self.backend.unregister_hotkey(hotkey_id)
        self._registered.clear()
        self._hooked.clear()
        self._failed.clear()
