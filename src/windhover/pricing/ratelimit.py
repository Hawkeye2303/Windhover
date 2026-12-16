"""Client-side rate limiting that obeys GGG's X-Rate-Limit-* and Retry-After headers.

Header format (docs/research/trade-api.md, section "Rate limits"):
    X-Rate-Limit-Policy: trade-search-request-limit
    X-Rate-Limit-Rules: Ip
    X-Rate-Limit-Ip: 5:10:60,15:60:300,30:300:1800          max hits : period s : restriction s
    X-Rate-Limit-Ip-State: 1:10:0,1:60:0,1:300:0             hits now : period s : restricted s left
    Retry-After: 60                                          only with 429 (or when restricted)

How it is obeyed:
- Every request we send is remembered per endpoint kind ("search", "fetch", ...). Before the
  next one, `wait_time` says how long until every known limit allows it, with a margin that
  leaves room for the user's browser on the same IP (Pacing, data/trade_api.json "pacing",
  since v0.23.0; decided by the maintainer 2026-12-07):
  - from `slow_from` (half) of any window's maximum, requests are spaced out progressively:
    the next waits up to `spacing_max` seconds after the previous one of its kind;
  - at `stop_at` (80 %) of any window's maximum we hold back until enough hits have left it
    (before v0.23.0: one hit under the maximum). Periods count one second longer.
- After each response the limits are replaced by the server's, and the server's hit counts
  win when they are higher than ours (another tool on the same IP, e.g. a browser tab). The
  server doesn't say when those hits happened; the nested windows bound it: a hit counted in
  the 300 s window but not in the 60 s one is at least 60 s old. Each such hit is placed at
  the latest time it can have happened, so the wait is an upper bound, never too short.
- Only these count as a restriction (the server refuses requests): a 429, a Retry-After
  header, or a State whose third number is above 0. The third number of the rule itself
  (`X-Rate-Limit-Ip: 15:60:300`) is the penalty the server *would* give if the limit were
  broken: it never blocks anything here.
- A 429 without any X-Rate-Limit-* rule (2026-12-07: a fetch answered 429, Retry-After 600,
  no rule headers, with every documented count far below its maximum, and the browser kept
  working) doesn't come from the documented per-endpoint rules, so its scope is unknown: it
  blocks every kind of this limiter (search and fetch alike), not only the one refused.
- Nothing here retries a refused request. The caller gets RateLimited, which says whether
  the server restricted us ("rate limited, retry in Xs") or we are holding back to stay
  under a limit ("near the rate limit, next request in Xs").
"""
import json
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

SAFETY_PERIOD = 1.0
"""Seconds added to every period: the server's window may start a little before ours."""
UNKNOWN_RESTRICTION = 60.0
"""Block this long after a 429 that carries no Retry-After and no restriction state."""


@dataclass(frozen=True)
class Pacing:
    """How close to the server's limits we go (data/trade_api.json "pacing"). Fractions of
    each window's maximum number of hits."""
    show_from: float = 0.5
    """The price window shows the budget ("18 of 30 searches in 5 min") from here."""
    amber_from: float = 0.65
    slow_from: float = 0.5
    """Requests are spaced out from here, progressively up to stop_at."""
    stop_at: float = 0.8
    """Hold back at this share of any window (leaves room for the browser on the same IP)."""
    spacing_max: float = 6.0
    """Seconds between two requests of a kind when a window is at stop_at."""

    @classmethod
    def from_mapping(cls, d) -> "Pacing":
        d = d or {}
        return cls(float(d.get("show_from", 0.5)), float(d.get("amber_from", 0.65)),
                   float(d.get("slow_from", 0.5)), float(d.get("stop_at", 0.8)),
                   float(d.get("spacing_max_seconds", 6.0)))

    def allowed(self, hits: int) -> int:
        """Hits of a window we use at most (at least 1)."""
        return max(1, math.floor(hits * self.stop_at + 1e-9))

    def spacing(self, fraction: float) -> float:
        """Seconds the next request waits after the previous one at this share used."""
        if fraction <= self.slow_from or self.stop_at <= self.slow_from:
            return 0.0
        return self.spacing_max * min(1.0, (fraction - self.slow_from)
                                      / (self.stop_at - self.slow_from))


