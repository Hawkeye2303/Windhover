"""What each part of a system must offer (docs/porting.md): one class per part, its functions as
the part's module has them. Only descriptions; nothing here runs.

A part is a module with these functions (a class with them does as well), named in its system's
`PARTS`. tests/test_system_parts.py compares every system's parts and the stand-ins of missing.py
with this file.
"""
from typing import Protocol


class clipboard(Protocol):
    """The clipboard's text. Only hotkeys/clipboard.py calls these: at most one read per key press,
    one write per click."""

    def sequence_number(self) -> int:
        """A number that changes whenever the clipboard does. It must not read the content."""

    def read_text(self) -> str | None:
        """The text once, None when there is none. Raises hotkeys.clipboard.ClipboardBusy when it
        can't be read just now; then nothing was read."""

    def write_text(self, window: int, text: str) -> bool:
        """Puts `text` there. `window` is our own window's id, for a system that asks."""


class keys(Protocol):
    """The window in front, the hotkeys, and the keys of one copy or one chat command. The rules
    (one action per press, only while the game is in front) are hotkeys/manager.py's."""
    NO_SHARED_KEY: tuple
    """(the sentence, a few words): why loot mode stays off when its key, the game's own
    Ctrl+Alt+C, can't be heard without taking it from the game."""

    def backend(self):
        """An object with the methods of hotkeys/manager.py `Backend`. One that can't do hotkeys
        yet says why in its `hotkeys_off` and still tells which window is in front. Optional:
        `send_refused`, the sentence shown when the system blocked the keys (a missing
        permission); `nothing_copied_hint()`, what else than "no item" a copy that brought
        nothing can mean here, or "" (only shown where there is no `picture` part);
        `not_offered`, {action of hotkeys/manager.py: a sentence that says why} for what this system
        can't do safely: its key is left to the game, and Settings and the setup show the sentence;
        `send_command(command)`, its own way to send a chat command where typing one isn't safe (at
        once or in steps, but never twice, and it ignores a press while one runs); `action_notes`,
        {action: a sentence Settings and the setup add to what it does}; a
        `press_window(listen, unlisten)`, for closing the Runeshape prices at the next press:
        open(send, button) sends [(Windows key code, down, extra), or None for a mouse button]
        from any thread, close() ends it, and it runs only in between (ui/press_watch.py)."""

    def hook(self):
        """A helper that keeps our keys from the game where registering them doesn't, not started
        yet (hotkeys/manager.py `KeyHook`), or None."""

    def pressed_hotkey(self, event_type, message) -> tuple[int, int, int] | None:
        """(hotkey id, key, modifiers) when this native message of the app's event loop is a press
        of a registered hotkey. None where `backend().listen` reports them."""

    def window_in_front(self) -> tuple[str, tuple[int, int, int, int]] | None:
        """(window class, (left, top, right, bottom) in screen pixels), asked only after a Compare
        click in the browser. Never its content."""


class keyboard_helper(Protocol):
    """The helper of `keys.hook`, a program of its own, for a system that needs one."""

    def main(self, argv: list[str]) -> int:
        """Runs it until the app closes its input or ends."""


class game_windows(Protocol):
    """The app's windows over the game. Qt's flags already ask for a tool window that stays on top
    and shows without taking the keyboard; this part does what the system needs beside them."""

    def on_a_real_screen(self) -> bool:
        """The windows are real ones, not an offscreen test's: only then are clicks outside them
        watched, the keyboard helper started and the browser's window looked for."""

    def prepare(self) -> None:
        """Before QApplication is made."""

    def started(self) -> None:
        """Right after QApplication was made. Fonts for the ones the themes name go here too."""

    def bring_app_to_front(self) -> None:
        """The player opened one of our normal windows."""

    def over_the_game(self, window) -> None:
        """For each in-game window, in its __init__: it stays over the game, and neither showing
        nor clicking it takes the keyboard from the game."""


