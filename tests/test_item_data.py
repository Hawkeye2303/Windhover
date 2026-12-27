"""Settings → "Update item data" (ritual/item_data.py): two lists and the new pictures, made into
fingerprints and put on top of the shipped set; what arrives is untrusted, and an error or Cancel
leaves everything as it was. Made-up pictures and fake replies only."""
import base64
import json
import random
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import tests

try:
    from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed") from None

from tests.test_first_setup import _wait_for
from tests.test_ui import UiTestCase
from windhover.item_grid import fingerprints as fp
from windhover.item_grid.pictures import BadPicture, read_picture
from windhover.pricing.http import NAME_SOURCE_HOSTS, HttpError, HttpResponse, project_agent
from windhover.pricing.names_update import REPOE_UNIQUES_URL, picture_url
from windhover.ritual.item_data import (PAUSE_S, ItemData, ItemDataUpdate, UpdateCancelled,
                                        UpdateError, key_of, merged)

UNIQUES = [f"Ring {i}" for i in range(6)]
OMENS = [f"Omen of {i}" for i in range(6)]


def art(name: str) -> str:
    return f"Art/2DItems/{name.replace(' ', '')}.dds"


def picture(seed: str, w=1, h=1, extra="") -> bytes:
    """A made-up item picture; `extra`: another one's with a small spot more."""
    image = QImage(104 * w + 4, 104 * h + 4, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter, dice = QPainter(image), random.Random(seed)
    painter.setPen(Qt.PenStyle.NoPen)
    for _ in range(26 * w * h):
        painter.setBrush(QColor(*(dice.randrange(20, 250) for _ in range(3))))
        r = dice.uniform(5, 13)
        painter.drawEllipse(QPointF(dice.uniform(14, 104 * w - 10),
                                    dice.uniform(14, 104 * h - 10)), r, r)
    if extra:
        painter.setBrush(QColor(200, 200, 200, 120))
        painter.drawEllipse(QRectF(50, 50, 4, 4))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def print_of(name: str, kind: str):
    (shape, *colours) = read_picture(picture(name))
    return fp.make(key_of(art(name)), *shape, shape, [{"name": name, "kind": kind}], *colours)


PRINTS = [print_of(n, "unique") for n in UNIQUES] + [print_of(n, "exchange") for n in OMENS]


class Web:
    """The two lists and the pictures; counts what is asked."""

    def __init__(self, uniques=UNIQUES, omens=OMENS):
        self.arts = {n: art(n) for n in (*uniques, *omens)}
        self.uniques, self.omens = list(uniques), list(omens)
        self.pictures = {n: picture(n) for n in self.arts if n not in UNIQUES + OMENS}
        self.asked, self.answers = [], {}
        self.static_answer = None

    def static(self):
        self.asked.append("static")
        if isinstance(self.static_answer, Exception):
            raise self.static_answer
        if self.static_answer is not None:
            return self.static_answer
        return {"result": [{"id": "Ritual", "label": "Omens", "entries": [
            {"id": n, "text": n, "image": self.link(n)} for n in self.omens]}]}

    def link(self, name):
        what = [25, 14, {"f": self.arts[name].removeprefix("Art/")[:-4], "w": 1, "h": 1}]
        code = base64.urlsafe_b64encode(json.dumps(what).encode()).decode().rstrip("=")
        return f"/gen/image/{code}/abc123/x.png"

    def send(self, method, url, headers, body):
        self.asked.append(url)
        assert (method, body) == ("GET", None) and headers["User-Agent"] == project_agent()
        assert set(headers) == {"User-Agent", "Accept"}
        if url in self.answers:
            answer = self.answers[url]
            if isinstance(answer, Exception):
                raise answer
            return answer
        if url == REPOE_UNIQUES_URL:
            return HttpResponse(200, {}, json.dumps({
                str(i): {"name": n, "visual_identity": {"dds_file": self.arts[n]}}
                for i, n in enumerate(self.uniques)}).encode())
        for name, path in self.arts.items():
            if url == picture_url(path) and name in self.pictures:
                return HttpResponse(200, {"content-type": "image/png"}, self.pictures[name])
        return HttpResponse(404, {}, b"")


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.own = self.folder / "userdata" / "item_data.json"
        self.slept = []

    def shipped(self, without=(), prints=PRINTS, name="shipped.json") -> ItemData:
        path = self.folder / name
        fp.Library([p for p in prints if not set(p.names) & set(without)]).save(path)
        return ItemData(self.own, path)

    def run_update(self, data, web, **how):
        update = ItemDataUpdate(data, web.static, web, clock=lambda: 1_800_000_000.0,
                                sleep=self.slept.append,
                                variants=how.pop("variants", None))
        return update.run(**how)

    def fails(self, data, web, error=UpdateError, **how) -> str:
        """It fails, and nothing has changed."""
        before = self.own.read_bytes() if self.own.exists() else None
        names = {n for p in data.library().prints for n in p.names}
        with self.assertRaises(error) as raised:
            self.run_update(data, web, **how)
        self.assertEqual(self.own.read_bytes() if self.own.exists() else None, before)
        self.assertEqual({n for p in data.library().prints for n in p.names}, names)
        self.assertEqual(list(self.folder.rglob("*.tmp")), [])
        return str(raised.exception)


class UpdateTests(Case):
    def test_items_taken_out_come_back(self):
        gone = ("Ring 0", "Ring 3", "Ring 5", "Omen of 1", "Omen of 4")
        data, web, seen = self.shipped(gone), Web(), []
        web.pictures = {n: picture(n) for n in gone}
        self.assertEqual(len(data.library().prints), 7)
        result = self.run_update(data, web, report=lambda part, text: seen.append((part, text)))
        self.assertEqual(result.summary(), "3 new uniques, 2 new omens.")
        self.assertEqual((result.requests, len(web.asked)), (7, 7))       # 2 lists, 5 pictures
        self.assertEqual(self.slept, [PAUSE_S] * 4)
        self.assertEqual({p.key: (p.names, p.pattern, p.colours) for p in data.library().prints},
                         {p.key: (p.names, p.pattern, p.colours) for p in PRINTS})
        self.assertEqual([p for p, _ in seen], sorted(p for p, _ in seen))
        self.assertIn("Picture 5 of 5…", [t for _, t in seen])
        total, new, when = data.state()
        self.assertEqual((total, new, when.year), (12, 5, 2027))
        self.assertEqual(sorted(p.name for p in self.folder.rglob("*") if p.is_file()),
                         ["item_data.json", "shipped.json"])               # no picture kept
        # again: nothing is downloaded twice
        web.asked.clear()
        self.assertEqual(self.run_update(data, web).summary(), "Nothing new.")
        self.assertEqual(len(web.asked), 2)
        self.assertEqual(len(data.library().prints), 12)

    def test_only_the_known_sources(self):
        web = Web(uniques=[*UNIQUES, "Ring new"])
        self.run_update(self.shipped(), web)
        for url in web.asked[1:]:
            self.assertTrue(url.startswith("https://repoe-fork.github.io/"), url)
        from windhover.pricing.names_update import item_data_transport
        self.assertLessEqual(item_data_transport().allowed, NAME_SOURCE_HOSTS)
        self.assertIsNotNone(item_data_transport().max_bytes)

    def test_a_new_item_without_a_picture(self):
        web = Web(uniques=[*UNIQUES, "Ring new"], omens=[*OMENS, "Omen of new"])
        del web.pictures["Ring new"]
        data = self.shipped()
        result = self.run_update(data, web)
        self.assertEqual(result.summary(), "1 new omen, 1 has no picture yet.")
        self.assertEqual(result.missing, ["Ring new"])
        web.pictures["Ring new"] = picture("Ring new")          # it is asked for again
        self.assertEqual(self.run_update(data, web).summary(), "1 new unique.")
        self.assertEqual(data.state()[1], 2)

    def test_a_broken_picture_is_left_out(self):
        good = picture("Ring new")
        for bad in (b"", b"<html>", good[:200], good[:60] + b"\0" * 400, b"GIF89a" + good,
                    picture("x", 9, 9), b"\x89PNG\r\n\x1a\n" + b"x" * 3_000_000):
            with self.subTest(len(bad)):
                web = Web(uniques=[*UNIQUES, "Ring new"], omens=[*OMENS, "Omen of new"])
                web.pictures["Ring new"] = bad
                self.own.unlink(missing_ok=True)
                data = self.shipped()
                result = self.run_update(data, web)
                self.assertEqual(result.summary(),
                                 "1 new omen, 1 has a picture that can't be used.")
                self.assertNotIn("Ring new", {n for p in data.library().prints for n in p.names})

    def test_an_item_with_another_picture_now(self):
        web = Web()
        web.arts["Ring 2"] = "Art/2DItems/Ring2b.dds"
        web.pictures["Ring 2"] = picture("Ring 2 redrawn")
        data = self.shipped()
        self.assertEqual(self.run_update(data, web).summary(),
                         "Nothing new, 1 has a new picture.")
        self.assertEqual([p.key for p in data.library().prints if "Ring 2" in p.names],
                         ["Ring2", "Ring2b"])            # the old one still counts

    def test_no_internet(self):
        web = Web(uniques=[*UNIQUES, "Ring new"])
        data = self.shipped()
        web.static_answer = HttpError("network error: offline")
        self.assertIn("offline", self.fails(data, web))
        self.assertEqual(len(web.asked), 1)
        web.static_answer = None
        web.answers = {REPOE_UNIQUES_URL: HttpError("network error: offline")}
        self.assertIn("offline", self.fails(data, web))
        web.answers = {picture_url(art("Ring new")): HttpError("network error: offline")}
        self.assertIn("offline", self.fails(data, web))

    def test_the_source_asks_to_stop(self):
        web = Web(uniques=[*UNIQUES, "Ring new", "Ring newer"])
        for status in (403, 429, 503):
            web.asked.clear()
            web.answers = {picture_url(art("Ring new")): HttpResponse(status, {}, b"")}
            self.assertIn(f"HTTP {status}", self.fails(self.shipped(), web))
            self.assertEqual(len(web.asked), 3)          # no other picture

    def test_cancel_halfway(self):
        web = Web(uniques=[*UNIQUES, *(f"Ring new {i}" for i in range(4))])
        self.fails(self.shipped(), web, UpdateCancelled, cancelled=lambda: len(web.asked) >= 4)
        self.assertEqual(len(web.asked), 4)
        self.fails(self.shipped(), web, UpdateCancelled, cancelled=lambda: True)

    def test_another_format(self):
        data = self.shipped()
        for bad in ({}, [], {"result": 5}, {"result": [{"id": "x"}]}, {"result": []},
                    {"result": [{"id": "x", "entries": [None]}]},
                    {"result": [{"id": "x", "entries": [{"id": "a", "text": 5, "image": []}]}]}):
            with self.subTest(bad):
                web = Web(uniques=[*UNIQUES, "Ring new"])
                web.static_answer = bad
                self.assertIn("the trade site's list", self.fails(data, web))
        for body in (b"", b"<html>", b"[]", b"{}", b"5", b'{"a": 5}', b"[" * 100_000):
            with self.subTest(body[:9]):
                web = Web(uniques=[*UNIQUES, "Ring new"])
                web.answers = {REPOE_UNIQUES_URL: HttpResponse(200, {}, body)}
                self.assertIn("the list of uniques", self.fails(data, web))

    def test_odd_names_and_paths_are_never_asked_for(self):
        web = Web(uniques=[*UNIQUES, "Up", "Else", "N" * 300, "Line\nbreak"])
        web.arts |= {"Up": "Art/2DItems/../../x.dds", "Else": "https://elsewhere/x.dds"}
        result = self.run_update(self.shipped(), web)
        self.assertEqual(result.summary(), "Nothing new.")
        self.assertEqual(len(web.asked), 2)

    def test_variants_of_a_unique_from_the_saved_prices(self):
        web = Web()
        web.arts["b"] = "Art/2DItems/Ring1b.dds"
        web.pictures["b"] = picture("Ring 1 b")
        data = self.shipped()
        self.run_update(data, web, variants={"Art/2DItems/Ring1b.dds": ((1, 1), ("Ring 1",))})
        self.assertIn("Ring1b", [p.key for p in data.library().prints if "Ring 1" in p.names])


class LookalikeTests(Case):
    def test_the_same_picture_twice_is_shared(self):
        """A new item that looks exactly like a known one: both names, so a price range."""
        web = Web(omens=[*OMENS, "Omen of twin"])
        web.pictures["Omen of twin"] = picture("Omen of 2")
        data = self.shipped()
        result = self.run_update(data, web)
        self.assertEqual(result.alike, ["Omen of twin"])
        self.assertIn("price range", result.summary())
        both = [sorted(p.names) for p in data.library().prints
                if set(p.names) & {"Omen of 2", "Omen of twin"}]
        self.assertEqual(both, [["Omen of 2", "Omen of twin"]] * 2)

    def test_nearly_the_same_is_named_and_kept_apart(self):
        web = Web(omens=[*OMENS, "Omen of near"])
        web.pictures["Omen of near"] = picture("Omen of 2", extra="spot")
        data = self.shipped()
        result = self.run_update(data, web)
        self.assertEqual(result.alike, ["Omen of near"])
        # both are known to the reader: it says which one it is, or "?"
        for name, made in (("Omen of 2", picture("Omen of 2")),
                           ("Omen of near", web.pictures["Omen of near"])):
            from tests.test_item_grid import Screen
            screen = Screen()
            screen.draw(read_picture(made)[1:], 3, 2)
            [item] = screen.reader(data.library().prints).items()
            self.assertIn(item.names, ([], [name], ["Omen of 2", "Omen of near"]))


class StoreTests(Case):
    def added(self, name="Ring new"):
        data = self.shipped()
        self.run_update(data, Web(uniques=[*UNIQUES, name]))
        return data

    @staticmethod
    def names(data):
        return {n for p in data.library().prints for n in p.names}

    def test_a_newer_shipped_set_keeps_what_was_added(self):
        self.added()
        newer = self.shipped(prints=[*PRINTS, print_of("Omen of next", "exchange")], name="b.json")
        self.assertLessEqual({"Ring new", "Omen of next", *UNIQUES, *OMENS}, self.names(newer))
        # and one that has the item by now doesn't have it twice
        newest = self.shipped(prints=[*PRINTS, print_of("Ring new", "unique")], name="c.json")
        self.assertEqual(len(newest.library().prints), 13)

    def test_the_way_back(self):
        data = self.added()
        self.assertIn("Ring new", self.names(data))
        data.use_shipped()
        self.assertEqual(self.names(data), {*UNIQUES, *OMENS})
        self.assertEqual(data.state(), (12, 0, None))
        data.use_shipped()                                     # twice does no harm

    def test_a_damaged_file_is_not_used(self):
        data = self.added()
        good = self.own.read_text(encoding="utf-8")
        whole = json.loads(good)
        for text in ("", "[]", "{}", good[:-40], json.dumps({**whole, "patterns": "abc"}),
                     json.dumps({**whole, "items": [{**whole["items"][0], "size": [9, 9]}]}),
                     json.dumps({**whole, "items": [{**whole["items"][0], "items": []}]})):
            self.own.write_text(text, encoding="utf-8")
            data = ItemData(self.own, data.shipped)
            self.assertEqual(self.names(data), {*UNIQUES, *OMENS}, text[:40])
            self.assertIn("they aren't used", data.problem)

    def test_an_omens_picture_never_becomes_a_uniques(self):
        omen = PRINTS[-1]
        ring = fp.Fingerprint(omen.key, 1, 1, (1, 1), omen.levels,
                              [{"name": "Ring x", "kind": "unique"}], omen.pattern, omen.colours)
        out = merged(fp.Library(PRINTS), fp.Library([ring]))
        self.assertEqual(out.prints[-1].names, omen.names)

    def test_a_picture_must_be_one(self):
        with self.assertRaises(BadPicture):
            read_picture(b"")
        empty = QImage(108, 108, QImage.Format.Format_ARGB32)
        empty.fill(Qt.GlobalColor.transparent)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        empty.save(buffer, "PNG")
        with self.assertRaises(BadPicture):
            read_picture(bytes(buffer.data()))


class SettingsTests(UiTestCase):
    """The row in Settings → Game data, with the real worker thread and a fake web."""

    def ready(self, web, without=()):
        folder = self.settings_path.parent
        fp.Library([p for p in PRINTS if not set(p.names) & set(without)]).save(
            folder / "shipped.json")
        app = self.make_app()
        app.settings.trade_contact = "someone@example.com"
        app._item_data = ItemData(folder / "item_data.json", folder / "shipped.json")
        app._item_data_transport = web
        app.trade_client = lambda: SimpleNamespace(
            download_data=lambda what, by="": web.static())
        app.open_main_window()
        app.main_window.show_page("Settings")
        return app, app.main_window.settings_page

    def finish(self, app):
        _wait_for(lambda: not app.item_data_task.running, 20)

    def test_the_button(self):
        web = Web(uniques=[*UNIQUES, "Ring new"])
        app, page = self.ready(web, ("Omen of 1",))
        web.pictures["Omen of 1"] = picture("Omen of 1")
        self.assertEqual(page.item_data_state.text(), "11 items ready.")
        self.assertTrue(page.item_data_shipped.isHidden())
        self.assertIsNone(app.start_item_data_update())
        self.assertIn("already running", app.start_item_data_update())     # one at a time
        until = time.monotonic() + 10
        while app._item_data_asks and time.monotonic() < until:
            time.sleep(0.01)
        self.assertEqual(app.trade_busy_reason(), "")     # only the pictures are left: Search works
        app._item_data_asks = True
        self.assertIn("item data update is running", app.trade_busy_reason())
        self.finish(app)
        self.assertEqual((app.item_data_task.ok, app.item_data_task.text),
                         (True, "1 new unique, 1 new omen."))
        self.assertTrue(page.item_data_state.text().startswith(
            "13 items ready, 2 new. Last updated "), page.item_data_state.text())
        self.assertEqual(len(app.item_data().library().prints), 13)      # and they are used
        self.assertFalse(page.item_data_shipped.isHidden())
        self.assertTrue(page.item_data_shipped.isEnabled())
        self.assertIn("1 new omen", page.item_data_update.message.text())
        page.item_data_shipped.click()                           # the user's test, 2026-12-27:
        self.assertEqual(page.item_data_state.text(), "New items removed. 11 items ready.")
        self.assertEqual(page.item_data_update.message.text(), "")   # no "1 new …" left there
        self.assertTrue(page.item_data_shipped.isHidden())
        self.assertEqual(len(app.item_data().library().prints), 11)
        self.assertIsNone(app.start_item_data_update())
        self.finish(app)
        self.assertTrue(page.item_data_state.text().startswith("13 items ready, 2 new."))

    def test_cancel_and_an_error(self):
        web = Web(uniques=[*UNIQUES, *(f"Ring new {i}" for i in range(5))])
        app, page = self.ready(web)
        send = web.send

        def slow(*request):
            if len(web.asked) == 3:                     # Cancel comes during a picture
                app.item_data_task.job.cancel()
            return send(*request)
        web.send = slow
        app.start_item_data_update()
        self.finish(app)
        self.assertEqual(app.item_data_task.text, "Cancelled. The item data wasn't changed.")
        self.assertEqual(len(web.asked), 4)
        web.send, web.static_answer = send, HttpError("network error: offline")
        app.start_item_data_update()
        self.finish(app)
        self.assertFalse(app.item_data_task.ok)
        self.assertIn("offline", app.item_data_task.text)
        self.assertEqual(page.item_data_state.text(), "12 items ready.")
        self.assertFalse(app.item_data().own.exists())


assert tests   # src/ is on the path
if __name__ == "__main__":
    unittest.main()
