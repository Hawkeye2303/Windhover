"""Tests. Run from the project root with: python -m unittest"""
import atexit
import ipaddress
import os
import socket
import sys
import unittest
from pathlib import Path

# --- No test hooks the keyboard (v0.56.3) ----------------------------------------------
# A keyboard helper started by a test (tests/test_keyboard_hook.py starts real ones) runs
# its protocol but never installs the hook: windhover/system/windows/keyboard_hook.py NO_HOOK_ENV.
# The app itself never starts a helper offscreen (ui/app.py).
os.environ["WINDHOVER_KEY_HOOK_OFF"] = "1"

# --- No test finds the player's real Client.txt (feature/char-suggestions) ---------------
# windhover/client_txt_finder.py looks in Steam's libraries, Epic's and the standalone
# folder when Settings' Client.txt is empty; the suite turns that off, so a test whose field
# is empty gets "not found" instead of reading the real game log (it happened once,
# 2026-12-18). tests/test_client_txt_finder.py passes its own readers and still runs.
os.environ["WINDHOVER_FIND_CLIENT_TXT_OFF"] = "1"

# --- No test reaches the real Discord app (feature/discord-presence) ---------------------
# windhover/discord_presence/ipc.py opens Discord's local pipes \\?\pipe\discord-ipc-N; the
# suite points it at a prefix nobody serves, so a test's presence finds "Discord isn't
# running" (tests/test_discord_presence.py serves its own pipe under another name).
os.environ["WINDHOVER_DISCORD_PIPE"] = f"\\\\?\\pipe\\windhover-test-nobody-{os.getpid()}-"

# --- The regex builder's cache never in the real userdata/ (v0.71.5) ---------------------
# windhover/regex_engine/cache.py keeps computed pieces in userdata/cache/; the suite uses
# a temporary folder of its own (one per test process, removed when it exits).
if "WINDHOVER_ENGINE_CACHE" not in os.environ:
    import shutil
    import tempfile
    _ENGINE_CACHE = tempfile.mkdtemp(prefix="windhover-engine-cache-")
    os.environ["WINDHOVER_ENGINE_CACHE"] = _ENGINE_CACHE
    atexit.register(shutil.rmtree, _ENGINE_CACHE, True)

# --- The player's own regex data never in a test ------------------------------------------
# windhover/regex_data.py prefers the set made by Settings -> "Update regex data" when it is newer;
# the suite reads the shipped data (tests/test_regex_data_choice.py makes its own sets).
os.environ["WINDHOVER_REGEX_DATA"] = str(Path(__file__).parent / "fixtures" / "no-regex-data")

# --- No test may reach the network (v0.46.2, review R-1) ---------------------------------
# Every outside socket is blocked for the whole suite: a connection, a datagram or a name
# lookup for anything but this machine (loopback: test_pricing_base's local server) raises
# OSError, so the app sees "offline", and the attempt is recorded. The test that made it
# fails through a cleanup, even when the app's code swallowed the error; an attempt from
# a thread after its test ended is printed when the process exits. Give the app a fake
# transport instead (tests/pricing_fakes.py: FakeTransport, OfflineTransport).

BLOCKED: list[str] = []
"""Every blocked attempt, "host:port", in order."""


def _is_local(host) -> bool:
    if host is None:   # getaddrinfo(None, port): a local address to bind
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = str(host).strip("[]")
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _blocked(host, port=None):
    BLOCKED.append(f"{host}:{port}")
    raise OSError(f"tests must not reach the network: {host}:{port} was blocked "
                  "(tests/__init__.py; give the app a fake transport)")


def _guard_address(original):
    def call(self, address, *args):
        if isinstance(address, tuple) and not _is_local(address[0]):
            _blocked(*address[:2])
        return original(self, address, *args)
    return call


def _guard_sendto(original):
    def call(self, data, *args):
        address = args[-1] if args else None
        if isinstance(address, tuple) and not _is_local(address[0]):
            _blocked(*address[:2])
        return original(self, data, *args)
    return call


def _guard_lookup(original):
    def call(host, *args, **kwargs):
        if not _is_local(host):
            _blocked(host, args[0] if args else None)
        return original(host, *args, **kwargs)
    return call


