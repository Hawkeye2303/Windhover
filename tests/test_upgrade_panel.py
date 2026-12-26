"""The Build page's "Find upgrades" panel (v0.47.0) with the fake PoB worker and a fake trade
site: opening it, changing filters, editing the goal and sorting send nothing; Search sends
one search and one fetch; "Load 10 more" one fetch per click, until the end; the listings
are compared with the build by themselves (locally), a new search drops the old
comparisons; the runes and quality switches reach PoB and mark the result; no build, an
empty slot and an empty result say so calmly."""
import os
import time
import json
import unittest

import tests  # noqa: F401
from tests.test_pob_window import PobWindowBase
from tests.test_ui import QApplication, RoutingTransport, _wait_for

BASES = '''itemBases["Sirenscale Gloves"] = {
	type = "Gloves",
	subType = "Energy Shield",
	armour = { EnergyShield = 54, },
	req = { level = 80, int = 101, },
}
itemBases["Amethyst Ring"] = {
	type = "Ring",
	req = { level = 1, },
}
itemBases["Ruby Ring"] = {
	type = "Ring",
	req = { level = 1, },
}
itemBases["Hunting Spear"] = {
	type = "Spear",
	req = { level = 1, },
}
'''


def search_answer(n=12, total=40):
    return {"id": "AbCdEf123", "result": [f"{i:064x}" for i in range(1, n + 1)],
            "total": total}


def fetch_answer(ids, amount=1.0):
    from tests.pricing_fakes import fixture
    base = fixture("trade_fetch.json")["result"][0]
    out = []
    for i, ident in enumerate(ids):
        entry = json.loads(json.dumps(base))
        entry["id"] = ident
        entry["listing"]["price"] = {"type": "~b/o", "amount": amount + i, "currency": "divine"}
        out.append(entry)
    return {"result": out}


class Transport(RoutingTransport):
    """Answers each fetch with the ids it asked for."""

    def __init__(self, search, pseudo=None):
        super().__init__(search=search, fetch=None, digest=None)
        self.bodies = []
        self.pseudo = pseudo
        """Best mix: each fetched item's pseudoMods (the site's "Sum: …" line)."""

    def send(self, method, url, headers, body):
        from windhover.pricing.http import ALLOWED_HOSTS, check_request
        from tests.pricing_fakes import ok
        check_request(url, headers, ALLOWED_HOSTS)
        self.requests.append(url)
        self.bodies.append(json.loads(body) if body else None)
        if "/api/trade2/search/" in url:
            return self.answers["/api/trade2/search/"]
        if "/api/trade2/fetch/" in url:
            ids = url.split("/fetch/")[1].split("?")[0].split(",")
            answer = fetch_answer(ids)
            if self.pseudo is not None:
                for i, entry in enumerate(answer["result"]):
                    entry["item"]["pseudoMods"] = [f"Sum: {self.pseudo - i * 10}"]
            return ok(answer)
        if "currency-exchange" in url:
            return ok({"next_change_id": 0, "markets": []})
        raise AssertionError(f"unexpected request: {url}")


class HeldTransport(Transport):
    """A trade site that answers only while `open` is set."""

    def __init__(self, *args):
        import threading
        super().__init__(*args)
        self.open = threading.Event()
        self.open.set()

    def send(self, method, url, headers, body):
        self.open.wait(30)
        return super().send(method, url, headers, body)


class PanelBase(PobWindowBase):
    """Opening the panel with the fake PoB worker and a fake trade site, and waiting."""

    def setUp(self):
        super().setUp()
        bases = self.folder / "Data" / "Bases"
        bases.mkdir(parents=True)
        (bases / "test.lua").write_text(BASES, encoding="utf-8")

    def open(self, mode="build", build=True, transport=None, slot="Ring 2"):
        import shutil
        from windhover.config.settings import Settings
        trade_data = self.settings_path.parent / "trade_data"
        trade_data.mkdir(exist_ok=True)
        shutil.copy(tests.FIXTURES / "pricing" / "trade_stats_subset.json",
                    trade_data / "stats.json")
        s = Settings.load(self.settings_path)
        s.trade_contact = "someone@example.com"
        if getattr(self, "main_theme", None):   # the default is Gold since 1.0.0
            s.theme_main = self.main_theme
        s.save(self.settings_path)
        app = self.make(mode, build)
        self.transport = transport or Transport(self._ok(search_answer()))
        app._http = self.transport
        app.open_main_window()
        page = app.main_window.build_page
        app.main_window.show_page("Build")
        page.open_upgrades(slot)
        return app, page.upgrade_panel()

    @staticmethod
    def _ok(data):
        from tests.pricing_fakes import ok
        return ok(data)

    def settle(self, app, panel, until):
        def done():
            for job in list(app._jobs):
                job.wait(50)
            return until()
        _wait_for(done, 60)   # ends when done; a busy laptop took over 20 s
        self.qt.processEvents()

    def ranked(self, app, panel):
        self.settle(app, panel, lambda: bool(panel.stat_results) and app._pob_job is None)

    def compared(self, app, panel):
        # the search's answer first (Search is off while one is out): after a second
        # search the listings of the one before are already compared, and the next click
        # came while this search was still out (one search was lost, by timing)
        self.settle(app, panel, lambda: panel.search_button.isEnabled()
                    and panel.check is not None and panel.listings and all(
            r.measure is not None or r.problem for r in panel.listings)
            and app._pob_job is None and not app._pob_tasks)



