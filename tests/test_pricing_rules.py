"""CLAUDE.md section 1 for pricing, checked on the source: requests only on demand, never
from log handling, no session cookies, no background work."""
import ast
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)

SRC = Path(tests.__file__).resolve().parents[1] / "src" / "windhover"
PRICING = SRC / "pricing"


def imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.add(("." * node.level) + (node.module or ""))
    return found


LOCAL_SOCKETS = ("system/linux/browser_host.py",)
"""Linux' named pipes are sockets with a file's name: the only modules that open one."""


class PricingRuleTests(unittest.TestCase):
    def test_no_background_work_in_pricing(self):
        """No timers or threads: every request comes from a call made for a user action."""
        for path in PRICING.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for banned in ("QTimer", "threading.Thread", "threading.Timer", "Thread(", "Timer(",
                           "sched", "asyncio", "setInterval"):
                self.assertNotIn(banned, text, f"{path.name}: {banned}")
            for module in imports(path):
                self.assertFalse(module.startswith(("PySide6", "..hotkeys", "windhover.hotkeys")),
                                 f"{path.name} imports {module}")

    def test_log_handling_never_reaches_the_network(self):
        """A log event must never cause a request: log handling can't import pricing."""
        paths = [SRC / "live.py", SRC / "history_import.py",
                 *(SRC / "logparser").glob("*.py"), *(SRC / "tracker").glob("*.py"),
                 *(SRC / "storage").glob("*.py")]
        for path in paths:
            for module in imports(path):
                self.assertNotIn("pricing", module, f"{path.relative_to(SRC)} imports {module}")
                self.assertNotIn("urllib", module, f"{path.relative_to(SRC)} imports {module}")

    def test_only_http_module_does_http(self):
        for path in SRC.rglob("*.py"):
            if path == PRICING / "http.py":
                continue
            text = path.read_text(encoding="utf-8")
            local = path.relative_to(SRC).as_posix() in LOCAL_SOCKETS
            if local:   # a file on this PC, never an address
                self.assertEqual(text.count("socket.socket("), text.count("socket.socket(socket.AF_UNIX"))
                self.assertNotIn("create_connection", text)
            for module in imports(path):
                self.assertFalse(module.startswith(("urllib.request", "http.client", "socket"))
                                 and not (local and module == "socket"),
                                 f"{path.relative_to(SRC)} imports {module}")

    def test_name_sources_only_for_the_names_update(self):
        """The wiki and RePoE (NAME_SOURCE_HOSTS) are reachable only through the transport
        pricing/names_update.py builds, and only the update button's job builds it."""
        hosts = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                 if "NAME_SOURCE_HOSTS" in p.read_text(encoding="utf-8")}
        self.assertEqual(hosts, {str(Path("pricing") / "http.py"),
                                 str(Path("pricing") / "names_update.py")})
        for path in SRC.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for host in ("poe2wiki", "repoe-fork"):
                if host in text:
                    # the pages only name them for the user (the setup's tooltip, v0.79.24)
                    self.assertIn(path.name, ("http.py", "names_update.py", "reads.py",
                                              "settings.py", "first_setup.py"),
                                  f"{path.relative_to(SRC)} names {host}")
        callers = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                   if "names_transport(" in p.read_text(encoding="utf-8")
                   and p.name != "names_update.py"}
        self.assertEqual(callers, {str(Path("ui") / "app.py")})

    def test_picture_host_only_for_load_pictures(self):
        """RePoE's pictures (PICTURE_HOSTS, v0.37.0): only names_update builds the transport
        that allows it, only the app hands it to the icon loader, which uses it only with
        pictures=True; only the Build page's Load pictures and its cache lookups pass that,
        and since 1.0.1.7 (the maintainer's decision of 2026-12-16) a shown unidentified-unique
        picker in the price window (`price_window.request_picture`)."""
        from windhover.pricing import names_update
        from windhover.pricing.http import ALLOWED_HOSTS, PICTURE_HOSTS
        self.assertEqual(names_update.pictures_transport().allowed, PICTURE_HOSTS)
        self.assertFalse(PICTURE_HOSTS & ALLOWED_HOSTS)
        users = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                 if "PICTURE_HOSTS" in p.read_text(encoding="utf-8")}
        self.assertEqual(users, {str(Path("pricing") / n)
                                 for n in ("http.py", "names_update.py", "icons.py")})
        callers = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                   if "pictures_transport" in p.read_text(encoding="utf-8")
                   and p.name not in ("names_update.py", "icons.py", "http.py")}
        self.assertEqual(callers, {str(Path("ui") / "app.py")})
        app = (SRC / "ui" / "app.py").read_text(encoding="utf-8")
        # load_pictures, cached_picture, and the price window's unique picker (1.0.1.7)
        self.assertEqual(app.count("pictures=True)"), 3)
        self.assertEqual(app.count("self.request_icon(url, target, pictures=True)"), 2)
        self.assertIn("self.price_window.request_picture = (\n                lambda url, "
                      "target: self.request_icon(url, target, pictures=True))", app)
        # 1.0.1.12: the picked unique's picture beside its name comes only from the
        # cache lookup (cached_picture never downloads); the window asks request_picture
        # only for a shown picker
        self.assertIn("self.price_window.cached_picture = self.cached_picture", app)
        window = (SRC / "ui" / "price_window.py").read_text(encoding="utf-8")
        self.assertEqual(window.count("request_all(self.request_picture)"), 1)
        self.assertEqual(window.count("self.request_picture("), 0)

    def test_poesessid_only_appears_where_it_is_refused(self):
        found = [str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                 if "poesessid" in p.read_text(encoding="utf-8").lower()]
        self.assertEqual(found, [str(Path("pricing") / "http.py")])


if __name__ == "__main__":
    unittest.main()
