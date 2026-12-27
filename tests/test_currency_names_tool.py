"""pricing/names_update.py (Settings → Update item names, and tools/update_currency_names.py;
no network: every request is answered by a fake) and the Currency Exchange id matcher
(pricing/exchange_ids.py)."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.http import project_agent
from windhover.pricing import names_update as nu
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.http import ALLOWED_HOSTS, NAME_SOURCE_HOSTS, HttpError, check_request
from tests.pricing_fakes import UA, Clock, ok

ROOT = Path(tests.__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("update_currency_names",
                                               ROOT / "tools" / "update_currency_names.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


class WikiByNameTests(unittest.TestCase):
    def test_only_unique_items_in_exchange_folders_are_accepted(self):
        rows = [
            {"id": "Metadata/Items/SoulCores/RuneLifeLesser", "name": "Lesser Body Rune"},
            {"id": "Metadata/Items/Currency/A", "name": "Twice"},
            {"id": "Metadata/Items/Currency/B", "name": "Twice"},            # ambiguous
            {"id": "Metadata/Items/Armours/Gloves/X", "name": "Glove Thing"},  # not exchange
            {"id": "Metadata/Items/Gem/SupportGemKalisa", "name": "Kalisa's Crescendo"},
            {"id": "Metadata/Items/Brequel/FruitBelt", "name": "Banded Wombgift"},
        ]
        self.assertEqual(nu.ids_by_name(rows),
                         {"Lesser Body Rune": "Metadata/Items/SoulCores/RuneLifeLesser",
                          "Kalisa's Crescendo": "Metadata/Items/Gem/SupportGemKalisa",
                          "Banded Wombgift": "Metadata/Items/Brequel/FruitBelt"})
        # the wiki's escaped spelling is asked for too
        self.assertIn('"Kalisa&#039;s Crescendo"', nu.where_names(["Kalisa's Crescendo"]))

    def test_cargo_rows_unescape_and_errors(self):
        rows = nu.cargo_rows({"cargoquery": [
            {"title": {"name": "Kalisa&#039;s Crescendo", "id": "Metadata/Items/Gem/K"}},
            {"title": {"name": "", "id": "Metadata/Items/Gem/Empty"}}]})
        self.assertEqual(rows, [{"id": "Metadata/Items/Gem/K", "name": "Kalisa's Crescendo"}])
        with self.assertRaises(HttpError):
            nu.cargo_rows({"error": {"code": "x"}})

    def test_the_tool_uses_the_shared_module(self):
        self.assertIs(tool.apply_repoe, nu.apply_repoe)
        self.assertIs(tool.static_names, nu.static_names)

    def test_static_names_skip_headers_and_waystones(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "static.json"
            path.write_text(json.dumps({"result": [
                {"id": "Expedition", "entries": [
                    {"id": "expedition-logbook", "text": "Expedition Logbook"},
                    {"id": "sep", "text": "Flux"}]},
                {"id": "Waystones", "entries": [{"id": "w1", "text": "Waystone (Tier 1)"}]},
            ]}), encoding="utf-8")
            self.assertEqual(nu.static_names(path), ["Expedition Logbook"])


class RePoETests(unittest.TestCase):
    """The RePoE step (no network: the list is passed in). Cases from the real data
    (2026-12-06): the wiki's old Crisis Fragment ids, uncut gem levels, the Orbs of
    Sacrifice the wiki has no id for."""
    DATA = {
        "Metadata/Items/Pinnacle/PinnacleKey1": {
            "name": "Ancient Crisis Fragment", "release_state": "released",
            "item_class": "PinnacleKey_OLD"},
        "Metadata/Items/Pinnacle/BurningMonolithKey1": {
            "name": "Ancient Crisis Fragment", "release_state": "released",
            "item_class": "PinnacleKeyStackable"},
        "Metadata/Items/Gems/SkillGemUncut2": {"name": "Uncut Skill Gem", "release_state": "released"},
        "Metadata/Items/Gems/SkillGemUncut3": {"name": "Uncut Skill Gem", "release_state": "released"},
        "Metadata/Items/Currency/OrbWeapon": {"name": "Yaomac&#039;s Orb of Sacrifice",
                                              "release_state": "released"},
        "Metadata/Items/Currency/Twin1": {"name": "Twin Thing", "release_state": "released"},
        "Metadata/Items/Currency/Twin2": {"name": "Twin Thing", "release_state": "released"},
        "Metadata/Items/Currency/Unreleased": {"name": "Future Orb", "release_state": "unreleased"},
        "Metadata/Items/Currency/Renamed": {"name": "Orb of New Name", "release_state": "released"},
    }

    def run_step(self, names, traded, wanted, skip=lambda i: False):
        return nu.apply_repoe(names, set(traded), wanted, nu.repoe_names(self.DATA),
                                nu.repoe_names(self.DATA, current_only=False), skip=skip)

    def test_traded_id_named_and_the_wikis_old_id_replaced(self):
        names = {"Metadata/Items/Pinnacle/PinnacleKey1": "Ancient Crisis Fragment"}
        report = self.run_step(names, ["Metadata/Items/Pinnacle/BurningMonolithKey1"], [])
        self.assertEqual(names, {"Metadata/Items/Pinnacle/BurningMonolithKey1":
                                 "Ancient Crisis Fragment"})
        self.assertEqual(report["replaced"], [("Metadata/Items/Pinnacle/PinnacleKey1",
                                               "Metadata/Items/Pinnacle/BurningMonolithKey1",
                                               "Ancient Crisis Fragment")])

    def test_names_shared_by_traded_ids_and_rule_ids_are_never_used(self):
        names = {}
        gems = ["Metadata/Items/Gems/SkillGemUncut2", "Metadata/Items/Gems/SkillGemUncut3"]
        report = self.run_step(names, gems, [])
        self.assertEqual((names, len(report["ambiguous"])), ({}, 2))
        patterns = nu.rule_ids(ExchangeIds.from_file())
        self.assertTrue(any(p.fullmatch(gems[0]) for p in patterns))
        self.assertFalse(any(p.fullmatch("Metadata/Items/Currency/OrbWeapon") for p in patterns))
        report = self.run_step(names, gems, [],
                               skip=lambda i: any(p.fullmatch(i) for p in patterns))
        self.assertEqual((names, report["ambiguous"]), ({}, []))

    def test_exchange_list_names_by_name_unique_and_current_only(self):
        names = {}
        report = self.run_step(names, [], ["Yaomac's Orb of Sacrifice", "Twin Thing",
                                           "Future Orb"])
        self.assertEqual(report["by_name"], {
            "Yaomac's Orb of Sacrifice": "Metadata/Items/Currency/OrbWeapon"})   # unescaped
        names = {}
        self.run_step(names, ["Metadata/Items/Currency/Twin2"], ["Twin Thing"])
        self.assertEqual(names, {"Metadata/Items/Currency/Twin2": "Twin Thing"})   # the traded one

    def test_cross_check_reports_differences_and_keeps_ours(self):
        names = {"Metadata/Items/Currency/Renamed": "Orb of Old Name"}
        report = self.run_step(names, ["Metadata/Items/Currency/Renamed"], [])
        self.assertEqual(names["Metadata/Items/Currency/Renamed"], "Orb of Old Name")
        self.assertEqual(report["differs"], [("Metadata/Items/Currency/Renamed",
                                              "Orb of Old Name", "Orb of New Name")])


HOUR = 3600
CX_URL = "https://web.poecdn.com/api/currency-exchange/poe2"
REPOE_UNIQUES = {
    "1": {"name": "Drillneck", "is_alternate_art": False, "visual_identity": {
        "dds_file": "Art/2DItems/Quivers/Uniques/Drillneck.dds"}},
    "2": {"name": "Grip of Kulemak", "is_alternate_art": True, "visual_identity": {
        "dds_file": "Art/2DItems/Rings/Uniques/KulemakAlt.dds"}},
    "3": {"name": "Grip of Kulemak", "is_alternate_art": False, "visual_identity": {
        "dds_file": "Art/2DItems/Rings/Uniques/Kulemak.dds"}},
    "4": {"name": "Odd One", "visual_identity": {"dds_file": "../../etc/passwd.dds"}},
}
REPOE = {
    "Metadata/Items/Armours/Gloves/GlovesInt6": {
        "name": "Sirenscale Gloves", "release_state": "released",
        "visual_identity": {"dds_file": "Art/2DItems/Armours/Gloves/Basetypes/GlovesInt06.dds"}},
    "Metadata/Items/Currency/NewOrb": {"name": "Orb of Launch", "release_state": "released"},
    "Metadata/Items/Currency/WikiKnows": {"name": "Wiki Orb", "release_state": "released"},
    "Metadata/Items/Currency/ListOnly": {"name": "Catalogue Orb", "release_state": "released"},
}


class NamesRouter:
    """Answers exchange hours, the wiki and RePoE by URL; applies the real request guards
    with the hosts the names transport allows; records every request."""

    def __init__(self, hour_ids=None, wiki=None, repoe=REPOE, allowed=None,
                 uniques=REPOE_UNIQUES):
        self.hour_ids = hour_ids or {}
        self.wiki = wiki if wiki is not None else {"Metadata/Items/Currency/WikiKnows": "Wiki Orb"}
        self.repoe = repoe
        self.uniques = uniques
        self.allowed = allowed or (ALLOWED_HOSTS | NAME_SOURCE_HOSTS)
        self.requests = []

    def send(self, method, url, headers, body):
        check_request(url, headers, self.allowed)
        self.requests.append((url, dict(headers)))
        if url.startswith(CX_URL):
            hour = int(url.rsplit("/", 1)[1])
            ids = self.hour_ids.get(hour, ["Metadata/Items/Currency/CurrencyRerollRare"])
            return ok({"next_change_id": hour + HOUR,
                       "markets": [{"league": "L", "market_pair": [i, "divine"]} for i in ids]})
        if url.startswith(nu.WIKI_API):
            if isinstance(self.wiki, Exception):
                raise self.wiki
            from urllib.parse import parse_qs, urlsplit
            where = parse_qs(urlsplit(url).query)["where"][0]
            rows = [{"title": {"name": n, "id": i}} for i, n in self.wiki.items() if f'"{i}"' in where]
            return ok({"cargoquery": rows})
        if url == nu.REPOE_URL:
            if isinstance(self.repoe, Exception):
                raise self.repoe
            return ok(self.repoe)
        if url == nu.REPOE_UNIQUES_URL:
            if isinstance(self.uniques, Exception):
                raise self.uniques
            return ok(self.uniques)
        raise AssertionError(f"unexpected request: {url}")

    def count(self, prefix):
        return sum(u.startswith(prefix) for u, _ in self.requests)


class NameUpdateTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.static = self.root / "static.json"
        self.static.write_text(json.dumps({"result": [{"id": "Currency", "entries": [
            {"id": "x", "text": "Catalogue Orb"}]}]}), encoding="utf-8")
        self.clock = Clock(1_796_432_400.0)   # a whole hour
        self.current = {"updated": "2026-12-06", "names": {
            "Metadata/Items/Currency/CurrencyRerollRare": "Chaos Orb"}, "unnamed": []}

    def update(self, router, current=None):
        return nu.NameUpdate(router, lambda: UA, cx_url=CX_URL,
                             current=current or self.current, static_path=self.static,
                             rules=ExchangeIds.from_file(),
                             hours_path=self.root / "name_update" / "traded_ids.json",
                             clock=self.clock, sleep=self.clock.sleep, monotonic=self.clock)

    def test_full_update_names_new_ids_from_the_wiki_and_repoe(self):
        last = self.clock() - HOUR
        router = NamesRouter({last: ["Metadata/Items/Currency/NewOrb",
                                     "Metadata/Items/Currency/WikiKnows"]})
        steps = []
        result = self.update(router).run(lambda f, t: steps.append((f, t)))
        names = result.data["names"]
        self.assertEqual(names["Metadata/Items/Currency/WikiKnows"], "Wiki Orb")      # wiki
        self.assertEqual(names["Metadata/Items/Currency/NewOrb"], "Orb of Launch")    # RePoE
        self.assertEqual(names["Metadata/Items/Currency/ListOnly"], "Catalogue Orb")  # by name
        self.assertEqual(names["Metadata/Items/Currency/CurrencyRerollRare"], "Chaos Orb")  # kept
        self.assertEqual(result.new_names, ["Catalogue Orb", "Orb of Launch", "Wiki Orb"])
        self.assertEqual(router.count(CX_URL), 28)          # 7 days, one hour every 6 h
        self.assertEqual(router.count(nu.REPOE_URL), 1)
        self.assertEqual(result.hours_downloaded, 28)
        self.assertIn("3 new names (Catalogue Orb, Orb of Launch, Wiki Orb)", result.summary())
        # every request named the tool; progress went up to the end
        for url, h in router.requests:     # the contact from Settings only for GGG (1.0.16.43)
            self.assertEqual(h["User-Agent"], UA if url.startswith(CX_URL) else project_agent(), url)
        self.assertEqual(steps[-1][0], 1.0)
        self.assertEqual([f for f, _ in steps], sorted(f for f, _ in steps))

    def test_requests_to_each_host_are_paced_two_seconds_apart(self):
        router, sent = NamesRouter(), []
        original = router.send
        router.send = lambda method, url, *a: (sent.append((url.split("/")[2], self.clock())),
                                               original(method, url, *a))[1]
        self.update(router).run()
        for host in {h for h, _ in sent}:
            times = [t for h, t in sent if h == host]
            self.assertTrue(all(b - a >= 2.0 for a, b in zip(times, times[1:])), host)

    def test_a_second_update_downloads_only_new_hours(self):
        self.update(NamesRouter()).run()
        self.clock.t += 6 * HOUR
        router = NamesRouter()
        result = self.update(router).run()
        self.assertEqual(router.count(CX_URL), 1)
        self.assertEqual((result.hours_downloaded, result.hours_known), (1, 27))

    def test_cancel_writes_no_names_but_keeps_the_hours_seen(self):
        calls = []

        def cancelled():
            calls.append(1)
            return len(calls) > 3
        with self.assertRaises(nu.UpdateCancelled):
            self.update(NamesRouter()).run(cancelled=cancelled)
        saved = json.loads((self.root / "name_update" / "traded_ids.json").read_text("utf-8"))
        self.assertEqual(len(saved["hours"]), 3)

    def test_wiki_failure_still_uses_repoe(self):
        last = self.clock() - HOUR
        router = NamesRouter({last: ["Metadata/Items/Currency/NewOrb"]},
                             wiki=HttpError("network error: down"))
        result = self.update(router).run()
        self.assertEqual(result.data["names"]["Metadata/Items/Currency/NewOrb"], "Orb of Launch")
        self.assertIn("The wiki didn't answer", result.summary())

    def test_picture_paths_from_repoe(self):
        """v0.37.0: the base items' and uniques' art paths, one more RePoE request (paced);
        a unique's normal art before an alternate; a bad path is dropped."""
        result = self.update(router := NamesRouter()).run()
        self.assertEqual(result.pictures["base"], {
            "Sirenscale Gloves": "Art/2DItems/Armours/Gloves/Basetypes/GlovesInt06.dds"})
        self.assertEqual(result.pictures["unique"], {
            "Drillneck": "Art/2DItems/Quivers/Uniques/Drillneck.dds",
            "Grip of Kulemak": "Art/2DItems/Rings/Uniques/Kulemak.dds"})
        self.assertEqual(router.count(nu.REPOE_UNIQUES_URL), 1)
        self.assertIn("Picture paths: 2 uniques, 1 base types", result.summary())
        self.assertEqual(nu.picture_url(result.pictures["unique"]["Drillneck"]),
                         "https://repoe-fork.github.io/poe2/Art/2DItems/Quivers/Uniques/"
                         "Drillneck.png")
        for bad in ("../../etc/passwd.dds", "Art/2DItems/x.png", "Art/2DItems/../x.dds", None):
            self.assertEqual(nu.picture_url(bad), "")

    def test_uniques_failure_keeps_the_base_paths(self):
        result = self.update(NamesRouter(uniques=HttpError("network error: down"))).run()
        self.assertEqual(set(result.pictures), {"base"})
        self.assertIn("RePoE's uniques didn't load", result.summary())

    def test_repoe_failure_is_reported(self):
        router = NamesRouter(repoe=HttpError("network error: down"))
        result = self.update(router).run()
        self.assertIn("RePoE didn't answer", result.summary())

    def test_price_clients_cannot_reach_the_name_sources(self):
        """Only the names transport allows the wiki and RePoE; the normal one refuses them."""
        router = NamesRouter(allowed=ALLOWED_HOSTS)
        with self.assertRaises(ValueError):
            router.send("GET", nu.REPOE_URL, {"User-Agent": project_agent()}, None)
        self.assertEqual(nu.names_transport().allowed, ALLOWED_HOSTS | NAME_SOURCE_HOSTS)

    def test_the_newer_names_file_is_used(self):
        shipped, mine = self.root / "data.json", self.root / "user.json"
        shipped.write_text(json.dumps({"updated": "2026-12-06", "names": {}}), encoding="utf-8")
        self.assertEqual(nu.names_file_in_use(shipped, mine), shipped)   # no update yet
        nu.write_names_file(mine, {"updated": "2026-12-06T14:00", "names": {"a": "A"}})
        self.assertEqual(nu.names_file_in_use(shipped, mine), mine)
        shipped.write_text(json.dumps({"updated": "2026-12-12T09:00", "names": {}}),
                           encoding="utf-8")   # a newer shipped copy (committed later)
        self.assertEqual(nu.names_file_in_use(shipped, mine), shipped)
        self.assertEqual(ExchangeIds.from_file(names_path=mine).find("A"), "a")


