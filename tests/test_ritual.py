"""The Ritual window's prices (docs/ritual-prices.md): each item's value, the overlay, the
pop-up while prices are downloaded, and the press it shares with the Runeshape check: one
picture, only with its own setting on, nothing sent to the game. Pictures are made here
(tests/test_item_grid.py); every download is a fake one."""
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

import tests  # noqa: F401  (adds src/ to sys.path)

try:
    from PySide6.QtCore import QPointF, QRectF, Qt
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed") from None

from tests.test_item_grid import NO_MARKS, Screen, art, fingerprint
from tests import test_runeshape_ui as rune_tests
from tests.pricing_fakes import FakeTransport, ok
from tests.test_unique_prices import answer
from tests.test_ui import UiTestCase
from windhover.item_grid.fingerprints import Library, Match
from windhover.item_grid.tiles import Item
from windhover.pricing.http import UNIQUE_PRICE_HOSTS, HttpError
from windhover.pricing.prices import PriceError, PriceTable, PricingConfig
from windhover.ritual import values as rv
from windhover.ritual.estimates import Estimate, Estimates
from windhover.ritual.unique_prices import CATEGORIES, UniquePrices
from windhover.runeshape.value import BAD, GOOD, WARN, Quote, Rules
from windhover.screen.capture import Frame
from windhover.ui import ritual, runeshape, themes

NOW = 1_800_000_000.0
LEAGUE = "Test League"
CONFIG = PricingConfig.from_file()
RULES = Rules(fresh_hours=2, old_hours=12, green_from=50, yellow_from=5)
TABLE = PriceTable("cx", LEAGUE, "all", "Divine Orb",
                   {"Exalted Orb": 400.0, "Chaos Orb": 20.0}, {}, NOW)


def item(*names, kind="exchange", stack=None, numbered=False, col=0, row=0, w=1, h=1,
         greyed=False, deferred=False) -> Item:
    best = SimpleNamespace(names=list(names), items=[{"name": n, "kind": kind} for n in names])
    match = Match(best if names else None, why="" if names else "nothing known is close enough")
    return Item(col, row, w, h, match, kind == "unique", greyed, deferred, stack, numbered,
                (100 + col * 53, 50 + row * 53, 53 * w, 53 * h))


def estimates(made=NOW, **prices) -> Estimates:
    return Estimates(LEAGUE, made, {"Exalted Orb": 400.0, "Chaos Orb": 20.0},
                     {k.replace("_", " "): Estimate(*v) for k, v in prices.items()})


def price(items, quotes=None, problems=None, guess=None, now=NOW):
    return rv.price(items, quotes or {}, problems or {}, TABLE, CONFIG, RULES, guess, now)


def quote(value, traded=1000.0, age=0.0) -> Quote:
    return Quote(value, traded, False, age)


class EstimateTests(unittest.TestCase):
    def test_another_league_or_a_week_old_isnt_used(self):
        e = estimates()
        self.assertTrue(e.usable(LEAGUE, NOW + 3600))
        self.assertFalse(e.usable("Other", NOW))
        self.assertFalse(e.usable(LEAGUE, NOW + 8 * 24 * 3600))


