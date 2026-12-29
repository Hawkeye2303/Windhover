"""Settings → Game data → "Update regex data" without its window (windhover/regex_update.py and the
helper, regex_builder/worker.py): the downloads, the building, the check and the swap, with the
small made-up export of tests/fixtures/regex_own and a fake transport. No network."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tests
from windhover import regex_data as R
from windhover import regex_update as U
from windhover.launcher import REGEX_BUILD, helper_command
from windhover.pricing.http import (PICTURE_HOSTS, HttpError, HttpResponse, check_request,
                                    project_agent)
from windhover.pricing.names_update import UpdateCancelled, UpdateError
from windhover.pricing.ratelimit import RateLimiter, parse_limit_text
from windhover.regex_builder import generator as G
from windhover.regex_builder import make_data, worker

ROOT = Path(__file__).resolve().parent.parent
EXPORT = tests.FIXTURES / "regex_own"
INDEX = b"<html><head><title>PoE2 export version 1.0.9.9</title></head></html>"
OLD, NEW = "Sat, 12 Dec 2026 20:07:01 GMT", "Mon, 28 Dec 2026 10:00:00 GMT"
WORDS = ["Monsters glow brighter in the dark", "Glimmer Shards"]


def made_up_worker(*extra):
    script = str(ROOT / "tests" / "regex_build_worker.py")
    return lambda args: [sys.executable, script, *extra, *args]


class Site:
    """RePoE-fork, as UrllibTransport shows it."""

    def __init__(self, last_modified: str = NEW):
        self.last_modified = last_modified
        self.requests: list[tuple[str, dict]] = []
        self.status = 200
        self.answer_headers: dict[str, str] = {}
        self.cut: str | None = None      # this file ends early
        self.bodies: dict[str, bytes] = {}   # in place of the fixture's
        self.fail: str | None = None     # the connection breaks at this file

    def send(self, method, url, headers, body):
        check_request(url, headers, PICTURE_HOSTS)
        self.requests.append((url, dict(headers)))
        assert method == "GET" and body is None
        return HttpResponse(self.status, self.answer_headers, INDEX)

    def download(self, url, headers, dest, max_bytes, progress=None, cancelled=None):
        check_request(url, headers, PICTURE_HOSTS)
        self.requests.append((url, dict(headers)))
        name = url.rsplit("/", 1)[1]
        body = self.bodies.get(name) or (EXPORT / name).read_bytes()
        if cancelled():
            raise HttpError("cancelled")
        if name == self.fail:
            raise HttpError("network error: the connection was reset")
        sent = body[:len(body) // 2] if name == self.cut else body
        Path(dest).write_bytes(sent)
        progress(len(sent), len(body))
        return HttpResponse(200, {"last-modified": self.last_modified,
                                  "content-length": str(len(body))})


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.trade, self.copies = self.root / "trade", self.root / "copies"
        self.trade.mkdir()
        self.copies.mkdir()
        (self.trade / "stats.json").write_text(json.dumps({"result": [
            {"id": "explicit", "entries": [{"id": f"explicit.{i}", "text": t}
                                           for i, t in enumerate(WORDS)]}]}), encoding="utf-8")
        (self.trade / "items.json").write_text(json.dumps({"result": []}), encoding="utf-8")
        self.data = R.RegexData(self.root / "shipped", self.root / "own")
        self.site = Site()
        self.now, self.slept, self.said = 1000.0, [], []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def update(self, *worker_options) -> U.RegexDataUpdate:
        self.pace = getattr(self, "pace", None) or RateLimiter(
            {"repoe": parse_limit_text(U.PACE)}, clock=lambda: self.now)
        self.env = mock.patch.dict(os.environ, {"PYTHONPATH": str(ROOT / "src")})
        self.env.start()
        self.addCleanup(self.env.stop)
        return U.RegexDataUpdate(self.data, self.site, self.pace, trade_dir=self.trade,
                                 copies=self.copies, command=made_up_worker(*worker_options),
                                 sleep=self.sleep)

    def run_it(self, *options, cancelled=lambda: False) -> U.Result:
        return self.update(*options).run(lambda f, t: self.said.append((f, t)), cancelled)

    def ship(self, exported: str) -> None:
        """The shipped data: a set with this export's date."""
        made = self.run_it().made
        self.assertIsNotNone(made)
        shutil.copytree(made.folder, self.data.shipped)
        shutil.rmtree(self.data.own)
        source = json.loads((self.data.shipped / "source.json").read_text(encoding="utf-8"))
        source["repoe_last_modified"] = exported
        (self.data.shipped / "source.json").write_text(json.dumps(source), encoding="utf-8")
        self.site.requests.clear()
        self.said.clear()

    def assert_nothing_left(self) -> None:
        """Of an update that brought nothing."""
        self.assertEqual([p.name for p in self.data.own.iterdir()], [])


