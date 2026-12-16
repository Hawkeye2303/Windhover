"""Compare items with a Path of Building (PoE2) build from the command line, and check the engine.

    .venv\\Scripts\\python tools\\pob_compare.py --build "<build.xml>" [item.txt ...]
    .venv\\Scripts\\python tools\\pob_compare.py --build "<build.xml>" --check [--repeat 20]
    .venv\\Scripts\\python tools\\pob_compare.py --build "<build.xml>" --tooltip

Uses the user's installed PoB (default: %APPDATA%\\Path of Building Community (PoE2), or
--pob). Loads the build, prints its main numbers, puts each item text file (a game copy,
Ctrl+Alt+C) into every slot it fits, prints what changes, and checks that the build is the
same afterwards. Nothing is written anywhere: the PoB folder and the build file are only read,
and PoB's network and updater are switched off in the worker.

--check runs the accuracy checks and measurements on the item copies in tests/fixtures/items:
  1. the loaded numbers equal the ones PoB stored in the build file (PlayerStat);
  2. putting each equipped item back into its own slot changes nothing;
  3. every item's mod values as PoB reads them equal the copy's (with the header's quality
     bonus, "— 60% Increased", applied as the game does);
  4. many comparisons in a row give identical results and leave the build unchanged;
  5. start time, load time, time per comparison, and the worker's CPU time and memory.

--tooltip checks the full stat list against Path of Building's own item tooltip: for every
item copy in tests/fixtures/items and tests/fixtures/pob (and samples/items when present), each
slot's lines as the build comparison computes them, written as PoB writes them, must equal
the lines of PoB's tooltip for that slot, every line and every value, in both weapon sets.
"""
import argparse
import ctypes
import os
import re
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.items.parser import parse_item  # noqa: E402
from windhover.pob.engine import (PobComparer, check_pob_folder, outdated_warning,  # noqa: E402
                                     pob_version)
from windhover.pob.rules import item_class_of, load_rules, to_pob_text, wearable  # noqa: E402
from windhover.pob.tooltip_check import check_texts  # noqa: E402
from windhover.pob.view import (change_texts, fmt_big, from_raw, slot_heading,  # noqa: E402
                                   slot_warnings, summary_line)

DEFAULT_POB = Path(os.environ.get("APPDATA", "")) / "Path of Building Community (PoE2)"
FIXTURES = ROOT / "tests" / "fixtures" / "items"
POB_FIXTURES = ROOT / "tests" / "fixtures" / "pob"
SAMPLES = ROOT / "samples" / "items"
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
MAIN = (("CombinedDPS", "Combined DPS", "big"), ("Life", "Life", "int"),
        ("EnergyShield", "Energy shield", "int"), ("Mana", "Mana", "int"),
        ("Spirit", "Spirit", "int"), ("TotalEHP", "EHP", "big"),
        ("FireResist", "Fire res", "int"), ("ColdResist", "Cold res", "int"),
        ("LightningResist", "Lightning res", "int"), ("ChaosResist", "Chaos res", "int"),
        ("Str", "Str", "int"), ("Dex", "Dex", "int"), ("Int", "Int", "int"))


def process_stats(pid: int) -> dict:
    """CPU seconds and memory of a process (Windows), read through psapi/kernel32."""
    if sys.platform != "win32" or not pid:
        return {}
    k = ctypes.WinDLL("kernel32")
    psapi = ctypes.WinDLL("psapi")
    k.OpenProcess.restype = ctypes.c_void_p
    handle = k.OpenProcess(0x0410, False, pid)      # QUERY_INFORMATION | VM_READ
    if not handle:
        return {}

    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                    ("PrivateUsage", ctypes.c_size_t)]
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
    psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb)
    times = [ctypes.c_uint64() for _ in range(4)]
    k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
    k.GetProcessTimes(handle, *[ctypes.byref(t) for t in times])
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.CloseHandle(handle)
    mb = 1024 * 1024
    return {"working_set_mb": pmc.WorkingSetSize / mb, "peak_working_set_mb": pmc.PeakWorkingSetSize / mb,
            "private_mb": pmc.PrivateUsage / mb,
            "cpu_s": (times[2].value + times[3].value) / 1e7}


def fmt_number(value: float, kind: str) -> str:
    return fmt_big(value) if kind == "big" else f"{value:,.0f}"


def print_main(metrics: dict, title: str) -> None:
    print(title)
    for key, label, kind in MAIN:
        if key in metrics:
            print(f"  {label:15} {fmt_number(metrics[key], kind)}")


