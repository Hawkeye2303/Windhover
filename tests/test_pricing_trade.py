"""Trade client: query JSON, search + fetch, cache, rate limits, errors. Fake responses only."""
import json
import unittest
from urllib.parse import unquote

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.http import HttpError, HttpResponse
from windhover.pricing.ratelimit import RateLimited
from windhover.pricing.trade import (
    StatFilter, StatGroup, TradeClient, TradeConfig, TradeError, TradeQuery, base_type_query,
    parse_leagues, parse_stats, unique_query,
)
from tests.pricing_fakes import UA, Clock, FakeTransport, fixture, ok

LEAGUE = "Forbidden Rites"
SEARCH_LIMITS = {"X-Rate-Limit-Policy": "trade-search-request-limit",
                 "X-Rate-Limit-Rules": "Ip",
                 "X-Rate-Limit-Ip": "5:10:60,15:60:300,30:300:1800",
                 "X-Rate-Limit-Ip-State": "1:10:0,1:60:0,1:300:0"}
FETCH_LIMITS = {"X-Rate-Limit-Policy": "trade-fetch-request-limit",
                "X-Rate-Limit-Rules": "Ip",
                "X-Rate-Limit-Ip": "12:4:60,16:12:300",
                "X-Rate-Limit-Ip-State": "1:4:0,1:12:0"}

# Real headers from the first probe (2026-12-05): search and fetch are separate policies.
REAL_SEARCH_LIMITS = {"X-Rate-Limit-Policy": "trade-search-request-limit",
                      "X-Rate-Limit-Rules": "Ip",
                      "X-Rate-Limit-Ip": "5:10:60,15:60:300,30:300:1800,600:21600:3600",
                      "X-Rate-Limit-Ip-State": "1:10:0,1:60:0,1:300:0,1:21600:0"}
REAL_FETCH_LIMITS = {"X-Rate-Limit-Policy": "trade-fetch-request-limit",
                     "X-Rate-Limit-Rules": "Ip",
                     "X-Rate-Limit-Ip": "12:4:10,16:12:300,50:300:300,1000:21600:1800",
                     "X-Rate-Limit-Ip-State": "1:4:0,1:12:0,1:300:0,1:21600:0"}
# The real Mageblood search id: URL-safe base64 of the gzipped query, no padding. It holds
# only the query (decoded below), nothing private.
REAL_SEARCH_ID = ("H4sIAAAAAAAAAzWMMQ6AIBAEv2K25gWU9pZWhuLU05CcYOQsCOHvQmE7M5mCpKRvgi2It_oYYJF4ex9a"
                  "hVENAl3c2EQnrxLjDgPNd0ezevGah5FFG-2j9lnK7yn0-PCi_HThqqsfsyiZbHAAAAA")


def client(*responses, clock=None):
    clock = clock or Clock()
    transport = FakeTransport(*responses)
    return TradeClient(transport, lambda: UA, clock=clock, sleep=clock.sleep), transport, clock


