"""Make the README's pictures (docs/images/*.png) offscreen, at twice the size (sharp text).

    .venv\\Scripts\\python tools\\readme_screens.py [--pictures userdata] [--out docs/images]
                                                  [--only overlay,price-check,...]

Everything shown is made up: runs, loot, prices, sellers, the build and its numbers, saved
regexes. Nothing is read from userdata except item pictures: the picture cache
(`icon_cache`) and the two files that name them (`icon_links.json`, `item_pictures.json`),
copied to a temporary folder first, so the screens show the pictures the app shows in use.
A picture that isn't cached is left empty (nothing is downloaded): the tool lists the
names it looked for and didn't find. GGG's pictures are only ever saved inside these
screenshots, never as files of their own (CLAUDE.md section 6, "Offscreen screenshots").

Sends nothing: the tests' network block (tests/__init__.py) is on, the app's transport is
the tests' offline one, Path of Building is the tests' fake worker. Runs itself again in a
subprocess with the offscreen platform, a 3840x2160 screen at scale 2 (a 1920x1080 desktop;
the theme pictures at scale 1, `ONE_X`),
Windows' fonts and the Gold theme (the theme pictures: each of the six). Each picture is
re-compressed losslessly (`optimise_png`, the standard library only) and must stay under
420 KB (`MAX_BYTES`; theme-breach.png 500 KB, `OWN_LIMIT`): the tool stops with an error for a
larger one (make that window smaller).

Yule's garlands and the main window's snow are windows of their own over their owner: the
pictures draw them where they sit (`composite`). The in-game windows get their garland from
a `Festive` of their own on fixed settings (no timer runs: twinkling off).
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCALE = 2
ONE_X = ("theme-gold", "theme-blue", "theme-violet", "theme-yule", "theme-breach",
         "theme-cyberpunk", "yule-popups")
"""Drawn at scale 1: the six theme pictures sit in a grid of two columns, a quarter of the page wide
each, and Yule's pine and snow at scale 2 would be three times the size limit (the three
Yule popups side by side likewise)."""
MAX_BYTES = 420 * 1024
OWN_LIMIT = {"theme-breach.png": 500 * 1024}
"""A picture with its own limit (the user's decision of 2026-12-21, 1.0.10: Breach's stone grain
packs far worse than the flat themes; 488 KB with three listings). Every other one: MAX_BYTES."""
"""About 400 KB (the maintainer's limit, approximate): Yule's theme picture, its pine and snow,
is about 410 KB at the smallest sizes that still read well; every other picture is under 400."""
THEME = "gold"
THEME_KEYS = ("gold", "blue", "violet", "yule", "breach", "cyberpunk")
THEME_WINDOW = (1024, 660)   # the main window in the theme pictures
WHEEL_SIZE = 60   # the regex wheel's size in per cent (Settings > Overlay): 100 is too big
UPGRADES_WINDOW = (1600, 1000)   # Find upgrades: 1 | 2 over the results
THEME_LISTINGS = 5   # the price check's listings in the theme pictures (all ten: too big)
BREACH_LISTINGS = 3   # Breach's theme picture: three listings (its stone packs worse)
SCREENS = ("overlay", "price-check", "build-compare", "exchange", "session", "runs-loot",
           "regex-builder", "regex-saved", "find-upgrades", "settings-appearance",
           "theme-gold", "theme-blue", "theme-violet", "theme-yule", "theme-breach",
           "theme-cyberpunk", "yule-ingame", "yule-wheel", "yule-popups")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pictures", default=str(ROOT / "userdata"),
                    help="the folder with icon_cache, icon_links.json and item_pictures.json "
                         "(only read; default: userdata)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "images"))
    ap.add_argument("--only", default="", help="comma-separated names: " + ", ".join(SCREENS))
    ap.add_argument("--shown-version", default="",
                    help="the version the pictures show (e.g. the release they are made for); "
                         "default: APP_VERSION. The commit is never shown")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    only = [s for s in args.only.split(",") if s] or list(SCREENS)
    unknown = [s for s in only if s not in SCREENS]
    if unknown:
        ap.error(f"unknown screen(s): {', '.join(unknown)}")
    if not (Path(args.pictures) / "icon_cache").is_dir():
        print(f"no picture cache in {args.pictures}: the screens show no item pictures")
    if args.child:
        _child(Path(args.pictures), Path(args.out), only, args.shown_version)
        return
    code = 0
    for scale in (SCALE, 1):   # one child per scale (Qt's scale is fixed when it starts)
        names = [n for n in only if (n in ONE_X) == (scale == 1)]
        if not names:
            continue
        with tempfile.TemporaryDirectory() as d:
            # the offscreen platform takes its screen file by a relative path only;
            # a 1920x1080 desktop at either scale
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "S", "x": 0, "y": 0, "width": 1920 * scale, "height": 1080 * scale,
                "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}), encoding="utf-8")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       PYTHONPATH=str(ROOT / "src"),   # this checkout's code, never an install
                       QT_QPA_FONTDIR="C:/Windows/Fonts", QT_SCALE_FACTOR=str(scale),
                       PYTHONIOENCODING="utf-8")
            code = code or subprocess.call(
                [sys.executable, str(Path(__file__).resolve()), "--child",
                 "--pictures", str(Path(args.pictures).resolve()),
                 "--out", str(Path(args.out).resolve()), "--only", ",".join(names)]
                + (["--shown-version", args.shown_version] if args.shown_version else []),
                cwd=d, env=env)
    sys.exit(code)


# ---------------------------------------------------------------------------- the child

def _child(pictures: Path, out: Path, only: list[str], shown_version: str = "") -> None:
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT))
    import tests  # noqa: F401  (blocks every outside connection; adds src/ to sys.path)
    from PySide6.QtWidgets import QApplication
    import windhover
    if Path(windhover.__file__).resolve().parents[2] != ROOT:
        raise SystemExit(f"wrong windhover package: {windhover.__file__}")
    print(f"code: {Path(windhover.__file__).parent} (version {windhover.APP_VERSION})")
    windhover._commit = ""   # the sidebar and About show the version without the commit
    if shown_version:
        windhover.APP_VERSION = shown_version
    qt = QApplication.instance() or QApplication([])
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        studio = Studio(qt, Path(d), pictures)
        try:
            for name in only:
                image = getattr(studio, name.replace("-", "_"))()
                size = save(image, out / f"{name}.png")
                print(f"{name}.png  {image.width()}x{image.height()}  {size // 1024} KB")
        finally:
            studio.close()
        if studio.missing:
            print("pictures not in the cache (left empty): " + "; ".join(sorted(studio.missing)))
    if tests.BLOCKED:
        print("blocked connection attempts: " + ", ".join(tests.BLOCKED))
        sys.exit(1)


def save(image, path: Path) -> int:
    """Save as PNG with the strongest compression, re-compressed losslessly
    (`optimise_png`); stop if it is over MAX_BYTES."""
    from PySide6.QtCore import QBuffer, QIODevice

    def encoded(img) -> bytes:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG", 0)   # quality 0: the strongest compression
        return bytes(buf.data())

    from PySide6.QtGui import QImage
    if not image.hasAlphaChannel() or all_opaque(image):
        image = image.convertToFormat(QImage.Format.Format_RGB32)   # no alpha channel stored
    data = optimise_png(encoded(image))
    limit = OWN_LIMIT.get(path.name, MAX_BYTES)
    if len(data) > limit:   # (Qt's own colour reduction spoils the themes' colours)
        path.with_suffix(".over.png").write_bytes(data)   # to look at, never committed
        raise SystemExit(f"{path.name}: {len(data) // 1024} KB, over {limit // 1024} KB")
    path.write_bytes(data)
    return len(data)


def all_opaque(image) -> bool:
    """True when no pixel is see-through (then the picture is stored without alpha)."""
    from PySide6.QtGui import QImage
    img = image.convertToFormat(QImage.Format.Format_ARGB32)
    data = bytes(img.constBits())
    return data[3::4].count(255) == img.width() * img.height()


def optimise_png(data: bytes) -> bytes:
    """The same pixels in fewer bytes: Qt's filtered rows deflated again with zlib's
    strongest settings (two strategies, the smaller kept), one IDAT, and only the chunks a
    viewer needs (IHDR, PLTE, tRNS, IDAT, IEND; the rest, such as pHYs or text, dropped).
    Lossless: the filtered rows are the same bytes."""
    import struct
    sig, pos, keep, idat = data[:8], 8, [], b""
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IDAT":
            idat += body
        elif kind in (b"IHDR", b"PLTE", b"tRNS"):
            keep.append((kind, body))
    raw = zlib.decompress(idat)
    best = idat
    for strategy in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FILTERED):
        c = zlib.compressobj(9, zlib.DEFLATED, 15, 9, strategy)
        packed = c.compress(raw) + c.flush()
        if len(packed) < len(best):
            best = packed

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))
    out = sig + b"".join(chunk(k, b) for k, b in keep) + chunk(b"IDAT", best) + chunk(b"IEND", b"")
    if zlib.decompress(best) != raw:   # never: the same rows, or the original stays
        return data
    return out if len(out) < len(data) else data


def composite(base, layers=()):
    """A top-level window with the windows drawn over it (Yule's garland, the snow layer),
    each at its place on the screen; transparent where none of them is."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QImage, QPainter
    parts = [(base, base.geometry())] + [(w, w.geometry()) for w in layers if w.isVisible()]
    union = QRect(parts[0][1])
    for _w, rect in parts[1:]:
        union = union.united(rect)
    dpr = base.devicePixelRatioF()
    out = QImage(round(union.width() * dpr), round(union.height() * dpr),
                 QImage.Format.Format_ARGB32_Premultiplied)
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    for w, rect in parts:
        p.drawPixmap(rect.topLeft() - union.topLeft(), w.grab())
    p.end()
    return out


class IngameFestive:
    """Fixed settings for the in-game windows' own `Festive`: the theme, decorations on,
    no snow and no twinkling (so no timer runs)."""

    def __init__(self, key: str):
        self.theme_main = self.theme_ingame = key
        self.festive_snow = self.festive_twinkle = self.festive_twinkle_ingame = False


def dressed(qt, window, key: str):
    """The window as a picture with its Yule garland on it (only in a theme with garlands);
    the window and its garland closed afterwards."""
    from windhover.ui.festive import Festive
    festive = Festive(lambda: IngameFestive(key))
    garland = festive.garland(window)
    festive.sync()
    for _ in range(6):
        qt.processEvents()
    image = composite(window, [garland])
    festive.stop()
    window.close()
    window.deleteLater()
    qt.processEvents()
    return image


class Studio:
    """The app built once on made-up data in a temporary userdata folder; one method per
    picture, each returning a QImage at the device pixel ratio (2)."""

    def __init__(self, qt, folder: Path, pictures: Path):
        import shutil
        self.qt = qt
        self.folder = folder
        self.missing: set[str] = set()
        user = folder / "userdata"
        user.mkdir()
        if (pictures / "icon_cache").is_dir():
            shutil.copytree(pictures / "icon_cache", user / "icon_cache")
        for name in ("icon_links.json", "item_pictures.json"):
            if (pictures / name).is_file():
                shutil.copy(pictures / name, user / name)
        self.user = user
        self._app = None

    # ---- shared ----

    def settle(self, passes: int = 6) -> None:
        import time
        for _ in range(passes):
            self.qt.processEvents()
            time.sleep(0.01)

    def app(self):
        """The whole app on made-up data (built on first use)."""
        if self._app is None:
            self._app = make_app(self.qt, self.user, self.folder)
            note_missing(self._app, self.missing)
        return self._app

    def close(self) -> None:
        if self._app is not None:
            self._app.quit()
            self.settle()

    def main_window(self, page: str, size=(1280, 800), theme: str = THEME):
        app = self.app()
        app.open_main_window()
        window = app.main_window
        app.set_theme("main", theme)   # as Settings > Appearance: the decorations follow
        window.resize(*size)
        window.show_page(page)
        self.settle()
        return window

    @staticmethod
    def grab(widget):
        return widget.grab().toImage()

    # ---- the pictures ----

    def overlay(self):
        """The overlay, and beside it minimised to its ring (the map's time)."""
        full = overlay_window(self.qt, THEME)
        mini = overlay_window(self.qt, THEME)
        mini.set_collapsed(True)
        self.settle()
        return backdrop([self.grab(full), self.grab(mini)], gap=40)

    def price_check(self):
        return backdrop([self.grab(price_window(self.qt, THEME))])

    def build_compare(self):
        return backdrop([self.grab(compare_window(self.qt, THEME))])

    def exchange(self):
        return backdrop([self.grab(exchange_window(self.qt, THEME))])

    def session(self):
        return self.grab(self.main_window("Session"))

    def settings_appearance(self):
        window = self.main_window("Settings", size=(1240, 930))   # all ten tiles and Reduce motion (1280 x 960 with the stone tiles: over the size limit)
        window.settings_page.show_section("Appearance", remember=False)
        self.settle(12)
        return self.grab(window)

    def theme_shot(self, key: str, size=THEME_WINDOW, listings: int = THEME_LISTINGS):
        """The Session page and a price check in one theme, side by side; in Yule with the
        snow over the main window and the garland on the price check."""
        window = self.main_window("Session", size=size, theme=key)
        self.settle(12)
        main = composite(window, self.app().festive.snow_layers)
        price = dressed(self.qt, price_window(self.qt, key, listings), key)
        app = self.app()
        app.set_theme("main", THEME)   # the snow layer hidden again for the next picture
        self.settle()
        return backdrop([main, price], gap=36)

    def theme_gold(self):
        return self.theme_shot("gold")

    def theme_blue(self):
        return self.theme_shot("blue")

    def theme_violet(self):
        return self.theme_shot("violet")

    def theme_yule(self):
        return self.theme_shot("yule")

    def theme_breach(self):
        """Breach at rest: its windows' opening (a short fade, 1.0.9.5) drawn at its last
        frame, as with Reduce motion, so the picture never catches it half way."""
        from windhover.ui import festive
        board, festive._ACTIVE = festive._ACTIVE, None
        try:
            # the stone's grain packs far worse than flat colour: three listings, and its own
            # size limit (OWN_LIMIT; the main window can't be drawn smaller than its minimum)
            return self.theme_shot("breach", listings=BREACH_LISTINGS)
        finally:
            festive._ACTIVE = board

    def theme_cyberpunk(self):
        """Cyberpunk at rest: without its windows' opening flicker."""
        from windhover.ui import festive
        board, festive._ACTIVE = festive._ACTIVE, None
        try:
            return self.theme_shot("cyberpunk")
        finally:
            festive._ACTIVE = board

    def yule_ingame(self):
        """Yule over the game: the overlay with its garland, and minimised (the logo in its
        hat, and the wreath where the code has one)."""
        full = dressed(self.qt, overlay_window(self.qt, "yule"), "yule")
        mini = mini_ring(self.qt, "yule")
        return backdrop([full, mini], gap=40, pad=36)

    def yule_popups(self):
        """A build comparison and the currency exchange in Yule, each with its garland (the
        price check with its garland and present is in theme-yule; all three: too big)."""
        shots = [dressed(self.qt, make(self.qt, "yule"), "yule")
                 for make in (compare_window, exchange_window)]
        return backdrop(shots, gap=40, pad=36)

    def yule_wheel(self):
        """The regex picker in Yule with its wreath."""
        from windhover.ui.festive import Festive
        festive = Festive(lambda: IngameFestive("yule"))
        picker = wheel_window(self.qt, self.app(), "yule", festive)
        image = self.grab(picker)
        festive.stop()
        picker.close()
        return backdrop([image], pad=24)

    def runs_loot(self):
        app = self.app()
        window = self.main_window("Runs", size=(1280, 900))
        page = window.runs_page
        page.league_filter.setCurrentIndex(0)
        page.refresh()
        self.settle()
        page.load_earlier(len(MAPS))   # as the "Load 10 earlier" click
        self.settle()
        page.toggle_run(app.screens_loot_run)
        self.settle(12)
        return self.grab(window)

    def regex_builder(self):
        window = self.main_window("Regex")
        page = window.regex_page
        page.show_view("waystone")
        self.settle(12)
        fill_waystone_builder(page.builder)
        self.settle(12)
        return self.grab(window)

    def regex_saved(self):
        window = self.main_window("Regex")
        page = window.regex_page
        page.show_view("saved")
        page.refresh()
        self.settle(12)
        return self.grab(window)

    def find_upgrades(self):
        return find_upgrades_shot(self)


# ---------------------------------------------------------------------------- made-up data

LEAGUE = "Standard"
MAPS = [  # (area id, name, minutes, level)
    ("MapCrypt", "Crypt", 6.2, 79), ("MapSeepage", "Seepage", 4.8, 80),
    ("MapAlpineRidge", "Alpine Ridge", 7.5, 80), ("MapBluff", "Bluff", 5.1, 81),
    ("MapSandspit", "Sandspit", 5.9, 81), ("MapHiddenGrotto", "Hidden Grotto", 4.4, 81),
    ("MapBurialBog", "Burial Bog", 6.8, 82), ("MapForge", "Forge", 5.3, 82),
    ("MapCrypt", "Crypt", 4.9, 82), ("MapSeepage", "Seepage", 5.6, 82),
]


def made_up_log(start) -> str:
    """A session of ten maps, each from the hideout and back, as Client.txt would show it."""
    from datetime import timedelta
    lines, t, n = [], start, 1

    def area(area_id: str, name: str, level: int, seed: int) -> None:
        nonlocal t, n
        lines.append(f'{t:%Y/%m/%d %H:%M:%S} {n} a [DEBUG Client 1] Generating level {level} '
                     f'area "{area_id}" with seed {seed}')
        t += timedelta(seconds=5)
        lines.append(f"{t:%Y/%m/%d %H:%M:%S} {n + 1} a [INFO Client 1] [LOADING SCREEN] "
                     f"({name}) Duration = 4.5 seconds")
        n += 2

    area("HideoutCanal", "Canal Hideout", 65, 1)
    for i, (area_id, name, minutes, level) in enumerate(MAPS):
        t += timedelta(seconds=70)
        area(area_id, name, level, 1000 + i)
        t += timedelta(minutes=minutes)
        area("HideoutCanal", "Canal Hideout", 65, 1)
    return "\r\n".join(lines) + "\r\n"


def make_app(qt, user: Path, folder: Path):
    """The app on a temporary userdata folder: one made-up session of ten maps stored, loot
    and costs on three of them, saved regexes, the fake keyboard and Windows' Run key."""
    import shutil
    from datetime import datetime, timedelta
    import tests
    from windhover.config.settings import Settings
    from windhover.config.startup import StartWithWindows
    from windhover.logparser import AreaClassifier, parse_line
    from windhover.tracker import SessionEnded, Tracker
    from windhover.ui.app import OverlayApp
    from tests.test_hotkeys import FakeBackend, FakeHook
    from tests.test_ui import FakeRunKey, virtual_pacing
    from tests.pricing_fakes import OfflineTransport

    # the log ends two and a half minutes ago, in the hideout: the session is still live
    length = 5 + sum(80 + round(minutes * 60) for _a, _n, minutes, _l in MAPS)
    start = datetime.now().replace(microsecond=0) - timedelta(seconds=length + 150)
    log = made_up_log(start)
    tracker = Tracker(AreaClassifier.from_file(), [])
    tracker.league = LEAGUE
    sessions = []
    for raw in log.splitlines():
        if event := parse_line(raw):
            sessions += [u.session for u in tracker.handle(event) if isinstance(u, SessionEnded)]
    session = tracker.session or sessions[-1]

    live = folder / "Client.txt"   # the live log: the same made-up session, now in the hideout
    live.write_text(log, encoding="utf-8")
    pob, build = write_build(folder)
    trade_data = user / "trade_data"   # the trade site's stat list, from the test fixtures
    trade_data.mkdir()
    shutil.copy(tests.FIXTURES / "pricing" / "trade_stats_subset.json",
                trade_data / "stats.json")
    settings = user / "settings.json"
    Settings(client_txt=str(live), league=LEAGUE, pob_builds_folder=str(build.parent),
             pob_folder=str(pob), pob_build=str(build), theme_main=THEME,
             theme_ingame=THEME, catch_up_on_start=False).save(settings)
    write_saved_regexes(user / "regex.json")

    backend = FakeBackend()
    app = OverlayApp(qt, settings_path=settings, db_path=user / "windhover.db",
                     hotkey_backend=backend, key_hook=FakeHook(backend),
                     startup=StartWithWindows(FakeRunKey(), command="x"))
    app._http = OfflineTransport()
    app.samples_dir = folder / "samples"   # never the real samples/
    from tests.test_pob_window import FAKE
    from windhover.pob.client import PobWorker
    app.pob_worker_factory = lambda: PobWorker(command=[sys.executable, str(FAKE), "varied"])
    app.show()
    app.timer.stop()
    virtual_pacing(app)
    app.store.save_session(session, session.seconds_by_category)
    if app.live is not None and tracker.session is not None:
        app.live.tracker = tracker   # the Session page shows the made-up session as live
    ids = [r["id"] for r in app.store.recent_runs(limit=50)]
    app.store.set_league(ids, LEAGUE)
    app.screens_loot_run = stock_loot(app, ids)
    return app


def stock_loot(app, run_ids: list[int]) -> int:
    """Loot and costs on three runs (made-up amounts and prices); returns the one shown."""
    from windhover import loot
    from tests.test_ui import item_text
    import time
    hour = int(time.time()) // 3600 * 3600 - 3600   # the last full exchange hour
    rates = loot.Rates({"Exalted Orb": 380.0, "Chaos Orb": 12.0, "Divine Orb": 1.0}, hour)
    r = rates.to_json()

    def add(run_id, kind, name, base, rarity, amount, price=None, currency=None, value=None,
            text=""):
        app.store.add_loot(run_id, kind=kind, name=name, base_type=base, rarity=rarity,
                           item_text=text, amount=amount, price=price, currency=currency,
                           rates=r if price is not None else None,
                           rate_hour=rates.hour if price is not None else None,
                           value_div=value)

    shown, second, third = run_ids[1], run_ids[3], run_ids[6]
    add(shown, "currency", "Divine Orb", "Divine Orb", "Currency", 1, 1.0, "Divine Orb", 1.0)
    add(shown, "currency", "Exalted Orb", "Exalted Orb", "Currency", 31, 1.0, "Exalted Orb",
        31 / 380)
    add(shown, "currency", "Chaos Orb", "Chaos Orb", "Currency", 14, 1.0, "Chaos Orb", 14 / 12)
    add(shown, "unique", "Atziri's Rule", "Reflecting Staff", "Unique", 1, 45.0,
        "Exalted Orb", 45 / 380, item_text("atziris_rule"))
    add(shown, "other", "Dread Whorl", "Breach Ring", "Rare", 1,
        text=item_text("rare_breach_ring"))
    for run_id, cost in ((shown, 60), (second, 40), (third, 60)):
        app.store.set_cost(run_id, "waystone", amount=cost, currency="Exalted Orb", rates=r,
                           rate_hour=rates.hour, value_div=cost / 380)
    add(second, "currency", "Exalted Orb", "Exalted Orb", "Currency", 18, 1.0, "Exalted Orb",
        18 / 380)
    add(third, "currency", "Divine Orb", "Divine Orb", "Currency", 2, 1.0, "Divine Orb", 2.0)
    add(third, "currency", "Exalted Orb", "Exalted Orb", "Currency", 22, 1.0, "Exalted Orb",
        22 / 380)
    return shown


def note_missing(app, missing: set) -> None:
    """Remember the names whose picture the app looked for and didn't find in the cache."""
    from windhover.pricing.icons import is_picture_url
    original = app.picture_link

    def picture_link(item):
        url = original(item)
        if not url or app.icon_loader().cached(url, is_picture_url(url)) is None:
            rarity = getattr(item, "rarity", "")
            missing.add(getattr(item, "name" if rarity == "Unique" else "base", "") or "?")
        return url
    app.picture_link = picture_link


def write_saved_regexes(path: Path) -> None:
    from windhover.regex_store import RegexStore
    store = RegexStore(path)
    for name, note, regex, label, kind in (
            ("Waystones: rare, 3 revives", "Rare waystones of tier 15+, no reflect",
             '"y: (1[5-6])" "res: [3-6]" !"ref"', "Maps T15+", "Waystone"),
            ("Rings: life and resistances", "Life plus two resistances",
             '"um li" "ld r|re r|ng r"', "Rings", "Item"),
            ("Tablets: Delirium", "Delirium tablets with extra fog", '"delir" "fog"',
             "Delirium", "Tablet"),
            ("Relics: sanctum honour", "", '"honou" "rest"', "Relics", "Relic"),
            ("Boots: movement speed", "30% or more", '"(3\\d|[4-9]\\d)% inc.*mov"', "Boots", ""),
            ("Unique jewels", "", '"rarity: u" "jewel"', "Jewels", "")):
        store.add(name, note, regex, label, kind)


# ---------------------------------------------------------------------------- in-game windows

def overlay_window(qt, theme: str):
    from windhover.ui.overlay import OverlayWindow
    from windhover.ui.view_model import OverlayView
    window = OverlayWindow(theme)
    window.show()
    stats = (("1:42:18", "session", ""), ("11", "maps", ""), ("6.4", "per hour", ""),
             ("5:33", "median", ""), ("2", "deaths", "bad"))
    window.show_view(OverlayView("Burial Bog", "Map · level 82", "4:12", "", "", "…", True,
                                 stats=stats, progress=0.76))
    for _ in range(6):
        qt.processEvents()
    return window


def price_window(qt, theme: str, count: int = 10):
    import dataclasses
    from datetime import datetime, timedelta, timezone
    import tests
    from windhover.items import parse_item
    from windhover.pricing.exchange_ids import ExchangeIds
    from windhover.pricing.prices import PriceTable, PricingConfig
    from windhover.pricing.stat_match import TradeStats
    from windhover.pricing.trade import parse_fetch
    from windhover.ui.price_view import build_price_view
    from windhover.ui.price_window import PriceWindow
    from windhover.ui.result_view import converter, estimate_text, result_rows
    from tests.pricing_fakes import fixture
    stats = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
    text = (tests.FIXTURES / "items" / "advanced" / "rare_ring.txt").read_text(encoding="utf-8")
    item = parse_item(text)
    view = build_price_view(item, ExchangeIds.from_file().match(item.base_type), stats)
    now = datetime.now(timezone.utc)
    config = PricingConfig.from_file()
    rates = PriceTable("currency-exchange", LEAGUE, "CurrencyExchange", "Divine Orb",
                       {"Chaos Orb": 12.0, "Exalted Orb": 380.0}, {}, 0.0, etag="0")
    base = [listing for listing in parse_fetch(fixture("trade_fetch.json")) if listing.item]
    prices = [(18, "exalted"), (20, "exalted"), (22, "exalted"), (24, "exalted"),
              (25, "exalted"), (25, "exalted"), (26, "exalted"), (28, "exalted"),
              (29, "exalted"), (30, "exalted")]
    listings = [dataclasses.replace(base[i % len(base)], id=f"x{i}", amount=a, currency=c,
                                    seller=f"Seller{i}", instant=True,
                                    indexed=now - timedelta(minutes=11 * (i + 1) ** 2))
                for i, (a, c) in enumerate(prices[:count])]
    rows = result_rows(listings, now, converter(rates, config, {}))
    w = PriceWindow(theme)
    w.show_view(view, LEAGUE, search_ready=True)
    w.results.show_results(42, rows, estimate_text(rows, rates, config))
    for _ in range(6):
        qt.processEvents()
    w._fit()
    qt.processEvents()
    return w


def compare_window(qt, theme: str):
    from windhover.pob.view import from_raw
    from windhover.ui.compare_window import CompareWindow
    base = {"CombinedDPS": 148_205.5, "Life": 4212.0, "EnergyShield": 1820.0, "Mana": 1140.0,
            "TotalEHP": 52_140.0, "FireResist": 75.0, "ColdResist": 75.0,
            "LightningResist": 75.0, "ChaosResist": 20.0, "Str": 140.0, "Dex": 190.0,
            "Int": 112.0, "AverageHit": 18_412.3, "CritChance": 34.1, "HitDPS": 148_205.5,
            "ColdMaximumHitTaken": 11_204.0, "Armour": 1200.0, "Evasion": 9400.0,
            "Spirit": 100.0, "ManaRegenRecovery": 40.0}
    lines = [("CombinedDPS", "Total DPS", ".1f", True), ("HitDPS", "Hit DPS", ".1f", True),
             ("CritChance", "Crit Chance", ".2f", False),
             ("TotalEHP", "Effective Hit Pool", "d", True), ("Life", "Total Life", "d", True),
             ("Evasion", "Evasion Rating", "d", True), ("Dex", "Dexterity", "d", False)]

    def result(slot, factor, replaces):
        after = dict(base)
        for key in ("CombinedDPS", "HitDPS"):
            after[key] = base[key] * factor
        after.update(CritChance=base["CritChance"] + (factor - 1) * 20,
                     TotalEHP=base["TotalEHP"] * (1 + (factor - 1) / 2),
                     Life=base["Life"] + 64, Evasion=base["Evasion"] + 180,
                     Dex=base["Dex"] + 25)
        stats = [{"stat": k, "label": label, "fmt": fmt, "scale": 1, "compPercent": pct,
                  "lowerIsBetter": False, "before": "%.17g" % base[k],
                  "after": "%.17g" % after[k], "order": i}
                 for i, (k, label, fmt, pct) in enumerate(lines) if after[k] != base[k]]
        return {"slot": slot, "replaces": {"name": replaces}, "metrics": after,
                "stats": stats, "dps": {"stat": "CombinedDPS", "before": base["CombinedDPS"],
                                        "after": after["CombinedDPS"]}}

    raw = {"known": True, "name": "Plague Whorl", "base": "Amethyst Ring", "unsupported": [],
           "levelReq": 50, "characterLevel": 92, "base_metrics": base,
           "results": [result("Ring 1", 1.064, "Storm Loop"),
                       result("Ring 2", 1.021, "Grim Band")],
           "dps_skill": "Spear of Solaris", "dps_mode": "main"}
    w = CompareWindow(theme)
    w.move(10, 10)
    w.show_item("Plague Whorl", "Amethyst Ring", "Rare")
    w.show_result(from_raw(raw), "YOUR BUILD  ·  Example build  ·  level 92 Huntress  ·  "
                                 "Spear of Solaris")
    for _ in range(6):
        qt.processEvents()
    w._fit()
    qt.processEvents()
    return w


CX = "Metadata/Items/Currency/"
CURRENCY = {   # made-up ids for the made-up hour: id -> the name shown
    CX + "CurrencyModValues": "Divine Orb", CX + "CurrencyRerollRare": "Chaos Orb",
    CX + "CurrencyAddModToRare": "Exalted Orb", CX + "CurrencyRemoveMod": "Orb of Annulment",
    CX + "CurrencyUpgradeToRare": "Regal Orb", CX + "CurrencyCorrupt": "Vaal Orb",
    CX + "CurrencyUpgradeMagicToRare": "Orb of Alchemy",
    CX + "CurrencyGemQuality": "Gemcutter's Prism", CX + "CurrencyRerollSocketNumbers":
    "Greater Jeweller's Orb", CX + "CurrencyDuplicate": "Mirror of Kalandra",
}


def exchange_book():
    """One made-up Currency Exchange hour (1 div = 380 ex = 12 c) as the window gets it:
    (book, now, have, want, favourites)."""
    import time
    from windhover.pricing.exchange_rates import ExchangeBook
    from windhover.pricing.prices import parse_currency_exchange
    ids = {name: key for key, name in CURRENCY.items()}
    div, ex, chaos = ids["Divine Orb"], ids["Exalted Orb"], ids["Chaos Orb"]

    def market(a, b, va, vb, low=None, high=None):
        low, high = low or (va, vb), high or (va, vb)
        return {"league": LEAGUE, "market_pair": [a, b], "volume_traded": {a: va, b: vb},
                "lowest_ratio": {a: low[0], b: low[1]}, "highest_ratio": {a: high[0], b: high[1]}}
    markets = [
        market(ex, div, 1_140_000, 3000, low=(396, 1), high=(368, 1)),
        market(chaos, div, 30_600, 2550, low=(12.6, 1), high=(11.4, 1)),
        market(ex, chaos, 190_000, 6000),
        market(ids["Orb of Annulment"], ex, 900, 46_800),
        market(ids["Regal Orb"], ex, 5200, 2080),
        market(ids["Vaal Orb"], ex, 4100, 9020),
        market(ids["Orb of Alchemy"], ex, 6400, 1600),
        market(ids["Gemcutter's Prism"], div, 820, 41),
        market(ids["Greater Jeweller's Orb"], ex, 1300, 23_400),
        market(ids["Mirror of Kalandra"], div, 2, 1300),
    ]
    hour = int(time.time()) // 3600 * 3600 - 3600
    table = parse_currency_exchange({"markets": markets}, LEAGUE, div, CURRENCY, 5)
    table.etag, table.fetched_at = str(hour), hour + 3600
    now = hour + 3600 + 600
    book = ExchangeBook([table], dict(CURRENCY), 5, now=now, reference=div)
    favourites = [(div, ex), (ids["Orb of Annulment"], ex), (chaos, ex)]
    return book, now, div, ex, favourites


def money(div: float) -> str:
    """A value in divines as the made-up hour shows it (1 div = 380 ex)."""
    if div >= 0.1:
        return f"{div:,.1f} div" if div < 100 else f"{div:,.0f} div"
    ex = div * 380
    return f"{ex:.1f} ex" if ex < 10 else f"{ex:.0f} ex"


def exchange_window(qt, theme: str):
    from windhover.ui.exchange_window import ExchangeWindow
    book, now, have, want, favourites = exchange_book()
    w = ExchangeWindow(theme)
    w.move(10, 10)
    w.open_window(LEAGUE)
    w.set_book(book, money, now, have, want, favourites, "")
    for _ in range(6):
        qt.processEvents()
    w._fit()
    qt.processEvents()
    return w


def mini_ring(qt, key: str):
    """The overlay minimised with no map running: the logo in its ring (in Yule with its hat,
    and its wreath when the code has one)."""
    from windhover.ui.festive import Festive
    from windhover.ui.overlay import OverlayWindow
    window = OverlayWindow(key)
    window.move(10, 10)
    window.show()
    window.set_collapsed(True)
    return wreathed(qt, window, key)


def wreathed(qt, window, key: str):
    """The minimised overlay as a picture with its Yule wreath on its edge (1.0.0.48; only in a
    theme with garlands), as the app attaches it; the window closed afterwards."""
    from windhover.ui.festive import Festive
    festive = Festive(lambda: IngameFestive(key))
    wreath = festive.wreath(window, window.wreath_circle)
    festive.sync()
    for _ in range(6):
        qt.processEvents()
    image = composite(window, [wreath])
    festive.stop()
    window.close()
    window.deleteLater()
    qt.processEvents()
    return image


def wheel_window(qt, app, key: str, festive=None):
    """The regex picker (Ctrl+Alt+R) with the made-up saved regexes, opened mid-screen; with
    `festive`, its Yule wreath, which the wheel paints itself under its slices (1.0.0.49)."""
    from PySide6.QtCore import QPoint
    from windhover.ui.regex_picker import RegexPicker
    picker = RegexPicker()
    if festive is not None:
        festive.wheel_wreath(picker)
    picker.set_theme(key)
    picker.set_scale(WHEEL_SIZE)   # Settings > Overlay's picker size (100 % by default)
    store = app.regex_store()
    picker.open_at(store.entries, store.limit, QPoint(960, 540))
    for _ in range(6):
        qt.processEvents()
    return picker


def backdrop(images, gap: int = 0, pad: int = 28):
    """The windows side by side on a plain dark background (the game would be behind them)."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
    dpr = images[0].devicePixelRatio()
    width = sum(i.width() / dpr for i in images) + gap * (len(images) - 1) + 2 * pad
    height = max(i.height() / dpr for i in images) + 2 * pad
    out = QImage(round(width * dpr), round(height * dpr), QImage.Format.Format_RGB32)
    out.setDevicePixelRatio(dpr)
    p = QPainter(out)
    grad = QLinearGradient(QPointF(0, 0), QPointF(width, height))
    grad.setColorAt(0, QColor("#1b1d22"))
    grad.setColorAt(1, QColor("#0e0f12"))
    p.fillRect(QRectF(0, 0, width, height), grad)
    x = pad
    for image in images:   # centred top to bottom
        p.drawImage(QPointF(x, pad + (height - 2 * pad - image.height() / dpr) / 2), image)
        x += image.width() / dpr + gap
    p.end()
    return out


# ---------------------------------------------------------------------------- main window parts

def fill_waystone_builder(builder) -> None:
    """Tiers 15 to 16, rare, at least 30 % item rarity, and three dangerous mods excluded,
    as clicks would set them."""
    from windhover.ui.pages.regex_builder import EXCLUDE
    builder.tier_min.setValue(15)
    builder.rarity["rare"].setChecked(True)
    next(iter(builder.minimums.values())).setValue(30)   # the first: item rarity
    excluded = ("extra chaos", "poison on hit", "break armour")
    for mod in builder.data.mods:
        if any(word in mod.text.lower() for word in excluded):
            builder.tick(mod.id, EXCLUDE)


# ---------------------------------------------------------------------------- Find upgrades

BUILD_XML = """<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
	<Build className="Huntress" targetVersion="0_1" level="92" ascendClassName="Amazon" mainSocketGroup="1">
		<PlayerStat stat="Life" value="4212"/>
		<PlayerStat stat="CombinedDPS" value="148205"/>
	</Build>
	<Tree activeSpec="1">
		<Spec title="Endgame" treeVersion="0_5" nodes="1,2,3"/>
	</Tree>
	<Skills activeSkillSet="1">
		<SkillSet id="1" title="Mapping">
			<Skill mainActiveSkill="1" label="" enabled="true">
				<Gem skillId="SpearThrowPlayer" gemId="Metadata/Items/Gem/SkillGemPlayerDefaultSpearThrow" nameSpec="Spear Throw"/>
			</Skill>
		</SkillSet>
	</Skills>
	<Items activeItemSet="1">
ITEMS
		<ItemSet useSecondWeaponSet="false" title="Main" id="1">
SLOTS
		</ItemSet>
	</Items>
</PathOfBuilding2>
"""
GEAR = [  # (slot, rarity, name, base, lines): made-up rares, real uniques' names
    ("Weapon 1", "RARE", "Storm Point", "Winged Spear",
     ["Adds 31 to 52 Physical Damage", "+3 to Level of all Projectile Skills"]),
    ("Helmet", "RARE", "Doom Crown", "Jade Tiara", ["+92 to maximum Life"]),
    ("Body Armour", "UNIQUE", "Sacrosanctum", "Corvus Mantle", []),
    ("Gloves", "RARE", "Grim Grasp", "Sirenscale Gloves",
     ["+61 to maximum Life", "+24% to Cold Resistance"]),
    ("Boots", "RARE", "Gale Stride", "Sekhema Sandals",
     ["30% increased Movement Speed", "+70 to maximum Life"]),
    ("Belt", "UNIQUE", "Mageblood", "Utility Belt", []),
    ("Amulet", "RARE", "Rune Charm", "Absent Amulet", ["+28 to Dexterity"]),
    ("Ring 1", "RARE", "Storm Loop", "Breach Ring", ["+34% to Fire Resistance"]),
    ("Ring 2", "RARE", "Grim Band", "Pearl Ring", ["+38% to Lightning Resistance"]),
]
BASES_LUA = {"Winged Spear": ("Spear", None), "Jade Tiara": ("Helmet", "Energy Shield"),
             "Corvus Mantle": ("Body Armour", "Evasion/Energy Shield"),
             "Sirenscale Gloves": ("Gloves", "Energy Shield"),
             "Sekhema Sandals": ("Boots", "Evasion/Energy Shield"),
             "Utility Belt": ("Belt", None), "Absent Amulet": ("Amulet", None),
             "Breach Ring": ("Ring", None), "Pearl Ring": ("Ring", None)}


def write_build(folder: Path) -> tuple[Path, Path]:
    """A fake Path of Building folder (the tests' stand-in, no PoB inside) and a made-up
    build file, "Example build"."""
    from tests.test_pob_window import fake_pob_folder
    pob = fake_pob_folder(folder)
    bases = pob / "Data" / "Bases"
    bases.mkdir(parents=True)
    lua = "".join(f'itemBases["{name}"] = {{\n\ttype = "{kind}",\n'
                  + (f'\tsubType = "{sub}",\n' if sub else "")
                  + "\treq = { level = 1, },\n}\n"
                  for name, (kind, sub) in BASES_LUA.items())
    (bases / "readme.lua").write_text(lua, encoding="utf-8")
    items = "\n".join(f'\t\t<Item id="{i}">\n\t\t\tRarity: {rarity}\n{name}\n{base}\n'
                      + "".join(line + "\n" for line in lines) + "\t\t</Item>"
                      for i, (_, rarity, name, base, lines) in enumerate(GEAR, 1))
    slots = "\n".join(f'\t\t\t<Slot name="{slot}" itemId="{i}"/>'
                      for i, (slot, *_rest) in enumerate(GEAR, 1))
    builds = folder / "builds"
    builds.mkdir(exist_ok=True)
    build = builds / "Example build.xml"
    build.write_text(BUILD_XML.replace("ITEMS", items).replace("SLOTS", slots),
                     encoding="utf-8")
    return pob, build


class FakeTradeSite:
    """The trade site as a fake: a search finds the gloves listed in the test fixtures, each
    once, at made-up prices; nothing leaves this process."""

    def __init__(self):
        import json
        from tests.pricing_fakes import fixture
        seen, self.entries = set(), []
        for name in ("trade_fetch_poe2_rares.json", "trade_fetch_wearable.json"):
            for entry in fixture(name)["result"]:
                item = (entry or {}).get("item") or {}
                if item.get("typeLine") == "Sirenscale Gloves" and item.get("name") not in seen:
                    seen.add(item.get("name"))
                    self.entries.append(json.loads(json.dumps(entry)))
        for i, entry in enumerate(self.entries):
            entry["id"] = f"{i + 1:064x}"
            entry["listing"]["price"] = {"type": "~b/o", "amount": [12, 18, 25, 32, 45, 60][i % 6],
                                         "currency": "exalted"}
            entry["listing"]["account"] = {"name": f"Seller{i}#0000"}
        self.requests = []

    def send(self, method, url, headers, body):
        from windhover.pricing.http import ALLOWED_HOSTS, check_request
        from tests.pricing_fakes import ok
        check_request(url, headers, ALLOWED_HOSTS)
        self.requests.append(url)
        if "/api/trade2/search/" in url:
            return ok({"id": "Example", "result": [e["id"] for e in self.entries],
                       "total": len(self.entries)})
        if "/api/trade2/fetch/" in url:
            ids = url.split("/fetch/")[1].split("?")[0].split(",")
            return ok({"result": [e for e in self.entries if e["id"] in ids]})
        return ok(exchange_hour())


def exchange_hour() -> dict:
    """One made-up Currency Exchange hour for the league: 1 div = 12 c = 380 ex."""
    import time
    cur = "Metadata/Items/Currency/"
    div, chaos, exalted = cur + "CurrencyModValues", cur + "CurrencyRerollRare", \
        cur + "CurrencyAddModToRare"

    def market(a, b, ratio_a, ratio_b):
        ratio = {a: ratio_a, b: ratio_b}
        return {"league": LEAGUE, "market_id": f"{a}|{b}", "market_pair": [a, b],
                "volume_traded": {a: 100 * ratio_a, b: 100 * ratio_b},
                "lowest_stock": {a: ratio_a, b: ratio_b},
                "highest_stock": {a: 50 * ratio_a, b: 50 * ratio_b},
                "lowest_ratio": ratio, "highest_ratio": ratio}
    return {"next_change_id": int(time.time()) // 3600 * 3600,
            "markets": [market(chaos, div, 12, 1), market(div, exalted, 1, 380)]}


def wait_for(qt, app, done, seconds: float = 30) -> None:
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for job in list(getattr(app, "_jobs", [])):
            job.wait(50)
        qt.processEvents()
        if done():
            break
        time.sleep(0.02)
    qt.processEvents()


def find_upgrades_shot(studio):
    """The Build page with Find upgrades open for the gloves, after one search: the slot's
    stats measured by the (fake) Path of Building, the listings compared with the build."""
    app = studio.app()
    qt = studio.qt
    app._http = FakeTradeSite()
    window = studio.main_window("Build", size=UPGRADES_WINDOW)
    page = window.build_page
    studio.settle(12)
    page.open_upgrades("Gloves")
    panel = page.upgrade_panel()
    wait_for(qt, app, lambda: bool(panel.stat_results) and app._pob_job is None)
    panel.search_button.click()
    wait_for(qt, app, lambda: panel.check is not None and bool(panel.listings) and all(
        r.measure is not None or r.problem for r in panel.listings)
        and app._pob_job is None and not app._pob_tasks)
    studio.settle(12)
    panel.scroll.verticalScrollBar().setValue(0)   # from the top: your item, what to look for
    studio.settle(6)
    return studio.grab(window)


if __name__ == "__main__":
    main()
