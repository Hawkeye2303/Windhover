"""Item icons for the result tooltip, from GGG's image CDN (web.poecdn.com).

Decided by the maintainer 2026-12-05: an icon is downloaded only when its result row is hovered
(the caller starts one download per hover, one at a time), never in the background, and
kept on disk in userdata/icon_cache with a size limit (the least recently used go first).
The URL comes from the fetched item data; it is checked before anything is sent: HTTPS,
the configured host (also in http.ALLOWED_HOSTS), an image path, a .png file. Only PNG
data within the size limit is kept. Blocking, no threads or timers (the UI runs
`download` on a worker thread). All limits are in data/pricing.json "icons".

Pictures (v0.37.0, decided by the maintainer 2026-12-08): with `pictures=True` (only the Build
page's "Load pictures" click and its cache lookups, and since 1.0.1.7 a shown picker of an
unidentified unique in the price window) a RePoE-fork picture is accepted too:
HTTPS, a host in http.PICTURE_HOSTS, under /poe2/Art/, a .png. It is fetched through the
transport `picture_transport()` gives (names_update.pictures_transport, the only one that
allows that host), with the same size and PNG checks and the same cache.

Picture pace (v0.39.1, decided by the maintainer 2026-12-08): RePoE pictures only, one at a time,
a pause of data/pricing.json "icons" "picture_pause_seconds" (0.3 s, never less) between
two downloads; the honest User-Agent; no retries. A 429 or 503 answer stops: RateLimited
with its Retry-After (60 s without one), and no picture is sent before that time is up.
GGG's icons keep their own limiter ("rate_limit"), and the other sources their own pace.
"""
import hashlib
import json
import math
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .http import ALLOWED_HOSTS, PICTURE_HOSTS, HttpError, Transport, project_agent
from .prices import PRICING_FILE
from .ratelimit import (UNKNOWN_RESTRICTION, RateLimited, RateLimiter, parse_limit_text,
                        parse_retry_after)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_WAIT = 8.0
PICTURE_PREFIX = "/poe2/Art/"
PICTURE_PAUSE_MIN = 0.3
"""Seconds between two RePoE picture downloads at the least (decided by the maintainer
2026-12-08); the data file may ask for a longer pause, never a shorter one."""
PICTURE_STOP = (429, 503)
"""Answers that stop the picture downloads (too many requests, busy): their Retry-After is
followed."""


class IconError(Exception):
    """The icon can't be loaded (bad URL, refused, not a PNG, too large)."""


@dataclass(frozen=True)
class IconConfig:
    host: str = "web.poecdn.com"
    path_prefixes: tuple[str, ...] = ("/gen/image/", "/image/")
    rate_limit: str = "4:1:0"
    max_icon_bytes: int = 512 * 1024
    cache_max_bytes: int = 20 * 1024 * 1024
    cache_max_files: int = 500
    picture_pause: float = PICTURE_PAUSE_MIN
    """Seconds between two RePoE picture downloads (never below PICTURE_PAUSE_MIN)."""

    @classmethod
    def from_file(cls, path: Path = PRICING_FILE) -> "IconConfig":
        data = json.loads(path.read_text(encoding="utf-8")).get("icons") or {}
        return cls(host=data.get("host", cls.host),
                   path_prefixes=tuple(data.get("path_prefixes", cls.path_prefixes)),
                   rate_limit=data.get("rate_limit", cls.rate_limit),
                   max_icon_bytes=int(data.get("max_icon_bytes", cls.max_icon_bytes)),
                   cache_max_bytes=int(data.get("cache_max_mb", 20)) * 1024 * 1024,
                   cache_max_files=int(data.get("cache_max_files", cls.cache_max_files)),
                   picture_pause=max(PICTURE_PAUSE_MIN, float(
                       data.get("picture_pause_seconds", PICTURE_PAUSE_MIN))))


def is_picture_url(url: object) -> bool:
    """A RePoE picture link (the second picture host), by its host alone."""
    return isinstance(url, str) and urlsplit(url).hostname in PICTURE_HOSTS


def check_icon_url(url: object, config: IconConfig, pictures: bool = False) -> str:
    """The URL if it is an icon on the image CDN (or, with pictures, a RePoE picture);
    IconError otherwise (nothing is sent)."""
    if not isinstance(url, str) or len(url) > 2048:
        raise IconError("no icon URL")
    parts = urlsplit(url)
    if pictures and parts.hostname in PICTURE_HOSTS:
        if (parts.scheme != "https" or parts.username or parts.password
                or parts.port not in (None, 443) or parts.query or parts.fragment
                or not parts.path.startswith(PICTURE_PREFIX) or ".." in parts.path
                or not parts.path.lower().endswith(".png")):
            raise IconError("not a picture path")
        return url
    if (parts.scheme != "https" or parts.hostname != config.host
            or config.host not in ALLOWED_HOSTS or parts.username or parts.password
            or parts.port not in (None, 443) or parts.query or parts.fragment):
        raise IconError("not an icon URL on the image CDN")
    if not parts.path.startswith(config.path_prefixes) or not parts.path.lower().endswith(".png"):
        raise IconError("not an icon path")
    return url


