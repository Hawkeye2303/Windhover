"""The browser extension's connector (v0.74.0, browser/): the strict message format (bad,
oversized and foreign messages dropped whole), the pipe's frames, the native host (only our
extension's id, nothing kept but fixed log lines), Install / Remove with a fake registry,
matching the browser's searches to the one opened from Find upgrades, and where the
listings end up (the Find upgrades panel with the "from browser" tag, else the Build page's
Browser tab). Nothing here reaches the network or the real registry."""
import io
import json
import struct
import tempfile
import time
import unittest
from pathlib import Path

import tests  # noqa: F401
from tests.test_browser_extension import EXT, extension_id, fetch_entry, format_spec, manifest
from windhover import APP_NAME
from windhover.browser import host, inbox, install, messages, pipe
from windhover.pricing import trade

LEAGUE = "Standard"
SEARCH_ID = "H4sIAAAA+/x_=-1"


def listing_entry(i: int = 0, amount: float = 3, name: str = "Seller#1234") -> dict:
    """One listing as the extension passes it on (clean.js cleanListing's shape)."""
    return {"id": f"{i:064x}",
            "listing": {"indexed": "2026-12-10T10:00:00Z",
                        "price": {"type": "~b/o", "amount": amount, "currency": "divine"},
                        "account": {"name": name, "online": {"status": "afk"}}},
            "item": {"name": "Gale Grip", "typeLine": "Sirenscale Gloves",
                     "baseType": "Sirenscale Gloves", "rarity": "Rare", "ilvl": 80,
                     "identified": True,
                     "explicitMods": ["+57 to maximum Energy Shield"],
                     "pseudoMods": ["Sum: 123"]}}


def listings_message(*entries, search_id=SEARCH_ID, league=LEAGUE) -> dict:
    return {"v": 1, "type": "listings", "league": league, "search_id": search_id,
            "listings": list(entries) or [listing_entry()]}


def search_message(search_id=SEARCH_ID, league=LEAGUE, total=40, **extra) -> dict:
    return {"v": 1, "type": "search", "league": league, "search_id": search_id,
            "total": total, **extra}


def chrome_frame(data: bytes) -> bytes:
    return struct.pack("<I", len(data)) + data


def replies(stdout: io.BytesIO) -> list[dict]:
    data, out = stdout.getvalue(), []
    while data:
        size = struct.unpack("<I", data[:4])[0]
        out.append(json.loads(data[4:4 + size]))
        data = data[4 + size:]
    return out


class FormatTests(unittest.TestCase):
    def test_the_same_format_as_the_extension(self):
        self.assertEqual(format_spec(), messages.FORMAT)
        self.assertEqual(messages.ITEM_KEYS, set(trade.ITEM_KEYS) | {"pseudoMods"})

    def test_the_id_is_the_one_the_manifest_key_gives(self):
        self.assertEqual(extension_id(manifest()["key"]), messages.EXTENSION_ID)
        self.assertEqual(messages.ALLOWED_ORIGIN,
                         f"chrome-extension://{messages.EXTENSION_ID}/")

    def test_good_messages_pass_unchanged(self):
        for message in ({"v": 1, "type": "hello"}, search_message(),
                        search_message(page_q='{"query":{}}', query={"query": {"stats": []}}),
                        listings_message(listing_entry(0), listing_entry(1))):
            self.assertEqual(messages.clean(message), message)
            self.assertEqual(messages.parse(messages.encode(message)), message)

    def test_foreign_and_bad_messages_are_dropped_whole(self):
        entry = listing_entry()
        bad = [
            None, [], "hello", {"type": "hello"}, {"v": 2, "type": "hello"},
            {"v": True, "type": "hello"}, {"v": 1, "type": "hello", "extra": 1},
            {"v": 1, "type": "cookies", "POESESSID": "x"},
            {"v": 1, "type": "whisper", "text": "@Seller hi"},
            search_message(total=-1), search_message(total=True), search_message(total="5"),
            search_message(search_id="bad id"), search_message(search_id=""),
            search_message(search_id="x" * 4097), search_message(league=""),
            search_message(league="L" * 65), search_message(league="Std\n"),
            search_message(cookie="POESESSID=1"),
            listings_message(search_id="../x"),
            {"v": 1, "type": "listings", "league": LEAGUE, "search_id": SEARCH_ID,
             "listings": []},
            listings_message(*[listing_entry(i) for i in range(21)]),
            listings_message({**entry, "id": "not-an-id!"}),
            listings_message({**entry, "extra": 1}),
            listings_message({**entry, "listing": {**entry["listing"],
                                                   "whisper": "@Seller Hi"}}),
            listings_message({**entry, "listing": {**entry["listing"],
                                                   "stash": {"name": "x"}}}),
            listings_message({**entry, "listing": {**entry["listing"], "account": {
                "name": "S#1", "online": None, "lastCharacterName": "Char"}}}),
            listings_message({**entry, "listing": {**entry["listing"], "account": {
                "name": "S#1", "online": {"league": "Standard"}}}}),
            listings_message({**entry, "listing": {**entry["listing"], "price": {
                "amount": "3"}}}),
            listings_message({**entry, "item": {**entry["item"], "note": "~b/o 1"}}),
            listings_message({**entry, "item": {**entry["item"], "name": "n" * 2001}}),
            listings_message({**entry, "item": {**entry["item"],
                                                "explicitMods": ["x"] * 201}}),
            listings_message({**entry, "item": {**entry["item"], "properties": [
                [[[[[[[[["deep"]]]]]]]]]]}}),
            listings_message({**entry, "listing": {**entry["listing"], "fee": float("inf")}}),
        ]
        for message in bad:
            with self.subTest(message=str(message)[:120]):
                self.assertIsNone(messages.clean(message))

    def test_bytes_that_arent_one_of_our_messages(self):
        good = messages.encode(listings_message())
        self.assertIsNotNone(messages.parse(good))
        for data in (b"", b"not json", b"\xff\xfe", b'{"v": NaN, "type": "hello"}',
                     b'{"v": 1, "type": "search", "league": "Standard", "search_id": "a", '
                     b'"total": Infinity}', "[]".encode(), b"[" * 100000,
                     b" " * (messages.MAX_MESSAGE + 1)):
            self.assertIsNone(messages.parse(data), data[:40])

    def test_a_message_over_the_size_limit_is_dropped(self):
        entry = listing_entry()
        # each mod at the string limit, many mods per listing: over 1 MB in all
        entry["item"]["explicitMods"] = ["m" * 2000] * 200
        data = messages.encode(listings_message(entry, *[dict(entry, id=f"{i:064x}")
                                                         for i in range(1, 4)]))
        self.assertGreater(len(data), messages.MAX_MESSAGE)
        self.assertIsNone(messages.parse(data))


