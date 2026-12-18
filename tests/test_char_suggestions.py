"""feature/char-suggestions: "Seen in your log" (docs/discord-presence.md "Seen in your log").

Every level-up name's level chain from the one whole-log scan (character_scan.py), stored
(storage/store.py), listed in Settings → Tracking with Add and Not me, Hidden names with
Show again (a whole-log read for that one name), and nothing ever added without a click.
Made-up names only.
"""
import time
import unittest
from datetime import datetime

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.character_scan import (
    ChainPoint, LevelChain, rank, scan, scan_names,
)


def logline(hms: str, text: str, day: str = "2026/12/17") -> str:
    """One made-up Client.txt line (fake names only)."""
    return f"{day} {hms} 1 a [INFO Client 1] {text}\n"


def opening(hms: str, day: str = "2026/12/17") -> str:
    return f"{day} {hms} ***** LOG FILE OPENING *****\n"


def ups(name: str, cls: str, levels, hms: str = "20:00", day: str = "2026/12/17") -> list:
    """Level-up lines a second apart."""
    return [logline(f"{hms}:{i:02d}", f": {name} ({cls}) is now level {n}", day)
            for i, n in enumerate(levels)]


def chain(levels, sessions=1) -> LevelChain:
    c = LevelChain("Someone", "Witch", set(levels), sessions, "", datetime(2026, 12, 1),
                   datetime(2026, 12, 2))
    return c


class ChainRuleTests(unittest.TestCase):
    """How complete a chain is decides "likely yours" and the hint; sessions only rank."""

    def test_completeness_from_level_2(self):
        own, party, late = chain(range(2, 32)), chain([40, 41, 45, 52]), chain(range(41, 60))
        self.assertEqual(own.completeness, 1.0)
        self.assertTrue(own.likely_yours)
        self.assertLess(party.completeness, 0.1)
        self.assertFalse(party.likely_yours)
        self.assertFalse(late.likely_yours)   # every level from 41 on, but none before
        self.assertTrue(late.every_level)
        mostly = chain(set(range(3, 41)) - {20, 30})   # starts at 3, 36 of 39 levels
        self.assertTrue(mostly.likely_yours)
        gappy = chain(set(range(2, 41)) - {10, 11, 12, 20, 30})   # 34 of 39: under 90 %
        self.assertFalse(gappy.likely_yours)

    def test_sessions_never_make_it_likely(self):
        self.assertFalse(chain([40, 41, 45, 52], sessions=12).likely_yours)
        self.assertTrue(chain(range(2, 32), sessions=1).likely_yours)

    def test_hint_needs_level_10(self):
        self.assertTrue(chain(range(2, 4)).likely_yours)   # a throwaway: listed as likely
        self.assertFalse(chain(range(2, 4)).hint_worthy)   # but never hinted
        self.assertFalse(chain(range(2, 10)).hint_worthy)
        self.assertTrue(chain(range(2, 11)).hint_worthy)

    def test_chain_text(self):
        self.assertEqual(chain(range(2, 32)).chain_text(),
                         "levelled here from 2 to 31, every level")
        self.assertEqual(chain([40, 41, 45, 52]).chain_text(), "levels 40–52, with gaps")
        self.assertEqual(chain([52]).chain_text(), "one level-up here, to 52")

    def test_rank_completeness_first_then_sessions(self):
        a, b = chain(range(2, 32), 2), chain(range(2, 32), 5)
        party, throwaway = chain(range(41, 99), 20), chain([2, 3], 1)
        order = sorted([party, a, throwaway, b], key=rank)
        self.assertEqual(order, [b, a, throwaway, party])


class ChainScanTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.log = Path(self._dir.name) / "Client.txt"

    def write(self, *lines, mode="w"):
        flat = [x for line in lines for x in (line if isinstance(line, list) else [line])]
        with self.log.open(mode, encoding="utf-8", newline="") as fh:
            fh.write("".join(l.replace("\n", "\r\n") for l in flat))

    def test_every_level_up_name_with_its_sessions(self):
        self.write(opening("19:00:00"),
                   ups("Kestrel", "Witch", range(2, 6), "19:10"),
                   ups("Party_Pal", "Warrior", [44], "19:20"),
                   opening("21:00:00"),
                   ups("Kestrel", "Blood Mage", range(6, 9), "21:10"),
                   logline("21:20:00", ": Party_Pal has been slain."),
                   logline("21:20:01", "#Party_Pal: global chat"),
                   ups("Party_Pal", "Warrior", [45], "21:30"))
        result = scan(self.log, ())   # My characters empty: the chains all the same
        self.assertEqual(sorted(result.chains), ["kestrel", "party_pal"])
        k = result.chains["kestrel"]
        self.assertEqual((k.levels, k.char_class, k.sessions), (set(range(2, 9)), "Blood Mage", 2))
        self.assertEqual((k.first_at, k.last_at),
                         (datetime(2026, 12, 17, 19, 10), datetime(2026, 12, 17, 21, 10, 2)))
        self.assertTrue(k.likely_yours)
        p = result.chains["party_pal"]
        self.assertEqual((p.levels, p.sessions, p.likely_yours), ({44, 45}, 2, False))
        self.assertEqual(result.known, {})   # deaths and chat of nobody kept
        self.assertEqual(result.session, "2026-12-17 21:00:00")

    def test_hidden_names_are_never_kept(self):
        self.write(ups("Kestrel", "Witch", range(2, 6)), ups("Party_Pal", "Warrior", [44]))
        result = scan(self.log, (), hidden=["PARTY_PAL"])
        self.assertEqual(list(result.chains), ["kestrel"])

    def test_later_scans_count_a_session_once(self):
        self.write(opening("19:00:00"), ups("Kestrel", "Witch", [2, 3], "19:10"))
        first = scan(self.log, ())
        self.write(ups("Kestrel", "Witch", [4], "19:30"), mode="a")   # the same game start
        second = scan(self.log, (), first.point, chain_point=first.chain_point)
        self.assertEqual(second.start, first.point.offset)
        self.write(opening("22:00:00"), ups("Kestrel", "Witch", [5], "22:10"), mode="a")
        third = scan(self.log, (), second.point, chain_point=second.chain_point)
        stored = first.chains["kestrel"]
        stored.merge(second.chains["kestrel"])
        self.assertEqual((stored.levels, stored.sessions), ({2, 3, 4}, 1))
        stored.merge(third.chains["kestrel"])
        self.assertEqual((stored.levels, stored.sessions), ({2, 3, 4, 5}, 2))

    def test_a_chain_point_elsewhere_reads_the_whole_log(self):
        self.write(ups("Kestrel", "Witch", [2, 3]))
        first = scan(self.log, ())
        result = scan(self.log, (), first.point, chain_point=ChainPoint(7, ""))
        self.assertEqual((result.start, sorted(result.chains["kestrel"].levels)), (0, [2, 3]))

    def test_one_name_only_from_the_whole_log(self):
        """"Show again": one read of the whole log for that name only."""
        self.write(opening("19:00:00"), ups("Kestrel", "Witch", range(2, 5), "19:10"),
                   ups("Party_Pal", "Warrior", [44], "19:20"),
                   ups("Kestrel_Two", "Witch", [9], "19:30"),
                   opening("21:00:00"), ups("Kestrel", "Witch", [5], "21:10"))
        chains = scan_names(self.log, ["KESTREL"])
        self.assertEqual(list(chains), ["kestrel"])
        self.assertEqual((chains["kestrel"].levels, chains["kestrel"].sessions),
                         (set(range(2, 6)), 2))

    def test_one_name_cancelled(self):
        import threading
        self.write(ups("Kestrel", "Witch", [2]))
        cancel = threading.Event()
        cancel.set()
        self.assertIsNone(scan_names(self.log, ["Kestrel"], cancel))


class StoredChainTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from windhover.storage import Store
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.folder = Path(self._dir.name)
        self.log = self.folder / "Client.txt"
        self.store = Store(self.folder / "test.db")
        self.addCleanup(self.store.close)

    def write(self, *lines, mode="w"):
        flat = [x for line in lines for x in (line if isinstance(line, list) else [line])]
        with self.log.open(mode, encoding="utf-8", newline="") as fh:
            fh.write("".join(l.replace("\n", "\r\n") for l in flat))

    def run_scan(self, names=()):
        result = scan(self.log, names, self.store.scan_point(), hidden=(),
                      chain_point=self.store.chain_point())
        self.store.save_character_scan(result.known, result.point, result)
        return result

    def test_saved_merged_and_read_back(self):
        self.write(opening("19:00:00"), ups("Kestrel", "Witch", [2, 3], "19:10"))
        self.run_scan()
        self.write(opening("21:00:00"), ups("Kestrel", "Witch", [4], "21:10"), mode="a")
        second = self.run_scan()
        self.assertGreater(second.start, 0)
        k = self.store.level_chains()["kestrel"]
        self.assertEqual((k.levels, k.sessions, k.char_class), ({2, 3, 4}, 2, "Witch"))
        self.assertEqual(self.store.chain_point(),
                         ChainPoint(self.log.stat().st_size, "2026-12-17 21:00:00"))

    def test_a_whole_read_replaces_every_chain(self):
        self.write(ups("Kestrel", "Witch", [2, 3]), ups("Party_Pal", "Warrior", [44]))
        self.run_scan()
        self.write(ups("Kestrel", "Witch", [2]))   # a new, shorter log
        self.run_scan()
        self.assertEqual({k: c.levels for k, c in self.store.level_chains().items()},
                         {"kestrel": {2}})

    def test_not_me_deletes_and_show_again_restores(self):
        self.write(ups("Party_Pal", "Warrior", [44, 45]))
        self.run_scan()
        self.store.delete_level_chain("PARTY_PAL")
        self.assertEqual(self.store.level_chains(), {})
        self.store.replace_level_chains(scan_names(self.log, ["Party_Pal"]))
        self.assertEqual(self.store.level_chains()["party_pal"].levels, {44, 45})

    def test_level_chain_tables_after_one_backup_without_a_schema_step(self):
        import sqlite3
        from windhover.storage import Store
        path = self.folder / "old.db"
        Store(path).close()
        db = sqlite3.connect(path)   # a database of 1.0.6: the first two tables only
        db.executescript("DROP TABLE level_chains; DROP TABLE level_chain_point;")
        db.close()
        store = Store(path)
        self.addCleanup(store.close)
        self.assertTrue(store.character_tables_added)
        self.assertEqual(len(list((self.folder / "backups").glob("windhover-*.db"))), 1)
        self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 3)
        self.assertIsNone(store.chain_point())


