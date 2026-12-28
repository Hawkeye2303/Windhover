"""The Runs page's table (v0.34.0, layout "b" of the redesign; docs/ui.md "Runs").

A model and a delegate instead of a widget per cell, so a few thousand runs stay quick:
only the visible rows are painted. Every cell's text sits on one baseline per row whatever
its font (tabular figures beside text); the Time column draws a thin bar (the run's time
against twice the median of the shown runs of its type, v0.34.4; a longer run fills the bar
and gets a small arrow: "longer than the bar"); a selected row gets one light tint, nothing
else. Group rows ("This session", "Earlier runs", and a day row per day of earlier runs) span
the table and can't be selected. The column heads are painted with the cells' own padding and
alignment (`RunHeader`), so they line up with their columns in every theme.

Money (v0.52.0, the maintainer's request): Revenue, Costs and Profit in div (costs in the theme's
`bad`, profit `good` or `bad` by its sign; empty for a run without loot or costs). The
League areas column is gone from the Runs page: a run with league areas gets a small tag
after its name ("Abyss", the time in the name's tooltip); the rebuild preview still shows
the column (it holds its corrections) and hides the money columns.
"""
from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QStyle, QStyledItemDelegate, QTableView,
)

from . import kit, live_resize
from .themes import Theme, theme_of

COLUMNS = ("Start", "Map or run", "Type", "Level", "Time", "Deaths", "Revenue", "Costs",
           "Profit", "League areas", "League")
(START, NAME, TYPE, LEVEL, TIME, DEATHS, REVENUE, COSTS, PROFIT, AREAS,
 LEAGUE) = range(len(COLUMNS))
MONEY = (REVENUE, COSTS, PROFIT)
RIGHT = {LEVEL, DEATHS, *MONEY}
FIGURES = {START, LEVEL, TIME, DEATHS, *MONEY}
REVENUE_TIP = ("What the run's loot was worth, in div: the values stored when each item was "
               "added (loot mode). Click the run for its loot.")
COSTS_TIP = "The map's waystone, tablets and other costs, in div. Click the run to set them."
PROFIT_TIP = "Revenue minus costs, in div."
MONEY_TIPS = {REVENUE: REVENUE_TIP, COSTS: COSTS_TIP, PROFIT: PROFIT_TIP}
STRETCH = NAME
TAG_GAP = 8       # between a name and its league areas tag
TAG_PAD = 6       # inside the tag, left and right
BAR = 64          # the time bar's width (its arrow included)
ARROW = 7         # the arrow of a run longer than the bar
PAD = 10          # cell padding left and right
NARROW_PAD = 6    # in a narrow window (v0.52.0)
RUN_ID = Qt.ItemDataRole.UserRole


@dataclass
class Row:
    """One table row: a run (cells, a tone per cell: '', 'muted', 'bad', 'good') or a group
    heading (title and a short summary)."""
    cells: tuple = ()
    tones: tuple = ()
    run_id: int | None = None
    fraction: float = 0.0          # the run's time against its bar's scale (over 1: longer)
    live: bool = False
    title: str = ""
    summary: str = ""
    day: bool = False              # a day row under "Earlier runs" (a lighter heading)
    extra: dict = field(default_factory=dict)
    detail: int | None = None
    """The run whose loot this row holds (v0.51.4: the page puts a widget in it)."""
    height: int = 0
    """A detail row's height (its widget's)."""

    @property
    def group(self) -> bool:
        return bool(self.title)

    @property
    def spanned(self) -> bool:
        """A group heading or a detail row: one cell over the whole width."""
        return self.group or self.detail is not None


class RunModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[Row] = []

    def set_rows(self, rows: list[Row]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:   # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:   # noqa: N802
        return 0 if parent.isValid() else len(COLUMNS)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            if row.spanned:
                return row.title if index.column() == 0 else ""
            return row.cells[index.column()]
        if role == RUN_ID:
            return row.run_id
        if role == Qt.ItemDataRole.ToolTipRole and not row.spanned:
            if index.column() == LEAGUE:
                return LEAGUE_TIP
            if index.column() in MONEY:
                return row.extra.get("money_tip")
            if index.column() == NAME:
                return row.extra.get("tip")
            if index.column() == TIME:
                return row.extra.get("bar_tip")
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        if self.rows[index.row()].spanned:
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        if role == Qt.ItemDataRole.ToolTipRole and section == LEAGUE:
            return LEAGUE_TIP
        if role == Qt.ItemDataRole.ToolTipRole and section in MONEY_TIPS:
            return MONEY_TIPS[section]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            right = section in RIGHT or section == TIME
            return int((Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
                       | Qt.AlignmentFlag.AlignVCenter)
        return None


LEAGUE_TIP = ("The league the run was tagged with. A wrong one? Right-click the run, or "
              "several selected runs (Ctrl/Shift+click), and choose Set league.")
"""On the League column's head and cells (v0.37.5: "Set league…" moved from the bottom bar
into the right-click menu)."""


class RunDelegate(QStyledItemDelegate):
    def __init__(self, table: "RunTable"):
        super().__init__(table)
        self.table = table

    def _colour(self, t: Theme, tone: str) -> QColor:
        return QColor({"muted": t.muted, "bad": t.bad, "good": t.good,
                       "accent": t.accent_hi}.get(tone, t.text))

    def paint(self, p: QPainter, option, index) -> None:
        t = theme_of(self.table)
        row = self.table.model().rows[index.row()]
        r = QRectF(option.rect)
        p.save()
        if row.group:
            self._paint_group(p, t, row, r)
            p.restore()
            return
        if row.detail is not None:   # under its run: a faint well with the accent at its left
            p.fillRect(r, kit._with_alpha(t.text, 0.025))
            p.fillRect(QRectF(r.left() + PAD, r.top(), 2, r.height() - 6),
                       kit._with_alpha(t.accent, 0.6))
            p.restore()
            return
        if option.state & QStyle.StateFlag.State_Selected:
            p.fillRect(r, kit._with_alpha(t.accent, 0.13))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(r, kit._with_alpha(t.text, 0.035))
        c = index.column()
        text = row.cells[c]
        font = t.font("figure" if c in FIGURES else "body")
        body = QFontMetricsF(t.font("body"))
        base = r.top() + (r.height() + body.ascent() - body.descent()) / 2
        fm = QFontMetricsF(font)
        p.setFont(font)
        p.setPen(self._colour(t, row.tones[c]))
        pad, bar = self.table.pad, self.table.bar
        cell = r.adjusted(pad, 0, -pad, 0)
        if c == TIME:
            room = max(0.0, cell.width() - (bar + 10 if bar else 0))
            shown = fm.elidedText(text, Qt.TextElideMode.ElideRight, room)
            p.drawText(QPointF(cell.left() + room - fm.horizontalAdvance(shown), base), shown)
            if bar:
                self._paint_bar(p, t, row, QRectF(cell.right() - bar, r.center().y() - 2,
                                                  bar, 4))
        elif c == NAME and row.extra.get("tag"):
            self._paint_name_with_tag(p, t, row, text, cell, base, fm)
        else:
            shown = fm.elidedText(text, Qt.TextElideMode.ElideRight, cell.width())
            x = cell.right() - fm.horizontalAdvance(shown) if c in RIGHT else cell.left()
            p.drawText(QPointF(x, base), shown)
        p.restore()

    def _paint_name_with_tag(self, p: QPainter, t: Theme, row: Row, text: str, cell: QRectF,
                             base: float, fm: QFontMetricsF) -> None:
        """The run's name, then its league areas as a small tag ("Abyss"); the name gives
        way first, the tag is cut only when the column is narrower than the tag itself."""
        tag = row.extra["tag"]
        small = t.font("small")
        fs = QFontMetricsF(small)
        tag_w = min(fs.horizontalAdvance(tag) + 2 * TAG_PAD, cell.width())
        name_room = max(0.0, cell.width() - tag_w - TAG_GAP)
        shown = fm.elidedText(text, Qt.TextElideMode.ElideRight, name_room)
        p.drawText(QPointF(cell.left(), base), shown)
        x = cell.left() + (fm.horizontalAdvance(shown) + TAG_GAP if shown else 0)
        h = fs.height() + 2
        box = QRectF(x, cell.center().y() - h / 2, tag_w, h)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(t.line))
        p.setBrush(kit._with_alpha(t.accent, 0.08))
        p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        p.setFont(small)
        p.setPen(QColor(t.muted))
        label = fs.elidedText(tag, Qt.TextElideMode.ElideRight, tag_w - 2 * TAG_PAD)
        p.drawText(QPointF(box.left() + TAG_PAD,
                           box.top() + (h + fs.ascent() - fs.descent()) / 2), label)

    @staticmethod
    def name_width(t: Theme, row: Row) -> float:
        """The name's text and its tag, as the column needs them."""
        width = QFontMetricsF(t.font("body")).horizontalAdvance(row.cells[NAME])
        if row.extra.get("tag"):
            width += (TAG_GAP + 2 * TAG_PAD
                      + QFontMetricsF(t.font("small")).horizontalAdvance(row.extra["tag"]))
        return width

    def _paint_bar(self, p: QPainter, t: Theme, row: Row, r: QRectF) -> None:
        """The run's share of its bar; longer than the bar: full, ending in an arrow."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        over = row.fraction > 1.0
        track = r.adjusted(0, 0, -ARROW, 0)
        p.setBrush(kit._with_alpha(t.text, 0.08))
        p.drawRoundedRect(track, 2, 2)
        colour = QColor(t.good if row.live else t.series)
        p.setBrush(colour)
        fill = QRectF(track.left(), track.top(),
                      max(3.0, track.width() * min(1.0, row.fraction)), track.height())
        p.drawRoundedRect(fill, 2, 2)
        if over:   # an arrow past the bar's end
            x, y = track.right() + 1.5, r.center().y()
            p.drawPolygon([QPointF(x, y - 4), QPointF(x + ARROW - 1.5, y), QPointF(x, y + 4)])

    def _paint_group(self, p: QPainter, t: Theme, row: Row, r: QRectF) -> None:
        """The heading in the theme's heading font, its summary beside it on the same
        baseline, near the row's bottom."""
        if row.day:
            self._paint_day(p, t, row, r)
            return
        head, small = t.font("heading"), t.font("small")
        fh, fs = QFontMetricsF(head), QFontMetricsF(small)
        base = r.bottom() - 9 - fh.descent()
        x = r.left() + PAD
        title = row.title.upper() if t.heading in ("caps", "engraved") else row.title
        if t.heading == "engraved":
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            c = QPointF(x + 4, base - fh.ascent() * 0.38)
            p.drawPolygon([c + QPointF(0, -3.2), c + QPointF(3.2, 0), c + QPointF(0, 3.2),
                           c + QPointF(-3.2, 0)])
            x += 14
        p.setFont(head)
        p.setPen(QColor(t.accent_hi if t.heading == "engraved" else t.muted))
        p.drawText(QPointF(x, base), title)
        x += fh.horizontalAdvance(title) + 14
        self._paint_summary(p, t, row, x, base, r.right() - PAD)
        p.setPen(QColor(t.line))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))

    def _paint_day(self, p: QPainter, t: Theme, row: Row, r: QRectF) -> None:
        """A day of earlier runs: its date in the strong font, the summary beside it."""
        strong, small = t.font("strong"), t.font("small")
        fh, fs = QFontMetricsF(strong), QFontMetricsF(small)
        base = r.bottom() - 7 - fh.descent()
        x = r.left() + PAD
        p.setFont(strong)
        p.setPen(QColor(t.muted))
        p.drawText(QPointF(x, base), row.title)
        x += fh.horizontalAdvance(row.title) + 12
        self._paint_summary(p, t, row, x, base, r.right() - PAD)

    def _paint_summary(self, p: QPainter, t: Theme, row: Row, x: float, base: float,
                       right: float) -> None:
        """A heading's summary in `help`, then its money parts (v0.52.0): revenue, costs
        in `bad`, profit `good` or `bad`, each with " · " before it; cut at the right."""
        small = t.font("small")
        fs = QFontMetricsF(small)
        p.setFont(small)
        parts = [(row.summary, "help")] + [(" · " + text, tone)
                                          for text, tone in row.extra.get("money", ())]
        for text, tone in parts:
            room = right - x
            if room <= 0:
                break
            shown = fs.elidedText(text, Qt.TextElideMode.ElideRight, room)
            p.setPen(QColor({"help": t.help, "bad": t.bad, "good": t.good,
                             "muted": t.muted}.get(tone, t.text)))
            p.drawText(QPointF(x, base), shown)
            if shown != text:
                break
            x += fs.horizontalAdvance(text)

    def sizeHint(self, option, index) -> QSize:   # noqa: N802
        return QSize(0, self.table.row_height)


