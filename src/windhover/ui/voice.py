"""The Breach theme's voice (1.0.9.5; docs/ui.md "Breach"): a short "It That ..." line in a
serif above the plain words that say what happens, and the price window's heading "We That
Price Check". Only in a theme with the `voice` token; every other theme shows the plain words
alone and its usual heading. The plain words never change: the voice line is only added above
them (or, for the unrecognised lines, takes the heading's place).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSizePolicy

from .themes import Theme
from .widgets import Label

LINES = {
    "searching": "It That Searches…",      # above "Searching the trade site…"
    "none": "It That Was Not Found",       # above "No listings found."
    "wait": "It That Waits",               # above the trade site's limit (Search shows the wait)
    "lost": "It That Was Lost",            # above a failed search: the site's or the connection's
    "unknown": "It That Has No Name",      # the heading of the lines not recognised
    "few": "It That Is Scarce",            # beside "few listings"
    "remembers": "It That Remembers",      # above "Updating trade data…"
}

PRICE_HEADING = "Price check"
PRICE_HEADING_VOICE = "We That Price Check"
"""The price window's heading (capitals by its font role: "WE THAT PRICE CHECK · STANDARD")."""


def line(t: Theme, key: str) -> str:
    """The voice line for a situation, or "" (every theme without the voice, or no key)."""
    return LINES.get(key, "") if t.voice and key else ""


def price_heading(t: Theme, league: str | None = None) -> str:
    """The price window's heading: "Price check", "We That Price Check" with the voice; the
    league after it as before."""
    words = PRICE_HEADING_VOICE if t.voice else PRICE_HEADING
    return f"{words}  ·  {league}" if league else words


def section_title(t: Theme, title: str, unknown: str) -> str:
    """A section heading: the unrecognised lines' is "It That Has No Name" with the voice."""
    return LINES["unknown"] if t.voice and title == unknown else title


class VoiceLine(Label):
    """The voice line above the plain words: hidden while it has nothing to say (always in a
    theme without the voice). Big: centred and larger, above "No listings found."; small:
    beside "few listings"."""

    def __init__(self, small: bool = False):
        super().__init__(objectName="voice")
        self.small = small
        self.big = False
        self.key = ""
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.hide()

    def say(self, key: str, t: Theme, big: bool = False) -> None:
        """Show the line for `key` ("" hides it) in theme `t`."""
        from . import ingame
        self.key, self.big = key, big
        words = line(t, key)
        role = "voiceBig" if big else "voiceSmall" if self.small else "voice"
        ingame.role_font(self, role, t)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter if big
                          else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setContentsMargins(0, 18 if big else 0 if self.small else 2, 0, 0)
        if self.text() != words:
            self.setText(words)
        self.setVisible(bool(words))

    def retheme(self, t: Theme) -> None:
        self.say(self.key, t, self.big)
