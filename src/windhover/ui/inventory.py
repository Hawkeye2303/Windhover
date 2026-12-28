"""The Build page's inventory (layout A3 of the redesign, docs/ui.md "Build").

A component, like ui/kit.py: it reads the theme's tokens to draw itself; the page only hands
it the build's gear. Everything drawn here is ours: the slot frames, the rarity tint and
the item symbols (line drawings made in code). A real item picture is shown only when the
app already has it in its icon cache (GGG's image server, loaded through the price
checker's icon loader); nothing of the game's interface is copied.

- `ItemSlot`: one slot: the item's picture or our symbol on a subtle rarity colour, the
  empty slot's symbol, a mark when the slot was changed with "Equip".
- `Inventory`: the equipment arranged like a character's inventory: weapon and off-hand on
  the sides; helmet, body armour, belt, gloves, boots, amulet and rings in between (a third
  ring only when the build has one). Its size follows its width (whole slot units).
- `SlotRow`: flasks and charms, or the tree's jewels: slots in a row that wraps.
- `ItemTip`: the app's item tooltip (ui/item_card.py) in its own small window, beside
  the hovered slot (item_card.place_beside): it never covers the slot and stays on the
  screen (v0.44.0; before, it stayed inside the page and was squeezed).
"""
import math

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFontMetricsF, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QTextDocumentFragment,
)
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import ingame, kit
from ..system import game_windows
from .item_card import FRAME_MARGINS, ItemCard, fitting_card, place_beside
from .item_view import ItemView
from .picture_fit import draw_centred
from .themes import mix, theme_of
from .widgets import FlowLayout

RARITY_COLOURS = {"Unique": ingame.RARITY["Unique"], "Magic": ingame.RARITY["Magic"],
                  "Rare": ingame.RARITY["Rare"], "Normal": "#ebe3d4"}
"""The in-game windows' rarity colours (ingame.RARITY): the game's meaning, the same in
every window and theme; each has at least 4.5:1 on every theme's surfaces (tested)."""
TINT = 0.16
"""How much of the rarity colour a filled slot's background takes."""


# ---- our item symbols -------------------------------------------------------------------

def _path(*points, close=True) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for x, y in points[1:]:
        path.lineTo(x, y)
    if close:
        path.closeSubpath()
    return path


