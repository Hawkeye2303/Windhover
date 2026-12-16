"""The release key and a release's signed manifest (v0.75.0, docs/installer.md "Releasing").

    python tools/release.py keygen [--key <file>]
        Makes the Ed25519 release key once: the private key goes to <file> (default
        %USERPROFILE%\\.windhover-release\\release-key.txt, outside the repository; never
        overwritten) and the public key is printed, for updater.RELEASE_PUBLIC_KEY.

    python tools/release.py sign <installer> [--key <file>] [--repo <owner/name>]
                                [--target <commit>]
        Writes <name>-<version>-release.json (app, version, file, size, SHA-256) and its
        signature <...>.json.sig beside the installer, checks the signature with the public
        key built into the app, writes the browser extension's zip
        <name>-extension-<version>.zip beside them (1.0.1.13, tools/extension_package.py:
        the extension with the app's version, a release asset for players who load it in
        Chrome or Edge), writes <installer>.sha256 beside them (1.0.1.49: "<sha256>  <name>"
        and a newline, as sha256sum writes it and as the earlier releases' files are, for
        players who check by hand), and prints the commands that publish the release:
        since 1.0.2 a release of the public source repository (--repo, the app's
        UPDATE_REPOSITORY), its tag v<version> made on the exported public commit
        (--target, default its main), with all five files; for 1.0.2 only also the same five
        files in the old releases repository, where 1.0.0 to 1.0.1 look (ALSO_OLD_REPOSITORY).

The private key never leaves the file it is in: it is not printed, logged or copied.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import extension_package  # noqa: E402

from windhover import APP_NAME, APP_VERSION, ed25519, updater  # noqa: E402

ALSO_OLD_REPOSITORY = ("1.0.2",)
"""Versions also published in the old releases repository (the maintainer's decision of
2026-12-16): 1.0.2 only, so installs of 1.0.0 to 1.0.1, which look there, find it, update
and from then on look in the public repository."""
DEFAULT_REPO = updater.repository_slug(updater.DEFAULT_REPOSITORY)
"""Where a release is published: the app's UPDATE_REPOSITORY (since 1.0.2 the public source
repository)."""
DEFAULT_KEY = Path.home() / ".windhover-release" / "release-key.txt"
HEADER = "# Ed25519 release key of the app (private: keep secret, back it up offline)"


def read_key(path: Path) -> bytes:
    lines = [line.strip() for line in path.read_text(encoding="ascii").splitlines()
             if line.strip() and not line.startswith("#")]
    if len(lines) != 1 or not re.fullmatch(r"[0-9a-f]{64}", lines[0]):
        raise SystemExit(f"{path} doesn't hold one private key (64 hex characters)")
    return bytes.fromhex(lines[0])


def keygen(path: Path) -> int:
    if path.exists():
        print(f"{path} exists already: never overwritten. Its public key:")
        print(ed25519.public_key(read_key(path)).hex())
        return 1
    import secrets
    seed = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="ascii", newline="\n") as f:   # "x": never overwrite
        f.write(f"{HEADER}\n{seed.hex()}\n")
    print(f"Private key written to {path} (back it up; never commit or share it).")
    print("Public key for src/windhover/updater.py RELEASE_PUBLIC_KEY:")
    print(ed25519.public_key(seed).hex())
    return 0


def installer_version(name: str) -> str | None:
    """The version in an installer's file name (three or four parts: 1.0.0.Y fix releases
    since 1.0.0.1), or None when it isn't one."""
    m = re.fullmatch(rf"{re.escape(APP_NAME)}-(\d+\.\d+\.\d+(?:\.\d+)?)-setup\.exe", name)
    return m.group(1) if m else None


