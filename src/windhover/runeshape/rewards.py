"""What a reward row says: its quantity, its item and its level (docs/remnant-ocr.md
"Matching").

The text comes from Windows' text recognition, so it has typical misreads: "1x" read as
"lx" or "IX", "of" as "Of", a digit as a letter. Only the quantity and the level are fixed
by rule; the name is matched against every known reward (the exchange's names and
data/runeshape_rewards.json), exactly first, then by similarity.
"""
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from pathlib import Path

from ..config.paths import DATA_DIR

REWARDS_FILE = DATA_DIR / "runeshape_rewards.json"

EXACT, CLOSE, WEAK = "exact", "close", "weak"
"""How surely a row's name was matched (the read's colour: green, yellow, red)."""
EXCHANGE, NOT_ON_EXCHANGE = "exchange", "not_on_exchange"
SKILL_GEM, SUPPORT_GEM = "skill", "support"
SKILL_GEM_LEVELS = 20
"""A skill gem's levels go up to 20 and a support gem has none: every one of Path of
Building 0.26.0's 583 regular skill gems has its natural maximum at 20 and all 660 support
gems at 1 (its Data/Gems.lua, checked 2026-12-16; a support's strength is its tier)."""


def gem_level_note(kind: str, level: int | None) -> str:
    """The gem row's level, for the hover text."""
    if kind == SUPPORT_GEM:
        return "Support gems have no levels."
    if level is not None:
        return f"Level {level} guaranteed (the row says 'Skill Level {level}')."
    return (f"Level not guaranteed: the row names no level (skill gems go up to level "
            f"{SKILL_GEM_LEVELS}).")

_DIGIT_FIX = str.maketrans({"l": "1", "I": "1", "i": "1", "|": "1", "!": "1", "t": "1",
                            "O": "0", "o": "0", "D": "0", "Q": "0",
                            "S": "5", "s": "5", "Z": "2", "z": "2", "B": "8"})
_QUANTITY = re.compile(r"^\s*([0-9lIi|!tOoDQSsZzB]{1,2})\s*[xX×]\s+(?=\S)")
"""The quantity before a reward. Letters the game's font is misread as: "lx", "IX", "tx"
(the maintainer's 1920x1080 sample, 2026-12-15) are 1x."""
_LEVEL = re.compile(r"\(\s*[Ll][Ee][Vv][Ee][LlI1]\s*([0-9lIi|!OoDQSsZzB]{1,2})\s*\)")
_SKILL_LEVEL = re.compile(
    r"^\s*[S5]k[il1I|]{3}\s+[Ll][Ee][Vv][Ee][LlI1]\s*([0-9lIi|!OoDQSsZzB]{1,2})\s*[:;.]\s*(?=\S)")
"""1.0's other row format (1.0.1.34, the maintainer's report): "Skill Level 20: Verisium
Manifestations", a cut skill gem at that level (Expedition's runeforged gems)."""
_GEM_PREFIX = re.compile(
    r"^\s*(?:(?P<skill>[S5]k[il1I|]{3})|(?P<support>[S5]upp[o0]r[t1l]))\s*[:;.]\s*(?=\S)")
"""1.0's gem rows (1.0.1.50, the maintainer's first in-game panel): "Skill: Grim Pillars",
"Support: Scouring Flame", a skill or support gem without a level shown."""
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Levelled:
    name: str
    low: int
    high: int


@dataclass(frozen=True)
class Settings:
    """data/runeshape_rewards.json, read once."""
    levelled: tuple[Levelled, ...]
    not_on_exchange: tuple[str, ...]
    not_on_exchange_patterns: tuple[re.Pattern, ...]
    unique_classes: tuple[str, ...]
    skill_gems: tuple[str, ...]
    exclude_catalogue: tuple[re.Pattern, ...]
    close: float
    weak: float
    margin: float
    layout: dict
    capture: dict
    confidence: dict

    @classmethod
    def load(cls, path: Path = REWARDS_FILE) -> "Settings":
        data = json.loads(path.read_text(encoding="utf-8"))
        noe = data["not_on_exchange"]
        match = data["match"]
        return cls(
            tuple(Levelled(e["name"], int(e["levels"][0]), int(e["levels"][1]))
                  for e in data["levelled"]),
            tuple(noe["names"]), tuple(re.compile(p) for p in noe["patterns"]),
            tuple(noe.get("unique_classes", ())),
            tuple(data["skill_gems"]), tuple(re.compile(p) for p in data["exclude_catalogue"]),
            float(match["close"]), float(match["weak"]), float(match["margin"]),
            dict(data["layout"]), dict(data["capture"]), dict(data["confidence"]))


