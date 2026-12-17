"""Discord's local connection (feature/discord-presence; docs/discord-presence.md).

The Discord desktop app listens on a named pipe on this PC, `\\\\?\\pipe\\discord-ipc-0`
(up to `-9` when several Discord apps run). Each message is a frame: two little-endian
32-bit numbers, the opcode and the length of what follows, then that much UTF-8 JSON. The
client says hello once (opcode 0, `{"v": 1, "client_id": …}`), Discord answers READY, and
from then on a SET_ACTIVITY command (opcode 1) shows or clears the presence; Discord
answers each command with the same nonce. Closing the pipe also clears it.

Nothing here opens a network connection: a named pipe is local to this PC. One worker
thread (`PresenceLink`) holds the pipe while something is shown; it sleeps on a queue
(no timer, no polling) and does one thing per request. When Discord isn't running the
request is dropped: the next try is the next request, made only when what is shown
changes (presence.py). No retry loop, no message box.
"""
import json
import os
import queue
import struct
import threading
import uuid

OP_HANDSHAKE, OP_FRAME, OP_CLOSE, OP_PING, OP_PONG = range(5)
PIPE_PREFIX = "\\\\?\\pipe\\discord-ipc-"
PIPE_COUNT = 10
PIPE_ENV = "WINDHOVER_DISCORD_PIPE"
"""A different pipe name prefix (tests: never the real Discord, tests/__init__.py)."""
MAX_FRAME = 64 * 1024
"""Discord's answers are a few KB; a longer frame means something else is on the pipe."""
MAX_ANSWERS = 8
"""Frames read while looking for the answer to one command (a PING or an old answer first)."""
TEXT_MAX = 128
"""Discord's longest details and state text."""

NOT_RUNNING = "Discord isn't running (or isn't reachable): tried again at the next change."
SHOWN = "Shown in Discord."
CLEARED = ("Nothing shown now: the game isn't running, or no part is ticked, or nothing "
           "is known yet.")


class IpcError(Exception):
    """Discord answered with an error, closed the connection, or sent something unreadable."""


def pipe_prefix() -> str:
    return os.environ.get(PIPE_ENV) or PIPE_PREFIX


def open_pipe(prefix: str | None = None):
    """The first of the Discord app's pipes that opens, as a binary stream; None when none
    does (Discord isn't running). Opening a missing pipe fails at once: nothing waits."""
    prefix = prefix or pipe_prefix()
    for i in range(PIPE_COUNT):
        try:
            return open(f"{prefix}{i}", "r+b", buffering=0)
        except OSError:
            continue
    return None


def encode(op: int, payload: dict) -> bytes:
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return struct.pack("<II", op, len(body)) + body


def _read_exact(stream, size: int) -> bytes:
    data = b""
    while len(data) < size:
        part = stream.read(size - len(data))
        if not part:
            raise IpcError("Discord closed the connection.")
        data += part
    return data


def read_frame(stream) -> tuple[int, dict]:
    op, length = struct.unpack("<II", _read_exact(stream, 8))
    if length > MAX_FRAME:
        raise IpcError(f"An answer of {length} bytes: not Discord's.")
    try:
        payload = json.loads(_read_exact(stream, length).decode("utf-8")) if length else {}
    except (UnicodeDecodeError, ValueError) as exc:
        raise IpcError(f"An unreadable answer ({exc}).") from None
    return op, payload if isinstance(payload, dict) else {}


def clip(text: str) -> str:
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX - 1] + "…"


