"""The Build page's view of the user's Path of Building builds (read only, no PoB process).

- `scan_builds`: every PoE2 build in the builds folder and its subfolders (name, class,
  level, last change), newest first. Read only when the Build page opens or on Refresh;
  each file is only peeked at (its root and <Build> element).
- `check_build_file`: '' or a plain message for an empty, damaged, PoE1 or non-PoB file.
- `read_details`: the overview (the numbers PoB stored in the file), the item sets, skill
  sets and trees, and the gear of the chosen item set and tree (both weapon sets, flasks,
  charms, allocated jewel sockets).
- `apply_sets`: the build's XML with other sets made active, in memory only: what the
  comparison loads into PoB. The PoB file is never written.
No Qt.
"""
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .. import system
from .build_file import BuildInfo

POE2_ROOT = "PathOfBuilding2"
POE1_ROOT = "PathOfBuilding"
SCAN_LIMIT = 2000
"""At most this many .xml files are looked at (a builds folder has a few dozen)."""

GEAR_SLOTS = ("Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap", "Helmet",
              "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Belt",
              "Flask 1", "Flask 2", "Charm 1", "Charm 2", "Charm 3")
"""Always listed, empty or not; other slots of the item set (Ring 3, …) only when filled."""
THIRD_SET_SLOTS = ("Weapon 1 Set 3", "Weapon 2 Set 3")
"""Path of Building 0.25.0's third weapon set (the 1.0 ascendancy notable "Manifold Master":
"Gain an additional Weapon Set"; v0.79.12): listed like GEAR_SLOTS when the build has it."""
SLOT_LABELS = {"Weapon 1": "Weapon I · main hand", "Weapon 2": "Weapon I · off-hand",
               "Weapon 1 Swap": "Weapon II · main hand", "Weapon 2 Swap": "Weapon II · off-hand",
               "Weapon 1 Set 3": "Weapon III · main hand",
               "Weapon 2 Set 3": "Weapon III · off-hand"}
SET_NUMERALS = {1: "I", 2: "II", 3: "III"}


def set_numeral(n) -> str:
    """1 -> 'I', 2 -> 'II', 3 -> 'III' (a weapon set's name in PoB and on the Build page)."""
    return SET_NUMERALS.get(n, "I")


def slot_weapon_set(slot: str) -> int | None:
    """The weapon set of one of PoB's weapon slots ('Weapon 1' 1, 'Weapon 2 Swap' 2,
    'Weapon 1 Set 3' 3); None for any other slot."""
    if not slot.startswith("Weapon"):
        return None
    if slot.endswith(" Set 3"):
        return 3
    return 2 if slot.endswith(" Swap") else 1


def base_slot(slot: str) -> str:
    """'Weapon 1 Swap' / 'Weapon 1 Set 3' -> 'Weapon 1' (PoB's weaponSetSlotName backwards)."""
    for suffix in (" Swap", " Set 3"):
        if slot.endswith(suffix):
            return slot[: -len(suffix)]
    return slot
RARITIES = {"UNIQUE": "Unique", "RELIC": "Unique", "RARE": "Rare", "MAGIC": "Magic",
            "NORMAL": "Normal"}
HIDDEN_LINES = re.compile(
    r"^(Unique ID|Prefix|Suffix|Crafted|Selected Variant|Variant|Has Alt Variant|"
    r"League|Source|Catalyst|CatalystQuality|Implicits|ModRange|Has Variants|"
    r"Requires Class|Item Class)\s*:", re.I)


class BuildFileError(Exception):
    """A build file the page can't use; str() is the message shown."""


def default_builds_folder() -> Path:
    """PoB for PoE2's usual builds folder (Documents\\Path of Building (PoE2)\\Builds), or the
    same under a OneDrive Documents folder when only that exists; elsewhere where the system's part
    says."""
    own = system.path_of_building.builds_folder()
    if own is not None:
        return own
    usual = Path.home() / "Documents" / "Path of Building (PoE2)" / "Builds"
    if usual.is_dir():
        return usual
    onedrive = Path(os.environ.get("OneDrive") or Path.home() / "OneDrive")
    other = onedrive / "Documents" / "Path of Building (PoE2)" / "Builds"
    return other if other.is_dir() else usual


# ---- the build list ---------------------------------------------------------------------

@dataclass
class BuildEntry:
    path: Path
    name: str
    folder: str = ""          # the subfolder under the builds folder ('' = top)
    mtime: float = 0.0
    class_name: str = ""
    ascendancy: str = ""
    level: int | None = None
    problem: str = ""         # '' = a PoE2 build PoB can load

    @property
    def title(self) -> str:
        return f"{self.folder} / {self.name}" if self.folder else self.name

    @property
    def who(self) -> str:
        return self.ascendancy or self.class_name


