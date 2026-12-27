"""tools/launch_refresh.py (docs/game-data.md "The launch routine"): its checks, the backup,
the swap that puts everything back on an error, the dry run, --check and whole runs against
fake sites in a temporary project. No test reaches the network (tests/__init__.py)."""
import importlib.util
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock
from pathlib import Path

import tests
from windhover.config.settings import Settings
from windhover.leagues import Leagues
from windhover.pricing.http import (ALLOWED_HOSTS, NAME_SOURCE_HOSTS, HttpResponse, check_request,
                                          project_agent, user_agent)

ROOT = Path(tests.__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("launch_refresh", ROOT / "tools" / "launch_refresh.py")
tool = importlib.util.module_from_spec(_spec)
sys.modules["launch_refresh"] = tool   # its dataclasses look their module up while it loads
_spec.loader.exec_module(tool)

CONFIG = tool.load_config(ROOT / "data" / "launch_refresh.json")
CONTACT = "someone@example.com"
OWN_SOURCE = (json.loads((ROOT / "data" / "regex_own" / "source.json").read_text(encoding="utf-8"))
              if tests.HAVE_REGEX_DATA else {"repoe_version": "", "counts": {"item_mods": 0}})
"""The committed regex data's source (a stand-in before tools/generate_game_data.py ran: the
tests that need the real one skip, tests.needs_regex_data)."""
OURS = OWN_SOURCE["repoe_version"]           # the committed export's version (1.0.0.2.8 since v0.79.2)
ITEM_MODS = OWN_SOURCE["counts"]["item_mods"]
BETWEEN_LEAGUES = datetime(2026, 12, 10, 12, tzinfo=timezone.utc).timestamp()
AFTER_LAUNCH = datetime(2026, 12, 11, 20, tzinfo=timezone.utc).timestamp()
DIVINE = "Metadata/Items/Currency/CurrencyModValues"
EXALTED = "Metadata/Items/Currency/CurrencyAddModToRare"
CHAOS = "Metadata/Items/Currency/CurrencyRerollRare"


def lists(extra_stats=0, leagues=("Standard", "Hardcore"), drop=()):
    """The five trade lists, small but with every known name of data/launch_refresh.json."""
    stats = ["# to maximum Life", "#% to Fire Resistance", "#% increased Movement Speed"]
    stats += [f"# to stat {n}" for n in range(20 + extra_stats)]
    items = ["Gold Ring", "Heavy Belt", "Divine Orb"] + [f"Base {n}" for n in range(20)]
    static = ["Divine Orb", "Exalted Orb", "Chaos Orb"] + [f"Orb {n}" for n in range(20)]
    data = {
        "filters": {"result": [{"id": "misc", "filters": [{"id": "ilvl", "text": "Item Level"}]}]},
        "stats": {"result": [{"id": "explicit", "entries": [
            {"id": f"explicit.stat_{n}", "text": t} for n, t in enumerate(stats) if t not in drop]}]},
        "items": {"result": [{"id": "x", "entries": [{"type": t} for t in items if t not in drop]}]},
        "static": {"result": [{"id": "Currency", "entries": [
            {"id": f"c{n}", "text": t} for n, t in enumerate(static) if t not in drop]}]},
        "leagues": {"result": [{"id": n, "realm": "poe2", "text": n} for n in leagues]},
    }
    return data


def write_lists(folder: Path, data: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for kind, content in data.items():
        (folder / f"{kind}.json").write_text(json.dumps(content), encoding="utf-8")


def ok(data, status=200, headers=None) -> HttpResponse:
    body = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
    return HttpResponse(status, headers or {}, body)


class Sites:
    """A fake trade site, exchange, wiki and RePoE, answering by URL; applies the real request
    guards (allowed host, honest User-Agent, no cookies) and records every request."""

    def __init__(self, trade=None, version=OURS, hours_ids=(DIVINE, EXALTED, CHAOS)):
        self.trade = trade or lists()
        self.version = version
        self.hours_ids = list(hours_ids)
        self.requests: list[tuple[str, dict]] = []

    def send(self, method, url, headers, body):
        check_request(url, headers, ALLOWED_HOSTS | NAME_SOURCE_HOSTS)
        self.requests.append((url, dict(headers)))
        if "/api/trade2/data/" in url:
            return ok(self.trade[url.rsplit("/", 1)[1]])
        if "currency-exchange" in url:
            return ok({"markets": [{"market_pair": self.hours_ids[:2]},
                                   {"market_pair": self.hours_ids[1:]}]})
        if url == "https://repoe-fork.github.io/poe2/":
            return ok(f"<html><title>RePoE version {self.version}</title></html>".encode())
        if url.endswith(".min.json"):
            return ok({"file": url.rsplit("/", 1)[1]}, headers={"last-modified": "Fri"})
        if url.endswith(("base_items.json", "uniques.json")):
            return ok({})
        if "poe2wiki" in url:
            return ok({"cargoquery": []})
        raise AssertionError(f"unexpected request {url}")


class Clock:
    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += max(0.0, seconds)


class Lock:
    def __init__(self):
        self.held = False

    def __call__(self, path):
        self.held = True
        return self

    def unlock(self):
        self.held = False


class ProjectCase(unittest.TestCase):
    """A temporary project: data/ with the files the routine reads, userdata/ with old trade
    lists, a database and settings."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        data = self.root / "data"
        data.mkdir(parents=True)
        for name in ("leagues.json", "areas.json", "currency_names.json", "launch_refresh.json"):
            shutil.copy2(ROOT / "data" / name, data / name)
        shutil.copytree(ROOT / "data" / "regex_own", data / "regex_own")
        self.live = tool.Layout(self.root)
        write_lists(self.live.trade, lists())
        db = sqlite3.connect(self.live.userdata / "windhover.db")
        db.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, area_id TEXT)")
        db.execute("INSERT INTO runs (area_id) VALUES ('MapAlpineRidge')")
        db.commit()
        db.close()
        (self.live.userdata / "settings.json").write_text("{}", encoding="utf-8")
        self.addCleanup(self._tmp.cleanup)

    def env(self, sites=None, answers=None, when=BETWEEN_LEAGUES, lock=None, tests_pass=True,
            league=""):
        self.out: list[str] = []
        self.asked: list[str] = []
        self.sites = sites or Sites()
        self.clock = Clock(when)
        self.test_runs: list[tuple[Path, list[str]]] = []
        self.builds: list[tuple[Path, Path, Path]] = []
        answers = list(answers) if answers is not None else None

        def ask(question):
            self.asked.append(question)
            return answers.pop(0) if answers else answers is None

        def run_tests(root, modules, expect_src=None):
            self.test_runs.append((root, modules))
            return (True, "Ran 7 tests in 1.0s\n\nOK") if tests_pass else (False, "FAILED (x=1)")

        def build(raw, trade_dir, out_dir, out):
            self.builds.append((raw, trade_dir, out_dir))
            shutil.copytree(ROOT / "data" / "regex_own", out_dir)
            source = json.loads((out_dir / "source.json").read_text(encoding="utf-8"))
            source["repoe_version"] = self.sites.version
            (out_dir / "source.json").write_text(json.dumps(source), encoding="utf-8")

        self.lock = lock or Lock()
        return tool.Env(self.live, CONFIG, out=self.out.append, ask=ask,
                        trade_transport=self.sites, community_transport=self.sites,
                        clock=self.clock, monotonic=self.clock, sleep=self.clock.sleep,
                        lock=self.lock, build=build, tests=run_tests,
                        settings=Settings(trade_contact=CONTACT, league=league))

    def tree(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in sorted(self.root.rglob("*")) if p.is_file()}


# ---- the checks ----

class TradeCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.old, self.new = Path(self._tmp.name) / "old", Path(self._tmp.name) / "new"
        write_lists(self.old, lists())
        self.leagues = Leagues.from_file(ROOT / "data" / "leagues.json")

    def check(self, when=BETWEEN_LEAGUES, before=True):
        return tool.check_trade(self.new, self.old if before else None, CONFIG,
                                datetime.fromtimestamp(when), self.leagues)

    def test_good_lists_pass_and_say_what_changed(self):
        write_lists(self.new, lists(extra_stats=2))
        c = self.check()
        self.assertEqual(c.problems, [])
        self.assertTrue(any(line.startswith("Stats: 2 new") for line in c.changes), c.changes)
        self.assertTrue(any("Conquerors of Wraeclast starts" in n for n in c.notes), c.notes)

    def test_a_list_that_shrinks_by_more_than_a_tenth_stops(self):
        write_lists(self.new, lists())
        data = lists()
        data["stats"]["result"][0]["entries"] = data["stats"]["result"][0]["entries"][:10]
        write_lists(self.new, data)
        self.assertTrue(any(p.startswith("Stats: 10 instead of 23") for p in self.check().problems))

    def test_the_league_list_may_shrink(self):
        write_lists(self.old, lists(leagues=("Forbidden Rites", "HC Forbidden Rites", "Standard",
                                            "Hardcore")))
        write_lists(self.new, lists(leagues=("Standard",)))
        self.assertEqual(self.check().problems, [])

    def test_a_missing_known_name_stops(self):
        write_lists(self.new, lists(drop=("Divine Orb",)))
        problems = self.check().problems
        self.assertIn("Exchange items: Divine Orb not found", problems)
        self.assertIn("Item types: Divine Orb not found", problems)

    def test_a_missing_or_broken_file_stops(self):
        write_lists(self.new, lists())
        (self.new / "items.json").unlink()
        (self.new / "static.json").write_text("{not json", encoding="utf-8")
        problems = " ".join(self.check().problems)
        self.assertIn("items.json is missing", problems)
        self.assertIn("static.json can't be read", problems)

    def test_after_the_launch_the_new_league_must_be_listed(self):
        write_lists(self.new, lists(leagues=("Standard", "Hardcore")))
        problems = self.check(when=AFTER_LAUNCH).problems
        self.assertTrue(any("doesn't list Conquerors of Wraeclast" in p for p in problems))
        write_lists(self.new, lists(leagues=("Conquerors of Wraeclast", "Standard")))
        self.assertEqual(self.check(when=AFTER_LAUNCH).problems, [])

    def test_without_a_comparison_only_counts(self):
        write_lists(self.new, lists())
        c = self.check(before=False)
        self.assertEqual((c.problems, c.changes), ([], []))
        self.assertIn("Stats: 23.", c.notes)


class NamesCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def names(self, name, mapping, unnamed=()):
        path = self.dir / name
        path.write_text(json.dumps({"updated": "2026-12-11T22:00", "names": mapping,
                                    "unnamed": list(unnamed)}), encoding="utf-8")
        return path

    def test_known_names_and_new_ones(self):
        old = self.names("old.json", {DIVINE: "Divine Orb", EXALTED: "Exalted Orb",
                                      CHAOS: "Chaos Orb"})
        new = self.names("new.json", {DIVINE: "Divine Orb", EXALTED: "Exalted Orb",
                                      CHAOS: "Chaos Orb", "X/NewOrb": "Orb of 1.0"})
        c = tool.check_names(new, self.dir / "none.json", old, None, CONFIG)
        self.assertEqual(c.problems, [])
        self.assertIn("Orb of 1.0", c.changes[0])

    def test_missing_known_name_and_shrinking_stop(self):
        old = self.names("old.json", {f"id{n}": f"Orb {n}" for n in range(30)}
                         | {DIVINE: "Divine Orb", EXALTED: "Exalted Orb", CHAOS: "Chaos Orb"})
        new = self.names("new.json", {DIVINE: "Divine Orb", EXALTED: "Exalted Orb"})
        problems = " ".join(tool.check_names(new, self.dir / "none.json", old, None,
                                             CONFIG).problems)
        self.assertIn("Chaos Orb not found", problems)
        self.assertIn("2 instead of 33", problems)

    def test_picture_paths_must_not_shrink(self):
        names = self.names("n.json", {DIVINE: "Divine Orb", EXALTED: "Exalted Orb",
                                      CHAOS: "Chaos Orb"})
        old, new = self.dir / "p_old.json", self.dir / "p_new.json"
        old.write_text(json.dumps({"unique": {f"U{n}": "Art/2DItems/a.dds" for n in range(10)},
                                   "base": {}}), encoding="utf-8")
        new.write_text(json.dumps({"unique": {"U1": "Art/2DItems/a.dds"}, "base": {}}),
                       encoding="utf-8")
        problems = tool.check_names(names, new, names, old, CONFIG).problems
        self.assertEqual(problems, ["Picture paths (unique): 1 instead of 10 before (more than "
                                    "10% fewer)"])


@tests.needs_regex_data
class RegexCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.new = Path(self._tmp.name) / "regex_own"
        shutil.copytree(ROOT / "data" / "regex_own", self.new)

    def edit(self, name, change):
        path = self.new / name
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_the_committed_data_passes(self):
        c = tool.check_regex(ROOT / "data" / "regex_own", None, CONFIG)
        self.assertEqual(c.problems, [])
        self.assertIn(f"RePoE-fork {OURS}", c.notes[0])

    def test_new_and_removed_mods_and_bases_are_listed(self):
        def change(data):
            data["tokens"][0]["rawText"] = "Monsters are Conquerors"
        self.edit("Waystone.json", change)
        self.edit("Basetypes.json", lambda d: d[4]["items"].append("Conqueror Ring"))
        self.edit("source.json", lambda d: d.update(repoe_version="1.0.0.1"))
        c = tool.check_regex(self.new, ROOT / "data" / "regex_own", CONFIG)
        self.assertEqual(c.problems, [])
        text = "\n".join(c.changes)
        self.assertIn(f"{OURS} → 1.0.0.1", text)
        self.assertIn("waystone mods: 1 (Monsters are Conquerors) new, 1 (", text)
        self.assertIn("bases: 1 (Conqueror Ring) new, none removed", text)

    def test_a_missing_class_too_few_mods_or_a_missing_file_stop(self):
        self.edit("Basetypes.json", lambda d: d.__setitem__(4, {"name": "Ringz", "items": []}))
        self.edit("source.json", lambda d: d["counts"].update(waystone=3))
        problems = " ".join(tool.check_regex(self.new, None, CONFIG).problems)
        self.assertIn("Rings not found", problems)
        self.assertIn("Gold Ring", problems)
        self.assertIn("3 waystone (at least 30 expected)", problems)
        (self.new / "lines.json").unlink()
        self.assertIn("missing lines.json", tool.check_regex(self.new, None, CONFIG).problems[0])

    def test_shrinking_against_the_old_data_stops(self):
        self.edit("source.json", lambda d: d["counts"].update(item_mods=1000))
        problems = tool.check_regex(self.new, ROOT / "data" / "regex_own", CONFIG).problems
        self.assertIn(f"Regex data, item_mods: 1000 instead of {ITEM_MODS} before (more than 10% fewer)",
                      problems)

    def test_the_export_version_from_its_index_page(self):
        self.assertEqual(tool.regex_index_version(
            b"<html><head><title>RePoE-fork PoE2 version 1.0.0.3</title>"), "1.0.0.3")
        self.assertEqual(tool.regex_index_version(b"<html>nothing</html>"), "unknown")


# ---- backup and swap ----

class SwapTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.live, self.stage = base / "live", base / "stage"
        for root, word in ((self.live, "old"), (self.stage, "new")):
            (root / "userdata" / "trade_data").mkdir(parents=True)
            (root / "userdata" / "trade_data" / "stats.json").write_text(word, encoding="utf-8")
            (root / "userdata" / "currency_names.json").write_text(word, encoding="utf-8")
            (root / "data" / "regex_own").mkdir(parents=True)
            (root / "data" / "regex_own" / "Item.json").write_text(word, encoding="utf-8")
        self.rels = ["userdata/trade_data", "data/regex_own", "userdata/currency_names.json"]

    def text(self, root, rel):
        path = root / rel
        return (path / ("stats.json" if "trade" in rel else "Item.json")).read_text(
            encoding="utf-8") if path.is_dir() else path.read_text(encoding="utf-8")

    def test_everything_is_swapped_in_and_nothing_left_aside(self):
        self.assertEqual(tool.swap(self.stage, self.live, self.rels), self.rels)
        for rel in self.rels:
            self.assertEqual(self.text(self.live, rel), "new")
            self.assertFalse((self.stage / rel).exists())
        self.assertEqual([p.name for p in self.live.rglob(f"*{tool.ASIDE}")], [])

    def test_a_target_new_to_the_project_is_added(self):
        (self.stage / "data_raw" / "repoe-poe2").mkdir(parents=True)
        tool.swap(self.stage, self.live, ["data_raw/repoe-poe2"])
        self.assertTrue((self.live / "data_raw" / "repoe-poe2").is_dir())

    def test_an_error_half_way_puts_everything_back(self):
        import os
        calls = []

        def rename(a, b):
            calls.append((a, b))
            if len(calls) == 4:   # trade_data swapped, regex_own set aside, then its move in fails
                raise OSError("file in use")
            os.replace(a, b)
        with self.assertRaises(tool.Problem) as caught:
            tool.swap(self.stage, self.live, self.rels, rename=rename)
        self.assertIn("everything was put back", str(caught.exception))
        for rel in self.rels:
            self.assertEqual(self.text(self.live, rel), "old", rel)
            self.assertEqual(self.text(self.stage, rel), "new", rel)
        self.assertEqual([p.name for p in self.live.rglob(f"*{tool.ASIDE}")], [])

    def test_a_target_not_staged_or_a_leftover_changes_nothing(self):
        with self.assertRaises(tool.Problem):
            tool.swap(self.stage, self.live, self.rels + ["userdata/item_pictures.json"])
        (self.live / "data" / ("regex_own" + tool.ASIDE)).mkdir()
        with self.assertRaises(tool.Problem) as caught:
            tool.swap(self.stage, self.live, self.rels)
        self.assertIn("left over", str(caught.exception))
        for rel in self.rels:
            self.assertEqual(self.text(self.live, rel), "old")

    def test_ctrl_c_at_any_rename_puts_everything_back(self):
        """Review L-2 (v0.76.5): Ctrl+C between two renames used to leave old and new
        files mixed; now it is undone like an error."""
        import os
        for stop_at in range(1, 7):
            with self.subTest(stop_at=stop_at):
                self.setUp()
                calls = []

                def rename(a, b):
                    calls.append((a, b))
                    if len(calls) == stop_at:
                        raise KeyboardInterrupt
                    os.replace(a, b)
                with self.assertRaises(tool.Problem) as caught:
                    tool.swap(self.stage, self.live, self.rels, rename=rename)
                self.assertIn("stopped by Ctrl+C", str(caught.exception))
                self.assertIn("everything was put back", str(caught.exception))
                self.assertFalse(caught.exception.changed)
                for rel in self.rels:
                    self.assertEqual(self.text(self.live, rel), "old", rel)
                self.assertEqual([p.name for p in self.live.rglob(f"*{tool.ASIDE}")], [])

    def test_a_failed_put_back_says_so(self):
        import os
        calls = []

        def rename(a, b):
            calls.append((a, b))
            if len(calls) >= 4:   # the move in fails, and so does every rename back
                raise OSError("file in use")
            os.replace(a, b)
        with self.assertRaises(tool.Problem) as caught:
            tool.swap(self.stage, self.live, self.rels, rename=rename)
        self.assertTrue(caught.exception.changed)
        self.assertIn("restore these from the backup", str(caught.exception))

    def test_an_old_copy_that_cannot_be_removed_leaves_the_swap_standing(self):
        leftovers = []
        with mock.patch.object(tool, "_remove", side_effect=OSError("in use")):
            self.assertEqual(tool.swap(self.stage, self.live, self.rels, leftovers=leftovers),
                             self.rels)
        self.assertEqual(len(leftovers), 3)
        for rel in self.rels:
            self.assertEqual(self.text(self.live, rel), "new")

    def test_a_leftover_says_which_file_to_rename_back(self):
        (self.live / "data" / ("regex_own" + tool.ASIDE)).mkdir()
        with self.assertRaises(tool.Problem) as caught:
            tool.swap(self.stage, self.live, self.rels)
        self.assertIn(f"rename regex_own{tool.ASIDE} to regex_own", str(caught.exception))


@tests.needs_game_data
class BackupTests(ProjectCase):
    def test_userdata_data_and_the_database_are_copied_and_checked(self):
        (self.live.userdata / "app.lock").write_text("1", encoding="utf-8")
        (self.live.userdata / "windhover.db-wal").write_bytes(b"")
        dest = self.root / "backups" / "b"
        tool.backup(self.live, dest, out=lambda text: None)
        copy = sqlite3.connect(dest / "userdata" / "windhover.db")
        self.assertEqual(copy.execute("SELECT area_id FROM runs").fetchall(), [("MapAlpineRidge",)])
        copy.close()
        self.assertTrue((dest / "userdata" / "trade_data" / "stats.json").is_file())
        self.assertTrue((dest / "data" / "regex_own" / "Item.json").is_file())
        self.assertFalse((dest / "userdata" / "app.lock").exists())
        self.assertFalse((dest / "userdata" / "windhover.db-wal").exists())

    def test_a_damaged_database_stops_the_backup(self):
        (self.live.userdata / "broken.db").write_bytes(b"SQLite format 3\x00" + b"\x00" * 200)
        with self.assertRaises(tool.Problem):
            tool.backup(self.live, self.root / "backups" / "b", out=lambda text: None)


# ---- the three modes ----

@tests.needs_game_data
class DryRunTests(ProjectCase):
    def test_lists_every_source_and_sends_and_writes_nothing(self):
        before = self.tree()
        env = self.env()
        self.assertEqual(tool.main(["--dry-run"], env), 0)
        self.assertEqual(self.sites.requests, [])
        self.assertEqual(self.asked, [])
        self.assertFalse(self.lock.held)
        self.assertEqual(self.tree(), before)
        text = "\n".join(self.out)
        for url in ("https://www.pathofexile.com/api/trade2/data/stats",
                    "https://www.pathofexile.com/api/trade2/data/leagues",
                    "https://repoe-fork.github.io/poe2/mods.min.json",
                    "https://web.poecdn.com/api/currency-exchange/poe2/<hour>",
                    "https://www.poe2wiki.net/w/api.php",
                    "https://repoe-fork.github.io/poe2/uniques.json"):
            self.assertIn(url, text)
        self.assertIn(f"Windhover/", text)
        self.assertIn(f"(contact: {CONTACT})", text)
        self.assertIn(f"ours is {OURS}", text)
        self.assertIn("Nothing was sent or written.", text)

    def test_only_shows_the_chosen_steps(self):
        self.env()
        tool.main(["--dry-run", "--only", "names"], self.env())
        text = "\n".join(self.out)
        self.assertNotIn("trade2/data", text)
        self.assertIn("currency-exchange", text)

    def test_unknown_steps_are_refused(self):
        import contextlib
        import io
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            tool.parse_args(["--only", "trade,areas"])


@tests.needs_game_data
class CheckModeTests(ProjectCase):
    def test_checks_the_data_in_place_and_writes_nothing(self):
        before = self.tree()
        self.assertEqual(tool.main(["--check"], self.env()), 0, "\n".join(self.out))
        self.assertEqual(self.sites.requests, [])
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.test_runs, [(self.root, CONFIG["regex_tests"])])
        text = "\n".join(self.out)
        self.assertIn("All checks passed.", text)
        self.assertIn("Settings → League: pick Conquerors of Wraeclast", text)

    def test_a_failing_check_or_test_says_so_and_exits_1(self):
        write_lists(self.live.trade, lists(drop=("Chaos Orb",)))
        self.assertEqual(tool.main(["--check"], self.env(tests_pass=False)), 1)
        text = "\n".join(self.out)
        self.assertIn("PROBLEM: Exchange items: Chaos Orb not found", text)
        self.assertIn("PROBLEM: the regex tests fail", text)

    def test_unknown_areas_are_listed(self):
        (self.live.userdata / "unknown_areas.json").write_text(json.dumps({"areas": [
            {"area_id": "ConquerorKeep_01", "name": "Keep", "level": 80, "first_seen":
             "2026-12-11 21:30", "last_seen": "2026-12-11 21:31", "count": 2},
            {"area_id": "MapNew", "name": "A map", "first_seen": "2026-12-11 21:00",
             "last_seen": "2026-12-11 21:00", "count": 1},
            {"area_id": "MapConquerorsCitadel", "name": "Citadel", "first_seen":
             "2026-12-11 21:10", "last_seen": "2026-12-11 21:10", "count": 1, "kind": "map"}]}),
            encoding="utf-8")
        before = self.tree()
        tool.main(["--check", "--only", "trade"], self.env())
        text = "\n".join(self.out)
        self.assertIn("Unknown areas seen while playing: 2: ConquerorKeep_01 · Keep", text)
        self.assertIn("MapConquerorsCitadel · new map, counted as a map", text)   # v0.71.1
        self.assertNotIn("MapNew", text)   # Map.* is a map, and not listed as a new one
        self.assertEqual(self.tree(), before)


@tests.needs_game_data
class RefreshTests(ProjectCase):
    def test_a_full_run_swaps_in_everything_after_the_checks(self):
        sites = Sites(trade=lists(extra_stats=1), version="1.0.0.2")
        env = self.env(sites)
        self.assertEqual(tool.main([], env), 0, "\n".join(self.out))
        text = "\n".join(self.out)
        # asked before each step's downloads, and before the export once its version was known
        self.assertEqual(len(self.asked), 4)
        self.assertFalse(self.lock.held)
        # every request named the tool and a contact: the one in Settings only for GGG
        # (1.0.16.43); trade before RePoE before the names
        for url, h in sites.requests:
            ggg = "pathofexile.com" in url or "poecdn.com" in url
            self.assertEqual(h["User-Agent"], user_agent(CONTACT) if ggg else project_agent(), url)
        urls = [u for u, _h in sites.requests]
        self.assertLess(urls.index("https://www.pathofexile.com/api/trade2/data/leagues"),
                        urls.index("https://repoe-fork.github.io/poe2/"))
        self.assertLess(urls.index("https://repoe-fork.github.io/poe2/base_items.min.json"),
                        next(i for i, u in enumerate(urls) if "currency-exchange" in u))
        # swapped in
        stats = json.loads((self.live.trade / "stats.json").read_text(encoding="utf-8"))
        self.assertEqual(len(stats["result"][0]["entries"]), 24)
        self.assertEqual(json.loads((self.live.regex / "source.json").read_text(
            encoding="utf-8"))["repoe_version"], "1.0.0.2")
        self.assertTrue((self.live.raw / "SOURCE.json").is_file())
        self.assertTrue(self.live.names.is_file())
        self.assertTrue(self.live.pictures.is_file())
        self.assertTrue(self.live.hours.is_file())
        # the build used the new trade lists; the tests ran in the staged copy
        raw, trade_dir, out_dir = self.builds[0]
        self.assertEqual(trade_dir, out_dir.parent.parent / "userdata" / "trade_data")
        self.assertNotEqual(self.test_runs[0][0], self.root)
        # the backup holds the old state; the staging folder is gone
        backup = next((self.root / "backups").glob("launch-refresh-*"))
        old_stats = json.loads((backup / "userdata" / "trade_data" / "stats.json").read_text(
            encoding="utf-8"))
        self.assertEqual(len(old_stats["result"][0]["entries"]), 23)
        self.assertEqual(list(self.live.work.glob("stage-*")), [])
        self.assertIn("Stats: 1 new", text)
        self.assertIn(f"{OURS} → 1.0.0.2", text)
        self.assertIn("data/regex_own changed", text)

    def test_pace_is_one_request_every_two_seconds_per_community_host(self):
        sites = Sites(version="1.0.0.2")
        times: list[tuple[str, float]] = []
        send = sites.send

        def timed(method, url, headers, body):
            times.append((url, self.clock.t))
            return send(method, url, headers, body)
        sites.send = timed
        tool.main(["--only", "regex"], self.env(sites))
        repoe = [t for u, t in times if "repoe-fork" in u]
        self.assertEqual(len(repoe), 4)
        self.assertTrue(all(b - a >= 2.0 for a, b in zip(repoe, repoe[1:])), repoe)

    def test_same_export_version_downloads_nothing_more_but_still_runs_the_tests(self):
        env = self.env(Sites(version=OURS))
        before = self.tree()
        self.assertEqual(tool.main(["--only", "regex"], env), 0, "\n".join(self.out))
        self.assertEqual([u for u, _h in self.sites.requests], ["https://repoe-fork.github.io/poe2/"])
        self.assertEqual(self.builds, [])
        self.assertEqual(len(self.test_runs), 1)
        after = {k: v for k, v in self.tree().items() if not k.startswith("backups")}
        self.assertEqual(after, before)
        self.assertIn(f"unchanged (RePoE-fork still exports {OURS})", "\n".join(self.out))
        again = "run `--only regex` again in a few days"   # only while the export isn't 1.x
        if OURS.startswith("1"):
            self.assertNotIn(again, "\n".join(self.out))
        else:
            self.assertIn(again, "\n".join(self.out))

    def test_a_failed_check_stops_before_the_next_step_and_changes_nothing(self):
        before = self.tree()
        sites = Sites(trade=lists(drop=("Exalted Orb",)))
        self.assertEqual(tool.main([], self.env(sites)), 1)
        after = {k: v for k, v in self.tree().items()
                 if not k.startswith(("backups", "userdata\\launch_refresh",
                                      "userdata/launch_refresh"))
                 and not k.endswith("trade_rate_state.json") and not k.endswith(".log")}
        self.assertEqual(after, before)
        self.assertFalse(any("repoe" in u or "currency-exchange" in u for u, _h in sites.requests))
        text = "\n".join(self.out)
        self.assertIn("STOPPED: Trade lists: Exchange items: Exalted Orb not found", text)
        self.assertIn("Nothing was changed.", text)
        self.assertEqual(len(list(self.live.work.glob("stage-*"))), 1)   # kept for a look
        self.assertFalse(self.lock.held)

    def test_failing_regex_tests_change_nothing_and_suggest_the_other_steps(self):
        before = self.tree()
        self.assertEqual(tool.main([], self.env(Sites(version="1.0.0.2"), tests_pass=False)), 1)
        self.assertEqual(self.live.regex.joinpath("source.json").read_bytes(),
                         before[str(Path("data/regex_own/source.json"))])
        self.assertEqual(self.live.trade.joinpath("stats.json").read_bytes(),
                         before[str(Path("userdata/trade_data/stats.json"))])
        self.assertIn("`--only trade,names`", "\n".join(self.out))

    def test_answering_no_sends_nothing_and_changes_nothing(self):
        self.assertEqual(tool.main([], self.env(answers=[False])), 2)
        self.assertEqual(self.sites.requests, [])
        self.assertIn("you answered no", "\n".join(self.out))
        self.assertTrue(self.live.trade.joinpath("stats.json").is_file())

    def test_an_unexpected_error_ends_with_the_closing_line(self):
        """Review L-1 (v0.76.5): any error, or Ctrl+C, before the swap ends with "Nothing was
        changed", never a traceback; the data in place is untouched, the lock released."""
        for error, words in ((ValueError("odd answer\nlast line"), "unexpected error: "
                              "ValueError: last line"),
                             (KeyboardInterrupt(), "STOPPED by Ctrl+C")):
            with self.subTest(error=type(error).__name__):
                self.setUp()   # a fresh project each time (the backup folder is per minute)
                before = {k: v for k, v in self.tree().items() if not k.startswith("backups")}

                def step(env, stage):
                    raise error
                with mock.patch.dict(tool.STEP_RUN, {"trade": step}):
                    self.assertEqual(tool.main(["--only", "trade"], self.env()), 1)
                text = "\n".join(self.out)
                self.assertIn(words, text)
                self.assertIn("Nothing was changed.", text)
                self.assertFalse(self.lock.held)
                after = {k: v for k, v in self.tree().items()
                         if not k.startswith(("backups", "userdata\\launch_refresh",
                                              "userdata/launch_refresh"))}
                self.assertEqual(after, before)

    def test_refuses_while_the_app_runs(self):
        before = self.tree()
        self.assertEqual(tool.main([], self.env(lock=lambda path: None)), 2)
        self.assertEqual(self.sites.requests, [])
        self.assertEqual(self.tree(), before)
        self.assertFalse((self.root / "backups").exists())
        self.assertIn("Windhover is running", "\n".join(self.out))

    def test_the_real_lock_is_the_apps_own(self):
        """take_lock takes userdata/app.lock as single_instance.py does: a second taker fails."""
        first = tool.take_lock(self.live.userdata / "app.lock")
        try:
            self.assertIsNotNone(first)
            self.assertIsNone(tool.take_lock(self.live.userdata / "app.lock"))
        finally:
            first.unlock()
        from windhover.single_instance import LOCK_PATH
        self.assertEqual(LOCK_PATH.name, "app.lock")


class CopyTests(unittest.TestCase):
    def test_the_test_copy_imports_its_own_package(self):
        with tempfile.TemporaryDirectory() as folder:
            stage = tool.Layout(Path(folder) / "stage")
            (stage.regex).mkdir(parents=True)
            (stage.regex / "marker.json").write_text("{}", encoding="utf-8")
            tool.prepare_copy(stage, tool.Layout(ROOT))
            self.assertTrue((stage.root / "src" / "windhover" / "__init__.py").is_file())
            self.assertTrue((stage.regex / "marker.json").is_file())
            self.assertFalse((stage.regex / "Item.json").exists())   # the staged data stays
            self.assertTrue((stage.trade / "stats.json").is_file()
                            or not (ROOT / "userdata" / "trade_data").is_dir())
            passed, output = tool.run_unittest(stage.root, ["tests.test_file_encoding"],
                                               expect_src=stage.root / "src")
            self.assertTrue(passed, output[-500:])
            wrong, why = tool.run_unittest(stage.root, ["tests.test_file_encoding"],
                                           expect_src=ROOT / "tools")
            self.assertFalse(wrong)
            self.assertIn("wrong place", why)


if __name__ == "__main__":
    unittest.main()