class mouse(Protocol):
    """Presses of a mouse button outside our windows, while one is open that closes on them.
    ui/outside_click.py decides; a press is never blocked, changed or stored."""

    def watch(self, hwnd: int, elsewhere) -> bool:
        """Presses are reported from now on, also while the game is in front; False if the system
        refused. Either each one arrives as a native message of the window `hwnd` (Qt's winId),
        which `press_in` reads, or `elsewhere()` is called on the app's thread for each left press
        in another app. Called again with another window: that one gets them."""

    def unwatch(self) -> None:
        """No window needs them any more."""

    def press_in(self, message_address: int) -> str | None:
        """What a native message says: "left" for a left press, "other" for another button's,
        else None. Asked for every message of the window, so it must be quick."""

    def cursor(self) -> tuple[int, int]:
        """(x, y) in the pixels of `rect_of`, asked right after `press_in` said "left"."""

    def rect_of(self, hwnd: int) -> tuple[int, int, int, int] | None:
        """(left, top, right, bottom) of one of our windows; None: Qt's own answer does."""


class picture(Protocol):
    """The pixels of the game's window. Only screen/capture.py calls these: one picture per press
    of the price key that copied nothing, only while the game is in front. All in the screen's
    own pixels."""

    def window_in_front(self) -> tuple[int, str, str] | None:
        """(the window's id, its title, its class) as `keys.backend().foreground_window` names
        it."""

    def client_area(self, window: int) -> tuple[int, int, int, int] | None:
        """(x, y, width, height) of its content, without frame and title bar."""

    def pixels(self, window: int, x: int, y: int, w: int, h: int) -> bytes:
        """That part of the screen, inside the window's content, as 32-bit BGRA rows from top to
        bottom without padding. In memory only. Raises OSError when there is none. Never asks the
        game to draw."""


class text_recognition(Protocol):
    """The system's own text recognition, on this PC. Only screen/ocr.py calls these."""
    NOT_INSTALLED: str
    """What the player can do when the system has it, but not for English."""

    def english_available(self) -> bool:
        """Can English text be read now? Asked at each such press, so it must be quick."""

    def recognize(self, bgra: bytes, width: int, height: int, scale: float) -> list:
        """The lines (runeshape.panel.OcrLine) in a picture as `picture.pixels` gives it, their
        boxes divided by `scale`. On a worker thread. Raises screen.ocr.OcrUnavailable."""


class game_log(Protocol):
    """Where the game writes its log, Client.txt."""

    def candidates(self) -> list:
        """Every place it may be, best first; they need not exist. client_txt_finder.py takes the
        one written to last. No game file is opened here."""


class login(Protocol):
    """What the system starts when the player logs in. Only on the player's tick
    (config/startup.py)."""

    def entries(self):
        """An object with values() -> {name: command}, set(name, command) and delete(name). A
        command is one quoted program and its arguments. Only the app's own entry is ever set or
        deleted. set raises OSError with the reason when it can't; Settings shows it."""


class one_copy(Protocol):
    """A sign for the system's installer that the app runs. That only one copy runs is
    single_instance.py's, the same on every system: this part is only for an installer that
    can't ask that way, so most systems need none."""

    def take(self, name: str):
        """Something kept until `drop`, or None."""

    def drop(self, handle) -> None:
        """The app ends."""


class discord(Protocol):
    """The Discord app's connection on this PC (never the internet). discord_presence/ says what
    is sent and when."""

    def open_pipe(self, prefix: str):
        """An open binary stream (read, write, close) to the first of Discord's
        "discord-ipc-0" to "-9" that answers, or None. It must fail at once, not wait.
        `prefix`: the tests' names in place of Discord's, "" for the real ones."""


class browser_install(Protocol):
    """Where the browsers look for the extension's helper, and the file they start. Only on the
    player's click on Install or Remove (browser/install.py)."""
    BROWSERS: dict
    """{browser: where its entry goes}, the browsers Install writes an entry for."""
    SHARED_KEYS: dict
    """{browser: the one of BROWSERS whose entry it reads too}."""
    FIREFOX: bool
    """Firefox is one of BROWSERS: Install also makes the add-on's file for it."""
    INSTALL_NOTE: str
    """What Install writes and where, for Settings (rich text)."""
    BAT_NAME: str
    """The start file's name."""
    BAD_PATH_CHARS: str
    """Characters the start file can't hold in a path: such a folder is refused."""

    def registry(self):
        """An object with get(place), set(place, path of the helper's description) and
        delete(place), for the places in BROWSERS only."""

    def start_file(self, command: list, pythonpath: str = "") -> str:
        """The text of the file that runs `command` with the browser's arguments after it."""


