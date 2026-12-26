"""The item tooltip's content, one component for the whole app (v0.36.0): the price
window's results (price_window.ItemTooltip) and the Build page (inventory.ItemTip) both show
an `ItemCard` of a `ui/item_view.ItemView` in their own small window.

Shaped like the game's own item box (v0.44.0, the maintainer's request of 2026-12-08), with our
own drawing (no GGG frame, separator or socket artwork):
- one narrow column, only as wide as the text needs (the window 380 to 440 px at 100 %
  scaling: CARD_MIN / CARD_MAX plus the frame's margins); long lines wrap, none is cut;
- a header band in the rarity's colour with the name and the base;
- the item's values (class and item level, properties, requirements), centred, with a
  small picture beside them on the left, never behind text;
- then the enchants, the runes (a compact list: a small ring with the rune's picture and
  its full name, one per line, then their effects), the implicits, the mods and the flags
  (Corrupted …), each group after a thin separator line, everything centred;
- a mod's tier sits at the left edge and its kind's word (fractured, crafted, desecrated)
  at the right edge, with a short bar in that colour in the gutter; the line keeps the
  same room on both sides, so the text stays centred;
- roll ranges in a line are dimmed.

It always fits the screen's height (`fitting_card`): a long item gets tighter spacing,
then no picture, then slightly smaller text; never two columns, never a cut line.
"""
from __future__ import annotations

import re
from html import escape

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import ingame, themes
from .item_view import ItemView, Section, TooltipLine
from .picture_fit import draw_centred
from .widgets import Label

FRAME_MARGINS = (14, 10, 14, 12)
"""The tooltip window's margins around the card (both windows use them)."""
CARD_MIN = 352
CARD_MAX = 412
"""The card's width, as the text needs it: with the frame's margins the window is 380 to
440 px wide, like the game's item box at 100 % scaling."""
CARD_WIDTH = CARD_MAX
"""The widest card (older name, still read by callers that size things for it)."""
PICTURE_MAX = 72
"""The picture box's height at most (beside the values); a cell is at most 48 px."""
RING = 18
"""A rune's ring in the rune list."""
BARRED = ("fractured", "desecrated", "crafted")
FIT_STEPS = ({"tight": False, "picture": True, "scale": 1.0},
             {"tight": True, "picture": True, "scale": 1.0},
             {"tight": True, "picture": False, "scale": 1.0},
             {"tight": True, "picture": False, "scale": 0.92},
             {"tight": True, "picture": False, "scale": 0.85})
"""What fitting_card tries, in order, for an item taller than the room: the spacing
tighter, then no picture, then the text slightly smaller."""
_TAGS = re.compile(r"<[^>]+>")


def picture_box(cells: tuple[int, int], most: int = PICTURE_MAX) -> QSize:
    w, h = max(1, cells[0]), max(1, cells[1])
    cell = min(48.0, most / h)
    return QSize(round(w * cell) + 6, round(h * cell) + 6)


class ItemPicture(QWidget):
    """The item's picture in a quiet box of its inventory shape; '…' while it loads."""

    def __init__(self, cells: tuple[int, int], parent: QWidget | None = None,
                 most: int = PICTURE_MAX):
        super().__init__(parent)
        self.pixmap: QPixmap | None = None
        self.loading = False
        self.setFixedSize(picture_box(cells, most))

    def text(self) -> str:
        return "…" if self.loading and self.pixmap is None else ""

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self.pixmap, self.loading = pixmap, False
        self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(t.edge), 1))
        p.setBrush(QColor(t.well))
        p.drawRoundedRect(frame, t.radius_control, t.radius_control)
        if self.pixmap is not None and not self.pixmap.isNull():
            # scaled once, smooth, straight to device pixels (picture_fit, v0.55.2)
            draw_centred(p, self.pixmap, QRectF(self.rect()).adjusted(3, 3, -3, -3))
        elif self.text():
            p.setPen(QColor(t.help))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


