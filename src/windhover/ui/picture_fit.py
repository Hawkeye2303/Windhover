"""Item pictures drawn sharp at any display scale (v0.55.2, the maintainer's report: the currency
pictures looked grainy and blocky while the files are clean).

The cause: every place drew the original picture (47 or 108 px) into a smaller box with
`QPainter.drawPixmap(target, pixmap, source)` and the SmoothPixmapTransform hint, i.e. a
bilinear filter on each paint. Bilinear filtering reads only the 4 nearest source pixels
for each pixel drawn, so shrinking by 2 to 4.5 times skips most of the picture: grainy,
blocky edges (on a fine test pattern 26 to 46 of 255 per colour channel away from a smooth
scale). Not the display scale and not scaling twice (the pictures carried pixel ratio 1,
scaled once with the painter), though at 125 % and 150 % a picture could also land between
device pixels and be resampled once more.

Now: the picture is scaled **once**, from the original, with Qt's smooth scaling (area
averaging when shrinking), proportions kept, straight to the final size in device pixels;
its device pixel ratio is set so it is drawn 1:1, placed on whole device pixels, with no
filter. A picture smaller than the box is never enlarged: it is centred at its own size.
The transparent background stays (32-bit premultiplied alpha). Scaled results are cached
per picture, size and scale (`CACHE_MAX`, least recently used dropped first).
"""
from __future__ import annotations

import math
from collections import OrderedDict

from PySide6.QtCore import QPointF, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap

CACHE_MAX = 400
_cache: OrderedDict[tuple, QPixmap] = OrderedDict()


def fitted(pixmap: QPixmap, box: QSizeF, dpr: float) -> QPixmap:
    """The picture scaled once to fit `box` (logical pixels) at the device pixel ratio
    `dpr`: smooth, proportions kept, never larger than the original; its device pixel ratio
    set, so it is drawn without any further scaling."""
    if pixmap is None or pixmap.isNull():
        return pixmap
    dpr = max(1.0, float(dpr))
    target = QSize(max(1, math.floor(box.width() * dpr + 1e-6)),
                   max(1, math.floor(box.height() * dpr + 1e-6)))
    source = QSize(pixmap.width(), pixmap.height())   # the file's own pixels
    size = source.scaled(target, Qt.AspectRatioMode.KeepAspectRatio)
    if size.width() >= source.width() or size.height() >= source.height():
        size = source                                  # never enlarged: centred instead
    key = (pixmap.cacheKey(), size.width(), size.height(), round(dpr, 4))
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    if size != source:
        image = image.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    out = QPixmap.fromImage(image)
    out.setDevicePixelRatio(dpr)
    _cache[key] = out
    while len(_cache) > CACHE_MAX:
        _cache.popitem(last=False)
    return out


def draw_centred(p: QPainter, pixmap: QPixmap, box: QRectF) -> QRectF:
    """Draw the picture fitted into `box` (logical pixels of the painter), centred, its top
    left corner on a whole device pixel, without a filter. Returns where it went."""
    device = p.deviceTransform()
    # device pixels per logical pixel: the display scale (and any scale of the painter);
    # read from the painter, not its device, so a widget rendered into a picture is right too
    dpr = max(math.hypot(device.m11(), device.m12()), math.hypot(device.m21(), device.m22()))
    if dpr <= 0:
        dpr = p.device().devicePixelRatioF() if p.device() is not None else 1.0
    fit = fitted(pixmap, box.size(), dpr)
    if fit is None or fit.isNull():
        return QRectF()
    w, h = fit.width() / fit.devicePixelRatio(), fit.height() / fit.devicePixelRatio()
    corner = QPointF(box.center().x() - w / 2, box.center().y() - h / 2)
    snapped = device.map(corner)
    snapped = QPointF(round(snapped.x()), round(snapped.y()))
    inverse, ok = device.inverted()
    if ok:
        corner = inverse.map(snapped)
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    p.drawPixmap(corner, fit)
    p.restore()
    return QRectF(corner, QSizeF(w, h))


def cache_size() -> int:
    return len(_cache)
