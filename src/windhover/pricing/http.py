"""The only place that talks HTTP (stdlib urllib, no extra dependency).

Rules from CLAUDE.md section 1, enforced here so no caller can get them wrong:
- every request carries an honest User-Agent (tool name, version, contact), never a browser's;
- no cookies: no cookie jar, and a Cookie header (or anything mentioning POESESSID) is refused;
- only the hosts in ALLOWED_HOSTS can be contacted; NAME_SOURCE_HOSTS too, but only by the
  transport pricing/names_update.py builds for the "Update item names" button, and
  PICTURE_HOSTS only by the one it builds for the Build page's "Load pictures" button, and
  UPDATE_HOSTS only by the updater's (updater.py: About's "Check for updates"), and
  UNIQUE_PRICE_HOSTS only by the one ritual/unique_prices.py builds.
Nothing here retries: a failed or rate-limited request is reported to the caller.

Every HTTPS connection uses one TLS context, `tls_context()` (1.0.0.2): the certificate is
checked by Windows itself, so the app trusts exactly what Windows trusts.
"""
import functools
import gzip
import http.client
import json
import re
import socket
import ssl
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

import truststore

from .. import APP_NAME, APP_VERSION, REPOSITORY_URL

ALLOWED_HOSTS = frozenset({"www.pathofexile.com", "web.poecdn.com"})
"""Hosts this tool may contact. Shown on the "What this tool reads" page; keep both in sync.
poe.ninja is deliberately absent: no price check asks it (its exchange prices stay
disabled); only the Ritual window's unique prices do, see UNIQUE_PRICE_HOSTS."""

NAME_SOURCE_HOSTS = frozenset({"www.poe2wiki.net", "repoe-fork.github.io"})
"""The community data sources of item names (the wiki's Cargo API, RePoE-fork's PoE2
export), contacted only from Settings → "Update item names" or the price window's "Update
now" (decided by the maintainer 2026-12-06). Only pricing/names_update.py may build a transport
that allows them (tests/test_pricing_rules.py); the price and trade clients never can."""

PICTURE_HOSTS = frozenset({"repoe-fork.github.io"})
"""Where item pictures come from besides GGG's image server (v0.37.0, decided by the maintainer
2026-12-08): RePoE-fork's PoE2 pictures (its `/poe2/Art/….png` files), downloaded only from
the Build page's "Load pictures" button, one at a time (a 0.3 s pause between two since
v0.39.1, stopped by a 429 / 503: pricing/icons.py), through the icon loader's checks and
cache. Only pricing/names_update.py builds the transport that allows it
(`pictures_transport`, tests/test_pricing_rules.py)."""

UPDATE_HOSTS = frozenset({"api.github.com", "github.com", "objects.githubusercontent.com",
                          "release-assets.githubusercontent.com"})
"""GitHub, for the app's own updates (v0.75.0, decided by the maintainer 2026-12-10): one request
to the releases API on About's "Check for updates" (or once a day at start, only when that
is switched on), and the release's three files (signed manifest, signature, installer) on
the click that installs it; a download link leads to GitHub's file host, so each redirect
is checked against this list too. Only updater.py builds the transport that allows them
(tests/test_updater.py); the price and trade clients never can."""

UNIQUE_PRICE_HOSTS = frozenset({"poe.ninja"})
"""poe.ninja's published prices of uniques, for the Ritual window only (decided by the maintainer
2026-12-26; docs/ritual-prices.md "Prices of uniques"): asked only when a key press found a
Ritual window with a unique in it and the saved prices are over an hour old. Only
ritual/unique_prices.py builds the transport that allows it (tests/test_unique_prices.py)."""

TIMEOUT_SECONDS = 15.0


class HttpError(Exception):
    """The request could not be made or completed (network down, timeout, refused)."""


class ContactMissing(HttpError):
    """GGG asks tools to identify themselves with a contact; none is configured."""

    def __init__(self):
        super().__init__("Set a contact (e-mail or forum/GitHub name) in Settings before "
                         "price checking: the trade site asks tools to identify themselves.")


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    """Lower-cased header names."""
    body: bytes = b""
    ip_version: str = ""
    """"IPv4" or "IPv6": which one the connection used ("" = unknown). For the rate-limit
    log only (a block that spares the browser could be the other IP version); the address
    itself is never kept."""

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


class Transport(Protocol):
    def send(self, method: str, url: str, headers: Mapping[str, str],
             body: bytes | None) -> HttpResponse: ...


def tool_token() -> str:
    """APP_NAME as a User-Agent product token: letters and digits only."""
    return re.sub(r"[^A-Za-z0-9]", "", APP_NAME)


def user_agent(contact: str) -> str:
    """Honest User-Agent: '<tool>/<version> (contact: <contact>)'. Never a browser string."""
    contact = " ".join(contact.split())
    if not contact:
        raise ContactMissing()
    if any(c in contact for c in "()\r\n") or not contact.isascii():
        raise ValueError("contact must be plain ASCII text without parentheses")
    return f"{tool_token()}/{APP_VERSION} (contact: {contact})"