@dataclass(frozen=True)
class Usage:
    """One window of a kind: hits counted now (ours and the server's), its maximum."""
    kind: str
    used: int
    hits: int
    period: float

    @property
    def fraction(self) -> float:
        return self.used / self.hits if self.hits else 0.0


HOLD_REASONS = ("unknown", "restricted", "stop", "spacing")
"""Why a request has to wait: a 429 without rule headers; the server's restriction (429,
Retry-After, State); our stop at Pacing.stop_at; our spacing from Pacing.slow_from."""


class RateLimited(Exception):
    def __init__(self, retry_in: float, reason: str = "", *, restricted: bool = True,
                 unknown_scope: bool = False):
        """restricted: the server refused or restricted us (429, Retry-After, State > 0);
        False: we hold back so as not to break a limit (hit counts near the maximum).
        unknown_scope: the refusal was a 429 without the documented rate-limit headers."""
        self.retry_in = max(0.0, retry_in)
        self.restricted = restricted
        self.unknown_scope = unknown_scope
        wait = math.ceil(self.retry_in)
        super().__init__(reason or (f"rate limited, retry in {wait}s" if restricted
                                    else f"near the rate limit, next request in {wait}s"))


@dataclass(frozen=True)
class Limit:
    hits: int
    period: float
    restriction: float


@dataclass(frozen=True)
class LimitState:
    hits: int
    period: float
    restricted: float
    """Seconds of active restriction left (0 = not restricted)."""


@dataclass(frozen=True)
class RuleLimits:
    rule: str
    limits: tuple[Limit, ...]
    states: tuple[LimitState, ...]


def _triples(text: str | None) -> list[tuple[int, float, float]]:
    out = []
    for part in (text or "").split(","):
        bits = part.strip().split(":")
        if len(bits) != 3:
            continue
        try:
            out.append((int(bits[0]), float(bits[1]), float(bits[2])))
        except ValueError:
            continue
    return out


def parse_headers(headers: Mapping[str, str]) -> tuple[str | None, list[RuleLimits]]:
    """(policy name, rules) from a response's headers (names lower-cased)."""
    policy = headers.get("x-rate-limit-policy")
    rules = []
    for rule in (headers.get("x-rate-limit-rules") or "").split(","):
        rule = rule.strip()
        if not rule:
            continue
        limits = tuple(Limit(*t) for t in _triples(headers.get(f"x-rate-limit-{rule.lower()}")))
        states = tuple(LimitState(*t) for t in
                       _triples(headers.get(f"x-rate-limit-{rule.lower()}-state")))
        if limits:
            rules.append(RuleLimits(rule, limits, states))
    return policy, rules


def parse_retry_after(value: str | None) -> float | None:
    """Retry-After in seconds (GGG sends seconds; an HTTP date is not expected)."""
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except ValueError:
        return None


def parse_limit_text(text: str) -> tuple[Limit, ...]:
    """'5:10:60,15:60:300' -> Limits (for defaults from data/trade_api.json)."""
    return tuple(Limit(*t) for t in _triples(text))


@dataclass
class _Bucket:
    limits: tuple[Limit, ...]
    sent: deque = field(default_factory=deque)   # monotonic times of requests (incl. server-reported)
    blocked_until: float = 0.0
    policy: str | None = None


