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
  Since 1.0.7.1 this Pacing and the request window below hold requests only with
  `RateLimiter.careful` (Settings → Trade pacing: Careful). On Standard, the trade limiter's
  default since 1.0.8, the limit is one hit under each published maximum again, without
  spacing, and the request window counts without holding.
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
  working) doesn't come from the documented per-endpoint rules, so its scope is unknown.
- Since 1.0.2.3 every restriction from the server (any 429, a Retry-After, a State above 0)
  blocks every kind of this limiter (search, fetch and the /data/ lists alike), not only the
  kind refused: GGG counts every 4xx, 429s included, toward a threshold that can restrict
  access, so nothing at all goes to the trade site while one lasts. Before, a 429 with rule
  headers blocked only its own kind (a fetch could still go during a search's block).
- The server's last reported count is the truth for each rule (1.0.2.6, the user's 429 of
  2026-12-17 00:20:30: the search answer at 00:20:24 said 4 of 5 in 10 s, other programs on
  the same connection sent more, and our own history, 3 of 5, let the next search go):
  before sending, if a rule's last reported count, plus our requests sent since that answer,
  plus this one, would reach its maximum (a margin of 1 below every limit, for other tools
  and the game on the same connection), the request waits ("shared"). The server doesn't
  say when its window clears, so it is taken to clear no sooner than one full period (+1 s)
  after the answer that reported the count. Searches and fetches are separate policies,
  each with its own counts.
- One window over every request of the limiter (1.0.2.8, `RequestWindow`, only for the trade
  site's: search, fetch and the /data/ lists together; docs/ee2-trade-study.md): the trade
  site's 10-minute blocks without rate-limit headers all came at about 33-36 trade requests
  within 10 minutes, far below every published rule. At most `cap` (30) of our requests in
  any `period` (600 s, +1 s); from `space_from` (25) a Search waits `period / cap` seconds
  per request it needs after our last request ("spaced": 40 s for a search and its fetch,
  the pace that keeps 30 in 10 minutes), and any request waits until the count leaves room
  ("window"). An extra cap: the per-rule limits, the server's counts and the blocks above
  are unchanged.
- Other tools' requests in that window (1.0.2.9, `_others_from`): on each answer, the rise of
  the server's 6-hour count (the 21600 s entry of the connection's rule, searches and fetches
  apart) since our previous answer of that kind, less our own requests of that kind since
  then, came from elsewhere on this connection. The part the server's 300 s count shows
  beyond our own requests of the last 300 s (never below 0, never above the extra rise) is
  recent: stamped at this answer, it counts in the window; the rest is older than 5 minutes
  and can't be placed: stamped one window (+1 s) before this answer, it is kept and logged
  but not counted. Nothing is added when the count fell or rose less than our own (old
  requests leaving its window), on the first answer after a start (no previous count: it is
  kept in memory only), or beyond `cap` for one answer (a reset or an odd value can't hold
  Searches for long).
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
LONG_PERIOD = 21600.0
"""The server's 6-hour count, compared between answers for other tools' requests (1.0.2.9)."""
SHORT_PERIOD = 300.0
"""The server's 5-minute count: which of those requests are recent (1.0.2.9)."""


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
    others: int = 0
    """Of `used`, requests from other tools on this connection (1.0.2.9, the request
    window's only)."""

    @property
    def fraction(self) -> float:
        return self.used / self.hits if self.hits else 0.0


@dataclass(frozen=True)
class RequestWindow:
    """One sliding window over every request of a limiter (1.0.2.8; data/trade_api.json
    "request_window"): at most `cap` in any `period` seconds, spaced from `space_from`."""
    period: float = 600.0
    space_from: int = 25
    cap: int = 30

    @classmethod
    def from_mapping(cls, d) -> "RequestWindow":
        d = d or {}
        window = cls(float(d.get("period_seconds", 600)), int(d.get("space_from", 25)),
                     int(d.get("cap", 30)))
        if not (window.period > 0 and 0 < window.space_from <= window.cap):
            raise ValueError("request_window: needs 0 < space_from <= cap and a period")
        return window

    def gap(self, need: int) -> float:
        """Seconds between our last request and an action of `need` requests once spaced:
        the pace that keeps `cap` in `period` (600 / 30 = 20 s a request)."""
        return self.period / self.cap * need


