"""One picture of the game window's left part, in memory (docs/remnant-ocr.md "Rules it
keeps"). The only place in this project that reads the screen.

Called only by the app's price check (ui/runeshape.py) after a press of the price key (Ctrl+D
unless changed) whose copy brought nothing, once per press, with the setting on. The window in
front must be PoE2 (its title and class, as the hotkeys check; the game's process is never
opened). Never another window, never the desktop beyond the game's area. The system's calls are
its `picture` part (system/windows/picture.py), which only this file may use.
"""
from collections.abc import Callable
from dataclasses import dataclass

from .. import system

NOT_IN_FRONT = "Path of Exile 2 isn't the window in front."
TOO_SMALL = "The game window is too small to read."
BLACK = ("Couldn't read the game's picture: it came back black (exclusive fullscreen isn't "
         "supported; use windowed fullscreen).")
FAILED = "Couldn't read the game's picture."


class CaptureError(Exception):
    """No picture: the reason is shown to the user as it is."""


@dataclass(frozen=True)
class Frame:
    """A picture in memory: 32-bit BGRA rows, top to bottom, no padding."""
    width: int
    height: int
    bgra: bytes = b""
    left: int = 0
    top: int = 0
    """Where the picture's top-left pixel is on the screen (physical pixels)."""
    window: tuple[int, int, int, int] = (0, 0, 0, 0)
    """The game window's client area on the screen: x, y, width, height (physical pixels)."""

    def is_black(self) -> bool:
        """True when (nearly) every sampled pixel is black: nothing was captured."""
        data = self.bgra
        if not data:
            return True
        step = max(4, (len(data) // 4 // 4000) * 4)
        return max(max(data[i], data[i + 1], data[i + 2]) for i in range(0, len(data) - 3, step)) < 12


def capture_game_left(is_game: Callable[[tuple[str, str] | None], bool], width_part: float,
                      height_part: float,
                      reach: Callable[[int, int], int] | None = None) -> Frame:
    """One picture of the PoE2 window's client area, its left `width_part` and top
    `height_part`; at least `reach(width, height)` pixels wide (for the Ritual window).
    `is_game` gets (title, class) of the window in front (the hotkeys'
    GameWindowMatcher.matches). Raises CaptureError with the reason."""
    if system.picture.missing:
        raise CaptureError(FAILED)
    front = system.picture.window_in_front()
    if front is None or not is_game(front[1:]):
        raise CaptureError(NOT_IN_FRONT)
    window = front[0]
    area = system.picture.client_area(window)
    if area is None:
        raise CaptureError(FAILED)
    x, y, full_w, full_h = area
    w, h = int(full_w * width_part), int(full_h * height_part)
    if reach is not None:
        w = min(max(w, reach(full_w, full_h)), full_w)
    if w < 64 or h < 64:
        raise CaptureError(TOO_SMALL)
    frame = Frame(w, h, _copy_screen(window, x, y, w, h), x, y, area)
    if frame.is_black():
        raise CaptureError(BLACK)
    return frame


def _copy_screen(window: int, x: int, y: int, w: int, h: int) -> bytes:
    """The one call that reads the screen (tests/__init__.py replaces it for the whole suite)."""
    try:
        return system.picture.pixels(window, x, y, w, h)
    except OSError as exc:
        raise CaptureError(FAILED) from exc
