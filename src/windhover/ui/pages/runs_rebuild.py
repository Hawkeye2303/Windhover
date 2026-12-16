"""The Runs page's "Rebuild from Client.txt" (v0.49.0; docs/tracking.md 4b "Rebuild from
Client.txt", docs/ui.md "Runs").

Opened from the page's small menu ("More ▾"), never from a button on the page, so it can't be
started by accident. Pick a range (today, the last 7 days or from-to dates); its size in
Client.txt shows at once (a few small reads); "Read Client.txt" reads it on a worker thread
with progress and Cancel; the preview lists the runs to add, to correct, already there, only
in your data (kept) and running now. Nothing is written until Apply, which backs the
database up first and says how to restore it. Every step is a click: no timer, nothing in
the background.
"""
from datetime import date, datetime
from statistics import median

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import QDateEdit, QProgressBar, QSizePolicy, QVBoxLayout, QWidget

from ... import rebuild
from .. import kit
from ..history_view import sub_area_text
from ..run_table import (AREAS, COLUMNS, DEATHS, LEAGUE, LEVEL, MONEY, NAME, START, TIME,
                         TYPE, Row, RunTable)
from ..view_model import format_duration, type_label

RANGES = [("today", "Today"), ("week", "Last 7 days"), ("dates", "Dates"),
          ("all", "Whole log")]
"""'all': the whole Client.txt, also opened by Settings → History → Import history
(1.0.1.38: the import goes through this preview, so it never deletes a run or changes a
league set by hand)."""
READ_RATE = 80 * 1024 * 1024
"""Bytes per second the read managed on the sample log (215 MB in 2.5 s), for the estimate."""
INTRO = ("Reads part of Client.txt again with the current tracking rules and shows what it "
         "finds. Nothing changes until you press Apply. Apply only adds runs the app missed "
         "and fixes runs it stored cut short; it never deletes a run and never changes a "
         "league or run type you set, nor a run you ended with End map.")
GROUPS = (("add", "To add"), ("correct", "To correct"), ("same", "Already there"),
          ("kept", "Only in your data: kept"), ("running", "Running now: left to live tracking"))
APPLIED = {"add": "Added", "correct": "Corrected"}