def _peek(path: Path) -> tuple[str, dict]:
    """(the root's tag, the <Build> element's attributes) without reading the whole file."""
    try:
        if Path(path).stat().st_size == 0:
            raise BuildFileError("The build file is empty.")
    except OSError as exc:
        raise BuildFileError(f"The build file can't be read ({exc.strerror or exc}).")
    root_tag, build = "", {}
    try:
        with open(path, "rb") as f:   # closed at once (an open file would stay locked)
            for _event, element in ET.iterparse(f, events=("start",)):
                if not root_tag:
                    root_tag = element.tag
                    if root_tag not in (POE2_ROOT, POE1_ROOT):
                        break
                elif element.tag == "Build":
                    build = dict(element.attrib)
                    break
    except ET.ParseError as exc:
        raise BuildFileError(_damaged(exc))
    except OSError as exc:
        raise BuildFileError(f"The build file can't be read ({exc.strerror or exc}).")
    _check_root(root_tag)
    return root_tag, build


def _damaged(exc: ET.ParseError) -> str:
    line = getattr(exc, "position", (0, 0))[0]
    where = f" (line {line})" if line else ""
    if "no element found" in str(exc):
        return "The build file is empty or cut off."
    return f"The build file is damaged: it isn't readable XML{where}."


def _check_root(tag: str) -> None:
    if tag == POE1_ROOT:
        raise BuildFileError("This is a Path of Building build for PoE1, not PoE2.")
    if tag != POE2_ROOT:
        raise BuildFileError("This isn't a Path of Building build.")


def check_build_file(path) -> str:
    """'' when the file is a PoE2 build, else what is wrong (for the page and the hotkey)."""
    if not path:
        return "No build chosen."
    path = Path(path)
    if not path.is_file():
        return f"The build file isn't there: {path}."
    try:
        parse_root(read_text(path))   # the whole file: damage after the start counts too
    except BuildFileError as exc:
        return str(exc)
    return ""


def scan_builds(folder, limit: int = SCAN_LIMIT) -> list[BuildEntry]:
    """Every .xml under the folder (subfolders too), newest first. PoE2 builds with their
    class and level; damaged, empty and PoE1 files are listed with what is wrong."""
    folder = Path(folder)
    out: list[BuildEntry] = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.rglob("*.xml"))[:limit]:
        if not path.is_file():
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        rel = path.parent.relative_to(folder)
        entry = BuildEntry(path, path.stem, "" if str(rel) == "." else " / ".join(rel.parts), mtime)
        try:
            _tag, build = _peek(path)
        except BuildFileError as exc:
            entry.problem = str(exc)
        else:
            entry.class_name = build.get("className") or ""
            asc = build.get("ascendClassName") or ""
            entry.ascendancy = "" if asc in ("None", "nil") else asc
            entry.level = _int(build.get("level"))
        out.append(entry)
    out.sort(key=lambda e: -e.mtime)
    return out


# ---- one build ----------------------------------------------------------------------------

@dataclass
class Choice:
    key: str          # the id (item and skill sets) or 1-based index (trees) as text
    title: str


@dataclass
class GearItem:
    slot: str                 # PoB's slot name ('Ring 1', 'Jewel 61834')
    label: str                # shown ('Weapon I · main hand', 'Jewel 3')
    name: str = ""            # '' = empty
    base: str = ""
    rarity: str = ""          # Unique, Rare, Magic, Normal
    text: str = ""            # the item's text for the tooltip
    raw: str = ""             # PoB's own item text (to tell changed slots apart)
    socket: bool = False

    @property
    def empty(self) -> bool:
        return not self.raw