class Connection:
    """One said-hello connection to the Discord app over an open stream."""

    def __init__(self, stream, client_id: str, pid: int):
        self.stream = stream
        self.pid = pid
        stream.write(encode(OP_HANDSHAKE, {"v": 1, "client_id": client_id}))
        op, payload = self._read()
        if op != OP_FRAME or payload.get("evt") != "READY":
            raise IpcError(_reason(payload) or "Discord didn't say READY.")

    def set_activity(self, activity: dict | None) -> None:
        """Show `activity`, or clear what is shown with None. Waits for Discord's answer."""
        nonce = uuid.uuid4().hex
        args: dict = {"pid": self.pid}
        if activity is not None:
            args["activity"] = activity
        self.stream.write(encode(OP_FRAME, {"cmd": "SET_ACTIVITY", "args": args,
                                            "nonce": nonce}))
        for _ in range(MAX_ANSWERS):
            op, payload = self._read()
            if op == OP_FRAME and payload.get("nonce") == nonce:
                if payload.get("evt") == "ERROR":
                    raise IpcError(_reason(payload) or "Discord refused the presence.")
                return
        raise IpcError("Discord didn't answer the presence.")

    def close(self) -> None:
        try:
            self.stream.write(encode(OP_CLOSE, {}))
        except (OSError, ValueError):
            pass
        try:
            self.stream.close()
        except OSError:
            pass

    def _read(self) -> tuple[int, dict]:
        while True:
            op, payload = read_frame(self.stream)
            if op == OP_PING:
                self.stream.write(encode(OP_PONG, payload))
                continue
            if op == OP_CLOSE:
                raise IpcError(_reason(payload) or "Discord closed the connection.")
            return op, payload


def _reason(payload: dict) -> str:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    message = data.get("message") if isinstance(data, dict) else None
    code = data.get("code") if isinstance(data, dict) else None
    if not message:
        return ""
    return f"Discord said: {message}" + (f" ({code})" if code is not None else "")


class PresenceLink:
    """The worker that talks to Discord: show(activity), show(None) to clear, close().

    A daemon thread, started at the first request, blocked on its queue between requests.
    It holds the pipe only while something is shown (cleared: the pipe is closed, so Discord
    forgets the presence even if the clear itself was lost). `state` says how the last
    request went, for Settings (one short sentence)."""

    def __init__(self, client_id: str, *, opener=open_pipe, pid: int | None = None):
        self.client_id = client_id
        self._opener = opener
        self._pid = os.getpid() if pid is None else pid
        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._idle = threading.Event()
        self._idle.set()
        self.state = CLEARED
        self.connects = 0
        """Times a pipe was opened (tests: no retry loop)."""

    def show(self, activity: dict | None) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="discord-presence",
                                            daemon=True)
            self._thread.start()
        self._idle.clear()
        self._queue.put(("show", activity))

    def close(self, wait: float = 0.5) -> None:
        """Clear and let go of the pipe; waits at most `wait` s (a hung Discord: the thread
        ends with the process, and the pipe's close clears the presence then)."""
        if self._thread is None:
            return
        self._idle.clear()
        self._queue.put(("close", None))
        self._thread.join(wait)
        self._thread = None

    def wait_idle(self, timeout: float = 2.0) -> bool:
        """Every request so far handled (tests, and Settings' line after a click)."""
        return self._idle.wait(timeout)

    def _run(self) -> None:
        conn: Connection | None = None
        while True:
            kind, activity = self._queue.get()
            try:
                if kind == "close" or activity is None:
                    if conn is not None:
                        try:
                            conn.set_activity(None)
                        except (OSError, ValueError, IpcError):
                            pass
                        conn.close()
                        conn = None
                    self.state = CLEARED
                    if kind == "close":
                        return
                else:
                    conn = self._send(conn, activity)
            except Exception as exc:   # never kill the worker; say what happened
                if conn is not None:
                    conn.close()
                    conn = None
                self.state = f"Discord presence failed: {exc}"
            finally:
                if self._queue.empty():
                    self._idle.set()

    def _send(self, conn: Connection | None, activity: dict) -> Connection | None:
        if conn is not None:
            try:
                conn.set_activity(activity)
                self.state = SHOWN
                return conn
            except IpcError as exc:
                if "closed the connection" not in str(exc):
                    self.state = str(exc)   # Discord answered: the connection is fine
                    return conn
                conn.close()
            except (OSError, ValueError):   # the pipe broke (Discord quit or restarted)
                conn.close()
        # one fresh connection for this request (Discord may have been restarted)
        stream = self._opener()
        if stream is None:
            self.state = NOT_RUNNING
            return None
        self.connects += 1
        try:
            conn = Connection(stream, self.client_id, self._pid)
            conn.set_activity(activity)
        except (OSError, ValueError, IpcError) as exc:
            try:
                stream.close()
            except OSError:
                pass
            self.state = str(exc) if isinstance(exc, IpcError) else NOT_RUNNING
            return None
        self.state = SHOWN
        return conn