class WholeRunTests(Case):
    def test_the_same_files_as_the_tool(self):
        """The same input gives byte for byte what tools/build_regex_data.py writes."""
        made = self.run_it().made
        raw = self.root / "raw"
        shutil.copytree(EXPORT, raw)
        make_data.write_source_info(raw, "x", "2026-12-30", "1.0.9.9",
                                    {"mods.min.json": {"last_modified": NEW}})
        out = self.root / "tool"
        sys.path.insert(0, str(ROOT / "tools"))
        self.addCleanup(sys.path.remove, str(ROOT / "tools"))
        import build_regex_data as tool
        out.mkdir()
        make_data.write(tool.build(raw, self.copies, quiet=True, workers=1, trade_dir=self.trade),
                        out)
        for name in R.FILES:
            self.assertEqual((made.folder / name).read_bytes(), (out / name).read_bytes(), name)

    def test_four_requests_two_seconds_apart_with_our_name(self):
        self.run_it()
        base = G.load_config()["repoe"]["base_url"]
        self.assertEqual([url for url, _ in self.site.requests],
                         [base, *(base + name for name in G.RAW_FILES)])
        self.assertEqual({tuple(headers.items()) for _, headers in self.site.requests},
                         {(("User-Agent", project_agent()),)})
        self.assertGreaterEqual(sum(self.slept), 6)

    def test_the_new_set_is_used_and_nothing_else_is_left(self):
        made = self.run_it().made
        self.assertEqual(self.data.folder(), made.folder)
        self.assertEqual({p.name for p in self.data.own.iterdir()},
                         {made.folder.name, R.CURRENT})
        self.assertEqual(made.source["repoe_version"], "1.0.9.9")
        fractions = [f for f, _ in self.said]
        self.assertEqual(fractions, sorted(fractions))
        self.assertIn("Checking the new files…", [t for _, t in self.said])

    def test_a_second_update_replaces_the_first(self):
        first = self.run_it().made
        self.site.last_modified = "Tue, 29 Dec 2026 10:00:00 GMT"
        second = self.run_it().made
        self.assertEqual(self.data.newest().folder, second.folder)
        self.run_it()   # nothing newer; it tidies up
        self.assertFalse(first.folder.exists())

    def test_nothing_newer_ends_after_the_first_file(self):
        self.ship(NEW)
        self.assertIsNone(self.run_it().made)
        self.assertEqual(len(self.site.requests), 2)
        self.assert_nothing_left()

    def test_newer_than_the_shipped_data(self):
        self.ship(OLD)
        self.assertEqual(self.data.newest().folder, self.data.shipped)
        made = self.run_it().made
        self.assertEqual(self.data.newest().folder, made.folder)

    def test_an_export_older_than_the_shipped_data(self):
        self.ship(NEW)
        self.site.last_modified = OLD
        self.assertIsNone(self.run_it().made)

    def test_what_a_crash_left_is_tidied_up(self):
        (self.data.own / "work" / "raw").mkdir(parents=True)
        (self.data.own / "set-00000000").mkdir()
        made = self.run_it().made
        self.assertEqual({p.name for p in self.data.own.iterdir()},
                         {made.folder.name, R.CURRENT})


