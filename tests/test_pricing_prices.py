"""Price cache: GGG Currency Exchange (real recorded digest, trimmed) and poe.ninja via a
proxy (recorded responses). No network."""
import dataclasses
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing import prices as prices_module
from windhover.pricing.http import HttpError, HttpResponse
from windhover.pricing.prices import (
    PriceCache, PriceError, PricingConfig, parse_currency_exchange, parse_ninja_exchange,
    response_age_text,
)
from tests.pricing_fakes import UA, Clock, FakeTransport, fixture, ok

LEAGUE = "Forbidden Rites"
CX = "Metadata/Items/Currency/"
DIGEST = fixture("cx_digest_real.json")       # recorded 2026-12-05, hour 1796425200
CURRENCY = fixture("ninja_exchange_currency.json")
ESSENCES = fixture("ninja_exchange_essences.json")
NINJA_HEADERS = {"ETag": 'W/"abc"', "Cache-Control": "public, max-age=1800"}
PROXY = "https://pi.example/poe2/api/economy/exchange/current/overview"
CONFIG = PricingConfig.from_file()
NINJA = dataclasses.replace(CONFIG, source="poe.ninja", ninja_exchange_url=PROXY)
HOUR = 1_796_425_200


def cache(*responses, config=CONFIG, cache_dir=None, clock=None):
    clock = clock or Clock(HOUR + 3600 + 600)          # 10 min into the next hour
    transport = FakeTransport(*responses, extra_hosts={"pi.example"})
    prices = PriceCache(config, transport, lambda: UA, cache_dir=cache_dir, clock=clock,
                        sleep=clock.sleep, monotonic=clock)
    return prices, transport, clock


class CurrencyExchangeParsingTests(unittest.TestCase):
    def setUp(self):
        self.table = parse_currency_exchange(DIGEST, LEAGUE, CONFIG.cx_reference,
                                             CONFIG.cx_names, 5)

    @tests.needs_item_names
    def test_volume_weighted_prices_and_ratio_ranges(self):
        t = self.table
        self.assertEqual(t.primary, "Divine Orb")
        chaos = t.get("Chaos Orb")
        self.assertAlmostEqual(chaos.value, 5076 / 58109)              # 11.45 chaos per divine
        self.assertAlmostEqual(t.rates["Chaos Orb"], 58109 / 5076)
        self.assertAlmostEqual(chaos.low, 1 / 12)                       # traded 10:1 .. 12:1
        self.assertAlmostEqual(chaos.high, 1 / 10)
        self.assertEqual(chaos.volume_units, 58109 + 447)               # summed over its markets
        self.assertAlmostEqual(t.rates["Exalted Orb"], 67662 / 161)
        jeweller = t.get("perfect jeweller's orb")                      # traded 1-2 per divine
        self.assertAlmostEqual(jeweller.value, 1311 / 1370)
        self.assertEqual((jeweller.low, jeweller.high), (0.5, 1.0))
        self.assertEqual(t.get("Divine Orb").value, 1.0)

    @tests.needs_item_names
    def test_priced_through_a_bridge_when_not_traded_against_divine(self):
        greed = self.table.get("Diluted Liquid Greed")                  # 1 for 11 exalted
        self.assertAlmostEqual(greed.value, 11 * 161 / 67662)
        self.assertAlmostEqual(self.table.convert(greed.value, "Exalted Orb"), 11)
        self.assertTrue(greed.low_volume)                               # one traded

    @tests.needs_item_names
    def test_skips_untraded_markets_and_other_leagues(self):
        self.assertIsNone(self.table.get("Ailith's Chimes"))            # zero volume
        standard = parse_currency_exchange(DIGEST, "Standard", CONFIG.cx_reference,
                                           CONFIG.cx_names, 5)
        self.assertAlmostEqual(standard.get("Chaos Orb").value, 388 / 993)
        nothing = parse_currency_exchange(DIGEST, "Nope", CONFIG.cx_reference, CONFIG.cx_names, 5)
        self.assertEqual(list(nothing.prices), ["divine orb"])

    def test_unnamed_ids_are_left_out(self):
        table = parse_currency_exchange(fixture("cx_digest.json"), LEAGUE, CX + "CurrencyModValues",
                                        {CX + "CurrencyModValues": "Divine Orb",
                                         CX + "FakeOnlyVsExalted": "Fake Orb"}, 5)
        self.assertEqual(sorted(table.prices), ["divine orb", "fake orb"])   # Chaos unnamed here
        self.assertAlmostEqual(table.get("Fake Orb").value, 10 * 100 / 38730)

    def test_unexpected_shape(self):
        with self.assertRaises(PriceError):
            parse_currency_exchange({"markets": [{"league": LEAGUE}]}, LEAGUE, "x", {}, 5)

    @tests.needs_item_names
    def test_name_list(self):
        self.assertEqual(CONFIG.cx_names[CX + "CurrencyRerollRare"], "Chaos Orb")
        self.assertEqual(CONFIG.cx_names[CX + "CurrencyAddModToRare"], "Exalted Orb")
        self.assertFalse(any("&#" in n for n in CONFIG.cx_names.values()))