class PipeFrameTests(unittest.TestCase):
    def test_show_ping_and_frames(self):
        frame = pipe.frame(listings_message())
        events, rest, bad = pipe.split(pipe.SHOW + pipe.PING + frame)
        self.assertEqual([e[0] for e in events], ["show", "ping", "message"])
        self.assertEqual(events[2][1], listings_message())
        self.assertEqual((rest, bad), (b"", False))
        self.assertEqual(pipe.split(b"show"), ([("show", None)], b"", False))   # older copy

    def test_a_frame_in_pieces(self):
        frame = pipe.frame(search_message())
        buffer, seen = b"", []
        for i in range(0, len(frame), 7):
            events, buffer, bad = pipe.split(buffer + frame[i:i + 7])
            self.assertFalse(bad)
            seen += events
        self.assertEqual(seen, [("message", search_message())])
        self.assertEqual(buffer, b"")

    def test_the_installers_quit_line(self):
        """v0.76.0: the installer's "quit <program>\\n" (app_control.send_quit) shares the
        pipe with the extension's frames: one event, also when it arrives in pieces; a line
        over MAX_QUIT without its end ends the connection."""
        line = "quit C:\\Prog\\Windhover.exe\n".encode("utf-8")
        self.assertEqual(pipe.split(line), ([("quit", "C:\\Prog\\Windhover.exe")], b"", False))
        events, rest, bad = pipe.split(line + pipe.SHOW)
        self.assertEqual([e[0] for e in events], ["quit", "show"])
        buffer, seen = b"", []
        for i in range(0, len(line), 3):
            events, buffer, bad = pipe.split(buffer + line[i:i + 3])
            self.assertFalse(bad)
            seen += events
        self.assertEqual(seen, [("quit", "C:\\Prog\\Windhover.exe")])
        events, rest, bad = pipe.split(pipe.QUIT + b"x" * pipe.MAX_QUIT)
        self.assertTrue(bad)
        self.assertEqual(rest, b"")

    def test_a_frame_that_doesnt_fit_is_a_dropped_message(self):
        body = b'{"v":1,"type":"cookies"}'
        events, rest, bad = pipe.split(pipe.HEAD + str(len(body)).encode() + b"\n" + body)
        self.assertEqual(events, [("message", None)])
        self.assertFalse(bad)

    def test_anything_else_ends_the_connection(self):
        for data in (b"GET / HTTP/1.1\r\n", b"browser x\n{}", b"browser 99999999\n",
                     b"browser " + str(messages.MAX_MESSAGE + 1).encode() + b"\n",
                     b"browser 123456789012\n", pipe.PING + b"hello"):
            events, rest, bad = pipe.split(data)
            self.assertTrue(bad, data)
            self.assertEqual(rest, b"")

    def test_an_oversized_message_cant_be_framed(self):
        entry = listing_entry()
        entry["item"]["explicitMods"] = ["m" * 2000] * 200
        with self.assertRaises(ValueError):
            pipe.frame(listings_message(*[dict(entry, id=f"{i:064x}") for i in range(4)]))


