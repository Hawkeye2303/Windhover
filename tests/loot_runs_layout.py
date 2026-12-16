"""Run by tests/test_loot_runs.py in a subprocess (real Windows fonts): the Runs page with a
run's loot open (currency, a unique, an unpriced item, the costs), in each theme at
1024x640, 1280x800 and 1920x1080. Checks that nothing is squeezed (tests/layout_check.py),
that the loot block's pictures are 1.5 times the text and at least 24 px, centred on their
line (v0.52.1; also in the loot window), that every line keeps its name and
value visible, and that after one resize the layout settles: further event passes move
nothing. Prints one JSON line. Offscreen; sends nothing."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402,F401  (adds src/ to sys.path)
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

SIZES = [(1024, 640), (1280, 800), (1920, 1080)]
THEMES = ("gold", "blue", "violet", "yule")


def geometry(root: QWidget) -> dict:
    return {id(w): (type(w).__name__, w.geometry().getRect())
            for w in root.findChildren(QWidget) if w.isVisible()}


def picture_problems(name: str, picture, row, text_height: float) -> list[str]:
    """1.5 times the text, at least 24 px, square, centred on its row (v0.52.1)."""
    from windhover.ui.loot_picture import picture_side
    found = []
    side = picture.width()
    if side < 24:
        found.append(f"{name}: picture {side} px, below 24")
    if abs(side - picture_side(text_height)) > 1:
        found.append(f"{name}: picture {side} px for text {text_height:.0f} px")
    if picture.height() != side:
        found.append(f"{name}: picture not square")
    top = picture.mapTo(row, picture.rect().topLeft()).y()
    if abs((top + side / 2) - row.height() / 2) > 1.5:
        found.append(f"{name}: picture not centred on its row")
    if top < 0 or top + side > row.height():
        found.append(f"{name}: picture cut by its row")
    return found


def loot_window_problems(app, theme_key: str) -> list[str]:
    """The loot window's picture by the same rule, beside the item's name."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QFontMetricsF
    from tests.layout_check import settle
    flow = app.loot_flow_widget()
    window = flow.window_widget()
    window.set_theme(theme_key)
    window.show_item("Crypt", "Plague Whorl", "Amethyst Ring", "Rare", None)
    window.open_at(QPoint(100, 100))
    settle()
    head = window.picture.parentWidget()
    text = QFontMetricsF(window.window_theme.font("body")).height()
    found = picture_problems("loot window", window.picture, head, text)
    window.close_window()
    return [f"{theme_key}: {p}" for p in found]


def column_problems(detail) -> list[str]:
    """v0.55.3: the column header's words over the figures (Amount, Price, Value end where
    the figures end, Rate starts where the rates start), the costs' total and the totals row
    ending on the Value column; Log loot / Add item after the last line, before Costs."""
    found = []

    def edge(w, right=True) -> int:
        r = w.rect()
        return w.mapTo(detail, r.topRight() if right else r.topLeft()).x()

    header, first = detail.header, detail.lines[0]
    for key in ("amount", "price", "value"):
        if abs(edge(getattr(header, key)) - edge(getattr(first, key))) > 1:
            found.append(f"header {key} not over its column")
    if abs(edge(header.rate, False) - edge(first.rate, False)) > 1:
        found.append("header rate not over its column")
    value = edge(first.value)
    if abs(edge(detail.costs_total) - value) > 1:
        found.append("costs total not on the Value column")
    money = [w for pair in detail.totals.parts.values() for w in pair if w.isVisible()]
    if abs(max(edge(w) for w in money) - value) > 1:
        found.append("totals not ending on the Value column")
    last = detail.lines[-1]
    below = last.mapTo(detail, last.rect().bottomLeft()).y()
    buttons = detail.log_button.mapTo(detail, detail.log_button.rect().topLeft()).y()
    costs = detail.costs_heading.mapTo(detail, detail.costs_heading.rect().topLeft()).y()
    if not below + 8 <= buttons < costs - 8:
        found.append("Log loot / Add item not between the items and the costs with room")
    return found