@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class UpgradePanelTests(PanelBase):
    # ---- opening ----

    @tests.needs_regex_data
    def test_opening_ranks_the_slots_stats_and_sends_nothing(self):
        app, panel = self.open()
        self.assertTrue(panel.isVisible())
        self.ranked(app, panel)
        self.assertEqual(self.transport.requests, [])
        self.assertEqual(panel.target.slot, "Ring 2")
        self.assertEqual(panel.target.category, "accessory.ring")
        texts = [r.candidate.text for r in panel.stat_results]
        self.assertTrue(texts)
        ticked = [k for k, on in panel.ticks.items() if on]
        self.assertTrue(ticked)
        # the fake's numbers: Fire Resistance covers the missing 5 % (2 per point)
        fire = next(r for r in panel.stat_results if "Fire Resistance" in r.candidate.text)
        self.assertEqual(fire.need, 10.0)
        self.assertEqual(panel.stat_results[0].candidate.key, fire.candidate.key)
        # the probe asked for the slot, sent as text lines only
        self.assertEqual(panel.count_box.currentData(), min(3, -(-len(ticked) // 2)))
        # slots offered: gear only, no flasks or charms
        slots = [panel.slot_box.itemData(i) for i in range(panel.slot_box.count())]
        self.assertIn("Gloves", slots)
        self.assertFalse(any(s.startswith(("Flask", "Charm", "Jewel")) for s in slots))

    @tests.needs_regex_data
    def test_measurements_are_kept_and_a_goal_change_ranks_again_without_pob(self):
        from windhover.pob.goals import Goal
        app, panel = self.open()
        self.ranked(app, panel)
        service = app.upgrade_service()
        calls = []
        real = service.rank
        service.rank = lambda *a, **k: calls.append(a) or real(*a, **k)
        panel.open_for("Ring 2")
        self.assertEqual(calls, [])                      # kept: no PoB
        panel.editor.set_goal(Goal("dps"), {})
        panel.editor.mode.set_value("dps")
        panel.editor._sync()
        self.assertEqual(panel.goal.mode, "dps")
        self.assertEqual(calls, [])
        crit = [r for r in panel.stat_results if "Critical" in r.candidate.text]
        if crit:
            self.assertGreater(crit[0].gain, 0)
        self.assertEqual(self.saved().upgrade_goals[str(self.build)]["mode"], "dps")
        self.assertEqual(self.transport.requests, [])

    @tests.needs_regex_data
    def test_cancel_stops_the_ranking(self):
        app, panel = self.open(mode="slowbuild")
        panel.cancel_rank()
        self.assertIn("Cancelled", panel.stats_status.text())
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 20)
        self.qt.processEvents()
        self.assertEqual(panel.stat_results, [])
        self.assertTrue(panel.retry_button.isVisible())

    @tests.needs_regex_data
    def test_empty_slot_is_measured_with_a_plain_base(self):
        app, panel = self.open(slot="Gloves")
        self.ranked(app, panel)
        self.assertEqual(panel.target.base, "Sirenscale Gloves")
        self.assertEqual(panel.card.name.text(), "Empty slot")       # the card (v1.0.0.22)
        self.assertIn("Sirenscale Gloves", panel.card.sub.text())
        self.assertEqual(panel.target.defences, frozenset({"EnergyShield"}))
        # v0.65.0: no item worn, so the minimums are offered but not pre-filled
        self.assertFalse(panel.floors_row.isHidden())
        self.assertEqual(panel.floor_boxes["EnergyShield"][1].value(), None)

    def test_no_build_says_so(self):
        app, panel = self.open(build=False)
        self.assertIn("No build chosen", panel.item_line.text())
        self.assertTrue(panel.item_line.isVisible())
        self.assertFalse(panel.parts.isVisible() or panel.bar.isVisible())
        self.assertFalse(panel.goal_chip.isVisible() or panel.goal_button.isVisible())
        self.assertEqual(self.workers, [])
        self.assertEqual(self.transport.requests, [])

    def test_empty_weapon_slot_says_why(self):
        app, panel = self.open(slot="Weapon 1 Swap")
        self.assertIn("choose a weapon", panel.stats_status.text())

    # ---- searching ----

    @tests.needs_regex_data
    def test_one_click_one_search_and_one_fetch_then_more_until_the_end(self):
        app, panel = self.open()
        self.ranked(app, panel)
        panel.max_price.set_value(5)
        panel._options_changed()
        panel.sort_box.set_value("price")
        panel._sort_changed()
        self.assertEqual(self.transport.requests, [])    # filters and sorting send nothing
        panel.search_button.click()
        self.compared(app, panel)
        self.assertEqual((self.transport.count("/search/"), self.transport.count("/fetch/")),
                         (1, 1))
        self.assertEqual(len(panel.listings), 10)
        self.assertTrue(all(r.measure is not None for r in panel.listings))
        self.assertTrue(panel.more_results.isVisible())
        panel.more_results.click()
        self.settle(app, panel, lambda: len(panel.listings) == 12)
        self.compared(app, panel)
        self.assertEqual(self.transport.count("/fetch/"), 2)
        self.assertFalse(panel.more_results.isVisible())  # all 12 ids loaded: the end
        searched = [u for u in self.transport.requests if "/search/" in u]
        self.assertEqual(len(searched), 1)
        # the fake ring compares +2 % DPS, -120 life: a gain for DPS and EHP
        self.assertTrue(all(r.gain is not None for r in panel.listings))
        self.assertEqual(self.saved().upgrade_options["filters"]["max_price"], 5.0)

    @tests.needs_regex_data
    def test_the_query_sent(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open()
        self.ranked(app, panel)
        search = panel.current_search()
        q = uq.build_upgrade_query(search).to_json()["query"]
        self.assertEqual(q["filters"]["type_filters"]["filters"]["category"],
                         {"option": "accessory.ring"})
        self.assertEqual(q["stats"][1]["type"], "count")
        self.assertEqual(len(q["stats"][1]["filters"]), sum(panel.ticks.values()))
        self.assertEqual(q["filters"]["req_filters"]["filters"]["lvl"], {"max": 88})

    @tests.needs_regex_data
    def test_a_normal_search_is_sorted_by_its_most_valuable_stat(self):
        # v0.63.1 (the maintainer's report: the cheapest junk first): the site sorts by the ticked
        # stat worth most for the goal, highest first; the local sorts stay
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open()
        self.ranked(app, panel)
        best = max((r for r in panel.stat_results if panel.ticks.get(r.candidate.key)
                    and r.candidate.minimum is not None), key=lambda r: r.score)
        self.assertEqual(panel.sort_stat(), best.candidate.stat_id)
        self.assertIn("the highest", panel.search_button.toolTip())
        panel.search_button.click()
        self.compared(app, panel)
        sent = next(b for b, u in zip(self.transport.bodies, self.transport.requests)
                    if "/search/" in u)
        self.assertEqual(sent["sort"], {f"stat.{best.candidate.stat_id}": "desc"})
        # v1.0.0.13: the results' count line says what the site sorted by, and how many of
        # what it found were fetched
        from windhover.pob import upgrade
        short = upgrade.short_stat(best.candidate.text)
        # v1.0.0.19: one count line, the upgrades and the worse listings in it too
        self.assertTrue(panel.count_text.startswith(
            f"40 found · sorted by {short} on the site · 10 fetched · "), panel.count_text)
        self.assertRegex(panel.count_text, r" · \d+ upgrades?( · \d+ worse: show)?$")
        tip = panel.results_count.toolTip()
        self.assertIn(f"sorts this search by “{best.candidate.text}”, the highest first", tip)
        self.assertIn("the first in that order", tip)
        self.assertIn("Load 10 more", tip)
        for word in ("gain", "price", "value"):       # local sorting sends nothing
            panel.sort_box.button(word).click()
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertIn("sorted by", panel.results_count.text())    # the site's order stays
        # nothing ticked with a value: the cheapest first, as before
        for line in panel.stat_lines.values():
            line.tick.setChecked(False)
        self.assertIsNone(panel.sort_stat())
        self.assertEqual(uq.build_upgrade_query(panel.current_search()).sort,
                         {"price": "asc"})
        self.assertIn("the cheapest first", panel.search_button.toolTip())
        self.assertEqual(panel.sort_words(panel.current_search())[0],
                         "cheapest first on the site")
        # the shown results still say what *their* search was sorted by
        self.assertTrue(panel.count_text.startswith(
            f"40 found · sorted by {short} on the site · 10 fetched · "), panel.count_text)
        panel.more_results.click()
        self.settle(app, panel, lambda: len(panel.listings) == 12)
        self.assertTrue(panel.count_text.startswith(
            f"40 found · sorted by {short} on the site · 12 fetched · "), panel.count_text)

    @tests.needs_regex_data
    def test_must_have_stats_are_required_and_outside_the_count(self):
        """v0.48.1: a stat's Must puts it in the required group with its minimum and out of
        "at least N"; "Always search for" stats start as must-have; too few left lowers N
        with a note; unticking clears Must."""
        from windhover.pob.goals import AlwaysStat, Goal
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open()
        self.ranked(app, panel)
        lines = list(panel.stat_lines.values())
        self.assertGreaterEqual(len(lines), 4)
        for line in lines[:4]:
            line.tick.setChecked(True)
        panel.count_box.setCurrentIndex(panel.count_box.findData(3))
        panel._count_chosen()
        first, second = lines[0], lines[1]
        first.minimum.set_value(12)
        panel._minimum_set(first.result.candidate.key, 12)
        first.must.setChecked(True)
        ticked = sum(panel.ticks.values())
        self.assertEqual(panel.count_sizes(), (ticked - 1, 1))
        self.assertEqual(panel.count_tail.text(), f"of the {ticked - 1} other ticked stats")
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        groups = {g["type"]: g for g in q["stats"] if g.get("filters")}
        must_id = first.result.candidate.stat_id
        self.assertEqual(groups["and"]["filters"], [{"id": must_id, "disabled": False,
                                                    "value": {"min": 12}}])
        self.assertNotIn(must_id, [f["id"] for f in groups["count"]["filters"]])
        self.assertEqual(len(groups["count"]["filters"]), ticked - 1)
        # musts leave too few: N lowered, said, and back when there is room again
        for line in lines[1:]:
            if panel.ticks[line.result.candidate.key] and panel.count_sizes()[0] > 2:
                line.must.setChecked(True)
        self.assertEqual(panel.count_sizes()[0], 2)
        self.assertEqual(panel.count_box.currentData(), 2)
        self.assertFalse(panel.count_note.isHidden())
        self.assertIn("At least 2", panel.count_note.text())
        for line in lines[1:]:
            line.must.setChecked(False)
        self.assertEqual(panel.count_box.currentData(), 3)       # the choice comes back
        self.assertTrue(panel.count_note.isHidden())
        # Must ticks the stat; unticking clears Must
        spare = next(line for line in lines if not line.tick.isChecked())
        spare.must.setChecked(True)
        self.assertTrue(spare.tick.isChecked())
        spare.tick.setChecked(False)
        self.assertFalse(spare.must.isChecked())
        self.assertFalse(panel.musts[spare.result.candidate.key])
        # "Always search for": must-have from the start; off joins the count group
        panel.editor.set_goal(Goal("both", always=[AlwaysStat("explicit.stat_3299347043",
                                                              "+# to maximum Life", 40.0)]), {})
        _box, _field, must = panel.editor._rows(panel.editor.always_rows)[0].parts
        self.assertTrue(must.isChecked())
        panel.editor._sync()
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        ands = [f["id"] for g in q["stats"] if g["type"] == "and" for f in g["filters"]]
        self.assertEqual(ands[0], "explicit.stat_3299347043")
        must.setChecked(False)
        self.assertFalse(panel.goal.always[0].must)
        self.assertFalse(self.saved().upgrade_goals[str(self.build)]["always"][0]["must"])
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        counted = [f["id"] for g in q["stats"] if g["type"] == "count" for f in g["filters"]]
        self.assertIn("explicit.stat_3299347043", counted)
        self.assertEqual(self.transport.requests, [])            # nothing sent meanwhile

    @tests.needs_regex_data
    def test_max_price_goes_out_as_exalted_equivalent(self):
        # v0.48.5 (review N-1): rates first, then the max price converted to exalted
        from windhover.pricing.prices import PriceTable
        app, panel = self.open()
        self.ranked(app, panel)
        panel.max_price.set_value(5)
        panel.currency.setCurrentIndex(panel.currency.findData("divine"))
        panel._options_changed()
        table = PriceTable("ggg_exchange", "League", "currency", "Divine Orb",
                           {"Exalted Orb": 400.0}, {}, 0.0)
        app.price_cache().table = lambda *a, **k: (table, False)
        sent, trade = [], app.trade_client()
        real = trade.price_check
        trade.price_check = lambda q, *a, **k: (sent.append(q.to_json()), real(q, *a, **k))[1]
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.check is not None)
        self.assertEqual(sent[0]["query"]["filters"]["trade_filters"]["filters"]["price"],
                         {"max": 2000})
        self.assertIn("about 2,000 ex", panel.search_note.text())

    @tests.needs_regex_data
    def test_empty_result_says_so(self):
        app, panel = self.open(transport=Transport(self._ok({"id": "AbCdEf123", "result": [],
                                                              "total": 0})))
        self.ranked(app, panel)
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.check is not None)
        self.assertEqual(self.transport.count("/fetch/"), 0)
        self.assertIn("Nothing found", panel.empty_line.text())
        self.assertFalse(panel.more_results.isVisible())

    @tests.needs_regex_data
    def test_rate_limited_search_waits_and_sends_nothing_more(self):
        from windhover.pricing.ratelimit import RateLimited
        app, panel = self.open()
        self.ranked(app, panel)
        trade = app.trade_client()
        trade.price_check = lambda *a, **k: (_ for _ in ()).throw(
            RateLimited(30.0))
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.search_button.isEnabled())
        self.assertIn("30", panel.search_note.text())
        self.assertEqual(self.transport.requests, [])

    @tests.needs_regex_data
    def test_a_running_price_search_blocks_the_click(self):
        app, panel = self.open()
        self.ranked(app, panel)
        app._search_job = object()
        panel.search_button.click()
        self.assertIn("price check search is running", panel.search_note.text())
        self.assertEqual(self.transport.requests, [])
        app._search_job = None

    @tests.needs_regex_data
    def test_runes_and_quality_reach_pob_and_mark_an_estimate(self):
        app, panel = self.open()
        self.ranked(app, panel)
        panel.quality.setChecked(True)
        panel.runes.setChecked(True)
        panel.search_button.click()
        self.compared(app, panel)
        self.assertTrue(all(r.assumed == ["quality 0 % -> 20 %"] for r in panel.listings))
        self.assertEqual(panel.fill(), {"runes": True, "quality": 20})
        rows = panel.list_box.findChildren(type(panel.list_box))
        names = [w.name.text() for w in panel.list_box.children() if hasattr(w, "name")]
        self.assertTrue(all(n.startswith("≈ ") for n in names), names)
        options = self.saved().upgrade_options
        self.assertEqual((options["runes"], options["quality"]), (True, True))
        del rows

    @tests.needs_regex_data
    def test_a_broken_rule_marks_and_sorts_last(self):
        from windhover.pob.goals import Floor, Goal
        app, panel = self.open()
        self.ranked(app, panel)
        panel.goal = Goal("both", floors=[Floor("Life", 1950.0)])
        panel.search_button.click()
        self.compared(app, panel)
        # the fake's ring takes 120 life (2000 -> 1880): every listing breaks the rule
        self.assertTrue(all(r.broken for r in panel.listings))
        self.assertIn("None of these is an upgrade", panel.empty_line.text())
        names = [w.name.text() for w in panel.list_box.children() if hasattr(w, "name")]
        self.assertTrue(all(n.startswith("⚠ ") for n in names))

    @tests.needs_regex_data
    def test_a_new_search_drops_the_old_comparisons(self):
        app, panel = self.open(mode="slowbuild")
        self.ranked(app, panel)
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.check is not None)
        first = app.upgrade_service()._compare_gen
        panel.search_button.click()      # the same search: answered from the cache
        self.settle(app, panel, lambda: panel.check is not None and
                    app.upgrade_service()._compare_gen > first)
        self.compared(app, panel)
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertEqual(len(panel.listings), 10)

    @tests.needs_regex_data
    def test_the_goal_editor_takes_the_stats_place_and_nothing_else_moves(self):
        """v1.0.0.21 (the plan's L4): Edit goal opened above the lists and pushed the page
        down; now the editor replaces the stats while open, Done brings them back."""
        from tests.layout_check import settle
        from windhover.pob.goals import Floor
        app, panel = self.open()
        self.ranked(app, panel)
        settle()
        def places():
            # where the parts start and how wide they are (stacked in this small window,
            # the results follow the height of the part above them)
            a, b, c = (p.geometry() for p in (panel.part1, panel.part2, panel.part3))
            return (a.x(), a.y(), a.width(), b.x(), b.y(), b.width(), c.x(), c.width())
        before = places()
        self.assertTrue(panel.look_page.isVisible())
        self.assertFalse(panel.editor.isVisible())
        panel.goal_button.click()
        settle()
        self.assertTrue(panel.goal_open and panel.editor.isVisible())
        self.assertFalse(panel.look_page.isVisible())
        self.assertEqual(panel.goal_button.text(), "Done")
        self.assertEqual(places(), before)
        # it fits its column: nothing of it is cut
        self.assertLessEqual(panel.editor_page.minimumSizeHint().width(), panel.part2.width())
        self.assertFalse(panel.search_button.isHidden())   # Search stays where it is
        panel.editor.add_floor.click()                 # a rule: saved at once, as before
        _box, _word, field = panel.editor._rows(panel.editor.floor_rows)[0].parts
        field.set_value(1950.0)
        panel.editor._sync()
        settle()
        self.assertEqual(len(panel.goal.floors), 1)
        self.assertIsInstance(panel.goal.floors[0], Floor)
        self.assertEqual(places(), before)
        panel.editor.done.click()                      # the editor's own Done
        settle()
        self.assertFalse(panel.goal_open)
        self.assertTrue(panel.look_page.isVisible())
        self.assertEqual(panel.goal_button.text(), "Edit goal")
        self.assertEqual(places(), before)
        panel.goal_button.click()                      # another slot closes it
        self.assertTrue(panel.goal_open)
        panel.open_for("Ring 1")
        self.assertFalse(panel.goal_open)
        self.assertEqual(self.transport.requests, [])

    # ---- the look ----

    @tests.needs_regex_data
    def test_three_themes_and_three_sizes_settle(self):
        app, panel = self.open()
        self.ranked(app, panel)
        panel.search_button.click()
        self.compared(app, panel)
        self.check_layout(app, panel)

    def check_cover(self, app, panel, where):
        """v0.52.1: around the panel only the window's own backdrop shows, pixel for pixel:
        nothing of the Build page is readable beside or below it, or touches its edges."""
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QColor, QImage, QPainter
        from windhover.ui import kit
        window = app.main_window
        self.assertTrue(panel.COVER)
        shot = window.grab().toImage()
        expected = QImage(window.size(), QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(expected)
        kit.paint_backdrop(window, p, window.window_theme)
        p.end()
        origin = panel.mapTo(window, QPoint(0, 0))
        sheet = panel.rect().translated(origin)
        # the panel and a little room for its edge
        inside = panel.panel.geometry().translated(origin).adjusted(-3, -3, 3, 3)
        self.assertEqual(sheet, app.main_window.build_page.rect().translated(
            app.main_window.build_page.mapTo(window, QPoint(0, 0))), where)
        wrong = []
        for y in range(sheet.top(), sheet.bottom() + 1, 7):
            for x in range(sheet.left(), sheet.right() + 1, 7):
                if inside.contains(x, y):
                    continue
                a, b = QColor(shot.pixel(x, y)), QColor(expected.pixel(x, y))
                if max(abs(a.red() - b.red()), abs(a.green() - b.green()),
                       abs(a.blue() - b.blue())) > 3:
                    wrong.append((x, y))
        self.assertEqual(wrong[:5], [], (where, len(wrong)))

    def check_heads(self, panel, where):
        """v0.52.1: every listing's numbers right under their headings (the headings were
        a gap to the right: a box layout adds no gap beside the ↗'s spacer)."""
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QLabel
        from windhover.ui.upgrade_panel import ListingRow
        heads = {w.text(): w for w in panel.columns_head.findChildren(QLabel)}

        def right(w):
            return w.mapTo(panel, QPoint(w.width(), 0)).x()
        rows = [r for r in panel.findChildren(ListingRow) if r.isVisible()]
        for row in rows:
            for word, cell in (("Price", row.price), ("Gain %", row.gain),
                               ("%/div", row.value), ("Sum", row.sum)):
                if cell.isVisible() and heads[word].isVisible():
                    self.assertEqual(right(cell), right(heads[word]), (where, word))

    def check_fill(self, panel, where):
        """v0.53.0: the panel fills the window but a small margin; its text grows by the
        Build page's rule (kit.text_scale from the sheet's size) and its fixed widths with
        it. v1.0.0.22: the three parts have the room worked out from the sheet's width
        (parts_room), whether the scroll bar shows or not; the stat names stay on at most
        NAME_LINES lines unless the wide arrangement had to narrow parts 1 and 2."""
        from windhover.ui import kit
        from windhover.ui.upgrade_panel import NAME_LINES, PANEL_MARGIN
        m = PANEL_MARGIN
        self.assertEqual(panel.panel.geometry(), panel.rect().adjusted(m, m, -m, -m), where)
        scale = round(kit.text_scale(panel.width(), panel.height()), 2)
        self.assertAlmostEqual(panel.scale, scale, places=2, msg=where)
        self.assertAlmostEqual(float(panel.panel.property("fontScale") or 1.0), scale,
                               places=2, msg=where)
        self.assertEqual(panel.total_field.width(), round(72 * scale), where)
        body = kit.role_font(panel.panel, "body")
        self.assertEqual(panel.search_button.font().pixelSize(), body.pixelSize(), where)
        self.assertEqual(panel.parts.width(), panel.parts_room(), where)
        if panel.parts_capped:
            return
        for key, line in list(panel.stat_lines.items()) + list(panel.keep_lines.items()):
            if not line.text.isVisible():
                continue
            fm = line.text.fontMetrics()
            most = fm.height() + (NAME_LINES - 1) * fm.lineSpacing() + 1
            self.assertLessEqual(line.text.heightForWidth(line.text.width()), most,
                                 (where, line.text.text(), line.text.width()))

    def check_parts(self, panel, where):
        """v1.0.0.22: the arrangement follows the sheet's width and the two first parts'
        least widths, nothing else; the parts keep their order (your item, what to look for,
        results) in each; side by side the results get the rest, at least 40 % unless
        parts 1 and 2 are at their least widths; stacked, Search is pinned in the bar at
        the panel's bottom and on screen without scrolling."""
        import math
        from PySide6.QtCore import QPoint
        from windhover.ui.upgrade_panel import PART_GAP, RIGHT_MIN, STACK_BELOW
        room, gap = panel.parts_room(), PART_GAP
        third = round(RIGHT_MIN * panel.scale)
        hard = panel.hard1 + panel.hard2
        expected = ("wide" if hard + 4 * gap + 2 + third <= room
                    else "medium" if hard + 2 * gap + 1 <= room
                    and room >= round(STACK_BELOW * panel.scale) else "narrow")
        self.assertEqual(panel.arrangement, expected, (where, room, panel.hard1, panel.hard2))
        self.assertLessEqual(panel.hard1, panel.need1, where)
        self.assertLessEqual(panel.hard2, panel.need2, where)
        p1, p2, p3 = (p.geometry() for p in (panel.part1, panel.part2, panel.part3))
        for p in (panel.part1, panel.part2, panel.part3):
            self.assertTrue(p.isVisible(), where)
        self.assertLessEqual(p3.right(), panel.parts.width() - 1, where)
        if expected == "wide":
            self.assertEqual((p1.y(), p2.y(), p3.y()), (0, 0, 0), where)
            self.assertLess(p1.right(), p2.left(), where)
            self.assertLess(p2.right(), p3.left(), where)
            self.assertEqual(p3.width(), room - p1.width() - p2.width() - 4 * gap - 2, where)
            self.assertGreaterEqual(p3.width(), third, where)
            if not (p1.width() == panel.hard1 and p2.width() == panel.hard2):
                self.assertGreaterEqual(p3.width(), min(math.ceil(0.4 * room),
                                                        room - panel.hard1 - panel.hard2
                                                        - 4 * gap - 2), where)
            self.assertFalse(panel.pinned or panel.bar.isVisible(), where)
            self.assertTrue(panel.part2.isAncestorOf(panel.search_button), where)
        else:
            if expected == "medium":
                self.assertEqual((p1.y(), p2.y()), (0, 0), where)
                self.assertLess(p1.right(), p2.left(), where)
                self.assertTrue(panel.hard1 <= p1.width() <= panel.flat1, where)
                self.assertEqual(p2.width(), room - p1.width() - 2 * gap - 1, where)
                self.assertGreaterEqual(p2.width(), panel.hard2, where)
                # v1.0.0.27: part 1 takes part 2's spare room, up to its names on one line
                spare = room - 2 * gap - 1 - panel.need2
                if p1.width() > panel.need1:
                    self.assertGreaterEqual(p2.width(), panel.need2, where)
                if spare >= panel.flat1:
                    self.assertEqual(p1.width(), panel.flat1, where)
                self.assertGreater(p3.top(), max(p1.bottom(), p2.bottom()), where)
            else:
                self.assertEqual((p1.width(), p2.width()), (room, room), where)
                self.assertGreater(p2.top(), p1.bottom(), where)
                self.assertGreater(p3.top(), p2.bottom(), where)
            self.assertEqual(p3.width(), room, where)
            # Search: in the bar, inside the panel, without scrolling
            self.assertTrue(panel.pinned and panel.bar.isVisible(), where)
            self.assertTrue(panel.bar.isAncestorOf(panel.search_button), where)
            self.assertFalse(panel.scroll.isAncestorOf(panel.search_button), where)
            for w in (panel.search_button, panel.open_button, panel.below_link):
                self.assertTrue(w.isVisible(), where)
                spot = w.rect().translated(w.mapTo(panel.panel, QPoint(0, 0)))
                self.assertTrue(panel.panel.rect().contains(spot), (where, spot))
            self.assertGreaterEqual(panel.scroll.height(), panel.panel.height() // 2, where)

    def check_layout(self, app, panel):
        from tests.layout_check import settle
        from windhover.ui.upgrade_panel import ListingRow
        window = app.main_window
        for key in ("gold", "blue", "violet"):
            window.set_theme(key)
            for size in ((1024, 640), (1280, 800), (1920, 1080), (2560, 1440)):
                window.resize(*size)
                settle()
                geo = panel.panel.geometry()
                self.assertTrue(panel.rect().contains(geo), (key, size, geo))
                before = geo
                settle()    # (a Mixes row may go from two lines to one a pass later)
                parts = [p.geometry() for p in (panel.part1, panel.part2, panel.part3)]
                settle()
                self.assertEqual(panel.panel.geometry(), before)
                # v0.44.2's rule: settled means settled (nothing placed from a size the
                # layout produced)
                self.assertEqual([p.geometry() for p in (panel.part1, panel.part2,
                                                         panel.part3)], parts, (key, size))
                UpgradePanelTests.check_cover(self, app, panel, (key, size))
                UpgradePanelTests.check_heads(self, panel, (key, size))
                UpgradePanelTests.check_parts(self, panel, (key, size))
                if size[0] <= 1024:                     # a small window: stacked
                    self.assertEqual(panel.arrangement, "narrow", (key, size))
                if size[0] >= 2560:                     # the three side by side (the suite's
                    # fonts are wider than Windows': 1920 is checked with the real ones,
                    # ThreePartsTests.test_full_screen_is_side_by_side_with_the_windows_fonts)
                    self.assertEqual(panel.arrangement, "wide", (key, size))
                UpgradePanelTests.check_fill(self, panel, (key, size))
                # v0.48.2: long stat and listing names wrap, nothing is cut ("…Recharge Rat")
                labels = [line.text for line in panel.stat_lines.values()]
                labels += [line.text for line in panel.keep_lines.values()]
                labels += [row.name for row in panel.findChildren(ListingRow)]
                self.assertTrue(labels)
                for label in labels:
                    if label.isVisible():
                        self.assertTrue(label.wordWrap(), label.text())
                        self.assertGreaterEqual(label.height(),
                                                label.heightForWidth(label.width()),
                                                (key, size, label.text()))
        # a sweep over widths (the window dragged wider): each settles at once into the
        # arrangement its width asks for, the parts as wide as the room
        window.set_theme("gold")               # its wide menu: the narrowest page
        seen = set()
        for width in range(940, 2500, 71):
            window.resize(width, 760)
            settle()
            UpgradePanelTests.check_parts(self, panel, ("sweep", width))
            self.assertEqual(panel.parts.width(), panel.parts_room(), width)
            seen.add(panel.arrangement)
        self.assertEqual(seen, {"narrow", "medium", "wide"})


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class ThreePartsTests(PanelBase):
    """v1.0.0.22 (docs/plan-find-upgrades.md section 3; the maintainer's decisions of 2026-12-11):
    your item | what to look for | results; the header in one row; the item named once in
    its card; Search pinned when the parts are stacked."""

    def weapon(self):
        app, panel = self.open(mode="keep", slot="Weapon 1")         # the Hunting Spear
        self.ranked(app, panel)
        return app, panel

    def test_medium_gives_keep_one_line_while_part_2_has_room(self):
        """v1.0.0.27 (the maintainer's medium-window picture: "+7.14% to Critical Hit / Chance"
        wrapped in part 1 while part 2 had room to spare): in the medium arrangement part
        1 grows towards its Keep names on one line, part 2 keeping its own need."""
        from tests.layout_check import settle
        from windhover.ui.upgrade_panel import PART_GAP
        app, panel = self.open(mode="worn", slot="Weapon 1")
        self.ranked(app, panel)
        window = app.main_window
        window.set_theme("blue")
        checked = 0
        for width in range(1100, 2400, 50):
            window.resize(width, 860)
            settle()
            if panel.arrangement != "medium":
                continue
            room = panel.parts_room()
            spare = room - 2 * PART_GAP - 1 - panel.need2
            self.assertGreaterEqual(panel.flat1, panel.need1)
            if spare < panel.flat1:
                continue
            checked += 1
            self.assertEqual(panel.part1.width(), panel.flat1, width)
            self.assertGreaterEqual(panel.part2.width(), panel.need2, width)
            for line in panel.keep_lines.values():
                if line.text.isVisible():     # one line: no wrap in part 1
                    fm = line.text.fontMetrics()
                    self.assertLess(line.text.heightForWidth(line.text.width()),
                                    fm.height() + fm.lineSpacing() // 2,
                                    (width, line.text.text(), line.text.width()))
        self.assertGreater(checked, 0, "no medium width with room for one-line names")

    def test_full_screen_is_side_by_side_with_the_windows_fonts(self):
        """The maintainer's decision of 2026-12-11: the three parts side by side on a full
        screen, stacked with Search pinned in a small window. Measured with the Windows
        fonts, as the app draws them, in a child process (the suite's own fonts are
        wider), on the spear, whose Keep list makes part 1 as wide as it gets."""
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        fonts = "C:/Windows/Fonts"
        if os.environ.get("WINDHOVER_TEST_REAL_FONTS") != "1":
            if not Path(fonts).is_dir():
                self.skipTest("no Windows fonts")
            root = Path(__file__).resolve().parent.parent
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                    "name": "s", "x": 0, "y": 0, "width": 2560, "height": 1440,
                    "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_QPA_FONTDIR=fonts, WINDHOVER_TEST_REAL_FONTS="1",
                           PYTHONPATH=os.pathsep.join([str(root), str(root / "src")]))
                done = subprocess.run(
                    [sys.executable, "-m", "unittest", f"{__name__}.ThreePartsTests."
                     "test_full_screen_is_side_by_side_with_the_windows_fonts"],
                    capture_output=True, text=True, env=env, timeout=300, cwd=d)
            self.assertEqual(done.returncode, 0, done.stderr[-3000:])
            self.assertIn("OK", done.stderr)
            return
        from tests.layout_check import settle
        app, panel = self.weapon()
        panel.search_button.click()
        self.compared(app, panel)
        window = app.main_window
        for key in ("gold", "blue", "violet"):
            window.set_theme(key)
            for size, kind in (((1024, 640), "narrow"), ((1920, 1080), "wide"),
                               ((2560, 1440), "wide")):
                window.resize(*size)
                settle()
                settle()
                wide = kind == "wide"
                where = (key, size, panel.parts_room(), panel.hard1, panel.hard2)
                self.assertEqual(panel.arrangement, kind, where)
                UpgradePanelTests.check_parts(self, panel, where)
                UpgradePanelTests.check_fill(self, panel, where)
                if wide:        # room for the names: at most two lines, nothing narrowed
                    self.assertFalse(panel.parts_capped, where)

    def test_the_header_holds_the_slot_and_the_goal_in_one_row(self):
        from tests.layout_check import settle
        app, panel = self.open()
        self.ranked(app, panel)
        settle()
        row = panel.heading.parentWidget()
        for w in (panel.slot_box, panel.goal_chip, panel.goal_button):
            self.assertIs(w.parentWidget(), row)
            self.assertTrue(w.isVisible())
        self.assertLess(panel.heading.geometry().right(), panel.slot_box.geometry().left())
        self.assertLess(panel.slot_box.geometry().right(), panel.goal_chip.geometry().left())
        self.assertLess(panel.goal_chip.geometry().right(),
                        panel.goal_button.geometry().left())
        # the chip: what counts, short; the whole goal in its tooltip
        summary = panel.goal.summary()
        self.assertTrue(panel.goal_chip.text())
        self.assertNotIn("Goal:", panel.goal_chip.text())
        self.assertEqual(panel.goal_chip.toolTip().replace("\n", " · "), summary)
        self.assertFalse(panel.item_line.isVisible())
        self.assertEqual(self.transport.requests, [])

    def test_the_card_names_the_item_once_with_its_rarity_and_totals(self):
        from windhover.ui import ingame
        from windhover.ui.themes import theme_of
        app, panel = self.weapon()
        card = panel.card
        rarity = panel.gear_of("Weapon 1").rarity
        self.assertEqual(card.name.text().count(panel.target.name), 1)
        self.assertIn(f"color:{ingame.rarity_colour(rarity, theme_of(panel))}",
                      card.name.text())
        self.assertIn(rarity.lower(), card.sub.text().split(" · "))
        # the totals as Path of Building shows them on the item (the fake's spear)
        self.assertEqual(card.tile_words, [("DPS", "624"), ("Physical", "449"),
                                           ("Elemental", "175"), ("Crit", "12.15 %"),
                                           ("Attacks/s", "1.40")])
        self.assertFalse(card.tiles.isHidden())
        # the name is nowhere else in the panel: not in the slot list, not in a heading
        from PySide6.QtWidgets import QLabel
        named = [w for w in panel.findChildren(QLabel)
                 if panel.target.name in w.text() and w.isVisible()]
        self.assertEqual(named, [card.name])
        self.assertEqual(self.transport.requests, [])

    def test_gold_has_three_columns_at_1920_with_the_windows_fonts_only(self):
        """Merged in 1.0.0.30: Gold, the default theme since 1.0.0, has a sidebar (236 px)
        where Blue and Violet have a rail, so at 1920 × 1080 its parts' room is 1588 px. The
        wide rule (both least widths, 470 × 1.2 for the results, the gaps) asks for 1566
        with the Windows fonts, as the app draws: three columns. The suite's own letters are
        boxes, wider, and need 17 px more than there is: 1 | 2 on top, the results below,
        Search pinned. The rule (docs/plan-find-upgrades.md 3.1) is one for every theme."""
        from PySide6.QtGui import QFontDatabase
        from tests.layout_check import settle
        self.main_theme = "gold"
        app, panel = self.open()
        self.ranked(app, panel)
        window = app.main_window
        full = "wide" if QFontDatabase.families() else "medium"
        for size, kind in (((1920, 1080), full), ((2560, 1440), "wide"),
                           ((1024, 640), "narrow")):
            window.resize(*size)
            settle()
            self.assertEqual(panel.arrangement, kind, size)
        self.assertEqual(self.transport.requests, [])

    def test_search_is_pinned_when_the_parts_are_stacked(self):
        from tests.layout_check import settle
        self.main_theme = "blue"      # a rail: full screen is wide (Gold: test below)
        app, panel = self.open()
        self.ranked(app, panel)
        window = app.main_window
        window.resize(1024, 640)
        settle()
        self.assertEqual(panel.arrangement, "narrow")
        UpgradePanelTests.check_parts(self, panel, "small")
        # before any search: part 3 says so, with what Search will send
        from windhover.pricing import upgrade_query as uq
        summary = uq.filter_summary(uq.build_upgrade_query(panel.current_search()))
        self.assertTrue(summary)
        self.assertEqual(panel.filter_line.text(), summary)
        self.assertEqual(panel.ready_line.text(),
                         f"No search yet for this slot. Search will send {summary}.")
        self.assertEqual(self.transport.requests, [])
        panel.search_button.click()                 # one click, from the bar
        self.compared(app, panel)
        settle()
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertFalse(panel.ready_line.isVisible())
        # the results are below the stats: the panel scrolled to them
        bar = panel.scroll.verticalScrollBar()
        if bar.maximum() > 0:
            self.assertGreater(bar.value(), 0)
        bar.setValue(0)
        panel.below_link.click()
        if bar.maximum() > 0:
            self.assertGreater(bar.value(), 0)
        requests = len(self.transport.requests)
        window.resize(1920, 1080)                   # full screen: Search back in part 2
        settle()
        self.assertEqual(panel.arrangement, "wide")
        UpgradePanelTests.check_parts(self, panel, "full")
        window.resize(1024, 640)
        settle()
        UpgradePanelTests.check_parts(self, panel, "small again")
        self.assertEqual(len(self.transport.requests), requests)   # a resize sends nothing

    def test_part_two_says_what_the_mode_does_and_what_search_asks(self):
        from windhover.ui.upgrade_panel import MODE_LINES
        app, panel = self.open()
        self.ranked(app, panel)
        self.assertEqual(panel.mode_line.text(), MODE_LINES["normal"])
        group, _musts = panel.count_sizes()
        self.assertEqual(panel.count_tail.text(), f"of the {group} ticked stats")
        self.assertFalse(panel.count_row.isHidden())
        self.assertTrue(panel.mix_row.isHidden())
        panel.set_mode("mix")
        self.assertEqual(panel.mode_line.text(), MODE_LINES["mix"])
        self.assertTrue(panel.count_row.isHidden())
        self.assertFalse(panel.mix_row.isHidden() or panel.mix_help.isHidden())
        self.assertIn("weighted stat", panel.filter_line.text())
        self.assertEqual(panel.open_button.text(), "Open in browser ↗")
        self.assertIn("Open this search on the trade site", panel.open_button.toolTip())
        self.assertEqual(self.transport.requests, [])

    def test_floors_not_ticked_wait_in_one_link(self):
        app, panel = self.weapon()
        offered = [k for k, (box, _f) in panel.floor_boxes.items() if not box.isHidden()]
        self.assertGreaterEqual(len(offered), 3)
        ticked = [k for k in offered if panel.floor_boxes[k][0].isChecked()]
        off = [k for k in offered if k not in ticked]
        self.assertTrue(off)
        for k in offered:
            self.assertEqual(panel.floor_holders[k].isHidden(), k not in ticked, k)
        self.assertFalse(panel.floors_off.isHidden())
        self.assertEqual(panel.floors_off.words,
                         ", ".join(panel.floor_boxes[k][0].text() for k in off) + ": off")
        panel.floors_off.click()                    # opened: every offered floor
        for k in offered:
            self.assertFalse(panel.floor_holders[k].isHidden(), k)
        self.assertEqual(panel.floors_off.words, "Show only the ticked floors")
        first = off[0]
        panel.floor_boxes[first][0].setChecked(True)
        panel.floors_off.click()                    # closed again: the new one stays
        self.assertFalse(panel.floor_holders[first].isHidden())
        for k in off[1:]:
            self.assertTrue(panel.floor_holders[k].isHidden(), k)
        self.assertEqual(self.transport.requests, [])


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class ThemeSwitchTests(PanelBase):
    """1.0.0.37 (the maintainer's in-game test of 1.0.0.36, with pictures): Find upgrades open,
    the theme switched in Settings → Appearance, back to the Build page: the panel kept the
    size and arrangement of the theme it opened in (Gold → Blue: Gold's 1 | 2 over the
    results, the Build page showing on the right; Blue → Violet: a little too narrow). Each
    theme's frame gives the pages another size; the page is hidden while Settings shows,
    and the sheet followed the page's resize only while it was visible."""

    def state(self, app, panel):
        from PySide6.QtCore import QPoint
        page = app.main_window.build_page
        window = app.main_window
        return dict(sheet=panel.geometry(), page=page.rect(),
                    page_at=page.mapTo(window, QPoint(0, 0)),
                    sheet_at=panel.mapTo(window, QPoint(0, 0)),
                    panel=panel.panel.geometry(), arrangement=panel.arrangement,
                    scale=panel.scale, parts=[p.geometry() for p in
                                              (panel.part1, panel.part2, panel.part3)])

    def test_every_theme_order_at_two_sizes_matches_a_fresh_open(self):
        from itertools import permutations
        from tests.layout_check import settle
        app, panel = self.open(mode="keep", slot="Weapon 1")
        self.ranked(app, panel)
        window = app.main_window
        for size in ((1920, 1080), (1024, 640)):
            window.resize(*size)
            settle()
            for order in permutations(("gold", "blue", "violet")):
                for key in order:
                    where = (size, order, key)
                    window.show_page("Settings")      # Settings → Appearance, as the user
                    settle()
                    app.set_theme("main", key)
                    settle()
                    window.show_page("Build")
                    settle()
                    self.assertTrue(panel.isVisible(), where)
                    now = self.state(app, panel)
                    self.assertEqual(now["sheet"].size(), now["page"].size(), where)
                    self.assertEqual(now["sheet_at"], now["page_at"], where)
                    UpgradePanelTests.check_cover(self, app, panel, where)
                    UpgradePanelTests.check_fill(self, panel, where)
                    UpgradePanelTests.check_parts(self, panel, where)
                    panel.close_sheet()               # a fresh open in this theme
                    settle()
                    app.main_window.build_page.open_upgrades("Weapon 1")
                    settle()
                    fresh = self.state(app, panel)
                    self.assertEqual(now, fresh, where)

    def test_edit_goal_moves_nothing_in_any_theme_or_size(self):
        """1.0.0.38 (found checking the maintainer's list offscreen with their build): opening
        Edit goal after a resize moved the parts (side by side became 1 | 2 over 3): the
        hidden editor had been measured a scale behind. Its place, the parts' starts and
        widths and the arrangement are the same with the editor open."""
        from tests.layout_check import settle
        app, panel = self.open(mode="keep", slot="Weapon 1")
        self.ranked(app, panel)
        window = app.main_window

        def places():
            return (panel.arrangement,) + tuple(
                (g.x(), g.width()) for g in (p.geometry() for p in
                                              (panel.part1, panel.part2, panel.part3)))
        for key in ("gold", "blue", "violet"):
            app.set_theme("main", key)
            for size in ((1920, 1080), (2560, 1440), (1400, 860), (1024, 640)):
                window.resize(*size)
                settle()
                before = places()
                panel.goal_button.click()
                settle()
                self.assertTrue(panel.goal_open)
                self.assertEqual(places(), before, (key, size))
                self.assertLessEqual(panel.editor_page.minimumSizeHint().width(),
                                     panel.part2.width(), (key, size))
                panel.goal_button.click()
                settle()
                self.assertEqual(places(), before, (key, size))

    def test_a_switch_on_the_build_page_itself(self):
        self.maxDiff = None
        from tests.layout_check import settle
        app, panel = self.open(mode="keep", slot="Weapon 1")
        self.ranked(app, panel)
        window = app.main_window
        window.resize(1920, 1080)
        settle()
        for key in ("blue", "gold", "violet", "gold", "blue"):
            app.set_theme("main", key)
            settle()
            now = self.state(app, panel)
            UpgradePanelTests.check_cover(self, app, panel, key)
            UpgradePanelTests.check_fill(self, panel, key)
            UpgradePanelTests.check_parts(self, panel, key)
            panel.close_sheet()
            settle()
            window.build_page.open_upgrades("Weapon 1")
            settle()
            self.assertEqual(now, self.state(app, panel), key)


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class StatListTests(PanelBase):
    """v0.53.0: only the stats with a gain for the goal (and those ticked, weighted, Must
    or changed by the user) show; the rest wait behind one "Show N more stats" link."""

    def gloves(self):
        app, panel = self.open(mode="varied", slot="Gloves")
        self.ranked(app, panel)
        return app, panel

    def shown(self, panel):
        return [k for k, line in panel.stat_lines.items() if not line.cell.isHidden()]

    def test_only_stats_with_a_gain_show_the_rest_behind_one_link(self):
        app, panel = self.gloves()
        lines = panel.stat_lines
        gain = [k for k, l in lines.items()
                if l.result.counted and l.result.score is not None and l.result.score >= 0.05]
        self.assertTrue(gain)
        shown = self.shown(panel)
        self.assertEqual(set(shown), set(gain) | {k for k, on in panel.ticks.items() if on})
        hidden = [k for k in lines if k not in shown]
        self.assertTrue(hidden)
        # capped resistances and lines PoB doesn't calculate are among the hidden
        for k in hidden:
            line = lines[k]
            self.assertTrue(line.chip.isHidden() and line.gain.isHidden()
                            and line.minimum.isHidden() and line.must.isHidden())
        self.assertFalse(panel.more_stats.isHidden())
        self.assertEqual(panel.more_stats.text(), f"Show {len(hidden)} more stats")
        panel.more_stats.click()
        self.assertEqual(set(self.shown(panel)), set(lines))
        self.assertEqual(panel.more_stats.text(), "Show fewer")
        panel.more_stats.click()
        self.assertEqual(set(self.shown(panel)), set(shown))

    def test_a_hidden_stat_ticked_or_weighted_stays_shown(self):
        app, panel = self.gloves()
        hidden = panel.hidden_stats()
        self.assertGreaterEqual(len(hidden), 2)
        panel.more_stats.click()
        a, b = hidden[0], hidden[1]
        panel.stat_lines[a].tick.setChecked(True)            # ticked while open
        panel._weight_set(b, 5)                               # weighted while open
        panel.more_stats.click()                              # Show fewer
        shown = self.shown(panel)
        self.assertIn(a, shown)
        self.assertIn(b, shown)
        panel.stat_lines[a].tick.setChecked(False)            # unticked: still kept
        self.assertIn(a, self.shown(panel))
        self.assertEqual(panel.more_stats.text(), f"Show {len(hidden) - 2} more stats")

    def test_best_mix_shows_weight_where_normal_shows_min(self):
        """v1.0.0.20: the column after Gain % is Min (Normal) or Weight (Best mix); a Must
        stat's minimum counts in Best mix too, so Min comes back while one is shown."""
        app, panel = self.gloves()
        line = panel.stat_lines[self.shown(panel)[0]]
        self.assertFalse(any(panel.musts.values()))
        self.assertFalse(line.minimum.isHidden() or panel.min_head.isHidden())
        self.assertTrue(line.weight.isHidden())
        panel.set_mode("mix")
        self.assertTrue(line.minimum.isHidden() and panel.min_head.isHidden())
        self.assertFalse(line.weight.isHidden() or panel.weight_head.isHidden())
        line.must.setChecked(True)
        self.assertFalse(line.minimum.isHidden() or panel.min_head.isHidden())
        self.assertEqual(line.chip.text(), "must")
        panel.set_mode("normal")
        self.assertFalse(line.minimum.isHidden())
        self.assertTrue(line.weight.isHidden())

    def test_the_stats_column_follows_its_visible_names(self):
        from tests.layout_check import settle
        self.main_theme = "blue"      # a rail: 1920 × 1080 is wide (Gold: ThreePartsTests)
        app, panel = self.gloves()
        from windhover.ui.upgrade_panel import PART_GAP
        app.main_window.resize(1920, 1080)
        settle()
        self.assertEqual(panel.arrangement, "wide")
        narrow = panel.part2.width()
        panel.more_stats.click()           # longer names come in: the part may widen
        settle()
        self.assertGreaterEqual(panel.part2.width(), narrow)
        # the results take what's left
        self.assertEqual(panel.part3.width(), panel.parts_room() - panel.part1.width()
                         - panel.part2.width() - 4 * PART_GAP - 2)
        panel.more_stats.click()
        settle()
        self.assertEqual(panel.part2.width(), narrow)
        # a resize changes the scale only, never the names' room by itself
        app.main_window.resize(1920, 1080)
        settle()
        self.assertEqual(panel.part2.width(), narrow)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class OneScaleTests(PanelBase):
    """v1.0.0.12 (the maintainer's decision of 2026-12-11): an Add line's gain is what it adds to
    the plain item in % of the build as it is now, the scale of Keep and of the listings.
    The fake build has 100,000 EHP as worn and 95,000 with the plain item."""

    @tests.needs_regex_data
    def test_an_add_gain_is_in_percent_of_the_build_as_worn(self):
        app, panel = self.open(mode="keep")                         # Ring 2
        self.ranked(app, panel)
        life = next(line for key, line in panel.stat_lines.items()
                    if key.endswith("|+# to maximum Life"))
        m = life.result.measure
        self.assertEqual(m.base["TotalEHP"], 100_000.0)
        self.assertAlmostEqual(m.pct("TotalEHP"), 1.9)              # 1,900 of 100,000
        self.assertAlmostEqual(life.result.gain, 0.95)              # the goal: DPS + EHP / 2
        self.assertIn("EHP +1.90 % (in % of your build as it is now, like Keep)",
                      life.tick.toolTip())
        self.assertEqual(m.dps_base, 1_000_000.0)                   # DPS likewise
        # Keep is on the same scale (its own "of what the build has now")
        es = next(line for line in panel.keep_lines.values()
                  if "Energy Shield" in line.result.candidate.text)
        self.assertAlmostEqual(es.result.measure.pct("TotalEHP"), 6.0)
        # and so are the weights: gain per point, one power of ten for Keep and Add
        weights = panel.measured.weights
        self.assertAlmostEqual(weights[life.result.candidate.key],
                               upgrade_readable(0.95 / life.result.candidate.typical_value
                                                * panel.measured.scale))
        self.assertEqual(self.transport.requests, [])


    def test_a_line_counted_as_on_a_plain_base_says_so(self):
        """v1.0.0.18: on an armour piece a line whose defensive part reads higher on top of the
        worn item is counted as on a plain copy of the base; its note and tooltip say so."""
        from windhover.pob import upgrade
        from windhover.pob.goals import Goal, Measure
        from windhover.ui.upgrade_panel import StatLine
        self.make_app()
        before = {"TotalEHP": 100_000.0}
        cand = upgrade.Candidate("+#% of Armour also applies to Elemental Damage", "suffix",
                                 "+41% of Armour also applies to Elemental Damage", (41,),
                                 30.0, 50.0, "explicit.applies", typical_value=41.0)
        res = upgrade.StatResult(
            cand, Measure(before, {"TotalEHP": 111_560.0}, 1000.0, 1000.0),
            bare=Measure({"TotalEHP": 40_000.0}, {"TotalEHP": 40_370.0}, 900.0, 900.0,
                         base=before, dps_base=1000.0),
            on_worn=True, plain_bound=True)
        upgrade.rank_stats([res], Goal("both"))
        self.assertAlmostEqual(res.gain, 0.185)
        line = StatLine(res)
        self.addCleanup(lambda: [w.deleteLater() for w in line.widgets()])
        self.assertEqual(line.reason, upgrade.PLAIN_BOUND_NOTE)
        # v1.0.0.20: a chip instead of a grey line under the stat, the reason in its tooltip
        self.assertEqual(line.chip.text(), "plain base")
        self.assertIn("Counted as on a plain copy of the base", line.chip.toolTip())
        tip = line.tick.toolTip()
        self.assertIn("Counted as on a plain copy of the base (EHP +0.37 % there)", tip)
        self.assertIn("on top of your item it would read +5.8", tip)
        self.assertIn("Its DPS part is as measured on your item.", tip)


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class BestMixPanelTests(PanelBase):
    """Best mix (v0.51.0, Part 1): the mode switch, the weights from the measured gains, a
    changed weight and the least sum in the query, must-have stats outside the weighted
    group, one search and one fetch per click, the ?q= address equal to the query sent, and
    a refused search said plainly with the normal search offered, never retried."""

    def mix_panel(self, transport=None):
        app, panel = self.open(transport=transport)
        self.ranked(app, panel)
        panel.set_mode("mix")
        return app, panel

    def browser(self):
        from unittest import mock
        self.opened = []
        patcher = mock.patch("PySide6.QtGui.QDesktopServices.openUrl",
                             side_effect=lambda url: self.opened.append(
                                 bytes(url.toEncoded()).decode("ascii")) or True)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def decoded(url):
        from urllib.parse import parse_qs, urlsplit
        return json.loads(parse_qs(urlsplit(url).query)["q"][0])

    def test_the_mode_switch_shows_weights_instead_of_at_least_n(self):
        app, panel = self.open()
        self.ranked(app, panel)
        self.assertFalse(panel.count_row.isHidden())
        self.assertTrue(panel.weight_head.isHidden())
        panel.mode_box.button("mix").click()
        self.assertEqual(panel.mode, "mix")
        self.assertTrue(panel.count_row.isHidden())
        self.assertFalse(panel.mix_row.isHidden())
        self.assertFalse(panel.weight_head.isHidden())
        # v0.53.0: every shown stat has its weight; those behind "Show N more" none
        for key, line in panel.stat_lines.items():
            self.assertEqual(line.weight.isHidden(), not panel._stat_shown(key), key)
        panel.mode_box.button("normal").click()
        self.assertTrue(panel.mix_row.isHidden())
        self.assertFalse(panel.count_row.isHidden())
        self.assertEqual(self.transport.requests, [])

    def test_weights_come_from_the_measured_gains(self):
        app, panel = self.mix_panel()
        # the fake: a Critical line adds 4 % DPS (Balanced goal: 4 points), a Life line
        # 2 % EHP (1 point), Fire Resistance covers 5 % missing (10 points)
        per_point = {}
        for r in panel.stat_results:
            if r.counted and r.score > 0 and r.candidate.typical_value:
                per_point[r.candidate.key] = r.score / r.candidate.typical_value
        top = max(per_point.values())
        self.assertTrue(10 <= top * panel.measured.scale < 100)
        for key, raw in per_point.items():
            self.assertEqual(panel.weight_of(key), upgrade_readable(raw * panel.measured.scale))
            self.assertEqual(panel.stat_lines[key].weight.value(), panel.weight_of(key))
        zero = [r.candidate.key for r in panel.stat_results if r.score <= 0]
        self.assertTrue(zero)
        self.assertTrue(all(panel.weight_of(k) == 0 for k in zero))

    def test_a_changed_weight_the_least_sum_and_musts_in_the_query(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.mix_panel()
        weighted = [k for k in panel.stat_lines if panel.weight_of(k) > 0]
        self.assertEqual(len(weighted), 2)       # the fake: fire resistance and life
        first, second = (panel.stat_lines[k] for k in weighted)
        third = next(line for k, line in panel.stat_lines.items()
                     if k not in weighted and line.result.candidate.minimum is not None)
        for line in (first, second):
            line.tick.setChecked(True)
        measured = panel.least_total()
        second.weight.set_value(77)
        panel._weight_set(second.result.candidate.key, 77)
        third.must.setChecked(True)
        q = uq.build_upgrade_query(panel.current_search()).to_json()
        weight, required = q["query"]["stats"]
        self.assertEqual(weight["type"], "weight")
        weights = {f["id"]: f["value"]["weight"] for f in weight["filters"]}
        self.assertEqual(weights[second.result.candidate.stat_id], 77)
        self.assertEqual(weights[first.result.candidate.stat_id],
                         panel.weight_of(first.result.candidate.key))
        must_id = third.result.candidate.stat_id
        self.assertNotIn(must_id, weights)                       # no measured weight
        self.assertEqual(required["type"], "and")
        self.assertIn(must_id, [f["id"] for f in required["filters"]])
        # v0.72.0: a must's weight counts too: given one, it is required and weighted
        self.assertTrue(third.weight.isEnabled())
        panel._weight_set(third.result.candidate.key, 5)
        both = uq.build_upgrade_query(panel.current_search()).to_json()["query"]["stats"]
        self.assertIn(must_id, [f["id"] for f in both[0]["filters"]])
        self.assertIn(must_id, [f["id"] for f in both[1]["filters"]])
        panel._weight_set(third.result.candidate.key, None)
        self.assertTrue(third.minimum.isEnabled() or third.result.candidate.minimum is None)
        self.assertFalse(first.minimum.isEnabled())              # weighted: no minimum
        self.assertEqual(q["sort"], {"statgroup.0": "desc"})
        # the least sum: the default, then the user's
        default = panel.least_total()
        self.assertGreater(default, 0)
        self.assertEqual(weight["value"], {"min": default if not float(default).is_integer()
                                           else int(default)})
        self.assertIn("% for your goal", panel.total_gain.text())
        panel.total_field.set_value(500)
        panel._total_set()
        q = uq.build_upgrade_query(panel.current_search()).to_json()
        self.assertEqual(q["query"]["stats"][0]["value"], {"min": 500})
        panel._reset_weights()
        self.assertEqual(panel.least_total(), measured)
        self.assertEqual(panel.weight_of(second.result.candidate.key),
                         panel.measured.weights[second.result.candidate.key])
        self.assertEqual(self.transport.requests, [])            # nothing sent meanwhile

    def test_one_click_one_weighted_search_and_one_fetch(self):
        app, panel = self.mix_panel(Transport(self._ok(search_answer()), pseudo=400))
        panel.search_button.click()
        self.compared(app, panel)
        self.assertEqual((self.transport.count("/search/"), self.transport.count("/fetch/")),
                         (1, 1))
        body = next(b for b, u in zip(self.transport.bodies, self.transport.requests)
                    if "/search/" in u)
        self.assertEqual(body["query"]["stats"][0]["type"], "weight")
        self.assertEqual(body["sort"], {"statgroup.0": "desc"})
        self.assertEqual(body["engine"], "new")
        self.assertEqual(len(panel.listings), 10)
        self.assertEqual(panel.listings[0].listing.weight_sum, 400.0)
        self.assertTrue(panel.count_text.startswith(              # v1.0.0.13
            "40 found · sorted by the weighted sum on the site · 10 fetched · "),
            panel.count_text)
        # v1.0.0.19: the Sum column is hidden at first; each listing's sum is in its tooltip,
        # a whole number with grouping
        self.assertTrue(panel.sum_head.isHidden())
        first = next(w for w in panel.findChildren(type(panel.list_box))
                     if hasattr(w, "result") and w.result is panel.listings[0])
        self.assertIn("weighted sum: 400 (", first.gain.toolTip())
        panel.more_button.setChecked(True)
        panel.sum_box.setChecked(True)                # More filters → Sum column
        self.assertFalse(panel.sum_head.isHidden())
        self.assertEqual(self.transport.count("/search/"), 1)     # showing it sends nothing
        from windhover.ui.upgrade_panel import ListingRow
        tips = [row.gain.toolTip() for row in panel.findChildren(ListingRow)]
        self.assertTrue(all("weighted sum" in tip for tip in tips), tips[:1])
        panel.more_results.click()
        self.settle(app, panel, lambda: len(panel.listings) == 12)
        self.assertEqual(self.transport.count("/fetch/"), 2)
        self.assertEqual(self.transport.count("/search/"), 1)

    def test_the_address_is_the_query_sent_and_opening_it_sends_nothing(self):
        app, panel = self.mix_panel()
        self.browser()
        panel.open_button.click()                     # before any search: the panel's query
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.decoded(self.opened[0])["query"]["stats"][0]["type"], "weight")
        self.assertEqual(self.transport.requests, [])
        panel.search_button.click()
        self.compared(app, panel)
        requests = list(self.transport.requests)
        sent = next(b for b, u in zip(self.transport.bodies, self.transport.requests)
                    if "/search/" in u)
        panel.open_button.click()
        self.assertEqual(len(self.opened), 2)
        self.assertTrue(self.opened[1].startswith(
            "https://www.pathofexile.com/trade2/search/poe2/"))
        self.assertEqual(self.decoded(self.opened[1]), sent)
        self.assertEqual(self.transport.requests, requests)      # the click sent nothing
        # the normal search's address is its sent query too
        panel.set_mode("normal")
        panel.search_button.click()
        self.compared(app, panel)
        sent = [b for b, u in zip(self.transport.bodies, self.transport.requests)
                if "/search/" in u][-1]
        panel.open_button.click()
        self.assertEqual(self.decoded(self.opened[2]), sent)

    def test_a_refused_search_is_said_plainly_and_never_retried(self):
        from tests.pricing_fakes import ok
        refusal = ok({"error": {"code": 2, "message": "Invalid query"}}, status=400)
        app, panel = self.mix_panel(Transport(refusal))
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.search_button.isEnabled()
                    and app.upgrade_service().search_job is None)
        self.assertFalse(panel.refused_box.isHidden())
        self.assertIn("refused the Best mix search", panel.refused_text.text())
        self.assertIn("“Invalid query” (HTTP 400, code 2", panel.refused_text.text())
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertEqual(self.transport.count("/fetch/"), 0)
        _wait_for(lambda: False, 0.3)                            # nothing more by itself
        self.assertEqual(self.transport.count("/search/"), 1)
        panel.normal_button.click()
        self.assertEqual(panel.mode, "normal")
        self.assertTrue(panel.refused_box.isHidden())
        self.assertEqual(self.transport.count("/search/"), 1)    # switching sends nothing

    # ---- v0.62.5: the maintainer's report of 2026-12-10 ("Too many filters for one search") ----

    TOO_COMPLEX = {"error": {"code": 2, "message": "Query is too complex. Please reduce the "
                             "amount of filters used.\nLogging in will increase this limit."}}

    def test_only_ticked_weighted_shown_rows_go_into_the_group(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.mix_panel()
        panel._toggle_more_stats()                    # every stat shown, then untick all
        for line in panel.stat_lines.values():
            line.tick.setChecked(False)
        keep = next(k for k in panel.stat_lines if panel.weight_of(k) > 0)
        panel.stat_lines[keep].tick.setChecked(True)
        panel._toggle_more_stats()                    # the rest hidden again
        search = panel.current_search()
        q = uq.build_upgrade_query(search).to_json()
        ids = [f["id"] for f in q["query"]["stats"][0]["filters"]]
        self.assertEqual(ids, [panel.stat_lines[keep].result.candidate.stat_id])
        for key, line in panel.stat_lines.items():
            # an unticked row's weight is dimmed (disabled); the ticked one's isn't
            self.assertEqual(line.weight.isEnabled(), key == keep, key)
        # a hidden stat with a measured weight never goes in, ticked or not
        hidden = panel.hidden_stats()
        self.assertTrue(all(panel.stat_lines[k].result.candidate.stat_id not in ids
                            for k in hidden))

    def test_the_address_and_the_search_come_from_one_function(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.mix_panel()
        self.browser()
        panel.max_price.set_value(5)                  # a divine max: converted the same way
        panel._options_changed()
        panel.open_button.click()
        before = self.decoded(self.opened[0])
        rates = None                                  # no saved rates in the test
        self.assertEqual(before, uq.query_to_send(panel.current_search(), rates)[0].to_json())
        panel.search_button.click()
        self.compared(app, panel)
        sent = next(b for b, u in zip(self.transport.bodies, self.transport.requests)
                    if "/search/" in u)
        panel.open_button.click()
        self.assertEqual(self.decoded(self.opened[1]), sent)

    def test_the_sites_own_words_and_code_and_the_trade_log(self):
        from tests.pricing_fakes import ok
        app, panel = self.mix_panel(Transport(ok(self.TOO_COMPLEX, status=400)))
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.search_button.isEnabled()
                    and app.upgrade_service().search_job is None)
        text = panel.refused_text.text()
        self.assertIn("“Query is too complex. Please reduce the amount of filters used. "
                      "Logging in will increase this limit.”", text)
        self.assertIn("HTTP 400, code 2", text)
        from windhover.pricing import upgrade_query as uq
        summary = uq.filter_summary(uq.build_upgrade_query(panel.current_search()))
        self.assertIn(f"Sent: {summary}.", text)
        self.assertIn("weighted stat", summary)
        self.assertIn("category", summary)
        self.assertIn("Open in browser", text)
        self.assertNotIn("Too many filters for one search: untick", text)
        log = (self.settings_path.parent / "trade_rate_limits.log").read_text(encoding="utf-8")
        entry = json.loads(log.strip().splitlines()[-1])
        self.assertEqual(entry["status"], 400)
        self.assertEqual(json.loads(entry["error_answer"]), self.TOO_COMPLEX["error"])
        self.assertEqual(entry["error_message"], self.TOO_COMPLEX["error"]["message"])
        self.assertIsInstance(entry["filters"], int)
        self.assertNotIn("query", log)
        self.assertNotIn("explicit.", log)            # never the query's stats

    def test_a_refused_search_is_held_for_a_minute_then_sent_again(self):
        """1.0.6.2 (the user's request for 1.0.7, replacing v0.71.3's "each click sends it"):
        the trade client holds a search the site refused for a minute, as the price window
        does; a click within it sends nothing and says so calmly (the red note goes), after
        it the same search is sent and the site's real answer shown again."""
        from tests.pricing_fakes import ok
        from windhover.ui.upgrade_service import HELD_NOTE
        app, panel = self.mix_panel(Transport(ok(self.TOO_COMPLEX, status=400)))
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.search_button.isEnabled()
                    and app.upgrade_service().search_job is None)
        self.assertFalse(panel.refused_box.isHidden())
        self.assertIn(HELD_NOTE.strip(), panel.refused_text.text())
        panel.search_button.click()                   # the same search within the minute
        self.settle(app, panel, lambda: panel.search_button.isEnabled()
                    and app.upgrade_service().search_job is None)
        self.assertEqual(self.transport.count("/search/"), 1)     # nothing sent
        self.assertTrue(panel.refused_box.isHidden())  # the old red note is gone
        self.assertIn("didn't accept this exact search a moment ago",
                      panel.search_note.text())
        client = app.trade_client()                    # the minute ends
        client._refused = {k: client.clock() - 1 for k in client._refused}
        panel.search_button.click()
        self.settle(app, panel, lambda: panel.search_button.isEnabled()
                    and app.upgrade_service().search_job is None)
        self.assertEqual(self.transport.count("/search/"), 2)
        self.assertFalse(panel.refused_box.isHidden())
        self.assertFalse(hasattr(app.upgrade_service(), "too_complex_at"))

    def test_more_filters_than_the_site_takes_are_counted_and_not_sent(self):
        from windhover.pricing import upgrade_query as uq
        from windhover.pob import upgrade
        app, panel = self.open()
        self.ranked(app, panel)
        panel._toggle_more_stats()
        for line in panel.stat_lines.values():
            line.tick.setChecked(True)
        count = uq.filter_count(uq.build_upgrade_query(panel.current_search()))
        rules = upgrade.rules()
        old = rules.mix_max_filters
        rules.mix_max_filters = count - 1
        try:
            panel.search_button.click()
        finally:
            rules.mix_max_filters = old
        self.assertIn(f"this search has {count} filters: ", panel.search_note.text())
        self.assertIn(f"never sends more than {count - 1}", panel.search_note.text())
        self.assertEqual(self.transport.requests, [])

    def test_a_mix_without_weights_is_not_sent(self):
        app, panel = self.mix_panel()
        for key, line in panel.stat_lines.items():
            line.tick.setChecked(False)
        panel.search_button.click()
        self.assertIn("at least one ticked stat", panel.search_note.text())
        self.assertEqual(self.transport.requests, [])
        self.assertIn("Tick at least one", panel.mix_note.text())

    def test_three_themes_and_three_sizes_settle_in_mix_mode(self):
        app, panel = self.mix_panel(Transport(self._ok(search_answer()), pseudo=400))
        panel.search_button.click()
        self.compared(app, panel)
        UpgradePanelTests.check_layout(self, app, panel)
        for key, line in panel.stat_lines.items():
            self.assertEqual(line.weight.isHidden(), not panel._stat_shown(key))
            if line.weight.isVisible():
                self.assertGreaterEqual(line.weight.width(), 40)

    def test_one_trade_job_at_a_time_in_mix_mode(self):
        app, panel = self.mix_panel()
        app._search_job = object()
        panel.search_button.click()
        self.assertIn("price check search is running", panel.search_note.text())
        self.assertEqual(self.transport.requests, [])
        app._search_job = None


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class MixesTests(PanelBase):
    """The Mixes table (v0.52.0, Part 2): every search remembered for the slot in memory,
    one row each with its summary, shown again from memory without a request, copied back
    into the panel, the best by value marked, at most 10 rows, cleared when the build
    changes."""

    def searched(self, app, panel, price):
        panel.max_price.set_value(price)
        panel._options_changed()
        panel.search_button.click()
        self.compared(app, panel)

    def test_what_a_row_means_is_the_headings_tooltip(self):
        """v1.0.0.28: "Each row names one listing…" was a permanent line under the table."""
        from PySide6.QtWidgets import QLabel
        from windhover.ui.upgrade_panel import MIXES_LEGEND
        app, panel = self.open()
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        self.assertFalse(panel.mixes_box.isHidden())
        self.assertIn(MIXES_LEGEND, panel.mixes_title.toolTip())
        self.assertFalse(any(MIXES_LEGEND in w.text() for w in panel.findChildren(QLabel)))

    def test_every_search_is_a_row_and_a_click_shows_it_again_without_a_request(self):
        app, panel = self.open()
        self.ranked(app, panel)
        self.assertTrue(panel.mixes_box.isHidden())          # nothing searched yet
        self.searched(app, panel, 3)
        first = panel.shown_mix
        self.assertEqual(len(panel.mix_rows()), 1)
        panel.set_mode("mix")
        self.searched(app, panel, 5)
        rows = panel.mix_rows()
        self.assertEqual(len(rows), 2)
        self.assertFalse(panel.mixes_box.isHidden())
        names = [r.mix.name for r in rows]                     # newest first
        self.assertTrue(names[0].endswith("max 5 div") and names[1].endswith("max 3 div"),
                        names)
        # v0.52.1: the mode is a tag before the name, not a "Mix: " prefix
        self.assertFalse(any(n.startswith("Mix") for n in names), names)
        self.assertEqual([r.tag.text() for r in rows], ["Best mix", "Normal"])
        self.assertEqual([r.tag.property("role") for r in rows], ["badge", "badge"])
        self.assertEqual(rows[0].tag.sizeHint().width(), rows[1].tag.sizeHint().width())
        self.assertTrue(rows[0].name.text().endswith(names[0]))
        cells = [c.text() for c in rows[1].cells]
        self.assertEqual(cells[3], "10 of 10")                 # checked
        self.assertTrue(cells[0].startswith("+"), cells)       # the fake's gain
        requests = list(self.transport.requests)
        rows[1].mousePressEvent(_LeftPress())
        self.assertIs(panel.shown_mix, first)
        self.assertIs(panel.listings, first.listings)
        self.assertEqual(len(panel.listings), 10)
        # v1.0.0.19: said in the results' heading, not as a note that read like an error
        self.assertTrue(panel.results_title.text().startswith("Normal · "))
        self.assertTrue(panel.results_title.text().endswith(" · kept from earlier"))
        self.assertIn("nothing was sent", panel.results_title.toolTip())
        self.assertEqual(panel.search_note.text(), "")
        self.assertEqual(self.transport.requests, requests)    # no new request
        self.assertEqual(panel.searched_mode, "normal")
        chosen = [r for r in panel.mix_rows() if r.property("chosen")]
        self.assertEqual([r.mix for r in chosen], [first])
        # Load 10 more on the shown older search: one fetch, into that mix
        panel.more_results.click()
        self.settle(app, panel, lambda: len(first.listings) == 12)
        self.assertEqual(self.transport.count("/fetch/"), len(
            [u for u in requests if "/fetch/" in u]) + 1)
        self.assertEqual(self.transport.count("/search/"), 2)

    # ---- an answer that comes after the panel moved on (review finding BB-4) ----

    def held_search(self):
        """The panel on Ring 2 with a trade site whose answers can be held back
        (`self.transport.open`)."""
        app, panel = self.open(transport=HeldTransport(self._ok(search_answer(n=40))))
        self.ranked(app, panel)
        return app, panel

    def answered(self, app, panel):
        self.transport.open.set()
        self.settle(app, panel, lambda: app.upgrade_service().search_job is None
                    and app._pob_job is None and not app._pob_tasks)

    def kept(self, app, panel, slot):
        service = app.upgrade_service()
        return service.mixes(service.targets(panel.details)[slot])

    def test_a_search_answered_after_another_slot_was_picked_stays_with_its_slot(self):
        app, panel = self.held_search()
        self.transport.open.clear()
        panel.search_button.click()
        panel.open_for("Gloves")
        self.answered(app, panel)
        self.assertEqual(panel.target.slot, "Gloves")
        self.assertEqual(panel.listings, [])                   # the ring's aren't gloves
        self.assertIsNone(panel.shown_mix)
        self.assertTrue(panel.search_button.isEnabled())
        self.assertIn("Ring 2", panel.search_note.text())
        self.assertEqual(self.kept(app, panel, "Gloves"), [])
        kept = self.kept(app, panel, "Ring 2")
        self.assertEqual([len(m.listings) for m in kept], [10])
        self.assertEqual(kept[0].mode, "normal")
        requests = list(self.transport.requests)               # back to the ring: its row
        panel.open_for("Ring 2")
        panel.show_mix(kept[0])
        self.compared(app, panel)
        self.assertEqual(self.transport.requests, requests)

    def test_the_list_isnt_built_again_for_every_compared_listing(self):
        """Review finding BB-9: each of the ten comparisons rebuilt the whole list, the
        longer the slower; now at most four times a second, and once at the end."""
        app, panel = self.open(transport=Transport(self._ok(search_answer(n=40))))
        self.ranked(app, panel)
        built = []
        refill = panel._refill

        def counted():
            built.append(sum(r.measure is not None for r in panel.listings))
            refill()
        panel._refill = counted
        panel.search_button.click()
        started = time.monotonic()
        self.compared(app, panel)
        took = time.monotonic() - started
        self.assertEqual(built[-1], 10)                 # the last one has them all
        self.assertLessEqual(len(built), 4 + took / 0.25)
        self.assertLess(len(built), 10)
        self.assertFalse(panel.refill_timer.isActive())
        from windhover.ui.upgrade_panel import ListingRow
        rows = [w for w in panel.list_box.findChildren(ListingRow) if not w.isHidden()]
        self.assertEqual(len(rows) + panel.hidden_worse(), 10)

    def test_the_slot_picked_again_keeps_its_own_stats(self):
        """Review finding BB-1: a slot already measured, another one picked, the first again
        before that was measured: the other slot's stats landed under the first one."""
        app, panel = self.open(mode="slowbuild")
        self.ranked(app, panel)
        names = [r.candidate.text for r in panel.stat_results]
        panel.open_for("Gloves")
        panel.open_for("Ring 2")
        self.settle(app, panel, lambda: app._pob_job is None and not app._pob_tasks)
        self.assertEqual(panel.target.slot, "Ring 2")
        self.assertEqual([r.candidate.text for r in panel.stat_results], names)
        self.assertNotIn("Cancelled", panel.stats_status.text())
        panel.open_for("Gloves")                               # and still measured on a pick
        self.ranked(app, panel)
        self.assertNotEqual([r.candidate.text for r in panel.stat_results], names)

    def test_ten_more_while_comparing_leave_no_listing_uncompared(self):
        """Review findings BB-3 and G: "Load 10 more" dropped the comparisons still waiting."""
        app, panel = self.open(mode="slowbuild",
                               transport=Transport(self._ok(search_answer(n=40))))
        self.ranked(app, panel)
        panel.search_button.click()
        self.settle(app, panel, lambda: len(panel.listings) == 10
                    and any(r.measure is not None for r in panel.listings))
        waiting = [r for r in panel.listings if r.measure is None]
        self.assertTrue(waiting)                               # still comparing
        panel.more_results.click()
        self.settle(app, panel, lambda: len(panel.listings) == 20
                    and app._pob_job is None and not app._pob_tasks)
        self.assertEqual([r for r in panel.listings if r.measure is None and not r.problem], [])

    def test_ten_more_go_to_the_search_they_were_asked_for(self):
        app, panel = self.held_search()
        self.searched(app, panel, 3)
        first = panel.shown_mix
        self.searched(app, panel, 5)
        second = panel.shown_mix
        self.transport.open.clear()
        panel.more_results.click()
        panel.show_mix(first)
        self.answered(app, panel)
        self.assertIs(panel.shown_mix, first)
        self.assertEqual((len(first.listings), first.more_fetches), (10, 0))
        self.assertEqual((len(second.listings), second.more_fetches), (20, 1))
        self.assertEqual(len(second.rows), 20)
        self.assertTrue(panel.more_results.isEnabled())
        self.transport.open.clear()                            # and with another slot
        panel.more_results.click()
        panel.open_for("Gloves")
        self.answered(app, panel)
        self.assertEqual(panel.listings, [])
        self.assertEqual(len(first.listings), 20)

    def test_the_best_by_value_is_marked(self):
        app, panel = self.open()
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        self.searched(app, panel, 4)
        from windhover.pob import upgrade
        floor = panel.slot_floor()
        # in the order the searches were made (the table shows the newest first): of two
        # searches with the same best value the earlier one keeps the mark
        mixes = app.upgrade_service().mixes(panel.target)
        self.assertEqual(len(mixes), 2)
        summaries = [upgrade.mix_summary(m.listings, floor=floor) for m in mixes]
        marked = [r for r in panel.mix_rows() if r.name.text().startswith("★")]
        best = upgrade.best_mix(summaries)
        if best is None:
            self.assertEqual(marked, [])
        else:
            self.assertEqual([r.mix for r in marked], [mixes[best]])
            self.assertIn("best mix by value", marked[0].name.toolTip())

    def test_a_row_shows_one_listings_gain_price_and_value(self):
        """v1.0.0.14: the row's three numbers belong to one listing, its best by value (they
        came from three listings: the README's +11.5 beside 12 ex); one price floor for all
        the slot's searches; the column is called Best."""
        from windhover.pob import upgrade
        from windhover.ui.upgrade_panel import MIX_COLUMNS, listing_name
        self.assertEqual([c[0] for c in MIX_COLUMNS], ["Best", "Price", "%/div", "Checked"])
        app, panel = self.open()
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        first = panel.shown_mix
        self.searched(app, panel, 4)
        second = panel.shown_mix
        self.assertIsNot(first, second)

        def put(mix, numbers):
            for i, result in enumerate(mix.listings):
                gain, price = numbers.get(i, (0.0, None))
                result.gain, result.price, result.broken = gain, price, []
        put(first, {0: (20.0, 1.0), 1: (12.0, 0.2)})
        put(second, {5: (1.1, 0.001)})
        panel._refill()
        self.assertAlmostEqual(panel.value_floor, 0.02)        # over both searches together
        rows = {r.mix.query_key: r for r in panel.mix_rows()}
        one, two = rows[first.query_key], rows[second.query_key]
        best = first.listings[1]
        shown = next(r for r in first.rows if r.listing is best.listing).shown[0]
        self.assertEqual([c.text() for c in one.cells[:3]], ["+12.0", shown, "60"])
        self.assertTrue(one.name.text().startswith("★"))       # 60 beats 1.1 / 0.02 = 55
        self.assertFalse(two.name.text().startswith("★"))
        self.assertEqual([two.cells[0].text(), two.cells[2].text()], ["+1.1", "1,100"])
        tip = one.cells[0].toolTip()
        self.assertIn("Best listing (by value): +12.0 % " + listing_name(best.listing), tip)
        self.assertIn("Highest gain: +20.0 % " + listing_name(first.listings[0].listing), tip)
        self.assertIn(tip, one.name.toolTip())
        self.assertIn("Right now: prices under", one.cells[2].toolTip())
        self.assertIn("Right now: prices under", panel.sort_box.button("value").toolTip())
        # the results' own values are ranked with the same floor
        self.assertAlmostEqual(second.listings[5].value, 55.0)
        # no prices yet (a league's first hours): the largest gain, no value
        put(first, {3: (7.0, None), 4: (2.0, None)})
        panel._refill()
        one = next(r for r in panel.mix_rows() if r.mix is first)
        self.assertEqual([one.cells[0].text(), one.cells[2].text()], ["+7.0", "–"])
        self.assertIn("none has a value yet", one.cells[0].toolTip())

    def test_the_same_search_again_refreshes_its_row(self):
        """v1.0.0.15: a kept search is what was asked. The same search again takes its row
        (moved to the top, the new run's listings); a changed minimum is another search;
        a mix's settings copied back ask the same thing."""
        app, panel = self.open()
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        first = panel.shown_mix
        self.assertEqual(first.query_key, panel.intent_key(panel.current_search()))
        self.assertNotEqual(first.query_key, first.sent.key())
        self.searched(app, panel, 4)
        second = panel.shown_mix
        self.searched(app, panel, 3)                       # the first one again
        again = panel.shown_mix
        rows = panel.mix_rows()
        self.assertEqual([r.mix for r in rows], [again, second])   # one row, at the top
        self.assertIsNot(again, first)
        self.assertEqual(again.query_key, first.query_key)
        self.assertEqual((again.runs, second.runs), (2, 1))
        self.assertIsNot(again.listings, first.listings)   # the new run's listings
        self.assertEqual(len(again.listings), 10)
        self.assertRegex(rows[0].name.toolTip(),
                         r"Searched again \d\d:\d\d \(2 times\): the row shows the latest")
        self.assertRegex(rows[1].name.toolTip(), r"Searched \d\d:\d\d\.")
        # a changed minimum asks for something else: a new row
        key = next(k for k in panel.stat_lines if panel.ticks.get(k))
        panel._minimum_set(key, (panel.minimums.get(key) or 0) + 7)
        panel.search_button.click()
        self.compared(app, panel)
        third = panel.shown_mix
        self.assertEqual([r.mix for r in panel.mix_rows()], [third, again, second])
        self.assertNotEqual(third.query_key, again.query_key)
        # a mix's settings copied back: the same key, so Search would refresh that row
        panel.copy_mix(second)
        self.assertEqual(panel.intent_key(panel.current_search()), second.query_key)
        panel.search_button.click()
        self.compared(app, panel)
        self.assertEqual(len(panel.mix_rows()), 3)
        self.assertEqual(panel.mix_rows()[0].mix.runs, 2)

    def test_the_same_search_at_other_rates_is_one_row(self):
        """The max price is sent as exalted orbs at the hour's rates, so the same search an
        hour later was another query and another row (until v1.0.0.14)."""
        from windhover.pricing.prices import PriceTable
        app, panel = self.open()
        self.ranked(app, panel)
        panel.currency.setCurrentIndex(panel.currency.findData("divine"))

        def rates(exalted):
            table = PriceTable("ggg_exchange", "League", "currency", "Divine Orb",
                               {"Exalted Orb": exalted}, {}, 0.0)
            app.price_cache().table = lambda *a, **k: (table, False)
        rates(400.0)
        self.searched(app, panel, 5)
        first = panel.shown_mix
        rates(450.0)
        self.searched(app, panel, 5)
        again = panel.shown_mix
        self.assertNotEqual(first.sent.key(), again.sent.key())    # 2,000 ex, then 2,250 ex
        self.assertEqual(first.query_key, again.query_key)
        self.assertEqual([r.mix for r in panel.mix_rows()], [again])
        self.assertEqual(again.runs, 2)
        self.assertIs(again.sent, app.upgrade_service().last_sent)  # its ↗: the latest query

    def test_copying_a_mix_back_restores_its_stats_and_filters(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open()
        self.ranked(app, panel)
        panel.set_mode("mix")
        keys = [k for k in panel.stat_lines if panel.weight_of(k) > 0]
        panel._weight_set(keys[0], 55)
        panel.total_field.set_value(123)
        panel._total_set()
        self.searched(app, panel, 5)
        mix = panel.shown_mix
        sent = uq.build_upgrade_query(panel.current_search()).to_json()
        # change everything, then copy back
        panel.set_mode("normal")
        for line in panel.stat_lines.values():
            line.tick.setChecked(False)
        panel._weight_set(keys[0], 2)
        panel.max_price.set_value(99)
        panel.corrupted.setCurrentIndex(panel.corrupted.findData("no"))
        panel._options_changed()
        requests = list(self.transport.requests)
        panel.copy_button.click()
        self.assertEqual(panel.mode, "mix")
        self.assertEqual(panel.weight_of(keys[0]), 55)
        self.assertEqual(panel.least_total(), 123)
        self.assertEqual(panel.max_price.value(), 5)
        self.assertEqual(panel.corrupted.currentData(), "any")
        self.assertEqual(panel.stat_lines[keys[0]].weight.value(), 55)
        self.assertEqual(uq.build_upgrade_query(panel.current_search()).to_json(), sent)
        self.assertIn("copied into the panel", panel.search_note.text())
        self.assertEqual(self.transport.requests, requests)    # copying sends nothing
        self.assertIs(panel.shown_mix, mix)

    def test_at_most_ten_rows_the_oldest_goes_first(self):
        app, panel = self.open()
        self.ranked(app, panel)
        for price in range(1, 12):
            self.searched(app, panel, price)
        mixes = app.upgrade_service().mixes(panel.target)
        self.assertEqual(len(mixes), 10)
        self.assertEqual(len(panel.mix_rows()), 10)
        self.assertTrue(mixes[0].name.endswith("max 2 div"), mixes[0].name)
        self.assertTrue(mixes[-1].name.endswith("max 11 div"))
        # the same query again replaces its row (from the cache), it doesn't add one
        self.searched(app, panel, 11)
        self.assertEqual(len(app.upgrade_service().mixes(panel.target)), 10)
        self.assertEqual(self.transport.count("/search/"), 11)

    def test_the_mixes_are_cleared_when_the_build_changes(self):
        app, panel = self.open()
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        service = app.upgrade_service()
        self.assertEqual(len(service.mixes(panel.target)), 1)
        comparer, _problem = app.pob_comparer()
        comparer.set_sets({"item": "2"})                       # another item set: new numbers
        self.assertEqual(service.mixes(panel.target), [])
        panel.close_sheet()
        panel.open_for("Ring 2")
        self.assertTrue(panel.mixes_box.isHidden())
        self.assertEqual(panel.listings, [])
        self.assertIsNone(panel.shown_mix)

    def test_a_goal_change_judges_the_kept_mixes_again(self):
        from windhover.pob.goals import Floor, Goal
        app, panel = self.open()
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        old = panel.shown_mix
        self.searched(app, panel, 4)
        panel.editor.set_goal(Goal("both", floors=[Floor("Life", 1950.0)]), {})
        panel.editor._sync()
        self.assertTrue(all(r.broken for r in old.listings))   # the fake ring takes life
        old_row = next(r for r in panel.mix_rows() if r.mix is old)
        self.assertEqual(old_row.cells[0].text(), "–")

    def test_three_themes_and_three_sizes_settle_with_mixes(self):
        app, panel = self.open()
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        panel.set_mode("mix")
        self.searched(app, panel, 5)
        UpgradePanelTests.check_layout(self, app, panel)
        for row in panel.mix_rows():
            self.assertTrue(row.name.wordWrap())
            self.assertGreaterEqual(row.name.height(), row.name.heightForWidth(
                row.name.width()))

    def test_mix_names_fit_on_one_line_with_the_windows_fonts(self):
        """v0.52.1: with the mode's tag before it, a mix's name still fits on one line where
        the columns stand side by side (Blue and Violet from 1280 wide; the Cheapest column
        was made narrower for it). Measured with the Windows fonts, as the app draws them: in
        a child process (the suite's own fonts are wider)."""
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        fonts = "C:/Windows/Fonts"
        if os.environ.get("WINDHOVER_TEST_REAL_FONTS") != "1":
            if not Path(fonts).is_dir():
                self.skipTest("no Windows fonts")
            root = Path(__file__).resolve().parent.parent
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                    "name": "s", "x": 0, "y": 0, "width": 2560, "height": 1440,
                    "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_QPA_FONTDIR=fonts, WINDHOVER_TEST_REAL_FONTS="1",
                           PYTHONPATH=os.pathsep.join([str(root), str(root / "src")]))
                done = subprocess.run(
                    [sys.executable, "-m", "unittest", f"{__name__}.MixesTests."
                     "test_mix_names_fit_on_one_line_with_the_windows_fonts"],
                    capture_output=True, text=True, env=env, timeout=300, cwd=d)
            self.assertEqual(done.returncode, 0, done.stderr[-3000:])
            self.assertIn("OK", done.stderr)
            return
        from tests.layout_check import settle
        app, panel = self.open(mode="varied", slot="Gloves")   # the pictures' long names
        app.main_window.set_theme("gold")      # rows first built narrow (as in the pictures)
        app.main_window.resize(1280, 800)
        self.ranked(app, panel)
        self.searched(app, panel, 3)
        panel.set_mode("mix")
        self.searched(app, panel, 5)
        self.check_rows_built_narrow(panel)
        self.searched(app, panel, 10)
        names = [row.name.text() for row in panel.mix_rows()]
        self.assertGreaterEqual(max(len(n) for n in names), 30, names)
        from PySide6.QtCore import QPoint
        from windhover.ui.upgrade_panel import MIX_COLUMNS, MIX_NAME_MIN
        window = app.main_window
        from PySide6.QtWidgets import QLabel
        heads = {w.text(): w for w in panel.mixes_box.findChildren(QLabel)
                 if w.text() in [c[0] for c in MIX_COLUMNS]}
        self.assertEqual(len(heads), len(MIX_COLUMNS))
        for key in ("blue", "violet", "gold"):
            window.set_theme(key)
            for size in ((1024, 640), (1280, 800), (1920, 1080), (2560, 1440)):
                window.resize(*size)
                settle()
                where = (key, size)
                rows = panel.mix_rows()
                self.assertEqual(len(rows), 3)
                for row in rows:
                    line = row.name.fontMetrics().lineSpacing()
                    one_line = row.name.heightForWidth(row.name.width()) < 1.5 * line
                    if key != "gold" and size[0] >= 1280:     # room for one line
                        self.assertFalse(row.two_lines, where)
                        self.assertTrue(one_line, (where, row.name.text(), row.name.width()))
                    if row.two_lines:      # too narrow: the name gets the whole row
                        self.assertGreaterEqual(row.name.width(), MIX_NAME_MIN, where)
                    else:
                        self.assertTrue(one_line or row.name.width() >= MIX_NAME_MIN,
                                        (where, row.name.width()))
                    self.assertEqual(row.tag.width(), rows[0].tag.width(), where)
                    # every number under its heading (right edges equal)
                    for cell, (word, _w, _t) in zip(row.cells, MIX_COLUMNS):
                        head = heads[word]
                        right = cell.mapTo(panel, QPoint(cell.width(), 0)).x()
                        self.assertEqual(right, head.mapTo(panel, QPoint(head.width(), 0)).x(),
                                         (where, word))
        window.set_theme("gold")
        window.resize(1280, 800)
        self.check_rows_built_narrow(panel)

    def check_rows_built_narrow(self, panel):
        """Rows built at a narrow size (an older mix shown again rebuilds them) each get
        their arrangement at once: a re-arrangement during a resize had stayed on one line
        with the name squeezed to a word per line (v0.52.1)."""
        from tests.layout_check import settle
        from windhover.ui.upgrade_panel import MIX_NAME_MIN
        settle()
        panel.show_mix(panel.mix_rows()[1].mix)
        settle()
        for row in panel.mix_rows():
            self.assertTrue(row.two_lines or row.name.width() >= MIX_NAME_MIN,
                            row.name.width())
            if row.two_lines:
                self.assertGreaterEqual(row.name.width(), MIX_NAME_MIN)
                self.assertGreater(row.cells[0].y(), row.name.y())


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class PriceColumnTests(PanelBase):
    def test_the_price_column_fits_its_longest_price(self):
        # v0.74.4 (the maintainer's report: "‚536 div (1 mirror)", cut at the left)
        from windhover.ui.upgrade_panel import ListingRow, PRICE_MAX, PRICE_WIDTH
        app, panel = self.open()
        self.ranked(app, panel)
        panel.search_button.click()
        self.compared(app, panel)
        rows = [w for w in panel.list_box.findChildren(ListingRow) if not w.isHidden()]
        self.assertTrue(rows)
        widths = {w.price.width() for w in rows} | {panel.price_head.width()}
        self.assertEqual(widths, {round(PRICE_WIDTH * panel.scale)})   # short prices
        fm = rows[0].price.fontMetrics()
        rows[0].price_full = "2,536 div (1 mirror)"
        rows[0].price_short = "2,536 div"
        panel._fit_prices()
        widths = {w.price.width() for w in rows} | {panel.price_head.width()}
        self.assertEqual(len(widths), 1)                  # heading and rows alike
        width = widths.pop()
        shown = rows[0].price.text()
        self.assertGreaterEqual(width, fm.horizontalAdvance(shown))   # never cut
        if fm.horizontalAdvance("2,536 div (1 mirror)") + 6 <= PRICE_MAX * panel.scale:
            self.assertEqual(shown, "2,536 div (1 mirror)")           # whole when it fits
        else:   # wider than the cap (this machine's font): the converted part only
            self.assertEqual(shown, "2,536 div")
            self.assertLessEqual(width, round(PRICE_MAX * panel.scale))
        # a price between the least width and the cap: the column grows and shows it whole
        texts = [f"{'9' * n} div (1 ex)" for n in range(1, 30)]
        middle = next(t for t in texts
                      if PRICE_WIDTH * panel.scale < fm.horizontalAdvance(t) + 6
                      <= PRICE_MAX * panel.scale)
        rows[0].price_full, rows[0].price_short = middle, middle.split(" (")[0]
        panel._fit_prices()
        self.assertEqual(rows[0].price.text(), middle)
        self.assertGreaterEqual(panel.price_head.width(), fm.horizontalAdvance(middle))
        self.assertEqual(rows[1].price.width(), panel.price_head.width())
        rows[0].price_full = "9" * 80 + " div (1 mirror)"
        rows[0].price_short = "9" * 80 + " div"
        panel._fit_prices()                               # never wider than the cap
        self.assertEqual(panel.price_head.width(), round(PRICE_MAX * panel.scale))


