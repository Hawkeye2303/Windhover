"""What stands in for a part a system doesn't have (docs/porting.md): the same functions as in
parts.py, each with the answer that turns its feature off. None of them ever raises, except where
parts.py says that the caller shows the reason."""
import sys
from pathlib import Path

NOT_HERE = "Not available on this system yet."


class clipboard:
    @staticmethod
    def sequence_number() -> int:
        return 0

    @staticmethod
    def read_text() -> str | None:
        return None

    @staticmethod
    def write_text(window: int, text: str) -> bool:
        return False


class NoKeys:
    """hotkeys/manager.py's `Backend` without a system behind it. A new port can start from it and
    replace one method after the other: with `foreground_window` and `find_window` alone the app
    knows whether the game is open and in front; `hotkeys_off = ""` says that the keys work too."""
    hotkeys_off = NOT_HERE

    def foreground_window(self) -> tuple[str, str] | None:
        return None

    def find_window(self, window_class: str, title: str) -> bool:
        return False

    def register_hotkey(self, hotkey_id: int, modifiers: int, vk: int) -> bool:
        return False

    def unregister_hotkey(self, hotkey_id: int) -> None:
        pass

    def send_inputs(self, events: list) -> int:
        return 0

    def modifiers_held(self) -> tuple[bool, bool] | None:
        return None

    def clipboard_sequence(self) -> int:
        from ..hotkeys import clipboard
        return clipboard.sequence_number()

    def read_clipboard_text(self) -> str | None:
        from ..hotkeys import clipboard
        return clipboard.read_text()


class keys:
    NO_SHARED_KEY = ("Loot mode isn't available on this system yet.", "Not on this system: loot off")
    backend = NoKeys

    @staticmethod
    def hook() -> None:
        return None

    @staticmethod
    def pressed_hotkey(event_type, message) -> None:
        return None

    @staticmethod
    def window_in_front() -> None:
        return None


class keyboard_helper:
    @staticmethod
    def main(argv: list[str]) -> int:
        return 2


class game_windows:
    @staticmethod
    def on_a_real_screen() -> bool:
        return False

    @staticmethod
    def prepare() -> None:
        pass

    @staticmethod
    def started() -> None:
        pass

    @staticmethod
    def bring_app_to_front() -> None:
        pass

    @staticmethod
    def over_the_game(window) -> None:
        pass


class mouse:
    @staticmethod
    def watch(hwnd: int, elsewhere) -> bool:
        return False

    @staticmethod
    def unwatch() -> None:
        pass

    @staticmethod
    def press_in(message_address: int) -> str | None:
        return None

    @staticmethod
    def cursor() -> tuple[int, int]:
        return 0, 0

    @staticmethod
    def rect_of(hwnd: int) -> tuple[int, int, int, int] | None:
        return None


class picture:
    @staticmethod
    def window_in_front() -> tuple[int, str, str] | None:
        return None

    @staticmethod
    def client_area(window: int) -> tuple[int, int, int, int] | None:
        return None

    @staticmethod
    def pixels(window: int, x: int, y: int, w: int, h: int) -> bytes:
        raise OSError(NOT_HERE)


class text_recognition:
    NOT_INSTALLED = NOT_HERE

    @staticmethod
    def english_available() -> bool:
        return False

    @staticmethod
    def recognize(bgra: bytes, width: int, height: int, scale: float) -> list:
        from ..screen.ocr import OcrUnavailable
        raise OcrUnavailable(NOT_HERE)


class game_log:
    @staticmethod
    def candidates() -> list:
        return []            # the player chooses it in the setup or in Settings


class login:
    class entries:
        def values(self) -> dict[str, str]:
            return {}

        def set(self, name: str, command: str) -> None:
            raise OSError(NOT_HERE)

        def delete(self, name: str) -> None:
            pass


class one_copy:
    @staticmethod
    def take(name: str) -> None:
        return None

    @staticmethod
    def drop(handle) -> None:
        pass


class discord:
    @staticmethod
    def open_pipe(prefix: str) -> None:
        return None


class browser_install:
    BROWSERS: dict = {}
    SHARED_KEYS: dict = {}
    FIREFOX = False
    INSTALL_NOTE = ""
    BAT_NAME = "host"
    BAD_PATH_CHARS = ""

    class registry:
        def get(self, path: str) -> str | None:
            return None

        def set(self, path: str, value: str) -> None:
            raise OSError(NOT_HERE)

        def delete(self, path: str) -> None:
            pass

    @staticmethod
    def start_file(command: list, pythonpath: str = "") -> str:
        return ""


class browser_host:
    @staticmethod
    def open_app(name: str):
        raise FileNotFoundError(NOT_HERE)

    @staticmethod
    def watch(on_stop) -> bool:
        return True

    class Stop:
        held = False

        def __init__(self, server_name: str | None = None):
            pass

        def release(self) -> None:
            pass

    @staticmethod
    def end_hosts(pids: list, server_name: str | None = None) -> list:
        return []


class processes:
    @staticmethod
    def base_interpreter(windowless: bool = False) -> str:
        return getattr(sys, "_base_executable", "") or sys.executable

    @staticmethod
    def start_quietly(command: list, **popen):
        import subprocess
        return subprocess.Popen(command, **popen)

    class KillOnCloseJob:
        def add(self, proc) -> bool:
            return False

        def add_pid(self, pid: int) -> bool:
            return False

        def active(self) -> int:
            return 0

        def terminate(self) -> None:
            pass

        def close(self) -> None:
            pass

    @staticmethod
    def lower_priority() -> None:
        pass

    @staticmethod
    def exit_with_parent(parent_pid: int) -> None:
        pass   # the worker also ends when the app closes its input

    @staticmethod
    def thread_cpu_seconds(native_id: int) -> float | None:
        return None

    @staticmethod
    def processes_of(exe: str, exclude: int | None = None) -> list:
        return []

    @staticmethod
    def end(pids: list) -> None:
        pass


class path_of_building:
    LUA_LIBRARY = ""
    LUA_MODULES = "?"
    LUA_SETUP = ""

    @staticmethod
    def default_folder() -> None:
        return None

    @staticmethod
    def builds_folder() -> None:
        return None

    @staticmethod
    def open_lua(folder):
        raise OSError(NOT_HERE)


class updates:
    @staticmethod
    def start_installer(path, popen=None) -> None:
        raise OSError(NOT_HERE)


class folders:
    @staticmethod
    def packaged() -> bool:
        return False

    @staticmethod
    def app_data(environ) -> Path:
        return Path(environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


class desktop:
    NAME = sys.platform.capitalize()
    START_AT_LOGIN = "Start at login"
    TRAY_CLICK_OPENS_WINDOW = True
    QT_KEY_NAMES: dict = {}
    DIFFERENCES = ("Much of what the other entries describe isn't available on this system yet. What "
                   "isn't available reads nothing and sends nothing.",)

    @staticmethod
    def set_app_id(app_id: str) -> bool:
        return False

    @staticmethod
    def tray_is_light() -> bool:
        return False

    @staticmethod
    def edge_held() -> bool:
        return False
