"""Write tests/fixtures/pricing/trade_stats_subset.json: the entries of the downloaded
/data/stats (userdata/trade_data/stats.json, tools/trade_data.py) that the tests need:

- every stat the item fixtures' lines match (all of them when a line is ambiguous), with
  the line's numbers, as the price window matches;
- every stat that competes with one of those: the same text, or the same text once the
  matcher's general rules have taken notes, wordings and numbers out (so an ambiguous line
  stays ambiguous in the subset, and a unique one stays unique);
- the stats of every mod line in the bundled regex data (tablets, waystones, relics, item
  classes; pricing/stat_coverage.mod_lines), and the pseudo stats in
  data/trade_matching.json;
- the lines and stat ids of the evidence (data/stat_evidence.json and the committed fetch
  fixture trade_fetch_poe2_rares.json);
- every stat of the subset written before that the downloaded list still has (v0.79.6), so
  a newer list never drops a stat a test relies on.

It also writes tests/fixtures/pricing/stat_coverage_baseline.json: every line of the item
fixtures and of the regex data that matches (against the subset) with its stat id(s);
tests/test_stat_coverage.py fails when one of them stops matching or changes its stat.

The full list (~900 KB) is git-ignored; the tests use this subset so they run anywhere.
Re-run after downloading new trade data (e.g. after the 1.0 patch):
    .venv\\Scripts\\python tools\\trade_stats_fixture.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.items import parse_item  # noqa: E402
from windhover.items.parser import parse_stat_line  # noqa: E402
from windhover.pricing.stat_match import LOCAL, NOTE, MatchingRules, TradeStats, _key  # noqa: E402

FULL = ROOT / "userdata" / "trade_data" / "stats.json"
OUT = ROOT / "tests" / "fixtures" / "pricing" / "trade_stats_subset.json"
BASELINE = ROOT / "tests" / "fixtures" / "pricing" / "stat_coverage_baseline.json"
ITEMS = ROOT / "tests" / "fixtures" / "items"
EVIDENCE = ROOT / "data" / "stat_evidence.json"
EVIDENCE_TEST_IDS = ("explicit.stat_1050105434",)
"""Stats tests/test_stat_evidence.py points evidence at ('# to maximum Mana')."""


def relic_lines(relics) -> list[str]:
    """The relic mods as item lines at their lowest roll."""
    out = []
    for m in relics.mods:
        ranges = iter(m.ranges)
        for line in m.text.split("|"):
            out.append(line.replace("#", "{}").format(*(
                f"{min(r):g}" for r in [next(ranges, (1, 1)) for _ in range(line.count("#"))])))
    return out


EXTRA_LINES = (
    ("12% increased Attack Speed", "suffix", "Gloves"),
    ("12% increased Attack Speed", "suffix", "Bows"),
    ("+150 to Accuracy Rating", "prefix", "Gloves"),
    ("+150 to Accuracy Rating", "prefix", "Bows"),
    ("Delirium Fog in Map dissipates 20(30-20)% slower", "suffix", "Tablet"),
    ("Expeditions contain 2(1-2) Vaal Relics in Map", "suffix", "Tablet"),
    ("Has 2 Charm Slots", "implicit", "Belts"),
    ("28(26-30)% increased Duration", "prefix", "Jewels"),
)
"""Lines the rule tests (tests/test_stat_rules.py) use besides the item fixtures."""


def game_lines():
    """(line as copied, mod kind, item class) of every line the tests match."""
    for path in sorted(ITEMS.rglob("*.txt")):
        item = parse_item(path.read_text(encoding="utf-8"))
        for mod in item.mods:
            for stat in mod.stats:
                yield stat.raw, mod.kind, item.item_class
    for line, kind, item_class in EXTRA_LINES:
        yield line, kind, item_class
    from windhover.regex_engine import relic
    for line in relic_lines(relic.load()):
        for kind in ("prefix", "suffix"):
            yield line, kind, "Relics"
    from windhover.pricing.stat_coverage import (OTHER_KINDS, class_of_category,
                                                    evidence_from_fetch, group_kind,
                                                    mod_lines)
    # evidence: the committed fetch fixture and data/stat_evidence.json (their stat ids are
    # added below too, so the evidence tests run on the subset)
    fetch = json.loads((ROOT / "tests" / "fixtures" / "pricing" / "trade_fetch_poe2_rares.json")
                       .read_text(encoding="utf-8"))
    for ev in evidence_from_fetch(fetch, "fixture", class_of_category):
        yield ev.line, group_kind(ev.group), ev.item_class
    for pair in json.loads(EVIDENCE.read_text(encoding="utf-8")).get("pairs", ()):
        yield pair["line"], group_kind(pair["group"]), pair["class"] or None
    for gl in mod_lines():
        yield gl.line, gl.kind, gl.item_class
        if gl.source.startswith("item:"):
            for kind in OTHER_KINDS.get(gl.kind, ()):
                yield gl.line, kind, gl.item_class


def loose_key(text: str, rules: MatchingRules) -> str:
    text = text.split("\n")[0].strip().removesuffix(LOCAL)
    m = NOTE.search(text)
    if m:
        text = text[:m.start()]
    return _key(text, rules.wordings)[0]


def main() -> int:
    data = json.loads(FULL.read_text(encoding="utf-8"))
    rules = MatchingRules.from_file()
    stats = TradeStats.from_data(data, rules)
    wanted: set[str] = {p["id"] for p in rules.pseudo}
    wanted.add("pseudo.pseudo_number_of_uses_remaining")
    wanted.update(p["id"] for p in json.loads(EVIDENCE.read_text(encoding="utf-8"))["pairs"])
    wanted.update(EVIDENCE_TEST_IDS)
    if OUT.exists():   # v0.79.6: every stat of the previous subset the site still lists stays
        # (1.0 dropped '+#% to Critical Hit Chance' from the weapon mods, but the site still
        # lists the stat for older items and the tests' spear keeps it)
        wanted.update(e["id"] for g in json.loads(OUT.read_text(encoding="utf-8"))["result"]
                      for e in g.get("entries") or () if e.get("id"))
    for line, kind, item_class in game_lines():
        stat = parse_stat_line(line)
        found = stats.lookup(stat.template, kind, item_class, stat.values)
        if found:
            wanted.update(found.ids or (found.id,))
    keys = {loose_key(stats.texts_by_id[i], rules) for i in wanted if i in stats.texts_by_id}
    for p in rules.pseudo:
        keys.update(loose_key(t, rules) for t in p["terms"])
    groups = []
    for group in data["result"]:
        entries = [e for e in group.get("entries") or ()
                   if e.get("id") in wanted or loose_key(str(e.get("text", "")), rules) in keys]
        if entries:
            groups.append({"id": group["id"], "label": group.get("label", ""), "entries": entries})
    OUT.write_text(json.dumps({"result": groups}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{sum(len(g['entries']) for g in groups)} entries -> {OUT.relative_to(ROOT)}")
    write_baseline(TradeStats.from_file(OUT, rules))
    return 0


def write_baseline(subset: TradeStats) -> None:
    """Every matching line (as its class / kind / template) -> its stat id(s), against the
    subset the tests use."""
    from windhover.pricing.stat_coverage import baseline_entries
    entries = baseline_entries(subset, game_lines())
    BASELINE.write_text(json.dumps(
        {"_comment": "Written by tools/trade_stats_fixture.py: '<kind>|<template>' -> "
                     "{stat id(s): item classes} of every line that matches. "
                     "tests/test_stat_coverage.py fails when one stops matching or changes "
                     "its stat.",
         "lines": dict(sorted(entries.items()))}, ensure_ascii=False, indent=0),
        encoding="utf-8")
    print(f"{sum(len(c.split(',')) for v in entries.values() for c in v.values())} "
          f"matching lines -> {BASELINE.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
