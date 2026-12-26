"""The picker of an unidentified unique in the price window (1.0.1.7, feature/unid-uniques;
docs/price-checker.md "Unidentified uniques").

An unidentified unique whose base carries several uniques (a Diamond: eight) shows one tile
per possible unique, its picture and its name, and nothing else: no prices, and no request
is made to show it. A click on a tile is the user's choice; the app then makes one name
search for that unique (ui/app.py `pick_unique`). The tiles are click-only (no keyboard
focus: the game keeps it) and live only as long as this item is shown; nothing is kept.

Pictures: the same links the Build page uses (`OverlayApp.picture_link`: one a trade search
showed, on GGG's image server, else RePoE-fork's art path), loaded only for a shown picker
through the icon loader's queue and cache (one at a time, the picture pause, the honest
User-Agent; CLAUDE.md section 1 "RePoE pictures"). A tile whose picture is loading, missing
or failed shows a faint placeholder shape in the picture's place (1.0.1.12), its colour from
the window's style sheet (`#uniquePicture`, the theme's muted text), so every theme has it.
Nothing here sends anything: the window asks `request` for each link.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QMouseEvent, QPainter, QPainterPath, QPainterPathStroker, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import QFrame, QGridLayout, QVBoxLayout, QWidget

from . import kit
from .picture_fit import draw_centred
from .widgets import Label

COLUMNS = 3
PICTURE_SIZE = QSize(64, 64)
"""The picture's box in a tile (a unique jewel's art is 1×1; larger art is fitted)."""
TILE_GAP = 6


class PictureBox(QWidget):
    """A unique's picture, drawn fitted and sharp (ui/picture_fit.py). Without one (still
    loading, missing or failed): a faint placeholder shape, a soft rounded square with a
    jewel's outline, in the colour the style sheet gives `#uniquePicture` (1.0.1.12);
    `placeholder=False` leaves it empty instead. The placeholder is painted once per size,
    colour and device pixel ratio, then drawn from that cache."""

    def __init__(self, parent: QWidget, size: QSize = PICTURE_SIZE, placeholder: bool = True):
        super().__init__(parent)
        self.pixmap: QPixmap | None = None
        self.placeholder = placeholder
        self._shape: QPixmap | None = None
        self._shape_key: tuple | None = None
        self.setObjectName("uniquePicture")
        self.setFixedSize(size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self.pixmap = pixmap if pixmap is not None and not pixmap.isNull() else None
        self.update()

    @property
    def shows_placeholder(self) -> bool:
        return self.pixmap is None and self.placeholder

    def changeEvent(self, event) -> None:   # noqa: N802
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._shape_key = None   # a theme switch: the next paint makes it again
        super().changeEvent(event)

    def paintEvent(self, event) -> None:   # noqa: N802
        if self.pixmap is not None:
            p = QPainter(self)
            draw_centred(p, self.pixmap, QRectF(self.rect()))
            p.end()
        elif self.placeholder:
            p = QPainter(self)
            p.drawPixmap(0, 0, self._placeholder())
            p.end()

    def _placeholder(self) -> QPixmap:
        colour = self.palette().color(QPalette.ColorRole.WindowText)
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), colour.rgba(), ratio)
        if self._shape is None or key != self._shape_key:
            self._shape, self._shape_key = placeholder_shape(self.size(), colour, ratio), key
        return self._shape


def placeholder_shape(size: QSize, colour: QColor, ratio: float = 1.0) -> QPixmap:
    """The faint shape of a picture not there (yet): a rounded square washed in `colour`
    and, inside it, a cut jewel's outline (crown, girdle and point), both faint."""
    pixmap = QPixmap(max(1, round(size.width() * ratio)), max(1, round(size.height() * ratio)))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    w, h = size.width(), size.height()
    side = min(w, h) - 8
    box = QRectF((w - side) / 2, (h - side) / 2, side, side)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    wash, edge, ink = QColor(colour), QColor(colour), QColor(colour)
    wash.setAlphaF(0.07)
    edge.setAlphaF(0.18)
    ink.setAlphaF(0.30)
    p.setPen(QPen(edge, 1))
    p.setBrush(wash)
    radius = side * 0.18
    p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def at(x: float, y: float) -> QPointF:
        return QPointF(box.left() + x * side, box.top() + y * side)
    jewel = QPainterPath(at(0.34, 0.30))
    for x, y in ((0.66, 0.30), (0.78, 0.44), (0.50, 0.76), (0.22, 0.44)):
        jewel.lineTo(at(x, y))
    jewel.closeSubpath()
    jewel.moveTo(at(0.22, 0.44))                 # the girdle
    jewel.lineTo(at(0.78, 0.44))
    jewel.moveTo(at(0.40, 0.44))                 # two facets down to the point
    jewel.lineTo(at(0.50, 0.76))
    jewel.lineTo(at(0.60, 0.44))
    pen = QPen(ink, max(1.0, side / 40))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    # one stroke of one path: where lines meet the ink doesn't pile up (no dark dots)
    p.fillPath(QPainterPathStroker(pen).createStroke(jewel).simplified(), ink)
    p.end()
    return pixmap