class ExaltedPrices(Transport):
    """Every second listing priced in exalted orbs (80 ex, 82 ex, …), the others in divines
    (1 div, 3 div, …), as on the real site."""

    def send(self, method, url, headers, body):
        if "/api/trade2/fetch/" not in url:
            return super().send(method, url, headers, body)
        from windhover.pricing.http import ALLOWED_HOSTS, check_request
        from tests.pricing_fakes import ok
        check_request(url, headers, ALLOWED_HOSTS)
        self.requests.append(url)
        self.bodies.append(None)
        answer = fetch_answer(url.split("/fetch/")[1].split("?")[0].split(","))
        for i, entry in enumerate(answer["result"]):
            if i % 2:
                entry["listing"]["price"] = {"type": "~b/o", "amount": 80.0 + i,
                                             "currency": "exalted"}
        return ok(answer)


@tests.needs_regex_data
class PerDivineTests(PanelBase):
    """%/div of listings priced in another currency (the maintainer's report of 2026-12-14:
    240 ex, 80 ex and 150 ex read "–"): converted with the Currency Exchange's rates like
    every other price; "–" only when the hour has no rate for that currency."""

    def rates(self, app, table):
        app.price_cache().table = lambda *a, **k: (table, False)

    def table(self, exalted):
        from windhover.pricing.prices import PriceTable
        return PriceTable("ggg_exchange", "League", "currency", "Divine Orb",
                          {"Exalted Orb": exalted} if exalted else {}, {}, 0.0)

    def search(self, exalted):
        from windhover.ui.upgrade_panel import ListingRow
        app, panel = self.open(transport=ExaltedPrices(self._ok(search_answer())))
        self.rates(app, self.table(exalted))
        self.ranked(app, panel)
        panel.search_button.click()
        self.compared(app, panel)
        rows = {w.row.listing.currency: w for w in panel.list_box.findChildren(ListingRow)}
        return app, panel, rows

    def test_exalted_prices_get_a_value_and_compete_for_the_row(self):
        from windhover.pob import upgrade
        app, panel, rows = self.search(400.0)
        ex = [r for r in panel.listings if r.listing.currency == "exalted"]
        div = [r for r in panel.listings if r.listing.currency == "divine"]
        self.assertTrue(ex and div)
        for r in ex:                                   # in divines, at the hour's rate
            self.assertAlmostEqual(r.price, r.listing.amount / 400.0)
        self.assertTrue(all(r.value is not None for r in ex + div if r.upgrade))
        self.assertNotEqual(rows["exalted"].value.text(), "–")
        # the row's Best compares all of them in one currency: 81 ex (0.2 div) beats
        # 1 div for the same gain
        summary = upgrade.mix_summary(panel.listings, floor=panel.slot_floor())
        self.assertEqual(summary.best.listing.currency, "exalted")
        cheapest = min((r for r in panel.listings if r.upgrade), key=lambda r: r.price)
        self.assertIs(summary.best, cheapest)
        self.assertAlmostEqual(summary.value, cheapest.gain / cheapest.price)
        row = panel.mix_rows()[0]
        self.assertEqual(row.cells[2].text(), upgrade.value_text(summary.value))

    def test_dash_only_without_a_rate_and_it_says_why(self):
        app, panel, rows = self.search(None)            # the hour has no Exalted Orb rate
        ex = [r for r in panel.listings if r.listing.currency == "exalted"]
        self.assertTrue(ex and all(r.price is None and r.value is None for r in ex))
        self.assertEqual(rows["exalted"].value.text(), "–")
        self.assertIn("No Currency Exchange rate for exalted", rows["exalted"].value.toolTip())
        self.assertNotEqual(rows["divine"].value.text(), "–")   # the main currency is known


