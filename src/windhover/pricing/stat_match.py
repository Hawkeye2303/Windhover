"""Match an item's copied stat lines to the trade site's stat ids (/data/stats).

The stat lists come only from the trade site (Settings → Update trade data, or
tools/trade_data.py -> userdata/trade_data/, never datamined); the rules for texts that
differ are in data/trade_matching.json. Matching goes in levels, and a later level is
tried only when every earlier one found nothing, so a line that matches its exact text is
never touched by the looser rules:

1. exact text: the line's template (numbers as '#'), its leading sign dropped (then also a
   sign before a number inside the line, 1.0.9.3), 'reduced' /
   'less' -> 'increased' / 'more' with the value negated, aliases, the first line of
   multi-line stat texts, '(Local)' variants preferred on weapons and armour. A mod the game
   writes over several lines is tried joined first (`mod_lines`, 1.0.16.44): its lines as one
   text, against the site's texts with their own line breaks taken out;
2. general rules (`rules` in the data file), each an exact comparison after one rewrite,
   never a similarity score:
   - before these (1.0.16.45): a name on the item where the site has a number nobody can look
     up ("named_numbers": 'When stealing Hinder Aura, instead …'), searched without it;
   - a trailing note the game never shows ("(Gold Piles)"; a note that names an item class,
     "(Charm)", "(Jewel)", only on that class: `note_classes`),
   - "Map" wording for a stat the site words for "Area" (`wordings`),
   - a number the site writes into its text ("Expeditions contain 1 Vaal Relic in Map"):
     the item's number there must be the same, and is then not the stat's value,
   - a plural noun right after a number where the site has the singular ("# metres" ->
     "# metre", "Has 2 Charm Slots" -> "Has # Charm Slot");
3. count stats the site words for one ("Map contains an additional Rare Chest" for "Map
   contains 3 additional Rare Chests"): the item's number is kept as the value. UNVERIFIED
   that the site's value is the count (see `count_for_one` in the data file).

A level that finds more than one stat is ambiguous (`StatMatch.ids`): the price window
searches it as a count group, "at least 1 of these stats", each with the row's min/max
(UNVERIFIED until checked on the trade site); see `match`.

Count families (`count_families` in the data file): the site lists some stats separately
although they differ only in how the count is worded ('Map contains an additional
Strongbox' and 'Map contains # additional Strongboxes' are two ids, and the 'an' one also
has 2 and more). A line that fits one member is searched with every member, each taking the
line's count (an 'an additional X' line: 1). Added after evidence, so evidence can confirm or
add a member, never remove one.

Evidence (data/stat_evidence.json, collected by tools/trade_stat_coverage.py
--write-evidence from the cleaned fetches Settings → Format check saves): the trade site's
own stat id for a line, per item class. It confirms a match (an unverified one becomes
verified), picks among the stats of an ambiguous line, and when the levels find nothing,
or something else, the site's id wins, as long as its text has as many numbers as the line.
A listed line without a stat id is confirmed as not on the trade site (`not_on_site`).

Manual choices (userdata/stat_matches.json, pricing/manual_matches.py: a line matched by
hand in the price window) come before everything else.

Pure: no Qt, no network.
"""
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..config.paths import DATA_DIR
from ..items.model import StatLine
from ..items.parser import default_rules, plain_spaces

MATCHING_FILE = DATA_DIR / "trade_matching.json"
EVIDENCE_FILE = DATA_DIR / "stat_evidence.json"
LOCAL = " (Local)"
NOTE = re.compile(r" \(([^()]*)\)$")
SITE_NUMBER = re.compile(r"(?<![\w.#])\d+(?:\.\d+)?(?![\w.])")
MID_SIGN = re.compile(r"(?<= )[+-](?=#)")
"""A sign before a number inside the line, after a space (1.0.9.3, the blood vial ring's
'Enemies in your Storms have -17% to all Elemental Resistances': the site lists
'… have #% to …'). A '-' right after a number or '#' is a dash ('Adds #-#'), never this."""


def drop_signs(text: str) -> str:
    """The template without its leading sign and without the signs before a number inside
    the line: the signs go into the value, which the parser already gave them (-17)."""
    text = text.strip()
    text = text[1:] if text[:1] in "+-" else text
    return MID_SIGN.sub("", text)


@dataclass(frozen=True)
class StatMatch:
    id: str
    text: str
    """The trade site's stat text (first line), e.g. '# to maximum Life'."""
    negate: bool = False
    """The item's value must be negated for the trade filter ('reduced' -> 'increased')."""
    value_slots: tuple[int, ...] | None = None
    """Which of the line's numbers are the stat's value; None = all of them (one number,
    or the average of 'Adds # to #'); () = none: the site's text has the number written in
    (a fixed number), so the stat is searched without a value."""
    rule: str = "exact"
    """How it was found: exact, alias, note, wording, fixed number, singular, count for one,
    evidence, manual."""
    verified: bool = True
    """False when the rule that found it is UNVERIFIED (count for one, an unverified alias)."""
    ids: tuple[str, ...] = ()
    """Every stat the line's text fits, when more than one (ambiguous); () otherwise."""
    texts: tuple[str, ...] = ()
    """The site's text of each of `ids`."""
    const_value: float | None = None
    """The value when the item writes it as a word ('an additional Arrow' = 1)."""
    proven: int = 0
    """How many saved trade listings showed this line with this stat id (evidence)."""
    family: bool = False
    """`ids` is a count family: the same stat worded for one and for more."""
    uniform: bool = True
    """All of `ids` take the line's value the same way (negated or not, the same numbers):
    only then can they be searched together as a count group."""

    named: str = ""
    """1.0.16.45: the name the item writes where the site has a number nobody can look up
    ('Hinder Aura', data/trade_matching.json "named_numbers"): the stat is searched without
    it, so listings with any name are found."""

    @property
    def value_index(self) -> int | None:
        """The one number that is the value (None: all, or none)."""
        if self.value_slots is not None and len(self.value_slots) == 1:
            return self.value_slots[0]
        return None

    @property
    def no_value(self) -> bool:
        return self.value_slots == ()

    @property
    def ambiguous(self) -> bool:
        return len(self.ids) > 1


def _whole_line(patterns: Iterable[re.Pattern], template: str) -> bool:
    text = drop_signs(template)
    return any(p.fullmatch(text) for p in patterns)


def _clean(text: str) -> str:
    return plain_spaces(text.split("\n", 1)[0])   # as the item's lines (1.0.15.31)


EXACT_RULES = ("exact", "fixed number")
"""StatMatch.rule of a line that says what the site's text says, its written numbers too."""


