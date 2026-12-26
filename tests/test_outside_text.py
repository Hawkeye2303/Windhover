"""Text from outside (a listing's or an item's name, a new name from the wiki, an error's own
words) is never read as HTML (1.0.15.3, review finding A): every label is ui/widgets.py
`Label`, plain unless it asks for formatting. Read as HTML, a name such as HOSTILE made Qt
open a picture on another PC. Made-up names and an address nobody has; nothing is loaded."""
import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

import tests  # noqa: F401
from tests.test_ui import QApplication, UiTestCase, item_text
from tests.test_upgrade_panel import PanelBase, Transport, search_answer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SRC = Path(__file__).resolve().parents[1] / "src" / "windhover"
HOSTILE = '<img src="file://203.0.113.7/s/x.png">'


def read_as_html(root) -> list[str]:
    """Every label under `root` (itself included) whose text or tooltip would load HOSTILE."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import Qt as Gui
    from PySide6.QtWidgets import QLabel, QWidget
    out = []
    for w in [root, *root.findChildren(QWidget)]:
        if isinstance(w, QLabel) and "<img" in w.text() and (
                w.textFormat() == Qt.TextFormat.RichText
                or w.textFormat() == Qt.TextFormat.AutoText and Gui.mightBeRichText(w.text())):
            out.append(f"{type(w).__name__} text: {w.text()}")
        if "<img" in w.toolTip() and Gui.mightBeRichText(w.toolTip()):
            out.append(f"{type(w).__name__} tooltip: {w.toolTip()}")
    return out


def shows(root, words: str) -> bool:
    from PySide6.QtWidgets import QLabel
    return any(words in w.text() for w in [root, *root.findChildren(QLabel)]
               if isinstance(w, QLabel))


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class PlainByDefaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_the_shared_labels(self):
        from windhover.ui import build_panel, kit
        for label in (kit.text(HOSTILE), kit.Wrapped(HOSTILE), kit.Elided(HOSTILE),
                      build_panel.NameBaseLabel(HOSTILE), kit.text("x", tip=HOSTILE)):
            with self.subTest(type(label).__name__):
                self.assertEqual(read_as_html(label), [])

    def test_a_label_that_asks_for_formatting_keeps_it(self):
        from PySide6.QtCore import Qt
        from windhover.ui import kit
        self.assertEqual(kit.Link("Open").textFormat(), Qt.TextFormat.RichText)
        self.assertEqual(kit.LinkText("a <b>b</b>").textFormat(), Qt.TextFormat.RichText)

    def test_an_ordinary_tooltip_stays_as_it_is(self):
        from windhover.ui import kit
        self.assertEqual(kit.text("x", tip="Min 5 < max 9\nTwo lines").toolTip(),
                         "Min 5 < max 9\nTwo lines")

    def test_a_row_of_the_browser_tab(self):
        from windhover.ui.browser_list import BrowserRow
        listing = SimpleNamespace(item_name=HOSTILE, item_type="Amethyst Ring", seller="",
                                  item=None)
        row = BrowserRow(SimpleNamespace(listing=listing, value="", price=HOSTILE,
                                         in_person=False, age="1 h"),
                         "Standard", SimpleNamespace(app=None))
        self.assertTrue(shows(row, HOSTILE))
        self.assertEqual(read_as_html(row), [])

    def test_no_bare_label_in_the_source(self):
        bare = [f"{p.relative_to(SRC)}: {m.group(0)}" for p in SRC.rglob("*.py")
                if p.name != "widgets.py"
                for m in re.finditer(r"(?<![\w.])QLabel\(|class \w+\([^)]*\bQLabel\)",
                                     p.read_text(encoding="utf-8"))]
        self.assertEqual(bare, [])


class HostileListings(Transport):
    """The fake trade site, each listing's name HOSTILE."""

    def send(self, method, url, headers, body):
        import json
        answer = super().send(method, url, headers, body)
        if "/api/trade2/fetch/" not in url:
            return answer
        from tests.pricing_fakes import ok
        data = json.loads(answer.body)
        for entry in data["result"]:
            entry["item"]["name"] = HOSTILE
        return ok(data)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class FindUpgradesTests(PanelBase):
    @tests.needs_regex_data
    def test_a_listing_name(self):
        app, panel = self.open(transport=HostileListings(self._ok(search_answer(3, 3))))
        self.ranked(app, panel)
        panel.search_button.click()
        self.compared(app, panel)
        self.assertTrue(shows(panel, "203.0.113.7"))
        self.assertEqual(read_as_html(app.main_window), [])


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class AppTests(UiTestCase):
    def test_the_names_updates_words_in_settings(self):
        app = self.make_app()
        app.open_main_window()
        page = app.main_window.settings_page
        rows = [w for w in page.findChildren(object) if type(w).__name__ == "_UpdateRow"]
        self.assertTrue(rows)
        for row in rows:
            row._message(f"1 new name ({HOSTILE}), 772 in all.", True)
            self.assertIn(HOSTILE, row.message.text())
        self.assertEqual(read_as_html(page), [])

    def test_the_price_windows_title_and_names_line(self):
        app = self.make_app()
        app.show_price_check(item_text("rare_ring").replace("Plague Whorl", HOSTILE))
        window = app.price_window
        self.assertTrue(shows(window, HOSTILE))
        self.assertEqual(read_as_html(window), [])
        window.names_text, window.names_ok = HOSTILE, False
        self.assertEqual(read_as_html(window._names_hint()), [])
