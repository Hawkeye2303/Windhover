"""Loot mode's windows (v0.51.0, the maintainer's prompt of 2026-12-09; docs/loot.md).

One small window in two forms:
- **currency** (anything traded on the Currency Exchange): the stack size filled in, what is
  already logged of it on this map and the total after adding, its value at this moment;
  Add (or Enter in the field), Cancel (or Esc). A different amount can be typed first.
- **item** (everything else but uniques, which are priced by themselves): a price field
  with its currency (ex / c / div), "Price it" (one trade search, only on that click), Add,
  Cancel. A price is optional.

Focus exactly as in the price and exchange windows (docs/price-checker.md 4d, "Focus
model"): it opens WITHOUT focus, so the game keeps its keys and the hotkeys keep working; a
click into a field takes the keyboard (the click is the user's own input: the window clears
its no-activate flag on its own native window and activates itself); Enter (adding) or
Cancel gives the focus up again by hiding and showing the window, so Windows hands it to the
window below, normally the game; the tool never focuses the game itself. Esc works while it
has focus; ✕ always; a left click outside closes it (raw mouse input while open,
ui/outside_click.py), and closing adds nothing. No timer; nothing sent to the game.
"""
from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetricsF, QGuiApplication, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from . import ingame, theme, themes
from .fresh_show import show_fresh
from .loot_picture import LootPicture, picture_side
from .number_field import NumberField
from ..system import game_windows
from .outside_click import OutsideClicks
from .widgets import Label

WIDTH = 340
MARGINS = (14, 6, 12, 12)
TITLE = "Loot"
CURRENCY_HINT = "Click the number to change it"
ITEM_HINT = "Price optional · Enter adds"


def style(t: themes.Theme) -> str:
    return ingame.window_style(t) + f"""
#itemName {{ color: {t.text}; }}
#itemBase, #fieldLabel {{ color: {t.muted}; }}
#value {{ color: {t.accent_hi}; }}
#hint, #soFar {{ color: {t.help}; }}
#lootStatus {{ color: {t.muted}; }}
#lootStatus[tone="bad"] {{ color: {t.bad}; }}
"""


class LootField(NumberField):
    """A number field (the app's NumberField, v0.59.0: empty = none, a click selects the
    number, no leading zeros): a click takes the keyboard, Enter adds (or saves), Esc
    cancels."""

    def __init__(self, window: "SmallWindow"):
        super().__init__(None, minimum=0, optional=True, decimals=2, digits=7, wheel="none")
        self._window = window
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._window.take_keyboard(self)
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._window.add()
        elif event.key() == Qt.Key.Key_Escape:
            self._window.cancel()
        else:
            super().keyPressEvent(event)

    def number(self) -> float | None:
        text = self.text().strip().replace(",", ".")
        try:
            value = float(text)
        except ValueError:
            return None
        return value if value > 0 else None


