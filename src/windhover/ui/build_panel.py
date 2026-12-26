"""The build comparison window's content (ui/compare_window.py, Ctrl+Alt+B): what the item
would change for the user's Path of Building build (CLAUDE.md section 4g).

It never sends anything and never touches the game: the comparison runs in the app on a
worker thread with the item text the build comparison press read. Layout (C5, v0.35.2; the
order and contents as in v0.30.0):

- the slots to choose, each a medallion with our symbol of the item (`SlotButton`), the
  slot's name, its short result ("−31.6 % EHP") and "res below cap" / "requirement" under
  it; the best is preselected and marked ★ (and with the theme's mark on its medallion);
  rings and other small sets side by side, weapons smaller in two columns, one row per
  weapon set ("II · Main hand"); a click shows that slot (no recalculation);
- the slot as a chip and "replaces <item>", and
  "also removes <off-hand>" when PoB's own rule says the off-hand can't stay;
- four open tiles, DPS (the chosen skill's name under it), EHP, Life, ES, each coloured by
  its own change;
- the warnings right under the tiles (unmet requirements, resistances pushed below cap,
  the level requirement, a weapon that changes no DPS: the DPS skill hint);
- only the stats that change, grouped (Offence, Minion, Defence, Resistances, Attributes,
  Other) in the fixed order, biggest first, numbers right-aligned in tabular digits; small
  changes under "More (N)", whose open state is remembered;
- jewels instead: a table, one line per socket ("name · base type", a Radius tag on radius
  jewels; normal jewels best first, five shown and "Show all"; unique and special jewels in
  their own collapsed group), a click shows that socket's details below;
- small: the lines PoB doesn't count; "Equip" centred, the working copy, then
  small: the build compared with and the outdated-PoB warning.

Every colour and font comes from the in-game theme's tokens and font roles (docs/ui.md):
the panel carries `window_theme`, and `set_theme` re-renders it (the comparison stays). The
window's height doesn't jump: it is measured for every slot when a result arrives and kept
while recalculating (compare_window.py). All buttons are NoFocus: the window never takes
focus.
"""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from . import ingame, themes
from .inventory import paint_symbol
from .themes import Theme, mix
from ..pob.item_kind import kind as item_kind
from ..pob.view import (
    GROUP_ORDER, GROUP_TITLES, MIRRORWORTHY, CompareResult, also_removes, headline,
    is_jewel_result, jewel_base, jewel_cells, jewel_groups, radius_note, rank,
    replaces_radius_jewel, rows_for, short_name, slot_heading, slot_tone, slot_warnings,
    tiles, verdict,
)
from .widgets import Label

NOT_COUNTED_SHOWN = 6
"""Lines PoB doesn't count, listed by name; more are counted ("and 3 more")."""
JEWELS_SHOWN = 5
"""Normal jewel sockets shown before "Show all"."""
DPS_HINT = ("No weapon slot changes the DPS: the DPS skill may not use weapons. Choose "
            "another on the Build page.")
UNRELIABLE_SHORT = "can't be compared reliably"
RADIUS_TIP = ("Radius jewel: its value depends on the passives around its socket, so check "
              "them in Path of Building before swapping it out.")
JEWEL_CELL_MIN = 44
"""The jewel table's number columns are at least this wide, else as wide as their widest
number: numbers are never cut (the jewel's name gives way first)."""
MEDAL = 40
"""A slot medallion's diameter (rings and other sets of up to three)."""
MEDAL_COMPACT = 30
"""Weapons: four slots in two columns, the medallion left of the text."""
SLOT_SPACING = 6
"""Between two slot buttons (and two rows of them)."""
TILE_SPACING = 10
"""Between two of the four tiles."""
GRID_SPACING = 10
"""Between the stat table's columns."""
DEFAULT_CONTENT = 442
"""The content's width in the window's normal width (470 less its margins): the panel is
never narrower than this; it is wider only when the content needs it (v0.56.1)."""


EQUIP = "Equip"
"""The button under a slot (v0.38.3, was "I equipped this"; the maintainer's wording)."""
EQUIP_TIP = ("Puts the item into the overlay's copy of your build. Nothing happens in the "
             "game, and your PoB file isn't changed.")
EQUIPPED = "✓ Equipped"
"""Shown beside Undo after a click on Equip, until the next comparison or message."""
EQUIPPED_TIP = ("This item is in the overlay's copy of your build; the next comparisons "
                "count it. Undo takes it back.")


def style(t: Theme) -> str:
    """The panel's own rules on top of the in-game windows' style (ingame.window_style)."""
    hover = themes.mix(t.panel_fill, t.accent, 0.08)
    return f"""
#buildPanel {{ background: transparent; }}
#buildWarn {{ color: {t.warn}; }}
#buildBad {{ color: {t.bad}; }}
#buildSmall {{ color: {t.help}; }}
#runningText {{ color: {t.muted}; }}
#replaces {{ color: {t.muted}; }}
#slotChip {{ color: {t.muted}; border: 1px solid {t.edge}; border-radius: {t.radius_chip}px;
             padding: 0px 7px; }}
#group {{ color: {t.accent_hi}; }}
#tableHead {{ color: {t.muted}; }}
#tileCaption {{ color: {t.muted}; }}
#hairline {{ background: {t.line}; border: none; min-height: 1px; max-height: 1px; }}
#linkButton {{ color: {t.muted}; border: none; background: transparent; padding: 2px 0px;
               text-align: left; }}
#linkButton:hover {{ color: {t.accent_hi}; }}
#radiusTag {{ color: {t.accent_hi}; border: none; padding: 0px 1px; }}
#verdict {{ color: {t.text}; }}
#verdict[tone="good"] {{ color: {t.good}; }}
#verdict[tone="bad"] {{ color: {t.bad}; }}
#verdictNote {{ color: {t.muted}; }}
#jewelRow {{ border-radius: {t.radius_control}px; border: 1px solid transparent; }}
#jewelRow:hover {{ background: {hover}; }}
#jewelRow[selected="true"] {{ background: {t.raised}; border: 1px solid {t.ring_dim}; }}
QPushButton#equippedMark:disabled {{ color: {t.accent_hi}; background: transparent;
                                    border: 1px solid {t.accent_dim}; padding: 4px 14px;
                                    font-weight: 600; }}
"""


def tone_colour(tone: str, t: Theme) -> str:
    return {"good": t.good, "bad": t.bad}.get(tone, t.muted)


