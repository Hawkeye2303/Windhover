"""The browser extension's native messaging host (v0.74.0). Chrome or Edge starts it when the
extension connects (the command in userdata/browser_host/host.bat, registered by
install.py) and ends it when the extension disconnects:

    python -m windhover.browser.host chrome-extension://<id>/ [--parent-window=…]

- It accepts only our extension: the first argument must be messages.ALLOWED_ORIGIN, else
  it ends at once (Chrome also checks the manifest's allowed_origins). Firefox passes the
  manifest's path and then the extension's id, messages.FIREFOX_ID.
- It reads Chrome's frames from stdin (4-byte little-endian length, then UTF-8 JSON), at
  most messages.MAX_MESSAGE bytes; a longer frame ends it.
- Every message is checked against the strict format (messages.parse); one that doesn't fit
  is dropped whole. A fitting one is written to the app's local pipe (pipe.frame), which
  only this Windows user can open; "hello" becomes a ping.
- It answers each message with {"v": 1, "type": "status", "app": the pipe opened,
  "accepted": listings passed on (1 for a Compare or Copy for PoB click), "dropped": the
  message didn't fit}. The extension shows a click's answer on its button.
- It keeps nothing: no listing data in memory beyond the message being handled, nothing on
  disk except userdata/browser_host.log, short fixed lines (what went wrong, never any
  listing data; since v0.74.2 with fixed reason words and counts: why a message was
  dropped, and the extension's "dropped" notes, which go nowhere else), at most about 64 KB.
- It ends by itself when the app is being updated or removed (1.0.1.40, the system's
  `browser_host` part):
  the installer, the uninstaller and the app before an update set a named stop event;
  the host waits on it and ends with code 0 (a host started while it is set ends at once).
  The extension reconnects at its next message.
- No network, no Qt; stdlib only, so it starts fast.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import time
from pathlib import Path
from typing import BinaryIO, Callable

from .. import system
from . import messages, pipe

LOG_LIMIT = 64 * 1024
LOG_LINES = {
    "origin": "refused: started by something that isn't the trade bridge extension",
    "too_big": "refused a frame over the size limit; ended",
    "dropped": "dropped a message that didn't fit the format",
    "left_out": "the extension left out",
    "no_app": "the app's pipe couldn't be opened (the app isn't running)",
    "write": "writing to the app's pipe failed",
    "stopped": "ended: the app is being updated or removed",
}
"""The only lines the log can hold: fixed texts, never anything from a message. A line may
end with fixed words and numbers (v0.74.2): why a message was dropped
(messages.HOST_REASONS) or what the extension left out (messages.dropped_text: counts and
messages.DROP_REASONS' texts)."""


def log_path() -> Path:
    from ..config.paths import USERDATA_DIR
    return USERDATA_DIR / "browser_host.log"


def write_log(code: str, detail: str = "", path: Path | None = None) -> None:
    """One fixed line (LOG_LINES[code], then ": " and the fixed detail) with the time; the
    file is cut to its newer half when it passes LOG_LIMIT."""
    try:
        path = path or log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        text = LOG_LINES[code] + (f": {detail}" if detail else "")
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n"
        if path.exists() and path.stat().st_size > LOG_LIMIT:
            keep = path.read_bytes()[-LOG_LIMIT // 2:]
            keep = keep[keep.find(b"\n") + 1:]
            path.write_bytes(keep)
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass   # a log that can't be written is no reason to stop


def send_to_app(data: bytes, path: str | None = None, tries: int = 5) -> bool:
    """Writes one frame to the app's pipe. False when it isn't there (the app isn't
    running) or busy too long."""
    from ..local_pipe import SERVER_NAME
    for attempt in range(tries):
        try:
            with (open(path, "wb", buffering=0) if path
                  else system.browser_host.open_app(SERVER_NAME)) as handle:
                handle.write(data)
            return True
        except FileNotFoundError:
            return False
        except OSError:        # all of the pipe's instances busy for a moment
            time.sleep(0.1 * (attempt + 1))
    return False


def read_exact(stream: BinaryIO, size: int) -> bytes | None:
    data = b""
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            return None
        data += chunk
    return data


def reply(stream: BinaryIO, answer: dict) -> None:
    body = json.dumps(answer, separators=(",", ":")).encode("utf-8")
    stream.write(struct.pack("<I", len(body)) + body)
    stream.flush()


def stop_watch(on_stop: Callable[[], None]) -> bool:
    """The real stop: False when an update or uninstall is under way."""
    return system.browser_host.watch(on_stop)


def run(argv: list[str], stdin: BinaryIO, stdout: BinaryIO,
        send: Callable[[bytes], bool] = send_to_app,
        log: Callable[..., None] = write_log,
        watch: Callable[[Callable[[], None]], bool] | None = None,
        end: Callable[[int], None] = os._exit) -> int:
    """The host's loop; 0 at the end of input or when stopped, 2 for a caller that isn't our
    extension, 3 for a frame over the limit. `watch` (main and the launcher pass
    stop_watch; tests leave it out or pass their own) watches the stop event: on a stop the
    host logs it and calls `end(0)` (the read of Chrome's pipe can't be woken otherwise)."""
    if argv[1:2] != [messages.ALLOWED_ORIGIN] and not (
            system.browser_install.FIREFOX and argv[2:3] == [messages.FIREFOX_ID]):
        log("origin")
        return 2
    if watch is not None:
        def stopped() -> None:
            log("stopped")
            end(0)
        if not watch(stopped):
            log("stopped")
            return 0
    while True:
        head = read_exact(stdin, 4)
        if head is None:
            return 0
        size = struct.unpack("<I", head)[0]
        if size > messages.MAX_MESSAGE:
            log("too_big")
            return 3
        body = read_exact(stdin, size)
        if body is None:
            return 0
        message = messages.parse(body)
        if message is None:
            reason = messages.why(body)
            log("dropped", messages.HOST_REASONS[reason])
            reply(stdout, {"v": 1, "type": "status", "app": send(pipe.PING),
                           "accepted": 0, "dropped": True, "reason": reason})
            continue
        if message["type"] == "dropped":          # only for the log; nothing goes on
            log("left_out", messages.dropped_text(message))
            reply(stdout, {"v": 1, "type": "status", "app": send(pipe.PING),
                           "accepted": 0, "dropped": False})
            continue
        try:
            data = pipe.PING if message["type"] == "hello" else pipe.frame(message)
        except ValueError:
            # Within the limit as UTF-8, over it once escaped to ASCII for the pipe (much
            # text in another script): dropped with its reason, the host goes on (review
            # R-1, v0.76.8; before, the host ended with a traceback).
            log("dropped", messages.HOST_REASONS["too_big"])
            reply(stdout, {"v": 1, "type": "status", "app": send(pipe.PING),
                           "accepted": 0, "dropped": True, "reason": "too_big"})
            continue
        sent = send(data)
        if not sent:
            log("no_app")
        accepted = 0
        if sent and message["type"] == "listings":
            accepted = len(message["listings"])
        elif sent and message["type"] in messages.CLICK_TYPES:
            accepted = 1   # the clicked listing (feature/trade-site-compare)
        status = {"v": 1, "type": "status", "app": sent, "accepted": accepted, "dropped": False}
        if message["type"] == "hello":
            # 1.0.1.14: this helper takes the extension's version (messages.py "version");
            # an older extension ignores the key, an older helper never sends it
            status["ask_version"] = True
        reply(stdout, status)


def main() -> int:
    return run(sys.argv, sys.stdin.buffer, sys.stdout.buffer, watch=stop_watch)


if __name__ == "__main__":
    sys.exit(main())
