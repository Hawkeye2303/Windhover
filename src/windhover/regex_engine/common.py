"""Shared pieces of the regex builder: the data files, how a line reads (its key, its
numbers, rendered at a value), and search terms put together into one search text.

Written from docs/regex-engine-spec.md (sections 1, 2 and 3.1). No Qt, no network.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache

from .. import regex_data
from ..config.paths import DATA_DIR

UNSCALABLE = " — Unscalable Value"
NUM = r"-?\d+(?:\.\d+)?"
# A template's numbers: a roll range "(10-15)" or a fixed number "1".
TEMPLATE_TOKEN = re.compile(rf"\(({NUM})-({NUM})\)|({NUM})")
# A shown line's numbers: "12(10-15)", "(10-15)", "12" or the placeholder "#".
SHOWN_TOKEN = re.compile(rf"(?:{NUM})?\({NUM}-{NUM}\)|{NUM}|#")
SAME_WORD = {"reduced": "increased", "less": "more", "fewer": "more"}


# ---- data files ---------------------------------------------------------------------------

@lru_cache(maxsize=None)
def data(name: str):
    """A JSON file under data/ (read once)."""
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def facts() -> dict:
    """The line facts of spec section 2 (data/regex_item_text.json)."""
    return data("regex_item_text.json")


@lru_cache(maxsize=None)
def _own(path: str):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def own(name: str):
    """One of our mod data files (read once): the set regex_data.py chose."""
    return _own(str(regex_data.path(name)))


def search_limit() -> int:
    return int(data("regex.json").get("search_box_chars", 250))


def data_date() -> str:
    from ..regex_builder import sources
    return sources.date_of(own("source.json"))


def split_lines(raw: str) -> list[str]:
    """A mod text's lines ("a|b" or "a\\nb")."""
    return [line for line in re.split(r"[|\n]", raw) if line]


# ---- lines --------------------------------------------------------------------------------

def line_key(line: str) -> str:
    """"Is this the same line?" (spec section 2): the words, numbers aside, without
    " — Unscalable Value", "reduced" = "increased", "less" / "fewer" = "more"."""
    line = line.replace(UNSCALABLE, "")
    line = SHOWN_TOKEN.sub("#", line)
    line = re.sub(r"[+-]#", "#", line)
    return " ".join(SAME_WORD.get(w, w) for w in line.lower().split())


LOOSE_WORD = {"an": "#", "a": "#", "is": "are"}


@lru_cache(maxsize=None)
def loose_key(line_or_key: str) -> str:
    """The line's key with singular and plural read alike (spec section 3.1: "an"/"a"/"1",
    "is"/"are", a word's plural "s"): at a roll of 1 the game may write a line in the
    singular, so such a line may be found or not."""
    words = []
    for w in line_key(line_or_key).split():
        w = LOOSE_WORD.get(w, w)
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        words.append(w)
    return " ".join(words)


def mod_text(raw: str) -> str:
    """A mod's lines with '#' for every number, joined by " / " (the page's `text`)."""
    return " / ".join(TEMPLATE_TOKEN.sub("#", line) for line in split_lines(raw))


