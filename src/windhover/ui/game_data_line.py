"""The main window's line "game data is missing" (1.0.20.8).

The Linux Flatpak and a source copy come without the game's texts: the names of currency and other
exchange items, and the regex data. Until the player has made them, this quiet card above the pages
says what is missing and leads to Settings → Game data. It is there from the end of the first setup
on, also for players who installed before it existed, and goes as soon as the data is there. No
pop-up, nothing over the game, nothing is downloaded by it. The installer brings both, so on Windows
it never shows.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import kit
from .themes import theme_of

TEXTS = {
    ("names",): "Item names are missing, so currency isn't recognised by name.",
    ("regex",): "Regex data is missing. The regex builders and Find upgrades need it.",
    ("names", "regex"): "Item names and regex data are missing: price checks and the Regex page need them."}
WHILE_RUNNING = {
    ("names",): "Item names are missing. An update is running.",
    ("regex",): "Regex data is missing. An update is running.",
    ("names", "regex"): "Item names and regex data are missing. An update is running."}
BUTTON = "Settings → Game data"


class GameDataLine(kit.Themed, QWidget):
    def __init__(self, app, parent: QWidget | None = None):
        super().__init__(parent)
        self.app = app
        self.missing: tuple[str, ...] = ()
        self.words = kit.Elided("", "", "body")
        self.button = kit.button(BUTTON)
        self.button.clicked.connect(app.open_game_data)
        row = kit.hbox(spacing=12)
        row.setContentsMargins(22, 13, 20, 9)
        row.addWidget(self.words, 1, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.button)
        self.setLayout(row)
        self.hide()

    def refresh(self) -> None:
        self.missing = self.app.missing_game_data()
        self.setVisible(bool(self.missing))
        if self.missing:
            busy = (self.app.update_everything.running or self.app.names_task.running
                    or self.app.regex_data_task.running)
            self.words.setText((WHILE_RUNNING if busy else TEXTS)[self.missing])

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
