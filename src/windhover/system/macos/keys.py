"""The macOS calls behind HotkeyManager (macOS port): what ../windows/keys.py is on Windows.
System frameworks through stdlib ctypes (objc.py), no extra dependency.

Exactly these, nothing else:
- NSWorkspace.frontmostApplication, bundleIdentifier: which app is in front. Its bundle id
  only: a window's title would need the Screen Recording permission, so it is never asked for.
- NSRunningApplication.runningApplicationsWithBundleIdentifier: whether the game is open (the
  "isn't writing to Client.txt" note). The game's process is never opened or touched.
- NSApplication.keyWindow: whether one of our own windows has the keyboard (a number field was
  clicked). The game's app stays "in front" then, but a key we sent would come to us.
- RegisterEventHotKey / UnregisterEventHotKey (Carbon): bind one key combination while PoE2 is
  in front. macOS keeps that combination from the app in front by itself, so there is no
  keyboard hook here, no helper process and no Input Monitoring permission: no other key is
  ever seen.
- CGEventPost or CGEventPostToPid: the keys of one item copy (Ctrl+Option+C) or one chat
  command, only from a hotkey press (hotkeys/chat.py, hotkeys/copy.py, hotkeys/manager.py).
  macOS lets an app do this only with the player's permission (`PERMISSION`). Two checks:
  CGPreflightPostEventAccess is true when we may send keys to any app; since macOS 27.3 the
  permission can be for chosen apps only, and then that one is false, AXIsProcessTrusted is
  true, CGEventPost is dropped and only CGEventPostToPid to a chosen app arrives. So the keys
  then go to the game's process alone (NSRunningApplication.processIdentifier).
  CGRequestPostEventAccess asks for the permission, at most once per run, at a press that
  needed it (since 27.3 it shows no question and only lists the app in System Settings).
- CGEventSourceFlagsState, for Ctrl and Option only: whether the user still holds them at the
  moment the item copy is sent.
- The clipboard: only in hotkeys/clipboard.py.

"Ctrl" is the Control key and "Alt" the Option key. Command is in no hotkey of ours.
Keys are bound by their place on the keyboard, named after the US layout: on AZERTY a hotkey
on A is the key marked Q.
"""
import ctypes
import time
from collections.abc import Callable
from ctypes import (POINTER, Structure, byref, c_bool, c_double, c_int32, c_int64, c_long, c_uint16,
                    c_uint32, c_uint64, c_ulong, c_void_p)
from dataclasses import dataclass

from ... import APP_NAME
from ...hotkeys import clipboard
from ...hotkeys.chat import KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, VK_RETURN, KeyEvent
from ...hotkeys.copy import VK_CONTROL, VK_MENU
from ...hotkeys.own_input import MOD_ALT, MOD_CONTROL, MOD_SHIFT, OWN_INPUT_MARKER
from . import objc as macos

_LETTERS = {"A": 0, "B": 11, "C": 8, "D": 2, "E": 14, "F": 3, "G": 5, "H": 4, "I": 34, "J": 38,
            "K": 40, "L": 37, "M": 46, "N": 45, "O": 31, "P": 35, "Q": 12, "R": 15, "S": 1,
            "T": 17, "U": 32, "V": 9, "W": 13, "X": 7, "Y": 16, "Z": 6,
            "0": 29, "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28,
            "9": 25}
_F_KEYS = (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111, 105, 107, 113, 106, 64, 79,
           80, 90)
KEYCODES: dict[int, int] = {**{ord(name): code for name, code in _LETTERS.items()},
                            **{0x70 + i: code for i, code in enumerate(_F_KEYS)},
                            VK_RETURN: 36, VK_CONTROL: 59, VK_MENU: 58}
"""Windows' virtual key (what the rest of the package speaks) -> macOS' key code (Carbon's
kVK_…). F21-F24 don't exist on macOS."""
TEXT_KEYCODE = 0x6C
"""A key code no key has, for the chat command's characters: they carry their own text. With a
real key's code (0 is A) a chat that didn't open would let them trigger game keybinds
(hotkeys/chat.py)."""