class QueryTests(unittest.TestCase):
    def test_base_type_query_json(self):
        q = base_type_query("Corsair Cap").set_range("misc_filters", "ilvl", min=80)
        self.assertEqual(q.to_json(), {
            "query": {"status": {"option": "securable"}, "type": "Corsair Cap",
                      "stats": [{"type": "and", "filters": []}],
                      "filters": {"type_filters": {"filters": {"rarity": {"option": "nonunique"}}},
                                  "misc_filters": {"filters": {"ilvl": {"min": 80}}}}},
            "sort": {"price": "asc"}})

    def test_unique_and_stats(self):
        q = unique_query("Goldrim", "Felt Cap")
        q.add_stat(StatFilter("pseudo.pseudo_total_elemental_resistance", min=30))
        q.add_stat(StatFilter("explicit.stat_3372524247", min=10, max=20, disabled=True))
        q.stats.append(StatGroup("count", [StatFilter("explicit.stat_1"), StatFilter("explicit.stat_2")], min=1))
        q.set_option("misc_filters", "corrupted", False)
        body = q.to_json()["query"]
        self.assertEqual((body["name"], body["type"]), ("Goldrim", "Felt Cap"))
        self.assertEqual(body["stats"][0]["filters"][0],
                         {"id": "pseudo.pseudo_total_elemental_resistance", "disabled": False,
                          "value": {"min": 30}})
        self.assertEqual(body["stats"][0]["filters"][1]["value"], {"min": 10, "max": 20})
        self.assertTrue(body["stats"][0]["filters"][1]["disabled"])
        self.assertEqual(body["stats"][1]["value"], {"min": 1})
        self.assertEqual(body["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "false"})
        q.set_option("misc_filters", "corrupted", None)
        q.set_range("misc_filters", "ilvl")
        self.assertNotIn("filters", q.to_json()["query"])

    def test_key_is_canonical(self):
        a = TradeQuery(type="Ruby Ring").set_range("misc_filters", "ilvl", min=1).category("accessory.ring")
        b = TradeQuery(type="Ruby Ring").category("accessory.ring").set_range("misc_filters", "ilvl", min=1)
        self.assertEqual(a.key(), b.key())

    def test_validate_catches_our_mistakes_before_sending(self):
        config = TradeConfig.from_file()
        for bad in (TradeQuery(), TradeQuery(type="X", status="everything"),
                    TradeQuery(type="X", stats=[StatGroup("sum")]),
                    TradeQuery(type="X").add_stat(StatFilter("+# to maximum Life")),
                    TradeQuery(type="X").set_option("nonsense_filters", "a", "b")):
            with self.assertRaises(ValueError):
                bad.validate(config)
        base_type_query("Corsair Cap").validate(config)

    def test_browser_urls(self):
        c, transport, _ = client()
        self.assertEqual(c.browser_url(LEAGUE, "Ab3dEf9Gh"),
                         "https://www.pathofexile.com/trade2/search/poe2/Forbidden%20Rites/Ab3dEf9Gh")
        url = c.browser_url(LEAGUE, query=base_type_query("Corsair Cap"))
        prefix = "https://www.pathofexile.com/trade2/search/poe2/Forbidden%20Rites?q="
        self.assertTrue(url.startswith(prefix))
        self.assertEqual(json.loads(unquote(url[len(prefix):])),
                         base_type_query("Corsair Cap").to_json())
        self.assertEqual(transport.requests, [])   # building a URL never sends anything


class ClientTests(unittest.TestCase):
    def test_price_check_searches_then_fetches_ten(self):
        c, transport, _ = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                 ok(fixture("trade_fetch.json"), FETCH_LIMITS))
        check = c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        (m1, url1, h1, body1), (m2, url2, h2, body2) = transport.requests
        self.assertEqual((m1, url1), ("POST", "https://www.pathofexile.com/api/trade2/search/Forbidden%20Rites"))
        self.assertEqual(json.loads(body1), base_type_query("Corsair Cap").to_json())
        self.assertEqual(h1["Content-Type"], "application/json")
        self.assertEqual(m2, "GET")
        self.assertEqual(url2, "https://www.pathofexile.com/api/trade2/fetch/"
                               "a1,a2,a3,a4,a5,a6,a7,a8,a9,a10?query=Ab3dEf9Gh")
        for headers in (h1, h2):
            self.assertEqual(headers["User-Agent"], UA)
            self.assertFalse({k.lower() for k in headers} & {"cookie", "authorization"})
        self.assertEqual((check.search.total, len(check.search.ids)), (37, 12))
        self.assertEqual([l.id for l in check.listings], ["a1", "a2", "a3", "a4", "a7"])   # gone/null dropped
        first, afk = check.listings[0], check.listings[1]
        self.assertEqual((first.amount, first.currency, first.ilvl, first.online), (2, "exalted", 79, True))
        self.assertTrue(afk.afk and afk.instant and afk.corrupted)
        self.assertFalse(check.listings[2].online)
        self.assertIsNone(check.listings[4].amount)
        ex = check.estimates[0]
        self.assertEqual((ex.currency, ex.low, ex.median, ex.high, ex.count), ("exalted", 2, 3, 10, 3))
        self.assertEqual(check.estimates[1].currency, "divine")
        self.assertTrue(check.browser_url.endswith("/trade2/search/poe2/Forbidden%20Rites/Ab3dEf9Gh"))
        self.assertFalse(check.from_cache)
        # no character names are kept; the seller's account name only in memory with its
        # listing (v0.46.0, "Open on trade site"), never in a repr (logs, errors)
        self.assertNotIn("ExampleSeller", repr(check))
        self.assertNotIn("ExampleChar", repr(check))
        self.assertTrue(first.seller.startswith("ExampleSeller"))
        self.assertNotIn("ExampleChar", repr(vars(first)))

    def test_same_check_again_is_cached_then_expires(self):
        c, transport, clock = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                     ok(fixture("trade_fetch.json"), FETCH_LIMITS))
        c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        clock.t += 120
        again = c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertTrue(again.from_cache)
        self.assertEqual(len(transport.requests), 2)
        clock.t += 200   # past cache_seconds (300)
        transport.responses += [ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                ok(fixture("trade_fetch.json"), FETCH_LIMITS)]
        self.assertFalse(c.price_check(base_type_query("Corsair Cap"), LEAGUE).from_cache)
        self.assertEqual(len(transport.requests), 4)

    def test_429_is_reported_not_retried(self):
        limited = HttpResponse(429, {k.lower(): v for k, v in {
            **SEARCH_LIMITS, "X-Rate-Limit-Ip-State": "6:10:60,6:60:0,6:300:0",
            "Retry-After": "60"}.items()},
            b'{"error":{"code":3,"message":"Rate limit exceeded"}}')
        c, transport, clock = client(limited)
        with self.assertRaises(RateLimited) as caught:
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertEqual(str(caught.exception), "rate limited, retry in 60s")
        self.assertEqual(len(transport.requests), 1)
        # pressing again 10 s later sends nothing
        clock.t += 10
        with self.assertRaises(RateLimited) as caught:
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertEqual(caught.exception.retry_in, 50)
        self.assertEqual(len(transport.requests), 1)

    def test_a_search_429_stops_fetches_and_data_lists_too(self):
        """1.0.2.3: the site's block on one kind holds every trade request until it ends:
        Load more's fetch and Update trade data send nothing (before, only a 429 without
        rule headers did that)."""
        first = ok(fixture("trade_search.json"), SEARCH_LIMITS)
        fetched = ok(fixture("trade_fetch.json"), FETCH_LIMITS)
        limited = HttpResponse(429, {k.lower(): v for k, v in {
            **SEARCH_LIMITS, "X-Rate-Limit-Ip-State": "6:10:60,6:60:0,6:300:0",
            "Retry-After": "60"}.items()}, b'{"error":{"code":3}}')
        c, transport, clock = client(first, fetched, limited)
        check = c.price_check(base_type_query("Corsair Cap"), LEAGUE, count=1)
        with self.assertRaises(RateLimited):
            c.price_check(base_type_query("Ruby Ring"), LEAGUE)
        self.assertEqual(len(transport.requests), 3)
        self.assertGreater(c.limiter.hold("fetch")[0], 0)
        with self.assertRaises(RateLimited) as caught:
            c.fetch_more(check)
        self.assertTrue(caught.exception.restricted)
        with self.assertRaises(RateLimited):
            c.download_data("stats")
        self.assertEqual(len(transport.requests), 3)         # nothing more went out
        clock.t += 60                                          # the block is over
        self.assertEqual(c.limiter.hold("fetch")[0], 0)

    def test_the_logs_4_of_5_holds_a_search_6_s_later(self):
        """1.0.2.6, the user's trade log of 2026-12-17: the search answer at 00:20:24 said
        4 of 5 in 10 s (other programs on the connection had searched too); the search at
        00:20:30 went out and got a 429. Now it isn't sent at :30: a click waits until the
        window is taken to have cleared (one full window after that answer), and nothing at
        all is sent when the wait is longer than the click may wait."""
        rule = REAL_SEARCH_LIMITS["X-Rate-Limit-Ip"]
        log = [(13, "1:10:0,1:60:0,5:300:0,53:21600:0"), (16, "2:10:0,2:60:0,6:300:0,54:21600:0"),
               (21, "2:10:0,3:60:0,7:300:0,55:21600:0"), (24, "4:10:0,5:60:0,9:300:0,57:21600:0")]
        answers = [ok(fixture("trade_search.json"),
                      dict(REAL_SEARCH_LIMITS, **{"X-Rate-Limit-Ip-State": state}))
                   for _, state in log]
        answers.append(ok(fixture("trade_search.json"), REAL_SEARCH_LIMITS))
        c, transport, clock = client(*answers, clock=Clock(0.0))
        sent_at = []
        send = transport.send
        transport.send = lambda *a: (sent_at.append(clock.t), send(*a))[1]
        for at, _ in log:
            clock.t = at
            c.search(base_type_query("Corsair Cap"), LEAGUE)
        clock.t = 30.0
        self.assertEqual(c.search_hold()[1:], ("shared", "search"))
        waits = []
        with self.assertRaises(RateLimited):            # no waiting allowed: nothing sent
            c.limiter.acquire("search", max_wait=0)
        c.search(base_type_query("Ruby Ring"), LEAGUE, on_wait=waits.append)
        self.assertEqual(len(waits), 1)
        self.assertAlmostEqual(waits[0], 5.0)           # until 24 + 10 + 1 = 35
        self.assertEqual(sent_at, [13, 16, 21, 24, 35])  # never at 00:20:30

    def test_waits_briefly_within_the_limit_and_tells_the_ui(self):
        c, transport, clock = client(*[ok(fixture("trade_search.json"), SEARCH_LIMITS)] * 2)
        waits = []
        c.search(base_type_query("Corsair Cap"), LEAGUE)
        c.search(base_type_query("Ruby Ring"), LEAGUE, on_wait=waits.append)
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(waits, [])   # server's 5:10 limit replaced the cautious default
        state = dict(SEARCH_LIMITS, **{"X-Rate-Limit-Ip-State": "4:10:0,4:60:0,4:300:0"})
        c.limiter.update("search", 200, {k.lower(): v for k, v in state.items()})
        transport.responses.append(ok(fixture("trade_search.json"), SEARCH_LIMITS))
        # 4 of 5 used (margin: 4) -> the oldest leaves the 10+1 s window in 11 s: too long
        with self.assertRaises(RateLimited):
            c.search(base_type_query("Vile Robe"), LEAGUE, on_wait=waits.append)
        clock.t += 5          # now 6 s: short enough to wait for
        start = clock.t
        c.search(base_type_query("Vile Robe"), LEAGUE, on_wait=waits.append)
        self.assertEqual(len(waits), 1)
        self.assertAlmostEqual(waits[0], 6.0)
        self.assertAlmostEqual(clock.t - start, 6.0)
        self.assertEqual(len(transport.requests), 3)

    def test_a_search_is_not_sent_when_its_fetch_cannot_follow(self):
        """v0.23.0: fetches near their stop (40 of 50 per 5 min = 80 %): the Search is
        refused before anything is sent, as our pause, not the site's restriction."""
        c, transport, _ = client()
        c.limiter.update("fetch", 200, {**{k.lower(): v for k, v in REAL_FETCH_LIMITS.items()},
                                        "x-rate-limit-ip-state": "1:4:0,1:12:0,40:300:0,40:21600:0"})
        with self.assertRaises(RateLimited) as caught:
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertFalse(caught.exception.restricted)
        self.assertGreater(caught.exception.retry_in, c.config.max_wait_seconds)
        self.assertEqual(transport.requests, [])
        self.assertEqual(c.search_hold()[1:], ("stop", "fetch"))

    def test_a_search_and_its_fetch_each_wait_their_short_turn(self):
        """Fetches spaced out (a short wait): both go, the fetch after its wait."""
        c, transport, clock = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                     ok(fixture("trade_fetch.json"), REAL_FETCH_LIMITS))
        c.limiter.update("fetch", 200, {**{k.lower(): v for k, v in REAL_FETCH_LIMITS.items()},
                                        "x-rate-limit-ip-state": "1:4:0,1:12:0,35:300:0,35:21600:0"})
        waits = []
        c.price_check(base_type_query("Corsair Cap"), LEAGUE, on_wait=waits.append)
        self.assertEqual(len(transport.requests), 2)
        self.assertEqual(len(waits), 1)          # 35 of 50 = 70 %: a 4 s spacing
        self.assertAlmostEqual(waits[0], 4.0)

    def test_skips_search_when_fetch_is_blocked(self):
        c, transport, _ = client()
        c.limiter.update("fetch", 429, {"retry-after": "30"})
        with self.assertRaises(RateLimited):
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertEqual(transport.requests, [])

    def test_errors(self):
        bad = HttpResponse(400, {}, json.dumps(fixture("trade_error_invalid.json")).encode())
        c, _, _ = client(bad)
        with self.assertRaises(TradeError) as caught:
            c.search(base_type_query("Corsair Cap"), LEAGUE)
        self.assertEqual((caught.exception.status, caught.exception.code), (400, 2))
        self.assertIn("Invalid query", str(caught.exception))
        c, _, _ = client(HttpResponse(403, {}, b"<html>Just a moment...</html>"))
        with self.assertRaisesRegex(TradeError, "bot check"):
            c.search(base_type_query("Corsair Cap"), LEAGUE)
        c, _, _ = client(HttpError("network error: timed out"))
        with self.assertRaisesRegex(TradeError, "timed out"):
            c.search(base_type_query("Corsair Cap"), LEAGUE)

    def test_open_in_browser_uses_search_id_after_a_search_else_q_link(self):
        q, other = base_type_query("Corsair Cap"), base_type_query("Ruby Ring")
        id_link = "https://www.pathofexile.com/trade2/search/poe2/Forbidden%20Rites/Ab3dEf9Gh"
        q_link = "https://www.pathofexile.com/trade2/search/poe2/Forbidden%20Rites?q="
        # no search sent yet
        c, transport, clock = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                     HttpResponse(500, {}, b"oops"))
        self.assertTrue(c.open_in_browser_url(q, LEAGUE).startswith(q_link))
        self.assertEqual(transport.requests, [])
        # search worked, fetch failed: the search id is still good
        with self.assertRaises(TradeError):
            c.price_check(q, LEAGUE)
        self.assertEqual(c.open_in_browser_url(q, LEAGUE), id_link)
        self.assertTrue(c.open_in_browser_url(other, LEAGUE).startswith(q_link))   # other item
        self.assertTrue(c.open_in_browser_url(q, "Standard").startswith(
            "https://www.pathofexile.com/trade2/search/poe2/Standard?q="))        # other league
        clock.t += 301   # the search id is forgotten with the result cache
        self.assertTrue(c.open_in_browser_url(q, LEAGUE).startswith(q_link))
        self.assertEqual(len(transport.requests), 2)   # building links sent nothing more
        # failed search: ?q= link
        c, _, _ = client(HttpResponse(400, {}, json.dumps(fixture("trade_error_invalid.json")).encode()))
        with self.assertRaises(TradeError):
            c.search(q, LEAGUE)
        self.assertTrue(c.open_in_browser_url(q, LEAGUE).startswith(q_link))
        # a full price check carries the search-id link, also when answered from the cache
        c, _, _ = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                         ok(fixture("trade_fetch.json"), FETCH_LIMITS))
        self.assertEqual(c.price_check(q, LEAGUE).browser_url, id_link)
        self.assertEqual(c.price_check(q, LEAGUE).browser_url, id_link)
        # an id the fetch check would refuse never goes into a link
        c, _, _ = client(ok({"id": "bad id!", "result": [], "total": 0}, SEARCH_LIMITS))
        c.search(q, LEAGUE)
        self.assertTrue(c.open_in_browser_url(q, LEAGUE).startswith(q_link))

    def test_needs_league_and_contact(self):
        c, transport, _ = client()
        with self.assertRaisesRegex(TradeError, "league"):
            c.search(base_type_query("Corsair Cap"), "")
        from windhover.pricing.http import ContactMissing, user_agent
        nocontact = TradeClient(transport, lambda: user_agent(""))
        with self.assertRaises(ContactMissing):
            nocontact.search(base_type_query("Corsair Cap"), LEAGUE)
        self.assertEqual(transport.requests, [])

    def test_fetch_refuses_malformed_ids(self):
        c, transport, _ = client()
        for ids, search_id in ((["a1", "../x"], "Ab3"), (["a1"], "Ab3&x=1"),
                               (["a1"], "Ab3/../x?"), (["a1"], "Ab 3"), (["a1"], ""),
                               (["a1"], "A" * 4097), (["a1,a2"], "Ab3"), (["a1/"], "Ab3"),
                               (["a1+"], "Ab3"), (["a" * 129], "Ab3"), (["a1"], "Ab3\n")):
            with self.assertRaises(ValueError, msg=(ids, search_id)):
                c.fetch(ids, search_id)
        with self.assertRaises(ValueError):
            c.fetch([f"a{i}" for i in range(11)], "Ab3")
        self.assertEqual(transport.requests, [])

    def test_real_search_id_and_listing_ids(self):
        import base64
        import gzip
        query = json.loads(gzip.decompress(base64.urlsafe_b64decode(REAL_SEARCH_ID + "==")))
        self.assertEqual(query, unique_query("Mageblood", "Utility Belt").to_json()["query"])
        c, transport, _ = client(ok(fixture("trade_fetch.json"), REAL_FETCH_LIMITS))
        ids = ["906ccf3a6f5fb4285f7c09f434f85951f5fb5fce848913bd6aa26ee7cbee1cca",
               "4e4cd32e4ec5ce7439f29cee5ab1b731abf5fe5886d14bbb4ed7c1839a567e2a"]
        c.fetch(ids, REAL_SEARCH_ID)
        self.assertTrue(transport.requests[0][1].endswith(",".join(ids) + "?query=" + REAL_SEARCH_ID))

    def test_search_and_fetch_limits_are_tracked_separately(self):
        c, transport, clock = client(*[ok(fixture("trade_search.json"), REAL_SEARCH_LIMITS)] * 4,
                                     *[ok(fixture("trade_fetch.json"), REAL_FETCH_LIMITS)] * 4)
        start = clock.t
        for name in ("A", "B", "C", "D"):   # 4 searches: 80 % of the 5-per-10 s limit
            c.search(base_type_query(name), LEAGUE)
        # the 4th was spaced out (3 of 5 used: 2 s, Pacing), then the stop holds until the
        # first leaves the 10 + 1 s window
        self.assertAlmostEqual(clock.t - start, 2.0)
        self.assertAlmostEqual(c.limiter.wait_time("search"), 9.0)
        self.assertEqual(c.limiter.wait_time("fetch"), 0)              # fetch is untouched
        for _ in range(4):
            c.fetch(["a1"], "Ab3")
        self.assertEqual(c.limiter.wait_time("fetch"), 0)   # 12 per 4 s: plenty left
        # a fetch 429 blocks fetches only
        c.limiter.update("fetch", 429, {**{k.lower(): v for k, v in REAL_FETCH_LIMITS.items()},
                                        "retry-after": "10"})
        clock.t += 11
        self.assertEqual(c.limiter.wait_time("search"), 0)
        self.assertEqual(c.limiter.wait_time("fetch"), 0)   # Retry-After 10 s is over too
        # a 429 WITHOUT rule headers isn't from the documented rules: its scope is unknown,
        # so it blocks searches too (v0.22.1, the 600 s lockout of 2026-12-07)
        c.limiter.update("fetch", 429, {"retry-after": "30"})
        self.assertAlmostEqual(c.limiter.wait_time("search"), 30.0)
        self.assertAlmostEqual(c.limiter.wait_time("fetch"), 30.0)
        self.assertEqual(len(transport.requests), 8)

    def test_the_lockout_of_2026_12_07_blocks_every_request(self):
        """A search answered 200 (3 of 15 per minute, 17 of 30 per 5 min), then its fetch
        answered 429 with Retry-After 600 and no rate-limit headers at all (the log of
        2026-12-07 20:02:09). The next click sends nothing, not even the search; after the
        600 s nothing is sent by itself."""
        refused = HttpResponse(429, {"retry-after": "600", "server": "cloudflare",
                                     "cf-ray": "0123456789abcdef-XYZ"}, b"")
        state = {**{k.lower(): v for k, v in REAL_SEARCH_LIMITS.items()},
                 "x-rate-limit-ip-state": "1:10:0,3:60:0,17:300:0,17:21600:0"}
        c, transport, clock = client(ok(fixture("trade_search.json"), state), refused)
        with self.assertRaises(RateLimited) as caught:
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertTrue(caught.exception.restricted)
        self.assertTrue(caught.exception.unknown_scope)
        self.assertEqual(len(transport.requests), 2)
        clock.t += 39   # the user's second click (20:02:48)
        with self.assertRaises(RateLimited) as caught:
            c.price_check(base_type_query("Vile Robe"), LEAGUE)
        self.assertAlmostEqual(caught.exception.retry_in, 561)
        self.assertEqual(len(transport.requests), 2)   # no search spent
        self.assertAlmostEqual(c.limiter.wait_time("data"), 561)   # same host: also held
        clock.t += 561
        self.assertEqual(c.limiter.wait_time("search"), 0)
        self.assertEqual(len(transport.requests), 2)   # and nothing was sent by itself

    def test_fetch_accepts_poe2_gzip_base64_search_id(self):
        # PoE2 search ids are gzip+base64 ("H4sI..."), seen 2026-12-05 with a real Mageblood
        # search. Stand-in built the same way from a made-up query: standard base64 has
        # '+', '/' and '=' padding, which must reach the server percent-encoded.
        import base64
        import gzip
        packed = gzip.compress(b'{"query":{"name":"Example","type":"Example Belt"},'
                               b'"sort":{"price":"asc"}}', mtime=0)
        search_id = base64.b64encode(packed).decode()
        self.assertTrue(search_id.startswith("H4sI"))
        for sid in (search_id, base64.urlsafe_b64encode(packed).decode(),
                    "H4sIAAAAAAAAA+1Y/2/aOhD+V0x=", "Ab3dEf9Gh"):
            c, transport, _ = client(ok(fixture("trade_fetch.json"), FETCH_LIMITS))
            ids = ["c0ffee" * 10 + "abcd", "a2"]   # 64-char hex like real listing ids
            c.fetch(ids, sid)
            url = transport.requests[0][1]
            prefix = "https://www.pathofexile.com/api/trade2/fetch/" + ",".join(ids) + "?query="
            self.assertTrue(url.startswith(prefix))
            encoded = url[len(prefix):]
            self.assertNotRegex(encoded, r"[+/=&?#]")
            self.assertEqual(unquote(encoded), sid)
        self.assertNotRegex(c.browser_url(LEAGUE, search_id).rsplit("/", 1)[1], r"[+/=]")

    def test_data_endpoints(self):
        c, transport, _ = client(ok(fixture("trade_data_stats.json")),
                                 ok(fixture("trade_data_leagues.json")))
        stats = parse_stats(c.download_data("stats"))
        self.assertEqual([s.id for s in stats], ["pseudo.pseudo_total_elemental_resistance",
                                                 "explicit.stat_3372524247", "explicit.stat_3299347043"])
        self.assertEqual(stats[1].group, "explicit")
        self.assertEqual(parse_leagues(c.download_data("leagues")),
                         ["Forbidden Rites", "Standard", "Hardcore"])
        self.assertEqual(transport.requests[0][1], "https://www.pathofexile.com/api/trade2/data/stats")
        with self.assertRaises(ValueError):
            c.download_data("characters")


