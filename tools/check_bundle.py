"""Checks a built app folder (PyInstaller's dist/<APP_NAME>) before it goes into an installer
(v0.73.0, docs/installer.md). tools/build_installer.bat runs it; it fails the build when the
folder holds anything that must never be packed:

- the user's data: userdata, samples, data_raw, backups, a database, settings, logs;
- a virtual environment or a git folder;
- picture files other than our own logo (src/windhover/ui/assets): never GGG artwork,
  item icons or anything from the icon cache;
- data/ files that aren't the repository's data/, or test files other than the item copies
  and trade texts the regex builder reads;
- extension files that aren't the repository's extension/ (v1.0.0.5), and it fails when
  the extension isn't there at all or doesn't carry the app's version (1.0.1.13: two copies,
  <program folder>/browser-extension, the one Settings → Browser extension shows, and
  _internal/extension, kept for anyone who loaded it from there; both stamped by
  tools/extension_package.py).

    python tools/check_bundle.py <dist folder> [--repo <repository root>]
Prints the size and file count; exit code 1 with the reasons when something is wrong.
"""
import argparse
import json
import re
import sys
from pathlib import Path

FORBIDDEN_PARTS = {"userdata", "samples", "data_raw", "backups", ".venv", "venv", ".git",
                   ".build-tools", "icon_cache", "price_cache", "trade_fetch"}
FORBIDDEN_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".log", ".key"}
FORBIDDEN_NAMES = {"settings.json", "settings.full.json", "moved.json", "rename.json"}
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".dds", ".gif", ".bmp", ".ico", ".svg", ".tga"}
ALLOWED_PICTURES = ("_internal/windhover/ui/assets/", "_internal/extension/icons/",
                    "browser-extension/icons/")   # made from our logo (tools/logo)
EXTENSIONS = ("browser-extension/", "_internal/extension/")
EXTENSION_NEEDED = ("manifest.json", "background.js", "page.js", "buttons.js", "relay.js", "clean.js",
                    "popup.html", "popup.js")
ALLOWED_TESTS = ("_internal/tests/fixtures/items/", "_internal/tests/fixtures/regex/trade_texts.json")


def app_version(repo: Path) -> str:
    """APP_VERSION as the repository's source states it (read, not imported)."""
    text = (repo / "src" / "windhover" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^APP_VERSION = "([^"]+)"', text, re.M).group(1)


def problems(dist: Path, repo: Path) -> list[str]:
    found = []
    repo_data = {p.relative_to(repo / "data").as_posix()
                 for p in (repo / "data").rglob("*") if p.is_file()}
    repo_extension = {p.relative_to(repo / "extension").as_posix()
                      for p in (repo / "extension").rglob("*") if p.is_file()}
    version = app_version(repo)
    for folder in EXTENSIONS:
        for name in EXTENSION_NEEDED:
            if not (dist / folder / name).is_file():
                found.append(f"browser extension missing: {folder}{name}")
        manifest = dist / folder / "manifest.json"
        if manifest.is_file():
            try:
                shipped = json.loads(manifest.read_text(encoding="utf-8")).get("version")
            except ValueError:
                shipped = None
            if shipped != version:
                found.append(f"browser extension {folder} is version {shipped}, the app "
                             f"{version}")
    for path in sorted(dist.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(dist).as_posix()
        parts = {p.lower() for p in path.relative_to(dist).parts}
        if parts & FORBIDDEN_PARTS:
            found.append(f"user or build folder packed: {rel}")
        elif path.suffix.lower() in FORBIDDEN_SUFFIXES or path.name.lower() in FORBIDDEN_NAMES:
            found.append(f"user data packed: {rel}")
        elif path.suffix.lower() in PICTURES and not rel.startswith(ALLOWED_PICTURES):
            found.append(f"picture that isn't our logo: {rel}")
        elif rel.startswith("_internal/data/"):
            if rel[len("_internal/data/"):] not in repo_data:
                found.append(f"data file not in the repository's data/: {rel}")
        elif rel.startswith(EXTENSIONS):
            folder = next(f for f in EXTENSIONS if rel.startswith(f))
            if rel[len(folder):] not in repo_extension:
                found.append(f"extension file not in the repository's extension/: {rel}")
        elif rel.startswith("_internal/tests/") and not rel.startswith(ALLOWED_TESTS):
            found.append(f"test file packed: {rel}")
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("dist")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args(argv)
    dist, repo = Path(args.dist), Path(args.repo)
    if not dist.is_dir():
        print(f"no such folder: {dist}")
        return 1
    files = [p for p in dist.rglob("*") if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    print(f"{dist}: {len(files)} files, {size / 1e6:.1f} MB")
    found = problems(dist, repo)
    for line in found:
        print("NOT ALLOWED:", line)
    if found:
        print(f"{len(found)} file(s) must not be packed: build stopped.")
        return 1
    print("Bundle check passed: no user data, samples, raw data, environments or foreign pictures.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