class HostTests(unittest.TestCase):
    def run_host(self, frames: bytes, origin=messages.ALLOWED_ORIGIN, app=True):
        sent, logged = [], []
        self.details = []
        stdout = io.BytesIO()

        def send(data):
            sent.append(data)
            return app

        def log(code, detail=""):
            logged.append(code)
            self.details.append(detail)

        code = host.run(["host", origin, "--parent-window=0"] if origin else ["host"],
                        io.BytesIO(frames), stdout, send=send, log=log)
        return code, sent, logged, replies(stdout)

    def test_only_our_extension(self):
        frames = chrome_frame(messages.encode(listings_message()))
        for origin in (None, "chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/",
                       "chrome-extension://" + messages.EXTENSION_ID,
                       messages.ALLOWED_ORIGIN.upper(), "https://www.pathofexile.com/"):
            code, sent, logged, answers = self.run_host(frames, origin)
            self.assertEqual(code, 2, origin)
            self.assertEqual((sent, answers), ([], []))
            self.assertEqual(logged, ["origin"])

    def test_listings_pass_on_and_hello_is_a_ping(self):
        frames = (chrome_frame(messages.encode({"v": 1, "type": "hello"}))
                  + chrome_frame(messages.encode(search_message()))
                  + chrome_frame(messages.encode(listings_message(listing_entry(0),
                                                                  listing_entry(1)))))
        code, sent, logged, answers = self.run_host(frames)
        self.assertEqual(code, 0)
        self.assertEqual(sent, [pipe.PING, pipe.frame(search_message()),
                                pipe.frame(listings_message(listing_entry(0),
                                                            listing_entry(1)))])
        self.assertEqual([a["accepted"] for a in answers], [0, 0, 2])
        self.assertTrue(all(a["app"] and not a["dropped"] for a in answers))
        self.assertEqual(logged, [])

    def test_a_message_too_big_once_escaped_is_dropped_and_the_host_goes_on(self):
        """Review R-1 (v0.76.8): a message under 1 MB as UTF-8 but over it once escaped to
        ASCII for the pipe (Cyrillic text) is answered "dropped: too big", and the next
        message still passes on."""
        entries = []
        for i in range(20):
            entry = listing_entry(i)
            entry["item"]["explicitMods"] = ["\u0436" * 1000] * 15
            entries.append(entry)
        big = listings_message(*entries)
        body = json.dumps(big, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertLess(len(body), messages.MAX_MESSAGE)
        self.assertGreater(len(messages.encode(big)), messages.MAX_MESSAGE)
        frames = chrome_frame(body) + chrome_frame(messages.encode(listings_message()))
        code, sent, logged, answers = self.run_host(frames)
        self.assertEqual(code, 0)
        self.assertEqual(answers[0]["reason"], "too_big")
        self.assertTrue(answers[0]["dropped"])
        self.assertEqual(answers[1]["accepted"], 1)
        self.assertEqual(sent[-1], pipe.frame(listings_message()))
        self.assertEqual(logged, ["dropped"])
        self.assertEqual(self.details[0], messages.HOST_REASONS["too_big"])

    def test_a_bad_message_is_dropped_and_logged_without_its_content(self):
        secret = {"v": 1, "type": "listings", "league": LEAGUE, "search_id": SEARCH_ID,
                  "listings": [{**listing_entry(), "whisper": "@Seller SECRET"}]}
        code, sent, logged, answers = self.run_host(chrome_frame(json.dumps(secret).encode()))
        self.assertEqual(code, 0)
        self.assertEqual(sent, [pipe.PING])            # only "does the app run?"
        self.assertEqual(answers, [{"v": 1, "type": "status", "app": True, "accepted": 0,
                                    "dropped": True, "reason": "listing"}])
        self.assertEqual(logged, ["dropped"])
        self.assertEqual(self.details, ["a listing that doesn't fit"])   # fixed words only

    def test_why_a_message_was_dropped(self):
        for data, reason in ((b"x" * (messages.MAX_MESSAGE + 1), "too_big"),
                             (b"{not json", "not_json"), (b'{"v": 2}', "version"),
                             (b'{"v": 1, "type": "cookies"}', "unknown_type"),
                             (b'{"v": 1, "type": "hello", "extra": 1}', "fields")):
            self.assertEqual(messages.why(data), reason)
            self.assertIn(reason, messages.HOST_REASONS)

    def test_what_the_extension_left_out_is_logged_not_forwarded(self):
        note = {"v": 1, "type": "dropped", "what": "fetch", "seen": 10, "passed": 0,
                "reasons": {"too_deep": 10}}
        code, sent, logged, answers = self.run_host(chrome_frame(messages.encode(note)))
        self.assertEqual(code, 0)
        self.assertEqual(sent, [pipe.PING])            # nothing of it reaches the app
        self.assertEqual(answers[0]["dropped"], False)
        self.assertEqual(logged, ["left_out"])
        self.assertEqual(self.details,
                         ["10 listings seen, 0 passed on; left out: too deep (10)"])
        search = dict(note, what="search", seen=0, reasons={"no_search_id": 1})
        self.run_host(chrome_frame(messages.encode(search)))
        self.assertEqual(self.details, ["a search answer not passed on: no search id (1)"])

    def test_a_dropped_note_carries_only_counts_and_known_reasons(self):
        good = {"v": 1, "type": "dropped", "what": "fetch", "seen": 3, "passed": 1,
                "reasons": {"too_deep": 2}}
        self.assertEqual(messages.clean(good), good)
        for bad in (dict(good, reasons={"Seller#1234": 2}), dict(good, reasons={}),
                    dict(good, reasons={"too_deep": 0}), dict(good, seen=-1),
                    dict(good, seen=10**6), dict(good, what="live"), dict(good, seen=True),
                    dict(good, text="listing"), dict(good, reasons=["too_deep"])):
            self.assertIsNone(messages.clean(bad), bad)

    def test_an_oversized_frame_ends_the_host(self):
        frames = struct.pack("<I", messages.MAX_MESSAGE + 1) + b"x" * 10
        code, sent, logged, answers = self.run_host(frames)
        self.assertEqual(code, 3)
        self.assertEqual((sent, answers, logged), ([], [], ["too_big"]))

    def test_the_app_not_running(self):
        code, sent, logged, answers = self.run_host(
            chrome_frame(messages.encode(listings_message())), app=False)
        self.assertEqual(answers[0]["app"], False)
        self.assertEqual(answers[0]["accepted"], 0)
        self.assertEqual(logged, ["no_app"])

    def test_the_log_holds_only_fixed_lines_and_stays_small(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "browser_host.log"
            for _ in range(2000):
                host.write_log("dropped", path=path)
            host.write_log("dropped", messages.HOST_REASONS["listing"], path=path)
            self.assertLessEqual(path.stat().st_size, host.LOG_LIMIT + 200)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines)
            self.assertTrue(all(line[20:] in host.LOG_LINES.values() for line in lines[:-1]))
            self.assertEqual(lines[-1][20:], f"{host.LOG_LINES['dropped']}: "
                                             "a listing that doesn't fit")

    def test_no_pipe_means_the_app_isnt_running(self):
        self.assertFalse(host.send_to_app(b"x", path=r"\\.\pipe\no-such-pipe-for-tests"))

    def test_the_host_never_imports_qt_or_the_network(self):
        import re
        for name in ("host.py", "messages.py", "pipe.py", "stop.py", "../local_pipe.py"):
            text = (Path(host.__file__).parent / name).read_text(encoding="utf-8")
            imports = re.findall(r"^\s*(?:from\s+(\S+)\s+import|import\s+(\S+))", text,
                                 re.MULTILINE)
            modules = {a or b for a, b in imports}
            for word in ("PySide6", "socket", "urllib", "http", "requests", "winreg",
                         "ssl", "asyncio", "subprocess"):
                self.assertFalse([m for m in modules if word in m], (name, modules))


class FakeRegistry:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, path):
        return self.values.get(path)

    def set(self, path, value):
        self.values[path] = value

    def delete(self, path):
        self.values.pop(path, None)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.python = self.root / "python.exe"
        self.python.write_bytes(b"")
        self.src = Path(install.source_folder())
        self.registry = FakeRegistry()
        self.install = install.HostInstall(self.registry, self.root / "browser_host",
                                           self.python, self.src)

    def test_brave_is_covered_by_chromes_key_alone(self):
        """1.0.1.16: Brave on Windows reads Chrome's key (Chromium's launch_context_win.cc;
        brave-core doesn't change it on Windows), so no key of its own is written."""
        self.assertFalse(any("BraveSoftware" in key for key in install.BROWSERS.values()))
        self.assertEqual(install.SHARED_KEYS, {"Brave": "Chrome"})
        only_edge = install.State(files=True, browsers=("Edge",))
        self.assertEqual(only_edge.covered, ("Edge",))
        only_chrome = install.State(files=True, browsers=("Chrome",))
        self.assertEqual(only_chrome.covered, ("Chrome", "Brave"))

    def test_install_writes_the_two_files_and_two_keys(self):
        self.assertFalse(self.install.state().installed)
        state = self.install.install()
        self.assertTrue(state.installed)
        self.assertEqual(state.browsers, ("Chrome", "Edge"))
        self.assertEqual(state.covered, ("Chrome", "Edge", "Brave"))
        self.assertEqual(set(self.registry.values), set(install.BROWSERS.values()))
        self.assertTrue(all(v == str(self.install.manifest_path)
                            for v in self.registry.values.values()))
        data = json.loads(self.install.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data["allowed_origins"], [messages.ALLOWED_ORIGIN])
        self.assertEqual(data["name"], messages.HOST_NAME)
        self.assertEqual(data["type"], "stdio")
        self.assertEqual(Path(data["path"]), self.install.bat_path)
        bat = self.install.bat_path.read_bytes()
        self.assertIn(b"\r\n", bat)
        self.assertIn(b"-m windhover.browser.host %*", bat)
        self.assertEqual(sorted(p.name for p in self.install.folder.iterdir()),
                         sorted([install.BAT_NAME, install.MANIFEST_NAME]))

    def test_remove_takes_away_only_ours(self):
        self.install.install()
        chrome, edge = install.BROWSERS["Chrome"], install.BROWSERS["Edge"]
        self.registry.values[edge] = r"C:\someone\else.json"     # another tool's entry
        state = self.install.remove()
        self.assertFalse(state.installed)
        self.assertNotIn(chrome, self.registry.values)
        self.assertEqual(self.registry.values[edge], r"C:\someone\else.json")
        self.assertFalse(self.install.bat_path.exists())
        self.assertFalse(self.install.manifest_path.exists())
        self.install.remove()                                    # twice is fine

    def test_changed_files_are_not_installed(self):
        self.install.install()
        self.install.bat_path.write_text("@echo off\r\ncalc\r\n", encoding="utf-8")
        state = self.install.state()
        self.assertFalse(state.files)
        self.assertFalse(state.installed)

    def test_a_folder_the_start_file_cant_hold_is_refused(self):
        odd = install.HostInstall(self.registry, self.root / '100%"x', self.python, self.src)
        self.assertTrue(odd.problem())
        with self.assertRaises(ValueError):
            odd.install()
        self.assertEqual(self.registry.values, {})
        missing = install.HostInstall(self.registry, self.root / "h",
                                      self.root / "nope.exe", self.src)
        self.assertIn("Python", missing.problem())

    def test_the_installed_app_starts_its_own_exe_as_the_host(self):
        """v1.0.0.5: in the installed app host.bat runs the exe with --browser-host (Chrome's
        arguments after it), no Python and no source folder."""
        exe = self.root / "Programs" / "Windhover" / "Windhover.exe"
        frozen = install.HostInstall(self.registry, self.root / "browser_host",
                                     self.root / "nope.exe", self.root / "no-src",
                                     exe=exe, frozen=True)
        self.assertIn("wasn't found", frozen.problem())          # no exe yet
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        self.assertEqual(frozen.problem(), "")
        state = frozen.install()
        self.assertTrue(state.installed)
        bat = frozen.bat_path.read_bytes().decode("utf-8")
        self.assertEqual(bat.splitlines()[-1], f'"{exe}" --browser-host %*')
        self.assertNotIn("PYTHONPATH", bat)
        self.assertNotIn("python", bat.lower())
        self.assertTrue(all(v == str(frozen.manifest_path)
                            for v in self.registry.values.values()))
        frozen.remove()
        self.assertEqual(self.registry.values, {})
        odd = install.HostInstall(self.registry, self.root / "h", exe=self.root / '%x"' / "W.exe",
                                  frozen=True)
        self.assertIn("%", odd.problem())

    def test_the_extension_folder_is_the_bundles(self):
        from windhover.config.paths import BUNDLE_ROOT
        self.assertEqual(install.extension_folder(), BUNDLE_ROOT / "extension")
        self.assertTrue((install.extension_folder() / "manifest.json").is_file())

    def test_the_installed_app_shows_its_browser_extension_folder(self):
        """1.0.1.13: beside Windhover.exe, browser-extension (the build stamps it); while
        it is missing, the older _internal copy."""
        import tempfile
        from windhover.browser import install
        from windhover.config.paths import BUNDLE_ROOT
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "Windhover.exe"
            self.assertEqual(install.extension_folder(True, exe), BUNDLE_ROOT / "extension")
            (Path(d) / "browser-extension").mkdir()
            (Path(d) / "browser-extension" / "manifest.json").write_text("{}", encoding="utf-8")
            self.assertEqual(install.extension_folder(True, exe), Path(d) / "browser-extension")
            self.assertEqual(install.extension_folder(False, exe), BUNDLE_ROOT / "extension")

    def test_the_real_registry_touches_only_the_two_keys(self):
        with self.assertRaises(ValueError):
            install.WinUserRegistry().set(r"Software\Microsoft\Windows\CurrentVersion\Run",
                                          "x")
        with self.assertRaises(ValueError):
            install.WinUserRegistry().delete(r"Software\Google\Chrome")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def opened(query, league=LEAGUE, slot="Ring 2", name="Best mix"):
    return inbox.OpenedSearch(query=query, league=league, slot_key=slot, mode="mix",
                              name=name)


