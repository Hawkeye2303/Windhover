"""Layout checks for the main window (v0.24.1, the maintainer's report of 2026-12-07: opening
About or a Regex tab grew the window). Used by tests/test_ui.py, also in a subprocess with
QT_SCALE_FACTOR set (it must be set before the QApplication exists).

`squeezed(root)`: every visible widget under root that got less room than it needs: smaller
than its own minimum (an explicit minimum size wins over the hint, as in Qt's layouts), a
wrapped label shorter than its text, a wrapping row (FlowLayout, nested ones too) shorter
than its lines, or two items of one layout drawn over each other.
Qt's own parts of composite widgets (spin box and combo box editors, scroll bars, table
headers, tool buttons) are left out.
"""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel, QLayout, QWidget

from windhover.ui.widgets import FlowLayout

_INTERNAL = ("QToolButton", "QHeaderView", "QScrollBar")
_COMPOSITE = ("QComboBox", "DropDown", "SearchDropDown", "QSpinBox", "Spin", "QLineEdit",
              "QAbstractSpinBox", "QDoubleSpinBox", "QKeySequenceEdit")


def squeezed(root: QWidget) -> list[str]:
    out: list[str] = []

    def name(w: QWidget) -> str:
        return f"{type(w).__name__}#{w.objectName()}"

    def walk(parent: QWidget) -> None:
        if type(parent).__name__ in _COMPOSITE:
            return
        for w in parent.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if not w.isVisible() or w.isWindow() or type(w).__name__ in _INTERNAL:
                continue
            hint, explicit = w.minimumSizeHint(), w.minimumSize()
            need = QSize(explicit.width() or hint.width(), explicit.height() or hint.height())
            wrapped = isinstance(w, QLabel) and w.wordWrap()
            if wrapped:
                if w.height() < w.heightForWidth(w.width()) - 1:
                    out.append(f"{name(w)} cut: {w.height()} < {w.heightForWidth(w.width())} "
                               f"({w.text()[:40]!r})")
            else:
                if w.width() < need.width() - 1:
                    out.append(f"{name(w)} narrow: {w.width()} < {need.width()}")
                if w.height() < need.height() - 1:
                    out.append(f"{name(w)} short: {w.height()} < {need.height()}")
            if w.layout() is not None:
                layouts(w, w.layout())
            walk(w)

    def layouts(owner: QWidget, layout: QLayout) -> None:
        """Every layout under a widget's own, nested ones included: a wrapping row given
        fewer lines than it needs, and items of one layout drawn over each other."""
        if isinstance(layout, FlowLayout):
            rect = layout.geometry()
            if rect.height() < layout.heightForWidth(rect.width()) - 1:
                out.append(f"{name(owner)} wrapped row cut: {rect.height()} < "
                           f"{layout.heightForWidth(rect.width())}")
        shown = []
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.layout() is not None:
                layouts(owner, item.layout())
                shown.append((item.layout().geometry(), f"layout {i}"))
            elif item.widget() is not None and item.widget().isVisible():
                shown.append((item.widget().geometry(), name(item.widget())))
        for a in range(len(shown)):
            for b in range(a + 1, len(shown)):
                if shown[a][0].intersected(shown[b][0]).height() > 1 and \
                        shown[a][0].intersected(shown[b][0]).width() > 1:
                    out.append(f"{name(owner)}: {shown[a][1]} overlaps {shown[b][1]}")

    walk(root)
    return out


def settle() -> None:
    """A few event passes: a builder shown for the first time places its options (beside
    or above the mods) once its height is known, which takes a pass or two."""
    for _ in range(4):
        QApplication.processEvents()


def check_every_page(window, sizes, themes=(None,)) -> dict:
    """{(size, page or 'Regex/<view>'[, theme]): problems} for each theme (None = as it is),
    each size (None = as it is), every page and every Regex view (the Saved view with an
    entry open); also whether the window kept its size while the pages were shown and
    the themes switched."""
    from windhover.ui.pages.regex import VIEWS
    found = {}
    for theme_key in themes:
        if theme_key is not None:
            size = window.size().toTuple()
            window.set_theme(theme_key)
            settle()
            if window.size().toTuple() != size:
                found[(size, f"theme {theme_key}")] = [
                    f"window resized {size} -> {window.size().toTuple()}"]
        for key, problems in _check_sizes(window, sizes, VIEWS).items():
            found[key + ((theme_key,) if theme_key is not None else ())] = problems
    return found


BESIDE_FROM = (1140, 720)
"""From this window size up a builder's options in the compact layout stay beside the
mods, as in layout B2 (v0.33.1, the maintainer's rule): only a smaller window may put them above
the list. The expanded layout (v0.59.0, the default) has them across the top at any size,
with Name and Note open from 1024x640 up."""


def _options_placed(page, key, size) -> list[str]:
    builder = getattr(page, "builders", {}).get(key) if key else None
    panel = getattr(builder, "options_panel", None)
    if panel is None:
        return []
    place = builder.options_place()
    if builder.expanded:
        problems = [] if place == "top" else [f"expanded options at {place!r}"]
        if size[0] >= 1024 and size[1] >= 640 and not builder.details.isVisible():
            problems.append(f"Name and Note behind the toggle at {size}")
        return problems
    if size[0] < BESIDE_FROM[0] or size[1] < BESIDE_FROM[1] or place == "side":
        return []
    return [f"options above the mods at {size}"]


def _check_sizes(window, sizes, VIEWS) -> dict:   # noqa: N803
    found = {}
    for size in sizes:
        if size is not None:
            window.resize(*size)
        settle()
        before = window.size().toTuple()
        for name, _, page in window.pages:
            window.show_page(name)
            settle()
            views = ([key for key, _, _ in VIEWS] if name == "Regex"
                     else list(page.sections) if name == "Settings" else [None])
            for key in views:
                if name == "Settings":   # every section (v0.34.2), the remembered one left as is
                    page.show_section(key, remember=False)
                    settle()
                elif key is not None:
                    page.show_view(key)
                    if key == "saved" and page.store.entries:   # the side editor open
                        page.open_entry(page.store.entries[0].id)
                    settle()
                label = f"{name}/{key}" if key else name
                problems = squeezed(window)
                problems += _options_placed(page, key, before)
                if window.size().toTuple() != before:
                    problems.append(f"window resized {before} -> {window.size().toTuple()}")
                    window.resize(*before)
                    QApplication.processEvents()
                if problems:
                    found[(before, label)] = problems
    return found