FLAG_CONTROL, FLAG_OPTION = 0x40000, 0x80000
"""kCGEventFlagMaskControl, kCGEventFlagMaskAlternate."""
_LEFT = {FLAG_CONTROL: 0x01, FLAG_OPTION: 0x20}
"""The left key's own bit beside the general one, as the keyboard's events have it."""
_MODIFIERS = {VK_CONTROL: FLAG_CONTROL, VK_MENU: FLAG_OPTION}
_CARBON = ((MOD_CONTROL, 0x1000), (MOD_ALT, 0x0800), (MOD_SHIFT, 0x0200))

SETTLE_SECONDS = 0.02
"""After a modifier went down, and after Enter: the game reads its keys once a frame, so
what follows in the same instant can be missed."""
HOLD_SECONDS = 0.05
"""How long C and Enter stay down, for the same reason."""

PERMISSION = "System & App Protection Override (Accessibility before macOS 27)"
"""Where System Settings → Privacy & Security has it (27.0 to 27.2: Device Control and Data
Access)."""
NOT_ALLOWED = ("macOS blocked the copy key (nothing was sent to the game). Allow the app that runs "
               f"{APP_NAME} (your terminal, or Python) to control Path of Exile 2 in System "
               f"Settings → Privacy & Security → {PERMISSION}, then restart {APP_NAME}")
NOT_CHOSEN = ("If there was one: macOS lets this tool control chosen apps only. Check that Path of Exile "
              f"2 is one of them in System Settings → Privacy & Security → {PERMISSION}.")
"""Added to "No item under the mouse" then: macOS doesn't say which apps are chosen, and drops keys
for the others silently."""
ANY_APP, CHOSEN_APPS, NO_APP = "any app", "chosen apps only", "none"
"""MacApi.key_access: which apps macOS lets us send keys to."""


@dataclass(frozen=True, slots=True)
class Stroke:
    """One key going down or up, as macOS is asked to post it."""
    keycode: int
    down: bool
    flags: int = 0
    text: str = ""
    modifier: bool = False
    wait: float = 0.0
    """The pause after it."""


def _with_left(flags: int) -> int:
    return flags | sum(bit for flag, bit in _LEFT.items() if flags & flag)


def to_strokes(events: list[KeyEvent], held: tuple[bool, bool] = (False, False)) -> list[Stroke]:
    """The package's key events -> macOS' (same keys, same order). `held`: Ctrl and Option on
    the keyboard right now. On macOS each event says itself which modifiers are down: a C sent
    while the user holds Ctrl must carry Ctrl. A chat command's keys never carry any."""
    flags = (FLAG_CONTROL if held[0] else 0) | (FLAG_OPTION if held[1] else 0)
    out = []
    for e in events:
        down = not e.flags & KEYEVENTF_KEYUP
        if e.flags & KEYEVENTF_UNICODE:
            out.append(Stroke(TEXT_KEYCODE, down, text=chr(e.scan)))
        elif e.vk in _MODIFIERS:
            flags = flags | _MODIFIERS[e.vk] if down else flags & ~_MODIFIERS[e.vk]
            out.append(Stroke(KEYCODES[e.vk], down, _with_left(flags), modifier=True,
                              wait=SETTLE_SECONDS if down else 0.0))
        elif e.vk == VK_RETURN:
            out.append(Stroke(KEYCODES[e.vk], down, wait=HOLD_SECONDS if down else SETTLE_SECONDS))
        else:
            out.append(Stroke(KEYCODES[e.vk], down, _with_left(flags),
                              wait=HOLD_SECONDS if down else 0.0))
    return out


def carbon_modifiers(modifiers: int) -> int:
    """MOD_* flags -> RegisterEventHotKey's."""
    return sum(carbon for mod, carbon in _CARBON if modifiers & mod)


class _EventTypeSpec(Structure):
    _fields_ = [("eventClass", c_uint32), ("eventKind", c_uint32)]


