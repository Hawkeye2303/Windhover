"""Runs page (v0.34.0, layout "b" of the redesign; docs/ui.md "Runs").

This session's runs; earlier runs only on request, a few at a time. Each click is one small
query (Lightweight rules); nothing loads in the background. The league (top right) and the
run type (chips with their counts) apply to everything shown. Selected runs can be moved to
another league to fix a wrong tag (right-click: "Set league", v0.37.5). The table is a model with a painting
delegate (ui/run_table.py), so thousands of loaded runs stay quick. The small menu (⋯) beside
the league ("More") holds "Rebuild from Client.txt" (v0.49.0, ui/pages/runs_rebuild.py), which takes
the table's place until "Back to runs".

Loot (v0.51.4, docs/loot.md): Revenue, Costs and Profit columns (v0.52.0; in div, from the
values stored when each item and cost was added); the revenue, costs and profit of this
session, of each day of earlier runs and of everything in the chosen league and type; a
click on a run shows its loot under it (ui/loot_detail.py: edit, move, remove with Undo,
the item tooltip, the map's costs, its league areas, "Load N pictures"). Runs without loot
or costs show nothing, not zero. A run's league areas are a small tag after its name.

Updates by itself (v0.51.9, the maintainer's request): when a run starts, ends or changes (live
tracking's own events), gets loot or costs, or is caught up, the app calls `runs_changed`;
while the page is shown it is read again at once, keeping the runs that are open, the
selection and the scroll position (the run at the top stays where it was). An edit in
progress is never thrown away: the update waits until it ends. No polling, no timer.
"""
from datetime import datetime
from statistics import median

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QPoint, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QMenu, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from ... import loot
from .. import kit
from ..history_view import (
    NO_LEAGUE, Role, arrange_runs, stored_run_seconds, sub_area_kinds, sub_area_text)
from ..view_model import FOLLOW_UP_LABEL, format_duration, type_label
from ..run_table import (
    AREAS, COSTS, DEATHS, LEAGUE, LEVEL, MONEY, NAME, PROFIT, REVENUE, START, TIME, TYPE, COLUMNS,
    Row,
    RunTable,
)
from ..widgets import DropDown, FlowLayout
from .common import page_column
from .runs_rebuild import RebuildPanel

LOAD_STEP = 10
LOAD_MAX = 500
ALL_LEAGUES = "All leagues"
SESSION_GROUP = "This session"
EARLIER_GROUP = "Earlier runs"
BAR_SCALE = 2.0
"""A run's time bar is full at this many times the median of the shown runs of its type
(v0.34.4: the longest run made every other bar tiny); a longer run gets an arrow."""


def bar_scales(runs, pause: bool = True) -> dict:
    """Per run type: the time a full bar stands for (BAR_SCALE x the median)."""
    times: dict = {}
    for run in runs:
        times.setdefault(run["run_type"], []).append(_seconds(run, pause))
    return {kind: max(1.0, BAR_SCALE * median(values)) for kind, values in times.items()}


def day_label(day, today=None) -> str:
    """'Friday 20 November' (the year too when it isn't this year)."""
    today = today or datetime.now().date()
    text = f"{day:%A} {day.day} {day:%B}"
    return text + f" {day.year}" if day.year != today.year else text


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _seconds(run, pause: bool = True) -> float:
    """A stored run's time as shown (v0.79.18: the map timer's pause switch)."""
    return stored_run_seconds(run, pause)


