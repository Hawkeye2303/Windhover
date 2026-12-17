"""The app's own updates from its GitHub releases (v0.75.0; docs/installer.md "Updates").

When: only on About's "Check for updates", or once a day at start when About's "Check for
updates once a day at start" is on (on by default since 1.0.0). Nothing else in the
background, no timer.

Where: the latest release of UPDATE_REPOSITORY, since 1.0.2 the public source repository's
own releases (1.0.0 to 1.0.1 asked the releases repository, OLD_UPDATE_REPOSITORY).

What it sends: one GET to GitHub's releases API for the repository (the latest release),
with the app's honest User-Agent; nothing about the user, no token, no cookie. Only after
the user's click on "Download and install": the release's three files, each fetched once.

What it trusts: nothing GitHub says alone. A release is offered only with its signed
manifest "<APP_NAME>-<version>-release.json" (app, version, installer file name, size,
SHA-256) and its signature "<…>.json.sig", made with the release key whose public half is
RELEASE_PUBLIC_KEY below (tools/release.py makes and uses the private half, which never
enters the repository). The installer is run only when its size and SHA-256 equal the
manifest's, and the manifest's signature is valid for this public key. Then the app starts
the installer (/SILENT /UPDATE=1: it closes the app if needed, installs, starts the app
again) and quits.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

from . import APP_NAME, APP_VERSION, OLD_UPDATE_REPOSITORY, UPDATE_REPOSITORY, ed25519
from .pricing.http import UPDATE_HOSTS, HttpError, UrllibTransport, tool_token, user_agent

RELEASE_PUBLIC_KEY = "22bb58fe82e054ba66e24cb8ded799b8155d4750dee2b1aa5fb7d8d2cbd30483"
"""The release key's public half (Ed25519, hex), made by `tools/release.py keygen` on
2026-12-10; the private half is in the owner's %USERPROFILE%\\.windhover-release\\ (never in
the repository; docs/installer.md "The release key")."""
DEFAULT_REPOSITORY = UPDATE_REPOSITORY
OLD_REPOSITORY = OLD_UPDATE_REPOSITORY
"""1.0.0 to 1.0.1's repository: a saved setting naming it means the built-in one."""
API = "https://api.github.com/repos/{slug}/releases/latest"
TIMEOUT = 30.0
MAX_MANIFEST = 64 * 1024
MAX_SIGNATURE = 1024
MAX_INSTALLER = 512 * 1024 * 1024
MAX_NOTES = 20000
MAX_REDIRECTS = 3
PERIODIC_SECONDS = 600
"""1.0.4.5: while the app runs and "Check for updates every 10 minutes" is ticked, one check
of the latest release every 10 minutes (with the ETag: an unchanged answer is GitHub's
empty 304)."""
LIMIT_FALLBACK_SECONDS = 3600
"""A 403 or 429 that names no reset time and no Retry-After: no check before an hour."""
_ETAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e]{0,200}"')
"""An ETag as GitHub sends it (a quoted string, maybe weak); anything else is never sent."""
REDIRECTS = (301, 302, 303, 307, 308)
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?")
_SLUG = re.compile(r"(?:https?://)?(?:www\.)?(?:github\.com/)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)"
                   r"(?:\.git)?/?")


class UpdateError(Exception):
    """Something the user is told, in plain words (nothing was installed). retry_at: for a
    403/429, the time (epoch seconds) before which GitHub must not be asked again."""

    def __init__(self, message: str, retry_at: float | None = None):
        super().__init__(message)
        self.retry_at = retry_at


@dataclass(frozen=True)
class Answer:
    """One check's answer (1.0.4.5): the release (None when unchanged), the answer's ETag
    for the next check, and whether GitHub said "not modified" (304)."""
    release: "Release | None"
    etag: str = ""
    not_modified: bool = False


@dataclass(frozen=True)
class AssetNames:
    installer: str
    manifest: str
    signature: str


@dataclass(frozen=True)
class Release:
    version: str
    tag: str
    notes: str
    page: str
    installer_url: str
    manifest_url: str
    signature_url: str


def asset_names(version: str) -> AssetNames:
    base = f"{APP_NAME}-{version}"
    return AssetNames(f"{base}-setup.exe", f"{base}-release.json", f"{base}-release.json.sig")


def parse_version(text: str) -> tuple[int, ...] | None:
    """(1, 0, 1) from "v1.0.1"; a build between two releases has a fourth part (1.0.0.3,
    CLAUDE.md section 6), kept as it is written."""
    m = _VERSION.fullmatch(text.strip())
    return tuple(int(n) for n in m.groups() if n is not None) if m else None


def is_newer(version: str, current: str = APP_VERSION) -> bool:
    """1.0.1 is newer than 1.0.0.3, and 1.0.1 isn't newer than 1.0.1.0."""
    new, now = parse_version(version), parse_version(current)
    if not new or not now:
        return False
    return new + (0,) * (4 - len(new)) > now + (0,) * (4 - len(now))


