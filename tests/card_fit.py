"""Run by tests/test_item_view.py in a subprocess with the real Windows fonts
(QT_QPA_FONTDIR): builds the item card for the maintainer's two items (Bramble Mitts, Drillneck)
and made-up staves that grant one or two skills (1.0.12.3) in every theme, as the trade results and the Build page show them, and prints, as JSON on
the last line, the lines shown shorter than their wrapped text needs ("cut") and each card's
window width (the card and the frame's margins; v0.44.0: the game's narrow box, long lines
wrap)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication([])
    from tests.test_item_view import granting_staff, pob_text, trade_item
    from windhover.ui import themes
    from windhover.ui.item_card import FRAME_MARGINS, ItemCard
    from PySide6.QtWidgets import QLabel
    from windhover.ui.item_view import from_pob, from_trade, mark_bonded
    views = {
        "trade Bramble Mitts": lambda: mark_bonded(from_trade(trade_item("Bramble Mitts")),
                                                   False),
        "trade Drillneck": lambda: from_trade(trade_item("Drillneck")),
        "trade one granted skill": lambda: from_trade(granting_staff("Level 18 Soulrend")),
        "trade two granted skills": lambda: from_trade(granting_staff(
            "Level 20 A Skill With A Much Longer Name Than Any Skill The Game Has Today",
            "Shrapnel Trap")),
        "build Bramble Mitts": lambda: from_pob(pob_text("bramble_mitts.pob.txt"),
                                                bonded_active=False),
        "build Drillneck": lambda: from_pob(pob_text("drillneck.pob.txt")),
    }
    cut, widths = {}, {}
    for key, t in themes.THEMES.items():
        for name, make in views.items():
            card = ItemCard(make(), t)
            card.adjustSize()
            card.show()
            app.processEvents()
            widths[f"{key} {name}"] = card.width() + FRAME_MARGINS[0] + FRAME_MARGINS[2]
            for label in card.findChildren(QLabel):
                if not label.isVisible() or not label.text():
                    continue
                need = (label.heightForWidth(label.width()) if label.wordWrap()
                        else QFontMetrics(label.font()).height())
                wide = label.wordWrap() or label.sizeHint().width() <= label.width() + 1
                if label.height() < need or not wide:
                    cut.setdefault(f"{key} {name}", []).append(label.text()[-60:])
            card.deleteLater()
    print(json.dumps({"cut": cut, "widths": widths}))


if __name__ == "__main__":
    main()
