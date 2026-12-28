"""The PoB comparison for the app and tools/pob_compare.py: worker + build file + working copy.

- The worker (pob/client.py) is started on the first comparison and stopped by `stop()`
  (the app calls it after the idle time and on quit).
- The build is (re)loaded into the worker only when needed: on the first comparison, when
  the build file's time or size changed (looked at only when a comparison starts: no file
  watcher), or when the working copy changed.
- A comparison works on item text the build comparison press (Ctrl+Alt+B) already read:
  no copy, no clipboard, no input. Blocking: the app runs it on a worker thread;
  `cancelled()` is checked between steps, so a new press drops the old comparison.
- `close()` (the app quits, or the folder or build changed) ends the worker for good.
"""
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .. import system
from .build_file import BuildInfo, Fingerprint, WorkingCopy, read_build
from .client import PobError, PobWorker
from .rules import PobRules, item_class_of, load_rules, slots_for, to_pob_text, wearable
from .view import CompareResult, from_raw

REQUIRED_FILES = ("Launch.lua", "Modules/Main.lua", "Modules/Build.lua",
                  "Classes/Item.lua", "manifest.xml")


class Cancelled(Exception):
    pass


def default_pob_folder() -> Path | None:
    """Where PoB for PoE2's installer puts it, whether or not it exists."""
    return system.path_of_building.default_folder()


def check_pob_folder(folder: Path | str | None) -> str:
    """'' when the folder looks like an installed PoB for PoE2, else what is wrong."""
    if system.path_of_building.missing:
        return system.path_of_building.missing.rstrip(".")
    if not folder:
        return "No Path of Building folder chosen"
    folder = Path(folder)
    if not folder.is_dir():
        return "The Path of Building folder doesn't exist"
    needed = (*REQUIRED_FILES, system.path_of_building.LUA_LIBRARY)
    missing = [f for f in needed if not (folder / f).is_file()]
    if missing:
        return "Not a Path of Building folder (missing " + ", ".join(missing) + ")"
    manifest = (folder / "manifest.xml").read_text(encoding="utf-8", errors="replace")
    if "PathOfBuilding-PoE2" not in manifest:
        return "This is Path of Building for PoE1, not for PoE2"
    return ""


def pob_version(folder: Path) -> tuple[str, str]:
    """(version, release date) from the installed PoB's manifest and changelog."""
    folder = Path(folder)
    version, date = "", ""
    try:
        m = re.search(r'<Version [^>]*number="([^"]+)"',
                      (folder / "manifest.xml").read_text(encoding="utf-8", errors="replace"))
        version = m.group(1) if m else ""
        head = (folder / "changelog.txt").read_text(encoding="utf-8", errors="replace")[:400]
        m = re.search(r"VERSION\[([^\]]+)\]\[(\d{4})/(\d{2})/(\d{2})\]", head)
        if m and (not version or m.group(1) == version):
            date = f"{m.group(2)}-{m.group(3)}-{m.group(4)}"
    except OSError:
        pass
    return version, date


def latest_tree_version(folder: Path) -> str:
    """PoB's newest passive tree version, e.g. '0_5' (GameVersions.lua)."""
    try:
        text = (Path(folder) / "GameVersions.lua").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"treeVersionList\s*=\s*\{([^}]*)\}", text)
    if not m:
        return ""
    versions = re.findall(r'"(\d+_\d+)"', m.group(1))
    return versions[-1] if versions else ""


def outdated_warning(folder: Path, rules: PobRules | None = None,
                     now: float | None = None) -> str:
    """A warning when the game is on a newer patch than PoB's newest tree, else ''."""
    from datetime import datetime
    rules = rules or load_rules()
    tree = latest_tree_version(folder)
    if not tree:
        return ""
    now = now if now is not None else time.time()
    game = ""
    for version, start in rules.patches:
        if start is None or datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp() <= now:
            game = version
    def num(v: str) -> tuple[int, ...]:
        return tuple(int(p) for p in re.split(r"[._]", v) if p.isdigit())
    if game and num(game) > num(tree):
        version, date = pob_version(folder)
        made = f" ({date})" if date else ""
        return (f"Path of Building {version}{made} only knows the game up to "
                f"{tree.replace('_', '.')}; the game is on {game}. New items, mods and skills "
                "may be missing or wrong until PoB updates.")
    return ""


