"""Our model of the game's search box, to test built regexes against item text offline.

Not used to search anything in the game (the tool never types into it); the tests run the
builders' output through it against real item copies. The model, from poe.re's usage and
the maintainer's in-game checks (a hand-written waystone regex works in the stash search):
- the text is split into terms at spaces; a term in double quotes may contain spaces;
- every term must match (AND); "|" inside a term means OR (it is a regex);
- a leading "!" (inside or before the quotes) means the item must NOT match the term;
- matching is case-insensitive, "." doesn't cross a line break and "$" ends a line.
Which of an item's lines the game searches isn't known exactly (e.g. whether it sees the
"(15-19)" roll ranges of an advanced copy), so the tests check both forms (`plain_text`).
In-game checks stay the real test.
"""
import re


def split_terms(query: str) -> list[tuple[bool, str]]:
    """[(negated, regex)] in order. Raises ValueError for an unclosed quote."""
    terms: list[tuple[bool, str]] = []
    i, n = 0, len(query)
    while i < n:
        if query[i].isspace():
            i += 1
            continue
        negated = False
        if query[i] == "!":
            negated, i = True, i + 1
        if i < n and query[i] == '"':
            end = query.find('"', i + 1)
            if end < 0:
                raise ValueError(f"unclosed quote in {query!r}")
            body, i = query[i + 1:end], end + 1
        else:
            end = i
            while end < n and not query[end].isspace():
                end += 1
            body, i = query[i:end], end
        if body.startswith("!"):
            negated, body = not negated, body[1:]
        if body:
            terms.append((negated, body))
    return terms


def matches(query: str, item_text: str) -> bool:
    """Would the game highlight this item for this search text (in our model)?"""
    text = item_text.replace("\r", "")
    for negated, regex in split_terms(query):
        found = re.search(regex, text, re.IGNORECASE | re.MULTILINE) is not None
        if found == negated:
            return False
    return True


def plain_text(advanced_copy: str) -> str:
    """An advanced copy as the game shows it without Alt: no '{ Prefix Modifier … }'
    header lines, no '(min-max)' roll ranges, no '— Unscalable Value' marks."""
    lines = []
    for line in advanced_copy.replace("\r", "").split("\n"):
        if line.startswith("{"):
            continue
        line = re.sub(r"\(([+-]?\d+(?:\.\d+)?)-([+-]?\d+(?:\.\d+)?)\)", "", line)
        lines.append(line.replace(" — Unscalable Value", ""))
    return "\n".join(lines)