def _words(text: str) -> str:
    """A text without its numbers, their signs and '(Local)', for `TradeStats.knows_words`."""
    text = SITE_NUMBER.sub("#", text.replace(LOCAL, ""))
    return " ".join(re.sub(r"[+-]?#", "#", text).lower().split())


def join_lines(lines: Sequence[StatLine]) -> StatLine:
    """Several lines of one mod as one line, every number and range in its order."""
    if len(lines) == 1:
        return lines[0]
    rolled = any(l.rolled_values for l in lines)
    return replace(
        lines[0], raw=" ".join(l.raw for l in lines), text=" ".join(l.text for l in lines),
        template=" ".join(l.template for l in lines),
        values=tuple(v for l in lines for v in l.values),
        ranges=tuple(r for l in lines for r in l.ranges),
        unscalable=any(l.unscalable for l in lines),
        rolled_choice=any(l.rolled_choice for l in lines), unread=any(l.unread for l in lines),
        rolled_values=tuple(v for l in lines for v in (l.rolled_values or l.values))
        if rolled else ())


def singular_forms(word: str) -> list[str]:
    """Singular candidates of an English plural ('Sentries' -> 'Sentry', 'Strongboxes' ->
    'Strongbox', 'Relics' -> 'Relic', 'metres' -> 'metre'); [] when the word doesn't look
    plural. Several candidates may be wrong: they are only ever compared exactly with the
    site's texts."""
    if len(word) < 3 or not word[-1] == "s" or word.endswith("ss") or not word.isalpha():
        return []
    out = []
    if word.endswith("ies"):
        out.append(word[:-3] + "y")
    if re.search(r"(x|z|ch|sh|ss)es$", word):
        out.append(word[:-2])
    out.append(word[:-1])
    if word.endswith("es"):
        out.append(word[:-2])
    return list(dict.fromkeys(out))   # the likeliest first


