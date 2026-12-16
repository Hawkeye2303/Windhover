"""A run's loot on the Runs page (v0.51.4, the maintainer's prompt of 2026-12-09; docs/loot.md).

Shown under the run when its row is clicked (the table's own row, so it scrolls with it).
Since v0.55.3 (the maintainer's request: it read as one long list) two blocks:

- **Loot**, under the theme's section heading: one quiet column header (Amount, Price,
  Rate, Value) over the figures; the groups (Currency, merged per currency; Uniques;
  Other), each under a heading with its count and value ("Currency · 2 · 18.3 div") with a
  little air above; each line with a picture 1.5 times the text's height (v0.52.1), the
  name, the amount, the price, the rate it was valued at (with the exchange hour) and the
  value in div; then, for a map, Log loot to this run and Add item.
- a thin divider, then **Costs** (maps): its heading with the costs' total in red, a line
  each for the waystone, tablets and other costs.

The last row: Revenue, Costs (red) and Profit (green or red), ending on the Value column,
and "Load N pictures".

- **Edit** a line: the amount (a currency line's total: the newest additions change first)
  and, but for currency, the price with its currency. Converted at the item's own stored
  rates; an item stored without rates takes the rates of now (its first price).
- **Move** it to another run shown on the page (a small menu), **✕** removes it; both can
  be undone from the page's bar.
- **A click on the name** shows the app's item tooltip from the stored copied text.
- **Pictures** come from the icon cache only; "Load N pictures" downloads the missing ones
  on that click through the app's picture queue (the Build page's rules: one at a time, the
  picture pause, the honest User-Agent, stopped by 429 / 503).

Every row has one fixed height, so the block's height never depends on its width: a resize
settles at once. Nothing here runs on a timer.
"""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLineEdit, QMenu, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import loot
from . import kit
from .loot_picture import LootPicture, picture_item, picture_side
from .number_field import NumberField
from .themes import Theme

AMOUNT_W, PRICE_W, RATE_W, VALUE_W = 64, 96, 190, 96
"""Column widths at the body font's 1.0 scale (scaled with the font in apply_theme)."""
GROUP_GAP, BLOCK_GAP = 8, 14
"""The air above a group's heading, and between the blocks (Loot, its buttons, Costs,
the totals), in pixels (v0.55.3)."""
EMPTY = ("No loot logged for this run. Loot mode (the overlay's Loot button) logs items "
         "with Ctrl+Alt+C.")


def _number(field: QLineEdit) -> float | None:
    try:
        value = float(field.text().strip().replace(",", "."))
    except ValueError:
        return None
    return value if value > 0 else None


def _field(width: int, tip: str = "") -> QLineEdit:
    """The app's NumberField (v0.59.0): empty = none, a click selects the number, no
    leading zeros."""
    field = NumberField(None, minimum=0, optional=True, decimals=2, digits=7,
                        wheel="none", width=width, tip=tip)
    kit.font_role(field, "figure")
    return field


class Chips(QWidget):
    """ex / c / div: one on (the price's or cost's currency)."""
    chosen = Signal(str)

    def __init__(self, display: list[tuple[str, str]]):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.names = [name for name, _ in display]
        for i, (name, label) in enumerate(display):
            chip = kit.chip(label, name)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.group.addButton(chip, i)
            row.addWidget(chip)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(lambda i: self.chosen.emit(self.names[i]))

    @property
    def value(self) -> str:
        return self.names[max(0, self.group.checkedId())]

    def set_value(self, name: str | None) -> None:
        if name in self.names:
            self.group.button(self.names.index(name)).setChecked(True)


class CentredElided(kit.Elided):
    """kit.Elided, centred in the line's height (beside the figures)."""

    def paintEvent(self, event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().windowText().color())
        r = self.contentsRect()
        fm = QFontMetricsF(self.font())
        shown = fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, r.width())
        self.setToolTip(self.text() if shown != self.text() else self._tip)
        p.drawText(r, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), shown)
        p.end()

    _tip = ""