class RunHeader(QHeaderView):
    """The column heads, painted like the cells: the same padding, numbers' heads
    right-aligned over their digits (Time over the time, not over its bar)."""

    def __init__(self, table: "RunTable"):
        super().__init__(Qt.Orientation.Horizontal, table)
        self.table = table

    def paintSection(self, p: QPainter, rect, logical: int) -> None:   # noqa: N802
        t = theme_of(self.table)
        r = QRectF(rect)
        p.save()
        p.setPen(QColor(t.line))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right() + 1, r.bottom() - 0.5))
        font = t.font("label")
        fm = QFontMetricsF(font)
        p.setFont(font)
        p.setPen(QColor(t.muted))
        pad, bar = self.table.pad, self.table.bar
        cell = r.adjusted(pad, 0, -pad, 0)
        text = fm.elidedText(COLUMNS[logical], Qt.TextElideMode.ElideRight, cell.width())
        base = r.top() + (r.height() + fm.ascent() - fm.descent()) / 2
        if logical == TIME:
            right = cell.right() - (bar + 10 if bar else 0)
            x = right - fm.horizontalAdvance(text)
        elif logical in RIGHT:
            x = cell.right() - fm.horizontalAdvance(text)
        else:
            x = cell.left()
        p.drawText(QPointF(x, base), text)
        p.restore()