class RefusedHoldTests(unittest.TestCase):
    """1.0.6.2: a search the trade site refused itself (a 4xx but 429) isn't sent again for
    REFUSED_HOLD_SECONDS by any caller of the client (price check, Find upgrades, loot
    mode); nothing is sent while it is held, a changed search goes at once."""

    REFUSED = {"error": {"code": 2, "message": "Unknown stat provided: explicit.stat_1"}}

    def test_a_refused_search_is_held_for_a_minute_without_a_request(self):
        from windhover.pricing.trade import REFUSED_HOLD_SECONDS, RefusedRecently
        c, transport, clock = client(ok(self.REFUSED, SEARCH_LIMITS, status=400))
        query = base_type_query("Corsair Cap")
        with self.assertRaises(TradeError) as first:
            c.price_check(query, LEAGUE)
        self.assertTrue(first.exception.rejected)
        self.assertEqual(len(transport.requests), 1)
        clock.t += 30
        with self.assertRaises(RefusedRecently) as held:
            c.price_check(query, LEAGUE)
        self.assertEqual(len(transport.requests), 1)   # nothing sent
        self.assertAlmostEqual(held.exception.seconds, REFUSED_HOLD_SECONDS - 30)
        self.assertFalse(held.exception.rejected)      # not a refusal of its own
        self.assertIn("in 30 s", str(held.exception))
        self.assertEqual(c.refused_left(LEAGUE, query), REFUSED_HOLD_SECONDS - 30)
        # the hold didn't grow from the held attempt; at its end the search goes again
        clock.t += 30
        self.assertEqual(c.refused_left(LEAGUE, query), 0.0)
        transport.responses += [ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                ok(fixture("trade_fetch.json"), FETCH_LIMITS)]
        c.price_check(query, LEAGUE)
        self.assertEqual(len(transport.requests), 3)

    def test_a_refusal_of_no_single_mod_holds_the_whole_league(self):
        """Review finding F: a league the site no longer has refused every item's search, one
        new 4xx per item. Another league goes at once."""
        from windhover.pricing.trade import LEAGUE_HELD_TEXT, RefusedRecently
        gone = {"error": {"code": 1, "message": "Resource not found"}}
        c, transport, clock = client(ok(gone, SEARCH_LIMITS, status=404))
        with self.assertRaises(TradeError) as first:
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertTrue(first.exception.holds_league)
        clock.t += 20
        with self.assertRaises(RefusedRecently) as held:
            c.price_check(base_type_query("Leather Cap"), LEAGUE)
        self.assertEqual(len(transport.requests), 1)       # nothing sent
        self.assertEqual(str(held.exception), LEAGUE_HELD_TEXT.format(seconds=40))
        self.assertTrue(held.exception.league)
        transport.responses += [ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                ok(fixture("trade_fetch.json"), FETCH_LIMITS)] * 2
        c.price_check(base_type_query("Leather Cap"), "Standard")
        clock.t += 40
        c.price_check(base_type_query("Leather Cap"), LEAGUE)
        self.assertEqual(len(transport.requests), 5)

    def test_too_complex_holds_only_its_own_search(self):
        c, transport, _clock = client(
            ok({"error": {"code": 2, "message": "Query is too complex."}}, SEARCH_LIMITS,
               status=400),
            ok(fixture("trade_search.json"), SEARCH_LIMITS),
            ok(fixture("trade_fetch.json"), FETCH_LIMITS))
        with self.assertRaises(TradeError):
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        c.price_check(base_type_query("Leather Cap"), LEAGUE)
        self.assertEqual(len(transport.requests), 3)

    def test_a_changed_search_or_another_league_goes_at_once(self):
        c, transport, clock = client(ok(self.REFUSED, SEARCH_LIMITS, status=400),
                                     ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                     ok(fixture("trade_fetch.json"), FETCH_LIMITS))
        with self.assertRaises(TradeError):
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        clock.t += 5
        c.price_check(base_type_query("Leather Cap"), LEAGUE)
        self.assertEqual(len(transport.requests), 3)
        self.assertEqual(c.refused_left("Standard", base_type_query("Corsair Cap")), 0.0)

    def test_a_rate_limit_or_a_server_error_is_not_held(self):
        for status in (429, 500, 503):
            c, transport, clock = client(ok({"error": {"code": 3, "message": "x"}},
                                            SEARCH_LIMITS, status=status))
            query = base_type_query("Corsair Cap")
            with self.assertRaises((TradeError, RateLimited)):   # a 429 is the limiter's
                c.price_check(query, LEAGUE)
            self.assertEqual(c.refused_left(LEAGUE, query), 0.0, status)