def sign(installer: Path, key: Path, repo: str, target: str = "main") -> int:
    version = installer_version(installer.name)
    if version is None:
        raise SystemExit(f"not an installer name: {installer.name}")
    if version != APP_VERSION:
        raise SystemExit(f"the installer is {version}, the source tree {APP_VERSION}")
    data = installer.read_bytes()
    manifest = updater.manifest_bytes(version, installer.name, len(data),
                                      hashlib.sha256(data).hexdigest())
    seed = read_key(key)
    if ed25519.public_key(seed) != bytes.fromhex(updater.RELEASE_PUBLIC_KEY):
        raise SystemExit("this key's public half isn't the one built into the app "
                         "(updater.RELEASE_PUBLIC_KEY): nothing signed")
    signature = ed25519.sign(seed, manifest)
    updater.check_manifest(manifest, signature.hex().encode() + b"\n", version)  # as the app does
    names = updater.asset_names(version)
    manifest_path = installer.with_name(names.manifest)
    signature_path = installer.with_name(names.signature)
    manifest_path.write_bytes(manifest)
    signature_path.write_text(signature.hex() + "\n", encoding="ascii")
    print(f"Signed: {manifest_path.name} and {signature_path.name} beside the installer.")
    print(f"SHA-256 of {installer.name}: {hashlib.sha256(data).hexdigest()} ({len(data):,} bytes)")
    extension = extension_zip(installer, version)
    print(f"Browser extension: {extension.name} (SHA-256 "
          f"{hashlib.sha256(extension.read_bytes()).hexdigest()})")
    checksum = sha256_file(installer, data)
    print(f"Checksum file: {checksum.name}")
    files = [installer, manifest_path, signature_path, extension, checksum]
    print("Publish (docs/installer.md \"Releasing\"):")
    for line in publish_lines(version, repo, files, target):
        print("  " + line)
    return 0


def publish_lines(version: str, repo: str, files: list[Path], target: str = "main") -> list[str]:
    """What to run, in order: the public repository's release (its tag v<version> on the
    exported public commit), and for a version in ALSO_OLD_REPOSITORY the same files in the
    old releases repository."""
    lines = [f"The public repository {repo} must already be public, with this version's "
             "exported commit pushed (a private repository's release reaches no one, and "
             "the app's check gets GitHub's 404).",
             publish_command(version, repo, files, target)]
    if version in ALSO_OLD_REPOSITORY:
        old = updater.repository_slug(updater.OLD_REPOSITORY)
        lines += [f"{version} only: the same five files in {old}, for 1.0.0 to 1.0.1, which "
                  "look there (then its README's note that downloads and updates moved):",
                  publish_command(version, old, files)]
    return lines


def extension_zip(installer: Path, version: str) -> Path:
    """The browser extension's zip beside the installer (1.0.1.13): a release asset."""
    return extension_package.make_zip(installer.with_name(extension_package.zip_name(version)),
                                      version)


def sha256_file(installer: Path, data: bytes | None = None) -> Path:
    """<installer>.sha256 beside the installer (1.0.1.49): "<sha256>  <name>" and a newline
    (two spaces, LF: sha256sum's format, as the files of 1.0.0 to 1.0.1 are). A release asset
    for players who check by hand; the app never reads it (it checks the signed manifest)."""
    data = installer.read_bytes() if data is None else data
    path = installer.with_name(installer.name + ".sha256")
    path.write_bytes(f"{hashlib.sha256(data).hexdigest()}  {installer.name}\n".encode("ascii"))
    return path


def publish_command(version: str, repo: str, files: list[Path], target: str | None = None) -> str:
    """The `gh release create` line with every asset: the installer, its manifest and
    signature (the app's update looks for exactly those names), the extension's zip and the
    installer's .sha256 file. `target`: the commit or branch the new tag v<version> is made
    on (the public repository's exported commit); None: the repository's default branch."""
    assets = " ".join(f'"{f}"' for f in files)
    at = f" --target {target}" if target else ""
    return (f'gh release create v{version} {assets} --repo {repo}{at} '
            f'--title "{APP_NAME} {version}" --notes-file <notes.md>')


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("keygen", "sign"))
    parser.add_argument("installer", nargs="?")
    parser.add_argument("--key", default=str(DEFAULT_KEY))
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--target", default="main",
                        help="the public repository's exported commit for the tag v<version>")
    args = parser.parse_args(argv)
    if args.command == "keygen":
        return keygen(Path(args.key))
    if not args.installer:
        parser.error("sign needs the installer's path")
    return sign(Path(args.installer), Path(args.key), args.repo, args.target)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
