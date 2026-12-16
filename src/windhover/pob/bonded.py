"""When Bonded lines count (v0.36.0, the maintainer's question of 2026-12-08).

A rune's or idol's "Bonded: …" line counts only for a character with the condition
CanUseBondedModifiers. Path of Building 0.23.1 says so itself:
- Modules/ModParser.lua: `["^bonded: "] = { tag = { type = "Condition", var =
  "CanUseBondedModifiers" } }`;
- the same file sets the condition for the stat "Gain the benefits of Bonded modifiers on
  Runes and Idols", which PoB's tree (TreeData/0_5/tree.lua) has on one node: the Shaman's
  notable "Wisdom of the Maji" (42253).

So a build can use Bonded lines when its active tree has a node with that stat allocated,
or one of its items has the stat. The nodes are found in the user's own PoB tree data for
the build's tree version (read once per file, nothing written); data/pob.json "bonded"
keeps the stat's text and the node known for tree 0_5, used when the tree file can't be
read. With neither, the answer is None (not known) and Bonded lines are shown as they are.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .rules import DATA as POB_FILE

_CACHE: dict[str, frozenset[int]] = {}


def _rule() -> dict:
    try:
        return json.loads(Path(POB_FILE).read_text(encoding="utf-8")).get("bonded") or {}
    except (OSError, ValueError):
        return {}


def stat_text() -> str:
    return str(_rule().get("stat") or
               "Gain the benefits of Bonded modifiers on Runes and Idols")


def nodes_in_tree(text: str, stat: str) -> frozenset[int]:
    """The node ids of tree.lua whose stats include `stat` (the nearest 'skill=N' before
    it, which PoB writes in each node right before its stats)."""
    out = set()
    needle = stat.lower()
    low = text.lower()
    at = low.find(needle)
    while at >= 0:
        head = text[max(0, at - 3000):at]
        found = re.findall(r"\bskill\s*=\s*(\d+)", head)
        if found:
            out.add(int(found[-1]))
        at = low.find(needle, at + len(needle))
    return frozenset(out)


def bonded_nodes(pob_folder, tree_version: str) -> frozenset[int] | None:
    """The tree's nodes that let a character use Bonded lines; None when not known."""
    version = (tree_version or "").strip()
    if pob_folder is not None and version:
        path = Path(pob_folder) / "TreeData" / version / "tree.lua"
        key = str(path)
        if key not in _CACHE:
            try:
                _CACHE[key] = nodes_in_tree(path.read_text(encoding="utf-8",
                                                           errors="replace"), stat_text())
            except OSError:
                _CACHE[key] = frozenset()
        if _CACHE[key]:
            return _CACHE[key]
    known = (_rule().get("nodes") or {}).get(version)
    return frozenset(int(n) for n in known) if known else None


def can_use_bonded(allocated: set[int], item_lines, pob_folder,
                   tree_version: str) -> bool | None:
    """True / False by Path of Building's rule above; None when the tree's nodes aren't
    known (no PoB tree data and no known node for this tree version)."""
    stat = stat_text().lower()
    if any(stat in str(line).lower() for line in item_lines):
        return True
    nodes = bonded_nodes(pob_folder, tree_version)
    if nodes is None:
        return None
    return bool(nodes & set(allocated))
