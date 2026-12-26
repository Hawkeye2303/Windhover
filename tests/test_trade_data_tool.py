"""tools/trade_data.py and pricing/trade_data.py (Settings → Update trade data): dry run sends
nothing; --send makes exactly the 5 /data/ GETs; the summary says what changed."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.http import HttpResponse
from tests.pricing_fakes import Clock, FakeTransport, fixture, ok

_spec = importlib.util.spec_from_file_location(
    "trade_data", Path(tests.__file__).resolve().parents[1] / "tools" / "trade_data.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

FILTERS = {"result": [{"id": "map_filters", "title": "Waystone Filters",
                       "filters": [{"id": "map_tier", "text": "Waystone Tier"},
                                   {"id": "map_packsize", "text": "Pack Size"}]}]}
ITEMS = {"result": [{"id": "map", "label": "Maps",
                     "entries": [{"type": "Waystone (Tier 15)"}, {"type": "Waystone (Tier 16)"}]}]}
STATIC = {"result": [{"id": "Currency", "label": "Currency", "entries": [{"id": "divine"}]}]}
STATS = {"result": [{"id": "explicit", "entries": [
    {"id": "explicit.stat_1", "text": "# to maximum Life", "type": "explicit"}]}]}
LEAGUES = {"result": [{"id": "Forbidden Rites", "realm": "poe2", "text": "Forbidden Rites"},
                      {"id": "HC Forbidden Rites", "realm": "poe2", "text": "HC Forbidden Rites"},
                      {"id": "Standard", "realm": "poe2", "text": "Standard"},
                      {"id": "Settlers", "realm": "pc", "text": "Settlers"}]}


def run(argv, *responses, save=None):
    lines = []
    transport = FakeTransport(*responses)
    args = tool.parse_args(argv + (["--save", save] if save else []))
    clock = Clock()
    status = tool.run(args, transport, "someone@example.com", out=lines.append,
                      clock=clock, sleep=clock.sleep)
    return status, transport.requests, "\n".join(lines)


class TradeDataToolTests(unittest.TestCase):
    def test_dry_run_sends_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            status, requests, text = run([], save=d)
            self.assertEqual((status, requests, list(Path(d).iterdir())), (0, [], []))
        self.assertIn("Dry run: nothing sent", text)
        self.assertIn("/api/trade2/data/filters", text)
        self.assertEqual(tool.parse_args([]).save.parts[-2:], ("userdata", "trade_data"))

    def test_send_is_exactly_five_gets_and_saves_them(self):
        with tempfile.TemporaryDirectory() as d:
            status, requests, text = run(["--send"], ok(FILTERS), ok(fixture("trade_data_stats.json")),
                                         ok(ITEMS), ok(STATIC), ok(LEAGUES), save=d)
            self.assertEqual(status, 0)
            self.assertEqual([(m, u.rsplit("/", 1)[1]) for m, u, *_ in requests],
                             [("GET", "filters"), ("GET", "stats"), ("GET", "items"),
                              ("GET", "static"), ("GET", "leagues")])
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()),
                             ["filters.json", "items.json", "leagues.json", "meta.json",
                              "static.json", "stats.json"])
            self.assertEqual(json.loads((Path(d) / "filters.json").read_text(encoding="utf-8")), FILTERS)
            self.assertEqual(set(json.loads((Path(d) / "meta.json").read_text(encoding="utf-8"))),
                             set(tool.KINDS))
        self.assertIn("Filters: 2 (first download).", text)
        self.assertIn("Item types: 2 (first download).", text)
        self.assertIn("Trade site leagues: Forbidden Rites, HC Forbidden Rites, Standard.", text)
        self.assertIn("Not in data/leagues.json: HC Forbidden Rites.", text)
        self.assertIn("waiting", text)   # default 2:5 limit until the server sends its own

    def test_second_download_lists_what_changed(self):
        items2 = {"result": [{"id": "map", "label": "Maps", "entries": [
            {"type": "Waystone (Tier 16)"}, {"type": "Waystone (Tier 17)"}]}]}
        filters2 = {"result": [{"id": "map_filters", "title": "Waystone Filters",
                                "filters": [{"id": "map_tier", "text": "Waystone Tier"},
                                            {"id": "map_packsize", "text": "Pack Size"}]}]}
        with tempfile.TemporaryDirectory() as d:
            stats = fixture("trade_data_stats.json")
            run(["--send"], ok(FILTERS), ok(stats), ok(ITEMS), ok(STATIC), ok(LEAGUES), save=d)
            status, _, text = run(["--send"], ok(filters2), ok(stats), ok(items2), ok(STATIC),
                                  ok(LEAGUES), save=d)
        self.assertEqual(status, 0)
        self.assertIn("Filters: no change (2).", text)
        self.assertIn("Item types: 1 new (Waystone (Tier 17)), 1 removed (Waystone (Tier 15)); "
                      "2 in all.", text)
        self.assertIn("Stats: no change", text)

    def test_stops_at_the_first_error_and_keeps_what_arrived(self):
        with tempfile.TemporaryDirectory() as d:
            status, requests, text = run(["--send"], ok(FILTERS),
                                         HttpResponse(429, {"retry-after": "60"}, b""), save=d)
            self.assertEqual((status, len(requests)), (1, 2))   # no retry, nothing more asked
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["filters.json", "meta.json"])
        self.assertIn("rate limited, retry in 60s", text)
        self.assertIn("the rest weren't requested", text)


class OddListTests(unittest.TestCase):
    """Review finding I: a list that arrived empty, cut short or in another shape replaced
    the good one, and price checks stayed broken until a later update."""

    def update(self, folder, items=ITEMS, leagues=LEAGUES):
        return run(["--send"], ok(FILTERS), ok(fixture("trade_data_stats.json")), ok(items),
                   ok(STATIC), ok(leagues), save=folder)

    def saved(self, folder, name="items.json"):
        return json.loads((Path(folder) / name).read_text(encoding="utf-8"))

    def test_an_unusable_list_keeps_the_one_before(self):
        odd = {"empty": {"result": []},
               "a group that is text": {"result": ["maintenance"]},
               "an entry that is text": {"result": [{"id": "map", "entries": ["x", "y"]}]},
               "under half": {"result": [{"id": "map", "entries": [{"type": "Item 1"}]}]}}
        full = {"result": [{"id": "map", "entries": [{"type": f"Item {n}"} for n in range(3)]}]}
        for name, items in odd.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                self.update(d, full)
                before = self.saved(d, "meta.json")["items"]
                status, requests, text = self.update(d, items)
                self.assertEqual(self.saved(d), full)
                self.assertEqual(self.saved(d, "meta.json")["items"], before)
                self.assertEqual(len(requests), 5)            # the other lists still arrive
                self.assertEqual(status, 1)
                self.assertIn("Item types: ", text)
                self.assertIn("The list from before is kept", text)
                self.assertFalse(list(Path(d).glob("*.tmp")))

    def test_an_unusable_first_list_is_not_saved(self):
        with tempfile.TemporaryDirectory() as d:
            status, _, text = self.update(d, {"result": []})
            self.assertEqual(status, 1)
            self.assertFalse((Path(d) / "items.json").exists())
            self.assertIn("It wasn't saved", text)

    def test_a_replaced_list_is_kept_beside_the_new_one(self):
        more = {"result": [{"id": "map", "entries": [
            *ITEMS["result"][0]["entries"], {"type": "Waystone (Tier 17)"}]}]}
        with tempfile.TemporaryDirectory() as d:
            self.update(d)
            self.assertEqual(self.update(d, more)[0], 0)
            self.assertEqual((self.saved(d), self.saved(d, "items.prev.json")), (more, ITEMS))
            self.update(d, more)                              # no change: still the older one
            self.assertEqual(self.saved(d, "items.prev.json"), ITEMS)
            self.assertFalse((Path(d) / "stats.prev.json").exists())

    def test_leagues_may_become_few(self):
        """Leagues end: three of four gone is no sign of a cut list."""
        few = {"result": [{"id": "Standard", "realm": "poe2"}]}
        with tempfile.TemporaryDirectory() as d:
            self.update(d)
            self.assertEqual(self.update(d, leagues=few)[0], 0)
            self.assertEqual(self.saved(d, "leagues.json"), few)


class LeagueCheckTests(unittest.TestCase):
    def test_names_missing_on_either_side(self):
        from windhover.pricing.trade_data import league_check
        lines = league_check(["Conquerors of Wraeclast", "HC Conquerors of Wraeclast", "Standard"],
                             ["Conquerors of Wraeclast", "Hardcore Conquerors of Wraeclast",
                              "Standard"])
        self.assertEqual(lines[1:], ["Not on the trade site (yet): Hardcore Conquerors of Wraeclast.",
                                     "Not in data/leagues.json: HC Conquerors of Wraeclast."])


if __name__ == "__main__":
    unittest.main()
