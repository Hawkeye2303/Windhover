"""One chat command by pasting it: the only paste of this tool, and only on Linux (docs/rules.md).

There a command's letters would arrive as key presses, so with the chat not open one press could do
several things in the game. Pasted, only Enter and Ctrl+V reach it, and the last Enter only follows
when the text was taken:

1. The command goes on the clipboard (Qt's: it answers our own text fields itself, so a paste there never
   waits for us). What was there is gone: it is neither read nor put back.
2. Wine must ask which formats there are. It does so as soon as the clipboard changes, from a window of its
   own that every program in one Wine shares. Until then the game would paste the text from before.
3. Enter and Ctrl+V, if the game's window still has the keyboard.
4. That same Wine window must now ask for the text: Wine does so only when a program in it reads the
   clipboard, and then keeps the text. So a request from before the paste proves nothing, and neither does
   one while a second Wine looks on: then no key follows. (Which program in that Wine it was can't be told.)
5. The last Enter, if the clipboard is still ours and the game still has the keyboard.
6. The clipboard is emptied, if it is still ours: a late paste finds nothing.

Every step is an event or one short timer: nothing blocks, nothing is tried twice, and another press is
ignored meanwhile. The filter that sees who asks is there only for that time."""
import ctypes
import logging
import time
from collections.abc import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, QTimer

from ...hotkeys.chat import KEYEVENTF_KEYUP, VK_RETURN, KeyEvent
from ...hotkeys.copy import VK_CONTROL

log = logging.getLogger("windhover.x11")

HELD_SECONDS, HELD_MS = 1.0, 15
"""How long a held Ctrl, Alt, Shift or Super (the hotkey's own) may take to come up, and how often that
is looked at. With one of them down Enter and Ctrl+V would be other keys."""
NOTICE_MS = 500      # Wine asks for the formats within this
PAUSE_MS = 50        # it takes them over, or the game takes the text in, before the next key
CTRL_MS = 30         # Ctrl comes up this long after the V (as hotkeys/copy.py RELEASE_SECONDS)
TEXT_MS = 700        # the game asks for the text within this
VK_V = 0x56

WINE = "SELECTION_DATA"
"""Where Wine wants its answers (dlls/winex11.drv/clipboard.c, the same in Proton 9 and 10). Linux programs
have names of their own there."""
TEXTS = ("UTF8_STRING", "STRING", "TEXT", "COMPOUND_TEXT", "text/plain", "text/plain;charset=utf-8")
MARK = "WINDHOVER_PASTE"
_SELECTION_REQUEST, _CLIENT_MESSAGE = 30, 33


class _Request(ctypes.Structure):
    """xcb_selection_request_event_t."""
    _fields_ = [("type", ctypes.c_uint8), ("pad", ctypes.c_uint8), ("sequence", ctypes.c_uint16),
                *((name, ctypes.c_uint32) for name in ("time", "owner", "requestor", "selection", "target",
                                                       "property"))]


class _Message(ctypes.Structure):
    """The start of xcb_client_message_event_t."""
    _fields_ = [("type", ctypes.c_uint8), ("format", ctypes.c_uint8), ("sequence", ctypes.c_uint16),
                ("window", ctypes.c_uint32), ("kind", ctypes.c_uint32)]


class Watch(QAbstractNativeEventFilter):
    """Who asks for the clipboard, from Qt's own events, and our mark among them. Qt answers."""

    def __init__(self, clipboard: int, mark: int, asked: Callable[[int, int, int, int], object],
                 marked: Callable[[], object]):
        super().__init__()
        self._clipboard, self._mark, self._asked, self._marked = clipboard, mark, asked, marked

    def nativeEventFilter(self, event_type, message):   # noqa: N802
        if bytes(event_type) != b"xcb_generic_event_t":
            return False, 0
        at = int(message)
        kind = ctypes.c_uint8.from_address(at).value & 0x7F   # the top bit: a program sent it
        if kind == _SELECTION_REQUEST:
            request = _Request.from_address(at)
            if request.selection == self._clipboard:
                self._asked(request.owner, request.requestor, request.target, request.property)
        elif kind == _CLIENT_MESSAGE and _Message.from_address(at).kind == self._mark:
            self._marked()
            return True, 0
        return False, 0


def _tap(vk: int) -> list[KeyEvent]:
    return [KeyEvent(vk, 0, 0), KeyEvent(vk, 0, KEYEVENTF_KEYUP)]


