"""A stand-in for pob/worker.py in tests: speaks the same JSON lines, no PoB.

    python tests/fake_pob_worker.py <mode>

Modes: ok (answers every request), hang (never answers a request), crash (exits on the
first request), noready (never says ready), badstart (says it couldn't start), error (every
request is a Lua-style error), orphan (like hang, and ignores stdin closing: only a kill ends
it), slow (answers after 0.3 s), build (answers load_build and compare like the real bridge,
with made-up numbers: the second slot is the best), slowbuild (build, after 0.3 s), unknown
(compare: an unknown base), weapon (build, the item compared in both weapon sets' main hand
and off-hand: set II's main hand is best), staff (1.0.2.12: a staff, set II empty in PoB),
jewel (build, a jewel compared in seven sockets:
six normal ones and a Timeless jewel's, which PoB can't compare reliably), varied (build,
each item's numbers made up from its text, so listings differ), keep / bare / worn (the
upgrade search's probe with the current item's lines, its numbers without runes, and each
line also put on top of the item as worn, with swap_line for the cap search).
"""
import json
import os
import sys
import time

mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
out = sys.stdout


def say(obj):
    out.write(json.dumps(obj) + "\n")
    out.flush()


BASE = {"CombinedDPS": 1_000_000.0, "Life": 2000.0, "EnergyShield": 0.0, "Mana": 500.0,
        "TotalEHP": 100_000.0, "FireResist": 75.0, "FireResistOverCap": 10.0,
        "ColdResist": 75.0, "ColdResistOverCap": 0.0, "LightningResist": 75.0,
        "LightningResistOverCap": 0.0, "ChaosResist": 20.0, "MissingChaosResist": 55.0,
        "Str": 100.0, "ReqStr": 80.0, "Dex": 50.0, "ReqDex": 0.0, "Int": 60.0, "ReqInt": 0.0}


LINES = [  # PoB's label, number format and whether it shows a percentage, per stat
    ("CombinedDPS", "Combined DPS", "%.1f", True, False), ("Life", "Total Life", "%d", True, False),
    ("EnergyShield", "Energy Shield", "%d", True, False), ("Mana", "Total Mana", "%d", True, False),
    ("TotalEHP", "Effective Hit Pool", "%d", True, False),
    ("FireResist", "Fire Resistance", "%d%%", False, False),
    ("FireResistOverCap", "Fire Res. Over Max", "%d%%", False, False),
    ("ManaRegenRecovery", "Mana Regen", "%.1f", False, False),
    ("Str", "Strength", "%d", False, False)]


def stats(before, after):
    out = []
    for order, (key, label, fmt, pct, lower) in enumerate(LINES):
        b, a = before.get(key, 0.0), after.get(key, 0.0)
        if abs(a - b) > 0.001:
            out.append({"stat": key, "label": label, "fmt": fmt.lstrip("%"), "scale": 1,
                        "compPercent": pct, "lowerIsBetter": lower, "before": "%.17g" % b,
                        "after": "%.17g" % a, "order": order})
    return out


def result(slot, replaces, after, before=None, jewel=None, **extra):
    before = BASE if before is None else before
    out = {"slot": slot, "replaces": {"name": replaces, "jewel": jewel}, "metrics": after,
           "stats": stats(before, after),
           "dps": {"stat": "CombinedDPS", "before": before["CombinedDPS"],
                   "after": after["CombinedDPS"]}}
    out.update(extra)
    return out


def answer_with(results, **extra):
    out = {"known": True, "name": "Test Item", "base": "Gold Ring",
           "unsupported": ["Can roll Chronomancy modifiers"], "levelReq": 50,
           "characterLevel": 90, "base_metrics": BASE, "results": results,
           "dps_skill": "Twister", "dps_mode": "main"}
    out.update(extra)
    return out