class MoreListingsTests(unittest.TestCase):
    """A Search brings 10 listings, one search and one fetch, never more by itself (1.0.2.7;
    v0.77.0 to 1.0.2.6 a second fetch followed when the limit had room); the user's click
    on "Load 10 more" fetches 10 more of the same search, up to all its ids."""

    def first(self, *more):
        c, transport, clock = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                     ok(fixture("trade_fetch.json"), FETCH_LIMITS), *more)
        return c, transport, clock, c.price_check(base_type_query("Corsair Cap"), LEAGUE)

    def test_a_search_is_one_search_and_one_fetch_of_10_even_with_room(self):
        config = TradeConfig.from_file()
        self.assertEqual(config.fetch_batch, 10)
        self.assertFalse(hasattr(config, "listings_per_search"))   # the second page is gone
        c, transport, clock, check = self.first(ok(fixture("trade_fetch.json"), FETCH_LIMITS))
        self.assertEqual([m for m, *_ in transport.requests], ["POST", "GET"])
        self.assertEqual((check.fetched, check.more), (10, 2))     # 12 ids, 10 fetched
        self.assertEqual(c.limiter.hold("fetch")[0], 0)            # room, and still nothing
        self.assertEqual(len(transport.requests), 2)

    def test_the_next_ids_of_the_same_search(self):
        c, transport, clock, check = self.first(ok({"result": []}, FETCH_LIMITS))
        self.assertEqual((check.fetched, check.more), (10, 2))
        more, new = c.fetch_more(check)
        method, url, headers, _ = transport.requests[-1]
        self.assertEqual(method, "GET")
        self.assertEqual(url, "https://www.pathofexile.com/api/trade2/fetch/a11,a12"
                              "?query=Ab3dEf9Gh")
        self.assertEqual(headers["User-Agent"], UA)
        self.assertEqual((more.fetched, more.more, new), (12, 0, []))
        self.assertEqual(more.listings, check.listings)
        self.assertEqual(c.fetch_more(more), (more, []))   # nothing left: nothing sent
        self.assertEqual(len(transport.requests), 3)

    def test_listings_the_site_no_longer_has_are_counted(self):
        """1.0.4.2 (the maintainer's screenshot: 8 listings of 10 fetched): the fixture's
        answer for 10 ids has a `gone` entry (a5), a `null` and only 7 entries, so 5
        listings came back and 5 are missing; fetched - missing == listings."""
        c, transport, clock, check = self.first()
        self.assertEqual((check.fetched, len(check.listings), check.missing), (10, 5, 5))
        self.assertEqual([l.id for l in check.listings], ["a1", "a2", "a3", "a4", "a7"])

    def test_load_more_after_missing_ones_neither_skips_nor_repeats(self):
        """The next page starts after the ids asked for, not after the listings that came
        back: a11 and a12 (a11 sold meanwhile, `null`), and every id asked once."""
        page = fixture("trade_fetch.json")
        a12 = dict(page["result"][0], id="a12")
        c, transport, clock, check = self.first(ok({"result": [None, a12]}, FETCH_LIMITS))
        more, new = c.fetch_more(check)
        self.assertTrue(transport.requests[-1][1].startswith(
            "https://www.pathofexile.com/api/trade2/fetch/a11,a12?"))
        self.assertEqual([l.id for l in new], ["a12"])
        self.assertEqual((more.fetched, len(more.listings), more.missing, more.more),
                         (12, 6, 6, 0))
        asked = [i for _, url, *_ in transport.requests if "/fetch/" in url
                 for i in url.split("/fetch/")[1].split("?")[0].split(",")]
        self.assertEqual(asked, [f"a{n}" for n in range(1, 13)])   # each once, in order
        again = c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertTrue(again.from_cache)
        self.assertEqual(again.missing, 6)   # the cache keeps the count

    def test_nothing_missing_when_every_id_comes_back(self):
        page = fixture("trade_fetch.json")
        full = {"result": [dict(page["result"][0], id=f"a{n}") for n in range(1, 11)]}
        c, transport, clock = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                     ok(full, FETCH_LIMITS))
        check = c.price_check(base_type_query("Corsair Cap"), LEAGUE)
        self.assertEqual((len(check.listings), check.missing), (10, 0))

    def test_more_is_kept_in_the_cache(self):
        page = fixture("trade_fetch.json")
        c, transport, clock, check = self.first(ok(page, FETCH_LIMITS))
        more, new = c.fetch_more(check)
        again = c.price_check(base_type_query("Corsair Cap"), LEAGUE,
                              count=c.config.fetch_batch)
        self.assertTrue(again.from_cache)
        self.assertEqual((again.fetched, len(again.listings)),
                         (12, len(check.listings) + len(new)))
        self.assertEqual(len(transport.requests), 3)

    def test_a_429_while_loading_more_is_reported_not_retried(self):
        limited = HttpResponse(429, {k.lower(): v for k, v in {
            **FETCH_LIMITS, "Retry-After": "30"}.items()}, b'{"error":{"code":3}}')
        c, transport, clock, check = self.first(limited)
        with self.assertRaises(RateLimited):
            c.fetch_more(check)
        self.assertEqual(len(transport.requests), 3)
        clock.t += 5
        with self.assertRaises(RateLimited):   # still limited: nothing sent
            c.fetch_more(check)
        self.assertEqual(len(transport.requests), 3)

    def test_waits_for_the_limit_instead_of_hitting_it(self):
        c, transport, clock, check = self.first(ok({"result": []}, FETCH_LIMITS))
        near = dict(FETCH_LIMITS, **{"X-Rate-Limit-Ip-State": "8:4:0,8:12:0"})
        c.limiter.update("fetch", 200, {k.lower(): v for k, v in near.items()})
        waits = []
        before = clock.t
        c.fetch_more(check, on_wait=waits.append)
        self.assertTrue(waits)                  # told the UI, then waited
        self.assertGreater(clock.t, before)
        self.assertEqual(len(transport.requests), 3)