class TroubleTests(Case):
    """Whatever goes wrong, the data there was is used."""

    def setUp(self):
        super().setUp()
        self.ship(OLD)

    def fails(self, wanted: str, *options, error=(HttpError, UpdateError)) -> None:
        with self.assertRaises(error) as caught:
            self.run_it(*options)
        self.assertIn(wanted, str(caught.exception))
        self.assertEqual(self.data.newest().folder, self.data.shipped)
        self.assert_nothing_left()

    def test_offline(self):
        self.site.send = mock.Mock(side_effect=HttpError("network error: offline"))
        self.fails("offline")

    def test_an_error_answer_isnt_tried_again(self):
        self.site.status = 503
        self.fails("503")
        self.assertEqual(len(self.site.requests), 1)

    def test_a_wait_the_site_asks_for_holds_the_next_click(self):
        self.site.status, self.site.answer_headers = 429, {"retry-after": "300"}
        self.fails("429")
        self.site.status, self.site.answer_headers = 200, {}
        self.fails("rate limited")
        self.assertEqual(len(self.site.requests), 1)
        self.now += 301
        self.assertIsNotNone(self.run_it().made)

    def test_a_broken_download(self):
        self.site.fail = "mods_by_base.min.json"
        self.fails("reset")

    def test_a_download_cut_off(self):
        for name in G.RAW_FILES:
            with self.subTest(name):
                self.site.cut = name
                self.fails("cut off")

    def test_an_empty_file(self):
        self.site.bodies["base_items.min.json"] = b" "
        self.fails("can't be used")

    def test_bad_files(self):
        for name, body in (("mods.min.json", b"<html>Sorry</html>"),
                           ("mods.min.json", b"[]"),
                           ("mods_by_base.min.json", b"{}"),
                           ("base_items.min.json", b'{"a": 3}')):
            with self.subTest(name=name, body=body):
                self.site.bodies = {name: body}
                self.fails("", error=UpdateError)

    def test_too_little_in_it(self):
        """The real helper's least numbers, which the made-up export doesn't reach."""
        update = self.update()
        update.command = lambda args: [sys.executable, "-m", worker.__name__, *args]
        with self.assertRaisesRegex(UpdateError, "too little in it"):
            update.run(lambda f, t: None, lambda: False)
        self.assertEqual(self.data.newest().folder, self.data.shipped)
        self.assert_nothing_left()

    def test_the_helper_cant_start_or_ends_early(self):
        update = self.update()
        update.command = lambda args: [str(self.root / "nothing-here.exe")]
        with self.assertRaises(UpdateError):
            update.run(lambda f, t: None, lambda: False)
        update.command = lambda args: [sys.executable, "-c", "print('hello')"]
        with self.assertRaises(UpdateError):
            update.run(lambda f, t: None, lambda: False)
        update.command = lambda args: [sys.executable, "-c", "pass"]
        with self.assertRaisesRegex(UpdateError, "stopped by itself"):
            update.run(lambda f, t: None, lambda: False)
        self.assert_nothing_left()


class CancelTests(Case):
    def setUp(self):
        super().setUp()
        self.ship(OLD)

    def cancel_at(self, when) -> None:
        cancel = threading.Event()

        def report(fraction, text):
            self.said.append((fraction, text))
            if when(text):
                cancel.set()
        with self.assertRaises(UpdateCancelled):
            self.update("--hang").run(report, cancel.is_set)
        self.assertEqual(self.data.newest().folder, self.data.shipped)
        self.assert_nothing_left()

    def test_before_the_first_request(self):
        self.cancel_at(lambda text: text.startswith("Asking"))
        self.assertEqual(self.site.requests, [])

    def test_in_a_download(self):
        self.cancel_at(lambda text: "file 2" in text)
        self.assertEqual(len(self.site.requests), 3)

    def test_while_the_helper_works(self):
        started = []
        real = U.system.processes.start_quietly

        def start(*args, **kw):
            started.append(real(*args, **kw))
            return started[-1]
        with mock.patch.object(U.system.processes, "start_quietly", start):
            self.cancel_at(lambda text: text == "Building: 25%")
        self.assertEqual(len(started), 1)
        self.assertIsNotNone(started[0].poll(), "the helper is gone")


class HelperTests(Case):
    def test_it_ends_when_the_app_does(self):
        """The app's end closes the helper's input."""
        raw = self.root / "raw"
        shutil.copytree(EXPORT, raw)
        helper = subprocess.Popen(
            made_up_worker("--hang")(["--raw", str(raw), "--out", str(self.root / "made"),
                                   "--trade", str(self.trade)]),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=dict(os.environ, PYTHONPATH=str(ROOT / "src")))
        self.addCleanup(helper.stdout.close)
        self.addCleanup(helper.kill)
        self.assertEqual(json.loads(helper.stdout.readline()), {"done": 1, "total": 4})
        begun = time.monotonic()
        helper.stdin.close()
        helper.wait(timeout=20)
        self.assertLess(time.monotonic() - begun, 20)

    def test_the_command_in_the_source_and_in_the_exe(self):
        self.assertEqual(U.worker_command(["--raw", "x"])[-3:], [worker.__name__, "--raw", "x"])
        self.assertEqual(helper_command(REGEX_BUILD, ["--raw", "x"], windowless=False,
                                        frozen=True, executable="App.exe"),
                         ["App.exe", REGEX_BUILD, "--raw", "x"])

    def test_the_exe_runs_it(self):
        from windhover import launcher
        with mock.patch.object(worker, "main", return_value=0) as main:
            launcher.main(["App.exe", REGEX_BUILD, "--raw", "x"])
        main.assert_called_once_with(["--raw", "x"])


if __name__ == "__main__":
    unittest.main()