def weapon_answer():
    set_one = dict(BASE, CombinedDPS=800_000.0)   # the build in weapon set I does less
    bases = {"1": {"metrics": set_one}, "2": {"metrics": BASE}}
    results = []
    for slot, set_, factor, base in (("Weapon 1", 1, 1.10, set_one), ("Weapon 2", 1, 0.9, set_one),
                                     ("Weapon 1 Swap", 2, 1.30, BASE),
                                     ("Weapon 2 Swap", 2, 0.95, BASE)):
        after = dict(base, CombinedDPS=base["CombinedDPS"] * factor,
                     Mana=base["Mana"] + 20, ManaRegenRecovery=1.5)
        results.append(result(slot, f"Old {slot}", after, base, set=set_, **{"base": set_}))
    return answer_with(results, name="Test Wand", base="Withered Wand", type="Wand",
                       bases=bases, active_set=2)


def staff_answer():
    """1.0.2.12, the user's case: a staff, the main skill played with weapon set I; set II
    is empty in PoB, so there the staff is compared with no weapon at all (+128.9 %)."""
    set_two = dict(BASE, CombinedDPS=BASE["CombinedDPS"] / 9)   # Essence Drain without a staff
    results = [
        result("Weapon 1", "Old Staff, Rending Staff",
               dict(BASE, CombinedDPS=BASE["CombinedDPS"] * 0.471, Life=BASE["Life"] + 28),
               set=1, **{"base": 1}),
        result("Weapon 1 Swap", None,
               dict(set_two, CombinedDPS=set_two["CombinedDPS"] * 2.289, Life=BASE["Life"] + 28),
               set_two, set=2, **{"base": 2}),
    ]
    results[1]["replaces"] = None
    bases = {"1": {"metrics": BASE, "mainUsed": True, "weapons": 1, "skill": "Essence Drain"},
             "2": {"metrics": set_two, "mainUsed": True, "weapons": 0, "skill": "Essence Drain"}}
    return answer_with(results, name="Test Staff", base="Ashen Staff", type="Staff",
                       bases=bases, active_set=1, dps_skill="Essence Drain")


def bow_answer():
    """A bow: in set I the quiver stays (PoB's rule), in set II the shield has to go."""
    results = [
        result("Weapon 1", "Old Bow, Shortbow", dict(BASE, CombinedDPS=BASE["CombinedDPS"] * 1.2),
               set=1, **{"base": 1}),
        result("Weapon 1 Swap", "Old Club, Wooden Club", dict(BASE, Life=BASE["Life"] - 300),
               set=2, alsoReplaces={"name": "Old Shield, Splintered Tower Shield"},
               **{"base": 2}),
    ]
    return answer_with(results, name="Test Bow", base="Shortbow", type="Bow",
                       bases={"1": {"metrics": BASE}, "2": {"metrics": BASE}}, active_set=1)


def jewel_answer():
    results = []
    for i in range(6):
        after = dict(BASE, Life=BASE["Life"] + 10 * (i + 1),
                     TotalEHP=BASE["TotalEHP"] + 400 * (i + 1))
        results.append(result(f"Jewel {i + 1}", f"Socket Jewel {i + 1}, Emerald", after,
                              socket=True, jewel={"unique": False, "reasons": []}))
    after = dict(BASE, TotalEHP=BASE["TotalEHP"] + 9000)
    results.append(result("Jewel 7", "Heroic Tragedy, Timeless Jewel", after, socket=True,
                          jewel={"unique": True, "radius": True, "reasons": ["timeless"]}))
    return answer_with(results, name="Test Jewel", base="Emerald", type="Jewel",
                       jewel={"unique": False, "radius": False, "reasons": []})