class browser_host(Protocol):
    """What the running helper needs. A browser starts it, so it must load fast: no Qt."""

    def open_app(self, name: str):
        """The running app's local connection (QLocalServer's `name`), a stream to write to.
        Raises FileNotFoundError when the app isn't running, another OSError when it is busy."""

    def watch(self, on_stop) -> bool:
        """For the helper: `on_stop()` is called when an update or an uninstall needs it to end;
        False when it should end at once."""

    def Stop(self):
        """For the app before an update: every helper ends, until its release(). `held`: it
        works."""

    def end_hosts(self, pids: list, server_name: str | None = None) -> list:
        """The last resort: ends those of `pids` that are our helpers, and nothing else."""


class processes(Protocol):
    """Our own processes: the helpers, and the app itself for its installer. Never another
    program's, never the game's."""

    def base_interpreter(self, windowless: bool = False) -> str:
        """The Python that runs a helper from the source tree: the real one, not a virtual
        environment's launcher."""

    def start_quietly(self, command: list, **popen):
        """subprocess.Popen(command, **popen), at a lower priority and without a window."""

    def KillOnCloseJob(self):
        """An object that ends its processes when the app ends, also when it crashes: add(popen),
        add_pid(pid), active(), terminate(), close()."""

    def lower_priority(self) -> None:
        """This process, a helper, leaves the game the processor."""

    def exit_with_parent(self, parent_pid: int) -> None:
        """This process, a helper, ends as soon as the app's process is gone."""

    def thread_cpu_seconds(self, native_id: int) -> float | None:
        """The processor time of one of our threads, for the report of a busy app; None when it
        can't be read."""

    def processes_of(self, exe: str, exclude: int | None = None) -> list:
        """The ids of the processes that run the program `exe`, by its full path."""

    def end(self, pids: list) -> None:
        """Ends them: only what `processes_of` found, only when the player said yes in the
        uninstaller."""


class path_of_building(Protocol):
    """The player's installed Path of Building for PoE2. pob/ starts it in a process of its own,
    with its writes, network and updater off; this part only finds and opens it."""
    LUA_LIBRARY: str
    """The name of its Lua library in its folder."""
    LUA_MODULES: str
    """How the files of its compiled Lua modules are named there ("?" for the module)."""

    LUA_SETUP: str
    """Lua code run first, for what its own program has built in and `open_lua`'s library lacks;
    "" for nothing."""

    def default_folder(self):
        """Where its installer puts it (a Path), whether or not it exists; None: unknown."""

    def builds_folder(self):
        """Where it keeps the player's builds (a Path); None: in the Documents folder."""

    def open_lua(self, folder):
        """The library, opened with ctypes (LuaJIT 2.1, the C interface of Lua 5.1)."""


class updates(Protocol):
    """Installing a new version the player clicked on. updater.py finds it, downloads it and checks
    its signature first, the same on every system; without this part the release's page opens."""

    def start_installer(self, path, popen=None) -> None:
        """Starts the checked file `path` so that it goes on when the app quits, which it does right
        after. Raises OSError when it can't. `popen`: the tests' stand-in for subprocess.Popen."""


class folders(Protocol):
    """Where an installed copy of the app keeps its data. From the source everything stays in the
    project's own folder. Loaded at every start, so it must be quick. A system without it gets the
    usual ~/.local/share."""

    def packaged(self) -> bool:
        """This copy was installed as a package that isn't the installer's exe and can't write into
        its own folder (a Flatpak): its data goes to `app_data` too."""

    def app_data(self, environ):
        """The folder (a Path) in which the app's own folder is made. `environ`: os.environ, or
        the tests'."""


class desktop(Protocol):
    """The small differences of the desktop around the game: names, icons, words."""
    NAME: str
    """The system, as the player reads it."""
    START_AT_LOGIN: str
    """What Settings calls starting with the system."""
    TRAY_CLICK_OPENS_WINDOW: bool
    """A click on the tray icon opens the main window (its menu always can)."""
    QT_KEY_NAMES: dict
    """{our name of a key: Qt's name of it here}, where they differ."""
    DIFFERENCES: tuple
    """For the page "What this tool reads": what this system does in another way than Windows, one
    rich text each. Keep it true: it is what players rely on."""

    def set_app_id(self, app_id: str) -> bool:
        """The desktop shows our icon and name, not Python's. Before any window is made."""

    def tray_is_light(self) -> bool:
        """The tray icon stands on a light background; False when unknown."""

    def edge_held(self) -> bool:
        """Is one of our own windows being moved or resized with the mouse right now?"""