QUERY = {"query": {"status": {"option": "online"}, "stats": [
    {"type": "weight", "filters": [
        {"id": "explicit.stat_1", "value": {"weight": 10}},
        {"id": "explicit.stat_2", "value": {"weight": 2.5}}],
     "value": {"min": 40}}],
    "filters": {"type_filters": {"filters": {"category": {"option": "accessory.ring"}}}}},
    "sort": {"price": "asc"}}


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.inbox = inbox.Inbox(self.clock)

    def page_q(self, query=QUERY):
        return json.dumps(query, separators=(",", ":"), ensure_ascii=False)

    def test_the_address_matches_exactly(self):
        mine = opened(QUERY)
        self.inbox.note_opened(mine)
        self.inbox.note_opened(opened({"query": {"type": "Ruby Ring"}}, slot="Ring 1"))
        found = self.inbox.on_search(search_message(page_q=self.page_q()))
        self.assertIs(found.opened, mine)

    def test_the_same_stats_written_differently_match(self):
        mine = opened(QUERY)
        self.inbox.note_opened(mine)
        body = json.loads(json.dumps(QUERY))
        body["query"]["stats"][0]["filters"].reverse()
        body["query"]["stats"][0]["filters"][0]["value"] = {"weight": 2.5, "min": None}
        body["sort"] = {"statgroup.0": "desc"}
        self.assertIs(self.inbox.on_search(search_message(query=body)).opened, mine)

    def test_other_searches_dont_match(self):
        self.inbox.note_opened(opened(QUERY))
        other = json.loads(json.dumps(QUERY))
        other["query"]["stats"][0]["filters"][0]["value"]["weight"] = 11
        self.assertIsNone(self.inbox.on_search(search_message(query=other)).opened)
        self.assertIsNone(self.inbox.on_search(search_message(
            "Other1", league="Hardcore", page_q=self.page_q())).opened)
        self.assertIsNone(self.inbox.on_search(search_message("Other2")).opened)

    def test_an_opened_search_is_kept_three_hours(self):
        self.inbox.note_opened(opened(QUERY))
        self.clock.now += inbox.OPENED_FOR + 1
        self.assertIsNone(self.inbox.on_search(search_message(page_q=self.page_q())).opened)

    def test_at_most_ten_opened(self):
        for i in range(12):
            self.inbox.note_opened(opened({"query": {"type": f"Ring {i}"}}))
        self.assertEqual(len(self.inbox.opened), inbox.MAX_OPENED)

    def test_listings_are_marked_and_taken_once(self):
        self.inbox.on_search(search_message())
        found, new = self.inbox.on_listings(listings_message(listing_entry(0),
                                                             listing_entry(1)))
        self.assertEqual(len(new), 2)
        self.assertTrue(all(l.source == "browser" for l in new))
        self.assertEqual(new[0].seller, "Seller#1234")
        self.assertEqual(new[0].amount, 3)
        _, again = self.inbox.on_listings(listings_message(listing_entry(1),
                                                           listing_entry(2)))
        self.assertEqual([l.id for l in again], [f"{2:064x}"])
        self.assertEqual(self.inbox.received, 3)
        self.assertIsNotNone(self.inbox.last_contact)

    def test_listings_of_an_unknown_search(self):
        found, new = self.inbox.on_listings(listings_message(search_id="Unseen1"))
        self.assertIsNone(found.opened)
        self.assertEqual(len(new), 1)

    def test_every_kept_field_has_the_type_the_app_reads(self):
        """Review C-1 (v0.76.7): the type table covers exactly the kept fields, and the
        fixtures' and the extension tests' items pass it."""
        self.assertEqual(set(messages.ITEM_TYPES), set(messages.ITEM_KEYS))
        self.assertIsNone(messages.item_problem(listing_entry()["item"]))
        self.assertIsNone(messages.item_problem(
            {k: v for k, v in fetch_entry()["item"].items() if k in messages.ITEM_KEYS}))

    def test_an_odd_listing_is_skipped_alone_and_counted(self):
        """One listing whose name is `true` (the review's fuzz): skipped with its reason; the
        rest of the page is kept; seen again, it isn't counted twice."""
        odd = listing_entry(1)
        odd["item"]["name"] = True
        message = messages.clean(listings_message(listing_entry(0), odd, listing_entry(2)))
        self.assertIsNotNone(message)                # the format itself lets it through
        _, new = self.inbox.on_listings(message)
        self.assertEqual([l.id for l in new], [f"{0:064x}", f"{2:064x}"])
        self.assertEqual(dict(self.inbox.skipped), {"an odd field (name)": 1})
        self.inbox.on_listings(message)
        self.assertEqual(sum(self.inbox.skipped.values()), 1)
        self.assertEqual(self.inbox.skipped_text(),
                         "1 listing skipped: odd data from the site (an odd field (name))")

    def test_the_loose_list_keeps_the_newest_fifty(self):
        found, _ = self.inbox.on_listings(listings_message())
        for i in range(30):
            _, new = self.inbox.on_listings(listings_message(listing_entry(2 * i + 1),
                                                             listing_entry(2 * i + 2)))
            self.inbox.keep_loose(found, new)
        self.assertEqual(len(self.inbox.loose), inbox.MAX_LOOSE)
        self.assertEqual(self.inbox.loose[0][1].id, f"{59:064x}")   # the newest page first
        self.inbox.clear_loose()
        self.assertEqual(self.inbox.loose, [])