def print_result(name: str, result) -> None:
    print(f"\n{name}: {result.item_name} ({result.base})" if result.item_name else f"\n{name}")
    if result.status != "ok":
        print("  ", result.message)
        return
    for slot in result.slots:
        print(f"  {slot.label} ({slot_heading(slot)}): {summary_line(slot)}"
              + (f"  [{slot.unreliable}]" if slot.unreliable else ""))
        for c in slot.changes:
            values, delta = change_texts(c)
            print(f"     {c.label:28} {values:>26}  {delta}")
        for w in slot_warnings(slot):
            print("     !", w)
    if result.level_warning:
        print("   !", result.level_warning)
    for line in result.not_counted:
        print("   not counted by PoB:", line)


# --- checks -----------------------------------------------------------------------------------

def check_stored_stats(xml_text: str, metrics: dict) -> tuple[int, list[str]]:
    root = ET.fromstring(xml_text.encode("utf-8"))
    stored = {s.get("stat"): float(s.get("value")) for s in root.iter("PlayerStat")}
    problems, checked = [], 0
    for key, value in metrics.items():
        if key in stored and isinstance(value, (int, float)):
            checked += 1
            if abs(stored[key] - value) > max(1e-6, abs(stored[key]) * 1e-9):
                problems.append(f"{key}: file {stored[key]} vs loaded {value}")
    return checked, problems


def check_reequip(comparer: PobComparer) -> tuple[int, list[str]]:
    summary = comparer.loaded.summary
    problems, checked = [], 0
    for slot, item in sorted(summary["equipped"].items()):
        raw = comparer.worker.request("compare", {"raw": item["raw"], "slots": [slot]})
        res = [r for r in raw.get("results", []) if r["slot"] == slot]
        if not res:
            problems.append(f"{slot}: {item['name']} not comparable ({raw.get('error', 'no slot')})")
            continue
        checked += 1
        before, after = raw["base_metrics"], res[0]["metrics"]
        diff = [k for k in set(before) | set(after) if before.get(k) != after.get(k)]
        if diff:
            problems.append(f"{slot}: {item['name']} changes {', '.join(sorted(diff))}")
    return checked, problems


def expected_value(value: float, boost: int | None) -> float:
    return value * (1 + boost / 100) if boost else value


def check_conversion(comparer: PobComparer, files: list[Path]) -> tuple[int, list[str], list[str]]:
    """(values checked, conversion problems, PoB limitations): a value PoB reads unboosted
    because the item's boost comes from a line PoB doesn't support (e.g. a jewel's "increased
    Effect of Suffixes") is PoB's limitation, listed as not counted, not a conversion error."""
    problems, limits, checked = [], [], 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        if not wearable(item_class_of(text)):
            continue
        raw = comparer.worker.request("parse_item", {"raw": to_pob_text(text)})
        if not raw.get("known"):
            problems.append(f"{path.name}: PoB doesn't know the base")
            continue
        item = parse_item(text)
        pob_lines = [(NUMBER.sub("#", l["text"].replace("+", "")),
                      [float(x) for x in NUMBER.findall(l["text"])]) for l in raw["lines"]]
        for mod in item.mods:
            for stat in mod.stats:
                if not stat.values:
                    continue
                checked += 1
                template = NUMBER.sub("#", stat.text.replace("+", ""))
                candidates = [v for t, v in pob_lines if t == template]
                if not candidates:
                    # PoB may join two lines, or word a line differently: a looser check
                    joined = [v for t, v in pob_lines if template in t]
                    if not joined:
                        problems.append(f"{path.name}: PoB has no line '{stat.text}'")
                        continue
                    candidates = joined
                want = [expected_value(v, mod.quality_boost) for v in stat.values]
                ok = any(len(v) >= len(want) and all(abs(a - b) < 1.0 for a, b in zip(v, want))
                         for v in candidates)
                if not ok:
                    plain = any(len(v) >= len(stat.values) and all(abs(a - b) < 1.0 for a, b in
                                zip(v, stat.values)) for v in candidates)
                    boosters = [u for u in raw.get("unsupported", []) if "Effect of" in u]
                    if plain and mod.quality_boost and boosters:
                        limits.append(f"{path.name}: '{stat.text}' boosted {mod.quality_boost} % in "
                                      f"game, PoB counts {stat.values} (it doesn't support "
                                      f"'{boosters[0]}')")
                    else:
                        problems.append(f"{path.name}: '{stat.text}' expected {want}, PoB {candidates}")
    return checked, problems, limits


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pob", type=Path, default=DEFAULT_POB)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("items", nargs="*", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--repeat", type=int, default=10)
    parser.add_argument("--tooltip", action="store_true",
                        help="check every line against PoB's own item tooltip")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    problem = check_pob_folder(args.pob)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    version, date = pob_version(args.pob)
    print(f"Path of Building {version} ({date}) in {args.pob}")
    warning = outdated_warning(args.pob)
    if warning:
        print("WARNING:", warning)

    comparer = PobComparer(args.pob, args.build, working_folder=None)
    try:
        loaded = comparer.ensure_build()
        info = loaded.info
        print(f"Build {info.name}: level {info.level} {info.ascendancy or info.class_name}, "
              f"main skill {loaded.summary.get('mainSkill') or info.main_skill}, "
              f"item set {info.item_set}, skill set {info.skill_set}, tree {info.tree} "
              f"({info.tree_version}), weapon set {info.weapon_set}")
        print(f"Started in {comparer.timings['start']:.2f} s, build loaded in "
              f"{comparer.timings['load']:.2f} s")
        before = loaded.summary["metrics"]
        print_main(before, "Main numbers:")
        rules = load_rules()
        for path in args.items:
            text = path.read_text(encoding="utf-8")
            result = from_raw(comparer.compare_raw(text), rules.not_mods) \
                if wearable(item_class_of(text)) else None
            if result is None:
                print(f"\n{path.name}: not something a character wears")
            else:
                print_result(path.name, result)
        if args.items:
            after = comparer.worker.request("summary")["metrics"]
            print("\nBuild unchanged afterwards:", "yes" if after == before else "NO")

        code = 0
        if args.tooltip:
            code |= run_tooltip_check(comparer)
        if args.check:
            code |= run_checks(comparer, args)
        return code
    finally:
        comparer.stop()