class NameLabel(CentredElided):
    """The item's name; a click shows the item tooltip, leaving hides it."""
    clicked = Signal()
    left = Signal()

    def __init__(self, text: str):
        super().__init__(text, "", "body")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.item = None   # what ItemTip.show_for reads from its anchor

    def mousePressEvent(self, event) -> None:   # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        event.accept()

    def leaveEvent(self, event) -> None:   # noqa: N802
        self.left.emit()
        super().leaveEvent(event)


def column_layout(row: QWidget, picture: QWidget, name: QWidget, amount: QWidget,
                  price: QWidget, rate: QWidget, value: QWidget) -> QHBoxLayout:
    """The columns every loot line and the column header share (the same widgets' kinds,
    stretches and spacing, so the header's words sit over the figures): picture, name,
    amount, price, the rate it was valued at, the value."""
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)
    layout.addWidget(picture, 0, Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(name, 3)
    layout.addWidget(amount)
    layout.addWidget(price)
    layout.addSpacing(6)
    layout.addWidget(rate, 2)    # the rate it was valued at, then the value
    layout.addWidget(value)
    return layout


def set_column_widths(row, scale: float, widths: dict) -> None:
    for w, key in ((row.amount, "amount"), (row.price, "price"), (row.value, "value")):
        w.setFixedWidth(widths[key])
    row.rate.setMaximumWidth(round(RATE_W * scale))


class Trail(QWidget):
    """The room the lines' Edit / Move / ✕ take after the Value column, kept free in the
    rows that line up with it (the column header, the costs heading, the totals)."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(0, 0)

    def set_room(self, width: int) -> None:
        self.setFixedSize(width, 0)


class ColumnHeader(QWidget):
    """One quiet line over the items (v0.55.3, the maintainer's request): Amount, Price, Rate,
    Value, each over its figures."""

    def __init__(self):
        super().__init__()
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        self.picture = QWidget()
        self.picture.setFixedSize(16, 1)
        self.name = CentredElided("Item", "muted", "small")
        self.amount = kit.text("Amount", "muted", "small", align=right)
        self.price = kit.text("Price", "muted", "small", align=right)
        self.rate = CentredElided("Rate", "muted", "small")
        self.rate.setMinimumWidth(0)
        self.rate._tip = "The rate each line was valued at, and the exchange hour it is from"
        self.value = kit.text("Value", "muted", "small", align=right)
        self.value.setToolTip("In divine orbs, worked out when the item was added")
        layout = column_layout(self, self.picture, self.name, self.amount, self.price,
                               self.rate, self.value)
        self.trail = Trail()
        layout.addWidget(self.trail)

    def apply_widths(self, scale: float, side: int, widths: dict, trail: int) -> None:
        self.picture.setFixedWidth(side)
        set_column_widths(self, scale, widths)
        self.trail.set_room(trail)


class GroupHeading(QWidget):
    """"Currency · 2 · 18.3 div": a group's name, how many lines and what they are worth
    (v0.55.3)."""

    def __init__(self, kind: str, lines: list):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.title = kit.text(loot.KIND_TITLES[kind], "", "strong")
        layout.addWidget(self.title)
        values = [line.value_div for line in lines if line.value_div is not None]
        parts = [str(len(lines))]
        parts.append(loot.div_text(sum(values)) if values else "no price")
        self.meta = kit.text("· " + " · ".join(parts), "muted", "body")
        self.meta.setToolTip(f"{len(lines)} line{'s' if len(lines) != 1 else ''}; "
                             "the value of those with a price")
        layout.addWidget(self.meta)
        layout.addStretch(1)

    def text(self) -> str:
        return f"{self.title.text()} {self.meta.text()}"


class Money(QWidget):
    """The run's totals as one row of figures: Revenue, Costs (red), Profit (green or
    red), its right edge on the Value column's (v0.55.3)."""

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.parts: dict[str, tuple] = {}
        for i, key in enumerate(("revenue", "costs", "profit")):
            if i:
                layout.addSpacing(14)
            label = kit.text(key.capitalize(), "muted", "label")
            figure = kit.text("", "accent", "figure")
            layout.addWidget(label)
            layout.addWidget(figure)
            self.parts[key] = (label, figure)
        self._text = ""

    def set_totals(self, t: loot.Totals) -> None:
        self._text = loot.totals_text(t)
        shown = {"revenue": (t.loot, "accent", False), "costs": (t.costs or None, "bad", False),
                 "profit": (t.profit, loot.profit_tone(t.profit), True)}
        for key, (value, tone, sign) in shown.items():
            label, figure = self.parts[key]
            visible = value is not None and bool(self._text)
            label.setVisible(visible)
            figure.setVisible(visible)
            if visible:
                figure.setText(loot.div_text(value, sign=sign))
                kit.set_prop(figure, "role", tone)

    def text(self) -> str:
        """'revenue 3.2 div · costs 0.40 div · profit +2.8 div' (as the summaries say it)."""
        return self._text


class TotalsRow(kit.Themed, QWidget):
    """The block's last row: "Load N pictures" on the left, the totals on the right, under
    a hairline."""

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 9, 0, 0)
        layout.setSpacing(10)
        self.load = kit.Link("", "load", "small")
        layout.addWidget(self.load)
        layout.addStretch(1)
        self.money = Money()
        layout.addWidget(self.money)
        self.trail = Trail()
        layout.addWidget(self.trail)

    def apply_theme(self, t: Theme) -> None:
        self.update()

    def paintEvent(self, event) -> None:   # noqa: N802
        from .themes import theme_of
        p = QPainter(self)
        p.fillRect(0, 0, self.width(), 1, QColor(theme_of(self).line))
        p.end()