HOLD_REASONS = ("unknown", "restricted", "shared", "stop", "spacing", "window", "spaced")
"""Why a request has to wait: a 429 without rule headers; the server's restriction (429,
Retry-After, State); the server's last reported count one under a maximum (1.0.2.6); our stop
at Pacing.stop_at; our spacing from Pacing.slow_from; the request window's cap (1.0.2.8); its
spacing of Searches from space_from (1.0.2.8)."""
WINDOW_REASONS = frozenset({"window", "spaced"})
"""The request window's holds (1.0.2.8): the price window says it is spacing out searches."""


class RateLimited(Exception):
    def __init__(self, retry_in: float, reason: str = "", *, restricted: bool = True,
                 unknown_scope: bool = False, block_for: float = 0.0,
                 hold: str | None = None, standard: bool = False):
        """restricted: the server refused or restricted us (429, Retry-After, State > 0);
        False: we hold back so as not to break a limit (hit counts near the maximum).
        unknown_scope: the refusal was a 429 without the documented rate-limit headers.
        block_for: the whole length of the server's block (1.0.2.3; retry_in is what is
        left of it), 0 when not restricted. hold: why we hold back (HOLD_REASONS, 1.0.2.8:
        the request window's are worded apart), None when unknown. standard: the limiter
        paced as Trade pacing: Standard (1.0.7.1, `RateLimiter.careful` False), so a long
        block of unknown scope can suggest Careful (`suggests_careful`)."""
        self.hold = hold
        self.standard = standard
        self.retry_in = max(0.0, retry_in)
        self.restricted = restricted
        self.unknown_scope = unknown_scope
        self.block_for = max(self.retry_in, block_for) if restricted else 0.0
        wait = math.ceil(self.retry_in)
        super().__init__(reason or (f"rate limited, retry in {wait}s" if restricted
                                    else f"near the rate limit, next request in {wait}s"))


    @property
    def suggests_careful(self) -> bool:
        """1.0.7.1: a block of about 10 minutes without rate-limit headers while on Standard
        (the message then suggests Trade pacing: Careful)."""
        return suggests_careful(self.standard, self.unknown_scope, self.block_for)


CAREFUL_HINT_FROM = 540.0
"""1.0.7.1: an unknown-scope block at least this long (s) counts as "a 10-minute block" (the
ones seen were 600 s; a 429 with no timing at all is 60 s, UNKNOWN_RESTRICTION)."""


def suggests_careful(standard: bool, unknown_scope: bool, block_for: float) -> bool:
    """Whether a block's message adds the hint to try Trade pacing: Careful (1.0.7.1)."""
    return bool(standard and unknown_scope and block_for >= CAREFUL_HINT_FROM)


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


@dataclass(frozen=True)
class Block:
    """A restriction one response set (1.0.2.3, for the log): its length and where the
    length came from: "retry-after", "state" (the State's third number) or "default" (a
    429 that gave neither: UNKNOWN_RESTRICTION)."""
    seconds: float
    source: str


@dataclass(frozen=True)
class Reported:
    """One rule's count as the server last reported it (1.0.2.6)."""
    hits: int
    """Hits the server counted in the window, ours and everyone's on this connection."""
    period: float
    maximum: int
    at: float
    """When the answer that reported it arrived (monotonic time)."""