class EndlessTransport(FakeTransport):
    """Answers every search, fetch and data list alike, with the site's real rules and a
    State that always says 1 (the server's count never holds anything here); notes the
    clock's time of every request."""

    def __init__(self, clock):
        super().__init__()
        self.clock, self.times = clock, []
        self.search = ok(fixture("trade_search.json"), REAL_SEARCH_LIMITS)
        self.fetch = ok(fixture("trade_fetch.json"), REAL_FETCH_LIMITS)
        self.data = ok({"result": []})   # the /data/ lists: the cautious default rule

    def send(self, method, url, headers, body):
        self.times.append(self.clock.t)
        self.responses = [self.search if "/search/" in url
                          else self.fetch if "/fetch/" in url else self.data]
        return super().send(method, url, headers, body)


class RequestWindowTradeTests(unittest.TestCase):
    """1.0.2.8 (docs/ee2-trade-study.md): every trade request in one 10-minute window, at most
    30, Searches spaced from 25; the site's own rules and blocks are unchanged."""

    def setUp(self):
        self.clock = Clock()
        self.transport = EndlessTransport(self.clock)
        self.c = TradeClient(self.transport, lambda: UA, clock=self.clock,
                             sleep=self.clock.sleep)
        self.refusals, self.waits = [], []

    def press(self, n):
        """One Search for a new base (never from the cache); True if it went."""
        before = len(self.transport.requests)
        try:
            self.c.price_check(base_type_query(f"Base {n}"), LEAGUE,
                               on_wait=self.waits.append)
            return True
        except RateLimited as exc:
            self.assertEqual(len(self.transport.requests), before)   # nothing sent
            self.refusals.append(exc)
            return False

    def busiest(self):
        stamps = self.transport.times
        return max(sum(1 for u in stamps if t - 600 < u <= t) for t in stamps)

    def test_presses_every_4_s_for_40_minutes_never_pass_30_in_10_minutes(self):
        from windhover.pricing.ratelimit import WINDOW_REASONS
        went = 0
        for n in range(600):
            went += self.press(n)
            self.clock.t += 4
        self.assertEqual(self.busiest(), 30)
        self.assertGreater(went, 50)                       # spaced, never stopped for good
        self.assertEqual(len(self.transport.times), 2 * went)   # a search and one fetch each
        self.assertTrue(any(e.hold in WINDOW_REASONS and not e.restricted
                            for e in self.refusals))

    def test_from_25_a_search_waits_40_s_after_the_last_request(self):
        from windhover.pricing.ratelimit import RequestWindow
        for n in range(13):                                # 26 requests, 30 s apart
            self.assertTrue(self.press(n))
            self.clock.t += 30
        last = self.transport.times[-1]
        self.assertEqual(self.c.limiter.window_usage().used, 26)
        self.clock.t = last + 10
        self.assertFalse(self.press(100))                  # 30 s left: refused, nothing sent
        self.assertEqual(self.refusals[-1].hold, "spaced")
        self.assertAlmostEqual(self.refusals[-1].retry_in, 30)
        self.assertEqual(self.c.search_hold()[1:], ("spaced", "all"))
        self.clock.t = last + 35                           # 5 s left: waited out, then sent
        self.assertTrue(self.press(101))
        self.assertAlmostEqual(self.waits[-1], 5)
        self.assertAlmostEqual(self.transport.times[-2], last + RequestWindow().gap(2))
        self.assertLess(self.transport.times[-1] - self.transport.times[-2], 2)   # its fetch
        # follows at once: the spacing is before a Search, never between its two requests

    def test_load_more_and_data_lists_count_and_stop_at_30(self):
        for n in range(30):
            self.c.download_data("stats")
            self.clock.t += 6
        self.assertEqual(self.c.limiter.window_usage().used, 30)
        with self.assertRaises(RateLimited) as caught:
            self.c.download_data("leagues")
        self.assertEqual((caught.exception.hold, caught.exception.restricted), ("window", False))
        self.assertFalse(self.press(1))
        self.assertEqual(self.refusals[-1].hold, "window")
        self.assertEqual(len(self.transport.times), 30)
        self.clock.t = self.transport.times[1] + 601.5     # two have left: a Search fits
        self.assertTrue(self.press(2))
        self.assertEqual(self.busiest(), 30)

    def test_the_sites_block_still_comes_first(self):
        self.c.limiter.update("search", 429, {"retry-after": "600"})
        self.assertFalse(self.press(1))
        self.assertTrue(self.refusals[-1].restricted)
        self.assertIn(self.c.search_hold()[1], ("unknown", "restricted"))

