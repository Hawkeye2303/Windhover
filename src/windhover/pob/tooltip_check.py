"""Our stat list against Path of Building's own item tooltip, line by line and value by value
(tools/pob_compare.py --tooltip and the real-PoB tests). No Qt, nothing written.

PoB's tooltip (ItemsTab:AddItemTooltip, recorded by the bridge's `tooltip` method) has one
block per slot of the active weapon set:

    Equipping this item in Ring 2 will give you:
    (replacing Dread Whorl, Breach Ring)
    -82 Strength
    -25,411 Effective Hit Pool (-50.1%)
    …

Each of our slot results must give exactly the same lines (`StatChange.pob_text`) in the same
order. The other weapon set is checked by asking PoB for its tooltip with that set active (PoB
recalculates, as its "II" button does). Flasks and charms aren't compared: PoB's tooltip shows
what *activating* them would change, ours what equipping them in the slot changes.
"""
import re
from dataclasses import dataclass, field

from .view import stat_changes

HEADER = re.compile(r"^(Equipping this item in|Removing this item from) (.+?) will give you:\s*$")
REPLACING = re.compile(r"^\(replacing (.+)\)$")
SKIP_TYPES = frozenset({"Flask", "Charm"})


@dataclass
class Block:
    slot_label: str
    replacing: str = ""
    removing: bool = False
    lines: list[str] = field(default_factory=list)


def parse_tooltip(lines: list[str]) -> list[Block]:
    """PoB's comparison blocks from its tooltip lines (colour codes already removed)."""
    blocks: list[Block] = []
    started = False
    for line in lines:
        if line.startswith("Tip: Press Ctrl+D"):
            started = True
            continue
        if not started:
            continue
        m = HEADER.match(line)
        if m:
            blocks.append(Block(m.group(2), removing=m.group(1).startswith("Removing")))
            continue
        if not blocks:
            continue
        m = REPLACING.match(line)
        if m and not blocks[-1].lines and not blocks[-1].replacing:
            blocks[-1].replacing = m.group(1)
            continue
        if line.strip() in ("Minion:", "Player:", ""):
            continue
        blocks[-1].lines.append(line.strip())
    return blocks


@dataclass
class Mismatch:
    item: str
    slot: str
    ours: list[str]
    pob: list[str]

    def describe(self) -> str:
        out = [f"{self.item} · {self.slot}:"]
        width = max([len(x) for x in self.ours] + [4])
        for i in range(max(len(self.ours), len(self.pob))):
            a = self.ours[i] if i < len(self.ours) else ""
            b = self.pob[i] if i < len(self.pob) else ""
            mark = "  " if a == b else "≠ "
            out.append(f"  {mark}{a:<{width}}  |  {b}")
        return "\n".join(out)


@dataclass
class CheckResult:
    items: int = 0
    slots: int = 0
    lines: int = 0
    skipped: list[str] = field(default_factory=list)
    mismatches: list[Mismatch] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches


def check_item(name: str, raw: dict, tooltips: dict[int, list[str]],
               active_set: int, result: CheckResult) -> None:
    """Our results for one item (`compare` answer) against PoB's tooltip per weapon set
    (`tooltips[set]`: the tooltip's lines with that set active)."""
    if not raw.get("known"):
        result.skipped.append(f"{name}: PoB doesn't know the base")
        return
    if raw.get("type") in SKIP_TYPES:
        result.skipped.append(f"{name}: {raw.get('type')} (PoB's tooltip shows activating it)")
        return
    result.items += 1
    blocks = {}
    for set_no, lines in tooltips.items():
        for block in parse_tooltip(lines):
            # the other set's tooltip repeats every non-weapon slot: only its weapons count
            if set_no == active_set or block.slot_label.startswith("Weapon"):
                blocks[(set_no, block.slot_label)] = block
    for res in raw.get("results") or []:
        set_no = res.get("set") or active_set
        if res.get("set") and not str(res.get("slot")).startswith("Weapon"):
            set_no = res["set"]
        label = res.get("label") or res.get("slot")
        ours = [c.pob_text() for c in stat_changes(res.get("stats") or [])]
        block = blocks.pop((set_no, label), None)
        result.slots += 1
        result.lines += len(ours)
        slot_name = f"{label} (set {set_no})" if res.get("set") else label
        if block is None:
            if ours:   # PoB shows no block when nothing changes
                result.mismatches.append(Mismatch(name, slot_name + ": no PoB block", ours, []))
            continue
        replaced = (res.get("replaces") or {}).get("name") or ""
        if block.removing:
            result.skipped.append(f"{name} · {slot_name}: the same item is equipped there")
            continue
        if block.replacing != replaced or block.lines != ours:
            result.mismatches.append(Mismatch(
                name, slot_name, [f"(replacing {replaced})"] + ours,
                [f"(replacing {block.replacing})"] + block.lines))
    for (set_no, label), block in blocks.items():
        result.mismatches.append(Mismatch(name, f"{label} (set {set_no}): only PoB has it",
                                          [], block.lines))


def check_texts(worker, items: list[tuple[str, str]], active_set: int,
                rules=None) -> CheckResult:
    """Every wearable item of `items` ((name, game copy text)) compared in the worker and
    checked against PoB's tooltip: in the active set, and for weapons also with the other
    set active. Our compare runs with keepOffhand (PoB's tooltip keeps an off-hand that
    can't stay with a new main hand; the app empties it: the only intended difference)."""
    from .rules import item_class_of, load_rules, slots_for, to_pob_text, wearable
    rules = rules or load_rules()
    result = CheckResult()
    for name, text in items:
        cls = item_class_of(text)
        if not wearable(cls, rules):
            continue
        pob_text = to_pob_text(text, rules)
        slots = slots_for(cls, rules)
        weapon = slots is None or any(s.startswith("Weapon") for s in slots)
        params = {"raw": pob_text, "sets": [1, 2] if weapon else [active_set],
                  "keepOffhand": True}
        if slots is not None:
            params["slots"] = list(slots)
        raw = worker.request("compare", params)
        tooltips = {active_set: worker.request("tooltip", {"raw": pob_text}).get("lines", [])}
        if weapon:
            other = 1 if active_set == 2 else 2
            tooltips[other] = worker.request("tooltip", {"raw": pob_text, "set": other}
                                             ).get("lines", [])
        check_item(name, raw, tooltips, active_set, result)
    return result
