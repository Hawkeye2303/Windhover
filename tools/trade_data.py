"""Download the trade site's public /data/ lists, run by the user: exactly 5 GET requests.

    .venv\\Scripts\\python tools\\trade_data.py           # dry run: prints what would be sent
    .venv\\Scripts\\python tools\\trade_data.py --send    # sends the 5 requests, saves the lists

The same as Settings → "Update trade data" in the app (pricing/trade_data.py does the
work): filters, stats, items, static and leagues, what the price checker builds queries
from and which league names the site uses. They come from GGG's own trade API, not from
game files. Saved as userdata/trade_data/<kind>.json (git-ignored), plus meta.json with
when each was downloaded; the summary says what changed since the last download.

Goes through the app's own TradeClient: real User-Agent with the contact from Settings,
host check, no cookies, and the rate limiter (short waits are waited out and shown; a
longer one stops the run). Never retries: on the first error the rest is not requested,
and what already arrived stays saved.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.config.paths import USERDATA_DIR  # noqa: E402
from windhover.config.settings import Settings  # noqa: E402
from windhover.leagues import Leagues  # noqa: E402
from windhover.pricing.http import UrllibTransport, user_agent  # noqa: E402
from windhover.pricing.trade import TradeClient  # noqa: E402
from windhover.pricing.trade_data import KINDS, download  # noqa: E402

DEFAULT_DIR = USERDATA_DIR / "trade_data"


def run(args, transport, contact: str, out=print, now=None, **client_options) -> int:
    """client_options: clock/sleep for tests (the real run waits for the rate limit)."""
    client = TradeClient(transport, lambda: user_agent(contact), **client_options)
    out(f"User-Agent: {user_agent(contact)}")
    for kind in KINDS:
        out(f"GET {client.config.host}{client.config.data_paths[kind]}")
    if not args.send:
        out(f"\nDry run: nothing sent. Add --send to download these {len(KINDS)} lists.")
        return 0
    options = {"now": (lambda: now)} if now is not None else {}
    result = download(client, args.save, our_leagues=Leagues.from_file().names(),
                      report=lambda f, text: out(text), **options)
    out("")
    out(result.summary())
    out(f"\nrate limit for /data/: {client.limiter.status('data')}; files in {args.save}")
    return 1 if result.error else 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Download the trade site's /data/ lists.")
    parser.add_argument("--send", action="store_true",
                        help=f"actually send the {len(KINDS)} requests")
    parser.add_argument("--save", type=Path, default=DEFAULT_DIR)
    return parser.parse_args(argv)


if __name__ == "__main__":
    arguments = parse_args()
    sys.exit(run(arguments, UrllibTransport(), Settings.load().trade_contact))
