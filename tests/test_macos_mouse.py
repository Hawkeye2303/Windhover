"""A left click into another app on macOS (system/macos/mouse.py), with the Objective-C calls faked."""
import contextlib
import ctypes
import types
import unittest
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.system.macos import mouse as macos_mouse
from windhover.system.macos.mouse import LEFT_MOUSE_DOWN, Block, PressMonitor


class BlockTests(unittest.TestCase):
    def test_macos_can_call_it_through_its_memory(self):
        """As macOS does: the function's address read from the block, called with the block
        itself and one object."""
        got = []
        block = Block.of(got.append, isa=1)
        memory = Block.from_address(ctypes.addressof(block))
        call = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(memory.invoke)
        call(ctypes.addressof(block), 0x1234)
        self.assertEqual(got, [0x1234])
        self.assertEqual(memory.descriptor.contents.size, ctypes.sizeof(Block))
        self.assertEqual(ctypes.sizeof(Block), 32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 20)


class PressMonitorTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.answer = 9

        def send(target, name, *args, **_types):
            self.sent.append((name, args))
            return self.answer if name.startswith("add") else target
        fake = types.SimpleNamespace(send=send, cls=lambda name: name, pool=contextlib.nullcontext)
        patch = mock.patch.object(macos_mouse, "macos", fake)
        patch.start()
        self.addCleanup(patch.stop)
        self.presses = []
        self.monitor = PressMonitor(lambda: self.presses.append(1))
        self.monitor._block = Block.of(lambda _event: self.monitor._pressed(), isa=1)

    def names(self):
        return [name for name, _ in self.sent]

    def test_it_asks_for_left_presses_only_and_once(self):
        self.assertTrue(self.monitor.start())
        self.assertTrue(self.monitor.start())
        self.assertTrue(self.monitor.running)
        self.assertEqual(self.names(), ["addGlobalMonitorForEventsMatchingMask:handler:", "retain"])
        self.assertEqual(self.sent[0][1], (LEFT_MOUSE_DOWN, ctypes.addressof(self.monitor._block)))

    def test_stop_removes_it_and_it_can_start_again(self):
        self.monitor.stop()                                 # never started: nothing to remove
        self.assertEqual(self.sent, [])
        self.monitor.start()
        self.monitor.stop()
        self.monitor.stop()
        self.assertFalse(self.monitor.running)
        self.assertEqual(self.names()[2:], ["removeMonitor:", "release"])
        self.assertTrue(self.monitor.start())

    def test_refused(self):
        self.answer = None
        self.assertFalse(self.monitor.start())
        self.assertFalse(self.monitor.running)


if __name__ == "__main__":
    unittest.main()