def run_tooltip_check(comparer: PobComparer) -> int:
    files = (sorted(FIXTURES.glob("*/*.txt")) + sorted(POB_FIXTURES.glob("*.txt"))
             + (sorted(SAMPLES.glob("*.txt")) if SAMPLES.is_dir() else []))
    items = [(p.name, p.read_text(encoding="utf-8")) for p in files]
    t = time.perf_counter()
    result = check_texts(comparer.worker, items, comparer.loaded.summary["weaponSet"])
    print(f"\nTooltip check: {result.items} items, {result.slots} slot comparisons, "
          f"{result.lines} lines, {len(result.mismatches)} differ from PoB's own tooltip "
          f"({time.perf_counter() - t:.1f} s)")
    for line in result.skipped:
        print("   skipped:", line)
    for mismatch in result.mismatches:
        print(mismatch.describe())
    return 1 if result.mismatches else 0


def run_checks(comparer: PobComparer, args) -> int:
    failures = 0
    xml_text = args.build.read_text(encoding="utf-8")
    base = comparer.loaded.summary["metrics"]

    n, problems = check_stored_stats(xml_text, base)
    print(f"\n1. Loaded numbers vs the build file's stored stats: {n} compared, "
          f"{len(problems)} differ")
    for p in problems:
        print("   ", p)
    failures += bool(problems)

    n, problems = check_reequip(comparer)
    print(f"2. Each equipped item put back into its own slot: {n} slots, {len(problems)} change")
    for p in problems:
        print("   ", p)
    failures += bool(problems)

    files = sorted(FIXTURES.glob("*/*.txt"))
    n, problems, limits = check_conversion(comparer, files)
    print(f"3. Mod values as PoB reads them vs the copies: {n} values, {len(problems)} differ, "
          f"{len(limits)} differ because of a mod PoB doesn't support")
    for p in problems:
        print("   ", p)
    for p in limits:
        print("    (PoB limitation)", p)
    failures += bool(problems)

    wear = [p.read_text(encoding="utf-8") for p in files
            if wearable(item_class_of(p.read_text(encoding="utf-8")))]
    times, first = [], None
    stats0 = process_stats(comparer.worker.pid)
    for _ in range(args.repeat):
        answers = []
        for text in wear:
            t = time.perf_counter()
            answers.append(comparer.compare_raw(text))
            times.append(time.perf_counter() - t)
        if first is None:
            first = answers
        elif answers != first:
            print("4. DRIFT: a repeated comparison gave a different answer")
            failures += 1
            break
    after = comparer.worker.request("summary")["metrics"]
    same = after == base
    print(f"4. {args.repeat} rounds of {len(wear)} comparisons ({len(times)} in all): "
          f"{'identical every round' if first is not None else '?'}, build afterwards "
          f"{'unchanged' if same else 'CHANGED'}")
    failures += not same
    stats1 = process_stats(comparer.worker.pid)
    times.sort()
    print(f"5. Start {comparer.timings['start']:.2f} s, build load {comparer.timings['load']:.2f} s; "
          f"per comparison median {statistics.median(times) * 1000:.0f} ms, "
          f"p95 {times[int(len(times) * 0.95) - 1] * 1000:.0f} ms, max {times[-1] * 1000:.0f} ms")
    if stats1:
        print(f"   Worker: working set {stats1['working_set_mb']:.0f} MB (peak "
              f"{stats1['peak_working_set_mb']:.0f} MB), private {stats1['private_mb']:.0f} MB, "
              f"CPU {stats1['cpu_s']:.1f} s in all ({stats1['cpu_s'] - stats0['cpu_s']:.1f} s for "
              f"the {len(times)} comparisons)")
    print("\nAll checks passed." if not failures else f"\n{failures} check(s) failed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
