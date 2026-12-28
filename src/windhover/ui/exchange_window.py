"""The Currency Exchange window (Ctrl+Alt+E; planned by the user, built v0.17.0, CLAUDE.md
section 4f).

The hotkey sends nothing to the game: the app opens this window (or closes it on a second
press). Two fields, "I have" and "I want", with suggestions over every exchange item with a
name and a price in the last 24 h; the rate between them from GGG's hourly Currency
Exchange data (pricing/exchange_rates.py): typical rate, the hour's traded range of
COMPLETED trades (never live offers), volume and the data's age, from a direct market or
clearly labelled as implied. Below, the items most traded by value (v0.38.2), each with its value in the
display currency (pricing/money.py, like the price window).

Favourites (v0.20.0) are PAIRS, "I have" + "I want" (the star next to the rate, or on a row
of the list, which pairs that item with the current "I have"). The Favourites tab lists all
pairs at a glance with their current rate, volume and the data's age, taken from the hours
already loaded (no download); a click on a pair opens it in the Exchange tab, where it can
be swapped and read in full.

Look (v0.35.4, layout 2 of the new look, docs/ui.md "In-game windows"): in the in-game theme
(Settings > Appearance; `set_theme` applies it at once, also while open). The rate sits in a
card: the rate as a big figure, the inverse, the hour's traded range as a bar with the typical
rate marked and both ends named, then where the rate comes from, the volume and the age.
Always solid (this window has no opacity setting).

Focus, like the price window: it opens WITHOUT focus (the game keeps its keys); a click
into a field lets it take the keyboard (the click is our own input), and choosing an item
(Enter or a click on a suggestion) gives the focus up again by hiding and re-showing the
window, so Windows hands it back to the window below; the tool never focuses the game
itself. A left click outside closes it (raw mouse input while open, ui/outside_click.py);
Esc closes it while it has focus; ✕ always. No timer, no network: the app hands it the
hours it loaded on the key press.
"""
from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFontMetricsF, QGuiApplication, QKeyEvent, QMouseEvent,
                           QPainter, QPen)
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..pricing.exchange_rates import ExchangeBook, ExchangeItem, Rate, amount, describe
from . import ingame, kit, styles, theme, themes
from .fresh_show import show_fresh
from ..system import game_windows
from .outside_click import OutsideClicks
from .widgets import Label, plain_tip

WIDTH = 460
MARGINS = (16, 6, 12, 12)
LIST_HEIGHT = 290
"""The most traded list scrolls past this height (about ten rows)."""
SUGGESTIONS = 8
FAV_HEIGHT = 440
"""The favourites list scrolls past this height."""
STAR_WIDTH = 20
"""A row's star button (the column heads leave its room)."""
TITLE = "Currency exchange"
"""Capitals come from the heading font (Gold, Violet)."""
SECTION = "Most traded by value"
SECTION_TIP = ("The last full hour on GGG's Currency Exchange, sorted by the value that "
               "changed hands, not by the number of items: a few costly items come before "
               "many cheap ones.")
"""The heading was "Most traded · last full hour" until v0.38.1; with "by value" (the
user's wish) both parts no longer fit the 460 px window in every theme, so the hour went
into the tool tip (the rate card names the hour too)."""
HINT = "☆ pairs an item with “I have” · click a row: “I want”"
FOOTER = ("GGG's hourly Currency Exchange data: completed trades only, never live offers. "
          "Estimates, not quotes.")


def style(t: themes.Theme) -> str:
    """The window's style sheet: the in-game windows' shared one, kit.Tabs' look and the
    window's own rules, all from the theme's tokens. Fonts come from font roles."""
    hover = theme.solid_over(t.accent, 0.08, t.panel_fill)
    hover_well = theme.solid_over(t.accent, 0.10, t.well)
    return ingame.window_style(t) + styles.tabs_qss(t) + f"""
#fieldLabel, #lead, #inverse, #colHead, #message, #favAge, #chevron, #pinCaption,
#rangeWords {{ color: {t.muted}; }}
#hint, #faint, #volume, #age, #noRange {{ color: {t.help}; }}
#bigRate {{ color: {t.accent_hi}; }}
#bigUnit, #rangeTitle, #rangeEnd, #favPair, #rowName, #rowValue {{ color: {t.text}; }}
#direct {{ color: {t.muted}; }}
#implied, #volume[thin="true"], #rowTraded[thin="true"] {{ color: {t.warn}; }}
#rowTraded {{ color: {t.muted}; }}
#favRate {{ color: {t.accent_hi}; }}
#favRate[none="true"] {{ color: {t.muted}; }}
#rateCard {{ background: {t.well}; border: 1px solid {t.line}; border-radius: {t.radius}px; }}
#rateCard QLabel {{ background: transparent; }}
#cardLine {{ background: {t.line}; border: none; }}
QLineEdit#itemField {{ background: {t.well}; border: 1px solid {t.edge};
    border-radius: {t.radius_control}px; padding: 4px 8px; }}
QLineEdit#itemField:focus {{ border-color: {t.ring}; }}
QPushButton#swap {{ color: {t.text}; background: {t.raised}; border: 1px solid {t.edge};
    border-radius: {t.radius_control}px; padding: 0px; }}
QPushButton#swap:hover {{ border-color: {t.ring}; }}
QPushButton#pin, QPushButton#pinBig {{ color: {t.help}; background: transparent; border: none;
    padding: 0px; }}
QPushButton#pin {{ font-size: 15px; }}
QPushButton#pinBig {{ font-size: 21px; }}
QPushButton#pin[on="true"], QPushButton#pinBig[on="true"] {{ color: {t.accent}; }}
QPushButton#pin:hover, QPushButton#pinBig:hover {{ color: {t.accent_hi}; }}
#itemRow {{ border-radius: {t.radius_control}px; }}
#itemRow:hover {{ background: {hover}; }}
#suggestions {{ border: 1px solid {t.edge}; border-radius: {t.radius_control}px;
    background: {t.well}; }}
#suggestions #itemRow:hover, #suggestions #itemRow[current="true"] {{ background: {hover_well}; }}
#favRow {{ background: {t.well}; border: 1px solid {t.line};
    border-radius: {t.radius_control + 2}px; }}
#favRow:hover {{ border-color: {t.ring_dim}; }}
#favRow[current="true"] {{ border-color: {t.ring}; }}
#favRow QLabel {{ background: transparent; }}
"""