class IconCache:
    """PNG files named by a hash of their URL; the least recently used are deleted when the
    folder grows past its limits."""

    def __init__(self, directory: Path, max_bytes: int, max_files: int):
        self.directory = Path(directory)
        self.max_bytes = max_bytes
        self.max_files = max_files
        self._lock = threading.Lock()

    def path(self, url: str) -> Path:
        return self.directory / (hashlib.sha256(url.encode("utf-8")).hexdigest()[:32] + ".png")

    def get(self, url: str) -> bytes | None:
        path = self.path(url)
        with self._lock:
            try:
                data = path.read_bytes()
                os.utime(path)   # recently used: deleted last
            except OSError:
                return None
        return data if data.startswith(PNG_MAGIC) else None

    def put(self, url: str, data: bytes) -> None:
        path = self.path(url)
        with self._lock:
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(path)
                self._prune()
            except OSError:
                pass   # the cache is a convenience; the icon is still shown this time

    def _prune(self) -> None:
        files = []
        for f in self.directory.glob("*.png"):
            try:
                st = f.stat()
            except OSError:
                continue
            files.append((st.st_mtime, st.st_size, f))
        files.sort(reverse=True)   # newest first
        total = 0
        for i, (_, size, f) in enumerate(files):
            total += size
            if i >= self.max_files or total > self.max_bytes:
                try:
                    f.unlink()
                except OSError:
                    pass


class IconLoader:
    def __init__(self, transport: Transport, user_agent: Callable[[], str], cache: IconCache,
                 config: IconConfig | None = None, limiter: RateLimiter | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 picture_transport: Callable[[], Transport] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        """picture_transport: builds the transport for RePoE pictures (on the first one)."""
        self.config = config or IconConfig()
        self.transport = transport
        self.user_agent = user_agent
        self.cache = cache
        self.limiter = limiter or RateLimiter({"icon": parse_limit_text(self.config.rate_limit)})
        self.sleep = sleep
        self.clock = clock
        self._picture_transport = picture_transport
        self._pictures: Transport | None = None
        self._picture_lock = threading.Lock()
        self._picture_sent = None             # clock time of the last picture request
        self._picture_blocked_until = 0.0     # after a 429 / 503: its Retry-After

    def cached(self, url: str, pictures: bool = False) -> bytes | None:
        """The icon from the disk cache, or None (nothing is sent). IconError for a URL that
        isn't an icon on the image CDN (or, with pictures, a RePoE picture)."""
        return self.cache.get(check_icon_url(url, self.config, pictures))

    def download(self, url: str, pictures: bool = False) -> bytes:
        """One download (call only for a hovered row, or with pictures for the Build page's
        Load pictures click or a shown unidentified-unique picker). Raises IconError or
        RateLimited."""
        url = check_icon_url(url, self.config, pictures)
        if is_picture_url(url):
            return self._download_picture(url)
        headers = {"User-Agent": self.user_agent(), "Accept": "image/png"}
        self.limiter.acquire("icon", MAX_WAIT, sleep=self.sleep)
        try:
            resp = self.transport.send("GET", url, headers, None)
        except HttpError as exc:
            raise IconError(str(exc)) from exc
        self.limiter.update("icon", resp.status, resp.headers)
        return self._keep(url, resp)

    def _download_picture(self, url: str) -> bytes:
        """One RePoE picture: after the picture pause, refused while a 429 / 503's
        Retry-After lasts; a 429 / 503 answer raises RateLimited (the caller stops)."""
        if self._picture_transport is None:
            raise IconError("pictures from this host aren't loaded here")
        if self._pictures is None:
            self._pictures = self._picture_transport()
        headers = {"User-Agent": project_agent(), "Accept": "image/png"}
        with self._picture_lock:   # one at a time
            wait = self._picture_blocked_until - self.clock()
            if wait > 0:
                raise RateLimited(wait, self._stopped_text(None, wait))
            if self._picture_sent is not None:
                pause = self._picture_sent + self.config.picture_pause - self.clock()
                if pause > 0:
                    self.sleep(pause)
            self._picture_sent = self.clock()
            try:
                resp = self._pictures.send("GET", url, headers, None)
            except HttpError as exc:
                raise IconError(str(exc)) from exc
            if resp.status in PICTURE_STOP:
                retry = parse_retry_after(resp.header("Retry-After"))
                wait = UNKNOWN_RESTRICTION if retry is None else retry
                self._picture_blocked_until = max(self._picture_blocked_until,
                                                  self.clock() + wait)
                raise RateLimited(wait, self._stopped_text(resp.status, wait))
        return self._keep(url, resp)

    @staticmethod
    def _stopped_text(status: int | None, wait: float) -> str:
        host = next(iter(sorted(PICTURE_HOSTS)))
        why = (f"{host} answered {status} ({'too many requests' if status == 429 else 'busy'})"
               if status else f"{host} asked to wait")
        return f"pictures stopped: {why}; retry in {math.ceil(max(0.0, wait))}s"

    def _keep(self, url: str, resp) -> bytes:
        if resp.status != 200:
            raise IconError(f"HTTP {resp.status}")
        data = resp.body
        if len(data) > self.config.max_icon_bytes:
            raise IconError("icon too large")
        if not data.startswith(PNG_MAGIC):
            raise IconError("not a PNG")
        self.cache.put(url, data)
        return data
