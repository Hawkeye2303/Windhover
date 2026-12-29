"""Path of Building comparison (pob/): item text conversion, slot rules, the worker client with
a fake worker (timeout, crash, errors, stop, app exit), the working copy, the build info, the
result view, and, when PoB is installed, the real engine (skipped otherwise)."""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import system_fakes

from windhover.items.parser import parse_item
from windhover.pob import build_file
from windhover.pob.build_file import BuildInfo, WorkingCopy, apply_changes, slot_items
from windhover.pob.client import PobError, PobWorker, python_for_worker
from windhover.pob.engine import (Cancelled, PobComparer, check_pob_folder, default_pob_folder,
                                     latest_tree_version, outdated_warning, pob_version)
from windhover.pob.rules import (is_two_handed, item_class_of, load_rules, slots_for,
                                    to_pob_text, wearable)
from windhover.pob.view import (StatChange, from_raw, jewel_base, radius_note, headline, jewel_groups, rank,
                                   resist_warning_texts, rows_for, short_name, slot_warnings,
                                   summary_line, tiles)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "windhover"
FIXTURES = ROOT / "tests" / "fixtures" / "items"
SMALL_BUILD = ROOT / "tests" / "fixtures" / "pob" / "small_build.xml"
PAGE_BUILD = ROOT / "tests" / "fixtures" / "pob" / "page_build.xml"
FAKE = Path(__file__).resolve().parent / "fake_pob_worker.py"
ALL_ITEMS = sorted(FIXTURES.glob("*/*.txt"))


def fake(mode: str) -> PobWorker:
    return PobWorker(command=[sys.executable, str(FAKE), mode])


class ConversionTests(unittest.TestCase):
    """Our copies (advanced format) → what PoB's Item:ParseRaw expects."""

    def test_every_sample_keeps_its_modifiers_in_order(self):
        self.assertGreater(len(ALL_ITEMS), 40)
        for path in ALL_ITEMS:
            text = path.read_text(encoding="utf-8")
            out = to_pob_text(text)
            with self.subTest(path.name):
                self.assertNotIn("\r", out)
                self.assertEqual(to_pob_text(out), out)          # converting twice changes nothing
                lines = out.split("\n")
                pos = 0
                for mod in parse_item(text).mods:
                    for wanted in ([mod.header] if mod.header else []) + [s.raw for s in mod.stats]:
                        found = next((i for i in range(pos, len(lines))
                                      if lines[i].strip().startswith(wanted.strip())), None)
                        self.assertIsNotNone(found, wanted)
                        pos = found + 1

    def test_the_header_and_separators_stay(self):
        for path in ALL_ITEMS:
            text = path.read_text(encoding="utf-8")
            out = to_pob_text(text)
            first = [l for l in text.replace("\r", "").split("\n") if l.strip()][:2]
            self.assertEqual(out.split("\n")[:2], first, path.name)
            self.assertNotIn("--------\n--------", out)

    def test_the_unusable_warning_is_dropped_and_the_names_follow_the_rarity(self):
        out = to_pob_text((FIXTURES / "advanced" / "rare_diamond.txt").read_text(encoding="utf-8"))
        self.assertNotIn("You cannot use this item", out)
        self.assertEqual(out.split("\n")[:4],
                         ["Item Class: Jewels", "Rarity: Rare", "Plague Dream", "Diamond"])

    def test_flask_and_charm_descriptions_are_dropped_and_quality_kept(self):
        out = to_pob_text((FIXTURES / "advanced" / "magic_charm.txt").read_text(encoding="utf-8"))
        for gone in ("Lasts 3.80", "Consumes 20 of 58", "Currently has 0 Charges",
                     "Grants Immunity to Poison", "Used automatically when condition"):
            self.assertNotIn(gone, out)
        self.assertIn("Used when you become Poisoned", out)        # the implicit stays
        flask = to_pob_text((FIXTURES / "advanced" / "white_flask.txt").read_text(encoding="utf-8"))
        self.assertNotIn("Recovers 840 Life", flask)
        self.assertNotIn("Right click to drink", flask)
        boots = to_pob_text((FIXTURES / "advanced" / "rare_boots.txt").read_text(encoding="utf-8"))
        self.assertIn("Quality: +26% (augmented)", boots)

    def test_other_classes_keep_their_property_lines(self):
        mace = to_pob_text((FIXTURES / "advanced" / "magic_two_hand_mace.txt").read_text(encoding="utf-8"))
        self.assertIn("Physical Damage:", mace)
        jewel = to_pob_text((FIXTURES / "advanced" / "rare_diamond.txt").read_text(encoding="utf-8"))
        self.assertNotIn("Place into an allocated Jewel Socket", jewel)


class SlotRuleTests(unittest.TestCase):
    def test_classes_of_the_samples(self):
        expect = {"Rings": ("Ring 1", "Ring 2", "Ring 3"), "Amulets": ("Amulet",),
                  "Bows": ("Weapon 1", "Weapon 1 Swap"), "Foci": ("Weapon 2", "Weapon 2 Swap"),
                  "Quivers": ("Weapon 2", "Weapon 2 Swap"),
                  "Wands": ("Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap"),
                  "Jewels": ("Jewel*",), "Charms": ("Charm 1", "Charm 2", "Charm 3"),
                  "Life Flasks": ("Flask 1",), "Mana Flasks": ("Flask 2",)}
        for cls, slots in expect.items():
            self.assertEqual(slots_for(cls), slots, cls)
        self.assertTrue(is_two_handed("Bows"))
        self.assertTrue(is_two_handed("Two Hand Maces"))
        self.assertFalse(is_two_handed("Wands"))

    def test_things_nobody_wears_get_no_section(self):
        for cls in ("Stackable Currency", "Waystones", "Tablet", "Relics", "Support Gems",
                    "Uncut Skill Gems", "Augment", "Socketable", None):
            self.assertFalse(wearable(cls), cls)
        for cls in ("Rings", "Jewels", "Charms", "Life Flasks", "Ezomyte Staff"):
            self.assertTrue(wearable(cls), cls)
        self.assertIsNone(slots_for("Ezomyte Staff"))     # unknown class: PoB decides

    def test_every_trade_category_class_is_placed(self):
        cats = json.loads((ROOT / "data" / "trade_matching.json").read_text(encoding="utf-8"))
        rules = load_rules()
        for cls in cats["categories"]:
            if cls.startswith("_"):
                continue
            self.assertTrue(cls in rules.slots or cls in rules.not_wearable, cls)

    def test_item_class_of_every_real_copy(self):
        for path in sorted((FIXTURES / "advanced").glob("*.txt")):
            self.assertTrue(item_class_of(path.read_text(encoding="utf-8")), path.name)


class WorkerClientTests(unittest.TestCase):
    """The client with a fake worker: never blocks or crashes the app."""

    def tearDown(self):
        worker = getattr(self, "worker", None)
        if worker is not None:
            worker.close()

    def test_round_trip(self):
        self.worker = fake("ok")
        self.assertEqual(self.worker.start(5), {"pob": "0.0-test"})
        self.assertEqual(self.worker.request("ping", {"a": 1}, 5),
                         {"method": "ping", "params": {"a": 1}})
        self.assertTrue(self.worker.alive)

    def test_a_hang_times_out_and_the_worker_is_stopped(self):
        self.worker = fake("hang")
        self.worker.start(5)
        proc = self.worker.proc
        t = time.monotonic()
        with self.assertRaises(PobError) as ctx:
            self.worker.request("compare", {}, timeout=0.5)
        self.assertEqual(ctx.exception.kind, "timeout")
        self.assertLess(time.monotonic() - t, 3.0)
        self.assertFalse(self.worker.alive)
        self.assertIsNotNone(proc.poll())
        with self.assertRaises(PobError) as ctx:
            self.worker.request("compare", {}, timeout=0.5)
        self.assertEqual(ctx.exception.kind, "closed")

    def test_a_crash_fails_the_request_with_pobs_message(self):
        self.worker = fake("crash")
        self.worker.start(5)
        with self.assertRaises(PobError) as ctx:
            self.worker.request("compare", {}, timeout=5)
        self.assertEqual(ctx.exception.kind, "crash")
        self.assertIn("exit code 7", str(ctx.exception))
        self.assertFalse(self.worker.alive)

    def test_a_lua_error_is_an_answer_and_the_worker_keeps_running(self):
        self.worker = fake("error")
        self.worker.start(5)
        with self.assertRaises(PobError) as ctx:
            self.worker.request("compare", {}, timeout=5)
        self.assertEqual(ctx.exception.kind, "lua")
        self.assertIn("attempt to index nil", str(ctx.exception))
        self.assertTrue(self.worker.alive)

    def test_start_failures(self):
        self.worker = fake("badstart")
        with self.assertRaises(PobError) as ctx:
            self.worker.start(5)
        self.assertEqual(ctx.exception.kind, "start")
        self.assertIn("lua51.dll", str(ctx.exception))
        self.worker = fake("noready")
        with self.assertRaises(PobError) as ctx:
            self.worker.start(0.5)
        self.assertEqual(ctx.exception.kind, "timeout")
        self.assertFalse(self.worker.alive)

    def test_close_ends_it_and_cancels_a_waiting_request(self):
        import threading
        self.worker = fake("hang")
        self.worker.start(5)
        proc = self.worker.proc
        errors = []

        def ask():
            try:
                self.worker.request("compare", {}, timeout=20)
            except PobError as exc:
                errors.append(exc.kind)

        thread = threading.Thread(target=ask)
        thread.start()
        time.sleep(0.3)
        self.worker.kill()
        thread.join(5)
        self.assertEqual(errors, ["closed"])
        self.assertIsNotNone(proc.poll())

    @unittest.skipUnless(sys.platform == "win32", "job objects are Windows only")
    def test_the_worker_ends_when_the_app_crashes(self):
        """A process that started a worker and then dies (os._exit, no clean-up) takes the
        worker with it: Windows kills the job when the app's handle closes."""
        code = textwrap.dedent(f"""
            import os, sys, time
            sys.path.insert(0, {str(ROOT / 'src')!r})
            from windhover.pob.client import PobWorker
            w = PobWorker(command=[sys.executable, {str(FAKE)!r}, "orphan"])
            w.start(10)
            time.sleep(0.5)
            print(w.stderr_tail[-1] if w.stderr_tail else "", flush=True)
            os._exit(9)
        """)
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             timeout=30)
        pid = int(out.stdout.strip())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and _pid_running(pid):
            time.sleep(0.1)
        self.assertFalse(_pid_running(pid), "the worker outlived the app")

    def test_the_worker_runs_the_real_interpreter(self):
        exe = Path(python_for_worker())
        self.assertTrue(exe.is_file())
        self.assertEqual(exe.name.lower(), "python.exe" if sys.platform == "win32" else exe.name.lower())
        self.assertNotIn(".venv", str(exe).lower())


class NoPathOfBuildingTests(unittest.TestCase):
    """A system without its Path of Building part (src/windhover/system)."""

    def test_the_folder_check_says_why_and_no_worker_starts(self):
        system_fakes.use(self, "path_of_building")
        self.assertIsNone(default_pob_folder())
        self.assertEqual(check_pob_folder(Path.home()), "Not available on this system yet")

    def test_the_helpers_run_without_the_process_part(self):
        system_fakes.use(self, "processes")
        worker = PobWorker(command=[sys.executable, "-c",
                                    "print('{\"ready\": true, \"a\": 1}', flush=True); input()"])
        self.addCleanup(worker.close)
        self.assertEqual(worker.start(timeout=30), {"a": 1})


