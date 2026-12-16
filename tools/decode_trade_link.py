"""Decode a trade-site link into the query it holds (offline: nothing is sent).

PoE2 search links carry the whole query: the search id after the league is the gzipped
query JSON in base64 ("H4sI..."), and ?q= links carry the JSON itself. Use it to compare
what the trade site's own page sends with what this tool sends, e.g. for the buyout mode:

    1. on the trade site choose "Instant Buyout and In Person" and press Search;
    2. copy the address from the browser;
    3. .venv\\Scripts\\python tools\\decode_trade_link.py "<the address>"

The output shows where the site puts the status ("status": {"option": ...} at the top, or
under "filters" -> "status_filters"). Paste it to Claude (it holds the item and filters,
nothing about you).
"""
import argparse
import base64
import gzip
import json
import sys
from urllib.parse import parse_qs, unquote, urlparse


def decode(link: str) -> dict:
    url = urlparse(link.strip())
    q = parse_qs(url.query).get("q")
    if q:
        return json.loads(q[0])
    last = unquote(url.path.rstrip("/").rsplit("/", 1)[-1] if url.path else link.strip())
    data = last.replace("-", "+").replace("_", "/")
    data += "=" * (-len(data) % 4)
    try:
        return json.loads(gzip.decompress(base64.b64decode(data)))
    except (ValueError, OSError) as exc:
        raise ValueError(f"not a search link with a query in it ({exc})") from None


def status_of(query: dict) -> str:
    """Where the status sits and its value."""
    q = query.get("query", query)
    found = []
    if "status" in q:
        found.append(f"query.status = {q['status']}")
    nested = (q.get("filters") or {}).get("status_filters")
    if nested is not None:
        found.append(f"query.filters.status_filters = {nested}")
    return "; ".join(found) or "no status in the query"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("link", help="a trade site address (search id or ?q= link)")
    args = parser.parse_args()
    try:
        query = decode(args.link)
    except ValueError as exc:
        sys.exit(str(exc))
    print(json.dumps(query, indent=1, ensure_ascii=False))
    print("\nstatus:", status_of(query))


if __name__ == "__main__":
    main()