def _label(text: str, name: str, role: str, t: themes.Theme, wrap: bool = False) -> QLabel:
    label = Label(text, objectName=name, wordWrap=wrap)
    label.setTextFormat(Qt.TextFormat.PlainText)
    ingame.role_font(label, role, t)
    return label


def _new_body(spacing: int) -> tuple[QWidget, QVBoxLayout]:
    """A list's content, filled before it is put into its scroll area (_swap_body): its rows
    are then shown together with it instead of one by one (opening got 3 ms faster)."""
    body = QWidget(objectName="body")
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 8, 0)
    layout.setSpacing(spacing)
    return body, layout


def _swap_body(scroll: QScrollArea, body: QWidget) -> None:
    """The new content in, the old one hidden first (taken out of the scroll area it would
    otherwise become a window of its own) and deleted."""
    old = scroll.takeWidget()
    if old is not None:
        old.hide()
        old.deleteLater()
    scroll.setWidget(body)


def _content_height(layout) -> int:
    """A scrolled list's height at the window's width (its layout may not wrap)."""
    inner = WIDTH - MARGINS[0] - MARGINS[2]
    if layout.hasHeightForWidth():
        return layout.totalHeightForWidth(inner)
    return layout.totalSizeHint().height()


def shown_range(rate: Rate) -> tuple[float, float, float] | None:
    """(low end, typical, high end) in the headline's direction (pricing/exchange_rates.py
    `describe`): units of "want" per "have" when that is 1 or more, else "have" per "want";
    None when the data has no traded range."""
    if rate.low is None or rate.high is None or rate.low <= 0 or rate.high <= 0:
        return None
    if rate.typical >= 1:
        return rate.low, rate.typical, rate.high
    return 1 / rate.high, 1 / rate.typical, 1 / rate.low


def headline_parts(rate: Rate, book: ExchangeBook) -> tuple[str, str, str]:
    """The headline split for the rate card: ("1 Divine Orb =", "236", "Exalted Orb"); the
    figure is always the one of 1 or more (the same statement as describe's headline)."""
    names = book.names
    have, want = names.get(rate.have, rate.have), names.get(rate.want, rate.want)
    if rate.typical >= 1:
        return f"1 {have} =", amount(rate.typical), want
    return f"1 {want} =", amount(1 / rate.typical), have


def source_word(rate: Rate, book: ExchangeBook) -> str:
    """Short: "Direct", "Implied via Chaos Orb" or "Implied from values"."""
    if rate.kind == "direct":
        return "Direct"
    if rate.kind == "implied":
        return f"Implied via {book.names.get(rate.via, rate.via)}"
    return f"Implied from {book.anchor_name} values"


def range_text(rate: Rate) -> str:
    found = shown_range(rate)
    if found is None:
        return ""
    low, _typical, high = found
    if amount(low) == amount(high):
        return f"all at {amount(low)}"
    return f"range {amount(low)}–{amount(high)}"


def traded_text(rate: Rate, book: ExchangeBook) -> str:
    """Short, for a favourite's card: "1,840 Divine Orb traded" (the "I have" side of the
    first market used; each item's own volume for a rate from values), "· thin" when thin."""
    if rate.legs:
        units = rate.legs[0].have_units
    else:
        units = book.items[rate.have].price.volume_units or 0
    text = f"{amount(units)} {book.names.get(rate.have, rate.have)} traded"
    return text + " · thin market" if rate.thin else text


class ItemField(QLineEdit):
    """'I have' / 'I want': a click lets the window take the keyboard (take_keyboard);
    typing shows suggestions; Up/Down move through them, Enter picks."""

    def __init__(self, window: "ExchangeWindow", side: str):
        super().__init__(objectName="itemField")
        self.window_ = window
        self.side = side
        self.setPlaceholderText("type to search…")
        self.textEdited.connect(lambda text: window.suggest(self, text))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.window_.take_keyboard(self)
            self.selectAll()
            self.window_.suggest(self, "")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.window_.pick_current(self)
        elif key == Qt.Key.Key_Down:
            self.window_.move_suggestion(1)
        elif key == Qt.Key.Key_Up:
            self.window_.move_suggestion(-1)
        elif key == Qt.Key.Key_Escape:
            self.window_.close_window()
        else:
            super().keyPressEvent(event)