class CharacterStorageTests(unittest.TestCase):
    """My characters' new storage (`characters`, with the league picked) beside the names
    (`my_characters`) older versions read: migrated with a backup, kept the same."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "settings.json"

    def write(self, data):
        import json
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def read(self):
        import json
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_the_comma_list_migrates_with_a_backup(self):
        from windhover.config.settings import Settings
        self.write({"my_characters": ["Osprey", " Kestrel "], "league": "Standard"})
        s = Settings.load(self.path)
        self.assertEqual(s.characters, [{"name": "Osprey", "league": ""},
                                        {"name": "Kestrel", "league": ""}])
        s.save(self.path)
        saved = self.read()
        self.assertEqual(saved["my_characters"], ["Osprey", "Kestrel"])   # older versions
        self.assertEqual(saved["characters"][1], {"name": "Kestrel", "league": ""})
        backups = list((self.path.parent / "backups").glob("*before-1.0.6.8*"))
        self.assertTrue(backups, list((self.path.parent / "backups").glob("*")))

    def test_an_older_versions_edit_wins_and_leagues_stay_by_name(self):
        from windhover.config.settings import Settings
        self.write({"my_characters": ["Osprey", "Merlin"],   # 1.0.6 removed Kestrel, added Merlin
                    "characters": [{"name": "osprey", "league": "Conquerors of Wraeclast"},
                                   {"name": "Kestrel", "league": "Standard"}],
                    "seen_leagues": {"merlin": "Hardcore"}})
        s = Settings.load(self.path)
        self.assertEqual(s.characters, [{"name": "Osprey", "league": "Conquerors of Wraeclast"},
                                        {"name": "Merlin", "league": "Hardcore"}])
        self.assertEqual(s.seen_leagues, {"kestrel": "Standard"})   # back to Seen with it

    def test_picks_follow_add_and_remove(self):
        from windhover.config.settings import Settings
        s = Settings(my_characters=["Osprey"])
        s.sync_characters()
        s.set_league_pick("Kestrel", "Standard")   # a Seen row's pick
        s.my_characters = ["Osprey", "Kestrel"]    # Add
        s.sync_characters()
        self.assertEqual((s.league_pick("KESTREL"), s.seen_leagues), ("Standard", {}))
        s.my_characters = ["Osprey"]               # Remove
        s.sync_characters()
        self.assertEqual(s.seen_leagues, {"kestrel": "Standard"})
        s.set_league_pick("Osprey", "Hardcore")
        self.assertEqual(s.characters, [{"name": "Osprey", "league": "Hardcore"}])

    def test_hand_edited_values_are_cleaned(self):
        from windhover.config.settings import Settings
        self.write({"my_characters": ["Osprey"], "characters": [{"league": "x"}, "Kestrel"],
                    "seen_leagues": {"a": ""}})
        s = Settings.load(self.path)
        self.assertEqual((s.characters, s.seen_leagues), ([{"name": "Osprey", "league": ""}], {}))


class LeagueGuessTests(unittest.TestCase):
    def test_from_when_it_was_first_seen(self):
        from windhover.leagues import EARLIER, DatedLeague, Leagues, guess_league
        leagues = Leagues(["Standard", "Hardcore"], [
            DatedLeague("Old Rites", datetime(2026, 9, 4, 20), datetime(2026, 12, 8, 8)),
            DatedLeague("Conquerors of Wraeclast", datetime(2026, 12, 11, 19), None)])
        now = datetime(2026, 12, 18, 12)
        self.assertEqual(guess_league(datetime(2026, 12, 12), leagues, now),
                         "Conquerors of Wraeclast")
        self.assertEqual(guess_league(datetime(2026, 12, 11, 18, 59), leagues, now), EARLIER)
        self.assertEqual(guess_league(datetime(2026, 10, 1), leagues, now), EARLIER)  # ended
        self.assertEqual(guess_league(datetime(2026, 1, 1), leagues, now), EARLIER)
        self.assertEqual(guess_league(None, leagues, now), "")

    def test_the_data_files_current_league(self):
        from windhover.leagues import Leagues
        league = Leagues.from_file().find("Conquerors of Wraeclast")
        self.assertIsNotNone(league)
        self.assertEqual(league.start.date().isoformat()[:7], "2026-12")


try:
    from tests.test_ui import UiTestCase
except ImportError:   # no PySide6
    UiTestCase = unittest.TestCase


class PickerViewTests(unittest.TestCase):
    """What the picker shows (characters_view.build), without Qt."""

    def build(self, mine=("Osprey", "Kestrel", "Newbie"), picks=None, hidden=("Grebe",),
              reading=(), current="Conquerors of Wraeclast"):
        from windhover.characters_view import build
        from windhover.leagues import EARLIER
        chains = {"osprey": chain(range(2, 95)), "kestrel": chain(range(2, 69)),
                  "quill": chain([40, 44, 52]), "ashwing": chain(range(2, 42)),
                  "grebe": chain([2, 3])}
        for key, c in chains.items():
            c.name = key.capitalize()
        chains["osprey"].first_at = datetime(2026, 12, 12)   # after the league's start
        picks = picks or {}

        def guess(t):
            if t is None:
                return ""
            return "Conquerors of Wraeclast" if t >= datetime(2026, 12, 11, 21) else EARLIER
        return build(list(mine), lambda n: picks.get(n.casefold(), ""), chains,
                     {"kestrel": datetime(2026, 12, 17, 20)}, list(hidden), list(reading),
                     guess, ["Conquerors of Wraeclast", "HC Conquerors of Wraeclast",
                             "Standard", "Hardcore"], current)

    def test_my_characters_by_league_current_first(self):
        from windhover.characters_view import UNKNOWN_LEAGUE
        from windhover.leagues import EARLIER
        view = self.build()
        self.assertEqual([(league, [r.name for r in rows]) for league, rows in view.groups],
                         [("Conquerors of Wraeclast", ["Osprey"]), (EARLIER, ["Kestrel"]),
                          (UNKNOWN_LEAGUE, ["Newbie"])])
        self.assertEqual(view.count, 3)
        kestrel = view.groups[1][1][0]
        self.assertEqual((kestrel.headline, kestrel.picked, kestrel.last_seen),
                         ("Level 68 Witch", False, datetime(2026, 12, 17, 20)))
        self.assertIn(EARLIER, view.leagues)

    def test_a_pick_always_wins(self):
        view = self.build(picks={"osprey": "Standard"})
        osprey = next(r for _l, rows in view.groups for r in rows if r.name == "Osprey")
        self.assertEqual((osprey.league, osprey.picked), ("Standard", True))

    def test_seen_and_hidden(self):
        view = self.build(reading=["Plover"])
        self.assertEqual([r.name for r in view.seen], ["Ashwing", "Quill", "Plover"])
        self.assertTrue(view.seen[-1].reading)
        self.assertEqual(view.hidden, (("Grebe", False),))
        self.assertTrue(view.seen[0].likely)

    def test_playing_as_current_league_first(self):
        from windhover.characters_view import ordered_for_playing_as
        leagues = {"Osprey": "Standard", "Kestrel": "Conquerors of Wraeclast", "Ash": "Standard"}
        self.assertEqual(ordered_for_playing_as(["Osprey", "Kestrel", "Ash"], leagues.get,
                                                "Conquerors of Wraeclast"),
                         ["Kestrel", "Osprey", "Ash"])
        self.assertEqual(ordered_for_playing_as(["Osprey", "Kestrel"], leagues.get, None),
                         ["Osprey", "Kestrel"])


class SeenInYourLogTests(UiTestCase):
    """The character picker in the app: My characters, Seen in your log, Hidden names; Add,
    Remove, the tick, Add manually, Not me, Show again, the league; the Tracking summary."""

    def setUp(self):
        if UiTestCase is unittest.TestCase:
            self.skipTest("PySide6 not installed")
        super().setUp()
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.my_characters = ["Osprey"]
        s.save(self.settings_path)
        lines = (ups("Osprey", "Spirit Walker", range(2, 12), "10:00", "2026/12/10")
                 + ups("Kestrel", "Witch", range(2, 32), "11:00", "2026/12/09")
                 + ups("Party_Pal", "Warrior", [40, 41, 45, 52], "12:00", "2026/12/12")
                 + ups("Tiny", "Monk", [2, 3], "13:00", "2026/12/13"))
        old = self.log.read_bytes()
        self.log.write_bytes("".join(lines).replace("\n", "\r\n").encode() + old)

    def wait(self, app, until):
        end = time.monotonic() + 30
        while not until() and time.monotonic() < end:
            self.qt.processEvents()
            time.sleep(0.005)
        self.qt.processEvents()
        self.assertTrue(until())

    def started(self):
        app = self.make_app()
        self.wait(app, lambda: app.character_scan_job is None)
        app.open_main_window()
        # the page loaded (its Client.txt field filled): a Save from a page never shown
        # would save an empty field (and the suite's finder looks nowhere: tests/__init__.py)
        app.main_window.show_page("Settings")
        self.assertEqual(app.main_window.settings_page.client_txt.text(), str(self.log))
        return app

    def picker(self, app):
        page = app.main_window.settings_page
        page.open_characters()
        self.qt.processEvents()
        return page.character_picker

    def names(self, app):
        return [c.name for c in app.seen_characters()]

    def labels(self, widget):
        from PySide6.QtWidgets import QLabel
        return [w.text() for w in widget.findChildren(QLabel) if w.isVisibleTo(widget)]

    def test_the_tracking_summary_opens_the_picker(self):
        from windhover.ui.character_picker import TITLE
        app = self.started()
        page = app.main_window.settings_page
        self.assertEqual(page.characters_summary.text(), "1 character")
        page.manage_characters.click()
        picker = page.character_picker
        self.assertTrue(picker.isVisibleTo(page))
        self.assertEqual(picker.heading.text(), TITLE)

    def test_three_sections_and_nothing_added_by_itself(self):
        from windhover.ui.character_picker import HIDDEN, MINE, SEEN
        app = self.started()
        app.hide_character("Tiny")
        picker = self.picker(app)
        self.assertEqual(self.names(app), ["Kestrel", "Party_Pal"])
        self.assertEqual(self.saved().my_characters, ["Osprey"])   # only a click adds
        self.assertTrue(picker.ticks["osprey"].isChecked())
        self.assertFalse(picker.ticks["kestrel"].isChecked())
        self.assertEqual(sorted(picker.adds), ["kestrel", "party_pal"])
        self.assertEqual(sorted(picker.show_agains), ["tiny"])
        labels = self.labels(picker)
        self.assertLess(labels.index(MINE), labels.index(SEEN))
        self.assertLess(labels.index(SEEN), labels.index(HIDDEN))
        self.assertIn("levelled here from 2 to 31, every level · levelled in 1 session · "
                      "last seen 9 Dec 2026", labels)
        self.assertIn("Level 31 Witch", labels)

    def test_add_remove_and_the_tick(self):
        app = self.started()
        picker = self.picker(app)
        picker.adds["kestrel"].click()
        self.assertEqual(self.saved().my_characters, ["Osprey", "Kestrel"])
        self.assertEqual(app.main_window.settings_page.characters_summary.text(), "2 characters")
        self.wait(app, lambda: app.character_scan_job is None)
        self.assertEqual(app.live.characters["kestrel"].level, 31)   # its own level known
        picker.refresh()
        self.assertTrue(picker.ticks["kestrel"].isChecked())
        picker.removes["kestrel"].click()   # back into Seen in your log
        self.assertEqual(self.saved().my_characters, ["Osprey"])
        self.assertIn("Kestrel", self.names(app))
        picker.refresh()
        picker.ticks["party_pal"].setChecked(True)   # the tick adds too
        self.assertEqual(self.saved().my_characters, ["Osprey", "Party_Pal"])
        picker.refresh()
        picker.ticks["party_pal"].setChecked(False)
        self.assertEqual(self.saved().my_characters, ["Osprey"])

    def test_add_manually_reads_the_log_once_for_it(self):
        app = self.started()
        picker = self.picker(app)
        picker.manual.setText("two words")
        picker.manual_add.click()
        self.assertIn("no spaces", picker.manual_note.text())
        self.assertEqual(self.saved().my_characters, ["Osprey"])
        picker.manual.setText("Newbie")
        picker.manual_add.click()
        self.assertEqual(self.saved().my_characters, ["Osprey", "Newbie"])
        self.assertEqual(app.reading_names(), ["Newbie"])
        self.assertEqual(picker.manual.text(), "")
        self.wait(app, lambda: app.character_scan_job is None)
        picker.refresh()
        self.assertIn("not in your log yet", self.labels(picker))

    def test_not_me_hides_for_good_and_deletes_the_chain(self):
        app = self.started()
        picker = self.picker(app)
        app.set_character_league("Party_Pal", "Standard")   # a Seen row's pick
        picker.not_mes["party_pal"].click()
        self.assertEqual(self.saved().hidden_characters, ["Party_Pal"])
        self.assertEqual(self.saved().seen_leagues, {})   # nothing of it kept but the name
        self.assertNotIn("party_pal", app.store.level_chains())
        self.assertNotIn("Party_Pal", self.names(app))
        self.assertIn("party_pal", picker.show_agains)
        app.start_tracking()   # a later start: never noted again
        self.wait(app, lambda: app.character_scan_job is None)
        self.assertNotIn("party_pal", app.store.level_chains())

    def test_show_again_reads_the_whole_log_for_that_name_only(self):
        """Undoing a misclick: one low-priority read of the whole log for that name,
        "reading your log…" on its row until it is done, its chain restored."""
        from windhover.ui.character_picker import READING
        app = self.started()
        picker = self.picker(app)
        picker.not_mes["party_pal"].click()
        picker.show_agains["party_pal"].click()
        self.assertEqual(self.saved().hidden_characters, [])
        job = app.name_scans["party_pal"]
        self.assertEqual(job.only, ("Party_Pal",))
        self.assertEqual(app.reading_names(), ["Party_Pal"])
        self.assertIn(READING, self.labels(picker))   # the click refreshed the open picker
        self.wait(app, lambda: not app.name_scans)
        self.assertEqual(app.store.level_chains()["party_pal"].levels, {40, 41, 45, 52})
        self.assertIn("Party_Pal", self.names(app))
        self.assertNotIn(READING, self.labels(picker))

    def test_a_hidden_name_added_by_hand_is_read_again(self):
        app = self.started()
        app.hide_character("Party_Pal")
        picker = self.picker(app)
        picker.manual.setText("Party_Pal")
        picker.manual_add.click()
        self.assertEqual(app.settings.client_txt, str(self.log))   # never the game's own log
        self.assertEqual(self.saved().hidden_characters, [])
        self.assertEqual(app.reading_names(), ["Party_Pal"])
        self.wait(app, lambda: app.character_scan_job is None)
        self.assertEqual(app.store.level_chains()["party_pal"].levels, {40, 41, 45, 52})
        self.assertEqual(app.live.characters["party_pal"].level, 52)

    def test_the_league_pick_wins_and_is_kept(self):
        from windhover.leagues import EARLIER
        app = self.started()
        app.add_character("Kestrel")
        self.wait(app, lambda: app.character_scan_job is None)
        self.assertEqual(app.character_league("Kestrel"), EARLIER)   # first seen 9 December
        picker = self.picker(app)
        box = picker.leagues["kestrel"]
        box.setCurrentText("My Private League")   # typed
        box.lineEdit().editingFinished.emit()
        self.assertEqual(self.saved().characters[1], {"name": "Kestrel",
                                                      "league": "My Private League"})
        app.start_tracking()
        self.wait(app, lambda: app.character_scan_job is None)
        self.assertEqual(app.character_league("Kestrel"), "My Private League")
        # "Playing as" lists the current league's characters first
        app.settings.league = "My Private League"
        self.assertEqual([c[0] for c in app.character_choices()], ["Kestrel", "Osprey"])
        view = app.character_view()
        self.assertEqual(view.groups[0][0], "My Private League")

    def test_the_league_only_on_my_characters_rows(self):
        """1.0.6.9 (the user's request): Seen in your log and Hidden names have no league
        drop-down; a name added gets one, a name removed loses it."""
        from windhover.ui.widgets import DropDown
        app = self.started()
        app.hide_character("Party_Pal")
        picker = self.picker(app)

        def shown_boxes():
            return [d for d in picker.findChildren(DropDown) if d.isVisibleTo(picker)]

        self.assertEqual(set(picker.leagues), {"osprey"})   # Kestrel, Tiny: Seen; Party_Pal hidden
        self.assertEqual(shown_boxes(), [picker.leagues["osprey"]])
        self.assertIn("kestrel", picker.adds)   # the Seen row is still there, without one
        picker.adds["kestrel"].click()
        self.wait(app, lambda: app.character_scan_job is None)
        picker.refresh()
        self.assertEqual(set(picker.leagues), {"osprey", "kestrel"})
        self.assertEqual(len(shown_boxes()), 2)
        picker.removes["kestrel"].click()
        picker.refresh()
        self.assertEqual(set(picker.leagues), {"osprey"})
        self.assertEqual(len(shown_boxes()), 1)

    def test_the_names_stay_in_the_settings_and_the_database(self):
        """The user's check for 1.0.7: with names in My characters, Seen in your log and
        Hidden names, a price search with the format check on (the trade log and a saved
        fetch), an error.log note and the Unknown areas copy hold none of them: every file
        written beside the settings, but the settings, the database and their backups."""
        import shutil
        import tests
        from tests import test_ui as ui
        from tests.pricing_fakes import fixture, ok
        from windhover import errorlog
        folder = self.settings_path.parent
        (folder / "trade_data").mkdir(exist_ok=True)
        shutil.copy(tests.FIXTURES / "pricing" / "trade_stats_subset.json",
                    folder / "trade_data" / "stats.json")
        app = self.started()
        app.hide_character("Party_Pal")
        app.add_character("Kestrel")
        self.wait(app, lambda: app.character_scan_job is None)
        app.set_save_trade_samples(True)
        digest = ui.PriceResultsTests("test_exchange_item_gets_its_price_on_the_press").digest()
        app._http = ui.RoutingTransport(ok(fixture("trade_search.json")),
                                        ok(fixture("trade_fetch.json")), ok(digest))
        app.show_price_check(ui.item_text("rare_ring"))
        app.price_window.search_button.click()
        for _ in range(50):
            for job in list(app._jobs):
                self.assertTrue(job.wait(10_000))
            self.qt.processEvents()
            if not app._jobs:
                break
        errorlog.note(folder, "a note")
        log = folder / "trade_rate_limits.log"
        self.assertTrue(log.is_file())   # the search was sent and logged
        self.assertTrue(list((app.samples_dir / "trade_fetch").glob("*.json")))
        names = ("Osprey", "Kestrel", "Tiny", "Party_Pal")
        self.assertEqual(sorted(self.saved().my_characters), ["Kestrel", "Osprey"])
        self.assertIn("Party_Pal", self.saved().hidden_characters)
        kept = {"settings.json", "settings.full.json", self.db.name}
        checked = 0
        for path in folder.rglob("*"):
            if (not path.is_file() or path.name in kept or "backups" in path.parts
                    or path.suffix in (".db", ".db-wal", ".db-shm") or path == self.log):
                continue
            text = path.read_bytes().decode("utf-8", "replace").casefold()
            checked += 1
            for name in names:
                self.assertNotIn(name.casefold(), text, f"{name} in {path.name}")
        self.assertGreaterEqual(checked, 3)   # the trade log, the fetch, error.log at least
        copied = app.unknown_areas.text().casefold()
        self.assertFalse([n for n in names if n.casefold() in copied])

    def test_playing_as_add_a_character_opens_the_picker(self):
        """The Session page's "Playing as": its last entry opens the picker, and the
        character being played stays chosen."""
        from windhover.ui.pages.session import ADD_CHARACTER
        app = self.started()
        window = app.main_window
        window.show_page("Session")
        page = window.session_page
        page.refresh()
        box = page.playing
        self.assertEqual(box.itemText(box.count() - 1), ADD_CHARACTER)
        chosen = box.currentText()
        box.activated.emit(box.count() - 1)
        self.assertTrue(window.settings_page.isVisibleTo(window))
        self.assertTrue(window.settings_page.character_picker.isVisibleTo(window))
        self.assertEqual(box.currentText(), chosen)
        self.assertEqual(self.saved().my_characters, ["Osprey"])   # nothing picked or added

    def test_the_hint_in_the_main_window(self):
        app = self.started()
        window = app.main_window
        window.show()
        hint = window.character_hint
        self.assertTrue(hint.isVisibleTo(window))
        self.assertEqual(hint.text.text(), "New character seen: Kestrel, Level 31 Witch. "
                                           "Add to My characters?")
        self.assertEqual(self.saved().character_hints_shown, ["kestrel"])   # seen once
        self.assertEqual(self.saved().my_characters, ["Osprey"])   # nothing added by itself
        hint.add.click()
        self.assertEqual(self.saved().my_characters, ["Osprey", "Kestrel"])
        self.assertFalse(hint.isVisibleTo(window))   # Tiny is level 3, Party_Pal gappy

    def test_the_hint_not_me_and_never_again(self):
        app = self.started()
        window = app.main_window
        window.show()
        window.character_hint.not_me.click()
        self.assertEqual(self.saved().hidden_characters, ["Kestrel"])
        self.assertFalse(window.character_hint.isVisibleTo(window))
        app.show_character_again("Kestrel")
        self.wait(app, lambda: not app.name_scans)
        window.hide()
        window.show()   # listed again, but its hint was shown once
        self.assertFalse(window.character_hint.isVisibleTo(window))
        self.assertIn("Kestrel", self.names(app))

    def test_the_hint_closed_waits_for_no_one(self):
        app = self.started()
        window = app.main_window
        window.show()
        window.character_hint.dismiss.click()
        self.assertFalse(window.character_hint.isVisibleTo(window))
        self.assertEqual(self.saved().my_characters, ["Osprey"])
        self.assertIsNone(app.character_hint())

    def test_hint_once_per_likely_name_of_level_10_or_more(self):
        app = self.started()
        hint = app.character_hint()
        self.assertEqual(hint.name, "Kestrel")   # Tiny (level 3) is listed, never hinted
        app.character_hint_shown("Kestrel")
        self.assertEqual(app.character_hint().name, "Kestrel")   # stays while shown
        app.close_character_hint()
        self.assertIsNone(app.character_hint())
        self.assertEqual(self.saved().character_hints_shown, ["kestrel"])