class ValueTextTests(unittest.TestCase):
    def test_two_significant_digits_at_any_price(self):
        # v0.74.4 (the maintainer's report: at hundreds of divines every row read 0.00 or 0.01)
        from windhover.pob.upgrade import value_text
        cases = {14 / 1500: "0.0093", 12.1 / 1680: "0.0072", 0.666: "0.67", 1.234: "1.2",
                 12.3: "12", 9.96: "10", 0.996: "1.0", 1234.5: "1,200", 0: "0", None: "–"}
        for value, text in cases.items():
            self.assertEqual(value_text(value), text, value)
        # the order of the texts' numbers is the values' order
        values = [14 / 1500, 10.3 / 1500, 7.8 / 370, 8.9 / 2300]
        texts = [float(value_text(v)) for v in values]
        self.assertEqual(sorted(range(4), key=lambda i: values[i]),
                         sorted(range(4), key=lambda i: texts[i]))

    def test_the_panel_and_the_mixes_use_it(self):
        import inspect
        from windhover.ui import upgrade_panel
        source = inspect.getsource(upgrade_panel)
        self.assertIn("upgrade.value_text(r.value)", source)
        self.assertIn("upgrade.value_text(summary.value)", source)
        self.assertNotIn("value:.2f", source)


class _LeftPress:
    @staticmethod
    def button():
        from PySide6.QtCore import Qt
        return Qt.MouseButton.LeftButton

    def accept(self):
        pass