class ValueTests(unittest.TestCase):
    def test_an_unknown_item_has_no_price(self):
        [p] = price([item()], guess=estimates(Ring=(1, 1, 40)))
        self.assertEqual((p.value.text, p.value.low, p.known), ("?", None, False))
        self.assertIn("Not recognised", p.value.hover_lines()[0])

    def test_an_omen_as_the_runeshape_check_prices_it(self):
        [p] = price([item("Omen of Light", stack=3, numbered=True)], {0: [quote(0.01)]})
        self.assertEqual((p.value.text, p.value.each_text, p.value.colour),
                         ("12 ex", "4 each", GOOD))
        self.assertEqual(p.title, "3x Omen of Light")

    def test_a_stack_that_wasnt_read_is_the_price_of_one_and_says_each(self):
        [p] = price([item("Chaos Orb", numbered=True)], {0: [quote(0.05)]})
        self.assertEqual((p.value.text, p.each, p.value.colour), ("1 c", True, WARN))
        self.assertIn("wasn't read", " ".join(p.value.hover_lines()))
        self.assertEqual([x.price for x in rv.lines([p])], ["1 c each"])

    def test_under_one_exalted(self):
        """"<1 ex", its place in the list by the real value, the amount in the hover text."""
        items = [item("A"), item("B"), item("C"), item("D")]
        out = price(items, {0: [quote(0.27 / 400)], 1: [quote(0.92 / 400)], 2: [quote(1 / 400)],
                            3: [quote(1.4 / 400)]})
        self.assertEqual([p.value.text for p in out], ["<1 ex", "<1 ex", "1 ex", "1.4 ex"])
        self.assertEqual([p.small for p in out], [True, True, False, False])
        self.assertEqual([p.title for p in rv.by_value(out)], ["D", "C", "B", "A"])
        self.assertIn("About 0.27 ex.", " ".join(out[0].value.hover_lines()))
        self.assertEqual([p.value.best for p in out], [False, False, False, True])

    def test_a_range_that_starts_under_one_exalted(self):
        for high, text in ((0.8, "<1 ex"), (3, "<1–3 ex")):
            [p] = price([item("A", "B")], {0: [quote(0.3 / 400), quote(high / 400)]})
            self.assertEqual((p.value.text, p.small), (text, high < 1))
        [p] = price([item("Ring", "Band", kind="unique")],
                    guess=estimates(Ring=(0.001, 0.001, 40), Band=(0.0075, 0.0075, 40)))
        self.assertEqual(p.value.text, "~<1–3 ex")

    def test_the_same_items_are_one_row(self):
        items = [item("Omen of A", stack=1, greyed=True), item("Omen of B", stack=1),
                 item("Omen of A", stack=1), item("Omen of A", stack=3),
                 item("Omen of A", numbered=True), item(), item("Omen of C")]
        out = price(items, {0: [quote(0.01)], 1: [quote(0.02)], 2: [quote(0.01)],
                            3: [quote(0.01)], 4: [quote(0.01)]})
        lines = rv.lines(out)
        self.assertEqual([(x.title, x.price) for x in lines],
                         [("3x Omen of A", "12 ex"), ("Omen of B", "8 ex"),
                          ("2x Omen of A", "4 ex each"), ("Omen of A", "4 ex each"),
                          ("Omen of C", "no price")])
        self.assertFalse(lines[2].greyed)              # one of the two can be afforded
        self.assertEqual(len(out), 7)                  # each keeps its own tag

    def test_a_price_in_divine_is_marked(self):
        out = price([item("A"), item("B"), item("C")],
                    {0: [quote(3.8)], 1: [quote(3.8 / 20)], 2: [quote(0.01)]})
        self.assertEqual([(p.value.text, p.divine) for p in out],
                         [("3.8 div", True), ("3.8 c", False), ("4 ex", False)])

    def test_currency_that_shares_a_picture_has_a_range(self):
        [p] = price([item("Orb", "Greater Orb", "Perfect Orb", stack=1)],
                    {0: [quote(0.0025), quote(0.025)]})
        self.assertEqual((p.value.text, p.value.colour), ("1–10 ex", WARN))
        self.assertIn("the 2 that traded", p.value.hover_lines()[0])

    def test_without_a_price(self):
        a, b, c = price([item("Omen of A"), item("Omen of B"), item("Ring", kind="unique")],
                        {}, {1: PriceError("offline")}, estimates())
        self.assertEqual([x.value.text for x in (a, b, c)], ["no price"] * 3)
        self.assertIn("offline", b.value.reasons[0])
        self.assertIn("poe.ninja has no price", c.value.reasons[0])

    def test_a_unique_is_an_estimate_and_never_green(self):
        [p] = price([item("Ring", kind="unique")], guess=estimates(Ring=(2.0, 2.0, 40)))
        self.assertEqual((p.value.text, p.value.colour, p.estimate), ("~2.0 div", WARN, True))
        self.assertIn("ignores this copy's rolls", p.value.hover_lines()[0])

    def test_uniques_that_share_a_picture_have_a_range(self):
        both = item("Ring", "Band", kind="unique")
        [p] = price([both], guess=estimates(Ring=(1.0, 1.0, 40), Band=(3.0, 3.0, 40)))
        self.assertEqual((p.value.text, p.value.colour), ("~1.0–3.0 div", WARN))
        [p] = price([both], guess=estimates(Ring=(1.0, 1.0, 40)))
        self.assertEqual(p.value.colour, BAD)       # one of them without a price
        self.assertIn("No price for Band.", p.value.hover_lines()[0])

    def test_old_estimates_say_so(self):
        for hours, colour, age in ((1, WARN, ""), (5, WARN, "5 h ago"), (30, BAD, "30 h ago")):
            [p] = price([item("Ring", kind="unique")], guess=estimates(Ring=(2.0, 2.0, 40)),
                        now=NOW + hours * 3600)
            with self.subTest(hours):
                self.assertEqual(p.value.colour, colour)
                self.assertEqual(bool(p.value.age), bool(age))

    def test_the_lists_order_and_the_best(self):
        items = [item(), item("Omen of A"), item("Ring", kind="unique"), item("Omen of B")]
        out = price(items, {1: [quote(0.01)], 3: []}, guess=estimates(Ring=(2.0, 2.0, 40)))
        self.assertEqual([p.title for p in rv.by_value(out)],
                         ["Ring", "Omen of A", "Omen of B", "Not recognised"])
        self.assertEqual([p.value.best for p in out], [False, False, True, False])

    def test_without_the_exchange_the_estimates_stay(self):
        class Offline:
            config, clock = CONFIG, staticmethod(lambda: NOW)

            def table(self, *_a, **_k):
                raise PriceError("offline")
        items = [item("Omen of A"), item("Ring", kind="unique")]
        shown = ritual.load_prices(items, Offline(), None, LEAGUE, estimates(Ring=(2.0, 2.0, 40)),
                                   RULES, NOW)
        self.assertEqual([p.value.text for p in shown.items], ["no price", "~2.0 div"])
        self.assertIn("No exchange prices: offline", shown.note)
        self.assertIn("poe.ninja", shown.note)
        shown = ritual.load_prices(items, Offline(), None, LEAGUE, None, RULES, NOW,
                                   why="poe.ninja: no connection. Asked again in 60 min.")
        self.assertEqual([p.value.text for p in shown.items], ["no price"] * 2)
        self.assertIn("Asked again in 60 min", shown.note)


