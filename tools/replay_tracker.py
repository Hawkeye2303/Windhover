"""Replay a Client.txt copy through the tracker and print run statistics.

    python tools/replay_tracker.py --char MyCharacter [--char Alt2] [--idle 10] [samples/Client.txt]

Prints aggregates only (no player names, no chat). Use after changing tracking
rules or data/areas.json to check the results still look sane on real data.
"""
import argparse
import statistics
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from windhover.logparser import AreaClassifier, parse_line  # noqa: E402
from windhover.tracker import SessionEnded, Tracker  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("log", nargs="?", default=str(ROOT / "samples" / "Client.txt"))
    ap.add_argument("--char", action="append", default=[], help="own character name")
    ap.add_argument("--idle", type=float, default=10, help="idle timeout in minutes")
    args = ap.parse_args()

    tracker = Tracker(AreaClassifier.from_file(), args.char, timedelta(minutes=args.idle))
    sessions = []
    with open(args.log, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if event := parse_line(line):
                sessions += [u.session for u in tracker.handle(event) if isinstance(u, SessionEnded)]
    if tracker.session is not None:
        sessions.append(tracker.session)
    # A session reopened by a quick restart after a clean close ends more than once.
    sessions = list({id(s): s for s in sessions}.values())

    runs = [r for s in sessions for r in s.runs]
    by_type = defaultdict(list)
    for r in runs:
        by_type[r.run_type].append(r)

    print(f"sessions: {len(sessions)}  runs: {len(runs)}")
    print(f"{'run_type':22} {'runs':>5} {'median min':>10} {'p90 min':>8} {'deaths':>6}  end reasons")
    for run_type, rs in sorted(by_type.items(), key=lambda x: -len(x[1])):
        mins = sorted(r.total_seconds / 60 for r in rs)
        p90 = mins[int(len(mins) * 0.9) - 1] if len(mins) >= 10 else mins[-1]
        reasons = Counter(str(r.end_reason) for r in rs)
        print(f"{run_type:22} {len(rs):>5} {statistics.median(mins):>10.1f} {p90:>8.1f} "
              f"{sum(r.deaths for r in rs):>6}  {dict(reasons)}")

    subs = Counter(sub.run_type for r in runs for sub in r.sub_areas.values())
    print(f"sub-areas attached to runs: {dict(subs)}")
    hosts = Counter(r.run_type for r in runs if r.sub_areas)
    print(f"runs with sub-areas, by run type: {dict(hosts)}")
    print(f"setup -> +1 level pairs (linked follow-ups): "
          f"{sum(r.follows_run_id is not None for r in runs)}")
    zero = sum(1 for r in runs if r.total_seconds == 0)
    print(f"runs with 0 s in instance: {zero}")

    totals = Counter()
    for s in sessions:
        totals.update(s.seconds_by_category)
    print("hours by location:", {str(k): round(v / 3600, 1) for k, v in totals.most_common()})
    deaths = [d for s in sessions for d in s.deaths]
    print(f"own deaths: {len(deaths)} (in a run: {sum(d.run_id is not None for d in deaths)})  "
          f"own level-ups: {sum(len(s.level_ups) for s in sessions)}")
    ends = Counter(str(s.end_reason) for s in sessions)
    print(f"session end reasons: {dict(ends)}")


if __name__ == "__main__":
    main()
