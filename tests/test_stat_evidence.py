"""Evidence: the trade site's own stat id for item lines, read from saved fetches
(pricing/stat_coverage.py) into data/stat_evidence.json and used by the matcher
(pricing/stat_match.py) to confirm or pick a line's stat. Runs on committed fixtures only;
nothing is sent."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import tests
from windhover.items.parser import parse_stat_line
from windhover.pricing import stat_coverage as cov
from windhover.pricing.fetch_samples import PERSONAL_KEYS, clean_fetch
from windhover.pricing.stat_match import EVIDENCE_FILE, TradeStats, load_evidence

PRICING = tests.FIXTURES / "pricing"
FETCH = json.loads((PRICING / "trade_fetch_poe2_rares.json").read_text(encoding="utf-8"))
_ALL = TradeStats.from_file(PRICING / "trade_stats_subset.json")
BASE = TradeStats(_ALL.by_group, replace(_ALL.rules, evidence={}), _ALL.entries)
"""The subset matched by the rules alone (the committed evidence left out)."""

GOLD_PILES = "explicit.stat_1276056105"
GOLD_AREA = "explicit.stat_1133965702"
STRONGBOXES = "explicit.stat_181823691"
VAAL_RELIC = "explicit.stat_2852112245"
LIFE = "explicit.stat_3299347043"
MANA = "explicit.stat_1050105434"
ATTACK_SPEED = "explicit.stat_681332047"
PROJECTILE_SPEED = "explicit.stat_3759663284"


def with_evidence(*pairs) -> TradeStats:
    """The subset with only the given evidence: (group, class, template, id)."""
    evidence: dict = {}
    for group, item_class, template, stat_id in pairs:
        evidence.setdefault((group, item_class, template), {})[stat_id] = 2
    return TradeStats(BASE.by_group, replace(BASE.rules, evidence=evidence), BASE.entries)


def match(stats, line, item_class="Tablet", kind="prefix"):
    stat = parse_stat_line(line)
    return stats.match(stat.template, kind, item_class, stat.values)


class FetchEvidenceTests(unittest.TestCase):
    def test_format_check_cleaning_keeps_the_stat_ids(self):
        """Settings → Format check removes seller data but keeps each line's 'hash'."""
        raw = json.loads(json.dumps(FETCH))
        raw["result"][0]["item"]["note"] = "~price 1 divine"
        raw["result"][0]["listing"] = {"account": {"name": "Someone"}, "price": {}}
        cleaned = clean_fetch(raw)
        mods = cleaned["result"][0]["item"]["explicitMods"]
        self.assertTrue(all(m.get("hash", "").startswith("stat.") for m in mods))
        text = json.dumps(cleaned)
        self.assertNotIn("Someone", text)
        self.assertNotIn("~price", text)

    def test_evidence_from_a_fetch(self):
        evidence = list(cov.evidence_from_fetch(FETCH, "fixture", cov.class_of_category))
        self.assertEqual(len(evidence), 40)
        self.assertEqual({e.item_class for e in evidence}, {"Gloves"})
        # the projectile speed line is fractured: its id fractured.stat_X is searched as explicit
        speed = [e for e in evidence if e.template == "#% increased Projectile Speed"]
        self.assertTrue(speed and all(e.id == PROJECTILE_SPEED for e in speed))
        # a fractured / desecrated line is searched as explicit
        self.assertTrue(all(e.group in ("explicit", "enchant", "rune") for e in evidence))
        self.assertFalse(any("[" in e.line for e in evidence))   # markup cleaned

    def test_the_rules_agree_with_the_fixture_fetch(self):
        verdicts = {v for _, v, _ in cov.check_evidence(BASE, cov.evidence_from_fetch(
            FETCH, "fixture", cov.class_of_category))}
        self.assertNotIn("differs", verdicts)
        self.assertNotIn("new", verdicts)

    def test_evidence_file_merge(self):
        evidence = list(cov.evidence_from_fetch(FETCH, "a.json", cov.class_of_category))
        first = cov.evidence_file_data(None, evidence)
        again = cov.evidence_file_data(first, evidence)          # same file: not counted twice
        self.assertEqual(first, again)
        more = cov.evidence_file_data(first, [replace(e, source="b.json") for e in evidence])
        self.assertEqual(len(more["pairs"]), len(first["pairs"]))
        self.assertTrue(all(p["files"] == ["a.json", "b.json"] for p in more["pairs"]))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ev.json"
            path.write_text(json.dumps(more), encoding="utf-8")
            loaded = load_evidence(path)
            self.assertEqual(loaded[("explicit", "Gloves", "#% increased Projectile Speed")],
                             {PROJECTILE_SPEED: 2})
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(load_evidence(path), {})
            self.assertEqual(load_evidence(Path(d) / "missing.json"), {})

    def test_the_listed_values_are_kept(self):
        """A listing proves its stat for the value it shows only (v0.23.2)."""
        ev = [cov.Evidence("explicit", "Map contains # additional Strongboxes", "Tablet",
                           "explicit.stat_3240183538", "a.json",
                           "Map contains 1 additional Strongbox", (1,)),
              cov.Evidence("explicit", "Map contains # additional Strongboxes", "Tablet",
                           "explicit.stat_3240183538", "b.json",
                           "Map contains 1 additional Strongbox", (1,))]
        (pair,) = cov.evidence_file_data(None, ev)["pairs"]
        self.assertEqual(pair["values"], [[1]])
        self.assertEqual(pair["files"], ["a.json", "b.json"])
        # the committed file has them too
        committed = json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))
        self.assertTrue(all("values" in p for p in committed["pairs"]))


