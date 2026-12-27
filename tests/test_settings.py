import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.config.settings import Settings


class LockedFilesTests(unittest.TestCase):
    """Review finding TB-3: another program holds both settings files while Windhover starts.
    It took the defaults, and the next save wrote them over the user's settings."""

    def start(self, folder, locked_reads):
        """The settings loaded while the first `locked_reads` reads of each file fail."""
        path = Path(folder) / "settings.json"
        Settings(league="Standard", my_characters=["Testchar"]).save(path)
        reads, real = {}, Path.read_text

        def read_text(file, *args, **kwargs):
            reads[file.name] = reads.get(file.name, 0) + 1
            if reads[file.name] <= locked_reads and file.name.startswith("settings"):
                raise PermissionError(13, "used by another process")
            return real(file, *args, **kwargs)
        with mock.patch.object(Path, "read_text", read_text), \
                mock.patch("time.sleep") as slept:
            settings = Settings.load(path)
        self.assertLessEqual(sum(call.args[0] for call in slept.call_args_list), 2.0)
        return path, settings

    def test_a_short_lock_is_waited_out(self):
        with tempfile.TemporaryDirectory() as folder:
            path, settings = self.start(folder, 3)
            self.assertEqual((settings.league, settings.my_characters), ("Standard", ["Testchar"]))
            settings.save(path)
            self.assertFalse((Path(folder) / "backups").exists())

    def test_a_longer_lock_keeps_a_copy_before_the_first_save(self):
        with tempfile.TemporaryDirectory() as folder:
            path, settings = self.start(folder, 10 ** 6)
            self.assertEqual(settings.my_characters, [])       # the defaults, for this start
            held = PermissionError(13, "used by another process")
            with mock.patch("shutil.copy2", side_effect=held), \
                    mock.patch.object(Path, "replace", side_effect=held), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(OSError):
                settings.save(path)                            # still held: nothing written
            settings.save(path)
            copies = sorted((Path(folder) / "backups").glob("settings*.json"))
            self.assertTrue(copies)
            for copy in copies:
                self.assertEqual(json.loads(copy.read_text(encoding="utf-8"))["my_characters"],
                                 ["Testchar"], copy.name)
            settings.league = "Hardcore"
            settings.save(path)                                # only before the first save
            self.assertEqual(sorted((Path(folder) / "backups").glob("settings*.json")), copies)

    def test_a_first_start_makes_no_copy_and_does_not_wait(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("time.sleep") as slept:
            path = Path(folder) / "settings.json"
            Settings.load(path).save(path)
            slept.assert_not_called()
            self.assertFalse((Path(folder) / "backups").exists())


class SettingsTests(unittest.TestCase):

    def test_the_issues_page_contact_follows_the_new_default(self):
        """v0.71.2: the default contact is the owner's GitHub profile (the private
        repository's issues page opens for no one else); a saved issues page (the default
        from v0.61.1 to v0.71.1) becomes the profile at load, any other contact stays."""
        import json
        import tempfile
        from windhover import ISSUES_URL, PROFILE_CONTACT, REPOSITORY_URL
        owner = REPOSITORY_URL.split("/")[3]
        self.assertEqual(PROFILE_CONTACT, "github.com/" + owner)
        bare_repository = REPOSITORY_URL.removeprefix("https://")
        self.assertEqual(Settings().trade_contact, PROFILE_CONTACT)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            for saved, loaded in ((ISSUES_URL, PROFILE_CONTACT),
                                  (ISSUES_URL + "/", PROFILE_CONTACT),
                                  (f" {bare_repository}/issues ", PROFILE_CONTACT),
                                  (PROFILE_CONTACT, PROFILE_CONTACT),
                                  (bare_repository, bare_repository),
                                  ("someone@example.com", "someone@example.com")):
                path.write_text(json.dumps({"trade_contact": saved}), encoding="utf-8")
                self.assertEqual(Settings.load(path).trade_contact, loaded)
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "userdata" / "settings.json"

    def tearDown(self):
        self._dir.cleanup()

    def test_trade_pacing_starts_standard_with_a_backup_before_its_format(self):
        """1.0.7.1 (for 1.0.8): Trade pacing; existing installs start on Standard, the
        settings files are copied once before the first save that adds the key, and an odd
        value reads as Standard."""
        self.assertEqual(Settings().trade_pacing, "standard")
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"league": "Standard", "trade_contact": "x@example.com"}),
                             encoding="utf-8")   # a 1.0.7 file: no trade_pacing
        s = Settings.load(self.path)
        self.assertEqual(s.trade_pacing, "standard")
        s.trade_pacing = "careful"
        s.save(self.path)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["trade_pacing"],
                         "careful")
        backups = list((self.path.parent / "backups").glob("*before-1.0.7.1*"))
        self.assertTrue(backups, list((self.path.parent / "backups").glob("*")))
        self.assertNotIn("trade_pacing", json.loads(backups[0].read_text(encoding="utf-8")))
        self.assertEqual(Settings.load(self.path).trade_pacing, "careful")
        for odd in ("fast", 3, None, ""):
            self.path.write_text(json.dumps({"trade_pacing": odd}), encoding="utf-8")
            self.assertEqual(Settings.load(self.path).trade_pacing, "standard", odd)

    def test_the_runeshape_time_limit_with_a_backup_before_its_format(self):
        """1.0.15.41: `runeshape_close_seconds`, 20 by default, 5 to 120; the settings files
        are copied once before the first save that adds it."""
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"league": "Standard"}), encoding="utf-8")
        s = Settings.load(self.path)
        self.assertEqual(s.runeshape_close_seconds, 20)
        s.save(self.path)
        backups = list((self.path.parent / "backups").glob("*before-1.0.15.41*"))
        self.assertTrue(backups)
        self.assertNotIn("runeshape_close_seconds",
                         json.loads(backups[0].read_text(encoding="utf-8")))
        for given, read in ((45, 45), (1, 5), (9999, 120), ("soon", 20)):
            self.path.write_text(json.dumps({"runeshape_close_seconds": given}),
                                 encoding="utf-8")
            self.assertEqual(Settings.load(self.path).runeshape_close_seconds, read, given)

    def test_missing_file_gives_defaults(self):
        s = Settings.load(self.path)
        self.assertEqual((s.my_characters, s.idle_timeout_minutes, s.client_txt), ([], 10.0, ""))

    def test_round_trip(self):
        s = Settings(client_txt="C:/x/Client.txt", my_characters=["A", "B"], idle_timeout_minutes=5,
                     overlay_x=10, overlay_y=20)
        s.save(self.path)
        self.assertEqual(Settings.load(self.path), s)

    def test_unknown_keys_ignored_and_blank_names_dropped(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"my_characters": ["A", " ", " B "], "future_key": 1}))
        self.assertEqual(Settings.load(self.path).my_characters, ["A", "B"])

    def test_build_page_choices_round_trip_and_bad_values_reset(self):
        s = Settings(pob_builds_folder="D:/PoB/Builds",
                     pob_build_sets={"D:/PoB/Builds/a.xml": {"item_set": "2", "spec": "1"}})
        s.save(self.path)
        self.assertEqual(Settings.load(self.path), s)
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        raw["pob_build_sets"] = ["not", "a", "dict"]
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(Settings.load(self.path).pob_build_sets, {})
        self.assertEqual(Settings().pob_builds_folder, "")   # empty = PoB's usual folder

    def test_an_old_regex_data_value_is_ignored(self):
        """v0.58.0: the "Regex builders" choice is gone (our engine is the only one); a
        value saved by an older version loads without error and is not kept."""
        for n, old in enumerate(("poe2re", "own", "windhover", 3, None)):
            path = self.path.parent / f"old{n}" / "settings.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"regex_data": old, "catch_up_on_start": False}),
                            encoding="utf-8")
            settings = Settings.load(path)
            self.assertFalse(hasattr(settings, "regex_data"), old)
            self.assertFalse(settings.catch_up_on_start, old)

    def test_builder_layouts_back_up_an_older_file_once(self):
        """v0.59.0 (`regex_layouts`): before the first save that adds the key the settings
        files are copied once to backups/ ("….before-v0.59.0-<date>…"); the old keys load
        unchanged and a wrong value takes the default."""
        folder = self.path.parent / "layouts"
        folder.mkdir(parents=True)
        path = folder / "settings.json"
        old = {"league": "Standard", "log_point": {}, "upgrade_goals": {},
               "upgrade_options": {}, "pob_stars": {}}   # v0.56.x's format
        path.write_text(json.dumps(old), encoding="utf-8")
        settings = Settings.load(path)
        self.assertEqual(settings.regex_layouts, {})
        settings.regex_layouts = {"waystone": "compact"}
        settings.save(path)

        def copies():
            return sorted(p.name for p in (folder / "backups").glob("*.before-v0.59.0-*"))
        made = copies()
        self.assertEqual(len(made), 1, made)               # settings.json (no side copy yet)
        self.assertEqual(json.loads((folder / "backups" / made[0]).read_text(
            encoding="utf-8")), old)
        self.assertEqual(sorted((folder / "backups").glob("*before-v0.47*")), [])
        settings.save(path)                                 # the new format: no second copy
        self.assertEqual(copies(), made)
        self.assertEqual(Settings.load(path).regex_layouts, {"waystone": "compact"})
        path.write_text(json.dumps({"regex_layouts": ["x"]}), encoding="utf-8")
        self.assertEqual(Settings.load(path).regex_layouts, {})

    def test_show_worse_listings_backs_up_an_older_file_once(self):
        """v0.64.0 (`upgrade_show_worse`): the same once-only copy before the first save
        that adds the key; a wrong value takes the default (hidden)."""
        folder = self.path.parent / "worse"
        folder.mkdir(parents=True)
        path = folder / "settings.json"
        old = {"league": "Standard", "log_point": {}, "upgrade_goals": {},
               "upgrade_options": {}, "pob_stars": {}, "regex_layouts": {}}   # v0.63's
        path.write_text(json.dumps(old), encoding="utf-8")
        settings = Settings.load(path)
        self.assertFalse(settings.upgrade_show_worse)
        settings.upgrade_show_worse = True
        settings.save(path)
        made = sorted(p.name for p in (folder / "backups").glob("*.before-v0.64.0-*"))
        self.assertEqual(len(made), 1, made)
        self.assertEqual(json.loads((folder / "backups" / made[0]).read_text(
            encoding="utf-8")), old)
        settings.save(path)
        self.assertEqual(sorted(p.name for p in (folder / "backups").glob(
            "*.before-v0.64.0-*")), made)
        self.assertTrue(Settings.load(path).upgrade_show_worse)
        path.write_text(json.dumps({"upgrade_show_worse": "yes"}), encoding="utf-8")
        self.assertFalse(Settings.load(path).upgrade_show_worse)

    def test_disabled_hotkeys_round_trip_and_back_up_an_older_file_once(self):
        """v0.79.15 (`hotkeys_off`, the Hotkeys page's Disabled pills): once-only copy before
        the first save that adds the key; a wrong value means every hotkey enabled."""
        folder = self.path.parent / "keys-off"
        folder.mkdir(parents=True)
        path = folder / "settings.json"
        old = {"league": "Standard", "hotkey_hideout": "F6"}
        path.write_text(json.dumps(old), encoding="utf-8")
        settings = Settings.load(path)
        self.assertEqual(settings.hotkeys_off, [])
        settings.hotkeys_off = ["regex_picker", "hideout", "hideout"]
        settings.save(path)
        made = sorted(p.name for p in (folder / "backups").glob("*.before-v0.79.15-*"))
        self.assertEqual(len(made), 1, made)
        self.assertEqual(json.loads((folder / "backups" / made[0]).read_text(
            encoding="utf-8")), old)
        settings.save(path)
        self.assertEqual(sorted(p.name for p in (folder / "backups").glob(
            "*.before-v0.79.15-*")), made)
        loaded = Settings.load(path)
        self.assertEqual(loaded.hotkeys_off, ["hideout", "regex_picker"])
        self.assertEqual(loaded.hotkey_hideout, "F6")       # the key itself is kept
        for bad in ("hideout", 3, [1, None], {"a": 1}):
            path.write_text(json.dumps({"hotkeys_off": bad}), encoding="utf-8")
            self.assertTrue(all(isinstance(x, str) for x in Settings.load(path).hotkeys_off))
        path.write_text(json.dumps({"hotkeys_off": "hideout"}), encoding="utf-8")
        self.assertEqual(Settings.load(path).hotkeys_off, [])

    def test_the_map_timer_switch_defaults_on_and_backs_up_an_older_file_once(self):
        """v0.79.18 (`map_timer_pauses`): on by default; once-only copy before the first save
        that adds the key; a wrong type takes the default."""
        folder = self.path.parent / "timer"
        folder.mkdir(parents=True)
        path = folder / "settings.json"
        old = {"league": "Standard", "hotkeys_off": []}
        path.write_text(json.dumps(old), encoding="utf-8")
        settings = Settings.load(path)
        self.assertTrue(settings.map_timer_pauses)
        settings.map_timer_pauses = False
        settings.save(path)
        made = sorted(p.name for p in (folder / "backups").glob("*.before-v0.79.18-*"))
        self.assertEqual(len(made), 1, made)
        settings.save(path)
        self.assertEqual(sorted(p.name for p in (folder / "backups").glob(
            "*.before-v0.79.18-*")), made)
        self.assertFalse(Settings.load(path).map_timer_pauses)
        path.write_text(json.dumps({"map_timer_pauses": "no"}), encoding="utf-8")
        self.assertTrue(Settings.load(path).map_timer_pauses)

    def test_main_window_size_round_trips_and_bad_values_reset(self):
        """v0.33.1: a size the user chose is kept; both numbers or neither."""
        self.assertEqual((Settings().main_width, Settings().main_height), (None, None))
        Settings(main_width=1400, main_height=900).save(self.path)
        s = Settings.load(self.path)
        self.assertEqual((s.main_width, s.main_height), (1400, 900))
        for n, bad in enumerate(({"main_width": 1400}, {"main_width": "1400", "main_height": 900},
                                 {"main_width": 5, "main_height": 900},
                                 {"main_width": True, "main_height": 900})):
            path = self.path.parent / f"bad{n}" / "settings.json"   # no settings.full.json
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(bad), encoding="utf-8")
            s = Settings.load(path)
            self.assertEqual((s.main_width, s.main_height), (None, None), bad)

    def test_regex_picker_size_moves_to_the_new_100_percent_once(self):
        """v0.37.4: 100 % became 620 px; an older file's size is reset to 100 once."""
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"picker_size": 70}), encoding="utf-8")
        s = Settings.load(self.path)
        self.assertEqual((s.picker_size, s.picker_scale), (100, 620))
        s.picker_size = 80
        s.save(self.path)
        self.assertEqual(Settings.load(self.path).picker_size, 80)   # only once

    def test_an_older_version_saving_drops_nothing_for_good(self):
        """v0.32.3: going back to the main branch (it doesn't know the Path of Building
        settings and drops them when it saves) and returning loses nothing; what the older
        version changed wins."""
        s = Settings(league="Standard", pob_build="C:/PoB/Builds/a.xml",
                     pob_dps_skills={"C:/PoB/Builds/a.xml": {"skill": "Frostbolt"}},
                     hotkey_build_compare="Ctrl+Alt+B")
        s.save(self.path)
        full = self.path.with_name("settings.full.json")
        self.assertTrue(full.is_file())
        older = {k: v for k, v in json.loads(self.path.read_text(encoding="utf-8")).items()
                 if not k.startswith(("pob_", "hotkey_build", "compare_window"))}
        older["league"] = "Hardcore"                    # changed while on the older version
        self.path.write_text(json.dumps(older), encoding="utf-8")
        back = Settings.load(self.path)
        self.assertEqual(back.league, "Hardcore")
        self.assertEqual(back.pob_build, "C:/PoB/Builds/a.xml")
        self.assertEqual(back.pob_dps_skills, s.pob_dps_skills)
        back.save(self.path)                             # and they are in the file again
        self.assertIn("pob_build", json.loads(self.path.read_text(encoding="utf-8")))

    def test_keys_of_a_newer_version_are_kept_on_save(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"league": "Standard", "future_key": {"a": 1}}))
        s = Settings.load(self.path)
        s.league = "Hardcore"
        s.save(self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((data["league"], data["future_key"]), ("Hardcore", {"a": 1}))
        self.assertEqual(Settings.load(self.path).league, "Hardcore")

    def test_broken_file_falls_back_to_defaults(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json")
        self.assertEqual(Settings.load(self.path), self.DEFAULTS)

    DEFAULTS = Settings(runeshape_read=False, ritual_read=False)
    """Of settings that were there but can't be read: the screen reading stays off."""

    def user_settings(self):
        s = Settings(trade_contact="me@example.com", league="Conquerors of Wraeclast",
                     my_characters=["One", "Two"], theme_main="gold", hotkey_hideout="F6")
        s.save(self.path)
        return s

    def test_a_damaged_file_is_read_from_the_side_copy_and_kept(self):
        # v0.46.5, review D-2: the review's proof, settings.json cut off mid-file
        from datetime import date
        saved = self.user_settings()
        side = self.path.with_name("settings.full.json")
        side_before = side.read_bytes()
        cut = self.path.read_bytes()[:120]
        self.path.write_bytes(cut)
        loaded = Settings.load(self.path)
        self.assertEqual(loaded, saved)                       # nothing reset
        kept = self.path.with_name(f"settings.json.broken-{date.today():%Y-%m-%d}")
        self.assertEqual(kept.read_bytes(), cut)              # the damaged file, as it was
        self.assertFalse(self.path.exists())
        self.assertEqual(side.read_bytes(), side_before)      # the good copy untouched
        loaded.save(self.path)                                # e.g. the overlay was dragged
        self.assertEqual(Settings.load(self.path), saved)
        self.assertEqual(json.loads(side.read_text(encoding="utf-8"))["trade_contact"],
                         "me@example.com")
        self.assertIn("using settings.full.json",
                      (self.path.parent / "error.log").read_text(encoding="utf-8"))

    def test_a_missing_file_is_read_from_the_side_copy(self):
        saved = self.user_settings()
        self.path.unlink()
        self.assertEqual(Settings.load(self.path), saved)

    def test_a_second_damage_on_the_same_day_keeps_both(self):
        self.user_settings()
        self.path.write_text("{one")
        Settings.load(self.path).save(self.path)
        self.path.write_text("{two")
        self.assertEqual(Settings.load(self.path).trade_contact, "me@example.com")
        kept = sorted(p.name for p in self.path.parent.glob("settings.json.broken-*"))
        self.assertEqual(len(kept), 2)

    def test_both_damaged_gives_defaults_and_keeps_both_files(self):
        self.user_settings()
        side = self.path.with_name("settings.full.json")
        self.path.write_text("{not json")
        side.write_text("[]")
        loaded = Settings.load(self.path)
        self.assertEqual(loaded, self.DEFAULTS)
        loaded.save(self.path)        # the defaults are saved, but neither damaged file is lost
        names = sorted(p.name for p in self.path.parent.iterdir())
        self.assertTrue(any(n.startswith("settings.json.broken-") for n in names), names)
        self.assertTrue(any(n.startswith("settings.full.json.broken-") for n in names), names)
        log = (self.path.parent / "error.log").read_text(encoding="utf-8")
        self.assertIn("using the defaults", log)

    def test_keys_of_removed_features_are_dropped_and_logged(self):
        """1.0.0.36: hotkey_compare_clipboard (Ctrl+Alt+V, removed in v0.79.22) and its
        Disabled pill are dropped at load, error.log names them, the next save leaves them
        out of both files after one backup; a newer version's unknown key is still kept."""
        self.user_settings()
        side = self.path.with_name("settings.full.json")
        for target in (self.path, side):
            data = json.loads(target.read_text(encoding="utf-8"))
            data.update(hotkey_compare_clipboard="Ctrl+Alt+V", from_a_newer_version=1,
                        hotkeys_off=["compare_clipboard", "hideout"])
            target.write_text(json.dumps(data), encoding="utf-8")
        loaded = Settings.load(self.path)
        self.assertEqual(loaded.hotkeys_off, ["hideout"])
        self.assertEqual(loaded.hotkey_hideout, "F6")
        log = (self.path.parent / "error.log").read_text(encoding="utf-8")
        self.assertIn("dropped what removed features left: hotkey_compare_clipboard", log)
        self.assertIn("hotkeys_off: compare_clipboard", log)
        loaded.save(self.path)
        for target in (self.path, side):
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertNotIn("hotkey_compare_clipboard", data)
            self.assertEqual(data["from_a_newer_version"], 1)
            self.assertEqual(data["hotkeys_off"], ["hideout"])
        backups = sorted(p.name for p in (self.path.parent / "backups").glob("*before-1.0.0.36*"))
        self.assertEqual(len(backups), 2, backups)
        before = (self.path.parent / "error.log").read_text(encoding="utf-8")
        Settings.load(self.path).save(self.path)           # nothing left to drop or back up
        self.assertEqual((self.path.parent / "error.log").read_text(encoding="utf-8"), before)
        self.assertEqual(len(list((self.path.parent / "backups").glob("*before-1.0.0.36*"))), 2)

    def test_the_unreleased_runes_key_is_dropped(self):
        """`price_total_runes` was in the settings files of 1.0.15.32 to 1.0.15.50 only."""
        self.user_settings()
        side = self.path.with_name("settings.full.json")
        for target in (self.path, side):
            data = json.loads(target.read_text(encoding="utf-8"))
            data["price_total_runes"] = False
            target.write_text(json.dumps(data), encoding="utf-8")
        loaded = Settings.load(self.path)
        self.assertEqual(loaded.hotkey_hideout, "F6")
        self.assertFalse(hasattr(loaded, "price_total_runes"))
        loaded.save(self.path)
        for target in (self.path, side):
            self.assertNotIn("price_total_runes", json.loads(target.read_text(encoding="utf-8")))
        self.assertEqual(Settings.load(self.path), loaded)

    def test_a_key_only_in_the_side_copy_is_dropped_too(self):
        self.user_settings()
        side = self.path.with_name("settings.full.json")
        data = json.loads(side.read_text(encoding="utf-8"))
        data["hotkey_compare_clipboard"] = "Ctrl+Alt+V"
        side.write_text(json.dumps(data), encoding="utf-8")
        Settings.load(self.path).save(self.path)
        self.assertNotIn("hotkey_compare_clipboard", json.loads(side.read_text(encoding="utf-8")))

    def test_explicit_client_txt_wins_over_detection(self):
        self.assertEqual(Settings(client_txt="D:/logs/Client.txt").resolve_client_txt(),
                         Path("D:/logs/Client.txt"))


if __name__ == "__main__":
    unittest.main()
