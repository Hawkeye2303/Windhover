"""poe.ninja's prices of uniques (ritual/unique_prices.py): when it is asked, what is sent, and
what an error, an unchanged list or an odd answer does. Fake replies only."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import tests
from tests.pricing_fakes import FakeTransport, ok
from windhover import APP_VERSION, REPOSITORY_URL
from windhover.pricing.http import (ALLOWED_HOSTS, UNIQUE_PRICE_HOSTS, HttpError, HttpResponse,
                                    project_agent, tool_token)
from windhover.ritual import unique_prices as up
from windhover.ritual.estimates import Estimate, Estimates, OtherFormat, from_ninja, picture_of

LEAGUE = "Test League"
UA = project_agent()
ICON = ("https://web.poecdn.com/gen/image/WzI1LDE0LHsiZiI6IjJESXRlbXMvUmluZ3MvUmluZzEiLCJ3IjoxLCJo"
        "IjoxfV0/abc/Ring1.png")
"""[25,14,{"f":"2DItems/Rings/Ring1","w":1,"h":1}]"""


def answer(*lines, primary="divine"):
    """lines: (name, base type, value, listings, corrupted)."""
    return {"core": {"primary": primary, "rates": {"exalted": 400, "chaos": 20},
                     "items": [{"id": "exalted", "name": "Exalted Orb"},
                               {"id": "chaos", "name": "Chaos Orb"}]},
            "lines": [{"name": n, "baseType": b, "primaryValue": v, "listingCount": c,
                       "corrupted": x, "icon": ICON} for n, b, v, c, x in lines]}


def full(value=1.0, headers=None):
    """One good answer per category."""
    return [ok(answer((f"Unique {c}", "Base", value, 40, False)), headers)
            for c in up.CATEGORIES]


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "ritual_prices"
        self.now, self.slept = 1_800_000_000.0, []

    def prices(self, *responses, **options) -> up.UniquePrices:
        self.transport = FakeTransport(*responses)
        self.transport.allowed = UNIQUE_PRICE_HOSTS
        return up.UniquePrices(self.folder, self.transport, clock=lambda: self.now,
                               sleep=self.slept.append, **options)


class ParseTests(unittest.TestCase):
    def test_only_what_a_ritual_can_offer_counts(self):
        data = from_ninja(answer(
            ("Ring", "Gold Ring", 1.0, 40, False), ("Ring", "Gold Ring", 9.0, 5, True),
            ("Ring", "Runemastered Gold Ring", 50.0, 7, False),
            ("Coat", "Silk Coat", 0.5, 8, False), ("Coat", "Rag Coat", 2.0, 3, False),
            ("Axe", "Runeforged Axe", 3.0, 9, False)))
        self.assertEqual(data["uniques"], {"Ring": [1.0, 1.0, 40], "Coat": [0.5, 2.0, 3]})
        self.assertEqual(data["rates"], {"Exalted Orb": 400.0, "Chaos Orb": 20.0})
        self.assertEqual(data["pictures"],
                         {"Art/2DItems/Rings/Ring1.dds": [1, 1, "Ring", "Coat", "Axe"]})

    def test_another_format_is_refused_whole(self):
        good = answer(("Ring", "Gold Ring", 1.0, 40, False))
        for change in ({"core": None}, {"core": {**good["core"], "primary": "chaos"}},
                       {"lines": None}, {"lines": {"a": 1}}, {"lines": [{"n": "Ring"}]}):
            with self.subTest(change), self.assertRaises(OtherFormat):
                from_ninja({**good, **change})
        for other in ([], None, "x", 5):
            with self.subTest(other), self.assertRaises(OtherFormat):
                from_ninja(other)

    def test_odd_lines_are_left_out(self):
        data = answer(("Ring", "Gold Ring", 1.0, 40, False), ("A\nB", "x", 1.0, 1, False),
                      ("N" * 200, "x", 1.0, 1, False), ("Nan", "x", float("nan"), 1, False),
                      ("Text", "x", "9", 1, False), ("Minus", "x", -1.0, 1, False))
        data["lines"] += [None, 7, {"name": ["x"]}]
        self.assertEqual(list(from_ninja(data)["uniques"]), ["Ring"])

    def test_a_picture_path_is_only_taken_from_the_known_shape(self):
        self.assertEqual(picture_of(ICON), ("Art/2DItems/Rings/Ring1.dds", (1, 1)))
        for bad in (None, "", "https://x/y.png", "https://x/image/!!!/y.png",
                    "https://x/image/WzEsMix7ImYiOiIuLi8uLi94In1d/y.png"):
            self.assertIsNone(picture_of(bad), bad)


class UpdateTests(Case):
    def test_six_requests_one_after_the_other_and_what_is_sent(self):
        prices, seen = self.prices(*full()), []
        self.assertTrue(prices.due(LEAGUE))
        prices.update(LEAGUE, lambda done, total: seen.append((done, total)))
        self.assertEqual(len(self.transport.requests), 6)
        self.assertEqual(seen, [(n, 6) for n in range(6)])
        self.assertEqual(self.slept, [up.PAUSE_S] * 5)
        for (method, url, headers, body), category in zip(self.transport.requests,
                                                          up.CATEGORIES):
            self.assertEqual(method, "GET")
            self.assertEqual(url, f"{up.URL}?league=Test+League&type={category}")
            self.assertEqual(headers, {"User-Agent": UA, "Accept": "application/json"})
            self.assertIsNone(body)
        saved = prices.load(LEAGUE)
        self.assertEqual(len(saved.by_name), 6)
        self.assertEqual(saved.made, self.now)

    def test_not_asked_within_the_hour_nor_without_need(self):
        prices = self.prices(*full())
        prices.update(LEAGUE)
        self.now += 3599
        self.assertFalse(prices.due(LEAGUE))
        prices.update(LEAGUE)
        self.assertEqual(len(self.transport.requests), 6)
        self.now += 2
        self.assertTrue(prices.due(LEAGUE))
        self.assertTrue(prices.due("Another League"))
        self.assertFalse(prices.due(None))

    def test_longer_when_it_calls_its_list_fresh_for_longer(self):
        prices = self.prices(*full(headers={"Cache-Control": "public, max-age=7500",
                                            "Age": "300"}))
        prices.update(LEAGUE)
        self.now += 7100
        self.assertFalse(prices.due(LEAGUE))
        self.now += 200
        self.assertTrue(prices.due(LEAGUE))

    def test_an_unchanged_list_isnt_downloaded_again(self):
        prices = self.prices(*full(headers={"ETag": 'W/"abc"'}),
                             *[HttpResponse(304, {}, b"")] * 6)
        prices.update(LEAGUE)
        self.now += 4000
        prices.update(LEAGUE)
        self.assertEqual([r[2].get("If-None-Match") for r in self.transport.requests],
                         [None] * 6 + ['W/"abc"'] * 6)
        self.assertEqual(prices.load(LEAGUE).made, self.now)
        self.assertEqual(len(prices.load(LEAGUE).by_name), 6)
        self.assertFalse(prices.due(LEAGUE))

    def test_after_an_error_an_hour_without_a_request_also_after_a_restart(self):
        for bad, why in ((HttpError("network error: offline"), "no connection"),
                         (HttpResponse(500, {}, b""), "HTTP 500"),
                         (HttpResponse(200, {"content-type": "text/html"}, b"<html>"), "price list"),
                         (HttpResponse(200, {}, b"{broken"), "price list"),
                         (ok({"something": "else"}), "another shape")):
            with self.subTest(why):
                self.setUp()
                self.prices(*full()).update(LEAGUE)
                self.now += 4000
                prices = self.prices(ok(answer(("New", "Base", 9.0, 40, False))), bad)
                with self.assertRaises(up.UpdateFailed) as failed:
                    prices.update(LEAGUE)
                self.assertIn(why, str(failed.exception))
                self.assertEqual(len(self.transport.requests), 2)      # and no more
                again = self.prices()                                  # a restart
                self.assertFalse(again.due(LEAGUE))
                again.update(LEAGUE)
                self.now += 3590
                self.assertFalse(again.due(LEAGUE))
                kept = again.load(LEAGUE).by_name
                self.assertIn("New", kept)                             # came before the error
                self.assertIn("Unique UniqueArmours", kept)            # the old list stays
                self.now += 20
                self.assertTrue(again.due(LEAGUE))

    def test_its_own_longer_wait_is_followed(self):
        prices = self.prices(HttpResponse(429, {"retry-after": "9000"}, b""))
        with self.assertRaises(up.UpdateFailed):
            prices.update(LEAGUE)
        self.now += 8900
        self.assertFalse(prices.due(LEAGUE))
        self.now += 200
        self.assertTrue(prices.due(LEAGUE))

    def test_a_list_that_comes_back_empty_is_not_taken(self):
        many = answer(*[(f"U{i}", "Base", 1.0, 40, False) for i in range(9)])
        self.prices(*[ok(many)] * 6).update(LEAGUE)
        self.now += 4000
        prices = self.prices(ok(answer()))
        with self.assertRaises(up.UpdateFailed):
            prices.update(LEAGUE)
        self.assertEqual(len(prices.load(LEAGUE).by_name), 9)

    def test_a_folder_that_cant_be_written_still_waits(self):
        """Else every press would ask again, also after a 429."""
        self.folder.write_text("a file where the folder should be", encoding="utf-8")
        for first in (HttpResponse(429, {"Retry-After": "7200"}, b"", ""), full()[0]):
            prices = self.prices(first)
            with self.assertRaises(up.UpdateFailed):
                prices.update(LEAGUE)
            self.assertEqual(len(self.transport.requests), 1)
            self.assertFalse(prices.due(LEAGUE))
            prices.update(LEAGUE)
            self.assertEqual(len(self.transport.requests), 1)
        self.now += up.WAIT_S + 1
        self.assertTrue(prices.due(LEAGUE))

    def test_a_clock_that_was_ahead_doesnt_stop_the_updates(self):
        month = 30 * 24 * 3600.0
        self.now += month
        self.prices(*full(headers={"Cache-Control": "max-age=600"})).update(LEAGUE)
        self.now -= month
        self.assertEqual(self.prices().old(LEAGUE), list(up.CATEGORIES))
        self.now += month
        with self.assertRaises(up.UpdateFailed):
            self.now += 7200
            self.prices(HttpResponse(503, {}, b"", "")).update(LEAGUE)
        self.now -= month
        self.assertEqual(self.prices().wait()[0], 0.0)

    def test_the_contact_is_the_projects_page(self):
        self.assertEqual(UA, f"{tool_token()}/{APP_VERSION} "
                             f"(contact: {REPOSITORY_URL.removeprefix('https://')})")

    def test_another_source_needs_nothing_but_its_own_description(self):
        """A file of our own instead of poe.ninja: one `Source`."""
        self.prices(*full()).update(LEAGUE)           # what was saved from the source before
        own = up.Source("our file", "poe.ninja", ("all",),
                        lambda league, part: f"https://poe.ninja/{league}.json",
                        lambda data: {"rates": {}, "pictures": {}, "uniques": data["prices"]})
        prices = self.prices(ok({"prices": {"Ring": [1, 2, 30]}}), source=own)
        self.assertTrue(prices.due(LEAGUE))
        prices.update(LEAGUE)
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(prices.load(LEAGUE).by_name, {"Ring": Estimate(1.0, 2.0, 30)})
        self.assertEqual(prices.load(LEAGUE).source, "poe.ninja")
        self.assertFalse(prices.due(LEAGUE))

    def test_leagues_are_kept_apart_and_only_a_few(self):
        for n in range(6):
            self.prices(*full(value=n + 1.0)).update(f"League {n}")
        files = [p for p in self.folder.glob("*.json") if p.name != "state.json"]
        self.assertLessEqual(len(files), up.LEAGUES_KEPT)
        self.assertEqual(self.prices().load("League 5").league, "League 5")
        self.assertIsNone(self.prices().load("League 0"))

    def test_saved_files_that_are_broken_or_too_old_are_none(self):
        prices = self.prices(*full())
        prices.update(LEAGUE)
        good = json.loads(prices.path(LEAGUE).read_text(encoding="utf-8"))
        for text in ("", "[]", '{"league": "Test League"}',
                     json.dumps({**good, "league": "Other"})):
            prices.path(LEAGUE).write_text(text, encoding="utf-8")
            self.assertIsNone(prices.load(LEAGUE))
            self.assertTrue(prices.due(LEAGUE))
        prices.path(LEAGUE).write_text(json.dumps(good), encoding="utf-8")
        self.now += 8 * 24 * 3600
        self.assertIsNone(prices.load(LEAGUE))

    def test_the_age_is_the_oldest_lists(self):
        self.prices(*full()).update(LEAGUE)
        made = self.now
        data = json.loads(self.prices().path(LEAGUE).read_text(encoding="utf-8"))
        newer = copy.deepcopy(data)
        newer["categories"]["UniqueCharms"]["asked"] += 5000
        self.assertEqual(Estimates.from_saved(newer).made, made)
        self.assertEqual(Estimates.from_saved(newer).of(["Unique UniqueCharms", "None"]),
                         (Estimate(1.0, 1.0, 40), ["None"]))


class RuleTests(unittest.TestCase):
    def test_poe_ninja_only_through_its_own_transport(self):
        src = Path(up.__file__).resolve().parents[1]
        users = {p.name for p in src.rglob("*.py")
                 if "UNIQUE_PRICE_HOSTS" in p.read_text(encoding="utf-8")}
        self.assertEqual(users, {"http.py", "unique_prices.py"})
        callers = {p.name for p in src.rglob("*.py")
                   if "unique_prices import" in p.read_text(encoding="utf-8")}
        self.assertEqual(callers, {"ritual.py"})
        self.assertEqual(up.transport().allowed, UNIQUE_PRICE_HOSTS)
        self.assertFalse(UNIQUE_PRICE_HOSTS & ALLOWED_HOSTS)
        text = (src / "ui" / "ritual.py").read_text(encoding="utf-8")
        self.assertNotIn('"poe.ninja', text)                  # the source's name: SOURCE only
        self.assertEqual(text.count("updater.start("), 1)      # only for a press's window

    def test_an_answer_larger_than_allowed_is_refused(self):
        import gzip
        from windhover.pricing import http
        big = gzip.compress(b"0" * 5000)
        self.assertEqual(len(http._response(200, {"Content-Encoding": "gzip"}, big, "", 5000).body),
                         5000)
        with self.assertRaises(HttpError):
            http._response(200, {"Content-Encoding": "gzip"}, big, "", 4999)
        with self.assertRaises(EOFError):
            http._response(200, {"Content-Encoding": "gzip"}, big[:-9], "", 9999)
        self.assertIsNotNone(up.transport().max_bytes)


assert tests   # src/ is on the path
if __name__ == "__main__":
    unittest.main()
