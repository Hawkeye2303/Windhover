"""Session page (v0.33.0, layout "B1" of the redesign; docs/ui.md).

Header (title, Live/Ended badge, date), four number tiles with small charts (duration,
maps, maps per hour, median map), the map times chart beside time per location, and the
latest maps beside deaths and bosses & league. One layout in every theme: the theme only
changes colours, fonts and panel style.

Under the header, "Playing as" (feature/discord-presence, docs/discord-presence.md "The
character"): a drop-down of My characters with their last known level and class, the same
choice as the tray's; a pick sets the current character at once (only stored and shown, and
sent to Discord when its presence is on; runs aren't split by it). With My characters empty,
a link to Settings → Tracking instead. Its last entry, "Add a character…"
(feature/char-suggestions), opens the character picker (Settings → Tracking → Manage
characters…), as the link does. The current league's characters are listed first.

Refreshed once a second while visible (MainWindow._tick); widgets and charts are only
touched when the view changed, so a chart redraws at most once a second and never while
the page is hidden. When there is no session since the app started, the empty state can
open the last stored session (one small query when the empty state appears, one load on
click).
"""
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QStackedLayout, QVBoxLayout, QWidget

from .. import charts, kit, theme
from ..charts import MapBars
from ..history_view import (
    SessionDetails, SessionView, TimeSlice, build_session_view, ended_session_view,
    last_session_line,
)
from ..view_model import format_duration
from ..widgets import DropDown
from .common import page_column

Swatch = charts.SwatchChart   # the legend key (kept under its old name)

GAP = 14
"""Space between panels."""
LEGEND_MAX = 440
"""The legend's names and times stay close together in a wide panel."""
RESTART_QUESTION = ("Start a new session now?\n\nThis session stays in History as it is. "
                    "A map in progress moves into the new session.")
RESTART_TIP = ("Ends this session and starts a new one from now. The old session stays in "
               "History unchanged; a map in progress moves whole into the new session.")
PLAYING_AS = "Playing as"
PLAYING_PICK = "Pick the character you play"
NO_CHARACTERS = "Playing as: add your characters in Settings → Tracking"
ADD_CHARACTER = "Add a character…"
ADD_CHARACTER_DATA = "\x00add"
"""The last entry's data: never a character's name (names have no control characters)."""
PLAYING_TIP = ("The character you play: the last of My characters a level-up, a death or your "
               "own local chat names in the game's log, or your pick here or in the tray "
               "menu. Remembered across restarts; Discord's status shows it when that is on.")
MIDDLE_MAX = 440
"""The map times row grows with the window up to this height (a taller chart says nothing
more, and the time panel beside it would only get emptier)."""


class StatBlock(QWidget):
    """Deaths, or bosses & league: a heading, the number with its note on one baseline, and a
    short list under them."""

    def __init__(self, empty: str, note_with_list: bool = True):
        super().__init__()
        self.note_with_list = note_with_list
        self.label = kit.Heading()
        self.value = kit.text("", "", "kpi")
        self.note = kit.text("", "help", "small", wrap=True)
        self.empty = empty
        self.list = kit.Table([kit.Column("body", "", stretch=1),
                               kit.Column("figureSmall", "help", right=True)], spacing=(10, 5))
        self.footer = kit.text("", "help", "small", wrap=True)
        figure = kit.BaselineRow(self.value, spacing=10)
        figure.add(self.note, 1)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        col.addWidget(self.label)
        col.addWidget(figure)
        col.addSpacing(4)
        col.addWidget(self.list)
        col.addWidget(self.footer)
        col.addStretch(1)

    def show_tile(self, tile) -> None:
        self.label.setText(tile.label)
        self.value.setText(tile.value)
        self.note.setText(tile.note)
        kit.set_prop(self.value, "role", "bad" if tile.alert else "")

    def show_list(self, rows, footer: str = "") -> None:
        self.list.set_rows([[r.label, r.detail] for r in rows])
        self.list.setVisible(bool(rows))
        self.note.setVisible(self.note_with_list or not rows)   # the list says it already
        text = footer if rows else (self.empty + ("  " + footer if footer else ""))
        self.footer.setText(text)
        self.footer.setVisible(bool(text))


