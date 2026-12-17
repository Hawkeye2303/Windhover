"""The updater's two worker threads (v0.75.0, updater.py): one check of the latest release,
and the checked download of its installer. Started through the app's Jobs (ui/jobs.py),
never on a timer: the check on About's click or once at start (when switched on), the
download only on the click "Download and install"."""
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .. import updater


class UpdateCheckJob(QThread):
    def __init__(self, repository: str, contact: str, transport=None, folder: Path | None = None,
                 etag: str = "", now: float | None = None):
        """etag: the last answer's (1.0.4.5, the 10-minute check): an unchanged release is
        GitHub's 304, `not_modified`."""
        super().__init__()
        self.repository = repository
        self.contact = contact
        self.transport = transport
        self.folder = folder
        self.etag = etag
        self.now = now   # the app's clock, for a 403/429's wait
        self.release: updater.Release | None = None
        self.message = ""
        self.not_modified = False
        self.new_etag = ""
        self.retry_at: float | None = None
        """A 403/429's time before which GitHub isn't asked again (epoch seconds)."""

    def cancel(self) -> None:
        pass   # one short request; Jobs.shutdown waits for it

    def run(self) -> None:
        try:
            if self.folder is not None:
                updater.remove_old(self.folder)   # installers of this or older versions
            answer = updater.check_latest(self.repository, self.contact, self.transport,
                                          self.etag, self.now)
            self.release, self.new_etag = answer.release, answer.etag
            self.not_modified = answer.not_modified
        except updater.UpdateError as exc:
            self.message = str(exc)
            self.retry_at = exc.retry_at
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
