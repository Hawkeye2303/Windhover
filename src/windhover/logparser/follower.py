"""Follow a growing Client.txt and return only new, complete lines.

The live app starts near the end of the file (CLAUDE.md 4b): the first poll returns
the last `backlog_bytes` (enough to find the current area), then only new lines.
Older history is never re-parsed. Polling-based and read-only.
"""
import os
from pathlib import Path

_MAX_READ = 4 * 1024 * 1024  # bytes per poll, so a huge backlog can't freeze the UI

STARTUP_BACKLOG = 2 * 1024 * 1024
"""Bytes re-read at startup. In the sample log 2 MB covered >= 2.4 h in 90% of cases."""


class LogFollower:
    def __init__(self, path: Path | str, *, backlog_bytes: int = 0, from_start: bool = False):
        self.path = Path(path)
        self.size: int | None = None
        """The file's size at the last poll (from the same stat; None: missing)."""
        self._buffer = b""
        self._file_id: tuple[int, int] | None = None
        self._pos = 0
        self._skip_partial = False

        st = self._stat()
        if st is not None:
            self._file_id = (st.st_dev, st.st_ino)
            if not from_start:
                self._pos = max(0, st.st_size - backlog_bytes)
                # If we landed mid-line, drop that fragment instead of emitting garbage.
                self._skip_partial = self._pos > 0 and not self._newline_before(self._pos)

    def poll(self) -> list[str]:
        """Return complete lines appended since the last poll (without line endings)."""
        st = self._stat()
        self.size = None if st is None else st.st_size   # the app's "log not growing" note
        if st is None:
            return []

        file_id = (st.st_dev, st.st_ino)
        if file_id != self._file_id or st.st_size < self._pos:
            # File was created, replaced or truncated: everything in it is new.
            self._file_id = file_id
            self._pos = 0
            self._buffer = b""
            self._skip_partial = False

        if st.st_size == self._pos:
            return []

        with open(self.path, "rb") as fh:
            fh.seek(self._pos)
            chunk = fh.read(_MAX_READ)
        self._pos += len(chunk)

        data = self._buffer + chunk
        *complete, self._buffer = data.split(b"\n")
        if self._skip_partial and complete:
            complete = complete[1:]
            self._skip_partial = False
        return [raw.rstrip(b"\r").decode("utf-8", errors="replace") for raw in complete]

    @property
    def handled(self) -> int:
        """Bytes of the file whose complete lines were returned (the catch-up's point)."""
        return self._pos - len(self._buffer)

    def _stat(self) -> os.stat_result | None:
        try:
            return self.path.stat()
        except FileNotFoundError:
            return None

    def _newline_before(self, pos: int) -> bool:
        with open(self.path, "rb") as fh:
            fh.seek(pos - 1)
            return fh.read(1) == b"\n"
