"""Windows' own text recognition (Windows.Media.Ocr) on a picture in memory, on this PC
(docs/remnant-ocr.md). Through the pywinrt packages (winrt-runtime and six
winrt-Windows.* packages, decided by the maintainer 2026-12-15). No network, no file.

English only (the game's English text); the recogniser must be installed in Windows
(Settings → Time & language → Language → English, or its Optical character recognition
feature). `english_available` says whether it is; the app never installs it.
"""
import asyncio
import sys
import threading

from ..runeshape.panel import OcrLine

LANGUAGE = "en-US"
# The one line the price window and Settings show when it's missing (1.0.1.31, the user's
# wording). Nothing is ever installed by the app.
NOT_INSTALLED = ("Reading the Runeshape panel needs Windows' English text recognition. Windows "
                 "Settings → Time & language → Language → add English (or its Optical "
                 "character recognition feature).") if sys.platform != "darwin" else (
    "Reading the Ritual window and the Runeshape panel isn't available on macOS yet.")
NO_PACKAGES = "The text recognition packages (winrt) aren't installed."

_lock = threading.Lock()
_engine = None


class OcrUnavailable(Exception):
    """Text recognition can't run here; the reason is shown as it is."""


def _english_tag() -> str | None:
    """The tag of an installed English recogniser (en-US first), or None."""
    from winrt.windows.media.ocr import OcrEngine
    tags = [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    english = [t for t in tags if t.casefold().startswith("en")]
    if not english:
        return None
    return LANGUAGE if LANGUAGE in english else english[0]


def english_available() -> bool:
    """Is Windows' English recogniser installed? (False without the packages too.) Asked when
    the setting is turned on and on each press that would take a picture."""
    if _engine is not None:
        return True
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
    except ImportError:
        return False
    try:
        tag = _english_tag()
        return tag is not None and OcrEngine.try_create_from_language(Language(tag)) is not None
    except OSError:
        return False


def _get_engine():
    global _engine
    with _lock:
        if _engine is None:
            try:
                from winrt.windows.globalization import Language
                from winrt.windows.media.ocr import OcrEngine
            except ImportError as exc:
                raise OcrUnavailable(NO_PACKAGES) from exc
            engine = None
            try:
                tag = _english_tag()
                if tag is not None:
                    engine = OcrEngine.try_create_from_language(Language(tag))
            except OSError:
                pass
            if engine is None:
                raise OcrUnavailable(NOT_INSTALLED)
            _engine = engine
        return _engine


def recognize(bgra: bytes, width: int, height: int, scale: float = 1.0) -> list[OcrLine]:
    """The lines read from a 32-bit BGRA picture (rows top to bottom, no padding). `scale`:
    the picture was enlarged by this much; the boxes are given back in the original's
    pixels. Raises OcrUnavailable."""
    if len(bgra) != width * height * 4:
        raise ValueError("the picture's size doesn't match its pixels")
    engine = _get_engine()
    from winrt.windows.graphics.imaging import (BitmapAlphaMode, BitmapPixelFormat,
                                                SoftwareBitmap)
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import Buffer
    if max(width, height) > OcrEngine.max_image_dimension:
        raise ValueError("the picture is too large for the text recognition")
    buffer = Buffer(len(bgra))
    buffer.length = len(bgra)
    memoryview(buffer)[:] = bgra
    bitmap = SoftwareBitmap.create_copy_from_buffer(buffer, BitmapPixelFormat.BGRA8, width,
                                                    height, BitmapAlphaMode.PREMULTIPLIED)

    async def run():
        return await engine.recognize_async(bitmap)

    result = asyncio.run(run())
    lines = []
    for line in result.lines:
        words = [(w.text, w.bounding_rect) for w in line.words]
        if not words:
            continue
        x0 = min(r.x for _, r in words)
        y0 = min(r.y for _, r in words)
        x1 = max(r.x + r.width for _, r in words)
        y1 = max(r.y + r.height for _, r in words)
        lines.append(OcrLine(line.text, x0 / scale, y0 / scale, (x1 - x0) / scale,
                             (y1 - y0) / scale,
                             tuple((t, r.x / scale, r.width / scale) for t, r in words)))
    return lines