class RuneRing(QWidget):
    """One socket as our own small ring: empty (a dark hole), filled (the rune's picture
    inside, or a dot while there's none)."""

    def __init__(self, filled: bool, parent: QWidget | None = None, size: int = RING):
        super().__init__(parent)
        self.filled = filled
        self.pixmap: QPixmap | None = None
        self.setFixedSize(size, size)

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self.pixmap = pixmap
        self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(8, 7, 6, 225))                       # the hole
        p.drawEllipse(outer)
        inner = outer.adjusted(2, 2, -2, -2)
        if self.pixmap is not None and not self.pixmap.isNull():
            clip = QPainterPath()
            clip.addEllipse(inner)
            p.save()
            p.setClipPath(clip)
            draw_centred(p, self.pixmap, inner)
            p.restore()
        elif self.filled:
            p.setBrush(QColor(t.edge))
            p.drawEllipse(inner.adjusted(3, 3, -3, -3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(t.accent if self.filled else t.edge), 1.4))
        p.drawEllipse(outer.adjusted(0.8, 0.8, -0.8, -0.8))
        p.end()


class Separator(QWidget):
    """The game's thin line between two groups: fading out at both ends, in a quiet shade
    of the rarity's colour."""

    def __init__(self, colour: str, height: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("tipSeparator")
        self.colour = colour
        self.setFixedHeight(height)

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        w = self.width()
        y = self.height() / 2
        gradient = QLinearGradient(0, y, w, y)
        edge, middle = QColor(self.colour), QColor(self.colour)
        edge.setAlpha(0)
        middle.setAlpha(170)
        gradient.setColorAt(0.0, edge)
        gradient.setColorAt(0.5, middle)
        gradient.setColorAt(1.0, edge)
        p.setPen(QPen(gradient, 1.0))
        p.drawLine(QRectF(w * 0.06, y, w * 0.88, 0).topLeft(),
                   QRectF(w * 0.06, y, w * 0.88, 0).topRight())
        p.end()


class _Edge(QWidget):
    """A line's kind as a short bar in the gutter (fractured, crafted, desecrated)."""

    def __init__(self, colour: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.colour = colour
        self.setFixedWidth(3)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event) -> None:   # noqa: N802
        if not self.colour:
            return
        p = QPainter(self)
        p.fillRect(QRectF(0, 3, 3, max(0, self.height() - 6)), QColor(self.colour))
        p.end()


def segments_html(segments, t) -> str:
    return "".join(f"<span style='color:{ingame.tone_colour(s.tone, t)}'>{escape(s.text)}"
                   "</span>" for s in segments)


def line_html(line: TooltipLine, colour: str, t) -> str:
    """A mod line's text; its roll ranges dimmed."""
    dim = t.help
    out = []
    for text, is_range in line.parts():
        out.append(f"<span style='color:{dim}'>{escape(text)}</span>" if is_range
                   else escape(text).replace("\n", "<br>"))
    return f"<span style='color:{colour}'>{''.join(out)}</span>"


def _plain(html: str) -> str:
    return _TAGS.sub("", html.replace("<br>", "\n")).replace("&nbsp;", " ")


class ItemCard(QWidget):
    """The tooltip's content for one item (built once per item; a new item gets a new
    card). `picture` is the picture box (None when not shown), `rings` the socket rings by
    the link of their rune's picture. tight / scale: fitting_card's steps (module text);
    `width` None = as wide as the text needs, between CARD_MIN and CARD_MAX."""

    def __init__(self, view: ItemView, t: themes.Theme, parent: QWidget | None = None, *,
                 footer: str = "", show_picture: bool | None = None,
                 width: int | None = None, tight: bool = False, scale: float = 1.0):
        super().__init__(parent)
        self.view, self.t = view, t
        self.tight, self.scale = tight, scale
        self.setObjectName("itemCard")
        self.picture: ItemPicture | None = None
        self.rings: dict[str, list[RuneRing]] = {}
        self.rune_labels: list[QLabel] = []
        self.line_labels: list[QLabel] = []
        self._fonts: dict[str, QFont] = {}
        self.rarity_colour = ingame.rarity_colour(view.rarity, t)
        show = show_picture if show_picture is not None else bool(view.icon)
        self.setFixedWidth(width or self.natural_width(footer, show))
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0 if tight else 1)
        self._col = col
        self._header()
        if view.note:
            self._col.addSpacing(2)
            self._centred(escape(view.note), "small", t.accent_hi, "tipNote")
        self._values(show)
        rune_section = next((s for s in view.sections if s.kind == "rune"), None)
        if view.sockets and rune_section is None:
            self._separator()
            self._rune_list()
        for section in view.sections:
            self._separator()
            self._section(section)
        if view.flags:
            self._separator()
            row = QHBoxLayout()
            row.setSpacing(12)
            row.addStretch()
            for flag in view.flags:
                row.addWidget(self._label(escape(flag), "strong",
                                          ingame.flag_colour(flag, t), "tipFlag"))
            row.addStretch()
            self._col.addLayout(row)
        if view.flavour:
            self._separator()
            self._centred(escape(view.flavour).replace("\n", "<br>"), "small",
                          ingame.MODS["flavour"], "tipFlavour", italic=True)
        if view.usage:
            self._col.addSpacing(2 if tight else 4)
            self._centred(escape(view.usage).replace("\n", "<br>"), "small", t.muted,
                          "tipUsage", italic=True)
        if view.footnote:
            self._col.addSpacing(2 if tight else 6)
            self._centred(escape(view.footnote), "small", t.help, "tipFootnote")
        if footer:
            self._col.addSpacing(4 if tight else 8)
            rule = QFrame(self, objectName="tipRule")
            rule.setFixedHeight(1)
            rule.setStyleSheet(f"background: {t.line};")
            self._col.addWidget(rule)
            self._col.addSpacing(4)
            self._centred(escape(footer).replace("\n", "<br>"), "small", t.muted, "tipFooter")

    # ---- fonts and width ----
    def font_for(self, role: str) -> QFont:
        font = self._fonts.get(role)
        if font is None:
            font = QFont(ingame.cached_font(role, self.t))
            if self.scale != 1.0:
                if font.pixelSize() > 0:
                    font.setPixelSize(max(9, round(font.pixelSize() * self.scale)))
                else:
                    font.setPointSizeF(font.pointSizeF() * self.scale)
            self._fonts[role] = font
        return font

    def natural_width(self, footer: str = "", picture: bool = True) -> int:
        """As wide as the longest line needs (a mod line with its marks' room on both
        sides; the values with the picture's room on both sides when it is shown),
        between CARD_MIN and CARD_MAX: longer lines wrap."""
        view, t = self.view, self.t
        body, small = QFontMetrics(self.font_for("body")), QFontMetrics(self.font_for("small"))
        title = QFontMetrics(self.font_for("itemTitle"))
        widths = [title.horizontalAdvance(view.name) + 24,
                  body.horizontalAdvance(view.base) + 24]
        marks = self._mark_width()
        for section in view.sections:
            for line in section.lines:
                side = 2 * marks if section.tiered and marks else 0
                widths.append(body.horizontalAdvance(line.text) + side + 12)
        for socket in view.sockets:
            widths.append(small.horizontalAdvance(socket.filled_by) + RING + 20)
        picture = picture_box(view.cells).width() + 12 if picture and view.icon else 0
        for segments in [*view.properties, view.requirements]:
            text = "".join(s.text for s in segments)
            widths.append(small.horizontalAdvance(text) + 2 * picture + 12)
        if footer:
            widths += [small.horizontalAdvance(line) + 12 for line in footer.split("\n")]
        return max(CARD_MIN, min(CARD_MAX, max(widths)))

    def _mark_width(self) -> int:
        """The room a tier or kind word takes at a mod line's edge (the same on both
        sides, so the text stays centred); 0 when no line has one."""
        body, small = QFontMetrics(self.font_for("body")), QFontMetrics(self.font_for("small"))
        out = 0
        for section in self.view.sections:
            if not section.tiered:
                continue
            for line in section.lines:
                if line.tier:
                    out = max(out, body.horizontalAdvance(line.tier) + 3 + 8)
                if line.badge:
                    out = max(out, small.horizontalAdvance(line.badge) + 3 + 8)
        return out

    # ---- pieces ----
    def _label(self, html: str, role: str, colour: str, name: str = "",
               italic: bool = False) -> QLabel:
        label = Label(html, self)
        if name:
            label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setProperty("fontRole", role)
        label.setFont(self.font_for(role))
        label.setStyleSheet(f"color: {colour};" + (" font-style: italic;" if italic else ""))
        return label

    def _centred(self, html: str, role: str, colour: str, name: str = "",
                 italic: bool = False, layout=None) -> QLabel:
        label = self._label(html, role, colour, name, italic)
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        (layout or self._col).addWidget(label)
        return label

    def _header(self) -> None:
        """The name and the base on a band in the rarity's colour (Breach: on the stone, with
        the thin divider under it that the windows' headers have)."""
        view, t = self.view, self.t
        band = QFrame(self, objectName="tipHeader")
        stone = t.frame_art == "stone"
        if stone:   # Breach (1.0.9.5): on the stone; the windows' header rule below it
            band.setStyleSheet("#tipHeader { background: transparent; border: none; }")
        else:
            band.setStyleSheet(
                f"#tipHeader {{ background: {themes.mix(t.panel_fill, self.rarity_colour, 0.13)};"
                f" border: none; border-bottom: 1px solid "
                f"{themes.mix(t.panel_fill, self.rarity_colour, 0.45)};"
                f" border-radius: {t.radius_control}px; }}")
        col = QVBoxLayout(band)
        pad = 4 if self.tight else 6
        col.setContentsMargins(8, pad, 8, pad)
        col.setSpacing(0)
        self._centred(escape(view.name), "itemTitle", self.rarity_colour, "tipName", layout=col)
        if view.base and view.base != view.name:
            self._centred(escape(view.base), "body", self.rarity_colour, "tipBase", layout=col)
        self._col.addWidget(band)
        if stone:
            self._col.addWidget(ingame.Rule(self))

    def _values(self, show_picture: bool) -> None:
        """The class and item level, the properties and the requirements, centred, with
        the picture beside them on the left (and as much room on the right)."""
        view, t = self.view, self.t
        lines = []
        head = []
        if view.item_class:
            head.append(f"<span style='color:{t.muted}'>{escape(view.item_class)}</span>")
        if view.item_level is not None:
            head.append(f"<span style='color:{t.muted}'>Item Level: </span>"
                        f"<span style='color:{t.text}'>{view.item_level}</span>")
        if head:
            lines.append(f"<span style='color:{t.muted}'> · </span>".join(head))
        lines += [segments_html(p, t) for p in view.properties]
        if view.requirements:
            lines.append(segments_html(view.requirements, t))
        if not lines and not show_picture:
            return
        self._col.addSpacing(4 if self.tight else 8)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        if show_picture:
            self.picture = ItemPicture(view.cells, self)
            self.picture.loading = bool(view.icon)
            row.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(0)
        text.addStretch(1)   # a few lines stay together, beside the picture's middle
        for html in lines:
            self._centred(html, "small", t.text, "tipProperty", layout=text)
        text.addStretch(1)
        row.addLayout(text, 1)
        if show_picture:   # as much room on the right, so the values stay centred
            row.addSpacing(self.picture.width())
        self._col.addLayout(row)

    def _separator(self) -> None:
        colour = themes.mix(self.t.line, self.rarity_colour, 0.5)
        self._col.addWidget(Separator(colour, 7 if self.tight else 13, self))

    def _rune_list(self) -> None:
        """The sockets, one per line: a small ring with the rune's picture and its full
        name (wrapped only when longer than the card). The list is centred as one block,
        its rings in one column."""
        names = [s.filled_by or "Empty socket" for s in self.view.sockets]
        metrics = QFontMetrics(self.font_for("small"))
        room = self.width() - RING - 6 - 8
        block = min(room, max((metrics.horizontalAdvance(n) + 2 for n in names), default=0))
        outer = QHBoxLayout()
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch(1)
        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(1 if self.tight else 3)
        for socket, name in zip(self.view.sockets, names):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            ring = RuneRing(bool(socket.filled_by), self)
            row.addWidget(ring, 0, Qt.AlignmentFlag.AlignVCenter)
            if socket.icon:
                self.rings.setdefault(socket.icon, []).append(ring)
            label = self._label(escape(name), "small",
                                self.t.muted if socket.filled_by else self.t.help, "tipRune")
            self.rune_labels.append(label)
            label.setWordWrap(metrics.horizontalAdvance(name) + 2 > room)
            label.setFixedWidth(block)
            row.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
            rows.addLayout(row)
        outer.addLayout(rows)
        outer.addStretch(1)
        self._col.addLayout(outer)

    def _section(self, section: Section) -> None:
        t = self.t
        if section.kind == "rune" and self.view.sockets:
            self._rune_list()
            self._col.addSpacing(2 if self.tight else 4)
        if not section.tiered:
            for line in section.lines:
                label = self._centred(line_html(line, self._colour(line), t), "body",
                                      t.text, "tipLine")
                label.setProperty("kind", line.kind)
                self.line_labels.append(label)
            return
        marks = self._mark_width()
        ascent_gap = max(0, QFontMetrics(self.font_for("body")).ascent()
                         - QFontMetrics(self.font_for("small")).ascent())
        for line in section.lines:
            colour = self._colour(line)
            word_colour = ingame.kind_word_colour(line.badge, t)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(0)
            if marks:   # the tier at the left edge, the kind's word at the right edge
                left = QHBoxLayout()
                left.setContentsMargins(0, 0, 0, 0)
                left.setSpacing(5)
                left.addWidget(_Edge(word_colour if line.kind in BARRED else "", self))
                if line.tier:
                    tier = Label(line.tier, self, objectName="tipTier")
                    tier.setProperty("fontRole", "body")
                    tier.setFont(self.font_for("body"))
                    tier.setStyleSheet(f"color: {t.muted};")
                    left.addWidget(tier, 1, Qt.AlignmentFlag.AlignTop)
                else:
                    left.addStretch(1)
                holder = QWidget(self)
                holder.setFixedWidth(marks)
                holder.setLayout(left)
                row.addWidget(holder)
            text = self._label(line_html(line, colour, t), "body", colour, "tipLine")
            text.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            text.setProperty("kind", line.kind)
            self.line_labels.append(text)
            row.addWidget(text, 1)
            if marks and not line.badge:   # the same room on the right, empty
                gap = QWidget(self)
                gap.setFixedWidth(marks)
                row.addWidget(gap)
            elif marks:
                word = Label(line.badge, self, objectName="tipKind")
                word.setProperty("fontRole", "small")
                word.setFont(self.font_for("small"))
                word.setStyleSheet(f"color: {word_colour};")
                word.setAlignment(Qt.AlignmentFlag.AlignRight)
                word.setContentsMargins(0, ascent_gap, 0, 0)   # on the text's baseline
                word.setFixedWidth(marks)
                row.addWidget(word, 0, Qt.AlignmentFlag.AlignTop)
            self._col.addLayout(row)

    def _colour(self, line: TooltipLine) -> str:
        if line.inactive:
            return self.t.help
        return ingame.mod_colour(line.kind, self.t)

    # ---- pictures ----
    def links(self) -> list[str]:
        """The picture links this card can show: the item's, then the runes'."""
        return list(dict.fromkeys([u for u in [self.view.icon, *self.rings] if u]))

    def set_pixmap(self, url: str, pixmap: QPixmap | None) -> None:
        if self.picture is not None and url == self.view.icon:
            self.picture.set_pixmap(pixmap)
        for ring in self.rings.get(url, ()):
            ring.set_pixmap(pixmap)

    def plain_lines(self) -> list[str]:
        """Every label's plain text, top to bottom (tests)."""
        return [_plain(l.text()) for l in self.findChildren(QLabel)]


