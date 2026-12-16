"""The browser extension as it is shipped (1.0.1.13, docs/browser-extension.md "Shipping").

The repository's extension/ is copied with its manifest's "version" set to the app's
APP_VERSION, so the extension a player loads always carries the version of the app it came
with (the app compares it with the version the running extension reports: "Press Reload").
Used by the build (packaging/windhover.spec: <program folder>\\_internal\\extension;
tools/build_installer.bat: <program folder>\\browser-extension) and by the release
(tools/release.py: Windhover-extension-<version>.zip, a release asset). Stdlib only.

    python tools/extension_package.py folder <target folder> [--version <v>]
    python tools/extension_package.py zip <target .zip> [--version <v>]
"""
import argparse
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "extension"
VERSION_RE = re.compile(r"\d{1,5}(\.\d{1,5}){0,3}")
"""Chrome's manifest version: one to four numbers, each at most 65535."""


def app_version() -> str:
    sys.path.insert(0, str(ROOT / "src"))
    from windhover import APP_VERSION
    return APP_VERSION


def check_version(version: str) -> str:
    if not VERSION_RE.fullmatch(version) or any(int(n) > 65535 for n in version.split(".")):
        raise ValueError(f"not a version Chrome takes: {version!r}")
    return version


def files(source: Path = SOURCE) -> list[Path]:
    """The extension's files, relative to its folder, in a fixed order."""
    return sorted(p.relative_to(source) for p in source.rglob("*") if p.is_file())


def stamped_manifest(source: Path, version: str) -> bytes:
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    manifest["version"] = check_version(version)
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def make_folder(target: Path, version: str | None = None, source: Path = SOURCE) -> Path:
    """`target` becomes exactly the extension with the version stamped (an older copy there
    is replaced whole, so no stale file stays)."""
    version = check_version(version or app_version())
    if target.exists():
        shutil.rmtree(target)
    for rel in files(source):
        out = target / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if rel.as_posix() == "manifest.json":
            out.write_bytes(stamped_manifest(source, version))
        else:
            shutil.copyfile(source / rel, out)
    return target


def make_zip(target: Path, version: str | None = None, source: Path = SOURCE) -> Path:
    """The release asset: the extension's files at the zip's top level (unpack it into a
    folder of its own and pick that folder in Load unpacked)."""
    version = check_version(version or app_version())
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files(source):
            info = zipfile.ZipInfo(rel.as_posix(), date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            data = (stamped_manifest(source, version) if rel.as_posix() == "manifest.json"
                    else (source / rel).read_bytes())
            z.writestr(info, data)
    return target


def zip_name(version: str) -> str:
    """<APP_NAME>-extension-<version>.zip (the release asset's name)."""
    sys.path.insert(0, str(ROOT / "src"))
    from windhover import APP_NAME
    return f"{APP_NAME}-extension-{version}.zip"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("folder", "zip"))
    parser.add_argument("target")
    parser.add_argument("--version")
    args = parser.parse_args(argv)
    target = Path(args.target)
    made = (make_folder if args.what == "folder" else make_zip)(target, args.version)
    print(f"Browser extension {args.version or app_version()}: {made}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
