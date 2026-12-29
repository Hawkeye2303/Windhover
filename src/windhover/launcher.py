"""The installed app's one entry point (<APP_NAME>.exe, v0.73.0; docs/installer.md).

The exe starts the app, and the same exe runs the app's helper processes, chosen by the
first argument:

    <APP_NAME>.exe                                   the app
    <APP_NAME>.exe --userdata-from <folder>          the app, bringing a source checkout's
                                                    userdata over first (userdata_move.py)
    <APP_NAME>.exe --keyboard-hook <pid> --lock <n>  the keyboard helper (system/windows/keyboard_hook.py)
    <APP_NAME>.exe --pob-worker --pob <f> --parent <pid>   the PoB worker (pob/worker.py)
    <APP_NAME>.exe --build-regex-data --raw <f> --out <f> --parent <pid>   the regex data's
                                                    builder (regex_builder/worker.py)
    <APP_NAME>.exe --quit / --end-all              close the running copy of this exe, for
                                                    the (un)installer (app_control.py)
    <APP_NAME>.exe --tls-check <host> --out <f>    one TLS handshake with the app's own
                                                    context, to check a build (tls_check.py)
    <APP_NAME>.exe --ocr-check <picture> --out <f>  text recognition on a picture FILE (never
                                                    the screen), to check a build (ocr_check.py)
    <APP_NAME>.exe --browser-host chrome-extension://<id>/ [...]   the browser extension's
                                                    native messaging host (browser/host.py),
                                                    started by Chrome or Edge through the
                                                    host.bat that Settings → Browser
                                                    extension → Install writes (v1.0.0.5)

From the source tree the helpers keep running as `python -m windhover.<module>` on the real
interpreter (system/windows/processes.py); `helper_command` gives either form. One process per
helper either way: PyInstaller's one-folder exe runs in its own process, without a child.
"""
import sys

from . import system
from .config.paths import FROZEN

KEYBOARD_HOOK = "--keyboard-hook"
POB_WORKER = "--pob-worker"
REGEX_BUILD = "--build-regex-data"
USERDATA_FROM = "--userdata-from"
QUIT = "--quit"
END_ALL = "--end-all"
TLS_CHECK = "--tls-check"
OCR_CHECK = "--ocr-check"
BROWSER_HOST = "--browser-host"

MODULES = {POB_WORKER: "windhover.pob.worker", REGEX_BUILD: "windhover.regex_builder.worker"}


def helper_command(kind: str, args: list[str], *, windowless: bool,
                   frozen: bool = FROZEN, executable: str | None = None) -> list[str]:
    """[program, *arguments] that runs the helper `kind` (KEYBOARD_HOOK, POB_WORKER or
    REGEX_BUILD)."""
    if frozen:
        return [executable or sys.executable, kind, *args]
    from . import system
    module = system.keyboard_helper.module if kind == KEYBOARD_HOOK else MODULES[kind]
    return [executable or system.processes.base_interpreter(windowless=windowless), "-m", module, *args]


def userdata_from(argv: list[str]) -> str | None:
    """The folder after --userdata-from, if given."""
    if USERDATA_FROM in argv:
        i = argv.index(USERDATA_FROM)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    kind = argv[1] if len(argv) > 1 else ""
    if kind == KEYBOARD_HOOK:
        return system.keyboard_helper.main([argv[0], *argv[2:]])   # it expects the program name first
    if kind == POB_WORKER:
        from .pob.worker import main as worker_main
        return worker_main(argv[2:])
    if kind == REGEX_BUILD:
        from .regex_builder.worker import main as build_main
        return build_main(argv[2:])
    if kind == QUIT:   # the installer and uninstaller (app_control.py)
        from .app_control import request_quit
        return request_quit()
    if kind == END_ALL:
        from .app_control import end_all
        return end_all()
    if kind == TLS_CHECK:   # tests/test_tls_frozen.py
        from .tls_check import main as tls_main
        return tls_main(argv[2:])
    if kind == OCR_CHECK:   # a picture file, never the screen (tests/test_screen_capture.py)
        from .ocr_check import main as ocr_main
        return ocr_main(argv[2:])
    if kind == BROWSER_HOST:
        # Chrome's arguments follow (the extension's origin first); the host checks them.
        # Stdlib only, no Qt: it starts fast and opens no window.
        from .browser.host import run, stop_watch
        if sys.stdin is None or sys.stdout is None:   # started without Chrome's pipes
            return 2
        # it ends by itself when an update or uninstall sets the stop event
        return run([argv[0], *argv[2:]], sys.stdin.buffer, sys.stdout.buffer,
                   watch=stop_watch)
    from .ui.app import main as app_main
    return app_main()