def slot_words(slot) -> str:
    """Which slot, in words: 'Ring 2', 'Jewel socket', 'Weapon set I · Main hand' (the chip
    above the tiles, and a pinned card's base line)."""
    if slot.weapon_set and slot.hand:
        from ..pob.builds import set_numeral
        return f"Weapon set {set_numeral(slot.weapon_set)} · {slot.hand}"
    return slot.label if not slot.socket else "Jewel socket"


def counted_lines(lines) -> list[str]:
    """Each line once, in the order first seen, with "×2" when it appears twice (v0.56.1, the
    user's report: "+20% to Maximum Quality" was listed twice for a Breach Ring)."""
    counts: dict[str, int] = {}
    for line in lines:
        counts[line] = counts.get(line, 0) + 1
    return [f"{line} ×{n}" if n > 1 else line for line, n in counts.items()]


def slot_texts(slot, result_text: str, best: bool) -> tuple[str, str, str]:
    """A slot button's three lines: its name (★ when best), its short result, and "res below
    cap" / "requirement" (or nothing)."""
    warning = ("res below cap" if slot.resist_warnings else
               "requirement" if slot.warnings else "")
    if slot.unreliable:
        result_text, warning = UNRELIABLE_SHORT, ""
    return ("★ " if best else "") + slot.label, result_text, warning


def _advance(t: Theme, role: str, text: str) -> int:
    return QFontMetrics(ingame.cached_font(role, t)).horizontalAdvance(text) if text else 0


def _label(text: str, name: str, t: Theme, role: str = "body", wrap: bool = True,
           centre: bool = False) -> QLabel:
    label = Label(text, objectName=name)
    label.setWordWrap(wrap)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
    if centre:
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    ingame.role_font(label, role, t)
    return label


def _figure(text: str, colour: str, t: Theme, role: str = "figureSmall",
            align=Qt.AlignmentFlag.AlignRight) -> QLabel:
    """A number: tabular digits (a figure role), right-aligned; its colour in its own style
    sheet (never a font size there: it would override the role's font)."""
    label = Label(text, objectName="figure")
    label.setTextFormat(Qt.TextFormat.PlainText)
    ingame.role_font(label, role, t)
    label.setStyleSheet(f"color: {colour};")
    label.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
    return label


def _button(text: str, on_click, t: Theme, role: str = "", name: str = "",
            font: str = "body") -> QPushButton:
    button = QPushButton(text)
    if name:
        button.setObjectName(name)
    if role:
        button.setProperty("role", role)
    ingame.role_font(button, font, t)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # the window's focus rules: never focus
    button.clicked.connect(lambda _=False: on_click())
    return button


