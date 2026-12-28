"""The layer between the app and the operating system (src/windhover/system, docs/porting.md).

Checked by reading the source, so every system's parts are checked on every system: each part has
the functions parts.py asks for, each has a stand-in, and no other file talks to the system."""
import ast
import json
import os
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import system
from windhover.system import missing

SRC = Path(tests.__file__).resolve().parents[1] / "src" / "windhover"
LAYER = SRC / "system"
SYSTEMS = ("windows", "macos", "linux")

ALLOWED = {
    "pob/lua_host.py": "ctypes calls into Path of Building's own Lua library, not the system",
}
"""Files outside the layer that may use ctypes, and why."""

def tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def arguments(function: ast.FunctionDef) -> tuple[int, int]:
    """(needed, most) positional arguments, without self."""
    names = [a.arg for a in (*function.args.posonlyargs, *function.args.args)]
    most = len(names) - (names[:1] in (["self"], ["cls"]))
    return most - len(function.args.defaults), (99 if function.args.vararg else most)


def offered(body: list) -> dict[str, tuple[int, int] | None]:
    """{name: its arguments (None: not a plain function)} of a module's or class's own names."""
    found: dict = {}
    for node in body:
        if isinstance(node, ast.FunctionDef):
            found[node.name] = arguments(node)
        elif isinstance(node, ast.ClassDef):
            found[node.name] = None
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            found.update((a.asname or a.name, None) for a in node.names)
        elif isinstance(node, ast.Assign):
            found.update((t.id, None) for target in node.targets for t in ast.walk(target)
                         if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found[node.target.id] = None
        elif isinstance(node, (ast.If, ast.Try)):
            found.update(offered(node.body))
    return found


def classes(name: str) -> dict[str, dict]:
    return {node.name: offered(node.body) for node in tree(LAYER / name).body
            if isinstance(node, ast.ClassDef)}


def table(folder: str) -> dict[str, str]:
    for node in tree(LAYER / folder / "__init__.py").body:
        if isinstance(node, ast.AnnAssign) and node.target.id == "PARTS":
            return ast.literal_eval(node.value)
    raise AssertionError(f"{folder} has no PARTS")


def system_code(path: Path) -> list[str]:
    """What in this file talks to the system or asks which one it is."""
    found = []
    for node in ast.walk(tree(path)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] in
                      ("ctypes", "winreg", "_winreg", "msvcrt", "winrt", "fcntl", "Xlib", "dbus")]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] in ("ctypes", "winrt", "Xlib", "dbus") or (
                    "system" in module.split(".") and set(module.split(".")) & set(SYSTEMS)):
                found.append(module)
            if module.split(".")[-1:] == ["system"]:
                found += [a.name for a in node.names if a.name in SYSTEMS]
        elif isinstance(node, ast.Attribute):
            of = node.value.id if isinstance(node.value, ast.Name) else ""
            if (of, node.attr) in (("sys", "platform"), ("os", "name"), ("os", "uname"),
                                   ("sys", "getwindowsversion")) or (
                    of == "platform" and node.attr in ("system", "win32_ver", "mac_ver")) or (
                    node.attr in ("platformName", "startfile", "add_dll_directory")):
                found.append(f"{of or '…'}.{node.attr}")
    return found


class LayerTests(unittest.TestCase):
    def test_every_part_of_every_system_offers_what_parts_py_asks(self):
        asked = classes("parts.py")
        self.assertEqual(set(asked), set(system.PARTS))
        for folder in SYSTEMS:
            for part, module in table(folder).items():
                with self.subTest(system=folder, part=part):
                    self.compare(asked[part], offered(tree(LAYER / folder / f"{module}.py").body))

    def test_every_part_has_a_stand_in(self):
        asked, stand_ins = classes("parts.py"), classes("missing.py")
        for part in asked:
            with self.subTest(part=part):
                self.compare(asked[part], stand_ins[part])

    def compare(self, asked: dict, has: dict) -> None:
        for name, takes in asked.items():
            self.assertIn(name, has)
            if takes is not None and has[name] is not None:
                needed, most = has[name]
                self.assertLessEqual(needed, takes[0], f"{name} needs more arguments")
                self.assertGreaterEqual(most, takes[1], f"{name} takes fewer arguments")

    def test_no_other_file_talks_to_the_system(self):
        found = {}
        for path in sorted(SRC.rglob("*.py")):
            name = path.relative_to(SRC).as_posix()
            if not name.startswith("system/") and name not in ALLOWED and (
                    code := system_code(path)):
                found[name] = code
        self.assertEqual(found, {}, "system code belongs into src/windhover/system (docs/porting.md)")

    def test_this_systems_parts_all_start(self):
        for name, part in system.PARTS.items():
            with self.subTest(part=name):
                here = name in table(system._folder(sys.platform) or "linux") or name in tests.MADE_UP
                self.assertEqual(part.missing, "" if here else system.NOT_HERE)


