"""Pricing groundwork: cache, HTTP guards (User-Agent, no cookies, allowed hosts), rate limiter.

No test here touches the network.
"""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.cache import TTLCache
from windhover.pricing.http import (
    ContactMissing, HttpResponse, _response, check_request, tool_token, user_agent,
)
from windhover.pricing.ratelimit import (
    Limit, RateLimited, RateLimiter, parse_headers, parse_limit_text, parse_retry_after,
)

UA = {"User-Agent": "Windhover/0.0.1 (contact: someone@example.com)"}


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class CacheTests(unittest.TestCase):
    def test_expires(self):
        clock = Clock()
        cache = TTLCache(ttl=60, max_entries=10, clock=clock)
        cache.put("a", 1)
        clock.t += 59
        self.assertEqual(cache.get("a"), 1)
        self.assertAlmostEqual(cache.age("a"), 59)
        clock.t += 1
        self.assertIsNone(cache.get("a"))
        self.assertEqual(len(cache), 0)

    def test_size_limited_least_recently_used_goes(self):
        cache = TTLCache(ttl=60, max_entries=2, clock=Clock())
        cache.put("a", 1)
        cache.put("b", 2)
        cache.get("a")
        cache.put("c", 3)
        self.assertEqual((cache.get("a"), cache.get("b"), cache.get("c")), (1, None, 3))
        self.assertEqual(len(cache), 2)

    def test_rejects_unbounded(self):
        with self.assertRaises(ValueError):
            TTLCache(ttl=60, max_entries=0)


class HttpGuardTests(unittest.TestCase):
    def test_user_agent_is_honest(self):
        ua = user_agent("someone@example.com")
        self.assertRegex(ua, r"^Windhover/\S+ \(contact: someone@example\.com\)$")
        self.assertNotIn("Mozilla", ua)
        self.assertEqual(tool_token(), "Windhover")

    def test_user_agent_needs_contact(self):
        with self.assertRaises(ContactMissing):
            user_agent("  ")
        with self.assertRaises(ValueError):
            user_agent("x) Mozilla/5.0 (")

    def test_only_allowed_hosts_over_https(self):
        check_request("https://www.pathofexile.com/api/trade2/search/poe2/Standard", UA)
        check_request("https://web.poecdn.com/api/currency-exchange/poe2/1796425200", UA)
        for url in ("http://www.pathofexile.com/api/trade2/search/poe2/Standard",
                    "https://evil.example/api", "https://pathofexile.com.evil.example/",
                    "https://poe.ninja/poe2/api/economy/x"):   # poe.ninja: disabled
            with self.assertRaises(ValueError, msg=url):
                check_request(url, UA)

    def test_never_cookies_or_poesessid(self):
        url = "https://www.pathofexile.com/api/trade2/search/poe2/Standard"
        for headers in ({**UA, "Cookie": "a=b"}, {**UA, "cookie": "POESESSID=x"},
                        {**UA, "X-Extra": "POESESSID=abc"}, {**UA, "Authorization": "Bearer x"}):
            with self.assertRaises(ValueError):
                check_request(url, headers)
        with self.assertRaises(ValueError):
            check_request(url + "?POESESSID=abc", UA)
        with self.assertRaises(ValueError):
            check_request(url, {})   # no User-Agent

    def test_response_headers_lowercased_and_gzip(self):
        import gzip
        r = _response(200, {"X-Rate-Limit-Rules": "Ip", "Content-Encoding": "gzip"},
                      gzip.compress(b'{"a": 1}'))
        self.assertEqual(r.header("X-RATE-LIMIT-RULES"), "Ip")
        self.assertEqual(r.json(), {"a": 1})

    def test_the_ip_version_is_noted_never_the_address(self):
        """Over loopback (no request leaves the machine): the IP version a connection used
        reaches the response; the address doesn't."""
        import http.client
        import http.server
        import threading
        import urllib.error
        import urllib.request
        from windhover.pricing.http import IpVersionMixin, _ip_version

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            class Conn(IpVersionMixin, http.client.HTTPConnection):
                pass

            class Handler(urllib.request.HTTPHandler):
                def http_open(self, req):
                    return self.do_open(Conn, req)
            opener = urllib.request.build_opener(Handler())
            url = f"http://127.0.0.1:{server.server_port}/"
            with opener.open(url) as resp:
                self.assertEqual(_ip_version(resp), "IPv4")
            with self.assertRaises(urllib.error.HTTPError) as caught:
                opener.open(url + "no-such-file")
            self.assertEqual(_ip_version(caught.exception.fp), "IPv4")
            caught.exception.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_a_cut_answer_is_a_network_error(self):
        """Review C-2 (v0.76.6): http.client.IncompleteRead (and a gzip body that ends early)
        isn't an OSError; it escaped send and download as a raw exception."""
        import gzip
        import http.client
        import tempfile
        from pathlib import Path
        from unittest import mock
        from windhover.pricing import http as http_module
        from windhover.pricing.http import HttpError, UrllibTransport

        class Cut:
            status, headers = 200, {}

            def __init__(self, error=None, body=b""):
                self.error, self.body = error, body
                self.headers = {"Content-Encoding": "gzip"} if body else {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n=-1):
                if self.error:
                    raise self.error
                return self.body

        transport = UrllibTransport()
        cut_gzip = gzip.compress(b'{"a": 1}' * 50)[:-12]
        with mock.patch.object(http_module, "check_request"):
            for response in (Cut(http.client.IncompleteRead(b"abc", 100)), Cut(body=cut_gzip)):
                transport._opener = mock.Mock(open=mock.Mock(return_value=response))
                with self.assertRaises(HttpError) as caught:
                    transport.send("GET", "https://x/", {}, None)
                self.assertIn("network error", str(caught.exception))
            with tempfile.TemporaryDirectory() as d:
                dest = Path(d) / "setup.exe.part"
                transport._opener = mock.Mock(open=mock.Mock(
                    return_value=Cut(http.client.IncompleteRead(b"abc", 100))))
                with self.assertRaises(HttpError):
                    transport.download("https://x/", {}, dest, 10_000)
                self.assertFalse(dest.exists())     # the partial file is removed

    def test_response_never_keeps_cookies(self):
        r = _response(400, {"Set-Cookie": "POESESSID=0123abcd; path=/", "X-Rate-Limit-Rules": "Ip"},
                      b"{}")
        self.assertEqual(dict(r.headers), {"x-rate-limit-rules": "Ip"})
        self.assertNotIn("poesessid", repr(r).lower())