@dataclass
class MatchingRules:
    kind_groups: dict[str, str]
    negate: dict[str, str]
    singular: dict[str, str]
    aliases: list[dict]
    local_classes: frozenset[str]
    categories: dict[str, str]
    category_labels: dict[str, str]
    flags: dict[str, dict]
    waystone_filters: dict[str, str]
    pseudo: list[dict]
    defence_filters: dict[str, str] = field(default_factory=dict)
    """Item property name -> equipment_filters key (Armour -> ar, ...)."""
    local_defence_mods: frozenset[str] = frozenset()
    """Trade texts (without ' (Local)') of mods a defence total covers."""
    weapon_aps: str = "Attacks per Second"
    weapon_damage: dict[str, str] = field(default_factory=dict)
    """Damage property name -> physical / elemental / chaos."""
    local_weapon_mods: frozenset[str] = frozenset()
    """Trade texts (without ' (Local)') of mods the DPS rows cover."""
    max_quality: int = 20
    """The trade site compares physical damage and defences at this quality."""
    class_groups: dict[str, str] = field(default_factory=dict)
    """Item class -> /data/stats group its explicit mods are listed in (Relics -> sanctum)."""
    note_classes: dict[str, list[str]] = field(default_factory=dict)
    """A site note that names item classes ('Charm' -> ['Charms']): only on those."""
    wordings: list[tuple[str, str]] = field(default_factory=list)
    """(site wording, item wording) pairs, e.g. ('in this Area', 'in Map')."""
    count_words: tuple[str, ...] = ("an", "a", "1")
    """How the site writes a count of one."""
    verbs: dict[str, str] = field(default_factory=dict)
    """Plural verb -> singular, after a singular noun ('are' -> 'is')."""
    count_for_one_verified: bool = False
    singular_span: int = 3
    """How many words after a number may be the plural noun."""
    local_weapon_classes: frozenset[str] = frozenset()
    """Classes whose attack stats ('weapon_local_stats') are local: the weapons."""
    weapon_local_stats: frozenset[str] = frozenset()
    evidence: dict[tuple[str, str, str], dict[str, int]] = field(default_factory=dict)
    """(group, item class, line template) -> {stat id: listings that showed it}."""
    family_word: str = ""
    """The word after a count that marks a count family ('additional'); '' = none."""
    family_units: frozenset[str] = frozenset()
    """Words after family_word that make it a unit, not a count ('seconds')."""
    family_max_ids: int = 4
    family_not_grouped: frozenset[str] = frozenset()
    """Stat ids never grouped into a count family."""
    count_literals: frozenset[str] = frozenset()
    """Stat ids whose written '1' is the count (the item's number there is the value)."""
    manual_fit: dict = field(default_factory=dict)
    """Which trade stats the manual match offers for a line (pricing/manual_matches.fits;
    1.0.1.19): stop words, negation words, kind words, the two shares."""
    number_filters: dict[str, tuple[str, str]] = field(default_factory=dict)
    """The price window's number chip -> (filter group, filter id) of the site's /data/filters
    (1.0.2.15: 'area_level', 'req_level')."""
    granted_skill: dict[str, str] = field(default_factory=dict)
    """'group' and 'text' ('Grants Skill: Level # {skill}') of a granted skill's level stat
    (1.0.2.15)."""
    level_ranges: dict[str, tuple[int, int]] = field(default_factory=dict)
    """A level chip's slider range, lowest and highest (1.0.3.1: 'gem_level', 'ilvl',
    'req_level', 'area_level', 'skill'; sources in data/trade_matching.json)."""
    opposite_exact: dict[str, str] = field(default_factory=dict)
    """1.0.6.6: more opposite words (item line -> stat text, value negated), tried only at
    the exact level after every form as written ('fewer' -> 'additional')."""
    not_listed_names: frozenset[str] = frozenset()
    """1.0.9.3: modifier names ('of Blood', the blood vial suffixes) whose unmatched lines are
    'not searchable on the trade site right now', never 'no match known'."""
    lower_is_better: frozenset[str] = frozenset()
    """1.0.9.4: trade stat ids without their group ('stat_1427421137') whose negative value
    is the bonus, not a drawback (`is_lower_better`)."""
    always_fractured: frozenset[str] = frozenset()
    """1.0.12.5: modifier names ("Breachlord's", 'of Blood') that only exist as fractured
    mods: their fractured lines are searched by the fractured id, without a switch."""
    unrevealed: dict[str, str] = field(default_factory=dict)
    """'group', and the site's text for the number of an item's unrevealed mods: 'all',
    'prefix', 'suffix' (`TradeStats.unrevealed_id`)."""
    same_text: tuple[dict, ...] = ()
    """1.0.16.42: which of the ids the site lists under one text an item carries, by mod kind
    and class (`one_of_same_text`)."""

    named_numbers: dict = field(default_factory=dict)
    """1.0.16.45: 'starts' of the site texts whose first '#' is a name on the item, and how
    'any' name is written (`TradeStats._named_match`)."""
    extra_unticked: tuple[re.Pattern, ...] = ()
    """1.0.17.3: lines worth nothing by themselves (Light Radius): unticked on everything but
    uniques (`worthless`)."""
    extra_keep: tuple[re.Pattern, ...] = ()
    """1.0.17.3: a mod's fixed extra lines that can matter for the price (`extra_matters`)."""

    @classmethod
    def from_file(cls, path: Path = MATCHING_FILE,
                  evidence: Path | None = EVIDENCE_FILE) -> "MatchingRules":
        d = json.loads(path.read_text(encoding="utf-8"))
        plain = lambda m: {k: v for k, v in m.items() if not k.startswith("_")}
        general = plain(d.get("rules", {}))
        count = plain(general.get("count_for_one", {}))
        family = plain(general.get("count_families", {}))
        return cls(plain(d["kind_groups"]), plain(d["negate"]), plain(d.get("singular", {})),
                   [a for a in d.get("aliases", [])],
                   frozenset(d["local_classes"]["armour"]) | frozenset(d["local_classes"]["weapons"]),
                   plain(d["categories"]), plain(d["category_labels"]), plain(d["flags"]),
                   plain(d["waystone_filters"]), list(d["pseudo"]["stats"]),
                   plain(d["defences"]["properties"]),
                   frozenset(d["defences"]["local_mods"]),
                   d["weapons"]["attacks_per_second"], plain(d["weapons"]["damage"]),
                   frozenset(d["weapons"]["local_mods"]), int(d["max_quality"]["value"]),
                   plain(d.get("class_groups", {})),
                   plain(general.get("note_classes", {})),
                   [tuple(p) for p in general.get("wordings", {}).get("pairs", [])],
                   tuple(count.get("words", ("an", "a", "1"))),
                   plain(count.get("verbs", {})), bool(count.get("verified", False)),
                   int(general.get("singular_span", 3)),
                   frozenset(d["local_classes"]["weapons"]),
                   frozenset(d["local_classes"].get("weapon_stats", ())),
                   load_evidence(evidence) if evidence else {},
                   str(family.get("word", "")),
                   frozenset(w.lower() for w in family.get("units", ())),
                   int(family.get("max_ids", 4)),
                   frozenset(plain(family.get("not_grouped", {}))),
                   frozenset(plain(general.get("count_literals", {})).get("ids", ())),
                   plain(d.get("manual_fit", {})),
                   {k: tuple(v) for k, v in plain(d.get("number_filters", {})).items()},
                   plain(d.get("granted_skill", {})),
                   {k: (int(v[0]), int(v[1]))
                    for k, v in plain(d.get("level_ranges", {})).items()},
                   plain(d.get("opposite_exact", {})),
                   frozenset(d.get("not_listed_now", {}).get("mod_names", ())),
                   frozenset(d.get("lower_is_better", {}).get("ids", ())),
                   frozenset(d.get("always_fractured", {}).get("mod_names", ())),
                   plain(d.get("unrevealed", {})),
                   tuple(d.get("same_text", {}).get("rules", ())),
                   plain(d.get("named_numbers", {})),
                   *(tuple(re.compile(p) for p in d.get("extra_lines", {}).get(k, ()))
                     for k in ("unticked", "keep_ticked")))

    def worthless(self, template: str) -> bool:
        """'#% increased Light Radius' (trade_matching.json "extra_lines" "unticked")."""
        return _whole_line(self.extra_unticked, template)

    def extra_matters(self, template: str) -> bool:
        """A fixed extra line that stays ticked ("extra_lines" "keep_ticked")."""
        return _whole_line(self.extra_keep, template)

    def one_of_same_text(self, text: str, kind: str, item_class: str | None) -> str | None:
        """The id (without its group) of a text the site lists several times, for this mod kind
        and class; None: not known for certain."""
        def among(names) -> bool:
            return (item_class in names
                    or "weapons" in names and item_class in self.local_weapon_classes
                    or "armour" in names and item_class in self.local_classes
                    and item_class not in self.local_weapon_classes)
        for rule in self.same_text:
            if (rule["text"] == text and kind in rule["kinds"] and item_class
                    and ("classes" not in rule or among(rule["classes"]))
                    and not among(rule.get("not_classes", ()))):
                return rule["id"]
        return None

    def is_lower_better(self, stat_id: str) -> bool:
        """'explicit.stat_1427421137' (any group, any choice) is on the "lower_is_better"
        list: a negative value is its good side (1.0.9.4)."""
        return stat_id.partition(".")[2].partition("|")[0] in self.lower_is_better

    def prefers_local(self, text: str, item_class: str | None) -> bool:
        """Use 'text (Local)' before 'text' on this class: attack stats on weapons only,
        defence stats on armour only (verified with real glove listings, 2026-12-06)."""
        if text in self.weapon_local_stats:
            return item_class in self.local_weapon_classes
        return item_class in self.local_classes and item_class not in self.local_weapon_classes


