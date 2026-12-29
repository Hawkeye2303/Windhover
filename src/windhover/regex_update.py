"""Settings → Game data → "Update regex data": the player's own regex data, made on their own PC
(docs/regex.md "The player's own regex data"). Only on that click, on a worker thread
(ui/update_job.py); no Qt here.

1. Downloads RePoE-fork's index page (for the export's version) and its three files, one request
   every 2 s, no retries, the project's page as the contact (pricing/names_update.py builds the
   transport). An export no newer than the data there is ends it after the first file.
2. A helper process builds and checks the files (regex_builder/worker.py), with the same code as
   tools/build_regex_data.py.
3. The new files take the old ones' place in one step (regex_data.RegexData.put_in_place). Until
   then nothing the readers use is touched: after an error, a cancel or a crash it is as before.

Everything happens in <userdata>/regex_data/; the downloaded files are deleted at the end, or by
the next update when this one was cut off.
"""
import json
import os
import queue
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import system
from .config.paths import FROZEN
from .pricing.http import HttpError, project_agent
from .pricing.names_update import PACE, UpdateCancelled, UpdateError
from .pricing.ratelimit import RateLimited, RateLimiter, parse_limit_text
from .regex_builder import generator as G
from .regex_builder import make_data
from .regex_data import RegexData, RegexSet, rank

MAX_BYTES = 60_000_000
"""One file of the export (the largest had 9.6 MB in December 2026)."""
MAX_WAIT = 8.0
DOWNLOADED = 0.1
"""The bar's part for the downloads."""
LOOK_S = 0.25
"""How often a cancel is looked for while the helper works."""

Report = Callable[[float, str], None]


def limiter() -> RateLimiter:
    """One for the app's run, so a wait the site asks for also holds the next click."""
    return RateLimiter({"repoe": parse_limit_text(PACE)})


def worker_command(args: list[str]) -> list[str]:
    from .launcher import REGEX_BUILD, helper_command
    return helper_command(REGEX_BUILD, args, windowless=False)   # it needs its pipes


@dataclass(frozen=True)
class Result:
    made: RegexSet | None
    """None: there is nothing newer."""


