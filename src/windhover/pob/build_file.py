"""The user's Path of Building build file (read only) and the overlay's own working copy of it.

- `BuildInfo.from_xml`: what is compared, read from the build file itself (name, level,
  class, main skill, item set, skill set, tree) for Settings and the build comparison window.
- `WorkingCopy` (userdata/pob/working/, one file per build since v0.32.0): "Equip"
  puts an item into the overlay's copy of that build, so the next comparison uses it. It keeps the PoB file's text as it was when the first change
  was made, the changes in order (for undo), and the PoB file's time and size then. It never
  writes to the PoB file or the PoB folder (`_check_target` refuses any path outside its own
  folder). When the PoB file is saved again in PoB while the copy has changes, the app asks
  which one to use (`source_changed`).
No Qt, no PoB process: plain XML.
"""
import hashlib
import json
import os
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Fingerprint:
    mtime_ns: int
    size: int

    @classmethod
    def of(cls, path: Path) -> "Fingerprint | None":
        try:
            st = Path(path).stat()
        except OSError:
            return None
        return cls(st.st_mtime_ns, st.st_size)


@dataclass(frozen=True)
class SkillChoice:
    """One skill of the build's active skill set, for the Build page's DPS skill list."""
    index: int          # the socket group's position in the skill set (1-based, as PoB's)
    label: str          # the group's label in PoB ("" when it has none)
    skill: str          # the active skill's name
    enabled: bool = True
    full_dps: bool = False
    main: bool = False  # PoB's own main skill

    def key(self) -> dict:
        return {"index": self.index, "group": self.label, "skill": self.skill}

    def text(self) -> str:
        label = self.label if self.label and self.label != self.skill else ""
        out = f"{label}: {self.skill}" if label else self.skill
        if not self.enabled:
            out += " (disabled in PoB)"
        return out


def skill_texts(skills: list[SkillChoice]) -> list[str]:
    """The Build page's list texts; a skill in several groups gets its group number."""
    texts = [s.text() for s in skills]
    counts = {t: texts.count(t) for t in texts}
    return [f"{t} · group {s.index}" if counts[t] > 1 else t for t, s in zip(texts, skills)]


