"""Run by tests/test_overlay_notes.py in a subprocess with QT_SCALE_FACTOR set and the real
Windows fonts (v0.50.1, the maintainer's report: the ring's edge sat on the figures, two wrapped
notes made the overlay much taller). Builds the overlay in every in-game theme, at 100 % and
30 % opacity, with every content from the smallest (not tracking) to the largest (a long map
name over two lines, +1 level run, league areas, a session over 10 hours, 100+ maps), with
no note, a warning, information and both; checks that no two parts overlap or touch, all
stay inside the panel, the ring keeps a gap to the figures, the notes never change the
height, every short note text fits on its line without being cut, and no figure is cut.
The overlay has one size (PANEL_WIDTH); Windows' display scaling is what changes its pixels.
Prints one JSON line: the problems found and the heights seen. Offscreen; sends nothing."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402,F401  (adds src/ to sys.path)
from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

MIN_RING_GAP = 4
"""The least gap (px) between the ring and the figures below it."""


def contents():
    from windhover.ui.view_model import OverlayView
    stats = (("1:42:18", "session", ""), ("14", "maps", ""), ("8.2", "per hour", ""),
             ("5:33", "median", ""), ("2", "deaths", "bad"))
    long_stats = (("12:34:56", "session", ""), ("123", "maps", ""), ("11.5", "per hour", ""),
                  ("1:05:33", "median", ""), ("108", "deaths", "bad"))
    return {
        "not tracking": OverlayView("Not tracking"),
        "hideout": OverlayView("No active run", location="Hideout: Canal Hideout",
                               session="…", stats=stats[:2] + stats[-1:]),
        "short run": OverlayView("Crypt", "Map · level 80", "4:12", "", "", "…", True,
                                 stats=stats, progress=0.5),
        "long values": OverlayView("Untainted Paradise of the Abyssal Depths",
                                   "Map · level 82 · +1 level run", "10:02:41",
                                   "incl. 1:05:22 in league areas", "", "…", True,
                                   stats=long_stats, progress=1.3),
        "long area": OverlayView("No active run",
                                 location="Hideout: Brine King's Reef Hideout of the Drowned",
                                 session="…", stats=long_stats),
    }


def note_sets():
    """(name, notes): every short text the app can show, as the only note, and the most
    crowded lines: a warning with "+N", the catch-up with Details and ✕."""
    from windhover import catch_up, leagues
    from windhover.ui.app import OVERLAY_SHORT
    from windhover.ui.view_model import OverlayNote
    warnings = list(OVERLAY_SHORT.values())
    warnings += [leagues.problem_short(leagues.NO_LEAGUE),
                 leagues.problem_short("X starts 2026-12-11 21:00 (your time). Until then …"),
                 leagues.problem_short("X has ended (2026-12-08 10:00). Pick …"),
                 leagues.problem_short("The trade site's league list doesn't have X. Pick …"),
                 leagues.problem_short("something new")]
    from windhover.ui.loot_mode import NOTE_SHORTS
    infos = [catch_up.NOT_CAUGHT_SHORT, catch_up.UNDONE_SHORT, "+999 maps caught up",
             "+999 runs caught up", "999 runs corrected"]
    loot_notes = list(NOTE_SHORTS)   # loot mode's (v0.51.0): no Details, no ✕
    sets = [("none", ())]
    info = lambda s: OverlayNote(s, s + " (full)", warning=False, link="Details",
                                     action="catch_up", closable=True)
    warn = lambda s: OverlayNote(s, s + " (full)")
    for text in warnings:
        sets.append((f"warning {text}", (warn(text),)))
        sets.append((f"warning {text} +9", (warn(text),) + (warn("x"),) * 8 + (info("y"),)))
    for text in infos:
        sets.append((f"info {text}", (info(text),)))
    for text in loot_notes:
        sets.append((f"loot {text}", (OverlayNote(text, text + " (full)", warning=False),)))
    sets.append(("both", (warn(warnings[-5]), info(infos[2]))))
    return sets


def parts(window):
    """Every visible widget in the panel, by its parent."""
    found = {}
    for w in window._panel.findChildren(QWidget):
        if w.isVisibleTo(window) and not w.isWindow():
            found.setdefault(w.parentWidget(), []).append(w)
    return found


def problems_of(window, label):
    from windhover.ui.overlay import MARGINS, PANEL_WIDTH
    found = []
    panel = window._panel.rect()
    inner = panel.adjusted(MARGINS[0], MARGINS[1], -MARGINS[2], -MARGINS[3])
    for parent, kids in parts(window).items():
        for i, a in enumerate(kids):
            box = QRect(a.mapTo(window._panel, QPoint(0, 0)), a.size())
            if not inner.contains(box):
                found.append(f"{label}: {a.objectName() or type(a).__name__} {box.getRect()} "
                             f"outside {inner.getRect()}")
            for b in kids[i + 1:]:
                # touching counts: one pixel more on the right and the bottom
                if a.geometry().adjusted(0, 0, 1, 1).intersects(b.geometry()):
                    found.append(f"{label}: {a.objectName() or type(a).__name__} "
                                 f"{a.geometry().getRect()} touches "
                                 f"{b.objectName() or type(b).__name__} {b.geometry().getRect()}")
    if window.width() != PANEL_WIDTH or window.size() != window._panel.size():
        found.append(f"{label}: window {window.size().toTuple()} panel "
                     f"{window._panel.size().toTuple()}")
    bands = window.bands
    below = [bands[k] for k in ("stats", "end") if k in bands]
    ring = bands["ring"]
    for b in below:
        if b.top() - (ring.bottom() + 1) < MIN_RING_GAP:
            found.append(f"{label}: ring {ring.getRect()} too close to {b.getRect()}")
    words = bands["words"]
    for b in below:
        if b.top() <= words.bottom():
            found.append(f"{label}: words {words.getRect()} reach {b.getRect()}")
    # nothing cut: the words' lines as tall as their text needs, figures as wide
    for w in window._words:
        if w.isVisibleTo(window) and w.height() < w.heightForWidth(w.width()):
            found.append(f"{label}: '{w.text()}' cut ({w.height()} < "
                         f"{w.heightForWidth(w.width())})")
    for value, words_label in window.session.cells:
        if value.isVisibleTo(window):
            for lab in (value, words_label):
                need = lab.fontMetrics().horizontalAdvance(lab.text())
                if lab.width() < need:
                    found.append(f"{label}: figure '{lab.text()}' cut ({lab.width()} < {need})")
    line = window.note_line
    long_loot = line.notes and line.notes[0].short.startswith(("Loot →", "+999 Exalted",
                                                               "Costs →"))
    if line.notes:
        if line.elided() and not long_loot:   # a long map name may be elided (tooltip)
            found.append(f"{label}: note '{line.notes[0].short}' cut to '{line.text.text()}'")
        if not line.isVisibleTo(window):
            found.append(f"{label}: note line hidden")
    return found


def main() -> None:
    from windhover.ui.overlay import MINI_SIZE, OverlayWindow
    qt = QApplication.instance() or QApplication([])
    problems, heights, left_out = [], {}, {}
    import dataclasses
    for theme in ("gold", "blue", "violet", "yule"):
        window = OverlayWindow(theme)
        window.show()
        for opacity in (100, 30):
            window.set_opacity(opacity)
            window.set_loot(opacity == 30)   # the Loot button off and on (v0.51.0)
            for name, view in contents().items():
                seen = set()
                for notes_name, notes in note_sets():
                    window.show_view(dataclasses.replace(view, notes=notes))
                    qt.processEvents()
                    label = f"{theme} {opacity}% {name} / {notes_name}"
                    problems += problems_of(window, label)
                    seen.add(window.height())
                    if window.session.left_out:
                        left_out[label] = window.session.left_out
                if len(seen) != 1:
                    problems.append(f"{theme} {opacity}% {name}: heights {sorted(seen)} "
                                    f"change with the notes")
                heights[f"{theme} {opacity}% {name}"] = sorted(seen)
        window.set_collapsed(True)
        qt.processEvents()
        if window.size().toTuple() != (MINI_SIZE, MINI_SIZE):
            problems.append(f"{theme}: collapsed {window.size().toTuple()}")
        window.set_collapsed(False)
        window.close()
        window.deleteLater()
    print(json.dumps({"problems": problems[:40], "count": len(problems), "heights": heights,
                      "left_out": dict(list(left_out.items())[:10])}))


if __name__ == "__main__":
    main()
