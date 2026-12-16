"""First real trade request, run together with the user: exactly ONE search + ONE fetch.

    .venv\\Scripts\\python tools\\trade_probe.py                 # dry run: prints what would be sent
    .venv\\Scripts\\python tools\\trade_probe.py --send          # sends it (search, then one fetch)

Options: --league (default Forbidden Rites), --name/--type (default the unique Mageblood,
Utility Belt: found 6,527 listings on 2026-12-05; Tabula Rasa / Simple Robe was refused with
"Unknown item base type"), --save DIR to keep the raw responses
(default samples/trade_probe/, git-ignored: listings contain other players' account names;
make sanitised test fixtures from them, never commit them as they are).

Goes through the app's own TradeClient, so the real User-Agent (with the contact from
Settings), host check, no-cookie rule and rate limiter all apply. Prints each response's
status, its X-Rate-Limit-* / Retry-After headers and the result count. Never retries: if
the search fails or finds nothing, no fetch is sent. Responses received are saved even when
the probe stops early; cookie headers are never saved (http.py drops them anyway).
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.config.settings import Settings  # noqa: E402
from windhover.pricing.http import HttpResponse, UrllibTransport, user_agent  # noqa: E402
from windhover.pricing.ratelimit import RateLimited  # noqa: E402
from windhover.pricing.trade import TradeClient, TradeError, unique_query  # noqa: E402

RATE_HEADERS = ("x-rate-limit-policy", "x-rate-limit-rules", "retry-after")


class Recorder:
    """Passes requests to the real transport and keeps each response for printing."""

    def __init__(self, inner):
        self.inner = inner
        self.exchanges: list[tuple[str, str, HttpResponse]] = []

    def send(self, method, url, headers, body):
        resp = self.inner.send(method, url, headers, body)
        self.exchanges.append((method, url, resp))
        return resp


def rate_headers(resp: HttpResponse) -> dict[str, str]:
    return {k: v for k, v in sorted(resp.headers.items())
            if k in RATE_HEADERS or k.startswith("x-rate-limit-")}


def report(method: str, url: str, resp: HttpResponse, out=print) -> None:
    out(f"\n{method} {url}\n  HTTP {resp.status}")
    for k, v in rate_headers(resp).items():
        out(f"  {k}: {v}")
    if not rate_headers(resp):
        out("  (no rate-limit headers)")


def run(args, transport, contact: str, out=print) -> int:
    query = unique_query(args.name, args.type)
    recorder = Recorder(transport)
    client = TradeClient(recorder, lambda: user_agent(contact))
    query.validate(client.config)
    out(f"User-Agent: {user_agent(contact)}")
    out(f"League:     {args.league}")
    out(f"Query:      {json.dumps(query.to_json())}")
    out(f"Browser:    {client.browser_url(args.league, query=query)}")
    if not args.send:
        out("\nDry run: nothing sent. Add --send to run one search + one fetch.")
        return 0
    status = 0
    try:
        status = _send(client, query, args, out)
    finally:   # keep what was received even if something unexpected stopped the probe
        _finish(recorder, args, out)
    return status


def _send(client, query, args, out) -> int:
    status = 0
    try:
        result = client.search(query, args.league)
        out(f"\nsearch: id={result.id} total={result.total} ids returned={len(result.ids)}"
            f"{' (inexact)' if result.inexact else ''}")
        if result.ids:
            listings = client.fetch(result.ids[:client.config.fetch_batch], result.id)
            priced = [l for l in listings if l.amount is not None]
            out(f"fetch:  {len(listings)} listings, {len(priced)} with a price")
            for l in priced[:5]:
                when = f"  indexed {l.indexed:%Y-%m-%d %H:%M}" if l.indexed else ""
                out(f"  {l.amount:g} {l.currency}  {'online' if l.online else 'offline'}{when}")
            out(f"browser: {client.browser_url(args.league, result.id)}")
        else:
            out("no results: no fetch sent")
    except RateLimited as exc:
        out(f"\n{exc}")
        status = 1
    except (TradeError, ValueError) as exc:
        out(f"\nerror: {exc}")
        status = 1
    return status


def _finish(recorder, args, out) -> None:
    for method, url, resp in recorder.exchanges:
        report(method, url, resp, out)
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
        for i, (method, url, resp) in enumerate(recorder.exchanges, 1):
            name = "search" if method == "POST" else "fetch"
            (args.save / f"{i}_{name}.json").write_bytes(resp.body)
            (args.save / f"{i}_{name}.headers.json").write_text(json.dumps(
                {"url": url, "status": resp.status,
                 "headers": {k: v for k, v in resp.headers.items() if "cookie" not in k.lower()}},
                indent=1), encoding="utf-8")
        out(f"\nraw responses saved in {args.save} (contains other players' names: don't commit)")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="One trade search + one fetch, on request.")
    parser.add_argument("--send", action="store_true", help="actually send the two requests")
    parser.add_argument("--league", default="Forbidden Rites")
    parser.add_argument("--name", default="Mageblood")
    parser.add_argument("--type", default="Utility Belt")
    parser.add_argument("--save", type=Path, nargs="?", const=ROOT / "samples" / "trade_probe",
                        default=ROOT / "samples" / "trade_probe")
    parser.add_argument("--no-save", dest="save", action="store_const", const=None)
    return parser.parse_args(argv)


if __name__ == "__main__":
    arguments = parse_args()
    sys.exit(run(arguments, UrllibTransport(), Settings.load().trade_contact))
