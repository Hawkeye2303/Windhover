"""Connect HotkeyManager to the Qt event loop: a focus poll timer and the WM_HOTKEY message (on
macOS the backend's own `listen`, hotkeys/macos.py), plus the short clipboard wait after a
price-check press (CopyWaiter)."""
import logging
import time
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, QTimer, Signal

from .clipboard import POLL_MS, WAIT_SECONDS, ClipboardWait, CopyStarted
from .manager import Backend, HotkeyManager

WM_HOTKEY = 0x0312
FOCUS_POLL_MS = 250
_MSG_TYPES = (b"windows_dispatcher_MSG", b"windows_generic_MSG")
log = logging.getLogger("windhover.copy")
"""Each copy's time at debug level (v0.76.12): seen only when debug logging is on
(WINDHOVER_DEBUG=1 at start, ui/app.main); never the item text."""


class HotkeyBridge(QAbstractNativeEventFilter):
    def __init__(self, manager: HotkeyManager, qt_app: QCoreApplication,
                 poll_ms: int = FOCUS_POLL_MS):
        super().__init__()
        self.manager = manager
        self._qt_app = qt_app
        qt_app.installNativeEventFilter(self)
        self.timer = QTimer(interval=poll_ms)
        self.timer.timeout.connect(manager.update_focus)
        self.timer.start()
        hook = manager.hook
        if hook is not None and hasattr(hook, "hit"):   # the keyboard hook helper's presses
            hook.hit.connect(manager.on_hook_hit)
        self._listen = getattr(manager.backend, "listen", None)
        """macOS: the backend reports its hotkeys itself, there is no WM_HOTKEY."""
        if self._listen is not None:
            self._listen(manager.on_hotkey)

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in _MSG_TYPES:
            msg = wintypes.MSG.from_address(int(message))
            # Our hotkeys are registered without a window: their WM_HOTKEY has no hWnd.
            if msg.message == WM_HOTKEY and not msg.hWnd:
                self.manager.on_hotkey(int(msg.wParam), vk=(msg.lParam >> 16) & 0xFFFF,
                                       modifiers=msg.lParam & 0xFFFF)
                return True, 0
        return False, 0

    def close(self) -> None:
        self.timer.stop()
        self._qt_app.removeNativeEventFilter(self)
        if self._listen is not None:
            self._listen(None)
        self.manager.shutdown()
        hook = self.manager.hook
        if hook is not None and hasattr(hook, "hit"):
            hook.hit.disconnect(self.manager.on_hook_hit)


class CopyWaiter(QObject):
    """After one item-copy press (price check or build comparison): compare the clipboard's
    sequence number every POLL_MS for at most WAIT_SECONDS, read the text once when it
    changes, then stop. Idle (no timer running) at all other times.

    One waiter serves both keys, so a press never causes more than one read: a new press
    while a wait runs replaces that wait (the older press then reads nothing), and the text
    goes only to the target of the press whose wait read it: `text_ready` / `failed` for
    the price check, `compare_ready` / `compare_failed` for the build comparison,
    `loot_ready` / `loot_failed` for loot mode's Ctrl+Alt+C (v0.51.0). The build comparison
    alone falls back to the clipboard's text when the copy brought nothing new in time
    (`compare_fallback`, v0.79.17: still one read for the press)."""
    text_ready = Signal(str)
    failed = Signal(str)
    compare_ready = Signal(str)
    compare_failed = Signal(str)
    compare_fallback = Signal(str)
    loot_ready = Signal(str)
    loot_failed = Signal(str)

    def __init__(self, backend: Backend, clock=time.monotonic, wait_seconds: float = WAIT_SECONDS):
        super().__init__()
        self.backend = backend
        self._clock = clock
        self._wait_seconds = wait_seconds
        self._wait: ClipboardWait | None = None
        self._started_at = 0.0
        self.target = ""
        """The action whose press the running wait belongs to."""
        self.last_reads = 0
        """How often the last finished wait read the clipboard (0 or 1): the Runeshape
        check takes its picture only after a press that read nothing (1.0.1.22)."""
        self.timer = QTimer(interval=POLL_MS)
        self.timer.timeout.connect(self.check)

    def start(self, started: CopyStarted, target: str = "price_check") -> None:
        self.target = target
        self._started_at = self._clock()
        self._wait = ClipboardWait(started, self.backend.clipboard_sequence,
                                   self.backend.read_clipboard_text, self._clock,
                                   self._wait_seconds, fallback=target == "build_compare")
        self.timer.start()

    @property
    def waiting(self) -> bool:
        return self.timer.isActive()

    def check(self) -> None:
        if self._wait is None:
            self.timer.stop()
            return
        state, value = self._wait.poll()
        if state == "waiting":
            return
        self.timer.stop()
        self.last_reads = self._wait.reads
        self._wait = None
        log.debug("%s copy: %s after %.0f ms", self.target, state,
                  (self._clock() - self._started_at) * 1000)
        ready, failed = {"build_compare": (self.compare_ready, self.compare_failed),
                         "loot_copy": (self.loot_ready, self.loot_failed)}.get(
            self.target, (self.text_ready, self.failed))
        if state == "text":
            ready.emit(value)
        elif state == "fallback":   # only ever for the build comparison
            self.compare_fallback.emit(value)
        else:
            failed.emit(value or "")

    def stop(self) -> None:
        self.timer.stop()
        self._wait = None