class ItemRow(QFrame):
    """One item in the list or the suggestions: pin star, name, how much traded, value.
    A click picks it. `widths`: the Traded and Value columns' widths (the list's rows line up
    under its heads); a suggestion has neither star nor fixed columns."""

    def __init__(self, item: ExchangeItem, value: str, detail: str, pinned: bool | None,
                 on_pick: Callable[[ExchangeItem], None],
                 on_pin: Callable[[ExchangeItem], None] | None = None, *,
                 t: themes.Theme, widths: tuple[int, int] | None = None, thin: bool = False):
        super().__init__(objectName="itemRow")
        self.item = item
        self.on_pick = on_pick
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 4, 2)
        row.setSpacing(8)
        self.pin = None
        if pinned is not None and on_pin is not None:
            self.pin = QPushButton("★" if pinned else "☆", objectName="pin")
            self.pin.setProperty("on", pinned)
            self.pin.setFixedWidth(STAR_WIDTH)
            self.pin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.pin.setCursor(Qt.CursorShape.PointingHandCursor)
            self.pin.setToolTip("Unpin" if pinned else "Pin to the top of this list")
            self.pin.clicked.connect(lambda: on_pin(item))
            row.addWidget(self.pin)
        name = kit.Elided(item.name, font="")   # a long name is cut with "…"
        name.setObjectName("rowName")
        ingame.role_font(name, "body", t)
        row.addWidget(name, 1)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if detail or widths:
            traded = _label(detail, "rowTraded", "figureSmall", t)
            traded.setProperty("thin", thin)
            traded.setAlignment(right)
            if widths:
                traded.setFixedWidth(widths[0])
            row.addWidget(traded)
        value_label = _label(value, "rowValue", "figure", t)
        value_label.setAlignment(right)
        if widths:
            value_label.setFixedWidth(widths[1])
        row.addWidget(value_label)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_pick(self.item)
        event.accept()