ARTS = {"Omen of One": art("one"), "Omen of Two": art("two"), "Ring": art("ring")}


class FakeFiles:
    def get(self):
        return Library([fingerprint(n, a, kind="unique" if n == "Ring" else "exchange")
                        for n, a in ARTS.items()]), NO_MARKS


class RitualEye(rune_tests.FakeEye):
    """The one picture: a made-up Favours window with two items, or no window at all."""

    def __init__(self, window=True, unique=False, **kw):
        super().__init__(**kw)
        self.window, self.unique = window, unique

    def capture(self):
        if not self.window:
            return super().capture()
        self.captures += 1
        screen = Screen()
        screen.draw(ARTS["Omen of One"], 0, 0)
        screen.draw(ARTS["Omen of Two"], 4, 3, grey=True)
        if self.unique:
            screen.draw(ARTS["Ring"], 6, 3)
        return Frame(screen.w, screen.h, bytes(screen.data), 0, 0, (0, 0, 1920, 1080))


class PressTests(UiTestCase):
    copies_sent = rune_tests.RuneshapeAppTests.copies_sent
    press = rune_tests.RuneshapeAppTests.press

    def setUp(self):
        super().setUp()
        self.now = 1000.0

    def ready(self, eye=None, hovered=None):
        app = rune_tests.RuneshapeAppTests.ready(self, True, eye, hovered)
        app.settings.ritual_read = True
        self.asked = []
        prices = app.runeshape().ritual_prices()
        prices.files = FakeFiles()
        prices._price = lambda late="": self.asked.append(late)    # no prices here
        prices.updater.start = lambda *a: None                     # and no download
        return app

    def ritual_ready(self, runes=False, **eye):
        app = self.ready(eye=RitualEye(**eye))
        app.settings.runeshape_read = runes
        return app

    def shown(self, app):
        prices = app.runeshape().ritual
        if self.asked and prices._press is not None:    # its prices come (PopupTests has the real way there)
            prices._finish(rv.pending(prices.reading.items), "")
        labels = prices.labels
        return labels if labels is not None and labels.isVisible() else None

    def test_ritual_how_much_of_the_picture(self):
        """All left of the inventory on wide screens, never more than the game's window."""
        for size, width in (((1920, 1080), 972), ((2560, 1600), 1440), ((2560, 1080), 1894),
                            ((5120, 1440), 4232), ((800, 1080), 800)):
            self.assertEqual(ritual.picture_width(*size), width)

    def test_ritual_on_in_a_new_install(self):
        from windhover.config.settings import Settings
        self.assertTrue(Settings().ritual_read)

    def test_ritual_one_picture_and_no_input(self):
        app = self.ritual_ready()
        for runes in (False, True):
            app.settings.runeshape_read = runes
            self.eye.captures = 0
            self.asked.clear()
            with self.subTest(runes=runes):
                before = len(self.copies_sent())
                self.press(app)
                self.assertEqual(self.backend.reads, 0)              # clipboard not read
                self.assertEqual((self.eye.captures, self.eye.reads), (1, 0))   # one picture
                self.assertEqual(len(self.copies_sent()) - before, 2)    # the press's one copy
                labels = self.shown(app)
                self.assertEqual([p.title for p in labels.shown], ["Omen of One", "Omen of Two"])
                self.assertEqual(len(self.asked), 1)
                sent = list(self.backend.sent)
                for _ in range(5):
                    app.copy_waiter().check()
                self.assertEqual((self.eye.captures, self.backend.sent), (1, sent))
            app.runeshape().close()
            self.now += 5

    @tests.needs_item_names
    def test_ritual_both_on_the_runeshape_panel_is_still_read(self):
        """No Ritual window in the picture: the same picture goes on to the panel."""
        app = self.ready()
        self.press(app)
        self.assertEqual((self.eye.captures, self.eye.reads), (1, 1))
        self.assertEqual(len(app.runeshape().labels.values), 7)
        self.assertIsNone(self.shown(app))
        app.runeshape().close()

    def test_ritual_off_its_window_shows_nothing(self):
        app = self.ritual_ready(runes=True)
        app.settings.ritual_read = False
        self.press(app)
        self.assertIsNone(self.shown(app))
        self.assertEqual(self.eye.captures, 1)       # the Runeshape check's

    def test_ritual_needs_no_text_recognition(self):
        app = self.ritual_ready(english=False)
        self.press(app)
        self.assertIsNotNone(self.shown(app))

    def test_ritual_an_item_under_the_mouse_is_a_price_check(self):
        from tests.test_ui import item_text
        app = self.ready(eye=RitualEye(), hovered=item_text("rare_ring"))
        self.press(app)
        self.assertEqual((self.backend.reads, self.eye.captures), (1, 0))

    def test_ritual_not_on_screen(self):
        app = self.ritual_ready(window=False)
        self.press(app)
        self.assertEqual(self.eye.reads, 0)          # the Runeshape setting is off
        self.assertIsNone(self.shown(app))
        self.assertIn(runeshape.NO_RITUAL, app.price_window.title.text()
                      + " ".join(w.text() for w in app.price_window.findChildren(
                          type(app.price_window.title))))

    def test_ritual_closes_like_the_runeshape_prices(self):
        app = self.ritual_ready()
        for close, why in ((lambda x: x.press_seen(), "input"),
                           (lambda x: app.runeshape().hotkey_pressed("price_check"), "hotkey"),
                           (lambda x: app.set_ritual_read(False), "setting")):
            app.settings.ritual_read = True
            self.press(app)
            labels = self.shown(app)
            with self.subTest(why):
                close(labels)
                self.assertFalse(labels.isVisible())
                self.assertEqual(labels.closed_by, why)
            self.now += 5

    def test_ritual_a_second_press_only_closes_when_the_window_is_gone(self):
        app = self.ritual_ready()
        self.press(app)
        self.assertIsNotNone(self.shown(app))
        self.now += 5
        self.eye.window = False
        self.press(app)
        self.assertIsNone(self.shown(app))
        self.assertTrue(app.price_window is None or not app.price_window.isVisible())