def _symbol(kind: str) -> QPainterPath:
    """A line drawing on a 24 x 24 grid."""
    p = QPainterPath()
    if kind == "helmet":
        p.moveTo(4, 17)
        p.cubicTo(4, 5, 20, 5, 20, 17)
        p.moveTo(3, 17)
        p.lineTo(21, 17)
        p.moveTo(12, 6.5)
        p.lineTo(12, 17)
        p.moveTo(7, 20)
        p.lineTo(17, 20)
    elif kind == "body":
        p.addPath(_path((8, 4), (4, 7), (5.5, 20), (18.5, 20), (20, 7), (16, 4)))
        p.moveTo(8, 4)
        p.quadTo(12, 9, 16, 4)
        p.moveTo(12, 8)
        p.lineTo(12, 20)
    elif kind == "gloves":
        p.addRoundedRect(QRectF(7, 9, 10, 11), 3, 3)
        for x in (8.5, 11, 13.5):
            p.moveTo(x, 9)
            p.lineTo(x, 4.5)
        p.moveTo(16, 4.5)
        p.lineTo(16, 9)
        p.moveTo(7, 14)
        p.lineTo(4, 11)
    elif kind == "boots":
        p.addPath(_path((8, 3), (8, 15), (4, 18), (4, 21), (20, 21), (20, 18), (14, 15),
                        (14, 3)))
        p.moveTo(8, 7)
        p.lineTo(14, 7)
    elif kind == "belt":
        p.addRoundedRect(QRectF(2.5, 9, 19, 6), 2, 2)
        p.addRect(QRectF(9.5, 7.5, 5, 9))
        p.moveTo(12, 10.5)
        p.lineTo(12, 13.5)
    elif kind == "amulet":
        p.moveTo(5, 3)
        p.quadTo(12, 15, 19, 3)
        p.addEllipse(QPointF(12, 16.5), 3.5, 3.5)
        p.addPath(_path((12, 20), (13, 21.5), (12, 23), (11, 21.5)))
    elif kind == "ring":
        p.addEllipse(QPointF(12, 14), 6.5, 6.5)
        p.addEllipse(QPointF(12, 14), 4.5, 4.5)
        p.addPath(_path((12, 3.5), (14.5, 6.5), (12, 8.5), (9.5, 6.5)))
    elif kind in ("flask_life", "flask_mana", "flask"):
        p.addRect(QRectF(9.5, 2.5, 5, 3))
        p.moveTo(10, 5.5)
        p.lineTo(10, 9)
        p.cubicTo(4, 11, 5, 21, 12, 21)
        p.cubicTo(19, 21, 20, 11, 14, 9)
        p.lineTo(14, 5.5)
        p.moveTo(6.6, 14.5)
        p.lineTo(17.4, 14.5)
    elif kind == "charm":
        p.addPath(_path(*[(12 + 8.5 * math.cos(math.radians(a)), 12.5 + 8.5 * math.sin(
            math.radians(a))) for a in range(-90, 270, 60)]))
        p.addEllipse(QPointF(12, 12.5), 3.2, 3.2)
    elif kind == "jewel":
        p.addPath(_path((5, 9), (8.5, 4.5), (15.5, 4.5), (19, 9), (12, 20)))
        p.moveTo(5, 9)
        p.lineTo(19, 9)
        p.moveTo(9.5, 9)
        p.lineTo(12, 20)
        p.lineTo(14.5, 9)
    elif kind == "bow":
        p.moveTo(8, 2.5)
        p.cubicTo(19, 6, 19, 18, 8, 21.5)
        p.moveTo(8, 2.5)
        p.lineTo(8, 21.5)
        p.moveTo(5, 12)
        p.lineTo(17, 12)
    elif kind == "crossbow":
        p.moveTo(3, 9)
        p.quadTo(12, 3, 21, 9)
        p.moveTo(3, 9)
        p.lineTo(21, 9)
        p.addRect(QRectF(10.5, 6, 3, 15))
    elif kind == "quiver":
        p.addPath(_path((8, 8), (15, 8), (14, 21), (9, 21)))
        for x in (9.5, 11.5, 13.5):
            p.moveTo(x, 8)
            p.lineTo(x + 1, 3)
    elif kind == "staff":
        # an upright mage staff: a long shaft, two curved prongs holding a gem, a collar under
        # the head and a foot cap (upright, so it never reads as a key or a pin)
        p.moveTo(12, 22.6)
        p.lineTo(12, 10.2)
        p.moveTo(9.6, 10.6)
        p.lineTo(14.4, 10.6)
        p.moveTo(12, 10.2)
        p.cubicTo(7.4, 9.6, 6.2, 5.2, 8.4, 1.8)
        p.moveTo(12, 10.2)
        p.cubicTo(16.6, 9.6, 17.8, 5.2, 15.6, 1.8)
        p.moveTo(12, 2.6)
        p.lineTo(14.0, 5.3)
        p.lineTo(12, 8.0)
        p.lineTo(10.0, 5.3)
        p.closeSubpath()
        p.moveTo(10.6, 22.6)
        p.lineTo(13.4, 22.6)
    elif kind == "quarterstaff":
        # a pole drawn as two lines with bands at both ends and in the middle
        p.moveTo(3.5, 19.5)
        p.lineTo(19.5, 3.5)
        p.moveTo(4.5, 20.5)
        p.lineTo(20.5, 4.5)
        p.addRect(QRectF(2.4, 18.4, 3.2, 3.2))
        p.addRect(QRectF(18.4, 2.4, 3.2, 3.2))
        for c in (9.0, 15.0):
            p.moveTo(c - 1.8, c + 2.8)
            p.lineTo(c + 2.8, c - 1.8)
    elif kind == "sword":
        p.moveTo(5.5, 18.5)
        p.lineTo(18.5, 5.5)
        p.lineTo(20, 4)
        p.moveTo(6, 13)
        p.lineTo(11, 18)
        p.moveTo(5.5, 18.5)
        p.lineTo(3.5, 20.5)
    elif kind == "axe":
        p.moveTo(7, 21.5)
        p.lineTo(15, 3)
        p.moveTo(13.6, 6)
        p.cubicTo(21, 4, 21, 13, 17.5, 13.5)
        p.lineTo(12, 10.5)
    elif kind in ("mace", "flail"):
        p.moveTo(6, 21.5)
        p.lineTo(12, 10)
        if kind == "flail":
            p.moveTo(12, 10)
            p.quadTo(16, 9, 15.5, 7)
            p.addEllipse(QPointF(16.5, 5), 2.8, 2.8)
        else:
            p.addEllipse(QPointF(14, 7), 4.2, 4.2)
    elif kind == "dagger":
        p.moveTo(7, 17)
        p.lineTo(16.5, 7.5)
        p.lineTo(17.5, 3.5)
        p.lineTo(13.5, 4.5)
        p.lineTo(7, 11)
        p.moveTo(5, 12.5)
        p.lineTo(11.5, 19)
        p.moveTo(7.5, 16.5)
        p.lineTo(4.5, 19.5)
    elif kind == "wand":
        p.moveTo(5, 20.5)
        p.lineTo(15, 9)
        p.addPath(_path((17, 3), (18, 6), (21, 7), (18, 8), (17, 11), (16, 8), (13, 7),
                        (16, 6)))
    elif kind == "sceptre":
        p.moveTo(6, 21.5)
        p.lineTo(13.5, 10)
        p.addPath(_path((16, 3), (20, 7), (16, 11), (12, 7)))
    elif kind == "spear":
        p.moveTo(4, 21.5)
        p.lineTo(16, 8)
        p.addPath(_path((15, 6.5), (20.5, 2.5), (17.5, 9)))
    elif kind == "claw":
        for dx in (0, 4, 8):
            p.moveTo(6 + dx, 20)
            p.quadTo(4 + dx, 10, 10 + dx, 4)
    elif kind == "talisman":
        p.addRoundedRect(QRectF(8, 3, 8, 18), 3, 3)
        p.addEllipse(QPointF(12, 9), 2, 2)
        p.moveTo(10, 15)
        p.lineTo(14, 15)
    elif kind == "trap":
        p.addEllipse(QPointF(12, 12), 7.5, 7.5)
        for a in range(0, 360, 45):
            r = math.radians(a)
            p.moveTo(12 + 4 * math.cos(r), 12 + 4 * math.sin(r))
            p.lineTo(12 + 7.5 * math.cos(r), 12 + 7.5 * math.sin(r))
    elif kind == "focus":
        p.addEllipse(QPointF(12, 10), 6, 6)
        p.addPath(_path((7, 21), (9, 15.5), (15, 15.5), (17, 21)))
    elif kind == "shield":
        p.moveTo(12, 3)
        p.lineTo(19.5, 6)
        p.cubicTo(19.5, 14, 17, 18.5, 12, 21.5)
        p.cubicTo(7, 18.5, 4.5, 14, 4.5, 6)
        p.closeSubpath()
        p.addEllipse(QPointF(12, 11.5), 3, 3)
    else:   # unknown: a plain diamond
        p.addPath(_path((12, 4), (19, 12), (12, 20), (5, 12)))
    return p