class PastedCommand(QObject):
    """`board`: clipboard.py's. `send(window, events, first)`: the keys to that window, only if it has the
    keyboard, `first()` right before them (keys.py). `held()`: whether a modifier key is down."""

    def __init__(self, x, board, send, held, clock=time.monotonic):
        super().__init__(x)
        self.x, self.board, self.send, self.held, self._clock = x, board, send, held, clock
        self._stage = ""
        """"" (idle), "let go", "notice", "settle", "sent", "pasted", "last"; "over": no key follows."""
        self._command, self._window, self._owner, self._wine, self._until = "", 0, 0, 0, 0.0
        self._ctrl_down = False
        self._watch: Watch | None = None
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._next)
        self._ctrl = QTimer(self, singleShot=True, interval=CTRL_MS)
        self._ctrl.timeout.connect(self._ctrl_up)

    @property
    def busy(self) -> bool:
        return self._stage != ""

    def start(self, command: str, window: int) -> bool:
        """One press. False, and nothing happens: one still runs, or the game hasn't the keyboard."""
        if self.busy or not (window and self.x.has_keyboard(window)):
            return False
        self._command, self._window, self._owner, self._wine = command, window, 0, 0
        self._until = self._clock() + HELD_SECONDS
        self._stage = "let go"
        self._offer()
        return True

    def stop(self) -> None:
        """Ends it now: Ctrl up, and the clipboard emptied if it is still ours."""
        if not self.busy:
            return
        self._timer.stop()
        self._ctrl_up()
        if self._watch is not None:
            QCoreApplication.instance().removeNativeEventFilter(self._watch)
            self._watch = None
        if self._ours():
            self.board.clear()
        self._stage = ""

    # ---- the steps ----

    def _next(self) -> None:
        """The timer: a pause is over, or a wait was in vain."""
        if self._stage == "let go":
            self._offer()
        elif self._stage == "settle":
            self._paste()
        elif self._stage == "last":
            self._last()
        else:
            if self._stage == "notice":
                log.info("/hideout: Wine didn't look at the clipboard; no key was sent")
            elif self._stage != "over":
                log.info("/hideout: the game didn't ask for the text; no last Enter")
            self.stop()

    def _offer(self) -> None:
        if self.held():
            if self._clock() < self._until:
                self._timer.start(HELD_MS)
            else:
                self._end("a modifier key is held; no key was sent")
            return
        if not self.x.has_keyboard(self._window):
            self._end("the game lost the keyboard; no key was sent")
            return
        self._watch = Watch(self.x.atom("CLIPBOARD"), self.x.atom(MARK), self.asked, self.marked)
        QCoreApplication.instance().installNativeEventFilter(self._watch)
        self._stage = "notice"
        self._owner = self.x.clipboard_owner() if self.board.write_text(self._command) else 0
        if self._owner:
            self._timer.start(NOTICE_MS)
        else:
            self._end("the clipboard couldn't be written; no key was sent")

    def asked(self, owner: int, window: int, target: int, place: int) -> None:
        """A program asks for what is on our clipboard."""
        if owner != self._owner or self._stage == "over" or place != self.x.atom(WINE):
            return   # a Linux program, such as a clipboard manager: it doesn't count
        text = target in map(self.x.atom, TEXTS)
        if self._wine and window != self._wine:
            self._end("a second Wine looks at the clipboard; no more keys")
            return
        self._wine = window
        if text and self._stage in ("notice", "settle", "sent"):
            self._end("the text was asked for before the paste; no more keys")
        elif text and self._stage == "pasted":
            self._stage = "last"
            self._timer.start(PAUSE_MS)
        elif self._stage == "notice" and target == self.x.atom("TARGETS"):
            self._stage = "settle"
            self._timer.start(PAUSE_MS)

    def marked(self) -> None:
        """Our mark, sent right before the keys: every request that comes after it was made after them."""
        if self._stage == "sent":
            self._stage = "pasted"

    def _paste(self) -> None:
        if not self._ours() or self.held():
            self._end("the clipboard has another owner, or a modifier key is held; no key was sent")
            return
        self._stage = "sent"
        keys = [*_tap(VK_RETURN), KeyEvent(VK_CONTROL, 0, 0), *_tap(VK_V)]
        if self.send(self._window, keys, lambda: self.x.mark(self._owner, MARK)):
            self._ctrl_down = True
            self._ctrl.start()
            self._timer.start(TEXT_MS)
        else:
            self._end("the game lost the keyboard; no key was sent")

    def _last(self) -> None:
        self._ctrl_up()
        if not (self._ours() and not self.held() and self.send(self._window, _tap(VK_RETURN), None)):
            log.info("/hideout: the keyboard or the clipboard was lost, or a modifier key is held; "
                     "no last Enter")
        self.stop()

    # ---- helpers ----

    def _ours(self) -> bool:
        """Still our command, on a clipboard that is still ours."""
        return bool(self._owner and self.x.clipboard_owner() == self._owner
                    and self.board.holds(self._command))

    def _ctrl_up(self) -> None:
        self._ctrl.stop()
        if self._ctrl_down:
            self._ctrl_down = False
            self.send(self._window, [KeyEvent(VK_CONTROL, 0, KEYEVENTF_KEYUP)], None)

    def _end(self, why: str) -> None:
        """No key follows. It ends with the next turn of the event loop: Qt still answers a request."""
        log.info("/hideout: %s", why)
        self._stage = "over"
        self._timer.start(0)
