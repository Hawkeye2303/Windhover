"""The main window's update banner (1.0.0.1, docs/installer.md "Updates").

A newer release found by a check (the one at start or About's click) was only a 60-second
note on the overlay, hidden at start, and a line on About: a player missed it. The banner
sits above every page of the main window while a newer release is known: the version, one
short line from its notes, and **Download and install** right there (the installed app; from
source **Open the release page**), **What's new** (About) and a ✕ that hides it until the
next start. The download is the app's own (`OverlayApp.install_update`: SHA-256 and signature
checked before anything runs); nothing here asks the network by itself.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from .. import APP_NAME, updater
from . import kit
from .themes import theme_of

NOTE_CHARS = 160
"""The banner's note: the first line of the release notes, cut to this."""
NO_NOTE = "About → Updates shows what's new."


def short_note(notes: str) -> str:
    """The first line of a release's notes that says something (headings, rules and list
    marks left out, Markdown's emphasis taken off), cut to NOTE_CHARS."""
    for line in (notes or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or set(line) <= set("-=*_ "):
            continue
        line = re.sub(r"^([-*+]|\d+[.)])\s+", "", line)
        line = re.sub(r"(\*\*|__|`)", "", line).strip()
        if line:
            return line if len(line) <= NOTE_CHARS else line[:NOTE_CHARS - 1].rstrip() + "…"
    return NO_NOTE


class UpdateBanner(kit.Themed, QWidget):
    def __init__(self, app, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("updateBanner")
        self.app = app
        self.title = kit.text("", "accent", "strong")
        self.note = kit.Elided("", "muted", "small")
        self.progress = kit.text("", "muted", "small")
        self.cancel = kit.button("Cancel", "quiet")
        self.cancel.clicked.connect(app.cancel_update_download)
        self.more = kit.button("What's new", "link", "About → Updates: the whole release notes")
        self.more.clicked.connect(self._show_about)
        self.page = kit.button("Open the release page", "",
                               "Opens the release on GitHub in your browser.")
        self.page.clicked.connect(self._open_page)
        self.install = kit.button("Download and install", "primary",
                                  "Downloads the installer, checks its SHA-256 and signature, "
                                  "closes this app and runs it; the app starts again after.")
        self.install.clicked.connect(self._install)
        self.dismiss = QPushButton("✕", self, objectName="icon")
        self.dismiss.setToolTip("Hide until the next start (About → Updates keeps it)")
        self.dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss.clicked.connect(self._close)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self.title)
        words.addWidget(self.note)
        row = QHBoxLayout(self)
        row.setContentsMargins(22, 13, 18, 9)
        row.setSpacing(10)
        row.addLayout(words, 1)
        for w in (self.progress, self.cancel, self.more, self.page, self.install, self.dismiss):
            row.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        self.hide()
        self.refresh()

    def wanted(self) -> bool:
        """Shown while a newer release is known and the ✕ wasn't clicked since the start."""
        return self.app.update_release is not None and not self.app.update_banner_closed

    def refresh(self) -> None:
        app = self.app
        release = app.update_release
        if not self.wanted():
            self.setVisible(False)
            return
        downloading = app._update_download is not None
        self.title.setText(f"{APP_NAME} {release.version} is available")
        message = app.update_message
        failed = bool(message) and not downloading and message != (
            f"{APP_NAME} {release.version} is available.")
        note = message if failed else short_note(release.notes)
        self.note.setText(note)
        self.note.setToolTip(release.notes.strip() or note)
        installable = updater.can_install()
        self.install.setVisible(installable)
        self.install.setEnabled(not app.update_busy())
        self.page.setVisible(not installable and bool(release.page))
        self.cancel.setVisible(downloading)
        self.progress.setVisible(downloading)
        if not downloading:
            self.progress.setText("")
        self.setVisible(True)

    def _install(self) -> None:
        if self.app.install_update(self._progress):
            self.progress.setText("Downloading…")
            self.refresh()

    def _progress(self, done: int, total: int) -> None:
        mb = 1024 * 1024
        self.progress.setText(f"{done / mb:.1f} of {total / mb:.1f} MB" if total
                              else f"{done / mb:.1f} MB")

    def _open_page(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        release = self.app.update_release
        if release is not None and release.page.startswith("https://github.com/"):
            QDesktopServices.openUrl(QUrl(release.page))

    def _show_about(self) -> None:
        window = self.app.main_window
        if window is not None:
            window.show_page("About")

    def _close(self) -> None:
        self.app.update_banner_closed = True
        window = self.app.main_window
        if window is not None:
            window.refresh_update_banner()
        else:
            self.refresh()

    def paintEvent(self, event) -> None:   # noqa: N802 (Qt's name)
        """A raised card with the accent's edge and a bar on its left (theme tokens only)."""
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(8.5, 6.5, -8.5, -2.5)
        path = QPainterPath()
        path.addRoundedRect(r, t.radius, t.radius)
        p.fillPath(path, QColor(t.raised))
        p.setPen(QPen(QColor(t.accent), 1))
        p.drawPath(path)
        p.setClipPath(path)
        p.fillRect(QRectF(r.left(), r.top(), 4, r.height()), QColor(t.accent))
        p.end()
