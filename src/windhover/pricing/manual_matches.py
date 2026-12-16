"""Item lines matched to a trade stat by hand in the price window (CLAUDE.md 4d step 3,
"Manual matching"), kept in userdata/stat_matches.json.

A line no rule matches shows "no match known"; a click opens a search over the downloaded
trade stats (userdata/trade_data/stats.json), most similar first. The pick is saved under
the line's normalised text (its template: numbers as '#', so every roll of the line uses
it), the /data/stats group it is searched in and the item's class group (the trade
category's first part: armour, weapon, accessory, map, …), with which of the line's
numbers is the value (all, one, or none). The file is separate from the trade data, so an
"Update trade data" keeps it; a saved stat id the current list no longer has is ignored
(the line is back to "no match known").

Only stats that fit the line are offered (1.0.1.19, after a player's Oro's Sacrifice offered
"Adds # to # Physical Damage" for its "No Physical Damage"): the same count of numbers (a
number the site writes into its text counts), a negation ("no", "not", "can't", …) on both
sides or on neither, the same kind words (damage types, attributes), and most of the line's
words, weighed by how rare each word is among the trade stats, in the stat's text and most
of the stat's in the line (`fits`; the words and shares are data/trade_matching.json
"manual_fit"). On a unique a line no stat fits is not a missing rule but a line the site
doesn't index (`any_fit`; the price window shows it as fixed on the unique, covered by the
search by its name).

Pure: no Qt, no network. Nothing here sends anything; a search on the trade site still only
happens on the Search button.
"""
import difflib
import heapq
import json
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..config.paths import USERDATA_DIR

MANUAL_FILE = USERDATA_DIR / "stat_matches.json"
COMMENT = ("Item lines matched to a trade stat by hand in the price window. Key: "
           "'<stats group>|<item class group>|<line template>'. value_slots: null = every "
           "number of the line (the average of 'Adds # to #'), [] = none (searched without "
           "a value), [i] = the line's i-th number.")
NUMBER = re.compile(r"[+-]?#")


@dataclass(frozen=True)
class ManualChoice:
    id: str
    """The trade stat id, e.g. 'explicit.stat_3299347043'."""
    text: str
    """The site's text of the stat when it was picked (shown; the id is what counts)."""
    value_slots: tuple[int, ...] | None = None
    negate: bool = False
    line: str = ""
    """The line as it was when picked (for the coverage tool's list)."""

    def to_json(self) -> dict:
        return {"id": self.id, "text": self.text,
                "value_slots": None if self.value_slots is None else list(self.value_slots),
                "negate": self.negate, "line": self.line}

    @classmethod
    def from_json(cls, data: dict) -> "ManualChoice":
        slots = data.get("value_slots")
        return cls(str(data["id"]), str(data.get("text", "")),
                   None if slots is None else tuple(int(s) for s in slots),
                   bool(data.get("negate", False)), str(data.get("line", "")))


def class_group(item_class: str | None, categories: dict[str, str]) -> str:
    """'Gloves' -> 'armour' (trade category 'armour.gloves'); a class without a category is
    its own group."""
    category = categories.get(item_class or "")
    return category.split(".")[0] if category else (item_class or "")


class ManualMatches:
    """The saved choices; `path` None keeps them in memory only (tests)."""

    def __init__(self, path: Path | None = MANUAL_FILE):
        self.path = path
        self.choices: dict[str, ManualChoice] = {}
        self.load()

    @staticmethod
    def key(group: str, cls_group: str, template: str) -> str:
        return f"{group}|{cls_group}|{template.strip()}"

    def load(self) -> None:
        self.choices = {}
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return   # unreadable: start empty, never overwrite it until a choice is saved
        for key, entry in (data.get("matches") or {}).items():
            try:
                self.choices[str(key)] = ManualChoice.from_json(entry)
            except (KeyError, TypeError, ValueError):
                continue

    def save(self) -> bool:
        if self.path is None:
            return True
        data = {"_comment": COMMENT,
                "matches": {k: c.to_json() for k, c in sorted(self.choices.items())}}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
            return True
        except OSError:
            return False

    def get(self, group: str, cls_group: str, template: str) -> ManualChoice | None:
        return self.choices.get(self.key(group, cls_group, template))

    def set(self, group: str, cls_group: str, template: str, choice: ManualChoice) -> bool:
        self.choices[self.key(group, cls_group, template)] = choice
        return self.save()

    def remove(self, group: str, cls_group: str, template: str) -> bool:
        if self.choices.pop(self.key(group, cls_group, template), None) is None:
            return True
        return self.save()

    def __len__(self) -> int:
        return len(self.choices)


# ---- which trade stats fit a line ----

STOP_WORDS = frozenset(
    "a an the to of with and or on in for by is are as from your you that this its it be "
    "has have at if".split())
NEGATION_WORDS = frozenset({"no", "not", "cannot", "cant", "never", "without", "non"})
KIND_WORDS = frozenset({"physical", "fire", "cold", "lightning", "chaos", "elemental",
                        "strength", "dexterity", "intelligence"})
LINE_SHARE = 0.6
"""The weighed share of the line's words the stat's text must have."""
SITE_SHARE = 0.5
"""And of the stat's words the line must have."""
_COUNTED = re.compile(r"#|(?<![\w.])\d+(?:\.\d+)?")
"""A value slot, or a number the site writes into its text ('Gain 1 Frenzy Charge every #
second' has two, like the line it is for)."""
_TAG = re.compile(r"\s*\([A-Za-z ]+\)\s*$")
"""The site's '(Local)', '(Charm)' after a stat's text."""


