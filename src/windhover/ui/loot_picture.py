"""A loot item's small picture (v0.51.0, the maintainer's request of 2026-12-09; docs/loot.md).

Reuses the Build page's picture code: the link comes from `OverlayApp.picture_link` (a link
a trade search showed, else RePoE's path from Update item names: a unique by its name,
currency and every other item by its base type, so a rare or magic item shows its base's
picture), the bytes only from the icon cache (`OverlayApp.cached_picture`, never a download).
A picture not in the cache yet shows the plain symbol; the expanded run's "Load N pictures"
link downloads the missing ones on the user's click through `OverlayApp.load_pictures`
(one at a time, the picture pause, the honest User-Agent, stopped by 429 / 503). Nothing is
ever downloaded when an item is logged.

Its size (v0.52.1, the maintainer's request: they were far too small): about 1.5 times the
height of a line of text, never below 24 px (logical pixels, so 24 at 100 % scaling and
more at 125 or 150 %), centred on its row (`picture_side`); the same in the loot window.
Drawn through `picture_fit.draw_centred` (v0.55.2): scaled once, smoothly, straight to device
pixels, never enlarged.
"""
from types import SimpleNamespace

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import themes
from .picture_fit import draw_centred


def picture_item(row) -> SimpleNamespace:
    """What `picture_link` needs from a stored loot row (or a parsed item)."""
    get = row.get if hasattr(row, "get") else (lambda k, d=None: row[k] if k in row.keys() else d)
    return SimpleNamespace(name=get("name") or "", base=get("base_type") or get("name") or "",
                           rarity=get("rarity") or "")


MIN_SIDE = 24
"""The smallest picture, in logical pixels (24 px at 100 % scaling)."""


def picture_side(text_height: float) -> int:
    """A picture's side for a line of text this tall: 1.5 times it, at least MIN_SIDE."""
    return max(MIN_SIDE, round(1.5 * text_height))


class LootPicture(QWidget):
    """The picture in a quiet square box, or the plain symbol (a small diamond) when it
    isn't loaded."""

    def __init__(self, side: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.pixmap: QPixmap | None = None
        self.url = ""
        self.setFixedSize(side, side)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_side(self, side: int) -> None:
        self.setFixedSize(side, side)

    def set_data(self, data: bytes | None) -> bool:
        """The picture's bytes (from the cache or a download on the user's click)."""
        pixmap = QPixmap()
        if data and pixmap.loadFromData(data):
            self.pixmap = pixmap
            self.update()
            return True
        return False

    @property
    def shown(self) -> bool:
        return self.pixmap is not None and not self.pixmap.isNull()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(t.line), 1))
        p.setBrush(QColor(t.well))
        p.drawRoundedRect(box, 2, 2)
        if self.shown:   # scaled once, smooth, to device pixels (picture_fit, v0.55.2)
            draw_centred(p, self.pixmap, QRectF(self.rect()).adjusted(1, 1, -1, -1))
        else:   # the plain symbol
            c = box.center()
            r = max(2.0, self.width() * 0.18)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.help))
            p.drawPolygon([c + QPointF(0, -r), c + QPointF(r, 0), c + QPointF(0, r),
                           c + QPointF(-r, 0)])
        p.end()
