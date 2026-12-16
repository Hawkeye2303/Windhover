"""Run by tests/test_pob_window.py in a subprocess (Windows fonts and QT_SCALE_FACTOR set
before Qt starts): the build comparison window (C5) with three rings and fourteen changed
stats, a weapon in both weapon sets, and the loading and error states, in every in-game
theme. Prints one JSON line: per theme and case the window's height, the height its content
wants, and the widgets that overlap or are squeezed (made-up numbers, no PoB)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

from windhover.pob.view import from_raw  # noqa: E402
from windhover.ui.compare_window import CompareWindow  # noqa: E402
from tests.layout_check import squeezed  # noqa: E402
from tests.test_ui import overlapping_widgets  # noqa: E402

BASE = {"CombinedDPS": 14_820.5, "Life": 1612.0, "EnergyShield": 9820.0, "Mana": 1340.0,
        "TotalEHP": 52_140.0, "FireResist": 75.0, "ColdResist": 75.0, "LightningResist": 75.0,
        "ChaosResist": 20.0, "Str": 100.0, "Dex": 150.0, "Int": 212.0, "AverageHit": 8412.3,
        "CritChance": 24.1, "HitDPS": 14_820.5, "ColdMaximumHitTaken": 31_204.0,
        "Armour": 1200.0, "Evasion": 3400.0, "Spirit": 100.0, "ManaRegenRecovery": 40.0}
LINES = [("AverageHit", "Average Hit", ".1f", True), ("CritChance", "Crit Chance", ".2f", False),
         ("HitDPS", "Hit DPS", ".1f", True), ("CombinedDPS", "Total DPS", ".1f", True),
         ("TotalEHP", "Effective Hit Pool", "d", True),
         ("EnergyShield", "Energy Shield", "d", True), ("Life", "Total Life", "d", True),
         ("ColdMaximumHitTaken", "Cold Max Hit", "d", True), ("Mana", "Total Mana", "d", True),
         ("Armour", "Armour", "d", True), ("Evasion", "Evasion Rating", "d", True),
         ("Spirit", "Spirit", "d", True), ("Int", "Intelligence", "d", False),
         ("Dex", "Dexterity", "d", False), ("ManaRegenRecovery", "Mana Regen", ".1f", False)]


def result(slot, after, **extra):
    stats = [{"stat": key, "label": label, "fmt": fmt, "scale": 1, "compPercent": pct,
              "lowerIsBetter": False, "before": "%.17g" % BASE[key],
              "after": "%.17g" % after[key], "order": i}
             for i, (key, label, fmt, pct) in enumerate(LINES) if after[key] != BASE[key]]
    out = {"slot": slot, "replaces": {"name": f"Grip of Kulemak, {slot}"}, "metrics": after,
           "stats": stats, "dps": {"stat": "CombinedDPS", "before": BASE["CombinedDPS"],
                                   "after": after["CombinedDPS"]}}
    out.update(extra)
    return out


def changed(f, **more):
    after = {k: (v * f if k not in ("CritChance",) else v + 0.76) for k, v in BASE.items()}
    after.update(FireResist=70.0, MissingFireResist=5.0, **more)
    return after


def answer(results, **extra):
    out = {"known": True, "name": "Rapture Knuckle", "base": "Gold Ring",
           "unsupported": ["Can roll Chronomancy modifiers", "+1 to Level of all Minion Skills"],
           "levelReq": 50, "characterLevel": 94, "base_metrics": BASE, "results": results,
           "dps_skill": "Frostbolt", "dps_mode": "main"}
    out.update(extra)
    return out


RINGS = answer([result("Ring 1", changed(1.011)), result("Ring 2", changed(0.977)),
                result("Ring 3", changed(1.042))])
WEAPONS = answer([result(s, changed(f), set=n, base=n) for s, n, f in
                  (("Weapon 1", 1, 1.1), ("Weapon 2", 1, 0.9), ("Weapon 1 Swap", 2, 1.3),
                   ("Weapon 2 Swap", 2, 0.95))],
                 name="Test Wand", base="Withered Wand", type="Wand",
                 bases={"1": {"metrics": BASE}, "2": {"metrics": BASE}}, active_set=2)
HEADING = "YOUR BUILD  ·  MyBuild Frostbolt  ·  level 94 Stormweaver  ·  Frostbolt"

out = {"screen": app.primaryScreen().availableGeometry().height()}
for key in ("gold", "blue", "violet"):
    w = CompareWindow(key)
    w.move(10, 10)
    for case, raw in (("rings", RINGS), ("weapons", WEAPONS), ("loading", None),
                      ("error", None)):
        w.show_item("Rapture Knuckle", "Gold Ring", "Rare")
        if case == "loading":
            w.build.show_running("Loading Path of Building… (the first comparison takes a "
                                 "few seconds)", HEADING)
        elif case == "error":
            w.build.show_message("Path of Building stopped answering. It is started again "
                                 "with the next comparison.", error=True, retry=True,
                                 heading=HEADING)
        else:
            w.build.set_more_open(True)
            w.show_result(from_raw(raw), HEADING)
        for _ in range(4):
            app.processEvents()
        w._fit()
        app.processEvents()
        out[f"{key}/{case}"] = {"height": w.height(), "needed": w._needed(),
                                "overlap": [str(x) for x in overlapping_widgets(w)],
                                "squeezed": [str(x) for x in squeezed(w)]}
    w.close_window()
print(json.dumps(out))