def card_height(card: ItemCard) -> int:
    """The card's height at its width, its wrapped lines included."""
    for child in card.findChildren(QWidget):
        if child.layout() is not None:
            child.layout().invalidate()
    layout = card.layout()
    layout.invalidate()
    return (layout.totalHeightForWidth(card.width()) if layout.hasHeightForWidth()
            else layout.totalSizeHint().height())


def fitting_card(view: ItemView, t: themes.Theme, parent: QWidget, *, max_height: int,
                 footer: str = "", show_picture: bool | None = None) -> ItemCard:
    """The card for the room it has (the screen's height, less the frame): as designed;
    too tall, tighter spacing; still too tall, no picture; then slightly smaller text
    (FIT_STEPS). The first that fits is returned; when none does, the last (an item too
    long for any screen: still one column, nothing cut)."""
    card, width = None, None
    for i, step in enumerate(FIT_STEPS):
        if card is not None:
            _drop(card)
        # every step keeps the first's width: a later one without the picture would
        # otherwise be narrower, so taller
        card = ItemCard(view, t, parent, footer=footer,
                        show_picture=(show_picture if step["picture"] else False),
                        width=width, tight=step["tight"], scale=step["scale"])
        width = width or card.width()
        card.fit_step = i
        if card_height(card) <= max_height:
            break
    return card