def project_agent() -> str:
    """The User-Agent with the project's own page as the contact, never what a player typed in
    Settings: for every site that isn't GGG's (poe.ninja, the wiki, RePoE-fork, GitHub)."""
    return user_agent(REPOSITORY_URL.removeprefix("https://"))


def agent_for(url: str, settings_agent: Callable[[], str]) -> str:
    """The User-Agent for this address: GGG's hosts get the contact from Settings
    (`settings_agent`), every other one the project's page (1.0.16.43)."""
    return settings_agent() if urlsplit(url).hostname in ALLOWED_HOSTS else project_agent()


def check_request(url: str, headers: Mapping[str, str],
                  allowed: frozenset[str] = ALLOWED_HOSTS) -> None:
    """Refuse anything that would break the hard rules, before it leaves the machine."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in allowed:
        raise ValueError(f"host not allowed: {parts.scheme}://{parts.hostname}")
    for name, value in headers.items():
        if name.lower() in ("cookie", "authorization"):
            raise ValueError(f"header not allowed: {name}")
        if "poesessid" in f"{name}:{value}".lower():
            raise ValueError("POESESSID is never sent")
    if "poesessid" in url.lower():
        raise ValueError("POESESSID is never sent")
    agent = next((v for n, v in headers.items() if n.lower() == "user-agent"), None)
    if agent is None:
        raise ValueError("every request needs the tool's User-Agent")
    if parts.hostname not in ALLOWED_HOSTS and agent != project_agent():
        raise ValueError("only GGG gets the contact from Settings")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Don't follow redirects: they could lead to a host outside ALLOWED_HOSTS."""

    def redirect_request(self, *args, **kwargs):
        return None


_FAMILIES = {socket.AF_INET: "IPv4", socket.AF_INET6: "IPv6"}


class IpVersionMixin:
    """Notes which IP version a connection used (not the address) on its response."""

    ip_version = ""

    def connect(self):
        super().connect()   # the socket is closed again before the response is returned
        self.ip_version = _FAMILIES.get(getattr(self.sock, "family", None), "")

    def getresponse(self):
        response = super().getresponse()
        response.ip_version = self.ip_version
        return response


class _Connection(IpVersionMixin, http.client.HTTPSConnection):
    pass


@functools.cache
def tls_context() -> ssl.SSLContext:
    """The one TLS context of every HTTPS request the app makes (1.0.0.2; docs/pricing.md 4c
    "Certificates"). truststore hands each server's certificate chain to Windows' own check
    (CertGetCertificateChain, as Edge and Chrome do): the roots in Windows' store, those
    Windows adds by itself on demand, a missing intermediate Windows fetches, and a root
    another program (antivirus, VPN, a network accelerator) added to Windows are all trusted,
    and nothing else. Until 1.0.0.1 Python's default context checked a copy of the store taken
    once, with OpenSSL, which knew none of the on-demand ones: "unable to get local issuer
    certificate" on a PC where Windows itself trusted the site.

    Verification is never turned off: a certificate is required and its name checked
    (tests/test_tls.py)."""
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    return context


HANDSHAKE_HOSTS = (ALLOWED_HOSTS | NAME_SOURCE_HOSTS | PICTURE_HOSTS | UPDATE_HOSTS
                   | UNIQUE_PRICE_HOSTS | {"localhost"})
"""The hosts `tls_handshake` may reach: the app's own, and localhost for tests."""


def tls_handshake(host: str, port: int = 443,
                  timeout: float = TIMEOUT_SECONDS) -> tuple[str, str]:
    """One TLS handshake with `tls_context()`, nothing sent over it: the build check
    `<APP_NAME>.exe --tls-check` (tls_check.py, 1.0.0.2). Returns ("ok", the TLS version),
    ("refused", why the certificate wasn't trusted) or ("network", what failed); raises
    ValueError for a host that isn't one of HANDSHAKE_HOSTS."""
    if host not in HANDSHAKE_HOSTS:
        raise ValueError(f"not one of the app's hosts: {host}")
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with tls_context().wrap_socket(sock, server_hostname=host) as tls:
                return "ok", str(tls.version())
    except ssl.SSLCertVerificationError as exc:
        return "refused", _reason(exc)
    except (OSError, ssl.SSLError) as exc:
        return "network", str(exc)


class _Https(urllib.request.HTTPSHandler):
    """HTTPS through `tls_context()` only."""

    def __init__(self):
        super().__init__(context=tls_context())

    def https_open(self, req):
        return self.do_open(_Connection, req, context=self._context)


def _reason(exc: BaseException) -> str:
    """A network error in words; a refused certificate with Windows' own reason (in the
    PC's language) instead of the tuple truststore's error prints as."""
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ssl.SSLCertVerificationError):
        words = reason.args[0] if reason.args and isinstance(reason.args[0], str) else reason
        return f"the certificate isn't trusted by Windows: {words}"
    return str(reason)