class LootLine(QWidget):
    """One line: picture, name, amount, price, rate, value, and Edit / Move / ✕ (or the
    edit fields with Save / Cancel)."""

    def __init__(self, detail: "LootDetail", line: loot.Line):
        super().__init__()
        self.detail, self.line = detail, line
        row = line.row
        flow = detail.flow
        labels = flow.labels()
        self.url = ""
        self.picture = LootPicture(16)
        self.name = NameLabel(line.name)
        self.name.setProperty("rarity", (row["rarity"] or "").lower() if row else "")
        self.name.clicked.connect(lambda: detail.page.show_item_tip(self.name, line.row))
        self.name.left.connect(detail.page.hide_item_tip)
        rates = loot.Rates.from_json(row["rates"]) if row is not None else None
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        self.amount = kit.text(loot.amount_text(line.amount), "", "figure", align=right)
        if line.kind == "currency":
            each = line.value_div / line.amount if line.value_div and line.amount else None
            price = f"{loot.div_text(each)} each" if each else ""
            rate = loot.rate_text(rates, row["name"], labels, detail.hour_text)
        else:
            price = loot.price_text(row["price"], row["currency"], labels)
            rate = loot.rate_text(rates, row["currency"], labels, detail.hour_text)
        self.price = kit.text(price or "–", "" if price else "muted", "figure", align=right)
        # v0.55.0: valued at an exchange hour from after the map (added afterwards)
        self.later = bool(rates is not None and rates.hour and detail.run_end
                          and rates.hour > detail.run_end)
        if self.later and rate:
            rate += " · later"
        self.rate = CentredElided(rate or ("no rate" if price else ""), "help", "small")
        self.rate._tip = "The rate it was valued at, and the exchange hour it is from"
        if self.later:
            ended = datetime.fromtimestamp(detail.run_end)
            self.rate._tip = (f"Valued at the exchange hour of {detail.hour_text(rates.hour)}, "
                              f"later than the map (it ended {ended.day} {ended:%b %H:%M}): "
                              "it was added afterwards, at the rates of then.")
        self.rate.setMinimumWidth(0)
        value = loot.div_text(line.value_div) if line.value_div is not None else "no price"
        if line.unpriced and line.value_div is not None:
            value += f" (+{line.unpriced} unpriced)"
        self.value = kit.text(value, "accent" if line.value_div else "muted", "figure",
                              align=right)
        self.value.setToolTip("Worked out when it was added; a later rate never changes it.")
        layout = column_layout(self, self.picture, self.name, self.amount, self.price,
                               self.rate, self.value)

        # editing (hidden until Edit)
        self.amount_field = _field(64, "The amount (a currency: the total on this run)")
        self.price_field = _field(72, "The price of one, in the chosen currency (empty: none)")
        self.chips = Chips(flow.display())
        self.edits = (self.amount_field, self.price_field, self.chips)
        for w in self.edits:
            w.hide()
            layout.addWidget(w)
        self.edit_button = kit.button("Edit", "rowAction", "Change the amount or the price")
        self.move_button = kit.button("Move", "rowAction",
                                      "Move to another run shown on the page")
        self.remove_button = kit.button("✕", "rowAction", "Remove (Undo on the page's bar)")
        self.save = kit.button("Save", "rowAction")
        self.cancel = kit.button("Cancel", "rowAction")
        # Edit / Move / ✕ in one box of a fixed width: the column header and the totals
        # leave the same room after the Value column (v0.55.3), so their figures line up
        self.actions = QWidget()
        acts = QHBoxLayout(self.actions)
        acts.setContentsMargins(4, 0, 0, 0)
        acts.setSpacing(10)
        for b in (self.edit_button, self.move_button, self.remove_button, self.save, self.cancel):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            kit.font_role(b, "small")
        for b in (self.edit_button, self.move_button, self.remove_button):
            acts.addWidget(b)
        layout.addWidget(self.actions)
        layout.addWidget(self.save)
        layout.addWidget(self.cancel)
        self.save.hide()
        self.cancel.hide()
        self.editing = False
        self.edit_button.clicked.connect(self.start_edit)
        self.save.clicked.connect(self.save_edit)
        self.cancel.clicked.connect(lambda: self.end_edit())
        self.move_button.clicked.connect(self._move_menu)
        self.remove_button.clicked.connect(lambda: detail.page.remove_loot(line))
        for f in (self.amount_field, self.price_field):
            f.returnPressed.connect(self.save_edit)

    def apply_widths(self, scale: float, side: int, height: int, widths: dict) -> None:
        """One fixed height for every line: the picture's with a little air (v0.52.1: it
        is 1.5 times the text), the fields of an edit fit in it too; the figures' columns
        as wide as the block's widest figure in them (so no value is cut)."""
        self.setFixedHeight(height)
        for w in (*self.edits[:2], *self.chips.group.buttons()):
            w.setMaximumHeight(min(height, w.sizeHint().height() + 6))
        self.picture.set_side(side)
        set_column_widths(self, scale, widths)

    def start_edit(self) -> None:
        self.amount_field.setText(loot.amount_text(self.line.amount).replace(",", ""))
        row = self.line.row
        other = self.line.kind != "currency"
        if other:
            self.price_field.setText("" if row["price"] is None else
                                     loot.amount_text(round(row["price"], 2)).replace(",", ""))
            self.chips.set_value(row["currency"] or self.chips.names[0])
        for w in (self.amount, self.price, self.rate, self.value, self.actions):
            w.hide()
        self.amount_field.show()
        self.price_field.setVisible(other)
        self.chips.setVisible(other)
        self.save.show()
        self.cancel.show()
        self.editing = True
        self.amount_field.setFocus()

    def end_edit(self) -> None:
        for w in (*self.edits, self.save, self.cancel):
            w.hide()
        for w in (self.amount, self.price, self.rate, self.value, self.actions):
            w.show()
        self.editing = False
        self.detail.page.edit_ended()

    def save_edit(self) -> None:
        amount = _number(self.amount_field)
        if amount is None:
            self.amount_field.setFocus()
            return
        price = _number(self.price_field) if self.line.kind != "currency" else None
        self.detail.page.edit_loot(self.line, amount, price, self.chips.value)

    def _move_menu(self) -> None:
        menu = self.move_menu()
        menu.exec(self.move_button.mapToGlobal(self.move_button.rect().bottomLeft()))
        menu.deleteLater()

    def move_menu(self) -> QMenu:
        """The runs it can go to (those shown on the page), not yet shown."""
        menu = QMenu(self)
        targets = self.detail.page.move_targets(self.detail.run_id)
        if not targets:
            menu.addAction("No other run shown").setEnabled(False)
        for run_id, label in targets:
            menu.addAction(label, lambda r=run_id, l=label: self.detail.page.move_loot(
                self.line, r, l))
        return menu


