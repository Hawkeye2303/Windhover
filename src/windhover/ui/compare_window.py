"""The build comparison windows (Ctrl+Alt+B, the Build page's paste field and a
trade result's "Compare with build"; CLAUDE.md section 4g): what an item would change for the
user's Path of Building build.

Layout C5 (v0.35.2, docs/ui.md "In-game windows"): in the in-game theme (Settings >
Appearance; `set_theme` applies it at once, also while open), like the price window but
separate from it: both can be open at once, and opening or updating one never closes, moves
or changes the other. A window never takes focus (it has no text fields):
WindowDoesNotAcceptFocus and shown without activating, so the game keeps its keys.

Several windows (v0.45.0, the maintainer's wish; `CompareWindows` below):
- one current window, unpinned: the next item replaces its content; ✕, Esc or a left click
  outside it closes it; its position is remembered;
- pinning keeps a window with its item as a small card (name, base and slot, the change in
  DPS, EHP, life and ES; the price when the copied text or the listing has one); the next
  item opens in a new current window. Up to five pinned (MAX_PINNED): then the pin is greyed
  out and says why; a pinned window is never closed to make room. The arrow opens the full
  view and closes it again. Cards are placed beside the current window's place without
  covering each other, on the screen; a card the user dragged stays where it is;
- unpinning makes a window the current one (an existing current one closes);
- ✕ closes one window, Esc only the current one; from two pinned on, "Close all";
- the build changed (another build, set, DPS skill, Equip, Undo, Recalculate): pinned cards
  are marked "Older build" with a Recalculate button; they never recalculate by themselves;
- in memory only: gone when the app quits. A closed pinned window is deleted.
One shared click-outside watcher (outside_click.py), registered to the current window only
while it is open; the cards' rectangles count as inside (`extra`). With only cards open no
raw mouse input is registered at all. One shared PoB worker (the app's queue).

It opens at once with the item's name and base and "Calculating…", and the app fills in the
result (ui/build_panel.py) from a comparison on a worker thread. Nothing here sends anything:
the buttons only emit signals.

Size: a card is CARD_WIDTH wide. The full view is WIDTH wide unless the result's content
needs more (v0.56.1, the maintainer's report: a ring with three ring slots cut the window's whole
right side): the panel works its width out once per result from the content of every slot
(`BuildPanel.wanted_width`), and the window grows to it, up to MAX_WIDTH and the screen;
beyond that the slot buttons take fewer columns, the tiles go two by two and stat names are
shortened (with their tooltip), never a number. Taller than the screen, the content scrolls
and the window is wider by the scroll bar, so the bar never covers a number. The height is
the shown slot's content, without unused space (v0.38.1). Its top edge stays where it is
when another slot is chosen. While the same item is recalculated it keeps its size until the
result arrives (a new item starts afresh).
"""
import re

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPen,
)
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from . import ingame, kit, theme, themes
from ..number_format import plain
from .build_panel import BuildPanel, slot_words, tone_colour
from .fresh_show import show_fresh
from .. import system
from ..system import game_windows
from .outside_click import OutsideClicks
from .price_window import OPEN_LISTING_TIP, PANEL_MARGINS, WIDTH
from .widgets import Label

TITLE = "Build comparison"
"""Capitals come from the heading font (Gold, Violet)."""
MARGINS = PANEL_MARGINS
CARD_WIDTH = 320
"""A pinned card's width (the full view is WIDTH, like the price window, or wider)."""
MAX_WIDTH = 640
"""The widest the full view grows for its content (v0.56.1); never wider than the screen."""
SCREEN_SPARE = 20
"""Pixels of the screen's width the window always leaves free."""
MAX_PINNED = 5
"""Pinned windows at most (the maintainer's limit), plus the current one."""
GAP = 8
"""Pixels between cards, and between a card and the current window's place."""

PIN_TIP_OFF = ("Pin: keep this item in a small card; the next item opens in a new window")
PIN_TIP_ON = ("Pinned. Click to unpin: this becomes the current window (an open current "
              "window closes)")
PIN_TIP_FULL = (f"{MAX_PINNED} windows are pinned, the most: close or unpin one to pin "
                "this one")
OPEN_TIP = "Show the full comparison"
SHRINK_TIP = "Back to the small card"
CLOSE_ALL_TIP = "Close every build comparison window"
STALE_TEXT = "Older build"
STALE_TIP = ("The build changed after this item was calculated (another build, item set, "
             "skill set, tree or DPS skill, Equip, Undo or Recalculate). Pinned windows never "
             "calculate again by themselves.")
RECALC_TIP = "Calculate this item again with the build as it is now (on this computer)"
NOT_CALCULATED = "Not calculated"

_PRICE = re.compile(r"^Note:[ \t]*(~(?:b/o|price))[ \t]+(\S+)[ \t]+(\S.*)$", re.MULTILINE)
"""Each part starts where the one before ends, so a line of 30,000 spaces is read once
(1.0.15.4): with a lazy end every space was tried again, and the app froze."""


def price_of_text(text: str) -> str:
    """The asking price a copied item carries ('~b/o 1 exalted') from its "Note: ~b/o 1
    exalted" line (the game's copy of a priced item in a premium tab and the trade site's
    copy; the format is assumed from the known lines, not seen in a sample); '' when it has
    none. Never looked up anywhere."""
    match = _PRICE.search(text or "")
    if match is None:
        return ""
    kind, amount, currency = match.groups()
    return f"{kind} {amount} {currency.rstrip()}"


def price_of_listing(listing) -> str:
    """A trade listing's price as the site shows it ('~b/o 1 exalted'); '' without one."""
    if listing is None or listing.amount is None or not listing.currency:
        return ""
    amount = plain(listing.amount)   # never "1.5e+06" (v0.68.2)
    kind = listing.price_type or "~b/o"
    return f"{kind} {amount} {listing.currency}"