def _restyle(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ElidedLabel(Label):
    """A stat name on one line: cut with "…" when the column is too narrow (the full name
    in its tooltip), never wrapped."""

    def __init__(self, text: str, colour: str, t: Theme, role: str = "body",
                 align=Qt.AlignmentFlag.AlignLeft):
        super().__init__(text, objectName="statName")
        self._full = text
        self._align = align
        ingame.role_font(self, role, t)
        self.setStyleSheet(f"color: {colour};")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(40)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setPen(self.palette().windowText().color())
        metrics = QFontMetrics(self.font())
        text = metrics.elidedText(self._full, Qt.TextElideMode.ElideRight, self.width())
        if text != self._full:
            self.setToolTip(self._full)
        p.drawText(self.rect(), self._align | Qt.AlignmentFlag.AlignVCenter, text)
        p.end()


class NameBaseLabel(Label):
    """'replaces Rapture Shine · Time-Lost Emerald' on one line: the base type smaller and
    dimmer. When the line is too narrow the base gives way first ("Rapture Shine · Time-L…",
    then no base), and only then the jewel's own name (v0.43.0, the maintainer's wish: "Rapt…" was
    cut while the base was shown in full); the full text is the tooltip then."""

    def __init__(self, name: str, base: str = "", prefix: str = "",
                 colour: str = "", t: Theme | None = None):
        full = prefix + name + (f" · {base}" if base else "")
        super().__init__(full, objectName="statName")
        t = t or themes.get(None, themes.DEFAULT_INGAME)
        self._prefix, self._name, self._base = prefix, name, base
        self._colour = colour or t.text
        self._base_colour = t.help
        ingame.role_font(self, "body", t)
        self._small = t.font("small")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(40)

    def parts(self, width: int) -> tuple[str, str]:
        """(the name part, the base part) as drawn in `width` pixels."""
        fm, sm = QFontMetrics(self.font()), QFontMetrics(self._small)
        main = self._prefix + self._name
        base = f" · {self._base}" if self._base else ""
        need = fm.horizontalAdvance(main)
        if need + sm.horizontalAdvance(base) <= width:
            return main, base
        room = width - need
        if base and room >= sm.horizontalAdvance(f" · {self._base[:4]}…"):
            return main, sm.elidedText(base, Qt.TextElideMode.ElideRight, room)
        if need <= width:
            return main, ""
        rest = max(0, width - fm.horizontalAdvance(self._prefix))
        return self._prefix + fm.elidedText(self._name, Qt.TextElideMode.ElideRight, rest), ""

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        fm, sm = QFontMetrics(self.font()), QFontMetrics(self._small)
        main, base = self.parts(self.width())
        if (main + base) != self.text():
            self.setToolTip(self.text())
        y = (self.height() + fm.ascent() - fm.descent()) // 2
        p.setFont(self.font())
        p.setPen(QColor(self._colour))
        p.drawText(0, y, main)
        if base:
            p.setFont(self._small)
            p.setPen(QColor(self._base_colour))
            p.drawText(fm.horizontalAdvance(main), y, base)
        p.end()


RADIUS_MARK = "◎"
"""The radius tag, a small symbol (v0.43.0; the word "Radius" took the jewel's name's room);
what it means is its tooltip."""


class RadiusMark(Label):
    """The radius tag drawn by us: a ring around a dot in the accent, 14 px (a glyph was too
    small in some fonts). Its text stays RADIUS_MARK for screen readers and tests."""

    SIZE = 14

    def __init__(self, t: Theme):
        super().__init__(RADIUS_MARK, objectName="radiusTag")
        self._colour = t.accent_hi
        self.setFixedSize(self.SIZE + 2, self.SIZE + 2)

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour = QColor(self._colour)
        c = QPointF(self.width() / 2, self.height() / 2)
        p.setPen(QPen(colour, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, self.SIZE / 2 - 1, self.SIZE / 2 - 1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawEllipse(c, 2.2, 2.2)
        p.end()


def _radius_tag(t: Theme) -> QLabel:
    tag = RadiusMark(t)
    tag.setAccessibleName("Radius jewel")
    tag.setToolTip(RADIUS_TIP)
    tag.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return tag


class SlotButton(QFrame):
    """A slot to choose (C5): a round medallion with our symbol of the item, the slot's name
    (★ when best), its short result in the slot's colour, and "res below cap" /
    "requirement" under it in red. Rings and other sets of up to three: the medallion above
    the text, centred; weapons (`compact`): a smaller one left of it. The selected slot's
    medallion has the accent ring, the best one the theme's mark. A click shows the slot."""

    def __init__(self, slot, result_text: str, *, best: bool, selected: bool, on_click,
                 kind: str = "unknown", t: Theme | None = None, compact: bool = False):
        super().__init__(objectName="slotButton")
        t = t or themes.get(None, themes.DEFAULT_INGAME)
        self.slot = slot
        self.kind = kind
        self.best, self.selected, self.compact = best, selected, compact
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setProperty("selected", selected)
        self._on_click = on_click
        self.parts = slot_texts(slot, result_text, best)
        _name, result_text, warning = self.parts
        tone = slot_tone(slot)
        if compact:
            outer = QHBoxLayout(self)
            outer.setContentsMargins(6, 4, 6, 4)
            outer.setSpacing(8)
            outer.addSpacing(MEDAL_COMPACT + 4)   # the medallion is painted there
            col = QVBoxLayout()
            outer.addLayout(col, 1)
            align = Qt.AlignmentFlag.AlignLeft
        else:
            col = QVBoxLayout(self)
            col.setContentsMargins(4, 4 + MEDAL + 4, 4, 3)
            align = Qt.AlignmentFlag.AlignHCenter
        col.setSpacing(1)
        name = ElidedLabel(self.parts[0], t.accent_hi if best else t.text, t, "strong", align)
        value = ElidedLabel(result_text, tone_colour(tone, t), t, "figure", align)
        col.addWidget(name)
        col.addWidget(value)
        if warning:
            col.addWidget(ElidedLabel(warning, t.bad, t, "small", align))
        tip = slot_heading(slot)
        self.setToolTip(f"Best slot: {tip}" if best else tip)

    @staticmethod
    def needed_width(parts: tuple[str, str, str], compact: bool, t: Theme) -> int:
        """The width at which none of its three lines is cut (from the fonts, never from a
        size a layout produced)."""
        name, value, warning = parts
        text = max(_advance(t, "strong", name), _advance(t, "figure", value),
                   _advance(t, "small", warning)) + 2
        if compact:   # margins 6 + 6, the medallion's room, the spacing
            return 6 + MEDAL_COMPACT + 4 + 8 + text + 6
        return max(MEDAL + 8, text + 8)

    def text(self) -> str:
        """'★ Ring 2  +5.0 % DPS · res below cap' (tests and tools)."""
        name, value, warning = self.parts
        return f"{name}  {value}" + (f" · {warning}" if warning else "")

    def click(self) -> None:
        self._on_click()

    def medal_rect(self) -> QRectF:
        if self.compact:
            d = MEDAL_COMPACT
            return QRectF(6, (self.height() - d) / 2, d, d)
        return QRectF((self.width() - MEDAL) / 2, 4, MEDAL, MEDAL)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self.underMouse()
        if hover and not self.selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(mix(t.panel_fill, t.accent, 0.08)))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
                              t.radius_control, t.radius_control)
        r = self.medal_rect()
        ground = mix(t.well, t.accent_dim, 0.35) if self.selected else t.well
        if self.selected:
            p.setPen(QPen(QColor(t.accent), 2))
        else:
            p.setPen(QPen(QColor(t.accent_dim if hover else t.edge), 1))
        p.setBrush(QColor(ground))
        p.drawEllipse(r.adjusted(1, 1, -1, -1))
        if self.selected and not self.compact:   # a second, quiet ring inside
            p.setPen(QPen(QColor(t.accent_dim), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.adjusted(5, 5, -5, -5))
        box = QRectF(0, 0, r.width() * 0.5, r.width() * 0.5)
        box.moveCenter(r.center())
        paint_symbol(p, self.kind, box, t.accent_hi if self.selected else t.muted,
                     1.6 if not self.compact else 1.4)
        if self.best:   # the theme's mark on the ring, top right
            c = QPointF(r.center().x() + r.width() * 0.354, r.center().y() - r.height() * 0.354)
            s = 4.0 if not self.compact else 3.2
            p.setPen(QPen(QColor(t.panel_fill), 1.2))
            p.setBrush(QColor(t.accent_hi))
            if t.mark == "diamond":
                p.drawPolygon([c + QPointF(0, -s), c + QPointF(s, 0), c + QPointF(0, s),
                               c + QPointF(-s, 0)])
            else:
                p.drawEllipse(c, s * 0.8, s * 0.8)
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_click()
            event.accept()
        else:
            super().mousePressEvent(event)


class ClickRow(QFrame):
    """A jewel table line: a click shows that socket's details."""

    def __init__(self, on_click):
        super().__init__(objectName="jewelRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._on_click = on_click

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_click()
            event.accept()
        else:
            super().mousePressEvent(event)


class BuildPanel(QFrame):
    compare_clicked = Signal()
    """'Try again' after a failure."""
    content_changed = Signal()
    """The content changed: the window refits its height."""
    equip_clicked = Signal(str)
    """'Equip' under a slot (the slot's name): into the overlay's working copy."""
    undo_clicked = Signal()
    reset_clicked = Signal()
    """'Reset to PoB file': the working copy is deleted."""
    use_file_clicked = Signal()
    keep_copy_clicked = Signal()
    """The answers when the PoB file was saved again after items were equipped here."""
    more_toggled = Signal(bool)
    """'More (N)' opened or closed (remembered in the settings)."""
    size_toggled = Signal()
    """More, Show all or the special jewels opened or closed: the window measures again."""

    def __init__(self, theme_key: str | None = None):
        super().__init__(objectName="buildPanel")
        t = self.window_theme = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.setStyleSheet(style(t))
        self.state = "hidden"
        """hidden, running, message, result, question."""
        self.result: CompareResult | None = None
        self.selected = 0
        """Index of the slot shown (0 = the best)."""
        self.more_open = False
        self.show_all_jewels = False
        self.special_open = False
        self.heading_text = "YOUR BUILD"
        self.equip_allowed = True
        """False for an item the user doesn't own (a trade listing, v0.41.0): no Equip."""
        self._widths = (0, 0, 0)
        self._cell_widths = (JEWEL_CELL_MIN,) * 4
        self.content_width = DEFAULT_CONTENT
        """The width the shown result is laid out for (v0.56.1): worked out once per result
        from its content (every slot, the four numbers, the widest table row), at least
        DEFAULT_CONTENT and at most the window's `content_limit()`; the window takes it."""

        self._replay = None
        """The last state call other than a result (a theme switch draws it again)."""
        col = self._col = QVBoxLayout(self)
        col.setContentsMargins(0, 4, 0, 0)
        col.setSpacing(6)
        self.body = QWidget()
        col.addWidget(self.body)
        # the working copy: which slots differ from the PoB file, Undo, Reset
        self.working_box = QWidget()
        box = QVBoxLayout(self.working_box)
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(2)
        self.working_label = _label("", "buildWarn", t, "small", centre=True)
        self.working_label.setToolTip(
            "Items you put in with 'Equip' are kept in this tool's own copy of the "
            "build (userdata/pob). Your PoB file is never changed.")
        self.undo_button = _button("Undo", self.undo_clicked.emit, t, "secondary")
        self.reset_button = _button("Reset to PoB file", self.reset_clicked.emit, t,
                                    "secondary")
        self.reset_button.setToolTip("Forget the items equipped here: comparisons use the "
                                     "PoB file as it is saved.")
        # after a click on Equip (v0.38.3): "✓ Equipped" where the button was, beside Undo;
        # a disabled button, so it reads as done and can't be clicked again
        self.equipped_mark = _button(EQUIPPED, lambda: None, t, name="equippedMark")
        self.equipped_mark.setEnabled(False)
        self.equipped_mark.setCursor(Qt.CursorShape.ArrowCursor)
        self.equipped_mark.setToolTip(EQUIPPED_TIP)
        self.equipped_mark.hide()
        box.addWidget(self.working_label)
        box.addWidget(_centre(self.equipped_mark, self.undo_button, self.reset_button))
        col.addWidget(self.working_box)
        col.addStretch(1)   # a window kept taller (another slot needs more): room at the bottom
        self.working_box.hide()
        self.working = None
        """engine.WorkingState shown in the working line (None = not known yet)."""
        # small, at the bottom: the build compared with, and the outdated-PoB warning
        self.heading = _label("YOUR BUILD", "buildSmall", t, "small", centre=True)
        self.heading.setToolTip("Path of Building's own calculation for your build file. "
                                "The PoB folder and the build file are only read.")
        self.outdated = _label("", "buildWarn", t, "small", centre=True)
        col.addWidget(self.heading)
        col.addWidget(self.outdated)
        self.button = _button("Try again", self.compare_clicked.emit, t, "secondary")
        self.button.setToolTip("Starts Path of Building anew and calculates this item again "
                               "(on this computer; nothing is sent).")
        self.button.hide()
        self.hide()

    @property
    def t(self) -> Theme:
        return self.window_theme

    def set_theme(self, key: str) -> None:
        """The in-game theme changed (also while open): colours and fonts again; what is
        shown stays (a result is drawn again with the same slot, More and jewel groups)."""
        t = themes.get(key, themes.DEFAULT_INGAME)
        if t is self.window_theme:
            return
        self.window_theme = t
        self.setStyleSheet(style(t))
        ingame.refont(self, t)
        if self.state == "result" and self.result is not None:
            self._render()
        elif self._replay is not None:
            method, args, kwargs = self._replay
            method(*args, **kwargs)
        else:
            self.content_changed.emit()

    # ---- states ----

    def clear(self) -> None:
        self.state, self.result = "hidden", None
        self._replay = None
        self.working_box.hide()
        if self.isVisible() or not self.isHidden():
            self.hide()
            self.content_changed.emit()

    def show_running(self, text: str, heading: str = "") -> None:
        """Loading or calculating. A result already shown for this item stays (dimmed by the
        status line on top), so the window doesn't jump while it recalculates."""
        self._replay = (self.show_running, (text, heading), {})
        self._show("running", heading)
        status = _label(text, "runningText", self.t, centre=True)
        self._body([status])

    def show_message(self, text: str, *, error: bool = False, retry: bool = False,
                     heading: str = "", outdated: str = "") -> None:
        self._replay = (self.show_message, (text,), dict(error=error, retry=retry,
                                                         heading=heading, outdated=outdated))
        self._show("message", heading, outdated)
        t = self.t
        widgets = [_label(text, "buildBad" if error else "replaces", t, centre=True)]
        self.button = _button("Try again", self.compare_clicked.emit, t, "secondary")
        self.button.setToolTip("Starts Path of Building anew and calculates this item again "
                               "(on this computer; nothing is sent).")
        if retry:
            widgets.append(_centre(self.button))
        else:
            self.button.hide()
        self._body(widgets)

    def show_question(self, text: str, heading: str = "") -> None:
        """The PoB file was saved again after items were equipped here: which one to use."""
        self._replay = (self.show_question, (text, heading), {})
        self._show("question", heading)
        t = self.t
        use_file = _button("The PoB file", self.use_file_clicked.emit, t, "secondary")
        use_file.setToolTip("Forget the items equipped here and compare with the build as "
                            "you saved it in Path of Building.")
        keep = _button("My working copy", self.keep_copy_clicked.emit, t, "secondary")
        keep.setToolTip("Keep comparing with this tool's copy (the build as it was when you "
                        "first equipped an item here, plus those items).")
        self.set_working(None)
        self._body([_label(text, "buildWarn", t, centre=True), _centre(use_file, keep)])

    def show_equipped(self, text: str, working, heading: str = "") -> None:
        """'Equip' worked: what changed, with the working line (Undo, Reset)."""
        self._replay = (self.show_equipped, (text, working, heading), {})
        self._show("message", heading)
        self.equipped_mark.show()       # beside Undo (hidden again by the next state)
        self.set_working(working)
        self._body([_label(text, "replaces", self.t, centre=True)])

    def set_working(self, working) -> None:
        """The working-copy line (engine.WorkingState; None or inactive hides it)."""
        self.working = working
        active = working is not None and working.active
        if active:
            slots = ", ".join(f"{slot} ({name})" for slot, name in working.slots)
            self.working_label.setText(f"Working copy: {slots} differ from the PoB file.")
            self.undo_button.setToolTip(f"Takes back: {working.undo}")
        if active != self.working_box.isVisible() or active:
            self.working_box.setVisible(active)
            self.content_changed.emit()

    def show_result(self, result: CompareResult, heading: str = "", outdated: str = "",
                    working=None) -> None:
        """A finished comparison (any status: unknown base and no slot say so instead of
        showing numbers), with the working-copy line when items were equipped here."""
        self.set_working(working)
        if result.status != "ok":
            self.show_message(result.message, heading=heading, outdated=outdated)
            self.result = result
            return
        self._replay = None
        self.result, self.selected = result, 0
        self.show_all_jewels = False
        self.special_open = self._best_is_special()
        self._show("result", heading, outdated)
        self._render()

    def set_equip_allowed(self, on: bool) -> None:
        """Offer "Equip" or not (a listing never; a pinned window never, v0.45.0: its item
        stays as it is); a shown result is drawn again."""
        if bool(on) != self.equip_allowed:
            self.equip_allowed = bool(on)
            if self.state == "result" and self.result is not None:
                self._render()

    def select(self, index: int) -> None:
        """Show another slot (a click on its button or jewel line); nothing is recalculated."""
        if self.result is not None and 0 <= index < len(self.result.slots):
            self.selected = index
            self._render()

    def rerank(self, mode: str) -> None:
        """The Build page's best-slot rule changed: the shown result is ranked again."""
        if self.state == "result" and self.result is not None and self.result.slots:
            rank(self.result, mode)
            self.selected = 0
            if self._best_is_special():
                self.special_open = True   # the suggested socket is always visible
            self._render()

    def _best_is_special(self) -> bool:
        """The suggested socket sits in the 'Unique and special jewels' group (a unique jewel
        with a clear lead): that group is opened so the starred row shows."""
        result = self.result
        if result is None or not result.slots or result.best is None:
            return False
        if not is_jewel_result(result):
            return False
        _normal, special = jewel_groups(result)
        return result.best in special

    def set_more_open(self, open_: bool) -> None:
        self.more_open = bool(open_)

    def slot_count(self) -> int:
        return len(self.result.slots) if self.state == "result" and self.result else 0

    # ---- drawing ----

    def _show(self, state: str, heading: str, outdated: str = "") -> None:
        self.state = state
        self.equipped_mark.hide()
        self.heading_text = heading or "YOUR BUILD"
        self.heading.setText(self.heading_text.replace("YOUR BUILD  ·  ", "Compared with  "))
        self.outdated.setText(outdated)
        self.outdated.setVisible(bool(outdated))
        self.show()

    def _body(self, widgets: list[QWidget]) -> None:
        old = self.body
        self.body = QWidget()
        col = QVBoxLayout(self.body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        for widget in widgets:
            col.addWidget(widget)
        self._col.replaceWidget(old, self.body)
        old.hide()
        old.deleteLater()
        self.body.show()   # visible now, so the window measures it (no event pass needed)
        self.content_changed.emit()

    def _render(self) -> None:
        result = self.result
        self.content_width = self.planned_width()
        if is_jewel_result(result):
            self._body(self._jewel_widgets())
        else:
            self._body(self._slot_widgets())

    # -- the width (v0.56.1) --

    def wanted_width(self) -> int:
        """The width the result's content needs so that nothing is cut or shortened, from
        the texts and the fonts only (never from a size a layout produced, so it can't feed
        back on itself; the v0.44.2 lesson): every slot button in one row (up to three, two
        for weapons), the four tiles of every slot, the widest stat row of every slot (with
        its change and % columns), the jewel table, the "replaces" line of a jewel socket.
        Wrapping texts (the verdict's note, warnings, "Not counted by PoB") don't count:
        they wrap."""
        result, t = self.result, self.t
        if self.state != "result" or result is None or not result.slots:
            return 0
        slots = result.slots
        need = 0
        jewels = is_jewel_result(result)
        if not jewels and len(slots) > 1:
            columns, compact = self._slot_columns()
            widest = max(SlotButton.needed_width(
                slot_texts(s, headline(s, result.rank_mode), i == 0 and s.rankable),
                compact, t) for i, s in enumerate(slots))
            need = max(need, columns * widest + (columns - 1) * SLOT_SPACING)
        need = max(need, 4 * self._tile_width() + 3 * TILE_SPACING)
        rows = [r for s in slots for r in rows_for(s)]
        if rows:
            values, delta, pct = _column_widths(rows, t)
            names = max(_advance(t, "body", r.label) for r in rows) + 2
            groups = max(_advance(t, "heading", GROUP_TITLES.get(r.group, r.group))
                         for r in rows)
            need = max(need, names + values + delta + pct + 3 * GRID_SPACING, groups)
        if jewels:
            cells = _jewel_widths(slots, t)
            numbers = sum(cells) + 6 * len(cells)
            for s in slots:
                star = "★ " if s is slots[0] and s.rankable else ""
                name = _name_base_width(star, short_name(s.replaces) if s.replaces
                                        else "Empty socket", jewel_base(s) if s.replaces
                                        else "", t)
                mark = RadiusMark.SIZE + 2 + 6 if replaces_radius_jewel(s) else 0
                tail = (_advance(t, "figureSmall", UNRELIABLE_SHORT) + 6 if s.unreliable
                        else numbers)
                need = max(need, 8 + name + mark + tail)
                if s.replaces:   # the details' "Jewel socket  replaces <name · base>"
                    chip = _advance(t, "small", slot_words(s)) + 16
                    need = max(need, chip + 8 + _name_base_width(
                        "replaces ", short_name(s.replaces), jewel_base(s), t) + mark)
        return need

    def least_width(self) -> int:
        """The width below which something would have to be cut, not shortened or wrapped:
        the stat table's number columns (beside a name of 40 px), the jewel table's numbers,
        one slot button, two tiles side by side, the verdict's word."""
        result, t = self.result, self.t
        if self.state != "result" or result is None or not result.slots:
            return 0
        slots = result.slots
        need = 2 * self._tile_width() + TILE_SPACING
        rows = [r for s in slots for r in rows_for(s)]
        if rows:
            need = max(need, 40 + sum(_column_widths(rows, t)) + 3 * GRID_SPACING)
        if is_jewel_result(result):
            cells = _jewel_widths(slots, t)
            need = max(need, 8 + 40 + RadiusMark.SIZE + 8 + sum(cells) + 6 * len(cells))
        elif len(slots) > 1:
            _columns, compact = self._slot_columns()
            need = max(need, max(SlotButton.needed_width(
                slot_texts(s, headline(s, result.rank_mode), i == 0 and s.rankable),
                compact, t) for i, s in enumerate(slots)))
        word, _note = verdict(result)
        return max(need, _advance(t, "strong", word))

    def planned_width(self) -> int:
        """The width to lay the result out for: what it wants, between DEFAULT_CONTENT and
        the window's limit (MAX_WIDTH and the screen); above that limit only for what can't
        be shortened or wrapped (`least_width`: a number column is never lost), up to the
        screen."""
        window = self.window()   # the comparison window says how wide it may grow
        limit = (window.content_limit() if hasattr(window, "content_limit")
                 else DEFAULT_CONTENT + 170)
        screen = (window.screen_limit() if hasattr(window, "screen_limit") else limit)
        limit = max(DEFAULT_CONTENT, int(limit))
        width = max(DEFAULT_CONTENT, min(self.wanted_width(), limit))
        return max(width, min(self.least_width(), max(DEFAULT_CONTENT, int(screen))))

    def _slot_columns(self, width: int | None = None) -> tuple[int, bool]:
        """(columns, compact) of the slot buttons: up to three in a row (rings), weapons two
        per weapon set; with `width`, fewer columns when that many don't fit (the row wraps
        instead of being cut)."""
        result = self.result
        weapons = all(s.weapon_set for s in result.slots)
        columns = 2 if weapons else min(3, len(result.slots))
        compact = weapons or len(result.slots) > 3
        if width is not None:
            widest = max(SlotButton.needed_width(
                slot_texts(s, headline(s, result.rank_mode), i == 0 and s.rankable),
                compact, self.t) for i, s in enumerate(result.slots))
            while columns > 1 and columns * widest + (columns - 1) * SLOT_SPACING > width:
                columns -= 1
        return columns, compact

    def _tile_width(self) -> int:
        """The widest of the four tiles over every slot (caption, figure, the skill's name)."""
        t = self.t
        widest = 0
        for slot in self.result.slots:
            for tile in tiles(slot, self.result):
                widest = max(widest, _advance(t, "heading", tile.caption.upper()),
                             _advance(t, "figure" if tile.hint else "tileFigure", tile.value),
                             _advance(t, "small", tile.note) + 2)
        return widest

    # -- equipment and flasks --

    def _verdict(self) -> list[QWidget]:
        """"No upgrade" or "Mirrorworthy" at the top, short and calm (pob.view.verdict)."""
        word, note = verdict(self.result)
        if not word:
            return []
        t = self.t
        head = Label(word, objectName="verdict")
        head.setProperty("tone", "good" if word == MIRRORWORTHY else "bad")
        ingame.role_font(head, "strong", t)
        _restyle(head)
        one_line = (_advance(t, "strong", word) + 8 + _advance(t, "small", note) + 4
                    <= self.content_width)
        if one_line:   # the word and its note side by side, centred
            box = QWidget()
            line = QHBoxLayout(box)
            line.setContentsMargins(0, 0, 0, 2)
            line.setSpacing(8)
            line.addStretch()
            small = Label(note, objectName="verdictNote")
            small.setTextFormat(Qt.TextFormat.PlainText)
            ingame.role_font(small, "small", t)
            line.addWidget(head, 0, Qt.AlignmentFlag.AlignBaseline)
            line.addWidget(small, 0, Qt.AlignmentFlag.AlignBaseline)
            line.addStretch()
            return [box]
        # too long for one line (v0.56.1, the maintainer's report: the note was cut and pushed the
        # whole window's right side out of view): the word centred, the note wrapped under it
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 2)
        col.setSpacing(0)
        head.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        col.addWidget(head)
        col.addWidget(_label(note, "verdictNote", t, "small", centre=True))
        return [box]

    def _slot_widgets(self) -> list[QWidget]:
        result = self.result
        slot = result.slots[self.selected]
        widgets: list[QWidget] = self._verdict()
        if len(result.slots) > 1:
            widgets.append(self._slot_buttons())
        widgets += self._details(slot)
        return widgets

    def _slot_buttons(self) -> QWidget:
        """One SlotButton per slot: up to three in a row (rings), weapons one row per weapon
        set in two columns, main hand first."""
        result = self.result
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(SLOT_SPACING)
        grid.setVerticalSpacing(4)
        weapons = all(s.weapon_set for s in result.slots)
        # as many in a row as fit the planned width (v0.56.1): the row wraps, never cut
        columns, compact = self._slot_columns(self.content_width)
        if weapons:   # set I left to right, then set II, main hand first
            order = sorted(range(len(result.slots)),
                           key=lambda i: (result.slots[i].weapon_set, result.slots[i].hand != "Main hand"))
        else:
            order = list(range(len(result.slots)))
        for position, index in enumerate(order):
            slot = result.slots[index]
            button = SlotButton(slot, headline(slot, result.rank_mode),
                                best=index == 0 and slot.rankable,
                                selected=index == self.selected,
                                on_click=lambda i=index: self.select(i),
                                kind=item_kind(result.base, slot.slot), t=self.t,
                                compact=compact)
            grid.addWidget(button, position // columns, position % columns)
        for column in range(columns):
            grid.setColumnStretch(column, 1)
        return box

    def _details(self, slot) -> list[QWidget]:
        result = self.result
        t = self.t
        widgets: list[QWidget] = []
        head = QWidget()
        line = QHBoxLayout(head)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        label = Label(slot_words(slot), objectName="slotChip")   # which slot, in words
        ingame.role_font(label, "small", t)
        line.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
        if slot.socket and slot.replaces:
            replaces = NameBaseLabel(short_name(slot.replaces), jewel_base(slot), "replaces ",
                                     t.muted, t)
            line.addWidget(replaces, 1)
            if replaces_radius_jewel(slot):
                line.addWidget(_radius_tag(t), 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            line.addWidget(_label(slot_heading(slot, also=False), "replaces", t), 1,
                           Qt.AlignmentFlag.AlignVCenter)
        widgets.append(head)
        if slot.also_replaces:
            also = _label(also_removes(slot), "buildWarn", t, "small", centre=True)
            also.setToolTip("Path of Building's own rule: this off-hand can't be held together "
                            "with the new main hand, so the comparison leaves it out.")
            widgets.append(also)
        if slot.unreliable:
            widgets.append(_label(slot.unreliable, "buildWarn", t, "small"))
        widgets.append(self._tiles(slot))
        if slot.dps_off:   # 1.0.2.12: why the DPS tile shows "—"
            widgets.append(_label(slot.dps_off, "buildWarn", t, "small"))
        if radius_note(slot):
            note = _label(radius_note(slot), "buildWarn", t, "small")
            note.setToolTip(RADIUS_TIP)
            widgets.append(note)
        warnings = slot_warnings(slot) + ([result.level_warning] if result.level_warning else [])
        for warning in warnings:
            widgets.append(_label("⚠ " + warning, "buildBad", t, "small"))
        if result.assumed:   # the upgrade search's runes / quality (v0.47.0): an estimate
            words = "; ".join(a.replace(" -> ", " → ") for a in result.assumed)
            note = _label("≈ Estimate, assumed: " + words, "buildWarn", t, "small")
            note.setToolTip("Find upgrades compared this listing as it would be after you "
                            "change it: these numbers aren't the listing as it is sold.")
            widgets.append(note)
        # (a skill without any DPS says "Pick a skill" in its tile instead)
        if result.dps_never_changes and slot.weapon_set and abs(slot.dps.before) > 1e-6:
            widgets.append(_label(DPS_HINT, "buildWarn", t, "small"))
        widgets += self._stat_rows(slot)
        if result.not_counted:
            lines = counted_lines(result.not_counted)   # each once, "×2" for a repeat
            shown = lines[:NOT_COUNTED_SHOWN]
            text = "Not counted by PoB: " + "; ".join(shown)
            if len(lines) > len(shown):
                text += f"; and {len(lines) - len(shown)} more"
            note = _label(text, "buildSmall", t, "small")
            note.setToolTip("Path of Building reads these lines but doesn't calculate them, "
                            "so the numbers above leave them out:\n" + "\n".join(lines))
            widgets.append(note)
        if not slot.socket and not self.equip_allowed:
            pass   # a listing (not the user's item): Equip isn't offered
        elif not slot.socket:
            equip = _button(EQUIP, lambda s=slot.slot: self.equip_clicked.emit(s),
                            t, "primary")
            equip.setToolTip(EQUIP_TIP)
            widgets.append(_centre(equip))
        else:
            widgets.append(_label("Jewels in the passive tree: change them in Path of "
                                  "Building.", "buildSmall", t, "small", centre=True))
        return widgets

    def _tiles(self, slot) -> QWidget:
        """DPS, EHP, Life, ES: open tiles, a caption over a large figure in its tone."""
        t = self.t
        box = QWidget()
        row = QGridLayout(box)
        row.setContentsMargins(0, 4, 0, 2)
        row.setHorizontalSpacing(TILE_SPACING)
        row.setVerticalSpacing(4)
        # four side by side; two by two when four don't fit the planned width (v0.56.1)
        per_row = 4 if 4 * self._tile_width() + 3 * TILE_SPACING <= self.content_width else 2
        for column in range(per_row):
            row.setColumnStretch(column, 1)
        for index, tile in enumerate(tiles(slot, self.result)):
            frame = QFrame(objectName="tile")
            col = QVBoxLayout(frame)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(0)
            caption = Label(tile.caption.upper(), objectName="tileCaption")
            ingame.role_font(caption, "heading", t)
            col.addWidget(caption)
            if tile.hint:   # a word, not a number: smaller, so it fits the tile
                value = _figure(tile.value, t.accent_hi, t, "figure",
                                align=Qt.AlignmentFlag.AlignLeft)
                value.setMinimumHeight(QFontMetrics(t.font("tileFigure")).height())
            else:
                value = _figure(tile.value, tone_colour(tile.tone, t), t, "tileFigure",
                                align=Qt.AlignmentFlag.AlignLeft)
            col.addWidget(value)
            if tile.note:
                note = ElidedLabel(tile.note, t.help, t, "small")
                note.setToolTip(f"DPS of: {tile.note} (choose the skill on the Build page)")
                col.addWidget(note)
            if tile.tip:
                frame.setToolTip(tile.tip)
                value.setToolTip(tile.tip)
            row.addWidget(frame, index // per_row, index % per_row, Qt.AlignmentFlag.AlignTop)
        return box

    def _stat_rows(self, slot) -> list[QWidget]:
        rows = rows_for(slot)
        main = [r for r in rows if not r.minor]
        minor = [r for r in rows if r.minor]
        widgets: list[QWidget] = []
        self._widths = _column_widths(rows, self.t)   # the same columns for main rows and More
        if main:
            widgets.append(self._grid(main))
        elif not minor and not slot.dps.changed:
            widgets.append(_label("No other stat changes.", "buildSmall", self.t, "small"))
        if minor:
            arrow = "▾" if self.more_open else "▸"
            toggle = _button(f"{arrow} More ({len(minor)})", self._toggle_more, self.t,
                             name="linkButton", font="small")
            toggle.setToolTip("Small changes: regeneration, recovery, costs and changes under "
                              "0.5 %.")
            more = QWidget()
            col = QVBoxLayout(more)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(0)
            col.addWidget(_left(toggle))
            if self.more_open:
                col.addWidget(self._grid(minor, groups=False))
            widgets.append(more)
        return widgets

    def _grid(self, rows, groups: bool = True) -> QWidget:
        t = self.t
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(GRID_SPACING)
        grid.setVerticalSpacing(0)
        grid.setColumnStretch(0, 1)
        for column, width in enumerate(self._widths, start=1):
            grid.setColumnMinimumWidth(column, width)
        r = 0
        current = None
        for row in rows:
            if groups and row.group != current:
                current = row.group
                head = Label(GROUP_TITLES.get(current, current), objectName="group")
                ingame.role_font(head, "heading", t)
                head.setContentsMargins(0, 4, 0, 0)   # (a style-sheet padding shifted it right)
                grid.addWidget(head, r, 0, 1, 4)
                r += 1
            colour = t.good if row.good else t.bad
            grid.addWidget(ElidedLabel(row.label, t.text, t), r, 0)
            grid.addWidget(_figure(row.values, t.muted, t), r, 1)
            grid.addWidget(_figure(row.delta, colour, t, "figure"), r, 2)
            grid.addWidget(_figure(row.pct, colour, t), r, 3)
            r += 1
        return box

    def _toggle_more(self) -> None:
        self.more_open = not self.more_open
        self.more_toggled.emit(self.more_open)
        self._render()
        self.size_toggled.emit()

    # -- jewels --

    def _jewel_widgets(self) -> list[QWidget]:
        result = self.result
        t = self.t
        normal, special = jewel_groups(result)
        widgets: list[QWidget] = self._verdict()
        if result.jewel and result.jewel.reasons:
            from ..pob.view import JEWEL_REASONS
            widgets.append(_label("This jewel can't be compared reliably: "
                                  f"{JEWEL_REASONS[result.jewel.reasons[0]]}.", "buildWarn",
                                  t, "small"))
        table = QWidget()
        grid = QGridLayout(table)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(1)
        r = 0
        self._cell_widths = _jewel_widths(result.slots, t)
        head = self._jewel_line(("Socket", "DPS", "Life", "ES", "EHP"))
        grid.addWidget(head, r, 0)
        r += 1
        shown = normal if self.show_all_jewels else normal[:JEWELS_SHOWN]
        for slot in shown:
            grid.addWidget(self._jewel_row(slot), r, 0)
            r += 1
        widgets.append(table)
        if len(normal) > JEWELS_SHOWN:
            text = ("Show fewer" if self.show_all_jewels
                    else f"▸ Show all ({len(normal)})")
            widgets.append(_left(_button(text, self._toggle_jewels, t, name="linkButton",
                                         font="small")))
        if special:
            arrow = "▾" if self.special_open else "▸"
            widgets.append(_left(_button(
                f"{arrow} Unique and special jewels ({len(special)})", self._toggle_special,
                t, name="linkButton", font="small")))
            if self.special_open:
                box = QWidget()
                col = QVBoxLayout(box)
                col.setContentsMargins(0, 0, 0, 0)
                col.setSpacing(1)
                for slot in special:
                    col.addWidget(self._jewel_row(slot))
                widgets.append(box)
        widgets.append(_hairline())
        slot = result.slots[self.selected]
        widgets += self._details(slot)
        return widgets

    def _jewel_row(self, slot) -> QWidget:
        t = self.t
        index = self.result.slots.index(slot)
        row = ClickRow(lambda i=index: self.select(i))
        row.setProperty("selected", index == self.selected)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(4, 1, 4, 1)
        layout.setSpacing(6)
        star = "★ " if index == 0 and slot.rankable else ""
        if slot.replaces:
            name = NameBaseLabel(short_name(slot.replaces), jewel_base(slot), star, t.text, t)
        else:
            name = ElidedLabel(star + "Empty socket", t.text, t)
        tip = slot_heading(slot) + (f" · {jewel_base(slot)}" if jewel_base(slot) else "")
        name.setToolTip(tip + (f"\n{slot.unreliable}" if slot.unreliable else ""))
        layout.addWidget(name, 1)
        if replaces_radius_jewel(slot):
            layout.addWidget(_radius_tag(t), 0, Qt.AlignmentFlag.AlignVCenter)
        if slot.unreliable:
            layout.addWidget(_figure(UNRELIABLE_SHORT, t.warn, t))
        else:
            for cell, width in zip(jewel_cells(slot), self._cell_widths):
                colour = (t.help if cell == "—" else
                          t.good if cell.startswith("+") else t.bad)
                figure = _figure(cell, colour, t)
                figure.setFixedWidth(width)
                layout.addWidget(figure)
        _restyle(row)
        return row

    def _jewel_line(self, cells) -> QWidget:
        """The jewel table's column heads."""
        t = self.t
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(6)
        first = Label(cells[0], objectName="tableHead")
        ingame.role_font(first, "label", t)
        layout.addWidget(first, 1)
        for cell, width in zip(cells[1:], self._cell_widths):
            label = Label(cell, objectName="tableHead")
            ingame.role_font(label, "label", t)
            label.setAlignment(Qt.AlignmentFlag.AlignRight)
            label.setFixedWidth(width)
            layout.addWidget(label)
        return row

    def _toggle_jewels(self) -> None:
        self.show_all_jewels = not self.show_all_jewels
        self._render()
        self.size_toggled.emit()

    def _toggle_special(self) -> None:
        self.special_open = not self.special_open
        self._render()
        self.size_toggled.emit()


def _jewel_widths(slots, t: Theme) -> tuple[int, int, int, int]:
    """The jewel table's DPS, Life, ES and EHP column widths: the widest number of each
    (tabular digits, + 2 px) and of its head, at least JEWEL_CELL_MIN."""
    fm = QFontMetrics(t.font("figureSmall"))
    head = QFontMetrics(t.font("label"))
    widths = [max(JEWEL_CELL_MIN, head.horizontalAdvance(h) + 2)
              for h in ("DPS", "Life", "ES", "EHP")]
    for slot in slots:
        for i, cell in enumerate(jewel_cells(slot)):
            widths[i] = max(widths[i], fm.horizontalAdvance(cell) + 2)
    return tuple(widths)


def _name_base_width(prefix: str, name: str, base: str, t: Theme) -> int:
    """A NameBaseLabel's width with nothing shortened: the name in the body font, " · base"
    in the small one."""
    return (_advance(t, "body", prefix + name)
            + (_advance(t, "small", f" · {base}") if base else 0) + 2)


def _column_widths(rows, t: Theme) -> tuple[int, int, int]:
    """The values, change and % columns' widths for these rows (tabular digits)."""
    plain = QFontMetrics(t.font("figureSmall"))
    bold = QFontMetrics(t.font("figure"))
    return (max((plain.horizontalAdvance(r.values) for r in rows), default=0),
            max((bold.horizontalAdvance(r.delta) for r in rows), default=0),
            max((plain.horizontalAdvance(r.pct) for r in rows), default=0))


def _row(widgets, stretch_before: bool) -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    if stretch_before:
        row.addStretch()
    for widget in widgets:
        row.addWidget(widget)
    row.addStretch()
    return box


def _left(*widgets: QWidget) -> QWidget:
    return _row(widgets, False)


def _centre(*widgets: QWidget) -> QWidget:
    return _row(widgets, True)


def _hairline() -> QFrame:
    return QFrame(objectName="hairline")


__all__ = ["BuildPanel", "GROUP_ORDER"]
