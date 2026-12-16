"""What the main window's pages share beyond ui/kit.py: the page's outer margins.

Since part 2 of the redesign (v0.34.x) every page is built from ui/kit.py (docs/ui.md); the
older card, label and header helpers that lived here are gone.
"""
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .. import theme
from ..kit import restyle  # noqa: F401  (re-exported for older imports)


def page_column(page: QWidget, header: QWidget) -> QVBoxLayout:
    """The page's outer layout (standard margins) with the header on top; add the body
    to the returned layout."""
    layout = QVBoxLayout(page)
    layout.setContentsMargins(theme.SPACE_XL, theme.SPACE_XL, theme.SPACE_XL, theme.SPACE_L)
    layout.setSpacing(0)
    layout.addWidget(header)
    layout.addSpacing(theme.SPACE_L)
    return layout
