"""The main window's one-time note "New: prices in Ritual and on Runeshape rewards" (1.0.16.26).

The two screen settings (Settings → Hotkeys) are on in a new install, whose setup says so. An
update never turns them on: players from before get this card once, in the main window only
(never over the game, never a notification), with a button that turns on what is off, and what
that does in the setup's own words. Shown while the main window is visible, it doesn't come back
at another start.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from . import kit
from .first_setup import SCREEN_HOW
from .themes import theme_of

TITLES = {"both": "New: prices in the Ritual window and on Runeshape rewards.",
          "ritual": "New: prices in the Ritual window.",
          "runeshape": "New: prices on Runeshape rewards."}
BUTTONS = {"both": "Turn both on", "ritual": "Turn it on", "runeshape": "Turn it on"}
LATER = "Not now"
LATER_TIP = "Settings → Hotkeys has both, under the price key."


class ScreenNote(kit.Themed, QWidget):
    def __init__(self, app, parent: QWidget | None = None):
        super().__init__(parent)
        self.app = app
        self.what = ""
        self.title = kit.text("", "", "strong")
        self.words = kit.text(SCREEN_HOW, "help", "small", wrap=True)
        self.problem = kit.text("", "warn", "small", wrap=True)
        self.turn_on = kit.button("", "primary")
        self.turn_on.clicked.connect(self._turn_on)
        self.later = kit.button(LATER, "quiet", LATER_TIP)
        self.later.clicked.connect(lambda: self._close(False))
        column = QVBoxLayout(self)
        column.setContentsMargins(22, 13, 20, 9)
        column.setSpacing(3)
        top = kit.hbox(self.title, None, self.turn_on, self.later, spacing=10)
        column.addLayout(top)
        column.addWidget(self.words)
        column.addWidget(self.problem)
        self.problem.hide()
        self.hide()

    def refresh(self) -> None:
        """Shows it when it is wanted; it counts as shown once the window is visible."""
        self.what = self.app.screen_note_wanted()
        self.setVisible(bool(self.what))
        if self.what:
            self.title.setText(TITLES[self.what])
            self.turn_on.setText(BUTTONS[self.what])
            if self.window().isVisible():
                self.app.screen_note_seen()

    def _turn_on(self) -> None:
        self._close(True)

    def _close(self, turn_on: bool) -> None:
        problem = self.app.close_screen_note(turn_on)
        self.problem.setText(problem)      # Windows without English text recognition
        self.problem.setVisible(bool(problem))
        if problem:
            self.app.main_window.refresh_screen_note()

    def paintEvent(self, event) -> None:   # noqa: N802 (Qt's name)
        """The same quiet card as "New character seen" (ui/character_hint.py)."""
        t = theme_of(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(8.5, 6.5, -8.5, -2.5)
        path = QPainterPath()
        path.addRoundedRect(r, t.radius, t.radius)
        p.fillPath(path, QColor(t.surface))
        p.setPen(QPen(QColor(t.edge), 1))
        p.drawPath(path)
        p.end()
