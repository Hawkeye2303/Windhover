"""The macOS clipboard (system/macos/clipboard.py MacPasteboard) with its Objective-C calls faked."""
import contextlib
import unittest
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.hotkeys.clipboard import MAX_TEXT_CHARS, ClipboardBusy, ClipboardWait, CopyStarted
from windhover.system.macos import clipboard
from windhover.system.macos.clipboard import MAC_TEXT, MacPasteboard


class FakeMacos:
    """system/macos/objc.py's functions over one pasteboard; strings stand for NSStrings."""

    def __init__(self):
        self.types: list[str] = [MAC_TEXT]
        self.text: str | None = "Item Class: Bows"
        self.count = 7
        self.calls: list[str] = []

    pool = staticmethod(contextlib.nullcontext)
    cls = staticmethod(lambda name: name)
    nsstring = staticmethod(lambda text: text)
    text_of = staticmethod(lambda string: string)

    def send(self, target, name, *args, **_types):
        if isinstance(target, list):
            return len(target) if name == "count" else args[0] in target
        self.calls.append(name)
        if name == "generalPasteboard":
            return self
        if name == "changeCount":
            return self.count
        if name == "types":
            return self.types
        if name == "stringForType:":
            return self.text
        if name == "clearContents":
            self.types, self.text, self.count = [], None, self.count + 1
            return self.count
        if name == "setString:forType:":
            self.types, self.text = [args[1]], args[0]
            return True
        raise AssertionError(name)


class MacPasteboardTests(unittest.TestCase):
    def setUp(self):
        self.macos = FakeMacos()
        patch = mock.patch.object(clipboard, "macos", self.macos)
        patch.start()
        self.addCleanup(patch.stop)
        self.board = MacPasteboard()

    def test_the_counter_reads_no_content(self):
        self.assertEqual(self.board.sequence_number(), 7)
        self.assertEqual(self.macos.calls, ["generalPasteboard", "changeCount"])

    def test_the_text_is_read_once_and_cut(self):
        self.macos.text = "x" * (MAX_TEXT_CHARS + 5)
        self.assertEqual(len(self.board.read_text()), MAX_TEXT_CHARS)
        self.assertEqual(self.macos.calls.count("stringForType:"), 1)

    def test_something_else_than_text_is_none(self):
        self.macos.types, self.macos.text = ["public.tiff"], None
        self.assertIsNone(self.board.read_text())
        self.assertNotIn("stringForType:", self.macos.calls)

    def test_emptied_but_not_filled_yet_is_waited_for(self):
        """The game empties the clipboard (which counts as the change) before its text is
        there: the wait looks again instead of giving up."""
        self.macos.types, self.macos.text = [], None
        wait = ClipboardWait(CopyStarted(6), self.board.sequence_number, self.board.read_text,
                             clock=lambda: 0.0)
        self.assertEqual(wait.poll(), ("waiting", None))
        self.macos.types = [MAC_TEXT]                       # promised, still not there
        with self.assertRaises(ClipboardBusy):
            self.board.read_text()
        self.macos.text = "Item Class: Bows"
        self.assertEqual(wait.poll(), ("text", "Item Class: Bows"))
        self.assertEqual(wait.reads, 1)

    def test_writing_never_reads(self):
        self.assertTrue(self.board.write_text('"pack siz"'))
        self.assertEqual(self.macos.text, '"pack siz"')
        self.assertEqual(self.macos.calls,
                         ["generalPasteboard", "clearContents", "setString:forType:"])


if __name__ == "__main__":
    unittest.main()