class CommittedEvidenceTests(unittest.TestCase):
    def test_only_item_text_and_ids(self):
        data = json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))
        self.assertTrue(data["pairs"])
        for pair in data["pairs"]:
            self.assertEqual(set(pair), set(cov.EVIDENCE_KEYS))
            self.assertFalse(PERSONAL_KEYS & set(pair))
        text = json.dumps(data["pairs"])
        for banned in ("account", "whisper", "~price", "~b/o", "lastCharacterName"):
            self.assertNotIn(banned, text)

    def test_the_rules_agree_with_the_committed_evidence(self):
        """A pair whose stat the rules match differently shows a wrong rule: fix the rule."""
        rules = cov.rules_only(BASE)
        for pair in json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))["pairs"]:
            ev = cov.Evidence(pair["group"], pair["template"], pair["class"] or None,
                              pair["id"], "", pair["line"])
            verdict, ids = cov.evidence_verdict(rules, ev)
            self.assertNotEqual(verdict, "differs", (pair, ids))


class MatcherEvidenceTests(unittest.TestCase):
    def test_evidence_picks_one_of_several_stats(self):
        line = "27% increased Gold found in Map"
        self.assertEqual(len(match(BASE, line).ids), 2)   # no evidence: a count group
        stats = with_evidence(("explicit", "Tablet", "#% increased Gold found in Map", GOLD_PILES))
        found = match(stats, line)
        self.assertEqual((found.id, found.rule, found.verified, found.ids),
                         (GOLD_PILES, "evidence", True, ()))
        self.assertEqual(found.proven, 2)
        # only on the class the listings showed
        self.assertEqual(len(match(stats, line, "Waystone").ids), 2)

    def test_evidence_confirms_an_unverified_rule(self):
        line = "Expeditions contain 2 buried Strongboxes in Map"
        self.assertFalse(match(BASE, line, kind="suffix").verified)
        stats = with_evidence(("explicit", "Tablet",
                               "Expeditions contain # buried Strongboxes in Map", STRONGBOXES))
        found = match(stats, line, kind="suffix")
        self.assertEqual((found.id, found.rule, found.verified, found.value_slots),
                         (STRONGBOXES, "count for one", True, (0,)))

    def test_the_sites_id_wins_over_a_rule(self):
        stats = with_evidence(("explicit", "Gloves", "+# to maximum Life", MANA))
        found = match(stats, "+80 to maximum Life", "Gloves")
        self.assertEqual((found.id, found.rule, found.verified), (MANA, "evidence", True))
        self.assertEqual(match(stats, "+80 to maximum Life", "Rings").id, LIFE)

    def test_the_sites_id_needs_as_many_numbers(self):
        stats = with_evidence(("explicit", "Gloves", "+# to maximum Life", VAAL_RELIC))
        self.assertIsNone(match(stats, "+80 to maximum Life", "Gloves"))

    def test_evidence_for_a_line_no_rule_matches(self):
        self.assertIsNone(match(BASE, "+12 to flying", "Gloves"))
        stats = with_evidence(("explicit", "Gloves", "+# to flying", LIFE))
        self.assertEqual(match(stats, "+12 to flying", "Gloves").id, LIFE)
        stats = with_evidence(("explicit", "Gloves", "#% reduced flying", ATTACK_SPEED))
        found = match(stats, "12% reduced flying", "Gloves")
        self.assertEqual((found.id, found.negate), (ATTACK_SPEED, True))

    def test_an_id_the_list_no_longer_has_is_ignored(self):
        stats = with_evidence(("explicit", "Gloves", "+# to maximum Life", "explicit.stat_1"))
        found = match(stats, "+80 to maximum Life", "Gloves")
        self.assertEqual((found.id, found.rule, found.proven), (LIFE, "exact", 0))


class PriceWindowEvidenceTests(unittest.TestCase):
    def test_row_carries_the_proof(self):
        from windhover.items import parse_item
        from windhover.pricing.exchange_ids import ExchangeIds
        from windhover.ui.price_view import build_price_view
        text = (tests.FIXTURES / "items" / "advanced" /
                "rare_expedition_tablet_gold.txt").read_text(encoding="utf-8")
        item = parse_item(text)
        stats = with_evidence(("explicit", item.item_class, "#% increased Gold found in Map",
                               GOLD_PILES))
        view = build_price_view(item, ExchangeIds.from_file().match(item.base_type), stats)
        row = {r.text: r for r in view.rows}["27% increased Gold found in Map"]
        self.assertEqual((row.stat_id, row.rule, row.unverified, row.proven),
                         (GOLD_PILES, "evidence", False, 2))
        self.assertTrue(row.searchable)


if __name__ == "__main__":
    unittest.main()
