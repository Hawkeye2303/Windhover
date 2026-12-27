"""Item icons for the result tooltip (pricing/icons.py): only icon URLs on the image CDN,
one download per call, a size-limited disk cache, nothing sent for a cached icon."""
import os
import tempfile
import time
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.http import project_agent
from windhover.pricing.http import HttpResponse
from windhover.pricing.icons import (
    PNG_MAGIC, IconCache, IconConfig, IconError, IconLoader, check_icon_url,
)
from tests.pricing_fakes import UA, Clock, FakeTransport

CONFIG = IconConfig.from_file()
URL = ("https://web.poecdn.com/gen/image/WzI1LDE0LHsiZiI6IjJESXRlbXMvQmVsdHMvVW5pcXVlcy9N"
       "YWdlYmxvb2QiLCJ3IjoyLCJoIjoxLCJzY2FsZSI6MSwicmVhbG0iOiJwb2UyIn1d/79ac3ce7d3/Mageblood.png")
PNG = PNG_MAGIC + b"\x00" * 200


def png(status=200, body=PNG):
    return HttpResponse(status, {"content-type": "image/png"}, body)


class IconUrlTests(unittest.TestCase):
    def test_only_png_icons_on_the_image_cdn(self):
        self.assertEqual(check_icon_url(URL, CONFIG), URL)   # the real icon URL (2026-12-05)
        for bad in ("http://web.poecdn.com/gen/image/a/b/x.png",           # not HTTPS
                    "https://www.pathofexile.com/gen/image/a/b/x.png",      # other host
                    "https://web.poecdn.com.evil.example/gen/image/x.png",
                    "https://user@web.poecdn.com/gen/image/a/b/x.png",
                    "https://web.poecdn.com/api/currency-exchange/poe2/1",   # not an image
                    "https://web.poecdn.com/gen/image/a/b/x.png?x=1",
                    "https://web.poecdn.com/gen/image/a/b/x.gif", None, 42, ""):
            with self.assertRaises(IconError, msg=bad):
                check_icon_url(bad, CONFIG)

    def test_config_comes_from_pricing_json(self):
        self.assertEqual(CONFIG.host, "web.poecdn.com")
        self.assertEqual(CONFIG.cache_max_bytes, 20 * 1024 * 1024)


class IconLoaderTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = Path(self._dir.name)
        self.clock = Clock()

    def tearDown(self):
        self._dir.cleanup()

    def loader(self, *responses, cache=None):
        transport = FakeTransport(*responses)
        cache = cache or IconCache(self.dir, CONFIG.cache_max_bytes, CONFIG.cache_max_files)
        from windhover.pricing.ratelimit import RateLimiter, parse_limit_text
        limiter = RateLimiter({"icon": parse_limit_text(CONFIG.rate_limit)}, clock=self.clock)
        return IconLoader(transport, lambda: UA, cache, CONFIG, limiter,
                          sleep=self.clock.sleep), transport

    def test_one_download_then_from_the_disk_cache(self):
        loader, transport = self.loader(png())
        self.assertIsNone(loader.cached(URL))              # not cached: nothing sent
        self.assertEqual(transport.requests, [])
        self.assertEqual(loader.download(URL), PNG)
        method, url, headers, body = transport.requests[0]
        self.assertEqual((method, url, body), ("GET", URL, None))
        self.assertEqual(headers["User-Agent"], UA)
        self.assertNotIn("Cookie", headers)
        again, transport2 = self.loader()                 # e.g. after a restart
        self.assertEqual(again.cached(URL), PNG)
        self.assertEqual(transport2.requests, [])

    def test_refuses_bad_answers_and_bad_urls(self):
        loader, transport = self.loader(png(404), png(body=b"<html>"),
                                        png(body=PNG_MAGIC + b"x" * CONFIG.max_icon_bytes))
        for _ in range(3):
            with self.assertRaises(IconError):
                loader.download(URL)
        self.assertIsNone(loader.cached(URL))              # nothing bad was kept
        with self.assertRaises(IconError):
            loader.download("https://www.pathofexile.com/x.png")
        self.assertEqual(len(transport.requests), 3)

    def test_cache_keeps_the_most_recently_used_within_its_limits(self):
        cache = IconCache(self.dir, max_bytes=10 * len(PNG), max_files=10)
        urls = [URL.replace("Mageblood", f"Icon{i}") for i in range(5)]
        for i, url in enumerate(urls):
            cache.put(url, PNG)
            os.utime(cache.path(url), (time.time() - 100 + i, time.time() - 100 + i))
        cache.get(urls[0])                                 # used again: kept
        cache.max_bytes = 3 * len(PNG)
        cache.put(URL, PNG)
        kept = {u for u in urls + [URL] if cache.path(u).exists()}
        self.assertEqual(kept, {URL, urls[0], urls[4]})
        self.assertLessEqual(sum(f.stat().st_size for f in self.dir.glob("*.png")),
                             3 * len(PNG))