@dataclass
class BuildInfo:
    name: str = ""
    level: int | None = None
    class_name: str = ""
    ascendancy: str = ""
    main_skill: str = ""
    item_set: str = ""
    skill_set: str = ""
    tree: str = ""
    tree_version: str = ""
    weapon_set: int = 1
    saved_at: float | None = None      # the file's modification time (epoch seconds)
    skills: list[SkillChoice] = field(default_factory=list)
    uses_full_dps: bool = False        # some enabled group is in PoB's Full DPS

    @classmethod
    def from_xml(cls, text: str, name: str = "", saved_at: float | None = None) -> "BuildInfo":
        root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
        info = cls(name=name, saved_at=saved_at)
        build = root.find("Build")
        if build is not None:
            info.level = _int(build.get("level"))
            info.class_name = build.get("className") or ""
            info.ascendancy = build.get("ascendClassName") or ""
            if info.ascendancy in ("None", "nil"):
                info.ascendancy = ""
        items = root.find("Items")
        if items is not None:
            active = items.get("activeItemSet") or "1"
            for item_set in items.findall("ItemSet"):
                if item_set.get("id") == active:
                    info.item_set = item_set.get("title") or "Default"
                    # PoB 0.25.0 (2026-12-11) saves weaponSet="2"; before, the flag
                    number = _int(item_set.get("weaponSet"))
                    info.weapon_set = number if number in (1, 2, 3) else (
                        2 if item_set.get("useSecondWeaponSet") == "true" else 1)
        skills = root.find("Skills")
        main_group = _int(build.get("mainSocketGroup")) if build is not None else None
        if skills is not None:
            active = skills.get("activeSkillSet") or "1"
            sets = skills.findall("SkillSet") or [skills]
            for skill_set in sets:
                if skill_set is skills or skill_set.get("id") == active:
                    info.skill_set = skill_set.get("title") or "Default"
                    groups = skill_set.findall("Skill")
                    if main_group and 0 < main_group <= len(groups):
                        info.main_skill = _main_gem(groups[main_group - 1])
                    info.skills = _skill_choices(groups, main_group)
                    info.uses_full_dps = any(
                        g.get("includeInFullDPS") == "true" and g.get("enabled") != "false"
                        for g in groups)
        tree = root.find("Tree")
        if tree is not None:
            specs = tree.findall("Spec")
            index = _int(tree.get("activeSpec")) or 1
            if 0 < index <= len(specs):
                spec = specs[index - 1]
                info.tree = spec.get("title") or "Default"
                info.tree_version = spec.get("treeVersion") or ""
        return info

    def describe(self, now: float | None = None) -> list[str]:
        """What is compared, for Settings: who, the main skill, the sets and tree in use."""
        who = " ".join(p for p in (f"level {self.level}" if self.level else "",
                                    self.ascendancy or self.class_name) if p)
        first = " · ".join(p for p in (self.name, who) if p)
        age = self.age_text(now)
        if age:
            first += f" · saved {age}"
        lines = [first]
        if self.main_skill:
            lines.append(f"Main skill: {self.main_skill}")
        sets = []
        if self.item_set:
            sets.append(f"item set “{self.item_set}” (weapon set {self.weapon_set})")
        if self.skill_set:
            sets.append(f"skill set “{self.skill_set}”")
        if self.tree:
            version = self.tree_version.replace("_", ".")
            sets.append(f"tree “{self.tree}”" + (f" ({version})" if version else ""))
        if sets:
            lines.append("Uses the " + ", ".join(sets) + ", as saved in the build.")
        return lines

    def age_text(self, now: float | None = None) -> str:
        if self.saved_at is None:
            return ""
        seconds = max(0, (now or time.time()) - self.saved_at)
        if seconds < 3600:
            return f"{int(seconds // 60)} min ago"
        if seconds < 2 * 86400:
            return f"{int(seconds // 3600)} h ago"
        return f"{int(seconds // 86400)} days ago"


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _main_gem(group: ET.Element) -> str:
    label = group.get("label") or ""
    index = _int(group.get("mainActiveSkill")) or 1
    actives = _active_gems(group)
    gem = actives[index - 1] if 0 < index <= len(actives) else (actives[0] if actives else None)
    if gem is not None:
        name = _gem_name(gem, label)
        if name:
            return name
    return label


def _active_gems(group: ET.Element) -> list[ET.Element]:
    return [g for g in group.findall("Gem")
            if not (g.get("skillId") or "").startswith("Support")
            and "SupportGem" not in (g.get("gemId") or "")]


def _gem_name(gem: ET.Element, label: str) -> str:
    """A gem's skill name; a skill PoB adds itself (no gem id, e.g. the "On Kill Monster
    Explosion" group) is named by its group's label, as PoB shows it."""
    if gem.get("nameSpec"):
        return gem.get("nameSpec")
    if label and not gem.get("gemId"):
        return label
    return _skill_name(gem.get("skillId") or "")


def _skill_choices(groups: list[ET.Element], main_group: int | None) -> list[SkillChoice]:
    """Every active skill of the skill set, in PoB's order (supports left out)."""
    out: list[SkillChoice] = []
    for index, group in enumerate(groups, start=1):
        label = (group.get("label") or "").strip()
        enabled = group.get("enabled") != "false"
        full = group.get("includeInFullDPS") == "true"
        main_active = _int(group.get("mainActiveSkill")) or 1
        names = []
        for gem in _active_gems(group):
            if gem.get("enabled") == "false":
                continue
            name = _gem_name(gem, label)
            if name:
                names.append(name)
        if not names and label:
            names = [label]
        for position, name in enumerate(names, start=1):
            out.append(SkillChoice(index, label, name, enabled, full,
                                   main=index == main_group and position == main_active))
    return out


def _skill_name(skill_id: str) -> str:
    """'TwisterPlayer' -> 'Twister' (only when the file has no nameSpec)."""
    name = skill_id[:-len("Player")] if skill_id.endswith("Player") else skill_id
    out = ""
    for i, ch in enumerate(name):
        if ch.isupper() and i and not name[i - 1].isupper():
            out += " "
        out += ch
    return out