def _action(text: str, tip: str) -> QPushButton:
    button = QPushButton(text)
    button.setProperty("role", "secondary")
    button.setToolTip(tip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return button


class AddPanel(QWidget):
    """"Add item" (v0.55.0): a field the user pastes an item's text into (Ctrl+V, the
    user's own paste, as on the Build page: nothing here reads the clipboard), or a currency
    picked by name with its amount. A pasted item goes on as a loot mode press would (a
    currency or an item opens the loot window for the amount or a price; a unique is stored
    and priced by one trade search), for this run, at the rates of now."""

    def __init__(self, detail: "LootDetail"):
        super().__init__()
        from .pages.build import PasteField
        from .widgets import SearchDropDown
        self.detail = detail
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self.paste = PasteField()
        self.paste.setToolTip("Paste an item's text here with Ctrl+V (copy it in the game "
                              "or on the trade site first)")
        self.paste.pasted.connect(lambda text: detail.page.add_pasted(detail.run_id, text))
        col.addWidget(self.paste)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(kit.text("or a currency", "muted", "small"))
        self.currency = SearchDropDown()
        self.currency.addItems(detail.flow.currency_names())
        self.currency.setMinimumWidth(200)
        self.amount = _field(70, "How many")
        self.amount.returnPressed.connect(self._add_currency)
        self.add = _action("Add", "Add this currency to the run")
        self.add.setProperty("role", "primary")
        self.add.clicked.connect(self._add_currency)
        row.addWidget(self.currency)
        row.addWidget(self.amount)
        row.addWidget(self.add)
        row.addStretch(1)
        col.addLayout(row)

    def _add_currency(self) -> None:
        self.detail.page.add_currency(self.detail.run_id, self.currency.currentText(),
                                      _number(self.amount))


class CostField(QWidget):
    """'Waystone [ 3 ] c div ≈ 0.01 div' (v0.53.0): saved the moment the number or the
    currency changes; emptied (or 0), the cost is removed. The currency chips are chaos
    and divine (chaos first); a cost stored in another currency shows that one too. A
    chip clicked before a number is typed stays chosen (the page remembers it)."""

    def __init__(self, detail: "LootDetail", kind: str, row):
        super().__init__()
        self.detail, self.kind = detail, kind
        page, run_id = detail.page, detail.run_id
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.title = kit.text(loot.COST_TITLES[kind], "muted", "label",
                              tip=loot.COST_TIPS[kind])
        layout.addWidget(self.title)
        self.field = _field(60, loot.COST_TIPS[kind] + " (empty: no cost)")
        stored = row["currency"] if row is not None else None
        self.chips = Chips(loot.cost_display(detail.flow.display(), stored))
        self.value = kit.text("", "help", "small")
        layout.addWidget(self.field)
        layout.addWidget(self.chips)
        layout.addWidget(self.value, 1)
        if row is not None:
            self.field.setText(loot.amount_text(round(row["amount"], 2)).replace(",", ""))
        self.chips.set_value(stored or page.cost_currency.get((run_id, kind), loot.CHAOS))
        self.show_value(row)
        self.typing = False   # typed into and not left yet: the page waits with updates
        self.field.textEdited.connect(lambda _t: self._save())
        self.field.editingFinished.connect(self._left)
        self.chips.chosen.connect(self._chosen)

    def show_value(self, row) -> None:
        self.value.setText("" if row is None else
                           f"≈ {loot.div_text(row['value_div'])}"
                           if row["value_div"] is not None else "no rate")

    def _chosen(self, name: str) -> None:
        """A currency click: kept whether or not there is a number; with one, saved."""
        self.detail.page.cost_currency[(self.detail.run_id, self.kind)] = name
        if _number(self.field) is not None:
            self._save()

    def _left(self) -> None:
        self.typing = False
        self.detail.page.edit_ended()

    def _save(self) -> None:
        self.typing = True
        self.detail.page.set_cost(self.detail.run_id, self.kind, _number(self.field),
                                  self.chips.value)


class LootDetail(kit.Themed, QWidget):
    """One run's loot block, the table's index widget under the run's row."""

    def __init__(self, page, run):
        super().__init__()
        self.page, self.run = page, run
        self.run_id = int(run["id"])
        app = page.app
        self.flow = app.loot_flow_widget()
        store = app.store
        rows = store.loot(self.run_id)
        costs = store.costs(self.run_id)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        col = QVBoxLayout(self)
        col.setContentsMargins(34, 4, 12, 10)
        col.setSpacing(3)
        self.lines: list[LootLine] = []
        self.costs: dict[str, CostField] = {}
        self.header: ColumnHeader | None = None
        self.saved = kit.text("", "good", "small")   # "Saved" after a cost is stored
        self.costs_total = kit.text("", "bad", "figure",
                                    align=Qt.AlignmentFlag.AlignRight
                                    | Qt.AlignmentFlag.AlignVCenter)
        self.costs_total.setToolTip("What this map cost, in divine orbs")
        self.costs_trail = Trail()
        self.bottom = TotalsRow()
        self.totals = self.bottom.money
        self.load = self.bottom.load
        self.load.linkActivated.connect(lambda _h: self.load_pictures())
        # the run's league areas in full (v0.52.0: no column any more; a tag on the row)
        from .history_view import sub_area_kinds, sub_area_text
        areas = sub_area_text(run) if sub_area_kinds(run) else ""
        self.areas = kit.text(f"League areas: {areas}" if areas else "", "help", "small")
        self.areas.setVisible(bool(areas))
        if areas:
            self.areas.setToolTip("\n".join(
                f"{a['area_name'] or a['area_id']}: {_duration(a['seconds'])}"
                for a in store.sub_areas(self.run_id)))
            col.addWidget(self.areas)
        # ---- Loot: a heading, the column header, the groups, then the two buttons ----
        is_map = run["run_type"] == "map"
        self.loot_heading = kit.Heading("Loot")
        col.addWidget(self.loot_heading)
        groups = loot.lines(rows)
        if rows:
            col.addSpacing(2)
            self.header = ColumnHeader()
            col.addWidget(self.header)
        self.group_headings: dict[str, GroupHeading] = {}
        for kind in loot.KINDS:
            if not groups[kind]:
                continue
            col.addSpacing(GROUP_GAP)          # a little air above each group
            heading = self.group_headings[kind] = GroupHeading(kind, groups[kind])
            col.addWidget(heading)
            for line in groups[kind]:
                widget = LootLine(self, line)
                self.lines.append(widget)
                col.addWidget(widget)
        if not rows:
            col.addWidget(kit.text(EMPTY, "help", "small"))
        self.log_button = self.add_button = self.add_panel = None
        self.note = kit.text("", "help", "small")
        if is_map:   # v0.55.0: loot forgotten, added afterwards; at the Loot block's end
            col.addSpacing(BLOCK_GAP)
            actions = QHBoxLayout()
            actions.setSpacing(8)
            mode = app.loot
            logging = mode.on and mode.run is not None and mode.run.run_id == self.run_id
            self.log_button = _action("Stop logging loot" if logging else
                                      "Log loot to this run",
                                      "Loot mode is on for this run: click to switch it off."
                                      if logging else
                                      "Loot mode for this run: Ctrl+Alt+C in the game logs the "
                                      "hovered item here (not to your last map) until the next "
                                      "map, the game closing, or a click here.")
            self.log_button.clicked.connect(lambda: page.log_loot_to(self.run_id))
            self.add_button = _action("Add item", "Add an item you forgot: paste its text, or "
                                      "pick a currency and its amount. Valued at the rates "
                                      "of now.")
            self.add_button.setCheckable(True)
            self.add_button.toggled.connect(self._show_add)
            actions.addWidget(self.log_button)
            actions.addWidget(self.add_button)
            actions.addWidget(self.note, 1)
            col.addLayout(actions)
            self.add_panel = AddPanel(self)
            self.add_panel.hide()
            col.addSpacing(4)
            col.addWidget(self.add_panel)
        # ---- Costs: a divider, a heading with the costs' total in red, one line each ----
        self.costs_heading = None
        if is_map:
            col.addSpacing(BLOCK_GAP)
            col.addWidget(kit.divider())
            col.addSpacing(BLOCK_GAP - 2)
            caption = QHBoxLayout()
            caption.setSpacing(10)
            self.costs_heading = kit.Heading("Costs")
            caption.addWidget(self.costs_heading, 1)
            caption.addWidget(self.saved)
            caption.addWidget(self.costs_total)
            caption.addWidget(self.costs_trail)
            col.addLayout(caption)
            col.addSpacing(2)
            for kind in loot.COST_KINDS:
                field = self.costs[kind] = CostField(self, kind, costs.get(kind))
                col.addWidget(field)
        # ---- the totals: Revenue, Costs, Profit on the Value column; Load N pictures ----
        col.addSpacing(BLOCK_GAP)
        col.addWidget(self.bottom)
        self._show_totals(rows, costs)
        self._pictures()

    @property
    def run_end(self) -> float | None:
        """When the run ended (a Unix time), None while it can still go on."""
        ended = self.run["ended_at"] if "ended_at" in self.run.keys() else None
        try:
            return datetime.fromisoformat(ended).timestamp() if ended else None
        except ValueError:
            return None

    def say(self, text: str) -> None:
        self.note.setText(text)

    def _show_add(self, on: bool) -> None:
        self.add_panel.setVisible(on)
        if on:
            self.add_panel.paste.setFocus()

    def _show_totals(self, rows, costs) -> None:
        totals = loot.run_totals([r["value_div"] for r in rows],
                                 [c["value_div"] for c in costs.values()])
        self.totals.set_totals(totals)
        self.costs_total.setText(loot.div_text(totals.costs) if totals.costs else "")
        self.bottom.setVisible(bool(rows or costs))

    def costs_saved(self) -> None:
        """A cost was stored: its value, the run's totals and "Saved" in place (the
        block isn't rebuilt, so the field keeps the keyboard)."""
        store = self.page.app.store
        rows, costs = store.loot(self.run_id), store.costs(self.run_id)
        for kind, field in self.costs.items():
            field.show_value(costs.get(kind))
        self._show_totals(rows, costs)
        self.saved.setText("Saved")
        self.saved.setToolTip(f"Saved at {datetime.now():%H:%M:%S}: it stays after a "
                              "restart")

    # ---- pictures: the cache only; "Load N pictures" on its click ----

    def _pictures(self) -> None:
        app = self.page.app
        for w in self.lines:
            try:
                w.url = app.picture_link(picture_item(w.line.row)) if w.line.row else ""
            except (OSError, ValueError):
                w.url = ""
            if w.url:
                w.picture.set_data(app.cached_picture(w.url))
        self._update_load()

    def missing(self) -> list[str]:
        return list(dict.fromkeys(w.url for w in self.lines if w.url and not w.picture.shown))

    def _update_load(self, text: str = "") -> None:
        n = len(self.missing())
        if text:
            self.load.set_link(text, "")
        elif n:
            self.load.set_link(f"Load {n} picture{'s' if n != 1 else ''}", "load")
        else:
            self.load.set_link("")
        self.load.setToolTip("Downloads the missing item pictures, one at a time (only on "
                             "this click)" if n else "")

    def load_pictures(self) -> None:
        urls = self.missing()
        if not urls:
            return
        self.page.pictures.start(self, urls)
        self.page.app.load_pictures(urls, self.page.pictures)
        self._update_load(f"Loading {len(urls)}…")

    def picture_arrived(self, url: str, data) -> None:
        for w in self.lines:
            if w.url == url and data:
                w.picture.set_data(data)
        self._update_load()

    def pictures_stopped(self, text: str) -> None:
        self._update_load(text)

    # ---- look ----

    def hour_text(self, hour: int | None) -> str:
        from datetime import datetime
        return datetime.fromtimestamp(hour).strftime("%d %b %H:%M") if hour else ""

    def apply_theme(self, t: Theme) -> None:
        body, figure = QFontMetricsF(t.font("body")), QFontMetricsF(t.font("figure"))
        scale = max(1.0, body.height() / 17.0)
        side = picture_side(max(body.height(), figure.height()))   # 1.5x the text (v0.52.1)
        height = max(round(max(body.height(), figure.height()) + 10), side + 6)
        widths = {}
        for key, base in (("amount", AMOUNT_W), ("price", PRICE_W), ("value", VALUE_W)):
            widest = max((figure.horizontalAdvance(getattr(w, key).text()) for w in self.lines),
                         default=0.0)
            widths[key] = max(round(base * scale), int(widest + 6.99))
        for w in self.lines:
            w.apply_widths(scale, side, height, widths)
        self._widths = (scale, side, widths)
        self.costs_total.setFixedWidth(widths["value"])
        self._align()
        if self.costs:   # the cost fields in one column: their titles equally wide
            label = QFontMetricsF(t.font("label"))
            title = max(label.horizontalAdvance(f.title.text()) for f in self.costs.values())
            for f in self.costs.values():
                f.title.setFixedWidth(int(title + 4.99))
        self.page.detail_resized(self)

    _widths = None

    def _align(self) -> None:
        """The column header, the costs' total and the totals keep the room the lines'
        Edit / Move / ✕ take, so their figures end on the Value column (the buttons' width
        follows their font, so this runs again when a layout asks)."""
        if self._widths is None:
            return
        scale, side, widths = self._widths
        trail = self.lines[0].actions.sizeHint().width() if self.lines else 0
        if self.header is not None:
            self.header.apply_widths(scale, side, widths, trail)
        self.costs_trail.set_room(trail)
        self.bottom.trail.set_room(trail)

    def event(self, event) -> bool:
        """New fonts (a theme switch) change the block's height without a resize: its row
        is measured again (the height never depends on the width, so this settles)."""
        result = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:
            self._align()
            self.page.detail_resized(self)
        return result

    def sizeHint(self) -> QSize:   # noqa: N802
        self.layout().activate()
        return QSize(super().sizeHint().width(), self.layout().sizeHint().height())


class PictureTarget:
    """The page's side of a "Load N pictures" click (the app's icon queue asks `wants`
    before each download and hands the picture to `set_icon`), like the Build page's."""

    def __init__(self):
        self.detail: LootDetail | None = None
        self.urls: set[str] = set()

    def start(self, detail: LootDetail, urls) -> None:
        self.detail, self.urls = detail, set(urls)

    def wants(self, url: str) -> bool:
        return url in self.urls and self.detail is not None

    def set_icon(self, url: str, data) -> None:
        self.urls.discard(url)
        if self.detail is not None:
            try:
                self.detail.picture_arrived(url, data)
            except RuntimeError:   # the block was rebuilt meanwhile
                self.detail = None

    def stop(self, text: str) -> None:
        """RePoE answered 429 / 503 (or its Retry-After lasts): the rest isn't sent."""
        self.urls.clear()
        if self.detail is not None:
            try:
                self.detail.pictures_stopped(text)
            except RuntimeError:
                self.detail = None


def _duration(seconds: float) -> str:
    from .view_model import format_duration
    return format_duration(seconds)


def tip_anchor(label: NameLabel, row) -> NameLabel:
    """The name label as the anchor ItemTip.show_for reads (`.item`)."""
    label.item = SimpleNamespace(empty=False, name=row["name"], base=row["base_type"] or "",
                                 rarity=row["rarity"] or "Normal")
    return label


def tooltip_view(row):
    """The item tooltip's view from the stored copied text; None if it can't be read."""
    from ..items import ItemParseError, parse_item
    from .item_view import from_copy
    try:
        return from_copy(parse_item(row["item_text"] or ""))
    except ItemParseError:
        return None
