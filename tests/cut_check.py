"""Finds text or numbers a window cuts (v0.56.1, the maintainer's report: the build comparison
window cut its whole right side for a ring with three ring slots). Used by
tests/compare_cut.py and the build comparison tests.

A widget is cut when:
- part of it lies outside the area its parents show, sideways (a scroll area may hide rows
  above or below: that is scrolling, not cutting);
- a one-line label's text is wider than the label (our own eliding labels are checked against
  their full text: shortened with "…" counts as cut);
- a wrapping label is shorter than the height its text needs at its width;
- a button is narrower than its text needs.
"""
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QLabel, QPushButton, QScrollBar, QWidget


def _name(w: QWidget) -> str:
    text = ""
    for attr in ("_full", "text"):
        value = getattr(w, attr, None)
        value = value() if callable(value) else value
        if isinstance(value, str) and value:
            text = value
            break
    return f"{type(w).__name__}#{w.objectName()} {text[:50]!r}"


def _visible_columns(w: QWidget, window: QWidget) -> tuple[int, int]:
    """The left and right edge (window pixels) of the part of `w` its parents show."""
    left = w.mapTo(window, QPoint(0, 0)).x()
    right = left + w.width()
    parent = w.parentWidget()
    while parent is not None and parent is not window:   # a scroll area's viewport is one
        x = parent.mapTo(window, QPoint(0, 0)).x()
        left, right = max(left, x), min(right, x + parent.width())
        parent = parent.parentWidget()
    return max(left, 0), min(right, window.width())


def cut_widgets(window: QWidget) -> list[str]:
    out: list[str] = []
    for w in window.findChildren(QWidget):
        if not w.isVisibleTo(window) or w.isWindow() or isinstance(w, QScrollBar):
            continue
        if any(isinstance(p, QScrollBar) for p in _parents(w, window)):
            continue
        if w.width() <= 0:
            continue
        left, right = _visible_columns(w, window)
        start = w.mapTo(window, QPoint(0, 0)).x()
        if left > start + 1 or right < start + w.width() - 1:
            out.append(f"{_name(w)} sideways cut: shows {left}-{right} of "
                       f"{start}-{start + w.width()}")
            continue
        full = getattr(w, "_full", None)
        if isinstance(full, str) and isinstance(w, QLabel) and not w.wordWrap():
            # our own eliding labels (ElidedLabel): their full text must fit
            need = QFontMetrics(w.font()).horizontalAdvance(full)
            if need > w.width():
                out.append(f"{_name(w)} shortened: {w.width()} < {need}")
            continue
        if hasattr(w, "parts") and callable(getattr(w, "parts")) and isinstance(w, QLabel):
            main, base = w.parts(w.width())   # NameBaseLabel
            if main + base != w.text():
                out.append(f"{_name(w)} shortened: {main + base!r}")
            continue
        if isinstance(w, QLabel) and w.text() and w.pixmap().isNull():
            if w.wordWrap():
                if w.height() < w.heightForWidth(w.width()) - 1:
                    out.append(f"{_name(w)} wrapped text cut: {w.height()} < "
                               f"{w.heightForWidth(w.width())}")
            else:
                inner = w.contentsRect().width() - 2 * max(0, w.margin()) - max(0, w.indent())
                lines = w.text().split("\n")
                need = max(QFontMetrics(w.font()).horizontalAdvance(line) for line in lines)
                if need > inner + 1:
                    out.append(f"{_name(w)} text cut: {inner} < {need}")
        elif isinstance(w, QPushButton) and w.text():
            if w.width() < w.sizeHint().width() - 1:
                out.append(f"{_name(w)} button cut: {w.width()} < {w.sizeHint().width()}")
    return out


def _parents(w: QWidget, window: QWidget):
    parent = w.parentWidget()
    while parent is not None and parent is not window:
        yield parent
        parent = parent.parentWidget()


def inside_screen(window: QWidget) -> bool:
    screen = window.screen()
    if screen is None:
        return True
    return screen.availableGeometry().contains(QRect(window.pos(), window.size()))
