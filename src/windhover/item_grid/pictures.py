"""An item's picture (PNG) -> what its fingerprint is made of, as the game shows it over an
item square (docs/ritual-prices.md "Never a guess"). The file is untrusted: its size, type and
dimensions are checked before it is unpacked. Pictures are never saved by the app.
"""
from . import fingerprints as fp

MOST_BYTES = 3_000_000
PNG = b"\x89PNG\r\n\x1a\n"
SMALLEST, LARGEST = 60, 640
"""Pixels a side: 104 a square and a 2 px edge, up to 3 × 5 squares; a few are 80 a square
(seen: 80 to 560)."""
LINEAR = [v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4
          for v in range(256)]


class BadPicture(ValueError):
    """Not a picture of an item."""


def _shown(v: float) -> float:
    v = max(v, 0.0)
    return 255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055)


def read_picture(data: bytes):
    """((w, h) in squares, red, green, blue 0-255 at `points(w, h)`): made smaller and blended
    with the item background in linear light (measured: 0.96-0.995 alike, against 0.92-0.98
    without)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage, QImageReader
    if len(data) > MOST_BYTES or not data.startswith(PNG):
        raise BadPicture("it isn't a PNG picture")
    buffer = QBuffer()          # setData copies; QBuffer(array) would only point at it
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, b"png")
    size = reader.size()
    if not all(SMALLEST <= n <= LARGEST for n in (size.width(), size.height())):
        raise BadPicture("its size isn't an item picture's")
    image = reader.read()
    if image.isNull():
        raise BadPicture("it can't be read")
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    width, height = image.width(), image.height()
    square = 106 if width > 100 else width
    w, h = max(1, round(width / square)), max(1, round(height / square))
    if w > 3 or h > 5:
        raise BadPicture("its size isn't an item picture's")
    pixels, step = bytes(image.constBits()), image.bytesPerLine()
    nx, ny = fp.points(w, h)
    alpha = [[a / 255 for a in pixels[j * step + 3:j * step + width * 4 + 3:4]]
             for j in range(height)]
    if max(map(max, alpha)) < 0.1:
        raise BadPicture("it is empty")
    clear = [1 - a for a in fp.shrink(alpha, nx, ny)]
    out = []
    for k, back in ((2, fp.BACKGROUND[0]), (1, fp.BACKGROUND[1]), (0, fp.BACKGROUND[2])):
        rows = [[LINEAR[v] * a for v, a in zip(pixels[j * step + k:j * step + width * 4 + k:4],
                                               alpha[j])] for j in range(height)]
        light = LINEAR[int(back)]
        out.append([_shown(v + light * c) for v, c in zip(fp.shrink(rows, nx, ny), clear)])
    return (w, h), *out