class RateLimiter:
    def __init__(self, defaults: Mapping[str, tuple[Limit, ...]] | None = None,
                 clock: Callable[[], float] = time.monotonic, pacing: Pacing | None = None):
        """defaults: limits per kind to use until the server has told us its own."""
        self._clock = clock
        self._defaults = dict(defaults or {})
        self._buckets: dict[str, _Bucket] = {}
        self.pacing = pacing or Pacing()
        self.unknown_until = 0.0
        """Until when a 429 without rule headers blocks every kind (monotonic time)."""
        self.on_change: Callable[[], None] | None = None
        """Called after a request was recorded or a response learnt from (to save the
        state, so a restart keeps the hits and any restriction)."""
        self._lock = threading.RLock()   # the UI reads usage while a worker sends

    def _bucket(self, kind: str) -> _Bucket:
        bucket = self._buckets.get(kind)
        if bucket is None:
            bucket = self._buckets[kind] = _Bucket(self._defaults.get(kind, ()))
        return bucket

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def restricted_for(self, kind: str) -> float:
        """Seconds the server's restriction (429, Retry-After, State) still lasts; 0 = none."""
        with self._lock:
            until = max(self._bucket(kind).blocked_until, self.unknown_until)
            return max(0.0, until - self._clock())

    def unknown_scope_for(self) -> float:
        """Seconds a 429 without rule headers still blocks every kind; 0 = none."""
        return max(0.0, self.unknown_until - self._clock())

    def refusal(self, kind: str, wait: float) -> RateLimited:
        """The exception for a request of this kind that would have to wait `wait` s."""
        return RateLimited(wait, restricted=self.restricted_for(kind) > 0,
                           unknown_scope=self.unknown_scope_for() > 0)

    def _recent(self, bucket: _Bucket, now: float) -> None:
        longest = max((l.period for l in bucket.limits), default=0.0) + SAFETY_PERIOD
        while bucket.sent and bucket.sent[0] <= now - longest:
            bucket.sent.popleft()

    def usage(self, kind: str) -> list[Usage]:
        """Every known window of this kind with the hits counted in it now."""
        with self._lock:
            now = self._clock()
            bucket = self._bucket(kind)
            self._recent(bucket, now)
            return [Usage(kind, sum(1 for t in bucket.sent if t > now - (l.period + SAFETY_PERIOD)),
                          l.hits, l.period) for l in bucket.limits]

    def hold(self, kind: str) -> tuple[float, str | None]:
        """(seconds until a request of this kind may be sent, why: one of HOLD_REASONS or
        None when it may go now)."""
        with self._lock:
            now = self._clock()
            bucket = self._bucket(kind)
            waits: list[tuple[float, str]] = [
                (self.unknown_until - now, "unknown"),
                (bucket.blocked_until - now, "restricted")]
            self._recent(bucket, now)
            spacing = 0.0
            for limit in bucket.limits:
                window = limit.period + SAFETY_PERIOD
                recent = [t for t in bucket.sent if t > now - window]
                allowed = self.pacing.allowed(limit.hits)
                if len(recent) >= allowed:
                    # wait until enough of the oldest requests have left the window
                    oldest_needed = recent[len(recent) - allowed]
                    waits.append((oldest_needed + window - now, "stop"))
                spacing = max(spacing, self.pacing.spacing(len(recent) / limit.hits)
                              if limit.hits else 0.0)
            if spacing and bucket.sent:
                waits.append((bucket.sent[-1] + spacing - now, "spacing"))
            wait, reason = max(waits, key=lambda w: w[0])
            return (wait, reason) if wait > 0 else (0.0, None)

    def wait_time(self, kind: str) -> float:
        """Seconds until a request of this kind may be sent (0 = now)."""
        return self.hold(kind)[0]

    def record_request(self, kind: str) -> None:
        """Call right before sending."""
        with self._lock:
            self._bucket(kind).sent.append(self._clock())
        self._changed()

    def update(self, kind: str, status: int, headers: Mapping[str, str]) -> None:
        """Learn from a response: the server's limits, its hit counts and any restriction."""
        with self._lock:
            self._update(kind, status, headers)
        self._changed()

    def _update(self, kind: str, status: int, headers: Mapping[str, str]) -> None:
        now = self._clock()
        bucket = self._bucket(kind)
        policy, rules = parse_headers(headers)
        if policy:
            bucket.policy = policy
        if rules:
            bucket.limits = tuple(l for r in rules for l in r.limits)
        restricted = 0.0   # only the State's third number; the rule's own is a penalty size
        for rule in rules:
            shorter = None   # the next shorter window of this rule
            for limit, state in sorted(zip(rule.limits, rule.states), key=lambda p: p[0].period):
                restricted = max(restricted, state.restricted)
                window = limit.period + SAFETY_PERIOD
                ours = sum(1 for t in bucket.sent if t > now - window)
                # hits we didn't send (e.g. the browser): those the shorter window didn't
                # count are older than it, so they are placed just outside it
                stamp = now if shorter is None else now - (shorter + SAFETY_PERIOD)
                bucket.sent.extend([stamp] * max(0, state.hits - ours))
                shorter = limit.period
            bucket.sent = deque(sorted(bucket.sent))
        retry_after = parse_retry_after(headers.get("retry-after"))
        block = max(restricted, retry_after or 0.0)
        if status == 429 and block <= 0:
            block = UNKNOWN_RESTRICTION
        if block > 0:
            bucket.blocked_until = max(bucket.blocked_until, now + block)
        if status == 429 and not rules:   # not from the documented rules: scope unknown
            self.unknown_until = max(self.unknown_until, now + block)

    def acquire(self, kind: str, max_wait: float,
                sleep: Callable[[float], None] = time.sleep,
                on_wait: Callable[[float], None] | None = None) -> None:
        """Wait (up to max_wait seconds) until a request may be sent, then record it.

        Longer waits raise RateLimited so the caller can show "rate limited, retry in Xs"
        instead of blocking. Called only for a request the maintainer asked for."""
        wait = self.wait_time(kind)
        if wait > max_wait:
            raise self.refusal(kind, wait)
        if wait > 0:
            if on_wait is not None:
                on_wait(wait)
            sleep(wait)
            wait = self.wait_time(kind)
            if wait > 0:   # e.g. the clock didn't advance as expected: don't send early
                raise self.refusal(kind, wait)
        self.record_request(kind)

    def status(self, kind: str) -> str:
        """Short user-facing state, e.g. "ready" or "rate limited, retry in 42s"."""
        wait = self.wait_time(kind)
        return "ready" if wait <= 0 else str(self.refusal(kind, wait))

    # ---- kept across an app restart (userdata/trade_rate_state.json) ----

    def snapshot(self, wall_now: float) -> dict:
        """The hits and restrictions as wall-clock times (no requests, URLs or items)."""
        with self._lock:
            now = self._clock()
            offset = wall_now - now
            kinds = {}
            for kind, bucket in self._buckets.items():
                self._recent(bucket, now)
                kinds[kind] = {
                    "limits": ",".join(f"{l.hits}:{l.period:g}:{l.restriction:g}"
                                       for l in bucket.limits),
                    "policy": bucket.policy,
                    "sent": [round(t + offset, 3) for t in bucket.sent],
                    "blocked_until": round(bucket.blocked_until + offset, 3)
                    if bucket.blocked_until > now else 0}
            return {"version": 1, "kinds": kinds,
                    "unknown_until": round(self.unknown_until + offset, 3)
                    if self.unknown_until > now else 0}

    def restore(self, data: Mapping, wall_now: float) -> None:
        """Take over a snapshot saved before a restart (bad entries are skipped)."""
        if not isinstance(data, Mapping) or data.get("version") != 1:
            return
        with self._lock:
            now = self._clock()
            offset = wall_now - now
            for kind, saved in (data.get("kinds") or {}).items():
                if not isinstance(saved, Mapping):
                    continue
                bucket = self._bucket(str(kind))
                limits = parse_limit_text(str(saved.get("limits") or ""))
                if limits:
                    bucket.limits = limits
                if saved.get("policy"):
                    bucket.policy = str(saved["policy"])
                try:
                    sent = sorted(float(t) - offset for t in saved.get("sent") or ()
                                  if float(t) <= wall_now + 1)
                    blocked = float(saved.get("blocked_until") or 0) - offset
                except (TypeError, ValueError):
                    continue
                bucket.sent = deque(sorted(list(bucket.sent) + sent))
                self._recent(bucket, now)
                bucket.blocked_until = max(bucket.blocked_until, blocked)
            try:
                self.unknown_until = max(self.unknown_until,
                                         float(data.get("unknown_until") or 0) - offset)
            except (TypeError, ValueError):
                pass


class LimiterStateFile:
    """userdata/trade_rate_state.json: a limiter's hits and restrictions, written after each
    request and response, read when the trade client is built. Atomic; never fatal."""

    def __init__(self, path, wall_clock: Callable[[], float] = time.time):
        from pathlib import Path
        self.path = Path(path)
        self.wall_clock = wall_clock
        self._lock = threading.Lock()

    def load_into(self, limiter: RateLimiter) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        limiter.restore(data, self.wall_clock())

    def save(self, limiter: RateLimiter) -> None:
        data = limiter.snapshot(self.wall_clock())
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
                tmp.replace(self.path)
            except OSError:
                pass   # a request never fails because the state couldn't be saved

    def attach(self, limiter: RateLimiter) -> None:
        """Load the saved state and save on every change from now on."""
        self.load_into(limiter)
        limiter.on_change = lambda: self.save(limiter)
