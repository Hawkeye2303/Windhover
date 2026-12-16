"""tools/trade_probe.py: dry run sends nothing; --send sends exactly one search + one fetch."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.http import HttpResponse
from tests.pricing_fakes import FakeTransport, fixture, ok

_spec = importlib.util.spec_from_file_location(
    "trade_probe", Path(tests.__file__).resolve().parents[1] / "tools" / "trade_probe.py")
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)

LIMITS = {"X-Rate-Limit-Policy": "trade-search-request-limit", "X-Rate-Limit-Rules": "Ip",
          "X-Rate-Limit-Ip": "5:10:60", "X-Rate-Limit-Ip-State": "1:10:0"}


def run(argv, *responses):
    transport, lines = FakeTransport(*responses), []
    status = probe.run(probe.parse_args(argv + ["--no-save"]), transport, "someone@example.com",
                       out=lines.append)
    return status, transport.requests, "\n".join(lines)


class TradeProbeTests(unittest.TestCase):
    def test_dry_run_sends_nothing(self):
        status, requests, text = run([])
        self.assertEqual((status, requests), (0, []))
        self.assertIn("Dry run: nothing sent", text)
        self.assertIn("(contact: someone@example.com)", text)

    def test_send_is_exactly_one_search_and_one_fetch(self):
        status, requests, text = run(["--send"], ok(fixture("trade_search.json"), LIMITS),
                                     ok(fixture("trade_fetch.json"), LIMITS))
        self.assertEqual(status, 0)
        self.assertEqual([m for m, *_ in requests], ["POST", "GET"])
        self.assertEqual(requests[1][1].count(","), 9)           # 10 ids, one fetch
        self.assertIn("total=37", text)
        self.assertIn("x-rate-limit-ip-state: 1:10:0", text)
        self.assertNotIn("ExampleSeller", text)

    def test_no_fetch_after_a_failed_or_empty_search(self):
        status, requests, text = run(["--send"], HttpResponse(429, {"retry-after": "30"}, b""))
        self.assertEqual((status, len(requests)), (1, 1))
        self.assertIn("rate limited, retry in 30s", text)
        self.assertIn("retry-after: 30", text)
        empty = {"id": "Zz1", "result": [], "total": 0}
        status, requests, text = run(["--send"], ok(empty, LIMITS))
        self.assertEqual((status, len(requests)), (0, 1))
        self.assertIn("no fetch sent", text)

    def test_saves_raw_responses_where_asked(self):
        with tempfile.TemporaryDirectory() as d:
            args = probe.parse_args(["--send", "--save", d])
            probe.run(args, FakeTransport(ok(fixture("trade_search.json"), LIMITS),
                                          ok(fixture("trade_fetch.json"), LIMITS)),
                      "someone@example.com", out=lambda _: None)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()),
                             ["1_search.headers.json", "1_search.json",
                              "2_fetch.headers.json", "2_fetch.json"])
        self.assertEqual(probe.parse_args([]).save.parts[-2:], ("samples", "trade_probe"))

    def test_saves_what_arrived_when_stopped_early_and_never_cookies(self):
        bad = {"id": "not a valid id!", "result": ["a1"], "total": 1}
        # FakeTransport skips http._response, so the cookie reaches the probe's own filter
        search = HttpResponse(200, {"set-cookie": "POESESSID=0123abcd; path=/",
                                    **{k.lower(): v for k, v in LIMITS.items()}},
                              b'{"id": "not a valid id!", "result": ["a1"], "total": 1}')
        with tempfile.TemporaryDirectory() as d:
            lines = []
            status = probe.run(probe.parse_args(["--send", "--save", d]), FakeTransport(search),
                               "someone@example.com", out=lines.append)
            self.assertEqual(status, 1)
            self.assertIn("unexpected search id", "\n".join(lines))
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()),
                             ["1_search.headers.json", "1_search.json"])
            saved = (Path(d) / "1_search.headers.json").read_text(encoding="utf-8")
            self.assertNotIn("poesessid", saved.lower())
            self.assertIn("x-rate-limit-ip-state", saved)
            self.assertEqual(json.loads((Path(d) / "1_search.json").read_bytes()), bad)


if __name__ == "__main__":
    unittest.main()
