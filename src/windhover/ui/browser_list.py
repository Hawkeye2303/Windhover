"""The Build page's "Browser" tab (v0.74.0): since feature/trade-site-compare (the user's
choice of 2026-12-18) the **history of the items compared from the browser**: each listing
the user clicked the extension's Compare button on, on the trade site. (Before, it held
every listing of the user's own trade searches; the extension now passes listings only when
this app asked for them, browser/inbox.py "Markers".)

In memory only (browser/inbox.py, at most 50, newest first; Clear empties it). Each row:
the item's name, its league and age, the price (converted with the saved exchange
rates, never downloaded here), **Compare** (reopens its build comparison: PoB on this PC)
and ↗ (that listing on the trade site, as everywhere). Hovering shows the item tooltip; a
right-click the same two actions. Nothing here sends a request, reads the clipboard or
sends input to the game.

Speed (v1.0.0.7, review W-1): a browser message used to rebuild all rows on the UI thread
(about 140 ms with 50 listings), also while the list wasn't shown. Now a hidden list only
notes that it is out of date and catches up when it is shown; a shown list keeps the rows
whose listing it already shows (only their age and price texts are worked out again) and
builds only the new ones.
"""
from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QMenu, QScrollArea, QVBoxLayout, QWidget

from . import kit

EMPTY = ("Nothing compared from the browser yet. With the browser extension installed "
         "(Settings → Browser extension), click Compare on a listing on the trade site: "
         "the item shows here, and a click on Compare opens its comparison again.")


class BrowserRow(QFrame):
    def __init__(self, row, league: str, owner: "BrowserList"):
        super().__init__()
        self.setProperty("role", "pickRow")
        self.row, self.owner = row, owner
        listing = row.listing
        grid = QGridLayout(self)
        grid.setContentsMargins(6, 4, 6, 4)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(1)
        name = listing.item_name or listing.item_type or "?"
        if listing.item_name and listing.item_type and listing.item_type not in name:
            name += f" · {listing.item_type}"
        self.name = kit.Wrapped(name, "", "body")
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        price, tip, sub = self.texts(row, league)
        self.price = kit.text(price, "", "figure", align=right)
        self.price.setToolTip(tip)
        self.sub = kit.text(sub, "help", "small")
        self.compare = kit.button("Compare", "link",
                                  tip="Compares it with your build (Path of Building on this "
                                      "PC); sends nothing.")
        self.league = league
        self.compare.clicked.connect(lambda: owner.app.compare_listing(listing))
        self.open = kit.button("↗", "link", tip="Opens this listing on the trade site in your "
                                               "browser (only on this click).")
        self.open.clicked.connect(lambda: owner.app.open_listing(listing))
        if not listing.seller:   # only hidden here (shown without a parent: a flash)
            self.open.hide()
        grid.addWidget(self.name, 0, 0)
        grid.addWidget(self.price, 0, 1)
        grid.addWidget(self.compare, 0, 2)
        grid.addWidget(self.open, 0, 3)
        grid.addWidget(self.sub, 1, 0, 1, 4)
        grid.setColumnStretch(0, 1)

    @staticmethod
    def texts(row, league: str) -> tuple[str, str, str]:
        """The price, its tooltip and the line below (the age changes with the time)."""
        shown = row.value or row.price
        price = shown if not row.value or row.value == row.price else f"{row.value} ({row.price})"
        tip = f"Listed for {row.price}" + (" · in person" if row.in_person else "")
        sub = f"{league} · listed {row.age} ago" if row.age else league
        return price, tip, sub

    def update(self, row) -> None:
        """The same listing again, its texts worked out now (a kept row, v1.0.0.7)."""
        self.row = row
        price, tip, sub = self.texts(row, self.league)
        if self.price.text() != price:
            self.price.setText(price)
        self.price.setToolTip(tip)
        if self.sub.text() != sub:
            self.sub.setText(sub)

    def enterEvent(self, event) -> None:   # noqa: N802
        if self.row.listing.item:
            try:
                self.owner.tooltip().show_item(dict(self.row.listing.item), self)
            except Exception:   # noqa: BLE001  (odd data from the site: no tooltip, review C-1)
                self.owner.hide_tooltip()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802
        self.owner.hide_tooltip()
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:   # noqa: N802
        self.owner.hide_tooltip()
        listing = self.row.listing
        menu = QMenu(self)
        menu.addAction("Compare with build", lambda: self.owner.app.compare_listing(listing))
        if listing.seller:
            menu.addAction("Open on trade site", lambda: self.owner.app.open_listing(listing))
        menu.exec(event.globalPos())
        menu.deleteLater()