def _drop(card: ItemCard) -> None:
    card.hide()
    card.setParent(None)
    card.deleteLater()


def place_beside(anchor: QRect, size: QSize, screen: QRect, gap: int = 8) -> QPoint:
    """Where a tooltip window of `size` goes beside `anchor` (both in screen pixels): on
    the side, left or right, with more room, not covering the anchor; moved up or down to
    stay on the screen. When neither side is wide enough: below or above it; only when
    nothing has room is it pushed over the anchor, still on the screen."""
    w, h = size.width(), size.height()
    right = screen.right() + 1 - (anchor.right() + 1 + gap)
    left = anchor.left() - gap - screen.left()
    sides = sorted((("right", right), ("left", left)), key=lambda s: -s[1])
    side = next((name for name, room in sides if room >= w), None)

    def clamp_x(x: int) -> int:
        return max(screen.left(), min(x, screen.right() + 1 - w))

    def clamp_y(y: int) -> int:
        return max(screen.top(), min(y, screen.bottom() + 1 - h))
    if side == "right":
        return QPoint(anchor.right() + 1 + gap, clamp_y(anchor.top() - 8))
    if side == "left":
        return QPoint(anchor.left() - gap - w, clamp_y(anchor.top() - 8))
    below = screen.bottom() + 1 - (anchor.bottom() + 1 + gap)
    above = anchor.top() - gap - screen.top()
    if below >= h:
        return QPoint(clamp_x(anchor.left()), clamp_y(anchor.bottom() + 1 + gap))
    if above >= h:
        return QPoint(clamp_x(anchor.left()), clamp_y(anchor.top() - gap - h))
    x = anchor.right() + 1 + gap if sides[0][0] == "right" else anchor.left() - gap - w
    return QPoint(clamp_x(x), clamp_y(anchor.top() - 8))