@dataclass
class _Bucket:
    limits: tuple[Limit, ...]
    sent: deque = field(default_factory=deque)   # monotonic times of requests (incl. server-reported)
    blocked_until: float = 0.0
    blocked_for: float = 0.0
    """The whole length of the block that set blocked_until (1.0.2.3)."""
    policy: str | None = None
    reported: tuple = ()
    """Reported per rule window, from the last answer with a State (1.0.2.6)."""
    own: deque = field(default_factory=deque)
    """Monotonic times of our own requests of this kind only (1.0.2.9: `sent` also holds
    the server's extra hits)."""
    long_seen: tuple | None = None
    """(hits, monotonic time) of the server's 6-hour count in our previous answer of this
    kind (1.0.2.9); in memory only, so the first answer after a start adds nothing."""
    last_others: tuple = (0, 0)
    """(recent, old) other requests the last answer revealed (1.0.2.9, for the log)."""


class RateLimiter:
    def __init__(self, defaults: Mapping[str, tuple[Limit, ...]] | None = None,
                 clock: Callable[[], float] = time.monotonic, pacing: Pacing | None = None,
                 window: RequestWindow | None = None):
        """defaults: limits per kind to use until the server has told us its own.
        window: the cap over every request of this limiter (1.0.2.8; the trade site's only)."""
        self._clock = clock
        self.window = window
        self._all: deque = deque()
        """Monotonic times of every request of any kind, for `window` (ours only)."""
        self._others: deque = deque()
        """Monotonic stamps of other tools' requests seen in the server's counts (1.0.2.9),
        for `window`; kept two windows long, counted only within one."""
        self._defaults = dict(defaults or {})
        self._buckets: dict[str, _Bucket] = {}
        self.pacing = pacing or Pacing()
        self.careful = True
        """1.0.7.1, Settings → League and price checks → Trade pacing: True ("Careful", as up
        to 1.0.7): our Pacing (spacing from slow_from, the stop at stop_at) and the request
        window's cap and spacing hold requests. False ("Standard", the trade limiter's
        default since 1.0.8): only the server's published rules, one hit under each maximum,
        plus the server's reported count (`shared`) and every block; the request window is
        still counted (its count and other tools' requests are kept and saved), it just
        holds nothing. Other limiters (exchange, icons, names) keep True."""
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

    def _blocked_until(self) -> tuple[float, float]:
        """(until, whole length) of the longest server restriction of any kind."""
        until, length = 0.0, 0.0
        for bucket in self._buckets.values():
            if bucket.blocked_until > until:
                until, length = bucket.blocked_until, bucket.blocked_for
        return until, length

    def restricted_for(self, kind: str = "") -> float:
        """Seconds the server's restriction (429, Retry-After, State) still lasts; 0 = none.
        Since 1.0.2.3 a restriction of any kind counts for every kind (`kind` is kept for the
        callers)."""
        with self._lock:
            until = max(self._blocked_until()[0], self.unknown_until)
            return max(0.0, until - self._clock())

    def block(self) -> tuple[float, float]:
        """(seconds left, whole length) of the server's restriction that blocks every
        request now; (0, 0) when there is none. One source for every message and countdown
        about it (1.0.2.4)."""
        with self._lock:
            now = self._clock()
            until, length = self._blocked_until()
            if self.unknown_until > until:   # a state saved before 1.0.2.3
                until, length = self.unknown_until, 0.0
            left = max(0.0, until - now)
            return (left, max(left, length)) if left > 0 else (0.0, 0.0)

    def unknown_scope_for(self) -> float:
        """Seconds a 429 without rule headers still blocks every kind; 0 = none."""
        return max(0.0, self.unknown_until - self._clock())

    def refusal(self, kind: str, wait: float, hold: str | None = None) -> RateLimited:
        """The exception for a request of this kind that would have to wait `wait` s."""
        return RateLimited(wait, restricted=self.restricted_for(kind) > 0,
                           unknown_scope=self.unknown_scope_for() > 0,
                           block_for=self.block()[1], hold=hold, standard=not self.careful)

    # ---- the request window (1.0.2.8) ----

    def _window_parts(self, now: float) -> tuple[list[float], list[float]]:
        """(ours, other tools') requests of any kind still in the window (pruning older)."""
        if self.window is None:
            return [], []
        span = self.window.period + SAFETY_PERIOD
        while self._all and self._all[0] <= now - span:
            self._all.popleft()
        while self._others and self._others[0] <= now - 2 * span:
            self._others.popleft()
        return ([t for t in self._all if t > now - span],
                [t for t in self._others if t > now - span])

    def _window_recent(self, now: float) -> list[float]:
        """Every request in the window, ours and other tools' (1.0.2.9), oldest first."""
        ours, others = self._window_parts(now)
        return sorted(ours + others)

    def window_usage(self) -> Usage | None:
        """The request window's count now ("12 of 30 requests in 10 min"), with how many of
        them came from other tools (1.0.2.9); None without a window."""
        if self.window is None:
            return None
        with self._lock:
            ours, others = self._window_parts(self._clock())
        return Usage("all", len(ours) + len(others), self.window.cap, self.window.period,
                     len(others))

    def others_seen(self, kind: str) -> tuple[int, int]:
        """(recent, old) requests from elsewhere that the last answer of this kind revealed
        (1.0.2.9, for the log line)."""
        with self._lock:
            return self._bucket(kind).last_others

    def _others_from(self, bucket: _Bucket, rules, now: float) -> None:
        """1.0.2.9: other tools' requests from the rise of the server's 6-hour count (the
        module's docstring). Only with a request window (the trade site's limiter)."""
        bucket.last_others = (0, 0)
        if self.window is None:
            return
        named = sorted(rules, key=lambda r: r.rule.lower() != "ip")   # the connection's rule
        counts = {}
        for rule in named:   # both counts from the same rule
            counts = {limit.period: state.hits
                      for limit, state in zip(rule.limits, rule.states)}
            if LONG_PERIOD in counts:
                break
        if LONG_PERIOD not in counts:
            return
        long_now, previous = counts[LONG_PERIOD], bucket.long_seen
        bucket.long_seen = (long_now, now)
        if previous is None:   # the first answer after a start: nothing to compare
            return
        ours_since = sum(1 for t in bucket.own if t > previous[1])
        extra = min(long_now - previous[0] - ours_since, self.window.cap)
        if extra <= 0:   # it fell, or rose less than ours: old requests left its window
            return
        recent = 0
        if SHORT_PERIOD in counts:
            ours_short = sum(1 for t in bucket.own if t > now - SHORT_PERIOD)
            recent = min(max(0, counts[SHORT_PERIOD] - ours_short), extra)
        old = extra - recent
        older = now - (self.window.period + SAFETY_PERIOD)   # outside the window
        self._others.extend([older] * old + [now] * recent)
        self._others = deque(sorted(self._others))
        bucket.last_others = (recent, old)

    def window_hold(self, need: int = 1, spaced: bool = False) -> tuple[float, str | None]:
        """(seconds until `need` requests may go within the request window, "window" or
        "spaced" or None). The cap: the count plus `need` never passes `cap` in `period`
        (+1 s). spaced (a Search): from `space_from`, `gap(need)` after our last request."""
        if self.window is None or not self.careful:   # 1.0.7.1: Standard has no cap
            return 0.0, None
        with self._lock:
            now = self._clock()
            recent = self._window_recent(now)
            waits = [(0.0, None)]
            over = len(recent) + need - self.window.cap
            if over > 0:   # the oldest `over` must leave first
                leaves = recent[min(over, len(recent)) - 1] if recent else now
                waits.append((leaves + self.window.period + SAFETY_PERIOD - now, "window"))
            if spaced and recent and len(recent) >= self.window.space_from:
                waits.append((recent[-1] + self.window.gap(need) - now, "spaced"))
            wait, reason = max(waits, key=lambda w: w[0])
            return (wait, reason) if wait > 0 else (0.0, None)

    def _recent(self, bucket: _Bucket, now: float) -> None:
        longest = max((l.period for l in bucket.limits), default=0.0) + SAFETY_PERIOD
        while bucket.sent and bucket.sent[0] <= now - longest:
            bucket.sent.popleft()
        keep = max(longest, LONG_PERIOD + SAFETY_PERIOD)
        while bucket.own and bucket.own[0] <= now - keep:
            bucket.own.popleft()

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
            waits: list[tuple[float, str]] = [   # a restriction of any kind blocks all
                (self.unknown_until - now, "unknown"),
                (self._blocked_until()[0] - now, "restricted")]
            self._recent(bucket, now)
            spacing = 0.0
            for limit in bucket.limits:
                window = limit.period + SAFETY_PERIOD
                recent = [t for t in bucket.sent if t > now - window]
                allowed = (self.pacing.allowed(limit.hits) if self.careful
                           else max(1, limit.hits - 1))   # 1.0.7.1 Standard: the margin of 1
                if len(recent) >= allowed:
                    # wait until enough of the oldest requests have left the window
                    oldest_needed = recent[len(recent) - allowed]
                    waits.append((oldest_needed + window - now, "stop"))
                if self.careful:   # Standard: no spacing of ours
                    spacing = max(spacing, self.pacing.spacing(len(recent) / limit.hits)
                                  if limit.hits else 0.0)
            if spacing and bucket.sent:
                waits.append((bucket.sent[-1] + spacing - now, "spacing"))
            waits.append(self._shared_wait(bucket, now))
            waits.append(self.window_hold(1))   # 1.0.2.8: the cap holds every kind
            wait, reason = max(waits, key=lambda w: w[0])
            return (wait, reason) if wait > 0 else (0.0, None)

    def _shared_wait(self, bucket: _Bucket, now: float) -> tuple[float, str]:
        """(seconds, "shared"): until no rule's last reported count, plus our requests since
        its answer, plus this one, reaches the rule's maximum (1.0.2.6)."""
        wait = 0.0
        for rule in bucket.reported:
            clears = rule.at + rule.period + SAFETY_PERIOD
            if clears <= now:
                continue
            known = rule.hits + sum(1 for t in bucket.sent if t > rule.at)
            if known + 1 >= rule.maximum:   # one under the maximum at most
                wait = max(wait, clears - now)
        return wait, "shared"

    def wait_time(self, kind: str) -> float:
        """Seconds until a request of this kind may be sent (0 = now)."""
        return self.hold(kind)[0]

    def record_request(self, kind: str) -> None:
        """Call right before sending."""
        with self._lock:
            now = self._clock()
            bucket = self._bucket(kind)
            bucket.sent.append(now)
            bucket.own.append(now)
            if self.window is not None:
                self._all.append(now)
        self._changed()

    def update(self, kind: str, status: int, headers: Mapping[str, str]) -> Block | None:
        """Learn from a response: the server's limits, its hit counts and any restriction.
        Returns the restriction this response set (None: none)."""
        with self._lock:
            block = self._update(kind, status, headers)
        self._changed()
        return block

    def _update(self, kind: str, status: int, headers: Mapping[str, str]) -> Block | None:
        now = self._clock()
        bucket = self._bucket(kind)
        policy, rules = parse_headers(headers)
        if policy:
            bucket.policy = policy
        if rules:
            bucket.limits = tuple(l for r in rules for l in r.limits)
            reported = tuple(Reported(state.hits, limit.period, limit.hits, now)
                             for r in rules for limit, state in zip(r.limits, r.states)
                             if limit.hits > 0)
            if reported:   # the newest answer's counts replace the older ones
                bucket.reported = reported
        self._others_from(bucket, rules, now)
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
        source = "retry-after" if retry_after and retry_after >= restricted else "state"
        if status == 429 and block <= 0:
            block, source = UNKNOWN_RESTRICTION, "default"
        if block > 0 and now + block > bucket.blocked_until:
            bucket.blocked_until, bucket.blocked_for = now + block, block
        if status == 429 and not rules:   # not from the documented rules: scope unknown
            self.unknown_until = max(self.unknown_until, now + block)
        return Block(block, source) if block > 0 else None

    def acquire(self, kind: str, max_wait: float,
                sleep: Callable[[float], None] = time.sleep,
                on_wait: Callable[[float], None] | None = None) -> None:
        """Wait (up to max_wait seconds) until a request may be sent, then record it.

        Longer waits raise RateLimited so the caller can show "rate limited, retry in Xs"
        instead of blocking. Called only for a request the maintainer asked for."""
        wait, reason = self.hold(kind)
        if wait > max_wait:
            raise self.refusal(kind, wait, reason)
        if wait > 0:
            if on_wait is not None:
                on_wait(wait)
            sleep(wait)
            wait, reason = self.hold(kind)
            if wait > 0:   # e.g. the clock didn't advance as expected: don't send early
                raise self.refusal(kind, wait, reason)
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
                    if bucket.blocked_until > now else 0,
                    "blocked_for": round(bucket.blocked_for, 3)
                    if bucket.blocked_until > now else 0,
                    "reported": [[r.hits, r.period, r.maximum, round(r.at + offset, 3)]
                                 for r in bucket.reported
                                 if r.at + r.period + SAFETY_PERIOD > now],
                    "own": [round(t + offset, 3) for t in bucket.own]}   # 1.0.2.9
            out = {"version": 1, "kinds": kinds,
                   "unknown_until": round(self.unknown_until + offset, 3)
                   if self.unknown_until > now else 0}
            if self.window is not None:   # 1.0.2.8; 1.0.2.7 and older ignore the key
                ours, _ = self._window_parts(now)
                out["all"] = [round(t + offset, 3) for t in ours]
                out["others"] = [round(t + offset, 3) for t in self._others]   # 1.0.2.9
            return out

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
                    blocked_for = float(saved.get("blocked_for") or 0)
                except (TypeError, ValueError):
                    continue
                bucket.sent = deque(sorted(list(bucket.sent) + sent))
                try:   # 1.0.2.9; older files have none: their own requests aren't known
                    own = [float(t) - offset for t in saved.get("own") or ()
                           if float(t) <= wall_now + 1]
                except (TypeError, ValueError):
                    own = []
                bucket.own = deque(sorted(list(bucket.own) + own))
                self._recent(bucket, now)
                if blocked > bucket.blocked_until:
                    bucket.blocked_until, bucket.blocked_for = blocked, blocked_for
                try:
                    reported = tuple(Reported(int(h), float(p), int(m), float(a) - offset)
                                     for h, p, m, a in saved.get("reported") or ())
                except (TypeError, ValueError):
                    reported = ()
                if reported and not bucket.reported:
                    bucket.reported = reported
            try:
                self.unknown_until = max(self.unknown_until,
                                         float(data.get("unknown_until") or 0) - offset)
            except (TypeError, ValueError):
                pass
            if self.window is not None:   # 1.0.2.8
                if "all" in data:
                    times = data.get("all") or ()
                else:   # a file from before 1.0.2.8: every kind's saved times (they can
                    times = [t for saved in (data.get("kinds") or {}).values()   # hold the
                             if isinstance(saved, Mapping)                       # server's
                             for t in saved.get("sent") or ()]                   # extra hits:
                try:                                                             # more, never
                    saved = [float(t) - offset for t in times if float(t) <= wall_now + 1]
                except (TypeError, ValueError):                                  # fewer)
                    saved = []
                self._all = deque(sorted(list(self._all) + saved))
                try:   # 1.0.2.9: other tools' requests
                    others = [float(t) - offset for t in data.get("others") or ()
                              if float(t) <= wall_now + 1]
                except (TypeError, ValueError):
                    others = []
                self._others = deque(sorted(list(self._others) + others))
                self._window_parts(now)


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