def read_build(path: Path) -> tuple[str, BuildInfo, Fingerprint | None]:
    """Reads the PoB build file (never writes it)."""
    path = Path(path)
    fp = Fingerprint.of(path)
    text = path.read_text(encoding="utf-8")
    info = BuildInfo.from_xml(text, name=path.stem,
                              saved_at=(fp.mtime_ns / 1e9) if fp else None)
    return text, info, fp


# --- the working copy ------------------------------------------------------------------------

@dataclass
class Change:
    slot: str
    item_name: str
    item_raw: str
    cleared: list[str] = field(default_factory=list)   # also emptied (a two-hander's off-hand)
    at: float = 0.0


def _active_item_set(root: ET.Element) -> ET.Element:
    items = root.find("Items")
    if items is None:
        raise ValueError("the build has no items")
    active = items.get("activeItemSet") or "1"
    for item_set in items.findall("ItemSet"):
        if item_set.get("id") == active:
            return item_set
    raise ValueError("the build's active item set wasn't found")


def apply_changes(xml_text: str, changes: list[Change]) -> str:
    """The build with the changes made in its active item set (new items get new ids)."""
    if not changes:
        return xml_text
    root = ET.fromstring(xml_text.encode("utf-8"))
    items = root.find("Items")
    item_set = _active_item_set(root)
    next_id = max([_int(i.get("id")) or 0 for i in items.findall("Item")] + [0]) + 1
    for change in changes:
        item = ET.SubElement(items, "Item", {"id": str(next_id)})
        item.text = "\n" + change.item_raw.strip() + "\n"
        _set_slot(item_set, change.slot, next_id)
        for other in change.cleared:
            _set_slot(item_set, other, 0)
        next_id += 1
    return ET.tostring(root, encoding="unicode")


def _set_slot(item_set: ET.Element, name: str, item_id: int) -> None:
    for slot in item_set.findall("Slot"):
        if slot.get("name") == name:
            slot.set("itemId", str(item_id))
            return
    ET.SubElement(item_set, "Slot", {"name": name, "itemId": str(item_id)})


def slot_items(xml_text: str) -> dict[str, str]:
    """Slot name -> the item's text in the active item set (empty slots left out)."""
    root = ET.fromstring(xml_text.encode("utf-8"))
    items = root.find("Items")
    texts = {i.get("id"): (i.text or "").strip() for i in items.findall("Item")}
    out = {}
    for slot in _active_item_set(root).findall("Slot"):
        text = texts.get(slot.get("itemId") or "0")
        if text:
            out[slot.get("name")] = text
    return out


def working_key(source) -> str:
    """The working copy's file name for a build file (its normalised path, hashed)."""
    norm = os.path.normcase(os.path.abspath(str(source)))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