if not getattr(socket, "_tests_blocked", False):
    socket.socket.connect = _guard_address(socket.socket.connect)
    socket.socket.connect_ex = _guard_address(socket.socket.connect_ex)
    socket.socket.sendto = _guard_sendto(socket.socket.sendto)
    socket.getaddrinfo = _guard_lookup(socket.getaddrinfo)
    socket.gethostbyname = _guard_lookup(socket.gethostbyname)
    socket.gethostbyname_ex = _guard_lookup(socket.gethostbyname_ex)
    socket._tests_blocked = True

    _run = unittest.TestCase.run

    def _run_checked(self, result=None):
        start = len(BLOCKED)

        def check():
            tried = BLOCKED[start:]
            if tried:
                raise AssertionError("this test tried to reach the network (blocked): "
                                     + ", ".join(tried))
        self.addCleanup(check)   # registered first, so it runs after the test's own
        return _run(self, result)
    unittest.TestCase.run = _run_checked

    @atexit.register
    def _report():
        if BLOCKED:
            print(f"tests/__init__.py: {len(BLOCKED)} network attempt(s) blocked: "
                  + ", ".join(BLOCKED), file=sys.stderr)

# Make src/ importable without installing the package.
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

FIXTURES = Path(__file__).resolve().parent / "fixtures"

GAME_DATA_CHANGED = (
    "This means the game's data changed (new trade-site lists after Update trade data, or "
    "a newer RePoE-fork export), not that the app is broken: refresh the regex data as the "
    "launch-day checklist in CLAUDE.md section 7 describes.")
"""The failure message of the regex data tests that compare our data with the game's
(v0.25.6, Part I of 2026-12-07)."""

# --- Generated game data (1.0.1.46) -------------------------------------------------------
# The public source copy leaves out data/regex_own/ and data/currency_names.json (bulk game
# text); tools/generate_game_data.py makes them. Tests that need them skip with this reason
# until then; the development repository has both, so nothing skips there.
_DATA = Path(__file__).resolve().parent.parent / "data"
REGEX_FILES = ("Basetypes.json", "Item.json", "Relic.json", "Tablet.json", "Waystone.json",
               "lines.json", "source.json")
"""As tools/generate_game_data.py REGEX_FILES (tests/test_generate_game_data.py compares)."""
HAVE_REGEX_DATA = all((_DATA / "regex_own" / name).is_file() for name in REGEX_FILES)
HAVE_ITEM_NAMES = (_DATA / "currency_names.json").is_file()
_GENERATE = "run tools/generate_game_data.py (README: Generate game data)"
NO_REGEX_DATA = f"data/regex_own/ is not generated: {_GENERATE}"
NO_ITEM_NAMES = f"data/currency_names.json is not generated: {_GENERATE}"
NO_GAME_DATA = f"data/regex_own/ or data/currency_names.json is not generated: {_GENERATE}"
needs_regex_data = unittest.skipUnless(HAVE_REGEX_DATA, NO_REGEX_DATA)
needs_item_names = unittest.skipUnless(HAVE_ITEM_NAMES, NO_ITEM_NAMES)
needs_game_data = unittest.skipUnless(HAVE_REGEX_DATA and HAVE_ITEM_NAMES, NO_GAME_DATA)
"""Decorators for a test class or method that needs the generated data."""


# --- No test takes a picture of the real screen (1.0.17) ---------------------------------
# Both screen readers are on in a new install (1.0.16.26), so a test's price key press that
# copies nothing goes on to the picture; with the player's game in front it would be a real
# one. The one function that copies pixels is replaced for the whole suite.
def _no_picture(*_args):
    from windhover.screen.capture import CaptureError
    raise CaptureError("tests never take a picture of the screen (tests/__init__.py)")


import windhover.screen.capture as _capture  # noqa: E402

_capture._copy_screen = _no_picture

# On a system without these parts yet the suite has made-up ones, so the Ritual and Runeshape
# tests, which bring their own pictures, run on every system (plgagnon's idea). What the app does
# without the parts is tested by taking them away: tests/system_fakes.py.
from windhover import system as _system  # noqa: E402

MADE_UP = tuple(name for name in ("picture", "text_recognition") if _system.PARTS[name].missing)
"""The parts this system doesn't have, but its tests do."""
if MADE_UP:
    class _Reader(_system._stand_ins.text_recognition):
        @staticmethod
        def english_available() -> bool:
            return True

    _system._table.update({"picture": _system._stand_ins.picture, "text_recognition": _Reader})
    _system.use(None)


# --- No theme's own font where the system has none (1.0.19.7) -----------------------------
# The offscreen test platform has no fonts, only Qt's fallback, in which every theme is
# measured. A theme's own font (themes.BUNDLED) would be the only one from then on, for every
# theme and window, so whether a later layout test passes would depend on what ran before it.
# Where the system's fonts are there, as on a player's PC and in the layout checks that run
# with Windows' fonts, it is loaded as in the app. (Loading it: tests/test_theme_cyber.py.)
try:
    from windhover.ui import themes as _themes
except ImportError:   # without PySide6 the tests of windows are skipped
    pass
else:
    _load_bundled = _themes._load_bundled

    def _load_beside_the_systems(family):
        if _themes.QFontDatabase.families():
            _load_bundled(family)

    _themes._load_bundled = _load_beside_the_systems