FROM_CLIPBOARD = "From your clipboard (not the item under the mouse)"
"""Ctrl+Alt+B's note when its copy brought nothing new and the item already on the
clipboard is compared (v0.79.17, the first-install test)."""
FROM_CLIPBOARD_TIP = ("The game sent nothing new for this press, so the item you copied "
                      "earlier (e.g. with the trade window's copy button) is compared. Hover "
                      "an item and press again to compare that one.")

class PinButton(QPushButton):
    """A drawn pushpin: tilted and outlined when off, upright and filled in the accent when
    on. Checkable; never takes focus; greyed out (with its reason) when no more can be
    pinned."""

    def __init__(self, t):
        super().__init__()
        self.t = t
        self.full = False
        self.setCheckable(True)
        self.setProperty("role", "quiet")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Pin")
        self.setFixedSize(24, 22)
        self.toggled.connect(self._tip)
        self._tip(False)

    def set_full(self, full: bool) -> None:
        """Five are pinned: an unpinned window's pin can't be used (a pinned one can always
        be unpinned). Disabled buttons still show their tooltip (WA_AlwaysShowToolTips)."""
        self.full = bool(full)
        self.setEnabled(not (self.full and not self.isChecked()))
        self._tip(self.isChecked())

    def _tip(self, on: bool) -> None:
        self.setToolTip(PIN_TIP_ON if on else PIN_TIP_FULL if self.full else PIN_TIP_OFF)
        self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        if not self.isEnabled():
            colour = QColor(self.t.disabled)
        else:
            colour = QColor(self.t.accent_hi if on else
                            (self.t.text if self.underMouse() else self.t.muted))
        p.translate(self.width() / 2, self.height() / 2)
        if not on:
            p.rotate(40)
        pen = QPen(colour, 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(colour if on else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(-3.5, -8, 7, 6.5), 1.5, 1.5)   # the head
        p.drawLine(QPointF(-6, -1.5), QPointF(6, -1.5))           # its plate
        p.drawLine(QPointF(0, -1.5), QPointF(0, 8))               # the needle
        p.end()


class ArrowButton(QPushButton):
    """The card's open/shrink arrow: a drawn chevron (down = open the full view, up =
    back to the card). Never takes focus."""

    def __init__(self, t):
        super().__init__()
        self.t = t
        self.down = True
        self.setProperty("role", "quiet")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(22, 22)
        self.set_down(True)

    def set_down(self, down: bool) -> None:
        self.down = bool(down)
        self.setAccessibleName("Open" if self.down else "Shrink")
        self.setToolTip(OPEN_TIP if self.down else SHRINK_TIP)
        self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour = QColor(self.t.text if self.underMouse() else self.t.accent_hi)
        pen = QPen(colour, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.translate(self.width() / 2, self.height() / 2)
        d = 1 if self.down else -1
        p.drawPolyline([QPointF(-4.5, -2 * d), QPointF(0, 2.5 * d), QPointF(4.5, -2 * d)])
        p.end()


class CardName(Label):
    """The item's name in its rarity colour; a long one wraps onto a second line (v0.56.1:
    it was cut with "…", the maintainer's wish: nothing cut)."""

    def __init__(self):
        super().__init__(objectName="cardName", wordWrap=True)
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.setMinimumWidth(40)

    def set_name(self, text: str, colour: str) -> None:
        self._full = text
        self.setText(text)
        self.setStyleSheet(f"color: {colour};")


class CompareWindow(QWidget):
    closed = Signal()
    moved = Signal(QPoint)
    pin_toggled = Signal(bool)
    # the manager's signals: the window passes itself (no closures that hold it)
    pin_requested = Signal(object, bool)
    closed_window = Signal(object)
    close_all_clicked = Signal()
    recalc_clicked = Signal(object)
    dragged = Signal(object)
    open_listing_clicked = Signal(object)

    def __init__(self, theme_key: str | None = None, clicks: OutsideClicks | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        theme.apply_app(QApplication.instance())
        self.setWindowTitle("Build comparison")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.window_theme = t = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.rarity = ""
        self.name = ""
        self.base = ""
        self.setStyleSheet(self._style(t))
        self.setFixedWidth(WIDTH)
        if clicks is None:   # on its own (tools): its own watcher, the price window's peer
            clicks = OutsideClicks(group="item windows")
            clicks.on_outside = lambda: QTimer.singleShot(0, self, self._outside_click)
            clicks.on_press = clicks.on_outside
        self.outside_clicks = clicks
        self.managed = False
        """Shown by CompareWindows (its pin asks the manager; the watcher is shared)."""
        self.watch_hwnd: int | None = None
        """The window handle the shared watcher was started with for this window."""
        self.watch_always = False
        """Tests: start the (fake) watcher off Windows too."""
        self._drag_offset: QPoint | None = None
        self._drag_start: QPoint | None = None
        self._floor = 0
        """The height kept while the item shown is recalculated (Calculating…)."""
        self._width_floor = WIDTH
        """The width kept while the item shown is recalculated."""
        # what this window shows (v0.45.0: each window keeps its own item)
        self.item_text = ""
        """The item's text (read once for its press, or the listing's); never re-read."""
        self.source = "copy"
        """copy (Ctrl+Alt+B), fallback (Ctrl+Alt+B's copy brought nothing new, so the item
        already on the clipboard, v0.79.17), listing or paste (the Build page)."""
        self.price = ""
        self.listing = None
        """The trade listing the item came from (source listing), kept in memory only."""
        self.listing_ticked: tuple[str, ...] = ()
        """The stat ids ticked in the price window when the listing was compared: "↗"
        searches their exact values (v0.46.0)."""
        self.fill: dict | None = None
        """The upgrade search's runes and quality assumed for a listing (v0.47.0): kept for
        Recalculate on a pinned card."""
        self.gen = 0
        """The app's generation of the item shown: an older comparison's answer is dropped."""
        self.stale = False
        self.not_calculated = False
        self.card = False
        """Shown as the small card (pinned windows only)."""
        self.card_pos: QPoint | None = None
        """Where the card is (kept while its full view is open)."""
        self.placed = False
        """The user dragged this pinned window: nothing ever moves it."""
        self.gone = False
        """Closed for good (a pinned window): late answers are dropped."""
        self.from_browser = False
        """Opened by a Compare click on a trade listing in the browser
        (feature/trade-site-compare): at the browser's right edge, and a click outside
        doesn't close it (the user goes on clicking in the browser): only ✕, Esc or the next
        comparison."""
        self.anchor_right: int | None = None
        """The browser's right edge the window keeps its right side at while it grows
        (dropped when the user drags it)."""

        panel = self.panel_frame = QFrame(objectName="panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(*ingame.frame_margins(t, MARGINS))
        layout.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.arrow = ArrowButton(t)
        self.arrow.clicked.connect(self.toggle_card)
        self.arrow.hide()
        bar.addWidget(self.arrow, 0, Qt.AlignmentFlag.AlignVCenter)
        self.window_title = Label(TITLE, objectName="windowTitle")
        kit.font_role(self.window_title, "heading")
        bar.addWidget(self.window_title, 1)
        self.card_name = CardName()
        ingame.role_font(self.card_name, "strong", t)
        self.card_name.hide()
        bar.addWidget(self.card_name, 1)
        self.close_all = QPushButton("Close all", objectName="closeAll")
        self.close_all.setProperty("role", "quiet")
        ingame.role_font(self.close_all, "small", t)
        self.close_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_all.setToolTip(CLOSE_ALL_TIP)
        self.close_all.clicked.connect(self.close_all_clicked)
        self.close_all.hide()
        bar.addWidget(self.close_all, 0, Qt.AlignmentFlag.AlignVCenter)
        # "↗" (v0.46.0): the listing this item came from, on the trade site (a listing only:
        # an item from the clipboard or the paste field has no known seller)
        self.open_button = QPushButton("↗", objectName="openListing")
        self.open_button.setProperty("role", "link")
        self.open_button.setFixedSize(20, 22)
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_button.setToolTip(OPEN_LISTING_TIP)
        self.open_button.setAccessibleName("Open on trade site")
        self.open_button.clicked.connect(lambda _=False: self.open_listing_clicked.emit(self))
        self.open_button.hide()
        bar.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.pin = PinButton(t)
        self.pin.clicked.connect(self._pin_clicked)
        bar.addWidget(self.pin, 0, Qt.AlignmentFlag.AlignVCenter)
        self.close_button = close = QPushButton("✕", objectName="closeButton")
        close.setProperty("role", "quiet")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip("Close (or click outside the window)")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(self.close_window)
        bar.addWidget(close)
        layout.addLayout(bar)
        # C5: the item's name centred in its rarity colour, the base under it, the rule
        self.title = Label(objectName="title", wordWrap=True,
                           alignment=Qt.AlignmentFlag.AlignHCenter)
        kit.font_role(self.title, "itemTitle")
        self.subtitle = Label(objectName="subtitle", wordWrap=True,
                              alignment=Qt.AlignmentFlag.AlignHCenter)
        kit.font_role(self.subtitle, "body")
        self.price_label = Label(objectName="cardPrice", wordWrap=True,
                                 alignment=Qt.AlignmentFlag.AlignHCenter)
        ingame.role_font(self.price_label, "small", t)
        self.price_label.setToolTip("The asking price in the item's text (not looked up)")
        # v0.79.17: Ctrl+Alt+B's copy brought nothing, so the item already on the clipboard
        self.source_label = Label(FROM_CLIPBOARD, objectName="sourceNote", wordWrap=True,
                                  alignment=Qt.AlignmentFlag.AlignHCenter)
        ingame.role_font(self.source_label, "small", t)
        self.source_label.setToolTip(FROM_CLIPBOARD_TIP)
        for label in (self.title, self.subtitle, self.price_label, self.source_label):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            layout.addWidget(label)
        self.price_label.hide()
        self.source_label.hide()
        # the card's line under the name: base · slot on the left, the price on the right
        self.card_meta = QWidget(objectName="cardMeta")
        meta = QHBoxLayout(self.card_meta)
        meta.setContentsMargins(0, 0, 0, 0)
        meta.setSpacing(8)
        self.card_slot = Label(objectName="cardSlot", wordWrap=True)   # wraps (v0.56.1)
        self.card_slot.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.card_price = Label(objectName="cardPrice")
        for label, stretch in ((self.card_slot, 1), (self.card_price, 0)):
            label.setTextFormat(Qt.TextFormat.PlainText)
            ingame.role_font(label, "small", t)
            meta.addWidget(label, stretch, Qt.AlignmentFlag.AlignVCenter)
        self.card_price.setToolTip(self.price_label.toolTip())
        self.card_meta.hide()
        layout.addWidget(self.card_meta)
        # "Older build" with its Recalculate button (pinned windows only)
        self.stale_box = QWidget(objectName="staleBox")
        line = self.stale_line = QHBoxLayout(self.stale_box)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        line.addStretch()
        self.stale_label = Label(STALE_TEXT, objectName="staleText")
        ingame.role_font(self.stale_label, "small", t)
        self.stale_label.setToolTip(STALE_TIP)
        self.recalc_button = QPushButton("Recalculate", objectName="recalc")
        self.recalc_button.setProperty("role", "secondary")
        ingame.role_font(self.recalc_button, "small", t)
        self.recalc_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recalc_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.recalc_button.setToolTip(RECALC_TIP)
        self.recalc_button.clicked.connect(lambda _=False: self.recalc_clicked.emit(self))
        line.addWidget(self.stale_label, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(self.recalc_button, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addStretch()
        self.stale_box.hide()
        layout.addWidget(self.stale_box)
        self.rule = ingame.Rule()
        layout.addWidget(self.rule)
        # the card's numbers: DPS, EHP, Life, ES of the slot shown, or the state in a line
        self.card_box = QWidget(objectName="cardBox")
        self.card_row = QHBoxLayout(self.card_box)
        self.card_row.setContentsMargins(0, 0, 0, 0)
        self.card_row.setSpacing(8)
        self.card_box.hide()
        layout.addWidget(self.card_box)
        self.build = BuildPanel(t.key)
        self.build.content_changed.connect(self._fit)
        self.build.size_toggled.connect(self._remeasure)
        self.scroll = QScrollArea(objectName="compareScroll", widgetResizable=True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setMinimumHeight(1)   # sized to its content (a one-line state is short)
        self.scroll.setStyleSheet("#compareScroll, #compareScroll > QWidget > QWidget "
                                  "{ background: transparent; }")
        self.scroll.setWidget(self.build)
        layout.addWidget(self.scroll, 1)

    @staticmethod
    def _style(t) -> str:
        return ingame.window_style(t) + (
            f"\n#staleText {{ color: {t.warn}; }}\n#cardPrice {{ color: {t.accent_hi}; }}\n"
            f"#sourceNote {{ color: {t.warn}; }}\n"
            f"#cardState {{ color: {t.muted}; }}\n#cardCaption {{ color: {t.muted}; }}\n"
            f"#cardSlot {{ color: {t.muted}; }}\n"
            f"QPushButton#recalc {{ padding: 1px 10px; }}\n"
            f"QPushButton#closeAll {{ padding: 1px 4px; }}\n")

    # ---- content ----

    def show_item(self, name: str, base: str = "", rarity: str = "") -> None:
        """A new item (the current window only): its name and base at once; the app fills
        the build part."""
        self.name, self.base = name or base or "Item", base if base and base != name else ""
        self.title.setText(self.name)
        self.rarity = rarity
        self._colour_title()
        self.subtitle.setText(self.base)
        self.subtitle.setVisible(bool(self.base))
        self.set_price(self.price)
        self.source_label.setVisible(self.source == "fallback" and not self.card)
        self.open_button.setVisible(self.can_open)
        self.set_stale(False)
        self._floor = 0   # a new item: its own height (the last item's content goes first)
        self._width_floor = WIDTH
        self.build._body([])
        self._fit()
        show_fresh(self)   # 1.0.6.5: never the previous item's picture for a frame
        self.raise_()   # on top, never activated: the game keeps focus and the hotkeys
        if self.from_browser:   # clicks in the browser go on: they never close it
            if self.watching():
                self.outside_clicks.stop()
        else:
            self.start_watching()
        QTimer.singleShot(0, self, self._refit)

    def place_beside_browser(self, browser: QRect) -> None:
        """Opened from a Compare click in the browser: its right side at the browser
        window's right edge (`browser`: that window's rectangle, from its size and position
        only), a little below its top, on the browser's screen."""
        self.from_browser = True
        screen = QGuiApplication.screenAt(browser.center()) or QApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else browser
        right = min(browser.right(), area.right()) + 1 - BROWSER_GAP
        top = max(browser.top(), area.top()) + BROWSER_TOP
        self.anchor_right = right
        self.move(right - self.width(), top)
        self.keep_on_screen()

    def leave_browser(self, pos: QPoint) -> None:
        """The next comparison isn't from the browser: back to the remembered place and the
        usual click-outside close."""
        self.from_browser = False
        self.anchor_right = None
        self.move(pos)

    @property
    def can_open(self) -> bool:
        """The item came from a trade listing whose seller is known: "↗" is offered."""
        return self.listing is not None and bool(getattr(self.listing, "seller", ""))

    def start_watching(self) -> None:
        """The click-outside watcher on this (the current) window, on a real screen only."""
        if self.outside_clicks is not None and (
                self.watch_always or game_windows.on_a_real_screen()):
            self.watch_hwnd = int(self.winId())
            self.outside_clicks.start(self.watch_hwnd)

    def set_price(self, price: str) -> None:
        self.price = price or ""
        self.price_label.setText(self.price)
        self.price_label.setVisible(bool(self.price) and not self.card)
        self.card_price.setText(self.price)

    def set_stale(self, stale: bool, not_calculated: bool = False) -> None:
        """'Older build' (the build changed) or 'Not calculated' (its calculation was dropped),
        with Recalculate: pinned windows only; a refit follows."""
        self.stale, self.not_calculated = bool(stale), bool(not_calculated)
        self.stale_label.setText(NOT_CALCULATED if not_calculated else STALE_TEXT)
        show = self.pinned and (self.stale or self.not_calculated)
        if show != self.stale_box.isVisible():
            self.stale_box.setVisible(show)
            self._fit()

    def _colour_title(self) -> None:
        colour = ingame.rarity_colour(self.rarity, self.window_theme)
        self.title.setStyleSheet(f"color: {colour};")
        self.card_name.set_name(self.name, colour)

    def set_theme(self, key: str) -> None:
        """The in-game theme (Settings > Appearance): applied at once, also while open; the
        item, the comparison, the slot shown and the groups opened stay as they are."""
        t = themes.get(key, themes.DEFAULT_INGAME)
        if t is self.window_theme:
            return
        self.window_theme = t
        self.panel_frame.layout().setContentsMargins(*ingame.frame_margins(t, MARGINS))
        self.pin.t = self.arrow.t = t
        self.setStyleSheet(self._style(t))
        self._colour_title()
        ingame.refont(self, t)
        self.build.set_theme(key)   # draws its content again (content_changed: refit)
        if self.isVisible():
            QTimer.singleShot(0, self, self._refit)   # fonts are applied on Qt's next pass
        self.update()

    def _refit(self) -> None:
        if self.isVisible():
            self._fit()
            self.update()

    def show_result(self, *args, **kwargs) -> None:
        """The panel's show_result; the height follows the slot shown (see the module doc)."""
        self.build.show_result(*args, **kwargs)
        self._fit()

    def _remeasure(self) -> None:
        """The user opened or closed a group: the height follows."""
        self._fit()

    # ---- the card ----

    def set_card(self, on: bool) -> None:
        """The small card (pinned) or the full view."""
        self.card = bool(on)
        self.arrow.setVisible(self.pinned)
        self.arrow.set_down(self.card)
        self.window_title.setVisible(not self.card)
        self.card_name.setVisible(self.card)
        self.title.setVisible(not self.card)
        self.scroll.setVisible(not self.card)
        self.card_box.setVisible(self.card)
        # "Older build" left-aligned on the card (like its other lines), centred in full
        expand = QSizePolicy.Policy.Fixed if self.card else QSizePolicy.Policy.Expanding
        self.stale_line.itemAt(0).spacerItem().changeSize(0, 0, expand,
                                                          QSizePolicy.Policy.Minimum)
        self.stale_line.invalidate()
        self._card_subtitle()
        self._fit()

    def toggle_card(self) -> None:
        """The arrow: the full view and back to the card; the card returns to its place."""
        if not self.pinned:
            return
        if self.card:
            self.card_pos = QPoint(self.pos())
            self.set_card(False)
        else:
            self.set_card(True)
            if self.card_pos is not None:
                self.move(self.card_pos)
        self.keep_on_screen()

    def _card_subtitle(self) -> None:
        """Card: 'base · slot' under the name (the slot shown) with the price on the right;
        full view: the base, and the price under it."""
        self.subtitle.setVisible(bool(self.base) and not self.card)
        self.price_label.setVisible(bool(self.price) and not self.card)
        self.source_label.setVisible(self.source == "fallback" and not self.card)
        if not self.card:
            self.card_meta.hide()
            return
        slot = self._slot()
        parts = [self.base, slot_words(slot) if slot is not None else ""]
        self.card_slot.setText("  ·  ".join(p for p in parts if p))
        self.card_price.setVisible(bool(self.price))
        self.card_meta.setVisible(bool(self.card_slot.text() or self.price))

    def _slot(self):
        build = self.build
        if build.state == "result" and build.result is not None and build.result.slots:
            return build.result.slots[min(build.selected, len(build.result.slots) - 1)]
        return None

    def _card_numbers(self) -> None:
        """DPS, EHP, Life, ES of the slot shown (coloured like the full view's tiles), or
        the state in one line."""
        from ..pob.view import tiles
        row, t = self.card_row, self.window_theme
        while row.count():
            item = row.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        slot = self._slot()
        build = self.build
        if slot is None:
            text = {"running": "Calculating…", "hidden": "",
                    "question": "Path of Building asks which build to use: open the full "
                                "view"}.get(build.state, "")
            if build.state == "message":
                text = self._message_text()
            label = Label(text, objectName="cardState", wordWrap=True,
                          alignment=Qt.AlignmentFlag.AlignHCenter)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            ingame.role_font(label, "small", t)
            row.addWidget(label, 1)
            label.show()   # after addWidget (never a top-level window); measured at once
            return
        for tile in tiles(slot, build.result):
            box = QWidget()
            col = QVBoxLayout(box)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(0)
            caption = Label(tile.caption.upper(), objectName="cardCaption")
            ingame.role_font(caption, "heading", t)
            value = Label(tile.value, objectName="cardFigure")
            value.setTextFormat(Qt.TextFormat.PlainText)
            ingame.role_font(value, "figure", t)
            value.setStyleSheet(f"color: {t.accent_hi if tile.hint else tone_colour(tile.tone, t)};")
            if tile.tip:
                box.setToolTip(tile.tip)
            col.addWidget(caption)
            col.addWidget(value)
            row.addWidget(box, 1)
            box.show()   # after addWidget (never a top-level window); measured at once

    def _message_text(self) -> str:
        replay = self.build._replay
        if replay and replay[0] == self.build.show_message and replay[1]:
            return str(replay[1][0])
        if self.build.result is not None and self.build.result.message:
            return self.build.result.message
        return ""

    def screen_limit(self) -> int:
        """The widest content the screen allows (its width less SCREEN_SPARE and the
        margins): only what can't be shortened or wrapped goes past content_limit."""
        screen = self.screen() or QApplication.primaryScreen()
        width = screen.availableGeometry().width() - SCREEN_SPARE if screen else MAX_WIDTH
        return max(WIDTH, width) - MARGINS[0] - MARGINS[2]

    def content_limit(self) -> int:
        """The widest content the full view may have: MAX_WIDTH, and the screen's width less
        SCREEN_SPARE, less the window's margins."""
        width = MAX_WIDTH
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            width = min(width, screen.availableGeometry().width() - SCREEN_SPARE)
        return max(WIDTH, width) - MARGINS[0] - MARGINS[2]

    def _width(self) -> int:
        """The window's width without a scroll bar: the card's, or the full view's for the
        result shown (worked out once from its content by the panel), never less than WIDTH;
        while the same item is recalculated, the width it had."""
        if self.card:
            return CARD_WIDTH
        width = WIDTH
        if self.build.state == "result" and self.build.result is not None:
            width = max(WIDTH, self.build.content_width + MARGINS[0] + MARGINS[2])
        if self.build.state == "running":
            width = max(width, self._width_floor)
        return width

    def _needed(self, width: int | None = None) -> int:
        """The height the content wants at the window's width."""
        if self.card:
            self._card_numbers()
            self._card_subtitle()
        for child in self.panel_frame.findChildren(QWidget):
            if child.layout() is not None:
                child.layout().invalidate()
                child.updateGeometry()
        width = self._width() if width is None else width
        inner = width - MARGINS[0] - MARGINS[2]
        body = 0
        if not self.card:
            panel = self.build.layout()
            panel.invalidate()
            body = (panel.totalHeightForWidth(inner) if panel.hasHeightForWidth()
                    else panel.totalSizeHint().height())
        layout = self.panel_frame.layout()
        margins = ingame.frame_margins(self.window_theme, MARGINS)
        header = margins[1] + margins[3]
        for i in range(layout.count()):
            item = layout.itemAt(i)
            widget = item.widget()
            if widget is self.scroll or (widget is not None and widget.isHidden()):
                continue
            if widget is not None and item.layout() is None and widget.layout() is not None:
                lay = widget.layout()
                hint = (lay.totalHeightForWidth(inner) if lay.hasHeightForWidth()
                        else lay.totalSizeHint().height())
            else:
                hint = (item.heightForWidth(inner) if item.hasHeightForWidth()
                        else item.sizeHint().height())
            header += hint + layout.spacing()
        return header + body + (4 if not self.card else 0)   # the scroll area's frame

    def _fit(self) -> None:
        """As tall as the shown content; while this item is recalculated, never less than
        the height it had; never taller than the screen (then the content scrolls)."""
        width = self._width()
        height = self._needed(width)
        if self.build.state == "running" and not self.card:
            height = max(height, self._floor)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            most = screen.availableGeometry().height() - 40
            if height > most and not self.card:   # the content scrolls: room for the bar
                width += self.scroll.verticalScrollBar().sizeHint().width()
            height = min(height, most)
        if not self.card:
            self._floor = height
            self._width_floor = width
        self.setFixedWidth(width)
        self.setFixedHeight(height)
        if self.anchor_right is not None and not self.pinned:   # grows to the left
            self.move(self.anchor_right - width, self.y())
        # lay the content out now (nested wrapping rows too), not on a later event pass
        self.panel_frame.layout().activate()
        for child in self.build.findChildren(QWidget):
            if child.layout() is not None and child.isVisible():
                child.layout().activate()
        if self.pinned or self.isVisible():   # grown wider: still on the screen
            self.keep_on_screen()

    def keep_on_screen(self) -> None:
        """A pinned window stays on its screen (after opening its full view, say)."""
        screen = QGuiApplication.screenAt(self.geometry().center()) or self.screen() \
            or QApplication.primaryScreen()
        if screen is None:
            return
        pos = clamp(QRect(self.pos(), QSize(self.width(), self.height())),
                    screen.availableGeometry())
        if pos != self.pos():
            self.move(pos)

    def showEvent(self, event) -> None:   # noqa: N802
        super().showEvent(event)
        if self.window_theme.frame_art:   # Breach's opening (off with Reduce motion)
            from .breach import open_window
            open_window(self)

    def paintEvent(self, event) -> None:
        """The theme's frame, always solid (this window has no opacity setting)."""
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self.panel_frame.geometry()), self.window_theme)
        p.end()

    # ---- pinning and closing ----

    @property
    def pinned(self) -> bool:
        return self.pin.isChecked()

    def set_pinned(self, on: bool) -> None:
        """Pinned or not, without asking anyone (the manager's decision)."""
        self.pin.blockSignals(True)
        self.pin.setChecked(bool(on))
        self.pin.blockSignals(False)
        self.pin.set_full(self.pin.full)
        if not on:
            self.stale_box.hide()
            self.close_all.hide()
            self.arrow.hide()

    def _pin_clicked(self, checked: bool) -> None:
        if self.managed:   # the manager decides (and sets the pin)
            self.set_pinned(not checked)
            self.pin_requested.emit(self, bool(checked))
        else:
            self.pin_toggled.emit(bool(checked))

    def _outside_click(self) -> None:
        """A left press outside the window (and outside the cards and the price window):
        closes it unless pinned (or opened from the browser). The press itself went on to
        where it was aimed either way."""
        if not self.pinned and not self.from_browser:
            self.close_window()

    def watching(self) -> bool:
        """The click-outside watcher is registered to this window."""
        clicks = self.outside_clicks
        return clicks is not None and clicks.hwnd is not None and (
            not self.managed or clicks.hwnd == self.watch_hwnd)

    def close_window(self) -> None:
        if self.watching():
            self.outside_clicks.stop()
        if self.isVisible():
            self.hide()
            self.closed.emit()
            self.closed_window.emit(self)

    def nativeEvent(self, event_type, message):
        """Raw mouse input while open: a left press outside closes it (passed on unchanged)."""
        clicks = self.outside_clicks
        if (clicks is not None and clicks.active and bytes(event_type) == b"windows_generic_MSG"
                and clicks.is_outside_press(int(message))):
            QTimer.singleShot(0, self, self._outside_click)
        return False, 0

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Esc closes only the current (unpinned) window."""
        if event.key() == Qt.Key.Key_Escape:
            if not self.pinned:
                self.close_window()
        else:
            super().keyPressEvent(event)

    # ---- drag the window by its title (or its background) ----

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            self._drag_start = QPoint(self.pos())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            if self._drag_start is not None and self.pos() != self._drag_start:
                if self.pinned:
                    self.placed = True
                    if self.card:
                        self.card_pos = QPoint(self.pos())
                    else:   # the full view moved: the card returns to the same corner
                        self.card_pos = QPoint(self.pos())
                    self.dragged.emit(self)
                elif self.from_browser:   # it stays where it was put, not remembered
                    self.anchor_right = None
                else:
                    self.moved.emit(self.pos())
            self._drag_start = None


def clamp(rect: QRect, area: QRect) -> QPoint:
    """Where `rect` goes so it lies inside `area` (its top-left corner kept in view first)."""
    x = max(area.left(), min(rect.left(), area.right() + 1 - rect.width()))
    y = max(area.top(), min(rect.top(), area.bottom() + 1 - rect.height()))
    return QPoint(x, y)


def place_card(size: QSize, taken: list[QRect], area: QRect, near: QRect | None,
               gap: int = GAP) -> QPoint:
    """Where a newly pinned card goes: in columns beside `near` (the current window's
    place, reserved down to the screen's bottom), the nearest column first (left of it, then
    right), from the current window's top edge down, then above it; never over another card (`taken`, kept `gap` apart) or `near`;
    inside `area`. Without room: cascaded from the first column's top, on the screen (cards
    may overlap then, but nothing is moved or closed)."""
    w, h = size.width(), size.height()
    columns: list[int] = []
    if near is not None:
        x = near.left() - gap - w
        while x >= area.left():
            columns.append(x)
            x -= w + gap
        x = near.right() + 1 + gap
        while x + w <= area.right() + 1:
            columns.append(x)
            x += w + gap
    else:
        x = area.right() + 1 - w
        while x >= area.left():
            columns.append(x)
            x -= w + gap
    blocked = [r.adjusted(-gap, -gap, gap, gap) for r in taken]
    if near is not None:
        blocked.append(near)
    # from the current window's top edge downwards first (the column lines up with it), then
    # the room above it
    first = near.top() if near is not None else area.top()
    tops = sorted({area.top(), first} | {r.bottom() + 1 + gap for r in taken},
                  key=lambda y: (y < first, y))
    for x in columns:
        for y in tops:
            if y < area.top() or y + h > area.bottom() + 1:
                continue
            rect = QRect(x, y, w, h)
            if not any(rect.intersects(b) for b in blocked):
                return QPoint(x, y)
    start = columns[0] if columns else area.left()
    step = 28 * (len(taken) % 8)
    return clamp(QRect(start - step, area.top() + step, w, h), area)


BROWSER_CLASSES = ("Chrome_WidgetWin_1",)
"""The window class of Chrome's, Edge's and Brave's browser windows."""
BROWSER_GAP = 16
"""Pixels between the browser's right edge and a window opened from a Compare click."""
BROWSER_TOP = 110
"""Pixels below the browser window's top (under its tabs and address bar)."""


def logical_rect(native: tuple[int, int, int, int]) -> QRect:
    """A window's rectangle in screen pixels (GetWindowRect) in Qt's coordinates: on each
    screen Qt keeps the top-left corner and divides the rest by the screen's scale."""
    left, top, right, bottom = native
    cx, cy = (left + right) // 2, (top + bottom) // 2
    screens = QGuiApplication.screens()
    chosen = screens[0] if screens else None
    for screen in screens:
        g, dpr = screen.geometry(), screen.devicePixelRatio() or 1.0
        if (g.x() <= cx < g.x() + round(g.width() * dpr)
                and g.y() <= cy < g.y() + round(g.height() * dpr)):
            chosen = screen
            break
    if chosen is None:
        return QRect(left, top, right - left, bottom - top)
    g, dpr = chosen.geometry(), chosen.devicePixelRatio() or 1.0
    x = g.x() + round((left - g.x()) / dpr)
    y = g.y() + round((top - g.y()) / dpr)
    return QRect(x, y, round((right - left) / dpr), round((bottom - top) / dpr))


def default_position(width: int = WIDTH) -> QPoint:
    """Left of where the price window opens, so both fit side by side."""
    screen = QApplication.primaryScreen()
    if screen is None:
        return QPoint(100, 120)
    area = screen.availableGeometry()
    return QPoint(max(area.left(), area.right() - 2 * width - 80), area.top() + 120)


class CompareWindows(QObject):
    """The current window and the pinned ones (see the module text). The app asks it for the
    current window and is told about pins, closes, Recalculate and drags."""

    recalc_requested = Signal(object)
    """A pinned window's Recalculate (or its Try again): the app compares its item again."""
    current_moved = Signal(QPoint)
    """The current window was dragged: the app remembers the place."""
    window_built = Signal(object)
    """A new window: the app connects its build panel's buttons."""
    open_listing_requested = Signal(object)
    """A window's "↗": the app opens its listing on the trade site (v0.46.0)."""

    def __init__(self, theme_key: str | None = None, position=None, avoid=None):
        super().__init__()
        self.theme_key = theme_key
        self.position = position or (lambda: default_position())
        """() -> QPoint: where the current window opens (the remembered place)."""
        self.avoid = avoid or (lambda: [])
        """() -> [QRect]: other windows cards keep clear of (the open price window)."""
        self.current: CompareWindow | None = None
        self.pinned: list[CompareWindow] = []
        self.clicks = OutsideClicks(group="item windows")   # the one watcher for all of them
        self.clicks.on_outside = self.clicks.on_press = self._peer_outside
        self.clicks.extra = self.card_rects
        self.rect_of = self._rect_of
        """(window) -> (left, top, right, bottom) in screen pixels (tests replace it)."""
        self.watch_always = False
        """Tests: the watcher is started off Windows too (with a fake watcher)."""

    def set_watcher(self, clicks: OutsideClicks) -> None:
        """Tests: another (fake) watcher, before any window is built."""
        clicks.on_outside = self._peer_outside
        clicks.extra = self.card_rects
        self.clicks = clicks
        for window in self.windows():
            window.outside_clicks = clicks

    # ---- the current window ----

    def current_window(self) -> CompareWindow:
        """The current window, built when there is none (hidden until its item is shown)."""
        if self.current is None:
            window = CompareWindow(self.theme_key, clicks=self.clicks)
            window.move(self.position())
            window.pin.set_full(len(self.pinned) >= MAX_PINNED)
            self._wire(window)
            self.current = window
            self.window_built.emit(window)
        return self.current

    def _wire(self, window: CompareWindow) -> None:
        window.managed = True
        window.watch_always = self.watch_always
        window.pin_requested.connect(self._pin_requested)
        window.closed_window.connect(self._closed)
        window.close_all_clicked.connect(self.close_all)
        window.recalc_clicked.connect(self.recalc_requested)
        window.moved.connect(self._moved)
        window.dragged.connect(self._dragged)
        window.open_listing_clicked.connect(self.open_listing_requested)

    def _moved(self, pos: QPoint) -> None:
        self.current_moved.emit(pos)

    def _dragged(self, window) -> None:
        pass   # its own `placed` flag keeps it where the user put it

    def windows(self) -> list[CompareWindow]:
        return ([self.current] if self.current is not None else []) + list(self.pinned)

    def open_windows(self) -> list[CompareWindow]:
        return [w for w in self.windows() if w.isVisible()]

    # ---- pinning ----

    def _pin_requested(self, window: CompareWindow, on: bool) -> None:
        if on:
            self.pin(window)
        else:
            self.unpin(window)

    def pin(self, window: CompareWindow) -> bool:
        """The current window becomes a pinned card (False when five are pinned already:
        nothing changes, nothing is closed)."""
        if window is not self.current or len(self.pinned) >= MAX_PINNED:
            window.pin.set_full(len(self.pinned) >= MAX_PINNED)
            return False
        if self.clicks.hwnd is not None:
            self.clicks.stop()   # no current window open now: no raw mouse input at all
        self.current = None
        self.pinned.append(window)
        window.from_browser, window.anchor_right = False, None   # a card: placed as cards are
        window.set_pinned(True)
        # v0.46.1: the user's own item (Ctrl+Alt+B, the paste field) keeps Equip
        # in the pinned window's full view; a trade listing never has it
        window.build.set_equip_allowed(window.source != "listing")
        window.set_card(True)
        window.set_stale(window.stale, window.not_calculated)
        window.move(self._card_place(window))
        window.card_pos = QPoint(window.pos())
        window.raise_()
        self._refresh()
        return True

    def unpin(self, window: CompareWindow) -> None:
        """A pinned window becomes the current one; the current one, if any, closes."""
        if window not in self.pinned:
            return
        old = self.current
        self.pinned.remove(window)
        if old is not None:
            self.current = None
            old.close_window()
            self._free(old)
        self.current = window
        window.set_pinned(False)
        window.placed = False
        window.set_card(False)
        window.set_stale(False)
        window.build.set_equip_allowed(window.source != "listing")
        window.keep_on_screen()
        if window.isVisible():
            window.start_watching()
        self._refresh()

    def _card_place(self, window: CompareWindow) -> QPoint:
        size = QSize(CARD_WIDTH, window.height())
        here = self.position()
        screen = QGuiApplication.screenAt(here) or QApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        wide = self.current.width() if self.current is not None else WIDTH
        near = QRect(here, QSize(max(WIDTH, wide), max(1, area.bottom() + 1 - here.y())))
        taken = [w.geometry() for w in self.pinned if w is not window and w.isVisible()]
        taken += [r for r in self.avoid() if r is not None]
        return place_card(size, taken, area, near)

    # ---- closing ----

    def _closed(self, window: CompareWindow) -> None:
        if window is self.current:
            return   # kept, hidden, for the next item (one current window at most)
        if window in self.pinned:
            self.pinned.remove(window)
            self._free(window)
            self._refresh()

    def _free(self, window: CompareWindow) -> None:
        window.gone = True
        window.listing = None
        window.listing_ticked = ()
        window.fill = None
        window.item_text = ""
        for signal in (window.pin_requested, window.closed_window, window.close_all_clicked,
                       window.recalc_clicked, window.moved, window.dragged,
                       window.open_listing_clicked):
            try:
                signal.disconnect()
            except (RuntimeError, TypeError):
                pass
        window.deleteLater()

    def close_all(self) -> None:
        """'Close all': every comparison window, pinned or not."""
        for window in list(self.pinned):
            window.close_window()
        if self.current is not None:
            self.current.close_window()

    def close_current(self) -> None:
        if self.current is not None:
            self.current.close_window()

    def _peer_outside(self) -> None:
        """The price window got a press outside it, the current window and the cards: the
        current window closes (cards stay), unless it was opened from the browser."""
        if self.current is not None and self.current.from_browser:
            return
        QTimer.singleShot(0, self, self.close_current)

    def quit(self) -> None:
        """The app quits: every window goes."""
        self.clicks.stop()
        for window in self.windows():
            window.hide()
            self._free(window)
        self.current, self.pinned = None, []

    # ---- the build changed ----

    def mark_stale(self, keep=None) -> None:
        """Another build, set, DPS skill, Equip, Undo or Recalculate: pinned windows with an
        item say 'Older build' (never calculated again by themselves). `keep`: the pinned
        window whose Equip changed the build (it says where its item went instead)."""
        for window in self.pinned:
            if window.item_text and window is not keep:
                window.set_stale(True)

    def set_theme(self, key: str) -> None:
        self.theme_key = key
        for window in self.windows():
            window.set_theme(key)

    def rerank(self, mode: str) -> None:
        for window in self.windows():
            if window.isVisible():
                window.build.rerank(mode)
                if window.card:
                    window._fit()

    # ---- the shared watcher ----

    def card_rects(self) -> list[tuple[int, int, int, int]]:
        """The open pinned windows' rectangles: a press on one is inside (no window closes)."""
        return [self.rect_of(w) for w in self.pinned if w.isVisible()]

    @staticmethod
    def _rect_of(window: CompareWindow) -> tuple[int, int, int, int]:
        if game_windows.on_a_real_screen():
            rect = system.mouse.rect_of(int(window.winId()))
            if rect is not None:
                return rect
        g = window.frameGeometry()
        return g.left(), g.top(), g.right() + 1, g.bottom() + 1

    def _refresh(self) -> None:
        """The pins (greyed out at five) and 'Close all' (from two pinned on)."""
        full = len(self.pinned) >= MAX_PINNED
        head = self.pinned[0] if len(self.pinned) >= 2 else None
        for window in self.windows():
            window.pin.set_full(full)
            show = window is head   # once, on the first pinned card (not on every one)
            if show != window.close_all.isVisible():
                window.close_all.setVisible(show)
                if window.isVisible():
                    window._fit()
