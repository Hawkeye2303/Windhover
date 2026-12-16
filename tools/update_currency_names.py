"""Fill data/currency_names.json: Currency Exchange base item ids -> English names.

GGG's Currency Exchange digest (pricing/prices.py) names items only by base item id
("Metadata/Items/Currency/CurrencyModValues"). The names come from the community wiki
(poe2wiki.net, its public Cargo API): an established community data source (CLAUDE.md
section 1), not datamined by us. Run by hand after patches, especially after 1.0:

    .venv\\Scripts\\python tools\\update_currency_names.py --fetch-days 7
    .venv\\Scripts\\python tools\\update_currency_names.py      (the hours saved earlier)

The work is done by src/windhover/pricing/names_update.py, which Settings → "Update item
names" in the app also uses (the app downloads the recent hours itself and writes
userdata/currency_names.json; this tool writes data/currency_names.json).

A digest is one response of https://web.poecdn.com/api/currency-exchange/poe2/<hour>.
--fetch-digest <out.json> saves the last complete hour; --fetch-days N saves one hour every
--step-hours (default 6) over the last N days into samples/cx_digests/ (git-ignored; hours
already there are skipped; one request a second). Ids traded in any of them are collected;
without digest arguments the hours saved there are used.

Names are found in three steps:
- ids from the digests without a name: looked up on the wiki by id (batches, one wiki
  request every 2 s);
- names in the trade site's exchange list (userdata/trade_data/static.json, from
  tools/trade_data.py) without an id yet: looked up on the wiki by name, accepted only
  when exactly one item under the exchange's metadata folders has that name. This names
  items that never traded in the hours seen (e.g. lesser runes and essences);
- RePoE-fork's PoE2 base item list (one download, --no-repoe skips it) names what is still
  missing and is cross-checked against the wiki's names (see apply_repoe).
Existing names are kept, except an id that never traded whose name RePoE gives to an id that
does (the wiki still lists some old ids). A report lists what is still unmatched.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.config.settings import DEFAULT_CONTACT  # noqa: E402
from windhover.pricing.exchange_ids import ExchangeIds  # noqa: E402
from windhover.pricing.http import UrllibTransport, user_agent  # noqa: E402
from windhover.pricing.names_update import (  # noqa: E402,F401  (re-exported for tests)
    EXCHANGE_FOLDERS, NameUpdate, apply_repoe, ids_by_name, load_names_file, names_transport,
    repoe_names, rule_ids, static_names, write_names_file)

NAMES_FILE = ROOT / "data" / "currency_names.json"
STATIC_FILE = ROOT / "userdata" / "trade_data" / "static.json"
DIGEST_DIR = ROOT / "samples" / "cx_digests"
DIGEST_URL = "https://web.poecdn.com/api/currency-exchange/poe2/{hour}"


def fetch_digest(out: Path, contact: str = DEFAULT_CONTACT) -> None:
    hour = math.floor(time.time() / 3600) * 3600 - 3600
    url = DIGEST_URL.format(hour=hour)
    resp = UrllibTransport().send("GET", url, {"User-Agent": user_agent(contact)}, None)
    print(f"{url}: HTTP {resp.status}, {len(resp.body)} bytes")
    if resp.status != 200:
        sys.exit(1)
    out.write_bytes(resp.body)


def fetch_days(days: int, step_hours: int, out_dir: Path = DIGEST_DIR,
               contact: str = DEFAULT_CONTACT) -> None:
    """One digest every step_hours over the last `days` days (skips hours already saved)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    last = math.floor(time.time() / 3600) * 3600 - 3600
    hours = [last - i * step_hours * 3600 for i in range(days * 24 // step_hours)]
    transport = UrllibTransport()
    for n, hour in enumerate(hours):
        out = out_dir / f"{hour}.json"
        if out.is_file():
            continue
        if n:
            time.sleep(1.0)
        resp = transport.send("GET", DIGEST_URL.format(hour=hour),
                              {"User-Agent": user_agent(contact)}, None)
        print(f"hour {hour}: HTTP {resp.status}, {len(resp.body)} bytes")
        if resp.status != 200:
            print("stopped (the next run continues where this one stopped)")
            return
        out.write_bytes(resp.body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("digests", nargs="*", type=Path)
    parser.add_argument("--fetch-digest", type=Path, metavar="OUT")
    parser.add_argument("--fetch-days", type=int, metavar="N")
    parser.add_argument("--step-hours", type=int, default=6)
    parser.add_argument("--no-repoe", action="store_true", help="skip the RePoE step")
    parser.add_argument("--contact", default=DEFAULT_CONTACT,
                        help="contact for the User-Agent (default: the repository owner's; "
                             "use your own when you run it, 1.0.1.46)")
    args = parser.parse_args()
    if args.fetch_digest:
        fetch_digest(args.fetch_digest, args.contact)
        return
    if args.fetch_days:
        fetch_days(args.fetch_days, args.step_hours, contact=args.contact)
    if not args.digests:   # the hours saved by --fetch-days (now or an earlier run)
        args.digests = sorted(DIGEST_DIR.glob("*.json"))
        print(f"{len(args.digests)} saved hour(s) in {DIGEST_DIR.relative_to(ROOT)}")
    ids = {i for d in args.digests
           for m in json.loads(d.read_text(encoding="utf-8"))["markets"]
           for i in m["market_pair"]}
    current = load_names_file(NAMES_FILE)
    print(f"{len(ids)} ids in the digest(s)")
    update = NameUpdate(names_transport(), lambda: user_agent(args.contact),
                        cx_url=DIGEST_URL.rsplit("/", 1)[0], current=current,
                        static_path=STATIC_FILE, rules=ExchangeIds.from_file())
    result = update.run(lambda fraction, text: print(text), traded=ids,
                        use_repoe=not args.no_repoe)
    print(result.summary())
    for old, new, name in result.replaced:
        print(f"  replaced {old} by the traded {new} ({name})")
    for d in result.data["wiki_repoe_differs"]:
        print(f"    {d['id']}: wiki {d['wiki']!r} / RePoE {d['repoe']!r}")
    still = result.data["static_without_id"]
    if still:
        print(f"still without an id ({len(still)}): the app shows them as exchange items with "
              "'No exchange price known yet' and the Exchange link (never a trade search):")
        for name in still:
            print("   ", name)
    write_names_file(NAMES_FILE, result.data)
    print(f"wrote {NAMES_FILE.relative_to(ROOT)}: {len(result.data['names'])} names, "
          f"{len(result.data['unnamed'])} unnamed")


if __name__ == "__main__":
    main()
