"""Coverage of the item line -> trade stat matching (pricing/stat_coverage.py,
tools/trade_stat_coverage.py), against the committed subset of the trade site's stat list
(tests/fixtures/pricing/trade_stats_subset.json) and the committed baseline of every line
that matched when it was written (stat_coverage_baseline.json; both rewritten by
tools/trade_stats_fixture.py). Runs without git-ignored files; nothing is sent."""
import json
import unittest

import tests
from windhover.items.parser import parse_stat_line
from windhover.pricing import stat_coverage as cov
from windhover.pricing.stat_match import TradeStats

PRICING = tests.FIXTURES / "pricing"
STATS = TradeStats.from_file(PRICING / "trade_stats_subset.json")
BASELINE = json.loads((PRICING / "stat_coverage_baseline.json").read_text(encoding="utf-8"))


class BaselineTests(unittest.TestCase):
    def test_lines_that_match_today_still_match(self):
        """Fails when a line that matched stops matching, or matches another stat."""
        lost, changed = [], []
        entries = cov.baseline_lines(BASELINE["lines"])
        self.assertGreater(len(entries), 4000)
        for item_class, kind, line, ids in entries:
            stat = parse_stat_line(line)
            found = STATS.match(stat.template, kind, item_class, stat.values)
            if found is None:
                lost.append((item_class, kind, line))
            elif set(cov.match_ids(found)) != ids:
                changed.append((item_class, kind, line, ids, cov.match_ids(found)))
        self.assertEqual(lost, [])
        self.assertEqual(changed, [])


@tests.needs_regex_data
class GameToSiteTests(unittest.TestCase):
    """The bundled regex data and the item fixtures, through the real parser and matcher."""

    @classmethod
    def setUpClass(cls):
        samples = sorted((tests.FIXTURES / "items").rglob("*.txt"))
        cls.results = cov.check_game(STATS, list(cov.mod_lines())
                                     + list(cov.sample_lines(samples)))

    def counts(self):
        return cov.Report(self.results).game_counts()

    def test_tablets_waystones_and_relics(self):
        counts = self.counts()
        self.assertEqual(counts["waystone"][0], counts["waystone"][1])
        self.assertEqual(counts["relic"][0], counts["relic"][1])
        self.assertGreaterEqual(counts["tablet"][0], 137)

    def test_every_tablet_failure_is_explained(self):
        """What is left for tablets: the gold line (two stats: a count group, v0.21.0),
        counts of shrines/essences (two stats each), and forms the tool makes up (a
        'reduced' gold line, the plain export's joined implicit line)."""
        allowed = {"ambiguous text", "singular/plural", "no such stat", "wording"}
        for r in self.results:
            if r.line.source == "tablet" and not r.ok:
                self.assertIn(r.cause, allowed, r.line.line)

    def test_items_mostly_match(self):
        ok, total = self.counts()["item"]
        self.assertGreater(ok / total, 0.97)

    def test_fixture_lines(self):
        ok, total = self.counts()["sample"]
        # uses remaining x2 (own row), the timer, Oro's Sacrifice's "No Physical Damage"
        # (the site has no stat for it: 1.0.1.19)
        self.assertGreaterEqual(ok, total - 4)


class SiteToGameTests(unittest.TestCase):
    def test_site_stats_match_back(self):
        """Every stat of the subset a copied item can have, filled with numbers, gives its
        own id or an equivalent; what fails is a text the site lists under several ids."""
        results = cov.check_site(STATS)
        self.assertGreater(len(results), 900)
        failures = [r for r in results if not r.ok]
        self.assertTrue(all(r.cause in ("ambiguous text", "fixed number") for r in failures),
                        [(r.id, r.text, r.cause) for r in failures if r.cause not in
                         ("ambiguous text", "fixed number")])


class DiagnoseTests(unittest.TestCase):
    def test_causes(self):
        self.assertEqual(cov.diagnose(STATS, "#% increased Gold found in Map", "prefix",
                                      "Tablet")[0], "ambiguous text")
        self.assertEqual(cov.diagnose(STATS, "Grants the ability to fly", "prefix",
                                      "Rings")[0], "no such stat")

    def test_roll_forms(self):
        forms = dict((f, t) for t, f in cov.roll_forms("Expeditions contain (1-2) Vaal Relics in Map"))
        self.assertEqual(forms["low"], "Expeditions contain 1(1-2) Vaal Relics in Map")
        self.assertEqual(forms["high"], "Expeditions contain 2(1-2) Vaal Relics in Map")
        self.assertEqual(forms["one-singular"], "Expeditions contain 1(1-2) Vaal Relic in Map")
        reduced = dict((f, t) for t, f in cov.roll_forms("(5-7)% increased Pack Size in Map"))
        self.assertEqual(reduced["reduced"], "5(5-7)% reduced Pack Size in Map")


if __name__ == "__main__":
    unittest.main()
