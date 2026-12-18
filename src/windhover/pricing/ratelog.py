"""A small log of the trade site's rate-limit headers, to check what the limiter saw.

Only the rate-limit part of each response is kept: status, X-Rate-Limit-* and Retry-After,
plus requests the limiter held back. No URLs, queries, items, prices or seller data. One
JSON line per entry in userdata/trade_rate_limits.log, the newest `keep` entries (2000 since
1.0.2.11, 200 before) and every line from PROTECT_SECONDS before to PROTECT_SECONDS after any
429, up to `hard` lines in all (3000). Each entry is appended (one short write); the file is
rewritten, trimmed, only when it has grown `slack` lines past what the last trim kept, so a
request never waits for the whole file to be read or written.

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

Since 1.0.2.3 (a friend's 429 without rate-limit headers, 2026-12-17): every response names
its endpoint as a template ("POST /api/trade2/search/{league}": never the league, ids or
query); a refusal lists the names of the headers that came back (names only, never a value,
and no cookie or authorization header even by name); a response that set a block gives its
length, where the length came from (Retry-After, the State, or our default) and when it ends,
and the 429 is no longer logged a second time as a request "not sent".

Since 1.0.2.5 (to see whether anything went out in a burst before a 429): times to the
millisecond; a request that went out but got no answer (timeout, connection error, a cut
answer) has its own line (`no_answer`, the error in a few words, never a URL); and every
line says which of the user's actions sent it (`by`: "price check: Search", "price check:
picker", "price check: Load more", "Find upgrades: Search", "Find upgrades: Load more",
"loot mode", "Update trade data"; "price check: second page" until 1.0.2.6, when a Search
fetched a second page by itself).

Since 1.0.4.4 (a friend's price check showed 8 listings after a fetch of 10): every answered
fetch says how many listings it asked for and how many came back (`asked`, `got`), and why
the rest didn't (`null`: the site had nothing for the id, `gone`: marked sold or taken down,
`left_out`: the answer was shorter than the ids asked); counts only, never an id.

On `fix/unknown-stat` (a friend's "Unknown stat provided: explicit.stat_175767143 (HTTP
400)" on 1.0.2): a refusal that names a stat the site didn't accept also gives that id on
its own (`rejected_stat`, from the site's message; a trade stat id, not the query), so the
log shows which stat was refused without reading the message.
"""
import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from .ratelimit import RateLimited

KEEP = 2000
"""The newest lines always kept (1.0.2.11; 200 before: a block's lines scrolled away during a
long session before a player could send them)."""
HARD_KEEP = 3000
"""At most this many lines with the 429s' neighbours kept (1.0.2.11)."""
PROTECT_SECONDS = 120.0
"""Lines this close to a 429, before or after it, are never trimmed (1.0.2.11)."""
ERROR_CHARS = 2000
"""The longest error answer kept (the site's are one or two sentences)."""
UNKNOWN_STAT = re.compile(r"unknown stat provided:\s*([A-Za-z0-9_]+\.[A-Za-z0-9_|.+-]+?)"
                          r"\.?(?:\s|$)", re.IGNORECASE)
"""The trade site's message for a stat id it doesn't list (seen 2026-12-17 on a friend's
1.0.2: "Unknown stat provided: explicit.stat_175767143"); group 1 is the id."""


def unknown_stat_id(message: str) -> str | None:
    """The stat id an "Unknown stat provided: <id>" message names, or None."""
    found = UNKNOWN_STAT.search(str(message or ""))
    return found.group(1)[:120] if found else None


def header_names(headers: Mapping[str, str]) -> list[str]:
    """The names of a response's headers, lower-cased and sorted; never a value, and no name
    that holds "cookie" or "authorization" (1.0.2.3)."""
    return sorted({k.lower() for k in headers}
                  - {k.lower() for k in headers
                     if "cookie" in k.lower() or "authorization" in k.lower()})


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


def fetch_counts(body: bytes, asked: int) -> dict:
    """A fetch answer's counts (1.0.4.4): {"asked": 10, "got": 8, "null": 2}; "null",
    "gone" and "left_out" only when not 0. `got` counts what trade.parse_fetch keeps (an
    entry that is neither null nor marked gone). Nothing else of the body."""
    out: dict = {"asked": int(asked)}
    result = _json_field(body, "result")
    if not isinstance(result, list):
        return out
    null = sum(1 for e in result if not e)
    gone = sum(1 for e in result if e and isinstance(e, dict) and e.get("gone"))
    out["got"] = len(result) - null - gone
    for key, n in (("null", null), ("gone", gone),
                   ("left_out", max(0, int(asked) - len(result)))):
        if n:
            out[key] = n
    return out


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
        stat = unknown_stat_id(out["error_message"])
        if stat:   # fix/unknown-stat: the refused stat id on its own
            out["rejected_stat"] = stat
    elif body:
        out["body"] = "html" if body.lstrip()[:1] == b"<" else "other"
    return out


def _stamp(seconds: float) -> str:
    """Local time with its UTC offset (1.0.2.3: a friend's log is in their time zone)."""
    from datetime import datetime
    try:   # to the millisecond (1.0.2.5): how close together requests went
        moment = datetime.fromtimestamp(seconds).astimezone()
        return (moment.strftime("%Y-%m-%d %H:%M:%S.") + f"{moment.microsecond // 1000:03d}"
                + moment.strftime(" %z"))
    except (OSError, OverflowError, ValueError):   # Windows refuses times near 1970
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seconds))


