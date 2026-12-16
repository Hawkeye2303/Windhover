"""Only one copy of the app runs (two would fight over the hotkeys).

The first copy holds a lock file in userdata/ (stale locks of a crashed copy are
detected by Qt) and listens on a local named pipe. A second copy finds the lock taken,
sends "show" through the pipe, and exits; the first copy opens its main window.
The pipe is local to this PC and this Windows user: no network involved.

Since v0.73.0 (the installed app, docs/installer.md) the lock file alone isn't enough: the
installed app keeps its userdata in %LOCALAPPDATA%, a source checkout in its own folder, so
their lock files differ. A copy that finds another one already listening on the pipe (or on
the old name's pipe) counts as a second copy too, and the first copy also holds a named
mutex "<pipe name>-app" that the installer checks before it replaces the program files.
"""
import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QLockFile, QObject, QThread, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .browser import pipe as browser_pipe
from .config.paths import USERDATA_DIR
from .local_pipe import SERVER_NAME

LOCK_PATH = USERDATA_DIR / "app.lock"
_MESSAGE = b"show\n"
MUTEX_SUFFIX = "-app"
"""The running app's named mutex: "<pipe name>-app" (the installer's [Code] checks it)."""


def _take_mutex(name: str):
    """A named mutex held while the app runs (Windows; None elsewhere or on failure)."""
    if sys.platform != "win32":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    return kernel32.CreateMutexW(None, False, name) or None


def _drop_mutex(handle) -> None:
    if handle and sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle(handle)


class SingleInstance(QObject):
    activated = Signal()   # another copy asked us to show the main window
    browser_message = Signal(object)
    """A message from the browser extension's native host (v0.74.0): a dict already checked
    against the strict format (browser/messages.py), or None for one that didn't fit."""
    browser_contact = Signal()
    """The native host asked whether the app runs (the extension's status check)."""
    quit_requested = Signal(str)
    """The installer or uninstaller asked the copy of this program to quit (app_control.py,
    v0.74.0): the program path it named; the app quits only when it is its own."""

    def __init__(self, lock_path: Path = LOCK_PATH, server_name: str = SERVER_NAME):
        super().__init__()
        self.server_name = server_name
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(lock_path))
        self._lock.setStaleLockTime(0)   # only a dead owner process makes it stale
        self._server: QLocalServer | None = None
        self._mutex = None

    def acquire(self) -> bool:
        """True if this is the only copy (it then listens for later copies)."""
        if not self._lock.tryLock(0):
            return False
        if self._another_copy_listening():   # another copy with another userdata folder
            self._lock.unlock()
            return False
        self._mutex = _take_mutex(self.server_name + MUTEX_SUFFIX)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        QLocalServer.removeServer(self.server_name)
        self._server.listen(self.server_name)
        self._server.newConnection.connect(self._on_connection)
        return True

    def notify_running(self, timeout_ms: int = 3000) -> bool:
        """Ask the running copy to show its main window. Retries while it is starting up."""
        clock = QElapsedTimer()
        clock.start()
        while clock.elapsed() < timeout_ms:
            socket = QLocalSocket()
            socket.connectToServer(self.server_name)
            if socket.waitForConnected(200):
                sent = socket.write(_MESSAGE) == len(_MESSAGE)
                socket.flush()
                if socket.bytesToWrite():
                    socket.waitForBytesWritten(1000)   # False if already written: not an error
                socket.disconnectFromServer()
                return sent and not socket.bytesToWrite()
            QThread.msleep(150)   # the running copy may still be starting; don't spin
        return False

    def release(self) -> None:
        """Stops listening and frees the lock. A second copy's connection still open (its
        disconnect not yet seen) is closed first: destroying a still-connected pipe socket
        with the server crashed the process on the next event pass on Windows (found by
        the tests, 2026-12-08)."""
        if self._server is not None:
            for socket in self._server.findChildren(QLocalSocket):
                try:
                    socket.readyRead.disconnect()
                    socket.disconnected.disconnect()
                except (RuntimeError, TypeError):
                    pass
                socket.abort()
            self._server.close()
            self._server = None
        _drop_mutex(self._mutex)
        self._mutex = None
        self._lock.unlock()

    def _another_copy_listening(self) -> bool:
        """True when a running copy answers on our pipe (or, for the app's own pipe, on the
        old name's): connected and dropped at once, nothing sent."""
        names = [self.server_name]
        if self.server_name == SERVER_NAME:
            from .migration import old_server_name
            names.append(old_server_name())
        for name in names:
            socket = QLocalSocket()
            socket.connectToServer(name)
            connected = socket.waitForConnected(100)
            socket.abort()
            if connected:
                return True
        return False

    def _on_connection(self) -> None:
        while (socket := self._server.nextPendingConnection()) is not None:
            socket.setProperty("buffer", b"")
            socket.readyRead.connect(lambda s=socket: self._on_message(s))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                self._on_message(socket)

    def _on_message(self, socket: QLocalSocket) -> None:
        """What arrived on one connection: "show" (a second copy), "quit <program>" (the
        installer or uninstaller, app_control.py), or the browser extension's native host's
        frames (browser/pipe.py: a status check, or a message of at most browser.messages'
        size limit). Anything else, or a frame over the limit, ends the connection; nothing
        of it is kept."""
        buffer = bytes(socket.property("buffer") or b"") + bytes(socket.readAll())
        events, rest, bad = browser_pipe.split(buffer)
        for kind, payload in events:
            if kind == "show":
                self.activated.emit()
            elif kind == "quit":
                self.quit_requested.emit(payload)
            elif kind == "ping":
                self.browser_contact.emit()
            elif kind == "message":
                self.browser_message.emit(payload)
        if bad:
            socket.setProperty("buffer", b"")
            socket.abort()
            return
        socket.setProperty("buffer", rest)
