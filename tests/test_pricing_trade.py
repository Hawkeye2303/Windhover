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


class MoreListingsTests(unittest.TestCase):
    """v0.77.0: a Search brings 20 listings (10 at once, 10 more only with room), and the
    user's scroll to the end fetches 10 more of the same search, up to all its ids."""

    def first(self, *more):
        c, transport, clock = client(ok(fixture("trade_search.json"), SEARCH_LIMITS),
                                     ok(fixture("trade_fetch.json"), FETCH_LIMITS), *more)
        return c, transport, clock, c.price_check(base_type_query("Corsair Cap"), LEAGUE)

    def test_twenty_by_default(self):
        self.assertEqual(TradeConfig.from_file().listings_per_search, 20)
        self.assertEqual(TradeConfig.from_file().fetch_batch, 10)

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

    def test_only_now_sends_nothing_without_room(self):
        c, transport, clock, check = self.first()
        busy = dict(FETCH_LIMITS, **{"X-Rate-Limit-Ip-State": "12:4:0,12:12:0"})
        c.limiter.update("fetch", 200, {k.lower(): v for k, v in busy.items()})
        self.assertFalse(c.fetch_room())
        self.assertEqual(c.fetch_more(check, only_now=True), (check, []))
        self.assertEqual(len(transport.requests), 2)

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


class RateLimitLogTests(unittest.TestCase):
    """userdata/trade_rate_limits.log: the rate-limit headers of each response and every
    request held back; never URLs, queries, items, prices or seller names."""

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
            self.assertEqual(len(transport.requests), 3)
            text = path.read_text(encoding="utf-8")
            entries = [json.loads(line) for line in text.splitlines()]
            self.assertEqual(len(entries), 4)            # keep=4: the oldest dropped
            self.assertEqual([e["kind"] for e in entries], ["fetch", "search", "search", "search"])
            self.assertEqual(entries[0]["headers"], REAL_FETCH)
            self.assertEqual(entries[1]["status"], 429)
            self.assertEqual(entries[1]["headers"]["retry-after"], "300")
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
            first, second, held = [json.loads(line) for line in text.splitlines()]
            self.assertEqual((first["ip"], first["complexity"]), ("IPv6", 6))
            self.assertEqual({k: second[k] for k in ("status", "ip", "server", "cf_ray",
                                                     "cf_mitigated", "content_type", "body")},
                             {"status": 429, "ip": "IPv4", "server": "cloudflare",
                              "cf_ray": True, "cf_mitigated": "challenge",
                              "content_type": "text/html", "body": "html"})
            self.assertTrue(held["unknown_scope"])
            for banned in ("0123456789abcdef", "Ruby", "ExampleSeller", "Corsair", "http"):
                self.assertNotIn(banned, text)

    def test_the_trade_sites_error_code_is_logged(self):
        from windhover.pricing.ratelog import refusal_details
        details = refusal_details({"Content-Type": "application/json"},
                                  b'{"error":{"code":3,"message":"Rate limit exceeded"}}')
        self.assertEqual(details, {"content_type": "application/json", "cf_ray": False,
                                   "error_code": 3, "error_message": "Rate limit exceeded",
                                   "error_answer": '{"code":3,"message":"Rate limit '
                                                   'exceeded"}'})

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
