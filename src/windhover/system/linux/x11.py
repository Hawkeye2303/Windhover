"""The one connection to the X server that Linux' parts share, through stdlib ctypes (libX11, libXtst,
libXfixes, libXi). It only carries out what a part asks for; the rules are the shared code's
(docs/rules.md). Used on the app's thread alone, opened at its first use.

A game under Proton is an X11 window, also in a Wayland session. There X11 is only a guest: whether keys
can be taken and sent this way depends on the desktop and nobody has tried it, so the hotkeys are off
(`wayland`) and the app says so.
"""
import ctypes
import logging
import os
import select
from ctypes import POINTER, Structure, Union, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal

log = logging.getLogger("windhover.x11")

SHIFT, LOCK, CONTROL, ALT, NUM_LOCK = 1, 2, 4, 8, 16
"""An event's modifiers (Alt is Mod1, Num Lock Mod2 on every usual layout)."""
KEY_PRESS, KEY_RELEASE = 2, 3
_SELECTION_NOTIFY, _CLIENT_MESSAGE = 31, 33
_MAPPING_NOTIFY, _GENERIC_EVENT = 34, 35
_RAW_KEY_PRESS, _RAW_KEY_RELEASE, _RAW_BUTTON_PRESS = 13, 14, 15
_ALL_MASTER_DEVICES = 1
_PROPERTY_CHANGE = 1 << 22
_Z_PIXMAP, _ALL_PLANES, _ANY_TYPE = 2, c_ulong(-1).value, 0
_REVERT_TO_POINTER_ROOT = 1
_CORE_KEYBOARD, _GROUP_SHIFT = 0x100, 13
_LOCKS = (0, LOCK, NUM_LOCK, LOCK | NUM_LOCK)
"""Caps Lock and Num Lock count as modifiers: a combination is taken with and without them."""
_WHEEL = (4, 5, 6, 7)


class _Key(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("root", c_ulong), ("subwindow", c_ulong), ("time", c_ulong),
                ("x", c_int), ("y", c_int), ("x_root", c_int), ("y_root", c_int),
                ("state", c_uint), ("keycode", c_uint), ("same_screen", c_int)]


class _Selection(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("requestor", c_ulong), ("selection", c_ulong), ("target", c_ulong),
                ("property", c_ulong), ("time", c_ulong)]


class _Client(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("message_type", c_ulong), ("format", c_int), ("data", c_long * 5)]


class _Cookie(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("extension", c_int), ("evtype", c_int), ("cookie", c_uint), ("data", c_void_p)]


class _Event(Union):
    _fields_ = [("type", c_int), ("key", _Key), ("selection", _Selection),
                ("client", _Client), ("cookie", _Cookie), ("pad", c_long * 24)]


class _Raw(Structure):
    """The start of XIRawEvent: only which key or button it was is used."""
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("extension", c_int), ("evtype", c_int), ("time", c_ulong), ("deviceid", c_int),
                ("sourceid", c_int), ("detail", c_int)]


class _Error(Structure):
    _fields_ = [("type", c_int), ("display", c_void_p), ("resource", c_ulong), ("serial", c_ulong),
                ("error_code", ctypes.c_ubyte), ("request_code", ctypes.c_ubyte),
                ("minor_code", ctypes.c_ubyte)]


class _Mask(Structure):
    _fields_ = [("deviceid", c_int), ("mask_len", c_int), ("mask", c_char_p)]


class _ClassHint(Structure):
    _fields_ = [("name", c_void_p), ("cls", c_void_p)]


class _Image(Structure):
    """The start of XImage."""
    _fields_ = [("width", c_int), ("height", c_int), ("xoffset", c_int), ("format", c_int),
                ("data", c_void_p), ("byte_order", c_int), ("bitmap_unit", c_int),
                ("bitmap_bit_order", c_int), ("bitmap_pad", c_int), ("depth", c_int),
                ("bytes_per_line", c_int), ("bits_per_pixel", c_int)]