def normalise(text: str) -> str:
    """For comparing names: NFKC, one space, case ignored ('Orb Of' = 'Orb of')."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("`", "'")
    return _SPACES.sub(" ", text).strip().casefold()


def _number(raw: str) -> tuple[int | None, bool]:
    """A one- or two-character number as read, with letters fixed ('lx' -> 1). Returns
    (number, fixed) where fixed says a letter had to be read as a digit."""
    fixed_text = raw.translate(_DIGIT_FIX)
    if not fixed_text.isdigit():
        return None, False
    return int(fixed_text), fixed_text != raw


@dataclass(frozen=True)
class Reading:
    """One row's reward as read."""
    text: str
    """The text as Windows read it (kept for the tooltip only, never logged or stored)."""
    name: str
    """The known name it matched (without quantity and level), e.g. 'Uncut Skill Gem'."""
    kind: str
    """EXCHANGE or NOT_ON_EXCHANGE."""
    match: str
    """EXACT, CLOSE or WEAK."""
    quantity: int = 1
    level: int | None = None
    levels: tuple[int, int] | None = None
    """For a reward whose item depends on its level: the levels it can have."""
    notes: tuple[str, ...] = ()
    """What had to be fixed or guessed, in plain words (for the tooltip)."""
    level_fixed: bool = False
    tail_words: int = 0
    """Words read after the level that aren't part of the reward (a rune icon read as "6")."""
    gem: str = ""
    """SKILL_GEM or SUPPORT_GEM for a gem row (1.0.1.50), else ""."""
    quantity_read: bool = True
    """False: the row showed no "Nx" (1.0.15.42), so 1 is a guess for an exchange item."""
    quantity_fixed: bool = False
    """A letter was read as a digit other than 1 ("sx" as 5x; "lx" for 1x is this font's
    ordinary misread)."""

    @property
    def quantity_missing(self) -> bool:
        """An exchange item's row always says "Nx"; only a gem without its level doesn't."""
        return self.kind == EXCHANGE and not self.quantity_read and not self.level_missing

    @property
    def quantity_unsure(self) -> bool:
        return self.quantity_missing or (self.kind == EXCHANGE and self.quantity_fixed)

    @property
    def sure(self) -> bool:
        """Nothing to gain from reading the row again."""
        return self.match == EXACT and not self.quantity_unsure and not self.level_fixed

    @property
    def level_missing(self) -> bool:
        return self.levels is not None and self.level is None

    @property
    def exchange_name(self) -> str | None:
        """The exchange item's name ('Uncut Skill Gem (Level 20)'); None for a levelled
        reward without its level (priced as a range) or one not on the exchange."""
        if self.kind != EXCHANGE:
            return None
        if self.levels is not None:
            return None if self.level is None else f"{self.name} (Level {self.level})"
        return self.name

    def level_names(self) -> list[str]:
        """Every exchange name a levelled reward without its level could be."""
        if self.levels is None:
            return []
        low, high = self.levels
        return [f"{self.name} (Level {n})" for n in range(low, high + 1)]