def radius_answer():
    """Jewels with base types: a Time-Lost (radius) jewel a little ahead of a plain one (the
    plain one is suggested), a Timeless jewel, and a long name with big numbers."""
    def socket(slot, name, base, radius=False, unique=False, reasons=(), **after):
        out = result(slot, f"{name}, {base}", dict(BASE, **after), socket=True)
        out["replaces"] = {"name": f"{name}, {base}", "base": base,
                           "jewel": {"unique": unique, "radius": radius, "reasons": list(reasons)}}
        return out
    results = [
        socket("Jewel 1", "Rapture Shine", "Time-Lost Emerald", radius=True,
               TotalEHP=BASE["TotalEHP"] * 1.011, EnergyShield=230.0),
        socket("Jewel 2", "Plague Dream", "Diamond", TotalEHP=BASE["TotalEHP"] * 1.003),
        socket("Jewel 3", "Armageddon Glisten of the Endless Night", "Diamond",
               TotalEHP=BASE["TotalEHP"] * 0.9, EnergyShield=-12345.0,
               CombinedDPS=BASE["CombinedDPS"] * 0.123, Life=BASE["Life"] - 1234),
        socket("Jewel 4", "Heroic Tragedy", "Timeless Jewel", radius=True, unique=True,
               reasons=["timeless"], TotalEHP=BASE["TotalEHP"] * 1.2),
    ]
    return answer_with(results, name="Luminous Sliver", base="Sapphire", type="Jewel",
                       jewel={"unique": False, "radius": False, "reasons": []})


def unique_answer(lead: bool):
    """The maintainer's plain Emerald (2026-12-08): Heart of the Well (a unique jewel) ties with
    Rapture Shine (a Time-Lost one) at +1.1 % EHP; a plain Diamond +0.3 %; a Timeless jewel.
    With `lead`, Heart of the Well is +3.0 %: a clear lead, so it is suggested (and its group
    opened)."""
    def socket(slot, name, base, radius=False, unique=False, reasons=(), **after):
        out = result(slot, f"{name}, {base}", dict(BASE, **after), socket=True)
        out["replaces"] = {"name": f"{name}, {base}", "base": base,
                           "jewel": {"unique": unique, "radius": radius, "reasons": list(reasons)}}
        return out
    ehp = BASE["TotalEHP"]
    results = [
        socket("Jewel 1", "Heart of the Well", "Diamond", unique=True,
               TotalEHP=ehp * (1.03 if lead else 1.011)),
        socket("Jewel 2", "Rapture Shine", "Time-Lost Emerald", radius=True,
               TotalEHP=ehp * 1.011),
        socket("Jewel 3", "Plague Dream", "Diamond", TotalEHP=ehp * 1.003),
        socket("Jewel 4", "Heroic Tragedy", "Timeless Jewel", radius=True, unique=True,
               reasons=["timeless"], TotalEHP=ehp * 1.2),
    ]
    return answer_with(results, name="Plain Emerald", base="Emerald", type="Jewel",
                       jewel={"unique": False, "radius": False, "reasons": []})


PROBE_PLAIN = {**BASE, "Life": 1900.0, "TotalEHP": 95_000.0, "FireResist": 70.0,
               "MissingFireResist": 5.0, "FireResistOverCap": 0.0}


def probe_line(line):
    """A line's made-up worth: Critical lines add DPS, Life and Energy Shield lines add EHP,
    Fire Resistance covers the missing 5 %, Strength meets nothing (no requirement missing),
    Rarity counts nothing; '(not counted)' lines PoB "doesn't calculate"."""
    after, dps = dict(PROBE_PLAIN), BASE["CombinedDPS"]
    if "Critical" in line:
        dps *= 1.04
    if "maximum Life" in line:
        after["Life"] += 90
        after["TotalEHP"] *= 1.02
    if "Energy Shield" in line:
        after["TotalEHP"] *= 1.03
    if "Fire Resistance" in line:
        after.update(FireResist=75.0, MissingFireResist=0.0, FireResistOverCap=20.0)
    if "Cold Resistance" in line:
        after.update(ColdResistOverCap=30.0)
    return {"metrics": after, "dps": {"stat": "CombinedDPS", "before": BASE["CombinedDPS"],
                                      "after": dps},
            "counted": "Rarity" not in line}