class NinjaParsingTests(unittest.TestCase):
    def test_recorded_currency_overview(self):
        table = parse_ninja_exchange(CURRENCY, LEAGUE, "Currency", 5)
        self.assertEqual(table.primary, "Divine Orb")
        self.assertEqual(table.rates, {"Exalted Orb": 387.3, "Chaos Orb": 11.30})
        chaos = table.get("chaos orb")
        self.assertAlmostEqual(chaos.value, 0.08847)
        self.assertAlmostEqual(table.convert(chaos.value, "Exalted Orb"), 34.26, places=2)
        self.assertIsNone(table.convert(chaos.value, "Mirror of Kalandra"))
        self.assertFalse(chaos.low_volume)
        self.assertFalse(table.get("Orb of Augmentation").low_volume)   # ~660 augs

    def test_recorded_essences_flag_thin_markets(self):
        table = parse_ninja_exchange(ESSENCES, LEAGUE, "Essences", 5)
        self.assertTrue(table.get("Essence of Seeking").low_volume)
        self.assertAlmostEqual(table.get("Greater Essence of Ice").value, 0.01248)

    def test_unexpected_shape(self):
        with self.assertRaises(PriceError):
            parse_ninja_exchange({"lines": []}, LEAGUE, "Currency", 5)


class CurrencyExchangeCacheTests(unittest.TestCase):
    @tests.needs_item_names
    def test_default_source_fetches_last_complete_hour_once(self):
        self.assertEqual(CONFIG.source, "currency-exchange")
        prices, transport, clock = cache(ok(DIGEST))
        result = prices.lookup("Chaos Orb", LEAGUE)
        self.assertEqual(transport.requests[0][1],
                         f"https://web.poecdn.com/api/currency-exchange/poe2/{HOUR}")
        self.assertEqual(transport.requests[0][2]["User-Agent"], UA)
        self.assertAlmostEqual(result.total(20, "Chaos Orb"), 20)
        self.assertAlmostEqual(result.value_in("Exalted Orb"), 5076 / 58109 * 67662 / 161)
        clock.t += 40 * 60          # older than refresh_minutes, same hour: nothing new exists
        self.assertIsNotNone(prices.lookup("Exalted Orb", LEAGUE))
        self.assertEqual(len(transport.requests), 1)
        clock.t += 31 * 60          # next hour, and the reused copy is 31 min old again
        transport.responses.append(ok(DIGEST))
        prices.lookup("Chaos Orb", LEAGUE)
        self.assertEqual(transport.requests[1][1],
                         f"https://web.poecdn.com/api/currency-exchange/poe2/{HOUR + 3600}")

    @tests.needs_item_names
    def test_keeps_only_the_league_on_disk_and_nothing_raw_in_memory(self):
        with tempfile.TemporaryDirectory() as d:
            prices, _, clock = cache(ok(DIGEST), cache_dir=Path(d))
            result = prices.lookup("Chaos Orb", LEAGUE)
            self.assertIsNone(result.table.raw)
            saved = json.loads(next(Path(d).rglob("*.json")).read_text(encoding="utf-8"))
            self.assertEqual({m["league"] for m in saved["data"]["markets"]}, {LEAGUE})
            self.assertEqual(saved["etag"], str(HOUR))
            again, transport, _ = cache(cache_dir=Path(d), clock=clock)   # restart, same hour
            self.assertAlmostEqual(again.lookup("Chaos Orb", LEAGUE).price.value, 5076 / 58109)
            self.assertEqual(transport.requests, [])

    @tests.needs_item_names
    def test_not_traded_and_offline(self):
        prices, transport, clock = cache(ok(DIGEST))
        self.assertIsNone(prices.lookup("Mirror of Kalandra", LEAGUE))   # not traded that hour
        clock.t += 3600
        transport.responses.append(HttpError("network error: offline"))
        stale = prices.lookup("Chaos Orb", LEAGUE)
        self.assertTrue(stale.stale)
        self.assertEqual(response_age_text(stale.age_seconds), "1 h ago")

    def test_needs_a_league(self):
        prices, transport, _ = cache()
        with self.assertRaisesRegex(PriceError, "league"):
            prices.lookup("Chaos Orb", "")
        self.assertEqual(transport.requests, [])