class RegexDataUpdate:
    def __init__(self, data: RegexData, transport, pace: RateLimiter, *,
                 trade_dir: Path | None = None, copies: Path | None = None,
                 command: Callable[[list[str]], list[str]] = worker_command,
                 sleep: Callable[[float], None] = time.sleep):
        """trade_dir: the downloaded trade lists; copies: the player's own item copies (both
        may not be there)."""
        self.data, self.transport, self.pace = data, transport, pace
        self.trade_dir, self.copies = trade_dir, copies
        self.command, self.sleep = command, sleep
        self.config = G.load_config()["repoe"]
        self.building = False
        """The downloads are over."""

    def run(self, report: Report, cancelled: Callable[[], bool]) -> Result:
        for left in self.data.leftovers():
            self._remove(left)
        work = self.data.own / "work"
        raw, made = work / "raw", work / "made"
        try:
            raw.mkdir(parents=True, exist_ok=True)
            if not self._download(raw, report, cancelled):
                return Result(None)
            self.building = True
            files = self._build(raw, made, report, cancelled)
            self._stop_if(cancelled)
            return Result(self.data.put_in_place(made, uuid.uuid4().hex, files))
        except OSError as exc:
            raise UpdateError(f"a file couldn't be written: {exc}") from exc
        finally:
            self._remove(work)

    @staticmethod
    def _remove(path: Path) -> None:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _stop_if(cancelled: Callable[[], bool]) -> None:
        if cancelled():
            raise UpdateCancelled()

    # ---- the downloads ----

    def _turn(self, cancelled: Callable[[], bool]) -> None:
        def sleep(seconds: float) -> None:
            while seconds > 0:
                self._stop_if(cancelled)
                self.sleep(min(seconds, LOOK_S))
                seconds -= LOOK_S
        self._stop_if(cancelled)
        try:
            self.pace.acquire("repoe", MAX_WAIT, sleep=sleep)
        except RateLimited as exc:
            raise HttpError(f"RePoE-fork: {exc}") from exc
        self._stop_if(cancelled)

    def _answered(self, response) -> None:
        self.pace.update("repoe", response.status, response.headers)
        if response.status != 200:
            raise HttpError(f"RePoE-fork answered with an error (HTTP {response.status})")

    def _download(self, raw: Path, report: Report, cancelled: Callable[[], bool]) -> bool:
        """False: the export isn't newer than the data there is."""
        base, names = self.config["base_url"], self.config["files"]
        headers = {"User-Agent": project_agent()}
        report(0.0, "Asking for the newest version…")
        self._turn(cancelled)
        index = self.transport.send("GET", base, headers, None)
        self._answered(index)
        version, files = make_data.index_version(index.body), {}
        for n, name in enumerate(names):
            step = DOWNLOADED / len(names)

            def progress(done: int, total: int, n=n, step=step) -> None:
                share = min(1.0, done / total) if total else 0.0
                report(step * (n + share), f"Downloading file {n + 1} of {len(names)}…")
            self._turn(cancelled)
            progress(0, 0)
            try:
                response = self.transport.download(base + name, headers, raw / name, MAX_BYTES,
                                                   progress, cancelled)
            except HttpError:
                self._stop_if(cancelled)
                raise
            self._answered(response)
            size = (raw / name).stat().st_size
            whole = response.header("Content-Length")
            if not size or (whole or "").isdigit() and int(whole) != size:
                raise HttpError("the download was cut off")
            files[name] = {"bytes": size, "last_modified": response.header("Last-Modified") or ""}
            if n == 0 and not self._newer(files[name]["last_modified"]):
                return False
        make_data.write_source_info(raw, base, date.today().isoformat(), version, files)
        return True

    def _newer(self, last_modified: str) -> bool:
        have = self.data.newest()
        return have is None or rank({"repoe_last_modified": last_modified,
                                     "generator_version": G.GENERATOR_VERSION}) > rank(have.source)

    # ---- the building ----

    def _build(self, raw: Path, made: Path, report: Report,
               cancelled: Callable[[], bool]) -> dict[str, str]:
        """The new files' names and checksums, once the helper has written and checked them."""
        args = ["--raw", str(raw), "--out", str(made), "--parent", str(os.getpid())]
        for option, folder in (("--trade", self.trade_dir), ("--copies", self.copies)):
            if folder is not None:
                args += [option, str(folder)]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        if not FROZEN:
            env["PYTHONPATH"] = (str(Path(__file__).resolve().parents[1]) + os.pathsep
                                 + env.get("PYTHONPATH", ""))
        self._stop_if(cancelled)
        report(DOWNLOADED, "Building…")
        helper = system.processes.start_quietly(
            self.command(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env=env, close_fds=True)
        job = system.processes.KillOnCloseJob()   # it ends with the app, also after a crash
        job.add(helper)
        said: queue.Queue = queue.Queue()

        def listen() -> None:
            try:
                for line in helper.stdout:
                    said.put(line)
            except (OSError, ValueError):
                pass
            said.put(None)
        listener = threading.Thread(target=listen, name="regex-build", daemon=True)
        listener.start()
        try:
            while True:
                self._stop_if(cancelled)
                try:
                    line = said.get(timeout=LOOK_S)
                except queue.Empty:
                    continue
                if line is None:
                    raise UpdateError("the building stopped by itself")
                message = json.loads(line)
                if "error" in message:
                    raise UpdateError(message["error"])
                if "files" in message:
                    helper.wait(timeout=10)
                    return message["files"]
                if "total" in message:
                    done = message["done"] / max(1, message["total"])
                    report(DOWNLOADED + (0.98 - DOWNLOADED) * done, f"Building: {done:.0%}")
                else:
                    report(0.98, "Checking the new files…")
        except (ValueError, subprocess.TimeoutExpired) as exc:
            raise UpdateError("the building didn't end as it should") from exc
        finally:
            job.terminate()
            if helper.poll() is None:
                helper.kill()
            helper.wait()
            listener.join(timeout=2)
            for pipe in (helper.stdin, helper.stdout):
                pipe.close()
            job.close()
