"""What the browser extension's helper (browser/host.py) needs from Linux. Stdlib only, no Qt: the
browser starts it and it must be there fast."""
import os
import socket

from ..missing import browser_host as _none


def open_app(name: str):
    """The running app's local socket (QLocalServer's, in the temporary folder), for writing."""
    path = os.path.join(os.environ.get("TMPDIR") or "/tmp", name)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        try:
            connection.connect(path)
        except ConnectionRefusedError as exc:   # left over from an app that crashed
            raise FileNotFoundError(path) from exc
        return connection.makefile("wb")   # keeps it open until its own close()


# There is no installer that has to replace a running program's files: nothing to stop.
watch, Stop, end_hosts = _none.watch, _none.Stop, _none.end_hosts
