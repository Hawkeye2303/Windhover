"""A left click into another app while one of the small windows is open (macOS port): what raw
mouse input is on Windows (ui/outside_click.py, which starts and stops this and has the rules).

One NSEvent global monitor for left button presses. macOS gives it only the presses that go to
**other** apps, so each one is outside all of our windows: no position is looked at. It can't
block or change a click, needs no permission, and sees no key, no movement and no other button.
"""
import ctypes
from collections.abc import Callable
from ctypes import Structure, c_int, c_ulong, c_void_p

from . import objc as macos

LEFT_MOUSE_DOWN = 1 << 1
"""NSEventMaskLeftMouseDown: the only event asked for."""
_BLOCK_IS_GLOBAL = 1 << 28
_INVOKE = ctypes.CFUNCTYPE(None, c_void_p, c_void_p)


class _Descriptor(Structure):
    _fields_ = [("reserved", c_ulong), ("size", c_ulong)]


class Block(Structure):
    """An Objective-C block (Apple's block ABI) that calls one Python function with one object.
    A "global" one: macOS never copies or frees it, so whoever made it must keep it alive."""
    _fields_ = [("isa", c_void_p), ("flags", c_int), ("reserved", c_int), ("invoke", c_void_p),
                ("descriptor", ctypes.POINTER(_Descriptor))]

    @classmethod
    def of(cls, function: Callable[[int | None], None], isa: int) -> "Block":
        invoke = _INVOKE(lambda _block, argument: function(argument))
        descriptor = _Descriptor(0, ctypes.sizeof(cls))
        block = cls(isa, _BLOCK_IS_GLOBAL, 0, ctypes.cast(invoke, c_void_p).value,
                    ctypes.pointer(descriptor))
        block.keep = (invoke, descriptor)   # alive as long as the block
        return block


class PressMonitor:
    """`pressed()` at each left button press in another app, between start() and stop()."""

    def __init__(self, pressed: Callable[[], None]):
        self._pressed = pressed
        self._block: Block | None = None
        self._monitor: int | None = None

    @property
    def running(self) -> bool:
        return self._monitor is not None

    def start(self) -> bool:
        """Idempotent. False if macOS refused."""
        if self.running:
            return True
        if self._block is None:   # made once and kept: macOS may still hold it after stop()
            system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            isa = ctypes.addressof(c_void_p.in_dll(system, "_NSConcreteGlobalBlock"))
            self._block = Block.of(lambda _event: self._pressed(), isa)
        with macos.pool():
            monitor = macos.send(macos.cls("NSEvent"),
                                 "addGlobalMonitorForEventsMatchingMask:handler:", LEFT_MOUSE_DOWN,
                                 ctypes.addressof(self._block), takes=(ctypes.c_uint64, c_void_p))
            if not monitor:
                return False
            self._monitor = macos.send(monitor, "retain")
        return True

    def stop(self) -> None:
        monitor, self._monitor = self._monitor, None
        if monitor is None:
            return
        with macos.pool():
            macos.send(macos.cls("NSEvent"), "removeMonitor:", monitor, returns=None,
                       takes=(c_void_p,))
            macos.send(monitor, "release", returns=None)


_monitor: PressMonitor | None = None


def watch(hwnd: int, elsewhere: Callable[[], None]) -> bool:
    global _monitor
    if _monitor is None:
        _monitor = PressMonitor(elsewhere)
    return _monitor.start()


def unwatch() -> None:
    if _monitor is not None:
        _monitor.stop()


def press_in(message_address: int) -> str | None:
    return None                       # they all come through `elsewhere`


def cursor() -> tuple[int, int]:
    return 0, 0                       # never asked: `press_in` reports none


def rect_of(hwnd: int) -> tuple[int, int, int, int] | None:
    return None                       # Qt's own answer does
