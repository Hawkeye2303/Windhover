"""A release's notes as the app shows them (1.0.14.6, docs/installer.md "Updates").

The notes are written for the release page on GitHub: Markdown, and at the top the download
block for people who don't know GitHub (CLAUDE.md section 6 "Releasing"). Whoever reads them
in the app already has it, so the block is left out here, and so is a title line that only
says the app's name and version, which About and the banner show themselves. Markdown's marks
become plain text: About and the banner show no rich text, so nothing in the notes is ever
read as HTML, loaded or clickable.
"""
from __future__ import annotations

import re

from . import APP_NAME

_BLOCK = re.compile(r"^[*_\s]*download:", re.IGNORECASE)
_BLOCK_MORE = re.compile(r"^[*_\s]*this is the only file you need\b", re.IGNORECASE)
_TITLE = re.compile(rf"^{re.escape(APP_NAME)} v?\d+(\.\d+)*$", re.IGNORECASE)
_HEADING = re.compile(r"^#{1,6}\s+")
_ITEM = re.compile(r"^(\s*)[-*+]\s+")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)")
_EMPHASIS = re.compile(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])")


def _rule(line: str) -> bool:
    """A line of only rule or underline marks (---, ===, ***)."""
    return bool(line.strip()) and set(line) <= set("-=*_ \t")


def _inline(line: str) -> str:
    """Links become their text; bold, emphasis and code marks go."""
    line = _LINK.sub(r"\1", line)
    line = re.sub(r"\*\*|__|`", "", line)
    return _EMPHASIS.sub(r"\1", line).rstrip()


def _body(notes: str) -> list[str]:
    """The notes' lines after the download block and the title line."""
    lines = [line.rstrip() for line in (notes or "").splitlines()]

    def skip_blank() -> None:
        while lines and not lines[0].strip():
            lines.pop(0)

    skip_blank()
    if lines and _BLOCK.match(lines[0]):
        while lines and lines[0].strip():   # the block is one paragraph
            lines.pop(0)
        skip_blank()
        if lines and _BLOCK_MORE.match(lines[0]):   # its second line set apart
            while lines and lines[0].strip():
                lines.pop(0)
            skip_blank()
    if lines and _TITLE.match(_inline(_HEADING.sub("", lines[0].strip()))):
        lines.pop(0)
        if lines and _rule(lines[0]):
            lines.pop(0)
    return lines


def plain(notes: str) -> str:
    """The notes for About: plain text, list marks as bullets, at most one blank line in a
    row; "" when nothing is left."""
    out: list[str] = []
    for line in _body(notes):
        if _rule(line):
            line = ""
        line = _inline(_ITEM.sub(r"\1• ", _HEADING.sub("", line)))
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def first_line(notes: str) -> str:
    """The first line that says something: headings, rules and list marks left out; "" when
    there is none."""
    for line in _body(notes):
        line = line.strip()
        if not line or _HEADING.match(line) or _rule(line):
            continue
        line = _inline(re.sub(r"^([-*+]|\d+[.)])\s+", "", line)).strip()
        if line:
            return line
    return ""
