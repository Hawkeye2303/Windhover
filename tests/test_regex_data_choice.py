"""Which regex data is used (windhover/regex_data.py, docs/regex.md "The player's own regex
data"): the player's own when it is whole and newer, else the shipped one; one choice per run;
the swap as one step; and every reader goes through it."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import regex_data as R

SRC = Path(__file__).resolve().parent.parent / "src" / "windhover"
OLD, NEW, NEWER = ("Thu, 19 Nov 2026 10:00:00 GMT", "Tue, 15 Dec 2026 10:00:00 GMT",
                   "Mon, 28 Dec 2026 10:00:00 GMT")


def write_set(folder: Path, exported: str, generator: int = 1, mark: str = "") -> dict[str, str]:
    """A whole set of made-up files; returns their checksums."""
    folder.mkdir(parents=True)
    for name in R.FILES:
        data = {"mark": mark or exported}
        if name == "source.json":
            data |= {"repoe_last_modified": exported, "generator_version": generator}
        (folder / name).write_text(json.dumps(data), encoding="utf-8")
    return {name: R.digest(folder / name) for name in R.FILES}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.shipped, self.own = self.root / "shipped", self.root / "own"

    def data(self) -> R.RegexData:
        """As a new start of the app sees it."""
        return R.RegexData(self.shipped, self.own)

    def make_own(self, exported: str, set_id: str = "aaaaaaaa", **kw) -> R.RegexSet:
        files = write_set(self.own / "work" / "made", exported, **kw)
        return self.data().put_in_place(self.own / "work" / "made", set_id, files)


class ChoiceTests(Case):
    def test_no_data_at_all(self):
        data = self.data()
        self.assertTrue(data.missing())
        self.assertIsNone(data.newest())
        with self.assertRaises(FileNotFoundError):
            data.path("Item.json").read_text()
        self.assertIsNone(data.used, "nothing is chosen while there is nothing")

    def test_the_shipped_data_alone(self):
        write_set(self.shipped, OLD)
        self.assertEqual(self.data().folder(), self.shipped)

    def test_the_players_own_when_newer(self):
        write_set(self.shipped, OLD)
        own = self.make_own(NEW)
        self.assertEqual(self.data().folder(), own.folder)

    def test_an_app_update_with_newer_data_wins(self):
        self.make_own(NEW)
        write_set(self.shipped, NEWER)
        self.assertEqual(self.data().folder(), self.shipped)

    def test_the_same_data_twice_is_the_shipped_one(self):
        self.make_own(NEW)
        write_set(self.shipped, NEW)
        self.assertEqual(self.data().folder(), self.shipped)

    def test_the_same_export_by_a_newer_generator_wins(self):
        write_set(self.shipped, NEW, generator=1)
        own = self.make_own(NEW, generator=2)
        self.assertEqual(self.data().folder(), own.folder)

    def test_the_players_own_alone(self):
        own = self.make_own(NEW)
        self.assertFalse(self.data().missing())
        self.assertEqual(self.data().folder(), own.folder)

    def test_a_date_that_cant_be_read_is_the_oldest(self):
        write_set(self.shipped, OLD)
        self.make_own("unknown")
        self.assertEqual(self.data().folder(), self.shipped)
        self.assertEqual(R.rank({"repoe_last_modified": None}), (R.NEVER, 0))


class DamagedTests(Case):
    """A damaged set of the player's own is as if it weren't there."""

    def setUp(self):
        super().setUp()
        write_set(self.shipped, OLD)
        self.set = self.make_own(NEW)

    def test_a_missing_file(self):
        (self.set.folder / "Relic.json").unlink()
        self.assertEqual(self.data().folder(), self.shipped)

    def test_a_changed_file(self):
        (self.set.folder / "Item.json").write_text("[]", encoding="utf-8")
        self.assertEqual(self.data().folder(), self.shipped)

    def test_a_cut_or_odd_current_file(self):
        good = (self.own / R.CURRENT).read_text(encoding="utf-8")
        odd = json.loads(good)
        for text in ("", good[:40], "[]", "null",
                     json.dumps(odd | {"format": R.FORMAT + 1}),
                     json.dumps(odd | {"folder": "../shipped"}),
                     json.dumps(odd | {"folder": 3}),
                     json.dumps(odd | {"files": None})):
            with self.subTest(text[:30]):
                (self.own / R.CURRENT).write_text(text, encoding="utf-8")
                self.assertEqual(self.data().folder(), self.shipped)

    def test_a_shipped_set_with_a_file_missing(self):
        (self.shipped / "lines.json").unlink()
        self.assertEqual(self.data().folder(), self.set.folder)
        (self.set.folder / "lines.json").unlink()
        self.assertTrue(self.data().missing())


class OneChoicePerRunTests(Case):
    def test_what_was_read_stays_until_the_end(self):
        write_set(self.shipped, OLD)
        data = self.data()
        self.assertFalse(data.restart_needed())
        self.assertEqual(data.path("Item.json").parent, self.shipped)
        files = write_set(self.own / "work" / "made", NEW)
        made = data.put_in_place(self.own / "work" / "made", "bbbbbbbb", files)
        self.assertEqual(data.path("lines.json").parent, self.shipped, "never two sets mixed")
        self.assertTrue(data.restart_needed())
        self.assertEqual(self.data().folder(), made.folder, "the next start uses it")

    def test_new_data_is_used_at_once_when_nothing_was_read(self):
        write_set(self.shipped, OLD)
        data = self.data()
        self.assertEqual(data.shown().folder, self.shipped)   # telling about it isn't using it
        files = write_set(self.own / "work" / "made", NEW)
        made = data.put_in_place(self.own / "work" / "made", "bbbbbbbb", files)
        self.assertFalse(data.restart_needed())
        self.assertEqual(data.folder(), made.folder)

    def test_the_first_data_is_used_at_once(self):
        data = self.data()
        data.folder()   # a page that found nothing
        files = write_set(self.own / "work" / "made", NEW)
        made = data.put_in_place(self.own / "work" / "made", "bbbbbbbb", files)
        self.assertEqual(data.folder(), made.folder)


class SwapTests(Case):
    def test_a_file_that_isnt_as_written_changes_nothing(self):
        first = self.make_own(OLD)
        files = write_set(self.own / "work" / "made", NEW)
        (self.own / "work" / "made" / "Item.json").write_text("{", encoding="utf-8")
        with self.assertRaises(OSError):
            self.data().put_in_place(self.own / "work" / "made", "bbbbbbbb", files)
        self.assertEqual(self.data().folder(), first.folder)

    def test_an_end_before_the_last_step_keeps_the_old(self):
        """The app ends (or the disk is full) just before current.json is replaced."""
        first = self.make_own(OLD)
        files = write_set(self.own / "work" / "made", NEW)
        with mock.patch.object(R.os, "replace", side_effect=OSError("ended here")), \
                self.assertRaises(OSError):
            self.data().put_in_place(self.own / "work" / "made", "bbbbbbbb", files)
        data = self.data()
        self.assertEqual(data.folder(), first.folder)
        self.assertEqual({p.name for p in data.leftovers()},
                         {"set-bbbbbbbb", "work", "current.json.tmp"})

    def test_a_file_held_for_a_moment(self):
        files = write_set(self.own / "work" / "made", NEW)
        real, calls = R.os.replace, []

        def held(a, b):
            calls.append(b)
            if len(calls) < 3:
                raise PermissionError("held by a scanner")
            real(a, b)
        with mock.patch.object(R.os, "replace", held), mock.patch.object(R.time, "sleep"):
            self.data().put_in_place(self.own / "work" / "made", "bbbbbbbb", files)
        self.assertFalse(self.data().missing())

    def test_the_set_in_use_is_no_leftover(self):
        first = self.make_own(OLD)
        data = self.data()
        data.folder()
        files = write_set(self.own / "work2", NEW)
        data.put_in_place(self.own / "work2", "bbbbbbbb", files)
        self.assertNotIn(first.folder, data.leftovers())
        self.assertIn(first.folder, self.data().leftovers())


class EveryReaderTests(unittest.TestCase):
    def test_no_file_names_the_folder_itself(self):
        """data/regex_own is named in code by regex_data.py only (texts and comments may tell
        about it)."""
        for path in SRC.rglob("*.py"):
            if path.name == "regex_data.py":
                continue
            text = path.read_text(encoding="utf-8")
            self.assertFalse(re.search(r'"regex_own"|regex_own/[A-Z]\w+\.json"',
                                       text), path)

    @tests.needs_regex_data
    def test_the_readers_follow_the_choice(self):
        """The builders, Find upgrades' mod pool and Path of Building's item types all read
        from the chosen folder."""
        from windhover.pob import item_kind, upgrade
        from windhover.regex_engine import common
        shipped = R.DATA.shipped
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / "own"
            made = own / "made"
            made.mkdir(parents=True)
            for name in R.FILES:
                text = (shipped / name).read_text(encoding="utf-8")
                if name == "source.json":
                    text = json.dumps(json.loads(text) | {
                        "repoe_last_modified": "Thu, 01 Jan 2037 10:00:00 GMT"})
                if name == "Basetypes.json":
                    text = text.replace("Ruby Ring", "Made-up Ring")
                (made / name).write_text(text, encoding="utf-8")
            data = R.RegexData(shipped, own)
            data.put_in_place(made, "cccccccc", {n: R.digest(made / n) for n in R.FILES})
            with mock.patch.object(R, "DATA", data):
                self.assertIn("Made-up Ring", json.dumps(common.own("Basetypes.json")))
                self.assertTrue(upgrade.mod_pool("Rings"))
                self.assertTrue(item_kind._classes())
                self.assertEqual(data.used.folder, own / "set-cccccccc")
            common._own.cache_clear()
            upgrade._pool.cache_clear()
            item_kind._classes_in.cache_clear()


if __name__ == "__main__":
    unittest.main()
