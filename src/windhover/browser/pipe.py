"""How the native host's messages travel over the app's local pipe (v0.74.0).

Next to a second copy's "show\\n" (single_instance.py) and the installer's
"quit <program>\\n" (app_control.py, v0.76.0: one line, at most MAX_QUIT bytes), the pipe
carries:
- b"browser-ping\\n": the extension asks whether the app runs (it answers nothing; that
  the pipe opened is the answer);
- b"browser <n>\\n" and n bytes of one message (messages.py), n at most its size limit.

`split` reads what arrived on one connection; anything else ends the connection. Qt-free,
so the host (which never imports Qt) and the app share it."""
from __future__ import annotations

from . import messages

SHOW = b"show\n"
PING = b"browser-ping\n"
QUIT = b"quit "
MAX_QUIT = len(QUIT) + 8192 + 1   # "quit " + the program's path (UTF-8) + "\n"
HEAD = b"browser "
MAX_HEAD = len(HEAD) + 8 + 1   # "browser " + at most 8 digits + "\n"


def frame(message: dict) -> bytes:
    body = messages.encode(message)
    if len(body) > messages.MAX_MESSAGE:
        raise ValueError("message over the size limit")
    return HEAD + str(len(body)).encode("ascii") + b"\n" + body


def split(buffer: bytes) -> tuple[list[tuple[str, object]], bytes, bool]:
    """(events, the rest still waiting for more bytes, bad). Events: ("show", None),
    ("quit", the program path named), ("ping", None), ("message", the checked message or
    None when it didn't fit). `bad`:
    something that isn't one of ours or a frame over the limit: the connection ends and
    the rest is dropped."""
    events: list[tuple[str, object]] = []
    data = bytes(buffer)
    while data:
        if data.startswith(SHOW.strip()):   # a second copy writes "show\n" (older: "show")
            events.append(("show", None))
            data = data[len(SHOW):] if data.startswith(SHOW) else b""
            continue
        if data.startswith(PING):
            events.append(("ping", None))
            data = data[len(PING):]
            continue
        if data.startswith(QUIT):              # the installer: "quit <program>\n"
            end = data.find(b"\n", 0, MAX_QUIT)
            if end < 0:
                return (events, data, False) if len(data) < MAX_QUIT else (events, b"", True)
            events.append(("quit", data[len(QUIT):end].decode("utf-8", "replace").strip()))
            data = data[end + 1:]
            continue
        if (PING.startswith(data) or SHOW.startswith(data) or HEAD.startswith(data)
                or QUIT.startswith(data)):
            return events, data, False       # the start of one: wait for the rest
        if not data.startswith(HEAD):
            return events, b"", True
        end = data.find(b"\n", 0, MAX_HEAD)
        if end < 0:
            return (events, data, False) if len(data) < MAX_HEAD else (events, b"", True)
        digits = data[len(HEAD):end]
        if not digits.isdigit() or len(digits) > 8:
            return events, b"", True
        size = int(digits)
        if size > messages.MAX_MESSAGE:
            return events, b"", True
        if len(data) < end + 1 + size:
            return events, data, False
        body = data[end + 1:end + 1 + size]
        events.append(("message", messages.parse(body)))
        data = data[end + 1 + size:]
    return events, b"", False
