"""About page (v0.34.2, the redesign's page style; docs/ui.md "What this tool reads and
About"): the app, its version, updates (v0.75.0, docs/installer.md "Updates"), the licence
(MIT), credits and GGG's notice."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QVBoxLayout, QWidget

from ... import APP_NAME, app_version
from ... import release_notes, updater
from .. import kit
from .common import page_column
from .reads import NOT_AFFILIATED, TRADE_SITE_NOTE, regex_credit

LICENCE = (f"Copyright (c) 2026 The {APP_NAME} contributors. MIT licence: you may use, copy, "
           "change and share this program, keeping the copyright and licence notice with it. "
           "It comes WITHOUT WARRANTY of any kind. The full text is the <i>LICENSE</i> file in "
           "this tool's folder; third-party parts and their licences are in "
           "<i>THIRD_PARTY_NOTICES.md</i>.")
CREDITS = ("{regex} The interface uses PySide6 / Qt for Python (LGPLv3). Details and the "
           "adapted files: <i>THIRD_PARTY_NOTICES.md</i>.")
WHAT = ("A personal Path of Exile 2 overlay: map and session tracking from the game log, a "
        "price checker, a currency exchange window, a Path of Building comparison, saved "
        "search regexes with regex builders, and a hideout hotkey. Local-first: no accounts, "
        "no telemetry; everything stays in this tool's userdata folder.")
TEXT_WIDTH = 880
UPDATES = ("Asks GitHub for this repository's latest release when you click Check for "
           "updates, at start, and every 10 minutes while this app runs when the boxes below "
           "are ticked: one small request each time. Nothing is downloaded or installed "
           "without your click.")
NOTES_SHOWN = 4000   # characters of a release's notes shown here


def _part(title: str, body: QWidget) -> kit.Panel:
    col = QVBoxLayout()
    col.setSpacing(10)
    col.addWidget(kit.Heading(title))
    col.addWidget(body)
    return kit.Panel(col)


class AboutPage(QWidget):
    live = False

    def __init__(self, app=None):
        super().__init__()
        name = kit.text(APP_NAME, "accent", "pageTitle")
        name.setTextFormat(Qt.TextFormat.PlainText)
        self.version = kit.text(f"Version {app_version()}", "muted", "small")
        what = kit.text(WHAT, "", "body", wrap=True)
        names = kit.vbox(name, self.version, 6, what, spacing=4)
        top = QHBoxLayout()
        top.setSpacing(24)
        top.addWidget(kit.AppMark(64), 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(names, 1)
        intro = kit.Panel(top)

        licence = kit.text(LICENCE, "", "body", wrap=True)
        licence.setTextFormat(Qt.TextFormat.RichText)
        self.credits = kit.LinkText(CREDITS.format(regex=regex_credit()), "", "body")
        notice = kit.text(NOT_AFFILIATED + "\n\n" + TRADE_SITE_NOTE, "", "body", wrap=True)

        body = QWidget()
        body.setMaximumWidth(TEXT_WIDTH)
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(16)
        col.addWidget(intro)
        self.updates = UpdatesPanel(app) if app is not None else None
        if self.updates is not None:
            col.addWidget(_part("Updates", self.updates))
        for title, text in (("Licence", licence), ("Credits", self.credits),
                            ("Notice", notice)):
            col.addWidget(_part(title, text))
        col.addStretch(1)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(body, 1)
        row.addStretch(0)
        page_column(self, kit.PageHeader("About")).addLayout(row, 1)

    def refresh(self) -> None:
        if self.updates is not None:
            self.updates.refresh()


class UpdatesPanel(QWidget):
    """Check for updates, the newer release's notes, Download and install (the installed
    app) or Open the release page (from source), the daily check and the repository."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.about = kit.text(UPDATES, "muted", "small", wrap=True)
        self.status = kit.text("", "", "body", wrap=True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.check = kit.button("Check for updates", "primary")
        self.check.clicked.connect(self._check)
        self.install = kit.button("Download and install", "primary",
                                  "Downloads the installer, checks its SHA-256 and signature, "
                                  "closes this app and runs it; the app starts again after.")
        self.install.clicked.connect(self._install)
        self.page = kit.button("Open the release page", "",
                               "Opens the release on GitHub in your browser.")
        self.page.clicked.connect(self._open_page)
        self.cancel = kit.button("Cancel", "quiet")
        self.cancel.clicked.connect(app.cancel_update_download)
        self.progress = kit.text("", "muted", "small")
        self.notes_title = kit.text("", "", "label")
        self.notes = kit.text("", "", "body", wrap=True)
        self.notes.setTextFormat(Qt.TextFormat.PlainText)
        self.notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.daily = QCheckBox("Check for updates once a day at start")
        self.daily.setToolTip("On by default. One request to GitHub at start, at most once "
                              "a day. Untick this and the box below, and only the button checks.")
        self.daily.toggled.connect(self._daily_toggled)
        self.periodic = QCheckBox("Check for updates every 10 minutes")
        self.periodic.setToolTip(
            "On by default. While this app runs: one small request to GitHub at start and "
            "every 10 minutes (an unchanged answer is tiny). A new version shows the banner "
            "and one notification, never over the game; nothing is downloaded until you "
            "click. Untick it and only the check at start remains.")
        self.periodic.toggled.connect(self._periodic_toggled)
        self.repository = kit.LineField(
            "The GitHub repository whose releases are checked: owner/name or its address. "
            "Empty: the default.")
        self.repository.setPlaceholderText(updater.DEFAULT_REPOSITORY)
        self.repository.editingFinished.connect(self._repository_set)
        self.repository_note = kit.text("", "muted", "small", wrap=True)

        buttons = kit.hbox(self.check, self.install, self.page, self.cancel, self.progress,
                           spacing=8)
        buttons.addStretch(1)
        repo = kit.hbox(kit.text("Repository", "", "label"), spacing=8)
        repo.addWidget(self.repository, 1)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        for item in (self.about, self.status, buttons, self.notes_title, self.notes,
                     self.daily, self.periodic, repo, self.repository_note):
            if isinstance(item, QWidget):
                col.addWidget(item)
            else:
                col.addLayout(item)
        app.on_update_changed = self.refresh
        self.refresh()

    def refresh(self) -> None:
        app = self.app
        busy = app.update_busy()
        downloading = app._update_download is not None
        release = app.update_release
        self.status.setText(app.update_message or self._last_check())
        self.check.setEnabled(not busy)
        self.check.setText("Checking…" if app._update_job is not None else "Check for updates")
        self.install.setVisible(release is not None and updater.can_install())
        self.install.setEnabled(not busy)
        self.page.setVisible(release is not None and bool(release.page))
        self.cancel.setVisible(downloading)
        self.progress.setVisible(downloading)
        if not downloading:
            self.progress.setText("")
        notes = release_notes.plain(release.notes) if release is not None else ""
        shown = bool(notes)
        self.notes_title.setVisible(shown)
        self.notes.setVisible(shown)
        if shown:
            self.notes_title.setText(f"What's new in {release.version}")
            if len(notes) > NOTES_SHOWN:
                notes = notes[:NOTES_SHOWN].rstrip() + " …"
            self.notes.setText(notes)
        self.daily.blockSignals(True)
        self.daily.setChecked(app.settings.update_check_daily)
        self.daily.blockSignals(False)
        self.periodic.blockSignals(True)
        self.periodic.setChecked(app.settings.update_check_periodic)
        self.periodic.blockSignals(False)
        if not self.repository.hasFocus():
            self.repository.setText(app.settings.update_repository)

    def _last_check(self) -> str:
        last = self.app.settings.update_last_check
        return f"Last checked {last.replace('T', ' ')[:16]} UTC." if last else "Not checked yet."

    def _check(self) -> None:
        self.app.check_for_updates()
        self.refresh()

    def _install(self) -> None:
        if self.app.install_update(self._progress):
            self.refresh()

    def _progress(self, done: int, total: int) -> None:
        mb = 1024 * 1024
        self.progress.setText(f"{done / mb:.1f} of {total / mb:.1f} MB" if total
                              else f"{done / mb:.1f} MB")

    def _open_page(self) -> None:
        release = self.app.update_release
        if release is not None and release.page.startswith("https://github.com/"):
            QDesktopServices.openUrl(QUrl(release.page))

    def _daily_toggled(self, on: bool) -> None:
        self.app.settings.update_check_daily = on
        self.app.settings.save(self.app.settings_path)

    def _periodic_toggled(self, on: bool) -> None:
        self.app.set_periodic_update_check(on)
        self.app.settings.save(self.app.settings_path)

    def _repository_set(self) -> None:
        text = self.repository.text().strip()
        if not text:
            value = ""
        else:
            try:
                slug = updater.repository_slug(text)
            except ValueError:
                self.repository_note.setText("Not a GitHub repository: write owner/name or "
                                             "https://github.com/owner/name. Nothing changed.")
                return
            default = updater.repository_slug(updater.DEFAULT_REPOSITORY)
            value = "" if slug.lower() == default.lower() else slug
        self.repository_note.setText("")
        if value != self.app.settings.update_repository:
            self.app.settings.update_repository = value
            self.app.settings.save(self.app.settings_path)
            self.app.update_release = None
            self.app.update_message = ""
        self.refresh()
