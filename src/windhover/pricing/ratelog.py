"""A small log of the trade site's rate-limit headers, to check what the limiter saw.

Only the rate-limit part of each response is kept: status, X-Rate-Limit-* and Retry-After,
plus requests the limiter held back. No URLs, queries, items, prices or seller data. One
JSON line per entry in userdata/trade_rate_limits.log, the newest `keep` entries only.

Since v0.22.1 (the 600 s lockout of 2026-12-07, a 429 with no rate-limit headers at all)
also, to tell next time which layer refused us and why the browser still worked:
- every response: the IP version the connection used ("IPv4"/"IPv6", never the address),
  a search's `complexity` number;
- a response other than 200: the `server`, `content-type` and `cf-mitigated` headers,
  whether a `cf-ray` header was there (Cloudflare answered; its value isn't kept), and the
  trade site's own error code and message from a JSON error body (GGG: code 3 = rate
  limit). Nothing else of the body.

Since v0.62.5 (the Best mix refusal of 2026-12-09, "Query is too complex …"): the error
answer is kept whole (the JSON `error` object, at most ERROR_CHARS characters: the site's
code and message; it holds no account data), and a search's number of filters (only the
number, never the query), so a refusal can be told from the size of what was sent.
"""
import json
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from .ratelimit import RateLimited

KEEP = 200
ERROR_CHARS = 2000
"""The longest error answer kept (the site's are one or two sentences)."""


def rate_limit_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """The rate-limit headers of a response (names lower-cased), nothing else."""
    return {k: v for k, v in headers.items()
            if k.lower().startswith("x-rate-limit-") or k.lower() == "retry-after"}


def _json_field(body: bytes, key: str):
    if not body or len(body) > 2_000_000:
        return None
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return data.get(key) if isinstance(data, dict) else None


def refusal_details(headers: Mapping[str, str], body: bytes) -> dict:
    """What a non-200 answer says about who refused it: a few headers and the trade site's
    error code/message. No body text otherwise (an HTML page is only noted as such)."""
    lowered = {k.lower(): v for k, v in headers.items()}
    out: dict = {}
    for name in ("server", "content-type", "cf-mitigated"):
        if lowered.get(name):
            out[name.replace("-", "_")] = str(lowered[name])[:80]
    out["cf_ray"] = "cf-ray" in lowered
    error = _json_field(body, "error")
    if isinstance(error, dict):
        out["error_code"] = error.get("code")
        out["error_message"] = str(error.get("message", ""))[:ERROR_CHARS]
        # the whole error answer (v0.62.5): every field the site put in it, nothing else of
        # the body
        out["error_answer"] = json.dumps(error, ensure_ascii=False,
                                         separators=(",", ":"))[:ERROR_CHARS]
    elif body:
        out["body"] = "html" if body.lstrip()[:1] == b"<" else "other"
    return out


class RateLimitLog:
    def __init__(self, path: Path, keep: int = KEEP, clock: Callable[[], float] = time.time):
        self.path = Path(path)
        self.keep = keep
        self.clock = clock
        self._lock = threading.Lock()

    def response(self, kind: str, status: int, headers: Mapping[str, str], *,
                 ip_version: str = "", body: bytes = b"", filters: int | None = None) -> None:
        """filters: a search's number of filters (v0.62.5; only the number)."""
        entry = {"kind": kind, "status": status, "headers": rate_limit_headers(headers)}
        if ip_version:
            entry["ip"] = ip_version
        if filters is not None:
            entry["filters"] = int(filters)
        if status == 200:
            if kind == "search":
                complexity = _json_field(body, "complexity")
                if isinstance(complexity, (int, float)):
                    entry["complexity"] = complexity
        else:
            entry.update(refusal_details(headers, body))
        self._append(entry)

    def held_back(self, kind: str, exc: RateLimited) -> None:
        """A request the limiter didn't send (or a 429's refusal), with the wait it gave."""
        entry = {"kind": kind, "not_sent": True, "restricted": exc.restricted,
                 "wait_s": round(exc.retry_in, 1)}
        if exc.unknown_scope:
            entry["unknown_scope"] = True
        self._append(entry)

    def _append(self, entry: dict) -> None:
        entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock())),
                 **entry}
        with self._lock:
            try:
                lines = (self.path.read_text(encoding="utf-8").splitlines()
                         if self.path.is_file() else [])
                lines = (lines + [json.dumps(entry, separators=(",", ":"))])[-self.keep:]
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
                tmp.replace(self.path)
            except OSError:
                pass   # the log is a diagnostic; a request never fails because of it
