"""Print the title and window class of the window in front, to verify data/game_window.json.

Run it, then click into the game within a few seconds:
    .venv\\Scripts\\python tools\\show_foreground_window.py [seconds]
Read-only: it only asks Windows for the front window's title and class.

On macOS (.venv/bin/python tools/show_foreground_window.py) it prints the front app's bundle id
as the class, and first what the port needs: the permission to send keys and Client.txt.
Nothing is sent to any app.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from windhover.hotkeys.game_window import GameWindowMatcher  # noqa: E402


def make_backend():
    if sys.platform != "darwin":
        from windhover.hotkeys.win32 import Win32Backend
        return Win32Backend(), time.sleep
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    from windhover import client_txt_finder
    from windhover.hotkeys.macos import MacBackend
    from windhover.ui import macos_window
    macos_window.prepare()
    qt_app = QApplication([])
    macos_window.started()
    backend = MacBackend()
    print(f"May send keys (needed to copy items) to: {backend.api.key_access()}")
    print(f"Client.txt: {client_txt_finder.find() or 'not found'}")

    def wait(wait_s: float, _app=qt_app) -> None:   # macOS tells an app what is in front
        loop = QEventLoop()                         # only while its event loop runs
        QTimer.singleShot(int(wait_s * 1000), loop.quit)
        loop.exec()
    return backend, wait


def main() -> None:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 20
    (backend, wait), matcher = make_backend(), GameWindowMatcher.from_file()
    last = object()
    end = time.monotonic() + seconds
    print(f"Watching the front window for {seconds:.0f} s; switch to the game now.")
    while time.monotonic() < end:
        window = backend.foreground_window()
        if window != last:
            title, cls = window or ("", "")
            print(f"title={title!r}  class={cls!r}  matches PoE2: {matcher.matches(window)}")
            last = window
        wait(0.25)


if __name__ == "__main__":
    main()