class UniqueTile(QFrame):
    """One possible unique: its picture over its name. A left click picks it."""
    clicked = Signal(str)

    def __init__(self, name: str, parent: QWidget):
        super().__init__(parent)
        self.name = name
        self.setObjectName("uniqueTile")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)   # the :hover border
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"Search {name}: one search for its unidentified copies.")
        col = QVBoxLayout(self)
        col.setContentsMargins(4, 6, 4, 6)
        col.setSpacing(4)
        self.picture = PictureBox(self)
        col.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignHCenter)
        self.label = Label(name, self, objectName="uniqueName", wordWrap=True,
                           alignment=Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # an explicit small minimum: a long name's hint must never make the three columns
        # wider than the window (they share its width, the names wrap)
        self.label.setMinimumWidth(1)
        self.setMinimumWidth(PICTURE_SIZE.width() + 8)
        kit.font_role(self.label, "body")
        col.addWidget(self.label, 1)

    @property
    def has_picture(self) -> bool:
        return self.picture.pixmap is not None

    def mousePressEvent(self, event: QMouseEvent) -> None:   # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.name)
            event.accept()
            return
        super().mousePressEvent(event)


class UniquePicker(QWidget):
    """The tiles of an unidentified unique's possible uniques, in rows of COLUMNS. It is
    the price window's body while nothing is picked (its scroll area scrolls it when the
    window would leave the screen)."""
    picked = Signal(str)

    def __init__(self, names: tuple[str, ...], links: dict[str, str],
                 parent: QWidget | None = None):
        """`links`: each name's picture link ('' or missing: none known)."""
        super().__init__(parent)
        self.setObjectName("body")
        self.tiles: dict[str, UniqueTile] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 2, 6, 2)
        grid.setSpacing(TILE_GAP)
        for i, name in enumerate(names):
            tile = UniqueTile(name, self)
            tile.clicked.connect(self.picked.emit)
            grid.addWidget(tile, i // COLUMNS, i % COLUMNS)
            self.tiles[name] = tile
        for column in range(COLUMNS):
            grid.setColumnStretch(column, 1)
        self.pictures = PickerPictures(self, {n: u for n, u in links.items() if u})


class PickerPictures:
    """The picker's side of the icon loader's queue (OverlayApp.request_icon): `wants`,
    `set_icon` and `stop`. A plain object, so a picker already replaced (`retire`) is never
    touched: its pictures still queued are skipped unsent."""

    def __init__(self, picker: UniquePicker, links: dict[str, str]):
        self.picker: UniquePicker | None = picker
        self.links = dict(links)
        self._waiting: dict[str, list[str]] = {}
        for name, url in self.links.items():
            self._waiting.setdefault(url, []).append(name)

    def urls(self) -> list[str]:
        return list(self._waiting)

    def request_all(self, request: Callable[[str, "PickerPictures"], None]) -> None:
        """Ask for every picture (the disk cache first, then one download at a time)."""
        for url in self.urls():
            request(url, self)

    def retire(self) -> None:
        """The picker is gone (another item, a pick, the window closed): nothing more."""
        self.picker = None
        self._waiting.clear()

    def wants(self, url: str) -> bool:
        return self.picker is not None and url in self._waiting

    def set_icon(self, url: str, data: bytes | None) -> None:
        names = self._waiting.pop(url, None)
        if self.picker is None or not names:
            return
        pixmap = QPixmap()
        if not (data and pixmap.loadFromData(data, "PNG")):
            return   # missing or broken: the tile keeps its name alone
        for name in names:
            tile = self.picker.tiles.get(name)
            if tile is not None:
                tile.picture.set_pixmap(pixmap)

    def stop(self, text: str) -> None:
        """Pictures stopped (a 429 / 503 from the picture host): the rest stay names."""
        self._waiting.clear()
