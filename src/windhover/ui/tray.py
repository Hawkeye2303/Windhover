"""Tray icon: open the main window, quit. (The overlay is shown/hidden with its hotkey or in
Settings; the tray's "Show overlay" entry was removed at the maintainer's request 2026-12-06.)

The icon is the app's logo (v0.40.0): the main window theme's accent on a dark taskbar, its
darker ink on a light one; the app sets it (`OverlayApp.refresh_app_icon`) and checks the
taskbar's shade again when Windows' colours change and each time this menu opens.

Windows notifications (1.0.0.1): `notify` shows one through the tray icon (Windows' own
notification, which never takes the keyboard focus or opens a window); a click on it emits
`message_clicked` with the notification's kind ("setup", "update").

The menu follows the main window's theme (1.0.0.44, `set_theme`)."""
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import APP_NAME


class Tray(QObject):
    open_main_window = Signal()
    quit_requested = Signal()
    menu_opening = Signal()
    message_clicked = Signal(str)   # the kind of the notification the user clicked

    def __init__(self, icon: QIcon | None = None):
        super().__init__()
        self.icon = QSystemTrayIcon(icon or QIcon())
        self.menu = QMenu()
        self.open_action = QAction("Open main window", self.menu)
        self.open_action.triggered.connect(self.open_main_window)
        self.quit_action = QAction("Quit", self.menu)
        self.quit_action.triggered.connect(self.quit_requested)
        self.menu.addAction(self.open_action)
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)
        self.menu.aboutToShow.connect(self.menu_opening)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.icon.messageClicked.connect(self._message_clicked)
        self.sent: list[tuple[str, str, str]] = []   # (kind, title, text), for the tests
        self._kind = ""
        self.set_tooltip("")

    def show(self) -> None:
        self.icon.show()

    def hide(self) -> None:
        self.icon.hide()

    def notify(self, kind: str, title: str, text: str) -> None:
        """One Windows notification. Windows shows the newest one; a click on it emits
        message_clicked(kind)."""
        self.sent.append((kind, title, text))
        self._kind = kind
        if QSystemTrayIcon.supportsMessages():
            self.icon.showMessage(title, text, self.icon.icon(), 15000)

    def _message_clicked(self) -> None:
        if self._kind:
            self.message_clicked.emit(self._kind)

    def set_theme(self, t) -> None:
        """The menu in the main window's theme (a themes.Theme)."""
        from .styles import menu_qss
        self.menu.setStyleSheet(menu_qss(t))

    def set_icon(self, icon: QIcon) -> None:
        self.icon.setIcon(icon)

    def set_tooltip(self, detail: str) -> None:
        text = APP_NAME + (f"\n{detail}" if detail else "")
        if self.icon.toolTip() != text:
            self.icon.setToolTip(text)

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_main_window.emit()
