"""The whole test suite in three parallel processes (stdlib only): about half the time of
`.venv\\Scripts\\python -m unittest`, which still runs everything in one process.

    .venv\\Scripts\\python -m tests.run_all            # all modules
    .venv\\Scripts\\python -m tests.run_all -v         # with each group's full output
    .venv\\Scripts\\python -m tests.run_all --known    # the failures of known_failures.txt are fine

The groups are balanced by measured time (2026-12-08): the real Path of Building tests
alone, the main UI tests with the regex collision check, and everything else. Modules
never share a process with another group, so a module's own order is as in a plain run.
A module added later goes to the last group by itself. The exit code is 0 only when every
group passed; a failing group's output is printed in full.
"""
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = [
    ["tests.test_pob"],
    ["tests.test_ui", "tests.test_exchange_window"],
    ["tests.test_regex_semantics"],      # our engine judged by meaning
]
"""The slow modules, each group in its own process; every other module runs in one more."""


def all_modules() -> list[str]:
    return sorted(f"tests.{p.stem}" for p in (ROOT / "tests").glob("test_*.py"))


def groups() -> list[list[str]]:
    named = {m for group in GROUPS for m in group}
    rest = [m for m in all_modules() if m not in named]
    return [g for g in GROUPS if g] + ([rest] if rest else [])


def known_failures() -> set[str]:
    lines = (ROOT / "tests" / "known_failures.txt").read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def only_known(output: str, known: set[str]) -> bool:
    """Whether a failed group's output has failures of `known` tests only: every one counted at
    its end is listed by name (not after a crash, or when a module couldn't be loaded)."""
    end = re.search(r"^FAILED \((.*)\)$", output, re.M)
    if end is None:
        return False
    counted = sum(int(n) for n in re.findall(r"(?<!expected )(?:failures|errors)=(\d+)", end.group(1)))
    named = re.findall(r"^(?:FAIL|ERROR): \S+ \(([\w.]+)\)", output, re.M)
    return len(named) == counted and set(named) <= known


def run(modules: list[str]) -> tuple[list[str], int, str, float]:
    start = time.perf_counter()
    proc = subprocess.run([sys.executable, "-m", "unittest", *modules], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    return modules, proc.returncode, proc.stderr + proc.stdout, time.perf_counter() - start


def main(argv: list[str]) -> int:
    verbose = "-v" in argv
    known = known_failures() if "--known" in argv else set()
    # a failing group's output can hold characters the console's code page lacks (cp1252):
    # print them replaced instead of crashing before the summary
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    start = time.perf_counter()
    work = groups()
    with ThreadPoolExecutor(len(work)) as pool:
        results = list(pool.map(run, work))
    total, ok = 0, True
    for modules, code, output, seconds in results:
        ran = re.search(r"^Ran (\d+) tests?", output, re.M)
        count = int(ran.group(1)) if ran else 0
        total += count
        fine = code == 0 or code == 1 and only_known(output, known)
        status = "OK" if code == 0 else "OK (known fails)" if fine else f"FAILED (exit {code})"
        ok = ok and fine
        names = ", ".join(m.removeprefix("tests.") for m in modules)
        if len(names) > 70:
            names = names[:67] + "..."
        print(f"{status:<18} {count:>4} tests {seconds:6.1f} s  {names}")
        if not fine or verbose:
            print(output)
    print(f"{'OK' if ok else 'FAILED'}: {total} tests in {time.perf_counter() - start:.1f} s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