def load_evidence(path: Path = EVIDENCE_FILE) -> dict[tuple[str, str, str], dict[str, int]]:
    """data/stat_evidence.json -> {(group, item class, template): {stat id: listings}};
    {} when the file is missing or unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[tuple[str, str, str], dict[str, int]] = {}
    for pair in data.get("pairs") or ():
        try:
            key = (str(pair["group"]), str(pair.get("class") or ""), str(pair["template"]))
            out.setdefault(key, {})[str(pair["id"])] = max(1, len(pair.get("files") or ()))
        except (KeyError, TypeError):
            continue
    return out


@dataclass(frozen=True)
class _Loose:
    """A site text under its loose key (note, wording and numbers taken out)."""
    id: str
    text: str
    literals: tuple[float | None, ...]
    """Per '#' of the key: the number the site writes there, None for a real '#'."""
    note: str | None


@dataclass(frozen=True)
class _Slot:
    index: int
    """The item value this '#' stands for (-1: none, see const)."""
    count: bool = False
    """The count-for-one rule: a site '1' here stands for any count (the value)."""
    const: float | None = None
    """The item writes a word here, not a number ('an additional Arrow' = 1)."""


@dataclass(frozen=True)
class _Hit:
    id: str
    text: str
    negate: bool
    value_slots: tuple[int, ...] | None
    rule: str
    const_value: float | None = None


def _key(text: str, wordings: Sequence[tuple[str, str]]) -> tuple[str, tuple[float | None, ...]]:
    """'Expeditions contain 1 Vaal Relic in this Area' -> ('Expeditions contain # Vaal Relic
    in Map', (1,)): numbers written in become '#' with their value, '#' stays (None). A '+'
    before a number is dropped anywhere in the line (the site writes 'Minions have #% to
    Chaos Resistance' for the game's 'Minions have +7% …', and keeps it in a few texts);
    numbers are found as the item parser finds them ('6m' -> '#m')."""
    for site, item in wordings:
        text = text.replace(site, item)
    literals: list[float | None] = []

    def one(m: re.Match) -> str:
        number = m.group(1)
        if number == "#":
            literals.append(None)
        else:
            value = float(number)
            literals.append(int(value) if value.is_integer() else value)
        return "#"
    return re.sub(r"(?<![\w.#])\+?(#|\d+(?:\.\d+)?)", one, text), tuple(literals)


@dataclass
class TradeStats:
    """/data/stats indexed by group -> stat text (first line) -> id."""
    by_group: dict[str, dict[str, str]] = field(default_factory=dict)
    rules: MatchingRules = field(default_factory=MatchingRules.from_file)
    entries: dict[str, list[tuple[str, str]]] | None = None
    """group -> [(id, full text)] in the site's order (every id, also several per text)."""
    manual: object = None
    """pricing.manual_matches.ManualMatches (the user's own choices), or None."""
    count_groups: bool = True
    """True: an ambiguous line is matched with all its stats (searched as a count group,
    CLAUDE.md 4d). False: it doesn't match (the exact level keeps its first stat, the
    behaviour before v0.21.0). Either way a line whose stats take the value differently
    (`StatMatch.uniform` False) is treated as with False."""

    def __post_init__(self) -> None:
        if self.entries is None:
            self.entries = {g: [(i, t) for t, i in texts.items()]
                            for g, texts in self.by_group.items()}
        self._ids: dict[str, dict[str, list[str]]] = {}
        self._loose: dict[str, dict[str, list[_Loose]]] = {}
        self._joined: dict[str, dict[str, list[str]]] = {}
        self._joined_loose: dict[str, dict[str, list[_Loose]]] = {}
        """1.0.16.44: like `_ids` and `_loose`, for the texts the site writes over several
        lines, all of them joined with spaces."""
        self.longest = max([1, *(int(a.get("lines", 1)) for a in self.rules.aliases)])
        """The most lines a site text (or an alias) has: more are never joined."""
        self._named: dict[str, list[tuple[re.Pattern, tuple[float, ...], str, str]]] = {}
        """1.0.16.45: (the text with a name for its first '#', its written numbers, id, text)."""
        named = tuple(self.rules.named_numbers.get("starts", ()))
        uses = default_rules().uses_remaining
        self.texts_by_id: dict[str, str] = {}
        for group, entries in self.entries.items():
            ids = self._ids.setdefault(group, {})
            loose = self._loose.setdefault(group, {})
            for stat_id, full in entries:
                text = _clean(full)
                self.texts_by_id.setdefault(stat_id, text)
                if stat_id not in ids.setdefault(text, []):
                    ids[text].append(stat_id)
                parts = [plain_spaces(line) for line in full.split("\n") if line.strip()]
                if named and text.startswith(named):
                    whole = " ".join(parts)
                    head, tail = whole.split("#", 1)
                    self._named.setdefault(group, []).append((
                        re.compile(re.escape(head) + "(.+?)" + re.escape(SITE_NUMBER.sub("#", tail))),
                        tuple(float(n) for n in SITE_NUMBER.findall(tail)), stat_id, whole))
                # a tablet's '# use remaining' is a row of its own (Item.uses_remaining)
                if len(parts) > 1 and not uses.fullmatch(parts[-1].replace("#", "1")):
                    whole = " ".join(parts)
                    self.longest = max(self.longest, len(parts))
                    same = self._joined.setdefault(group, {}).setdefault(whole, [])
                    if stat_id not in same:
                        same.append(stat_id)
                        key, literals = _key(whole, self.rules.wordings)
                        self._joined_loose.setdefault(group, {}).setdefault(key, []).append(
                            _Loose(stat_id, whole, literals, None))
                note = None
                m = NOTE.search(text)
                bare = text
                if m and m.group(1) != "Local":
                    note, bare = m.group(1), text[:m.start()]
                key, literals = _key(bare, self.rules.wordings)
                loose.setdefault(key, []).append(_Loose(stat_id, text, literals, note))
        self.families: dict[str, dict[str, tuple[tuple[str, str], ...]]] = {}
        """group -> site text -> its count family [(id, text)] (two ids or more)."""
        self.skipped_families: list[tuple[str, tuple[str, ...], str]] = []
        """(group, ids, reason) of families found but not grouped (tools report them)."""
        self._words = frozenset(_words(text) for entries in self.entries.values()
                                for _, full in entries
                                for text in (_clean(full), " ".join(full.split("\n"))))
        self._find_families()

    def _find_families(self) -> None:
        rules = self.rules
        if not rules.family_word:
            return
        for group, entries in self.entries.items():
            found: dict[str, dict[str, str]] = {}
            for stat_id, full in entries:
                text = _clean(full)
                key = family_key(text, rules.family_word, rules.family_units, rules.verbs,
                                 rules.singular_span)
                if key is not None:
                    found.setdefault(key, {}).setdefault(text + "\0" + stat_id, stat_id)
            for key, members in found.items():
                pairs = tuple((i, k.split("\0", 1)[0]) for k, i in members.items())
                ids = tuple(dict.fromkeys(i for i, _ in pairs))
                if len(ids) < 2:
                    continue
                if any(i in rules.family_not_grouped for i in ids):
                    self.skipped_families.append((group, ids, "not_grouped in the data file"))
                    continue
                if len(ids) > rules.family_max_ids:
                    self.skipped_families.append((group, ids, f"more than {rules.family_max_ids} stats"))
                    continue
                by_text = self.families.setdefault(group, {})
                for _, text in pairs:
                    by_text[text] = pairs

    def family_of(self, stat_id: str, text: str) -> tuple[tuple[str, str], ...]:
        """The count family of this stat as listed with this text; () when it has none."""
        return self.families.get(stat_id.partition(".")[0], {}).get(text, ())

    def _with_family(self, hits: list[_Hit], template: str) -> tuple[list[_Hit], bool]:
        """Every member of the hits' count families added, each taking the line's count the
        same way: the '#' before the family word, or 1 for 'an' / 'a' (a count of one)."""
        count = count_position(template, self.rules.family_word)
        if count is None or not hits:
            return hits, False
        out = list(hits)
        seen = {h.id for h in hits}
        grouped = False
        for hit in hits:
            for stat_id, text in self.family_of(hit.id, hit.text):
                grouped = True
                if stat_id not in seen:
                    seen.add(stat_id)
                    out.append(_Hit(stat_id, text, hit.negate, None, "count family"))
        if not grouped:
            return hits, False
        n = template.count("#")
        if count < 0:      # 'an additional X': a count of one
            slots, const = (), 1
        else:
            slots, const = (None if n == 1 else (count,)), None
        return [_Hit(h.id, h.text, h.negate, slots, h.rule, const) for h in out], True

    @classmethod
    def from_data(cls, data: Mapping, rules: MatchingRules | None = None) -> "TradeStats":
        by_group: dict[str, dict[str, str]] = {}
        entries: dict[str, list[tuple[str, str]]] = {}
        for group in data.get("result") or ():
            gid = group.get("id", "")
            texts = by_group.setdefault(gid, {})
            listed = entries.setdefault(gid, [])
            for entry in group.get("entries") or ():
                if entry.get("id") and entry.get("text"):
                    texts.setdefault(_clean(entry["text"]), entry["id"])
                    listed.append((str(entry["id"]), str(entry["text"])))
        return cls(by_group, rules or MatchingRules.from_file(), entries)

    @classmethod
    def from_file(cls, path: Path, rules: MatchingRules | None = None) -> "TradeStats":
        return cls.from_data(json.loads(path.read_text(encoding="utf-8")), rules)

    def __bool__(self) -> bool:
        return bool(self.by_group)

    def all_ids(self, group: str) -> dict[str, list[str]]:
        """Stat text (first line) -> every id with that text, in the site's order."""
        return self._ids.get(group, {})

    def has_id(self, stat_id: str) -> bool:
        return stat_id in self.texts_by_id

    def mod_lines(self, lines: Sequence[StatLine], kind: str, item_class: str | None = None,
                  exact: bool = False) -> list[tuple[int, StatLine]]:
        """(where it starts, the line) for each stat in a mod's lines (1.0.16.44): lines whose
        joined text is one stat on the trade site as one line ('… Attack Damage equal' / 'to
        15% of your main hand Weapon's damage'), every other line by itself, so a mod with
        two stats keeps two. The most lines first. The site's own line breaks don't matter.
        `exact`: only a text the site has word for word, for lines that aren't known to be
        one mod (a copy without the "{ … }" headers)."""
        out, i = [], 0
        while i < len(lines):
            for n in range(min(len(lines) - i, self.longest), 1, -1):
                whole = join_lines(lines[i:i + n])
                found = self.match(whole.template, kind, item_class, whole.values)
                if found and (not exact or (found.rule in EXACT_RULES and not found.negate)):
                    break
            else:
                n, whole = 1, lines[i]
            out.append((i, whole))
            i += n
        return out

    def granted_skill_id(self, skill: str) -> str | None:
        """The site's stat for 'Grants Skill: Level # <skill>' (1.0.2.15, rules.granted_skill):
        its id when exactly one has that text, else None (none listed, or several: never a
        guess)."""
        rule = self.rules.granted_skill
        if not rule.get("text") or not skill:
            return None
        ids = self.all_ids(rule.get("group", "skill")).get(
            _clean(rule["text"].replace("{skill}", skill)), [])
        return ids[0] if len(ids) == 1 else None

    def unrevealed_id(self, which: str) -> str | None:
        """The site's stat for the number of unrevealed mods ('all', 'prefix', 'suffix';
        rules.unrevealed): its id when the downloaded list has exactly one with that text,
        else None (never a guess)."""
        rule = self.rules.unrevealed
        ids = self.all_ids(rule.get("group", "pseudo")).get(_clean(rule.get(which, "")), [])
        return ids[0] if len(ids) == 1 else None

    def fractured_id(self, stat_id: str) -> str | None:
        """'explicit.stat_X' -> 'fractured.stat_X' if the site lists it, else None."""
        group, dot, rest = stat_id.partition(".")
        if group != "explicit" or not dot:
            return None
        candidate = "fractured." + rest
        if not hasattr(self, "_fractured_ids"):
            self._fractured_ids = set(self.by_group.get("fractured", {}).values())
        return candidate if candidate in self._fractured_ids else None

    def group_for(self, kind: str, item_class: str | None = None) -> str | None:
        """The /data/stats group for a mod kind; an item class can move its explicit mods to
        another group (relics: 'sanctum', data/trade_matching.json class_groups)."""
        group = self.rules.kind_groups.get(kind)
        if group == "explicit" and item_class in self.rules.class_groups:
            return self.rules.class_groups[item_class]
        return group

    def groups_for(self, kind: str, item_class: str | None = None) -> list[str]:
        groups = [self.group_for(kind, item_class), self.group_for(kind)]
        return list(dict.fromkeys(g for g in groups if g))

    # ---- matching ----

    def match(self, template: str, kind: str, item_class: str | None = None,
              values: Sequence[float] | None = None) -> StatMatch | None:
        """Trade stat for one item line ('+# to maximum Life', mod kind 'prefix', class, the
        line's numbers). An ambiguous line gives a match with `ids` only when count groups
        are on; otherwise None (the exact level keeps its first stat, as before)."""
        manual = self.manual_match(template, kind, item_class)
        if manual is not None:
            return manual
        found = self.lookup(template, kind, item_class, values)
        if found is None:
            return None
        if not found.ambiguous or (self.count_groups and found.uniform):
            return found
        if found.rule != "exact":
            return None
        return StatMatch(found.id, found.text, found.negate, found.value_slots,   # exact text,
                         found.rule, found.verified, proven=found.proven)        # first stat

    def lookup(self, template: str, kind: str, item_class: str | None = None,
               values: Sequence[float] | None = None) -> StatMatch | None:
        """Every stat the line fits at the first level that finds one (see the module
        docstring); `ids` lists them when there are several."""
        groups = self.groups_for(kind, item_class)
        evidence = self.evidence_for(template, kind, item_class)
        for group in groups:
            hits = self._exact(group, template, item_class)
            if hits:
                if not evidence:
                    hits = self._one_of(hits, kind, item_class, template)
                return self._result(hits, evidence, template)
        named = self._named_match(groups, template, values)
        if named is not None:
            return named
        for level in (self._general, self._count_for_one):
            for group in groups:
                hits = level(group, template, item_class, values)
                if hits:
                    if not evidence:
                        hits = self._one_of(hits, kind, item_class, template)
                    return self._result(hits, evidence, template)
        return self._result([], evidence, template) if evidence else None

    def _named_match(self, groups, template: str,
                     values: Sequence[float] | None) -> StatMatch | None:
        """The stat of a line that writes a name where the site has a number (1.0.16.45)."""
        for group in groups:
            for pattern, numbers, stat_id, text in self._named.get(group, ()):
                m = pattern.fullmatch(template.strip())
                if m and "#" not in m.group(1) and (values is None or tuple(values) == numbers):
                    return StatMatch(stat_id, text, value_slots=(), rule="named",
                                     named=m.group(1))
        return None

    def _one_of(self, hits: list[_Hit], kind: str, item_class: str | None,
                template: str = "") -> list[_Hit]:
        """Several ids under one text: the one this item carries, where that is known."""
        if len({h.id for h in hits}) < 2 or len({h.text for h in hits}) != 1:
            return hits
        wanted = self.rules.one_of_same_text(hits[0].text, kind, item_class)
        if picked := [h for h in hits if wanted and h.id.endswith("." + wanted)]:
            return picked
        # 1.0.17: '#% reduced Rarity of Items found' is the negative roll of the stat whose
        # '#% increased …' the saved listings showed
        for word, replacement in self.rules.negate.items():
            if hits[0].negate and (seen := self.evidence_for(
                    re.sub(rf"\b{re.escape(word)}\b", replacement, template), kind, item_class)):
                return [h for h in hits if h.id in seen] or hits
        return hits

    def knows_words(self, template: str) -> bool:
        """The line without its numbers is a text of the trade site's list, in any group, also
        worded the other way ('reduced' for 'increased') (1.0.17)."""
        words = _words(template)
        return words in self._words or any(
            re.sub(rf"\b{re.escape(a.lower())}\b", b.lower(), words) in self._words
            for a, b in self._opposites())

    def manual_key(self, template: str, kind: str,
                   item_class: str | None = None) -> tuple[str, str, str] | None:
        """(stats group, item class group, template): where a manual choice is saved."""
        from .manual_matches import class_group
        group = self.group_for(kind, item_class)
        if not group:
            return None
        return group, class_group(item_class, self.rules.categories), template.strip()

    def manual_match(self, template: str, kind: str,
                     item_class: str | None = None) -> StatMatch | None:
        """The user's own choice for this line, if its stat id is still in the list."""
        key = self.manual_key(template, kind, item_class) if self.manual is not None else None
        choice = self.manual.get(*key) if key else None
        if choice is None or not self.has_id(choice.id):
            return None
        return StatMatch(choice.id, self.texts_by_id[choice.id], choice.negate,
                         choice.value_slots, "manual", True)

    def not_on_site(self, template: str, kind: str, item_class: str | None = None) -> bool:
        """A saved trade listing showed this line without a stat id: the site doesn't index
        it (confirmed, data/stat_evidence.json)."""
        for group in self.groups_for(kind, item_class):
            seen = self.rules.evidence.get((group, item_class or "", template.strip()))
            if seen:
                return "" in seen and not any(self.has_id(i) for i in seen if i)
        return False

    def missing_from_list(self, template: str, kind: str, item_class: str | None = None) -> bool:
        """Saved trade listings showed this line with a stat id, and the downloaded list has
        none of them (1.0.15.31): the stat exists, but can't be searched with this list."""
        for group in self.groups_for(kind, item_class):
            seen = self.rules.evidence.get((group, item_class or "", template.strip()))
            if seen:
                return any(seen) and not any(self.has_id(i) for i in seen if i)
        return False

    def evidence_for(self, template: str, kind: str,
                     item_class: str | None = None) -> dict[str, int]:
        """{stat id: listings} the saved trade listings showed for this line on this class
        (ids the current list no longer has left out)."""
        for group in self.groups_for(kind, item_class):
            seen = self.rules.evidence.get((group, item_class or "", template.strip()))
            if seen:
                return {i: n for i, n in seen.items() if self.has_id(i)}
        return {}

    def _evidence_hit(self, stat_id: str, template: str) -> _Hit | None:
        """A hit for the site's own id when no rule found it: only when its text has as many
        numbers as the line (they are then the value); a 'reduced' line against an
        'increased' text is negated."""
        text = self.texts_by_id.get(stat_id, "")
        if not text or text.count("#") != template.count("#"):
            return None
        negate = any(re.search(rf"\b{re.escape(w)}\b", template)
                     and re.search(rf"\b{re.escape(r)}\b", text)
                     and not re.search(rf"\b{re.escape(w)}\b", text)
                     for w, r in self._opposites())
        return _Hit(stat_id, text, negate, None, "evidence")

    def _opposites(self):
        """Every opposite word pair: 'negate''s, then 'opposite_exact''s (1.0.6.6)."""
        return [*self.rules.negate.items(), *self.rules.opposite_exact.items()]

    def _result(self, hits: list[_Hit], evidence: Mapping[str, int] | None = None,
                template: str = "") -> StatMatch | None:
        distinct = list({h.id: h for h in hits}.values())
        # count families first, so a listing that showed another member agrees
        distinct, _ = self._with_family(distinct, template)
        proven = 0
        if evidence:
            agree = [h for h in distinct if h.id in evidence]
            if agree:   # the site's own ids confirm it (or pick among several stats)
                if len(agree) < len(distinct):
                    agree = [_Hit(h.id, h.text, h.negate, h.value_slots, "evidence",
                                  h.const_value) for h in agree]
                distinct = agree
            else:       # the rules found nothing, or another stat: the site's id wins
                distinct = [h for h in (self._evidence_hit(i, template) for i in evidence) if h]
            proven = sum(evidence.get(h.id, 0) for h in distinct)
        distinct, family = self._with_family(distinct, template)
        if not distinct:
            return None
        first = distinct[0]
        verified = first.rule != "count for one" or self.rules.count_for_one_verified
        if first.rule == "alias":
            verified = not any(a.get("unverified") for a in self.rules.aliases
                               if a.get("stat") == first.text)
        if proven:
            verified = True
        ids = tuple(h.id for h in distinct) if len(distinct) > 1 else ()
        texts = tuple(h.text for h in distinct) if len(distinct) > 1 else ()
        uniform = len({(h.negate, h.value_slots, h.const_value) for h in distinct}) == 1
        return StatMatch(first.id, first.text, first.negate, first.value_slots, first.rule,
                         verified, ids, texts, first.const_value, proven,
                         family=family and len(distinct) > 1, uniform=uniform)

    def _exact(self, group: str, template: str, item_class: str | None) -> list[_Hit]:
        texts, joined = self._ids.get(group, {}), self._joined.get(group, {})
        for candidate, negate, slots, rule in self._candidates(template, item_class):
            local = self.rules.prefers_local(candidate, item_class)
            for text in ((candidate + LOCAL, candidate) if local else (candidate, candidate + LOCAL)):
                if ids := texts.get(text) or joined.get(text):
                    return [_Hit(i, text, negate, slots, rule) for i in ids]
        return []

    def _candidates(self, template: str, item_class: str | None):
        text = template.strip()
        for alias in self.rules.aliases:
            if alias["text"] == text and (not alias.get("classes") or item_class in alias["classes"]):
                value = alias.get("value")
                yield alias["stat"], False, (value,) if value is not None else None, "alias"
        base = text[1:] if text[:1] in "+-" else text   # the sign goes into the value
        for variant in self._singular(base):
            yield variant, False, None, "exact"
            for word, replacement in self.rules.negate.items():
                swapped = re.sub(rf"\b{re.escape(word)}\b", replacement, variant)
                if swapped != variant:
                    yield swapped, True, None, "exact"
        if base != text or base.startswith("#"):   # a few site texts keep the '+'
            yield "+" + base, False, None, "exact"
        # 1.0.9.3: a sign inside the line ('… have -17% to …') goes into the value too, only
        # after every form as written (the site keeps the '+' in '… Consumed +# time')
        unsigned = drop_signs(text)
        if unsigned != base:
            for variant in self._singular(unsigned):
                yield variant, False, None, "exact"
                for word, replacement in self.rules.negate.items():
                    swapped = re.sub(rf"\b{re.escape(word)}\b", replacement, variant)
                    if swapped != variant:
                        yield swapped, True, None, "exact"
        # 1.0.6.6: the other opposite words, only now (nothing above is on the site), and
        # only a text the site lists exactly (_exact's lookup): never a guess
        for variant in self._singular(base):
            for word, replacement in self.rules.opposite_exact.items():
                swapped = re.sub(rf"\b{re.escape(word)}\b", replacement, variant)
                if swapped != variant:
                    yield swapped, True, None, "exact"

    def _singular(self, text: str) -> list[str]:
        out = [text]
        for plural, single in self.rules.singular.items():
            if plural in text:
                out.append(text.replace(plural, single))
        return out

    def _bases(self, template: str) -> list[tuple[str, bool]]:
        """The sign-dropped template and its negated forms; then, when the line has a sign
        before a number inside it (1.0.9.3), the same without that sign."""
        text = template.strip()
        base = text[1:] if text[:1] in "+-" else text
        forms = [base] + ([u] if (u := drop_signs(text)) != base else [])
        out = []
        for form in forms:
            out.append((form, False))
            for word, replacement in self.rules.negate.items():
                swapped = re.sub(rf"\b{re.escape(word)}\b", replacement, form)
                if swapped != form:
                    out.append((swapped, True))
        return out

    def _noun_variants(self, words: list[str], start: int, change) -> list[tuple[list[str], int]]:
        """Each of the up to singular_span words from `start` changed by `change` (a word ->
        its other forms), the verb after it made to agree; stops at the next number."""
        out = []
        for j in range(start, min(start + self.rules.singular_span, len(words))):
            if "#" in words[j]:
                break
            for other in change(words[j]):
                changed = words[:j] + [other] + words[j + 1:]
                if j + 1 < len(changed):
                    verbs = self.rules.verbs if change is singular_forms else \
                        {v: k for k, v in self.rules.verbs.items()}
                    changed[j + 1] = verbs.get(changed[j + 1], changed[j + 1])
                out.append((changed, j))
        return out

    def _plural_variants(self, text: str) -> list[tuple[str, int]]:
        """(text with one plural noun after a '#' made singular, that '#''s index)."""
        out = []
        words = text.split(" ")
        slot = -1
        for i, word in enumerate(words):
            slot += word.count("#")
            if "#" in word:
                out += [(" ".join(w), slot) for w, _ in
                        self._noun_variants(words, i + 1, singular_forms)]
        return out

    def _loose_hits(self, group: str, text: str, slots: Sequence[_Slot],
                    item_class: str | None, values: Sequence[float] | None, negate: bool,
                    rule: str, extra_value: tuple[int, ...] = ()) -> list[_Hit]:
        key, literals = _key(text, self.rules.wordings)
        entries = [*self._loose.get(group, {}).get(key, ()),
                   *self._joined_loose.get(group, {}).get(key, ())]
        hits = []
        for entry in entries:
            if entry.note in self.rules.note_classes and \
                    item_class not in self.rules.note_classes[entry.note]:
                continue
            value_slots: list[int] = list(extra_value)
            const = None
            ok = True
            item_slots = iter(slots)
            counts = entry.id in self.rules.count_literals
            for own, site in zip(literals, entry.literals):
                if own is not None:   # a number in our text (only from rules): must be the same
                    ok = ok and site == own
                    continue
                slot = next(item_slots, None)
                if counts and slot is not None and site is not None and slot.const is None \
                        and values is not None and slot.index < len(values) \
                        and abs(values[slot.index]) == site:
                    value_slots.append(slot.index)   # the site's '1' is the count (its value)
                    continue
                if slot is None:
                    ok = False
                elif slot.const is not None:   # the item has a word ('an') here
                    if site is None:
                        const = slot.const
                    elif site != slot.const:
                        ok = False
                elif site is None:   # a real '#' on both sides: the stat's value
                    value_slots.append(slot.index)
                elif slot.count:     # the site's '1' stands for any count (UNVERIFIED)
                    if site == 1:
                        value_slots.append(slot.index)
                    else:
                        ok = False
                elif values is None or slot.index >= len(values) \
                        or abs(values[slot.index]) != site:
                    ok = False       # the site writes another number in: another stat
            if not ok:
                continue
            found_rule = rule
            if rule == "general":
                found_rule = ("count number" if counts and any(l is not None for l in entry.literals)
                              else "fixed number" if any(l is not None for l in entry.literals)
                              else "note" if entry.note else "wording")
            hits.append(_Hit(entry.id, entry.text, negate, tuple(sorted(value_slots)),
                             found_rule, const))
        return hits

    def _general(self, group: str, template: str, item_class: str | None,
                 values: Sequence[float] | None) -> list[_Hit]:
        """Level 2: notes, wordings, '+' inside the line, fixed numbers; then a plural noun
        after a number where the site has the singular."""
        hits: list[_Hit] = []
        for base, negate in self._bases(template):
            slots = [_Slot(i) for i in range(base.count("#"))]
            hits += self._loose_hits(group, base, slots, item_class, values, negate, "general")
        if hits:
            return self._all_or_slots(hits, template)
        for base, negate in self._bases(template):
            n = base.count("#")
            for variant, _ in self._plural_variants(base):
                hits += self._loose_hits(group, variant, [_Slot(i) for i in range(n)],
                                         item_class, values, negate, "singular")
        return self._all_or_slots(hits, template)

    def _count_for_one(self, group: str, template: str, item_class: str | None,
                       values: Sequence[float] | None) -> list[_Hit]:
        """Level 3: a count the site words for one. '# <plural noun>' where the site writes
        'an' / 'a' / '1' (the item's number is the value: UNVERIFIED), and the other way
        round, 'an <noun>' where the site has '# <nouns>' (the value is 1)."""
        hits: list[_Hit] = []
        for base, negate in self._bases(template):
            n = base.count("#")
            # the noun made singular ('# Strongboxes' -> '1 Strongbox'), or already singular
            # (a roll of 1, 'an additional Room'): only an article then, never the '1', so
            # 'to have 2 Honour' never becomes the site's 'to have 1 Honour'
            variants = ([(v, i, True) for v, i in self._plural_variants(base)]
                        + [(base, i, False) for i in range(n)])
            for variant, slot, plural in variants:
                for word in self.rules.count_words:
                    if word.isdigit() and not plural:
                        continue
                    if word.isdigit():   # the site writes '1': the '#' stays, any count fits
                        slots = [_Slot(i, count=(i == slot)) for i in range(n)]
                        hits += self._loose_hits(group, variant, slots, item_class, values,
                                                 negate, "count for one")
                    else:
                        text = _replace_slot(variant, slot, word)
                        if text is None:
                            continue
                        slots = [_Slot(i) for i in range(n) if i != slot]
                        hits += self._loose_hits(group, text, slots, item_class, values,
                                                 negate, "count for one", (slot,))
            hits += self._article_hits(group, base, n, item_class, values, negate)
        return hits

    def _article_hits(self, group: str, base: str, n: int, item_class: str | None,
                      values: Sequence[float] | None, negate: bool) -> list[_Hit]:
        """'Bow Attacks fire an additional Arrow' -> the site's 'Bow Attacks fire #
        additional Arrows' with the value 1 (the game words a count of one)."""
        hits: list[_Hit] = []
        words = base.split(" ")
        articles = {w for w in self.rules.count_words if w.isalpha()}
        for i, word in enumerate(words):
            if word.lower() not in articles:
                continue
            before = sum(w.count("#") for w in words[:i])
            for changed, _ in self._noun_variants(words, i + 1, plural_forms):
                changed = changed[:i] + ["#"] + changed[i + 1:]
                slots = ([_Slot(k) for k in range(before)] + [_Slot(-1, const=1)]
                         + [_Slot(k) for k in range(before, n)])
                hits += self._loose_hits(group, " ".join(changed), slots, item_class, values,
                                         negate, "count of one")
        return hits

    @staticmethod
    def _all_or_slots(hits: list[_Hit], template: str) -> list[_Hit]:
        """A hit whose value is every number of the line keeps 'all' (None), like level 1."""
        n = template.count("#")
        return [_Hit(h.id, h.text, h.negate,
                     None if h.value_slots == tuple(range(n)) and n else h.value_slots, h.rule,
                     h.const_value)
                for h in hits]


COUNT_WORDS = ("an", "a", "1", "#")
_STOP_WORDS = frozenset("in on to for with of from at by per and or the your this that when "
                        "while if is are has have was were will be".split())


def count_position(template: str, word: str) -> int | None:
    """Where the line's count before `word` is: the index of its '#', -1 for 'an' / 'a' (a
    count of one), None when the line has no count before that word."""
    if not word:
        return None
    words = template.strip().lstrip("+-").split(" ")
    for i in range(len(words) - 1):
        if words[i + 1].lower() == word.lower() and words[i].lower() in COUNT_WORDS:
            if words[i] == "#":
                return sum(w.count("#") for w in words[:i])
            return -1
    return None


def family_key(text: str, word: str, units: frozenset[str], verbs: Mapping[str, str],
               span: int = 3) -> str | None:
    """'Map contains # additional Strongboxes' and 'Map contains an additional Strongbox' ->
    'Map contains <N> additional Strongbox': the count word replaced, the noun after `word`
    (up to `span` words, up to a preposition or verb) made singular, a verb after it made to
    agree. Every other word stays, so scopes ('in Map', 'in your Maps') stay apart. None when
    the text has no count before `word`, or a unit after it ('# additional seconds')."""
    words = text.split(" ")
    for i in range(len(words) - 1):
        if words[i + 1].lower() != word.lower() or words[i].lower() not in COUNT_WORDS:
            continue
        j = i + 2
        if j < len(words) and words[j].lower() in units:
            return None
        out = words[:i] + ["<N>", word]
        taken = 0
        while j < len(words) and taken < span and words[j].isalpha() \
                and words[j].lower() not in _STOP_WORDS:
            forms = singular_forms(words[j])
            out.append(forms[0] if forms else words[j])
            j += 1
            taken += 1
        if j < len(words):
            out.append(verbs.get(words[j], words[j]))
            j += 1
        return " ".join(out + words[j:])
    return None


def plural_forms(word: str) -> list[str]:
    """Plural candidates ('Arrow' -> 'Arrows', 'Sentry' -> 'Sentries', 'Box' -> 'Boxes');
    only ever compared exactly with the site's texts."""
    if len(word) < 2 or not word.isalpha():
        return []
    if re.search(r"[^aeiou]y$", word):
        return [word[:-1] + "ies"]
    if re.search(r"(x|z|ch|sh|s)$", word):
        return [word + "es"]
    return [word + "s"]


def _replace_slot(text: str, slot: int, word: str) -> str | None:
    """Put `word` where the slot-th '#' is ('an' at the start of the line: 'An')."""
    count = -1
    for i, ch in enumerate(text):
        if ch == "#":
            count += 1
            if count == slot:
                if i + 1 < len(text) and text[i + 1] != " ":
                    return None   # '#%' is a percentage, not a count
                if i == 0 and word.isalpha():
                    word = word.capitalize()
                return text[:i] + word + text[i + 1:]
    return None