class _EventHotKeyID(Structure):
    _fields_ = [("signature", c_uint32), ("id", c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(c_int32, c_void_p, c_void_p, c_void_p)
_KEYBOARD_EVENT, _HOTKEY_PRESSED = 0x6B657962, 5      # kEventClassKeyboard 'keyb', kEventHotKeyPressed
_DIRECT_OBJECT, _HOTKEY_ID = 0x2D2D2D2D, 0x686B6964   # kEventParamDirectObject, typeEventHotKeyID
_NOT_HANDLED = -9874                                  # eventNotHandledErr
_HID_STATE = 1             # kCGEventSourceStateHIDSystemState: the keyboard itself
_HID_TAP = 0               # kCGHIDEventTap: where the keyboard's own events come in
_FLAGS_CHANGED = 12        # kCGEventFlagsChanged: a modifier's event
_USER_DATA = 42            # kCGEventSourceUserData


class MacApi:
    """The real macOS calls (tests use a fake with the same methods)."""

    def __init__(self):
        cg, cf, carbon = (macos.framework(n) for n in ("CoreGraphics", "CoreFoundation", "Carbon"))
        cg.CGPreflightPostEventAccess.argtypes, cg.CGPreflightPostEventAccess.restype = (), c_bool
        cg.CGRequestPostEventAccess.argtypes, cg.CGRequestPostEventAccess.restype = (), c_bool
        cg.CGEventSourceFlagsState.argtypes = (c_int32,)
        cg.CGEventSourceFlagsState.restype = c_uint64
        cg.CGEventSourceCreate.argtypes, cg.CGEventSourceCreate.restype = (c_int32,), c_void_p
        cg.CGEventSourceSetLocalEventsSuppressionInterval.argtypes = (c_void_p, c_double)
        cg.CGEventSourceSetLocalEventsSuppressionInterval.restype = None
        cg.CGEventCreateKeyboardEvent.argtypes = (c_void_p, c_uint16, c_bool)
        cg.CGEventCreateKeyboardEvent.restype = c_void_p
        cg.CGEventSetType.argtypes, cg.CGEventSetType.restype = (c_void_p, c_uint32), None
        cg.CGEventSetFlags.argtypes, cg.CGEventSetFlags.restype = (c_void_p, c_uint64), None
        cg.CGEventSetIntegerValueField.argtypes = (c_void_p, c_uint32, c_int64)
        cg.CGEventSetIntegerValueField.restype = None
        cg.CGEventKeyboardSetUnicodeString.argtypes = (c_void_p, c_ulong, POINTER(c_uint16))
        cg.CGEventKeyboardSetUnicodeString.restype = None
        cg.CGEventPost.argtypes, cg.CGEventPost.restype = (c_uint32, c_void_p), None
        cg.CGEventPostToPid.argtypes, cg.CGEventPostToPid.restype = (c_int32, c_void_p), None
        services = macos.framework("ApplicationServices")
        services.AXIsProcessTrusted.argtypes, services.AXIsProcessTrusted.restype = (), c_bool
        self._services = services
        cf.CFRelease.argtypes, cf.CFRelease.restype = (c_void_p,), None
        carbon.GetApplicationEventTarget.argtypes = ()
        carbon.GetApplicationEventTarget.restype = c_void_p
        carbon.InstallEventHandler.argtypes = (c_void_p, _HANDLER, c_ulong, POINTER(_EventTypeSpec),
                                               c_void_p, POINTER(c_void_p))
        carbon.InstallEventHandler.restype = c_int32
        carbon.RemoveEventHandler.argtypes = (c_void_p,)
        carbon.RemoveEventHandler.restype = c_int32
        carbon.RegisterEventHotKey.argtypes = (c_uint32, c_uint32, _EventHotKeyID, c_void_p,
                                               c_uint32, POINTER(c_void_p))
        carbon.RegisterEventHotKey.restype = c_int32
        carbon.UnregisterEventHotKey.argtypes = (c_void_p,)
        carbon.UnregisterEventHotKey.restype = c_int32
        carbon.GetEventParameter.argtypes = (c_void_p, c_uint32, c_uint32, c_void_p, c_ulong,
                                             c_void_p, c_void_p)
        carbon.GetEventParameter.restype = c_int32
        self._cg, self._cf, self._carbon = cg, cf, carbon
        self._handler: tuple | None = None   # (our function, macOS' handle): kept alive

    # ---- apps and windows ----

    def frontmost_app(self) -> str | None:
        """The bundle id of the app in front."""
        with macos.pool():
            app = macos.send(macos.send(macos.cls("NSWorkspace"), "sharedWorkspace"),
                             "frontmostApplication")
            return macos.text_of(macos.send(app, "bundleIdentifier")) if app else None

    def frontmost_pid(self) -> int:
        """The process of the app in front, 0 when there is none."""
        with macos.pool():
            app = macos.send(macos.send(macos.cls("NSWorkspace"), "sharedWorkspace"),
                             "frontmostApplication")
            return macos.send(app, "processIdentifier", returns=c_int32) if app else 0

    def we_have_the_keyboard(self) -> bool:
        """One of this app's own windows gets the keys typed now."""
        with macos.pool():
            app = macos.send(macos.cls("NSApplication"), "sharedApplication")
            return bool(macos.send(app, "keyWindow"))

    def app_open(self, bundle_id: str) -> bool:
        with macos.pool():
            apps = macos.send(macos.cls("NSRunningApplication"),
                              "runningApplicationsWithBundleIdentifier:",
                              macos.nsstring(bundle_id), takes=(c_void_p,))
            return bool(apps) and macos.send(apps, "count", returns=c_long) > 0

    # ---- keys ----

    def key_access(self) -> str:
        """ANY_APP, CHOSEN_APPS (some app is chosen: macOS doesn't say here which) or NO_APP."""
        if self._cg.CGPreflightPostEventAccess():
            return ANY_APP
        return CHOSEN_APPS if self._services.AXIsProcessTrusted() else NO_APP

    def ask_to_post(self) -> None:
        """Asks macOS for the permission; it may show its own question."""
        self._cg.CGRequestPostEventAccess()

    def flags(self) -> int:
        return int(self._cg.CGEventSourceFlagsState(_HID_STATE))

    def post(self, stroke: Stroke, pid: int = 0) -> bool:
        """To the app in front, or to the process `pid` alone."""
        cg = self._cg
        source = cg.CGEventSourceCreate(_HID_STATE)
        if source:   # by default macOS drops the user's own input for a moment after ours
            cg.CGEventSourceSetLocalEventsSuppressionInterval(source, 0.0)
        event = cg.CGEventCreateKeyboardEvent(source, stroke.keycode, stroke.down)
        try:
            if not event:
                return False
            if stroke.modifier:
                cg.CGEventSetType(event, _FLAGS_CHANGED)
            if stroke.text:
                units = stroke.text.encode("utf-16-le")
                count = len(units) // 2
                cg.CGEventKeyboardSetUnicodeString(event, count,
                                                   (c_uint16 * count).from_buffer_copy(units))
            cg.CGEventSetFlags(event, stroke.flags)
            cg.CGEventSetIntegerValueField(event, _USER_DATA, OWN_INPUT_MARKER)
            if pid:
                cg.CGEventPostToPid(pid, event)
            else:
                cg.CGEventPost(_HID_TAP, event)
            return True
        finally:
            if event:
                self._cf.CFRelease(event)
            if source:
                self._cf.CFRelease(source)

    # ---- hotkeys ----

    def listen(self, pressed: Callable[[int], None]) -> bool:
        """`pressed(id)` at each press of a registered hotkey, on the main thread."""
        def handle(_call, event, _data) -> int:
            found = _EventHotKeyID()
            if (self._carbon.GetEventParameter(event, _DIRECT_OBJECT, _HOTKEY_ID, None,
                                               ctypes.sizeof(found), None, byref(found))
                    or found.signature != OWN_INPUT_MARKER):
                return _NOT_HANDLED
            pressed(found.id)
            return 0

        self.stop_listening()
        function, handle_ref = _HANDLER(handle), c_void_p()
        spec = _EventTypeSpec(_KEYBOARD_EVENT, _HOTKEY_PRESSED)
        if self._carbon.InstallEventHandler(self._carbon.GetApplicationEventTarget(), function, 1,
                                            byref(spec), None, byref(handle_ref)):
            return False
        self._handler = (function, handle_ref)
        return True

    def stop_listening(self) -> None:
        if self._handler is not None:
            self._carbon.RemoveEventHandler(self._handler[1])
            self._handler = None

    def register(self, hotkey_id: int, keycode: int, modifiers: int):
        """A handle for `unregister`, None when macOS refused the key."""
        ref = c_void_p()
        status = self._carbon.RegisterEventHotKey(
            keycode, modifiers, _EventHotKeyID(OWN_INPUT_MARKER, hotkey_id),
            self._carbon.GetApplicationEventTarget(), 0, byref(ref))
        return ref if status == 0 and ref.value else None

    def unregister(self, ref) -> None:
        self._carbon.UnregisterEventHotKey(ref)


class MacBackend:
    """HotkeyManager's backend on macOS (the methods of ../windows/keys.py Win32Backend).

    A window's "class" is its app's bundle id here and its title is always empty
    (hotkeys/game_window.py)."""

    send_refused = NOT_ALLOWED
    """Why a copy couldn't be sent (hotkeys/manager.py copy_item)."""

    def __init__(self, api: MacApi | None = None, pause: Callable[[float], None] = time.sleep):
        self.api = api if api is not None else MacApi()
        self.pause = pause
        self._keys: dict[int, tuple[object, int, int]] = {}   # id -> (handle, modifiers, vk)
        self._asked = False

    # ---- windows ----

    def foreground_window(self) -> tuple[str, str] | None:
        """("", bundle id) of the app in front; None when there is none, or when the keys go to
        one of our own windows."""
        if self.api.we_have_the_keyboard():
            return None
        bundle_id = self.api.frontmost_app()
        return ("", bundle_id) if bundle_id else None

    def find_window(self, window_class: str, title: str) -> bool:
        return self.api.app_open(window_class)

    # ---- hotkeys ----

    def listen(self, on_hotkey: Callable[[int, int, int], object] | None) -> None:
        """on_hotkey(id, vk, modifiers) at each press of a registered hotkey (HotkeyBridge:
        Windows sends a WM_HOTKEY message instead); None stops it."""
        if on_hotkey is None:
            self.api.stop_listening()
            return

        def pressed(hotkey_id: int) -> None:
            if hotkey_id in self._keys:
                _, modifiers, vk = self._keys[hotkey_id]
                on_hotkey(hotkey_id, vk, modifiers)
        if not self.api.listen(pressed):
            raise OSError("macOS refused the hotkeys")

    def register_hotkey(self, hotkey_id: int, modifiers: int, vk: int) -> bool:
        modifiers &= MOD_CONTROL | MOD_ALT | MOD_SHIFT   # MOD_NOREPEAT: macOS never repeats one
        if vk not in KEYCODES:
            return False
        self.unregister_hotkey(hotkey_id)
        ref = self.api.register(hotkey_id, KEYCODES[vk], carbon_modifiers(modifiers))
        if ref is None:
            return False
        self._keys[hotkey_id] = (ref, modifiers, vk)
        return True

    def unregister_hotkey(self, hotkey_id: int) -> None:
        entry = self._keys.pop(hotkey_id, None)
        if entry is not None:
            self.api.unregister(entry[0])

    # ---- keys to the game ----

    def send_inputs(self, events: list[KeyEvent]) -> int:
        """The events of one copy or one chat command, in order; how many were sent. 0 without
        the permission: macOS would drop them silently. With it for chosen apps only they go to
        the process in front, which HotkeyManager has just found to be the game."""
        access = self.api.key_access()
        pid = self.api.frontmost_pid() if access == CHOSEN_APPS else 0
        if access == NO_APP or (access == CHOSEN_APPS and not pid):
            if not self._asked:
                self._asked = True
                self.api.ask_to_post()
            return 0
        sent = 0
        for stroke in to_strokes(events, self.modifiers_held()):
            sent += bool(self.api.post(stroke, pid))
            if stroke.wait:
                self.pause(stroke.wait)
        return sent

    def nothing_copied_hint(self) -> str:
        """What else than "no item" a copy that brought nothing can mean, or ""."""
        return NOT_CHOSEN if self.api.key_access() == CHOSEN_APPS else ""

    def modifiers_held(self) -> tuple[bool, bool]:
        """(Ctrl held, Option held) on the keyboard right now."""
        flags = self.api.flags()
        return bool(flags & FLAG_CONTROL), bool(flags & FLAG_OPTION)

    # ---- the clipboard (hotkeys/clipboard.py) ----

    def clipboard_sequence(self) -> int:
        return clipboard.sequence_number()

    def read_clipboard_text(self) -> str | None:
        return clipboard.read_text()


def backend() -> MacBackend:
    return MacBackend()


NO_SHARED_KEY = ("Loot mode isn't available on macOS yet: its key is the game's own Ctrl+Alt+C, "
                 "which macOS would keep from the game.", "Not on macOS yet: loot off")


def hook() -> None:
    """None is needed: macOS keeps a registered key from the app in front by itself."""


def pressed_hotkey(event_type, message) -> None:
    """Never: `MacBackend.listen` reports the hotkeys."""


def window_in_front() -> None:
    """Not asked for: a window's place would need the Screen Recording permission."""