@dataclass
class Catalogue:
    """Every name a reward row can have."""
    settings: Settings
    exchange: dict[str, str] = field(default_factory=dict)
    """normalised -> canonical exchange name (levelled rewards by their name alone)."""
    other: dict[str, str] = field(default_factory=dict)
    """normalised -> canonical name of a reward that isn't on the exchange."""
    levelled: dict[str, Levelled] = field(default_factory=dict)
    gems: dict[str, str] = field(default_factory=dict)
    """normalised -> canonical name of a known skill or support gem (data file "skill_gems")."""

    @classmethod
    def build(cls, exchange_names: Iterable[str], settings: Settings | None = None) -> "Catalogue":
        settings = settings or Settings.load()
        cat = cls(settings)
        for name in exchange_names:
            if not name or any(p.search(name) for p in settings.exclude_catalogue):
                continue
            cat.exchange.setdefault(normalise(name), name)
        for entry in settings.levelled:
            cat.exchange[normalise(entry.name)] = entry.name
            cat.levelled[normalise(entry.name)] = entry
        uniques = tuple(f"Unique {c}" for c in settings.unique_classes)
        for name in settings.not_on_exchange + uniques + settings.skill_gems:
            cat.other.setdefault(normalise(name), name)
        for name in settings.skill_gems:
            cat.gems.setdefault(normalise(name), name)
        return cat

    # ---- reading one line ----

    def read(self, text: str) -> Reading | None:
        """The reward a line of text names, or None when it names none (rune icons, the
        title, chat: such text is dropped and never kept)."""
        reading = self._read(text)
        if reading is None:
            return None
        m = _QUANTITY.match(text.strip())
        if m is None:
            return replace(reading, quantity_read=False)
        number, fixed = _number(m.group(1))
        return replace(reading, quantity_fixed=True) if fixed and number != 1 else reading

    def _read(self, text: str) -> Reading | None:
        raw = text.strip()
        notes: list[str] = []
        quantity, rest = 1, raw
        if m := _QUANTITY.match(raw):
            number, fixed = _number(m.group(1))
            if number is not None and number > 0:
                quantity, rest = number, raw[m.end():]
                if fixed:
                    notes.append(f"'{m.group(0).strip()}' read as {quantity}x")
        level, level_fixed, tail_words = None, False, 0
        if m := _SKILL_LEVEL.match(rest):   # "Skill Level 20: <gem>"
            number, fixed = _number(m.group(1))
            if number is not None:
                if fixed:
                    notes.append(f"level read as {number}")
                return self._gem(raw, rest[m.end():].strip(" .,:;-"), quantity, notes,
                                 SKILL_GEM, number, fixed)
        if m := _GEM_PREFIX.match(rest):   # "Skill: <gem>", "Support: <gem>"
            return self._gem(raw, rest[m.end():].strip(" .,:;-"), quantity, notes,
                             SUPPORT_GEM if m.group("support") else SKILL_GEM)
        if m := _LEVEL.search(rest):
            number, fixed = _number(m.group(1))
            tail = rest[m.end():].strip()
            if number is not None and len(tail) <= 3:   # a stray icon character after it
                level, level_fixed = number, fixed
                tail_words = len(tail.split())
                rest = rest[:m.start()]
                if fixed:
                    notes.append(f"level read as {number}")
        name_text = rest.strip(" .,:;-")
        if len(name_text) < 3:
            return None
        found = self._match(name_text)
        if level is None and (found is None or found[2] != EXACT):
            # a stray icon mark after a name without a level ("...Augmentation O." at 2x):
            # dropped only when the name without it is an exact reward
            words = name_text.split()
            if len(words) >= 2 and len(words[-1]) <= 2:
                shorter = " ".join(words[:-1]).strip(" .,:;-")
                trimmed = self._match(shorter)
                if trimmed is not None and trimmed[2] == EXACT:
                    found, name_text, tail_words = trimmed, shorter, 1
        if found is None:
            if level is not None and len(name_text) >= 4 and _looks_like_name(name_text):
                # "<name> (level 20)" that is no exchange item: a skill or support gem
                return Reading(raw, name_text, NOT_ON_EXCHANGE, WEAK, quantity, level,
                               notes=tuple(notes + ["taken as a gem: not a known reward"]),
                               tail_words=tail_words)
            return None
        canonical, kind, how, score = found
        if how != EXACT:
            notes.append(f"read as '{name_text}', matched {canonical} ({score:.0%} alike)")
        entry = self.levelled.get(normalise(canonical)) if kind == EXCHANGE else None
        levels = (entry.low, entry.high) if entry else None
        if entry is not None:
            if level is not None and not entry.low <= level <= entry.high:
                notes.append(f"level {level} isn't possible for {canonical}: taken as unread")
                level = None
            if level is None:
                notes.append(f"the level isn't shown: levels {entry.low}–{entry.high}")
        elif kind == EXCHANGE and level is not None:
            notes.append(f"'(level {level})' ignored: {canonical} has no levels")
            level = None
        return Reading(raw, canonical, kind, how, quantity, level, levels, tuple(notes),
                       level_fixed and level is not None, tail_words)

    def _gem(self, raw: str, name_text: str, quantity: int, notes: list[str], kind: str,
             level: int | None = None, level_fixed: bool = False) -> Reading | None:
        """A gem row, one of 1.0's three formats (the maintainer's correction of 2026-12-16):
        "Skill Level 20: <name>", that skill gem guaranteed at that level; "Skill: <name>",
        that skill gem at a level the row doesn't guarantee; "Support: <name>", that support
        gem (support gems have no levels). A specific gem is traded on the trade site, not
        the Currency Exchange: the grey label whatever the name. The name is matched against
        the known gems only; a name not among them is kept as read."""
        if len(name_text) < 3:
            return None
        words, tail_words = name_text.split(), 0
        if normalise(name_text) not in self.gems and len(words) >= 2 and len(words[-1]) <= 2:
            shorter = " ".join(words[:-1]).strip(" .,:;-")   # a stray mark after the name
            if normalise(shorter) in self.gems:
                name_text, tail_words = shorter, 1
        key = normalise(name_text)
        if key in self.gems:
            name, how = self.gems[key], EXACT
        elif (found := self._closest(key, ((self.gems, NOT_ON_EXCHANGE),))) is not None:
            # the prefix already says it's a gem: a weaker likeness of a known gem's name is
            # taken ("Crim Pillars"), the label is grey either way
            name, how = found[0], found[2]
            notes.append(f"read as '{name_text}', matched {name} ({found[3]:.0%} alike)")
        elif _looks_like_name(name_text):
            name, how = name_text, CLOSE
            notes.append("not among the known gems: kept as read")
        else:
            return None
        return Reading(raw, name, NOT_ON_EXCHANGE, how, quantity, level,
                       notes=(gem_level_note(kind, level), *notes),
                       level_fixed=level_fixed and level is not None, tail_words=tail_words,
                       gem=kind)

    def _match(self, name_text: str) -> tuple[str, str, str, float] | None:
        """(canonical name, kind, EXACT/CLOSE/WEAK, score) or None."""
        key = normalise(name_text)
        if key in self.exchange:
            return self.exchange[key], EXCHANGE, EXACT, 1.0
        if key in self.other:
            return self.other[key], NOT_ON_EXCHANGE, EXACT, 1.0
        found = self._closest(key)
        if found is not None:
            return found
        for pattern in self.settings.not_on_exchange_patterns:   # the last resort
            if pattern.match(name_text.strip()):
                return _title(name_text.strip()), NOT_ON_EXCHANGE, CLOSE, self.settings.close
        return None

    def _closest(self, key: str, pools=None) -> tuple[str, str, str, float] | None:
        s = self.settings
        best: list[tuple[float, str, str]] = []
        matcher = SequenceMatcher(autojunk=False)
        matcher.set_seq2(key)
        pools = pools or ((self.exchange, EXCHANGE), (self.other, NOT_ON_EXCHANGE))
        for pool, kind in pools:
            for norm, canonical in pool.items():
                if abs(len(norm) - len(key)) > max(3, len(key) // 4):
                    continue
                matcher.set_seq1(norm)
                if matcher.real_quick_ratio() < s.weak or matcher.quick_ratio() < s.weak:
                    continue
                score = matcher.ratio()
                if score >= s.weak:
                    best.append((score, canonical, kind))
        if not best:
            return None
        best.sort(reverse=True)
        score, canonical, kind = best[0]
        if len(best) > 1 and best[0][0] - best[1][0] < s.margin and best[1][1] != canonical:
            return None   # ambiguous: e.g. a misread between two gems
        return canonical, kind, (CLOSE if score >= s.close else WEAK), score


def _looks_like_name(text: str) -> bool:
    """Words of letters, like a gem's name (not rune-icon noise)."""
    words = text.split()
    return 1 <= len(words) <= 5 and all(re.fullmatch(r"[A-Za-z'’-]{2,}", w) for w in words)


def _title(text: str) -> str:
    """'Unique body armour' -> 'Unique Body Armour' (as the game writes it)."""
    return " ".join(w if w.isupper() else w[:1].upper() + w[1:] for w in text.split())
