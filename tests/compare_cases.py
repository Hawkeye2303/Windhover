"""Made-up build comparison answers for the layout checks (tests/compare_cut.py and
tests/test_pob_window.py `CompareWidthTests`; v0.56.1): every slot type with the most slots
it can have, with the longest item names we have and long stat names, "No upgrade" with its
longest note and big numbers; and the maintainer's case of 2026-12-09 (a Breach Ring for a
Ritualist with three ring slots). No Qt, no PoB."""

# the longest names in the trade site's item list (2026-12-09): uniques and base types
LONG_RING = ("Whisper of the Brotherhood", "Sapphire Ring")
LONG_UNIQUE = "Mask of the Stitched Demon"
LONG_BASE = "Runemastered Blacksteel Tower Shield"
LONG_WEAPON = ("Pillar of the Caged God", "Runemastered Long Quarterstaff")
LONG_JEWEL = "Armageddon Glisten of the Endless Night"

BASE = {"CombinedDPS": 1_482_000.5, "Life": 4612.0, "EnergyShield": 19_820.0, "Mana": 1340.0,
        "TotalEHP": 152_140.0, "FireResist": 75.0, "ColdResist": 75.0, "LightningResist": 75.0,
        "ChaosResist": 20.0, "Str": 100.0, "Dex": 150.0, "Int": 212.0, "AverageHit": 84_412.3,
        "CritChance": 24.1, "HitDPS": 1_482_000.5, "ColdMaximumHitTaken": 131_204.0,
        "Armour": 11_200.0, "Evasion": 23_400.0, "Spirit": 100.0, "ManaRegenRecovery": 40.0,
        "PhysicalDamageReduction": 34.0, "MovementSpeedMod": 1.25, "EnduranceChargesMax": 3.0,
        "LifeLeechRate": 120.0}
LINES = [("AverageHit", "Average Hit", ".1f", True), ("CritChance", "Crit Chance", ".2f", False),
         ("HitDPS", "Hit DPS", ".1f", True), ("CombinedDPS", "Total DPS inc. Ignite", ".1f", True),
         ("TotalEHP", "Effective Hit Pool", "d", True),
         ("EnergyShield", "Energy Shield", "d", True), ("Life", "Total Life", "d", True),
         ("ColdMaximumHitTaken", "Elemental Max Hit", "d", True),
         ("Mana", "Total Mana", "d", True), ("Armour", "Armour", "d", True),
         ("Evasion", "Evasion Rating", "d", True), ("Spirit", "Spirit", "d", True),
         ("PhysicalDamageReduction", "Phys. Damage Reduction", "d", False),
         ("MovementSpeedMod", "Movement Speed Modifier", ".2f", True),
         ("EnduranceChargesMax", "Maximum Endurance Charges", "d", False),
         ("LifeLeechRate", "Life Leech/On Hit Rate", ".1f", True),
         ("Int", "Intelligence", "d", False), ("Dex", "Dexterity", "d", False),
         ("ManaRegenRecovery", "Mana Regen", ".1f", False)]


def result(slot, after, replaces, **extra):
    stats = [{"stat": key, "label": label, "fmt": fmt, "scale": 1, "compPercent": pct,
              "lowerIsBetter": False, "before": "%.17g" % BASE[key],
              "after": "%.17g" % after[key], "order": i}
             for i, (key, label, fmt, pct) in enumerate(LINES) if after[key] != BASE[key]]
    out = {"slot": slot, "replaces": {"name": replaces}, "metrics": after, "stats": stats,
           "dps": {"stat": "CombinedDPS", "before": BASE["CombinedDPS"],
                   "after": after["CombinedDPS"]}}
    out.update(extra)
    return out


def worse(f, **more):
    """Every number lower by the factor, fire resistance pushed below its cap: "No upgrade"
    with its longest note, and "res below cap" on every slot button."""
    after = {k: (v * f if k not in ("CritChance",) else v - 0.76) for k, v in BASE.items()}
    after.update(FireResist=58.0, MissingFireResist=17.0, ColdResist=61.0,
                 MissingColdResist=14.0, **more)
    return after


def answer(results, name, base, **extra):
    out = {"known": True, "name": name, "base": base,
           "unsupported": ["+20% to Maximum Quality", "+20% to Maximum Quality",
                           "Can roll Chronomancy modifiers", "Raven-Touched",
                           "Corrupting will always result in change"],
           "levelReq": 78, "characterLevel": 97, "base_metrics": BASE, "results": results,
           "dps_skill": "Explosive Shot of Remnants", "dps_mode": "main"}
    out.update(extra)
    return out


def jewel_socket(i):
    name = LONG_JEWEL if i % 2 else f"{LONG_UNIQUE} {i}"
    base = "Time-Lost Diamond" if i % 3 == 0 else "Timeless Jewel" if i % 7 == 0 else "Diamond"
    out = result(f"Jewel {i}", worse(0.93 + i / 1000), f"{name}, {base}", socket=True)
    out["replaces"] = {"name": f"{name}, {base}", "base": base,
                       "jewel": {"unique": i % 7 == 0, "radius": i % 3 == 0,
                                 "reasons": ["timeless"] if i % 7 == 0 else []}}
    return out


