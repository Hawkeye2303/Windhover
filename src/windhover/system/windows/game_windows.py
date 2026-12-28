"""The in-game windows on Windows. Qt's own flags are enough there (a tool window that stays on top
and shows without activating), so only one question has an answer here."""
from PySide6.QtGui import QGuiApplication


def on_a_real_screen() -> bool:
    return QGuiApplication.platformName() == "windows"


def prepare() -> None:
    pass


def started() -> None:
    pass


def bring_app_to_front() -> None:
    pass


def over_the_game(window) -> None:
    pass
