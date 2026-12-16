r"""Minimum values inside our own data's joined regexes (CLAUDE.md section 4e, docs/regex.md
"Own regex data"). No Qt, no network. Written for this project.

poe.re puts a minimum value before or after a mod's regex ("value.*regex", "regex.*value") or
in place of its number pattern ("\d+"). Our own data's shortest regex is often pieces joined
across the number, e.g. "ap.*hs" for "Abysses in Map have 15% increased chance to lead to an
Abyssal Depths", or "^\+?\d.*o maximum life$" for "+# to maximum Life" (the number at the
line's start). Then the value goes into the join: "ap.*(1[5-9]|20)\(.*hs",
"^\+?(9\d|1[01]\d)\(.*o maximum life$". The value regex anchors on the "(" of the advanced
copy's roll range, which the game's search sees (verified in game 2026-12-06).
"""
import re

DIGIT_START = r"^\+?\d"


def _numbers(line: str) -> tuple[str, list[int]]:
    """The line with each number ('#', a range written '##') as one '0', and where they are."""
    norm = re.sub("#+", "#", line)
    return norm.replace("#", "0"), [i for i, ch in enumerate(norm) if ch == "#"]


def _search(regex: str, text: str) -> bool:
    try:
        return re.search(regex, text, re.I) is not None
    except re.error:
        return False


def line_of(text: str, index: int) -> tuple[str, int]:
    """A hybrid's line ('|'-separated) holding number `index`, and its index on that line."""
    for line in text.split("|"):
        count = len(re.findall("#+", line))
        if index < count:
            return line, index
        index -= count
    return "", -1


def gap(line: str, regex: str, index: int = 0) -> int | None:
    r"""Where number `index` of the line (its text with '#' for numbers) sits in a joined
    regex ("a.*b", "a.*b.*c"): the join it is crossed by (0 = the first ".*"), -1 for the
    number "^\+?\d" stands for, None when it isn't inside."""
    parts = regex.split(".*")
    zeroed, places = _numbers(line)
    if len(parts) < 2 or not all(parts) or not 0 <= index < len(places):
        return None
    at = places[index]
    if parts[0] == DIGIT_START and (at == 0 or (at == 1 and zeroed[0] in "+-")):
        return -1 if _search(".*".join(parts[1:]), zeroed[at + 1:]) else None
    for g in range(len(parts) - 1):
        if _search(".*".join(parts[:g + 1]), zeroed[:at]) and \
                _search(".*".join(parts[g + 1:]), zeroed[at + 1:]):
            return g
    return None


def inside(line: str, regex: str, index: int = 0) -> bool:
    return gap(line, regex, index) is not None


def on(line: str, regex: str, index: int = 0) -> bool:
    r"""Does the regex's first "\d+" stand for number `index` of the line?"""
    zeroed, places = _numbers(line)
    if r"\d+" not in regex or not 0 <= index < len(places):
        return False
    try:
        m = re.search(regex.replace(r"\d+", r"(\d+)", 1), zeroed, re.I)
    except re.error:
        return False
    return m is not None and m.start(1) <= places[index] < m.end(1)


def with_value(regex: str, value_regex: str, line: str, index: int = 0) -> str:
    """A joined regex with the value in the join that crosses number `index` (see `gap`)."""
    g = gap(line, regex, index)
    parts = regex.split(".*")
    if g is None:
        return regex
    if g == -1:
        return r"^\+?" + value_regex + ".*" + ".*".join(parts[1:])
    return ".*".join(parts[:g + 1]) + ".*" + value_regex + ".*" + ".*".join(parts[g + 1:])


def with_value_on(regex: str, value_regex: str) -> str:
    r"""The regex with its first "\d+" replaced by the value; "[^ ]+" crosses the rest of the
    roll range, as poe.re's rare item regex does."""
    return regex.replace(r"\d+", value_regex + "[^ ]+", 1)
