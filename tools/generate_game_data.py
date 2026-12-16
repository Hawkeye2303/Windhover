"""Make the game data a source copy may lack: data/regex_own/ and data/currency_names.json.

The development repository and the installer carry both; the public source copy leaves them
out (bulk game text, which belongs to Grinding Gear Games). This tool makes what is missing
from established community sources, and does nothing at all when both are there, so a build
from a checkout that has them is unchanged (1.0.1.46, docs/game-data.md "Generate game data"):

- data/regex_own/: tools/build_regex_data.py --download, then its build: RePoE-fork's PoE2
  export (repoe-fork.github.io), one file every 2 s. The build takes a few minutes.
- data/currency_names.json: tools/update_currency_names.py --fetch-days 7: GGG's Currency
  Exchange hours (web.poecdn.com, one a second, 28 hours), then the community wiki
  (www.poe2wiki.net, its Cargo API, one request every 2 s) and RePoE-fork's base items.

It lists the hosts and asks before any download (--yes skips the question). Every request
carries an honest User-Agent with your contact (--contact, or the WINDHOVER_CONTACT
environment variable; asked for when neither is given): your own, for example your GitHub
profile or an e-mail address.

    python tools/generate_game_data.py            make what is missing
    python tools/generate_game_data.py --check    only say what is missing (exit 1 if anything)

tools/build_installer.bat runs it before PyInstaller.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

REGEX_FILES = ("Basetypes.json", "Item.json", "Relic.json", "Tablet.json", "Waystone.json",
               "lines.json", "source.json")
"""What tools/build_regex_data.py writes into data/regex_own/ (tests/test_generate_game_data.py
compares it with the folder when the folder is there)."""
NAMES_FILE = Path("data") / "currency_names.json"
REGEX_DIR = Path("data") / "regex_own"
CONTACT_ENV = "WINDHOVER_CONTACT"

PARTS = {
    "regex": ("data/regex_own/ (the regex builders' data)",
              ["repoe-fork.github.io: RePoE-fork's PoE2 export, one file every 2 s"]),
    "names": ("data/currency_names.json (Currency Exchange item names)",
              ["web.poecdn.com: GGG's Currency Exchange hours, one a second (28 hours)",
               "www.poe2wiki.net: the community wiki's Cargo API, one request every 2 s",
               "repoe-fork.github.io: RePoE-fork's PoE2 base items, one file"]),
}


def missing(root: Path = ROOT) -> list[str]:
    """The parts to make: "regex" and/or "names", in that order; [] when both are there."""
    parts = []
    if not all((root / REGEX_DIR / name).is_file() for name in REGEX_FILES):
        parts.append("regex")
    if not (root / NAMES_FILE).is_file():
        parts.append("names")
    return parts


def commands(parts: list[str], contact: str, raw_complete: bool,
             python: str = sys.executable) -> list[list[str]]:
    """The tool runs for the missing parts. The regex export is downloaded only when
    data_raw/ doesn't hold it already."""
    tools = ROOT / "tools"
    runs = []
    if "regex" in parts:
        run = [python, str(tools / "build_regex_data.py")]
        if not raw_complete:
            run += ["--download", "--yes", "--contact", contact]
        runs.append(run)
    if "names" in parts:
        runs.append([python, str(tools / "update_currency_names.py"), "--fetch-days", "7",
                     "--contact", contact])
    return runs


def raw_export_complete() -> bool:
    from windhover.regex_builder import generator as G
    raw = ROOT / "data_raw" / "repoe-poe2"
    return all((raw / name).is_file() for name in G.RAW_FILES)


def valid_contact(contact: str) -> str:
    """The contact as the User-Agent carries it; ValueError when it can't be sent."""
    from windhover.pricing.http import ContactMissing, user_agent
    try:
        user_agent(contact)
    except ContactMissing:
        raise ValueError("a contact is needed (your GitHub profile or an e-mail address)")
    return " ".join(contact.split())


def ask(question: str) -> str:
    try:
        return input(question).strip()
    except EOFError:   # no console (a pipe): nothing is downloaded
        return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="only say what is missing")
    parser.add_argument("--yes", action="store_true", help="don't ask before downloading")
    parser.add_argument("--contact", default=os.environ.get(CONTACT_ENV, ""),
                        help=f"contact for the User-Agent (default: ${CONTACT_ENV})")
    args = parser.parse_args(argv)

    parts = missing()
    if not parts:
        print("Game data: present (data/regex_own/, data/currency_names.json); nothing to do.")
        return 0
    print("Game data missing:")
    for part in parts:
        print("  ", PARTS[part][0])
    if args.check:
        print("Run tools/generate_game_data.py to make it (it asks before downloading).")
        return 1
    raw_complete = "regex" in parts and raw_export_complete()
    print("It is made from these hosts (honest User-Agent with your contact, no retries):")
    for part in parts:
        for host in PARTS[part][1]:
            if not (part == "regex" and raw_complete):
                print("  ", host)
    contact = args.contact
    if not contact and not args.yes:
        contact = ask("Your contact for the User-Agent (GitHub profile or e-mail): ")
    try:
        contact = valid_contact(contact)
    except ValueError as error:
        print(f"Nothing downloaded: {error}. Give --contact or set {CONTACT_ENV}.")
        return 1
    if not args.yes and ask("Download and make it now? [y/N] ").lower() != "y":
        print("Nothing downloaded.")
        return 1
    for run in commands(parts, contact, raw_complete):
        print(">", " ".join(Path(a).name if n < 2 else a for n, a in enumerate(run)))
        if subprocess.run(run, cwd=ROOT).returncode:
            print("Game data: stopped (see above).")
            return 1
    left = missing()
    if left:
        print("Game data: still missing:", ", ".join(PARTS[p][0] for p in left))
        return 1
    print("Game data: made.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