class RateLimitLogTests(unittest.TestCase):
    """userdata/trade_rate_limits.log: the rate-limit headers of each response and every
    request held back; never URLs, queries, items, prices or seller names."""

    def test_other_tools_requests_are_counted_and_marked_in_the_log(self):
        """1.0.2.9: the second Search's answer shows 16 searches from elsewhere (the 6-hour
        count rose by 17, the 300 s count holds them); they join the 10-minute window, and
        that answer's log line says so."""
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        from tests.test_pricing_base import REAL_FETCH, REAL_SEARCH

        def state(headers, text):
            return dict(headers, **{"x-rate-limit-ip-state": text})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock()
            transport = FakeTransport(
                ok(fixture("trade_search.json"), state(REAL_SEARCH, "1:10:0,1:60:0,1:300:0,40:21600:0")),
                ok(fixture("trade_fetch.json"), state(REAL_FETCH, "1:4:0,1:12:0,1:300:0,90:21600:0")),
                ok(fixture("trade_search.json"), state(REAL_SEARCH, "1:10:0,1:60:0,18:300:0,57:21600:0")),
                ok(fixture("trade_fetch.json"), state(REAL_FETCH, "1:4:0,1:12:0,2:300:0,91:21600:0")))
            c = TradeClient(transport, lambda: UA, clock=clock, sleep=clock.sleep,
                            log=RateLimitLog(path, clock=clock))
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
            self.assertEqual(c.limiter.window_usage().others, 0)   # the first answers
            clock.t += 120
            c.price_check(base_type_query("Ruby Ring"), LEAGUE)
            usage = c.limiter.window_usage()
            self.assertEqual((usage.used, usage.others), (20, 16))
            entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([e.get("other") for e in entries],
                             [None, None, {"recent": 16, "old": 0}, None])

    def test_each_fetch_logs_how_many_were_asked_for_and_came_back(self):
        """1.0.4.4 (a friend's 8 listings of 10): a Search and a Load more through the real
        client and log, into a file. The fixture's answer for 10 ids has 5 listings, a
        `null`, a `gone` and is 3 entries short; the Load more of a11 and a12 gets a12 only.
        Counts only: no id, no price, no name in the file."""
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        from tests.test_pricing_base import REAL_FETCH, REAL_SEARCH
        a12 = dict(fixture("trade_fetch.json")["result"][0], id="a12")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock()
            transport = FakeTransport(ok(fixture("trade_search.json"), REAL_SEARCH),
                                      ok(fixture("trade_fetch.json"), REAL_FETCH),
                                      ok({"result": [None, a12]}, REAL_FETCH))
            c = TradeClient(transport, lambda: UA, clock=clock, sleep=clock.sleep,
                            log=RateLimitLog(path, clock=clock))
            check = c.price_check(base_type_query("Corsair Cap"), LEAGUE,
                                  by="price check: Search")
            more, new = c.fetch_more(check, by="price check: Load more")
            text = path.read_text(encoding="utf-8")
            entries = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([e["kind"] for e in entries], ["search", "fetch", "fetch"])
        self.assertNotIn("asked", entries[0])   # a search has no such counts
        counts = [{k: e[k] for k in ("asked", "got", "null", "gone", "left_out") if k in e}
                  for e in entries[1:]]
        self.assertEqual(counts, [{"asked": 10, "got": 5, "null": 1, "gone": 1, "left_out": 3},
                                  {"asked": 2, "got": 1, "null": 1}])
        self.assertEqual((counts[0]["got"], counts[1]["got"]), (len(check.listings), len(new)))
        for secret in ("a12", "a1,", "Ab3dEf9Gh", "ExampleSeller", "Corsair"):
            self.assertNotIn(secret, text)

    def test_fetch_counts_of_odd_answers(self):
        from windhover.pricing.ratelog import fetch_counts
        self.assertEqual(fetch_counts(b'{"result":[{"id":"a"},{"id":"b"}]}', 2),
                         {"asked": 2, "got": 2})
        self.assertEqual(fetch_counts(b"not json", 10), {"asked": 10})
        self.assertEqual(fetch_counts(b'{"result":[]}', 10),
                         {"asked": 10, "got": 0, "left_out": 10})

    def write(self, log, clock, n, every=5.0, refused=()):
        """n lines `every` s apart; the indexes in `refused` are 429 answers."""
        from tests.test_pricing_base import REAL_SEARCH
        for i in range(n):
            log.response("search", 429 if i in refused else 200, REAL_SEARCH,
                         endpoint="POST /api/trade2/search/{league}", by="price check: Search")
            clock.t += every

    def test_2000_lines_and_every_line_near_a_429_are_kept(self):
        """1.0.2.11: a block's lines scrolled away with 200; now the newest 2000, and every
        line from 2 minutes before to 2 minutes after a 429, however old."""
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import KEEP, RateLimitLog, _line_time
        self.assertEqual(KEEP, 2000)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock(1_796_430_000.0)
            log = RateLimitLog(path, clock=clock)
            self.write(log, clock, 3500, refused={1000})
            lines = path.read_text(encoding="utf-8").splitlines()
            entries = [json.loads(line) for line in lines]
            times = [_line_time(line) for line in lines]
            start, block = 1_796_430_000.0, 1_796_430_000.0 + 1000 * 5
            self.assertEqual(sum(1 for t in times if abs(t - block) <= 120), 49)  # 24, the
            self.assertEqual(sum(1 for e in entries if e["status"] == 429), 1)    # 429, 24
            self.assertEqual(times[-1], start + 3499 * 5)          # the newest is there
            self.assertTrue(2049 <= len(lines) <= 2049 + 100, len(lines))
            newest = [t for t in times if abs(t - block) > 120]
            self.assertEqual(newest, sorted(newest))
            self.assertLessEqual(newest[0], start + 1500 * 5)      # at least the newest 2000
            self.assertEqual(newest, [start + i * 5 for i in range(3500)][-len(newest):])
            # a new run counts the file once and goes on appending
            again = RateLimitLog(path, clock=clock)
            self.write(again, clock, 200)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(sum(1 for l in lines if '"status":429' in l), 1)
            self.assertLessEqual(len(lines), 2049 + 100)

    def test_never_more_than_3000_lines(self):
        """1.0.2.11: with a 429 every minute every line is near one: at most 3000 in all,
        the oldest go first."""
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock(1_796_430_000.0)
            log = RateLimitLog(path, clock=clock)
            sizes = []
            for chunk in range(8):
                self.write(log, clock, 500, refused=set(range(0, 500, 12)))
                sizes.append(len(path.read_text(encoding="utf-8").splitlines()))
            self.assertLessEqual(max(sizes), 3000)
            self.assertGreaterEqual(sizes[-1], 2900)
            last = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
            self.assertEqual(last["status"], 200)   # the newest line is there

    def test_logs_headers_only_and_held_back_requests(self):
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        from tests.test_pricing_base import REAL_FETCH, REAL_SEARCH
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock()
            transport = FakeTransport(
                ok(fixture("trade_search.json"), dict(REAL_SEARCH, **{"Server": "cloudflare"})),
                ok(fixture("trade_fetch.json"), REAL_FETCH),
                ok({"error": {"code": 3, "message": "Rate limit exceeded"}},
                   dict(REAL_SEARCH, **{"Retry-After": "300", "x-rate-limit-ip-state":
                                        "16:10:0,16:60:300,16:300:0,16:21600:0"}), status=429))
            c = TradeClient(transport, lambda: UA, clock=clock, sleep=clock.sleep,
                            log=RateLimitLog(path, keep=4, clock=clock))
            c.price_check(base_type_query("Corsair Cap"), LEAGUE)
            clock.t += 20
            with self.assertRaises(RateLimited):
                c.price_check(base_type_query("Ruby Ring"), LEAGUE)
            with self.assertRaises(RateLimited):        # held back: nothing sent
                c.price_check(base_type_query("Amethyst Ring"), LEAGUE)
            with self.assertRaises(RateLimited):        # held back again: nothing sent
                c.price_check(base_type_query("Amethyst Ring"), LEAGUE)
            self.assertEqual(len(transport.requests), 3)
            text = path.read_text(encoding="utf-8")
            entries = [json.loads(line) for line in text.splitlines()]
            # keep=4, but since 1.0.2.11 the first search, 20 s before the 429, stays too
            self.assertEqual(len(entries), 5)
            self.assertEqual([e["kind"] for e in entries],
                             ["search", "fetch", "search", "search", "search"])
            entries = entries[1:]
            self.assertEqual(entries[0]["headers"], REAL_FETCH)
            self.assertEqual(entries[0]["endpoint"], "GET /api/trade2/fetch/{ids}")
            self.assertEqual(entries[1]["status"], 429)
            self.assertEqual(entries[1]["endpoint"], "POST /api/trade2/search/{league}")
            self.assertEqual(entries[1]["headers"]["retry-after"], "300")
            self.assertEqual((entries[1]["block_s"], entries[1]["block_from"]),
                             (300, "retry-after"))
            self.assertNotIn("not_sent", entries[1])     # the 429 was sent: logged once
            self.assertEqual(entries[2], {"time": entries[2]["time"], "kind": "search",
                                          "not_sent": True, "restricted": True, "wait_s": 300.0})
            self.assertTrue(entries[3]["not_sent"])
            for banned in ("cloudflare", "Corsair", "Ruby", "ExampleSeller", "exalted", "http"):
                self.assertNotIn(banned, text)

    def test_a_refusal_logs_who_answered_but_no_body_text(self):
        """v0.22.1: what was missing on 2026-12-07 to tell which layer refused us: the IP
        version, the server and Cloudflare headers, the trade site's error code."""
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock()
            search = HttpResponse(200, {k.lower(): v for k, v in SEARCH_LIMITS.items()},
                                  json.dumps({**fixture("trade_search.json"),
                                              "complexity": 6}).encode(), "IPv6")
            html = HttpResponse(429, {"retry-after": "600", "server": "cloudflare",
                                      "cf-ray": "0123456789abcdef-SOF",
                                      "content-type": "text/html", "cf-mitigated": "challenge"},
                                b"<html><body>Item Ruby Ring by ExampleSeller</body></html>",
                                "IPv4")
            c = TradeClient(FakeTransport(search, html), lambda: UA, clock=clock,
                            sleep=clock.sleep, log=RateLimitLog(path, clock=clock))
            with self.assertRaises(RateLimited):
                c.price_check(base_type_query("Corsair Cap"), LEAGUE)
            text = path.read_text(encoding="utf-8")
            first, second = [json.loads(line) for line in text.splitlines()]
            self.assertEqual((first["ip"], first["complexity"]), ("IPv6", 6))
            self.assertEqual({k: second[k] for k in ("status", "ip", "server", "cf_ray",
                                                     "cf_mitigated", "content_type", "body")},
                             {"status": 429, "ip": "IPv4", "server": "cloudflare",
                              "cf_ray": True, "cf_mitigated": "challenge",
                              "content_type": "text/html", "body": "html"})
            self.assertTrue(c.limiter.refusal("search", 1).unknown_scope)
            for banned in ("0123456789abcdef", "Ruby", "ExampleSeller", "Corsair", "http"):
                self.assertNotIn(banned, text)

    def test_a_headerless_429_logs_when_where_what_came_back_and_how_long(self):
        """1.0.2.3, a friend's 429 of 2026-12-17 (no X-Rate-Limit headers, a 600 s block):
        the time with its UTC offset, the endpoint as a template, every header's name (never
        a value, never a cookie), the block's length, its source and its end."""
        import re
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock(1_796_430_000.0)   # a wall-clock time: the log stamps it
            refused = HttpResponse(429, {"retry-after": "600", "server": "cloudflare",
                                         "content-type": "application/json",
                                         "set-cookie": "POESESSID=secret-cookie-value",
                                         "x-auth-token": "tok-123", "cf-ray": "abc-SOF"},
                                   b'{"error":{"code":3,"message":"Rate limit exceeded"}}')
            c = TradeClient(FakeTransport(refused), lambda: UA, clock=clock,
                            sleep=clock.sleep, log=RateLimitLog(path, clock=clock))
            with self.assertRaises(RateLimited) as caught:
                c.price_check(base_type_query("Corsair Cap"), LEAGUE)
            self.assertEqual((caught.exception.retry_in, caught.exception.block_for),
                             (600, 600))
            text = path.read_text(encoding="utf-8")
            (entry,) = [json.loads(line) for line in text.splitlines()]
            self.assertRegex(entry["time"],
                             r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} [+-]\d{4}$")
            self.assertEqual(entry["endpoint"], "POST /api/trade2/search/{league}")
            self.assertEqual(entry["status"], 429)
            self.assertEqual(entry["headers"], {"retry-after": "600"})
            self.assertEqual(entry["header_names"], ["cf-ray", "content-type", "retry-after",
                                                     "server", "x-auth-token"])
            self.assertEqual((entry["block_s"], entry["block_from"]), (600, "retry-after"))
            start = re.match(r"(.*) [+-]\d{4}$", entry["time"]).group(1)
            end = re.match(r"(.*) [+-]\d{4}$", entry["blocked_until"]).group(1)
            from datetime import datetime
            fmt = "%Y-%m-%d %H:%M:%S.%f"
            self.assertEqual((datetime.strptime(end, fmt)
                              - datetime.strptime(start, fmt)).total_seconds(), 600)
            for banned in ("secret-cookie", "POESESSID", "set-cookie", "tok-123", "abc-SOF",
                           "Corsair", "http"):
                self.assertNotIn(banned, text)

    def test_every_request_is_logged_with_what_sent_it_even_without_an_answer(self):
        """1.0.2.5 (to tell whether anything went out in a burst before a 429): times to
        the millisecond, the user's action that sent each request, and a line for a request
        that went out but got no answer (never a URL)."""
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock(1_796_430_000.25)
            timeout = HttpError("network error: timed out (https://www.pathofexile.com/x)")
            c = TradeClient(FakeTransport(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                          ok(fixture("trade_fetch.json"), FETCH_LIMITS),
                                          HttpError("network error: timed out"), timeout),
                            lambda: UA, clock=clock, sleep=clock.sleep,
                            log=RateLimitLog(path, clock=clock))
            check = c.price_check(base_type_query("Corsair Cap"), LEAGUE, count=1,
                                  by="price check: Search")
            with self.assertRaises(TradeError):
                c.fetch_more(check, by="price check: Load more")
            with self.assertRaises(TradeError):
                c.download_data("stats")
            self.assertEqual(len(c.transport.requests), 4)
            text = path.read_text(encoding="utf-8")
            entries = [json.loads(line) for line in text.splitlines()]
            self.assertEqual([(e["kind"], e.get("status"), e.get("no_answer"), e["by"])
                              for e in entries],
                             [("search", 200, None, "price check: Search"),
                              ("fetch", 200, None, "price check: Search"),
                              ("fetch", None, True, "price check: Load more"),
                              ("data", None, True, "Update trade data")])
            self.assertEqual(entries[2]["endpoint"], "GET /api/trade2/fetch/{ids}")
            self.assertEqual(entries[2]["error"], "network error: timed out")
            self.assertEqual(entries[3]["error"], "network error")   # it named an address
            self.assertRegex(entries[0]["time"],
                             r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.250 [+-]\d{4}$")
            for banned in ("http", "Corsair", "pathofexile"):
                self.assertNotIn(banned, text)

    def test_the_trade_sites_error_code_is_logged(self):
        from windhover.pricing.ratelog import refusal_details
        details = refusal_details({"Content-Type": "application/json"},
                                  b'{"error":{"code":3,"message":"Rate limit exceeded"}}')
        self.assertEqual(details, {"content_type": "application/json", "cf_ray": False,
                                   "error_code": 3, "error_message": "Rate limit exceeded",
                                   "error_answer": '{"code":3,"message":"Rate limit '
                                                   'exceeded"}'})

    def test_an_unknown_stat_refusal_logs_its_code_message_and_the_stat(self):
        """fix/unknown-stat (a friend's 400 on 1.0.2): the real client and log, into a
        file; the line has the code, the site's message and the refused id on its own;
        no cookie header even by name, no query."""
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelog import RateLimitLog
        message = "Unknown stat provided: explicit.stat_175767143"
        refused = ok({"error": {"code": 2, "message": message}},
                     {"Set-Cookie": "x=y", "Content-Type": "application/json"}, status=400)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_limits.log"
            clock = Clock()
            c = TradeClient(FakeTransport(refused), lambda: UA, clock=clock,
                            sleep=clock.sleep, log=RateLimitLog(path, clock=clock))
            with self.assertRaises(TradeError) as caught:
                c.price_check(base_type_query("Corsair Cap"), LEAGUE)
            text = path.read_text(encoding="utf-8")
        exc = caught.exception
        self.assertTrue(exc.rejected)
        self.assertEqual(exc.unknown_stat, "explicit.stat_175767143")
        self.assertFalse(exc.too_complex)
        entry = json.loads(text.splitlines()[-1])
        self.assertEqual((entry["status"], entry["error_code"], entry["error_message"],
                          entry["rejected_stat"]),
                         (400, 2, message, "explicit.stat_175767143"))
        self.assertNotIn("cookie", text.lower())
        self.assertNotIn("Corsair", text)

    def test_which_refusals_count_as_rejected(self):
        from windhover.pricing.ratelog import unknown_stat_id
        for status, rejected in ((400, True), (403, True), (404, True), (429, False),
                                 (500, False), (None, False)):
            self.assertEqual(TradeError("x", status).rejected, rejected, status)
        self.assertIsNone(TradeError("x", 400, 2, "Query is too complex.").unknown_stat)
        self.assertIsNone(TradeError("x", 500, 2, "Unknown stat provided: a.b").unknown_stat)
        for message, stat in (("Unknown stat provided: explicit.stat_1.", "explicit.stat_1"),
                              ("unknown stat provided:pseudo.pseudo_total_life",
                               "pseudo.pseudo_total_life"),
                              ("Unknown stat provided: explicit.stat_2|12 (x)",
                               "explicit.stat_2|12"),
                              ("Unknown item base type", None), ("", None)):
            self.assertEqual(unknown_stat_id(message), stat, message)

    def test_the_whole_error_answer_is_kept_not_cut(self):
        # v0.62.5: the site's message is kept whole (it was cut at 160 characters)
        from windhover.pricing.ratelog import refusal_details
        message = "Query is too complex. " * 12
        body = json.dumps({"error": {"code": 2, "message": message}}).encode("utf-8")
        details = refusal_details({"Content-Type": "application/json"}, body)
        self.assertEqual(details["error_message"], message)
        self.assertEqual(json.loads(details["error_answer"]),
                         {"code": 2, "message": message})


class FetchSampleTests(unittest.TestCase):
    """Settings → Format check: cleaned fetch responses for checking the item format."""

    def test_only_item_price_and_time_are_kept(self):
        import tempfile
        from pathlib import Path
        from windhover.pricing.fetch_samples import clean_fetch, save_fetch
        raw = fixture("trade_fetch.json")
        raw["result"][0]["item"]["note"] = "~price 2 exalted"
        raw["result"][0]["item"]["socketedItems"] = [{"typeLine": "Soul Core",
                                                      "account": {"name": "X"}}]
        cleaned = clean_fetch(raw)
        text = json.dumps(cleaned)
        for banned in ("ExampleSeller", "ExampleChar", "whisper", "stash", "~price 2",
                       '"account"', "lastCharacterName", '"note"'):
            self.assertNotIn(banned, text)
        first = cleaned["result"][0]
        self.assertEqual(set(first), {"id", "listing", "item"})
        self.assertEqual(set(first["listing"]), {"indexed", "price", "method"})
        self.assertIn("fee", cleaned["result"][1]["listing"])   # instant buyout vs in person
        self.assertEqual(first["item"]["socketedItems"], [{"typeLine": "Soul Core"}])
        self.assertEqual(len(cleaned["result"]), len(raw["result"]))   # nulls kept as null
        with tempfile.TemporaryDirectory() as d:
            path = save_fetch(Path(d) / "trade_fetch", raw, "Standard", clock=lambda: 0)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["league"], "Standard")
            self.assertEqual(saved["result"], cleaned["result"])


if __name__ == "__main__":
    unittest.main()