@dataclass
class WorkingState:
    """The working copy as the build comparison window and Settings show it."""
    slots: list            # (slot, item name) that differ from the PoB file; [] = not in use
    newer_file: bool       # the PoB file was saved again after the copy was made (ask)
    undo: str = ""         # what Undo would take back ("Ring 2: Plague Whorl"), '' = nothing

    @property
    def active(self) -> bool:
        return bool(self.slots)


@dataclass
class LoadedBuild:
    source: Path
    info: BuildInfo
    fingerprint: Fingerprint | None
    from_working_copy: bool
    working_changes: int
    summary: dict


class PobComparer:
    """One per app. Not Qt; thread-safe for one comparison at a time."""

    def __init__(self, pob_folder: Path, build_path: Path, working_folder: Path | None,
                 rules: PobRules | None = None, worker_factory=None):
        self.pob_folder = Path(pob_folder)
        self.build_path = Path(build_path)
        self.rules = rules or load_rules()
        self.working = WorkingCopy(working_folder, self.build_path) if working_folder else None
        self.sets: dict | None = None
        """The Build page's item set, skill set and tree for this build (None = the ones
        active in the PoB file); applied in memory before the build is loaded."""
        self._worker_factory = worker_factory or (lambda: PobWorker(self.pob_folder))
        self.worker: PobWorker | None = None
        self.closed = False
        """close() was called: no worker is ever started again (the app quits, or the
        folder or build changed and this comparer is dropped)."""
        self.loaded: LoadedBuild | None = None
        self._loaded_key = None
        self._lock = threading.Lock()
        self.last_used = time.monotonic()
        self.timings: dict[str, float] = {}
        self.dps_choice: dict | None = None
        """The skill the DPS tile follows (the Build page, per build): None = the build's own
        main skill, {"full": True} = PoB's Full DPS, {"group": …, "skill": …} = that skill.
        Applied in the worker's memory only; the PoB file is never written."""
        self.dps_found = True
        """False when the chosen skill isn't in the build (any more): the main skill is used."""
        self._applied_dps: tuple | None = None
        self.rank_mode = "balanced"
        """Which slot is best: balanced, dps or ehp (view.rank)."""

    # --- lifecycle ---------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self.worker is not None and self.worker.alive

    def stop(self) -> None:
        """Ends the worker (the next comparison starts it again). Not locked: it may end a
        worker a comparison on another thread is waiting for (that one then fails)."""
        worker, self.worker = self.worker, None
        self.loaded, self._loaded_key = None, None
        self._applied_dps = None
        if worker is not None:
            worker.close()

    def close(self) -> None:
        """Ends the worker for good. A comparison that hasn't started its worker yet won't
        (closed is set before the worker is looked at, and _ensure_worker looks at closed
        again after creating one), so nothing is left running after the app quits."""
        self.closed = True
        self.stop()

    def _timeout(self, key: str, default: float) -> float:
        return float(self.rules.worker.get(key, default))

    def _ensure_worker(self) -> PobWorker:
        if self.closed:
            raise PobError("closed", "Path of Building was stopped.")
        if self.worker is None or not self.worker.alive:
            self.loaded, self._loaded_key = None, None
            worker = self.worker = self._worker_factory()
            if self.closed:   # close() ran meanwhile and may not have seen this worker
                self.worker = None
                worker.close()
                raise PobError("closed", "Path of Building was stopped.")
            t = time.perf_counter()
            worker.start(self._timeout("start_timeout_s", 60))
            self.timings["start"] = time.perf_counter() - t
            if self.closed:
                worker.close()
                raise PobError("closed", "Path of Building was stopped.")
        return self.worker

    # --- the build ---------------------------------------------------------------------
    def uses_working_copy(self) -> bool:
        return bool(self.working and self.working.applies_to(self.build_path))

    def ensure_build(self, cancelled=lambda: False) -> LoadedBuild:
        """Loads the build into the worker if it isn't loaded or has changed."""
        worker = self._ensure_worker()
        fp = Fingerprint.of(self.build_path)
        if fp is None:
            raise PobError("start", f"The build file can't be read: {self.build_path}")
        use_copy = self.uses_working_copy()
        key = (str(self.build_path), fp, use_copy,
               len(self.working.changes) if use_copy else 0,
               self.working.changes[-1].at if use_copy else 0,
               tuple(sorted((self.sets or {}).items())))
        if self.loaded is not None and key == self._loaded_key:
            return self.loaded
        if cancelled():
            raise Cancelled()
        text, info, fp = read_build(self.build_path)
        if use_copy:
            text = self.working.xml(self.sets)
        elif self.sets:
            from .builds import apply_sets
            text = apply_sets(text, self.sets)
        if use_copy or self.sets:
            info = BuildInfo.from_xml(text, name=self.build_path.stem, saved_at=info.saved_at)
        t = time.perf_counter()
        # the numbers of data/pob_stats.json besides the bridge's own (All stats, goals)
        from .numbers import catalogue
        worker.request("set_keys", {"keys": catalogue().output_keys()},
                       timeout=self._timeout("load_timeout_s", 60))
        summary = worker.request("load_build", {"xml": text, "name": self.build_path.stem},
                                 timeout=self._timeout("load_timeout_s", 60))
        self.timings["load"] = time.perf_counter() - t
        self.loaded = LoadedBuild(self.build_path, info, fp, use_copy,
                                  len(self.working.changes) if use_copy else 0, summary)
        self._loaded_key = key
        self._applied_dps = None
        self._apply_dps(worker)
        return self.loaded

    def _apply_dps(self, worker: PobWorker) -> None:
        """Sets the chosen DPS skill in the worker when it differs from what applies there."""
        choice = self.dps_choice or {}
        key = tuple(sorted(choice.items()))
        if key == self._applied_dps:
            return
        answer = worker.request("set_dps_skill", dict(choice),
                                timeout=self._timeout("load_timeout_s", 60))
        if choice.get("full"):
            self.dps_found = answer.get("mode") == "full"
        elif choice.get("skill"):
            self.dps_found = bool(answer.get("found"))
        else:
            self.dps_found = True
        if self.loaded is not None:
            self.loaded.summary["mainSkill"] = answer.get("mainSkill")
            self.loaded.summary["dpsMode"] = answer.get("mode")
        self._applied_dps = key

    def set_sets(self, sets: dict | None) -> None:
        """The Build page's item set, skill set and tree; used from the next load."""
        self.sets = dict(sets) if sets else None

    def state_key(self) -> tuple:
        """What the build's numbers depend on: the file, the working copy, the sets and the
        DPS skill (a Recalculate result is shown only while this is the same)."""
        use_copy = self.uses_working_copy()
        return (str(self.build_path), Fingerprint.of(self.build_path), use_copy,
                len(self.working.changes) if use_copy else 0,
                self.working.changes[-1].at if use_copy else 0,
                tuple(sorted((self.sets or {}).items())),
                tuple(sorted((self.dps_choice or {}).items())))

    def recalculate(self, cancelled=lambda: False) -> dict:
        """The Build page's Recalculate: the build as comparisons use it (working copy, sets,
        DPS skill) loaded into PoB, and PoB's own numbers for it ({"metrics", "mainSkill",
        "dpsMode", "key"}). Starts the worker (only on that click)."""
        with self._lock:
            key = self.state_key()
            self.ensure_build(cancelled)
            worker = self.worker
            if worker is None:
                raise PobError("closed", "Path of Building was stopped")
            self._apply_dps(worker)
            answer = worker.request("summary", {}, timeout=self._timeout("load_timeout_s", 60))
            self.last_used = time.monotonic()
            # weaponSet: the set PoB calculated (the file's active one; All stats says so);
            # at: when, for "calculated at 14:32" (v0.48.0)
            return {"metrics": answer.get("metrics") or {}, "mainSkill": answer.get("mainSkill"),
                    "dpsMode": answer.get("dpsMode"), "key": key,
                    "weaponSet": answer.get("weaponSet"), "at": time.time(),
                    "skillFlags": answer.get("skillFlags")}

    def set_dps_choice(self, choice: dict | None) -> None:
        """The Build page's DPS skill; applied before the next comparison."""
        self.dps_choice = dict(choice) if choice else None

    # --- comparing ---------------------------------------------------------------------
    def compare_raw(self, item_text: str, cancelled=lambda: False,
                    fill: dict | None = None) -> dict:
        with self._lock:
            self.ensure_build(cancelled)
            worker = self.worker   # stop() from the UI thread may clear it meanwhile
            if worker is None:
                raise PobError("closed", "Path of Building was stopped")
            if cancelled():
                raise Cancelled()
            self._apply_dps(worker)
            cls = item_class_of(item_text)
            params = {"raw": to_pob_text(item_text, self.rules)}
            slots = slots_for(cls, self.rules)
            if slots is not None:
                params["slots"] = list(slots)
            if slots is None or any(s.startswith("Weapon") for s in slots):
                params["allSets"] = True    # weapons: every weapon set (PoB 0.25.0: up to
                                            # three), each against its own
            if fill:
                params["fill"] = dict(fill)   # the upgrade search's runes and quality
            t = time.perf_counter()
            raw = worker.request("compare", params,
                                      timeout=self._timeout("compare_timeout_s", 30))
            self.timings["compare"] = time.perf_counter() - t
            self.last_used = time.monotonic()
            return raw

    def probe(self, slot: str, lines: list[str], weapon_set: int | None = None,
              base: str | None = None, cancelled=lambda: False, progress=None,
              batch: int = 12, keep: bool = False) -> dict:
        """The upgrade search's stat ranking (pob/upgrade.py): the slot's plain item (or
        `base`, the text of a plain base for an empty slot) alone and with each line added,
        in batches (cancelled() is looked at between them, progress(done, total) after
        each). Answers the bridge's probe with every batch's lines joined. `keep` (v0.63.0):
        the first batch also measures the current item without each of its lines ("keep",
        "keepBase")."""
        out: dict | None = None
        done: list = []
        total = len(lines)
        step = max(1, int(batch))
        for start in range(0, max(total, 1), step):
            if cancelled():
                raise Cancelled()
            with self._lock:
                self.ensure_build(cancelled)
                worker = self.worker
                if worker is None:
                    raise PobError("closed", "Path of Building was stopped")
                self._apply_dps(worker)
                params = {"slot": slot, "lines": list(lines[start:start + step])}
                if keep and start == 0:
                    params["keep"] = True
                if weapon_set:
                    params["set"] = int(weapon_set)
                if base:
                    params["base"] = base
                t = time.perf_counter()
                answer = worker.request("probe", params,
                                        timeout=self._timeout("compare_timeout_s", 30))
                spent = time.perf_counter() - t
                self.timings["probe"] = (self.timings.get("probe", 0.0) if start else 0.0) + spent
                self.last_used = time.monotonic()
            if not answer.get("known"):
                return answer
            if out is None:
                out = answer
            done += answer.get("lines") or []
            if progress is not None:
                progress(min(len(done), total), total)
        out = dict(out or {})
        out["lines"] = done
        return out

    def swap_line(self, slot: str, index: int, lines: list[str],
                  weapon_set: int | None = None, cancelled=lambda: False) -> list:
        """The worn item with its explicit line `index` (the bridge's own count, a Keep
        entry's "index") replaced by each of `lines`, one at a time (v1.0.0.16, the cap
        search of pob/upgrade.py): the bridge's answers, [] when it couldn't."""
        with self._lock:
            self.ensure_build(cancelled)
            worker = self.worker
            if worker is None:
                raise PobError("closed", "Path of Building was stopped")
            if cancelled():
                raise Cancelled()
            self._apply_dps(worker)
            params = {"slot": slot, "index": int(index), "lines": list(lines)}
            if weapon_set:
                params["set"] = int(weapon_set)
            answer = worker.request("swap_line", params,
                                    timeout=self._timeout("compare_timeout_s", 30))
            self.last_used = time.monotonic()
        found = answer.get("lines") if isinstance(answer, dict) and answer.get("known") else None
        return found if isinstance(found, list) else []

    def compare_in(self, item_text: str, slot: str, weapon_set: int | None = None,
                   extra: dict | None = None, cancelled=lambda: False) -> dict:
        """One listing against one slot (the upgrade search): the bridge's compare with that
        slot only (and that weapon set), plus `extra` (runes, quality: Part 6)."""
        with self._lock:
            self.ensure_build(cancelled)
            worker = self.worker
            if worker is None:
                raise PobError("closed", "Path of Building was stopped")
            if cancelled():
                raise Cancelled()
            self._apply_dps(worker)
            params = {"raw": to_pob_text(item_text, self.rules), "slots": [slot]}
            if weapon_set:
                params["sets"] = [int(weapon_set)]
            params.update(extra or {})
            raw = worker.request("compare", params,
                                 timeout=self._timeout("compare_timeout_s", 30))
            self.last_used = time.monotonic()
            return raw

    def compare(self, item_text: str, cancelled=lambda: False,
                fill: dict | None = None) -> CompareResult:
        """The comparison for the build comparison window. Raises PobError or Cancelled.
        `fill`: the upgrade search's "Use my runes" / "20 % quality" (Part 6)."""
        t = time.perf_counter()
        if not wearable(item_class_of(item_text), self.rules):
            return CompareResult("not_wearable", "Not something a character wears")
        raw = self.compare_raw(item_text, cancelled, fill)
        result = from_raw(raw, self.rules.not_mods, self.rank_mode,
                          sent=to_pob_text(item_text, self.rules))
        result.elapsed = time.perf_counter() - t
        return result

    # --- the working copy (userdata/pob; the PoB file is never written) -------------------
    def working_state(self) -> WorkingState:
        with self._lock:
            return self._working_state()

    def _working_state(self) -> WorkingState:
        if not self.uses_working_copy():
            return WorkingState([], False)
        last = self.working.changes[-1]
        return WorkingState(self.working.differing_slots(self.sets),
                            self.working.source_changed(self.build_path),
                            f"{last.slot}: {last.item_name or 'the item'}")

    def newer_file(self) -> bool:
        """The PoB file was saved again after items were equipped here (a stat, no lock)."""
        return bool(self.working and self.working.source_changed(self.build_path))

    def undo_equip(self) -> WorkingState:
        with self._lock:
            if self.uses_working_copy():
                self.working.undo()
                if not self.working.has_changes:
                    self.working.reset()
            return self._working_state()

    def undo_slot(self, slot: str) -> WorkingState:
        """Undo for one slot (the Build page's gear list)."""
        with self._lock:
            if self.uses_working_copy():
                self.working.undo_slot(slot)
            return self._working_state()

    def reset_working(self) -> WorkingState:
        """Back to the PoB file: the working copy is deleted."""
        with self._lock:
            if self.working is not None:
                self.working.reset()
            return self._working_state()

    def keep_working(self) -> WorkingState:
        """The PoB file changed, the user chose to keep the copy (its own snapshot)."""
        with self._lock:
            if self.uses_working_copy():
                self.working.keep(self.build_path)
            return self._working_state()

    def equip(self, item_text: str, slot: str) -> WorkingState:
        """'Equip': puts the item into the working copy (never the PoB file)."""
        if self.working is None:
            raise RuntimeError("no working copy folder")
        with self._lock:
            self.ensure_build()
            worker = self.worker
            if worker is None:
                raise PobError("closed", "Path of Building was stopped")
            parsed = worker.request("parse_item", {"raw": to_pob_text(item_text, self.rules),
                                                   "slot": slot})
            if not parsed.get("known"):
                raise PobError("lua", parsed.get("error") or "unknown base")
            text, _info, _fp = read_build(self.build_path)
            # the off-hand PoB's own rule says can't stay with it (a quiver stays with a bow)
            cleared = [parsed["displaces"]] if parsed.get("displaces") else []
            source_xml = self.working.base_xml if self.uses_working_copy() else text
            self.working.equip(self.build_path, source_xml, slot, parsed["raw"],
                               parsed.get("name") or "", cleared)
            self.last_used = time.monotonic()
            return self._working_state()
