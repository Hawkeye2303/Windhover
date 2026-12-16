"""Print the title and window class of the window in front, to verify data/game_window.json.

Run it, then click into the game within a few seconds:
    .venv\\Scripts\\python tools\\show_foreground_window.py [seconds]
Read-only: it only asks Windows for the front window's title and class.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from windhover.hotkeys.game_window import GameWindowMatcher  # noqa: E402
from windhover.hotkeys.win32 import Win32Backend  # noqa: E402


def main() -> None:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 20
    backend, matcher = Win32Backend(), GameWindowMatcher.from_file()
    last = object()
    end = time.monotonic() + seconds
    print(f"Watching the front window for {seconds:.0f} s; switch to the game now.")
    while time.monotonic() < end:
        window = backend.foreground_window()
        if window != last:
            title, cls = window or ("", "")
            print(f"title={title!r}  class={cls!r}  matches PoE2: {matcher.matches(window)}")
            last = window
        time.sleep(0.25)


if __name__ == "__main__":
    main()