CUT_ERRORS = (http.client.HTTPException, EOFError, zlib.error)
"""An answer cut in the middle (http.client.IncompleteRead, a gzip body that ends early):
not an OSError, so it escaped as a raw exception until v0.76.6 (review C-2)."""


def _cut_is_a_network_error(method):
    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except CUT_ERRORS as exc:
            raise HttpError("network error: the answer was cut off") from exc
    return wrapper


class UrllibTransport:
    """Real network transport. No cookie handling exists in this opener."""

    def __init__(self, timeout: float = TIMEOUT_SECONDS,
                 allowed: frozenset[str] = ALLOWED_HOSTS, max_bytes: int | None = None):
        """allowed: ALLOWED_HOSTS, plus NAME_SOURCE_HOSTS for the names update only.
        max_bytes: a longer answer, also once unpacked, is refused (HttpError)."""
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.allowed = allowed
        self._opener = urllib.request.build_opener(_NoRedirect(), _Https())

    @_cut_is_a_network_error
    def send(self, method: str, url: str, headers: Mapping[str, str],
             body: bytes | None) -> HttpResponse:
        check_request(url, headers, self.allowed)
        request = urllib.request.Request(url, data=body, method=method,
                                         headers={**headers, "Accept-Encoding": "gzip"})
        try:
            with self._opener.open(request, timeout=self.timeout) as resp:
                return _response(resp.status, resp.headers, self._read(resp), _ip_version(resp),
                                 self.max_bytes)
        except urllib.error.HTTPError as exc:   # 4xx/5xx still carry rate-limit headers
            with exc:
                return _response(exc.code, exc.headers, self._read(exc), _ip_version(exc.fp),
                                 self.max_bytes)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise HttpError(f"network error: {_reason(exc)}") from exc

    def _read(self, resp) -> bytes:
        if self.max_bytes is None:
            return resp.read()
        body = resp.read(self.max_bytes + 1)
        if len(body) > self.max_bytes:
            raise HttpError("the answer is larger than expected")
        if getattr(resp, "length", None):      # read(n) doesn't complain by itself
            raise http.client.IncompleteRead(b"")
        return body

    @_cut_is_a_network_error
    def download(self, url: str, headers: Mapping[str, str], dest, max_bytes: int,
                 progress=None, cancelled=None) -> HttpResponse:
        """A GET written to the file `dest` in pieces (the updater's installer, v0.75.0):
        the body is never held in memory and is returned empty. A redirect or an error
        status comes back as a response (with its headers; nothing written). Raises
        HttpError beyond `max_bytes`, when `cancelled()` turns true, or on a network error;
        the partial file is removed then. progress(done, total or 0) after each piece."""
        check_request(url, headers, self.allowed)
        request = urllib.request.Request(url, method="GET", headers=dict(headers))
        try:
            with self._opener.open(request, timeout=self.timeout) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                if total > max_bytes:
                    raise HttpError(f"the file is larger than expected ({total:,} bytes)")
                done = 0
                try:
                    with open(dest, "wb") as out:
                        while piece := resp.read(1 << 16):
                            done += len(piece)
                            if done > max_bytes:
                                raise HttpError("the file is larger than expected")
                            if cancelled is not None and cancelled():
                                raise HttpError("cancelled")
                            out.write(piece)
                            if progress is not None:
                                progress(done, total)
                except BaseException:
                    from pathlib import Path
                    Path(dest).unlink(missing_ok=True)
                    raise
                return _response(resp.status, resp.headers, b"", _ip_version(resp))
        except urllib.error.HTTPError as exc:
            with exc:
                return _response(exc.code, exc.headers, b"", _ip_version(exc.fp))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise HttpError(f"network error: {_reason(exc)}") from exc


DROPPED_RESPONSE_HEADERS = frozenset({"set-cookie", "set-cookie2"})
"""Never kept: the trade site hands every visitor a fresh POESESSID cookie (seen
2026-12-05), and a session id must never be stored, logged or saved anywhere."""


def _ip_version(response) -> str:
    return str(getattr(response, "ip_version", "") or "")


def _unpacked(body: bytes, max_bytes: int | None) -> bytes:
    if max_bytes is None:
        return gzip.decompress(body)
    unpack = zlib.decompressobj(wbits=31)
    out = unpack.decompress(body, max_bytes + 1)
    if len(out) > max_bytes:
        raise HttpError("the answer is larger than expected")
    if not unpack.eof:
        raise EOFError("the gzip body ends early")
    return out


def _response(status: int, headers, body: bytes, ip_version: str = "",
              max_bytes: int | None = None) -> HttpResponse:
    lowered = {k.lower(): v for k, v in headers.items()
               if k.lower() not in DROPPED_RESPONSE_HEADERS} if headers else {}
    if lowered.get("content-encoding") == "gzip" and body:
        body = _unpacked(body, max_bytes)
    return HttpResponse(status, lowered, body, ip_version)