@dataclass
class BuildDetails:
    info: BuildInfo
    stats: dict = field(default_factory=dict)       # PoB's stored PlayerStat numbers
    item_sets: list[Choice] = field(default_factory=list)
    skill_sets: list[Choice] = field(default_factory=list)
    trees: list[Choice] = field(default_factory=list)
    file_sets: dict = field(default_factory=dict)  # the ones active in the PoB file
    sets: dict = field(default_factory=dict)       # the ones shown (chosen or the file's)
    gear: list[GearItem] = field(default_factory=list)
    allocated: set = field(default_factory=set)    # node ids of the shown tree (Bonded lines)

    @property
    def other_sets(self) -> bool:
        """Sets other than the file's active ones are chosen (its stored numbers are for those)."""
        return any(self.sets.get(k) != self.file_sets.get(k) for k in self.file_sets)

    def stat(self, key: str) -> float | None:
        try:
            return float(self.stats[key])
        except (KeyError, TypeError, ValueError):
            return None

    def dps(self) -> float | None:
        """The stored DPS of PoB's main skill (Full DPS when the build uses it)."""
        if self.info.uses_full_dps and (self.stat("FullDPS") or 0) > 0:
            return self.stat("FullDPS")
        for key in ("CombinedDPS", "TotalDPS"):
            if self.stat(key) is not None:
                return self.stat(key)
        return None


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_root(text: str) -> ET.Element:
    """The build's XML root; BuildFileError for an empty, damaged, PoE1 or non-PoB text."""
    if not text or not text.strip():
        raise BuildFileError("The build file is empty.")
    try:
        root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    except ET.ParseError as exc:
        raise BuildFileError(_damaged(exc))
    _check_root(root.tag)
    return root


def read_text(path) -> str:
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BuildFileError(f"The build file can't be read ({exc.strerror or exc}).")
    if not data.strip():
        raise BuildFileError("The build file is empty.")
    return data.decode("utf-8", errors="replace")


def apply_sets(text: str, sets: dict | None) -> str:
    """The build with the chosen item set, skill set and tree active (in memory only). Ids the
    build doesn't have are ignored; with nothing to change the text comes back unchanged."""
    if not sets:
        return text
    root = parse_root(text)
    changed = False
    items, skills, tree = root.find("Items"), root.find("Skills"), root.find("Tree")
    want = str(sets.get("item_set") or "")
    if items is not None and want and want != (items.get("activeItemSet") or "1") \
            and any(s.get("id") == want for s in items.findall("ItemSet")):
        items.set("activeItemSet", want)
        changed = True
    want = str(sets.get("skill_set") or "")
    if skills is not None and want and want != (skills.get("activeSkillSet") or "1") \
            and any(s.get("id") == want for s in skills.findall("SkillSet")):
        skills.set("activeSkillSet", want)
        changed = True
    want = str(sets.get("spec") or "")
    if tree is not None and want and want != (tree.get("activeSpec") or "1") \
            and 0 < (_int(want) or 0) <= len(tree.findall("Spec")):
        tree.set("activeSpec", want)
        changed = True
    return ET.tostring(root, encoding="unicode") if changed else text


def file_sets(root: ET.Element) -> dict:
    items, skills, tree = root.find("Items"), root.find("Skills"), root.find("Tree")
    return {"item_set": (items.get("activeItemSet") or "1") if items is not None else "1",
            "skill_set": (skills.get("activeSkillSet") or "1") if skills is not None else "1",
            "spec": (tree.get("activeSpec") or "1") if tree is not None else "1"}


def read_details(path, sets: dict | None = None, xml_text: str | None = None,
                 info_name: str = "") -> BuildDetails:
    """The overview, sets and gear. `xml_text` (the working copy, already with the chosen
    sets) replaces the file's text for the gear; the stored numbers always come from the
    file. Raises BuildFileError with a plain message."""
    path = Path(path)
    file_text = read_text(path)
    file_root = parse_root(file_text)
    try:
        saved = path.stat().st_mtime
    except OSError:
        saved = None
    shown = xml_text if xml_text is not None else apply_sets(file_text, sets)
    root = parse_root(shown)
    try:
        info = BuildInfo.from_xml(shown, name=info_name or path.stem, saved_at=saved)
    except Exception as exc:   # an odd but well-formed file: say so, never crash the page
        raise BuildFileError(f"The build file can't be read: {exc}")
    details = BuildDetails(info)
    build = file_root.find("Build")
    if build is not None:
        details.stats = {s.get("stat"): s.get("value") for s in build.findall("PlayerStat")
                         if s.get("stat")}
    items, skills, tree = root.find("Items"), root.find("Skills"), root.find("Tree")
    if items is not None:
        details.item_sets = [Choice(s.get("id") or "", s.get("title") or "Default")
                             for s in items.findall("ItemSet")]
    if skills is not None:
        details.skill_sets = [Choice(s.get("id") or "", s.get("title") or "Default")
                              for s in skills.findall("SkillSet")]
    if tree is not None:
        details.trees = [Choice(str(i), (s.get("title") or "Default")
                                + (f" (tree {s.get('treeVersion').replace('_', '.')})"
                                   if s.get("treeVersion") else ""))
                         for i, s in enumerate(tree.findall("Spec"), start=1)]
    details.file_sets = file_sets(file_root)
    details.sets = file_sets(root)
    details.gear = gear(root)
    details.allocated = allocated_nodes(root)
    return details