def upgrade_readable(value):
    from windhover.pob.upgrade import readable
    return readable(value)


if __name__ == "__main__":
    unittest.main()


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class KeepTests(PanelBase):
    """Keep (v0.63.0, the maintainer's in-game test of 2026-12-10): the current item's lines
    measured by what the build loses without each (the fake's "keep" mode), shown above the
    suggestions; a large loss ticked and Must, searched with a share of its value; runes kept
    with "Use my runes"; a line that isn't one of the slot's stats never searched."""

    FIRE = "keep1|+#% to Fire Resistance"

    def keep_panel(self, transport=None):
        app, panel = self.open(mode="keep", transport=transport)
        self.ranked(app, panel)
        return app, panel

    def test_the_items_lines_are_measured_ranked_and_the_large_loss_is_a_must(self):
        app, panel = self.keep_panel()
        keys = list(panel.keep_lines)
        self.assertEqual(len(keys), 5)
        losses = [panel.keep_lines[k].result.score for k in keys]
        self.assertEqual(losses, sorted(losses, reverse=True))      # the largest loss first
        fire = panel.keep_lines[self.FIRE]
        self.assertEqual(keys[0], self.FIRE)
        self.assertEqual(fire.gain.text(), "−10.0")                 # 5 % resistance missing
        self.assertTrue(panel.ticks[self.FIRE] and panel.musts[self.FIRE])
        self.assertTrue(fire.tick.isChecked() and fire.must.isChecked())
        self.assertIn("covers 5 of 5 % missing fire resistance", fire.reason)
        rarity = next(l for l in panel.keep_lines.values() if "Rarity" in l.result.candidate.text)
        self.assertFalse(rarity.tick.isChecked())                   # no loss: not ticked
        self.assertTrue(rarity.tick.isEnabled())                    # but it can be searched
        es = next(l for l in panel.keep_lines.values() if "Energy Shield" in l.result.candidate.text)
        self.assertFalse(es.tick.isEnabled())                       # not one of the ring's stats
        self.assertIn("can't be searched safely", es.tick.toolTip())
        self.assertEqual(es.gain.text(), "−3.0")                    # its loss is still shown (6 % EHP × 0.5)
        self.assertFalse(panel.keep_box.isHidden())                 # Keep's own list
        self.assertFalse(panel.stats_head.isHidden())               # and Add's
        self.assertEqual(panel.stats_grid_box.findChildren(type(fire.tick)),
                         [w for l in panel.stat_lines.values() for w in (l.tick, l.must)])
        self.assertEqual(self.transport.requests, [])               # measuring sends nothing

    def test_a_kept_must_is_required_with_a_share_of_its_value(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.keep_panel()
        search = panel.current_search()
        fire = panel.keep_lines[self.FIRE].result.candidate
        self.assertEqual(fire.minimum, 24.0)                        # 80 % of 30
        self.assertIn((fire.stat_id, 24.0), [(w.id, w.min) for w in search.always])
        q = uq.build_upgrade_query(search).to_json()
        required = [f["id"] for g in q["query"]["stats"] if g["type"] == "and"
                    for f in g["filters"]]
        self.assertIn(fire.stat_id, required)
        # a suggested stat that is the same trade stat isn't searched twice
        twin = next((k for k, l in panel.stat_lines.items()
                     if l.result.candidate.stat_id == fire.stat_id), None)
        if twin is not None:
            panel.stat_lines[twin].tick.setChecked(True)
        ids = [c.stat_id for _k, c, _m in panel.chosen_stats()]
        self.assertEqual(ids.count(fire.stat_id), 1)
        # unticking the kept line takes it out (v1.0.0.26: its twin under Add never stands in)
        panel.keep_lines[self.FIRE].tick.setChecked(False)
        self.assertFalse(panel.musts[self.FIRE])
        self.assertNotIn(fire.stat_id, [w.id for w in panel.current_search().always])
        self.assertNotIn(fire.stat_id, [c.stat_id for _k, c, _m in panel.chosen_stats()])

    def test_runes_count_as_kept_with_use_my_runes(self):
        app, panel = self.keep_panel()
        rune = next(l for l in panel.keep_lines.values() if l.result.kind == "rune")
        self.assertIn("lost with the item", rune.reason)
        self.assertEqual(rune.gain.property("role"), "bad")
        self.assertFalse(rune.tick.isEnabled())                     # runes are never searched
        panel.runes.setChecked(True)
        self.assertIn("kept: “Use my runes”", rune.reason)
        self.assertEqual(rune.gain.property("role"), "help")
        panel.runes.setChecked(False)
        self.assertIn("lost with the item", rune.reason)

    def test_a_goal_change_ranks_the_kept_lines_again_and_keeps_the_ticks(self):
        from windhover.pob.goals import Goal
        app, panel = self.keep_panel()
        panel.keep_lines[self.FIRE].must.setChecked(False)
        panel.editor.set_goal(Goal(mode="dps"), panel.build_metrics())
        panel.editor.goal = Goal(mode="dps")
        panel._goal_edited()
        crit = next(l for l in panel.keep_lines.values() if "Critical" in l.result.candidate.text)
        self.assertEqual(crit.gain.text(), "−1.0")                  # 1 % DPS without it
        self.assertFalse(panel.musts.get(self.FIRE))                # the user's choice stays
        self.assertTrue(panel.ticks.get(self.FIRE))

    def test_best_mix_weighs_and_requires_a_kept_must(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.keep_panel()
        rarity_key = next(k for k, l in panel.keep_lines.items()
                          if "Rarity" in l.result.candidate.text)
        panel.set_mode("mix")
        q = uq.build_upgrade_query(panel.current_search()).to_json()
        weighted = [f["id"] for f in q["query"]["stats"][0]["filters"]]
        required = [f["id"] for f in q["query"]["stats"][1]["filters"]]
        fire = panel.keep_lines[self.FIRE].result.candidate
        self.assertIn(fire.stat_id, required)
        # v0.72.0 (the maintainer's test, point 5): a kept must is weighted as well
        self.assertIn(fire.stat_id, weighted)
        self.assertTrue(panel.keep_lines[self.FIRE].weight.isEnabled())
        self.assertFalse(panel.keep_lines[rarity_key].weight.isEnabled())   # unticked: dimmed

    def test_chips_say_how_a_line_is_searched_and_no_grey_lines_take_rows(self):
        """v1.0.0.20 (the plan's L3): the reason that was a grey line under each stat is a
        chip's tooltip; a Keep row is tick, line, chip and loss."""
        from windhover.ui.upgrade_panel import Chip, LEGEND
        app, panel = self.keep_panel()
        fire = panel.keep_lines[self.FIRE]
        self.assertEqual(fire.chip.text(), "must")
        self.assertIn("Required in every result, at least 24", fire.chip.toolTip())
        self.assertFalse(fire.chip.isHidden())
        es = next(l for l in panel.keep_lines.values()
                  if "Energy Shield" in l.result.candidate.text)
        self.assertEqual(es.chip.text(), "can't search")
        self.assertIn("searched safely", es.chip.toolTip())
        rune = next(l for l in panel.keep_lines.values() if l.result.kind == "rune")
        self.assertEqual(rune.chip.text(), "rune")
        self.assertIn("Lost with the item", rune.chip.toolTip())
        # every chip is the theme's badge, and the list holds no other small grey text
        chips = panel.keep_grid_box.findChildren(Chip)
        self.assertTrue(chips and all(c.property("role") == "badge" for c in chips))
        from PySide6.QtWidgets import QLabel
        # v1.0.0.28: the legend is the headings' tooltip, no line of its own
        self.assertIn(LEGEND, panel.keep_title.toolTip())
        self.assertIn(LEGEND, panel.add_title.toolTip())
        self.assertFalse(any(LEGEND in w.text() for w in panel.findChildren(QLabel)))
        # a ticked line that isn't Must: no chip in Normal, "weighted" in Best mix
        rarity = next(l for l in panel.keep_lines.values()
                      if "Rarity" in l.result.candidate.text)
        rarity.tick.setChecked(True)
        self.assertEqual(rarity.chip.text(), "")
        self.assertTrue(rarity.chip.isHidden())
        panel.set_mode("mix")
        self.assertEqual(rarity.chip.text(),
                         "weighted" if panel.weight_of(rarity.result.candidate.key) > 0
                         else "no weight")
        self.assertEqual(fire.chip.text(), "must")                  # required and weighted
        self.assertIn("weighted as well", fire.chip.toolTip())
        self.assertEqual(self.transport.requests, [])

    def test_a_keep_lines_minimum_weight_and_must_open_under_it(self):
        app, panel = self.keep_panel()
        fire = panel.keep_lines[self.FIRE]
        self.assertTrue(fire.extra.isHidden())                      # the row stays one line
        fire.more.click()
        self.assertFalse(fire.extra.isHidden())
        for w in (fire.minimum, fire.must):
            self.assertTrue(w.isVisibleTo(panel), w)
        self.assertFalse(fire.weight.isVisibleTo(panel))            # Normal: no weight
        panel.set_mode("mix")
        self.assertTrue(fire.weight.isVisibleTo(panel))
        fire.minimum.set_value(20.0)
        fire.minimum.editingFinished.emit()
        self.assertEqual(panel.minimums[self.FIRE], 20.0)
        self.assertIn("at least 20", fire.chip.toolTip())
        fire.more.click()
        self.assertTrue(fire.extra.isHidden())

    def test_lines_without_an_effect_wait_behind_one_link(self):
        """v1.0.0.20: a Keep line that changes nothing for the goal (±0, n/a) and the runes
        "Use my runes" keeps are folded into one link; ticked ones stay."""
        app, panel = self.keep_panel()
        lines = panel.keep_lines
        rarity = next(k for k, l in lines.items() if "Rarity" in l.result.candidate.text)
        rune = next(k for k, l in lines.items() if l.result.kind == "rune")
        self.assertFalse(panel._stat_shown(rarity))                 # no loss: folded
        self.assertTrue(lines[rarity].cell.isHidden() and lines[rarity].chip.isHidden())
        self.assertTrue(panel._stat_shown(rune))                    # lost with the item
        self.assertTrue(panel._stat_shown(self.FIRE))
        folded = panel.hidden_keep()
        self.assertIn(rarity, folded)
        n = len(folded)
        self.assertEqual(panel.more_keep.words,
                         f"{n} line{'s' if n != 1 else ''} with no effect for your goal")
        self.assertFalse(panel.more_keep.isHidden())
        self.assertEqual(panel.more_keep.tail, "")
        panel.runes.setChecked(True)                                # the runes are kept
        self.assertFalse(panel._stat_shown(rune))
        self.assertEqual(panel.more_keep.tail, "· runes kept by “Use my runes”")
        self.assertTrue(panel.more_keep.wordWrap())                 # never widens part 1
        panel.more_keep.click()                                     # opened in place
        self.assertTrue(all(not l.cell.isHidden() for l in lines.values()))
        self.assertEqual(panel.more_keep.words, "Show fewer")
        lines[rarity].tick.setChecked(True)                         # ticked: it stays
        panel.more_keep.click()
        self.assertTrue(panel._stat_shown(rarity))
        self.assertFalse(panel._stat_shown(rune))
        self.assertEqual(self.transport.requests, [])

    def test_no_kept_lines_without_the_measurement(self):
        app, panel = self.open()                                    # the plain fake: no keep
        self.ranked(app, panel)
        self.assertEqual(panel.keep_lines, {})
        self.assertTrue(panel.keep_box.isHidden())


def QLabel_type():
    from PySide6.QtWidgets import QLabel
    return QLabel


    def test_a_cant_search_line_a_total_covers_says_what_searches_it(self):
        """1.0.0.39 (the maintainer's list, item 10: the 1.0 spear's crit line): its chip says
        "can't search" and, hovered, which total searches it instead."""
        app, panel = self.open(mode="keep", slot="Weapon 1")
        self.ranked(app, panel)
        crit = next(l for l in panel.keep_lines.values()
                    if "Critical Hit Chance" in l.result.candidate.text)
        self.assertEqual(crit.chip.text(), "can't search")
        box, _field = panel.floor_boxes["CritChance"]
        self.assertFalse(box.isChecked())
        self.assertIn("tick Critical Chance under Floors", crit.chip.toolTip())
        box.setChecked(True)
        panel._refresh_cover()
        self.assertIn("covered by Critical Chance", crit.chip.toolTip())


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class WorseListingsTests(PanelBase):
    """v0.64.0 (the maintainer's in-game test, point 3): listings that aren't upgrades are hidden at
    first behind "N worse listings hidden"; Settings' upgrade_show_worse (the panel's "Always
    show worse listings") shows them at first; "Load 10 more" stays one fetch per click and,
    while nothing is an upgrade, is offered 3 more times."""

    def rows(self, panel):
        from windhover.ui.upgrade_panel import ListingRow
        return [w for w in panel.list_box.findChildren(ListingRow) if not w.isHidden()]

    def make_worse(self, panel, n):
        from windhover.pob import upgrade
        from windhover.pob.goals import Measure
        for r in panel.listings[:n]:
            r.measure = Measure({"TotalEHP": 100.0}, {"TotalEHP": 90.0}, 1.0, 0.9)
            upgrade.judge(r, panel.goal)
        panel._refill()

    def test_worse_listings_are_hidden_and_shown_on_a_click(self):
        app, panel = self.open()
        self.ranked(app, panel)
        panel.search_button.click()
        self.compared(app, panel)
        self.assertEqual(len(self.rows(panel)), 10)
        self.make_worse(panel, 7)
        self.assertEqual(len(self.rows(panel)), 3)
        # v1.0.0.19: one count line; its last part is the link
        self.assertTrue(panel.count_text.endswith(" · 10 fetched · 3 upgrades · 7 worse: show"),
                        panel.count_text)
        self.assertIn('<a href="worse"', panel.results_count.text())
        requests = list(self.transport.requests)
        panel.results_count.linkActivated.emit("worse")
        self.assertEqual(len(self.rows(panel)), 10)
        self.assertTrue(panel.count_text.endswith(" · 7 worse: hide"), panel.count_text)
        panel.results_count.linkActivated.emit("worse")
        self.assertEqual(len(self.rows(panel)), 3)
        self.assertEqual(self.transport.requests, requests)      # showing sends nothing

    def test_the_setting_shows_them_at_first_and_is_remembered(self):
        from windhover.config.settings import Settings
        app, panel = self.open()
        self.ranked(app, panel)
        panel.more_button.setChecked(True)
        panel.worse_default.setChecked(True)
        self.assertTrue(Settings.load(self.settings_path).upgrade_show_worse)
        panel.search_button.click()
        self.compared(app, panel)
        self.make_worse(panel, 7)
        self.assertEqual(len(self.rows(panel)), 10)
        self.assertTrue(panel.count_text.endswith(" · 7 worse: hide"), panel.count_text)
        panel.worse_default.setChecked(False)
        self.assertEqual(len(self.rows(panel)), 3)

    def test_load_more_is_one_fetch_per_click_and_stops_after_three_without_an_upgrade(self):
        from windhover.pob.goals import Goal
        app, panel = self.open(transport=Transport(self._ok(search_answer(n=60, total=60))))
        self.ranked(app, panel)
        panel.editor.goal = Goal(mode="ehp")          # the fake's listings change no EHP
        panel._goal_edited()
        panel.search_button.click()
        self.compared(app, panel)
        self.assertFalse(any(r.upgrade for r in panel.listings))
        self.assertEqual(self.rows(panel), [])
        self.assertIn("Load 10 more to keep looking (3 more fetches", panel.empty_line.text())
        for i in range(3):
            self.assertFalse(panel.more_results.isHidden(), i)
            panel.more_results.click()
            self.settle(app, panel, lambda i=i: len(panel.listings) == 20 + 10 * i
                        and all(r.measure is not None or r.problem for r in panel.listings)
                        and app._pob_job is None and not app._pob_tasks)
            self.assertEqual(self.transport.count("/fetch/"), 2 + i)   # one per click
        self.assertTrue(panel.more_results.isHidden())
        self.assertIn("No upgrade in 40 listings (3 more fetches)", panel.empty_line.text())
        self.assertEqual(self.transport.count("/search/"), 1)
        self.assertTrue(panel.count_text.endswith(" · 0 upgrades · 40 worse: show"),
                        panel.count_text)


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class MinimumsTests(PanelBase):
    """v0.65.0 (the maintainer's in-game test, point 4): the item's total Armour, Evasion and Energy
    Shield (the site's ar / ev / es) and total life (pseudo) as minimums for armour slots,
    pre-filled with the item worn now, off until ticked."""

    def setUp(self):
        super().setUp()
        wear_gloves(self.build)

    def test_gloves_offer_their_defence_and_life_prefilled_and_off(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open(slot="Gloves")
        self.ranked(app, panel)
        self.assertFalse(panel.floors_row.isHidden())
        shown = {k for k, (b, _f) in panel.floor_boxes.items() if not b.isHidden()}
        self.assertEqual(shown, {"EnergyShield", "Life", "Sockets"})   # an ES base
        es_box, es_field = panel.floor_boxes["EnergyShield"]
        life_box, life_field = panel.floor_boxes["Life"]
        self.assertEqual((es_field.value(), life_field.value()), (308.0, 42.0))
        self.assertFalse(es_box.isChecked() or life_box.isChecked())
        self.assertFalse(es_field.isEnabled())
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        eq = q["filters"]["equipment_filters"]["filters"]
        self.assertEqual(eq["es"], {"min": 1})                     # only "same armour type"
        ids = [f["id"] for g in q["stats"] for f in g["filters"]]
        self.assertNotIn(uq.TOTAL_LIFE, ids)
        es_box.setChecked(True)
        life_box.setChecked(True)
        life_field.set_value(80)
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        self.assertEqual(q["filters"]["equipment_filters"]["filters"]["es"], {"min": 308})
        life = [f for g in q["stats"] if g["type"] == "and" for f in g["filters"]
                if f["id"] == uq.TOTAL_LIFE]
        self.assertEqual(life, [{"id": uq.TOTAL_LIFE, "disabled": False,
                                 "value": {"min": 80}}])
        self.assertEqual(self.transport.requests, [])

    def test_the_minimums_are_the_items_numbers_without_its_runes(self):
        """v1.0.0.11: the gloves' Energy Shield without their two runes (250, not 308), the
        quality kept; the tooltip says why; ticked, that number is the site's minimum."""
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open(mode="bare", slot="Gloves")
        self.ranked(app, panel)
        es_box, es_field = panel.floor_boxes["EnergyShield"]
        self.assertEqual(es_field.value(), 250.0)
        self.assertIn("without its runes (your quality kept)", es_box.toolTip())
        self.assertEqual(es_field.toolTip(), es_box.toolTip())
        self.assertEqual(panel.floor_boxes["Sockets"][1].value(), 2.0)     # as worn
        es_box.setChecked(True)
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        self.assertEqual(q["filters"]["equipment_filters"]["filters"]["es"], {"min": 250})
        self.assertEqual(self.transport.requests, [])

    def test_rings_have_no_minimums(self):
        app, panel = self.open()                                    # Ring 2
        self.ranked(app, panel)
        self.assertTrue(panel.floors_row.isHidden())
        self.assertEqual(panel.floor_values(), ({}, None))

    def test_minimums_go_into_a_best_mix_and_count_as_filters(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open(slot="Gloves")
        self.ranked(app, panel)
        panel.set_mode("mix")
        before = uq.other_filters(panel._base_search())
        panel.floor_boxes["Life"][0].setChecked(True)
        self.assertEqual(uq.other_filters(panel._base_search()), before + 1)
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        self.assertIn(uq.TOTAL_LIFE, [f["id"] for f in q["stats"][1]["filters"]])
        panel.floor_boxes["EnergyShield"][0].setChecked(True)      # es was already counted
        self.assertEqual(uq.other_filters(panel._base_search()), before + 1)

    def test_sockets_prefilled_off_and_suggested_with_my_runes(self):
        """v0.66.0 (point 5): the least number of sockets, pre-filled with the item's count,
        off until ticked; with "Use my runes" on, a note suggests ticking it."""
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open(slot="Gloves")
        self.ranked(app, panel)
        box, field = panel.floor_boxes["Sockets"]
        self.assertFalse(box.isHidden())
        self.assertEqual(field.value(), 2.0)
        self.assertFalse(box.isChecked())
        self.assertIsNone(panel.sockets_value())
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        self.assertNotIn(uq.SOCKETS, q["filters"]["equipment_filters"]["filters"])
        panel.runes.setChecked(True)
        self.assertFalse(panel.socket_hint.isHidden())
        self.assertIn("tick Sockets (at least 2)", panel.socket_hint.text())
        box.setChecked(True)
        self.assertTrue(panel.socket_hint.isHidden())
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        self.assertEqual(q["filters"]["equipment_filters"]["filters"][uq.SOCKETS], {"min": 2})
        self.assertEqual(panel.floor_values()[0].get(uq.SOCKETS), None)  # not a defence
        panel.runes.setChecked(False)
        self.assertTrue(panel.socket_hint.isHidden())
        self.assertEqual(self.transport.requests, [])

    def test_rings_offer_no_sockets(self):
        app, panel = self.open()                                    # Ring 2
        self.ranked(app, panel)
        self.assertTrue(panel.floor_boxes["Sockets"][0].isHidden())
        self.assertIsNone(panel.sockets_value())


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class DefenceTotalsTests(PanelBase):
    """v0.69.0 (the maintainer's decision of 2026-12-10): on armour slots, defence and life lines
    are searched through the item's totals (any mix of lines that reaches them), never as
    lines of their own unless ticked on purpose; a total the current item gets real value
    from is ticked at its own number."""

    ES_KEEP = "keep0|+# to maximum Energy Shield"

    def setUp(self):
        super().setUp()
        wear_gloves(self.build)

    def gloves(self):
        app, panel = self.open(mode="keep", slot="Gloves")
        self.ranked(app, panel)
        return app, panel

    def test_the_es_line_is_covered_by_the_es_total(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.gloves()
        es = panel.keep_lines[self.ES_KEEP]
        self.assertEqual(es.gain.text(), "−3.0")                    # its loss still shown
        self.assertFalse(es.tick.isChecked() or es.must.isChecked())
        self.assertTrue(es.tick.isEnabled())
        self.assertEqual(es.text.property("role"), "help")          # greyed
        self.assertIn("covered by Energy Shield ≥ 308", es.reason)
        box, field = panel.floor_boxes["EnergyShield"]
        self.assertTrue(box.isChecked())                            # 3.2 ≥ 2: real value
        self.assertEqual(field.value(), 308.0)
        self.assertFalse(panel.floor_boxes["Life"][0].isChecked())  # no life line lost
        fire = panel.keep_lines["keep1|+#% to Fire Resistance"]
        self.assertTrue(fire.must.isChecked())                      # other lines as before
        for key, line in panel.stat_lines.items():
            if key in panel.covered:
                self.assertFalse(line.tick.isChecked(), key)
                self.assertTrue(line.reason, key)
        added = {k: panel.covered[k] for k in panel.stat_lines if k in panel.covered}
        self.assertIn(("EnergyShield",), added.values())
        self.assertIn(("Life",), added.values())
        life = next(l for k, l in panel.stat_lines.items() if panel.covered.get(k) == ("Life",))
        self.assertIn("left to the item's total: tick Life under Floors", life.reason)
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        ids = [f["id"] for g in q["stats"] for f in g["filters"]]
        for key in panel.covered:
            line = panel._line(key)
            self.assertNotIn(line.result.candidate.stat_id or "-", ids, key)
        self.assertEqual(q["filters"]["equipment_filters"]["filters"]["es"], {"min": 308})
        self.assertEqual(self.transport.requests, [])

    def test_ticked_on_purpose_it_is_a_line_again(self):
        app, panel = self.gloves()
        es = panel.keep_lines[self.ES_KEEP]
        es.tick.setChecked(True)
        self.assertNotEqual(es.text.property("role"), "help")
        self.assertNotIn("covered by", es.reason)
        self.assertIn(es.result.candidate.stat_id,
                      [c.stat_id for _k, c, _m in panel.chosen_stats()])
        es.tick.setChecked(False)
        panel.floor_boxes["EnergyShield"][0].setChecked(False)     # the total off
        self.assertIn("tick Energy Shield under Floors", es.reason)
        self.assertNotIn(es.result.candidate.stat_id,
                         [c.stat_id for _k, c, _m in panel.chosen_stats()])

    def test_rings_search_their_lines_as_before(self):
        app, panel = self.open(mode="keep")                          # Ring 2
        self.ranked(app, panel)
        self.assertEqual(panel.covered, {})
        weapon = [k for k in ("DPS", "PhysicalDPS", "ElementalDPS", "CritChance", "AttackRate")
                  if not panel.floor_boxes[k][0].isHidden()]
        self.assertEqual(weapon, [])                                 # no weapon totals


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class WeaponTotalsTests(PanelBase):
    """v0.72.0 (the maintainer's test of 2026-12-10, point 5: the spear's crit and physical lines
    lost 97 % and 43 % but weren't searched): an attack weapon is judged by its totals like
    armour: Physical DPS, Elemental DPS, Critical Chance and Attacks per Second, pre-filled
    from the weapon. Since v0.74.7 (point 4) the lines they cover are ticked and weighted
    too, never Must. Since v1.0.0.10 (the maintainer's decision of 2026-12-11) one total DPS floor
    at 80 % of the weapon's DPS is the only total ticked at first: the four others each at
    the weapon's own number let only a near-copy of it through."""

    CRIT = "keep0|#% increased Critical Hit Chance"   # 1.0 wording (v0.79.6)
    PHYS = "keep1|#% increased Physical Damage"
    LIGHTNING = "keep2|Adds # to # Lightning Damage"

    def spear(self, settled=False):
        if settled:
            self.settle_crit()
        app, panel = self.open(mode="keep", slot="Weapon 1")         # the Hunting Spear
        self.ranked(app, panel)
        return app, panel

    def settle_crit(self):
        """1.0's open question (docs/pending-tests.md "Weapon crit", v0.79.6) answered as the
        user's "match…" in the price window answers it: the spear's "#% increased Critical
        Hit Chance" is the site's `explicit.stat_2375316951` (userdata/stat_matches.json).
        The tests of Find upgrades' crit logic (merged in 1.0.0.30, written for 0.5's
        searchable "+#% to Critical Hit Chance") use it; unsettled, the line has no stat."""
        from windhover.pricing.manual_matches import ManualChoice, ManualMatches
        from windhover.pricing.stat_match import TradeStats
        stats = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
        key = stats.manual_key("#% increased Critical Hit Chance", "suffix", "Spears")
        self.assertIsNotNone(key)
        ManualMatches(self.settings_path.parent / "stat_matches.json").set(
            *key, ManualChoice("explicit.stat_2375316951", "#% increased Critical Hit Chance"))

    def test_the_spears_lines_are_weighted_and_one_dps_floor_is_its_minimum(self):
        """v0.74.7 (the maintainer's point 4): the site ranks a Best mix only by its weighted sum
        (its equipment filters are minimums), so the local lines are ticked and weighted,
        never Must. v1.0.0.10: the one DPS total (80 % of 449 + 175, rounded down) is the
        only total ticked; the four others stay offered at the weapon's numbers, unticked,
        and the crit line is a weighted line only."""
        from windhover.pricing import upgrade_query as uq
        app, panel = self.spear()
        shown = {k: (b.isChecked(), f.value()) for k, (b, f) in panel.floor_boxes.items()
                 if not b.isHidden()}
        self.assertEqual(shown, {"DPS": (True, 499.0),
                                 "PhysicalDPS": (False, 449.0), "ElementalDPS": (False, 175.0),
                                 "CritChance": (False, 12.14), "AttackRate": (False, 1.4),
                                 "Sockets": (False, 2.0)})
        self.assertEqual(list(shown)[0], "DPS")                  # first in the row
        tip = panel.floor_boxes["DPS"][0].toolTip()
        self.assertIn("80% of 624", tip)
        self.assertIn("physical + elemental DPS", tip)
        self.assertEqual(panel.floor_boxes["DPS"][1].toolTip(), tip)
        lines = {}
        # 1.0 (v0.79.6): the site lists "#% increased Critical Hit Chance" under two ids and
        # nothing tells the weapon's local one apart yet, so the crit line has no stat to
        # weigh: it is left to its total, which covers it (one real search will settle it)
        # Since 1.0.0.30 (the merge) only the DPS total is ticked at first, so the line is
        # in no search until the user ticks Critical Chance, as its reason says
        crit_line = panel.keep_lines[self.CRIT]
        self.assertEqual(crit_line.result.candidate.problem, "its text fits several trade stats")
        self.assertFalse(crit_line.tick.isChecked())
        self.assertEqual(crit_line.reason,
                         "left to the item's total: tick Critical Chance under Floors")
        self.assertFalse(panel.floor_boxes["CritChance"][0].isChecked())
        for key, total in ((self.PHYS, "DPS ≥ 499"),
                           (self.LIGHTNING, "DPS ≥ 499")):
            line = panel.keep_lines[key]
            self.assertLess(float(line.gain.text().replace("−", "-")), -2, key)   # a large loss
            self.assertTrue(line.tick.isChecked(), key)
            self.assertFalse(line.must.isChecked(), key)        # the total is its minimum
            self.assertNotEqual(line.text.property("role"), "help", key)   # not greyed
            self.assertNotIn("covered by", line.reason, key)
            self.assertIn(total, line.tick.toolTip(), key)
            lines[key] = line.result.candidate.stat_id
        bonus = panel.keep_lines["keep3|+#% to Critical Damage Bonus"]
        self.assertTrue(bonus.tick.isChecked() and bonus.must.isChecked())   # not a total
        # a suggested local line with a gain competes for the ticks like any other (before:
        # left to Critical Chance, so Best mix weighed only the crit bonus and skill levels);
        # the 1.0 crit line isn't offered until its stat is known (above)
        self.assertNotIn("suffix|#% increased Critical Hit Chance", panel.stat_lines)
        # a suggestion of the same trade stat as one of the spear's own lines: since 1.0.0.26
        # (v0.80.4 on the branch) the spear's line stands for it (searched once, as Keep's), the
        # suggestion is neither shown nor ticked (v0.74.7 ticked it beside the kept line)
        phys = panel.stat_lines["prefix|#% increased Physical Damage"]
        self.assertEqual(panel.twins.get("prefix|#% increased Physical Damage"), self.PHYS)
        self.assertFalse(phys.tick.isChecked())
        self.assertFalse(panel._stat_shown("prefix|#% increased Physical Damage"))
        self.assertFalse(panel.stat_lines["suffix|#% increased Attack Speed"].tick.isChecked())
        panel.set_mode("mix")
        weighted = {w.id for _k, w in panel.mix_parts()[0]}
        for key, stat_id in lines.items():
            self.assertIn(stat_id, weighted, key)
        for mode in ("normal", "mix"):
            panel.set_mode(mode)
            q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
            self.assertEqual(q["filters"]["equipment_filters"]["filters"],
                             {"dps": {"min": 499}}, mode)
            ids = [f["id"] for g in q["stats"] for f in g["filters"]]
            for key, stat_id in lines.items():
                self.assertIn(stat_id, ids, (mode, key))
            if mode == "mix":
                weight = next(g for g in q["stats"] if g["type"] == "weight")
                self.assertTrue(set(lines.values()) <= {f["id"] for f in weight["filters"]})
                required = next((g for g in q["stats"] if g["type"] == "and"), {"filters": []})
                self.assertFalse(set(lines.values()) & {f["id"] for f in required["filters"]})
        self.assertEqual(self.transport.requests, [])

    # ---- v1.0.0.16: measured on the item as worn; a line at its cap is a floor ----------------

    def worn_spear(self, settled=True):
        if settled:
            self.settle_crit()
        app, panel = self.open(mode="worn", slot="Weapon 1")
        self.ranked(app, panel)
        return app, panel

    def set_goal(self, panel, mode):
        from windhover.pob.goals import Goal
        panel.editor.set_goal(Goal(mode=mode), panel.build_metrics())
        panel.editor.goal = Goal(mode=mode)
        panel._goal_edited()

    def test_a_suggested_stat_is_measured_on_the_spear_as_worn(self):
        """The fake's plain copy gives attack speed nothing and a crit line 4 %; on top of
        the spear as worn attack speed adds 20 % and more crit nothing."""
        app, panel = self.worn_spear()
        speed = panel.stat_lines["suffix|#% increased Attack Speed"]
        self.assertTrue(speed.result.on_worn)
        self.assertEqual(speed.gain.text(), "+20.0")
        self.assertTrue(speed.tick.isChecked())
        self.assertIn("put on top of your item as it is", speed.tick.toolTip())
        self.assertNotIn("plain copy", speed.tick.toolTip())
        more = panel.stat_lines["suffix|#% increased Critical Hit Chance"]   # 1.0, settled
        self.assertEqual(more.result.score, 0.0)
        self.assertEqual(more.gain.text(), "±0")
        self.assertFalse(more.tick.isChecked())
        self.assertIn("already reaches the cap", more.reason)

    def test_the_least_sum_is_read_against_your_items_own_sum(self):
        """v1.0.0.25 (the maintainer's report: "343 ≈ +34.3 %" while the listings found gained 1 to
        9 %): a listing replaces the spear, whose weighted lines make a sum of their own."""
        from windhover.ui.upgrade_panel import whole
        app, panel = self.worn_spear()
        panel.set_mode("mix")
        chosen, _notes = panel.mix_parts()
        weights = {w.id: w.weight for _k, w in chosen}
        own = sum(weights[r.candidate.stat_id] * r.candidate.typical_value
                  for r in panel.keep_results
                  if r.kind == "explicit" and r.candidate.stat_id in weights)
        self.assertGreater(own, 0)                       # the spear's lines are weighted
        self.assertAlmostEqual(panel.own_sum(), own)
        scale = panel.measured.scale
        for total in (panel.least_total(), own, own + 3 * scale):
            panel.total_field.set_value(total)
            panel._total_set()
            gain = (total - own) / scale
            self.assertEqual(panel.total_gain.text(),
                             "≈ " + (f"{gain:+.1f}".replace("-", "−") if abs(gain) >= 0.05
                                     else "±0") + " % for your goal")
        self.assertIn(f"weighted sum of {whole(own)}", panel.total_gain.toolTip())
        self.assertIn("A listing replaces it", panel.total_gain.toolTip())
        panel.total_field.set_value(0)
        panel._total_set()
        self.assertEqual(panel.total_gain.text(), "no minimum: the site only sorts")
        self.assertEqual(self.transport.requests, [])

    def test_one_trade_stat_is_shown_and_sent_one_way_only(self):
        """v1.0.0.26 (the maintainer's report: Keep's "+28% to Critical Damage Bonus" read must
        while Add's "+21% to Critical Damage Bonus" read weighted): the line of your item
        wins; the suggestion of the same trade stat is neither shown nor sent."""
        from windhover.pricing import upgrade_query as uq
        app, panel = self.worn_spear()
        keep_key = next(k for k, l in panel.keep_lines.items()
                        if "Critical Damage Bonus" in l.result.candidate.text)
        stat = panel.keep_lines[keep_key].result.candidate.stat_id
        add_key = next(k for k, l in panel.stat_lines.items()
                       if l.result.candidate.stat_id == stat)
        self.assertEqual(panel.twins.get(add_key), keep_key)
        self.assertFalse(panel._stat_shown(add_key))
        self.assertFalse(panel.ticks[add_key])
        self.assertNotIn(add_key, panel.hidden_stats())          # not behind "Show N more"
        panel.show_all = True                                    # nor with every stat open
        self.assertFalse(panel._stat_shown(add_key))
        panel.show_all = False
        tip = panel.keep_lines[keep_key].tick.toolTip()
        self.assertIn(panel.stat_lines[add_key].result.candidate.text, tip)
        self.assertIn("shown and searched once, here", tip)
        twins = [k for k, l in panel.stat_lines.items() if not panel._stat_shown(k)
                 and l.result.candidate.stat_id in {r.candidate.stat_id
                                                    for r in panel.keep_results}]
        self.assertTrue(set(twins) <= set(panel.twins))

        def sent():
            q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]["stats"]
            return [(g["type"], f.get("value")) for g in q for f in g["filters"]
                    if f["id"] == stat]

        for mode in ("normal", "mix"):
            panel.set_mode(mode)
            for must in (True, False):
                panel.keep_lines[keep_key].must.setChecked(must)
                panel.keep_lines[keep_key].tick.setChecked(True)
                out = sent()
                weight = panel.weight_of(keep_key)
                if mode == "mix" and must:          # required and weighted: Keep's only
                    self.assertEqual(sorted(t for t, _v in out), ["and", "weight"])
                else:
                    self.assertEqual(len(out), 1, (mode, must, out))
                for kind, value in out:
                    if kind == "weight":
                        self.assertEqual(value["weight"], weight)   # Keep's, never Add's
                    elif kind == "and" or (kind == "count" and must):
                        self.assertEqual(value.get("min"),
                                         panel.minimums[keep_key])  # from your own roll
            panel.keep_lines[keep_key].tick.setChecked(False)
            self.assertEqual(sent(), [])           # unticked: the stat isn't searched at all
        self.assertEqual(self.transport.requests, [])

    def test_without_the_worn_measurement_the_plain_copy_is_used(self):
        """The fake's "keep" mode answers like an older worker: no "worn"."""
        app, panel = self.spear(settled=True)
        crit = panel.stat_lines["suffix|#% increased Critical Hit Chance"]
        self.assertFalse(crit.result.on_worn)
        self.assertIn("on a plain copy of the slot's item", crit.tick.toolTip())
        self.assertFalse(any(l.result.capped for l in panel.keep_lines.values()))

    def test_a_line_at_its_cap_is_a_floor_not_a_weight(self):
        """The spear's "62% increased Critical Hit Chance" (1.0's wording, its stat settled:
        settle_crit) loses 97 % when taken away and more of it adds nothing; the fake's cap
        is at 61 % (0.5's "+7.14% to Critical Hit Chance" had it at +7.05 %). It is required
        at 61 in both kinds of search, never weighted, and Normal never sorts by it."""
        from windhover.pricing import upgrade_query as uq
        app, panel = self.worn_spear()
        crit = panel.keep_lines[self.CRIT]
        self.assertTrue(crit.result.capped)
        self.assertEqual(crit.gain.text(), "−97.0")
        self.assertIn("at cap: floor", crit.reason)
        self.assertTrue(crit.tick.isChecked() and crit.must.isChecked())
        self.assertEqual(crit.minimum.value(), 61)
        for tip in (crit.tick.toolTip(), crit.weight.toolTip()):
            self.assertIn("At its cap", tip)
            self.assertIn("61", tip)
        self.assertEqual(panel.weight_of(self.CRIT), 0.0)
        self.assertIsNone(crit.weight.value())
        phys = panel.keep_lines[self.PHYS]                 # below any cap: weighted as before
        self.assertFalse(phys.result.capped)
        self.assertNotIn("at cap", phys.reason)
        self.assertFalse(phys.must.isChecked())
        self.assertGreater(panel.weight_of(self.PHYS), 0)
        crit_id = crit.result.candidate.stat_id
        self.assertNotEqual(panel.sort_stat(), crit_id)
        for mode in ("normal", "mix"):
            panel.set_mode(mode)
            q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
            required = next(g for g in q["stats"] if g["type"] == "and")
            floor = [f for f in required["filters"] if f["id"] == crit_id]
            self.assertEqual([f["value"] for f in floor], [{"min": 61}], mode)
            others = [f["id"] for g in q["stats"] if g["type"] != "and" for f in g["filters"]]
            self.assertNotIn(crit_id, others, mode)          # once, and never weighted
        chosen, notes = panel.mix_parts()
        self.assertNotIn(self.CRIT, [k for k, _w in chosen])
        self.assertFalse(any("cap" in n for n in notes))
        crit.must.setChecked(False)                          # the user's choice: no floor
        _chosen, notes = panel.mix_parts()
        self.assertTrue(any("at a cap and not Must" in n for n in notes), notes)
        self.assertEqual(self.transport.requests, [])

    def test_the_floor_follows_the_goal_unless_the_user_changed_the_line(self):
        app, panel = self.worn_spear()
        self.set_goal(panel, "ehp")                          # crit gives the goal nothing
        crit = panel.keep_lines[self.CRIT]
        self.assertFalse(crit.result.capped)
        self.assertNotIn("at cap", crit.reason)
        self.assertFalse(panel.musts.get(self.CRIT))
        self.assertEqual(panel.minimums[self.CRIT], 49)      # 80 % of 62, as before
        self.set_goal(panel, "dps")
        self.assertTrue(panel.keep_lines[self.CRIT].result.capped)
        self.assertTrue(panel.musts.get(self.CRIT))
        self.assertEqual(panel.minimums[self.CRIT], 61)
        panel.keep_lines[self.CRIT].must.setChecked(False)   # the user's own choice stays
        self.set_goal(panel, "ehp")
        self.set_goal(panel, "dps")
        self.assertFalse(panel.musts.get(self.CRIT))
        self.assertIn("at cap: floor", panel.keep_lines[self.CRIT].reason)

    def test_a_resistance_at_its_cap_is_a_floor(self):
        """The ring's "+30% to Fire Resistance": 25 % reach the cap (the fake), more adds
        nothing on top of it."""
        app, panel = self.open(mode="worn")                              # Ring 2
        self.ranked(app, panel)
        fire = next(l for k, l in panel.keep_lines.items() if "Fire Resistance" in k)
        self.assertTrue(fire.result.capped)
        self.assertIn("at cap: floor", fire.reason)
        self.assertTrue(fire.must.isChecked())
        self.assertEqual(fire.minimum.value(), 25.0)

    def test_armour_lines_a_total_covers_stay_with_their_totals(self):
        """The gloves' flat Energy Shield line would read +50 % EHP on top of the worn item
        (a huge local line); the Energy Shield total searches it, so it keeps the plain
        copy's number."""
        wear_gloves(self.build)             # the fake build's glove slot is empty at first
        app, panel = self.open(mode="worn", slot="Gloves")
        self.ranked(app, panel)
        shield = next(l for k, l in panel.stat_lines.items() if "to maximum Energy Shield" in k)
        self.assertFalse(shield.result.on_worn)
        self.assertLess(float(shield.gain.text()), 5.0)                  # never the +25
        self.assertIn("on a plain copy of the slot's item", shield.tick.toolTip())
        # every line no total covers is measured on the gloves as worn
        self.assertTrue(panel.covered)
        for key, line in panel.stat_lines.items():
            self.assertEqual(line.result.on_worn, key not in panel.covered, key)
        self.assertTrue(any(line.result.on_worn for line in panel.stat_lines.values()))

    def test_a_loss_is_a_share_of_the_dps_now_with_pobs_numbers(self):
        """v0.74.8 (the maintainer's point 5): the fake crit line leaves 3 % of the DPS: −97.0,
        and the tooltip gives PoB's DPS with and without the line."""
        app, panel = self.spear()
        crit = panel.keep_lines[self.CRIT]
        self.assertEqual(crit.gain.text(), "−97.0")
        tip = crit.tick.toolTip()
        self.assertIn("Without it: DPS −97", tip)
        self.assertIn(" with it, ", tip)
        self.assertIn(" without.", tip)
        phys = panel.keep_lines[self.PHYS]
        self.assertEqual(phys.gain.text(), "−43.0")       # 57 % of the DPS left

    def test_the_default_is_the_same_every_time_the_panel_opens(self):
        app, panel = self.spear()
        first = (dict(panel.ticks), dict(panel.musts),
                 {k: b.isChecked() for k, (b, _f) in panel.floor_boxes.items()})
        panel.set_mode("mix")
        for _ in range(2):
            panel._start_rank()             # the slot chosen again: the kept measurement
            self.ranked(app, panel)
            again = (dict(panel.ticks), dict(panel.musts),
                     {k: b.isChecked() for k, (b, _f) in panel.floor_boxes.items()})
            self.assertEqual(again, first)

    def test_an_unticked_line_is_left_to_its_total(self):
        app, panel = self.spear()
        phys = panel.keep_lines[self.PHYS]
        phys.tick.setChecked(False)
        self.assertEqual(phys.reason, "covered by DPS ≥ 499")
        self.assertEqual(phys.text.property("role"), "help")            # greyed
        self.assertNotIn(phys.result.candidate.stat_id,
                         [c.stat_id for _k, c, _m in panel.chosen_stats()])
        panel.floor_boxes["DPS"][0].setChecked(False)
        self.assertEqual(phys.reason,
                         "left to the item's total: tick DPS under Floors")
        panel.floor_boxes["PhysicalDPS"][0].setChecked(True)         # a floor of its own
        self.assertEqual(phys.reason, "covered by Physical DPS ≥ 449")
        phys.tick.setChecked(True)                                   # a line again
        self.assertIn(phys.result.candidate.stat_id,
                      [c.stat_id for _k, c, _m in panel.chosen_stats()])

    def test_the_floors_are_the_weapons_numbers_without_its_runes(self):
        """v1.0.0.11: the bridge's numbers without the runes pre-fill the row (385 + 175 =
        560 → DPS 448, not 499); the tooltips say so; Sockets stays the worn item's."""
        app, panel = self.open(mode="bare", slot="Weapon 1")
        self.ranked(app, panel)
        shown = {k: (b.isChecked(), f.value()) for k, (b, f) in panel.floor_boxes.items()
                 if not b.isHidden()}
        self.assertEqual(shown, {"DPS": (True, 448.0),
                                 "PhysicalDPS": (False, 385.0), "ElementalDPS": (False, 175.0),
                                 "CritChance": (False, 12.14), "AttackRate": (False, 1.4),
                                 "Sockets": (False, 2.0)})
        self.assertIn("80% of 560 (your weapon's physical + elemental DPS, without your "
                      "runes)", panel.floor_boxes["DPS"][0].toolTip())
        self.assertIn("without its runes (your quality kept)",
                      panel.floor_boxes["PhysicalDPS"][0].toolTip())
        self.assertNotIn("without its runes", panel.floor_boxes["Sockets"][0].toolTip())
        self.assertEqual(panel.own_runes, 2)             # the socket hint still counts them
        self.assertEqual(self.transport.requests, [])

    def test_the_other_totals_are_floors_only_when_ticked_on_purpose(self):
        """v1.0.0.10: ticked by hand, Physical DPS and Critical Chance are sent beside DPS at
        the weapon's own numbers; a mix copied back restores them."""
        from windhover.pricing import upgrade_query as uq
        app, panel = self.spear(settled=True)
        crit = panel.keep_lines[self.CRIT]
        self.assertTrue(crit.tick.isChecked())                      # a weighted line
        self.assertFalse(panel.floor_boxes["CritChance"][0].isChecked())
        crit.tick.setChecked(False)
        self.assertEqual(crit.reason,
                         "left to the item's total: tick Critical Chance under Floors")
        panel.floor_boxes["CritChance"][0].setChecked(True)
        panel.floor_boxes["PhysicalDPS"][0].setChecked(True)
        self.assertEqual(crit.reason, "covered by Critical Chance ≥ 12.14")
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        self.assertEqual(q["filters"]["equipment_filters"]["filters"],
                         {"dps": {"min": 499}, "pdps": {"min": 449}, "crit": {"min": 12.14}})
        snap = panel.snapshot()["floors"]
        self.assertEqual(snap["DPS"], (True, 499.0))
        self.assertEqual(snap["CritChance"], (True, 12.14))
        self.assertEqual(self.transport.requests, [])


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class SlotListTests(PanelBase):
    """v0.67.0 (the maintainer's in-game test, point 6): the slot list shows each slot's item as
    a tooltip on hover, in the list and on the chosen slot. Since v1.0.0.19 the list holds the
    slots' names only: the item is named once, with its real rarity."""

    def setUp(self):
        super().setUp()
        wear_gloves(self.build)

    def texts(self, panel):
        return [panel.slot_box.itemText(i) for i in range(panel.slot_box.count())]

    def test_the_list_names_slots_and_the_item_is_named_once_with_its_rarity(self):
        from windhover.ui import ingame
        from windhover.ui.themes import theme_of
        app, panel = self.open(slot="Gloves")
        texts = self.texts(panel)
        self.assertIn("Gloves", texts)
        self.assertFalse(any("Test Mitts" in t for t in texts), texts)
        self.assertTrue(any(t.endswith(" · (empty)") for t in texts), texts)
        # the item once, in its real rarity's colour and word (PoB's, never assumed)
        rarity = panel.gear_of("Gloves").rarity
        self.assertEqual(panel.item_rarity(), rarity)
        line = panel.card.name.text()                 # the card (v1.0.0.22)
        self.assertEqual(line.count("Test Mitts"), 1)
        self.assertIn(f"color:{ingame.rarity_colour(rarity, theme_of(panel))}", line)
        self.assertIn(rarity.lower(), panel.card.sub.text().split(" · "))
        app.main_window.set_theme("violet")           # the colour follows the theme
        self.assertIn(f"color:{ingame.rarity_colour(rarity, theme_of(panel))}",
                      panel.card.name.text())
        self.assertEqual(self.transport.requests, [])

    def test_the_timing_is_in_measure_agains_tooltip(self):
        app, panel = self.open(slot="Gloves")
        self.ranked(app, panel)
        self.assertEqual(panel.stats_status.text(), "")
        self.assertRegex(panel.retry_button.toolTip(), r"\d+ stats measured")
        self.assertIn("kept until the build changes", panel.retry_button.toolTip())

    def test_a_hovered_row_and_the_chosen_slot_show_the_item(self):
        app, panel = self.open(slot="Gloves")
        i = panel.slot_box.findData("Gloves")
        panel._slot_hovered(i)              # the list's row (a real popup can't open here)
        tip = panel._slot_tip
        self.assertTrue(tip is not None and tip.isVisible())
        lines = tip.lines()
        self.assertIn("Test Mitts", lines)
        self.assertTrue(any("+57 to maximum Energy Shield" in l for l in lines), lines)
        panel._hide_slot_tip()
        self.assertFalse(tip.isVisible())
        panel.slot_box.hover_changed.emit(True)      # the mouse over the closed box
        self.assertTrue(tip.isVisible())
        self.assertIn("Test Mitts", tip.lines())
        panel.slot_box.hover_changed.emit(False)
        self.assertFalse(tip.isVisible())
        empty = next(s for s, t in panel.targets.items() if not t.name)
        panel._slot_hovered(panel.slot_box.findData(empty))
        self.assertIn("Empty slot.", tip.lines())
        panel.close_sheet()
        self.assertFalse(tip.isVisible())


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class NoFlashTests(PanelBase):
    """v0.68.1 (the maintainer's in-game test, point 8): opening the panel, showing the measured
    stats, the listings, the worse ones, Best mix and the slot tooltip shows no window but
    the panel's own tooltips (a widget shown before it has a parent is a window for an
    instant: the flashing windows, tests/window_scan.py)."""

    ALLOWED = {"MainWindow", "OverlayWindow", "ItemTip", "ItemTooltip"}
    maxDiff = None

    def test_no_window_flashes_while_the_panel_fills(self):
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QWidget
        shown = []
        step = ["open"]

        class Spy(QObject):
            def eventFilter(self, obj, event):   # noqa: N802
                if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) \
                        and obj.isWindow():
                    shown.append((step[0], type(obj).__name__, obj.objectName()))
                    if os.environ.get("FLASH_STACKS"):
                        import traceback
                        print("FLASH", obj.text()[:40] if hasattr(obj, "text") else "",
                              [f"{f.lineno} {f.line}" for f in traceback.extract_stack()[-6:-1]])
                return False

        spy = Spy()
        self.qt.installEventFilter(spy)
        try:
            wear_gloves(self.build)
            app, panel = self.open(mode="keep", slot="Gloves")
            step[0] = "ranked"
            self.ranked(app, panel)
            step[0] = "more stats"
            if not panel.more_stats.isHidden():
                panel.more_stats.click()
            step[0] = "search"
            panel.search_button.click()
            self.compared(app, panel)
            step[0] = "worse"
            panel.show_worse = True
            panel._refill()
            step[0] = "mix"
            panel.set_mode("mix")
            step[0] = "slot tooltip"
            panel._slot_hovered(panel.slot_box.findData("Gloves"))
            self.qt.processEvents()
            panel._hide_slot_tip()
            step[0] = "goal editor"                    # v1.0.0.21: in the stats' place
            panel.goal_button.click()
            self.qt.processEvents()
            panel.editor.mode.set_value("custom")
            panel.editor._mode_changed()
            panel.editor.add_part.click()
            panel.editor.add_floor.click()
            panel.editor.add_always.click()
            self.qt.processEvents()
            panel.editor.done.click()
            self.qt.processEvents()
            step[0] = "the three arrangements"         # v1.0.0.22: the parts re-arranged,
            from tests.layout_check import settle      # Search moved into the bar and back
            seen = set()
            for width in (1024, 1500, 2300, 1024, 2300):
                app.main_window.resize(width, 800)
                settle()
                seen.add(panel.arrangement)
            self.assertEqual(seen, {"narrow", "medium", "wide"})
            step[0] = "floors"
            if not panel.floors_off.isHidden():
                panel.floors_off.click()
                panel.floors_off.click()
            step[0] = "card"
            panel._card_hover(True)
            self.qt.processEvents()
            panel._card_hover(False)
            step[0] = "another slot"
            panel.open_for("Ring 2")
            self.ranked(app, panel)
            self.qt.processEvents()
        finally:
            self.qt.removeEventFilter(spy)
        self.assertEqual([s for s in shown if s[1] not in self.ALLOWED], [])


JEWEL_BASES = '''itemBases["Ruby"] = {
	type = "Jewel",
	tags = { default = true, jewel = true, strjewel = true, },
	implicitModTypes = { },
	req = { },
}
itemBases["Time-Lost Ruby"] = {
	type = "Jewel",
	subType = "Radius",
	tags = { default = true, jewel = true, radius_jewel = true, str_radius_jewel = true, },
	implicitModTypes = { },
	req = { },
}
'''

MOD_JEWEL = '''return {
	["JewelArmour"] = { type = "Prefix", affix = "Armoured", "(10-20)% increased Armour", statOrder = { 882 }, level = 1, group = "A", weightKey = { "strjewel", "jewel", }, weightVal = { 1, 0 }, modTags = { }, },
	["JewelRadiusArmour"] = { type = "Prefix", affix = "Armoured", "(2-3)% increased Armour", statOrder = { 882 }, level = 1, group = "A", weightKey = { "str_radius_jewel", "jewel", }, weightVal = { 1, 0 }, modTags = { }, },
	["JewelMaximumEnergyShield"] = { type = "Prefix", affix = "Shimmering", "(10-20)% increased maximum Energy Shield", statOrder = { 1 }, level = 1, group = "B", weightKey = { "intjewel", "jewel", }, weightVal = { 1, 0 }, modTags = { }, },
	["JewelCriticalDamage"] = { type = "Suffix", affix = "of Potency", "(10-20)% increased Critical Damage Bonus", statOrder = { 2 }, level = 1, group = "C", weightKey = { "strjewel", "intjewel", "jewel", }, weightVal = { 1, 1, 0 }, modTags = { }, },
}
'''

JEWELS = """		<Item id="7">
			Rarity: RARE
Blood Spark
Ruby
Implicits: 0
14% increased Armour
		</Item>
		<Item id="8">
			Rarity: RARE
Rapture Shine
Time-Lost Ruby
Implicits: 0
2% increased Armour
		</Item>
"""


def wear_jewels(build, folder):
    """Two tree jewels in the test build (a Ruby and a Time-Lost Ruby, a third socket
    empty) and PoB's jewel bases and jewel mods in the fake PoB folder."""
    text = build.read_text(encoding="utf-8")
    text = text.replace("		<ItemSet ", JEWELS + "		<ItemSet ", 1)
    text = text.replace('<Spec title="Endgame" treeVersion="0_5" nodes="1,2,3"/>',
                        '<Spec title="Endgame" treeVersion="0_5" nodes="1,2,3,10,11,12">'
                        '<Sockets><Socket nodeId="10" itemId="7"/><Socket nodeId="11" '
                        'itemId="8"/><Socket nodeId="12" itemId="0"/></Sockets></Spec>', 1)
    build.write_text(text, encoding="utf-8")
    (folder / "Data" / "Bases" / "jewel.lua").write_text(JEWEL_BASES, encoding="utf-8")
    (folder / "Data" / "ModJewel.lua").write_text(MOD_JEWEL, encoding="utf-8")


@tests.needs_regex_data
@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class JewelTests(PanelBase):
    """v0.68.0 (the maintainer's in-game test, point 7): normal tree jewels in the slot list, each
    by name, with their own type's stats; no Time-Lost jewel, no empty socket."""

    def setUp(self):
        super().setUp()
        wear_jewels(self.build, self.folder)

    def test_a_ruby_is_listed_and_searched_with_its_own_stats(self):
        from windhover.pricing import upgrade_query as uq
        app, panel = self.open(slot="Jewel 10")
        texts = [panel.slot_box.itemText(i) for i in range(panel.slot_box.count())]
        self.assertIn("Jewel 1", texts)                # the slot's name only (v1.0.0.19)
        self.assertIn("Blood Spark", panel.card.name.text())
        self.assertFalse(any("Rapture Shine" in t.name for t in panel.targets.values()))
        self.assertNotIn("Jewel 11", panel.targets)
        self.assertNotIn("Jewel 12", panel.targets)                         # empty
        self.ranked(app, panel)
        self.assertEqual(panel.target.slot, "Jewel 10")
        offered = {r.candidate.template for r in panel._all_results() if r.kind == "add"}
        self.assertIn("#% increased Armour", offered)
        self.assertIn("#% increased Critical Damage Bonus", offered)
        self.assertNotIn("#% increased maximum Energy Shield", offered)     # a Sapphire's
        armour = next(r.candidate for r in panel._all_results()
                      if r.candidate.template == "#% increased Armour")
        self.assertEqual(armour.text, "15% increased Armour")    # (10-20), not the radius (2-3)
        self.assertTrue(panel.floors_row.isHidden())
        q = uq.build_upgrade_query(panel.current_search()).to_json()["query"]
        self.assertEqual(q["type"], "Ruby")
        self.assertEqual(q["filters"]["type_filters"]["filters"]["category"],
                         {"option": "jewel"})
        self.assertEqual(self.transport.requests, [])


GLOVES = """		<Item id="5">
			Rarity: RARE
Test Mitts
Sirenscale Gloves
Implicits: 0
+57 to maximum Energy Shield
+42 to maximum Life
		</Item>
"""


def wear_gloves(build):
    """Puts a pair of rare gloves into the test build's copy (the small build wears no
    armour)."""
    text = build.read_text(encoding="utf-8")
    text = text.replace("		<ItemSet ", GLOVES + "		<ItemSet ", 1)
    text = text.replace('<Slot name="Ring 1" itemId="1"/>',
                        '<Slot name="Ring 1" itemId="1"/>\n			<Slot name="Gloves" itemId="5"/>', 1)
    build.write_text(text, encoding="utf-8")