def stock(app, run_id: int) -> None:
    from windhover import loot
    from tests.test_ui import item_text
    rates = loot.Rates({"Exalted Orb": 400.0, "Chaos Orb": 10.0, "Divine Orb": 1.0},
                       1_796_400_000)
    add = app.store.add_loot
    add(run_id, kind="currency", name="Exalted Orb", base_type="Exalted Orb",
        rarity="Currency", amount=23, price=1.0, currency="Exalted Orb",
        rates=rates.to_json(), rate_hour=rates.hour, value_div=23 / 400)
    add(run_id, kind="currency", name="Chaos Orb", base_type="Chaos Orb", rarity="Currency",
        amount=40, price=1.0, currency="Chaos Orb", rates=rates.to_json(),
        rate_hour=rates.hour, value_div=4.0)
    add(run_id, kind="unique", name="Atziri's Rule", base_type="Reflecting Staff",
        rarity="Unique", item_text=item_text("atziris_rule"), amount=1, price=6.5,
        currency="Exalted Orb", rates=rates.to_json(), rate_hour=rates.hour,
        value_div=6.5 / 400)
    add(run_id, kind="other", name="Plague Whorl", base_type="Amethyst Ring", rarity="Rare",
        item_text=item_text("rare_ring"), amount=1)
    app.store.set_cost(run_id, "waystone", amount=40, currency="Exalted Orb",
                       rates=rates.to_json(), rate_hour=rates.hour, value_div=0.1)


def main() -> None:
    from windhover.config.settings import Settings
    from windhover.config.startup import StartWithWindows
    from windhover.ui.app import OverlayApp
    from tests.layout_check import settle, squeezed
    from tests.test_hotkeys import FakeBackend
    from tests.test_ui import FakeRunKey, recent_log
    qt = QApplication.instance() or QApplication([])
    problems: dict[str, list[str]] = {}
    checked = []
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        log = folder / "Client.txt"
        log.write_bytes(recent_log())
        settings = folder / "settings.json"
        builds = folder / "builds"            # never the user's own Documents folder
        builds.mkdir()
        Settings(client_txt=str(log), league="Standard",
                 pob_builds_folder=str(builds)).save(settings)
        app = OverlayApp(qt, settings_path=settings, db_path=folder / "test.db",
                         hotkey_backend=FakeBackend(),
                         startup=StartWithWindows(FakeRunKey(), command="x"))
        app.samples_dir = folder / "samples"   # never the real samples/
        app.show()
        app.timer.stop()
        app.open_main_window()
        window = app.main_window
        window.show_page("Runs")
        page = window.runs_page
        settle()
        run_id = next(page.table.run_id(r) for r in range(page.row_count)
                      if page.table.run_id(r) is not None)
        stock(app, run_id)
        page.refresh()
        page.toggle_run(run_id)
        settle()
        for theme_key in THEMES:
            window.set_theme(theme_key)
            settle()
            for size in SIZES:
                label = f"{theme_key} {size[0]}x{size[1]}"
                found = []
                window.resize(*size)
                settle()
                detail = page.details.get(run_id)
                if detail is None:
                    problems[label] = ["the run's loot isn't open"]
                    continue
                found += squeezed(window)
                for line in detail.lines:
                    if line.name.width() < 60:
                        found.append(f"{line.line.name}: name only {line.name.width()} px")
                    if line.value.width() < line.value.sizeHint().width():
                        found.append(f"{line.line.name}: value cut")
                    text = max(line.name.fontMetrics().height(),
                               line.amount.fontMetrics().height())
                    found += picture_problems(line.line.name, line.picture, line, text)
                    if line.geometry().right() > detail.width():
                        found.append(f"{line.line.name}: wider than the block")
                found += column_problems(detail)
                row = next(i for i, r in enumerate(page.table.model().rows)
                           if r.detail == run_id)
                if page.table.rowHeight(row) < detail.sizeHint().height():
                    found.append("the loot row is shorter than its block")
                # one resize, then the layout settles: more passes move nothing
                window.resize(size[0] + 37, size[1] + 23)
                settle()
                placed = geometry(window)
                settle()
                if geometry(window) != placed:
                    found.append("still moving after one resize")
                found += [f"after resize: {p}" for p in squeezed(window)]
                window.resize(*size)
                settle()
                if found:
                    problems[label] = found
                checked.append(label)
            found = loot_window_problems(app, theme_key)
            if found:
                problems[f"{theme_key} loot window"] = found
        app.quit()
    print(json.dumps({"problems": problems, "checked": checked}))


if __name__ == "__main__":
    main()