PICTURE = "https://repoe-fork.github.io/poe2/Art/2DItems/Quivers/Uniques/Drillneck.png"


class PictureTests(unittest.TestCase):
    """RePoE pictures (v0.37.0): accepted only with pictures=True (the Build page's Load
    pictures), fetched only through the picture transport, same checks and cache; since
    v0.39.1 a 0.3 s pause between two (data/pricing.json), stopped by a 429 / 503."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.clock = Clock()

    def loader(self, *responses, picture_transport=True):
        from windhover.pricing.http import PICTURE_HOSTS
        icons = FakeTransport()   # GGG only: never used for a picture
        pictures = FakeTransport(*responses, extra_hosts=PICTURE_HOSTS)
        pictures.allowed = frozenset(PICTURE_HOSTS)   # as names_update.pictures_transport
        cache = IconCache(Path(self._dir.name), CONFIG.cache_max_bytes, CONFIG.cache_max_files)
        from windhover.pricing.ratelimit import RateLimiter, parse_limit_text
        loader = IconLoader(icons, lambda: UA, cache, CONFIG, sleep=self.clock.sleep,
                            picture_transport=(lambda: pictures) if picture_transport else None,
                            limiter=RateLimiter({"icon": parse_limit_text(CONFIG.rate_limit)},
                                                clock=self.clock),
                            clock=self.clock)
        return loader, icons, pictures

    def test_only_with_pictures_and_only_under_art(self):
        self.assertEqual(check_icon_url(PICTURE, CONFIG, pictures=True), PICTURE)
        with self.assertRaises(IconError):
            check_icon_url(PICTURE, CONFIG)                  # the result tooltip: never
        for bad in ("http://repoe-fork.github.io/poe2/Art/x.png",
                    "https://repoe-fork.github.io/poe2/base_items.json",
                    "https://repoe-fork.github.io/poe2/Art/../uniques.png",
                    "https://repoe-fork.github.io/poe2/Art/x.png?a=1",
                    "https://repoe-fork.github.io/poe2/Art/x.dds",
                    "https://www.poe2wiki.net/poe2/Art/x.png"):
            with self.assertRaises(IconError, msg=bad):
                check_icon_url(bad, CONFIG, pictures=True)

    def test_through_the_picture_transport_paced_and_cached(self):
        loader, icons, pictures = self.loader(png(), png())
        self.assertIsNone(loader.cached(PICTURE, pictures=True))
        self.assertEqual(loader.download(PICTURE, pictures=True), PNG)
        start = self.clock()
        other = PICTURE.replace("Drillneck", "Widowhail")
        loader.download(other, pictures=True)
        self.assertAlmostEqual(self.clock() - start, 0.3, places=5)    # the pause (v0.39.1)
        self.assertEqual([r[1] for r in pictures.requests], [PICTURE, other])
        self.assertEqual(icons.requests, [])
        self.assertEqual(pictures.requests[0][2]["User-Agent"], project_agent())   # not GGG
        self.assertEqual(loader.cached(PICTURE, pictures=True), PNG)
        with self.assertRaises(IconError):                 # not as a result tooltip's icon
            loader.download(PICTURE)

    def test_the_pause_comes_from_the_data_file_never_below_0_3_s(self):
        """v0.39.1, decided by the maintainer: 0.3 s between two RePoE pictures; GGG's icons and
        the other sources keep their pace (one every 2 s for the names update)."""
        import json
        from windhover.pricing import names_update
        self.assertEqual(CONFIG.picture_pause, 0.3)
        self.assertEqual(CONFIG.rate_limit, "4:1:0")             # GGG's icons: unchanged
        self.assertEqual(names_update.PACE, "1:1:0")             # wiki, RePoE data, exchange
        for asked, used in ((0.1, 0.3), (0.0, 0.3), (1.5, 1.5)):
            path = Path(self._dir.name) / "pricing.json"
            path.write_text(json.dumps({"icons": {"picture_pause_seconds": asked}}),
                            encoding="utf-8")
            self.assertEqual(IconConfig.from_file(path).picture_pause, used)
        loader, _, pictures = self.loader(*[png() for _ in range(5)])
        start = self.clock()
        for i in range(5):
            loader.download(PICTURE.replace("Drillneck", f"P{i}"), pictures=True)
        self.assertAlmostEqual(self.clock() - start, 4 * 0.3, places=5)
        self.assertEqual(len(pictures.requests), 5)              # one each, in turn

    def test_429_or_503_stops_and_retry_after_is_followed(self):
        from windhover.pricing.ratelimit import RateLimited
        for status, headers, wait in ((429, {"retry-after": "42"}, 42),
                                      (503, {"retry-after": "7"}, 7),
                                      (503, {}, 60), (429, {}, 60)):
            with self.subTest(status=status, headers=headers):
                self.clock = type(self.clock)()
                loader, icons, pictures = self.loader(HttpResponse(status, headers), png())
                with self.assertRaises(RateLimited) as caught:
                    loader.download(PICTURE, pictures=True)
                text = str(caught.exception)
                self.assertIn(f"repoe-fork.github.io answered {status}", text)
                self.assertTrue(text.startswith("pictures stopped: "), text)
                self.assertTrue(text.endswith(f"; retry in {wait}s"), text)
                self.assertEqual(caught.exception.retry_in, wait)
                self.assertEqual(len(pictures.requests), 1)       # no retry
                self.clock.sleep(wait - 1)                        # still waiting: nothing sent
                with self.assertRaises(RateLimited) as again:
                    loader.download(PICTURE, pictures=True)
                self.assertIn("retry in 1s", str(again.exception))
                self.assertEqual(len(pictures.requests), 1)
                self.clock.sleep(1)
                self.assertEqual(loader.download(PICTURE, pictures=True), PNG)
                self.assertEqual(len(pictures.requests), 2)
                self.assertEqual(icons.requests, [])
                self.assertEqual(loader.limiter.wait_time("icon"), 0)   # GGG's icons: free

    def test_other_errors_skip_only_that_picture(self):
        loader, _, pictures = self.loader(HttpResponse(404), png())
        with self.assertRaises(IconError):
            loader.download(PICTURE, pictures=True)
        other = PICTURE.replace("Drillneck", "Widowhail")
        self.assertEqual(loader.download(other, pictures=True), PNG)
        self.assertEqual(len(pictures.requests), 2)

    def test_no_picture_transport_no_pictures(self):
        loader, icons, _ = self.loader(picture_transport=False)
        with self.assertRaises(IconError):
            loader.download(PICTURE, pictures=True)
        self.assertEqual(icons.requests, [])


class ItemPicturesTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "item_pictures.json"

    def test_links_by_unique_name_or_base_and_the_file(self):
        from windhover.pricing.item_pictures import ItemPictures
        pictures = ItemPictures(self.path)
        self.assertEqual(pictures.link("Drillneck", "Penetrating Quiver", "Unique"), "")
        pictures.merge({"unique": {"Drillneck": "Art/2DItems/Quivers/Uniques/Drillneck.dds",
                                   "Bad": "../x.dds"},
                        "base": {"Sirenscale Gloves":
                                 "Art/2DItems/Armours/Gloves/Basetypes/GlovesInt06.dds"}},
                       "2026-12-08T20:00")
        pictures.save()
        again = ItemPictures(self.path)
        self.assertEqual(again.link("Drillneck", "Penetrating Quiver", "Unique"), PICTURE)
        self.assertEqual(again.link("Bramble Mitts", "Sirenscale Gloves", "Rare"),
                         "https://repoe-fork.github.io/poe2/Art/2DItems/Armours/Gloves/"
                         "Basetypes/GlovesInt06.png")
        self.assertEqual(again.link("Bad", "", "Unique"), "")   # a bad path is never kept
        self.assertEqual(len(again), 2)
        # an update whose uniques didn't load keeps the saved ones
        again.merge({"base": {}}, "2026-12-09T20:00")
        self.assertEqual(again.link("Drillneck", "", "Unique"), PICTURE)


if __name__ == "__main__":
    unittest.main()
