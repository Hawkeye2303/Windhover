"""Test helpers for pricing: a transport that never touches the network."""
import json

import tests
from windhover.pricing.http import ALLOWED_HOSTS, HttpResponse, check_request

PRICING = tests.FIXTURES / "pricing"
UA = "Windhover/test (contact: someone@example.com)"


def fixture(name: str):
    return json.loads((PRICING / name).read_text(encoding="utf-8"))


def ok(data, headers=None, status=200) -> HttpResponse:
    return HttpResponse(status, {k.lower(): v for k, v in (headers or {}).items()},
                        json.dumps(data).encode("utf-8"))


class FakeTransport:
    """Answers from a queue of responses; records every request; applies the real guards
    (allowed host, User-Agent present, no cookies/POESESSID) like UrllibTransport does."""

    def __init__(self, *responses, extra_hosts=()):
        self.responses = list(responses)
        self.requests: list[tuple[str, str, dict, bytes | None]] = []
        self.allowed = ALLOWED_HOSTS | frozenset(extra_hosts)

    def send(self, method, url, headers, body):
        check_request(url, headers, self.allowed)
        self.requests.append((method, url, dict(headers), body))
        if not self.responses:
            raise AssertionError(f"unexpected request: {method} {url}")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class OfflineTransport:
    """A network that is down: applies the real guards, records every request and answers
    each with the HttpError a failed connection gives (v0.46.2, review R-1). For tests that
    build the whole app but don't test pricing: the exchange price and item pictures the app
    asks for on its own path fail quietly, as offline, and nothing leaves the machine."""

    def __init__(self):
        self.requests: list[tuple[str, str]] = []

    def send(self, method, url, headers, body):
        from windhover.pricing.http import HttpError
        check_request(url, headers, ALLOWED_HOSTS)
        self.requests.append((method, url))
        raise HttpError("network error: offline (test)")


class Clock:
    def __init__(self, t: float = 1_796_430_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds
