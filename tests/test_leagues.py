import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.leagues import Leagues


def local(utc: str) -> datetime:
    return datetime.fromisoformat(utc).replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


class LeaguesTests(unittest.TestCase):
    def test_data_file(self):
        leagues = Leagues.from_file()
        self.assertEqual(leagues.permanent, ("Standard", "Hardcore"))
        start = local("2026-09-04 20:00:00")          # UTC in the file, local like Client.txt
        self.assertIsNone(leagues.at(start - timedelta(seconds=1)))          # "Older"
        self.assertEqual(leagues.at(start), "Forbidden Rites")
        self.assertEqual(leagues.at(datetime(2026, 11, 20, 23, 0)), "Forbidden Rites")
        end = local("2026-12-08 08:00:00")      # end of December 7 PST (hour unknown)
        self.assertEqual(leagues.at(end - timedelta(seconds=1)), "Forbidden Rites")
        self.assertIsNone(leagues.at(end))     # between leagues: no dated league
        launch = local("2026-12-11 19:00:00")   # 1.0: 11 AM PST, GGG's 1.0 FAQ
        self.assertIsNone(leagues.at(launch - timedelta(seconds=1)))
        self.assertEqual(leagues.at(launch), "Conquerors of Wraeclast")
        self.assertFalse(leagues.find("Conquerors of Wraeclast").provisional)
        self.assertEqual(leagues.find("HC Conquerors of Wraeclast").name,
                         "Conquerors of Wraeclast")
        self.assertFalse(leagues.find("Forbidden Rites").provisional)
        # Offered a week ahead, so it can be picked on launch day; variants follow it.
        self.assertEqual(leagues.choices(datetime(2026, 12, 3)),
                         ["Forbidden Rites", "Standard", "Hardcore"])
        self.assertEqual(leagues.choices(datetime(2026, 12, 6)),
                         ["Conquerors of Wraeclast", "HC Conquerors of Wraeclast",
                          "Forbidden Rites", "Standard", "Hardcore"])
        self.assertEqual(leagues.choices(datetime(2026, 8, 1)), ["Standard", "Hardcore"])
        # an ended league is no longer offered (the current setting is added by the app)
        self.assertEqual(leagues.choices(local("2026-12-09 12:00:00")),
                         ["Conquerors of Wraeclast", "HC Conquerors of Wraeclast",
                          "Standard", "Hardcore"])

    def test_variants_never_tag_history(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "leagues.json"
            path.write_text(json.dumps({"permanent": [], "dated": [
                {"name": "A", "start": "2026-12-11T21:00:00Z", "variants": ["HC A"]}]}),
                encoding="utf-8")
            leagues = Leagues.from_file(path)
        self.assertEqual(leagues.at(local("2026-12-12 00:00:00")), "A")
        self.assertEqual(leagues.names(), ["A", "HC A"])

    def test_next_league_ends_the_previous_one(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "leagues.json"
            path.write_text(json.dumps({"permanent": ["Standard"], "dated": [
                {"name": "B", "start": "2027-03-01T19:00:00Z"},
                {"name": "A", "start": "2026-12-11T19:00:00Z"}]}), encoding="utf-8")
            leagues = Leagues.from_file(path)
        self.assertEqual(leagues.at(local("2027-02-28 12:00:00")), "A")
        self.assertEqual(leagues.at(local("2027-03-01 19:00:00")), "B")
        self.assertEqual(leagues.choices(local("2027-04-01 00:00:00")), ["B", "A", "Standard"])



SITE_LIST = {"result": [{"id": "Forbidden Rites", "realm": "poe2"},
                        {"id": "HC Forbidden Rites", "realm": "poe2"},
                        {"id": "Early Access Standard", "realm": "poe2"},
                        {"id": "Standard", "realm": "poe2"}, {"id": "PC League", "realm": "pc"}]}


def site_leagues(downloaded="2026-12-09T10:00:00+00:00", data=SITE_LIST):
    from windhover.leagues import SiteLeagues
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "leagues.json").write_text(json.dumps(data), encoding="utf-8")
        if downloaded:
            (Path(d) / "meta.json").write_text(json.dumps(
                {"leagues": {"downloaded": downloaded}}), encoding="utf-8")
        return SiteLeagues.from_folder(Path(d))


class LeagueProblemTests(unittest.TestCase):
    """v0.25.0 (Part C of 2026-12-07): between Forbidden Rites' end and the 1.0 launch."""

    def setUp(self):
        self.leagues = Leagues.from_file()
        self.gap = local("2026-12-09 12:00:00")

    def problem(self, league, now=None, site=None):
        from windhover.leagues import league_problem
        return league_problem(league, now or self.gap, self.leagues, site)

    def test_no_league_between_leagues(self):
        from windhover.leagues import NO_LEAGUE
        self.assertIsNone(self.leagues.at(self.gap))
        self.assertEqual(self.problem(None), NO_LEAGUE)
        self.assertIn("Settings", NO_LEAGUE)

    def test_an_ended_league_is_a_problem(self):
        text = self.problem("Forbidden Rites")
        self.assertIn("Forbidden Rites has ended", text)
        self.assertIn("Settings → League", text)
        self.assertEqual(self.problem("Forbidden Rites", local("2026-12-01 12:00:00")), "")

    def test_a_league_before_its_start_is_a_problem(self):
        self.assertIn("starts", self.problem("Conquerors of Wraeclast"))
        self.assertIn("starts", self.problem("HC Conquerors of Wraeclast"))
        self.assertEqual(self.problem("Conquerors of Wraeclast", local("2026-12-11 19:00:00")), "")

    def test_the_trade_sites_list(self):
        site = site_leagues()
        self.assertEqual(site.names, ("Forbidden Rites", "HC Forbidden Rites",
                                      "Early Access Standard", "Standard"))   # poe2 only
        self.assertEqual(self.problem("Early Access Standard", site=site), "")
        self.assertEqual(self.problem("Standard", site=site), "")
        self.assertIn("doesn't have Hardcore", self.problem("Hardcore", site=site))
        # a list from before a league started never holds the new league against it
        launch = local("2026-12-11 20:00:00")
        self.assertEqual(self.problem("Conquerors of Wraeclast", launch, site), "")
        newer = site_leagues("2026-12-11T20:30:00+00:00")
        self.assertIn("doesn't have", self.problem("Conquerors of Wraeclast",
                                                   local("2026-12-11 21:00:00"), newer))
        # unknown age counts as current; no list at all is no problem
        self.assertIn("doesn't have", self.problem("Hardcore", site=site_leagues(None)))
        self.assertEqual(self.problem("Hardcore", site=None), "")

    def test_settings_offer_every_league_of_the_site(self):
        choices = self.leagues.choices(self.gap, site_leagues())
        self.assertEqual(choices, ["Conquerors of Wraeclast", "HC Conquerors of Wraeclast",
                                   "Early Access Standard", "Standard", "Hardcore"])
        # Forbidden Rites (ended) and HC Forbidden Rites (its variant) aren't offered


if __name__ == "__main__":
    unittest.main()