class BrowserList(QWidget):
    def __init__(self, app, changed=None):
        super().__init__()
        self.app = app
        self.changed = changed
        """Called after Clear instead of refresh() (the Build page also renames its tab)."""
        self._tooltip = None
        self._shown: dict[tuple[str, int], tuple[str, object, BrowserRow]] = {}
        """The rows on screen by (league, id(listing)); each entry holds the listing, so its
        id can't be reused by another listing while its row exists."""
        self.stale = False
        """A message changed the list while it was hidden: rebuilt when it is shown."""
        self.built = 0
        """Rows built so far (for the tests: a message builds only the new ones)."""
        self.intro = kit.text("Items you compared from the trade site with the browser "
                              "extension's Compare button, newest first. This tool sent "
                              "no request for them.", "help", "small", wrap=True)
        self.count = kit.text("", "muted", "small", wrap=True)
        # 1.0.1.14: the extension the browser runs is older than this tool's (or, its
        # version unknown, once after an update): "Press Reload …"
        self.note = kit.text("", "warn", "small", wrap=True)
        self.note.hide()
        self.clear_button = kit.button("Clear", "quiet",
                                       tip="Empties this list (it is kept in memory only).")
        self.clear_button.clicked.connect(self.clear)
        self.empty = kit.text(EMPTY, "help", "body", wrap=True)
        self.rows_box = QWidget()
        self.rows = QVBoxLayout(self.rows_box)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(2)
        self.rows.addStretch(1)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.rows_box)
        self.scroll.setMinimumHeight(120)
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _v: self.hide_tooltip())
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addWidget(self.intro)
        col.addWidget(self.note)
        col.addWidget(kit.BaselineRow(self.count, self.clear_button, spacing=10, stretch_at=1))
        col.addWidget(self.empty)
        col.addWidget(self.scroll, 1)
        self._rebuild()

    def showEvent(self, event) -> None:   # noqa: N802
        super().showEvent(event)
        if self.stale:
            self._rebuild()
        self.refresh_note()

    def refresh_note(self) -> None:
        """"Press Reload on the extension …" while it applies (shown only on screen)."""
        text = self.app.browser_extension_note(shown=self.isVisible())
        if self.note.text() != text:
            self.note.setText(text)
        self.note.setVisible(bool(text))

    def tooltip(self):
        from .price_window import ItemTooltip
        if self._tooltip is None:
            tip = ItemTooltip(self.app.settings.theme_main)
            tip.icon_source = self.app.request_icon
            tip.bonded_source = lambda: self.app.bonded_active()
            self._tooltip = tip
        key = self.app.settings.theme_main
        if getattr(self._tooltip.window_theme, "key", None) != key:
            self._tooltip.set_theme(key)
        return self._tooltip

    def hide_tooltip(self) -> None:
        if self._tooltip is not None:
            self._tooltip.hide()

    def clear(self) -> None:
        self.app.browser_inbox().clear_history()
        (self.changed or self.refresh)()

    def entries(self) -> list[BrowserRow]:
        return [self.rows.itemAt(i).widget() for i in range(self.rows.count())
                if isinstance(self.rows.itemAt(i).widget(), BrowserRow)]

    def refresh(self) -> None:
        """The list changed: rebuilt now when it is shown, else when it next is."""
        self.hide_tooltip()
        if self.isVisible():
            self._rebuild()
        else:
            self.stale = True

    def _rebuild(self) -> None:
        from .result_view import result_rows
        self.stale = False
        self.hide_tooltip()
        inbox = self.app.browser_inbox()
        history = inbox.history
        now = datetime.now(timezone.utc)
        converters: dict[str, object] = {}
        while self.rows.count() > 1:   # out of the layout; the stretch at the end stays
            self.rows.takeAt(0)
        old, self._shown = self._shown, {}
        shown = unshown = 0
        for league, listing in history:
            if league not in converters:
                converters[league] = self._converter(league)
            key = (league, id(listing))
            kept = old.pop(key, None)
            try:   # one odd listing never empties the list (review C-1, v0.76.7)
                row = result_rows([listing], now, converters[league])[0]
                if kept is not None:
                    widget = kept[2]
                    widget.update(row)
                else:
                    widget = BrowserRow(row, league, self)
                    self.built += 1
            except Exception:   # noqa: BLE001  (counted and said below)
                unshown += 1
                if kept is not None:
                    kept[2].hide()
                    kept[2].deleteLater()
                continue
            self._shown[key] = (league, listing, widget)
            self.rows.insertWidget(shown, widget)
            if kept is None:
                widget.show()
            shown += 1
        for _found, _listing, widget in old.values():   # listings no longer in the list
            widget.hide()
            widget.deleteLater()
        self.empty.setVisible(not history)
        self.scroll.setVisible(bool(history))
        self.clear_button.setVisible(bool(history))
        parts = []
        if history:
            parts.append(f"{shown} item{'s' if shown != 1 else ''} compared")
        if unshown:
            parts.append(f"{unshown} not shown: odd data from the site")
        if skipped := inbox.skipped_text():
            parts.append(skipped)
        self.count.setText(" · ".join(parts))

    def _converter(self, league: str):
        try:
            rates = self.app.price_cache().cached_table(league)
        except Exception:   # noqa: BLE001  (no saved rates: prices as listed)
            rates = None
        try:
            return self.app.upgrade_service().converter(rates)
        except Exception:   # noqa: BLE001
            return None
