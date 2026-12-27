"""Refresh all downloadable game data once after the PoE2 1.0 patch (docs/launch.md).

    .venv\\Scripts\\python tools\\launch_refresh.py --dry-run    the plan and its sources: sends
                                                              nothing, writes nothing
    .venv\\Scripts\\python tools\\launch_refresh.py --check      only the checks, on the data in
                                                              place now (sends nothing)
    .venv\\Scripts\\python tools\\launch_refresh.py              the refresh: asks before each
                                                              step's downloads
    .venv\\Scripts\\python tools\\launch_refresh.py --only trade,names     only these steps

Steps, in this order (docs/game-data.md "The launch routine"):
  trade  the trade site's five /data/ lists (as Settings -> Update trade data)
  regex  RePoE-fork's PoE2 export and our regex data built from it (as tools/build_regex_data.py)
  names  exchange item names and picture paths (as Settings -> Update item names)

Run it with Windhover closed: the tool holds the app's lock (userdata/app.lock) while it works,
so the app can't start in between. It backs up userdata/, data/ and data_raw/ into
backups/launch-refresh-<time>/ first. Every step writes only into
userdata/launch_refresh/stage-<time>/; the checks (data/launch_refresh.json, and the regex tests
run in a copy of the project there) decide. Only when every step passed are the new files
swapped in, and a swap that fails half-way puts the old ones back. The first problem stops the
run with nothing changed.

Network: only after the user's "y" to each step's question, through pricing/http.py (host
lists, no cookies, the honest User-Agent with the contact from Settings): the trade site
through the app's rate limiter and its saved state, the exchange, the wiki and RePoE at one
request every 2 s per host; never a retry. --dry-run and --check send nothing.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover import APP_NAME, APP_VERSION  # noqa: E402
from windhover.config.settings import Settings  # noqa: E402
from windhover.leagues import Leagues, SiteLeagues, league_problem  # noqa: E402
from windhover.logparser.areas import AreaClassifier  # noqa: E402
from windhover.pricing.trade_data import KINDS, LABELS, compare, entries  # noqa: E402

STEPS = ("trade", "regex", "names")
TITLES = {"trade": "Trade lists", "regex": "Regex data", "names": "Item names"}
TARGETS = {
    "trade": ["userdata/trade_data"],
    "regex": ["data/regex_own", "data_raw/repoe-poe2"],
    "names": ["userdata/currency_names.json", "userdata/item_pictures.json",
              "userdata/name_update"],
}
"""What each step may swap in, relative to the project root."""
ASIDE = ".launch-old"
"""Suffix of a live file or folder while the swap is replacing it."""
PAUSE = 2.0
"""Seconds between two requests to the same community host (the app's names pace)."""
COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc")
TOP_FILES = ("pyproject.toml", "LICENSE", "THIRD_PARTY_NOTICES.md", "README.md", "CLAUDE.md")


class Problem(Exception):
    """A step or a check failed: the run stops and nothing is swapped in. changed: a swap
    couldn't put everything back (the message names what to restore from the backup)."""

    def __init__(self, text: str, *, changed: bool = False):
        super().__init__(text)
        self.changed = changed


class Declined(Exception):
    """The maintainer answered no to a download question."""


# ---- where things are ----

@dataclass(frozen=True)
class Layout:
    """The files of one project root: the real one, or the staging copy (same shape)."""
    root: Path

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def userdata(self) -> Path:
        return self.root / "userdata"

    @property
    def trade(self) -> Path:
        return self.userdata / "trade_data"

    @property
    def regex(self) -> Path:
        return self.data / "regex_own"

    @property
    def raw(self) -> Path:
        return self.root / "data_raw" / "repoe-poe2"

    @property
    def names(self) -> Path:
        return self.userdata / "currency_names.json"

    @property
    def pictures(self) -> Path:
        return self.userdata / "item_pictures.json"

    @property
    def hours(self) -> Path:
        return self.userdata / "name_update" / "traded_ids.json"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def work(self) -> Path:
        return self.userdata / "launch_refresh"


def load_config(path: Path | None = None) -> dict:
    return json.loads((path or ROOT / "data" / "launch_refresh.json").read_text(encoding="utf-8"))


def read_json(path: Path):
    """The parsed file, or a Problem naming it."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Problem(f"{path.name} can't be read: {exc}") from exc


def size_text(n: int | None) -> str:
    if not n:
        return "size unknown"
    if n >= 1_000_000:
        return f"about {n / 1_000_000:.1f} MB"
    return f"about {max(1, round(n / 1000))} kB"


# ---- the environment (tests replace parts of it) ----

def ask_user(question: str) -> bool:
    return input(f"{question} [y/N] ").strip().lower() == "y"


def take_lock(path: Path):
    """The app's own single-instance lock (QLockFile, as single_instance.py takes it): a lock
    object while held, None when the app runs."""
    from PySide6.QtCore import QLockFile
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)   # only a dead owner process makes it stale (as the app)
    return lock if lock.tryLock(0) else None


def _build_regex_module():
    spec = importlib.util.spec_from_file_location("build_regex_data",
                                                  ROOT / "tools" / "build_regex_data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_regex(raw_dir: Path, trade_dir: Path, out_dir: Path, out: Callable[[str], None]) -> None:
    """tools/build_regex_data.py's build, from the staged export and trade lists, into out_dir."""
    module = _build_regex_module()
    workers = max(1, min(6, (os.cpu_count() or 2) - 2))
    started = time.monotonic()
    texts = module.build(raw_dir, None, quiet=True, workers=workers, trade_dir=trade_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (out_dir / name).write_text(text, encoding="utf-8", newline="\n")
    out(f"  built {len(texts)} files in {time.monotonic() - started:.0f} s")


def run_unittest(root: Path, modules: list[str], *, expect_src: Path | None = None) -> tuple[bool, str]:
    """Run test modules in `root` (the real project or the staged copy) in a new process.
    expect_src: the package must be imported from there (the copy's own src/), checked first."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", WINDHOVER_KEY_HOOK_OFF="1")
    if expect_src is not None:
        env["PYTHONPATH"] = str(expect_src)
        probe = subprocess.run(
            [sys.executable, "-c", "import tests, windhover; print(windhover.__file__)"],
            cwd=root, env=env, capture_output=True, text=True, timeout=120)
        where = Path(probe.stdout.strip() or ".").resolve()
        if probe.returncode or expect_src.resolve() not in where.parents:
            return False, ("the test copy imports the package from the wrong place: "
                           f"{probe.stdout.strip() or probe.stderr.strip()[-300:]}")
    done = subprocess.run([sys.executable, "-m", "unittest", *modules], cwd=root, env=env,
                          capture_output=True, text=True, timeout=1800)
    return done.returncode == 0, (done.stderr + done.stdout).strip()


class Pace:
    """At most one request every PAUSE seconds per host."""

    def __init__(self, monotonic: Callable[[], float], sleep: Callable[[float], None]):
        self.monotonic, self.sleep = monotonic, sleep
        self.last: dict[str, float] = {}

    def wait(self, url: str) -> None:
        host = urlsplit(url).hostname or ""
        last = self.last.get(host)
        if last is not None:
            left = PAUSE - (self.monotonic() - last)
            if left > 0:
                self.sleep(left)
        self.last[host] = self.monotonic()


@dataclass
class Env:
    live: Layout
    config: dict
    out: Callable[[str], None] = print
    ask: Callable[[str], bool] = ask_user
    trade_transport: object | None = None
    """None: the real one (pricing/http.py, GGG's hosts only)."""
    community_transport: object | None = None
    """None: names_update.names_transport() (GGG's hosts, the wiki, RePoE)."""
    clock: Callable[[], float] = time.time
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    lock: Callable[[Path], object] = take_lock
    build: Callable = build_regex
    tests: Callable = run_unittest
    settings: Settings | None = None
    summary: list[str] = field(default_factory=list)
    """What changed, collected by the steps for the end."""
    regex_version: str = ""
    """The version RePoE-fork's index page named this run ('' = not asked)."""

    def __post_init__(self):
        if self.settings is None:
            self.settings = Settings.load(self.live.userdata / "settings.json")
        self.pace = Pace(self.monotonic, self.sleep)

    def now(self) -> datetime:
        """Local wall-clock time, like the league dates and Client.txt."""
        return datetime.fromtimestamp(self.clock())

    def user_agent(self) -> str:
        """For GGG's hosts; every other site gets the project's page (http.project_agent)."""
        from windhover.pricing.http import user_agent
        return user_agent(self.settings.trade_contact)

    def trade(self):
        if self.trade_transport is None:
            from windhover.pricing.http import UrllibTransport
            self.trade_transport = UrllibTransport()
        return self.trade_transport

    def community(self):
        if self.community_transport is None:
            from windhover.pricing.names_update import names_transport
            self.community_transport = names_transport()
        return self.community_transport

    def get(self, url: str):
        """One paced GET to a community host; a non-200 answer is a Problem."""
        from windhover.pricing.http import HttpError, project_agent
        self.pace.wait(url)
        try:
            response = self.community().send("GET", url, {"User-Agent": project_agent()}, None)
        except (OSError, HttpError) as exc:
            raise Problem(f"{url}: {exc}") from exc
        if response.status != 200:
            raise Problem(f"{url} answered HTTP {response.status}")
        return response

    def confirm(self, title: str, lines: list[str]) -> None:
        self.out(f"{title} will send:")
        for line in lines:
            self.out(f"    {line}")
        from windhover.pricing.http import project_agent
        self.out(f"  User-Agent: {self.user_agent()} for GGG, {project_agent()} for the others")
        if not self.ask("  Download these?"):
            raise Declined(title)


# ---- backup and swap ----

def backup(live: Layout, dest: Path, out: Callable[[str], None] = print) -> None:
    """userdata/ (databases through SQLite's backup, each checked), data/ and data_raw/ into
    dest. Skips the lock, SQLite's side files, temp files and our own staging folder."""
    if dest.exists():
        raise Problem(f"the backup folder {dest} is already there")
    skip = {"app.lock", live.work.name}
    count = 0
    for item in sorted(live.userdata.iterdir()) if live.userdata.is_dir() else ():
        if (item.name in skip or item.name.endswith(("-wal", "-shm", "-journal", ".tmp"))
                or item.name.endswith(ASIDE)):
            continue
        target = dest / "userdata" / item.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if item.is_dir():
            shutil.copytree(item, target)
        elif item.suffix == ".db":
            copy_database(item, target)
        else:
            shutil.copy2(item, target)
        count += 1
    for name in ("data", "data_raw"):
        if (live.root / name).is_dir():
            shutil.copytree(live.root / name, dest / name, ignore=COPY_IGNORE)
    out(f"  backup: {dest} ({count} items of userdata, data"
        + (", data_raw" if (live.root / "data_raw").is_dir() else "") + ")")


def copy_database(source: Path, target: Path) -> None:
    """An SQLite copy through its online backup (includes what is still in the WAL file),
    then PRAGMA integrity_check on the copy. Opened read-only, so the live file and its side
    files stay as they are."""
    error = None
    for read_only in (True, False):   # read-only first; a WAL file without -shm needs rw
        try:
            src = (sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
                   if read_only else sqlite3.connect(source))
            try:
                if target.exists():
                    target.unlink()
                dst = sqlite3.connect(target)
                try:
                    src.backup(dst)
                    result = dst.execute("PRAGMA integrity_check").fetchone()[0]
                finally:
                    dst.close()
            finally:
                src.close()
            break
        except sqlite3.Error as exc:
            error = exc
    else:
        raise Problem(f"backing up {source.name} failed: {error}")
    if result != "ok":
        raise Problem(f"the copy of {source.name} fails PRAGMA integrity_check: {result}")


def swap(stage_root: Path, live_root: Path, rels: Iterable[str],
         rename: Callable[[Path, Path], None] = os.replace,
         leftovers: list[str] | None = None) -> list[str]:
    """Put each staged file or folder in place of the live one: the live one is renamed
    aside, the staged one renamed in. Any error puts back everything done so far and raises
    Problem; so does Ctrl+C or any other interruption (review L-2, v0.76.5: before, only an
    OSError was undone and Ctrl+C left old and new files mixed). Returns what was swapped.
    Same drive, so each rename is a move, not a copy. Once everything is in place, an old
    copy that can't be removed is only added to `leftovers` (the swap stands)."""
    rels = list(rels)
    for rel in rels:
        if not (stage_root / rel).exists():
            raise Problem(f"{rel} wasn't staged")
        live = live_root / rel
        aside = _aside(live)
        if aside.exists():
            raise Problem(
                f"{aside} is left over from an earlier swap: it is the {live.name} from "
                f"before it. To keep what is in place now, delete {aside.name}; to go back "
                f"to the old one, delete {live} (if it is there) and rename {aside.name} to "
                f"{live.name}. The newest backups/launch-refresh-<time>/ folder has the state "
                "before that run. Then run this again")
    done: list[tuple[str, bool, bool]] = []   # (rel, moved aside, placed)

    def put_back() -> list[str]:
        problems = []
        for rel, moved, placed in reversed(done):
            live, new = live_root / rel, stage_root / rel
            try:
                if placed:
                    rename(live, new)
                if moved:
                    rename(_aside(live), live)
            except OSError as undo:
                problems.append(f"{rel}: {undo}")
        return problems

    try:
        for rel in rels:
            live, new = live_root / rel, stage_root / rel
            moved = False
            if live.exists():
                rename(live, _aside(live))
                moved = True
            done.append((rel, moved, False))
            live.parent.mkdir(parents=True, exist_ok=True)
            rename(new, live)
            done[-1] = (rel, moved, True)
    except BaseException as exc:   # an OSError, Ctrl+C, anything: never half swapped
        undo_problems = put_back()
        why = "stopped by Ctrl+C" if isinstance(exc, KeyboardInterrupt) else f"failed ({exc})"
        text = f"swapping in {done[-1][0] if done else rels[0]} {why}"
        if undo_problems:
            raise Problem(text + "; putting back failed for " + "; ".join(undo_problems)
                          + ": restore these from the backup", changed=True) from exc
        raise Problem(text + "; everything was put back as it was") from exc
    for rel, moved, _placed in done:
        if moved:
            try:
                _remove(_aside(live_root / rel))
            except (OSError, KeyboardInterrupt) as exc:   # the swap stands: only reported
                if leftovers is not None:
                    leftovers.append(f"{_aside(live_root / rel)} ({exc or 'Ctrl+C'})")
    return rels


def _aside(path: Path) -> Path:
    return path.with_name(path.name + ASIDE)


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def prepare_copy(stage: Layout, live: Layout) -> None:
    """Make the staging folder a copy of the project the regex tests can run in: the code,
    the tests, the data (with the staged regex data where there is some) and the trade lists
    (the staged ones where there are some)."""
    for name in ("src", "tests", "tools"):
        if (live.root / name).is_dir():
            shutil.copytree(live.root / name, stage.root / name, ignore=COPY_IGNORE,
                            dirs_exist_ok=True)
    staged_regex = stage.regex.is_dir()

    def ignore_data(folder, names):
        skip = set(COPY_IGNORE(folder, names))
        if staged_regex and Path(folder) == live.data:
            skip.add("regex_own")
        return skip
    shutil.copytree(live.data, stage.data, ignore=ignore_data, dirs_exist_ok=True)
    if not stage.trade.is_dir() and live.trade.is_dir():
        shutil.copytree(live.trade, stage.trade)
    items = live.root / "samples" / "items"
    if items.is_dir():
        shutil.copytree(items, stage.root / "samples" / "items", dirs_exist_ok=True)
    for name in TOP_FILES:
        if (live.root / name).is_file():
            shutil.copy2(live.root / name, stage.root / name)


# ---- checks (no network, no writes) ----

@dataclass
class Checked:
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)

    def shrink(self, label: str, old: int | None, new: int, tolerance: float) -> None:
        if old and new < old * (1 - tolerance):
            self.problems.append(f"{label}: {new} instead of {old} before (more than "
                                 f"{tolerance:.0%} fewer)")

    def known(self, label: str, wanted: Iterable[str], have: set[str]) -> None:
        missing = [w for w in wanted if w not in have]
        if missing:
            self.problems.append(f"{label}: {', '.join(missing)} not found")


def check_trade(folder: Path, before: Path | None, config: dict, now: datetime,
                leagues: Leagues) -> Checked:
    """The five trade lists in `folder`; before: the folder they replace (None: no
    comparison). The dated league running now must be on the site's list."""
    c = Checked()
    tolerance = config["shrink_tolerance"]
    for kind in KINDS:
        path = folder / f"{kind}.json"
        if not path.is_file():
            c.problems.append(f"{LABELS[kind]}: {path.name} is missing")
            continue
        try:
            data = read_json(path)
            new = entries(kind, data)
        except (Problem, AttributeError, TypeError) as exc:
            c.problems.append(f"{LABELS[kind]}: {exc}")
            continue
        if not new:
            c.problems.append(f"{LABELS[kind]}: the list is empty")
            continue
        c.known(LABELS[kind], config["known"]["trade"].get(kind, ()), set(new.values()))
        old_path = before / f"{kind}.json" if before is not None else None
        if old_path is not None and old_path.is_file():
            try:
                old = read_json(old_path)
                if kind not in config["shrink_exempt"]:
                    c.shrink(LABELS[kind], len(entries(kind, old)), len(new), tolerance)
                c.changes.append(compare(kind, old, data).line())
            except (Problem, AttributeError, TypeError):
                c.changes.append(f"{LABELS[kind]}: {len(new)} (the old list couldn't be read).")
        elif before is not None:
            c.changes.append(compare(kind, None, data).line())
        else:
            c.notes.append(f"{LABELS[kind]}: {len(new)}.")
    site = SiteLeagues.from_folder(folder)
    if site is not None:
        c.notes.append(f"The trade site lists: {', '.join(site.names) or 'no league'}.")
        running = leagues.at(now)
        if running and running not in site.names:
            c.problems.append(f"the trade site doesn't list {running}, the league running now by "
                              "data/leagues.json (tell Claude the site's names above)")
        upcoming = [d for d in leagues.dated if now < d.start]
        if not running and upcoming:
            nxt = upcoming[0]
            c.notes.append(f"No league runs right now; {nxt.name} starts {nxt.start:%Y-%m-%d %H:%M} "
                           f"(your time){'' if nxt.name in site.names else ' and is not on the site yet'}.")
    return c


def _name_values(path: Path) -> tuple[dict, dict[str, str]]:
    data = read_json(path)
    names = data.get("names") if isinstance(data, dict) else None
    if not isinstance(names, dict):
        raise Problem(f"{path.name} has no names")
    return data, names


def check_names(names_path: Path, pictures_path: Path, before_names: Path | None,
                before_pictures: Path | None, config: dict) -> Checked:
    """The exchange names file and the picture paths; before_*: the files they replace."""
    c = Checked()
    tolerance = config["shrink_tolerance"]
    try:
        data, names = _name_values(names_path)
    except Problem as exc:
        c.problems.append(f"Item names: {exc}")
        return c
    if not names:
        c.problems.append("Item names: the file has no names")
    c.known("Item names", config["known"]["names"], set(names.values()))
    if before_names is not None and before_names.is_file():
        try:
            _old_data, old = _name_values(before_names)
            c.shrink("Item names", len(old), len(names), tolerance)
            new = sorted({n for i, n in names.items() if old.get(i) != n})
            c.changes.append(f"Item names: {len(new)} new"
                             + (f" ({', '.join(new[:8])}{' …' if len(new) > 8 else ''})" if new else "")
                             + f", {len(names)} in all, {len(data.get('unnamed', []))} traded ids "
                             "without a name.")
        except Problem:
            c.changes.append(f"Item names: {len(names)} (the old file couldn't be read).")
    else:
        c.notes.append(f"Item names: {len(names)}, updated {data.get('updated', '?')}.")
    if pictures_path.is_file():
        try:
            pictures = read_json(pictures_path)
            counts = {k: len(pictures.get(k) or {}) for k in ("unique", "base")}
        except (Problem, AttributeError) as exc:
            c.problems.append(f"Picture paths: {exc}")
            return c
        old_counts = {}
        if before_pictures is not None and before_pictures.is_file():
            try:
                old = read_json(before_pictures)
                old_counts = {k: len(old.get(k) or {}) for k in ("unique", "base")}
            except (Problem, AttributeError):
                pass
        for kind in ("unique", "base"):
            c.shrink(f"Picture paths ({kind})", old_counts.get(kind), counts[kind], tolerance)
        line = f"Picture paths: {counts['unique']} uniques, {counts['base']} bases"
        (c.changes if old_counts else c.notes).append(
            line + (f" (before {old_counts['unique']} and {old_counts['base']})." if old_counts
                    else "."))
    return c


REGEX_FILES = ("Waystone.json", "Tablet.json", "Relic.json", "Item.json", "Basetypes.json",
               "lines.json", "source.json")


def regex_facts(folder: Path) -> dict:
    """What the checks and the summary compare: the source, the mod texts per kind, the
    item classes and the base names."""
    data = {name: read_json(folder / name) for name in REGEX_FILES}
    try:
        return {
            "source": data["source.json"],
            "waystone": {t["rawText"] for t in data["Waystone.json"]["tokens"]},
            "tablet": {t["rawText"] for t in data["Tablet.json"]["tokens"]},
            "relic": {r["name"] for r in data["Relic.json"]},
            "classes": {b["name"] for b in data["Basetypes.json"]},
            "bases": {i for b in data["Basetypes.json"] for i in b["items"]},
            "item_classes": len(data["Item.json"]),
        }
    except (KeyError, TypeError) as exc:
        raise Problem(f"the regex data has an unexpected shape ({exc!r})") from exc


def check_regex(folder: Path, before: Path | None, config: dict) -> Checked:
    """data/regex_own/ (or its staged copy); before: the folder it replaces."""
    c = Checked()
    missing = [n for n in REGEX_FILES if not (folder / n).is_file()]
    if missing:
        c.problems.append(f"Regex data: missing {', '.join(missing)}")
        return c
    try:
        new = regex_facts(folder)
    except Problem as exc:
        c.problems.append(f"Regex data: {exc}")
        return c
    counts = new["source"].get("counts", {})
    for key, lowest in config["minimum"].items():
        if counts.get(key, 0) < lowest:
            c.problems.append(f"Regex data: {counts.get(key, 0)} {key} (at least {lowest} expected)")
    partial = new["source"].get("partial", [])
    if len(partial) > config["max_partial"]:
        c.problems.append(f"Regex data: {len(partial)} mods without a unique regex (at most "
                          f"{config['max_partial']})")
    c.known("Regex data, item classes", config["known"]["regex_classes"], new["classes"])
    c.known("Regex data, bases", config["known"]["regex_bases"], new["bases"])
    version = new["source"].get("repoe_version", "unknown")
    if before is None or not (before / "source.json").is_file():
        c.notes.append(f"Regex data: RePoE-fork {version}; {counts.get('waystone')} waystone, "
                       f"{counts.get('tablet')} tablet, {counts.get('relic')} relic mods, "
                       f"{counts.get('item_classes')} item classes, {counts.get('item_mods')} "
                       "item mods.")
        return c
    try:
        old = regex_facts(before)
    except Problem:
        c.changes.append("Regex data: the old files couldn't be read for a comparison.")
        return c
    old_counts = old["source"].get("counts", {})
    for key in ("waystone", "tablet", "relic", "item_classes", "item_mods", "names"):
        if key in counts:
            c.shrink(f"Regex data, {key}", old_counts.get(key), counts[key],
                     config["shrink_tolerance"])
    c.changes.append(f"Regex data: RePoE-fork {old['source'].get('repoe_version', '?')} → {version}.")
    for key, label in (("waystone", "waystone mods"), ("tablet", "tablet mods"),
                       ("relic", "relic mods"), ("classes", "item classes"), ("bases", "bases")):
        added, removed = sorted(new[key] - old[key]), sorted(old[key] - new[key])
        if added or removed:
            c.changes.append(f"  {label}: {_some(added)} new, {_some(removed)} removed.")
    return c


def _some(items: list[str], n: int = 3) -> str:
    if not items:
        return "none"
    return f"{len(items)} (" + ", ".join(items[:n]) + (" …" if len(items) > n else "") + ")"


def unknown_areas(live: Layout) -> list[str]:
    """The ids Settings → Diagnostics lists (userdata/unknown_areas.json) that data/areas.json
    still doesn't cover, and the new maps, newest first. Read only (UnknownAreas itself saves
    when it drops ids)."""
    from windhover.logparser.areas import AreaCategory
    from windhover.unknown_areas import KIND_MAP, UnknownArea
    classifier = AreaClassifier.from_file(live.data / "areas.json")
    try:
        raw = json.loads((live.userdata / "unknown_areas.json").read_text(encoding="utf-8"))
        areas = [UnknownArea(**{k: a[k] for k in UnknownArea.__dataclass_fields__ if k in a})
                 for a in raw.get("areas", [])]
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    areas = [a for a in areas if a.area_id
             and (classifier.classify(a.area_id).category is AreaCategory.UNKNOWN
                  or (a.kind == KIND_MAP
                      and classifier.classify(a.area_id).run_type == "map"))]
    return [a.line() for a in sorted(areas, key=lambda a: a.last_seen, reverse=True)]


def check_areas(live: Layout) -> Checked:
    c = Checked()
    try:
        AreaClassifier.from_file(live.data / "areas.json")
    except (OSError, ValueError, KeyError) as exc:
        c.problems.append(f"data/areas.json can't be used: {exc}")
        return c
    seen = unknown_areas(live)
    c.notes.append(f"Unknown areas seen while playing: {len(seen)}"
                   + (": " + "; ".join(seen[:5]) + (" …" if len(seen) > 5 else "") if seen else "."))
    return c


def by_hand(env: Env, site_folder: Path, swapped: list[str]) -> list[str]:
    """What the user still does by hand, from the settings, the leagues and the clock."""
    live, now, settings = env.live, env.now(), env.settings
    leagues = Leagues.from_file(live.data / "leagues.json")
    site = SiteLeagues.from_folder(site_folder)
    todo = []
    running = leagues.at(now)
    upcoming = next((d.name for d in leagues.dated if now < d.start), None)
    target = running or upcoming
    chosen = settings.league
    problem = league_problem(chosen or running, now, leagues, site)
    if target and chosen != target:
        todo.append(f"Settings → League: pick {target} (or its hardcore league) before the first "
                    f"map; now: {chosen or 'No league chosen'}."
                    + (f" ({problem})" if problem and running else ""))
    elif problem:
        todo.append(f"Settings → League: {problem}")
    if site is not None and target:
        ours = set(leagues.names())
        hardcore = [n for n in site.names if n.startswith("HC ") and n not in ours
                    and target in n]
        if hardcore:
            todo.append(f"Tell Claude: the trade site calls the hardcore league "
                        f"{', '.join(hardcore)} (data/leagues.json has another name).")
    try:
        seen = unknown_areas(live)
    except (OSError, ValueError, KeyError):
        seen = []
    todo.append(f"After a few maps: Settings → Diagnostics → Unknown areas → Copy, and send "
                f"Claude the list ({len(seen)} so far)." if seen else
                "After a few maps: Settings → Diagnostics → Unknown areas; if any are listed, "
                "Copy and send Claude the list.")
    try:
        from windhover.pob.engine import check_pob_folder, outdated_warning
        folder = settings.resolve_pob_folder()
        if folder is not None and not check_pob_folder(folder):
            warning = outdated_warning(folder)
            if warning:
                todo.append("Open Path of Building and let it update (Windhover runs it with "
                            f"its updater off): {warning}")
    except Exception:   # noqa: BLE001  (only a hint; never stops the summary)
        pass
    version = env.regex_version
    if "data/regex_own" in swapped:
        todo.append("Tell Claude: data/regex_own changed (git status shows it) and needs a "
                    "commit; `git restore data/regex_own` goes back.")
    elif version and not version.startswith("1"):
        todo.append(f"RePoE-fork still exports {version}: run `--only regex` again in a few days, "
                    "when it names a 1.0 version.")
    todo.append("In a few days: Settings → Game data → Update item names again (the wiki and "
                "RePoE lag behind new items).")
    return todo


# ---- the steps ----

def _trade_urls() -> list[str]:
    from windhover.pricing.trade import TradeConfig
    config = TradeConfig.from_file()
    return [config.host + config.data_paths[kind] for kind in KINDS]


def step_trade(env: Env, stage: Layout) -> list[str]:
    from windhover.pricing.ratelimit import LimiterStateFile
    from windhover.pricing.ratelog import RateLimitLog
    from windhover.pricing.trade import TradeClient, TradeConfig, new_limiter
    from windhover.pricing.trade_data import download
    live = env.live
    lines = [f"GET {url}  {size_text(_file_size(live.trade / (kind + '.json')))}"
             for url, kind in zip(_trade_urls(), KINDS)]
    env.confirm("Trade lists (www.pathofexile.com, at the trade site's rate limit)", lines)
    if live.trade.is_dir():   # so the download compares with the lists in place now
        shutil.copytree(live.trade, stage.trade)
    config = TradeConfig.from_file()
    limiter = new_limiter(config, env.monotonic)
    LimiterStateFile(live.userdata / "trade_rate_state.json", env.clock).attach(limiter)
    client = TradeClient(env.trade(), env.user_agent, config=config, limiter=limiter,
                         clock=env.monotonic, sleep=env.sleep,
                         log=RateLimitLog(live.userdata / "trade_rate_limits.log"))
    result = download(client, stage.trade,
                      our_leagues=Leagues.from_file(live.data / "leagues.json").names(),
                      report=lambda _f, text: env.out(f"  {text}"),
                      now=lambda: datetime.fromtimestamp(env.clock(), timezone.utc))
    if result.error:
        raise Problem(result.error)
    checked = check_trade(stage.trade, live.trade, env.config, env.now(),
                          Leagues.from_file(live.data / "leagues.json"))
    _report(env, "Trade lists", checked)
    return TARGETS["trade"]


def regex_index_version(html: bytes) -> str:
    """The export's version from its index page's title ('… version 0.5.5.10 …')."""
    title = re.search(rb"<title>([^<]*)</title>", html)
    found = re.search(r"version ([\w.]+)", title.group(1).decode("utf-8", "replace")) \
        if title else None
    return found.group(1) if found else "unknown"


def _regex_repoe() -> dict:
    from windhover.regex_builder import generator as G
    return G.load_config()["repoe"]


def step_regex(env: Env, stage: Layout) -> list[str]:
    live, repoe = env.live, _regex_repoe()
    base = repoe["base_url"]
    try:
        current = read_json(live.regex / "source.json").get("repoe_version", "unknown")
    except Problem:
        current = "unknown"
    env.confirm("Regex data, first the export's version (repoe-fork.github.io)",
                [f"GET {base}  {size_text(env.config['sizes']['repoe_index'])}"])
    response = env.get(base)
    version = env.regex_version = regex_index_version(response.body)
    env.out(f"  RePoE-fork exports version {version}; our regex data is from {current}.")
    targets: list[str] = []
    if version == current and version != "unknown":
        env.out("  Same version: the regex data stays as it is (checked below with the trade "
                "lists of this run).")
        env.summary.append(f"Regex data: unchanged (RePoE-fork still exports {version}).")
    else:
        files = repoe["files"]
        env.confirm("Regex data, the export (one request every 2 s)",
                    [f"GET {base}{name}  "
                     f"{size_text(_file_size(live.raw / name) or env.config['sizes'].get(name))}"
                     for name in files])
        stage.raw.mkdir(parents=True, exist_ok=True)
        info = {"from": base, "downloaded": env.now().date().isoformat(),
                "repoe_version": version, "files": {}}
        for name in files:
            body = env.get(base + name)
            (stage.raw / name).write_bytes(body.body)
            info["files"][name] = {"bytes": len(body.body),
                                   "last_modified": body.header("Last-Modified") or ""}
            env.out(f"  {name}: {len(body.body):,} bytes")
        (stage.raw / "SOURCE.json").write_text(json.dumps(info, indent=1) + "\n",
                                               encoding="utf-8")
        env.out("  Building the regex data (about 1.5 min)…")
        trade_dir = stage.trade if stage.trade.is_dir() else live.trade
        try:
            env.build(stage.raw, trade_dir, stage.regex, env.out)
        except Exception as exc:   # noqa: BLE001  (any build error stops the run)
            raise Problem(f"building the regex data failed: {exc!r}") from exc
        _report(env, "Regex data", check_regex(stage.regex, live.regex, env.config))
        targets = TARGETS["regex"]
    env.out("  Running the regex tests in a copy of the project (a few minutes)…")
    prepare_copy(stage, live)
    passed, output = env.tests(stage.root, env.config["regex_tests"],
                               expect_src=stage.root / "src")
    if not passed:
        tail = "\n".join(output.splitlines()[-25:])
        raise Problem("the regex tests fail with the new data:\n" + tail)
    env.out(f"  Regex tests passed: {_ran(output)}")
    return targets


def step_names(env: Env, stage: Layout) -> list[str]:
    from windhover.config.paths import DATA_DIR
    from windhover.pricing.exchange_ids import ExchangeIds
    from windhover.pricing.item_pictures import ItemPictures
    from windhover.pricing.names_update import (
        KEEP_DAYS, REPOE_UNIQUES_URL, REPOE_URL, WIKI_API, NameUpdate, UpdateCancelled,
        load_names_file, names_file_in_use, recent_hours, write_names_file)
    from windhover.pricing.prices import PricingConfig
    live, sizes = env.live, env.config["sizes"]
    cx_url = PricingConfig.from_file(names_path=DATA_DIR / "currency_names.json").cx_url
    known_hours = set()
    if live.hours.is_file():
        try:
            saved = read_json(live.hours).get("hours", {})
            known_hours = {int(h) for h in saved if int(h) >= env.clock() - KEEP_DAYS * 86400}
        except (Problem, AttributeError, ValueError):
            pass
    todo = [h for h in recent_hours(env.clock()) if h not in known_hours]
    lines = [f"GET {cx_url.rstrip('/')}/<hour> for {len(todo)} exchange hour(s) not seen yet "
             f"({size_text(sizes['exchange_hour'])} each)",
             f"GET {WIKI_API}?action=cargoquery…  only for ids without a name, 40 per request "
             f"({size_text(sizes['wiki_batch'])} each)",
             f"GET {REPOE_URL}  {size_text(sizes['repoe_base_items'])}",
             f"GET {REPOE_UNIQUES_URL}  {size_text(sizes['repoe_uniques'])}"]
    env.confirm("Item names (one request every 2 s per host)", lines)
    if live.hours.is_file():
        stage.hours.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(live.hours, stage.hours)
    in_use = names_file_in_use(live.data / "currency_names.json", live.names)
    static = (stage.trade if stage.trade.is_dir() else live.trade) / "static.json"
    update = NameUpdate(env.community(), env.user_agent, cx_url=cx_url,
                        current=load_names_file(in_use), static_path=static,
                        rules=ExchangeIds.from_file(), hours_path=stage.hours,
                        clock=env.clock, sleep=env.sleep, monotonic=env.monotonic)
    last = [""]

    def report(_fraction, text):
        if text != last[0]:
            last[0] = text
            env.out(f"  {text}")
    try:
        result = update.run(report)
    except (UpdateCancelled, OSError) as exc:
        raise Problem(f"the names update stopped: {exc}") from exc
    if result.problems:
        raise Problem("the names update had problems: " + " ".join(result.problems))
    write_names_file(stage.names, result.data)
    if live.pictures.is_file():
        shutil.copy2(live.pictures, stage.pictures)
    pictures = ItemPictures(stage.pictures)
    if result.pictures:
        pictures.merge(result.pictures, result.data.get("updated", ""))
    pictures.save()
    checked = check_names(stage.names, stage.pictures, in_use, live.pictures, env.config)
    _report(env, "Item names", checked)
    return [t for t in TARGETS["names"] if (stage.root / t).exists()]


STEP_RUN = {"trade": step_trade, "regex": step_regex, "names": step_names}


def _ran(output: str) -> str:
    """unittest's "Ran N tests in Xs" line."""
    return next((line for line in output.splitlines() if line.startswith("Ran ")), "OK")


def _file_size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _report(env: Env, title: str, checked: Checked) -> None:
    for line in checked.notes:
        env.out(f"  {line}")
    env.summary.extend(checked.changes)
    if checked.problems:
        raise Problem(f"{title}: " + "; ".join(checked.problems))
    env.out(f"  {title}: checks passed.")


# ---- the three modes ----

def dry_run(env: Env, steps: list[str]) -> int:
    live, sizes, out = env.live, env.config["sizes"], env.out
    out("Launch refresh, DRY RUN: nothing is sent and nothing is written.")
    out(f"Project: {live.root}")
    try:
        agent = env.user_agent()
    except Exception as exc:   # noqa: BLE001  (no contact: say so)
        agent = f"(none: {exc})"
    out(f"User-Agent for GGG: {agent}; the other sites get the project's page as the contact")
    out("Before the steps:")
    out("  - checks that Windhover isn't running and holds its lock (userdata/app.lock) to the end;")
    out("  - backs up userdata/, data/ and data_raw/ (if there) into "
        "backups/launch-refresh-<time>/, each database through SQLite's backup with "
        "PRAGMA integrity_check;")
    out("  - every step writes into userdata/launch_refresh/stage-<time>/ only.")
    n = 0
    for step in steps:
        n += 1
        out(f"{n}. {TITLES[step]} (asks y/N before its first request):")
        if step == "trade":
            out("   through the app's trade rate limiter and its saved state "
                "(userdata/trade_rate_state.json); no retries:")
            for url, kind in zip(_trade_urls(), KINDS):
                out(f"     GET {url}  {size_text(_file_size(live.trade / (kind + '.json')))}")
            out("   checks: every list parses, none shrinks by more than "
                f"{env.config['shrink_tolerance']:.0%} (leagues may), known names, the league "
                "running now (data/leagues.json) is on the site's list.")
        elif step == "regex":
            repoe = _regex_repoe()
            try:
                current = read_json(live.regex / "source.json").get("repoe_version", "unknown")
            except Problem:
                current = "unknown"
            out(f"     GET {repoe['base_url']}  {size_text(sizes['repoe_index'])}  (its version; "
                f"ours is {current})")
            out("   only if it names another version (one request every 2 s, asks again):")
            for name in repoe["files"]:
                size = _file_size(live.raw / name) or sizes.get(name)
                out(f"     GET {repoe['base_url']}{name}  {size_text(size)}")
            out("   then builds data/regex_own/ (about 1.5 min) and checks it: counts, known "
                "classes and bases, at most "
                f"{env.config['max_partial']} mods without a unique regex; then the regex tests "
                "in a copy of the project: " + ", ".join(env.config["regex_tests"]) + ".")
        else:
            from windhover.pricing.names_update import REPOE_UNIQUES_URL, REPOE_URL, WIKI_API
            from windhover.pricing.prices import PricingConfig
            cx = PricingConfig.from_file().cx_url.rstrip("/")
            out("   one request every 2 s per host, no retries:")
            out(f"     GET {cx}/<hour>  the exchange hours of the last 7 days not seen yet "
                f"(one every 6 h, at most 28; {size_text(sizes['exchange_hour'])} each)")
            out(f"     GET {WIKI_API}?action=cargoquery…  only for ids without a name "
                f"(40 per request)")
            out(f"     GET {REPOE_URL}  {size_text(sizes['repoe_base_items'])}")
            out(f"     GET {REPOE_UNIQUES_URL}  {size_text(sizes['repoe_uniques'])}")
            out("   checks: names parse, known names, no shrinking; picture paths.")
    targets = [t for s in steps for t in TARGETS[s]]
    out(f"{n + 1}. Only when every step passed: swaps in {', '.join(targets)} "
        "(each renamed aside, the new one renamed in; any error puts all back).")
    out(f"{n + 2}. Prints what changed and what is left to do by hand.")
    out("Nothing was sent or written.")
    return 0


def check(env: Env, steps: list[str]) -> int:
    """The checks on the data in place now; no network, no writes."""
    live, out = env.live, env.out
    out("Launch refresh, CHECK of the data in place now (nothing is sent or written).")
    leagues = Leagues.from_file(live.data / "leagues.json")
    results: list[tuple[str, Checked]] = []
    if "trade" in steps:
        results.append(("Trade lists", check_trade(live.trade, None, env.config, env.now(),
                                                    leagues)))
    if "names" in steps:
        from windhover.pricing.names_update import names_file_in_use
        results.append(("Item names", check_names(
            names_file_in_use(live.data / "currency_names.json", live.names), live.pictures,
            None, None, env.config)))
    if "regex" in steps:
        checked = check_regex(live.regex, None, env.config)
        out("Regex tests on the project as it is (a few minutes)…")
        passed, output = env.tests(live.root, env.config["regex_tests"])
        if not passed:
            checked.problems.append("the regex tests fail:\n" + "\n".join(
                output.splitlines()[-25:]))
        else:
            checked.notes.append("Regex tests passed: " + _ran(output))
        results.append(("Regex data", checked))
    results.append(("Areas", check_areas(live)))
    failed = 0
    for title, checked in results:
        out(f"{title}: {'PROBLEM' if checked.problems else 'ok'}")
        for line in checked.notes:
            out(f"  {line}")
        for line in checked.problems:
            failed += 1
            out(f"  PROBLEM: {line}")
    out("Left to do by hand:")
    for line in by_hand(env, live.trade, []):
        out(f"  - {line}")
    out(f"{failed} problem(s)." if failed else "All checks passed.")
    return 1 if failed else 0


def refresh(env: Env, steps: list[str]) -> int:
    live, out = env.live, env.out
    try:
        env.user_agent()
    except Exception as exc:   # noqa: BLE001
        out(f"{exc} Nothing was changed.")
        return 2
    lock = env.lock(live.userdata / "app.lock")
    if lock is None:
        out("Windhover is running: quit it (tray icon → Quit) and run this again. "
            "Nothing was changed.")
        return 2
    stamp = env.now().strftime("%Y-%m-%d-%H%M%S")
    stage = Layout(live.work / f"stage-{stamp}")
    swapped: list[str] = []
    leftovers: list[str] = []
    try:
        for old in sorted(live.work.glob("stage-*")) if live.work.is_dir() else ():
            shutil.rmtree(old, ignore_errors=True)
            out(f"Removed the staging folder of an earlier run: {old.name}")
        out("Backing up first…")
        backup(live, live.backups / f"launch-refresh-{stamp}", out)
        stage.root.mkdir(parents=True)
        targets: list[str] = []
        for step in steps:
            out(f"\n== {TITLES[step]} ==")
            targets += STEP_RUN[step](env, stage)
        if targets:
            out("\nEvery check passed: swapping in " + ", ".join(targets) + "…")
            swapped = swap(stage.root, live.root, targets, leftovers=leftovers)
            out("Swapped in.")
            for line in leftovers:
                out(f"  An old copy couldn't be removed: {line}. The new data is in place; "
                    "delete it by hand before the next run.")
        else:
            out("\nEvery check passed; nothing new to swap in.")
    except Declined as exc:
        out(f"\nStopped: you answered no for {exc}. Nothing was changed (the backup is kept). "
            "--only leaves steps out.")
        return 2
    except Problem as exc:
        if exc.changed:
            out(f"\nSTOPPED: {exc}\nSome files were NOT put back: restore the ones named from "
                f"the backup in backups/. The staged files are in {stage.root}. "
                "Tell Claude what it printed.")
        else:
            out(f"\nSTOPPED: {exc}\nNothing was changed. The staged files are in {stage.root} "
                "for a look; the backup is in backups/. " + _advice(steps))
        return 1
    except KeyboardInterrupt:
        # review L-1 (v0.76.5): before the swap nothing is written outside the staging
        # folder and backups/, and the swap puts everything back by itself
        out(f"\nSTOPPED by Ctrl+C.\nNothing was changed. The staged files are in {stage.root}; "
            "the backup is in backups/.")
        return 1
    except Exception as exc:   # noqa: BLE001  (review L-1: the closing line, never a traceback)
        last = (str(exc).strip().splitlines() or [""])[-1]
        out(f"\nSTOPPED by an unexpected error: {type(exc).__name__}: {last}\nNothing was "
            f"changed. The staged files are in {stage.root}; the backup is in backups/. "
            "Tell Claude what it printed.")
        return 1
    finally:
        lock.unlock()
    shutil.rmtree(stage.root, ignore_errors=True)
    out("\nWhat changed:")
    for line in env.summary or ["nothing"]:
        out(f"  {line}")
    out("Left to do by hand:")
    for line in by_hand(env, live.trade, swapped):
        out(f"  - {line}")
    return 0


def _advice(steps: list[str]) -> str:
    others = [s for s in steps if s != "regex"]
    if "regex" in steps and others:
        return (f"If the regex step was the problem, `--only {','.join(others)}` refreshes the "
                "rest and leaves the regex data as it is; tell Claude what it printed.")
    return "Tell Claude what it printed."


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true",
                      help="show the plan and its sources; send and write nothing")
    mode.add_argument("--check", action="store_true",
                      help="only the checks, on the data in place now")
    parser.add_argument("--only", default=",".join(STEPS),
                        help=f"comma-separated steps, from {', '.join(STEPS)}")
    args = parser.parse_args(argv)
    chosen = [s.strip() for s in args.only.split(",") if s.strip()]
    wrong = [s for s in chosen if s not in STEPS]
    if wrong or not chosen:
        parser.error(f"--only takes {', '.join(STEPS)}; not {', '.join(wrong) or 'nothing'}")
    args.steps = [s for s in STEPS if s in chosen]
    return args


def main(argv=None, env: Env | None = None) -> int:
    args = parse_args(argv)
    for stream in (sys.stdout, sys.stderr):   # a piped console may lack "→": never crash on it
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    env = env or Env(Layout(ROOT), load_config())
    env.out(f"{APP_NAME} {APP_VERSION} launch refresh · steps: {', '.join(args.steps)}")
    if args.dry_run:
        return dry_run(env, args.steps)
    if args.check:
        return check(env, args.steps)
    return refresh(env, args.steps)


if __name__ == "__main__":
    sys.exit(main())