class RunTable(kit.Themed, QTableView):
    """The table: rows from RunModel, painted by RunDelegate; columns fitted to their text
    once per load (never continuously), the name takes the spare width (v0.52.0)."""

    def __init__(self):
        super().__init__()
        self.setProperty("role", "runs")
        self.setModel(RunModel(self))
        self.setItemDelegate(RunDelegate(self))
        self.setHorizontalHeader(RunHeader(self))
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setWordWrap(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setCornerButtonEnabled(False)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionsClickable(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(STRETCH, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(30)
        self.pad, self.bar = PAD, BAR   # smaller in a narrow window (fit)
        self.narrow_hidden: set[int] = set()
        """Columns fit() left out because the window is too narrow (v0.79.19)."""
        self.row_height = 30
        self.group_height = 40
        self.day_height = 34

    def model(self) -> RunModel:   # typed
        return super().model()

    def apply_theme(self, t: Theme) -> None:
        body = QFontMetricsF(t.font("body"))
        self.row_height = round(body.height() + 12)
        self.group_height = round(QFontMetricsF(t.font("heading")).height() + 24)
        self.day_height = round(QFontMetricsF(t.font("strong")).height() + 16)
        self.verticalHeader().setDefaultSectionSize(self.row_height)
        self.horizontalHeader().setFont(t.font("label"))
        # the heads' own height (the style sheet's padding would clip them otherwise)
        self.horizontalHeader().setFixedHeight(round(QFontMetricsF(t.font("label")).height()
                                                     + 14))
        self._heights()
        self.fit()

    def set_rows(self, rows: list[Row]) -> None:
        self.clearSpans()
        self.model().set_rows(rows)
        self._heights()
        self.fit()

    def row_height_of(self, i: int) -> int:
        """What row i's content calls for: a run's line, a heading, a loot block."""
        row = self.model().rows[i]
        if row.group:
            height = self.day_height if row.day else self.group_height
            return height if i else height - 12
        if row.detail is not None:
            return max(1, row.height)
        return self.row_height

    def _heights(self) -> None:
        """Every row's height from its content, every time (v0.51.8): the vertical header
        keeps a row's size through a model reset, so a closed run's loot block left its
        height on whatever row took its place."""
        n = len(COLUMNS)
        self.verticalHeader().setDefaultSectionSize(self.row_height)
        for i, row in enumerate(self.model().rows):
            if row.spanned:
                self.setSpan(i, 0, 1, n)
            if self.rowHeight(i) != self.row_height_of(i):
                self.setRowHeight(i, self.row_height_of(i))

    def fit(self) -> None:
        """Each column as wide as its widest text in its own font, the head too."""
        t = theme_of(self)
        body, fig = QFontMetricsF(t.font("body")), QFontMetricsF(t.font("figure"))
        head = QFontMetricsF(t.font("label"))
        header = self.horizontalHeader()
        rows = [r for r in self.model().rows if not r.spanned]
        cells = {c: max((fig if c in FIGURES else body).horizontalAdvance(r.cells[c])
                        for r in rows) if rows else 0.0
                 for c in range(len(COLUMNS)) if c != STRETCH
                 and (not self.isColumnHidden(c) or c in self.narrow_hidden)}

        def widths_for(pad: int, bar: int, drop=()) -> dict[int, int]:
            out = {}
            for c, widest in cells.items():
                if c in drop:
                    continue
                if c == TIME and bar:
                    widest += bar + 10
                out[c] = int(max(widest, head.horizontalAdvance(COLUMNS[c])) + 2 * pad + 2.99)
            return out

        # a narrow window (v0.52.0): the name keeps room for about 14 characters; first
        # the league gives way (elided, its tooltip has it; never below its head), then
        # the time bar is left out (the time stays), then the cells' padding shrinks, and
        # last (v0.79.19: Gold's sidebar at the minimum window size) Revenue and Costs are
        # left out: Profit stays, and the opened run shows both
        room = self.viewport().width() or self.width()
        name_min = int(body.averageCharWidth() * 14 + 2 * PAD)
        drop: tuple = ()
        for pad, bar, drop in ((PAD, BAR, ()), (PAD, 0, ()), (NARROW_PAD, 0, ()),
                               (NARROW_PAD, 0, (REVENUE, COSTS))):
            widths = widths_for(pad, bar, drop)
            over = sum(widths.values()) + name_min - room
            if over > 0 and LEAGUE in widths:
                floor = int(head.horizontalAdvance(COLUMNS[LEAGUE]) + 2 * pad + 3)
                widths[LEAGUE] = max(floor, widths[LEAGUE] - over)
                over = sum(widths.values()) + name_min - room
            if over <= 0:
                break
        changed = (pad, bar) != (self.pad, self.bar)
        self.pad, self.bar = pad, bar
        dropped = {c for c in drop if c in cells}
        for c in (self.narrow_hidden | dropped):
            if (c in dropped) != self.isColumnHidden(c):
                self.setColumnHidden(c, c in dropped)
        self.narrow_hidden = dropped
        for c, width in widths.items():
            if header.sectionSize(c) != width:
                header.resizeSection(c, width)
        if changed:
            self.viewport().update()
            header.viewport().update()

    def resizeEvent(self, event) -> None:   # noqa: N802
        """Columns fitted again for the new width (on a resize only, never on a timer)."""
        header = self.horizontalHeader()
        # While the window's edge is dragged (1.0.17.2) Qt would hear of the columns' new
        # widths, wait for a 0 ms timer and paint the whole table a second time on every step:
        # its places are worked out here instead, before the paint.
        drag = live_resize.live(self) is not None
        blocked = header.blockSignals(drag or header.signalsBlocked())
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.fit()
        if drag:
            self.updateGeometries()
        header.blockSignals(blocked)

    def run_id(self, row: int) -> int | None:
        return self.model().rows[row].run_id

    def set_detail(self, row: int, widget) -> None:
        """A run's loot block in its detail row (spanning the table)."""
        self.setIndexWidget(self.model().index(row, 0), widget)
        self.model().rows[row].height = widget.sizeHint().height()
        self.setRowHeight(row, max(1, self.model().rows[row].height))

    def refit_detail(self, row: int) -> None:
        widget = self.indexWidget(self.model().index(row, 0))
        if widget is not None:
            self.model().rows[row].height = widget.sizeHint().height()
            self.setRowHeight(row, max(1, self.model().rows[row].height))

    def text(self, row: int, column: int) -> str:
        return self.model().data(self.model().index(row, column)) or ""