def paint_symbol(p: QPainter, kind: str, rect: QRectF, colour: str, width: float = 1.5) -> None:
    """Our symbol for an item kind, centred in rect, in one colour."""
    side = min(rect.width(), rect.height())
    scale = side / 24
    p.save()
    p.translate(rect.center().x() - 12 * scale, rect.center().y() - 12 * scale)
    p.scale(scale, scale)
    p.setPen(QPen(QColor(colour), width / max(scale, 0.01), Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(_symbol(kind))
    p.restore()


def slot_ground(t) -> str:
    """The dark ground of a slot: a step darker than the theme's fields (mockup A3)."""
    return mix(t.well, t.bg, 0.5)


def symbol_box(inner: QRectF) -> QRectF:
    """The square a symbol is drawn in: most of the slot's short side (a weapon's symbol
    used to be a thin 64 px drawing in a 2 x 4 slot: "the staff looks like a pin")."""
    side = min(inner.width(), inner.height()) * 0.82
    side = min(side, 96.0)
    box = QRectF(0, 0, side, side)
    box.moveCenter(inner.center())
    return box


def symbol_pen(box: QRectF, filled: bool = True) -> float:
    """Line width that grows with the symbol, so a large one isn't hairline-thin."""
    return max(1.4, box.width() / (22 if filled else 26))


# ---- one slot ---------------------------------------------------------------------------

class ItemSlot(kit.Themed, QWidget):
    """A slot: the item's picture or our symbol on a subtle rarity colour, or the empty
    slot's symbol. `units` is its size in inventory cells (2 x 4 for a weapon)."""
    hovered = Signal(object)     # the slot (entered) or None (left)
    menu_requested = Signal(object, object)   # the slot, the global position (right-click)

    def __init__(self, slot: str, units: tuple[float, float] = (1, 1)):
        super().__init__()
        self.slot = slot
        self.units = units
        self.item = None             # pob.builds.GearItem
        self.kind = "unknown"
        self.ghost = ""              # a two-hander's name in an empty off-hand
        self.changed = False
        self.picture: QPixmap | None = None
        self.label = slot            # what the slot is ("Weapon I · main hand")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    # what tests and the tooltip read
    def text(self) -> str:
        item = self.item
        if item is None or item.empty:
            return "empty"
        return item.name + (f" · {item.base}" if item.socket and item.base else "")

    @property
    def colour(self) -> str:
        """The rarity colour of the item's name ('' when empty)."""
        item = self.item
        if item is None or item.empty:
            return ""
        return RARITY_COLOURS.get(item.rarity, RARITY_COLOURS["Normal"])

    def show_item(self, item, kind: str, label: str, changed: bool = False,
                  picture: QPixmap | None = None, ghost: str = "") -> None:
        self.item, self.kind, self.label = item, kind, label
        self.changed, self.picture, self.ghost = changed, picture, ghost
        self.setAccessibleName(f"{label}: {self.text()}")
        self.update()

    def set_picture(self, picture: QPixmap | None) -> None:
        self.picture = picture
        self.update()

    def enterEvent(self, event) -> None:   # noqa: N802
        self.hovered.emit(self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802
        self.hovered.emit(None)
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:   # noqa: N802
        """A right-click (the Build page offers "Find upgrades"; a left click does what it
        did before)."""
        self.menu_requested.emit(self, event.globalPos())
        event.accept()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = max(2.0, min(6.0, float(t.radius_control)))
        filled = self.item is not None and not self.item.empty
        hover = self.underMouse()
        frame = QPainterPath()
        if t.panel == "plate":
            frame = kit.chamfer(r, min(6.0, r.width() / 6))
        else:
            frame.addRoundedRect(r, radius, radius)
        dark = slot_ground(t)
        if filled:   # a dark slot with a subtle gradient of the rarity colour (mockup A3)
            g = QLinearGradient(0, r.top(), 0, r.bottom())
            g.setColorAt(0, QColor(mix(dark, self.colour, TINT)))
            g.setColorAt(1, QColor(mix(dark, self.colour, TINT / 3)))
            p.fillPath(frame, g)
            edge = mix(dark, self.colour, 0.75 if hover else 0.34)
        else:
            p.fillPath(frame, QColor(mix(dark, t.bg, 0.4)))
            edge = t.edge
        if self.changed:
            edge = t.accent
        elif hover and not filled:
            edge = t.accent_hi
        pen = QPen(QColor(edge), 1.5 if (self.changed or hover) else 1)
        if not filled and not self.changed and not hover:
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern([3, 3])
        p.setPen(pen)
        p.drawPath(frame)
        inner = r.adjusted(5, 5, -5, -5)
        if filled and self.picture is not None and not self.picture.isNull():
            draw_centred(p, self.picture, inner)   # once, smooth, device pixels (v0.55.2)
        else:
            box = symbol_box(inner)
            if filled:
                colour = mix(dark, self.colour, 0.8)
            elif self.ghost:
                colour = mix(t.edge, t.muted, 0.5)
            else:
                colour = mix(t.edge, t.muted, 0.3)
            paint_symbol(p, self.kind, box, colour, symbol_pen(box, filled))
        if self.changed:   # a ring with a dot in the top right corner
            c = QPointF(r.right() - 7, r.top() + 7)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawEllipse(c, 4.5, 4.5)
            p.setBrush(QColor(t.bg))
            p.drawEllipse(c, 1.6, 1.6)
        p.end()


# ---- the inventory ----------------------------------------------------------------------

GAP = 0.22
"""Space between slots, in slot units."""
PLACES = {
    "Weapon": (0.0, 0.6, 2, 4),
    "Ring 3": (2.0 + 2 * GAP, 0.6, 1, 1),
    "Helmet": (3.0 + 3 * GAP, 0.0, 2, 2),
    "Amulet": (5.0 + 4 * GAP, 0.6, 1, 1),
    "Ring 1": (2.0 + 2 * GAP, 2.6 + GAP, 1, 1),
    "Body Armour": (3.0 + 3 * GAP, 2.0 + GAP, 2, 3),
    "Ring 2": (5.0 + 4 * GAP, 2.6 + GAP, 1, 1),
    "Offhand": (6.0 + 6 * GAP, 0.6, 2, 4),
    "Gloves": (1.0 + 2 * GAP, 5.0 + 2 * GAP, 2, 2),
    "Belt": (3.0 + 3 * GAP, 5.0 + 2 * GAP, 2, 1),
    "Boots": (5.0 + 4 * GAP, 5.0 + 2 * GAP, 2, 2),
}
"""Each slot's place (x, y, width, height) in slot units: weapon and off-hand on the
sides; helmet, body armour and belt down the middle; amulet and rings beside them; gloves
and boots at the bottom corners."""
SWAPS = {"Weapon Swap": "Weapon", "Offhand Swap": "Offhand"}
"""The second weapon set's slots: in the same places, shown instead of the first set's."""
THIRD_SET = {"Weapon Set 3": "Weapon", "Offhand Set 3": "Offhand"}
"""Path of Building 0.25.0's third weapon set (v0.79.12): the same places again."""
SET_OF = {**{name: 2 for name in SWAPS}, **{name: 3 for name in THIRD_SET}}
OTHER_SETS = {**SWAPS, **THIRD_SET}
WIDE = 8.0 + 6 * GAP
TALL = 7.0 + 2 * GAP
UNIT_MIN, UNIT_MAX = 30, 54
UNIT_BIG = 104
"""The largest unit the page may allow when the window is tall (Inventory.set_max_unit;
v0.44.1: the page grows with the window)."""


class Inventory(QWidget):
    """The equipment slots arranged like a character's inventory. One unit is a ring's
    size; it follows the width (UNIT_MIN to `max_unit` px: UNIT_MAX, raised by the page up to
    UNIT_BIG when the window has the height), so the height follows the width too
    (heightForWidth; the main window itself never reports one)."""

    def __init__(self):
        super().__init__()
        self.slots: dict[str, ItemSlot] = {}
        for name, (_x, _y, w, h) in PLACES.items():
            slot = ItemSlot(name, (w, h))
            slot.setParent(self)
            self.slots[name] = slot
        for name, first in OTHER_SETS.items():
            slot = ItemSlot(name, self.slots[first].units)
            slot.setParent(self)
            slot.hide()
            self.slots[name] = slot
        self.weapon_set = 1
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._unit = UNIT_MAX
        self.max_unit = UNIT_MAX
        self._ring3 = False

    def set_max_unit(self, unit: int) -> None:
        unit = max(UNIT_MAX, min(UNIT_BIG, int(unit)))
        if unit != self.max_unit:
            self.max_unit = unit
            self.updateGeometry()
            self._place()

    def set_third_ring(self, on: bool) -> None:
        self._ring3 = on
        self.slots["Ring 3"].setVisible(on)

    def set_weapon_set(self, n: int) -> None:
        """Show weapon set 1, 2 or 3 (the other sets' slots are hidden, not removed)."""
        self.weapon_set = n if n in (2, 3) else 1
        for other, first in OTHER_SETS.items():
            self.slots[other].setVisible(self.weapon_set == SET_OF[other])
            self.slots[first].setVisible(self.weapon_set == 1)

    def unit_for(self, width: int) -> int:
        return int(max(UNIT_MIN, min(self.max_unit, width / WIDE)))

    def hasHeightForWidth(self) -> bool:   # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:   # noqa: N802
        return math.ceil(self.unit_for(width) * TALL) + 2

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(math.ceil(self.max_unit * WIDE), math.ceil(self.max_unit * TALL) + 2)

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return QSize(math.ceil(UNIT_MIN * WIDE), math.ceil(UNIT_MIN * TALL) + 2)

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        u = self.unit_for(self.width())
        self._unit = u
        left = (self.width() - u * WIDE) / 2
        for name, (x, y, w, h) in PLACES.items():
            self.slots[name].setGeometry(round(left + x * u), round(y * u), round(w * u),
                                         round(h * u))
        for other, first in OTHER_SETS.items():
            self.slots[other].setGeometry(self.slots[first].geometry())

    @property
    def unit(self) -> int:
        return self._unit


class SlotRow(QWidget):
    """Slots in a row that wraps (flasks and charms; the tree's jewels: 17 sockets still
    fit, on more lines)."""

    def __init__(self, spacing: int = 8):
        super().__init__()
        self.flow = FlowLayout(self, spacing=spacing, line_spacing=spacing)
        self.slots: list[ItemSlot] = []
        self.unit = 40
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def set_unit(self, unit: int) -> None:
        if unit != self.unit:
            self.unit = unit
            for slot in self.slots:
                self._size(slot)
            self.flow.invalidate()
            self.updateGeometry()

    def _size(self, slot: ItemSlot) -> None:
        w, h = slot.units
        slot.setFixedSize(round(w * self.unit), round(h * self.unit))

    def set_slots(self, slots: list[ItemSlot]) -> None:
        while self.flow.count():
            item = self.flow.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None and widget not in slots:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.slots = list(slots)
        for slot in self.slots:
            self._size(slot)
            self.flow.addWidget(slot)
            slot.show()
        self.flow.invalidate()
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:   # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:   # noqa: N802
        # at most its own maximum width (the page spreads the jewels evenly with it): a
        # layout may offer more, but the row is never laid out wider
        return self.flow.heightForWidth(min(width, self.maximumWidth()))

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return self.flow.minimumSize()


# ---- the item tooltip -------------------------------------------------------------------

class ItemTip(kit.Themed, QFrame):
    """The Build page's item tooltip: the app's one item tooltip (ui/item_card.py, the same
    as the price window's results) in the window's panel style, its edge in the item's
    rarity colour. Its own small window (v0.44.0, like the game's item box): it never takes
    focus, ignores the mouse and may reach past the main window's edge; it sits beside the
    hovered slot, left or right where there is more room, without covering it, and stays
    on that slot's screen. The page owns it (its theme is the page's). The page hands it
    the item's view (ui/item_view.from_pob) and the pictures it already has (never a
    download on hover)."""
    MARGINS = FRAME_MARGINS

    def __init__(self, parent: QWidget):
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setProperty("role", "itemTip")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        col = QVBoxLayout(self)
        col.setContentsMargins(*self.MARGINS)
        col.setSpacing(0)
        self.card: ItemCard | None = None
        self.anchor = None
        self._edge = ""
        self.hide()

    def show_for(self, slot: ItemSlot, area: QRect | None = None,
                 view: ItemView | None = None, pictures: dict | None = None) -> None:
        """Fill in the slot's item and place it beside the slot on its screen. `area` is
        no longer used (the tooltip is its own window). `pictures`: link -> QPixmap of the
        pictures already loaded."""
        item = slot.item
        if view is None:   # an empty slot, or a caller without PoB's data
            view = ItemView(slot.label if item is None or item.empty else item.name,
                            "" if item is None or item.empty else item.base,
                            "Normal" if item is None or item.empty else item.rarity)
        if item is None or item.empty:
            view.note = (f"Empty: {slot.ghost} is two-handed." if slot.ghost
                         else "Empty slot.")
        self.show_view(slot, view, pictures)

    def show_view(self, anchor: QWidget, view: ItemView, pictures: dict | None = None,
                  rect: QRect | None = None) -> None:
        """The item's view beside `anchor` (or beside `rect`, global, e.g. a row of a
        drop-down's list; v0.67.0, Find upgrades' slot list), on the anchor's screen."""
        t = theme_of(self)
        colour = ingame.rarity_colour(view.rarity, t)
        self._edge = mix(t.panel_fill, colour, 0.55)
        if self.card is not None:
            self.card.hide()
            self.layout().removeWidget(self.card)
            self.card.deleteLater()
        left, top, right, bottom = self.MARGINS
        screen = self._screen_area(anchor)
        # no item picture (v0.44.3, the maintainer's wish: the page shows it large right beside
        # the tooltip); the values centred; the runes keep their small pictures
        self.card = fitting_card(view, t, self, max_height=screen.height() - top - bottom,
                                 show_picture=False)
        for url, pixmap in (pictures or {}).items():
            self.card.set_pixmap(url, pixmap)
        self.layout().addWidget(self.card)
        self.card.show()
        self.anchor = anchor
        width = self.card.width() + left + right
        self.setFixedWidth(width)
        for child in self.findChildren(QWidget):
            if child.layout() is not None:
                child.layout().invalidate()
        self.layout().activate()
        height = (self.layout().heightForWidth(width)
                  if self.layout().hasHeightForWidth() else self.sizeHint().height())
        beside = rect if rect is not None else QRect(anchor.mapToGlobal(QPoint(0, 0)),
                                                     anchor.size())
        spot = place_beside(beside, QSize(width, height), screen)
        self.setGeometry(QRect(spot, QSize(width, height)))
        self.show()
        self.raise_()

    @staticmethod
    def _screen_area(slot: QWidget) -> QRect:
        centre = slot.mapToGlobal(slot.rect().center())
        screen = (QGuiApplication.screenAt(centre) or slot.window().screen()
                  or QGuiApplication.primaryScreen())
        return screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)

    def lines(self) -> list[str]:
        """The shown lines' plain text (tests)."""
        if self.card is None:
            return []
        return [QTextDocumentFragment.fromHtml(l.text()).toPlainText()
                for l in self.card.findChildren(QLabel) if l.isVisibleTo(self)]

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self.rect()), theme_of(self), 1.0,
                           edge=self._edge or None)
        p.end()


def text_width(widget: QWidget, value: str) -> int:
    return math.ceil(QFontMetricsF(widget.font()).horizontalAdvance(value))
