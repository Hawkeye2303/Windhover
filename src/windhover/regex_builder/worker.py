"""The helper that builds the player's own regex data (../regex_update.py starts it):
`python -m windhover.regex_builder.worker --raw <folder> --out <folder> --parent <pid> [--trade
<folder>] [--copies <folder>]`, in the installed app `<APP_NAME>.exe --build-regex-data …`.

A process of its own because the building keeps one processor core busy for minutes, and Python
would share it with the app's windows. Below-normal priority; one process. It reads and writes
files only: no network, no Qt, never the game, the clipboard or input.

It tells the app one JSON object per line: {"done": n, "total": m}, {"step": "check"}, then
{"files": {name: sha256}} when the files are written and checked, or {"error": "…"}. It ends when
the app's process is gone, and when the app closes its input.
"""
import argparse
import hashlib
import json
import os
import sys
import threading
from pathlib import Path

from .. import regex_data, system
from . import engines, generator, make_data


def problem(folder: Path, minimum: dict) -> str:
    """Why these files can't be used, or "". Reads them as the app will: every builder loads
    them."""
    regex_data.DATA = regex_data.RegexData(folder, folder / "none")
    if regex_data.missing():
        return "a file is missing"
    try:
        counts = json.loads((folder / "source.json").read_text(encoding="utf-8"))["counts"]
        groups = json.loads((folder / "Basetypes.json").read_text(encoding="utf-8"))
        counts["base_types"] = sum(len(group["items"]) for group in groups)
        for kind in engines.KINDS:
            loaded = engines.module(kind).load()
            if not (loaded.classes if kind == "item" else loaded.mods):
                return f"no {kind} mods"
        if not counts["base_types"]:
            return "no base types"
    except Exception as exc:   # noqa: BLE001  (whatever is wrong with them, they aren't used)
        return f"they can't be read ({type(exc).__name__}: {exc})"
    few = [f"{counts.get(name, 0)} {name}" for name, least in minimum.items()
           if not name.startswith("_") and counts.get(name, 0) < least]
    return "too little in it: " + ", ".join(few) if few else ""


def _end_with_the_input() -> None:
    def wait() -> None:
        try:
            while os.read(0, 64):
                pass
        except OSError:
            pass
        os._exit(0)
    threading.Thread(target=wait, name="input-watch", daemon=True).start()


def run(args, say) -> int:
    last = -1

    def progress(done: int, total: int) -> None:
        nonlocal last
        percent = 100 * done // max(1, total)
        if percent != last:
            last = percent
            say(done=done, total=total)
    try:
        texts = make_data.build(args.raw, args.copies, args.trade, progress=progress)
        say(step="check")
        make_data.write(texts, args.out)
        wrong = problem(args.out, generator.load_config().get("least", {}))
        if wrong:
            say(error=f"the new files aren't right: {wrong}")
            return 1
        say(files={name: hashlib.sha256(text.encode("utf-8")).hexdigest()
                   for name, text in texts.items()})
        return 0
    except MemoryError:
        say(error="not enough memory")
    except OSError as exc:
        say(error=f"a file couldn't be read or written: {exc}")
    except Exception as exc:   # noqa: BLE001  (an export cut short or written differently)
        say(error=f"the downloaded files can't be used ({type(exc).__name__}: {exc})")
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trade", type=Path)
    parser.add_argument("--copies", type=Path)
    parser.add_argument("--parent", type=int, default=0)
    args = parser.parse_args(argv)
    system.processes.lower_priority()
    system.processes.exit_with_parent(args.parent)
    _end_with_the_input()
    os.environ["WINDHOVER_ENGINE_CACHE"] = "off"   # the check's pieces aren't the app's
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")

    def say(**message) -> None:
        out.write(json.dumps(message) + "\n")
        out.flush()
    code = run(args, say)
    out.close()
    os._exit(code)   # the input watch is still waiting


if __name__ == "__main__":
    main(sys.argv[1:])
