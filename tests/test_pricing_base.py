"""Pricing groundwork: cache, HTTP guards (User-Agent, no cookies, allowed hosts), rate limiter.

No test here touches the network.
"""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.cache import TTLCache
from windhover.pricing.http import (
    ALLOWED_HOSTS, NAME_SOURCE_HOSTS, PICTURE_HOSTS, UNIQUE_PRICE_HOSTS, UPDATE_HOSTS,
    ContactMissing, HttpResponse, _response, agent_for, check_request, project_agent, tool_token,
    user_agent,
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

    def test_the_contact_from_settings_goes_to_ggg_only(self):   # 1.0.16.43
        mine = user_agent("someone@example.com")
        for host in ALLOWED_HOSTS:
            self.assertEqual(agent_for(f"https://{host}/x", lambda: mine), mine)
            check_request(f"https://{host}/x", {"User-Agent": mine})
        others = NAME_SOURCE_HOSTS | PICTURE_HOSTS | UPDATE_HOSTS | UNIQUE_PRICE_HOSTS
        self.assertFalse(others & ALLOWED_HOSTS)
        for host in others:
            url = f"https://{host}/x"
            self.assertEqual(agent_for(url, lambda: mine), project_agent())
            check_request(url, {"User-Agent": project_agent()}, others)
            with self.assertRaisesRegex(ValueError, "only GGG"):
                check_request(url, {"User-Agent": mine}, others)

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

    def test_a_429_with_rule_headers_blocks_every_kind(self):
        # 1.0.2.3: GGG counts every 4xx toward a threshold, so a block on one kind stops all
        # (before, a fetch's 429 with rule headers left searches free)
        block = self.limiter.update("fetch", 429, dict(SEARCH_HEADERS, **{"retry-after": "30"}))
        self.assertEqual((block.seconds, block.source), (30, "retry-after"))
        for kind in ("fetch", "search", "data"):
            self.assertAlmostEqual(self.limiter.wait_time(kind), 30)
            self.assertEqual(self.limiter.hold(kind)[1], "restricted")
        refusal = self.limiter.refusal("search", 30)
        self.assertFalse(refusal.unknown_scope)
        self.assertTrue(refusal.restricted)

    def test_the_block_keeps_its_whole_length(self):
        """1.0.2.4: one source for the message (its length) and the countdown (what's left)."""
        self.assertEqual(self.limiter.block(), (0.0, 0.0))
        self.limiter.update("search", 429, {"retry-after": "600"})
        self.assertEqual(self.limiter.block(), (600, 600))
        self.clock.t += 15
        self.assertEqual(self.limiter.block(), (585, 600))
        refusal = self.limiter.refusal("search", self.limiter.wait_time("search"))
        self.assertEqual((refusal.retry_in, refusal.block_for), (585, 600))
        self.clock.t += 585
        self.assertEqual(self.limiter.block(), (0.0, 0.0))
        self.assertEqual(self.limiter.wait_time("search"), 0)

    def test_where_a_blocks_length_came_from(self):
        self.assertEqual(self.limiter.update("fetch", 429, {}).source, "default")
        block = self.limiter.update("search", 200, dict(SEARCH_HEADERS, **{
            "x-rate-limit-ip-state": "1:10:0,1:60:0,1:300:120"}))
        self.assertEqual((block.seconds, block.source), (120, "state"))
        self.assertIsNone(self.limiter.update("search", 200, SEARCH_HEADERS))
        # a shorter block never shortens a longer one
        self.limiter.update("fetch", 429, {"retry-after": "5"})
        self.assertAlmostEqual(self.limiter.block()[0], 120)


class ServerCountTests(unittest.TestCase):
    """1.0.2.6: the server's last reported count is the truth for each rule, with a margin of
    1 under every maximum, and its window taken to clear one full period (+1 s) after the
    answer that reported it. Built from the user's trade log of 2026-12-17 00:20 (search
    answers at :13, :16, :21, :24; the search at :30 got a 429, state 6:10:60)."""
    RULE = "5:10:60,15:60:300,30:300:1800,600:21600:3600"
    LOG = [(13, "1:10:0,1:60:0,5:300:0,53:21600:0"), (16, "2:10:0,2:60:0,6:300:0,54:21600:0"),
           (21, "2:10:0,3:60:0,7:300:0,55:21600:0"), (24, "4:10:0,5:60:0,9:300:0,57:21600:0")]

    def setUp(self, pacing=None):
        from windhover.pricing.ratelimit import Pacing, parse_limit_text
        self.clock = Clock(0.0)
        # our own pacing off (no spacing, no 80 % stop), so this rule is tested alone; the
        # log's replay uses the real pacing
        self.lim = RateLimiter({"search": parse_limit_text(self.RULE)}, clock=self.clock,
                               pacing=pacing or Pacing(slow_from=1.0, stop_at=1.0))

    def answer(self, at, state, kind="search", rule=None):
        self.clock.t = at
        self.lim.record_request(kind)
        self.clock.t = at + 0.4            # the answer arrives a little later
        self.lim.update(kind, 200, {"x-rate-limit-rules": "Ip",
                                    "x-rate-limit-ip": rule or self.RULE,
                                    "x-rate-limit-ip-state": state})

    def test_the_logs_00_20_answers_hold_the_search_at_00_20_30(self):
        from windhover.pricing.ratelimit import Pacing
        self.setUp(Pacing())                # the app's real pacing
        for at, state in self.LOG:
            self.answer(at, state)
        self.clock.t = 30.0                # 6 s after "4 of 5 in 10 s"
        wait, reason = self.lim.hold("search")
        self.assertEqual(reason, "shared")
        self.assertAlmostEqual(wait, 24.4 + 10 + 1 - 30)   # one full window after the answer
        with self.assertRaises(RateLimited) as caught:
            self.lim.acquire("search", max_wait=0)
        self.assertFalse(caught.exception.restricted)        # our hold, not the site's
        self.assertEqual(self.lim.usage("search")[0].used, 3)   # our own history said 3 of 5
        self.clock.t = 35.5                # the window is taken to have cleared
        self.assertEqual(self.lim.hold("search"), (0.0, None))

    def test_one_under_each_maximum(self):
        self.answer(0, "3:10:0,1:60:0,1:300:0,1:21600:0")
        self.assertEqual(self.lim.hold("search"), (0.0, None))   # 3 + 1 < 5
        self.answer(1, "4:10:0,2:60:0,2:300:0,2:21600:0")
        self.assertEqual(self.lim.hold("search")[1], "shared")   # 4 + 1 would reach 5
        self.answer(100, "1:10:0,1:60:0,1:300:0,598:21600:0")
        self.assertEqual(self.lim.hold("search"), (0.0, None))   # 598 + 1 < 600
        self.answer(200, "1:10:0,1:60:0,1:300:0,599:21600:0")
        wait, reason = self.lim.hold("search")
        self.assertEqual(reason, "shared")
        self.assertAlmostEqual(wait, 21601)                      # a full 6 h window

    def test_our_requests_since_the_answer_count_too(self):
        self.answer(0, "3:10:0,1:60:0,1:300:0,1:21600:0")
        self.clock.t = 2
        self.lim.record_request("search")    # sent, its answer not here yet
        self.assertEqual(self.lim.hold("search")[1], "shared")

    def test_searches_and_fetches_are_counted_apart(self):
        self.answer(0, "4:10:0,1:60:0,1:300:0,1:21600:0")
        self.answer(0.5, "1:4:0,1:12:0,1:300:0,1:21600:0", kind="fetch",
                    rule="12:4:10,16:12:300,50:300:300,1000:21600:1800")
        self.assertEqual(self.lim.hold("search")[1], "shared")
        self.assertEqual(self.lim.hold("fetch"), (0.0, None))

    def test_a_restart_keeps_the_reported_counts(self):
        self.answer(24, "4:10:0,5:60:0,9:300:0,57:21600:0")
        wall = Clock(1_796_430_000.0)
        saved = self.lim.snapshot(wall.t)
        wall.t += 3
        again = RateLimiter(clock=Clock(500.0))
        again.restore(saved, wall.t)
        wait, reason = again.hold("search")
        self.assertEqual(reason, "shared")
        self.assertAlmostEqual(wait, 24.4 + 11 - 24.4 - 3)   # 11 s window, 3 s gone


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
        # our own estimate of the hits: 15 of the 29 are older than the 60 s window, so they
        # leave the 300 s window within 240 s; but since 1.0.2.6 the server's count wins:
        # 29 of 30 reported, so one more would reach the maximum, and the window is taken to
        # clear no sooner than a full 300 s (+1) after that answer (v0.23.0 to 1.0.2.5: 240 s)
        self.assertAlmostEqual(self.lim.wait_time("search"), 301.0)
        self.assertEqual(self.lim.hold("search")[1], "shared")
        with self.assertRaises(RateLimited) as caught:
            self.lim.acquire("search", max_wait=8)
        self.assertFalse(caught.exception.restricted)
        self.assertEqual(str(caught.exception), "near the rate limit, next request in 301s")
        self.clock.t += 240
        self.assertAlmostEqual(self.lim.wait_time("search"), 61.0)   # our own hold is over
        self.clock.t += 61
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
            self.assertEqual(again.block(), (500.0, 600.0))   # its whole length came back
            used = {u.period: u.used for u in again.usage("search")}
            self.assertEqual(used[300], 3)       # the hits came back
            self.assertEqual(used[10], 0)        # older than 10 s by now
            # a broken file is ignored, never fatal
            path.write_text("{not json", encoding="utf-8")
            fresh = RateLimiter(clock=Clock(7.0))
            LimiterStateFile(path, wall).attach(fresh)
            self.assertEqual(fresh.wait_time("search"), 0)
            json.dumps(fresh.snapshot(wall.t))



class RequestWindowTests(unittest.TestCase):
    """1.0.2.8 (docs/ee2-trade-study.md): one window over every request of the trade
    limiter: at most 30 in 10 minutes, Searches spaced from 25, our own requests only."""

    def setUp(self):
        from windhover.pricing.ratelimit import Pacing, RequestWindow
        self.clock = Clock(0.0)
        # the per-rule pacing off and wide rules (like the site's 6 h ones, which keep the
        # times in the saved state), so the window is tested alone
        wide = (Limit(1000, 21600, 0),)
        self.lim = RateLimiter({"search": wide, "fetch": wide, "data": wide}, clock=self.clock,
                               pacing=Pacing(slow_from=1.0, stop_at=1.0),
                               window=RequestWindow(600.0, 25, 30))

    def send(self, n, kinds=("search", "fetch", "data"), every=1.0):
        for i in range(n):
            self.lim.record_request(kinds[i % len(kinds)])
            self.clock.t += every

    def test_the_data_file_says_600_s_25_and_30(self):
        from windhover.pricing.trade import TradeConfig, new_limiter
        config = TradeConfig.from_file()
        w = config.request_window
        self.assertEqual((w.period, w.space_from, w.cap), (600.0, 25, 30))
        self.assertIs(new_limiter(config).window, w)

    def test_every_kind_counts_in_one_window(self):
        self.send(12)
        usage = self.lim.window_usage()
        self.assertEqual((usage.kind, usage.used, usage.hits, usage.period), ("all", 12, 30, 600))
        self.assertEqual(self.lim.window_hold(2, spaced=True), (0.0, None))   # under 25

    def test_from_25_a_search_waits_40_s_after_the_last_request(self):
        self.send(25)                      # the last at t=24
        wait, reason = self.lim.window_hold(2, spaced=True)
        self.assertEqual(reason, "spaced")
        self.assertAlmostEqual(wait, 24 + 40 - self.clock.t)
        self.assertEqual(self.lim.hold("fetch"), (0.0, None))   # a Search's own fetch: never
        self.clock.t = 24 + 40                                   # spaced, only capped
        self.assertEqual(self.lim.window_hold(2, spaced=True), (0.0, None))

    def test_never_more_than_30_in_any_10_minutes(self):
        self.send(30)                      # t = 0 .. 29
        wait, reason = self.lim.hold("search")
        self.assertEqual(reason, "window")
        self.assertAlmostEqual(wait, 0 + 600 + 1 - self.clock.t)   # the oldest leaves
        self.assertEqual(self.lim.window_hold(2)[1], "window")
        self.assertAlmostEqual(self.lim.window_hold(2)[0], 1 + 600 + 1 - self.clock.t)
        self.clock.t = 601.5
        self.assertEqual(self.lim.hold("data"), (0.0, None))
        self.assertEqual(self.lim.window_usage().used, 29)

    def test_a_long_run_of_presses_never_passes_30(self):
        """A press every 3 s for 40 minutes, each a search and its fetch when allowed."""
        sent = []
        for _ in range(800):
            if self.lim.window_hold(2, spaced=True)[0] <= 0 and self.lim.hold("search")[0] <= 0:
                for kind in ("search", "fetch"):
                    self.lim.record_request(kind)
                    sent.append(self.clock.t)
            self.clock.t += 3
        busiest = max(sum(1 for u in sent if t - 600 < u <= t) for t in sent)
        self.assertEqual(busiest, 30)
        self.assertGreater(len(sent), 100)   # spaced, never stopped for good

    def test_other_hits_the_server_counts_are_not_ours(self):
        # 1.0.2.9: the first answer after a start has no earlier 6-hour count to compare
        # with, so nothing is taken as another tool's (OtherToolsWindowTests)
        self.lim.record_request("search")
        self.lim.update("search", 200, dict(REAL_SEARCH, **{
            "x-rate-limit-ip-state": "9:10:0,14:60:0,29:300:0,500:21600:0"}))
        self.assertEqual(self.lim.window_usage().used, 1)

    def test_a_limiter_without_one_is_unchanged(self):
        lim = RateLimiter(clock=Clock(0.0))
        for _ in range(40):
            lim.record_request("cx")
        self.assertIsNone(lim.window_usage())
        self.assertEqual(lim.window_hold(2, spaced=True), (0.0, None))
        self.assertNotIn("all", lim.snapshot(1_796_430_000.0))

    def test_a_restart_keeps_the_count_also_from_an_older_file(self):
        from windhover.pricing.ratelimit import RequestWindow
        wall = 1_796_430_000.0
        self.send(26, every=2.0)
        snap = self.lim.snapshot(wall)
        self.assertEqual(len(snap["all"]), 26)
        again = RateLimiter(clock=Clock(9.0), window=RequestWindow())
        again.restore(snap, wall + 10)     # 10 s later: still spaced (the last 12 s ago)
        self.assertEqual(again.window_usage().used, 26)
        wait, reason = again.window_hold(2, spaced=True)
        self.assertEqual(reason, "spaced")
        self.assertAlmostEqual(wait, 40 - 12)
        older = {k: v for k, v in snap.items() if k != "all"}   # 1.0.2.7 wrote no "all"
        seeded = RateLimiter(clock=Clock(9.0), window=RequestWindow())
        seeded.restore(older, wall + 100)
        self.assertEqual(seeded.window_usage().used, 26)        # from every kind's times
        later = RateLimiter(clock=Clock(9.0), window=RequestWindow())
        later.restore(snap, wall + 700)    # past the window: nothing left
        self.assertEqual(later.window_usage().used, 0)

    def test_bad_settings_are_refused(self):
        from windhover.pricing.ratelimit import RequestWindow
        for bad in ({"cap": 20, "space_from": 25}, {"period_seconds": 0}, {"space_from": 0}):
            with self.assertRaises(ValueError):
                RequestWindow.from_mapping(bad)


class OtherToolsWindowTests(unittest.TestCase):
    """1.0.2.9: other tools' requests on this connection in the 10-minute window, from the
    rise of the server's 6-hour count between two of our answers of one kind, split into
    recent and old by its 300 s count."""

    def setUp(self):
        from windhover.pricing.ratelimit import Pacing, RequestWindow
        self.clock = Clock(0.0)
        self.lim = RateLimiter(clock=self.clock, pacing=Pacing(slow_from=1.0, stop_at=1.0),
                               window=RequestWindow(600.0, 25, 30))

    def answer(self, kind, s300, s21600, s60=1, s10=1):
        """Our request of `kind` now and the server's answer with these counts."""
        headers = REAL_SEARCH if kind == "search" else REAL_FETCH
        short = "10" if kind == "search" else "4"
        middle = "60" if kind == "search" else "12"
        self.lim.record_request(kind)
        self.lim.update(kind, 200, dict(headers, **{"x-rate-limit-ip-state":
            f"{s10}:{short}:0,{s60}:{middle}:0,{s300}:300:0,{s21600}:21600:0"}))

    def test_16_recent_searches_from_elsewhere_count_and_hold_the_next_search(self):
        from windhover.ui.result_view import budget_view, usage_text
        from windhover.pricing.ratelimit import Pacing
        self.answer("search", 1, 40)            # t=0, the 6-hour count's first value
        self.clock.t = 0.5
        self.answer("fetch", 1, 90)
        self.assertEqual(self.lim.window_usage().others, 0)   # nothing to compare yet
        # another tool searches 16 times; our next search at t=200 reveals them: the 6-hour
        # count rose by 17 (16 + ours), the 300 s count holds ours (2) and theirs (16)
        self.clock.t = 200.0
        self.answer("search", 18, 57)
        self.assertEqual(self.lim.others_seen("search"), (16, 0))
        usage = self.lim.window_usage()
        self.assertEqual((usage.used, usage.others), (19, 16))   # 3 ours: 2 searches, 1 fetch
        self.assertEqual(usage_text(usage), "19 of 30 requests in 10 min (16 from other tools)")
        self.clock.t = 200.5
        self.answer("fetch", 2, 91)             # ours only: the fetch count rose by 1
        self.assertEqual(self.lim.others_seen("fetch"), (0, 0))
        for i in range(10):                     # e.g. data lists, until the window is full
            self.clock.t = 201.0 + i
            self.lim.record_request("data")
        self.assertEqual(self.lim.window_usage().used, 30)
        wait, reason = self.lim.window_hold(2, spaced=True)
        self.assertEqual(reason, "window")      # until our two oldest (t=0, 0.5) leave
        self.assertAlmostEqual(wait, 0.5 + 601 - self.clock.t)
        self.assertEqual(self.lim.hold("search")[1], "window")
        # the budget line: the total and the others, calm
        view = budget_view(None, (wait, reason), Pacing(), 8, 0.0,
                           self.lim.window_usage(), 25)
        self.assertTrue(view.text.endswith(
            "30 of 30 requests in 10 min (16 from other tools)."), view.text)
        # without the others the same requests leave room: no hold
        self.assertEqual(self.lim.window_usage().used - 16, 14)

    def test_the_friend_comes_back_after_16_older_searches_elsewhere(self):
        self.answer("search", 1, 5)             # t=0
        # 16 searches in another tool between t=60 and t=200; back at t=900 the 300 s count
        # holds only our new search
        self.clock.t = 900.0
        self.answer("search", 1, 22)
        self.assertEqual(self.lim.others_seen("search"), (0, 16))
        usage = self.lim.window_usage()
        self.assertEqual((usage.used, usage.others), (1, 0))
        self.assertEqual(self.lim.window_hold(2, spaced=True), (0.0, None))
        self.assertEqual(self.lim.hold("search"), (0.0, None))
        # marked "other" in the saved state, one window (+1 s) before the answer
        snap = self.lim.snapshot(1_796_430_000.0)
        self.assertEqual(len(snap["others"]), 16)
        self.assertEqual(snap["others"][0], round(1_796_430_000.0 - 601.0, 3))
        self.assertEqual(len(snap["all"]), 1)   # ours stay apart

    def test_a_fall_or_a_smaller_rise_adds_nothing(self):
        self.answer("search", 1, 30)
        self.clock.t = 100.0
        self.answer("search", 2, 25)            # old requests left the 6-hour window
        self.assertEqual(self.lim.others_seen("search"), (0, 0))
        self.clock.t = 120.0
        self.lim.record_request("search")       # one went out without an answer
        self.clock.t = 130.0
        self.answer("search", 4, 26)            # ours: 2 since, the count rose by 1
        self.assertEqual(self.lim.others_seen("search"), (0, 0))
        self.assertEqual(self.lim.window_usage().others, 0)

    def test_recent_never_more_than_the_extra_rise(self):
        self.answer("search", 1, 10)
        self.clock.t = 60.0
        self.answer("search", 12, 14)           # rise 4, ours 1: 3 extra, though 300 s says 10
        self.assertEqual(self.lim.others_seen("search"), (3, 0))
        self.clock.t = 90.0
        self.answer("search", 20, 25)           # rise 11, ours 1: 10 extra; 300 s: 20 - 3 ours
        self.assertEqual(self.lim.others_seen("search"), (10, 0))
        self.assertEqual(self.lim.window_usage().others, 13)

    def test_one_answer_adds_at_most_30(self):
        self.answer("search", 1, 10)
        self.clock.t = 30.0
        self.answer("search", 600, 5000)        # a reset or an odd value
        self.assertEqual(self.lim.others_seen("search"), (30, 0))
        wait, reason = self.lim.window_hold(2, spaced=True)
        self.assertEqual(reason, "window")
        self.assertLessEqual(wait, 601.0)       # never longer than one window

    def test_the_first_answer_after_a_start_adds_nothing_and_the_others_are_kept(self):
        from windhover.pricing.ratelimit import Pacing, RequestWindow
        wall = 1_796_430_000.0
        self.answer("search", 1, 10)
        self.clock.t = 50.0
        self.answer("search", 10, 19)           # 8 recent others
        snap = self.lim.snapshot(wall)
        clock = Clock(0.0)
        again = RateLimiter(clock=clock, pacing=Pacing(slow_from=1.0, stop_at=1.0),
                            window=RequestWindow(600.0, 25, 30))
        again.restore(snap, wall + 20)          # 20 s later
        self.assertEqual(again.window_usage().others, 8)   # kept across the restart
        self.assertEqual(again.window_usage().used, 10)
        again.record_request("search")          # the first answer: a rise of 40 adds nothing
        again.update("search", 200, dict(REAL_SEARCH, **{
            "x-rate-limit-ip-state": "1:10:0,1:60:0,40:300:0,60:21600:0"}))
        self.assertEqual(again.others_seen("search"), (0, 0))
        self.assertEqual(again.window_usage().others, 8)
        clock.t = 30.0                          # the next one compares with it
        again.record_request("search")
        again.update("search", 200, dict(REAL_SEARCH, **{
            "x-rate-limit-ip-state": "1:10:0,1:60:0,42:300:0,62:21600:0"}))
        self.assertEqual(again.others_seen("search"), (1, 0))

    def test_only_the_trade_limiter_looks(self):
        lim = RateLimiter(clock=Clock(0.0))
        for t in (0.0, 10.0):
            lim._clock = Clock(t)
            lim.record_request("search")
            lim.update("search", 200, dict(REAL_SEARCH, **{
                "x-rate-limit-ip-state": f"1:10:0,1:60:0,20:300:0,{int(t) + 5}:21600:0"}))
        self.assertEqual(lim.others_seen("search"), (0, 0))
        self.assertIsNone(lim.window_usage())


class TradePacingTests(unittest.TestCase):
    """1.0.7.1 (for 1.0.8, the user's prompt): Settings → Trade pacing. Standard (the default):
    only the trade site's published limits, one under each maximum, the server's count and
    every block; no spacing of ours, no 80 % stop, no 10-minute cap. Careful: as up to 1.0.7."""

    def trade_limiter(self, careful):
        from windhover.pricing.trade import TradeConfig, new_limiter
        self.clock = Clock(0.0)
        lim = new_limiter(TradeConfig.from_file(), clock=self.clock)
        lim.careful = careful
        return lim

    def press_search_for(self, lim, seconds, step=0.5):
        """A user who presses Search the moment it may go; the server answers each request
        with the real rules and counts of what we sent (no other tools). The Searches sent."""
        from windhover.pricing.trade import search_hold
        sent = {"search": [], "fetch": []}
        rules = {"search": REAL_SEARCH, "fetch": REAL_FETCH}

        def answer(kind):
            lim.record_request(kind)
            sent[kind].append(self.clock.t)
            limits = parse_limit_text(rules[kind]["x-rate-limit-ip"])
            state = ",".join(f"{sum(1 for s in sent[kind] if s > self.clock.t - l.period)}"
                             f":{l.period:g}:0" for l in limits)
            lim.update(kind, 200, dict(rules[kind], **{"x-rate-limit-ip-state": state}))

        searches = 0
        while self.clock.t < seconds:
            if search_hold(lim)[0] <= 0:
                answer("search")
                answer("fetch")
                searches += 1
            self.clock.t += step
        return searches

    def test_standard_allows_29_searches_in_5_minutes(self):
        lim = self.trade_limiter(careful=False)
        self.assertEqual(self.press_search_for(lim, 300), 29)   # 30 per 5 min, one under

    def test_careful_paces_as_before(self):
        lim = self.trade_limiter(careful=True)
        careful = self.press_search_for(lim, 300)
        self.assertLess(careful, 20)                      # the 80 % stop, the 10-minute cap
        usage = lim.window_usage()
        self.assertLessEqual(usage.used, 30)

    def test_standard_counts_the_window_but_holds_nothing_with_it(self):
        lim = self.trade_limiter(careful=False)
        for _ in range(29):
            lim.record_request("data")
        self.assertEqual(lim.window_usage().used, 29)
        self.assertEqual(lim.window_hold(2, spaced=True), (0.0, None))
        lim.careful = True                                # switched at once: the count held
        self.assertEqual(lim.window_hold(2, spaced=True)[1], "window")

    def test_standard_stops_one_under_each_maximum_without_spacing(self):
        lim = RateLimiter({"search": (Limit(30, 300, 0),)}, clock=Clock(0.0))
        lim.careful = False
        for _ in range(28):
            lim.record_request("search")
        self.assertEqual(lim.hold("search"), (0.0, None))    # careful: held at 24, spaced at 15
        lim.record_request("search")
        self.assertEqual(lim.hold("search")[1], "stop")       # 29 of 30: the margin of 1
        lim.careful = True
        self.assertEqual(lim.hold("search")[1], "stop")

    def test_a_long_unknown_block_on_standard_suggests_careful(self):
        cases = [  # (careful, status, headers, suggests)
            (False, 429, {"retry-after": "600"}, True),   # no rate-limit headers, 10 min
            (True, 429, {"retry-after": "600"}, False),   # already Careful
            (False, 429, {}, False),                      # our 60 s for a bare 429
            (False, 429, dict(REAL_SEARCH, **{"retry-after": "600"}), False),   # the rules'
        ]
        for careful, status, headers, suggests in cases:
            lim = RateLimiter(clock=Clock(0.0))
            lim.careful = careful
            lim.update("search", status, headers)
            exc = lim.refusal("search", lim.wait_time("search"))
            self.assertTrue(exc.restricted)
            self.assertEqual(exc.suggests_careful, suggests, (careful, headers))
            self.assertEqual(exc.standard, not careful)

    def test_other_limiters_stay_careful(self):
        self.assertTrue(RateLimiter().careful)


if __name__ == "__main__":
    unittest.main()
