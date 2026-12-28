"""Reading the text in a picture in memory, on this PC (docs/remnant-ocr.md): the system's own text
recognition, its `text_recognition` part (Windows: system/windows/text_recognition.py). No
network, no file. English only (the game's English text).
"""
from .. import system
from ..runeshape.panel import OcrLine


class OcrUnavailable(Exception):
    """Text recognition can't run here; the reason is shown as it is."""


def __getattr__(name: str) -> str:
    """`NOT_INSTALLED`: the one line shown when the system has text recognition, but not for
    English. The part's own, so asked for each time."""
    if name == "NOT_INSTALLED":
        return system.text_recognition.NOT_INSTALLED
    raise AttributeError(name)


def english_available() -> bool:
    """Can English text be read here? Asked when the setting is turned on and on each press that
    would take a picture."""
    return system.text_recognition.english_available()


def recognize(bgra: bytes, width: int, height: int, scale: float = 1.0) -> list[OcrLine]:
    """The lines read from a 32-bit BGRA picture (rows top to bottom, no padding). `scale`:
    the picture was enlarged by this much; the boxes are given back in the original's
    pixels. Raises OcrUnavailable."""
    if len(bgra) != width * height * 4:
        raise ValueError("the picture's size doesn't match its pixels")
    return system.text_recognition.recognize(bgra, width, height, scale)