class PopupTests(UiTestCase):
    """The pop-up while prices are downloaded: its cases with fake replies. The download's
    thread is a stand-in: `self.run_job` runs it when the test says so."""
    press = rune_tests.RuneshapeAppTests.press
    LEAGUE = "Forbidden Rites"

    def setUp(self):
        super().setUp()
        self.now, self.wall = 1000.0, NOW
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def lists(self, value=2.0):
        return [ok(answer(("Ring" if c == "UniqueAccessories" else f"U {c}", "Base", value, 40,
                           False))) for c in CATEGORIES]

    def ready(self, *responses, exchange=False, unique=True):
        app = rune_tests.RuneshapeAppTests.ready(self, False, RitualEye(unique=unique))
        app.settings.ritual_read = True
        app.pricing_league, app.league_problem = lambda: self.LEAGUE, lambda: ""
        self.exchange, self.asked_exchange = exchange, 0
        test = self

        class Cache:
            config, clock = CONFIG, staticmethod(lambda: test.wall)

            def needs_download(self, league):
                return test.exchange

            def table(self, league, category, on_wait=None):
                test.asked_exchange += test.exchange
                test.exchange = False
                return TABLE, False

            def cached_table(self, league):
                return TABLE

            def saved_hours(self, league):
                return iter(())
        app.price_cache, app.exchange_ids = lambda: Cache(), lambda: None
        self.web = FakeTransport(*responses)
        self.web.allowed = UNIQUE_PRICE_HOSTS
        prices = UniquePrices(Path(self.folder.name), self.web,
                              clock=lambda: self.wall, sleep=lambda s: None)
        check = app.runeshape()
        check.ritual = self.ritual = ritual.RitualPrices(check, FakeFiles(), prices)
        self.jobs, start = [], app.threads.start
        app.threads.start = lambda job, on_finished=None, *a: (
            self.jobs.append((job, on_finished)) or True)
        self.addCleanup(setattr, app.threads, "start", start)
        quotes = ({0: [quote(0.01)], 1: [quote(0.02)]}, {})
        self.enterContext(unittest.mock.patch.object(ritual, "price_rows",
                                                     lambda *a, **k: quotes))
        return app

    def run_job(self):
        """The download ends (its steps come as they do from the thread)."""
        [(job, ended)] = self.jobs
        self.jobs.clear()
        self.steps = []
        labels = self.ritual.labels
        self.ritual.updater.progress.connect(lambda *a: self.steps.append(
            (a, labels.isVisible() and labels.updating is not None)))
        job.run()
        self.qt.processEvents()          # its queued messages
        ended(job)

    def texts(self):
        labels = self.ritual.labels
        return ([p.value.text for p in labels.shown] if labels.isVisible()
                and labels.updating is None else None)

    def note(self):
        return self.ritual.labels.note

    def popup(self):
        labels = self.ritual.labels
        return labels.updating if labels.isVisible() else None

    def saved(self, age=0.0, value=1.0):
        """Prices that were saved `age` seconds ago."""
        web = FakeTransport(*self.lists(value))
        web.allowed = UNIQUE_PRICE_HOSTS
        UniquePrices(Path(self.folder.name), web, clock=lambda: self.wall - age,
                     sleep=lambda s: None).update(self.LEAGUE)

    def test_an_exchange_that_fails_is_asked_once_a_press(self):
        """1.0.16.23: the pop-up's download failed, and the prices asked again at once."""
        app = self.ready(exchange=True, unique=False)
        cache, asked = app.price_cache(), []

        def table(league, category, on_wait=None):
            asked.append(category)
            raise PriceError("currency-exchange: network error: offline")
        cache.table = table
        app.price_cache = lambda: cache
        self.press(app)
        self.assertIsNotNone(self.popup())
        self.run_job()
        self.assertEqual(len(asked), 1)
        self.assertEqual(self.note(), "Saved exchange prices: network error: offline.")
        self.assertIsNotNone(self.texts())
        app.runeshape().close()
        self.now += 5
        self.press(app)                       # the next press may ask again
        self.run_job()
        self.assertEqual(len(asked), 2)

    def test_an_older_exchange_hour_after_a_failure_isnt_asked_for_twice(self):
        """The usual failure: an older hour is saved, and the cache hands it out."""
        app = self.ready(exchange=True, unique=False)
        cache, asked = app.price_cache(), []
        cache.table = lambda *a, **k: asked.append(1) or (TABLE, True)
        app.price_cache = lambda: cache
        self.press(app)
        self.run_job()
        self.assertEqual(len(asked), 1)
        self.assertEqual(self.note(),
                         "Saved exchange prices: the latest hour couldn't be loaded.")
        self.assertIsNotNone(self.texts())

    def test_a_press_in_another_league_gets_its_own_prices(self):
        app = self.ready(*self.lists(), *self.lists(3.0))
        self.press(app)
        app.runeshape().close()
        self.now += 5
        app.pricing_league = lambda: "Standard"
        self.press(app)                       # the first league's download still runs
        self.assertIsNotNone(self.popup())
        self.run_job()
        self.assertIsNotNone(self.popup())    # not priced with the other league's
        self.run_job()
        self.assertIsNotNone(self.texts())
        self.assertEqual(len(self.web.requests), 2 * len(CATEGORIES))
        self.assertEqual({"Standard" in r[1] for r in self.web.requests[-6:]}, {True})
        self.assertEqual(self.jobs, [])

    def test_a_short_time_limit_doesnt_close_the_pop_up(self):
        app = self.ready(*self.lists())
        app.settings.runeshape_close_seconds = 5
        self.press(app)
        labels = self.ritual.labels
        self.assertGreater(labels._deadline - labels.clock(), ritual.WAIT_MS / 1000 + 1)
        self.run_job()
        self.assertLess(labels._deadline - labels.clock(), 5.1)

    def test_fresh_prices_come_at_once(self):
        self.saved(age=3000)
        app = self.ready()
        self.press(app)
        self.assertEqual(self.texts(), ["4 ex", "8 ex", "~1.0 div"])
        self.assertEqual((self.jobs, self.web.requests), ([], []))
        self.assertFalse(self.ritual._popup)
        self.assertFalse(self.ritual.timer.isActive())

    def test_fast(self):
        self.saved(age=4000)
        app = self.ready(*self.lists())
        self.press(app)
        self.assertEqual(self.popup(), ("Updating unique prices…", 0, 6))
        self.assertIsNone(self.texts())                       # no old price first
        self.run_job()
        self.assertEqual([a for a, _ in self.steps], [(0, 6), *((n, 6) for n in range(6))])
        self.assertTrue(all(up for _, up in self.steps))
        self.assertEqual(self.texts(), ["4 ex", "8 ex", "~2.0 div"])
        self.assertNotIn(" h old", self.note())
        self.assertFalse(self.ritual.timer.isActive())

    def test_first_use(self):
        app = self.ready(*self.lists())
        self.press(app)
        self.assertEqual(self.popup()[0], "Updating unique prices…")
        self.run_job()
        self.assertEqual(self.texts()[2], "~2.0 div")

    def test_first_use_that_fails(self):
        app = self.ready(HttpError("network error: offline"))
        self.press(app)
        self.run_job()
        self.assertEqual(self.texts(), ["4 ex", "8 ex", "no price"])
        self.assertIn("poe.ninja: no connection", self.note())
        self.assertIn("Asked again in 60 min", self.note())

    def test_slow(self):
        """5 seconds are over: the saved prices with their age and why; the new ones are kept
        for the next press and never replace what is being read."""
        self.saved(age=3 * 3600)
        app = self.ready(*self.lists())
        self.press(app)
        self.assertEqual(self.ritual.timer.interval(), 5000)
        self.assertTrue(self.ritual.timer.isActive())
        self.ritual.timer.timeout.emit()
        self.assertEqual(self.texts(), ["4 ex", "8 ex", "~1.0 div"])
        self.assertIn("poe.ninja, 3 h old", self.note())
        self.assertIn("poe.ninja took longer than 5 s: saved for the next press", self.note())
        note = self.note()
        self.run_job()
        self.assertEqual((self.texts()[2], self.note()), ("~1.0 div", note))
        self.now += 5
        self.press(app)
        self.assertEqual(self.texts()[2], "~2.0 div")         # the next press has them
        self.assertEqual((self.jobs, len(self.web.requests)), ([], 6))

    def test_failed(self):
        self.saved(age=3 * 3600)
        app = self.ready(*self.lists()[:2], HttpError("network error: offline"))
        self.press(app)
        self.run_job()
        self.assertEqual(self.texts()[2], "~1.0 div")
        self.assertIn("3 h old", self.note())
        self.assertIn("poe.ninja: no connection", self.note())
        self.now += 5
        self.press(app)                                       # not asked again for an hour
        self.assertEqual((self.jobs, len(self.web.requests)), ([], 3))
        self.assertEqual(self.texts()[2], "~1.0 div")

    def test_closed_halfway(self):
        app = self.ready(*self.lists())
        self.press(app)
        self.ritual.labels.press_seen()
        self.assertFalse(self.ritual.labels.isVisible())
        self.run_job()
        self.assertFalse(self.ritual.labels.isVisible())      # nothing comes afterwards
        self.assertFalse(self.ritual.timer.isActive())
        self.now += 5
        self.press(app)                                       # it was saved
        self.assertEqual(self.texts()[2], "~2.0 div")
        self.assertEqual((self.jobs, len(self.web.requests)), ([], 6))

    def test_the_key_pressed_twice(self):
        app = self.ready(*self.lists())
        self.press(app)
        self.now += 5
        self.press(app)
        self.assertEqual(len(self.jobs), 1)                   # one download
        self.assertEqual(self.popup(), ("Updating unique prices…", 0, 6))
        self.assertTrue(self.ritual.timer.isActive())
        self.run_job()
        self.assertEqual(self.texts()[2], "~2.0 div")
        self.assertEqual(len(self.web.requests), 6)

    def test_one_pop_up_for_both(self):
        app = self.ready(*self.lists(), exchange=True)
        self.press(app)
        self.assertEqual(self.popup(), ("Updating unique prices…", 0, 7))
        self.run_job()
        self.assertEqual([a for a, _ in self.steps][-1], (6, 7))
        self.assertEqual((self.asked_exchange, len(self.web.requests)), (1, 6))
        self.assertEqual(self.texts(), ["4 ex", "8 ex", "~2.0 div"])

    def test_no_unique_in_the_window_no_request_for_them(self):
        app = self.ready(unique=False)
        self.press(app)
        self.assertEqual((self.texts(), self.jobs), (["4 ex", "8 ex"], []))
        self.exchange = True
        self.now += 5
        self.press(app)
        self.assertEqual(self.popup(), ("Updating prices…", 0, 1))
        self.run_job()
        self.assertEqual(self.texts(), ["4 ex", "8 ex"])
        self.assertEqual(self.web.requests, [])

    def test_the_game_left_meanwhile(self):
        app = self.ready(*self.lists())
        self.press(app)
        self.backend.window = None
        self.run_job()
        # The app looks which window is in front every 250 ms, so prices that come just before
        # that look close with it: at most 1 s, however fast or slow this PC is.
        limit = time.monotonic() + 1.0
        while self.ritual.labels.isVisible() and time.monotonic() < limit:
            self.qt.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.ritual.labels.isVisible())