KEEP_LINES = (("explicit", "+57 to maximum Energy Shield", 0.94, 1.0),
              ("explicit", "+30% to Fire Resistance", 1.0, 1.0),
              ("explicit", "18% increased Rarity of Items found", 1.0, 1.0),
              ("explicit", "25% increased Critical Hit Chance", 1.0, 0.99),
              ("rune", "+12% to Cold Resistance", 0.995, 1.0))
"""The current item's lines for Keep (v0.63.0): (kind, text, EHP factor and DPS factor
without the line). The ES line loses 6 % EHP, the fire line leaves 5 % fire resistance
missing, rarity counts nothing, the crit line 1 % DPS, the rune a little EHP."""


WEAPON_KEEP_LINES = (("explicit", "62% increased Critical Hit Chance", 1.0, 0.03),   # 1.0 wording (v0.79.6)
                     ("explicit", "227% increased Physical Damage", 1.0, 0.57),
                     ("explicit", "Adds 1 to 249 Lightning Damage", 1.0, 0.7),
                     ("explicit", "+28% to Critical Damage Bonus", 1.0, 0.9),
                     ("explicit", "18% increased Rarity of Items found", 1.0, 1.0))
"""A weapon slot's lines (v0.72.0, the maintainer's spear): without the crit line 97 % of the DPS
is lost, without the physical line 43 %, without the lightning line 30 %, without the
critical damage line 10 % (a line, not a total); rarity counts nothing."""
WEAPON_NUMBERS = {"physicalDps": 449.6, "elementalDps": 175.0, "critChance": 12.148,
                  "attackRate": 1.4}
"""The spear's own numbers as PoB shows them (v0.72.0)."""
BARE_NUMBERS = {"armour": 0, "evasion": 0, "energyShield": 250.4, "life": 42}
WEAPON_BARE = {"physicalDps": 385.2, "elementalDps": 175.0, "critChance": 12.148,
               "attackRate": 1.4}
"""The same items without their two runes (v1.0.0.11; the "bare" mode only, so the older
tests keep their numbers): the runes gave 58.2 Energy Shield, or 64.4 Physical DPS."""


def keep_answer(weapon=False):
    base = {"metrics": dict(BASE), "dps": {"after": BASE["CombinedDPS"]}}
    out = []
    for at, (kind, text, ehp, dps) in enumerate(WEAPON_KEEP_LINES if weapon else KEEP_LINES):
        m = dict(BASE)
        m["TotalEHP"] = BASE["TotalEHP"] * ehp
        if "Fire" in text:
            m["MissingFireResist"] = 5.0
        out.append({"kind": kind, "text": text, "counted": True, "metrics": m,
                    "index": at + 1, "dps": {"after": BASE["CombinedDPS"] * dps}})
    return out, base


CRIT_CAP = 7.05
"""The "worn" mode (v1.0.0.16): the worn spear's "+7.14% to Critical Hit Chance" reaches the
critical hit cap from +7.05 % on; below it the DPS falls in a straight line."""
CRIT_CAP_INCREASED = 61.0
"""The same for 1.0's wording of the spear's line (v0.79.6, merged in 1.0.0.30): its
"62% increased Critical Hit Chance" reaches the cap from 61 % on."""


def worn_line(line, weapon):
    """A line put on top of the worn item (the "worn" mode, v1.0.0.16), unlike on the plain
    copy: on the weapon attack speed adds 20 % DPS, physical damage 10 %, critical damage
    6 %, and more critical hit chance nothing (the worn line is at the cap); on the other
    slots a critical line adds 5 % DPS, life 2 % EHP, a flat Energy Shield line 50 % EHP
    (a huge local line multiplies it: the number a total-covered line must never show), and
    Fire Resistance nothing (the worn item's own line caps it)."""
    after, dps = dict(BASE), BASE["CombinedDPS"]
    if weapon:
        if "Attack Speed" in line:
            dps *= 1.20
        elif "Physical Damage" in line:
            dps *= 1.10
        elif "Critical Damage" in line:
            dps *= 1.06
    else:
        if "Critical" in line:
            dps *= 1.05
        if "maximum Life" in line:
            after["TotalEHP"] *= 1.02
        if "Energy Shield" in line:
            after["TotalEHP"] *= 1.5
    after["CombinedDPS"] = dps
    return {"metrics": after, "dps": {"stat": "CombinedDPS", "before": BASE["CombinedDPS"],
                                      "after": dps}}