SEARCH_HEADERS = {
    "x-rate-limit-policy": "trade-search-request-limit",
    "x-rate-limit-rules": "Ip,Account",
    "x-rate-limit-ip": "5:10:60,15:60:300,30:300:1800",
    "x-rate-limit-ip-state": "1:10:0,1:60:0,1:300:0",
    "x-rate-limit-account": "3:5:60",
    "x-rate-limit-account-state": "1:5:0",
}


class HeaderParsingTests(unittest.TestCase):
    def test_parse_rules(self):
        policy, rules = parse_headers(SEARCH_HEADERS)
        self.assertEqual(policy, "trade-search-request-limit")
        self.assertEqual([r.rule for r in rules], ["Ip", "Account"])
        self.assertEqual(rules[0].limits[2], Limit(30, 300, 1800))
        self.assertEqual(rules[0].states[0].hits, 1)
        self.assertEqual(rules[1].limits, (Limit(3, 5, 60),))

    def test_garbage_is_ignored(self):
        policy, rules = parse_headers({"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "a:b:c,5:10"})
        self.assertEqual(rules, [])
        self.assertIsNone(policy)
        self.assertIsNone(parse_retry_after("soon"))
        self.assertEqual(parse_retry_after(" 12 "), 12.0)
        self.assertEqual(parse_limit_text("5:10:60, 15:60:300"), (Limit(5, 10, 60), Limit(15, 60, 300)))


class RateLimiterTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.limiter = RateLimiter({"search": (Limit(3, 10, 60),)}, clock=self.clock)

    def test_waits_with_safety_margin(self):
        lim = self.limiter
        lim.acquire("search", max_wait=0)
        self.clock.t += 2
        lim.acquire("search", max_wait=0)           # 2 of 3: margin keeps us at 2
        self.clock.t += 1
        self.assertAlmostEqual(lim.wait_time("search"), 8.0)   # first leaves 11 s after it
        with self.assertRaises(RateLimited) as caught:
            lim.acquire("search", max_wait=5)
        self.assertEqual(str(caught.exception), "near the rate limit, next request in 8s")
        self.assertFalse(caught.exception.restricted)   # our own margin, not the server
        waited = []
        lim.acquire("search", max_wait=10, sleep=self.clock.sleep, on_wait=waited.append)
        self.assertEqual(waited, [8.0])
        self.assertEqual(self.clock.t, 1011.0)

    def test_kinds_are_separate(self):
        self.limiter.acquire("search", max_wait=0)
        self.limiter.acquire("search", max_wait=0)
        self.assertEqual(self.limiter.wait_time("fetch"), 0)   # no limits known yet

    def test_server_limits_replace_defaults_and_its_counts_win(self):
        lim = self.limiter
        lim.acquire("search", max_wait=0)
        headers = dict(SEARCH_HEADERS, **{"x-rate-limit-account-state": "2:5:0"})
        lim.update("search", 200, headers)
        # account 3:5 -> margin 2 hits; server says 2 (one from another tool): wait ~6 s
        self.assertAlmostEqual(lim.wait_time("search"), 6.0)
        self.clock.t += 6
        self.assertEqual(lim.wait_time("search"), 0)

    def test_429_blocks_for_retry_after_and_is_not_retried(self):
        lim = self.limiter
        lim.acquire("search", max_wait=0)
        lim.update("search", 429, dict(SEARCH_HEADERS, **{
            "x-rate-limit-ip-state": "6:10:60,6:60:0,6:300:0", "retry-after": "60"}))
        self.assertAlmostEqual(lim.wait_time("search"), 60.0)
        self.assertEqual(lim.status("search"), "rate limited, retry in 60s")
        with self.assertRaises(RateLimited):
            lim.acquire("search", max_wait=10)
        self.clock.t += 60
        self.assertEqual(lim.status("search"), "ready")

    def test_restriction_state_without_retry_after(self):
        self.limiter.update("search", 200, dict(SEARCH_HEADERS, **{
            "x-rate-limit-ip-state": "1:10:0,1:60:0,1:300:120"}))
        self.assertAlmostEqual(self.limiter.wait_time("search"), 120.0)

    def test_bare_429_still_backs_off(self):
        self.limiter.update("fetch", 429, {})
        self.assertGreaterEqual(self.limiter.wait_time("fetch"), 60)
        # without rule headers its scope is unknown: every kind waits (v0.22.1)
        self.assertGreaterEqual(self.limiter.wait_time("search"), 60)
        self.assertTrue(self.limiter.refusal("search", 60).unknown_scope)

    def test_a_429_with_rule_headers_blocks_only_its_kind(self):
        self.limiter.update("fetch", 429, dict(SEARCH_HEADERS, **{"retry-after": "30"}))
        self.assertAlmostEqual(self.limiter.wait_time("fetch"), 30)
        self.assertEqual(self.limiter.wait_time("search"), 0)
        self.assertFalse(self.limiter.refusal("fetch", 30).unknown_scope)


# Real headers, recorded by tools/trade_probe.py on 2026-12-05 (rate-limit part only).
REAL_SEARCH = {
    "x-rate-limit-policy": "trade-search-request-limit",
    "x-rate-limit-rules": "Ip",
    "x-rate-limit-ip": "5:10:60,15:60:300,30:300:1800,600:21600:3600",
    "x-rate-limit-ip-state": "1:10:0,1:60:0,1:300:0,1:21600:0",
}
REAL_FETCH = {
    "x-rate-limit-policy": "trade-fetch-request-limit",
    "x-rate-limit-rules": "Ip",
    "x-rate-limit-ip": "12:4:10,16:12:300,50:300:300,1000:21600:1800",
    "x-rate-limit-ip-state": "1:4:0,1:12:0,1:300:0,1:21600:0",
}


class RealHeaderTests(unittest.TestCase):
    """The rule's third number (60, 300, 1800, ...) is the penalty the server would give if
    the limit were broken; only the State's third number, Retry-After or a 429 is an active
    restriction (user's report 2026-12-05: a 300 s wait after one Search click)."""

    def setUp(self):
        self.clock = Clock()
        self.lim = RateLimiter({"search": (Limit(2, 5, 60),), "fetch": (Limit(2, 5, 60),)},
                               clock=self.clock)

    def test_real_headers_after_one_search_and_fetch_block_nothing(self):
        for kind, headers in (("search", REAL_SEARCH), ("fetch", REAL_FETCH)):
            self.lim.acquire(kind, max_wait=0)
            self.lim.update(kind, 200, headers)
            self.assertEqual(self.lim.restricted_for(kind), 0)
            self.assertEqual(self.lim.wait_time(kind), 0)    # no 60/300/1800 s from the rules
            self.assertEqual(self.lim.status(kind), "ready")

    def test_hits_from_the_browser_are_a_bounded_wait_not_a_restriction(self):
        # the browser used most of the 60 s and 300 s budgets; nothing is restricted
        self.lim.acquire("search", max_wait=0)
        self.lim.update("search", 200, dict(
            REAL_SEARCH, **{"x-rate-limit-ip-state": "4:10:0,14:60:0,29:300:0,29:21600:0"}))
        self.assertEqual(self.lim.restricted_for("search"), 0)
        # 15 of the 29 hits are older than the 60 s window: they leave the 300 s window
        # within 240 s, not 300 s (the old code placed every unknown hit at "now": 301 s)
        self.assertAlmostEqual(self.lim.wait_time("search"), 240.0)
        with self.assertRaises(RateLimited) as caught:
            self.lim.acquire("search", max_wait=8)
        self.assertFalse(caught.exception.restricted)
        self.assertEqual(str(caught.exception), "near the rate limit, next request in 240s")
        self.clock.t += 240
        self.assertEqual(self.lim.wait_time("search"), 0)

    def test_only_state_retry_after_or_429_restrict(self):
        restricted = dict(REAL_SEARCH, **{"x-rate-limit-ip-state": "6:10:60,6:60:0,6:300:0,6:21600:0"})
        cases = [
            (200, restricted, 60),                                   # State third number > 0
            (200, dict(REAL_SEARCH, **{"retry-after": "300"}), 300),  # Retry-After
            (429, REAL_SEARCH, 60),                                  # bare 429: our 60 s
        ]
        for status, headers, expected in cases:
            lim = RateLimiter(clock=self.clock)
            lim.update("search", status, headers)
            self.assertAlmostEqual(lim.restricted_for("search"), expected)
            self.assertTrue(lim.refusal("search", lim.wait_time("search")).restricted)
            self.assertEqual(lim.status("search"), f"rate limited, retry in {expected}s")


SEARCH_WINDOWS = [(5, 10), (15, 60), (30, 300), (600, 21600)]
FETCH_WINDOWS = [(12, 4), (16, 12), (50, 300), (1000, 21600)]


class PacingTests(unittest.TestCase):
    """v0.23.0 (decided by the maintainer 2026-12-07): from half of any window the budget shows
    and requests are spaced out progressively; at 80 % we hold back (leaving room for the
    browser on the same IP); amber from 65 %. Every real search and fetch window."""

    def limiter_at(self, kind, hits, period, used):
        from windhover.pricing.ratelimit import Pacing
        clock = Clock()
        lim = RateLimiter(clock=clock, pacing=Pacing())
        policy = f"trade-{kind}-request-limit"
        lim.update(kind, 200, {"x-rate-limit-policy": policy, "x-rate-limit-rules": "Ip",
                               "x-rate-limit-ip": f"{hits}:{period}:60",
                               "x-rate-limit-ip-state": f"{used}:{period}:0"})
        return lim, clock

    def test_warning_slow_down_and_stop_for_every_window(self):
        import math
        from windhover.pricing.ratelimit import Pacing
        pacing = Pacing()
        for kind, windows in (("search", SEARCH_WINDOWS), ("fetch", FETCH_WINDOWS)):
            for hits, period in windows:
                with self.subTest(kind=kind, window=f"{hits}:{period}"):
                    half = math.ceil(hits * pacing.show_from)
                    stop = pacing.allowed(hits)
                    self.assertEqual(stop, math.floor(hits * 0.8))
                    # under half: not shown, no wait
                    lim, _ = self.limiter_at(kind, hits, period, half - 1)
                    (usage,) = lim.usage(kind)
                    self.assertLess(usage.fraction, pacing.show_from)
                    self.assertEqual(lim.hold(kind), (0.0, None))
                    # from half: shown; above half: spaced out, at most spacing_max
                    lim, _ = self.limiter_at(kind, hits, period, half)
                    (usage,) = lim.usage(kind)
                    self.assertGreaterEqual(usage.fraction, pacing.show_from)
                    self.assertEqual((usage.used, usage.hits, usage.period), (half, hits, period))
                    wait, reason = lim.hold(kind)
                    self.assertAlmostEqual(wait, pacing.spacing(half / hits), places=6)
                    if half / hits > pacing.slow_from:
                        self.assertEqual(reason, "spacing")
                        self.assertGreater(wait, 0)
                    self.assertLessEqual(wait, pacing.spacing_max)
                    # just under the stop: spaced out, more the closer it gets
                    if stop - 1 > half:
                        lim2, _ = self.limiter_at(kind, hits, period, stop - 1)
                        self.assertGreaterEqual(lim2.hold(kind)[0], wait)
                        self.assertEqual(lim2.hold(kind)[1], "spacing")
                    # at 80 %: held back until the hits leave the window (+1 s)
                    lim, clock = self.limiter_at(kind, hits, period, stop)
                    wait, reason = lim.hold(kind)
                    self.assertEqual(reason, "stop")
                    self.assertAlmostEqual(wait, period + 1)
                    self.assertEqual(lim.restricted_for(kind), 0)   # ours, not the server's
                    clock.t += period + 1
                    self.assertEqual(lim.hold(kind), (0.0, None))

    def test_spacing_grows_from_half_to_the_stop(self):
        from windhover.pricing.ratelimit import Pacing
        pacing = Pacing()
        self.assertEqual(pacing.spacing(0.5), 0)
        self.assertAlmostEqual(pacing.spacing(0.65), 3.0)
        self.assertAlmostEqual(pacing.spacing(0.8), 6.0)
        self.assertAlmostEqual(pacing.spacing(1.0), 6.0)
        # the wait counts from the previous request of the kind
        clock = Clock()
        lim = RateLimiter({"search": (Limit(30, 300, 1800),)}, clock=clock, pacing=pacing)
        for _ in range(20):                  # 20 of 30 = 67 %: 3.33 s apart
            lim.record_request("search")
        self.assertAlmostEqual(lim.hold("search")[0], 6.0 * (20 / 30 - 0.5) / 0.3)
        clock.t += 2
        self.assertAlmostEqual(lim.hold("search")[0], 6.0 * (20 / 30 - 0.5) / 0.3 - 2)

    def test_pacing_comes_from_the_data_file(self):
        from windhover.pricing.trade import TradeConfig
        pacing = TradeConfig.from_file().pacing
        self.assertEqual((pacing.show_from, pacing.amber_from, pacing.slow_from,
                          pacing.stop_at, pacing.spacing_max), (0.5, 0.65, 0.5, 0.8, 6.0))

    def test_restart_during_a_restriction_keeps_it_and_the_hits(self):
        import json
        import tempfile
        from pathlib import Path
        from windhover.pricing.ratelimit import LimiterStateFile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trade_rate_state.json"
            wall = Clock(1_796_430_000.0)
            clock = Clock(500.0)
            lim = RateLimiter(clock=clock)
            LimiterStateFile(path, wall).attach(lim)
            for _ in range(3):
                lim.record_request("search")
                lim.update("search", 200, REAL_SEARCH)
            lim.update("fetch", 429, {"retry-after": "600"})   # unknown scope, 600 s
            self.assertTrue(path.is_file())
            saved = path.read_text(encoding="utf-8")
            for banned in ("http", "query", "Ring", "Corsair"):
                self.assertNotIn(banned, saved)
            # 100 s later the app starts again: another monotonic clock, same wall clock
            wall.t += 100
            again = RateLimiter(clock=Clock(7.0))
            LimiterStateFile(path, wall).attach(again)
            self.assertAlmostEqual(again.wait_time("search"), 500.0)
            self.assertAlmostEqual(again.wait_time("fetch"), 500.0)
            self.assertTrue(again.refusal("search", 500).unknown_scope)
            used = {u.period: u.used for u in again.usage("search")}
            self.assertEqual(used[300], 3)       # the hits came back
            self.assertEqual(used[10], 0)        # older than 10 s by now
            # a broken file is ignored, never fatal
            path.write_text("{not json", encoding="utf-8")
            fresh = RateLimiter(clock=Clock(7.0))
            LimiterStateFile(path, wall).attach(fresh)
            self.assertEqual(fresh.wait_time("search"), 0)
            json.dumps(fresh.snapshot(wall.t))


if __name__ == "__main__":
    unittest.main()
