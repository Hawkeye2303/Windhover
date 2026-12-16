"""The updater's two worker threads (v0.75.0, updater.py): one check of the latest release,
and the checked download of its installer. Started through the app's Jobs (ui/jobs.py),
never on a timer: the check on About's click or once at start (when switched on), the
download only on the click "Download and install"."""
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .. import updater


class UpdateCheckJob(QThread):
    def __init__(self, repository: str, contact: str, transport=None, folder: Path | None = None):
        super().__init__()
        self.repository = repository
        self.contact = contact
        self.transport = transport
        self.folder = folder
        self.release: updater.Release | None = None
        self.message = ""

    def cancel(self) -> None:
        pass   # one short request; Jobs.shutdown waits for it

    def run(self) -> None:
        try:
            if self.folder is not None:
                updater.remove_old(self.folder)   # installers of this or older versions
            self.release = updater.latest_release(self.repository, self.contact, self.transport)
        except updater.UpdateError as exc:
            self.message = str(exc)
        except ValueError as exc:   # a repository that isn't one
            self.message = str(exc)
        except Exception as exc:   # never a silent end: say what happened
            self.message = f"The check failed: {type(exc).__name__}: {exc}"


class UpdateDownloadJob(QThread):
    progress = Signal(int, int)
    """Bytes done, bytes in all (0: unknown)."""

    def __init__(self, release: updater.Release, folder: Path, contact: str, transport=None):
        super().__init__()
        self.release = release
        self.folder = folder
        self.contact = contact
        self.transport = transport
        self.path: Path | None = None
        self.message = ""
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            self.path = updater.download(self.release, self.folder, self.contact, self.transport,
                                         lambda done, total: self.progress.emit(done, total),
                                         lambda: self._cancelled)
        except updater.UpdateError as exc:
            self.message = str(exc)
        except Exception as exc:
            self.message = f"The download failed: {type(exc).__name__}: {exc}"