class TypeChips(QWidget):
    """One chip per run type with its count in the chosen league; exactly one is on."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.flow = FlowLayout(self, spacing=8, line_spacing=8)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idClicked.connect(lambda _i: self.changed.emit())
        self.keys: list = []
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def set_types(self, types: list[tuple], current) -> None:
        """types: (key, label) with key None for all."""
        for b in self.group.buttons():
            self.group.removeButton(b)
            self.flow.removeWidget(b)
            b.hide()
            b.deleteLater()
        self.keys = [k for k, _ in types]
        for i, (key, label) in enumerate(types):
            chip = kit.chip(label)
            chip.setCheckable(True)
            self.group.addButton(chip, i)
            self.flow.addWidget(chip)
            chip.show()
        index = self.keys.index(current) if current in self.keys else 0
        self.group.button(index).setChecked(True)
        self.flow.invalidate()
        self.updateGeometry()

    def value(self):
        i = self.group.checkedId()
        return self.keys[i] if 0 <= i < len(self.keys) else None

    def labels(self) -> list[str]:
        return [self.group.button(i).text() for i in range(len(self.keys))]

    def choose(self, key) -> None:
        """As a click on that chip."""
        self.group.button(self.keys.index(key)).click()

    def hasHeightForWidth(self) -> bool:   # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:   # noqa: N802
        return self.flow.heightForWidth(width)


class MoneyLine(kit.Themed, QWidget):
    """'Standard: revenue 3.2 div · costs 0.40 div · profit +2.8 div · 4 runs with loot or
    costs' (v0.52.0): the costs in the theme's bad, the profit good or bad. Painted on one
    line and cut with "…" at the right (its tooltip has it all), so it never makes the page
    wider."""

    def __init__(self):
        super().__init__()
        self.where = ""
        self.parts: list[tuple[str, str]] = []
        self.runs = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_parts(self, where: str, parts: list[tuple[str, str]], runs: str) -> None:
        self.where, self.parts, self.runs = where, list(parts), runs
        self.setToolTip(self.text())
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return (f"{self.where} " + " · ".join(t for t, _ in self.parts)
                + (f" · {self.runs}" if self.runs else ""))

    def tones(self) -> list[str]:
        return [tone for _t, tone in self.parts]

    def apply_theme(self, t) -> None:
        self.setFixedHeight(int(QFontMetricsF(t.font("strong")).height() + 4))
        self.update()

    def sizeHint(self) -> QSize:   # noqa: N802
        return QSize(0, self.height())

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return QSize(0, self.height())

    def paintEvent(self, event) -> None:   # noqa: N802
        t = self.theme
        strong, small = t.font("strong"), t.font("small")
        fm, fs = QFontMetricsF(strong), QFontMetricsF(small)
        p = QPainter(self)
        base = (self.height() + fm.ascent() - fm.descent()) / 2
        x, right = 0.0, float(self.width())
        colours = {"": t.text, "bad": t.bad, "good": t.good, "muted": t.muted,
                   "accent": t.accent_hi}
        pieces = [(self.where + " ", "accent", strong, fm)]
        for i, (text, tone) in enumerate(self.parts):
            pieces.append(((" · " if i else "") + text, tone, strong, fm))
        if self.runs:
            pieces.append(("  ·  " + self.runs, "muted", small, fs))
        for text, tone, font, metrics in pieces:
            room = right - x
            if room <= 0:
                break
            shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room)
            p.setFont(font)
            p.setPen(QColor(colours.get(tone, t.text)))
            p.drawText(QPointF(x, base), shown)
            if shown != text:
                break
            x += metrics.horizontalAdvance(text)
        p.end()


class RunsPage(QWidget):
    live = False

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.league_filter = DropDown()
        self.league_filter.setMinimumWidth(200)
        self.league_filter.currentIndexChanged.connect(lambda _: self._league_changed())
        self.header = kit.PageHeader("Runs")
        self.more = kit.button("More ▾", tip="Rebuild from Client.txt")
        self.more.clicked.connect(self._show_more_menu)
        league = kit.BaselineRow(kit.text("League", "muted", "label"), self.league_filter,
                                 self.more, spacing=10)
        self.league_row = league
        self.header.add_right(league)
        self.types = TypeChips()
        self.types.changed.connect(self.reload)

        self.table = RunTable()
        self.table.setColumnHidden(AREAS, True)   # a tag after the name (v0.52.0)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._selection_changed())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.clicked.connect(self._row_clicked)
        self.no_runs = kit.text("", "muted", "body", wrap=True)
        self.no_runs.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # the bar under the table: load earlier runs; the selection (Set league: right-click)
        self.load_step = kit.button(f"Load {LOAD_STEP} earlier")
        self.load_step.clicked.connect(lambda: self.load_earlier(LOAD_STEP))
        self.amount = QSpinBox(minimum=1, maximum=LOAD_MAX, value=50)
        kit.font_role(self.amount, "figure")
        self.amount.setFixedWidth(76)
        self.load_amount = kit.button("Load")
        self.load_amount.clicked.connect(lambda: self.load_earlier(self.amount.value()))
        self.earlier_line = kit.text("", "help", "small")
        self.selected_text = kit.text("", "accent", "strong")
        self.clear_button = kit.button("Clear", "quiet",
                                       tip="Ctrl/Shift+click selects several; right-click "
                                           "them to set their league")
        self.clear_button.clicked.connect(lambda: self.table.clearSelection())
        bar = kit.BaselineRow(self.load_step, kit.text("or", "muted"), self.amount,
                              self.load_amount, spacing=10)
        bar.add(self.earlier_line, 1)
        # the last loot change, with Undo (v0.51.4)
        self.undo_text = kit.text("", "accent", "small")
        self.undo_button = kit.button("Undo", "quiet", tip="Put it back as it was")
        self.undo_button.clicked.connect(self.undo_loot)
        bar.add(self.undo_text)
        bar.add(self.undo_button)
        bar.add(self.selected_text)
        bar.add(self.clear_button)
        self.bar = bar
        self.earlier_line.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        inner = QVBoxLayout()
        inner.setSpacing(10)
        inner.addWidget(self.table, 1)
        inner.addWidget(self.no_runs, 1)
        inner.addWidget(kit.divider())
        inner.addWidget(bar)
        self.table_panel = kit.Panel(inner)

        self.rebuild = RebuildPanel(app)
        self.rebuild.back.connect(lambda: self.show_rebuild(False))
        self.rebuild.applied.connect(self._rebuild_applied)
        self.rebuild.hide()
        self._rebuild_changed = False

        # the start's catch-up note (v0.50.0): what it did, Details, Undo, ✕
        self.catch_up_text = kit.text("", "accent", "body", wrap=True)
        self.catch_up_text.setSizePolicy(QSizePolicy.Policy.Ignored,
                                         QSizePolicy.Policy.Preferred)
        self.catch_up_details = kit.button("Details")
        self.catch_up_details.clicked.connect(self.show_catch_up_details)
        self.catch_up_undo = kit.button("Undo", tip="Put the database back as it was before "
                                        "the catch-up (runs played since the app started "
                                        "are kept)")
        self.catch_up_undo.clicked.connect(self.undo_catch_up)
        self.catch_up_close = kit.button("✕", "quiet", tip="Hide this note")
        self.catch_up_close.clicked.connect(lambda: self.app.close_catch_up_note("page"))
        note = kit.hbox(spacing=10)
        note.addWidget(self.catch_up_text, 1)
        for button in (self.catch_up_details, self.catch_up_undo, self.catch_up_close):
            note.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.catch_up_note = kit.Panel(note)
        self.catch_up_note.hide()

        layout = page_column(self, self.header)
        layout.addWidget(self.catch_up_note)
        layout.addWidget(self.types)
        # revenue, costs, profit in the chosen league and type (v0.51.4; hidden without)
        self.loot_line = MoneyLine()
        self.loot_line.hide()
        layout.addWidget(self.loot_line)
        layout.addSpacing(6)
        layout.addWidget(self.table_panel, 1)
        layout.addWidget(self.rebuild, 1)

        self._session_id: int | None = None
        self._session = []    # this session's rows, newest first
        self._earlier = []    # earlier rows loaded so far, newest first
        self._no_more = False
        self.divider_row: int | None = None   # table row of the "Earlier runs" group
        self.day_rows: list[int] = []         # table rows of the day headings under it
        self.session_summary = ""
        self._league_chosen = False   # the league filter starts at the current league
        # loot (v0.51.4)
        self.expanded: set[int] = set()   # runs whose loot is shown under them
        self._loot: dict = {}             # run id -> (loot, items, unpriced, costs)
        self.details: dict = {}           # run id -> its LootDetail while shown
        self.undo: tuple | None = None    # (text, put back)
        self.tip = None                   # the item tooltip (built on the first click)
        from ..loot_detail import PictureTarget
        self.pictures = PictureTarget()
        self._stale = False   # an update waits for an edit to end (v0.51.9)
        self.cost_currency: dict[tuple[int, str], str] = {}
        """A cost's chosen currency, also before a number is typed (v0.53.0)."""
        self._show_undo()
        self._selection_changed()

    # ---- the small menu: Rebuild from Client.txt (v0.49.0) ----
    def more_menu(self) -> QMenu:
        """The More menu, not yet shown. Rebuild sits here, not on the page, so it can't be
        started by accident."""
        menu = QMenu(self)
        action = menu.addAction("Rebuild from Client.txt…", lambda: self.show_rebuild(True))
        action.setToolTip("Read part of Client.txt again and add runs the app missed")
        return menu

    def more_menu_position(self, menu: QMenu) -> QPoint:
        """Under the button, its right edge on the button's: it opens into the window."""
        return self.more.mapToGlobal(QPoint(self.more.width() - menu.sizeHint().width(),
                                            self.more.height() + 2))

    def _show_more_menu(self) -> None:
        menu = self.more_menu()
        menu.exec(self.more_menu_position(menu))
        menu.deleteLater()

    @property
    def rebuilding(self) -> bool:
        return self.rebuild.isVisibleTo(self)

    def show_rebuild(self, on: bool) -> None:
        """The rebuild panel in the table's place (on), or the runs again."""
        self.types.setVisible(not on)
        self.table_panel.setVisible(not on)
        self.league_row.setVisible(not on)
        self.rebuild.setVisible(on)
        if on:
            self.rebuild.open()
        elif self._rebuild_changed:
            self._rebuild_changed = False
            self.refresh()

    def show_history_import(self) -> None:
        """Settings → History → Import history (1.0.1.38): Rebuild with the whole
        Client.txt picked; its preview shows what would be added, corrected and kept."""
        self.show_rebuild(True)
        self.rebuild.open_whole_log()

    def _rebuild_applied(self) -> None:
        self._rebuild_changed = True

    # ---- updates by themselves (v0.51.9) ----
    def runs_changed(self) -> None:
        """Something the page shows changed (a run started, ended or changed, loot or a
        cost was logged, the start's catch-up wrote runs): read it again now if the page is
        shown, keeping what is open, selected and scrolled to. Hidden: the next show reads
        it anyway. During an edit (a loot line's fields, a cost being typed) it waits."""
        if not self.isVisible():
            self._stale = False
            return
        if self.rebuilding:
            self._rebuild_changed = True   # read when the runs come back
            return
        if self.editing():
            self._stale = True
            return
        self._stale = False
        self.refresh_keeping_view()

    def editing(self) -> bool:
        """A loot line in edit mode, or the keyboard in a field of a loot block."""
        focus = QApplication.focusWidget()
        for detail in self.details.values():
            if any(line.editing for line in detail.lines):
                return True
            if any(cost.typing for cost in detail.costs.values()):
                return True
            if focus is not None and detail.isAncestorOf(focus):
                return True
        return False

    def edit_ended(self) -> None:
        """An edit ended (saved or cancelled): an update that waited for it comes now."""
        if self._stale:
            self.runs_changed()

    def view_state(self) -> tuple:
        """(selected run ids, the top row's key and its offset, scrolled at all)."""
        table = self.table
        selected = set(self.selected_run_ids())
        bar = table.verticalScrollBar()
        top = table.rowAt(0)
        key = self._row_key(top) if top >= 0 else None
        offset = table.rowViewportPosition(top) if top >= 0 else 0
        return selected, key, offset, bar.value() > 0

    def restore_view(self, state: tuple) -> None:
        selected, key, offset, scrolled = state
        table = self.table
        if selected:
            model = table.model()
            selection = QItemSelection()
            for i, row in enumerate(model.rows):
                if row.run_id in selected:
                    selection.select(model.index(i, 0), model.index(i, model.columnCount() - 1))
            table.selectionModel().select(selection,
                                          QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if not scrolled or key is None:
            return   # at the top: a new run shows at the top
        for i in range(table.model().rowCount()):
            if self._row_key(i) == key:
                bar = table.verticalScrollBar()
                bar.setValue(bar.value() + table.rowViewportPosition(i) - offset)
                return

    def _row_key(self, i: int):
        row = self.table.model().rows[i]
        if row.run_id is not None:
            return ("run", row.run_id)
        if row.detail is not None:
            return ("detail", row.detail)
        return ("group", row.title)

    def refresh_keeping_view(self) -> None:
        state = self.view_state()
        self.refresh()
        self.restore_view(state)

    # ---- the start's catch-up note (v0.50.0) ----
    def show_catch_up(self) -> None:
        """The note as the app has it now (hidden after ✕ or without one); the runs are
        read again when it changed what is stored."""
        self._show_catch_up_note()
        self.runs_changed()

    def _show_catch_up_note(self) -> None:
        cu = self.app.catch_up
        shown = cu is not None and not cu.page_closed
        self.catch_up_note.setVisible(shown)
        if shown:
            self.catch_up_text.setText(cu.note)
            can, why = self.app.can_undo_catch_up()
            self.catch_up_undo.setVisible(cu.caught and not cu.undone)
            self.catch_up_undo.setEnabled(can)
            self.catch_up_undo.setToolTip(why or self.catch_up_undo.toolTip())
            self.catch_up_details.setVisible(not cu.undone)

    def show_catch_up_details(self) -> None:
        """What the catch-up wrote, as Rebuild's preview after Apply; when nothing could be
        caught up, Rebuild itself (pick a range and read)."""
        cu = self.app.catch_up
        self.show_rebuild(True)
        if cu is not None and cu.caught and cu.plan is not None and not cu.undone:
            self.rebuild.show_applied(cu.plan, cu.note)

    def undo_catch_up(self) -> None:
        ok, message = self.app.undo_catch_up()
        if not ok:
            self.catch_up_text.setText(message)

    # ---- filters ----
    def refresh(self) -> None:
        """Called when the page is shown: re-read filter choices and this session's runs."""
        self._show_catch_up_note()
        self.app.flush()   # the live session's latest state goes to SQLite first
        self._session_id = self.app.current_session_id()
        self._fill_league_filter()
        self._fill_types()
        self.reload()

    @property
    def league(self) -> str | None:
        """The league filter: None = all leagues, "" = runs without a league."""
        return self.league_filter.currentData()

    @property
    def run_type(self):
        return self.types.value()

    def _fill_league_filter(self) -> None:
        """All leagues; the leagues to pick from and those runs are tagged with (with run
        counts); Older. Starts at the current league, then keeps the user's choice."""
        counts = dict(self.app.store.run_leagues())
        current = self.league if self._league_chosen else self.app.current_league()
        box = self.league_filter
        box.blockSignals(True)
        box.clear()
        box.addItem(ALL_LEAGUES, None)
        names = list(dict.fromkeys([*self.app.league_choices(),
                                    *(n for n in counts if n is not None)]))
        for name in names:
            box.addItem(f"{name} ({counts.get(name, 0):,})", name)
        if None in counts:
            box.addItem(f"{NO_LEAGUE} ({counts[None]:,})", "")
        box.setCurrentIndex(max(box.findData(current), 0))
        box.blockSignals(False)

    def _fill_types(self) -> None:
        """Run types with their counts within the chosen league."""
        types = [(None, "All types")]
        types += [(t, f"{type_label(t)}  {n:,}") for t, n in self.app.store.run_types(self.league)]
        self.types.set_types(types, self.run_type)

    def _league_changed(self) -> None:
        self._league_chosen = True
        self._fill_types()
        self.reload()

    # ---- loading ----
    def reload(self) -> None:
        """This session's runs, plus as many earlier runs as were loaded before."""
        store, run_type, league = self.app.store, self.run_type, self.league
        wanted = len(self._earlier)
        self._session = (store.recent_runs(limit=-1, run_type=run_type, league=league,
                                           session_id=self._session_id)
                         if self._session_id is not None else [])
        self._earlier = (store.recent_runs(limit=wanted, run_type=run_type, league=league,
                                           exclude_session=self._session_id)
                         if wanted else [])
        self._no_more = len(self._earlier) < wanted
        self._read_loot()
        self._render()
        self._update_lines()

    def load_earlier(self, n: int) -> None:
        """Append the next n older runs (one query)."""
        rows = self.app.store.recent_runs(limit=n, offset=len(self._earlier),
                                          run_type=self.run_type, league=self.league,
                                          exclude_session=self._session_id)
        self._earlier += rows
        self._no_more = len(rows) < n
        self._read_loot()
        self._render()   # a follow-up loaded earlier may now sit under its setup
        self._update_lines()

    @property
    def pause(self) -> bool:
        """Settings → Tracking "Pause the map timer while in your hideout or a town"."""
        return self.app.settings.map_timer_pauses

    @property
    def shown_earlier(self) -> int:
        return len(self._earlier)

    # ---- the table ----
    def _render(self) -> None:
        """Rebuilt only on a click or when the page is shown, never on a timer."""
        pause = self.pause
        session, earlier = arrange_runs(self._session, pause), arrange_runs(self._earlier, pause)
        scales = bar_scales(self._session + self._earlier, pause)
        rows: list[Row] = []
        self.session_summary = self._session_summary()
        if session:
            ids = [r["id"] for r in self._session]
            rows.append(Row(title=SESSION_GROUP, summary=self.session_summary,
                            extra={"money": loot.money_parts(self._totals_of(ids)),
                                   "runs": ids}))
        for run, role, pair in session:
            rows += self._rows(run, role, pair, scales)
        self.divider_row = None
        self.day_rows = []
        if earlier:
            self.divider_row = len(rows)
            shown = len(self._earlier)
            rows.append(Row(title=EARLIER_GROUP,
                            summary=_plural(shown, "run") + " loaded"
                            + (", no more stored" if self._no_more else "")))
            for day, group in self._by_day(earlier):
                self.day_rows.append(len(rows))
                total = sum(_seconds(run, pause) for run, _role, _pair in group)
                n = sum(1 for _run, role, _pair in group if role != Role.UNDER)
                ids = [run["id"] for run, _r, _p in group]
                rows.append(Row(title=day_label(day), day=True,
                                summary=f"{_plural(n, 'run')} · {format_duration(total)}",
                                extra={"money": loot.money_parts(self._totals_of(ids)),
                                       "runs": ids}))
                for run, role, pair in group:
                    rows += self._rows(run, role, pair, scales)
        self._hide_tip()
        self.details = {}
        self.table.set_rows(rows)
        self._place_details()

    def _rows(self, run, role, pair, scales) -> list[Row]:
        """The run's row, and its loot row under it when it is open."""
        out = [self._row(run, role, pair, scales)]
        if run["id"] in self.expanded:
            out.append(Row(detail=run["id"], extra={"run": run}))
        return out

    def _place_details(self) -> None:
        from ..loot_detail import LootDetail
        for i, row in enumerate(self.table.model().rows):
            if row.detail is not None:
                detail = LootDetail(self, row.extra["run"])
                self.table.set_detail(i, detail)
                self.details[row.detail] = detail

    @staticmethod
    def _by_day(arranged) -> list:
        """Earlier runs in days, newest first; a follow-up stays under its setup run."""
        days: list = []
        for run, role, pair in arranged:
            day = datetime.fromisoformat(run["started_at"]).date()
            if not days or (role != Role.UNDER and days[-1][0] != day):
                days.append((day, []))
            days[-1][1].append((run, role, pair))
        return days

    def _row(self, run, role: str, pair, scales: dict) -> Row:
        started = datetime.fromisoformat(run["started_at"])
        live = run["end_reason"] is None
        seconds = _seconds(run, self.pause)
        name = run["area_name"] or run["area_id"]
        tones = [""] * 8
        if role == Role.SETUP:
            name = f"{name} · setup"
        elif role == Role.UNDER:
            name = f"    ↳ {FOLLOW_UP_LABEL} · pair {format_duration(pair or 0)}"
            tones[NAME] = "muted"
        elif role == Role.FOLLOW_UP:
            name = f"{name} · {FOLLOW_UP_LABEL}"
        cells = [""] * len(COLUMNS)
        tones = tones + [""] * (len(COLUMNS) - len(tones))
        cells[START] = f"{started:%H:%M}"   # earlier runs sit under their day's row
        cells[NAME] = name
        cells[TYPE] = type_label(run["run_type"])
        cells[LEVEL] = str(run["area_level"])
        cells[TIME] = format_duration(seconds) + (" ●" if live else "")
        cells[DEATHS] = str(run["deaths"])
        cells[AREAS] = sub_area_text(run)   # hidden: the tag and the tooltip say it
        cells[LEAGUE] = run["league"] or "–"
        tones[START] = "muted"
        tones[TYPE] = "muted" if cells[TYPE] == "Map" else ""
        tones[TIME] = "good" if live else ""
        tones[DEATHS] = "bad" if run["deaths"] else "muted"
        tones[AREAS] = "muted" if cells[AREAS] == "–" else ""
        tones[LEAGUE] = "muted"
        money, money_tones, money_tip = self._money_cells(run["id"])
        for column in MONEY:
            cells[column], tones[column] = money[column], money_tones[column]
        kinds = sub_area_kinds(run)
        tip = "Running now" if live else None
        if kinds:
            tip = ((tip + ". ") if tip else "") + "League areas: " + sub_area_text(run)
        scale = scales.get(run["run_type"], seconds or 1.0)
        kind = type_label(run["run_type"])
        bar_tip = (f"The bar is full at {format_duration(scale)}: twice the median "
                   f"{kind.lower()} run shown.")
        if seconds > scale:
            bar_tip = "Longer than the bar. " + bar_tip
        return Row(cells=tuple(cells), tones=tuple(tones), run_id=run["id"],
                   fraction=seconds / scale, live=live,
                   extra={"tip": tip, "bar_tip": bar_tip, "money_tip": money_tip,
                          "tag": kinds})

    def _money_cells(self, run_id: int) -> tuple[dict, dict, str | None]:
        """A run's Revenue, Costs and Profit cells, their tones and tooltip: empty without
        loot or costs (nothing, not zero)."""
        cells, tones, tip = dict.fromkeys(MONEY, ""), dict.fromkeys(MONEY, ""), None
        found = self._loot.get(run_id)
        if found is not None:
            totals = loot.Totals(found[0], found[3], 1)
            if totals.loot is not None:
                cells[REVENUE] = loot.div_text(totals.loot)
            if totals.costs:
                cells[COSTS] = loot.div_text(totals.costs)
                tones[COSTS] = "bad"
            if totals.profit is not None:
                cells[PROFIT] = loot.div_text(totals.profit, sign=True)
                tones[PROFIT] = loot.profit_tone(totals.profit)
            tip = (loot.totals_text(totals).capitalize() + "." + (
                f" {_plural(found[2], 'item')} without a price." if found[2] else ""))
        return cells, tones, tip

    def money_changed(self) -> None:
        """A cost typed (v0.53.0: saved as it changes): the money figures, the group rows'
        summaries and the totals line in place: no model reset, so the open loot blocks,
        the field being typed in, the selection and the scroll stay as they are."""
        self._read_loot()
        model = self.table.model()
        for row in model.rows:
            if row.run_id is not None:
                money, tones, tip = self._money_cells(row.run_id)
                cells, row_tones = list(row.cells), list(row.tones)
                for column in MONEY:
                    cells[column], row_tones[column] = money[column], tones[column]
                row.cells, row.tones = tuple(cells), tuple(row_tones)
                row.extra["money_tip"] = tip
            elif "runs" in row.extra:
                row.extra["money"] = loot.money_parts(self._totals_of(row.extra["runs"]))
        if model.rows:
            model.dataChanged.emit(model.index(0, 0),
                                   model.index(len(model.rows) - 1, len(COLUMNS) - 1))
        self.table.viewport().update()

    def _session_summary(self) -> str:
        """'Tuesday 22 September · from 20:00 · 16 runs · 1:34:05'."""
        kind = self.run_type
        what = f"{type_label(kind).lower()} run" if kind else "run"
        n = len(self._session)
        if not n:
            return f"no {what}s yet"
        first = min(datetime.fromisoformat(r["started_at"]) for r in self._session)
        total = sum(_seconds(r, self.pause) for r in self._session)
        return (f"{_plural(n, what)} · {first:%A} {first.day} {first:%B} · from "
                f"{first:%H:%M} · {format_duration(total)}")

    @property
    def session_money(self) -> str:
        """This session's revenue, costs and profit as the session row shows them."""
        return loot.totals_text(self._totals_of(r["id"] for r in self._session))

    def cell(self, row: int, column: int) -> str:
        return self.table.text(row, column)

    @property
    def row_count(self) -> int:
        return self.table.model().rowCount()

    # ---- Set league on the selected runs (right-click) ----
    def selected_run_ids(self) -> list[int]:
        ids = []
        for index in self.table.selectionModel().selectedRows():
            run_id = self.table.run_id(index.row())
            if run_id is not None:
                ids.append(int(run_id))
        return ids

    def _selection_changed(self) -> None:
        n = len(self.selected_run_ids())
        self.selected_text.setText(_plural(n, "run") + " selected" if n else "")
        self.selected_text.setVisible(n > 0)
        self.clear_button.setVisible(n > 0)

    def _context_menu(self, pos) -> None:
        menu = self.context_menu_at(pos)
        if menu is not None:
            menu.exec(self.table.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def context_menu_at(self, pos) -> QMenu | None:
        """The right-click menu at `pos` (viewport coordinates), not yet shown; None over a
        group or day row or empty space. A right-click on a run that isn't selected selects
        it alone first, as in Explorer; on a selected one the selection stays."""
        index = self.table.indexAt(pos)
        if not index.isValid() or self.table.run_id(index.row()) is None:
            return None
        if not self.table.selectionModel().isRowSelected(index.row()):
            self.table.selectRow(index.row())
        n = len(self.selected_run_ids())
        menu = QMenu(self)
        title = menu.addAction(f"Set league ({_plural(n, 'run')}):")
        title.setEnabled(False)
        for name in self.app.league_choices():
            menu.addAction(name, lambda name=name: self.set_league_for_selection(name))
        menu.addSeparator()
        menu.addAction(f"No league ({NO_LEAGUE})", lambda: self.set_league_for_selection(None))
        return menu

    def set_league_for_selection(self, league: str | None) -> int:
        """Move the selected runs to `league` (None = no league). Returns how many."""
        ids = self.selected_run_ids()
        if not ids:
            return 0
        n = self.app.store.set_league(ids, league)
        self.table.clearSelection()
        self._fill_league_filter()   # counts changed
        self._fill_types()
        self.reload()
        self.earlier_line.setText(f"{_plural(n, 'run')} moved to {league or NO_LEAGUE}.")
        return n

    def _update_lines(self) -> None:
        shown = len(self._earlier)
        if self._no_more:
            self.earlier_line.setText(f"{_plural(shown, 'earlier run')} shown, "
                                      "no more stored.")
        elif shown:
            self.earlier_line.setText(f"{_plural(shown, 'earlier run')} shown.")
        else:
            self.earlier_line.setText("")
        for button in (self.load_step, self.load_amount):
            button.setEnabled(not self._no_more)
        empty = self.row_count == 0
        self.table.setVisible(not empty)
        self.no_runs.setVisible(empty)
        if self._session_id is None and not self._no_more:
            text = "No session since the app started. Earlier runs load below."
        elif self._no_more:
            text = "No runs stored yet."
        else:
            text = "No runs in this session yet. Earlier runs load below."
        self.no_runs.setText(text)
        self._selection_changed()

    # ---- loot (v0.51.4) ----
    def _read_loot(self) -> None:
        """The shown runs' loot totals (one query) and the league's (one query)."""
        store = self.app.store
        ids = [r["id"] for r in self._session + self._earlier]
        self._loot = store.loot_totals(run_ids=ids)
        everything = store.loot_totals(league=self.league, run_type=self.run_type)
        totals = loot.add_totals(loot.Totals(v[0], v[3], 1) for v in everything.values())
        parts = loot.money_parts(totals)
        if parts:
            where = ("All leagues" if self.league is None else self.league or NO_LEAGUE)
            kind = f" · {type_label(self.run_type)}" if self.run_type else ""
            self.loot_line.set_parts(f"{where}{kind}:", parts,
                                     f"{_plural(totals.runs, 'run')} with loot or costs")
        self.loot_line.setVisible(bool(parts))

    def _totals_of(self, run_ids) -> loot.Totals:
        return loot.add_totals(loot.Totals(v[0], v[3], 1) for i in run_ids
                               if (v := self._loot.get(i)) is not None)

    def _row_clicked(self, index) -> None:
        """A plain click on a run opens or closes its loot (Ctrl/Shift+click only select)."""
        if not index.isValid():
            return
        mods = QGuiApplication.keyboardModifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        run_id = self.table.run_id(index.row())
        if run_id is not None:
            self.toggle_run(int(run_id))

    def toggle_run(self, run_id: int) -> bool:
        """Open or close a run's loot; a run that isn't a map and has no loot has nothing
        to show. True if it is open afterwards."""
        if run_id in self.expanded:
            self.expanded.discard(run_id)
        else:
            run = next((r for r in self._session + self._earlier if r["id"] == run_id), None)
            if run is None or (run["run_type"] != "map" and run_id not in self._loot):
                return False
            self.expanded.add(run_id)
        self._render()
        return run_id in self.expanded

    def detail_resized(self, detail) -> None:
        """A loot block's height changed (fonts): its row takes it, once."""
        if self.details.get(detail.run_id) is not detail:
            return   # still being placed, or replaced
        rows = self.table.model().rows
        for i, row in enumerate(rows):
            if row.detail == detail.run_id:
                if row.height != detail.sizeHint().height():
                    self.table.refit_detail(i)
                return

    def _loot_changed(self) -> None:
        self.app.loot.refresh_total()   # the overlay's "Loot → map · total"
        state = self.view_state()
        self._stale = False
        self.reload()
        self.restore_view(state)

    def _set_undo(self, text: str, put_back) -> None:
        self.undo = (text, put_back)
        self._show_undo()

    def _show_undo(self) -> None:
        self.undo_text.setText(self.undo[0] if self.undo else "")
        self.undo_text.setVisible(self.undo is not None)
        self.undo_button.setVisible(self.undo is not None)

    def undo_loot(self) -> None:
        if self.undo is None:
            return
        _text, put_back = self.undo
        self.undo = None
        put_back()
        self._show_undo()
        self._loot_changed()

    def remove_loot(self, line) -> None:
        store = self.app.store
        rows = store.remove_loot(line.ids)
        what = line.name if line.kind != "currency" else (
            f"{loot.amount_text(line.amount)} {line.name}")
        self._set_undo(f"Removed {what}.", lambda: store.restore_loot(rows))
        self._loot_changed()

    # ---- loot added afterwards (v0.55.0) ----

    def log_loot_to(self, run_id: int) -> bool:
        """"Log loot to this run": loot mode on for it (off again when it already is). True
        if it is on for this run afterwards; why not on the run's block."""
        mode = self.app.loot
        if mode.on and mode.run is not None and mode.run.run_id == run_id:
            mode.switch_off("Loot mode off.", "Loot off")
            return False
        if mode.switch_on(run_id):
            return True
        detail = self.details.get(run_id)
        if detail is not None:
            detail.say(mode.message)
        return False

    def _loot_run(self, run_id: int):
        from ..loot_mode import run_of
        row = self.app.store.run_row(run_id)
        return run_of(row) if row is not None else None

    def add_pasted(self, run_id: int, text: str) -> None:
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QCursor
        run = self._loot_run(run_id)
        if run is None:
            return
        reason = self.app.loot_flow_widget().add_later(
            text, run, lambda item_id, label: self._added_later(run, item_id, label),
            QCursor.pos() + QPoint(16, 16))
        detail = self.details.get(run_id)
        if detail is not None:
            detail.say(reason)

    def add_currency(self, run_id: int, name: str, amount: float | None) -> None:
        flow = self.app.loot_flow_widget()
        detail = self.details.get(run_id)
        if name not in flow.currency_names():
            reason = "Pick a currency from the list."
        elif amount is None:
            reason = "Type how many."
        else:
            run = self._loot_run(run_id)
            reason = "" if run is None else flow.add_currency_later(
                name, amount, run, lambda item_id, label: self._added_later(run, item_id, label))
        if detail is not None and reason:
            detail.say(reason)

    def _added_later(self, run, item_id: int, label: str) -> None:
        store = self.app.store
        self._set_undo(f"Added {label} to {run.name}.", lambda: store.remove_loot([item_id]))
        self._loot_changed()

    def move_targets(self, run_id: int) -> list[tuple[int, str]]:
        """The other runs shown on the page, newest first (at most 20)."""
        out = []
        today = datetime.now().date()
        for run in self._session + self._earlier:
            if run["id"] == run_id:
                continue
            started = datetime.fromisoformat(run["started_at"])
            when = (f"{started:%H:%M}" if started.date() == today
                    else f"{started:%d %b %H:%M}")
            out.append((int(run["id"]), f"{when} · {run['area_name'] or run['area_id']}"))
            if len(out) == 20:
                break
        return out

    def move_loot(self, line, run_id: int, label: str) -> None:
        store = self.app.store
        before = {i: store.loot_item(i)["run_id"] for i in line.ids}
        store.move_loot(line.ids, run_id)

        def put_back():
            for item_id, old in before.items():
                store.move_loot([item_id], old)
        self._set_undo(f"Moved {line.name} to {label.split(' · ', 1)[-1]}.", put_back)
        self._loot_changed()

    def edit_loot(self, line, amount: float, price: float | None, currency: str) -> None:
        """Save an edited line at the items' own stored rates (loot.repriced)."""
        store = self.app.store
        now = self.app.loot_flow_widget().rates_now()
        if line.kind == "currency":
            rows = [store.loot_item(i) for i in line.ids]
            changes = loot.currency_total_changes(rows, amount)
            gone = [i for i, a in changes if a <= 0]
            for item_id, new in changes:
                if new > 0:
                    store.update_loot(item_id, **loot.repriced(store.loot_item(item_id), new,
                                                               None, None, now))
            if gone:
                store.remove_loot(gone)
        else:
            row = store.loot_item(line.ids[0])
            fields = loot.repriced(row, amount, price, currency if price else None, now)
            if price != row["price"] or (currency if price else None) != row["currency"]:
                fields["source"] = "manual" if price is not None else None
            store.update_loot(line.ids[0], **fields)
        self._loot_changed()

    def set_cost(self, run_id: int, kind: str, amount: float | None, currency: str) -> None:
        """Saved the moment it changes (v0.53.0: on every keystroke and currency click),
        frozen at the rates of that moment (kept while they cover the currency); empty or
        0 removes it. The figures update in place, the block stays (the field keeps the
        keyboard)."""
        store = self.app.store
        self.cost_currency[(run_id, kind)] = currency
        if amount is None:
            store.clear_cost(run_id, kind)
        else:
            old = store.costs(run_id).get(kind)
            now = self.app.loot_flow_widget().rates_now()
            store.set_cost(run_id, kind, **loot.cost_fields(old, amount, currency, now))
        self.app.loot.refresh_total()   # the overlay's "Loot → map · total"
        detail = self.details.get(run_id)
        if detail is not None:
            detail.costs_saved()
        self.money_changed()

    # the item tooltip: a click on an item's name, gone when the mouse leaves it
    def show_item_tip(self, label, row) -> None:
        from ..inventory import ItemTip
        from ..loot_detail import tip_anchor, tooltip_view
        if self.tip is not None and self.tip.isVisible() and self.tip.anchor is label:
            self.tip.hide()
            return
        view = tooltip_view(row)
        if view is None:
            return
        if self.tip is None:
            self.tip = ItemTip(self)
        self.tip.show_for(tip_anchor(label, row), None, view, {})

    def hide_item_tip(self) -> None:
        self._hide_tip()

    def _hide_tip(self) -> None:
        if self.tip is not None:
            self.tip.hide()
            self.tip.anchor = None

    def hideEvent(self, event) -> None:   # noqa: N802
        self._hide_tip()
        super().hideEvent(event)