def allocated_nodes(root: ET.Element) -> set[int]:
    """The allocated passives of the active tree (ids), e.g. for pob/bonded.py."""
    tree = root.find("Tree")
    if tree is None:
        return set()
    specs = tree.findall("Spec")
    index = _int(tree.get("activeSpec")) or 1
    if not 0 < index <= len(specs):
        return set()
    return {n for n in (_int(x) for x in (specs[index - 1].get("nodes") or "").split(","))
            if n is not None}


# ---- gear ---------------------------------------------------------------------------------

def gear(root: ET.Element) -> list[GearItem]:
    """Every slot of the active item set (both weapon sets, a third when the build has one,
    flasks, charms; the usual ones even when empty, others only when filled), then the
    allocated jewel sockets of the active tree."""
    items = root.find("Items")
    texts = {}
    slots: dict[str, str] = {}
    third = False
    if items is not None:
        texts = {i.get("id"): (i.text or "").strip() for i in items.findall("Item")}
        active = items.get("activeItemSet") or "1"
        item_set = next((s for s in items.findall("ItemSet") if s.get("id") == active), None)
        if item_set is None:
            sets = items.findall("ItemSet")
            item_set = sets[0] if sets else None
        if item_set is not None:
            slots = {s.get("name"): s.get("itemId") or "0" for s in item_set.findall("Slot")
                     if s.get("name")}
            # PoB 0.25.0 saves every slot, the third set's empty ones too: the build has a
            # third set when it is the active one or holds an item
            third = item_set.get("weaponSet") == "3" or any(
                texts.get(slots.get(s, "0")) for s in THIRD_SET_SLOTS)
    listed = GEAR_SLOTS + (THIRD_SET_SLOTS if third else ())
    out = []
    for slot in listed:
        out.append(_gear_item(slot, SLOT_LABELS.get(slot, slot), texts.get(slots.get(slot, "0"), "")))
    for slot, item_id in slots.items():
        if slot not in listed and texts.get(item_id):
            out.append(_gear_item(slot, slot, texts[item_id]))
    out += jewels(root, texts)
    return out


def jewels(root: ET.Element, texts: dict) -> list[GearItem]:
    tree = root.find("Tree")
    if tree is None:
        return []
    specs = tree.findall("Spec")
    index = _int(tree.get("activeSpec")) or 1
    if not 0 < index <= len(specs):
        return []
    spec = specs[index - 1]
    allocated = set((spec.get("nodes") or "").split(","))
    out = []
    for socket in spec.findall("Sockets/Socket"):
        node = socket.get("nodeId") or ""
        item_id = socket.get("itemId") or "0"
        if node not in allocated and item_id == "0":
            continue
        item = _gear_item(f"Jewel {node}", f"Jewel {len(out) + 1}", texts.get(item_id, ""))
        item.socket = True
        out.append(item)
    return out


def _gear_item(slot: str, label: str, raw: str) -> GearItem:
    item = GearItem(slot, label, raw=raw or "")
    if raw:
        item.name, item.base, item.rarity = item_names(raw)
        item.text = item_tooltip(raw)
    return item


def item_names(raw: str) -> tuple[str, str, str]:
    """(name, base type, rarity) from PoB's item text."""
    lines = [l.strip() for l in raw.strip().splitlines() if l.strip()]
    rarity = ""
    if lines and lines[0].lower().startswith("rarity:"):
        rarity = RARITIES.get(lines[0].split(":", 1)[1].strip().upper(), "")
        lines = lines[1:]
    name = lines[0] if lines else ""
    base = ""
    if rarity in ("Unique", "Rare") and len(lines) > 1 and ":" not in lines[1]:
        base = lines[1]
    return name, base, rarity or "Normal"


def item_tooltip(raw: str) -> str:
    """PoB's item text as a tooltip: its bookkeeping lines (ids, affix names, variants)
    left out, mod tags ('{crafted}') removed, 'LevelReq' written out."""
    out = []
    for line in raw.strip().splitlines():
        line = line.strip()
        if not line or HIDDEN_LINES.match(line):
            continue
        line = re.sub(r"^(\{[^}]*\})+", "", line).strip()
        m = re.match(r"LevelReq:\s*(\d+)", line)
        if m:
            if int(m.group(1)) > 0:
                out.append(f"Requires level {m.group(1)}")
            continue
        if line.lower().startswith("rarity:"):
            continue
        out.append(line)
    return "\n".join(out)