def repository_slug(text: str) -> str:
    """'owner/name' from 'https://github.com/owner/name', 'github.com/owner/name' or
    'owner/name'. ValueError for anything else."""
    m = _SLUG.fullmatch(text.strip())
    if not m:
        raise ValueError(f"not a GitHub repository: {text!r}")
    return f"{m.group(1)}/{m.group(2)}"


def manifest_bytes(version: str, file: str, size: int, sha256: str) -> bytes:
    """The exact bytes that are signed (tools/release.py) and checked (check_manifest)."""
    return json.dumps({"app": APP_NAME, "version": version, "file": file, "size": size,
                       "sha256": sha256}, sort_keys=True, separators=(",", ":")).encode("utf-8")


def check_manifest(manifest: bytes, signature_text: bytes, version: str,
                   public_key: str | None = None) -> dict:
    """The manifest's content when its signature is valid and it describes `version`'s
    installer; UpdateError otherwise."""
    key = public_key or RELEASE_PUBLIC_KEY
    try:
        signature = bytes.fromhex(signature_text.decode("ascii").strip())
        public = bytes.fromhex(key)
    except (UnicodeDecodeError, ValueError):
        raise UpdateError("The release's signature can't be read: nothing installed.") from None
    if not ed25519.is_valid(public, manifest, signature):
        raise UpdateError("The release's signature isn't valid for this app's release key: "
                          "nothing installed.")
    try:
        info = json.loads(manifest.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise UpdateError("The release's manifest can't be read: nothing installed.") from None
    names = asset_names(version)
    if (not isinstance(info, dict) or info.get("app") != APP_NAME
            or info.get("version") != version or info.get("file") != names.installer
            or not isinstance(info.get("size"), int) or not 0 < info["size"] <= MAX_INSTALLER
            or not re.fullmatch(r"[0-9a-f]{64}", str(info.get("sha256", "")))):
        raise UpdateError("The release's manifest doesn't describe this release: nothing "
                          "installed.")
    return info


def transport() -> UrllibTransport:
    """The only transport that may contact GitHub (UPDATE_HOSTS)."""
    return UrllibTransport(TIMEOUT, UPDATE_HOSTS)


def headers(contact: str, accept: str = "application/vnd.github+json") -> dict:
    try:
        agent = user_agent(contact)
    except (ValueError, HttpError):
        agent = f"{tool_token()}/{APP_VERSION}"   # still honest: the tool and its version
    return {"User-Agent": agent, "Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}


def _limited(response, now: float | None = None) -> UpdateError:
    """A 403 or 429: said in words, with the time before which nothing is asked again
    (Retry-After, else GitHub's X-RateLimit-Reset, else LIMIT_FALLBACK_SECONDS; 1.0.4.5)."""
    now = time.time() if now is None else now
    reset = response.header("x-ratelimit-reset")
    wait = response.header("retry-after")
    if wait and wait.isdigit():
        return UpdateError(f"GitHub asks to wait {int(wait)} s before the next check.",
                           retry_at=now + int(wait))
    if reset and reset.isdigit():
        at = datetime.fromtimestamp(int(reset), timezone.utc).astimezone()
        return UpdateError(f"GitHub's limit for checks from this network is reached: try "
                           f"again after {at:%H:%M}.", retry_at=max(float(reset), now))
    return UpdateError("GitHub refused the check for now: try again later.",
                       retry_at=now + LIMIT_FALLBACK_SECONDS)


def latest_release(repository: str, contact: str, via=None) -> Release:
    """The repository's latest release (one request). UpdateError when there is none or it
    lacks its signed files."""
    return check_latest(repository, contact, via).release


def check_latest(repository: str, contact: str, via=None, etag: str = "",
                 now: float | None = None) -> Answer:
    """One request for the repository's latest release (1.0.4.5). With `etag` (the last
    answer's), GitHub answers 304 when nothing changed: Answer(None, etag, True). A 403/429
    raises UpdateError with its retry_at; never retried here."""
    slug = repository_slug(repository)
    via = via or transport()
    sent = headers(contact)
    if etag and _ETAG.fullmatch(etag):
        sent["If-None-Match"] = etag
    try:
        response = via.send("GET", API.format(slug=slug), sent, None)
    except HttpError as exc:
        raise UpdateError(f"GitHub couldn't be reached ({exc}).") from None
    if response.status == 304 and "If-None-Match" in sent:
        return Answer(None, etag, True)
    if response.status == 404:   # no release yet, or a repository not public (yet)
        raise UpdateError(f"Couldn't check for updates: github.com/{slug} has no public "
                          "release yet. Nothing to do; it is checked again later.")
    if response.status in (403, 429):
        raise _limited(response, now)
    if response.status != 200:
        raise UpdateError(f"GitHub answered {response.status}: try again later.")
    try:
        data = response.json()
        tag = str(data["tag_name"])
        assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    except (ValueError, KeyError, TypeError):
        raise UpdateError("GitHub's answer can't be read.") from None
    version = parse_version(tag)
    if version is None:
        raise UpdateError(f"The latest release's tag {tag!r} isn't a version.")
    text = ".".join(map(str, version))
    names = asset_names(text)
    if not all(n in assets for n in (names.installer, names.manifest, names.signature)):
        raise UpdateError(f"Release {tag} lacks its signed files, so it isn't offered.")
    for url in (assets[names.installer], assets[names.manifest], assets[names.signature]):
        if not url.startswith(f"https://github.com/{slug}/releases/download/"):
            raise UpdateError(f"Release {tag} points somewhere else, so it isn't offered.")
    release = Release(text, tag, str(data.get("body") or "")[:MAX_NOTES],
                      str(data.get("html_url") or f"https://github.com/{slug}/releases"),
                      assets[names.installer], assets[names.manifest],
                      assets[names.signature])
    new_etag = response.header("etag") or ""
    return Answer(release, new_etag if _ETAG.fullmatch(new_etag) else "")


def _get_small(url: str, contact: str, via, limit: int) -> bytes:
    for _ in range(MAX_REDIRECTS + 1):
        response = via.send("GET", url, headers(contact, "application/octet-stream"), None)
        if response.status in REDIRECTS and response.header("location"):
            url = urljoin(url, response.header("location"))
            continue
        if response.status != 200:
            raise UpdateError(f"A release file couldn't be downloaded ({response.status}).")
        if len(response.body) > limit:
            raise UpdateError("A release file is larger than expected: nothing installed.")
        return response.body
    raise UpdateError("Too many redirects: nothing installed.")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while piece := f.read(1 << 20):
            h.update(piece)
    return h.hexdigest()


def download(release: Release, folder: Path, contact: str, via=None, progress=None,
             cancelled=None) -> Path:
    """The release's installer in `folder`, checked against its signed manifest (the
    signature first, then size and SHA-256). Raises UpdateError; nothing unchecked stays."""
    via = via or transport()
    try:
        manifest = _get_small(release.manifest_url, contact, via, MAX_MANIFEST)
        signature = _get_small(release.signature_url, contact, via, MAX_SIGNATURE)
    except HttpError as exc:
        raise UpdateError(f"The release's files couldn't be downloaded ({exc}).") from None
    info = check_manifest(manifest, signature, release.version)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / info["file"]
    part = dest.with_name(dest.name + ".part")
    url = release.installer_url
    try:
        for _ in range(MAX_REDIRECTS + 1):
            response = via.download(url, headers(contact, "application/octet-stream"), part,
                                    info["size"], progress, cancelled)
            if response.status in REDIRECTS and response.header("location"):
                url = urljoin(url, response.header("location"))
                continue
            break
        else:
            raise UpdateError("Too many redirects: nothing installed.")
        if response.status != 200:
            raise UpdateError(f"The installer couldn't be downloaded ({response.status}).")
        if part.stat().st_size != info["size"] or _sha256(part) != info["sha256"]:
            raise UpdateError("The download doesn't match the signed SHA-256: it was deleted "
                              "and nothing was run.")
    except HttpError as exc:
        part.unlink(missing_ok=True)
        raise UpdateError("Download cancelled." if str(exc) == "cancelled"
                          else f"The installer couldn't be downloaded ({exc}).") from None
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(dest)
    return dest


def remove_old(folder: Path, current: str = APP_VERSION) -> list[Path]:
    """Installers of this or an older version left in `folder` (after an update), and
    unfinished downloads. Versions of three or four parts (1.0.0.1: before, a 1.0.0.Y
    installer was never matched and stayed)."""
    removed = []
    if not folder.is_dir():
        return removed
    pattern = re.compile(
        rf"{re.escape(APP_NAME)}-(\d+\.\d+\.\d+(?:\.\d+)?)-setup\.exe(\.part)?")
    for path in folder.iterdir():
        m = pattern.fullmatch(path.name)
        if m and (m.group(2) or not is_newer(m.group(1), current)):
            path.unlink(missing_ok=True)
            removed.append(path)
    return removed


INSTALLER_ARGS = ("/SILENT", "/UPDATE=1", "/NORESTART")
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def launch_installer(path: Path, popen=subprocess.Popen) -> None:
    """Starts the checked installer on its own (outside any job of ours, so the app's quit
    doesn't end it). The caller quits the app right after."""
    command = [str(path), *INSTALLER_ARGS]
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        popen(command, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, close_fds=True)
    except OSError:   # a job that doesn't allow breaking away: started inside it
        popen(command, creationflags=flags, close_fds=True)


def due(last_check: str, now: datetime | None = None) -> bool:
    """The daily check: due when the last one was 24 hours ago or more (or never)."""
    now = now or datetime.now(timezone.utc)
    try:
        last = datetime.fromisoformat(last_check)
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return (now - last).total_seconds() >= 24 * 3600


def can_install() -> bool:
    """Only the installed app installs updates; from the source tree the release page opens."""
    return bool(getattr(sys, "frozen", False))