def number_count(text: str) -> int:
    return len(_COUNTED.findall(text))


def _fit_rules(stats) -> tuple[frozenset, frozenset, frozenset, float, float]:
    """(stop, negation, kind words, line share, site share) from the stat list's rules."""
    fit = getattr(getattr(stats, "rules", None), "manual_fit", None) or {}
    words = lambda key, default: frozenset(w.lower() for w in fit.get(key, default))
    return (words("stop", STOP_WORDS), words("negation", NEGATION_WORDS),
            words("kinds", KIND_WORDS), float(fit.get("line_share", LINE_SHARE)),
            float(fit.get("site_share", SITE_SHARE)))


def _words(text: str, synonyms: dict[str, str] | None = None,
           stop: frozenset[str] = STOP_WORDS) -> frozenset[str]:
    text = _COUNTED.sub(" ", _TAG.sub("", text).lower().replace("'", ""))
    out = set()
    for word in re.findall(r"[a-z]+", text):
        if word in stop:
            continue
        word = (synonyms or {}).get(word, word)   # 'reduced' -> 'increased'
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.add(word)
    return frozenset(out)


def _weights(stats) -> tuple[dict[str, float], float]:
    """How rare each word is among the trade stats' texts (log of all texts / texts with
    it), worked out once per stat list; a word no stat has weighs most."""
    cached = getattr(stats, "_fit_weights", None)
    if cached is None:
        stop = _fit_rules(stats)[0]
        texts = [_words(full.split("\n")[0], stop=stop)
                 for entries in (stats.entries or {}).values() for _, full in entries]
        seen: dict[str, int] = {}
        for words in texts:
            for word in words:
                seen[word] = seen.get(word, 0) + 1
        total = max(len(texts), 2)
        cached = ({w: math.log(total / n) for w, n in seen.items()}, math.log(total))
        stats.__dict__["_fit_weights"] = cached
    return cached


def fits(stats, template: str, site_text: str) -> bool:
    """The stat's text (first line) fits the item line: see the module docstring."""
    site_text = site_text.split("\n")[0]
    if number_count(template) != number_count(site_text):
        return False
    stop, negation, kinds, line_share, site_share = _fit_rules(stats)
    synonyms = getattr(getattr(stats, "rules", None), "negate", None) or {}
    line, site = _words(template, synonyms, stop), _words(site_text, stop=stop)
    if (not line or not site or bool(line & negation) != bool(site & negation)
            or line & kinds != site & kinds):
        return False
    weight, unknown = _weights(stats)

    def weigh(words) -> float:
        return sum(weight.get(w, unknown) or 0.01 for w in words)
    shared = weigh(line & site)
    return shared >= line_share * weigh(line) and shared >= site_share * weigh(site)


def fitting(stats, template: str, kind: str, item_class: str | None) -> list[tuple[str, str]]:
    """(id, first line) of every stat of the line's groups that fits it, each id once."""
    seen: set[str] = set()
    out = []
    for group in stats.groups_for(kind, item_class):
        for stat_id, full in (stats.entries or {}).get(group, ()):
            text = full.split("\n")[0].strip()
            if stat_id not in seen and fits(stats, template, text):
                seen.add(stat_id)
                out.append((stat_id, text))
    return out


def any_fit(stats, template: str, kind: str, item_class: str | None) -> bool:
    """Some trade stat could be this line (offered for a manual match); False on a unique
    means the site doesn't index the line."""
    return bool(fitting(stats, template, kind, item_class))


# ---- the search the price window shows ----

@dataclass(frozen=True)
class Suggestion:
    id: str
    text: str
    """The site's text (first line)."""
    numbers: int
    """How many '#' the site's text has."""


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", NUMBER.sub("#", text)).strip().lower()


def suggestions(stats, template: str, kind: str, item_class: str | None, query: str = "",
                limit: int = 8) -> list[Suggestion]:
    """Trade stats of the line's groups that fit it (`fits`) and whose text contains every
    typed word, the most similar to the line first (a ranking for the user to choose from,
    never a match)."""
    words = query.lower().split()
    target = _plain(template)
    candidates = [(i, t) for i, t in fitting(stats, template, kind, item_class)
                  if not words or all(w in t.lower() for w in words)]
    matcher = difflib.SequenceMatcher(autojunk=False)
    matcher.set_seq2(target)

    def score(entry: tuple[str, str]) -> float:
        matcher.set_seq1(_plain(entry[1]))
        return matcher.ratio()

    best = heapq.nlargest(limit, candidates, key=score)
    return [Suggestion(i, t, t.count("#")) for i, t in best]


def default_slots(line_numbers: int, site_numbers: int) -> tuple[int, ...] | None:
    """Which of the line's numbers is the value when nobody chose: the site writes none
    -> none; as many as the line -> all; otherwise the first."""
    if site_numbers == 0 or line_numbers == 0:
        return ()
    if site_numbers == line_numbers:
        return None
    return (0,)


def needs_value_choice(line_numbers: int, site_numbers: int) -> bool:
    """The user picks the value when the line has several numbers, or the counts differ."""
    return line_numbers >= 2 or (line_numbers >= 1 and site_numbers != line_numbers)


def negates(template: str, site_text: str, negate_words: dict[str, str]) -> bool:
    """A 'reduced' line picked for an 'increased' stat: its value is negated."""
    return any(re.search(rf"\b{re.escape(w)}\b", template)
               and re.search(rf"\b{re.escape(r)}\b", site_text)
               and not re.search(rf"\b{re.escape(w)}\b", site_text)
               for w, r in negate_words.items())