class WorkingCopy:
    """The overlay's copy of a build with items the user equipped. With `source` (the app):
    userdata/pob/working/<key>.json, one per build, so each build keeps its own changes; a
    copy in the single file of v0.28.0-v0.31 (userdata/pob/working.json) that belongs to
    this build is taken over and that file removed on the next save. Without `source` (the
    tool, older tests): the single file."""

    MAX_CHANGES = 50

    def __init__(self, folder: Path, source: Path | None = None):
        self.folder = Path(folder)
        self.legacy_path = self.folder / "working.json"
        self.path = (self.legacy_path if source is None
                     else self.folder / "working" / f"{working_key(source)}.json")
        self._adopted_legacy = False
        self.source: str = ""
        self.source_fp: Fingerprint | None = None
        self.base_xml: str = ""
        self.changes: list[Change] = []
        self._load()

    # --- state -------------------------------------------------------------------------
    @property
    def has_changes(self) -> bool:
        return bool(self.changes)

    def applies_to(self, source: Path) -> bool:
        return self.has_changes and _same_path(self.source, source)

    def source_changed(self, source: Path) -> bool:
        """True when the PoB file was saved again after the copy was made (ask the user)."""
        return self.applies_to(source) and Fingerprint.of(source) != self.source_fp

    def xml(self, sets: dict | None = None) -> str:
        """The build with the changes, made in the chosen item set (`sets`, the Build page's
        choice; None = the one active in the PoB file)."""
        from .builds import apply_sets
        return apply_changes(apply_sets(self.base_xml, sets), self.changes)

    def differing_slots(self, sets: dict | None = None) -> list[tuple[str, str]]:
        """(slot, item name) for every slot that differs from the PoB file, in slot order."""
        if not self.changes:
            return []
        from .builds import apply_sets
        base = apply_sets(self.base_xml, sets)
        before = slot_items(base)
        after = slot_items(apply_changes(base, self.changes))
        out = []
        for slot in sorted(set(before) | set(after)):
            if before.get(slot) != after.get(slot):
                name = next((c.item_name for c in reversed(self.changes) if c.slot == slot), "")
                out.append((slot, name or "(empty)"))
        return out

    # --- changes -----------------------------------------------------------------------
    def equip(self, source: Path, source_xml: str, slot: str, item_raw: str, item_name: str,
              cleared: list[str] | None = None) -> None:
        if not self.applies_to(source):
            self.source = str(source)
            self.source_fp = Fingerprint.of(source)
            self.base_xml = source_xml
            self.changes = []
        self.changes.append(Change(slot, item_name, item_raw, list(cleared or []), time.time()))
        self.changes = self.changes[-self.MAX_CHANGES:]
        apply_changes(self.base_xml, self.changes)     # fails here, not at the next load
        self._save()

    def undo(self) -> Change | None:
        if not self.changes:
            return None
        change = self.changes.pop()
        self._save()
        return change

    def touching(self, slot: str) -> list[Change]:
        """The changes that put an item into `slot` or emptied it."""
        return [c for c in self.changes if c.slot == slot or slot in c.cleared]

    def undo_slot(self, slot: str) -> list[Change]:
        """Undo for one slot: every change that put an item there or emptied it is taken
        back (a two-hander that emptied the off-hand goes with it), so the slot shows the
        PoB file's item again. Returns what was taken back."""
        gone = self.touching(slot)
        if not gone:
            return []
        self.changes = [c for c in self.changes if c not in gone]
        if self.changes:
            self._save()
        else:
            self.reset()
        return gone

    def reset(self) -> None:
        """Back to the PoB file: the copy is deleted."""
        self.source, self.source_fp, self.base_xml, self.changes = "", None, "", []
        for path in (self.path, self.legacy_path if self._adopted_legacy else None):
            if path is None:
                continue
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        self._adopted_legacy = False

    def keep(self, source: Path) -> None:
        """Keep using the copy although the PoB file changed (asked when it did)."""
        self.source_fp = Fingerprint.of(source)
        self._save()

    # --- file --------------------------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if raw is None and self.path != self.legacy_path:
            raw = self._legacy()
        if not isinstance(raw, dict):
            return
        fp = raw.get("source_fp")
        self.source = raw.get("source", "")
        self.source_fp = Fingerprint(*fp) if fp else None
        self.base_xml = raw.get("base_xml", "")
        self.changes = [Change(**c) for c in raw.get("changes", [])]

    def _legacy(self) -> dict | None:
        """The single working copy of v0.28.0-v0.31, when it belongs to this build."""
        try:
            raw = json.loads(self.legacy_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict) or not raw.get("changes"):
            return None
        mine = self.path.stem == working_key(raw.get("source", "")) if raw.get("source") else False
        if mine:
            self._adopted_legacy = True
            return raw
        return None

    def _save(self) -> None:
        _check_target(self.path, self.folder)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"source": self.source,
                "source_fp": [self.source_fp.mtime_ns, self.source_fp.size] if self.source_fp else None,
                "base_xml": self.base_xml,
                "base_sha1": hashlib.sha1(self.base_xml.encode("utf-8")).hexdigest(),
                "changes": [c.__dict__ for c in self.changes]}
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self.path)
        if self._adopted_legacy:   # taken over: the old single file goes
            self._adopted_legacy = False
            try:
                self.legacy_path.unlink()
            except FileNotFoundError:
                pass


def _same_path(a, b) -> bool:
    try:
        return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))
    except (TypeError, ValueError):
        return False


def _check_target(path: Path, folder: Path) -> None:
    """The working copy writes only inside its own folder."""
    path, folder = Path(path).resolve(), Path(folder).resolve()
    if folder not in path.parents:
        raise PermissionError(f"refusing to write outside {folder}: {path}")
