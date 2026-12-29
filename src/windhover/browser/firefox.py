"""The browser extension for Firefox and browsers made from it (Zen): the same files, with a manifest
in Firefox's terms, packed into one .xpi.

Chrome's manifest stays as it is, because each browser complains about the other's fields. Firefox has
no service worker for an extension, so background.js runs as its background script.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from . import messages

XPI_NAME = "windhover-firefox.xpi"
OLDEST = "140.0"
"""The oldest Firefox: an extended support release that knows everything the manifest uses."""


def manifest(chrome: dict) -> dict:
    """Firefox's manifest, made from Chrome's (extension/manifest.json)."""
    data = {k: v for k, v in chrome.items() if k not in ("key", "minimum_chrome_version")}
    background = chrome["background"]
    data["background"] = {"scripts": [background["service_worker"]], "type": background["type"]}
    data["browser_specific_settings"] = {"gecko": {
        "id": messages.FIREFOX_ID, "strict_min_version": OLDEST,
        # what a listing says goes to the app on this PC, which Firefox counts as leaving the browser
        "data_collection_permissions": {"required": ["websiteContent"]}}}
    return data


def files(folder: Path) -> dict[str, bytes]:
    """{path in the .xpi: content} of the extension in `folder`."""
    found = {p.relative_to(folder).as_posix(): p.read_bytes()
             for p in sorted(folder.rglob("*")) if p.is_file()}
    found["manifest.json"] = json.dumps(manifest(json.loads(found["manifest.json"])), indent=2).encode()
    return found


def write_xpi(folder: Path, target: Path) -> None:
    """The same bytes for the same files, whenever it is made. An unchanged file isn't touched."""
    import io
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as xpi:
        for name, data in files(folder).items():
            xpi.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)
    if not target.is_file() or target.read_bytes() != packed.getvalue():
        target.write_bytes(packed.getvalue())