class _HeldTransport(FakeTransport):
    """A connection that hangs until the test lets it go (a slow or stalled download)."""

    def __init__(self, *responses):
        super().__init__(*responses)
        self.started = threading.Event()
        self.release = threading.Event()

    def send(self, method, url, headers, body):
        self.started.set()
        self.release.wait(10)
        return super().send(method, url, headers, body)


class DownloadNeverBlocksReadersTests(unittest.TestCase):
    """1.0.1.39, the audit's finding 5: a download held the cache's lock, so the UI thread's
    cached_table / saved_hours (loot logging, a browser listing, Find upgrades) waited for
    the whole download, up to the connection's timeout. Now they answer at once with the
    last good data, and two workers still download a table only once."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.dir = Path(self._dir.name)
        first, _, self.clock = cache(ok(DIGEST), cache_dir=self.dir)
        first.lookup("Chaos Orb", LEAGUE)                # a saved table, then an hour later:
        self.clock.t += 3600
        self.transport = _HeldTransport(ok(DIGEST))
        self.prices = PriceCache(CONFIG, self.transport, lambda: UA, cache_dir=self.dir,
                                 clock=self.clock, sleep=self.clock.sleep, monotonic=self.clock)

    def worker(self, call):
        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(self.transport.release.set)
        return thread

    def test_the_ui_thread_reads_the_last_good_table_while_a_download_hangs(self):
        self.worker(lambda: self.prices.table(LEAGUE, prices_module.CX_TABLE))
        self.assertTrue(self.transport.started.wait(5))      # the download is under way
        began = time.perf_counter()
        table = self.prices.cached_table(LEAGUE)
        hours = self.prices.saved_hours(LEAGUE)
        waited = time.perf_counter() - began
        self.assertLess(waited, 1.0)                          # was: until the download ended
        self.assertIsNotNone(table)
        self.assertEqual(table.etag, str(HOUR))               # the last good hour
        self.assertEqual([h.etag for h in hours], [str(HOUR)])

    def test_two_workers_download_a_table_once(self):
        results = []
        first = self.worker(lambda: results.append(self.prices.table(LEAGUE, prices_module.CX_TABLE)))
        self.assertTrue(self.transport.started.wait(5))
        second = self.worker(lambda: results.append(self.prices.table(LEAGUE, prices_module.CX_TABLE)))
        time.sleep(0.1)                                        # it waits for the first's download
        self.transport.release.set()
        first.join(10)
        second.join(10)
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual([t.etag for t, _stale in results], [str(HOUR + 3600)] * 2)

    def test_a_past_hour_download_does_not_block_the_saved_hours(self):
        hour = HOUR - 3600
        self.worker(lambda: self.prices._hour_table(LEAGUE, hour, None))
        self.assertTrue(self.transport.started.wait(5))
        began = time.perf_counter()
        hours = self.prices.saved_hours(LEAGUE)
        self.assertLess(time.perf_counter() - began, 1.0)
        self.assertEqual([h.etag for h in hours], [str(HOUR)])


class NinjaViaProxyTests(unittest.TestCase):
    def test_direct_poe_ninja_is_refused(self):
        direct = dataclasses.replace(CONFIG, source="poe.ninja")   # its default poe.ninja URL
        prices, transport, _ = cache(ok(CURRENCY), config=direct)
        with self.assertRaisesRegex(ValueError, "host not allowed"):
            prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
        self.assertEqual(transport.requests, [])

    def test_lookup_loads_only_the_needed_categories(self):
        prices, transport, _ = cache(ok(CURRENCY, NINJA_HEADERS), ok(ESSENCES, NINJA_HEADERS),
                                     config=NINJA)
        result = prices.lookup("Greater Essence of Ice", LEAGUE, ["Currency", "Essences"])
        self.assertEqual([r[1] for r in transport.requests], [
            f"{PROXY}?league=Forbidden%20Rites&type=Currency",
            f"{PROXY}?league=Forbidden%20Rites&type=Essences"])
        self.assertEqual(result.table.category, "Essences")
        self.assertAlmostEqual(result.total(10, "Exalted Orb"), 0.01248 * 387.3 * 10)
        self.assertEqual(prices.lookup("Chaos Orb", LEAGUE).table.category, "Currency")
        self.assertIsNone(prices.lookup("Not An Item", LEAGUE, ["Currency", "Essences"]))
        self.assertEqual(len(transport.requests), 2)

    def test_refresh_uses_etag_and_304_keeps_disk_copy(self):
        with tempfile.TemporaryDirectory() as d:
            prices, transport, clock = cache(ok(CURRENCY, NINJA_HEADERS),
                                             HttpResponse(304, {"etag": 'W/"abc"'}, b""),
                                             config=NINJA, cache_dir=Path(d))
            prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
            clock.t += 31 * 60
            result = prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
            self.assertEqual(transport.requests[1][2]["If-None-Match"], 'W/"abc"')
            self.assertEqual((result.age_seconds, result.stale), (0, False))
            saved = json.loads(next(Path(d).rglob("*.json")).read_text(encoding="utf-8"))
            self.assertIsNotNone(saved["data"])            # not overwritten by the 304

    def test_failed_refresh_falls_back_to_stale_copy(self):
        prices, transport, clock = cache(ok(CURRENCY, NINJA_HEADERS),
                                         HttpError("network error: offline"), config=NINJA)
        prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
        clock.t += 2 * 3600
        result = prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
        self.assertTrue(result.stale)
        self.assertEqual(response_age_text(result.age_seconds), "2 h ago")
        clock.t += 23 * 3600   # past keep_stale_hours: no usable data
        transport.responses.append(HttpError("network error: offline"))
        with self.assertRaisesRegex(PriceError, "offline"):
            prices.lookup("Chaos Orb", LEAGUE, ["Currency"])

    def test_disk_copy_survives_restart_and_is_pruned(self):
        with tempfile.TemporaryDirectory() as d:
            prices, _, clock = cache(ok(CURRENCY, NINJA_HEADERS), config=NINJA, cache_dir=Path(d))
            prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
            files = list(Path(d).rglob("*.json"))
            self.assertEqual([f.name for f in files], ["Currency.json"])
            clock.t += 600
            again, transport, _ = cache(config=NINJA, cache_dir=Path(d), clock=clock)
            self.assertAlmostEqual(again.lookup("Chaos Orb", LEAGUE, ["Currency"]).age_seconds, 600)
            self.assertEqual(transport.requests, [])
            os.utime(files[0], (clock.t - 25 * 3600,) * 2)
            clock.t += 3600
            third, _, _ = cache(ok(ESSENCES, NINJA_HEADERS), config=NINJA, cache_dir=Path(d),
                                clock=clock)
            third.lookup("Greater Essence of Ice", LEAGUE, ["Essences"])
            self.assertEqual(sorted(f.name for f in Path(d).rglob("*.json")), ["Essences.json"])

    def test_memory_is_bounded(self):
        prices, transport, clock = cache(config=NINJA)
        for i in range(prices_module.MAX_TABLES + 5):
            transport.responses.append(ok(CURRENCY))
            prices.table(f"League {i}", "Currency")
            clock.t += 10   # stay inside our own request limit
        self.assertEqual(len(prices._tables), prices_module.MAX_TABLES)
        self.assertNotIn(("poe.ninja", "League 0", "Currency"), prices._tables)

    def test_429_blocks_further_requests(self):
        prices, transport, _ = cache(HttpResponse(429, {"retry-after": "120"}, b""), config=NINJA)
        with self.assertRaisesRegex(PriceError, "HTTP 429, rate limited, retry in 120s"):
            prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
        with self.assertRaisesRegex(PriceError, "rate limited"):
            prices.lookup("Chaos Orb", LEAGUE, ["Currency"])
        self.assertEqual(len(transport.requests), 1)


if __name__ == "__main__":
    unittest.main()


REF = "Metadata/Items/Currency/CurrencyModValues"          # Divine Orb, the reference
THIN = "Metadata/Items/Currency/SomeThinlyTradedOmen"     # traded only 3 hours earlier


def market(item, item_units, divines):
    return {"league": LEAGUE, "market_pair": [item, REF],
            "volume_traded": {item: item_units, REF: divines},
            "lowest_ratio": {item: item_units, REF: divines},
            "highest_ratio": {item: item_units, REF: divines}}


def digest(*markets):
    return {"next_change_id": 0, "markets": list(markets)}


class ExchangeLookBackTests(unittest.TestCase):
    """Decided by the maintainer 2026-12-05: on a miss, look back hour by hour (one press) until
    the item traded or 24 h are covered; each hour downloaded once, kept on disk 24 h;
    one download every 2 s."""

    def test_found_in_the_last_hour_by_id_even_without_a_name(self):
        prices, transport, _ = cache(ok(digest(market(THIN, 10, 2))))
        result = prices.exchange_price(THIN, LEAGUE)
        self.assertAlmostEqual(result.price.value, 0.2)
        self.assertEqual(result.price.name, THIN)            # unnamed: only in by_id
        self.assertEqual(len(transport.requests), 1)

    def test_looks_back_until_found_paced_and_never_twice(self):
        with tempfile.TemporaryDirectory() as d:
            empty = ok(digest(market(CX + "CurrencyRerollRare", 100, 10)))
            prices, transport, clock = cache(empty, empty, empty, ok(digest(market(THIN, 4, 2))),
                                             cache_dir=Path(d))
            start = clock.t
            progress = []
            result = prices.exchange_price(THIN, LEAGUE,
                                           on_progress=lambda done, total: progress.append(done))
            self.assertAlmostEqual(result.price.value, 0.5)
            self.assertEqual(progress, [1, 2, 3])
            self.assertEqual([r[1].rsplit("/", 1)[1] for r in transport.requests],
                             [str(HOUR - k * 3600) for k in range(4)])
            self.assertGreaterEqual(clock.t - start, 3 * 2 - 0.01)   # one download every 2 s
            self.assertEqual(response_age_text(result.age_seconds), "3 h ago")
            # the next press: everything from memory, nothing downloaded again
            self.assertAlmostEqual(prices.exchange_price(THIN, LEAGUE).price.value, 0.5)
            self.assertEqual(len(transport.requests), 4)
            # after a restart: the past hours come from the disk copy
            again, transport2, _ = cache(cache_dir=Path(d), clock=clock)
            self.assertAlmostEqual(again.exchange_price(THIN, LEAGUE).price.value, 0.5)
            self.assertEqual(transport2.requests, [])
            saved = [p.name for p in Path(d).rglob("hours_*.json")]
            self.assertEqual(len(saved), 4)   # the 3 past hours and the latest (v0.25.2)

    def test_gives_up_after_24_hours(self):
        empty = ok(digest(market(CX + "CurrencyRerollRare", 100, 10)))
        prices, transport, _ = cache(*[empty] * 24)
        self.assertIsNone(prices.exchange_price(THIN, LEAGUE))
        self.assertEqual(len(transport.requests), 24)   # the last hour + 23 earlier ones

    def test_pace_comes_from_pricing_json(self):
        self.assertEqual(CONFIG.cx_rate_limit, "1:1:0")
        self.assertEqual(CONFIG.lookback_hours, 24)
        self.assertEqual(CONFIG.lookback_stop_empty, 2)


class EmptyHourTests(unittest.TestCase):
    """v0.25.2 (Part E of 2026-12-07): the look-back stops after two hours in a row without
    a single market for the league (decided from the data, not from dates); a league with
    no markets at all says so; no hour is ever downloaded twice."""
    OTHER = ok(digest(market(CX + "CurrencyRerollRare", 100, 10)))   # markets, not THIN
    EMPTY = ok(digest())
    FOUND = ok(digest(market(THIN, 4, 2)))

    def hours(self, transport):
        return [int(r[1].rsplit("/", 1)[1]) for r in transport.requests]

    def test_one_empty_hour_and_the_look_back_goes_on(self):
        prices, transport, _ = cache(self.OTHER, self.EMPTY, self.FOUND)
        result = prices.exchange_price(THIN, LEAGUE)
        self.assertAlmostEqual(result.price.value, 0.5)
        self.assertEqual(self.hours(transport), [HOUR, HOUR - 3600, HOUR - 7200])

    def test_two_empty_hours_and_it_stops(self):
        prices, transport, _ = cache(self.OTHER, self.EMPTY, self.EMPTY, self.FOUND)
        with self.assertRaises(prices_module.ExchangeGap) as caught:
            prices.exchange_price(THIN, LEAGUE)
        self.assertEqual(len(transport.requests), 3)    # the hour after the gap isn't fetched
        self.assertEqual((caught.exception.looked, caught.exception.empty), (3, 2))
        self.assertIn("looked no further", str(caught.exception))
        with self.assertRaises(prices_module.ExchangeGap):   # the next press: from memory
            prices.exchange_price(THIN, LEAGUE)
        self.assertEqual(len(transport.requests), 3)

    def test_an_empty_latest_hour_counts_and_markets_reset_the_count(self):
        prices, transport, _ = cache(self.EMPTY, self.OTHER, self.EMPTY, self.FOUND)
        self.assertAlmostEqual(prices.exchange_price(THIN, LEAGUE).price.value, 0.5)
        self.assertEqual(len(transport.requests), 4)

    def test_a_league_without_any_market_says_so_after_two_downloads(self):
        with tempfile.TemporaryDirectory() as d:
            prices, transport, clock = cache(self.EMPTY, self.EMPTY, cache_dir=Path(d))
            with self.assertRaises(prices_module.NoExchangeData) as caught:
                prices.exchange_price(THIN, LEAGUE)
            self.assertEqual(str(caught.exception), "No exchange data for this league yet.")
            self.assertIsInstance(caught.exception, PriceError)
            self.assertEqual(len(transport.requests), 2)
            with self.assertRaises(prices_module.NoExchangeData):   # memory: nothing sent
                prices.exchange_price(THIN, LEAGUE)
            self.assertEqual(len(transport.requests), 2)
            again, transport2, _ = cache(cache_dir=Path(d), clock=clock)   # a restart
            with self.assertRaises(prices_module.NoExchangeData):
                again.exchange_price(THIN, LEAGUE)
            self.assertEqual(transport2.requests, [])   # empty hours come from the disk copy

    def test_the_hour_that_was_the_latest_is_never_downloaded_again(self):
        with tempfile.TemporaryDirectory() as d:
            prices, transport, clock = cache(self.FOUND, self.OTHER, cache_dir=Path(d))
            self.assertAlmostEqual(prices.exchange_price(THIN, LEAGUE).price.value, 0.5)
            clock.t += 3600                              # a new complete hour
            result = prices.exchange_price(THIN, LEAGUE)  # not in it: looks back one hour
            self.assertAlmostEqual(result.price.value, 0.5)
            self.assertEqual(self.hours(transport), [HOUR, HOUR + 3600])
            clock.t += 3600                              # and after a restart, from disk
            again, transport2, _ = cache(self.EMPTY, cache_dir=Path(d), clock=clock)
            self.assertAlmostEqual(again.exchange_price(THIN, LEAGUE).price.value, 0.5)
            self.assertEqual(self.hours(transport2), [HOUR + 7200])
