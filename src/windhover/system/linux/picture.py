"""The pixels of the game's window on X11, called by screen/capture.py alone, which has the rules:
XGetImage of a part of the screen, as the screen shows it. The game isn't asked for anything."""
from .x11 import X11


def window_in_front() -> tuple[int, str, str] | None:
    x = X11.shared()
    front = x.windows("_NET_ACTIVE_WINDOW")
    named = x.title_and_class(front[0]) if front else None
    return (front[0], *named) if named else None


def client_area(window: int) -> tuple[int, int, int, int] | None:
    return X11.shared().area(window)


def pixels(window: int, x: int, y: int, w: int, h: int) -> bytes:
    return X11.shared().pixels(x, y, w, h)
