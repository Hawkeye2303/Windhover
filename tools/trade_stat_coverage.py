"""Offline audit: which item lines the price window can search (CLAUDE.md section 4d).

    .venv\\Scripts\\python tools\\trade_stat_coverage.py            # summary + failures
    .venv\\Scripts\\python tools\\trade_stat_coverage.py --all      # every failing line
    .venv\\Scripts\\python tools\\trade_stat_coverage.py --json out.json
    .venv\\Scripts\\python tools\\trade_stat_coverage.py --write-evidence   # fold fetches in

Reads only files on disk, never sends a request:
- the trade site's stat list, userdata/trade_data/stats.json (Settings → Update trade data);
  --stats picks another file (e.g. the committed test subset);
- the bundled regex data (data/regex_own/: tablets, waystones, relics, item classes) and our
  item copies (tests/fixtures/items/, samples/items/ when present);
- saved trade fetches (samples/trade_fetch/, samples/trade_probe/; git-ignored), whose
  lines carry the site's own stat id ('hash'): the evidence. --write-evidence merges them
  into data/stat_evidence.json (item text and stat ids only), which the matcher uses;
- the lines you matched by hand in the price window (userdata/stat_matches.json): listed
  with whether their stat still exists and what the rules give for them now;

a) game -> site: every mod line through the real parser and matcher (lowest and highest
   roll, a roll of 1 and its singular wording, a reduced/negative form, multi-line mods);
b) site -> game: every stat a copied item can have, filled with numbers, matched back.
Failures are grouped by cause. Pure: pricing/stat_coverage.py.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.pricing import stat_coverage as cov  # noqa: E402
from windhover.pricing.stat_match import EVIDENCE_FILE, TradeStats  # noqa: E402

STATS = ROOT / "userdata" / "trade_data" / "stats.json"
SAMPLE_DIRS = (ROOT / "tests" / "fixtures" / "items", ROOT / "samples" / "items")
FETCH_DIRS = (ROOT / "samples" / "trade_fetch", ROOT / "samples" / "trade_probe")


def sample_paths() -> list[Path]:
    return [p for d in SAMPLE_DIRS if d.is_dir() for p in sorted(d.rglob("*.txt"))
            if p.name not in ("README.md",)]


def fetch_paths() -> list[Path]:
    return [p for d in FETCH_DIRS if d.is_dir() for p in sorted(d.glob("*.json"))
            if "fetch" in p.name or d.name == "trade_fetch"]


def print_failures(title: str, results, show_all: bool, key, limit: int = 12) -> None:
    by_cause = defaultdict(list)
    for r in results:
        if not r.ok:
            by_cause[r.cause].append(r)
    if not by_cause:
        print(f"\n{title}: no failures")
        return
    print(f"\n{title}: failures by cause")
    for cause in sorted(by_cause, key=lambda c: -len(by_cause[c])):
        rows = by_cause[cause]
        distinct = list(dict.fromkeys(key(r) for r in rows))
        print(f"  {cause}: {len(distinct)}")
        for line in distinct[: None if show_all else limit]:
            print(f"    {line}")
        if not show_all and len(distinct) > limit:
            print(f"    … {len(distinct) - limit} more (--all)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stats", type=Path, default=STATS)
    ap.add_argument("--all", action="store_true", help="list every failing line")
    ap.add_argument("--unreleased", action="store_true",
                    help="also list failures of unreleased item classes (counted anyway)")
    ap.add_argument("--json", type=Path, help="write the full report as JSON")
    ap.add_argument("--write-evidence", action="store_true",
                    help=f"merge the saved fetches' stat ids into {EVIDENCE_FILE.name}")
    args = ap.parse_args(argv)
    if not args.stats.is_file():
        print(f"{args.stats} not found: Settings → Update trade data first.")
        return 1
    stats = TradeStats.from_file(args.stats)

    game = cov.check_game(stats, list(cov.mod_lines()) + list(cov.sample_lines(sample_paths())))
    site = cov.check_site(stats)
    report = cov.Report(game, site)

    print("a) game -> site (distinct line templates matched / checked)")
    for kind, (ok, total) in report.game_counts().items():
        print(f"  {kind:9} {ok:5} / {total:5}  ({100 * ok / max(total, 1):.1f} %)")
    rules = Counter(r.match.rule for r in game if r.ok)
    print("  matched by rule (lines):", dict(rules.most_common()))
    unverified = sorted({(r.line.item_class or "", r.template, r.match.rule) for r in game
                         if r.ok and (not r.match.verified or r.match.ambiguous)})
    print(f"  UNVERIFIED matches (no saved listing proves them yet): {len(unverified)}")
    for item_class, template, rule in unverified[: None if args.all else 15]:
        print(f"    [{item_class}] {template!r}  ({rule})")
    if not args.all and len(unverified) > 15:
        print(f"    … {len(unverified) - 15} more (--all)")
    proven = len({(r.line.item_class, r.template) for r in game if r.ok and r.match.proven})
    print(f"  proven by saved trade listings: {proven} line templates")

    print("\nb) site -> game (stats matched back to their own id or an equivalent)")
    per = defaultdict(lambda: [0, 0])
    for r in site:
        per[r.group][1] += 1
        per[r.group][0] += r.ok
    for group, (ok, total) in per.items():
        print(f"  {group:9} {ok:5} / {total:5}  ({100 * ok / max(total, 1):.1f} %)")

    shown = [r for r in game if args.unreleased or r.line.released]
    print_failures("a) game -> site", shown, args.all,
                   lambda r: f"[{r.line.item_class}] {r.line.line!r}  {r.detail}")
    print_failures("b) site -> game", site, args.all,
                   lambda r: f"[{r.group}] {r.id} {r.text!r}  {r.detail}")

    evidence = cov.read_evidence(fetch_paths(), cov.class_of_category)
    checked = cov.check_evidence(stats, evidence)
    verdicts = Counter(v for _, v, _ in checked)
    print(f"\nEvidence (saved trade fetches): {len(evidence)} lines with a stat id, "
          f"{len(checked)} distinct text/class/id pairs; against the rules alone: "
          + ", ".join(f"{v} {verdicts[v]}" for v in cov.EVIDENCE_VERDICTS))
    for ev, verdict, ids in checked:
        if verdict != "agrees":
            print(f"  {verdict.upper()} [{ev.item_class}] {ev.line!r}: site {ev.id}, "
                  f"rules {', '.join(ids) or 'none'}")
    from windhover.pricing.manual_matches import MANUAL_FILE, ManualMatches
    manual = ManualMatches(MANUAL_FILE)
    print(f"\nYour manual matches ({MANUAL_FILE.relative_to(ROOT)}): {len(manual)}")
    for r in cov.manual_report(stats, manual):
        state = "ok" if r.exists else "STAT ID GONE (the line is 'no match known' again)"
        if r.rules and r.choice.id not in r.rules:
            state += f"; the rules now give {', '.join(r.rules)}"
        elif r.rules:
            state += "; the rules now match it too (the choice can be removed)"
        print(f"  {r.key} -> {r.choice.id} “{r.choice.text}”  {state}")
    if args.write_evidence:
        try:
            existing = json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = None
        data = cov.evidence_file_data(existing, evidence)
        EVIDENCE_FILE.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
        print(f"  {len(data['pairs'])} pairs -> {EVIDENCE_FILE.relative_to(ROOT)}")

    if args.json:
        args.json.write_text(json.dumps({
            "game": [{"source": r.line.source, "class": r.line.item_class, "kind": r.line.kind,
                      "line": r.line.line, "form": r.line.form, "template": r.template,
                      "ids": list(cov.match_ids(r.match)),
                      "rule": r.match.rule if r.match else None,
                      "cause": r.cause, "detail": r.detail} for r in game],
            "site": [{"group": r.group, "id": r.id, "text": r.text, "ok": r.ok,
                      "ids": list(cov.match_ids(r.match)), "cause": r.cause,
                      "detail": r.detail} for r in site],
        }, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"\nwritten: {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
