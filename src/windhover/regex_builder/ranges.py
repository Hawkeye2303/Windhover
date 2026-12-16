"""Roll ranges in the game's search text (CLAUDE.md section 4e). No Qt, no network.

Verified by the user in game (2026-12-06): the stash search sees the advanced copy's roll
ranges, so a rolled number reads "18(15-20) Physical", not "18 Physical" ("\\d+-\\d+)" lights
up rares; a minimum of 90 lights up a ring with "90(85-99)" life, 95 doesn't). A regex that
puts a number pattern directly before text, like poe2.re's "\\d+ ph" for "Adds # to #
Physical Damage", then misses every ranged roll. `range_tolerant` makes it match both forms
("18(15-20) Physical" and a number without a range, "18 Physical"), as short as possible:

- a number pattern with nothing fixed before it ("\\d+ ph" at the start of the regex or of an
  alternative): "\\d\\)? ph". Its digit can be the range's last one, "20) Ph", or a number's
  last one, "18 Ph";
- a number pattern pinned by what comes before it ("^\\d+% increased p", "o \\d+ l",
  "^\\+[\\d.]+%"): the first digit, then "[^ ]*" to cross the rest of the number and its
  range up to the next space or sign ("^\\d[^ ]*% increased p"). A roll range has no spaces;
  "[^ ]" is the class poe2.re's own value regexes use ("[^ ]+").

A number pattern at the end of the regex or of an alternative is left as it is (what follows
it doesn't matter). Applying it twice changes nothing.
"""
import re

NUMBER = re.compile(r"\\d\+|\[\\d\.\]\+")
UNPINNED = r"\d\)?"
PINNED = r"\d[^ ]*"


def _starts_alternative(regex: str, i: int) -> bool:
    """Nothing fixed comes before position i: the regex's start, or right after an unescaped
    '|' or '('."""
    if i == 0:
        return True
    if regex[i - 1] not in "|(":
        return False
    backslashes = len(regex[:i - 1]) - len(regex[:i - 1].rstrip("\\"))
    return backslashes % 2 == 0


def range_tolerant(regex: str) -> str:
    """The regex with every number pattern that has text after it made to cross a roll range."""
    out, last = [], 0
    for m in NUMBER.finditer(regex):
        rest = regex[m.end():]
        if not rest or rest[0] in "|)":
            continue
        out.append(regex[last:m.start()])
        out.append(UNPINNED if _starts_alternative(regex, m.start()) else PINNED)
        last = m.end()
    out.append(regex[last:])
    return "".join(out)


def has_number_before_text(regex: str) -> bool:
    return range_tolerant(regex) != regex