class FavouriteRow(QFrame):
    """One favourite pair as a card: star (click removes it), "have → want" with the data's
    age, the current rate from the loaded hours, where it comes from, its range and volume.
    A click on the card opens the pair; the pair shown in the Exchange tab is outlined."""

    def __init__(self, have: str, want: str, book: ExchangeBook, now: float,
                 on_open: Callable[[str, str], None],
                 on_toggle: Callable[[str, str], None], *,
                 t: themes.Theme, current: bool = False):
        super().__init__(objectName="favRow")
        self.pair = (have, want)
        self.on_open = on_open
        self.setProperty("current", current)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 7)
        row.setSpacing(8)
        star = QPushButton("★", objectName="pin")
        star.setProperty("on", True)
        star.setFixedWidth(STAR_WIDTH)
        star.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        star.setCursor(Qt.CursorShape.PointingHandCursor)
        star.setToolTip("Remove this pair from your favourites")
        star.clicked.connect(lambda: on_toggle(have, want))
        row.addWidget(star, 0, Qt.AlignmentFlag.AlignTop)
        self.star = star
        col = QVBoxLayout()
        col.setSpacing(1)
        names = book.names
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = _label(f"{names.get(have, have)}  →  {names.get(want, want)}", "favPair",
                            "strong", t, wrap=True)
        self.age_label = _label("", "favAge", "small", t)
        top.addWidget(self.title, 1)
        top.addWidget(self.age_label, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(top)
        rate = book.rate(have, want)
        self.rate_label = _label("", "favRate", "strong", t, wrap=True)
        self.detail = _label("", "faint", "small", t, wrap=True)
        if rate is None:
            self.rate_label.setText("No price in the last 24 h")
            self.rate_label.setProperty("none", True)
            ingame.role_font(self.rate_label, "body", t)
            self.detail.setText("Not enough exchange data for this pair right now; it stays "
                                "saved.")
            self.age_label.hide()
        else:
            text = describe(rate, book, now)
            self.rate_label.setText(text.headline)
            parts = [source_word(rate, book), range_text(rate), traded_text(rate, book)]
            self.detail.setText(" · ".join(p for p in parts if p))
            self.age_label.setText(text.age.rsplit(", ", 1)[-1])
            self.age_label.setToolTip(text.age)
        col.addWidget(self.rate_label)
        col.addWidget(self.detail)
        row.addLayout(col, 1)
        chevron = _label("›", "chevron", "strong", t)
        row.addWidget(chevron, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setToolTip("Click to open this pair in the Exchange tab")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_open(*self.pair)
        event.accept()


class RangeBar(QWidget):
    """The hour's traded range as a bar from its low end to its high end, the typical rate
    marked on it (linear: the ends are close)."""
    HEIGHT = 14

    def __init__(self):
        super().__init__()
        self.low = self.mark = self.high = 0.0
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_range(self, low: float, mark: float, high: float) -> None:
        self.low, self.mark, self.high = low, mark, high
        self.update()

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(200, self.HEIGHT)

    def mark_x(self) -> float:
        pad = 6.0
        span = self.high - self.low
        f = 0.5 if span <= 0 else max(0.0, min(1.0, (self.mark - self.low) / span))
        return pad + f * (self.width() - 2 * pad)

    def paintEvent(self, event) -> None:   # noqa: N802
        t = themes.theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        p.setPen(QPen(QColor(t.accent_dim), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(6, y), QPointF(self.width() - 6, y))
        p.setPen(QPen(QColor(t.well), 2))
        p.setBrush(QColor(t.accent_hi))
        p.drawEllipse(QPointF(self.mark_x(), y), 5.5, 5.5)
        p.end()


def _one_fit(method):
    """The window is measured once when `method` is done, not by every step of it (each
    measurement lays out the whole window: opening measured it ten times)."""
    def wrapper(self, *args, **kwargs):
        self._quiet += 1
        try:
            return method(self, *args, **kwargs)
        finally:
            self._quiet -= 1
            self._fit()
    wrapper.__name__, wrapper.__doc__ = method.__name__, method.__doc__
    return wrapper


class ExchangeWindow(QWidget):
    closed = Signal()
    moved = Signal(QPoint)
    focus_changed = Signal(bool)
    """True while it has keyboard focus (the tracker doesn't count it as away)."""
    pair_changed = Signal(str, str)
    """(have id, want id) after the user picked an item."""
    favourites_changed = Signal(list)
    """The favourite pairs, [[have id, want id], ...] in the order they were added, after a
    change."""

    def __init__(self, theme_key: str | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        theme.apply_app(QApplication.instance())
        self.setWindowTitle("Currency exchange")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        self.window_theme = t = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.setStyleSheet(style(t))
        self.setFixedWidth(WIDTH)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.typing = False
        self.outside_clicks = OutsideClicks()
        self.outside_clicks.on_press = lambda: QTimer.singleShot(0, self, self.close_window)
        self.book: ExchangeBook | None = None
        self.value_text: Callable[[float], str] = lambda v: f"{amount(v)} div"
        self.now = 0.0
        self.have: ExchangeItem | None = None
        self.want: ExchangeItem | None = None
        self.favourites: list[tuple[str, str]] = []
        self.tab = "exchange"
        self.suggestion_rows: list[ItemRow] = []
        self.suggestion_index = 0
        self.suggest_for: ItemField | None = None
        self._drag_offset: QPoint | None = None
        self._quiet = 0
        self._favourites_stale = False
        """The favourite cards are made again when their tab is next shown."""
        """Above 0 while a method measures the window once at its end (_one_fit)."""

        panel = self.panel = QFrame(objectName="panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(*ingame.frame_margins(t, MARGINS))
        layout.setSpacing(6)

        bar = QHBoxLayout()
        self.window_title = Label(TITLE, objectName="windowTitle")
        ingame.role_font(self.window_title, "heading", t)
        bar.addWidget(self.window_title, 1)
        close = QPushButton("✕", objectName="closeButton")
        close.setProperty("role", "quiet")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip("Close (Esc, or click outside the window)")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(self.close_window)
        bar.addWidget(close)
        layout.addLayout(bar)

        tabs_row = QHBoxLayout()
        self.tabs = kit.Tabs(["Exchange", "Favourites"])
        self.tab_buttons = {}
        for key, button in zip(("exchange", "favourites"), self.tabs.buttons()):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _checked=False, k=key: self.show_tab(k))
            self.tab_buttons[key] = button
        tabs_row.addWidget(self.tabs)
        tabs_row.addStretch(1)
        layout.addLayout(tabs_row)

        self.main_page = QWidget()
        main = QVBoxLayout(self.main_page)
        main.setContentsMargins(0, 2, 0, 0)
        main.setSpacing(6)

        fields = QGridLayout()   # the labels over the fields; ↔ as tall as the fields
        fields.setHorizontalSpacing(8)
        fields.setVerticalSpacing(3)
        self.have_field = ItemField(self, "have")
        self.want_field = ItemField(self, "want")
        for field in (self.have_field, self.want_field):
            ingame.role_font(field, "body", t)
        self.swap_button = QPushButton("↔", objectName="swap")
        self.swap_button.setToolTip("Swap “I have” and “I want”")
        self.swap_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.swap_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swap_button.setFixedWidth(38)
        self.swap_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        self.swap_button.clicked.connect(self.swap)
        self.field_labels = []
        for column, label, field in ((0, "I have", self.have_field),
                                     (2, "I want", self.want_field)):
            head = Label(label, objectName="fieldLabel")
            ingame.role_font(head, "label", t)
            self.field_labels.append(head)
            fields.addWidget(head, 0, column)
            fields.addWidget(field, 1, column)
            fields.setColumnStretch(column, 1)
        fields.addWidget(self.swap_button, 1, 1)
        main.addLayout(fields)

        self.suggestions = QFrame(objectName="suggestions")
        self.suggestions_layout = QVBoxLayout(self.suggestions)
        self.suggestions_layout.setContentsMargins(3, 3, 3, 3)
        self.suggestions_layout.setSpacing(0)
        self.suggestions.hide()
        main.addWidget(self.suggestions)

        self._build_rate_card(t)
        main.addWidget(self.rate_box)
        self.message = Label(objectName="message", wordWrap=True)
        ingame.role_font(self.message, "small", t)
        main.addWidget(self.message)

        self.list_head = kit.Heading(SECTION)
        self.list_head.setToolTip(SECTION_TIP)
        main.addWidget(self.list_head)
        self.list_scroll = QScrollArea(widgetResizable=True)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list_body, self.list_layout = _new_body(0)
        self.list_scroll.setWidget(self.list_body)
        self.list_scroll.setFixedHeight(LIST_HEIGHT)
        main.addWidget(self.list_scroll)
        self.hint = Label(HINT, objectName="hint", wordWrap=True)
        ingame.role_font(self.hint, "small", t)
        main.addWidget(self.hint)
        for widget in (self.list_head, self.list_scroll, self.hint):
            widget.hide()   # until there is a list
        layout.addWidget(self.main_page)

        self.fav_page = QWidget()
        fav = QVBoxLayout(self.fav_page)
        fav.setContentsMargins(0, 2, 0, 0)
        fav.setSpacing(8)
        self.fav_note = Label(objectName="message", wordWrap=True)
        ingame.role_font(self.fav_note, "small", t)
        fav.addWidget(self.fav_note)
        self.fav_scroll = QScrollArea(widgetResizable=True)
        self.fav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.fav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.fav_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fav_body, self.fav_layout = _new_body(8)
        self.fav_scroll.setWidget(self.fav_body)
        fav.addWidget(self.fav_scroll)
        self.fav_page.hide()
        layout.addWidget(self.fav_page)
        self.footer = Label(FOOTER, objectName="faint", wordWrap=True)
        ingame.role_font(self.footer, "small", t)
        layout.addWidget(self.footer)
        layout.addStretch(1)   # never used when the height fits; keeps rows from spreading
        self.rate_box.hide()

    def _build_rate_card(self, t: themes.Theme) -> None:
        """The rate card: "1 A =", the rate as a big figure with B's name, the star (save the
        pair), the inverse; the traded range as a bar with its ends; source, volume, age."""
        self.rate_box = QFrame(objectName="rateCard")
        card = QVBoxLayout(self.rate_box)
        card.setContentsMargins(14, 10, 14, 10)
        card.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.lead = _label("", "lead", "body", t, wrap=True)
        figure_row = QHBoxLayout()
        figure_row.setSpacing(8)
        self.big = _label("", "bigRate", "estimate", t)
        self.unit = _label("", "bigUnit", "strong", t, wrap=True)
        figure_row.addWidget(self.big, 0, Qt.AlignmentFlag.AlignBottom)
        figure_row.addWidget(self.unit, 1, Qt.AlignmentFlag.AlignBottom)
        self.inverse = _label("", "inverse", "body", t, wrap=True)
        left.addWidget(self.lead)
        left.addLayout(figure_row)
        left.addWidget(self.inverse)
        top.addLayout(left, 1)
        star_col = QVBoxLayout()
        star_col.setSpacing(0)
        self.pin_want = QPushButton("☆", objectName="pinBig")
        self.pin_want.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pin_want.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_want.clicked.connect(self.toggle_current_favourite)
        self.pin_caption = _label("Save", "pinCaption", "small", t)
        star_col.addWidget(self.pin_want, 0, Qt.AlignmentFlag.AlignHCenter)
        star_col.addWidget(self.pin_caption, 0, Qt.AlignmentFlag.AlignHCenter)
        star_col.addStretch(1)
        top.addLayout(star_col)
        card.addLayout(top)
        card.addSpacing(6)
        self.range_title = _label("", "rangeTitle", "strong", t, wrap=True)
        card.addWidget(self.range_title)
        card.addSpacing(2)
        self.range_bar = RangeBar()
        card.addWidget(self.range_bar)
        self.ends = QWidget()
        ends = QHBoxLayout(self.ends)
        ends.setContentsMargins(0, 2, 0, 0)
        ends.setSpacing(12)
        right = Qt.AlignmentFlag.AlignRight
        self.low_end = _label("", "rangeEnd", "figure", t)
        self.low_words = _label("", "rangeWords", "small", t, wrap=True)
        self.high_end = _label("", "rangeEnd", "figure", t)
        self.high_words = _label("", "rangeWords", "small", t, wrap=True)
        for end, words, align in ((self.low_end, self.low_words, Qt.AlignmentFlag.AlignLeft),
                                  (self.high_end, self.high_words, right)):
            col = QVBoxLayout()
            col.setSpacing(0)
            end.setAlignment(align)
            words.setAlignment(align)
            col.addWidget(end)
            col.addWidget(words)
            col.addStretch(1)
            ends.addLayout(col, 1)
        card.addWidget(self.ends)
        self.no_range = _label("No traded range in the data.", "noRange", "small", t)
        card.addWidget(self.no_range)
        card.addSpacing(6)
        line = QFrame(objectName="cardLine")
        line.setFixedHeight(1)
        card.addWidget(line)
        card.addSpacing(4)
        self.source = _label("", "direct", "small", t, wrap=True)
        self.volume = _label("", "volume", "small", t, wrap=True)
        self.age = _label("", "age", "small", t, wrap=True)
        for label in (self.source, self.volume, self.age):
            card.addWidget(label)

    def showEvent(self, event) -> None:   # noqa: N802
        super().showEvent(event)
        if self.window_theme.frame_art:   # Breach's opening (off with Reduce motion)
            from .breach import open_window
            open_window(self)

    def paintEvent(self, event) -> None:
        """The theme's frame, always solid (this window has no opacity setting)."""
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self.panel.geometry()), self.window_theme)
        p.end()

    @_one_fit
    def set_theme(self, key: str) -> None:
        """The in-game theme (Settings > Appearance): applied at once, also while open; the
        pair, the tab, the list, the favourites and what is being typed stay as they are."""
        t = themes.get(key, themes.DEFAULT_INGAME)
        if t is self.window_theme:
            return
        self.window_theme = t
        self.panel.layout().setContentsMargins(*ingame.frame_margins(t, MARGINS))
        self.setStyleSheet(style(t))
        ingame.refont(self, t)
        self._show_rate()
        self._fill_list()
        self._fill_favourites()
        if self.suggestion_rows and self.suggest_for is not None:
            self.suggest(self.suggest_for, self.suggest_for.text())
        self._fit()
        if self.isVisible():
            QTimer.singleShot(0, self, self._refit)   # fonts are applied on Qt's next pass
        self.update()

    def _refit(self) -> None:
        if self.isVisible():
            self._fill_favourites()   # its height is measured with the new fonts
            self._fit()
            self.update()

    # ---- opening ----

    def open_window(self, league: str | None, pos: QPoint | None = None) -> None:
        """Show it (at `pos`, kept on screen) without focus, in its loading state."""
        self.window_title.setText(f"{TITLE} · {league}" if league else TITLE)
        if pos is not None:
            self.move(pos)
        self.show_tab("exchange")
        self._keep_on_screen()
        show_fresh(self)   # 1.0.6.5: never the last opening's picture for a frame
        self.raise_()
        if game_windows.on_a_real_screen():   # a real native window
            self.outside_clicks.start(int(self.winId()))

    def show_message(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))
        self._fit()

    @_one_fit
    def set_book(self, book: ExchangeBook, value_text: Callable[[float], str], now: float,
                 have: str | None, want: str | None, favourites: list,
                 message: str = "") -> None:
        """The hours the app loaded on the key press: fill the fields, the rate, the list
        and the favourites. have / want: ids remembered from last time (unknown ones fall
        back to Divine Orb and the most traded item). favourites: [(have id, want id), ...]
        (pairs that can't be priced right now are kept and shown as such)."""
        self.book, self.value_text, self.now = book, value_text, now
        self.favourites = [(str(a), str(b)) for a, b in favourites if a != b]
        self.have = book.items.get(have or "") or book.items.get(book.reference or "")
        self.want = book.items.get(want or "")
        if self.want is None or (self.have and self.want.id == self.have.id):
            liquid = book.most_traded(1, skip=[self.have.id] if self.have else [])
            self.want = liquid[0] if liquid else None
        self._hide_suggestions()
        self.show_message(message)
        self.show_tab("exchange")
        self._show_pair()
        self._fill_list()
        self._fill_favourites()

    # ---- choosing ----

    @_one_fit
    def suggest(self, field: ItemField, text: str) -> None:
        """Suggestions for what was typed (all words must appear in the name)."""
        self._clear_suggestions()
        self.suggest_for = field
        if self.book is None:
            return
        items = self.book.suggest(text, SUGGESTIONS) if text.strip() else []
        for item in items:
            row = ItemRow(item, self.value_text(item.price.value), "", None,
                          lambda it, f=field: self.pick(f, it), t=self.window_theme)
            self.suggestions_layout.addWidget(row)
            row.show()
            self.suggestion_rows.append(row)
        self.suggestion_index = 0
        self._mark_suggestion()
        self.suggestions.setVisible(bool(items))
        if text.strip() and not items:
            self.show_message(f"No exchange item with a price in the last 24 h matches "
                              f"“{text.strip()}”.")
        else:
            self.show_message("")
        self._fit()

    def move_suggestion(self, step: int) -> None:
        if self.suggestion_rows:
            self.suggestion_index = (self.suggestion_index + step) % len(self.suggestion_rows)
            self._mark_suggestion()

    def _mark_suggestion(self) -> None:
        for i, row in enumerate(self.suggestion_rows):
            row.setProperty("current", i == self.suggestion_index)
            row.style().unpolish(row)
            row.style().polish(row)

    def pick_current(self, field: ItemField) -> None:
        """Enter: the highlighted suggestion, else an exact name, else nothing changes."""
        if self.suggestion_rows:
            self.pick(field, self.suggestion_rows[self.suggestion_index].item)
            return
        found = self.book.find(field.text()) if self.book else None
        if found is not None:
            self.pick(field, found)
        else:
            self._show_pair()   # puts the chosen names back
            self.release_keyboard()

    @_one_fit
    def pick(self, field: ItemField, item: ExchangeItem) -> None:
        if field.side == "have":
            if self.want is not None and self.want.id == item.id:
                self.want = self.have
            self.have = item
        else:
            if self.have is not None and self.have.id == item.id:
                self.have = self.want
            self.want = item
        self._hide_suggestions()
        self.release_keyboard()
        self._show_pair()
        self._emit_pair()

    def pick_want(self, item: ExchangeItem) -> None:
        """A click on a list row: that item becomes "I want"."""
        self.pick(self.want_field, item)

    @_one_fit
    def swap(self) -> None:
        self.have, self.want = self.want, self.have
        self._show_pair()
        self._emit_pair()

    # ---- favourites: pairs of "I have" + "I want" ----

    def is_favourite(self, have: str, want: str) -> bool:
        return (have, want) in self.favourites

    @_one_fit
    def toggle_favourite(self, have: str, want: str) -> None:
        """Save the pair, or drop it when it is saved."""
        pair = (have, want)
        if pair in self.favourites:
            self.favourites.remove(pair)
        elif have != want:
            self.favourites.append(pair)
        self.favourites_changed.emit([list(p) for p in self.favourites])
        self._show_pair()
        self._fill_list()
        self._fill_favourites()

    def toggle_current_favourite(self) -> None:
        if self.have is not None and self.want is not None:
            self.toggle_favourite(self.have.id, self.want.id)

    @_one_fit
    def open_pair(self, have: str, want: str) -> None:
        """A click on a favourite: show that pair in the Exchange tab (it can be swapped
        there and read in full). A pair with an item that has no price right now only
        switches tab."""
        book = self.book
        if book is not None and have in book.items and want in book.items:
            self.have, self.want = book.items[have], book.items[want]
            self._emit_pair()
        self.show_tab("exchange")
        self._show_pair()

    @_one_fit
    def show_tab(self, tab: str) -> None:
        if tab == "favourites" and self.tab != tab:
            if self._favourites_stale:
                self.tab = tab
                self._fill_favourites()
            else:
                self._mark_current_favourite()
        self.tab = tab
        for key, button in self.tab_buttons.items():
            button.setChecked(key == tab)
        self.main_page.setVisible(tab == "exchange")
        self.fav_page.setVisible(tab == "favourites")
        self._hide_suggestions()
        self._fit()

    def _fill_favourites(self) -> None:
        """One card per favourite pair with its current rate, volume and the data's age,
        from the hours already loaded (nothing is downloaded here). The cards are made when
        the tab is shown (opening the window doesn't wait for them)."""
        count = len(self.favourites)
        self.tab_buttons["favourites"].setText(f"Favourites ({count})" if count
                                               else "Favourites")
        book = self.book
        if book is None:
            return
        self.fav_note.setText(
            "Priced from the hours already loaded. Click a pair to open it." if count else
            "No favourites yet. Pick “I have” and “I want” in the Exchange tab and click the "
            "☆ next to the rate to save the pair.")
        if self.tab != "favourites":
            self._favourites_stale = True
            return
        self._favourites_stale = False
        current = self._current_pair()
        self.fav_body, self.fav_layout = _new_body(8)
        for have, want in self.favourites:
            self.fav_layout.addWidget(FavouriteRow(have, want, book, self.now, self.open_pair,
                                                   self.toggle_favourite, t=self.window_theme,
                                                   current=(have, want) == current))
        self.fav_layout.addStretch(1)
        _swap_body(self.fav_scroll, self.fav_body)
        wanted = _content_height(self.fav_layout) if count else 0
        self.fav_scroll.setFixedHeight(min(FAV_HEIGHT, wanted + 2))
        self.fav_scroll.setVisible(bool(count))
        self._fit()

    def _current_pair(self) -> tuple[str, str] | None:
        if self.have is None or self.want is None:
            return None
        return self.have.id, self.want.id

    def _mark_current_favourite(self) -> None:
        """The pair shown in the Exchange tab is outlined in the Favourites tab."""
        current = self._current_pair()
        for row in self.fav_body.findChildren(FavouriteRow):
            kit.set_prop(row, "current", row.pair == current)

    def _emit_pair(self) -> None:
        if self.have is not None and self.want is not None:
            self.pair_changed.emit(self.have.id, self.want.id)
        self._fill_list()   # the stars and the skipped item follow "I have"

    # ---- showing ----

    def headline_text(self) -> str:
        """The rate card's headline as one line ("1 Divine Orb = 236 Exalted Orb")."""
        return " ".join(p for p in (self.lead.text(), self.big.text(), self.unit.text()) if p)

    def _show_pair(self) -> None:
        self.have_field.setText(self.have.name if self.have else "")
        self.want_field.setText(self.want.name if self.want else "")
        for field in (self.have_field, self.want_field):
            field.setCursorPosition(0)
        self._show_rate()

    def _show_rate(self) -> None:
        book = self.book
        if book is None or self.have is None or self.want is None:
            self.rate_box.hide()
            self._fit()
            return
        rate = book.rate(self.have.id, self.want.id)
        if rate is None:
            self.rate_box.hide()
            self.show_message("Pick two different items.")
            return
        text = describe(rate, book, self.now)
        lead, figure, unit = headline_parts(rate, book)
        self.lead.setText(lead)
        self.big.setText(figure)
        self.unit.setText(unit)
        self.rate_box.setToolTip(plain_tip(text.headline))
        self._align_unit()
        self.inverse.setText(text.inverse)
        self.range_title.setText("Completed trades that hour" if rate.kind == "direct"
                                 else "Implied range of completed trades")
        found = shown_range(rate)
        tip = "\n".join(text.range_lines)
        if found is None:
            self.range_bar.hide()
            self.ends.hide()
            self.no_range.show()
        else:
            low, typical, high = found
            self.no_range.hide()
            self.ends.show()
            self.ends.setToolTip(tip)
            self.range_bar.setToolTip(plain_tip(tip))
            same = amount(low) == amount(high)
            self.range_bar.setVisible(not same)
            self.range_bar.set_range(low, typical, high)
            self.low_end.setText(amount(low))
            mine_high = rate.typical >= 1   # more "want" per "have" is better for you
            if same:
                self.low_words.setText("every trade at this rate")
            else:
                self.low_words.setText("low end · " + ("sellers' side" if mine_high
                                                       else "your side"))
                self.high_end.setText(amount(high))
                self.high_words.setText("high end · " + ("your side" if mine_high
                                                         else "sellers' side"))
            self.high_end.setVisible(not same)
            self.high_words.setVisible(not same)
        self.source.setObjectName("direct" if rate.kind == "direct" else "implied")
        self.source.setText(text.source)
        kit.restyle(self.source)
        self.volume.setText(text.volume)
        kit.set_prop(self.volume, "thin", rate.thin)
        self.age.setText(text.age)
        pinned = self.is_favourite(self.have.id, self.want.id)
        self.pin_want.setText("★" if pinned else "☆")
        self.pin_want.setProperty("on", pinned)
        self.pin_caption.setText("Saved" if pinned else "Save")
        self.pin_want.setToolTip("Remove this pair from your favourites" if pinned
                                 else f"Save {self.have.name} → {self.want.name} as a "
                                      "favourite pair")
        kit.restyle(self.pin_want)
        self.rate_box.show()
        self._fit()

    def _align_unit(self) -> None:
        """The item's name sits on the big figure's baseline."""
        big = QFontMetricsF(self.big.font())
        unit = QFontMetricsF(self.unit.font())
        self.unit.setContentsMargins(0, 0, 0, max(0, round(big.descent() - unit.descent())))

    def _fill_list(self) -> None:
        book = self.book
        liquid = (book.most_traded(skip=[self.have.id] if self.have else [])
                  if book is not None else [])
        for widget in (self.list_head, self.list_scroll, self.hint):
            widget.setVisible(bool(liquid))
        self.hint.setVisible(bool(liquid) and self.have is not None)
        if not liquid:
            _swap_body(self.list_scroll, _new_body(0)[0])
            self._fit()
            return
        rows = []
        for item in liquid:
            traded = item.price.volume_units
            detail = amount(traded) if traded else ""
            if item.price.low_volume:
                detail += " · thin" if detail else "thin"
            rows.append((item, detail, self.value_text(item.price.value)))
        widths = self._column_widths([r[1] for r in rows], [r[2] for r in rows])
        self.list_body, self.list_layout = _new_body(0)
        self._heads(widths)
        for item, detail, value in rows:
            self._row(item, detail, value, widths)
        self.list_layout.addStretch(1)
        _swap_body(self.list_scroll, self.list_body)
        wanted = _content_height(self.list_layout)
        self.list_scroll.setFixedHeight(min(LIST_HEIGHT, wanted + 2))
        self._fit()

    def _column_widths(self, traded: list[str], values: list[str]) -> tuple[int, int]:
        """The Traded and Value columns as wide as their widest entry or head."""
        t = self.window_theme
        head = QFontMetricsF(ingame.cached_font("label", t))
        small = QFontMetricsF(ingame.cached_font("figureSmall", t))
        figure = QFontMetricsF(ingame.cached_font("figure", t))
        w_traded = max([head.horizontalAdvance("Traded")]
                       + [small.horizontalAdvance(s) for s in traded])
        w_value = max([head.horizontalAdvance("Value")]
                      + [figure.horizontalAdvance(s) for s in values])
        return int(w_traded) + 3, int(w_value) + 3

    def _heads(self, widths: tuple[int, int]) -> None:
        """Item, Traded and Value over the list's columns."""
        t = self.window_theme
        heads = QWidget()
        row = QHBoxLayout(heads)
        row.setContentsMargins(2, 0, 4, 2)
        row.setSpacing(8)
        if self.have is not None:
            row.addSpacing(STAR_WIDTH)
            row.addSpacing(row.spacing())
        row.addWidget(_label("Item", "colHead", "label", t), 1)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for text, width in (("Traded", widths[0]), ("Value", widths[1])):
            head = _label(text, "colHead", "label", t)
            head.setAlignment(right)
            head.setFixedWidth(width)
            row.addWidget(head)
        self.list_layout.addWidget(heads)

    def _row(self, item: ExchangeItem, detail: str, value: str,
             widths: tuple[int, int]) -> None:
        """A list row: the star saves (current "I have", this item) as a favourite pair."""
        pinned = self.have is not None and self.is_favourite(self.have.id, item.id)
        row = ItemRow(item, value, detail, pinned if self.have is not None else None,
                      self.pick_want, lambda it: self.toggle_favourite(self.have.id, it.id),
                      t=self.window_theme, widths=widths, thin=bool(item.price.low_volume))
        if row.pin is not None:
            row.pin.setToolTip("Remove this pair from your favourites" if pinned else plain_tip(
                f"Save {self.have.name} → {item.name} as a favourite pair"))
        from ..pricing.exchange_rates import pair_notes   # 1.0.0.42
        from ..pricing.prices import PricingConfig
        notes = pair_notes(item.price, self.book.names if self.book is not None else {},
                           dict(PricingConfig.display))
        row.setToolTip(plain_tip(f"{item.name}: click to see its rate against “I have”"
                                 + "".join(f"\n{n[0].upper()}{n[1:]}" for n in notes)))
        self.list_layout.addWidget(row)

    def _clear_suggestions(self) -> None:
        for row in self.suggestion_rows:
            row.hide()
            row.deleteLater()
        self.suggestion_rows = []

    def _hide_suggestions(self) -> None:
        self._clear_suggestions()
        self.suggestions.hide()
        self.suggest_for = None
        self._fit()

    def _fit(self) -> None:
        if self._quiet:
            return
        inner_first = (self.rate_box.layout(), self.suggestions_layout,
                       self.main_page.layout(), self.fav_page.layout(), self.panel.layout(),
                       self.layout())
        for layout in inner_first:
            layout.invalidate()
        for layout in inner_first:   # the inner ones first: the outer read their sizes
            layout.activate()
        self.panel.updateGeometry()
        layout = self.panel.layout()
        height = (layout.totalHeightForWidth(WIDTH) if layout.hasHeightForWidth()
                  else layout.totalSizeHint().height())
        self.resize(WIDTH, height)

    def _keep_on_screen(self) -> None:
        screen = QGuiApplication.screenAt(self.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        x = max(area.left(), min(self.x(), area.right() - self.width() + 1))
        y = max(area.top(), min(self.y(), area.bottom() - self.height() + 1))
        self.move(x, y)

    # ---- closing and focus (like the price window) ----

    def take_keyboard(self, field: QWidget) -> None:
        """A field was clicked: take the focus so the user can type (our own input)."""
        if not self.typing:
            self.typing = True
            self._set_accepts_focus(True)
        self.activateWindow()
        field.setFocus(Qt.FocusReason.MouseFocusReason)

    def release_keyboard(self) -> None:
        """An item was chosen: give the focus up without choosing who gets it (hide and
        show again; Windows activates the window below, normally the game)."""
        if not self.typing:
            return
        self.typing = False
        self._set_accepts_focus(False)
        if self.isVisible() and self.isActiveWindow():
            self.hide()
            self.show()
            self.raise_()

    def _set_accepts_focus(self, accepts: bool) -> None:
        handle = self.windowHandle()
        if handle is not None:
            handle.setFlag(Qt.WindowType.WindowDoesNotAcceptFocus, not accepts)

    def close_window(self) -> None:
        self.outside_clicks.stop()
        if self.typing:
            self.typing = False
            self._set_accepts_focus(False)
        self._hide_suggestions()
        if self.isVisible():
            self.hide()
            self.focus_changed.emit(False)
            self.closed.emit()

    def event(self, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.WindowActivate:
            self.focus_changed.emit(True)
        elif kind == QEvent.Type.WindowDeactivate:
            if self.typing:
                self.close_window()   # clicked outside while typing
            else:
                self.focus_changed.emit(False)
        return super().event(event)

    def nativeEvent(self, event_type, message):
        """Raw mouse input while open: a left press outside closes it (always passed on)."""
        if (self.outside_clicks.active and bytes(event_type) == b"windows_generic_MSG"
                and self.outside_clicks.is_outside_press(int(message))):
            QTimer.singleShot(0, self, self.close_window)
        return False, 0

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_window()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            self.moved.emit(self.pos())