def _pid_running(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    handle = k.OpenProcess(0x00100000 | 0x1000, False, pid)   # SYNCHRONIZE | QUERY_LIMITED
    if not handle:
        return False
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    alive = k.WaitForSingleObject(handle, 0) == 0x102            # WAIT_TIMEOUT
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.CloseHandle(handle)
    return alive


class BuildInfoTests(unittest.TestCase):
    def test_what_is_compared(self):
        info = BuildInfo.from_xml(SMALL_BUILD.read_text(encoding="utf-8"), name="small")
        self.assertEqual((info.level, info.class_name, info.ascendancy), (88, "Mercenary", "Witchhunter"))
        self.assertEqual(info.main_skill, "Twister")       # 2nd group, first active gem
        self.assertEqual((info.item_set, info.skill_set, info.tree, info.tree_version),
                         ("Main", "Mapping", "Endgame", "0_5"))
        self.assertEqual(info.weapon_set, 1)

    def test_the_weapon_set_of_both_pob_formats(self):
        """Path of Building 0.25.0 (2026-12-11) saves an item set's weaponSet="2" (a third
        set exists); before, useSecondWeaponSet="true". Both are read."""
        def build(attr):
            return (f'<PathOfBuilding2><Build level="1" className="Mercenary"/>'
                    f'<Items activeItemSet="1"><ItemSet id="1" title="Main" {attr}/></Items>'
                    f'</PathOfBuilding2>')
        for attr, want in (('useSecondWeaponSet="true"', 2), ('useSecondWeaponSet="false"', 1),
                           ('weaponSet="2"', 2), ('weaponSet="1"', 1), ('weaponSet="3"', 3),
                           ('weaponSet="9" useSecondWeaponSet="true"', 2), ("", 1)):
            with self.subTest(attr=attr):
                self.assertEqual(BuildInfo.from_xml(build(attr)).weapon_set, want)

    def test_a_third_weapon_set_from_pob_0_25(self):
        """v0.79.12: PoB 0.25.0 saves every slot, the third set's empty ones too; the third
        set is listed when it is the active set or holds an item."""
        from windhover.pob.builds import base_slot, gear, set_numeral, slot_weapon_set
        from windhover.pob.view import slot_label
        import xml.etree.ElementTree as ET

        def slots(weapon_set, set3_item):
            xml = (f'<PathOfBuilding2><Items activeItemSet="1">'
                   f'<Item id="1">Rarity: RARE\nProbe\nSlim Mace</Item>'
                   f'<ItemSet id="1" weaponSet="{weapon_set}">'
                   f'<Slot name="Weapon 1" itemId="1"/><Slot name="Weapon 1 Set 3" itemId="{set3_item}"/>'
                   f'<Slot name="Weapon 2 Set 3" itemId="0"/></ItemSet></Items></PathOfBuilding2>')
            return [g.slot for g in gear(ET.fromstring(xml)) if g.slot.startswith("Weapon")]
        two = ["Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap"]
        self.assertEqual(slots(1, 0), two)
        self.assertEqual(slots(3, 0), two + ["Weapon 1 Set 3", "Weapon 2 Set 3"])
        self.assertEqual(slots(1, 1), two + ["Weapon 1 Set 3", "Weapon 2 Set 3"])
        self.assertEqual([slot_weapon_set(s) for s in ("Weapon 1", "Weapon 2 Swap",
                                                       "Weapon 1 Set 3", "Helmet")],
                         [1, 2, 3, None])
        self.assertEqual([base_slot(s) for s in ("Weapon 2 Swap", "Weapon 1 Set 3", "Ring 1")],
                         ["Weapon 2", "Weapon 1", "Ring 1"])
        self.assertEqual([set_numeral(n) for n in (1, 2, 3)], ["I", "II", "III"])
        self.assertEqual(slot_label({"slot": "Weapon 2 Set 3", "set": 3}), "III · Off-hand")
        lua = (SRC / "pob" / "lua" / "bridge.lua").read_text(encoding="utf-8")
        for part in ("local function weaponSetCount()", "items.GetWeaponSetCount",
                     "return math.max(count, ownSetNumber())", "if params.allSets then",
                     "weaponSets = weaponSetCount()",
                     "(entry.slot.weaponSet == 3 and wanted[baseSlotName(name)])"):
            self.assertIn(part, lua, part)

    def test_the_bridge_serves_pob_before_and_from_0_25(self):
        """The bridge never uses the constructor form or the weapon-set flag of one PoB
        version alone: PoB 0.25.0 refuses new("Item", raw) and has no useSecondWeaponSet."""
        lua = (SRC / "pob" / "lua" / "bridge.lua").read_text(encoding="utf-8")
        for part in ('local function construct(className, ...)', 'construct("Item", raw)',
                     'construct("Tooltip")', "local function activeSet()",
                     "if set.weaponSet ~= nil then return tonumber(set.weaponSet) or 1 end",
                     "return set.useSecondWeaponSet and 2 or 1",
                     "itemSet.useSecondWeaponSet = set == 2"):
            self.assertIn(part, lua, part)
        code = "\n".join(line.split("--")[0] for line in lua.splitlines())
        self.assertEqual(code.count("useSecondWeaponSet"), 2)    # only inside the two helpers
        self.assertEqual(code.count('new("'), 0)                 # every object: construct()

    def test_age(self):
        info = BuildInfo(saved_at=1000.0)
        self.assertEqual(info.age_text(now=1000 + 300), "5 min ago")
        self.assertEqual(info.age_text(now=1000 + 5 * 3600), "5 h ago")
        self.assertEqual(info.age_text(now=1000 + 3 * 86400), "3 days ago")


class WorkingCopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.source = self.tmp / "pob" / "Builds" / "small.xml"
        self.source.parent.mkdir(parents=True)
        shutil.copy(SMALL_BUILD, self.source)
        self.folder = self.tmp / "userdata" / "pob"
        self.source_hash = hashlib.sha1(self.source.read_bytes()).hexdigest()

    def tearDown(self):
        # never written: the PoB file is exactly as it was
        self.assertEqual(hashlib.sha1(self.source.read_bytes()).hexdigest(), self.source_hash)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def xml(self):
        return self.source.read_text(encoding="utf-8")

    def test_equip_undo_reset(self):
        copy = WorkingCopy(self.folder)
        self.assertFalse(copy.has_changes)
        copy.equip(self.source, self.xml(), "Ring 1", "Rarity: RARE\nNew Loop\nGold Ring", "New Loop")
        self.assertEqual(slot_items(copy.xml())["Ring 1"], "Rarity: RARE\nNew Loop\nGold Ring")
        self.assertEqual(copy.differing_slots(), [("Ring 1", "New Loop")])
        copy.equip(self.source, self.xml(), "Ring 2", "Rarity: RARE\nOther\nRuby Ring", "Other")
        self.assertEqual([s for s, _ in copy.differing_slots()], ["Ring 1", "Ring 2"])
        # persisted: a new instance (the next app start) sees the same
        again = WorkingCopy(self.folder)
        self.assertEqual([s for s, _ in again.differing_slots()], ["Ring 1", "Ring 2"])
        self.assertEqual(again.undo().slot, "Ring 2")
        self.assertEqual(again.differing_slots(), [("Ring 1", "New Loop")])
        again.reset()
        self.assertFalse(again.has_changes)
        self.assertFalse((self.folder / "working.json").exists())
        self.assertFalse(WorkingCopy(self.folder).has_changes)

    def test_a_two_hander_empties_the_off_hand(self):
        copy = WorkingCopy(self.folder)
        copy.equip(self.source, self.xml(), "Weapon 1", "Rarity: RARE\nBig\nCrude Bow", "Big",
                   cleared=["Weapon 2"])
        slots = slot_items(copy.xml())
        self.assertNotIn("Weapon 2", slots)
        self.assertIn("Crude Bow", slots["Weapon 1"])
        self.assertEqual(sorted(s for s, _ in copy.differing_slots()), ["Weapon 1", "Weapon 2"])

    def test_a_newer_pob_file_is_noticed_and_can_be_kept(self):
        copy = WorkingCopy(self.folder)
        self.assertFalse(copy.source_changed(self.source))      # no changes: nothing to ask
        copy.equip(self.source, self.xml(), "Ring 1", "Rarity: RARE\nA\nGold Ring", "A")
        self.assertFalse(copy.source_changed(self.source))
        later = time.time() + 60
        os.utime(self.source, (later, later))                    # saved again in PoB
        self.assertTrue(copy.source_changed(self.source))
        copy.keep(self.source)
        self.assertFalse(copy.source_changed(self.source))
        self.assertTrue(copy.has_changes)
        self.source_hash = hashlib.sha1(self.source.read_bytes()).hexdigest()

    def test_it_only_writes_inside_its_folder(self):
        with self.assertRaises(PermissionError):
            build_file._check_target(self.source, self.folder)
        copy = WorkingCopy(self.folder)
        copy.equip(self.source, self.xml(), "Ring 1", "Rarity: RARE\nA\nGold Ring", "A")
        written = {p.relative_to(self.tmp) for p in self.tmp.rglob("*") if p.is_file()}
        self.assertEqual(written, {Path("pob/Builds/small.xml"), Path("userdata/pob/working.json")})

    def test_each_build_has_its_own_copy(self):
        other = self.source.with_name("other.xml")
        shutil.copy(SMALL_BUILD, other)
        mine = WorkingCopy(self.folder, self.source)
        mine.equip(self.source, self.xml(), "Ring 1", "Rarity: RARE\nA\nGold Ring", "A")
        theirs = WorkingCopy(self.folder, other)
        self.assertFalse(theirs.has_changes)
        self.assertNotEqual(mine.path, theirs.path)
        self.assertEqual(mine.path.parent, self.folder / "working")
        theirs.equip(other, other.read_text(encoding="utf-8"), "Ring 2",
                     "Rarity: RARE\nB\nRuby Ring", "B")
        self.assertEqual(WorkingCopy(self.folder, self.source).differing_slots(), [("Ring 1", "A")])
        self.assertEqual(WorkingCopy(self.folder, other).differing_slots(), [("Ring 2", "B")])
        # the same file under another spelling of its path is the same build
        spelled = Path(str(self.source).upper()) if os.name == "nt" else self.source
        self.assertEqual(WorkingCopy(self.folder, spelled).path, mine.path)

    def test_the_old_single_file_is_taken_over_by_its_build_only(self):
        old = WorkingCopy(self.folder)            # as written by v0.28.0 to v0.31
        old.equip(self.source, self.xml(), "Ring 1", "Rarity: RARE\nA\nGold Ring", "A")
        self.assertTrue(old.legacy_path.is_file())
        other = self.source.with_name("other.xml")
        shutil.copy(SMALL_BUILD, other)
        self.assertFalse(WorkingCopy(self.folder, other).has_changes)   # not its copy
        self.assertTrue(old.legacy_path.is_file())
        mine = WorkingCopy(self.folder, self.source)
        self.assertEqual(mine.differing_slots(), [("Ring 1", "A")])     # taken over
        mine.equip(self.source, self.xml(), "Ring 2", "Rarity: RARE\nB\nRuby Ring", "B")
        self.assertFalse(old.legacy_path.exists())                      # moved on the save
        self.assertEqual([s for s, _ in WorkingCopy(self.folder, self.source).differing_slots()],
                         ["Ring 1", "Ring 2"])

    def test_undo_slot(self):
        copy = WorkingCopy(self.folder, self.source)
        copy.equip(self.source, self.xml(), "Ring 1", "Rarity: RARE\nA\nGold Ring", "A")
        copy.equip(self.source, self.xml(), "Weapon 1", "Rarity: RARE\nBig\nCrude Bow", "Big",
                   cleared=["Weapon 2"])
        copy.equip(self.source, self.xml(), "Ring 1", "Rarity: RARE\nC\nGold Ring", "C")
        self.assertEqual([c.slot for c in copy.touching("Weapon 2")], ["Weapon 1"])
        copy.undo_slot("Ring 1")                     # both changes of Ring 1, nothing else
        self.assertEqual(sorted(s for s, _ in copy.differing_slots()), ["Weapon 1", "Weapon 2"])
        copy.undo_slot("Weapon 2")                   # the bow that emptied it goes too
        self.assertFalse(copy.has_changes)
        self.assertFalse(copy.path.exists())

    def test_changes_go_into_the_chosen_item_set(self):
        source = self.source.with_name("page.xml")
        shutil.copy(PAGE_BUILD, source)
        text = source.read_text(encoding="utf-8")
        copy = WorkingCopy(self.folder, source)
        copy.equip(source, text, "Ring 1", "Rarity: RARE\nA\nGold Ring", "A")
        swap = {"item_set": "2"}
        self.assertIn("Other Loop", slot_items(build_file.apply_changes(
            __import__("windhover.pob.builds", fromlist=["x"]).apply_sets(text, swap), []))["Ring 1"])
        self.assertEqual(slot_items(copy.xml(swap))["Ring 1"], "Rarity: RARE\nA\nGold Ring")
        self.assertEqual(copy.differing_slots(swap), [("Ring 1", "A")])

    def test_apply_changes_keeps_the_rest_of_the_build(self):
        out = apply_changes(self.xml(), [build_file.Change("Ring 1", "A", "Rarity: RARE\nA\nGold Ring")])
        info = BuildInfo.from_xml(out)
        self.assertEqual((info.level, info.main_skill, info.tree), (88, "Twister", "Endgame"))
        self.assertEqual(slot_items(out)["Weapon 2"].splitlines()[1], "Test Ward")


class BuildsFolderTests(unittest.TestCase):
    """pob/builds.py: the Build page's list, overview, sets and gear, read from files only."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def put(self, name, data, age=0.0):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        when = time.time() - age
        os.utime(path, (when, when))
        return path

    def test_scan_lists_poe2_builds_newest_first_with_problems(self):
        from windhover.pob.builds import scan_builds
        self.put("Old.xml", SMALL_BUILD.read_bytes(), age=1000)
        self.put("Sub/Deeper/New.xml", PAGE_BUILD.read_bytes(), age=10)
        self.put("Broken.xml", "<PathOfBuilding2><Build", age=500)
        self.put("Empty.xml", "", age=600)
        self.put("PoE1.xml", "<PathOfBuilding><Build/></PathOfBuilding>", age=700)
        self.put("Html.xml", "<html/>", age=800)
        self.put("readme.txt", "no")
        entries = scan_builds(self.tmp)
        self.assertEqual([e.title for e in entries],
                         ["Sub / Deeper / New", "Broken", "Empty", "PoE1", "Html", "Old"])
        new = entries[0]
        self.assertEqual((new.name, new.folder, new.class_name, new.ascendancy, new.level, new.who),
                         ("New", "Sub / Deeper", "Witch", "Infernalist", 92, "Infernalist"))
        problems = {e.name: e.problem for e in entries}
        self.assertIn("damaged", problems["Broken"])
        self.assertIn("empty", problems["Empty"])
        self.assertIn("PoE1", problems["PoE1"])
        self.assertIn("isn't a Path of Building build", problems["Html"])
        self.assertEqual(problems["Old"], "")
        self.assertEqual(scan_builds(self.tmp / "missing"), [])

    def test_details_overview_sets_and_gear(self):
        from windhover.pob.builds import read_details
        details = read_details(PAGE_BUILD)
        self.assertEqual(details.dps(), 1915074.4)
        self.assertEqual((details.stat("Life"), details.stat("ChaosResist")), (2079.0, 12.0))
        self.assertEqual([c.title for c in details.item_sets], ["Main", "Swap"])
        self.assertEqual([c.title for c in details.trees], ["Endgame (tree 0.5)", "Bossing (tree 0.5)"])
        self.assertEqual(details.sets, details.file_sets)
        self.assertFalse(details.other_sets)
        gear = {g.slot: g for g in details.gear}
        self.assertEqual(details.gear[0].label, "Weapon I · main hand")
        self.assertTrue(gear["Weapon 1 Swap"].empty)
        self.assertEqual((gear["Belt"].name, gear["Belt"].rarity), ("Headhunter", "Unique"))
        self.assertEqual((gear["Weapon 1"].name, gear["Weapon 1"].rarity),
                         ("Hale Wand of the Ember", "Magic"))
        jewel = gear["Jewel 61834"]
        self.assertTrue(jewel.socket)
        self.assertEqual((jewel.label, jewel.name, jewel.base),
                         ("Jewel 1", "Rapture Shine", "Time-Lost Emerald"))
        self.assertNotIn("Jewel 26725", gear)          # an empty socket not allocated
        self.assertEqual(gear["Ring 1"].text,
                         "Doom Loop\nAmethyst Ring\nRequires level 40\n+30 to maximum Life")
        other = read_details(PAGE_BUILD, {"item_set": "2", "spec": "2"})
        self.assertTrue(other.other_sets)
        self.assertEqual({g.slot: g.name for g in other.gear}["Ring 1"], "Other Loop")
        self.assertFalse(any(g.socket for g in other.gear))   # the other tree has no jewels
        self.assertEqual(other.stat("Life"), 2079.0)         # the numbers stay the file's

    def test_apply_sets_never_touches_what_it_doesnt_change(self):
        from windhover.pob.builds import apply_sets
        text = PAGE_BUILD.read_text(encoding="utf-8")
        self.assertIs(apply_sets(text, None), text)
        self.assertIs(apply_sets(text, {"item_set": "1", "skill_set": "1", "spec": "1"}), text)
        self.assertIs(apply_sets(text, {"item_set": "9", "spec": "7"}), text)   # unknown ids
        self.assertIn('activeItemSet="2"', apply_sets(text, {"item_set": "2"}))

    def test_bad_files_raise_a_plain_message(self):
        from windhover.pob.builds import BuildFileError, check_build_file, read_details
        for name, data, words in (("a.xml", "", "empty"), ("b.xml", "<PathOfBuilding2>", "cut off"),
                                  ("c.xml", "<PathOfBuilding/>", "PoE1"),
                                  ("d.xml", b"\xff\xfe<x", "damaged")):
            with self.subTest(name):
                path = self.put(name, data)
                self.assertIn(words, check_build_file(path))
                with self.assertRaises(BuildFileError) as caught:
                    read_details(path)
                self.assertIn(words, str(caught.exception))
        self.assertTrue(check_build_file(self.tmp / "gone.xml"))   # a missing file: said so

    def test_item_tooltip_drops_pobs_bookkeeping(self):
        from windhover.pob.builds import item_names, item_tooltip
        raw = ("Rarity: RARE\nDoom Loop\nAmethyst Ring\nUnique ID: 01ab\nItem Level: 80\n"
               "LevelReq: 0\nImplicits: 1\n{tags:life}{range:0.5}+30 to maximum Life\n"
               "{crafted}+10% to Fire Resistance")
        self.assertEqual(item_names(raw), ("Doom Loop", "Amethyst Ring", "Rare"))
        text = item_tooltip(raw)
        self.assertNotIn("Unique ID", text)
        self.assertNotIn("Implicits", text)
        self.assertNotIn("{", text)
        self.assertNotIn("Requires level 0", text)
        self.assertIn("+30 to maximum Life", text)
        self.assertEqual(item_names("Rarity: MAGIC\nHale Wand of the Ember"),
                         ("Hale Wand of the Ember", "", "Magic"))


class VerdictTests(unittest.TestCase):
    """v0.43.0: "No upgrade" when every reliable slot is worse in the chosen ranking,
    "Mirrorworthy" when the best slot is better in DPS, EHP, life and ES with no warning."""

    def slot(self, name, dps=(100, 100), ehp=(1000, 1000), life=(500, 500), es=(200, 200),
             warnings=(), unreliable=""):
        from windhover.pob.view import DpsChange, SlotResult
        return SlotResult(slot=name, label=name, dps=DpsChange(before=dps[0], after=dps[1]),
                          before={"TotalEHP": ehp[0], "Life": life[0], "EnergyShield": es[0]},
                          after={"TotalEHP": ehp[1], "Life": life[1], "EnergyShield": es[1]},
                          warnings=list(warnings), unreliable=unreliable)

    def verdict(self, *slots, mode="balanced"):
        from windhover.pob.view import CompareResult, rank, verdict
        result = CompareResult("ok", slots=list(slots))
        rank(result, mode)
        return verdict(result)[0]

    def test_no_upgrade_only_when_every_slot_is_worse(self):
        worse = self.slot("Ring 1", dps=(100, 95))
        also = self.slot("Ring 2", ehp=(1000, 980))
        self.assertEqual(self.verdict(worse, also), "No upgrade")
        self.assertEqual(self.verdict(worse, self.slot("Ring 3")), "")        # one unchanged
        self.assertEqual(self.verdict(worse, self.slot("Ring 3", dps=(100, 101))), "")
        # by the chosen ranking: worse DPS but better EHP is no upgrade by DPS only
        mixed = self.slot("Ring 1", dps=(100, 90), ehp=(1000, 1100))
        self.assertEqual(self.verdict(mixed, mode="dps"), "No upgrade")
        self.assertEqual(self.verdict(mixed, mode="ehp"), "")
        # v0.44.5 (the maintainer's wish): an unmet requirement never makes "No upgrade" by itself;
        # only the numbers do
        self.assertEqual(self.verdict(self.slot("Ring 1", warnings=["Needs 20 more Strength"])),
                         "")
        self.assertEqual(self.verdict(self.slot("Ring 1", dps=(100, 110),
                                                warnings=["Needs 5 more Dexterity"])), "")
        self.assertEqual(self.verdict(self.slot("Ring 1", dps=(100, 90),
                                                warnings=["Needs 5 more Dexterity"])),
                         "No upgrade")
        # a slot PoB can't compare reliably decides nothing
        self.assertEqual(self.verdict(self.slot("Jewel 1", unreliable="radius")), "")

    def note(self, *slots, mode="balanced"):
        from windhover.pob.view import CompareResult, rank, verdict
        result = CompareResult("ok", slots=list(slots))
        rank(result, mode)
        return verdict(result)[1]

    def test_the_no_upgrade_note_matches_the_numbers(self):
        """v0.46.1 (the maintainer's screenshot): a quiver that lost EHP but left DPS alone said
        "Every slot is worse by DPS and EHP"."""
        quiver = [self.slot("Weapon 2", ehp=(1000, 966)),
                  self.slot("Weapon 2 Swap", ehp=(1000, 970))]
        self.assertEqual(self.verdict(*quiver), "No upgrade")
        self.assertEqual(self.note(*quiver),
                         "DPS doesn't change; EHP drops in every slot.")
        self.assertEqual(self.note(self.slot("Ring 1", dps=(100, 90), ehp=(1000, 990))),
                         "DPS drops; EHP drops.")
        jewels = [self.slot("Jewel 1", dps=(100, 94)),
                  self.slot("Jewel 2", dps=(100, 93), ehp=(1000, 978))]
        self.assertEqual(self.note(*jewels),
                         "DPS drops in every slot; EHP drops or stays the same.")
        mixed = [self.slot("Ring 1", dps=(100, 90), ehp=(1000, 1020)),
                 self.slot("Ring 2", dps=(100, 92))]
        self.assertEqual(self.note(*mixed),
                         "DPS drops in every slot; EHP rises in some slots.")
        # by EHP: EHP first
        self.assertEqual(self.note(self.slot("Ring 1", ehp=(1000, 900)), mode="ehp"),
                         "EHP drops; DPS doesn't change.")

    def test_an_item_not_wearable_yet_shows_its_gain_with_the_warning(self):
        """v0.44.5: the slot's colour comes from the numbers; the unmet requirement is a
        warning ("Needs 5 more Dexterity"), the ranking still puts such a slot after one the
        build can wear."""
        from windhover.pob.view import CompareResult, rank, slot_tone, slot_warnings
        gain = self.slot("Ring 1", dps=(100, 110), warnings=["Needs 5 more Dexterity"])
        self.assertEqual(slot_tone(gain), "")   # not ranked yet: no numbers
        result = CompareResult("ok", slots=[gain, self.slot("Ring 2", dps=(100, 104))])
        rank(result, "balanced")
        self.assertEqual(slot_tone(gain), "good")
        self.assertEqual(slot_warnings(gain), ["Needs 5 more Dexterity"])
        self.assertEqual(result.best.slot, "Ring 2")   # the ranking keeps the penalty
        self.assertGreater(gain.numbers, gain.score)

    def test_mirrorworthy_needs_all_four_and_no_warning(self):
        great = dict(dps=(100, 110), ehp=(1000, 1100), life=(500, 520), es=(200, 230))
        self.assertEqual(self.verdict(self.slot("Ring 1", **great)), "Mirrorworthy")
        for key in ("dps", "ehp", "life", "es"):
            flat = dict(great, **{key: (great[key][0], great[key][0])})
            self.assertEqual(self.verdict(self.slot("Ring 1", **flat)), "", key)
        # an unmet requirement: never "Mirrorworthy" (a warning), never "No upgrade" either
        self.assertNotEqual(self.verdict(self.slot("Ring 1", warnings=["Int 90 (have 80)"],
                                                   **great)), "Mirrorworthy")
        # a build without energy shield: the item must still add some
        self.assertEqual(self.verdict(self.slot("Ring 1", **dict(great, es=(0, 40)))),
                         "Mirrorworthy")
        self.assertEqual(self.verdict(self.slot("Ring 1", **dict(great, es=(0, 0)))), "")


class ViewTests(unittest.TestCase):
    """The view of the bridge's answer: PoB's own lines, groups, tiles, warnings, ranking."""
    BASE = {"CombinedDPS": 1000.0, "Life": 2000, "EnergyShield": 0, "Mana": 500,
            "TotalEHP": 10000.0, "FireResist": 75, "FireResistOverCap": 10, "MissingFireResist": 0,
            "ColdResist": 75, "ColdResistOverCap": 0, "MissingColdResist": 0,
            "LightningResist": 70, "LightningResistOverCap": 0, "MissingLightningResist": 5,
            "ChaosResist": 20, "ChaosResistOverCap": 0, "MissingChaosResist": 55,
            "Str": 100, "Dex": 100, "Int": 100, "ReqStr": 50, "ReqDex": 50, "ReqInt": 50}
    LINES = {  # PoB's label, format, percentage shown, lower is better
        "CombinedDPS": ("Combined DPS", ".1f", True), "Life": ("Total Life", "d", True),
        "EnergyShield": ("Energy Shield", "d", True), "Mana": ("Total Mana", "d", True),
        "TotalEHP": ("Effective Hit Pool", "d", True),
        "LifeRegenRecovery": ("Life Regen", ".1f", False),
        "FireResist": ("Fire Resistance", "d%%", False),
        "FireResistOverCap": ("Fire Res. Over Max", "d%%", False),
        "ColdResist": ("Cold Resistance", "d%%", False),
        "ColdResistOverCap": ("Cold Res. Over Max", "d%%", False),
        "LightningResist": ("Lightning Resistance", "d%%", False),
        "LightningResistOverCap": ("Lightning Res. Over Max", "d%%", False),
        "ReqStr": ("Strength Required", "d", False), "Str": ("Strength", "d", False)}

    def raw(self, *results, **extra):
        out = {"known": True, "name": "Test Loop", "base": "Gold Ring", "base_metrics": self.BASE,
               "results": list(results), "unsupported": extra.pop("unsupported", []),
               "levelReq": extra.pop("levelReq", 0), "characterLevel": 90, "dps_skill": "Twister"}
        out.update(extra)
        return out

    def slot(self, name, **changes):
        after = dict(self.BASE, **changes)
        stats = []
        for order, (key, (label, fmt, pct)) in enumerate(self.LINES.items()):
            b, a = self.BASE.get(key, 0), after.get(key, 0)
            if b != a:
                stats.append({"stat": key, "label": label, "fmt": fmt, "compPercent": pct,
                              "lowerIsBetter": key.startswith("Req"), "before": str(b),
                              "after": str(a), "order": order})
        return {"slot": name, "replaces": {"name": "Old " + name}, "metrics": after,
                "stats": stats, "dps": {"stat": "CombinedDPS", "before": self.BASE["CombinedDPS"],
                                        "after": after["CombinedDPS"]}}

    def staff(self, set2_weapons=0, main_in_set2=True, full=False, extra_bases=True):
        """The user's case of 2026-12-17 (a staff, Essence Drain played with weapon set I):
        the compared staff is −52.9 % DPS in set I and +128.9 % in set II, whose "before"
        holds no weapon (or where Essence Drain isn't used)."""
        set1 = dict(self.slot("Weapon 1", CombinedDPS=471.0, Life=2010), set=1, base="1")
        set2 = dict(self.slot("Weapon 1 Swap", CombinedDPS=2289.0, Life=2010), set=2, base="2")
        set2["replaces"] = {"name": "Old staff"} if set2_weapons else None
        bases = {"1": {"metrics": self.BASE, "mainUsed": True, "weapons": 1,
                       "skill": "Essence Drain"},
                 "2": {"metrics": self.BASE, "mainUsed": main_in_set2, "weapons": set2_weapons,
                       "skill": "Essence Drain"}}
        if not extra_bases:   # an answer from before 1.0.2.12
            bases = {k: {"metrics": v["metrics"]} for k, v in bases.items()}
        from windhover.pob import view
        return view.from_raw(self.raw(set1, set2, base="Ashen Staff", bases=bases, active_set=1,
                                      dps_skill="Essence Drain",
                                      dps_mode="full" if full else "main"))

    def test_an_empty_weapon_set_shows_no_dps_and_never_gets_the_star(self):
        """1.0.2.12, the user's build: set II is empty in Path of Building, so its +128.9 %
        is the staff against no weapon at all: DPS "—" with the reason, no ★."""
        from windhover.pob import view
        result = self.staff()
        by_set = {s.weapon_set: s for s in result.slots}
        off = by_set[2]
        self.assertEqual(off.dps_off, "Weapon set II is empty in your Path of Building build: "
                                      "Essence Drain is played with set I")
        self.assertIs(result.best, by_set[1])               # the ★: set I, though worse
        self.assertEqual(result.slots[0], by_set[1])
        dps, ehp, life, _es = view.tiles(off, result)
        self.assertEqual((dps.caption, dps.value, dps.tone, dps.tip),
                         ("DPS", "—", "", off.dps_off))
        self.assertEqual((life.value, life.tone), ("+10", "good"))   # defences stay
        self.assertEqual(view.headline(off), "no DPS · set II is empty")   # 1.0.2.13
        self.assertEqual(view.headline(by_set[1]), "−52.9 % DPS")
        self.assertIsNone(off.pct_of("dps"))
        self.assertEqual(view.verdict(result)[0], view.NO_UPGRADE)   # only set I counts
        self.assertEqual(view.summary_line(off), "DPS doesn't apply, +10 life")
        groups = {r.group for r in view.rows_for(off)}   # no offence lines of the unused skill
        self.assertNotIn("offence", groups)
        self.assertIn("defence", groups)
        self.assertIn("offence", {r.group for r in view.rows_for(by_set[1])})

    def test_a_set_the_main_skill_isnt_used_with_shows_no_dps(self):
        """1.0.2.12: as in the game, set II holds a staff but Essence Drain's group is
        switched off for it in Path of Building (only curses there)."""
        from windhover.pob import view
        result = self.staff(set2_weapons=1, main_in_set2=False)
        off = next(s for s in result.slots if s.weapon_set == 2)
        self.assertEqual(off.dps_off, "Essence Drain isn't used with this weapon set")
        self.assertEqual(view.headline(off), "no DPS · skill not used here")   # 1.0.2.13
        self.assertEqual(result.best.weapon_set, 1)
        self.assertEqual(view.tiles(off, result)[0].value, "—")
        for mode in ("balanced", "dps", "ehp"):
            view.rank(result, mode)
            self.assertEqual(result.best.weapon_set, 1, mode)

    def test_weapon_sets_that_apply_rank_as_before(self):
        from windhover.pob import view
        result = self.staff(set2_weapons=1)                  # used with both, both hold one
        self.assertEqual([s.dps_off for s in result.slots], ["", ""])
        self.assertEqual(result.best.weapon_set, 2)          # +128.9 %: the ★ as before
        self.assertEqual(self.staff(extra_bases=False).best.weapon_set, 2)   # older answer
        # Full DPS isn't one skill: only the empty set counts
        full = self.staff(set2_weapons=1, main_in_set2=False, full=True)
        self.assertEqual([s.dps_off for s in full.slots], ["", ""])

    def test_rune_lines_pob_dropped_are_not_counted_instead_of_lost(self):
        """1.0.0.33: PoB 0.26.0 rebuilds rune lines from its own data and drops a rune it
        can't trace; such lines join "Not counted by PoB". A line PoB kept with another value
        or joined is not listed; lines PoB marked itself come first, never twice."""
        from windhover.pob.view import dropped_rune_lines
        sent = ("Rarity: Unique\nSacrosanctum\nCorvus Mantle\n--------\n"
                "5% of Damage taken bypasses Energy Shield (rune)\n"
                "Idols socketed in this item gain the benefits of their Bonded modifiers (rune)\n"
                "Bonded: +5% to Quality of all Skills (rune)\n"
                "Bonded: +12% to Lightning Resistance (rune)\n"
                "+24% to Fire Resistance (rune)\n--------\n+22 to Strength\n")
        lines = [{"kind": "rune", "text": "5% of Damage taken bypasses Energy Shield"},
                 {"kind": "rune", "text": "Bonded: +12% to Lightning Resistance"},
                 {"kind": "rune", "text": "+12% to Fire Resistance"},   # another value: kept
                 {"kind": "explicit", "text": "Bonded: +5% to Quality of all Skills"}]
        dropped = ["Idols socketed in this item gain the benefits of their Bonded modifiers",
                   "Bonded: +5% to Quality of all Skills"]
        self.assertEqual(dropped_rune_lines(sent, lines), dropped)
        res = from_raw(self.raw(self.slot("Ring 1", Life=1880), lines=lines,
                                unsupported=["Bonded: +5% to Quality of all Skills"]), sent=sent)
        self.assertEqual(res.not_counted, ["Bonded: +5% to Quality of all Skills",
                                           dropped[0]])
        self.assertEqual(from_raw(self.raw(self.slot("Ring 1", Life=1880), lines=lines)
                                  ).not_counted, [])   # nothing sent: as before

    def test_only_changes_best_slot_first_and_the_summary(self):
        res = from_raw(self.raw(self.slot("Ring 1", CombinedDPS=990.0, Life=1880),
                                self.slot("Ring 2", CombinedDPS=1040.0, Life=1880, TotalEHP=9500.0)))
        self.assertEqual([s.slot for s in res.slots], ["Ring 2", "Ring 1"])
        best = res.best
        self.assertEqual(sorted(c.key for c in best.changes), ["CombinedDPS", "Life", "TotalEHP"])
        self.assertEqual(summary_line(best), "+4.0 % DPS, −5.0 % EHP, −120 life")
        self.assertEqual(best.replaces, "Old Ring 2")

    def test_lines_are_written_as_pob_writes_them(self):
        """The bridge's numbers in PoB's own format, as its tooltip writes them."""
        change = StatChange("TotalEHP", "Effective Hit Pool", 51000.0, 46923.0, "d",
                            comp_percent=True)
        self.assertEqual(change.pob_text(), "-4,077 Effective Hit Pool (-8.0%)")
        regen = StatChange("LifeRegenRecovery", "Life Regen", 10.0, 22.3, ".1f")
        self.assertEqual(regen.pob_text(), "+12.3 Life Regen")
        res = StatChange("ColdResistOverCap", "Cold Res. Over Max", 0, 18, "d%%")
        self.assertEqual(res.pob_text(), "+18% Cold Res. Over Max")

    def test_a_change_takes_the_short_format_of_its_values(self):
        """1.0.2.13, the user's report: "1.00M → 471.0k   −529,000.0   −52.9 %". A row whose
        values are shown short shows its change short too; small rows keep PoB's decimals."""
        def row(change):
            return next(r for r in rows_for(type("S", (), {"changes": [change]})()))
        dps = StatChange("CombinedDPS", "Combined DPS", 1_000_000.0, 471_000.0, ".1f",
                         comp_percent=True)
        self.assertEqual((row(dps).values, row(dps).delta, row(dps).pct),
                         ("1.00M → 471.0k", "−529.0k", "−52.9 %"))
        up = StatChange("CombinedDPS", "Combined DPS", 300_000.0, 1_500_000.0, ".1f")
        self.assertEqual(up.short_delta_text(), "+1.20M")
        near = StatChange("CombinedDPS", "Combined DPS", 1_000_000.0, 999_160.0, ".1f")
        self.assertEqual(near.short_delta_text(), "−840")
        self.assertEqual(StatChange("Life", "Total Life", 2079, 1959).short_delta_text(),
                         "−120")
        regen = StatChange("LifeRegenRecovery", "Life Regen", 10.0, 22.3, ".1f")
        self.assertEqual(row(regen).delta, "+12.3")            # small: PoB's decimals
        from windhover.pob import view
        self.assertEqual((view.signed_amount(152_300), view.signed_amount(-1_234),
                          view.signed_amount(-2_500_000)), ("+152.3k", "−1,234", "−2.50M"))

    def test_rows_are_grouped_biggest_first_and_small_ones_go_under_more(self):
        res = from_raw(self.raw(self.slot("Ring 1", Life=2100, TotalEHP=12000.0,
                                          LifeRegenRecovery=3.0, Str=110)))
        rows = rows_for(res.best)
        groups = [r.group for r in rows]
        self.assertEqual(groups, sorted(groups, key=["offence", "minion", "defence",
                                                     "resistances", "attributes",
                                                     "other"].index))
        defence = [r.label for r in rows if r.group == "defence" and not r.minor]
        self.assertEqual(defence, ["Effective Hit Pool", "Total Life"])   # +20 % before +5 %
        self.assertIn("Life Regen", [r.label for r in rows if r.minor])
        self.assertEqual([r.label for r in rows if r.group == "attributes"], ["Strength"])

    def test_requirements_are_a_warning_not_a_row(self):
        res = from_raw(self.raw(self.slot("Ring 1", ReqStr=130), levelReq=95))
        self.assertEqual(res.best.warnings, ["Needs 30 more Strength"])
        self.assertNotIn("Strength Required", [r.label for r in rows_for(res.best)])
        self.assertEqual(res.level_warning, "Requires level 95; the build is level 90")

    def test_resistances_with_cap(self):
        res = from_raw(self.raw(self.slot("Ring 1", LightningResist=75, MissingLightningResist=0,
                                          LightningResistOverCap=3, FireResistOverCap=2,
                                          ColdResist=70, MissingColdResist=5)))
        rows = {r.label: r for r in rows_for(res.best)}
        self.assertEqual((rows["Lightning"].values, rows["Lightning"].delta), ("70% → 75%", "+5%"))
        self.assertEqual((rows["Fire"].values, rows["Fire"].delta),
                         ("+10% → +2% over cap", "−8%"))
        self.assertEqual(rows["Cold"].delta, "−5%")
        self.assertEqual(slot_warnings(res.best), ["Cold resistance 5 % below cap"])

    def test_resistances_below_cap_share_a_line_and_count_against_the_slot(self):
        """The Rapture Knuckle case: Rings 1 and 2 drop three resistances below cap."""
        drop = dict(FireResist=21, MissingFireResist=54, ColdResist=21, MissingColdResist=54,
                    LightningResist=21, MissingLightningResist=54, CombinedDPS=1100.0)
        res = from_raw(self.raw(self.slot("Ring 1", **drop),
                                self.slot("Ring 3", CombinedDPS=1010.0)))
        self.assertEqual(res.best.slot, "Ring 3")   # +10 % DPS doesn't outweigh the cap
        ring1 = res.slots[1]
        self.assertEqual(resist_warning_texts(ring1.resist_warnings),
                         ["Fire, cold and lightning resistance 54 % below cap"])
        self.assertLess(ring1.score, 0)

    def test_tiles_and_headline(self):
        res = from_raw(self.raw(self.slot("Ring 1", CombinedDPS=1100.0, TotalEHP=6838.0,
                                          Life=2091, EnergyShield=0)))
        dps, ehp, life, es = tiles(res.best, res)
        self.assertEqual((dps.value, dps.tone, dps.note), ("+10.0 %", "good", "Twister"))
        self.assertEqual((ehp.value, ehp.tone), ("−31.6 %", "bad"))
        self.assertEqual((life.value, life.tone), ("+91", "good"))
        self.assertEqual((es.value, es.tone), ("—", ""))
        self.assertEqual(headline(res.best, "balanced"), "−31.6 % EHP")
        self.assertEqual(headline(res.best, "dps"), "+10.0 % DPS")

    def test_ranking_rules(self):
        offence = self.slot("Ring 1", CombinedDPS=1100.0, TotalEHP=9000.0)   # +10 % DPS, −10 % EHP
        defence = self.slot("Ring 2", CombinedDPS=980.0, TotalEHP=12000.0)   # −2 % DPS, +20 % EHP
        for mode, best in (("balanced", "Ring 2"), ("dps", "Ring 1"), ("ehp", "Ring 2")):
            res = from_raw(self.raw(offence, defence), mode=mode)
            self.assertEqual(res.best.slot, best, mode)
        unmet = self.slot("Ring 1", CombinedDPS=1500.0, ReqStr=130)
        res = from_raw(self.raw(unmet, self.slot("Ring 2", CombinedDPS=1001.0)), mode="dps")
        self.assertEqual(res.best.slot, "Ring 2")   # an unmet requirement counts clearly
        res = from_raw(self.raw(offence, defence), mode="dps")
        rank(res, "ehp")
        self.assertEqual(res.best.slot, "Ring 2")

    def test_special_jewels_are_never_best(self):
        normal = dict(self.slot("Jewel 1", TotalEHP=10100.0), socket=True,
                      replaces={"name": "Rapture Shine, Emerald",
                                "jewel": {"unique": False, "reasons": []}})
        timeless = dict(self.slot("Jewel 2", TotalEHP=20000.0, CombinedDPS=2000.0), socket=True,
                        replaces={"name": "Heroic Tragedy, Timeless Jewel",
                                  "jewel": {"unique": True, "reasons": ["timeless"]}})
        unique = dict(self.slot("Jewel 3", TotalEHP=10050.0), socket=True,
                      replaces={"name": "Heart of the Well, Diamond",
                                "jewel": {"unique": True, "reasons": []}})
        res = from_raw(self.raw(timeless, normal, unique))
        self.assertEqual(res.best.slot, "Jewel 1")
        self.assertEqual(res.slots[-1].slot, "Jewel 2")
        self.assertIn("can't be compared reliably", res.slots[-1].unreliable)
        normal_group, special = jewel_groups(res)
        self.assertEqual([s.slot for s in normal_group], ["Jewel 1"])
        self.assertEqual([s.slot for s in special], ["Jewel 3", "Jewel 2"])
        # a special jewel compared itself: no socket is reliable, none is best
        res = from_raw(self.raw(normal, jewel={"unique": True, "reasons": ["allocates"]}))
        self.assertIsNone(res.best)

    def jewel(self, name, jewel_name, base, radius=False, **changes):
        return dict(self.slot(name, **changes), socket=True,
                    replaces={"name": f"{jewel_name}, {base}", "base": base,
                              "jewel": {"unique": False, "radius": radius, "reasons": []}})

    def test_a_radius_jewel_may_be_best_with_a_note(self):
        """Part 2 of 2026-12-08: the maintainer's case: Rapture Shine (Time-Lost Emerald) +1.1 %
        EHP, the best plain socket −0.8 %: Rapture Shine stays best, with the note."""
        res = from_raw(self.raw(
            self.jewel("Jewel 1", "Plague Dream", "Diamond", TotalEHP=9920.0),
            self.jewel("Jewel 2", "Rapture Shine", "Time-Lost Emerald", radius=True,
                       TotalEHP=10110.0)))
        best = res.best
        self.assertEqual(best.slot, "Jewel 2")
        self.assertEqual(jewel_base(best), "Time-Lost Emerald")
        self.assertEqual(radius_note(best), "Replaces a Time-Lost jewel: check its radius bonuses")
        self.assertEqual(radius_note(res.slots[1]), "")
        # another radius jewel (not Time-Lost) says so in general words
        other = from_raw(self.raw(self.jewel("Jewel 3", "Some Ring", "Ruby", radius=True,
                                             TotalEHP=10100.0))).best
        self.assertEqual(radius_note(other), "Replaces a radius jewel: check its radius bonuses")

    def test_a_plain_jewel_within_one_percent_is_suggested_instead(self):
        res = from_raw(self.raw(
            self.jewel("Jewel 1", "Plague Dream", "Diamond", TotalEHP=10030.0),      # +0.3 %
            self.jewel("Jewel 2", "Rapture Shine", "Time-Lost Emerald", radius=True,
                       TotalEHP=10110.0)))                                           # +1.1 %
        self.assertEqual(res.best.slot, "Jewel 1")
        self.assertEqual(res.slots[1].slot, "Jewel 2")
        # by DPS the margin is on DPS: 2 % ahead in DPS keeps the radius jewel best
        res = from_raw(self.raw(
            self.jewel("Jewel 1", "Plague Dream", "Diamond", TotalEHP=10030.0),
            self.jewel("Jewel 2", "Rapture Shine", "Time-Lost Emerald", radius=True,
                       TotalEHP=10110.0, CombinedDPS=1020.0)), mode="dps")
        self.assertEqual(res.best.slot, "Jewel 2")
        rank(res, "dps")
        self.assertEqual(res.best.slot, "Jewel 2")
        rank(res, "ehp")                                     # +0.3 % vs +1.1 % EHP: within 1
        self.assertEqual(res.best.slot, "Jewel 1")
        # a plain socket that loses something is never suggested over it
        res = from_raw(self.raw(
            self.jewel("Jewel 1", "Plague Dream", "Diamond", TotalEHP=9990.0),       # −0.1 %
            self.jewel("Jewel 2", "Rapture Shine", "Time-Lost Emerald", radius=True,
                       TotalEHP=10050.0)))                                           # +0.5 %
        self.assertEqual(res.best.slot, "Jewel 2")

    def unique(self, name, jewel_name, base, **changes):
        return dict(self.slot(name, **changes), socket=True,
                    replaces={"name": f"{jewel_name}, {base}", "base": base,
                              "jewel": {"unique": True, "radius": False, "reasons": []}})

    def test_a_unique_jewel_needs_a_clear_lead(self):
        """Part 1 of 2026-12-08 (second round): the maintainer's plain Emerald suggested Heart of
        the Well, a unique that only tied with Rapture Shine."""
        heart = self.unique("Jewel 1", "Heart of the Well", "Diamond", TotalEHP=10110.0)
        rapture = self.jewel("Jewel 2", "Rapture Shine", "Time-Lost Emerald", radius=True,
                             TotalEHP=10110.0)
        res = from_raw(self.raw(heart, rapture))
        self.assertEqual(res.best.slot, "Jewel 2")             # a tie: radius before unique
        # with a plain Diamond within 1 % of the radius jewel, the Diamond (as before)
        plain = self.jewel("Jewel 3", "Plague Dream", "Diamond", TotalEHP=10030.0)
        self.assertEqual(from_raw(self.raw(heart, rapture, plain)).best.slot, "Jewel 3")
        # plain +0.3 %: a unique 0.95 points ahead isn't suggested, 1.1 and 1.7 ahead is
        for ehp, best in ((10125.0, "Jewel 3"), (10140.0, "Jewel 1"), (10200.0, "Jewel 1")):
            lead = self.unique("Jewel 1", "Heart of the Well", "Diamond", TotalEHP=ehp)
            self.assertEqual(from_raw(self.raw(lead, plain)).best.slot, best, ehp)
        # by DPS the lead is on DPS
        lead = self.unique("Jewel 1", "Heart of the Well", "Diamond", CombinedDPS=1020.0)
        res = from_raw(self.raw(lead, self.jewel("Jewel 3", "Plague Dream", "Diamond",
                                                 CombinedDPS=1005.0)), mode="dps")
        self.assertEqual(res.best.slot, "Jewel 1")                  # +2.0 % vs +0.5 %
        rank(res, "ehp")                                             # no EHP lead
        self.assertEqual(res.best.slot, "Jewel 3")
        # only unique sockets: the best of them
        res = from_raw(self.raw(heart, self.unique("Jewel 4", "Other", "Ruby", TotalEHP=10000.0)))
        self.assertEqual(res.best.slot, "Jewel 1")

    def test_a_tie_prefers_empty_then_normal_then_radius_then_unique(self):
        empty = dict(self.slot("Jewel 9", TotalEHP=10100.0), socket=True, replaces={})
        normal = self.jewel("Jewel 2", "Plague Dream", "Diamond", TotalEHP=10100.0)
        radius = self.jewel("Jewel 3", "Rapture Shine", "Time-Lost Emerald", radius=True,
                            TotalEHP=10100.0)
        unique = self.unique("Jewel 4", "Heart of the Well", "Diamond", TotalEHP=10100.0)
        for slots, best in (((unique, radius, normal, empty), "Jewel 9"),
                            ((unique, radius, normal), "Jewel 2"),
                            ((unique, radius), "Jewel 3"), ((unique,), "Jewel 4")):
            for order in (slots, tuple(reversed(slots))):
                self.assertEqual(from_raw(self.raw(*order)).best.slot, best, order)
        # not a tie: the better one wins whatever it holds
        better = self.jewel("Jewel 3", "Rapture Shine", "Time-Lost Emerald", radius=True,
                            TotalEHP=10250.0)
        self.assertEqual(from_raw(self.raw(normal, better)).best.slot, "Jewel 3")

    def test_defence_rows_in_a_fixed_order_and_tiny_changes_under_more(self):
        """Part 3 of 2026-12-08, the maintainer's Maelström Hide: Armour 907 → 92 (−89.9 %) used to
        come before EHP; Evasion 56 → 87 (+55 %) is only 31 rating."""
        # (PoB key, label, before, after, PoB's display order)
        lines = [("TotalEHP", "Effective Hit Pool", 50717, 41206, 105),
                 ("PhysicalMaximumHitTaken", "Phys Max Hit", 21771, 19203, 107),
                 ("LightningMaximumHitTaken", "Elemental Max Hit", 77114, 68518, 108),
                 ("ChaosMaximumHitTaken", "Chaos Max Hit", 49202, 32596, 112),
                 ("Life", "Total Life", 1612, 1519, 120), ("Mana", "Total Mana", 547, 504, 130),
                 ("Spirit", "Total Spirit", 190, 162, 139),
                 ("EnergyShield", "Energy Shield", 17823, 15788, 143),
                 ("Evasion", "Evasion Rating", 56, 87, 160),
                 ("EvadeChance", "Evade Chance", 1, 2, 162), ("Armour", "Armour", 907, 92, 170),
                 ("PhysicalDamageReduction", "Phys. Damage Reduction", 16, 2, 172)]
        stats = [{"stat": k, "label": l, "fmt": "d%%" if k.endswith(("Chance", "Reduction"))
                  else "d", "compPercent": not k.endswith(("Chance", "Reduction")),
                  "before": str(b), "after": str(a), "order": o} for k, l, b, a, o in lines]
        after = dict(self.BASE, **{k: a for k, _, _, a, _ in lines})
        res = from_raw(self.raw({"slot": "Body Armour", "replaces": {"name": "Sacrosanctum"},
                                 "metrics": after, "stats": stats,
                                 "dps": {"before": 1000, "after": 1000}}))
        rows = rows_for(res.best)
        main = [r.label for r in rows if not r.minor]
        self.assertEqual(main, ["Effective Hit Pool", "Energy Shield", "Total Life", "Phys Max Hit",
                                "Elemental Max Hit", "Chaos Max Hit", "Total Spirit",
                                "Total Mana", "Armour", "Phys. Damage Reduction"])
        self.assertEqual([r.label for r in rows if r.minor], ["Evasion Rating", "Evade Chance"])

    def test_other_groups_keep_pobs_order(self):
        stats = [{"stat": "CombinedDPS", "label": "Combined DPS", "fmt": ".1f", "compPercent": True,
                  "before": "1000", "after": "1100", "order": 1},
                 {"stat": "IgniteDPS", "label": "Ignite DPS", "fmt": ".1f", "compPercent": True,
                  "before": "10", "after": "30", "order": 9}]
        after = dict(self.BASE, CombinedDPS=1100.0)
        res = from_raw(self.raw({"slot": "Ring 1", "replaces": {"name": "Old"}, "metrics": after,
                                 "stats": stats, "dps": {"before": 1000, "after": 1100}}))
        self.assertEqual([r.label for r in rows_for(res.best)], ["Combined DPS", "Ignite DPS"])

    def test_a_dps_skill_without_dps_says_pick_a_skill(self):
        res = from_raw(self.raw(self.slot("Ring 1", Life=2100), dps_skill="On Kill Monster Explosion"))
        slot = res.best
        slot.dps.before = slot.dps.after = 0.0
        dps = tiles(slot, res)[0]
        self.assertEqual((dps.value, dps.note, dps.hint), ("Pick a skill", "", True))
        self.assertIn("On Kill Monster Explosion has no DPS", dps.tip)
        self.assertIn("Build page", dps.tip)
        slot.dps.after = 50.0                      # an item that adds DPS to it still says so
        self.assertEqual(tiles(slot, res)[0].value, "+50")

    def test_not_counted_lines_and_harmless_flags(self):
        res = from_raw(self.raw(self.slot("Ring 1"), unsupported=["Raven-Touched", "Unidentified"]),
                       frozenset({"Unidentified"}))
        self.assertEqual(res.not_counted, ["Raven-Touched"])
        self.assertTrue(res.best.unchanged)
        self.assertEqual(summary_line(res.best), "No change")

    def test_unknown_base_and_no_slot(self):
        res = from_raw({"known": False, "error": "Path of Building doesn't know this item's base type"})
        self.assertEqual(res.status, "unknown_base")
        self.assertEqual(from_raw(self.raw()).status, "no_slot")


class EngineTests(unittest.TestCase):
    """The engine with the fake worker: when the build is (re)loaded, what is sent."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.build = self.tmp / "b.xml"
        shutil.copy(SMALL_BUILD, self.build)
        self.started = 0

        def factory():
            self.started += 1
            return fake("ok")
        self.engine = PobComparer(self.tmp, self.build, self.tmp / "userdata", worker_factory=factory)

    def tearDown(self):
        self.engine.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_after_close_no_worker_is_ever_started(self):
        """Quitting (or dropping the comparer) before a comparison started its worker: the
        comparison fails as 'closed' and nothing is left running."""
        from windhover.pob.client import PobError
        text = (FIXTURES / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
        self.engine.close()
        with self.assertRaises(PobError) as caught:
            self.engine.compare_raw(text)
        self.assertEqual(caught.exception.kind, "closed")
        self.assertEqual(self.started, 0)
        # close() while the factory is making one: that worker is closed at once
        made = []

        def racing_factory():
            worker = fake("ok")
            made.append(worker)
            engine.close()   # the app quits right now
            return worker
        engine = PobComparer(self.tmp, self.build, self.tmp / "userdata",
                             worker_factory=racing_factory)
        with self.assertRaises(PobError) as caught:
            engine.compare_raw(text)
        self.assertEqual(caught.exception.kind, "closed")
        self.assertIsNone(engine.worker)
        self.assertFalse(made[0].alive)

    def test_the_build_is_loaded_once_and_again_after_a_save(self):
        text = (FIXTURES / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
        raw = self.engine.compare_raw(text)
        self.assertEqual(raw["method"], "compare")
        self.assertEqual(raw["params"]["slots"], ["Ring 1", "Ring 2", "Ring 3"])
        self.assertNotIn("\r", raw["params"]["raw"])
        first = self.engine.loaded
        self.engine.compare_raw(text)
        self.assertIs(self.engine.loaded, first)                  # not reloaded
        later = time.time() + 60
        os.utime(self.build, (later, later))
        self.engine.compare_raw(text)
        self.assertIsNot(self.engine.loaded, first)               # reloaded after the save
        self.assertEqual(self.started, 1)

    def test_working_copy_operations(self):
        engine = PobComparer(self.tmp, self.build, self.tmp / "userdata",
                             worker_factory=lambda: fake("build"))
        self.addCleanup(engine.stop)
        text = (FIXTURES / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
        self.assertFalse(engine.working_state().active)
        state = engine.equip(text, "Ring 2")
        self.assertEqual(state.slots, [("Ring 2", "Test Item")])
        self.assertEqual(state.undo, "Ring 2: Test Item")
        self.assertFalse(state.newer_file)
        later = time.time() + 60
        os.utime(self.build, (later, later))
        self.assertTrue(engine.newer_file())
        self.assertTrue(engine.working_state().newer_file)
        self.assertFalse(engine.keep_working().newer_file)
        self.assertTrue(engine.working_state().active)
        engine.equip(text, "Ring 1")
        self.assertEqual(len(engine.undo_equip().slots), 1)
        self.assertFalse(engine.undo_equip().active)                    # the last one: gone
        self.assertFalse(engine.working.path.exists())
        self.assertFalse((self.tmp / "userdata" / "working.json").exists())
        engine.equip(text, "Ring 1")
        self.assertFalse(engine.reset_working().active)

    def test_sets_and_recalculate(self):
        """The Build page's sets reach the loaded build (in memory) and Recalculate answers
        PoB's own numbers with the state they belong to."""
        build = self.tmp / "page.xml"
        shutil.copy(PAGE_BUILD, build)
        before = build.read_bytes()
        engine = PobComparer(self.tmp, build, self.tmp / "userdata",
                             worker_factory=lambda: fake("build"))
        self.addCleanup(engine.stop)
        result = engine.recalculate()
        self.assertEqual(result["metrics"]["Life"], 2222.0)
        self.assertEqual(result["key"], engine.state_key())
        first = engine.loaded
        self.assertEqual(first.info.item_set, "Main")
        engine.set_sets({"item_set": "2", "skill_set": "2", "spec": "2"})
        self.assertNotEqual(result["key"], engine.state_key())     # an old result is stale
        engine.recalculate()
        self.assertIsNot(engine.loaded, first)                     # reloaded with the sets
        self.assertEqual((engine.loaded.info.item_set, engine.loaded.info.skill_set,
                          engine.loaded.info.tree), ("Swap", "Bossing", "Bossing"))
        engine.set_dps_choice({"skill": "Fireball", "index": 1})
        self.assertNotEqual(engine.state_key(), result["key"])
        self.assertEqual(build.read_bytes(), before)               # never written

    def test_undo_slot_only_takes_back_that_slot(self):
        engine = PobComparer(self.tmp, self.build, self.tmp / "userdata",
                             worker_factory=lambda: fake("build"))
        self.addCleanup(engine.stop)
        text = (FIXTURES / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
        engine.equip(text, "Ring 1")
        engine.equip(text, "Ring 2")
        state = engine.undo_slot("Ring 1")
        self.assertEqual([s for s, _ in state.slots], ["Ring 2"])
        self.assertFalse(engine.undo_slot("Ring 2").active)           # nothing left: gone
        self.assertFalse(engine.working.path.exists())

    def test_nothing_starts_for_things_nobody_wears(self):
        res = self.engine.compare((FIXTURES / "advanced" / "chaos.txt").read_text(encoding="utf-8"))
        self.assertEqual(res.status, "not_wearable")
        self.assertEqual(self.started, 0)

    def test_cancelled_before_sending(self):
        with self.assertRaises(Cancelled):
            self.engine.compare_raw("Item Class: Rings\nRarity: Rare\nA\nGold Ring", lambda: True)

    def test_stop_and_restart(self):
        text = (FIXTURES / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
        self.engine.compare_raw(text)
        self.engine.stop()
        self.assertFalse(self.engine.running)
        self.engine.compare_raw(text)
        self.assertEqual(self.started, 2)


class PobFolderTests(unittest.TestCase):
    def make(self, tree="0_5", manifest_repo="PathOfBuilding-PoE2"):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for f in ("Launch.lua", "lua51.dll", "Modules/Main.lua", "Modules/Build.lua", "Classes/Item.lua"):
            (folder / f).parent.mkdir(parents=True, exist_ok=True)
            (folder / f).write_text("", encoding="utf-8")
        (folder / "manifest.xml").write_text(
            f'<PoBVersion><Version number="0.23.1"/><Source url="https://x/{manifest_repo}/"/></PoBVersion>',
            encoding="utf-8")
        (folder / "changelog.txt").write_text("VERSION[0.23.1][2026/07/28]\n", encoding="utf-8")
        (folder / "GameVersions.lua").write_text(
            f'treeVersionList = {{ "0_1", "0_4", "{tree}" }}\n', encoding="utf-8")
        return folder

    def test_folder_check(self):
        if system_fakes.system.path_of_building.LUA_LIBRARY != "lua51.dll":   # `make`'s; none: NoPathOfBuildingTests
            system_fakes.use(self, path_of_building=SimpleNamespace(LUA_LIBRARY="lua51.dll"))
        folder = self.make()
        self.assertEqual(check_pob_folder(folder), "")
        self.assertEqual(pob_version(folder), ("0.23.1", "2026-07-28"))
        self.assertEqual(latest_tree_version(folder), "0_5")
        self.assertIn("missing", check_pob_folder(folder.parent))
        self.assertIn("PoE1", check_pob_folder(self.make(manifest_repo="PathOfBuilding")))
        self.assertTrue(check_pob_folder(None))

    def test_outdated_only_once_the_game_is_ahead(self):
        from datetime import datetime, timezone
        folder = self.make()
        before = datetime(2026, 12, 10, tzinfo=timezone.utc).timestamp()
        after = datetime(2026, 12, 12, tzinfo=timezone.utc).timestamp()
        self.assertEqual(outdated_warning(folder, now=before), "")
        warning = outdated_warning(folder, now=after)
        self.assertIn("only knows the game up to 0.5; the game is on 1.0", warning)
        self.assertIn("0.23.1 (2026-07-28)", warning)
        self.assertEqual(outdated_warning(self.make(tree="1_0"), now=after), "")


class IsolationTests(unittest.TestCase):
    """CLAUDE.md section 1: the PoB code never touches the game, input, clipboard or network."""

    def test_no_game_input_clipboard_or_network_imports(self):
        forbidden = ("hotkeys", "clipboard", "urllib", "socket", "http", "pricing", "PySide6")
        for path in (SRC / "pob").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    names.add(node.module or "")
            for name in names:
                for word in forbidden:
                    self.assertNotIn(word, name, (path.name, name))
            code = path.read_text(encoding="utf-8")
            for word in ("SendInput", "OpenClipboard", "GetClipboardData", "keybd_event"):
                self.assertNotIn(word, code, path.name)

    def test_the_compare_window_and_its_panel_touch_no_game_clipboard_or_network(self):
        """Ctrl+Alt+B's window (v0.29.0) and the build panel only show what the app hands
        them: no input, no clipboard (the one read per press is the hotkeys package's), no
        HTTP, no pricing; the copy reaches them only as text through the app."""
        for name in ("compare_window.py", "build_panel.py"):
            path = SRC / "ui" / name
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    names.add("." * node.level + (node.module or ""))
                    names.update(a.name for a in node.names)
            for n in names:
                for word in ("hotkeys", "clipboard", "Clipboard", "urllib", "socket", "http",
                             "pricing", "ctypes", "subprocess", "pob.client", "pob.engine"):
                    self.assertNotIn(word, n, (name, n))
            code = path.read_text(encoding="utf-8")
            for word in ("SendInput", "OpenClipboard", "GetClipboardData", "keybd_event",
                         "read_clipboard_text", "write_clipboard_text", "CopyWaiter",
                         "QClipboard", "PriceJob", "TradeClient", "PriceCache"):
                self.assertNotIn(word, code, (name, word))

    def test_the_reads_page_names_the_build_comparison_key(self):
        """The clipboard is now also read on Ctrl+Alt+B (v0.29.0): the reads page says so."""
        from windhover.ui.pages.reads import READS
        entries = {what: (verdict, text) for _section, rows in READS
                   for what, verdict, _active, text in rows}
        verdict, text = entries["Clipboard (read)"]
        self.assertIn("build-comparison", verdict)
        self.assertIn("Ctrl+Alt+B", text)
        self.assertNotIn("Ctrl+Alt+V", text)                     # removed in v0.79.22
        self.assertIn("From your clipboard", text)                # Ctrl+Alt+B's fallback
        self.assertIn("Paste an item", text)
        self.assertIn("Ctrl+Alt+B", entries["Path of Building"][1])
        self.assertIn("a price check never starts", entries["Path of Building"][1])
        self.assertIn("Build comparison", entries["Input to the game"][1])
        self.assertIn("build comparison window", entries["Mouse"][1])

    def test_the_price_check_path_never_reaches_pob(self):
        """Ctrl+Alt+D behaves as before this branch: show_price_check, the price window and
        its view never touch PoB (only the build comparison key starts the worker)."""
        import inspect
        from windhover.ui import app as app_module
        code = inspect.getsource(app_module.OverlayApp.show_price_check)
        for word in ("pob", "compare"):
            self.assertNotIn(word, code.lower(), word)
        for name in ("price_window.py", "price_view.py", "result_view.py"):
            text = (SRC / "ui" / name).read_text(encoding="utf-8")
            for word in ("build_panel", "BuildPanel", "pob", "PobComparer"):
                self.assertNotIn(word, text, (name, word))

    def test_the_headless_wrapper_switches_off_writes_network_and_updates(self):
        lua = (SRC / "pob" / "lua" / "headless.lua").read_text(encoding="utf-8")
        for part in ('mode:find("[wa+]")', "os.remove = refuse", "os.rename = refuse",
                     "io.popen = refuse", "os.execute = refuse", '["lcurl.safe"] = true',
                     '["socket"] = true', "package.loadlib = function",
                     "mainObject.CheckForUpdate = function() end",
                     "function LaunchSubScript(scriptText, funcList, subList, ...) end",
                     "function MakeDir(path)", 'path:match("first%.run$")'):
            self.assertIn(part, lua, part)
        self.assertIn("Changed for this project (windhover) on 2026-12-07", lua)


def _find_build() -> Path | None:
    env = os.environ.get("WINDHOVER_POB_BUILD")
    if env and Path(env).is_file():
        return Path(env)
    folder = Path(os.environ.get("USERPROFILE", "~")).expanduser() / "Documents" / "Path of Building (PoE2)" / "Builds"
    builds = sorted(folder.glob("*.xml"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() else []
    return builds[0] if builds else None


REAL_POB = Path(os.environ.get("WINDHOVER_POB_FOLDER")
                or Path(os.environ.get("APPDATA", "~")) / "Path of Building Community (PoE2)")
REAL_BUILD = _find_build()
HAVE_POB = sys.platform == "win32" and check_pob_folder(REAL_POB) == "" and REAL_BUILD is not None
POB_UPDATED = ((REAL_POB / "manifest.xml").stat().st_mtime
               if (REAL_POB / "manifest.xml").is_file() else 0.0)
"""When the installed PoB last updated itself (its manifest.xml is rewritten then)."""


def pob_releases(folder: Path) -> list[tuple[str, str]]:
    """[(date 'YYYY-MM-DD', version)] from PoB's changelog, newest first."""
    import re as _re
    try:
        text = (Path(folder) / "changelog.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [(f"{y}-{m}-{d}", v) for v, y, m, d in
            _re.findall(r"^VERSION\[([^\]]+)\]\[(\d{4})/(\d{2})/(\d{2})\]", text, _re.M)]


def saved_by_installed_pob(build: Path) -> bool:
    """A build file's stored numbers are PoB's of the day it was saved (PoB writes no version
    into the file): saved at or after the installed PoB updated itself, they are that PoB's
    (1.0.0.33; the rule of v0.79.11's test_all_stats, shared)."""
    return Path(build).stat().st_mtime >= POB_UPDATED


def older_build_note(build: Path) -> str:
    """Why an older build's stored numbers are not compared, naming both versions: the
    saving PoB is the newest release on or before the file's day by PoB's changelog."""
    import datetime
    from windhover.pob.engine import pob_version
    day = datetime.datetime.fromtimestamp(Path(build).stat().st_mtime).strftime("%Y-%m-%d")
    installed, _ = pob_version(REAL_POB)
    saving = next((v for d, v in pob_releases(REAL_POB) if d <= day), "an older version")
    updated = datetime.datetime.fromtimestamp(POB_UPDATED).strftime("%Y-%m-%d %H:%M")
    return (f"{Path(build).name} was saved on {day}, by PoB {saving} (the newest release by "
            f"then, from PoB's changelog); the installed PoB {installed or '?'} updated itself "
            f"on {updated} and calculates afresh, so the file's stored numbers are not "
            f"compared (the build file is never changed)")


@unittest.skipUnless(HAVE_POB, "Path of Building (PoE2) and a saved build aren't installed")
class RealPobTests(unittest.TestCase):
    """Against the installed PoB and a saved build (WINDHOVER_POB_FOLDER / WINDHOVER_POB_BUILD, or the
    defaults). Only reads them; checks that nothing in the PoB folder changes."""

    @classmethod
    def setUpClass(cls):
        cls.watch = [REAL_BUILD, *sorted((REAL_POB / "Modules").glob("*.lua"))[:5],
                     REAL_POB / "Launch.lua", REAL_POB / "manifest.xml"]
        cls.before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in cls.watch}
        cls.listing = sorted(os.listdir(REAL_POB))
        cls.engine = PobComparer(REAL_POB, REAL_BUILD, working_folder=None)
        cls.loaded = cls.engine.ensure_build()

    @classmethod
    def tearDownClass(cls):
        cls.engine.stop()

    def test_1_loaded_numbers_equal_the_stored_ones(self):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(REAL_BUILD.read_bytes())
        stored = {s.get("stat"): float(s.get("value")) for s in root.iter("PlayerStat")}
        metrics = self.loaded.summary["metrics"]
        shared = [k for k in metrics if k in stored]
        self.assertGreater(len(shared), 10)
        for key in shared:   # every stored number is there and is a number, whatever saved it
            self.assertIsInstance(metrics[key], (int, float), key)
        if not saved_by_installed_pob(REAL_BUILD):   # 1.0.0.33: PoB 0.26.0 of 2026-12-15
            self.skipTest(older_build_note(REAL_BUILD))
        for key in shared:
            self.assertAlmostEqual(metrics[key], stored[key], delta=abs(stored[key]) * 1e-9 + 1e-6, msg=key)

    def test_a_rune_line_pob_drops_is_shown_as_not_counted(self):
        """1.0.0.33, PoB 0.26.0: the Sacrosanctum of the fixtures in its pre-1.0 wording
        ("Idols socketed …"): PoB can't trace the Fox Idol and drops its two lines; the
        comparison lists them under "Not counted by PoB". In 1.0's wording it keeps them."""
        import json
        from windhover.items.from_listing import listing_text
        from windhover.pricing.trade import parse_fetch
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch_wearable.json")
                          .read_text(encoding="utf-8"))
        item = next(l.item for l in parse_fetch(data) if l.item_name == "Sacrosanctum")
        current = listing_text(item)
        old = current.replace("Other Idols socketed", "Idols socketed")
        self.assertNotEqual(old, current)
        res = self.engine.compare(old)
        self.assertEqual(res.status, "ok")
        if "Idols socketed in this item gain the benefits of their Bonded modifiers" \
                not in res.not_counted:   # a PoB that still reads the old wording
            self.assertNotIn("Bonded: +5% to Quality of all Skills", res.not_counted)
            self.skipTest("this PoB reads the pre-1.0 Idol wording: nothing is dropped")
        self.assertIn("Bonded: +5% to Quality of all Skills", res.not_counted)
        # in 1.0's wording PoB keeps the Fox Idol's lines: its Bonded quality line counts
        # (the Idol line itself PoB marks as not calculated, as it always did)
        self.assertNotIn("Bonded: +5% to Quality of all Skills",
                         self.engine.compare(current).not_counted)

    def test_2_putting_an_equipped_item_back_changes_nothing(self):
        for slot, item in self.loaded.summary["equipped"].items():
            raw = self.engine.worker.request("compare", {"raw": item["raw"], "slots": [slot]})
            for res in raw["results"]:
                self.assertEqual(res["metrics"], raw["base_metrics"], slot)

    def test_3_samples_compare_and_the_build_stays_the_same(self):
        before = self.engine.worker.request("summary")["metrics"]
        first = {}
        for _ in range(2):   # the same answers again (tools/pob_compare.py --check: 20 rounds)
            for path in ALL_ITEMS:
                text = path.read_text(encoding="utf-8")
                if wearable(item_class_of(text)):
                    raw = self.engine.compare_raw(text)
                    first.setdefault(path.name, raw)
                    self.assertEqual(raw, first[path.name], path.name)
        self.assertEqual(self.engine.worker.request("summary")["metrics"], before)
        ring = from_raw(first["rare_ring.txt"])
        self.assertEqual(ring.status, "ok")
        self.assertTrue(any(c.key == "Life" for s in ring.slots for c in s.changes))

    def test_4_unknown_bases_say_so(self):
        raw = self.engine.worker.request("compare", {"raw": to_pob_text(
            "Item Class: Rings\nRarity: Rare\nTest\nMade Up Ring\n--------\n+10 to Strength\n")})
        self.assertFalse(raw["known"])
        self.assertIn("doesn't know this item's base type", from_raw(raw).message)

    def test_6_every_line_matches_pobs_own_tooltip(self):
        """Part 1: our full stat list for every sample, line by line and value by value,
        against PoB's own item tooltip (tools/pob_compare.py --tooltip does the same)."""
        from windhover.pob.tooltip_check import check_texts
        files = ALL_ITEMS + sorted((tests.FIXTURES / "pob").glob("*.txt"))
        items = [(p.name, p.read_text(encoding="utf-8")) for p in files]
        result = check_texts(self.engine.worker, items, self.loaded.summary["weaponSet"])
        self.assertGreater(result.lines, 100)
        self.assertEqual([m.describe() for m in result.mismatches], [])

    def test_7_weapons_are_compared_in_both_weapon_sets(self):
        for name in ("rare_wand.txt", "rare_bow.txt"):
            path = next((p for p in ALL_ITEMS if p.name == name), None)
            if path is None:
                continue
            raw = self.engine.compare_raw(path.read_text(encoding="utf-8"))
            res = from_raw(raw)
            self.assertEqual({s.weapon_set for s in res.slots}, {1, 2}, name)
            self.assertEqual(set(raw["bases"]), {"1", "2"})   # each against the build in that set
            self.assertTrue(all(s.hand for s in res.slots))
        # the build is back in its own set afterwards
        self.assertEqual(self.engine.worker.request("summary")["weaponSet"],
                         self.loaded.summary["weaponSet"])

    def test_8_the_chosen_dps_skill_is_used_and_never_saved(self):
        skills = [s for s in self.loaded.info.skills if s.enabled and not s.main]
        if not skills:
            self.skipTest("the build has one skill")
        before = REAL_BUILD.read_bytes()
        try:
            self.engine.set_dps_choice(skills[-1].key())
            ring = next(p for p in ALL_ITEMS if p.name == "rare_ring.txt")
            res = self.engine.compare(ring.read_text(encoding="utf-8"))
            self.assertTrue(self.engine.dps_found)
            self.assertEqual(res.dps_skill, skills[-1].skill)
        finally:
            self.engine.set_dps_choice(None)
            self.engine.compare(ring.read_text(encoding="utf-8"))
        self.assertEqual(REAL_BUILD.read_bytes(), before)

    def test_9_special_jewels_are_never_suggested(self):
        jewel = next((p for p in ALL_ITEMS if p.name == "rare_diamond.txt"), None)
        if jewel is None:
            self.skipTest("no jewel sample")
        res = from_raw(self.engine.compare_raw(jewel.read_text(encoding="utf-8")))
        if res.best is not None:
            self.assertEqual(res.best.unreliable, "")
        seen_unreliable = False
        for slot in res.slots:
            if slot.unreliable:
                seen_unreliable = True
            else:
                self.assertFalse(seen_unreliable, "an unreliable socket ranked above a reliable one")

    def test_95_keep_measures_each_line_of_the_current_item(self):
        # v0.63.0: the probe's "keep" answers one measurement per explicit and rune line of
        # the item in the slot (as PoB reads it), against the item as it is; the item and
        # the build don't change
        armour = [s for s in ("Gloves", "Helmet", "Boots", "Body Armour", "Ring 1", "Belt")
                  if s in self.loaded.summary["equipped"]]
        if not armour:
            self.skipTest("the build wears none of the armour slots")
        slot = armour[0]
        item = self.loaded.summary["equipped"][slot]
        parsed = self.engine.worker.request("parse_item", {"raw": item["raw"]})
        wanted = ([l["text"] for l in parsed["lines"] if l["kind"] == "explicit"]
                  + [l["text"] for l in parsed["lines"] if l["kind"] == "rune"])
        before = self.engine.worker.request("summary")["metrics"]
        probe = self.engine.probe(slot, [], keep=True)
        keep = probe.get("keep") or []
        self.assertEqual([k["text"] for k in keep], wanted)
        base = probe["keepBase"]["metrics"]
        self.assertEqual(base, probe["build"]["metrics"])            # the item as it is
        self.assertTrue(all("metrics" in k for k in keep))
        self.assertTrue(any(k["metrics"] != base for k in keep if k["counted"]))
        self.assertEqual(self.engine.worker.request("summary")["metrics"], before)

    def test_99_nothing_in_the_pob_folder_changed(self):
        after = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.watch}
        self.assertEqual(after, self.before)
        self.assertEqual(sorted(os.listdir(REAL_POB)), self.listing)



HAVE_POB_ENGINE = sys.platform == "win32" and check_pob_folder(REAL_POB) == ""
WEAPONS_BUILD = tests.FIXTURES / "pob" / "weapons_build.xml"
# PoB's own paths from the Ranger's start to the keystones (asked of PoB 0.23.1: an
# allocated node PoB can't reach from the start is dropped when the build loads)
GIANTS_BLOOD = ("32349,3446,62498,51561,2491,28304,37258,31903,35265,51299,48670,41646,7628,"
                "28370,63526,49657,54417,59881,28556,16489,10909,48401,15507,1140,13828")
LORD_OF_THE_WILDS = ("61942,32474,29611,41768,28982,55190,30141,18448,47263,58295,14654,22616,"
                     "17468,53405,27373,16725,36629,51921,13241,48670,41646,7628,28370,63526,"
                     "49657,54417,59881,28556,16489,10909,48401,15507,1140,13828")
INSTRUMENTS_OF_POWER = "20701,35880"     # a Disciple of Varashta (Sorceress) ascendancy node
WEAPON_SLOTS = ["Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap"]


@unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
class InstalledBasesTests(unittest.TestCase):
    def test_every_shield_and_quarterstaff_has_its_class(self):
        """Found by the game's own tags, so a type PoB renames again shows here (0.28 did)."""
        from windhover.pob import base_data, item_kind, upgrade
        found = {"shield": 0, "warstaff": 0}
        for base in base_data.load_bases(REAL_POB).values():
            for tag in found.keys() & base.tags:
                found[tag] += 1
                wanted = ("Quarterstaves" if tag == "warstaff" else
                          "Bucklers" if "buckler" in base.tags else "Shields")
                slot = "Weapon 1" if tag == "warstaff" else "Weapon 2"
                with self.subTest(base=base.name, type=base.type):
                    self.assertEqual(upgrade.item_class(base.type, base.sub_type, base.name), wanted)
                    self.assertEqual(item_kind.kind(base.name, slot),
                                     "quarterstaff" if tag == "warstaff" else "shield")
                    self.assertEqual(item_kind.two_handed(base.name, slot), tag == "warstaff")
        self.assertTrue(all(found.values()), found)


@unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
class RealWeaponRuleTests(unittest.TestCase):
    """Part 1 of 2026-12-08: what can be held together, with real PoB calculations on a
    made-up build (tests/fixtures/pob/weapons_build.xml: set I a bow and a quiver with 200 life,
    set II a one-handed mace and a shield with 300 life; the sceptre has 400, the focus 500).
    The rule is PoB's own (IsItemValidForSlot): an off-hand that can't stay with the new main
    hand is left out of that comparison and named ("also removes")."""

    @classmethod
    def setUpClass(cls):
        cls.worker = PobWorker(REAL_POB)
        cls.worker.start()
        cls.xml = WEAPONS_BUILD.read_text(encoding="utf-8")
        cls.loaded = None

    @classmethod
    def tearDownClass(cls):
        cls.worker.close()

    def load(self, nodes="", swap_off_hand=4, sorceress=False):
        xml = self.xml.replace('nodes=""', f'nodes="{nodes}"').replace(
            'name="Weapon 2 Swap" itemId="4"', f'name="Weapon 2 Swap" itemId="{swap_off_hand}"')
        if sorceress:
            xml = xml.replace('className="Ranger" ascendClassName="None"',
                              'className="Sorceress" ascendClassName="Disciple of Varashta"'
                              ).replace('classId="2" ascendClassId="0"',
                                        'classId="7" ascendClassId="3"')
        if xml != self.loaded:
            self.worker.request("load_build", {"xml": xml, "name": "weapons"})
            type(self).loaded = xml

    def compare(self, item_class, base):
        text = (f"Item Class: {item_class}\nRarity: Rare\nProbe\n{base}\n--------\n"
                "Item Level: 80\n")
        raw = self.worker.request("compare", {"raw": to_pob_text(text), "sets": [1, 2],
                                              "slots": WEAPON_SLOTS})
        self.assertTrue(raw["known"], raw.get("error"))
        out = {}
        for res in raw["results"]:
            before = raw["bases"][res["base"]]["metrics"]["Life"]
            removed = short_name((res.get("alsoReplaces") or {}).get("name") or "")
            out[res["slot"]] = (removed, before - res["metrics"]["Life"])
        return out

    def assert_kept(self, out, slot, own_life):
        removed, lost = out[slot]
        self.assertEqual(removed, "", slot)
        self.assertAlmostEqual(lost, own_life, delta=own_life * 0.1 + 1, msg=slot)

    def assert_removed(self, out, slot, off_hand):
        removed, lost = out[slot]
        self.assertEqual(removed, off_hand, slot)
        # the off-hand's life (200 to 500; less where a keystone scales it) is gone too, not only
        # the old main hand's 10 or 20
        self.assertGreater(lost, 150, slot)

    def test_a_bow_keeps_the_quiver(self):
        self.load()
        out = self.compare("Bows", "Warden Bow")
        self.assert_kept(out, "Weapon 1", 10)                       # only the old bow's 10 life
        self.assert_removed(out, "Weapon 1 Swap", "Test Shield")

    def test_a_quiver_keeps_the_bow(self):
        self.load()
        out = self.compare("Quivers", "Fire Quiver")
        self.assertEqual(set(out), {"Weapon 2"})                    # set II holds no bow
        self.assert_kept(out, "Weapon 2", 200)

    def test_a_crossbow_removes_the_quiver_and_the_shield(self):
        self.load()
        out = self.compare("Crossbows", "Makeshift Crossbow")
        self.assert_removed(out, "Weapon 1", "Test Quiver")
        self.assert_removed(out, "Weapon 1 Swap", "Test Shield")

    def test_staves_quarterstaves_talismans_and_two_handers_remove_the_off_hand(self):
        self.load()
        for item_class, base in (("Staves", "Ashen Staff"), ("Quarterstaves", "Wrapped Quarterstaff"),
                                 ("Talismans", "Changeling Talisman"),
                                 ("Two Hand Maces", "Felled Greatclub"),
                                 ("Two Hand Axes", "Splitting Greataxe")):
            with self.subTest(item_class):
                out = self.compare(item_class, base)
                self.assertEqual(set(out), {"Weapon 1", "Weapon 1 Swap"})   # never an off-hand
                self.assert_removed(out, "Weapon 1", "Test Quiver")
                self.assert_removed(out, "Weapon 1 Swap", "Test Shield")

    def test_a_one_handed_weapon_removes_the_quiver_but_keeps_the_shield(self):
        self.load()
        out = self.compare("One Hand Maces", "Slim Mace")
        self.assert_removed(out, "Weapon 1", "Test Quiver")
        self.assert_kept(out, "Weapon 1 Swap", 20)
        self.assert_kept(out, "Weapon 2 Swap", 300)                 # into the shield's place

    def test_giants_blood_keeps_the_shield_and_offers_the_off_hand(self):
        self.load(GIANTS_BLOOD)
        for item_class, base in (("Two Hand Maces", "Felled Greatclub"),
                                 ("Two Hand Axes", "Splitting Greataxe")):
            with self.subTest(item_class):
                out = self.compare(item_class, base)
                self.assert_kept(out, "Weapon 1 Swap", 20)
                self.assert_kept(out, "Weapon 2 Swap", 300)
                self.assert_removed(out, "Weapon 1", "Test Quiver")   # a quiver needs a bow
        out = self.compare("Staves", "Ashen Staff")                 # not an axe, mace or sword
        self.assert_removed(out, "Weapon 1 Swap", "Test Shield")

    def test_a_third_weapon_set_is_compared_too(self):
        """v0.79.12: PoB 0.25.0's third weapon set (the 1.0 notable "Gain an additional
        Weapon Set"; PoB counts it while it is the active set). The made-up build with set III
        active, holding set II's mace and shield: a weapon is compared in all three sets, each
        against its own, the third set's slots asked like the first's."""
        common = (REAL_POB / "Modules" / "Common.lua").read_text(encoding="utf-8", errors="replace")
        if '" Set 3"' not in common:
            self.skipTest("this PoB has no third weapon set")   # PoB 0.23.1 and older
        xml = self.xml.replace('<ItemSet id="1" useSecondWeaponSet="false" title="Default">',
                               '<ItemSet id="1" weaponSet="3" title="Default">').replace(
            '<Slot name="Weapon 2 Swap" itemId="4"/>',
            '<Slot name="Weapon 2 Swap" itemId="4"/>\n\t\t\t<Slot name="Weapon 1 Set 3" itemId="3"/>'
            '\n\t\t\t<Slot name="Weapon 2 Set 3" itemId="4"/>')
        self.worker.request("load_build", {"xml": xml, "name": "weapons, third set"})
        type(self).loaded = xml
        summary = self.worker.request("summary")
        self.assertEqual((summary["weaponSet"], summary["weaponSets"]), (3, 3))
        text = "Item Class: One Hand Maces\nRarity: Rare\nProbe\nSlim Mace\n--------\nItem Level: 80\n"
        raw = self.worker.request("compare", {"raw": to_pob_text(text), "allSets": True,
                                              "slots": WEAPON_SLOTS})
        self.assertEqual(set(raw["bases"]), {"1", "2", "3"})
        slots = {r["slot"]: r["set"] for r in raw["results"]}
        self.assertEqual(slots, {"Weapon 1": 1, "Weapon 1 Swap": 2, "Weapon 2 Swap": 2,
                                 "Weapon 1 Set 3": 3, "Weapon 2 Set 3": 3})
        self.assertEqual({s.label for s in from_raw(raw).slots},
                         {"I · Main hand", "II · Main hand", "II · Off-hand", "III · Main hand",
                          "III · Off-hand"})
        # counted with the build's own set even while the worker is in another one
        self.assertEqual(self.worker.request("summary")["weaponSets"], 3)
        self.load()                                       # the two-set build again
        self.assertEqual(self.worker.request("summary")["weaponSets"], 2)

    def test_lord_of_the_wilds_keeps_a_sceptre_with_a_talisman(self):
        self.load(swap_off_hand=5)
        self.assert_removed(self.compare("Talismans", "Changeling Talisman"),
                            "Weapon 1 Swap", "Test Sceptre")
        self.load(LORD_OF_THE_WILDS, swap_off_hand=5)
        out = self.compare("Talismans", "Changeling Talisman")
        self.assert_kept(out, "Weapon 1 Swap", 20)
        self.assert_removed(self.compare("Bows", "Warden Bow"), "Weapon 1 Swap", "Test Sceptre")

    def test_instruments_of_power_keeps_a_focus_with_a_staff(self):
        """"You can equip a Focus while wielding a Staff": a quarterstaff was a "Staff" to PoB
        too until 0.28 made it a type of its own, for which PoB's rule doesn't keep the focus."""
        self.load(swap_off_hand=6, sorceress=True)
        self.assert_removed(self.compare("Staves", "Ashen Staff"), "Weapon 1 Swap", "Test Focus")
        self.load(INSTRUMENTS_OF_POWER, swap_off_hand=6, sorceress=True)
        self.assert_kept(self.compare("Staves", "Ashen Staff"), "Weapon 1 Swap", 20)
        kind = self.worker.request("parse_item", {
            "raw": "Rarity: Rare\nProbe\nWrapped Quarterstaff\n"})["type"]
        self.assertIn(kind, ("Staff", "Quarterstaff"))
        out = self.compare("Quarterstaves", "Wrapped Quarterstaff")
        if kind == "Staff":
            self.assert_kept(out, "Weapon 1 Swap", 20)
        else:
            self.assert_removed(out, "Weapon 1 Swap", "Test Focus")
        self.assert_removed(self.compare("Crossbows", "Makeshift Crossbow"),
                            "Weapon 1 Swap", "Test Focus")


@unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
class RealSceptreTests(unittest.TestCase):
    """1.0.19.8: a sceptre compared in a main hand keeps what the off-hand holds. PoB's own side
    calculation drops it (sceptres aren't in its weapon type list); the bridge's sideCalc makes
    up for that. On the made-up build of RealWeaponRuleTests with the sceptre in the main hand
    of every weapon set, beside a shield, a focus or a second sceptre."""

    SCEPTRE = ("Rarity: RARE\nTest Sceptre\nRattling Sceptre\nItem Level: 80\nLevelReq: 1\n"
               "Implicits: 0\n+400 to maximum Life")          # the build's own (item 5)
    BETTER = SCEPTRE.replace("+400 to", "+450 to") + "\n+20% to Fire Resistance"
    MACE = SCEPTRE.replace("Rattling Sceptre", "Slim Mace")
    GREATCLUB = SCEPTRE.replace("Rattling Sceptre", "Felled Greatclub")
    BOW = SCEPTRE.replace("Rattling Sceptre", "Warden Bow")
    OFF_HANDS = {"shield": 4, "focus": 6, "sceptre": 5}
    MAIN = {1: "Weapon 1", 2: "Weapon 1 Swap", 3: "Weapon 1 Set 3"}

    @classmethod
    def setUpClass(cls):
        from windhover.pob.all_stats import catalogue
        checked = Path(__file__).resolve().parent / "checked_pob_worker.py"
        cls.worker = PobWorker(command=[python_for_worker(), str(checked), "--pob", str(REAL_POB),
                                        "--parent", str(os.getpid())])
        cls.worker.start()
        cls.worker.request("set_keys", {"keys": catalogue().output_keys()})   # as the app does
        common = (REAL_POB / "Modules" / "Common.lua").read_text(encoding="utf-8", errors="replace")
        cls.sets = [1, 2, 3] if '" Set 3"' in common else [1, 2]

    @classmethod
    def tearDownClass(cls):
        cls.worker.close()

    def load(self, off_hand: str, better_in: int | None = None, active: int = 3) -> None:
        """Every set: the sceptre and `off_hand`; in set `better_in` the better sceptre."""
        slots = []
        for number in self.sets:
            main = self.MAIN[number]
            slots.append(f'<Slot name="{main}" itemId="{7 if number == better_in else 5}"/>')
            slots.append(f'<Slot name="{main.replace("Weapon 1", "Weapon 2")}" '
                         f'itemId="{self.OFF_HANDS[off_hand]}"/>')
        xml = WEAPONS_BUILD.read_text(encoding="utf-8")
        start, end = xml.index("<ItemSet "), xml.index("</ItemSet>")
        shown = f'weaponSet="{active}"' if 3 in self.sets else 'useSecondWeaponSet="false"'
        xml = (xml[:start] + f'<Item id="7">\n{self.BETTER}\n</Item>\n'
               + f'<ItemSet id="1" {shown} title="Default">' + "".join(slots) + xml[end:])
        self.worker.request("load_build", {"xml": xml, "name": "sceptres"})

    def compare(self, raw: str, **params) -> dict:
        answer = self.worker.request("compare", {"raw": raw, "sets": self.sets,
                                                 "slots": ["Weapon 1", "Weapon 1 Swap"], **params})
        self.assertTrue(answer["known"], answer.get("error"))
        self.assertEqual({r["slot"] for r in answer["results"]},
                         {self.MAIN[n] for n in params.get("sets", self.sets)})
        return answer

    def test_the_same_sceptre_back_changes_no_number(self):
        for off_hand in self.OFF_HANDS:
            self.load(off_hand)
            answer = self.compare(self.SCEPTRE)
            for res in answer["results"]:
                with self.subTest(off_hand=off_hand, slot=res["slot"]):
                    self.assertNotIn("alsoReplaces", res)
                    self.assertGreater(len(res["metrics"]), 60)
                    self.assertEqual(res["metrics"], answer["bases"][res["base"]]["metrics"])
                    self.assertEqual(res["stats"], [])        # no line of PoB's own list either
                    self.assertEqual(res["dps"]["before"], res["dps"]["after"])

    def test_a_better_sceptre_counts_exactly_as_when_it_is_worn(self):
        for off_hand in self.OFF_HANDS:
            self.load(off_hand)
            answer = self.compare(self.BETTER)
            for res in answer["results"]:
                with self.subTest(off_hand=off_hand, slot=res["slot"]):
                    before = answer["bases"][res["base"]]["metrics"]
                    self.assertEqual(res["metrics"]["Life"], before["Life"] + 50)
                    self.assertEqual(res["metrics"]["FireResistTotal"],
                                     before["FireResistTotal"] + 20)
                    for same in ("Armour", "EnergyShield", "Evasion", "Mana", "ColdResistTotal",
                                 "EffectiveBlockChance", "CombinedDPS"):
                        self.assertEqual(res["metrics"].get(same), before.get(same), same)
                    number = next(n for n, s in self.MAIN.items() if s == res["slot"])
                    self.load(off_hand, better_in=number)
                    worn = self.compare(self.BETTER, sets=[number])
                    self.assertEqual(res["metrics"], worn["bases"][res["base"]]["metrics"])

    def test_a_two_handed_weapon_still_removes_the_off_hand(self):
        for off_hand, life in (("shield", 300), ("focus", 500), ("sceptre", 400)):
            self.load(off_hand)
            for raw in (self.GREATCLUB, self.BOW):
                answer = self.compare(raw)
                for res in answer["results"]:
                    with self.subTest(off_hand=off_hand, slot=res["slot"], item=raw.split("\n")[2]):
                        self.assertIn("alsoReplaces", res)
                        before = answer["bases"][res["base"]]["metrics"]["Life"]
                        self.assertEqual(res["metrics"]["Life"], before - life)

    def test_a_bow_keeps_its_quiver_and_a_sceptre_in_its_place_removes_it(self):
        self.worker.request("load_build", {"xml": WEAPONS_BUILD.read_text(encoding="utf-8"),
                                           "name": "bow and quiver"})
        for raw, kept in ((self.SCEPTRE, False), (self.BOW, True)):    # the bow after a sceptre
            answer = self.worker.request("compare", {"raw": raw, "sets": [1], "slots": ["Weapon 1"]})
            res, = answer["results"]
            self.assertEqual("alsoReplaces" in res, not kept)
            before = answer["bases"]["1"]["metrics"]["Life"]           # the old bow's 10 life
            self.assertEqual(res["metrics"]["Life"], before - 10 + 400 - (0 if kept else 200))

    def test_the_build_and_the_next_comparison_are_as_before(self):
        others = (self.MACE, self.GREATCLUB, self.BOW)
        self.load("shield")
        first = [self.compare(raw) for raw in others]
        self.load("shield")
        before = self.worker.request("summary")["metrics"]
        sceptre = self.compare(self.BETTER)
        self.assertEqual(self.worker.request("summary")["metrics"], before)
        self.assertEqual([self.compare(raw) for raw in others], first)
        self.assertEqual(self.compare(self.BETTER), sceptre)
        self.assertEqual(self.worker.request("check_seen")["now"], False)

    def test_pobs_list_is_put_back_after_an_error_too(self):
        self.load("shield")
        before = self.worker.request("summary")["metrics"]
        good = self.compare(self.BETTER, sets=[3 if 3 in self.sets else 1])
        types = self.worker.request("check_types")["listed"]
        self.worker.request("check_fail", {"on": True})
        try:
            with self.assertRaisesRegex(PobError, "made to fail"):
                self.compare(self.BETTER, sets=[3 if 3 in self.sets else 1])
        finally:
            self.worker.request("check_fail", {"on": False})
        listed = "Sceptre" in types                 # a PoB that knows sceptres keeps its entry
        self.assertEqual(self.worker.request("check_seen"), {"during": True, "now": listed})
        self.assertCountEqual(self.worker.request("check_types")["listed"], types)
        self.assertEqual(self.worker.request("summary")["metrics"], before)
        self.assertEqual(self.compare(self.BETTER, sets=[3 if 3 in self.sets else 1]), good)

    def test_sceptres_are_the_only_one_handed_type_missing_from_pobs_list(self):
        self.assertLessEqual(set(self.worker.request("check_types")["missing"]), {"Sceptre"})

    def test_find_upgrades_measures_a_sceptre_beside_its_off_hand(self):
        for off_hand in self.OFF_HANDS:
            self.load(off_hand)
            used = self.compare(self.SCEPTRE)["bases"]
            for number in self.sets:
                # a set the main skill isn't used with (here the shield's Raise Shield in set
                # III): the probe measures another set then, for every weapon, a mace too
                if not used[str(number)]["mainUsed"]:
                    self.assertEqual((off_hand, number), ("shield", 3))
                    continue
                with self.subTest(off_hand=off_hand, set=number):
                    slot = self.MAIN[number]
                    probe = self.worker.request("probe", {"slot": slot, "set": number, "keep": True,
                                                          "lines": ["+50 to maximum Life"]})
                    base = probe["build"]["metrics"]
                    self.assertEqual(probe["current"]["metrics"], base)
                    self.assertEqual(probe["worn"]["metrics"], base)
                    self.assertEqual(probe["keepBase"]["metrics"], base)
                    self.assertEqual(probe["lines"][0]["worn"]["metrics"]["Life"], base["Life"] + 50)
                    # the plain copy and the item without its one line: only its 400 life is gone
                    self.assertEqual(probe["plain"]["metrics"]["Life"], base["Life"] - 400)
                    self.assertEqual(probe["keep"][0]["metrics"]["Life"], base["Life"] - 400)
                    swap = self.worker.request("swap_line", {
                        "slot": slot, "set": number, "index": probe["keep"][0]["index"],
                        "lines": ["+400 to maximum Life", "+300 to maximum Life"]})
                    self.assertEqual(swap["lines"][0]["metrics"], base)
                    self.assertEqual(swap["lines"][1]["metrics"]["Life"], base["Life"] - 100)

    def test_the_tooltip_check_still_calculates_as_pob_does(self):
        """PoB's own tooltip makes the mistake; `keepOffhand` must show the same lines."""
        from windhover.pob.tooltip_check import check_texts
        text = ("Item Class: Sceptres\nRarity: Rare\nTest Sceptre B\nRattling Sceptre\n--------\n"
                "Item Level: 80\n--------\n+450 to maximum Life\n")
        for off_hand in self.OFF_HANDS:
            self.load(off_hand, active=1)       # the check knows sets I and II
            result = check_texts(self.worker, [("sceptre", text)],
                                 self.worker.request("summary")["weaponSet"])
            self.assertGreater(result.lines, 0)
            self.assertEqual([m.describe() for m in result.mismatches], [], off_hand)


STAFF_CURSE_BUILD = tests.FIXTURES / "pob" / "staff_curse_build.xml"


@unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
class RealWeaponSetDpsTests(unittest.TestCase):
    """1.0.2.12, the user's report of 2026-12-17: with a staff, weapon set II showed "+128.9 %
    DPS" and the ★ though the main skill is never cast from set II. On a made-up build like
    theirs (tests/fixtures/pob/staff_curse_build.xml: Essence Drain on set 1 only, a curse on
    set 2 only), with the installed PoB: the bridge says per set whether the main skill is
    used and how many weapons the set holds; such a set's DPS is "—" and never gets the ★."""

    @classmethod
    def setUpClass(cls):
        cls.worker = PobWorker(REAL_POB)
        cls.worker.start()
        cls.xml = STAFF_CURSE_BUILD.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.worker.close()

    def compare(self, xml):
        from windhover.pob.view import from_raw
        self.worker.request("load_build", {"xml": xml, "name": "staff"})
        text = ("Item Class: Staves\nRarity: Rare\nProbe\nAshen Staff\n--------\n"
                "Item Level: 80\n--------\n+30 to maximum Life\n80% increased Spell Damage\n")
        raw = self.worker.request("compare", {"raw": to_pob_text(text), "sets": [1, 2],
                                              "slots": WEAPON_SLOTS})
        self.assertTrue(raw["known"], raw.get("error"))
        return raw, from_raw(raw)

    def test_a_set_used_only_for_curses_shows_no_dps(self):
        raw, result = self.compare(self.xml)
        one, two = raw["bases"]["1"], raw["bases"]["2"]
        self.assertEqual((one["mainUsed"], one["weapons"], one["skill"]),
                         (True, 1, "Essence Drain"))
        self.assertEqual((two["mainUsed"], two["weapons"]), (False, 1))
        by_set = {s.weapon_set: s for s in result.slots}
        self.assertEqual(by_set[2].dps_off, "Essence Drain isn't used with this weapon set")
        self.assertEqual(by_set[1].dps_off, "")
        self.assertIs(result.best, by_set[1])
        self.assertGreater(by_set[1].dps.pct, 0)          # 80 % spell damage against 40 %
        self.assertGreater(by_set[2].delta_of("Life"), 0)  # set II's defences still shown

    def test_an_empty_set_two_with_the_main_skill_on_every_set(self):
        """As the user's build file: set II empty, every group switched on for every set."""
        xml = (self.xml.replace('<Slot name="Weapon 1 Swap" itemId="2"/>', "")
               .replace('set1="true" set2="false" set3="false"',
                        'set1="true" set2="true" set3="true"'))
        raw, result = self.compare(xml)
        self.assertEqual((raw["bases"]["2"]["mainUsed"], raw["bases"]["2"]["weapons"]),
                         (True, 0))
        by_set = {s.weapon_set: s for s in result.slots}
        self.assertEqual(by_set[2].dps_off, "Weapon set II is empty in your Path of Building "
                                            "build: Essence Drain is played with set I")
        self.assertGreater(by_set[2].dps.pct or 0, by_set[1].dps.pct)   # what misled before
        self.assertIs(result.best, by_set[1])


@unittest.skipUnless(HAVE_POB, "Path of Building (PoE2) and a saved build aren't installed")
class RealWorkingCopyTests(unittest.TestCase):
    """'Equip' with the real PoB: the item is then in the build (comparing it again
    in that slot changes nothing), Undo gives the PoB file's numbers back, and the PoB file
    is unchanged throughout."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.build_hash = hashlib.sha1(REAL_BUILD.read_bytes()).hexdigest()
        self.engine = PobComparer(REAL_POB, REAL_BUILD, working_folder=self.tmp / "pob")

    def tearDown(self):
        self.engine.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(hashlib.sha1(REAL_BUILD.read_bytes()).hexdigest(), self.build_hash)

    def test_equip_counts_the_item_and_undo_restores_the_build(self):
        text = (FIXTURES / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
        before = self.engine.compare_raw(text)
        slot = from_raw(before).best.slot
        state = self.engine.equip(text, slot)
        self.assertEqual([s for s, _ in state.slots], [slot])
        after = self.engine.compare_raw(text)
        self.assertTrue(self.engine.loaded.from_working_copy)
        same = next(r for r in after["results"] if r["slot"] == slot)
        self.assertEqual(same["metrics"], after["base_metrics"])        # already worn
        self.assertNotEqual(after["base_metrics"], before["base_metrics"])
        self.assertFalse(self.engine.undo_equip().active)
        again = self.engine.compare_raw(text)
        self.assertFalse(self.engine.loaded.from_working_copy)
        self.assertEqual(again["base_metrics"], before["base_metrics"])  # the PoB file's


if __name__ == "__main__":
    unittest.main()