class RebuildPanel(QWidget):
    back = Signal()        # "Back to runs"
    applied = Signal()     # Apply wrote something: the runs shown are out of date

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.plan = None
        self._span = None
        self._applied = False

        heading = kit.text("Rebuild from Client.txt", "", "heading")
        self.back_button = kit.button("Back to runs", "quiet")
        self.back_button.clicked.connect(self.go_back)
        head = kit.BaselineRow(heading, spacing=12, stretch_at=1)
        head.add(self.back_button)
        intro = kit.text(INTRO, "help", "small", wrap=True)

        self.kind = kit.Segmented(RANGES)
        self.kind.changed.connect(self._range_changed)
        today = QDate.currentDate()
        self.first = self._date_field(today.addDays(-6))
        self.last = self._date_field(today)
        self.dates = kit.BaselineRow(kit.text("From", "muted", "label"), self.first,
                                     kit.text("to", "muted", "label"), self.last, spacing=8)
        self.dates.hide()
        self.read_button = kit.button("Read Client.txt", "primary")
        self.read_button.clicked.connect(self.read)
        self.progress = QProgressBar(minimum=0, maximum=1000, textVisible=False)
        self.progress.setMinimumWidth(80)
        self.progress.hide()
        self.cancel_button = kit.button("Cancel")
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.hide()
        range_row = kit.hbox(self.kind, self.dates, spacing=14)
        range_row.addStretch(1)
        range_row.addWidget(self.progress, 1)
        range_row.addWidget(self.cancel_button)
        range_row.addWidget(self.read_button)
        self.size_line = kit.text("", "muted", "small", wrap=True)
        self.status = kit.text("", "muted", "body", wrap=True)
        self.status.hide()

        self.summary = kit.text("", "", "strong", wrap=True)
        self.notes = kit.text("", "warn", "small", wrap=True)
        self.notes.hide()
        self.table = RunTable()
        self.table.setSelectionMode(RunTable.SelectionMode.NoSelection)
        for column in MONEY:   # a preview has no loot; League areas holds its corrections
            self.table.setColumnHidden(column, True)
        self.table.setMinimumHeight(90)
        self.empty = kit.text("", "muted", "body", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.backup_note = kit.text("", "help", "small", wrap=True)
        self.backup_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.apply_button = kit.button("Apply", "primary")
        self.apply_button.clicked.connect(self.apply)
        bottom = kit.hbox(spacing=14)
        bottom.addWidget(self.backup_note, 1)
        bottom.addWidget(self.apply_button, 0, Qt.AlignmentFlag.AlignTop)

        inner = QVBoxLayout()
        inner.setSpacing(10)
        inner.addWidget(head)
        inner.addWidget(intro)
        inner.addLayout(range_row)
        inner.addWidget(self.size_line)
        inner.addWidget(self.status)
        inner.addWidget(kit.divider())
        inner.addWidget(self.summary)
        inner.addWidget(self.notes)
        inner.addWidget(self.table, 1)
        inner.addWidget(self.empty, 1)
        inner.addWidget(kit.divider())
        inner.addLayout(bottom)
        self.panel = kit.Panel(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.panel)
        self._show_plan()

    @staticmethod
    def _date_field(value: QDate) -> QDateEdit:
        field = QDateEdit(value)
        field.setDisplayFormat("d MMM yyyy")
        field.setMaximumDate(QDate.currentDate())
        kit.font_role(field, "figure")
        return field

    # ---- the range ----
    def open(self) -> None:
        """Shown from the page's menu: the range as it was, its size measured again."""
        today = QDate.currentDate()
        for field in (self.first, self.last):
            field.setMaximumDate(today)
        if not self.reading:
            self._range_changed()

    def open_whole_log(self) -> None:
        """Settings → History → Import history: the whole Client.txt picked, its size
        measured; reading still waits for the click on Read Client.txt."""
        if self.reading:
            return
        self.kind.set_value("all")
        self.open()

    def range(self) -> rebuild.Range:
        def as_date(field: QDateEdit) -> date:
            d = field.date()
            return date(d.year(), d.month(), d.day())
        return rebuild.day_range(self.kind.value(), date.today(), as_date(self.first),
                                 as_date(self.last))

    def _range_changed(self) -> None:
        self.dates.setVisible(self.kind.value() == "dates")
        self.plan = None
        self._applied = False
        self.status.hide()
        self._measure()
        self._show_plan()

    def _measure(self) -> None:
        rng = self.range()
        span, problem = self.app.rebuild_measure(rng)
        self._span = span
        if span is None:
            self.size_line.setText(problem)
        elif span.first_time is None:
            self.size_line.setText("Client.txt is empty.")
        elif span.bytes == 0:
            self.size_line.setText(f"{rng.label}: Client.txt has nothing in this range"
                                   + (f" (it begins on {span.first_time:%d %b %Y})."
                                      if span.cut_before(rng) else "."))
        else:
            seconds = max(1, round(span.bytes / READ_RATE))
            self.size_line.setText(f"{rng.label}: {rebuild.mb(span.bytes)} of Client.txt, "
                                   f"about {seconds} s to read.")
        self.read_button.setEnabled(span is not None and span.bytes > 0 and not self.reading)

    # ---- reading ----
    @property
    def reading(self) -> bool:
        return self.app.rebuild_job is not None

    def read(self) -> None:
        problem = self.app.start_rebuild(self.range())
        if problem:
            self._status(problem, False)
            return
        job = self.app.rebuild_job
        job.progressed.connect(lambda f: self.progress.setValue(int(f * 1000)))
        job.finished.connect(self._read_finished)
        self.plan = None
        self._applied = False
        self.progress.setValue(0)
        self._busy(True)
        self._status("Reading Client.txt…", None)
        self._show_plan()

    def cancel(self) -> None:
        if self.app.rebuild_job is not None:
            self.app.rebuild_job.cancel()
            self._status("Cancelling…", None)

    def _read_finished(self) -> None:
        if self.app.rebuild_job is None:   # already handled (the app quitting)
            return
        plan, message = self.app.finish_rebuild_read()
        self._busy(False)
        self.plan = plan
        if plan is None:
            self._status(message, False if "failed" in message else None)
        else:
            self.status.hide()
        self._show_plan()

    def _busy(self, on: bool) -> None:
        self.progress.setVisible(on)
        self.cancel_button.setVisible(on)
        self.read_button.setEnabled(not on and self._span is not None and self._span.bytes > 0)
        self.kind.setEnabled(not on)
        self.dates.setEnabled(not on)

    def go_back(self) -> None:
        self.cancel()
        self.back.emit()

    # ---- the preview and Apply ----
    def apply(self) -> None:
        if self.plan is None:
            return
        ok, message, plan = self.app.apply_rebuild(self.plan)
        self.plan = plan
        if ok and plan.changes:
            self._applied = True
            self.applied.emit()
        self._status(message, ok)
        self._show_plan()

    def show_applied(self, plan, message: str) -> None:
        """A plan someone else already wrote (the start's catch-up, v0.50.0), shown as after
        Apply: its groups as Added and Corrected, Apply off."""
        self.plan = plan
        self._applied = True
        self._status(message, True)
        self._show_plan()

    def _status(self, text: str, ok: bool | None) -> None:
        kit.set_prop(self.status, "role", {True: "good", False: "bad", None: "muted"}[ok])
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def _show_plan(self) -> None:
        plan = self.plan
        has = plan is not None
        self.summary.setText(rebuild.summary(plan, self._applied) if has else
                             "Pick a range and read Client.txt: the preview shows here.")
        kit.set_prop(self.summary, "role", "" if has else "muted")
        notes = plan.notes if has else []
        self.notes.setText(" ".join(notes))
        self.notes.setVisible(bool(notes))
        rows = self.rows() if has else []
        self.table.set_rows(rows)
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.empty.setText("" if not has else "No runs in this range.")
        can_apply = has and plan.changes > 0 and not self._applied
        self.apply_button.setEnabled(can_apply)
        self.apply_button.setText("Applied" if self._applied else "Apply")
        backup = getattr(self.app, "last_backup", None) if self._applied else None
        self.backup_note.setText(
            ("Applied. " if self._applied else
             f"Apply first backs up the database to {backup_target(self.app.backup_dir)}. ")
            + rebuild.restore_note(backup, self.app.db_path))

    # ---- the table's rows ----
    def rows(self) -> list[Row]:
        plan = self.plan
        days = (plan.rng.end - plan.rng.start).days > 1
        groups = {"add": [(c.run, c) for c in plan.add],
                  "correct": [(c.run, c) for c in plan.correct],
                  "same": [(c.run, c) for c in plan.same],
                  "kept": [(s, None) for s in plan.kept],
                  "running": [(r, None) for r in plan.running]}
        scales = _scales([item for items in groups.values() for item, _c in items])
        rows: list[Row] = []
        for key, title in GROUPS:
            title = APPLIED.get(key, title) if self._applied else title
            items = groups[key]
            if not items:
                continue
            total = sum(_seconds(item) for item, _c in items)
            rows.append(Row(title=f"{title}", summary=f"{len(items):,} · {format_duration(total)}"))
            rows += [self._row(key, item, change, days, scales) for item, change in items]
        return rows

    def _row(self, key: str, item, change, days: bool, scales: dict) -> Row:
        started: datetime = item.started_at
        seconds = _seconds(item)
        cells = [""] * len(COLUMNS)
        tones = [""] * len(COLUMNS)
        cells[START] = f"{started:%d %b %H:%M}" if days else f"{started:%H:%M}"
        cells[NAME] = item.area_name or item.area_id
        cells[TYPE] = type_label(item.run_type)
        cells[LEVEL] = str(item.area_level)
        cells[TIME] = format_duration(seconds)
        cells[DEATHS] = str(_deaths(item, change))
        cells[AREAS] = _areas(item)
        cells[LEAGUE] = item.league or "–"
        tones[START] = tones[LEAGUE] = "muted"
        tones[TYPE] = "muted" if cells[TYPE] == "Map" else ""
        tones[DEATHS] = "bad" if cells[DEATHS] != "0" else "muted"
        tones[AREAS] = "muted" if cells[AREAS] == "–" else ""
        tip = None
        if key == "add":
            tones[NAME] = "good"
        elif key == "correct":
            stored = change.stored
            before = stored.seconds + sum(stored.sub_areas.values())
            if "time" in change.fixes or "league areas" in change.fixes:
                cells[TIME] = f"{format_duration(before)} → {format_duration(seconds)}"
            cells[AREAS] = rebuild.fix_text(change)
            tones[AREAS] = "accent"
            tip = "Corrects: " + rebuild.fix_text(change) + "."
        if change is not None and change.notes:
            kept = [n for n in change.notes if n in ("league", "run type")]
            if kept:
                tip = ((tip + " ") if tip else "") + (
                    f"Kept as you have it: {' and '.join(kept)} "
                    f"({change.stored.league or '–'}, {type_label(change.stored.run_type)}).")
                cells[LEAGUE] = change.stored.league or "–"
                cells[TYPE] = type_label(change.stored.run_type)
            if "End map" in change.notes:
                tip = "Ended with End map: kept as it is."
        if key == "kept":
            tip = "In your data, not in this part of Client.txt: kept as it is."
        elif key == "running":
            tip = "Running now: live tracking stores it."
            tones[TIME] = "good"
        scale = scales.get(item.run_type, seconds or 1.0)
        return Row(cells=tuple(cells), tones=tuple(tones), fraction=seconds / scale,
                   live=key == "running", extra={"tip": tip, "bar_tip": None})


def backup_target(folder) -> str:
    """Where Apply's backup goes, shown in the preview before Apply (Store.backup's
    name: windhover-<date>-<time>.db)."""
    return f"{folder}\\windhover-<date>-<time>.db"


def _sub_seconds(item) -> float:
    """League areas' time: a stored run keeps plain seconds, a replayed one SubAreas."""
    if isinstance(item, rebuild.StoredRun):
        return sum(item.sub_areas.values())
    return item.sub_area_seconds


def _seconds(item) -> float:
    return item.seconds + _sub_seconds(item)


def _areas(item) -> str:
    if not item.sub_areas:
        return "–"
    types = (item.sub_types if isinstance(item, rebuild.StoredRun)
             else [s.run_type for s in item.sub_areas.values()])
    return sub_area_text({"sub_area_count": len(item.sub_areas),
                          "sub_area_types": ",".join(types),
                          "sub_area_seconds": _sub_seconds(item)})


def _deaths(item, change) -> int:
    """Own deaths in the run (a stored run only kept: not counted here)."""
    return item.deaths if isinstance(item, rebuild.Run) else 0


def _scales(items) -> dict:
    times: dict = {}
    for item in items:
        times.setdefault(item.run_type, []).append(_seconds(item))
    return {kind: max(1.0, 2.0 * median(values)) for kind, values in times.items()}