class OverlayTests(UiTestCase):
    """Where the tags and the list are."""
    SCREEN = QRectF(0, 0, 1920, 1080)

    def show(self, items, texts=None, screen=SCREEN, theme="gold", quotes=None):
        labels = ritual.RitualLabels(theme)
        self.addCleanup(labels.close_labels, "test")
        grid = QRectF(100, 50, 12 * 53, 10 * 53)
        placed = ritual.GridPlace(grid, tuple(QRectF(*i.box) for i in items), 53.0, screen)
        quotes = quotes or {i: [quote(0.01)] for i in range(len(items))}
        priced = price(items, quotes, guess=estimates(Ring=(1.0, 1.0, 40)))
        for p, text in zip(priced, texts or ()):
            p.value.text = text
        labels.show_items(placed, priced, "~ estimate. poe.ninja")
        return labels, QPointF(labels.pos())

    @staticmethod
    def notes(labels):
        return " ".join(t for _, t in labels._notes)

    def test_the_deferral_marker_and_the_number_stay_free(self):
        for w, h in ((1, 1), (2, 3)):
            one = item("Omen", deferred=True, numbered=True, stack=1, w=w, h=h)
            for text in ("4 ex", "12.5 div", "~1.0–3.0 div"):
                labels, origin = self.show([one], [text])
                [(tag, _)] = labels._tags
                tag = tag.translated(origin)
                x, y, bw, bh = one.box
                with self.subTest(size=(w, h), text=text):
                    self.assertTrue(QRectF(x, y, bw, bh).contains(tag))
                    self.assertFalse(tag.intersects(QRectF(x + bw - 23, y + bh - 23, 23, 23)))
                    self.assertGreaterEqual(tag.top(), y + 15)      # the stack number

    def test_a_long_range_is_cut_to_its_low_end_on_a_small_item(self):
        [p] = price([item("A", "B", stack=1)], {0: [quote(0.0025), quote(3.0)]})
        self.assertEqual(p.value.text, "1 ex – 3.0 div")
        labels, _ = self.show([item("A", stack=1)])
        [text] = labels._tag(QRectF(0, 0, 53, 53), p, labels._tag_font())[1]
        self.assertIn(text, ("1 ex+", "1ex+"))
        [p] = price([item("A", "B", stack=1)], {0: [quote(0.001), quote(3.0)]})
        [text] = labels._tag(QRectF(0, 0, 53, 53), p, labels._tag_font())[1]
        self.assertIn(text, ("≤3.0 div", "≤3.0div"))      # never "<1", which could be anything

    def test_an_unread_stack_says_each_on_the_item(self):
        for deferred in (False, True):
            one = item("Omen", numbered=True, deferred=deferred)
            labels, origin = self.show([one])
            [(tag, texts)] = labels._tags
            tag, (x, y, w, h) = tag.translated(origin), one.box
            self.assertTrue(texts == ("4 ex", "each") or texts[0].endswith("ea."), texts)
            self.assertTrue(QRectF(x, y, w, h).contains(tag))
            self.assertGreaterEqual(tag.top(), y + 15)
            self.assertEqual([r[3] for r in labels._rows], ["4 ex each"])

    def test_no_price_and_not_recognised_are_not_the_same(self):
        labels, _ = self.show([item("Omen of A"), item("Omen of B", col=2), item(col=4)],
                              quotes={1: [quote(0.01)]})
        self.assertEqual([t.replace(" ", "") for _, (t,) in labels._tags], ["–", "4ex", "?"])
        self.assertEqual([r[2:] for r in labels._rows],
                         [("Omen of B", "4 ex"), ("Omen of A", "no price"),
                          ("1 not recognised", "?")])
        self.assertIn(ritual.NEW_ITEM, self.notes(labels))
        labels, _ = self.show([item("Omen of A")])
        self.assertNotIn(ritual.NEW_ITEM, self.notes(labels))

    def test_mostly_unknown_is_one_clear_line(self):
        labels, _ = self.show([item(col=c) for c in range(8)] + [item("Omen", col=9)])
        self.assertEqual([r[2] for r in labels._rows], ["Omen"])
        self.assertIn("8 of 9 items weren't recognised", self.notes(labels))
        self.assertFalse(labels.grab().isNull())
        labels, _ = self.show([item(col=c) for c in range(3)] + [item("Omen", col=9)])
        self.assertNotIn("weren't recognised", self.notes(labels))

    def test_every_price_is_readable_in_every_theme(self):
        for theme in themes.THEMES:
            labels, _ = self.show([item("Omen")], theme=theme)
            back = labels.theme.panel_fill
            for colour in (GOOD, WARN, BAD):
                p = rv.Priced(item("Omen"), rv.RowValue(1.0, colour=colour))
                full = labels.price_colour(p)
                p.small = True
                faint = labels.price_colour(p)
                with self.subTest(theme=theme, colour=colour):
                    self.assertNotEqual(full.name(), faint.name())
                    self.assertLess(abs(full.hslHue() - faint.hslHue()), 12)
                    for shade in (full, faint):    # also the dark text on a divine pill
                        self.assertGreaterEqual(themes.contrast(shade.name(), back), 4.5)

    def test_the_pop_up(self):
        labels, _ = self.show([item("Omen")])
        labels.close_labels("test")
        labels.show_update(labels.placement, "Updating unique prices…", 3, 7)
        self.assertEqual(labels._update_text(), "Updating unique prices… 3 of 7")
        self.assertEqual((labels._tags, labels._rows), ([], []))
        self.assertFalse(labels.grab().isNull())
        size = labels.size()
        labels.show_update(labels.placement, "Updating unique prices…", 7, 7)
        self.assertEqual(labels.size(), size)                 # it doesn't jump
        self.assertTrue(labels.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(labels.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))

    def test_the_list_is_beside_the_grid_or_on_its_empty_side(self):
        items = [item("Omen"), item(col=2), item(col=3)]
        labels, origin = self.show(items)
        box = labels._list.translated(origin)
        self.assertGreater(box.left(), 100 + 12 * 53)
        self.assertEqual([r[2] for r in labels._rows], ["Omen", "2 not recognised"])
        labels, origin = self.show(items, screen=QRectF(0, 0, 800, 600))
        self.assertLessEqual(labels._list.translated(origin).right(), 800)

    def test_it_draws(self):
        labels, _ = self.show([item("Omen", greyed=True), item(), item("Ring", kind="unique")])
        self.assertFalse(labels.grab().isNull())


if __name__ == "__main__":
    unittest.main()