def _line_time(line: str) -> float | None:
    """Seconds since the epoch of a log line's `time` (with its UTC offset, or local time in
    the fallback form), None when it can't be read."""
    from datetime import datetime
    start = line.find('"time":"')
    if start < 0:
        return None
    text = line[start + 8:line.find('"', start + 8)]
    for form in ("%Y-%m-%d %H:%M:%S.%f %z", "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, form).timestamp()
        except ValueError:
            continue
    return None


def trim(lines: list[str], keep: int = KEEP, hard: int = HARD_KEEP,
         protect: float = PROTECT_SECONDS) -> list[str]:
    """The lines to keep (1.0.2.11): the newest `keep`, and older ones written within
    `protect` seconds before or after a 429, oldest dropped first past `hard` in all."""
    if len(lines) <= keep:
        return lines
    refused = [t for t in (_line_time(l) for l in lines if '"status":429' in l)
               if t is not None]
    older = lines[:-keep]
    kept = []
    if refused:
        for line in older:
            t = _line_time(line)
            if t is not None and any(abs(t - r) <= protect for r in refused):
                kept.append(line)
    return (kept + lines[-keep:])[-hard:]


class RateLimitLog:
    def __init__(self, path: Path, keep: int = KEEP, clock: Callable[[], float] = time.time,
                 hard: int | None = None, slack: int | None = None):
        """keep: the newest lines always kept; hard: the most lines kept in all (default
        1.5 × keep, HARD_KEEP for KEEP); slack: lines appended between two trims (default
        keep / 20: 100 for KEEP, so the file holds 2000 to 2100 lines)."""
        self.path = Path(path)
        self.keep = keep
        self.hard = max(keep, hard if hard is not None else keep * 3 // 2)
        self.slack = max(0, min(slack if slack is not None else keep // 20,
                                self.hard - keep))
        self.clock = clock
        self._lock = threading.Lock()
        self._count: int | None = None   # lines in the file, counted once, then followed
        self._limit = keep + self.slack  # trimmed when it holds more

    def response(self, kind: str, status: int, headers: Mapping[str, str], *,
                 ip_version: str = "", body: bytes = b"", filters: int | None = None,
                 endpoint: str = "", block=None, by: str = "",
                 others: tuple[int, int] = (0, 0), asked: int | None = None) -> None:
        """filters: a search's number of filters (v0.62.5; only the number). endpoint: the
        method and path template; block: the ratelimit.Block this response set (1.0.2.3);
        others: (recent, old) requests from other tools this answer revealed (1.0.2.9);
        asked: a fetch's number of ids, for its counts (1.0.4.4, `fetch_counts`)."""
        entry = {"kind": kind, "status": status, "headers": rate_limit_headers(headers)}
        if endpoint:
            entry["endpoint"] = endpoint
        if by:
            entry["by"] = by
        if ip_version:
            entry["ip"] = ip_version
        if filters is not None:
            entry["filters"] = int(filters)
        if status == 200:
            if kind == "search":
                complexity = _json_field(body, "complexity")
                if isinstance(complexity, (int, float)):
                    entry["complexity"] = complexity
            elif kind == "fetch" and asked is not None:
                entry.update(fetch_counts(body, asked))
        else:
            entry.update(refusal_details(headers, body))
            entry["header_names"] = header_names(headers)
        recent, old = others
        if recent or old:   # 1.0.2.9: from elsewhere on this connection, marked "other"
            entry["other"] = {"recent": int(recent), "old": int(old)}
        if block is not None:   # every trade request waits until it ends
            entry["block_s"] = round(block.seconds, 1)
            entry["block_from"] = block.source
            entry["blocked_until"] = _stamp(self.clock() + block.seconds)
        self._append(entry)

    def held_back(self, kind: str, exc: RateLimited, *, by: str = "") -> None:
        """A request the limiter didn't send, with the wait it gave."""
        entry = {"kind": kind, "not_sent": True, "restricted": exc.restricted,
                 "wait_s": round(exc.retry_in, 1)}
        if exc.unknown_scope:
            entry["unknown_scope"] = True
        if by:
            entry["by"] = by
        self._append(entry)

    def no_answer(self, kind: str, endpoint: str, error: str, *, by: str = "") -> None:
        """A request that went out but got no answer (1.0.2.5): the error in a few words;
        a text that names an address is kept only as "network error"."""
        error = " ".join(str(error).split())[:120]
        if "://" in error or "pathofexile" in error.lower() or "poecdn" in error.lower():
            error = "network error"
        entry = {"kind": kind, "endpoint": endpoint, "no_answer": True, "error": error}
        if by:
            entry["by"] = by
        self._append(entry)

    def _append(self, entry: dict) -> None:
        entry = {"time": _stamp(self.clock()), **entry}
        line = json.dumps(entry, separators=(",", ":"))
        with self._lock:
            try:
                if self._count is None:   # once per run: how many lines are there
                    self._count = (self.path.read_text(encoding="utf-8").count("\n")
                                   if self.path.is_file() else 0)
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(line + "\n")   # 1.0.2.11: one line appended, not the file
                self._count += 1
                if self._count > min(self._limit, self.hard):
                    self._trim()
            except OSError:
                self._count = None   # counted again next time
                # the log is a diagnostic; a request never fails because of it

    def _trim(self) -> None:
        """Rewrite the file with `trim`'s lines (atomic); about once per `slack` requests."""
        lines = self.path.read_text(encoding="utf-8").splitlines()
        # room for `slack` more before the next trim, so the file never passes `hard`
        kept = trim(lines, self.keep, self.hard - self.slack)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("\n".join(kept) + "\n" if kept else "", encoding="utf-8", newline="\n")
        tmp.replace(self.path)
        self._count = len(kept)
        self._limit = len(kept) + self.slack
