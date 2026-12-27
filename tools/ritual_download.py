"""Raw files for the Ritual price prototype (feature/ritual-prices), run by hand only:

    .venv\\Scripts\\python tools\\ritual_download.py ninja      poe.ninja, each unique category once
    .venv\\Scripts\\python tools\\ritual_download.py pictures   RePoE-fork's pictures of the items

Everything goes to data_raw/ritual/ (git-ignored: other people's data and GGG's art; only the
fingerprints made from it by tools/ritual_fingerprints.py may ever be shipped). What is
already saved is never asked for again. One request at a time with a pause between two, the
app's honest User-Agent, no retries; a refusal stops the run.

The item lists come from copies of the app's own files (data_raw/ritual/lists: items.json and
static.json of Update trade data, item_pictures.json of Update item names); this tool never
asks the trade site for anything.
"""
import json
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from windhover.config.settings import DEFAULT_CONTACT          # noqa: E402
from windhover.pricing import http, names_update               # noqa: E402
from windhover.ritual.estimates import picture_of              # noqa: E402

RAW = ROOT / "data_raw" / "ritual"
LISTS = ("trade_data/items.json", "trade_data/static.json", "item_pictures.json")
NINJA_HOSTS = http.UNIQUE_PRICE_HOSTS
NINJA = "https://poe.ninja/poe2/api/economy/stash/current/item/overview"
NINJA_TYPES = ("UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks",
               "UniqueCharms", "UniqueJewels")
LEAGUE = "Conquerors of Wraeclast"
NINJA_PAUSE, PICTURE_PAUSE = 5.0, 0.3


def slug(art: str) -> str:
    return art.removesuffix(".dds").replace("/", "~")


def ninja_icon(icon: str) -> tuple[str, tuple[int, int]]:
    """(the art path, the item's size in squares) inside poe.ninja's icon link."""
    return picture_of(icon)


def wanted_pictures() -> dict[str, str]:
    """art path -> file name, for every unique and every exchange item."""
    pictures = json.loads((RAW / "lists/item_pictures.json").read_text(encoding="utf-8"))
    static = json.loads((RAW / "lists/static.json").read_text(encoding="utf-8"))["result"]
    arts = set(pictures["unique"].values())
    for group in static:
        arts |= {pictures["base"][e["text"]] for e in group["entries"]
                 if e["id"] != "sep" and e["text"] in pictures["base"]}
    for f in (RAW / "ninja").glob("*.json"):   # variants with their own picture
        arts |= {ninja_icon(line["icon"])[0]
                 for line in json.loads(f.read_text(encoding="utf-8"))["lines"]}
    return {a: slug(a) + ".png" for a in sorted(arts)}


def lists(userdata: Path) -> None:
    (RAW / "lists").mkdir(parents=True, exist_ok=True)
    for name in LISTS:
        dest = RAW / "lists" / Path(name).name
        if not dest.exists():
            shutil.copyfile(userdata / name, dest)


def ninja(headers: dict) -> int:
    transport = http.UrllibTransport(allowed=NINJA_HOSTS)
    folder = RAW / "ninja"
    folder.mkdir(parents=True, exist_ok=True)
    for kind in NINJA_TYPES:
        dest = folder / f"{kind}.json"
        if dest.exists():
            continue
        url = f"{NINJA}?{urlencode({'league': LEAGUE, 'type': kind})}"
        answer = transport.send("GET", url, {**headers, "Accept": "application/json"}, None)
        print(kind, answer.status, len(answer.body), "bytes",
              {k: v for k, v in answer.headers.items()
               if k.lower() in ("cache-control", "etag", "age", "retry-after", "last-modified")})
        if answer.status != 200:
            print(answer.body[:300])
            return 1
        json.loads(answer.body)
        dest.write_bytes(answer.body)
        time.sleep(NINJA_PAUSE)
    return 0


def pictures(headers: dict) -> int:
    transport = names_update.pictures_transport()
    folder = RAW / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    todo = {a: f for a, f in wanted_pictures().items() if not (folder / f).exists()}
    print(len(todo), "pictures to load")
    failed = []
    for i, (art, name) in enumerate(todo.items(), 1):
        answer = transport.send("GET", names_update.picture_url(art),
                                {**headers, "Accept": "image/png"}, None)
        if answer.status in (403, 429, 503):
            print("stopped:", answer.status, art)
            return 1
        if answer.status == 200 and answer.body.startswith(b"\x89PNG"):
            (folder / name).write_bytes(answer.body)
        else:
            failed.append((answer.status, art))
        if i % 100 == 0:
            print(i, flush=True)
        time.sleep(PICTURE_PAUSE)
    print("done;", len(failed), "without a picture:", failed)
    return 0


if __name__ == "__main__":
    what = sys.argv[1]
    if len(sys.argv) > 2:
        lists(Path(sys.argv[2]))
    agent = {"User-Agent": http.user_agent(DEFAULT_CONTACT)}
    sys.exit(ninja(agent) if what == "ninja" else pictures(agent))