def swap_answer(params):
    """swap_line in the "worn" mode: the spear's crit line at another value, or the
    ring's "+30% to Fire Resistance", of which 25 % reach the cap."""
    import re
    lines = []
    for line in params.get("lines") or []:
        fire = re.search(r"([\d.]+)% to Fire Resistance", line)
        if fire:
            missing = max(0.0, 25.0 - float(fire.group(1)))
            lines.append({"metrics": {**BASE, "MissingFireResist": missing},
                          "dps": {"stat": "CombinedDPS", "before": BASE["CombinedDPS"],
                                  "after": BASE["CombinedDPS"]}})
            continue
        m = re.search(r"([\d.]+)% to Critical Hit Chance", line)
        cap = CRIT_CAP
        if not m:
            m = re.search(r"([\d.]+)% increased Critical Hit Chance", line)   # 1.0 wording
            cap = CRIT_CAP_INCREASED
        if not m:
            lines.append({"error": "not read"})
            continue
        value = float(m.group(1))
        dps = BASE["CombinedDPS"] * (1.0 if value >= cap else 0.03 + 0.97 * value / cap)
        lines.append({"metrics": {**BASE, "CombinedDPS": dps},
                      "dps": {"stat": "CombinedDPS", "before": BASE["CombinedDPS"],
                              "after": dps}})
    return {"known": True, "slot": params.get("slot"), "lines": lines, "params": params}


def probe_answer(params):
    if params.get("slot") == "Nowhere":
        return {"known": False, "error": "no slot Nowhere"}
    # the current item's lines only in the "keep" mode (v0.63.0), so the older tests keep
    # their numbers; the real bridge always answers them when asked
    weapon = str(params.get("slot") or "").startswith("Weapon")
    keep, keep_base = (keep_answer(weapon) if params.get("keep")
                       and mode in ("keep", "bare", "worn") else (None, None))
    lines = [probe_line(line) for line in params.get("lines") or []]
    worn = None
    if mode == "worn" and not params.get("base"):
        # v1.0.0.16: the item as worn, and each line put on top of it
        worn = {"metrics": dict(BASE), "dps": {"after": BASE["CombinedDPS"]}}
        for line, answer in zip(params.get("lines") or [], lines):
            answer["worn"] = worn_line(line, weapon)
    return {"known": True, "slot": params.get("slot"), "base": "Test Base",
            "keep": keep, "keepBase": keep_base, "worn": worn,
            # the item worn now (v0.65.0): its totals and life, for the minimums
            "currentItem": None if params.get("base") else {
                "armour": 0, "evasion": 0, "energyShield": 308.6, "life": 42,
                "sockets": 2, "runes": 2, **(WEAPON_NUMBERS if weapon else {})},
            # the same item without its runes (v1.0.0.11): only in the "bare" mode
            "currentItemBare": None if params.get("base") or mode not in ("bare", "worn") else {
                **BARE_NUMBERS, "sockets": 2, "runes": 2, **(WEAPON_BARE if weapon else {})},
            "raw": params.get("base") or "Test Base",
            "levelReq": 1, "characterLevel": 90,
            "build": {"metrics": BASE, "dps": {"after": BASE["CombinedDPS"]}},
            "plain": {"metrics": PROBE_PLAIN, "dps": {"after": BASE["CombinedDPS"]}},
            "lines": lines,
            "dps_skill": "Twister", "params": params}


