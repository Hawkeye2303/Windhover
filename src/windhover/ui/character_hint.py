"""The main window's "New character seen" hint (feature/char-suggestions,
docs/discord-presence.md "Seen in your log").

One calm card above the pages, in the main window only (never over the game, never a
notification): "New character seen: Kestrel, Level 31 Witch. Add to My characters?" with
**Add**, **Not me** and a ✕. Shown for a name likely the user's own (its level-ups complete
from level 2, at least level 10: `LevelChain.hint_worthy`), not in My characters and not
hidden, **once per name**: shown while the main window is visible, it is never shown for that
name again. Nothing is added without the click on Add.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from . import kit
from .themes import theme_of

ADD_TIP = "Adds this name to My characters (Settings → Tracking), saved at once."
NOT_ME_TIP = "Never suggests this name again; Settings → Tracking → Hidden names undoes it."
CLOSE_TIP = "Close. Settings → Tracking still lists the name under Seen in your log."


def hint_text(chain) -> str:
    what = f"Level {chain.high} {chain.char_class}".rstrip()
    return f"New character seen: {chain.name}, {what}. Add to My characters?"


class CharacterHint(kit.Themed, QWidget):
    def __init__(self, app, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("characterHint")
        self.app = app
        self.chain = None
        self.text = kit.text("", "", "body")
        self.text.setToolTip("")
        self.add = kit.button("Add", "primary", ADD_TIP)
        self.add.clicked.connect(self._add)
        self.not_me = kit.button("Not me", "quiet", NOT_ME_TIP)
        self.not_me.clicked.connect(self._not_me)
        self.dismiss = QPushButton("✕", self, objectName="icon")
        self.dismiss.setToolTip(CLOSE_TIP)
        self.dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss.clicked.connect(self.app.close_character_hint)
        row = QHBoxLayout(self)
        row.setContentsMargins(22, 11, 18, 7)
        row.setSpacing(10)
        row.addWidget(self.text, 1)
        for w in (self.add, self.not_me, self.dismiss):
            row.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        self.hide()

    def refresh(self) -> None:
        """Shows the app's current hint, if any; marks it shown once the window is visible."""
        chain = self.app.character_hint()
        self.chain = chain
        if chain is None:
            self.setVisible(False)
            return
        self.text.setText(hint_text(chain))
        self.text.setToolTip(chain.chain_text())
        self.setVisible(True)
        if self.window().isVisible():
            self.app.character_hint_shown(chain.name)

    def _add(self) -> None:
        if self.chain is not None:
            name = self.chain.name
            self.app.close_character_hint()
            self.app.add_character(name)

    def _not_me(self) -> None:
        if self.chain is not None:
            self.app.hide_character(self.chain.name)

    def paintEvent(self, event) -> None:   # noqa: N802 (Qt's name)
        """A quiet card: the panel colour with the field edge (theme tokens only)."""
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