class ExchangeMatchTests(unittest.TestCase):
    ids = ExchangeIds.from_file()

    @tests.needs_item_names
    def test_logbook_by_hand_and_sagas_by_name(self):
        self.assertEqual(self.ids.find("Expedition Logbook"),
                         "Metadata/Items/Expedition/Expedition2Logbook")
        for saga in ("Aldur's Saga", "Medved's Saga", "Olroth's Saga", "Uhtred's Saga",
                     "Vorana's Saga"):
            self.assertTrue(self.ids.find(saga).startswith("Metadata/Items/Expedition/"), saga)

    def test_flux_rule_marks_unseen_levels_unverified(self):
        seen = self.ids.match("Thaumaturgic Flux (Level 18)")
        self.assertEqual((seen.id, seen.verified),
                         ("Metadata/Items/Currency/CurrencySetKalguuranSkillGemLevel18", True))
        unseen = self.ids.match("Thaumaturgic Flux (Level 7)")
        self.assertEqual((unseen.id, unseen.verified),
                         ("Metadata/Items/Currency/CurrencySetKalguuranSkillGemLevel7", False))
        self.assertTrue(self.ids.match("Uncut Skill Gem (Level 3)").verified)
        self.assertIsNone(self.ids.match("Sirenscale Gloves"))


if __name__ == "__main__":
    unittest.main()