RINGS = answer([result(f"Ring {i}", worse(0.97 - i / 100), f"{LONG_UNIQUE}, {LONG_RING[1]}")
                for i in (1, 2, 3)], *LONG_RING)
WEAPONS = answer([result(s, worse(f), f"{LONG_WEAPON[0]}, {LONG_WEAPON[1]}", set=n, base=n)
                  for s, n, f in (("Weapon 1", 1, 0.91), ("Weapon 2", 1, 0.9),
                                  ("Weapon 1 Swap", 2, 0.93), ("Weapon 2 Swap", 2, 0.95))],
                 *LONG_WEAPON, type="Staff",
                 bases={"1": {"metrics": BASE}, "2": {"metrics": BASE}}, active_set=1)
FLASKS = answer([result(f"Flask {i}", worse(0.98), "Ultimate Life Flask of the Rainbow")
                 for i in (1, 2)], "Ultimate Life Flask of the Rainbow", "Ultimate Life Flask")
CHARMS = answer([result(f"Charm {i}", worse(0.99), "Thawing Charm of the Unbreakable")
                 for i in (1, 2, 3)], "Thawing Charm of the Unbreakable", "Thawing Charm")
JEWELS = answer([jewel_socket(i) for i in range(1, 21)], LONG_JEWEL, "Time-Lost Diamond",
                jewel={"unique": False, "radius": True, "reasons": []})
EVERY_SLOT = answer(
    [result(s, worse(0.9 - i / 200), f"{LONG_UNIQUE}, {LONG_BASE}",
            **({"set": 1 if "Swap" not in s else 2, "base": 1 if "Swap" not in s else 2}
               if s.startswith("Weapon") else {}))
     for i, s in enumerate(("Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap",
                            "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1",
                            "Ring 2", "Ring 3", "Belt"))],
    LONG_UNIQUE, LONG_BASE, bases={"1": {"metrics": BASE}, "2": {"metrics": BASE}},
    active_set=1)
# the maintainer's case (2026-12-09): a Breach Ring for a Ritualist with three ring slots,
# "No upgrade" with the long note, "+20% to Maximum Quality" twice; ordinary names and numbers
# (made up near the reported picture): the window keeps its normal width
RITUALIST = answer([result(f"Ring {i}", worse(f), "Grip of Kulemak, Breach Ring")
                    for i, f in ((3, 0.94), (1, 0.75), (2, 0.55))],
                   "Apocalypse Whorl", "Breach Ring", dps_skill="Frostbolt")
RITUALIST["unsupported"] = ["+20% to Maximum Quality", "+20% to Maximum Quality"]
for key, value in (("CombinedDPS", 1495.7), ("AverageHit", 4314.4), ("HitDPS", 1495.7),
                   ("TotalEHP", 50_717.0), ("EnergyShield", 17_823.0), ("Life", 1612.0),
                   ("ColdMaximumHitTaken", 77_114.0), ("Mana", 547.0), ("Armour", 0.0),
                   ("Evasion", 0.0), ("Spirit", 100.0), ("PhysicalDamageReduction", 0.0),
                   ("MovementSpeedMod", 1.0), ("EnduranceChargesMax", 3.0),
                   ("LifeLeechRate", 0.0), ("Int", 171.0)):
    for r in RITUALIST["results"]:
        f = r["metrics"]["CombinedDPS"] / BASE["CombinedDPS"]
        r["metrics"][key] = value * f if key not in ("Spirit", "EnduranceChargesMax",
                                                    "MovementSpeedMod") else value
    RITUALIST["base_metrics"] = dict(RITUALIST.get("base_metrics", BASE), **{key: value})
for r in RITUALIST["results"]:
    before = RITUALIST["base_metrics"]
    r["stats"] = [st for st in r["stats"] if st["stat"] in before]
    for st in r["stats"]:
        st["before"] = "%.17g" % before[st["stat"]]
        st["after"] = "%.17g" % r["metrics"][st["stat"]]
    r["stats"] = [st for st in r["stats"] if st["before"] != st["after"]]
    r["dps"] = {"stat": "CombinedDPS", "before": before["CombinedDPS"],
                "after": r["metrics"]["CombinedDPS"]}
CASES = {"ritualist": RITUALIST, "rings": RINGS, "weapons": WEAPONS, "flasks": FLASKS, "charms": CHARMS,
         "jewels": JEWELS, "every_slot": EVERY_SLOT}
HEADING = ("YOUR BUILD  ·  MyBuild Ritualist Frostbolt Endgame  ·  level 97 Ritualist  ·  "
           "Explosive Shot of Remnants")