class SmallWindow(QWidget):
    """The loot and costs windows' frame and focus model (v0.54.0: shared): frameless, on
    top, opened without focus; a click into a field takes the keyboard, Enter or Cancel
    gives it up; Esc, ✕ or a click outside cancels. A subclass fills `self.body` (the
    panel's layout under the title bar) and has add() and cancel()."""
    cancelled = Signal()
    focus_changed = Signal(bool)
    STYLE = staticmethod(lambda t: style(t))
    CLOSE_TIP = "Close without adding (Esc, or click outside the window)"

    def __init__(self, theme_key: str | None = None, title: str = TITLE):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        theme.apply_app(QApplication.instance())
        self.setWindowTitle(title)
        self.title = title
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        game_windows.over_the_game(self)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        self.window_theme = t = themes.get(theme_key, themes.DEFAULT_INGAME)
        self.setStyleSheet(self.STYLE(t))
        self.setFixedWidth(WIDTH)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.typing = False
        self.outside_clicks = OutsideClicks()
        self.outside_clicks.on_press = lambda: QTimer.singleShot(0, self, self.cancel)
        self._drag_offset: QPoint | None = None

        panel = self.panel = QFrame(objectName="panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(*ingame.frame_margins(t, MARGINS))
        layout.setSpacing(6)

        bar = QHBoxLayout()
        self.window_title = Label(title, objectName="windowTitle")
        ingame.role_font(self.window_title, "heading", t)
        bar.addWidget(self.window_title, 1)
        close = QPushButton("✕", objectName="closeButton")
        close.setProperty("role", "quiet")
        close.setToolTip(self.CLOSE_TIP)
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.cancel)
        bar.addWidget(close)
        layout.addLayout(bar)
        self.body = layout

    def add(self) -> None:
        raise NotImplementedError

    def cancel(self) -> None:
        self.close_window()
        self.cancelled.emit()

    def _theme_changed(self, t: themes.Theme) -> None:
        """A subclass's own theme work (before the window is fitted again)."""

    # ---- opening, size, closing and focus (like the exchange window) ----

    def open_at(self, pos: QPoint) -> None:
        self.move(pos)
        self._fit()
        self._keep_on_screen()
        show_fresh(self)   # 1.0.6.5: never the previous item's picture for a frame
        self.raise_()
        if game_windows.on_a_real_screen():   # a real native window
            self.outside_clicks.start(int(self.winId()))

    def _fit(self) -> None:
        layout = self.panel.layout()
        for child in self.panel.findChildren(QWidget):
            if child.layout() is not None:
                child.layout().invalidate()
        layout.invalidate()
        layout.activate()
        self.layout().invalidate()
        self.layout().activate()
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

    def showEvent(self, event) -> None:   # noqa: N802
        super().showEvent(event)
        if self.window_theme.frame_art:   # Breach's opening (off with Reduce motion)
            from .breach import open_window
            open_window(self)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        ingame.paint_frame(p, QRectF(self.panel.geometry()), self.window_theme)
        p.end()

    def set_theme(self, key: str) -> None:
        t = themes.get(key, themes.DEFAULT_INGAME)
        if t is self.window_theme:
            return
        self.window_theme = t
        self.panel.layout().setContentsMargins(*ingame.frame_margins(t, MARGINS))
        self.setStyleSheet(self.STYLE(t))
        ingame.refont(self, t)
        self._theme_changed(t)
        self._fit()
        if self.isVisible():
            QTimer.singleShot(0, self, self._fit)
        self.update()

    def take_keyboard(self, field: QWidget) -> None:
        """A field was clicked: take the focus so the user can type (our own input)."""
        if not self.typing:
            self.typing = True
            self._set_accepts_focus(True)
        self.activateWindow()
        field.setFocus(Qt.FocusReason.MouseFocusReason)

    def release_keyboard(self) -> None:
        """Typing ended: give the focus up without choosing who gets it (hide and show
        again; Windows activates the window below, normally the game)."""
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
        if self.isVisible():
            self.hide()
            self.focus_changed.emit(False)

    def event(self, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.WindowActivate:
            self.focus_changed.emit(True)
        elif kind == QEvent.Type.WindowDeactivate:
            if self.typing:
                QTimer.singleShot(0, self, self.cancel)   # clicked outside while typing
            else:
                self.focus_changed.emit(False)
        return super().event(event)

    def nativeEvent(self, event_type, message):
        """Raw mouse input while open: a left press outside closes it (always passed on)."""
        if (self.outside_clicks.active and bytes(event_type) == b"windows_generic_MSG"
                and self.outside_clicks.is_outside_press(int(message))):
            QTimer.singleShot(0, self, self.cancel)
        return False, 0

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None


class LootWindow(SmallWindow):
    add_clicked = Signal(object, object, object)
    """(amount, price or None, price currency or None)."""
    price_it_clicked = Signal()
    amount_changed = Signal(object)
    price_changed = Signal(object, object)

    def __init__(self, theme_key: str | None = None, labels=None):
        super().__init__(theme_key, TITLE)
        t = self.window_theme
        layout = self.body
        self.kind = "currency"
        self.labels = list(labels or (("Exalted Orb", "ex"), ("Chaos Orb", "c"),
                                      ("Divine Orb", "div")))
        self.currency = self.labels[0][0]

        self.head = QWidget(objectName="lootHead")   # its own row: the picture centred on it
        head = QHBoxLayout(self.head)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        # 1.5 times the text, at least 24 px, centred (v0.52.1: the same rule as the Runs page)
        self.picture = LootPicture(picture_side(QFontMetricsF(t.font("body")).height()))
        head.addWidget(self.picture, 0, Qt.AlignmentFlag.AlignVCenter)
        names = QVBoxLayout()
        names.setSpacing(0)
        self.item_name = Label(objectName="itemName", wordWrap=True)
        ingame.role_font(self.item_name, "itemTitle", t)
        self.item_base = Label(objectName="itemBase", wordWrap=True)
        ingame.role_font(self.item_base, "small", t)
        names.addWidget(self.item_name)
        names.addWidget(self.item_base)
        head.addLayout(names, 1)
        layout.addWidget(self.head)

        # the currency form: the amount
        self.amount_row = QWidget()
        row = QHBoxLayout(self.amount_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        label = Label("Amount", objectName="fieldLabel")
        ingame.role_font(label, "label", t)
        self.amount_field = LootField(self)
        self.amount_field.setFixedWidth(90)
        ingame.role_font(self.amount_field, "figure", t)
        self.amount_field.textEdited.connect(
            lambda _t: self.amount_changed.emit(self.amount_field.number()))
        self.amount_value = Label(objectName="value")
        ingame.role_font(self.amount_value, "figure", t)
        row.addWidget(label)
        row.addWidget(self.amount_field)
        row.addWidget(self.amount_value, 1)
        layout.addWidget(self.amount_row)
        self.so_far = Label(objectName="soFar", wordWrap=True)
        ingame.role_font(self.so_far, "small", t)
        layout.addWidget(self.so_far)

        # the item form: the price
        self.price_row = QWidget()
        row = QHBoxLayout(self.price_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        label = Label("Price", objectName="fieldLabel")
        ingame.role_font(label, "label", t)
        self.price_field = LootField(self)
        self.price_field.setFixedWidth(76)
        ingame.role_font(self.price_field, "figure", t)
        self.price_field.textEdited.connect(lambda _t: self._price_edited())
        row.addWidget(label)
        row.addSpacing(4)
        row.addWidget(self.price_field)
        self.currency_buttons = {}
        for name, short in self.labels:   # chips, no drop-down: a popup would count as a
            button = QPushButton(short, objectName="valueChoice")   # click outside
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(name)
            button.clicked.connect(lambda _c=False, n=name: self.choose_currency(n))
            self.currency_buttons[name] = button
            row.addWidget(button)
        row.addStretch(1)
        self.price_it = QPushButton("Price it")
        self.price_it.setProperty("role", "secondary")
        self.price_it.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.price_it.setCursor(Qt.CursorShape.PointingHandCursor)
        self.price_it.setToolTip("One trade search for this item (only on this click)")
        self.price_it.clicked.connect(self.price_it_clicked)
        row.addWidget(self.price_it)
        layout.addWidget(self.price_row)
        self.status = Label(objectName="lootStatus", wordWrap=True)
        ingame.role_font(self.status, "small", t)
        layout.addWidget(self.status)
        self.value = Label(objectName="value")
        ingame.role_font(self.value, "body", t)
        layout.addWidget(self.value)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.hint = Label(objectName="hint", wordWrap=True)
        ingame.role_font(self.hint, "small", t)
        buttons.addWidget(self.hint, 1)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setProperty("role", "secondary")
        self.add_button = QPushButton("Add")
        self.add_button.setProperty("role", "primary")
        for button, slot in ((self.cancel_button, self.cancel), (self.add_button, self.add)):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            buttons.addWidget(button, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(buttons)
        self.choose_currency(self.currency)

    # ---- filling ----

    def show_currency(self, map_name: str, name: str, amount: float, so_far: str,
                      value: str, data: bytes | None) -> None:
        self.kind = "currency"
        self._head(map_name, name, "", "Currency", data)
        self.amount_field.setText(_number(amount))
        self.set_so_far(so_far)
        self.set_amount_value(value)
        self.hint.setText(CURRENCY_HINT)
        self.amount_row.show()
        self.so_far.show()
        for w in (self.price_row, self.status, self.value):
            w.hide()
        self._fit()

    def show_item(self, map_name: str, name: str, base: str, rarity: str,
                  data: bytes | None) -> None:
        self.kind = "item"
        self._head(map_name, name, base, rarity, data)
        self.price_field.clear()
        self.choose_currency(self.labels[0][0])
        self.set_status("")
        self.set_value("")
        self.price_it.setEnabled(True)
        self.hint.setText(ITEM_HINT)
        self.amount_row.hide()
        self.so_far.hide()
        for w in (self.price_row, self.value):
            w.show()
        self._fit()

    def _head(self, map_name, name, base, rarity, data) -> None:
        t = self.window_theme
        self.window_title.setText(f"{TITLE} · {map_name}" if map_name else TITLE)
        self.item_name.setText(name)
        self.item_name.setStyleSheet(f"color: {ingame.rarity_colour(rarity, t)};")
        self.item_base.setText(base if base and base != name else "")
        self.item_base.setVisible(bool(self.item_base.text()))
        self.picture.pixmap = None
        self.picture.set_data(data)
        self.picture.update()

    def set_so_far(self, text: str) -> None:
        self.so_far.setText(text)
        self._fit()

    def set_amount_value(self, text: str) -> None:
        self.amount_value.setText(text)

    def set_status(self, text: str, bad: bool = False) -> None:
        self.status.setText(text)
        self.status.setProperty("tone", "bad" if bad else "")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setVisible(bool(text) and self.kind == "item")
        self._fit()

    def set_value(self, text: str) -> None:
        self.value.setText(text)
        self.value.setVisible(bool(text) and self.kind == "item")
        self._fit()

    def set_price(self, price: float, currency: str) -> None:
        """A price found by "Price it" (the user may still change it)."""
        self.price_field.setText(_number(round(price, 2)))
        self.choose_currency(currency)

    def choose_currency(self, name: str) -> None:
        if name not in self.currency_buttons:
            return
        self.currency = name
        for n, button in self.currency_buttons.items():
            button.setChecked(n == name)
        self._price_edited()

    def _price_edited(self) -> None:
        self.price_changed.emit(self.price_field.number(), self.currency)

    def set_picture(self, data: bytes | None) -> None:
        self.picture.set_data(data)

    # ---- actions ----

    def add(self) -> None:
        if self.kind == "currency":
            amount = self.amount_field.number()
            if amount is None:
                self.amount_field.setFocus()
                return
            self.release_keyboard()
            self.add_clicked.emit(amount, None, None)
        else:
            price = self.price_field.number()
            self.release_keyboard()
            self.add_clicked.emit(1.0, price, self.currency if price is not None else None)

    def _theme_changed(self, t: themes.Theme) -> None:
        self.picture.set_side(picture_side(QFontMetricsF(t.font("body")).height()))


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}".rstrip("0")