def number_text(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


@dataclass(frozen=True)
class Slot:
    """One number of a template line: a roll range (lo, hi as written) or a fixed number."""
    lo: str
    hi: str
    bracket: bool          # written as a roll range "(lo-hi)"

    @property
    def rolls(self) -> bool:
        return self.bracket and self.lo != self.hi

    @property
    def decimal(self) -> bool:
        return "." in self.lo or "." in self.hi

    @property
    def low(self) -> float:
        return min(float(self.lo), float(self.hi))

    @property
    def high(self) -> float:
        return max(float(self.lo), float(self.hi))

    def samples(self) -> list[str]:
        """Values to show it at: both ends and one in between."""
        if not self.bracket:
            return [self.lo]
        if self.decimal:
            return list(dict.fromkeys((self.lo, self.hi)))
        lo, hi = int(self.low), int(self.high)
        return [str(v) for v in dict.fromkeys((lo, (lo + hi) // 2, hi))]


class Template:
    """A line as our data writes it: "Adds (1-2) to (4-5) Physical Damage"."""

    def __init__(self, text: str):
        self.text = text
        self.parts: list = []          # literal strings and Slots, in order
        last = 0
        for m in TEMPLATE_TOKEN.finditer(text):
            self.parts.append(text[last:m.start()])
            if m.group(3) is not None:
                self.parts.append(Slot(m.group(3), m.group(3), False))
            else:
                self.parts.append(Slot(m.group(1), m.group(2), True))
            last = m.end()
        self.parts.append(text[last:])
        self.slots = [p for p in self.parts if isinstance(p, Slot)]
        self.key = line_key(text)

    def render(self, values: list[str] | None = None, ranged: bool = True) -> str:
        """The line at these values (default: each slot's low end): "13(7-13)" in the
        ranged form the search sees, "13" plain."""
        out, i = [], 0
        for p in self.parts:
            if isinstance(p, str):
                out.append(p)
                continue
            v = values[i] if values is not None else p.samples()[0]
            i += 1
            if not p.bracket:
                out.append(p.lo)
            else:
                out.append(f"{v}({p.lo}-{p.hi})" if ranged else v)
        return "".join(out)

    def before(self, k: int) -> str:
        """The literal text right before slot k (after slot k-1)."""
        idx = [i for i, p in enumerate(self.parts) if isinstance(p, Slot)][k]
        return self.parts[idx - 1]

    def after(self, k: int) -> str:
        """The literal text right after slot k."""
        idx = [i for i, p in enumerate(self.parts) if isinstance(p, Slot)][k]
        return self.parts[idx + 1]

    def starts_with_slot(self, k: int) -> bool:
        return k == 0 and self.parts[0] in ("", "+", "-")


# ---- search terms --------------------------------------------------------------------------

def top_level_alternation(regex: str) -> bool:
    depth, i, n = 0, 0, len(regex)
    while i < n:
        c = regex[i]
        if c == "\\":
            i += 2
            continue
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "|" and depth == 0:
            return True
        i += 1
    return False


def group(regex: str) -> str:
    """The regex made safe to put next to other text."""
    return f"({regex})" if top_level_alternation(regex) else regex


def either(regexes) -> str:
    """One regex matching any of these ("" for none)."""
    return "|".join(dict.fromkeys(r for r in regexes if r))


def quote(body: str) -> str:
    return f'"{body}"' if " " in body else body


class Query:
    """Search terms: every positive term must match the item (AND), and no excluded
    regex may (one term "!a|b|c")."""

    def __init__(self):
        self.terms: list[str] = []
        self.excluded: list[str] = []

    def need(self, regex: str) -> None:
        if regex and regex not in self.terms:
            self.terms.append(regex)

    def avoid(self, regex: str) -> None:
        if regex and regex not in self.excluded:
            self.excluded.append(regex)

    def text(self) -> str:
        parts = [quote(t) for t in self.terms]
        if self.excluded:
            parts.append(quote("!" + either(self.excluded)))
        return " ".join(parts)


def shorter(*options: str) -> str:
    """The shortest text (the first of equal length)."""
    return min(options, key=len)


# ---- names and notes (spec section 3.8) ----------------------------------------------------

def capitalised(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def mods_note(texts: list[str], mode: str) -> str:
    """"with: a" / "any of: a, b" / "all of: …" / "a prefix and a suffix of: …"."""
    if not texts:
        return ""
    if len(texts) == 1:
        return "with " + texts[0]
    lead = {"any": "any of", "all": "all of", "both": "a prefix and a suffix of",
            "prefix_suffix": "a prefix and a suffix of"}.get(mode, "any of")
    return f"{lead}: " + ", ".join(texts)


def range_text(lo: int, hi: int) -> str:
    return str(lo) if lo == hi else f"{lo}–{hi}"
