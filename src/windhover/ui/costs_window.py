"""The overlay's Costs window (v0.54.0, the maintainer's test of feature/loot-log; docs/loot.md).

Opened by the overlay's Costs button, which shows only while loot mode is on: the loot
run's Waystone, Tablets and Other costs, each an amount and c / div. It starts with what
is stored for that map, or else with the last map's costs, so the same setup is one click
on Save. The values are worked out at the rates of the moment it opened.

The loot window's frame and focus model (ui/loot_window.SmallWindow): it opens without
focus, so the game keeps its keys; a click into a field takes the keyboard; Enter or Save
stores and gives the keyboard up; Esc, Cancel, ✕ or a click outside closes it without
saving. No timer; nothing sent to the game; no request.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QWidget

from .. import loot
from . import ingame, themes
from .loot_window import LootField, SmallWindow, style
from .widgets import Label, plain_tip

TITLE = "Costs"
HINT = "Enter or Save stores all three"


def costs_style(t: themes.Theme) -> str:
    return style(t) + f"""
#costNote {{ color: {t.help}; }}
"""


class CostsWindow(SmallWindow):
    saved = Signal(object)
    """{kind: (amount or None, currency)} for every cost kind."""
    changed = Signal(str)
    """A cost's amount or currency changed: the controller sets its value text."""
    STYLE = staticmethod(lambda t: costs_style(t))
    CLOSE_TIP = "Close without saving (Esc, or click outside the window)"

    def __init__(self, theme_key: str | None = None, labels=None):
        super().__init__(theme_key, TITLE)
        t = self.window_theme
        layout = self.body
        self.labels = dict(labels or ())
        self.note = Label(objectName="costNote", wordWrap=True)
        ingame.role_font(self.note, "small", t)
        layout.addWidget(self.note)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self.fields: dict[str, LootField] = {}
        self.chips: dict[str, dict[str, QPushButton]] = {}
        self.values: dict[str, QLabel] = {}
        self.currency: dict[str, str] = {}
        self.titles: list[QLabel] = []
        for r, kind in enumerate(loot.COST_KINDS):
            title = Label(loot.COST_TITLES[kind], objectName="fieldLabel")
            title.setToolTip(loot.COST_TIPS[kind])
            ingame.role_font(title, "label", t)
            self.titles.append(title)
            field = self.fields[kind] = LootField(self)
            field.setFixedWidth(70)
            field.setToolTip(loot.COST_TIPS[kind] + " (empty: no cost)")
            ingame.role_font(field, "figure", t)
            field.textEdited.connect(lambda _t, k=kind: self.changed.emit(k))
            chips = QWidget()
            row = QHBoxLayout(chips)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(3)
            self.chips[kind] = {}
            for name in (*loot.COST_CURRENCIES, "other"):   # "other": a stored cost's own
                button = QPushButton(objectName="valueChoice")
                button.setCheckable(True)
                button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _c=False, k=kind, b=button: self.choose(
                    k, b.property("currency")))
                self.chips[kind][name] = button
                row.addWidget(button)
            row.addStretch(1)   # the chips keep their own width in every row
            value = self.values[kind] = Label(objectName="value")
            ingame.role_font(value, "small", t)
            grid.addWidget(title, r, 0)
            grid.addWidget(field, r, 1)
            grid.addWidget(chips, r, 2)
            grid.addWidget(value, r, 3)
        grid.setColumnStretch(3, 1)
        layout.addLayout(grid)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.hint = Label(HINT, objectName="hint", wordWrap=True)
        ingame.role_font(self.hint, "small", t)
        buttons.addWidget(self.hint, 1)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setProperty("role", "secondary")
        self.save_button = QPushButton("Save")
        self.save_button.setProperty("role", "primary")
        for button, slot in ((self.cancel_button, self.cancel), (self.save_button, self.add)):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            buttons.addWidget(button, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(buttons)
        for kind in loot.COST_KINDS:
            self._set_chips(kind, loot.CHAOS)
        self._theme_changed(t)

    # ---- filling ----

    def show_costs(self, map_name: str, values: dict, note: str) -> None:
        """values: {kind: (amount or None, currency)}; a kind left out is empty, in chaos."""
        self.window_title.setText(f"{TITLE} · {map_name}" if map_name else TITLE)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        for kind in loot.COST_KINDS:
            amount, currency = values.get(kind, (None, loot.CHAOS))
            self.fields[kind].setText(_number(amount) if amount else "")
            self._set_chips(kind, currency or loot.CHAOS)
            self.values[kind].setText("")
        self._fit()

    def _set_chips(self, kind: str, currency: str) -> None:
        """c and div, plus the stored cost's own currency when it is another one."""
        chips = self.chips[kind]
        for name in loot.COST_CURRENCIES:
            chips[name].setProperty("currency", name)
            chips[name].setText(self._label(name))
            chips[name].setToolTip(name)
        extra = chips["other"]
        own = currency not in loot.COST_CURRENCIES
        extra.setVisible(own)
        if own:
            extra.setProperty("currency", currency)
            extra.setText(self._label(currency))
            extra.setToolTip(plain_tip(currency))
        self.currency[kind] = currency
        for name in loot.COST_CURRENCIES:
            chips[name].setChecked(name == currency)
        extra.setChecked(own)

    def _label(self, name: str) -> str:
        return dict(loot.cost_display(list(self.labels.items()), name)).get(name, name)

    def choose(self, kind: str, currency: str) -> None:
        if not currency:
            return
        self._set_chips(kind, currency)
        self.changed.emit(kind)

    def amount(self, kind: str) -> float | None:
        return self.fields[kind].number()

    def set_value_text(self, kind: str, text: str) -> None:
        self.values[kind].setText(text)

    def entries(self) -> dict:
        return {kind: (self.amount(kind), self.currency[kind]) for kind in loot.COST_KINDS}

    # ---- actions ----

    def add(self) -> None:
        """Save (or Enter in a field): every cost as shown; an empty one is removed."""
        values = self.entries()
        self.release_keyboard()
        self.close_window()
        self.saved.emit(values)

    def _theme_changed(self, t: themes.Theme) -> None:
        width = QFontMetricsF(t.font("label"))
        title = max(width.horizontalAdvance(w.text()) for w in self.titles)
        for w in self.titles:
            w.setFixedWidth(int(title + 4.99))


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}".rstrip("0")