class LatestMaps(kit.Panel):
    """The newest maps: name, running / deaths, time and the difference from the median
    (green faster, red slower). Shows as many of the newest as its height allows (at least
    five), so it never leaves an empty area beside a taller neighbour."""
    MIN_ROWS = 3

    def minimumSizeHint(self):   # noqa: N802
        """Room for the heading, the column heads and MIN_ROWS maps: more show when the
        panel is taller (_fit), never fewer."""
        hint = super().minimumSizeHint()
        rows = self.table.rows
        if not rows or self.table.isHidden():
            return hint
        line = rows[0][0].sizeHint().height() + self.table.grid.verticalSpacing()
        m = self.contentsMargins()
        lay = self.layout()
        head = self.heading.sizeHint().height()
        table_head = self.table.head_height() if hasattr(self.table, "head_height") else line
        hint.setHeight(m.top() + m.bottom() + head + lay.spacing() + table_head
                       + self.MIN_ROWS * line)
        return hint

    def __init__(self, link: QWidget):
        super().__init__()
        self.heading = kit.Heading("Latest maps")
        self.table = kit.Table(
            [kit.Column("body", "", stretch=1), kit.Column("small", "accent"),
             kit.Column("figure", "", right=True), kit.Column("figure", "", right=True)],
            head=["Map", "", "Time", "vs median"], spacing=(16, 8))
        self.empty = kit.text("No maps yet: each map you start appears here.", "help", "body",
                              wrap=True)
        self._rows = []
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.heading)
        head.addStretch(1)
        head.addWidget(link)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        col.addLayout(head)
        col.addWidget(self.table)
        col.addWidget(self.empty)
        col.addStretch(1)
        self.setLayout(col)

    def show_rows(self, rows) -> None:
        self._rows = rows
        self.table.set_rows([[r.name, (r.status, "bad" if r.bad_status else "accent"),
                              r.time, (r.delta, "bad" if r.sign > 0 else "good" if r.sign < 0
                                       else "help")] for r in rows])
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self._fit()

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        rows = self.table.rows
        if not rows:
            return
        line = max(1, rows[0][0].sizeHint().height() + self.table.grid.verticalSpacing())
        room = self.contentsRect().height() - self.table.y() + self.contentsRect().top()
        fit = max(self.MIN_ROWS, int((room + self.table.grid.verticalSpacing()) // line))
        self.table.show_rows(fit)


class SessionPage(QWidget):
    live = True   # refreshed every second while visible

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._shown: SessionView | None = None
        self._stored = None          # a stored session opened from the empty state

        # ---- header: title + badge on the left, the date (and Back) on the right ----
        self.header = kit.PageHeader("Session")
        self.title = self.header.title
        self.badge = kit.text("", "accent", "strong")   # "● Live" / "Ended": plain text
        self.when = kit.text("", "muted", "body")
        self.back = kit.Link("← Back", "back")
        self.back.linkActivated.connect(self._close_stored)
        self.back.hide()
        self.restart = kit.button("Restart session")   # v0.78.0, only while a session is live
        self.restart.setToolTip(RESTART_TIP)
        self.restart.clicked.connect(self._restart_clicked)
        self.restart.hide()
        self.header.add_left(self.badge)
        self.header.add_right(self.when)
        self.header.add_right(self.restart)
        self.header.add_right(self.back)

        # ---- "Playing as": My characters, the current one chosen ----
        self.playing = DropDown()
        self.playing.setMinimumWidth(260)
        self.playing.setSizeAdjustPolicy(DropDown.SizeAdjustPolicy.AdjustToContents)
        self.playing.setPlaceholderText(PLAYING_PICK)
        self.playing.setToolTip(PLAYING_TIP)
        self.playing.activated.connect(self._character_picked)
        self.playing_label = kit.text(PLAYING_AS, "muted", "label")
        self.add_characters = kit.Link(NO_CHARACTERS, "tracking")
        self.add_characters.linkActivated.connect(self._open_tracking)
        self.playing_row = kit.BaselineRow(self.playing_label, self.playing,
                                           self.add_characters, spacing=10, stretch_at=3)
        self._choices: list | None = None

        # ---- four number tiles with small charts ----
        self.share = charts.ShareBar()
        self.spark_maps = charts.SparkBars()
        self.spark_rate = charts.SparkLine()
        self.range = charts.RangeBar()
        top = [kit.NumberTile(foot) for foot in (self.share, self.spark_maps, self.spark_rate,
                                                 self.range)]
        tiles_row = QHBoxLayout()
        tiles_row.setSpacing(GAP)
        for i, tile in enumerate(top):
            tile.set_gift(i)   # wrapped as presents where the theme has ribbons (Yule)
            tiles_row.addWidget(tile, 1)

        # ---- map times | time per location ----
        self.map_chart = charts.MapTimesChart()
        self.median_key = kit.text("", "help", "small")
        legend = QHBoxLayout()
        legend.setSpacing(6)
        legend.addWidget(charts.DotKey())
        legend.addWidget(kit.text("death", "help", "small"))
        legend.addSpacing(10)
        legend.addWidget(charts.DashKey())
        legend.addWidget(self.median_key)
        head = QHBoxLayout()
        head.addWidget(kit.Heading("Map times"))
        head.addStretch(1)
        head.addLayout(legend)
        map_col = QVBoxLayout()
        map_col.setSpacing(10)
        map_col.addLayout(head)
        map_col.addWidget(self.map_chart, 1)
        self.map_panel = kit.Panel(map_col)

        self.donut = charts.Donut()
        self.time_table = kit.Table(
            [kit.Column(make=lambda: charts.SwatchChart("maps")),
             kit.Column("body", "", stretch=1),
             kit.Column("figure", "", right=True), kit.Column("figureSmall", "help", right=True)],
            spacing=(10, 5))
        self.time_table.setMaximumWidth(LEGEND_MAX)
        self.time_parts = kit.Adaptive(self.donut, self.time_table, spacing=18)
        time_col = QVBoxLayout()
        time_col.setSpacing(12)
        time_col.addWidget(kit.Heading("Time per location"))
        time_col.addStretch(1)   # the ring and legend in the middle of a taller panel
        time_col.addWidget(self.time_parts)
        time_col.addStretch(1)
        self.time_card = kit.Panel(time_col)
        middle_row = QWidget()
        middle_row.setMaximumHeight(MIDDLE_MAX)   # a tall window: room below, not inside
        middle = QHBoxLayout(middle_row)
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(GAP)
        middle.addWidget(self.map_panel, 55)
        middle.addWidget(self.time_card, 45)    # room for the ring beside its legend

        # ---- latest maps | deaths, bosses & league ----
        self.all_runs = kit.Link("All runs →", "runs")
        self.all_runs.linkActivated.connect(self._open_runs)
        self.latest = LatestMaps(self.all_runs)
        self.deaths = StatBlock("No deaths.")
        self.others = StatBlock("No boss or league content yet.", note_with_list=False)
        self.lower_parts = kit.Adaptive(self.deaths, self.others, spacing=24)
        lower_col = QVBoxLayout()
        lower_col.addWidget(self.lower_parts)
        self.lower_panel = kit.Panel(lower_col)
        bottom = QHBoxLayout()
        bottom.setSpacing(GAP)
        bottom.addWidget(self.latest, 55)
        bottom.addWidget(self.lower_panel, 45)

        self.tiles = top + [self.deaths, self.others]   # the six figures, in the old order

        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(GAP)
        col.addLayout(tiles_row)
        col.addWidget(middle_row, 1)
        col.addLayout(bottom)
        col.addStretch(0)

        # ---- empty state: title, text, link to the last stored session ----
        self.empty_title = kit.text("", "", "figureLarge", align=Qt.AlignmentFlag.AlignHCenter)
        self.empty_text = kit.text("", "muted", "body", wrap=True,
                                   align=Qt.AlignmentFlag.AlignCenter)
        self.last_link = kit.Link("", "open")
        self.last_link.linkActivated.connect(self._open_stored)
        empty_col = QVBoxLayout()
        empty_col.setSpacing(8)
        empty_col.addWidget(self.empty_title)
        empty_col.addWidget(self.empty_text)
        empty_col.addSpacing(6)
        empty_col.addWidget(self.last_link, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_panel = kit.Panel(empty_col)
        empty_col.setContentsMargins(24, 28, 24, 28)
        empty = QWidget()
        ec = QVBoxLayout(empty)
        ec.setContentsMargins(0, 0, 0, 0)
        ec.addWidget(empty_panel)
        ec.addStretch()

        # the stack goes into the page's layout first: a stacked layout shows its first
        # widget at once, and without a parent that would be a window of its own (v0.37.1)
        self.body = QStackedLayout()
        layout = page_column(self, self.header)
        layout.addWidget(self.playing_row)
        layout.addSpacing(theme.SPACE_L)
        layout.addLayout(self.body, 1)
        self.body.addWidget(content)
        self.body.addWidget(empty)

    # ---- refresh ----

    def refresh(self) -> None:
        self.show_playing()
        tracker = self.app.tracker
        if tracker is not None and tracker.session is not None:
            self._stored = None          # a live session always wins
        if self._stored is not None:
            view = ended_session_view(self._stored, self.app.settings.map_timer_pauses)
        else:
            view = build_session_view(tracker, datetime.now())
        self.restart.setVisible(self._stored is None and tracker is not None
                                and tracker.session is not None)
        if view == self._shown:
            return
        self._shown = view
        self.back.setVisible(self._stored is not None)
        self.title.setText("Session" if view.is_empty else view.title)
        self.badge.setText(("● " if view.badge == "Live" else "") + view.badge)
        self.badge.setVisible(bool(view.badge))
        kit.set_prop(self.badge, "role", "accent" if view.badge == "Live" else "muted")
        self.when.setText(view.when)
        self.when.setVisible(bool(view.when))
        if view.is_empty:
            self._show_empty(view)
            return
        self.body.setCurrentIndex(0)
        d = view.details
        for widget, tile in zip(self.tiles, view.tiles):
            widget.show_tile(tile)
        self._show_charts(d)
        self._show_time(view.time)
        self.latest.show_rows(d.latest)
        more = f"and {d.deaths_more} more" if d.deaths_more else ""
        self.deaths.show_list(d.deaths, more)
        self.others.show_list(d.others, f"League: {d.league}" if d.league else "")

    def show_playing(self) -> None:
        """"Playing as": rebuilt only when the choices changed, never while its list is
        open."""
        choices = self.app.character_choices()
        if choices == self._choices or self.playing.view().isVisible():
            return
        self._choices = choices
        box = self.playing
        box.blockSignals(True)
        box.clear()
        current = -1
        for i, (name, label, chosen) in enumerate(choices):
            box.addItem(label, name)
            if chosen:
                current = i
        if choices:
            box.addItem(ADD_CHARACTER, ADD_CHARACTER_DATA)
        box.setCurrentIndex(current)
        box.blockSignals(False)
        self.playing_label.setVisible(bool(choices))
        box.setVisible(bool(choices))
        self.add_characters.setVisible(not choices)

    def _character_picked(self, index: int) -> None:
        name = self.playing.itemData(index)
        if name == ADD_CHARACTER_DATA:
            self._choices = None   # back to the character being played
            self.show_playing()
            self._open_tracking()
            return
        if name:
            self.app.pick_character(name)   # the tray and Discord follow at once
        self.show_playing()

    def _open_tracking(self, _link: str = "") -> None:
        from .settings import TRACKING
        window = self.window()
        if hasattr(window, "show_page"):
            window.show_page("Settings")
            window.settings_page.show_section(TRACKING)
            window.settings_page.open_characters()   # the character picker

    def _show_charts(self, d: SessionDetails) -> None:
        self.share.set_data((d.playing, d.total) if d.total else None)
        highlight = len(d.map_seconds) - 1 if d.running else -1
        self.spark_maps.set_data((d.map_seconds, highlight) if d.map_seconds else None)
        self.spark_rate.set_data(d.rate if len(d.rate) >= 2 else None)
        self.range.set_data((d.fastest, d.median, d.slowest)
                            if d.median and d.fastest is not None else None)
        self.map_chart.set_data(MapBars(d.map_seconds, d.map_deaths, d.running, d.median))
        self.median_key.setText(f"median {format_duration(d.median)}" if d.median
                                else "median")

    def _show_time(self, slices: tuple[TimeSlice, ...]) -> None:
        total = sum(s.seconds for s in slices) or 1
        playing = sum(s.seconds for s in slices if s.playing)
        self.donut.set_data((tuple((s.key, s.seconds) for s in slices),
                             f"{int(100 * playing / total + 0.5)}%", "playing"))
        rows = []
        for is_playing in (True, False):
            section = [s for s in slices if s.playing == is_playing]
            if not section:
                continue
            seconds = sum(s.seconds for s in section)
            rows.append([None, ("Playing" if is_playing else "Not playing", "muted", "label"),
                         (format_duration(seconds), "muted", "figureSmall"), ""])
            for s in section:
                rows.append([s.key, s.label, s.time, f"{s.percent}%" if s.percent else "<1%"])
                for name, time in s.parts:      # only a real split, each part with its time
                    rows.append([None, ("   " + name, "help", "small"),
                                 (time, "help", "figureSmall"), ""])
        self.time_table.set_rows(rows)

    def _show_empty(self, view: SessionView) -> None:
        self.empty_title.setText(view.title)
        self.empty_text.setText(view.empty)
        row = self.app.store.latest_session()   # one small query, only when the state appears
        self._latest_id = row["id"] if row is not None else None
        line = last_session_line(row)
        self.last_link.set_link(f"{line} →" if line else "")
        self.last_link.setVisible(bool(line))
        self.body.setCurrentIndex(1)

    def _open_stored(self, _link: str = "") -> None:
        if getattr(self, "_latest_id", None) is None:
            return
        self._stored = self.app.store.load_session(self._latest_id)
        self.refresh()

    def _close_stored(self, _link: str = "") -> None:
        self._stored = None
        self.refresh()

    def _restart_clicked(self) -> None:
        if self.confirm(RESTART_QUESTION):
            self.app.restart_session()
            self._shown = None   # the new session's figures at once
            self.refresh()

    def confirm(self, text: str) -> bool:
        """A short Yes / Cancel question (tests replace it)."""
        answer = QMessageBox.question(self, "Restart session", text,
                                      QMessageBox.StandardButton.Yes
                                      | QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Cancel)
        return answer == QMessageBox.StandardButton.Yes

    def _open_runs(self, _link: str = "") -> None:
        window = self.window()
        if hasattr(window, "show_page"):
            window.show_page("Runs")