def answer(method, params):
    if method == "load_build":
        return {"name": params.get("name"), "level": 90, "metrics": BASE}
    if method == "parse_item":
        return {"known": True, "name": "Test Item", "base": "Gold Ring", "twoHanded": False,
                "raw": "Rarity: RARE\nTest Item\nGold Ring\n--------\n+10 to maximum Life"}
    if method == "summary":   # the Build page's Recalculate
        return {"metrics": {**BASE, "Life": 2222.0, "TotalEHP": 123_456.0},
                "mainSkill": "Twister", "dpsMode": "main"}
    if method == "set_dps_skill":
        return {"found": bool(params.get("skill")) or bool(params.get("full")) or not params,
                "mode": "full" if params.get("full") else "main",
                "mainSkill": params.get("skill") or "Twister", "changed": True}
    if method == "set_keys":
        return {"count": len(params.get("keys") or [])}
    if method == "probe":   # the upgrade search (v0.47.0): made-up numbers per line
        return probe_answer(params)
    if method == "swap_line":   # the cap search (v1.0.0.16)
        return swap_answer(params) if mode == "worn" else {"known": False, "error": "no"}
    if method == "compare":
        if mode == "unknown":
            return {"known": False, "error": "Path of Building doesn't know this item's base type"}
        if mode == "weapon":
            return weapon_answer()
        if mode == "jewel":
            return jewel_answer()
        if mode == "staff":
            return staff_answer()
        if mode == "bow":
            return bow_answer()
        if mode == "radius":
            return radius_answer()
        if mode in ("unique_tie", "unique_lead"):
            return unique_answer(mode == "unique_lead")
        results = []
        for i, slot in enumerate((params.get("slots") or ["Ring 1"])[:2]):
            after = dict(BASE)
            after["CombinedDPS"] = BASE["CombinedDPS"] * (1.02 if i == 0 else 1.05)
            after["Life"] = BASE["Life"] - (120 if i == 0 else 40)
            if mode == "varied":   # made-up numbers that differ per item (its text)
                import zlib
                h = zlib.crc32(json.dumps(params.get("raw") or params).encode("utf-8"))
                after["CombinedDPS"] = BASE["CombinedDPS"] * (1 + ((h % 13) - 3) / 100)
                after["TotalEHP"] = BASE["TotalEHP"] * (1 + ((h // 13 % 9) - 2) / 100)
                after["Life"] = BASE["Life"] + ((h // 117 % 7) - 2) * 30
            after["FireResist"] = 70.0
            after["FireResistOverCap"] = 0.0
            after["MissingFireResist"] = 5.0
            fill = params.get("fill")
            fair = ({"assumed": [f"quality 0 % -> {fill['quality']} %"] if fill.get("quality")
                     else [], "notes": []} if fill else None)
            results.append(result(slot, f"Old {slot}", after, fair=fair, base="1"))
        return answer_with(results, bases={"1": {"metrics": BASE}}, params=params)
    return {"method": method, "params": params}


if mode == "noready":
    time.sleep(60)
    sys.exit(0)
if mode == "badstart":
    say({"ready": False, "error": "lua51.dll missing"})
    sys.exit(2)
say({"ready": True, "pob": "0.0-test"})
if mode == "orphan":
    print(os.getpid(), file=sys.stderr, flush=True)
    while True:
        time.sleep(1)
for line in sys.stdin:
    request = json.loads(line)
    ident = request.get("id")
    if mode == "hang":
        time.sleep(60)
    elif mode == "crash":
        print("PoB fell over", file=sys.stderr, flush=True)
        os._exit(7)
    elif mode == "error":
        say({"id": ident, "ok": False, "error": "Modules/Calcs.lua:12: attempt to index nil"})
    else:
        if mode in ("slow", "slowbuild"):
            time.sleep(0.3)
        if mode in ("build", "slowbuild", "varied", "unknown", "weapon", "jewel", "bow", "radius",
                    "staff",
                    "unique_tie", "unique_lead", "keep", "bare", "worn"):
            say({"id": ident, "ok": True,
                 "result": answer(request.get("method"), request.get("params") or {})})
        else:
            say({"id": ident, "ok": True, "result": {"method": request.get("method"),
                                                      "params": request.get("params")}})
