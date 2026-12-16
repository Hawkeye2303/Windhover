import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.logparser.areas import AreaCategory as C
from windhover.logparser.areas import AreaClassifier

# Area IDs seen in the real sample log -> (category, run_type) as decided by the maintainer.
EXPECTED = {
    "MapAlpineRidge": (C.MAP, "map"),
    "MapMothersoul_Male": (C.MAP, "map"),
    "MapUniqueLake": (C.MAP, "map"),
    "MapHideoutCanal_Claimable": (C.LEAGUE, "special_area"),   # v0.39.0, the maintainer's request
    "MapHideoutShoreline_Claimable": (C.LEAGUE, "special_area"),
    "Map_HildaCampsite": (C.LEAGUE, "special_area"),
    "MapUniqueMerchant03_Raft": (C.LEAGUE, "special_area"),
    "MapVoidReliquary": (C.LEAGUE, "reliquary_vault"),
    "MapUberBoss_Ritual": (C.BOSS, "pinnacle_boss"),
    "MapUberBoss_IronCitadel_Quest": (C.BOSS, "pinnacle_boss"),
    "HideoutCanal": (C.HIDEOUT, None),
    "HideoutRemidusMonastery_": (C.HIDEOUT, None),
    "PlayerAtlasHideout": (C.HIDEOUT, None),
    "G1_town": (C.TOWN, None),
    "P2_Town": (C.TOWN, None),
    "G_Endgame_Town": (C.TOWN, None),
    "G4_3_1": (C.CAMPAIGN, None),
    "G3_10_Airlock": (C.CAMPAIGN, None),
    "P3_7": (C.CAMPAIGN, None),
    "ExpeditionLogBook_Atoll": (C.LEAGUE, "expedition_logbook"),
    "ExpeditionSubArea_UhtredBoss": (C.LEAGUE, "expedition_boss"),
    "ExpeditionSubArea_Kalguur_Act3": (C.LEAGUE, "expedition_encounter"),
    "Abyss_Pinnacle": (C.TOWN, None),           # a run only with Kulemak's fight, 1.0.1.17
    "Abyss_Depths1": (C.LEAGUE, "abyss"),
    "Abyss_Hub": (C.TOWN, None),               # The Well of Souls, v0.79.1
    "ChayulaLeague": (C.LEAGUE, "breach_domain"),
    "ChayulaLeague_TowerBoss": (C.LEAGUE, "breach_domain"),
    "BreachDomain_01": (C.LEAGUE, "breach_domain"),
    "Sanctum_1_Foyer_1": (C.LEAGUE, "sanctum"),
    "IncursionHubEndgame": (C.LEAGUE, "incursion"),
    "IncursionTemple": (C.LEAGUE, "incursion"),
    "RitualLeagueBoss": (C.LEAGUE, "ritual_boss"),
    "Delirium_Act1Town": (C.LEAGUE, "delirium"),
    "SomethingNewIn1_0": (C.UNKNOWN, "unknown_area"),   # tracked as a run since v0.71.0
}


class AreaClassifierTests(unittest.TestCase):
    def test_default_rules(self):
        classifier = AreaClassifier.from_file()
        for area_id, (category, run_type) in EXPECTED.items():
            with self.subTest(area_id=area_id):
                info = classifier.classify(area_id)
                self.assertEqual((info.category, info.run_type), (category, run_type))

    def test_the_well_of_souls_arena_is_a_town_until_its_fight(self):
        """1.0.1.17: Abyss_Pinnacle is a town; its fight is an Abyss pinnacle run."""
        from windhover.logparser.areas import fight_lines
        info = AreaClassifier.from_file().classify("Abyss_Pinnacle")
        self.assertEqual((info.fight.category, info.fight.run_type), (C.LEAGUE, "abyss_pinnacle"))
        self.assertEqual(info.speaker, "Kulemak")
        self.assertEqual(fight_lines(), {"Kulemak": ("You enter... my Well of Souls",)})

    def test_a_fight_needs_a_speaker_and_a_run_kind(self):
        fight = {"category": "league", "run_type": "abyss_pinnacle", "speaker": "Kulemak"}
        self.assertIsNotNone(self._load([{"category": "town", "pattern": "X", "fight": fight}]))
        for bad in ({**fight, "category": "town", "run_type": None},):
            with self.assertRaises(ValueError):
                self._load([{"category": "town", "pattern": "X", "fight": bad}])
        with self.assertRaises(ValueError):   # the area itself mustn't be a run already
            self._load([{"category": "league", "run_type": "abyss", "pattern": "X",
                         "fight": fight}])

    def _load(self, rules):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "areas.json"
            path.write_text(json.dumps({"rules": rules}))
            return AreaClassifier.from_file(path)

    def test_bad_data_file_fails_loudly(self):
        bad = [
            [{"category": "mapp", "run_type": "map", "pattern": "Map.*"}],  # typo
            [{"category": "map", "pattern": "Map.*"}],                        # run_type missing
            [{"category": "hideout", "run_type": "x", "pattern": "Hideout.*"}],  # not a run
        ]
        for rules in bad:
            with self.subTest(rules=rules), self.assertRaises(ValueError):
                self._load(rules)


if __name__ == "__main__":
    unittest.main()
