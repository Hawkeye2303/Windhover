"""Brings data/item_fingerprints.json up to date before a release, run by hand only (it asks
other people's servers: ask the user first):

    .venv\\Scripts\\python tools\\ritual_refresh.py

The same run as Settings -> Update item data (ritual/item_data.py): the trade site's list of
exchange items, RePoE-fork's list of uniques, then only the pictures of items that are new or
have another picture now, one at a time. What it finds goes into the shipped file itself. The new
pictures are kept in data_raw/ritual/icons (git-ignored) to look at. Nothing is lost: the run
refuses a set with fewer items. tools/ritual_fingerprints.py makes the whole file again from the
older saved lists, so run this after it. Check with tools/ritual_check.py afterwards.
"""
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from ritual_download import RAW                                            # noqa: E402
from windhover.config.settings import DEFAULT_CONTACT                # noqa: E402
from windhover.item_grid.fingerprints import Library                 # noqa: E402
from windhover.pricing import http, names_update                     # noqa: E402
from windhover.pricing.trade import TradeClient                      # noqa: E402
from windhover.ritual.item_data import ItemData, ItemDataUpdate    # noqa: E402

SHIPPED = ROOT / "data" / "item_fingerprints.json"


class Keeping:
    """The app's own transport; the pictures it brings are also saved."""

    def __init__(self):
        self.inner = names_update.item_data_transport()

    def send(self, method, url, headers, body):
        answer = self.inner.send(method, url, headers, body)
        print(answer.status, url, flush=True)
        if answer.status == 200 and url.endswith(".png"):
            name = url.split("/poe2/", 1)[1].replace("/", "~")
            (RAW / "icons").mkdir(parents=True, exist_ok=True)
            (RAW / "icons" / name).write_bytes(answer.body)
        return answer


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    trade = TradeClient(http.UrllibTransport(), lambda: http.user_agent(DEFAULT_CONTACT))
    with tempfile.TemporaryDirectory() as folder:
        data = ItemData(Path(folder) / "item_data.json", SHIPPED)
        before = data.state()[0]
        found = ItemDataUpdate(data, lambda: trade.download_data("static"), Keeping()).run()
        whole, after = data.library(), data.state()[0]
    print(found.summary())
    for what in ("uniques", "omens", "others", "changed", "missing", "broken", "alike"):
        print(f"{what}: {getattr(found, what)}")
    print(f"{before} -> {after} items; {found.requests} requests, {found.received:,} bytes")
    if found.prints:
        comment = json.loads(SHIPPED.read_text(encoding="utf-8"))["_comment"]
        size = Library(whole.prints, whole.rules, whole.meta | {
            "comment": comment, "made": date.today().isoformat()}).save(SHIPPED)
        print(f"{len(whole.prints)} fingerprints, {size:,} bytes")


if __name__ == "__main__":
    main()