class PartTests(unittest.TestCase):
    """How a part is found: with systems made up here."""

    def setUp(self):
        self.addCleanup(system.use, None)
        for name in ("one", "two"):
            system._part(name)
            self.addCleanup(system.PARTS.pop, name)
        patch = mock.patch.multiple(system._stand_ins, create=True, two=types.SimpleNamespace(
            answer=lambda: "off"), one=types.SimpleNamespace(answer=lambda: "off"))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_part_and_a_missing_one(self):
        system.use({"one": types.SimpleNamespace(answer=lambda: "on")})
        one, two = system.PARTS["one"], system.PARTS["two"]
        self.assertEqual((one.answer(), one.missing), ("on", ""))
        self.assertEqual((two.answer(), two.missing), ("off", system.NOT_HERE))

    def test_a_part_that_cant_start_is_a_missing_one(self):
        system.use({"one": "no_such_module"})
        one = system.PARTS["one"]
        with self.assertLogs("windhover.system", "ERROR"):
            self.assertEqual(one.answer(), "off")
        self.assertIn("couldn't start here", one.missing)

    def test_a_system_nobody_wrote_for_has_no_parts(self):
        system.use(None)
        with mock.patch.object(system.sys, "platform", "plan9"):
            self.assertEqual(system.PARTS["one"].missing, system.NOT_HERE)


_NO_PARTS = """
import json, sys
sys.path.insert(0, "src")
from windhover import system
system._folder = lambda platform: ""      # a system nobody wrote for
import tests
system.use({})                            # not the suite's made-up parts either
from tests import window_scan
from windhover import launcher, updater
from windhover.config.paths import userdata_dir
seen = {}
def look(app):
    seen.update(hotkeys=app.hotkey_error, price=app.price_window.isVisible(),
                exchange=app.exchange_window.isVisible(), login=app.startup.enabled,
                screen=[app.settings.ritual_read, app.settings.runeshape_read])
shown = window_scan.scan(look)
seen["windows"] = sorted({s["class"] for s in shown})
seen["data"] = str(userdata_dir(True, {"XDG_DATA_HOME": "data"}).parent)
seen["loaded"] = [m for m in sys.modules if m.startswith("windhover.system.")]
print(json.dumps(seen))
"""


class NoPartsTests(unittest.TestCase):
    """What a port starts from: a system with none of the parts."""

    def test_the_app_starts_and_shows_every_page_and_window(self):
        try:
            import PySide6  # noqa: F401
        except ImportError:
            self.skipTest("PySide6 is not installed")
        root = SRC.parents[1]
        done = subprocess.run([sys.executable, "-c", _NO_PARTS], cwd=root, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=300,
                              env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])
        seen = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(seen["loaded"], ["windhover.system.missing"])
        self.assertEqual(seen["hotkeys"], f"Hotkeys off: {system.NOT_HERE}")
        self.assertEqual((seen["price"], seen["exchange"], seen["login"], seen["screen"]),
                         (True, True, False, [False, False]))
        self.assertEqual(seen["data"], "data")
        self.assertLessEqual({"MainWindow", "OverlayWindow", "PriceWindow", "CompareWindow",
                              "ExchangeWindow", "RegexPicker", "SetupWindow"}, set(seen["windows"]))
        self.assertNotIn("Traceback", done.stderr)


class NoKeysTests(unittest.TestCase):
    """A system without hotkeys, and one whose port knows only which window is in front."""

    def test_the_window_in_front_alone(self):
        from windhover.hotkeys.game_window import GameWindowMatcher
        from windhover.hotkeys.manager import HotkeyManager

        class Port(missing.NoKeys):
            window = ("", "game")
            registered = sent = 0

            def foreground_window(self):
                return self.window

            def find_window(self, window_class, title):
                return window_class == "game"

            def register_hotkey(self, hotkey_id, modifiers, vk):
                self.registered += 1
                return False

        port, seen = Port(), []
        manager = HotkeyManager(port, GameWindowMatcher(frozenset(), frozenset(),
                                                        frozenset({"game"})),
                                {"hideout": "F5"}, optional={"loot_copy": "Ctrl+Alt+C"})
        manager.on_focus = seen.append
        manager.update_focus()
        self.assertEqual((seen, manager.game_window_open(), manager.off),
                         ([True], True, system.NOT_HERE))
        self.assertEqual((port.registered, manager.error), (0, ""))   # not "in use by another app"
        self.assertTrue(manager.is_key_free("F6"))
        self.assertFalse(manager.set_enabled("loot_copy", True))
        self.assertFalse(manager.on_hotkey(1, 0x74, 0))


if __name__ == "__main__":
    unittest.main()