try:
    from PySide6.QtNetwork import QLocalSocket
    from tests.test_ui import QApplication, UiTestCase, _wait_for
except ImportError:   # pragma: no cover
    QApplication = None
    UiTestCase = unittest.TestCase


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class ExtensionToAppTests(unittest.TestCase):
    """What clean.js sends is what the app's format takes."""

    def test_clean_js_output_fits(self):
        from PySide6.QtQml import QJSEngine
        QApplication.instance() or QApplication([])
        engine = QJSEngine()
        ns = engine.importModule(str(EXT / "clean.js"))
        self.assertFalse(ns.isError(), ns.toString())
        engine.globalObject().setProperty("clean", ns)
        engine.globalObject().setProperty("data", json.dumps(
            {"result": [fetch_entry(i) for i in range(3)]}))
        result = engine.evaluate("JSON.stringify(clean.buildListings(JSON.parse(data), "
                                 f"'{LEAGUE}', '{SEARCH_ID}'))")
        message = json.loads(result.toString())
        self.assertEqual(messages.clean(message), message)
        self.assertEqual(len(message["listings"]), 3)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class PipeServerTests(UiTestCase):
    """A frame written to the app's own pipe reaches receive_browser."""

    def test_a_browser_frame_over_the_pipe(self):
        from windhover import single_instance
        from windhover.local_pipe import SERVER_NAME
        self.assertEqual(single_instance.SERVER_NAME, SERVER_NAME)
        name = f"{SERVER_NAME}-test-{time.monotonic_ns()}"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = single_instance.SingleInstance(Path(folder.name) / "test.lock", name)
        self.addCleanup(server.release)          # first out: before the folder goes
        self.assertTrue(server.acquire())
        got, contacts = [], []
        server.browser_message.connect(got.append)
        server.browser_contact.connect(lambda: contacts.append(1))
        socket = QLocalSocket()
        socket.connectToServer(name)
        self.assertTrue(socket.waitForConnected(2000))
        frame = pipe.frame(listings_message())
        socket.write(pipe.PING + frame[:10])
        socket.flush()
        _wait_for(lambda: contacts, 5)
        socket.write(frame[10:])
        socket.flush()
        _wait_for(lambda: got, 5)
        self.assertEqual(got, [listings_message()])
        socket.write(b"GET / HTTP/1.1\r\n")     # anything else: the connection ends
        socket.flush()
        _wait_for(lambda: socket.state() == QLocalSocket.LocalSocketState.UnconnectedState, 5)
        self.assertEqual(len(got), 1)


try:
    from tests.test_upgrade_panel import PanelBase, fetch_answer
except ImportError:   # pragma: no cover
    PanelBase = unittest.TestCase


def as_extension_passes(entry: dict) -> dict:
    """A fetch answer's entry cut to what the extension passes on (clean.js cleanListing)."""
    src = entry["listing"]
    listing = {k: src[k] for k in ("indexed", "fee") if k in src}
    if "price" in src:
        listing["price"] = {k: v for k, v in src["price"].items()
                            if k in ("type", "currency", "amount")}
    account = src.get("account") or {}
    seller = {"online": {} if isinstance(account.get("online"), dict) else None}
    if account.get("name"):
        seller["name"] = account["name"]
    listing["account"] = seller
    item = {k: v for k, v in entry["item"].items() if k in messages.ITEM_KEYS}
    return {"id": entry["id"], "listing": listing, "item": item}


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class AppRoutingTests(PanelBase):
    """Listings of the search opened from Find upgrades come back to its panel, marked "from
    browser" and compared with the build; the app sends no request for them."""

    def open(self, *args, **kwargs):
        """The panel, with a helper install of its own (a stand-in registry, a temporary
        folder: not installed), so no test reads this PC's real install."""
        import tempfile
        from windhover.browser import install
        app, panel = super().open(*args, **kwargs)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        app._browser_install = install.HostInstall(FakeRegistry(), folder / "browser_host")
        return app, panel

    def opened_panel(self):
        from unittest import mock
        from urllib.parse import parse_qs, urlsplit
        app, panel = self.open()
        self.ranked(app, panel)
        panel.set_mode("mix")
        urls = []
        patcher = mock.patch("PySide6.QtGui.QDesktopServices.openUrl",
                             side_effect=lambda url: urls.append(
                                 bytes(url.toEncoded()).decode("ascii")) or True)
        patcher.start()
        self.addCleanup(patcher.stop)
        panel.open_button.click()
        self.assertEqual(len(urls), 1)
        return app, panel, parse_qs(urlsplit(urls[0]).query)["q"][0]

    @staticmethod
    def page(app, start, count, search_id=SEARCH_ID):
        ids = [f"{i:064x}" for i in range(start, start + count)]
        return listings_message(*[as_extension_passes(e)
                                  for e in fetch_answer(ids)["result"]],
                                search_id=search_id, league=app.pricing_league())

    def test_the_opened_searchs_listings_come_to_the_panel(self):
        from windhover.ui.upgrade_panel import FROM_BROWSER, ListingRow
        app, panel, page_q = self.opened_panel()
        sent = list(self.transport.requests)
        app.receive_browser(messages.clean(search_message(
            league=app.pricing_league(), total=25, page_q=page_q)))
        app.receive_browser(messages.clean(self.page(app, 1, 10)))
        self.compared(app, panel)
        self.assertEqual(len(panel.listings), 10)
        self.assertTrue(all(r.listing.source == "browser" for r in panel.listings))
        self.assertTrue(all(r.measure is not None or r.problem for r in panel.listings))
        self.assertTrue(panel.shown_mix.browser == SEARCH_ID)
        self.assertTrue(panel.shown_mix.name.startswith("Browser · "))
        self.assertIn("From your browser: 10 listings", panel.search_note.text())
        self.assertFalse(panel.more_results.isVisible())          # no "Load 10 more"
        # v1.0.0.13: the count line names the site's order of the search that was opened
        self.assertTrue(panel.count_text.startswith(
            "25 found · sorted by the weighted sum on the site · 10 from your browser · "),
            panel.count_text)
        self.assertTrue(panel.results_title.text().startswith("Best mix · Browser · "))
        self.assertNotIn("kept from earlier", panel.results_title.text())
        self.assertIn("“Load more” on the site", panel.results_count.toolTip())
        rows = panel.findChildren(ListingRow)
        self.assertTrue(rows)
        from PySide6.QtWidgets import QLabel
        tags = [w.text() for r in rows for w in r.findChildren(QLabel)
                if w.text() == FROM_BROWSER]
        self.assertEqual(len(tags), len(rows))
        # the site's "Load more", clicked in the browser: the next listings join
        app.receive_browser(messages.clean(self.page(app, 9, 6)))   # 9 and 10 again
        self.compared(app, panel)
        self.assertEqual(len(panel.listings), 14)
        self.assertEqual(self.transport.requests, sent)            # the app sent nothing
        self.assertEqual(app.browser_inbox().loose, [])

    def test_a_browser_run_of_the_same_search_joins_its_row(self):
        """v1.0.0.15: a kept search is what was asked, so the browser's run of a search the
        app ran takes that search's row (its latest run), the site's later pages still
        reach it, and the app's own next run takes the row back."""
        from urllib.parse import parse_qs, urlsplit
        app, panel = self.open()
        self.ranked(app, panel)
        panel.set_mode("mix")
        panel.search_button.click()                    # the app's own run of the search
        self.compared(app, panel)
        own = panel.shown_mix
        self.assertEqual((len(panel.mix_rows()), own.browser, own.runs), (1, "", 1))
        urls = self.open_urls()
        panel.open_button.click()                      # the same search, in the browser
        page_q = parse_qs(urlsplit(urls[0]).query)["q"][0]
        sent = list(self.transport.requests)
        app.receive_browser(messages.clean(search_message(
            league=app.pricing_league(), total=25, page_q=page_q)))
        app.receive_browser(messages.clean(self.page(app, 1, 10)))
        self.compared(app, panel)
        mix = panel.shown_mix
        self.assertEqual([r.mix for r in panel.mix_rows()], [mix])      # still one row
        self.assertEqual(mix.query_key, own.query_key)
        self.assertEqual((mix.browser, mix.runs), (SEARCH_ID, 2))
        self.assertTrue(mix.name.startswith("Browser · "))
        self.assertRegex(panel.mix_rows()[0].name.toolTip(),
                         r"Searched again \d\d:\d\d by your browser \(2 times\)")
        self.assertTrue(all(r.listing.source == "browser" for r in panel.listings))
        app.receive_browser(messages.clean(self.page(app, 11, 5)))      # the site's Load more
        self.compared(app, panel)
        self.assertEqual((len(panel.mix_rows()), len(mix.listings)), (1, 15))
        self.assertEqual(self.transport.requests, sent)                 # nothing sent for it
        panel.search_button.click()                    # the app's own run again
        self.compared(app, panel)
        self.assertEqual(len(panel.mix_rows()), 1)
        self.assertEqual((panel.shown_mix.browser, panel.shown_mix.runs), ("", 3))
        self.assertFalse(panel.shown_mix.name.startswith("Browser · "))

    def open_urls(self):
        from unittest import mock
        urls = []
        patcher = mock.patch("PySide6.QtGui.QDesktopServices.openUrl",
                             side_effect=lambda url: urls.append(
                                 bytes(url.toEncoded()).decode("ascii")) or True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return urls

    def bridge(self, app, installed=True):
        """The extension has said hello and the helper is (or isn't) installed."""
        from unittest import mock
        from windhover.browser.install import State
        state = State(files=installed, browsers=("Chrome",) if installed else ())
        patcher = mock.patch.object(app.browser_install(), "state", return_value=state)
        patcher.start()
        self.addCleanup(patcher.stop)
        app.browser_contact()          # after the stand-in: never the real registry

    def test_best_mix_with_the_extension_opens_the_browser_at_once(self):
        # v0.74.6 (the maintainer's point 3): no weighted search the site refuses this tool first
        from urllib.parse import parse_qs, urlsplit
        from windhover.ui.upgrade_panel import BRIDGE_SEARCH_NOTE, BRIDGE_SEARCH_TIP
        app, panel = self.open()
        self.ranked(app, panel)
        panel.set_mode("mix")
        urls = self.open_urls()
        self.bridge(app)
        panel._search_tip()
        self.assertEqual(panel.search_button.toolTip(), BRIDGE_SEARCH_TIP)
        panel.search_button.click()
        self.assertEqual(self.transport.requests, [])          # nothing sent by this tool
        self.assertEqual(len(urls), 1)
        self.assertIn("/trade2/search/poe2/", urls[0])
        self.assertEqual(panel.search_note.text(), BRIDGE_SEARCH_NOTE)
        page_q = parse_qs(urlsplit(urls[0]).query)["q"][0]
        app.receive_browser(messages.clean(search_message(
            league=app.pricing_league(), total=10, page_q=page_q)))
        app.receive_browser(messages.clean(self.page(app, 1, 10)))
        self.compared(app, panel)
        self.assertEqual(len(panel.listings), 10)              # they came back here
        self.assertTrue(panel.shown_mix.name.startswith("Browser · "))
        self.assertEqual(self.transport.requests, [])

    def test_without_the_extension_best_mix_searches_as_before(self):
        app, panel = self.open()
        self.ranked(app, panel)
        panel.set_mode("mix")
        urls = self.open_urls()
        from windhover.ui.upgrade_panel import BRIDGE_SEARCH_NOTE
        panel.search_button.click()                       # never heard from the extension
        self.settle(app, panel, lambda: panel.search_button.isEnabled())
        self.assertGreater(self.transport.count("/search/"), 0)   # sent as today
        self.assertEqual(urls, [])
        self.bridge(app, installed=False)                 # heard, but the helper is gone
        panel.search_button.click()                       # (the same search: from the cache)
        self.settle(app, panel, lambda: panel.search_button.isEnabled())
        self.assertEqual(urls, [])
        self.assertNotEqual(panel.search_note.text(), BRIDGE_SEARCH_NOTE)
        self.assertNotIn("browser", panel.search_button.toolTip())

    def test_a_normal_search_is_never_turned_into_a_browser_search(self):
        app, panel = self.open()
        self.ranked(app, panel)
        urls = self.open_urls()
        self.bridge(app)
        panel.search_button.click()
        self.compared(app, panel)
        self.assertEqual(urls, [])
        self.assertEqual(self.transport.count("/search/"), 1)

    def test_other_searches_go_to_the_build_pages_browser_tab(self):
        app, panel, page_q = self.opened_panel()
        sent = list(self.transport.requests)
        app.receive_browser(messages.clean(search_message("Mine1", league=app.pricing_league(),
                                                          total=3)))
        app.receive_browser(messages.clean(self.page(app, 1, 3, search_id="Mine1")))
        page = app.main_window.build_page
        self.assertEqual(len(app.browser_inbox().loose), 3)
        self.assertEqual(page.tabs.buttons()[2].text(), "Browser (3)")
        self.assertEqual(page.browser_box.entries(), [])      # not built while hidden
        self.assertTrue(page.browser_box.stale)
        page.tabs.buttons()[2].click()                          # the Browser tab
        self.assertEqual(len(page.browser_box.entries()), 3)
        self.assertEqual(panel.listings, [])
        page.browser_box.clear_button.click()
        self.assertEqual(page.browser_box.entries(), [])
        self.assertEqual(page.tabs.buttons()[2].text(), "Browser")
        self.assertEqual(self.transport.requests, sent)

    def test_odd_listings_never_empty_the_browser_tab(self):
        """Review C-1 (v0.76.7): a fuzz of wrong-typed item fields (as the review's) goes
        through the app's own path without an exception; the good listings stay shown and
        the count says what was skipped. A row that still can't be built, or a tooltip
        that can't be drawn, is left out and said, never raised."""
        from unittest import mock
        from windhover.ui import browser_list
        app, panel, _ = self.opened_panel()
        sent = list(self.transport.requests)
        odd_values = (True, 7, -1.5, "x", [1], [[]], {"a": 1}, None, [{"values": 5}])
        n = 0
        for key in sorted(messages.ITEM_KEYS):
            for value in odd_values:
                n += 1
                entry = listing_entry(n)
                entry["item"][key] = value
                message = messages.clean(listings_message(entry, listing_entry(5000 + n),
                                                          league=app.pricing_league()))
                app.receive_browser(message)   # None (dropped whole) is fine too
        page = app.main_window.build_page
        page.tabs.buttons()[2].click()                          # the Browser tab
        rows = page.browser_box.entries()
        self.assertGreater(len(rows), 0)
        self.assertIn("skipped: odd data from the site", page.browser_box.count.text())
        # a row that fails to build anyway is left out and said
        real = browser_list.BrowserRow
        calls = []

        def flaky(row, league, owner):
            calls.append(1)
            if len(calls) == 1:
                raise TypeError("odd")
            return real(row, league, owner)
        with mock.patch.object(browser_list, "BrowserRow", flaky):
            box = browser_list.BrowserList(app)               # every row built anew
        self.addCleanup(box.deleteLater)
        self.assertEqual(len(box.entries()), len(rows) - 1)
        self.assertIn("1 not shown: odd data from the site", box.count.text())
        # a tooltip that can't be drawn: no tooltip, no exception
        row = page.browser_box.entries()[0]
        with mock.patch.object(page.browser_box, "tooltip",
                               side_effect=TypeError("odd")):
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QEnterEvent
            row.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
        self.assertEqual(self.transport.requests, sent)

    def test_a_message_builds_only_the_new_rows_and_none_while_hidden(self):
        """Review W-1 (v1.0.0.7): each message rebuilt all 50 rows on the UI thread (145 ms),
        also while the list wasn't shown. A hello or a search builds none; a hidden list
        builds nothing until it is shown; a shown list builds only the new listings' rows
        and keeps the others."""
        app, panel, _ = self.opened_panel()
        page = app.main_window.build_page
        box = page.browser_box
        league = app.pricing_league()
        app.receive_browser(messages.clean(search_message("Mine1", league=league, total=50)))
        for start in range(0, 50, 10):
            app.receive_browser(messages.clean(listings_message(
                *[listing_entry(start + i) for i in range(10)], search_id="Mine1",
                league=league)))
        self.assertEqual(len(app.browser_inbox().loose), 50)
        self.assertEqual(box.built, 0)                          # hidden: nothing built
        self.assertEqual(page.tabs.buttons()[2].text(), "Browser (50)")
        page.tabs.buttons()[2].click()
        self.assertEqual((box.built, len(box.entries())), (50, 50))
        first = box.entries()[0]
        app.receive_browser({"v": 1, "type": "hello"})
        app.receive_browser(messages.clean(search_message("Mine2", league=league)))
        self.assertEqual(box.built, 50)                         # nothing for these
        app.receive_browser(messages.clean(listings_message(
            listing_entry(100), search_id="Mine1", league=league)))
        rows = box.entries()
        self.assertEqual((box.built, len(rows)), (51, 50))      # one new, the oldest gone
        self.assertIs(rows[1], first)                           # the others kept
        self.assertEqual(rows[0].row.listing.id, f"{100:064x}")
        page.tabs.buttons()[0].click()                          # hidden again
        app.receive_browser(messages.clean(listings_message(
            listing_entry(101), listing_entry(102), search_id="Mine1", league=league)))
        self.assertEqual(box.built, 51)
        page.tabs.buttons()[2].click()                          # caught up when shown
        self.assertEqual(box.built, 53)
        self.assertEqual([r.row.listing.id for r in box.entries()[:2]],
                         [f"{101:064x}", f"{102:064x}"])
        box.clear_button.click()
        self.assertEqual(box.entries(), [])

    def test_a_dropped_message_is_counted_and_nothing_else(self):
        app, panel, _ = self.opened_panel()
        app.receive_browser(None)
        self.assertEqual(app.browser_inbox().dropped, 1)
        self.assertEqual(panel.listings, [])

    def test_settings_install_and_remove(self):
        app, panel = self.open()
        root = Path(self._dir.name)
        python = root / "python.exe"
        python.write_bytes(b"")
        registry = FakeRegistry()
        app._browser_install = install.HostInstall(registry, root / "browser_host", python,
                                                   install.source_folder())
        settings = app.main_window.settings_page
        settings.refresh_browser()
        self.assertEqual(settings.browser_state.text(), "Not installed.")
        self.assertFalse(settings.browser_remove.isEnabled())
        settings.browser_install.click()
        self.assertEqual(settings.browser_state.text(), "Installed for Chrome, Edge and Brave.")
        self.assertEqual(set(registry.values), set(install.BROWSERS.values()))
        self.assertTrue(settings.browser_remove.isEnabled())
        self.assertIn(messages.EXTENSION_ID,
                      "\n".join(w.text() for w in settings.findChildren(
                          type(settings.browser_contact))))
        app.receive_browser({"v": 1, "type": "hello"})
        self.assertIn("Last message from the browser", settings.browser_contact.text())
        settings.browser_remove.click()
        self.assertEqual(settings.browser_state.text(), "Not installed.")
        self.assertEqual(registry.values, {})



class ExtensionVersionFormatTests(unittest.TestCase):
    """1.0.1.14: the extension's version message, and the helper asking for it."""

    def test_the_version_message_fits_only_exactly(self):
        good = {"v": 1, "type": "version", "extension": "1.0.1.14"}
        self.assertEqual(messages.clean(dict(good)), good)
        for bad in ({**good, "extra": 1}, {**good, "extension": "1.0.1.14.2"},
                    {**good, "extension": "x"}, {**good, "extension": 14},
                    {"v": 1, "type": "version"}, {**good, "extension": "1.0.1.14 "}):
            with self.subTest(bad):
                self.assertIsNone(messages.clean(bad))
        self.assertNotEqual(messages.why(messages.encode({**good, "extension": "x"})),
                            "unknown_type")
        # the hello stays exactly as before: an older app's parser takes it
        self.assertIsNone(messages.clean({"v": 1, "type": "hello", "extension": "1.0.1.14"}))

    def run_host(self, *bodies):
        sent, stdout = [], io.BytesIO()
        frames = b"".join(chrome_frame(messages.encode(b)) for b in bodies)
        host.run(["host", messages.ALLOWED_ORIGIN], io.BytesIO(frames), stdout,
                 send=lambda data: sent.append(data) or True, log=lambda *a: None)
        return sent, replies(stdout)

    def test_the_helper_asks_on_a_hello_and_passes_the_version_on(self):
        sent, answers = self.run_host({"v": 1, "type": "hello"},
                                      {"v": 1, "type": "version", "extension": "1.0.1.14"},
                                      listings_message())
        self.assertIs(answers[0].get("ask_version"), True)        # the answer to the hello
        self.assertNotIn("ask_version", answers[1])
        self.assertNotIn("ask_version", answers[2])
        self.assertEqual(sent[0], pipe.PING)
        events, rest, bad = pipe.split(sent[1])
        self.assertEqual((events, rest, bad), ([("message", {"v": 1, "type": "version",
                                                            "extension": "1.0.1.14"})],
                                               b"", False))


class ExtensionVersionNoteTests(unittest.TestCase):
    """browser/ext_version.py (1.0.1.14): when "Press Reload …" shows."""

    def test_versions_compare_by_their_numbers(self):
        from windhover.browser import ext_version as ev
        self.assertTrue(ev.older("0.1.2", "1.0.1"))
        self.assertTrue(ev.older("1.0.1", "1.0.1.14"))
        self.assertTrue(ev.older("1.0.1.9", "1.0.1.14"))       # not as text
        self.assertFalse(ev.older("1.0.1.14", "1.0.1.14"))
        self.assertFalse(ev.older("1.0.2", "1.0.1.14"))
        self.assertFalse(ev.older("x", "1.0.1"))

    def test_the_note_rules(self):
        from windhover.browser import ext_version as ev
        note = ev.NOTE
        self.assertEqual(note, f"Press Reload on the {APP_NAME} extension in "
                               "chrome://extensions to update it.")
        rule = ev.reload_note
        self.assertEqual(rule("1.0.1", "1.0.1.14", True, "", "1.0.1.14", False), (note, False))
        self.assertEqual(rule("1.0.1.14", "1.0.1.14", True, "", "1.0.1.14", False), ("", False))
        self.assertEqual(rule("1.0.2", "1.0.1.14", True, "", "1.0.1.14", False), ("", False))
        # not known: once after each update, only with the helper installed
        self.assertEqual(rule(None, "1.0.1.14", True, "1.0.1.13", "1.0.1.14", False),
                         (note, True))
        self.assertEqual(rule(None, "1.0.1.14", True, "1.0.1.14", "1.0.1.14", False),
                         ("", False))
        self.assertEqual(rule(None, "1.0.1.14", True, "1.0.1.14", "1.0.1.14", True),
                         (note, True))                       # the rest of that session
        self.assertEqual(rule(None, "1.0.1.14", False, "", "1.0.1.14", False), ("", False))

    def test_the_shipped_version_is_read_from_the_folders_manifest(self):
        import tempfile
        from windhover.browser import ext_version as ev
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(ev.shipped_version(Path(d)))
            (Path(d) / "manifest.json").write_text('{"version": "1.0.1.14"}', encoding="utf-8")
            self.assertEqual(ev.shipped_version(Path(d)), "1.0.1.14")
            (Path(d) / "manifest.json").write_text("{", encoding="utf-8")
            self.assertIsNone(ev.shipped_version(Path(d)))


@tests.needs_regex_data
class ExtensionVersionAppTests(PanelBase):
    """The app with a stand-in helper install: Settings → Browser extension's steps and
    button, and the "Press Reload" line there and on the Build page's Browser tab."""
    bridge = AppRoutingTests.bridge

    def open(self, *args, **kwargs):
        """As AppRoutingTests.open: a stand-in helper install, never this PC's real one."""
        import tempfile
        app, panel = super().open(*args, **kwargs)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        app._browser_install = install.HostInstall(FakeRegistry(), folder / "browser_host")
        return app, panel

    def app_shipping(self, version="1.0.1.14"):
        app, _panel = self.open()
        app._shipped_extension = version   # the folder it ships (read once in the app)
        return app

    def notes(self, app):
        build = app.main_window.build_page
        build.refresh_browser_note()
        settings = app.main_window.settings_page
        settings.refresh_browser()
        return settings.browser_note.text(), build.browser_box.note.text()

    def test_settings_shows_the_button_and_the_five_steps(self):
        from windhover.browser import install as inst
        app = self.app_shipping()
        settings = app.main_window.settings_page
        self.assertEqual(settings.browser_open_folder.text(), "Open extension folder")
        steps = [w.text() for w in settings.browser_steps]
        self.assertEqual(len(steps), 5)
        self.assertEqual(steps[0], "1. Click <b>Install</b> above (once).")
        self.assertTrue(steps[1].startswith("2. Open <b>chrome://extensions</b>"))
        self.assertIn("edge://extensions", steps[1])
        self.assertIn("brave://extensions", steps[1])
        self.assertIn("3. Turn on <b>Developer mode</b>", steps[2])
        self.assertIn("4. Click <b>Load unpacked</b>", steps[3])
        self.assertTrue(steps[4].startswith("5. Pick this folder"))
        self.assertEqual(settings.browser_folder.text(), str(inst.extension_folder()))
        from unittest import mock
        with mock.patch("PySide6.QtGui.QDesktopServices.openUrl") as opened:
            settings.browser_open_folder.click()
        self.assertEqual(opened.call_args[0][0].toLocalFile().replace("/", "\\"),
                         str(inst.extension_folder()).replace("/", "\\"))

    def test_an_older_extension_gets_the_note_until_it_is_reloaded(self):
        from windhover.browser.ext_version import NOTE
        app = self.app_shipping()
        self.bridge(app)
        app.receive_browser({"v": 1, "type": "version", "extension": "1.0.1"})
        self.assertEqual(app.browser_inbox().extension_version, "1.0.1")
        self.assertEqual(self.notes(app), (NOTE, NOTE))
        self.assertEqual(self.notes(app), (NOTE, NOTE))           # every time, not once
        self.assertEqual(app.settings.browser_extension_noted, "")
        app.receive_browser({"v": 1, "type": "version", "extension": "1.0.1.14"})  # Reload
        self.assertEqual(self.notes(app), ("", ""))
        self.assertFalse(app.main_window.settings_page.browser_note.isVisibleTo(
            app.main_window.settings_page))

    def test_an_unknown_version_gets_the_note_once_after_each_update(self):
        from windhover import APP_VERSION
        from windhover.browser.ext_version import NOTE
        app = self.app_shipping()
        self.assertEqual(self.notes(app), ("", ""))               # helper not installed
        self.bridge(app)                                          # installed, an old extension
        app.settings.browser_extension_noted = "1.0.0.1"          # an earlier version
        self.assertEqual(app.browser_extension_note(shown=False), NOTE)
        self.assertEqual(app.settings.browser_extension_noted, "1.0.0.1")    # not seen yet
        self.assertEqual(app.browser_extension_note(shown=True), NOTE)
        self.assertEqual(app.settings.browser_extension_noted, APP_VERSION)  # seen: saved
        self.assertEqual(self.notes(app), (NOTE, NOTE))           # the rest of this session
        app._extension_note_shown = False                         # the next start
        self.assertEqual(self.notes(app), ("", ""))
        app.settings.browser_extension_noted = "1.0.1.99"         # another update
        self.assertEqual(self.notes(app), (NOTE, NOTE))
        # once its version is known, only the comparison counts
        app.receive_browser({"v": 1, "type": "version", "extension": "1.0.1.14"})
        self.assertEqual(self.notes(app), ("", ""))


class ReadsPageTests(unittest.TestCase):
    """What this tool reads names the extension, what it passes on, the files and the two
    registry entries (CLAUDE.md section 1)."""

    def test_the_reads_page_says_it(self):
        from windhover.ui.pages.reads import READS, SUMMARIES
        entries = {what: text for _section, rows in READS for what, _v, _a, text in rows}
        self.assertIn("Browser extension", entries)
        self.assertIn("Browser extension helper", entries)
        self.assertTrue({"Browser extension", "Browser extension helper"} <= set(SUMMARIES))
        text = entries["Browser extension"]
        for words in ("www.pathofexile.com/trade2", "?q=", "Live searches are ignored",
                      "cookies", "whispers", "native messaging", "local pipe",
                      "No network port"):
            self.assertIn(words, text)
        helper = entries["Browser extension helper"]
        for key in install.BROWSERS.values():
            self.assertIn("HKCU\\" + key, helper)
        self.assertIn("browser_host.log", entries["Files written"])