_ERROR_HANDLER = ctypes.CFUNCTYPE(c_int, c_void_p, POINTER(_Error))
_D, _W, _P = c_void_p, c_ulong, c_void_p
_CALLS = {   # name: (its answer, its arguments); what isn't here takes the display and gives an int
    "XOpenDisplay": (_D, c_char_p), "XDefaultRootWindow": (_W, _D),
    "XSetErrorHandler": (_P, _P), "XInternAtom": (c_ulong, _D, c_char_p, c_int),
    "XGetWindowProperty": (c_int, _D, _W, c_ulong, c_long, c_long, c_int, c_ulong, _P, _P, _P, _P, _P),
    "XChangeProperty": (c_int, _D, _W, c_ulong, c_ulong, c_int, c_int, _P, c_int),
    "XDeleteProperty": (c_int, _D, _W, c_ulong), "XFree": (c_int, _P),
    "XGetClassHint": (c_int, _D, _W, _P),
    "XGetGeometry": (c_int, _D, _W, _P, _P, _P, _P, _P, _P, _P),
    "XTranslateCoordinates": (c_int, _D, _W, _W, c_int, c_int, _P, _P, _P),
    "XGetInputFocus": (c_int, _D, _P, _P), "XSetInputFocus": (c_int, _D, _W, c_int, c_ulong),
    "XQueryPointer": (c_int, _D, _W, _P, _P, _P, _P, _P, _P, _P),
    "XCreateSimpleWindow": (_W, _D, _W, c_int, c_int, c_uint, c_uint, c_uint, c_ulong, c_ulong),
    "XSelectInput": (c_int, _D, _W, c_long), "XNextEvent": (c_int, _D, _P),
    "XSync": (c_int, _D, c_int),
    "XGetEventData": (c_int, _D, _P), "XFreeEventData": (None, _D, _P),
    "XRefreshKeyboardMapping": (c_int, _P),
    "XGrabKey": (c_int, _D, c_int, c_uint, _W, c_int, c_int, c_int),
    "XUngrabKey": (c_int, _D, c_int, c_uint, _W), "XUngrabKeyboard": (c_int, _D, c_ulong),
    "XQueryKeymap": (c_int, _D, c_char_p), "XKeysymToKeycode": (ctypes.c_ubyte, _D, c_ulong),
    "XkbGetState": (c_int, _D, c_uint, _P),
    "XkbLookupKeySym": (c_int, _D, ctypes.c_ubyte, c_uint, _P, _P),
    "XDisplayKeycodes": (c_int, _D, _P, _P),
    "XQueryTree": (c_int, _D, _W, _P, _P, _P, _P),
    "XConvertSelection": (c_int, _D, c_ulong, c_ulong, c_ulong, _W, c_ulong),
    "XGetSelectionOwner": (c_ulong, _D, c_ulong),
    "XSendEvent": (c_int, _D, _W, c_int, c_long, _P),
    "XQueryExtension": (c_int, _D, c_char_p, _P, _P, _P),
    "XGetImage": (POINTER(_Image), _D, _W, c_int, c_int, c_uint, c_uint, c_ulong, c_int),
    "XDestroyImage": (c_int, _P),
    "XTestFakeKeyEvent": (c_int, _D, c_uint, c_int, c_ulong),
    "XFixesQueryExtension": (c_int, _D, _P, _P),
    "XFixesSelectSelectionInput": (None, _D, _W, c_ulong, c_ulong),
    "XIQueryVersion": (c_int, _D, _P, _P), "XISelectEvents": (c_int, _D, _W, _P, c_int),
}
_LIBRARIES = ("libX11.so.6", "libXtst.so.6", "libXfixes.so.3", "libXi.so.6")


def _load() -> dict:
    libraries = [ctypes.CDLL(name) for name in _LIBRARIES]
    calls = {}
    for name in (*_CALLS, "XPending", "XConnectionNumber"):
        call = next(getattr(lib, name) for lib in libraries if hasattr(lib, name))
        call.restype, *takes = _CALLS.get(name, (c_int, _D))
        call.argtypes = takes
        calls[name] = call
    return calls


