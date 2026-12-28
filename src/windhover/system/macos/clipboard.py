"""The macOS clipboard: NSPasteboard through stdlib ctypes (objc.py). Its changeCount is the
sequence number. When and how often each call may run is hotkeys/clipboard.py's."""
from ctypes import c_bool, c_long, c_void_p

from ...hotkeys.clipboard import MAX_TEXT_CHARS, ClipboardBusy
from . import objc as macos

MAC_TEXT = "public.utf8-plain-text"
"""NSPasteboardTypeString."""


class MacPasteboard:
    """NSPasteboard's general pasteboard: the same three steps as the Windows calls below."""

    @staticmethod
    def _general() -> int:
        return macos.send(macos.cls("NSPasteboard"), "generalPasteboard")

    def sequence_number(self) -> int:
        """changeCount: a counter, not the content."""
        with macos.pool():
            return int(macos.send(self._general(), "changeCount", returns=c_long))

    def read_text(self) -> str | None:
        """The text, None when the clipboard holds something else. An app empties the
        clipboard first (which already counts as a change) and puts its text there a moment
        later: in between nothing is there to read, so that is ClipboardBusy (look again)."""
        with macos.pool():
            board, kind = self._general(), macos.nsstring(MAC_TEXT)
            types = macos.send(board, "types")
            if types and macos.send(types, "count", returns=c_long) and not macos.send(
                    types, "containsObject:", kind, returns=c_bool, takes=(c_void_p,)):
                return None
            text = macos.text_of(macos.send(board, "stringForType:", kind, takes=(c_void_p,)))
        if text is None:
            raise ClipboardBusy()
        return text[:MAX_TEXT_CHARS]

    def write_text(self, text: str) -> bool:
        with macos.pool():
            board = self._general()
            macos.send(board, "clearContents", returns=c_long)
            return bool(macos.send(board, "setString:forType:", macos.nsstring(text),
                                   macos.nsstring(MAC_TEXT), returns=c_bool,
                                   takes=(c_void_p, c_void_p)))


_mac = MacPasteboard()
sequence_number = _mac.sequence_number
read_text = _mac.read_text


def write_text(window: int, text: str) -> bool:
    return _mac.write_text(text)