class X11(QObject):
    """The calls the parts are made of. Windows, keys and atoms are the X server's numbers."""
    key_pressed = Signal(int, int)
    """A combination taken with `grab`: (keycode, its modifiers without the locks)."""
    left_pressed = Signal(int, int)
    """While `watch_left` is on: a left press anywhere, at (x, y) on the screen."""
    any_pressed = Signal(int, bool, bool)
    """While `watch_all` is on: (keycode, 0 for a mouse button; down; sent by us)."""
    _shared: "X11 | None" = None

    @classmethod
    def shared(cls) -> "X11":
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def __init__(self):
        super().__init__()
        calls = _load()
        self.d = calls["XOpenDisplay"](None)
        if not self.d:
            raise OSError("no connection to the X server")
        self._calls = calls
        self._errors = 0
        self._handler = _ERROR_HANDLER(self._on_error)   # Xlib's own ends the program
        before = calls["XSetErrorHandler"](self._handler)
        self._before = _ERROR_HANDLER(before) if before else None
        self.root = self.x("XDefaultRootWindow")
        self._atoms: dict[str, int] = {}
        opcode, event, error = c_int(), c_int(), c_int()
        self._xi = opcode.value if self.x("XQueryExtension", b"XInputExtension", byref(opcode),
                                          byref(event), byref(error)) else -1
        self.wayland = bool(self.x("XQueryExtension", b"XWAYLAND", byref(opcode), byref(event),
                                   byref(error))) or os.environ.get("XDG_SESSION_TYPE") == "wayland"
        """The X server is a Wayland session's (one older than 23.1 doesn't say so itself)."""
        major, minor = c_int(2), c_int(2)   # 2.1: also told while the game holds the mouse
        self.x("XIQueryVersion", byref(major), byref(minor))
        self._fixes = event.value if self.x("XFixesQueryExtension", byref(event),
                                            byref(error)) else -1
        self.window = self.x("XCreateSimpleWindow", self.root, -1, -1, 1, 1, 0, 0, 0)
        """Ours, never shown: it asks for the clipboard's text."""
        self.x("XSelectInput", self.window, _PROPERTY_CHANGE)
        self._left = self._all = False
        self._sent: list[tuple[bool, int]] = []
        """Keys of ours whose raw copy hasn't come yet, only while `watch_all` is on."""
        self.copies = 0
        self._answer: int | None = None
        self.flush()
        self._notifier = QSocketNotifier(self.x("XConnectionNumber"), QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self.read_events)
        # An answer to a call of ours can bring events along without waking the notifier.
        self._late = QTimer(self, singleShot=True, interval=0)
        self._late.timeout.connect(self.read_events)

    def x(self, name: str, *args):
        return self._calls[name](self.d, *args)

    def _on_error(self, display, error) -> int:
        if display != self.d:
            return self._before(display, error) if self._before else 0
        self._errors += 1   # a window that closed meanwhile, a key another program has
        return 0

    def _refused(self, call) -> bool:
        """Whether the X server answered `call()` with an error."""
        self.x("XSync", 0)
        before = self._errors
        call()
        self.x("XSync", 0)
        return self._errors != before

    def flush(self) -> None:
        self.x("XSync", 0)
        if hasattr(self, "_late"):
            self._late.start()

    def atom(self, name: str) -> int:
        if name not in self._atoms:
            self._atoms[name] = self.x("XInternAtom", name.encode(), 0)
        return self._atoms[name]

    # ---- events ----

    def read_events(self) -> None:
        event = _Event()
        while self.x("XPending"):
            self.x("XNextEvent", byref(event))
            kind = event.type
            if kind == KEY_PRESS:
                self.key_pressed.emit(event.key.keycode, event.key.state & (SHIFT | CONTROL | ALT))
            elif kind == _GENERIC_EVENT and event.cookie.extension == self._xi:
                if self.x("XGetEventData", byref(event)):
                    raw = _Raw.from_address(event.cookie.data)
                    evtype, detail = raw.evtype, raw.detail
                    self.x("XFreeEventData", byref(event))
                    self.raw(evtype, detail)
            elif kind == _SELECTION_NOTIFY:
                self._answer = event.selection.property
            elif kind == self._fixes:
                self.copies += 1
            elif kind == _MAPPING_NOTIFY:
                self._calls["XRefreshKeyboardMapping"](byref(event))

    def raw(self, kind: int, detail: int) -> None:
        if kind == _RAW_BUTTON_PRESS:
            if detail == 1 and self._left:
                self.left_pressed.emit(*self.pointer())
            if self._all and detail not in _WHEEL:
                self.any_pressed.emit(0, True, False)
        elif self._all:
            key = (kind == _RAW_KEY_PRESS, detail)
            ours = key in self._sent
            if ours:
                self._sent.remove(key)
            self.any_pressed.emit(detail, key[0], ours)

    def watch_left(self, on: bool) -> bool:
        self._left = on
        return self._select()

    def watch_all(self, on: bool) -> bool:
        self._all = on
        self._sent.clear()
        return self._select()

    def _select(self) -> bool:
        kinds = (_RAW_BUTTON_PRESS,) if self._left or self._all else ()
        if self._all:
            kinds += (_RAW_KEY_PRESS, _RAW_KEY_RELEASE)
        bits = sum(1 << kind for kind in kinds)
        mask = _Mask(_ALL_MASTER_DEVICES, 4, bits.to_bytes(4, "little"))
        refused = self._xi < 0 or self._refused(
            lambda: self.x("XISelectEvents", self.root, byref(mask), 1))
        self._late.start()
        return not refused

    # ---- windows ----

    def _property(self, window: int, name: str) -> tuple[int, bytes | list[int]] | None:
        """(its type, its bytes or numbers), None without it."""
        kind, form, count, left, data = c_ulong(), c_int(), c_ulong(), c_ulong(), c_void_p()
        if self.x("XGetWindowProperty", window, self.atom(name), 0, 1 << 20, 0, _ANY_TYPE, byref(kind),
                  byref(form), byref(count), byref(left), byref(data)) or not data.value:
            return None
        try:
            if form.value == 32:   # Xlib gives these as longs
                return kind.value, list((c_ulong * count.value).from_address(data.value))
            return kind.value, ctypes.string_at(data.value, count.value * form.value // 8)
        finally:
            self._calls["XFree"](data)

    def windows(self, name: str) -> list[int]:
        """The window manager's `_NET_ACTIVE_WINDOW` or `_NET_CLIENT_LIST`."""
        found = self._property(self.root, name)
        return [w for w in found[1] if w] if found and isinstance(found[1], list) else []

    def title_and_class(self, window: int) -> tuple[str, str] | None:
        """None when the window closed meanwhile."""
        hint = _ClassHint()
        if not self.x("XGetClassHint", window, byref(hint)):
            return None
        cls = ctypes.string_at(hint.cls).decode("utf-8", "replace") if hint.cls else ""
        for text in (hint.name, hint.cls):
            if text:
                self._calls["XFree"](text)
        title = self._property(window, "_NET_WM_NAME")
        return title[1].decode("utf-8", "replace") if title and isinstance(title[1], bytes) else "", cls

    def area(self, window: int) -> tuple[int, int, int, int] | None:
        """(x, y, width, height) of its content on the screen."""
        root, child, x, y = c_ulong(), c_ulong(), c_int(), c_int()
        w, h, border, depth = c_uint(), c_uint(), c_uint(), c_uint()
        if not self.x("XGetGeometry", window, byref(root), byref(x), byref(y), byref(w), byref(h),
                      byref(border), byref(depth)) or not self.x(
                "XTranslateCoordinates", window, self.root, 0, 0, byref(x), byref(y), byref(child)):
            return None
        return x.value, y.value, w.value, h.value

    def pointer(self) -> tuple[int, int]:
        root, child, x, y = c_ulong(), c_ulong(), c_int(), c_int()
        a, b, mask = c_int(), c_int(), c_uint()
        self.x("XQueryPointer", self.root, byref(root), byref(child), byref(x), byref(y), byref(a),
               byref(b), byref(mask))
        return x.value, y.value

    def focus(self) -> int:
        """The window with the keyboard."""
        window, revert = c_ulong(), c_int()
        self.x("XGetInputFocus", byref(window), byref(revert))
        return window.value

    def has_keyboard(self, window: int) -> bool:
        """Whether `window` or one inside it has the keyboard right now."""
        at = self.focus()
        while at > 1 and at != window:   # 0: none has it; 1: the one under the mouse
            root, parent, inside, count = c_ulong(), c_ulong(), c_void_p(), c_uint()
            if not self.x("XQueryTree", at, byref(root), byref(parent), byref(inside), byref(count)):
                return False
            if inside.value:
                self._calls["XFree"](inside)
            at = parent.value
        return at > 1

    def set_focus(self, window: int) -> None:
        self.x("XSetInputFocus", window, _REVERT_TO_POINTER_ROOT, 0)   # a closed one: ignored
        self.flush()

    def pixels(self, x: int, y: int, w: int, h: int) -> bytes:
        """32-bit BGRA rows of the screen, top to bottom. OSError when there are none."""
        image = self.x("XGetImage", self.root, x, y, w, h, _ALL_PLANES, _Z_PIXMAP)
        if not image:
            raise OSError("the X server gave no picture")
        try:
            i = image.contents
            if (i.bits_per_pixel != 32 or i.depth not in (24, 32)   # 30: 10 bits a colour
                    or i.bytes_per_line != w * 4 or i.byte_order):
                raise OSError(f"a picture with {i.bits_per_pixel} bits a pixel, {i.depth} of them used")
            return ctypes.string_at(i.data, w * h * 4)
        finally:
            self._calls["XDestroyImage"](image)
            self._late.start()

    # ---- keys ----

    def _layout(self) -> int:
        """The active layout's number."""
        state = ctypes.create_string_buffer(32)   # XkbStateRec: byte 0 is the group
        self.x("XkbGetState", _CORE_KEYBOARD, state)
        return state.raw[0]

    def _symbol(self, keycode: int, layout: int, modifiers: int) -> int:
        """What a program makes of that key with these modifiers. 0: nothing."""
        used, symbol = c_uint(), c_ulong()
        self.x("XkbLookupKeySym", keycode, layout << _GROUP_SHIFT | modifiers, byref(used), byref(symbol))
        return symbol.value

    def _keycodes(self) -> range:
        first, last = c_int(), c_int()
        self.x("XDisplayKeycodes", byref(first), byref(last))
        return range(first.value, last.value + 1)

    def keycode(self, keysym: int) -> int:
        """The key that has it in the active layout, else in another one (a Cyrillic layout has no C,
        but the key is still the C key). 0: this keyboard doesn't have it."""
        layout = self._layout()
        return next((code for code in self._keycodes() if self._symbol(code, layout, 0) == keysym),
                    0) or self.x("XKeysymToKeycode", keysym)

    def keysym(self, keycode: int) -> int:
        return self._symbol(keycode, self._layout(), 0)

    def grab(self, keycode: int, modifiers: int) -> bool:
        """Takes one combination from every program; False if another one has it."""
        def take():
            for lock in _LOCKS:
                self.x("XGrabKey", keycode, modifiers | lock, self.root, 0, 1, 1)
        if self._refused(take):
            self.ungrab(keycode, modifiers)
            return False
        self._late.start()
        return True

    def ungrab(self, keycode: int, modifiers: int) -> None:
        for lock in _LOCKS:
            self.x("XUngrabKey", keycode, modifiers | lock, self.root)
        self.flush()

    def free_keyboard(self) -> None:
        """A taken combination holds the whole keyboard until its key is up; this ends it now."""
        self.x("XUngrabKeyboard", 0)
        self.flush()

    def send_key(self, keycode: int, down: bool) -> None:
        """One key event, as from a keyboard, to the window with the keyboard."""
        if self._all:
            self._sent.append((down, keycode))
        self.x("XTestFakeKeyEvent", keycode, int(down), 0)

    def is_down(self, *keysyms: int) -> bool:
        keys = ctypes.create_string_buffer(32)
        self.x("XQueryKeymap", keys)
        codes = [self.keycode(k) for k in keysyms]
        return any(c and keys.raw[c // 8] >> (c % 8) & 1 for c in codes)

    # ---- the clipboard ----

    def count_copies(self, on: bool) -> None:
        """While on, `copies` goes up when the clipboard gets a new owner. Says nothing of what is
        in it."""
        self.x("XFixesSelectSelectionInput", self.root, self.atom("CLIPBOARD"), int(on))
        self.flush()

    def clipboard_owner(self) -> int:
        """The window of the program that has the clipboard, 0 without one."""
        return self.x("XGetSelectionOwner", self.atom("CLIPBOARD"))

    def mark(self, window: int, name: str) -> None:
        """An empty message for a window of this program. What the X server gets from this connection
        afterwards (a key) happens after it."""
        event = _Event()
        event.client.type, event.client.format = _CLIENT_MESSAGE, 32
        event.client.window, event.client.message_type = window, self.atom(name)
        self.x("XSendEvent", window, 0, 0, byref(event))

    def ask_for_text(self, seconds: float, clock) -> bytes | None:
        """The clipboard's text, asked for once. None: it holds none. TimeoutError: no answer."""
        self._answer = None
        mine = self.atom("WINDHOVER_CLIPBOARD")
        self.x("XDeleteProperty", self.window, mine)
        self.x("XConvertSelection", self.atom("CLIPBOARD"), self.atom("UTF8_STRING"), mine, self.window, 0)
        self.x("XSync", 0)
        end = clock() + seconds
        while self._answer is None:
            left = end - clock()
            if left <= 0:
                raise TimeoutError
            select.select([self.x("XConnectionNumber")], [], [], min(left, 0.02))
            self.read_events()
        found = self._property(self.window, "WINDHOVER_CLIPBOARD") if self._answer else None
        self.x("XDeleteProperty", self.window, mine)
        self.flush()
        if found is None or not isinstance(found[1], bytes):
            return None   # also when it comes in pieces: far too long for an item
        return found[1]
