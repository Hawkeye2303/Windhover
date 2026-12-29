r"""Our own regex data (CLAUDE.md section 4e, docs/regex.md "Own regex data"). No Qt, no network.

Builds the files the regex builders read (data/regex_own/:
Waystone.json, Tablet.json, Relic.json, Item.json, Basetypes.json), from RePoE-fork's PoE2
export (mods.min.json, mods_by_base.min.json, base_items.min.json; downloaded by
tools/build_regex_data.py into the git-ignored data_raw/repoe-poe2/, or by the app's "Update
regex data", ../regex_update.py), with our own shortest
unique regex for every mod. Written for this project; no poe.re code or data is used here.

- **What a mod is:** RePoE's mods per item class (mods_by_base), one per mod type (its tiers
  merged), with the lines the item shows (a waystone mod's property bonus lines are left out:
  data/regex_generate.json). Each number gets one roll range over all tiers.
- **The corpus:** everything a search box can meet (collisions.build_corpus: the trade site's
  stat texts and item names, property and header lines, the item copies) plus every line of
  every mod RePoE lists for the waystone, tablet, relic and item classes (all tiers, all
  categories, the bases' implicits), the base names and the header line with every affix
  name. Each line in both forms the game's search may see ("12(10-15)" and "12").
- **A mod's regex** matches its own line in both forms on every tier (a line without numbers
  also with " — Unscalable Value") and no corpus line that isn't the same mod's line
  (collisions.key). For a hybrid mod one of its lines is enough; a line another mod also has
  is used only when no other line works.
- **Candidates, shortest first** (by the length of what the builder searches with,
  ranges.range_tolerant): a piece of the line's text; "^piece" / "piece$" at the line's ends;
  a number pattern next to text ("\d+ ph", "o \d+ l", "^\d+% inc"); two pieces joined with
  ".*" ("^piece" or "^\+?\d" first and "piece$" last allowed). Ties: pieces, then anchors,
  numbers, joins, then alphabetical. The output depends only on the input files.
- **None unique** within `longest` characters: the candidate hitting the fewest other lines,
  with those lines listed ("remaining").
"""
import bisect
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .. import regex_data
from ..config.paths import DATA_DIR
from . import collisions as C
from . import value_place
from .ranges import range_tolerant

CONFIG_FILE = DATA_DIR / "regex_generate.json"
OUT_DIR = regex_data.DATA.shipped
"""Where tools/build_regex_data.py writes."""
GENERATOR_VERSION = 3
RAW_FILES = ("mods.min.json", "mods_by_base.min.json", "base_items.min.json")

NUMTOK = re.compile(r"\(([+-]?\d+(?:\.\d+)?)-([+-]?\d+(?:\.\d+)?)\)|(\d+(?:\.\d+)?)")
SAFE = re.compile(r"[a-z ,'%:\-]")
UNSCALABLE = " — Unscalable Value"
SIGN = {"": "", "+": r"\+", "-": "-"}
DIGIT_START = r"^\+?\d"
DIGIT_AT_START = re.compile(r"\+?\d")
RANK = {"piece": 0, "anchor": 1, "number": 2, "join": 3}
EVERY_CATEGORY = ("prefix", "suffix", "corrupted", "unique", "expedition_logbook")


# ---- lines and numbers ---------------------------------------------------------------------

def clean(text: str) -> str:
    """A RePoE text line as the item shows it: markup "[Tag|shown]" -> "shown"."""
    return C._markup(text).strip()


def template(line: str) -> str:
    """The line with every number and roll range as '#'."""
    return NUMTOK.sub("#", line)


def numbers(line: str) -> list[tuple[float, float]]:
    """(first, second) per number of the line; a fixed number has first == second."""
    out = []
    for m in NUMTOK.finditer(line):
        if m.group(3) is not None:
            out.append((float(m.group(3)), float(m.group(3))))
        else:
            out.append((float(m.group(1)), float(m.group(2))))
    return out


def _fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _num(value: float):
    return int(value) if float(value).is_integer() else value


def representative(tier_lines: list[str]) -> str:
    """The tier that describes a line: the one with the most numbers, the last of those
    ("# additional Rooms are revealed", not the first tier's "An additional Room ...")."""
    return max(reversed(tier_lines), key=lambda t: len(numbers(t)))


def same_text(tier_lines: list[str]) -> list[str]:
    """The tiers written like the representative one (numbers aside)."""
    shape = template(representative(tier_lines))
    return [t for t in tier_lines if template(t) == shape]


def merge_numbers(tier_lines: list[str]) -> list[tuple[float, float]]:
    """One (first, second) per number over the tiers of a line written alike: the widest
    range, in the order the item writes it ("(40-20)% less" keeps its reversed order)."""
    per = [numbers(t) for t in same_text(tier_lines)]
    count = min(len(p) for p in per)
    out = []
    for k in range(count):
        pairs = [p[k] for p in per]
        if all(a <= b for a, b in pairs):
            out.append((min(a for a, _ in pairs), max(b for _, b in pairs)))
        else:
            out.append((max(a for a, _ in pairs), min(b for _, b in pairs)))
    return out


def merged_line(tier_lines: list[str]) -> str:
    """The representative tier's line with every number replaced by its merged range
    ("(5-24)%")."""
    merged = iter(merge_numbers(tier_lines))

    def put(m):
        try:
            a, b = next(merged)
        except StopIteration:
            return m.group(0)
        return _fmt(a) if a == b else f"({_fmt(a)}-{_fmt(b)})"

    return NUMTOK.sub(put, representative(tier_lines))


def forms(line: str) -> list[str]:
    """The forms of an own line a regex must match: plain and ranged (collisions.render), and
    with " — Unscalable Value" when it has no number."""
    out = list(dict.fromkeys(C.render(line)[:2]))
    if not re.search(r"[#\d]", line):
        out.append(line + UNSCALABLE)
    return out


def line_keys(tier_lines: list[str]) -> set[str]:
    return {C.key(f) for t in tier_lines for f in forms(t)}


# ---- the raw data --------------------------------------------------------------------------

@dataclass
class Raw:
    mods: dict
    by_base: dict
    bases: dict
    checksums: dict

    @classmethod
    def load(cls, folder: Path) -> "Raw":
        files, checksums = {}, {}
        for name in RAW_FILES:
            data = (Path(folder) / name).read_bytes()
            checksums[name] = hashlib.sha256(data).hexdigest()
            files[name] = json.loads(data.decode("utf-8"))
        return cls(files["mods.min.json"], files["mods_by_base.min.json"],
                   files["base_items.min.json"], checksums)

    def text_lines(self, mod_id: str) -> list[str]:
        text = (self.mods.get(mod_id) or {}).get("text") or ""
        return [clean(line) for line in text.split("\n") if clean(line)]

    def groups(self, item_class: str, categories) -> list[tuple[str, str, list[str], list[str]]]:
        """(category, mod type, mod ids, base tag sets) of a class in the file's order; a
        type's ids over all its tag sets, lowest required level first."""
        found: dict[tuple[str, str], dict] = {}
        for tag_set, entry in self.by_base.get(item_class, {}).items():
            for category, types in entry.get("mods", {}).items():
                if category not in categories:
                    continue
                for mod_type, ids in types.items():
                    g = found.setdefault((category, mod_type), {"ids": {}, "sets": []})
                    for mod_id, level in ids.items():
                        g["ids"].setdefault(mod_id, level)
                    if tag_set not in g["sets"]:
                        g["sets"].append(tag_set)
        out = []
        for category in categories:
            for (cat, mod_type), g in found.items():
                if cat == category:
                    ids = sorted(g["ids"], key=lambda i: (g["ids"][i], i))
                    out.append((cat, mod_type, ids, g["sets"]))
        return out

    def base_names(self, item_class: str) -> list[str]:
        names: list[str] = []
        for entry in self.by_base.get(item_class, {}).values():
            for base in entry.get("bases", []):
                name = (self.bases.get(base) or {}).get("name")
                if name and name not in names:
                    names.append(name)
        return names

    def implicit_lines(self, item_class: str) -> list[str]:
        out: list[str] = []
        for entry in self.by_base.get(item_class, {}).values():
            for base in entry.get("bases", []):
                for mod_id in (self.bases.get(base) or {}).get("implicits", []):
                    out += self.text_lines(mod_id)
        return out


# ---- searching the corpus ------------------------------------------------------------------

class Index:
    """The corpus as one lower-case text, for fast "does this hit any other line?" checks."""

    def __init__(self, corpus: C.Corpus):
        corpus._freeze()
        self.lines = corpus.lines
        self.low = [line.lower() for line in corpus.lines]
        self.text = "\n" + "\n".join(self.low) + "\n"
        self.starts = [s + 1 for s in corpus.starts]
        self.ends = [s + len(line) for s, line in zip(self.starts, self.low)]
        self.by_key: dict[str, list[int]] = defaultdict(list)
        for i, k in enumerate(corpus.keys):
            self.by_key[k].append(i)
        self.digit_lines = [i for i, line in enumerate(self.low) if re.match(r"\+?\d", line)]
        self._hits: dict[tuple, list[int] | None] = {}

    def own(self, own_keys) -> frozenset[int]:
        return frozenset(i for k in own_keys for i in self.by_key.get(k, ()))

    def _line_at(self, pos: int) -> int:
        return bisect.bisect_right(self.starts, pos) - 1

    def plain_other(self, needle: str, shift: int, own: frozenset[int]) -> bool:
        """Does `needle` occur in a line that isn't own? shift: where the line's text starts
        within the needle (1 for "\n" + piece)."""
        pos = 0
        while True:
            i = self.text.find(needle, pos)
            if i < 0:
                return False
            line = self._line_at(i + shift)
            if line not in own:
                return True
            pos = self.ends[line]

    def regex_other(self, regex: str, own: frozenset[int]) -> bool:
        pattern = re.compile(regex.replace("[^ ]", "[^ \n]"), re.M)
        for m in pattern.finditer(self.text):
            if self._line_at(m.start()) not in own:
                return True
        return False

    def hits(self, kind: str, text: str, cap: int) -> list[int] | None:
        """Lines a join's part occurs in (own ones too); None when more than cap."""
        cache_key = (kind, text)
        if cache_key in self._hits:
            return self._hits[cache_key]
        if kind == "digit":
            found: list[int] | None = list(self.digit_lines)
        else:
            needle, shift = {"piece": (text, 0), "start": ("\n" + text, 1),
                             "end": (text + "\n", 0)}[kind]
            found, pos = [], 0
            while True:
                i = self.text.find(needle, pos)
                if i < 0:
                    break
                line = self._line_at(i + shift)
                found.append(line)
                if len(found) > cap:
                    found = None
                    break
                pos = self.ends[line]
        self._hits[cache_key] = found
        return found

    def other_lines(self, regex: str, own: frozenset[int]) -> list[int]:
        pattern = re.compile(regex, re.I)
        return [i for i, line in enumerate(self.lines) if i not in own and pattern.search(line)]


# ---- candidates ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Candidate:
    raw: str             # as stored ("\d+" for a number)
    search: str          # what the builder searches with (range_tolerant)
    family: str
    line: int            # which of the mod's lines it is for
    first: bool          # covers the line's first number (no minimum value there)
    check: tuple         # ("plain", needle, shift) or ("regex",)


def segments(line: str) -> list[str]:
    """The lower-case text between the numbers of a line."""
    return template(line).lower().split("#")


def _pieces(seg: str, longest: int):
    """(start, end, piece) of every substring made of safe characters, not only spaces."""
    for a in range(len(seg)):
        for b in range(a + 1, min(len(seg), a + longest) + 1):
            if not SAFE.fullmatch(seg[b - 1]):
                break
            piece = seg[a:b]
            if piece.strip():
                yield a, b, piece


def single_candidates(line: str, index: int, longest: int) -> list[Candidate]:
    """Pieces, anchored pieces and number patterns of one own line."""
    segs = segments(line)
    last = len(segs) - 1
    out: list[Candidate] = []

    def add(raw: str, family: str, first: bool, check: tuple):
        search = range_tolerant(raw)
        if len(search) <= longest:
            out.append(Candidate(raw, search, family, index, first, check))

    for i, seg in enumerate(segs):
        for a, b, p in _pieces(seg, longest):
            add(p, "piece", False, ("plain", p, 0))
            if i == 0 and a == 0:
                add("^" + p, "anchor", False, ("plain", "\n" + p, 1))
            if i == last and b == len(seg):
                add(p + "$", "anchor", False, ("plain", p + "\n", 0))
            if i >= 1 and a == 0:
                add(r"\d+" + p, "number", i == 1, ("regex",))
                if i == 1 and segs[0] in SIGN:
                    add("^" + SIGN[segs[0]] + r"\d+" + p, "number", True, ("regex",))
        if i >= 1:
            prev = segs[i - 1]
            tails = [prev[a:] for a, b, _ in _pieces(prev, longest) if b == len(prev)]
            heads = [""] + [seg[:b] for a, b, _ in _pieces(seg, longest) if a == 0]
            for q in tails:
                for p in heads:
                    if len(q) + len(p) + 3 <= longest:
                        add(q + r"\d+" + p, "number", i == 1, ("regex",))
    return out


@dataclass(frozen=True)
class Part:
    kind: str            # piece / start ("^p") / end ("p$") / digit ("^\+?\d")
    text: str
    regex: str
    begin: tuple         # (segment, offset) where it starts on the line
    finish: tuple        # where it ends


def join_parts(line: str, longest: int) -> tuple[list[Part], list[Part]]:
    segs = segments(line)
    last = len(segs) - 1
    firsts: list[Part] = []
    seconds: list[Part] = []
    if segs[0] in SIGN and len(segs) > 1:
        firsts.append(Part("digit", "", DIGIT_START, (0, 0), (1, 0)))
    for i, seg in enumerate(segs):
        for a, b, p in _pieces(seg, longest):
            part = Part("piece", p, p, (i, a), (i, b))
            firsts.append(part)
            seconds.append(part)
            if i == 0 and a == 0:
                firsts.append(Part("start", p, "^" + p, (i, a), (i, b)))
            if i == last and b == len(seg):
                seconds.append(Part("end", p, p + "$", (i, a), (i, b)))
    return firsts, seconds


def _end_of(line: str, part: "Part", start: int) -> int:
    """Where the earliest match of a join's part at or after `start` ends, -1 if none."""
    if part.kind == "digit":
        if start:
            return -1
        m = DIGIT_AT_START.match(line)
        return m.end() if m else -1
    if part.kind == "start":
        return len(part.text) if start == 0 and line.startswith(part.text) else -1
    if part.kind == "end":
        return len(line) if (line.endswith(part.text)
                             and len(line) - len(part.text) >= start) else -1
    i = line.find(part.text, start)
    return i + len(part.text) if i >= 0 else -1


def _in_order(line: str, *parts: "Part") -> bool:
    """Does the (lower-case) line match the parts joined with ".*"? Without a regex, for
    speed: the earliest end of each part is where the next may start."""
    end = 0
    for part in parts:
        end = _end_of(line, part, end)
        if end < 0:
            return False
    return True


# ---- finding a mod's regex -----------------------------------------------------------------

@dataclass
class Found:
    raw: str
    search: str
    line: int
    remaining: list[str] = field(default_factory=list)


SHORT_JOIN = 6
"""A join this short of two common pieces is checked against the whole corpus."""
MIDDLE_LONGEST = 10
"""The middle piece of a three-part join is at most this long."""


class Finder:
    def __init__(self, corpus: C.Corpus, longest: int = 40, cap: int = 500):
        self.index = Index(corpus)
        self.longest = longest
        self.cap = cap
        self._cache: dict[tuple, Found] = {}

    @staticmethod
    def _fits(regex: str, own_forms: list[str]) -> bool:
        pattern = re.compile(regex, re.I)
        return all(pattern.search(f) for f in own_forms)

    def _unique(self, c: Candidate, own: frozenset[int]) -> bool:
        if c.check[0] == "plain":
            return not self.index.plain_other(c.check[1], c.check[2], own)
        return not self.index.regex_other(c.search, own)

    def find(self, lines: list[list[str]], allowed: list[int], keep_first_free: bool = False
             ) -> Found:
        """lines[i]: the tier texts of the mod's visible line i; allowed: the lines a regex may
        be made for. keep_first_free: among equally short ones, prefer a regex that leaves the
        first number free (tablets and relics put a minimum value there)."""
        cache_key = (tuple(tuple(t) for t in lines), tuple(allowed), keep_first_free)
        if cache_key in self._cache:
            return self._cache[cache_key]
        own_forms = {i: [f for t in lines[i] for f in forms(t)] for i in allowed}
        own = {i: self.index.own(line_keys(lines[i])) for i in allowed}
        merged = {i: merged_line(lines[i]) for i in allowed}
        best = self._search(merged, own_forms, own, allowed, keep_first_free)
        if best is not None:
            found = Found(best.raw, best.search, best.line)
        else:
            # none is unique: the fewest other lines, then the shortest regex hitting only those
            regex, i, hit = self._partial(merged, own_forms, own, allowed)
            if not regex:
                text = re.escape(merged[allowed[0]].lower())
                found = Found(text, text, allowed[0], ["(no usable regex)"])
            else:
                found = Found(regex, regex, i, sorted(self.index.lines[j] for j in hit))
            if hit and regex:
                wider = {i: own[i] | frozenset(hit)}
                shorter = self._search(merged, own_forms, wider, [i], keep_first_free)
                if shorter is not None and len(shorter.search) < len(regex):
                    left = self.index.other_lines(shorter.search, own[i])
                    found = Found(shorter.raw, shorter.search, i,
                                  sorted(self.index.lines[j] for j in left))
        self._cache[cache_key] = found
        return found

    def _search(self, merged, own_forms, own, allowed, keep_first_free) -> Candidate | None:
        def order(c: Candidate):
            return (len(c.search), 1 if (keep_first_free and c.first) else 0,
                    RANK[c.family], c.search, c.line)

        singles = sorted((c for i in allowed for c in single_candidates(merged[i], i, self.longest)),
                         key=order)
        best: Candidate | None = None
        seen = set()
        for c in singles:
            if (c.search, c.line) in seen:
                continue
            seen.add((c.search, c.line))
            if self._fits(c.search, own_forms[c.line]) and self._unique(c, own[c.line]):
                best = c
                break
        limit = len(best.search) if best is not None else self.longest + 1
        joined = self._join(merged, own_forms, own, allowed, limit, keep_first_free)
        if joined is not None and (best is None or order(joined) < order(best)):
            best = joined
        return best

    def _join(self, merged, own_forms, own, allowed, limit, keep_first_free) -> Candidate | None:
        """The shortest unique "a.*b" or "^a.*b.*c" shorter than `limit`."""
        options = []
        for i in allowed:
            firsts, seconds = join_parts(merged[i], self.longest)
            by_len: dict[int, list[Part]] = defaultdict(list)
            for y in seconds:
                by_len[len(y.regex)].append(y)
            middles: dict[int, list[Part]] = defaultdict(list)
            for y in seconds:
                if y.kind == "piece" and len(y.text) <= MIDDLE_LONGEST:
                    middles[len(y.text)].append(y)
            anchors = [x for x in firsts if x.kind in ("digit", "start")]
            options.append((i, firsts, by_len, middles, anchors, {}))
        for total in range(4, limit):
            found: list[Candidate] = []
            for i, firsts, by_len, middles, anchors, pools in options:
                for x in firsts:
                    rest = total - 2 - len(x.regex)
                    if rest < 1:
                        continue
                    for y in by_len.get(rest, ()):
                        if y.begin < x.finish:
                            continue
                        c = self._try_join((x, y), i, own_forms[i], own[i])
                        if c is not None:
                            found.append(c)
                if total < 7:
                    continue
                for x in anchors:
                    for ly in range(1, total - 4 - len(x.regex)):
                        lz = total - 4 - len(x.regex) - ly
                        if lz < 1:
                            continue
                        for y in middles.get(ly, ()):
                            if y.begin < x.finish:
                                continue
                            pool = self._pool(x, y, own[i], pools)
                            if pool is not None and not pool:
                                continue      # x.*y alone is unique (or doesn't fit)
                            for z in by_len.get(lz, ()):
                                if z.begin < y.finish:
                                    continue
                                c = self._try_three(x, y, z, pool, i, own_forms[i], own[i])
                                if c is not None:
                                    found.append(c)
            if found:
                return min(found, key=lambda c: (1 if (keep_first_free and c.first) else 0,
                                                 c.search, c.line))
        return None

    def _pool(self, x: Part, y: Part, own, pools: dict):
        """The other lines that match x.*y (None: too many to list)."""
        key = (x, y)
        if key not in pools:
            hx = self.index.hits(x.kind, x.text, self.cap) if x.kind != "digit" else None
            hy = self.index.hits(y.kind, y.text, self.cap)
            lists = [h for h in (hx, hy) if h is not None]
            if not lists:
                pools[key] = None
            else:
                base = min(lists, key=len)
                low = self.index.low
                pools[key] = [j for j in base if j not in own and _in_order(low[j], x, y)]
        return pools[key]

    def _try_join(self, parts: tuple, line: int, own_forms, own) -> Candidate | None:
        """x.*y when no other line has x and then y (checked on the lines that have both, a
        complete list: a part's lines are all of them, or it is too common and the other
        part's are used), and it matches the own forms."""
        x, y = parts
        regex = f"{x.regex}.*{y.regex}"
        hx = self.index.hits(x.kind, x.text, self.cap)
        hy = self.index.hits(y.kind, y.text, self.cap)
        if hx is None and hy is None:
            if len(regex) > SHORT_JOIN or not all(_in_order(f.lower(), x, y) for f in own_forms):
                return None
            if self.index.regex_other(regex, own):
                return None
        else:
            if hx is not None and hy is not None:
                pool = set(hx).intersection(hy) if len(hx) < len(hy) else set(hy).intersection(hx)
            else:
                pool = hx if hx is not None else hy
            low = self.index.low
            for j in pool:
                if j not in own and _in_order(low[j], x, y):
                    return None
            if not all(_in_order(f.lower(), x, y) for f in own_forms):
                return None
        first = x.kind == "digit" or (x.finish[0] == 0 and y.begin[0] >= 1)
        return Candidate(regex, regex, "join", line, first, ("regex",))

    def _try_three(self, x: Part, y: Part, z: Part, pool, line: int, own_forms, own
                   ) -> Candidate | None:
        """^x.*y.*z: checked on the other lines matching x.*y (pool) or, when those are too
        many to list, on the lines that have z."""
        low = self.index.low
        if pool is None:
            pool = self.index.hits(z.kind, z.text, self.cap)
            if pool is None:
                return None
            pool = [j for j in pool if j not in own]
        for j in pool:
            if _in_order(low[j], x, y, z):
                return None
        if not all(_in_order(f.lower(), x, y, z) for f in own_forms):
            return None
        regex = f"{x.regex}.*{y.regex}.*{z.regex}"
        first = x.kind == "digit" or (x.finish[0] == 0 and z.begin[0] >= 1)
        return Candidate(regex, regex, "join", line, first, ("regex",))

    def _partial(self, merged, own_forms, own, allowed) -> tuple[str, int, list[int]]:
        """No unique regex: (regex, line, other lines it hits) with the fewest other lines,
        from the longest pieces of the line."""
        options: list[tuple[int, int, str, int]] = []
        for i in allowed:
            segs = segments(merged[i])
            safe = [bool(s) and all(SAFE.fullmatch(ch) for ch in s) for s in segs]
            cands = {s for s, ok in zip(segs, safe) if ok and s.strip()}
            if safe[0]:
                cands.add("^" + segs[0])
            if safe[-1]:
                cands.add(segs[-1] + "$")
                if safe[0] and len(segs) > 1:
                    cands.add("^" + segs[0] + ".*" + segs[-1] + "$")
                if segs[0] in SIGN and len(segs) > 1:
                    cands.add(DIGIT_START + ".*" + segs[-1] + "$")
            for regex in sorted(cands):
                if self._fits(regex, own_forms[i]):
                    hit = self.index.other_lines(regex, own[i])
                    options.append((len(hit), len(regex), regex, i))
        if not options:
            return "", allowed[0], []
        _, _, regex, i = min(options)
        return regex, i, self.index.other_lines(regex, own[i])


# ---- the mods of each tab ------------------------------------------------------------------

@dataclass
class Mod:
    category: str
    mod_type: str
    ids: list[str]
    name: str                    # the affix name of its first tier
    generation: str              # prefix / suffix / corrupted / unique / ...
    lines: list[list[str]]       # visible line i -> its text per tier (lowest tier first)
    tags: list[str] = field(default_factory=list)
    tiers: list[tuple[str, str]] = field(default_factory=list)   # (tier text, affix name)
    sets: list[str] = field(default_factory=list)                # base tag sets it rolls on


def _visible(lines: list[str], hidden: list[re.Pattern]) -> list[str]:
    return [line for line in lines
            if not any(h.search(template(line).replace("#%", "#")) for h in hidden)]


NUMBER_WORDS = re.compile(r"\b(?:an?|is|are)\b")


def shape(line: str) -> str:
    """A line's wording without its numbers, so that the tiers of one mod written a little
    differently ("An additional Room is revealed", "# additional Rooms are revealed") have
    the same shape and different mods sharing a mod type ("Upgrades Radius to Large",
    "... to Medium") don't. " — Unscalable Value" is left out, as collisions.key does."""
    line = line.replace(UNSCALABLE, "")   # v0.79.2: the note isn't wording
    words = NUMBER_WORDS.sub(" ", template(line).lower().replace("#", " "))
    return " ".join(_singular(w) for w in words.split())


def _singular(word: str) -> str:
    if word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    return word[:-1] if word.endswith("s") else word


def _split_by_shape(per_tier: list) -> list[list]:
    """The tiers of one mod type, split into mods that read differently (in order)."""
    groups: dict[tuple, list] = {}
    for mod_id, lines in per_tier:
        groups.setdefault(tuple(shape(line) for line in lines), []).append((mod_id, lines))
    return list(groups.values())


def collect(raw: Raw, item_class: str, categories, hidden=()) -> list[Mod]:
    """The mods of a class, one per mod type and wording (its tiers merged), with their
    visible lines. A line RePoE couldn't render ("Sacrifice up to [] to ...") is left out."""
    hidden = [re.compile(p) for p in hidden]
    out: list[Mod] = []
    for category, mod_type, ids, sets in raw.groups(item_class, categories):
        per_tier = []
        for mod_id in ids:
            lines = _visible(raw.text_lines(mod_id), hidden)
            if lines and not any("[]" in line for line in lines):
                per_tier.append((mod_id, lines))
        for group in _split_by_shape(per_tier):
            out.extend(_mod(raw, category, mod_type, group, sets))
    return out


def _mod(raw: Raw, category, mod_type, per_tier, sets) -> list[Mod]:
    """One mod from tiers that read alike (those with another line count left out)."""
    count = len(per_tier[0][1])
    per_tier = [(i, l) for i, l in per_tier if len(l) == count]
    lines = [[l[k] for _, l in per_tier] for k in range(count)]
    first = raw.mods[per_tier[0][0]]
    tags: list[str] = []
    for mod_id, _ in per_tier:
        for w in raw.mods[mod_id].get("spawn_weights", []):
            if w.get("weight", 0) > 0 and w["tag"] not in tags:
                tags.append(w["tag"])
    tiers = [("|".join(l), raw.mods[i].get("name", "") or "") for i, l in per_tier]
    return [Mod(category, mod_type, [i for i, _ in per_tier], first.get("name", "") or "",
                first.get("generation_type", ""), lines, tags, tiers, list(sets))]


def desc_of(mod: Mod) -> str:
    """The "desc": the text with '#' for every number, a hybrid's lines joined by '|'."""
    return "|".join(template(representative(lines)) for lines in mod.lines)


# ---- building everything -------------------------------------------------------------------

def load_config(path: Path = CONFIG_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def merge_classes(raw: Raw, config: dict) -> None:
    """config item.class_merge (v0.79.6): classes RePoE-fork's export splits but the game and
    the trade site name as one (1.0.0.2.8: Tower Shields, Targes and Crest Shields are
    "Shields" in an item copy and one "Shield" category on the site; Find upgrades and the
    Build page look the pool up by that name). Their base tag sets go under the one name."""
    for target, sources in config.get("item", {}).get("class_merge", {}).items():
        if target.startswith("_"):
            continue
        merged = dict(raw.by_base.get(target, {}))
        for source in sources:
            for tag_set, entry in raw.by_base.pop(source, {}).items():
                key = tag_set if tag_set not in merged else f"{source}|{tag_set}"
                merged[key] = entry
        if merged:
            raw.by_base[target] = merged


def item_classes(raw: Raw, config: dict) -> list[str]:
    cats = set(config["item"]["categories"])
    skip = set(config["item"]["not_item_classes"])
    return [name for name, entries in raw.by_base.items()
            if name and name not in skip
            and any(cat in cats and types for e in entries.values()
                    for cat, types in e.get("mods", {}).items())]


@dataclass
class Built:
    files: dict                       # file name -> JSON-ready data
    lines: list[str]                  # every RePoE line added to the corpus
    names: list[str]                  # every base and affix name added
    partial: list[dict]
    counts: dict


def all_lines(raw: Raw, config: dict, classes: list[str]) -> tuple[list[str], list[str]]:
    """(every visible line of every mod of the four tabs' classes, every base and affix
    name)."""
    hidden = config["waystone"]["hidden_lines"]["patterns"]
    lines: list[str] = []
    names: list[str] = []
    kinds = [(config["waystone"]["class"], hidden), (config["tablet"]["class"], ()),
             (config["relic"]["class"], ())] + [(c, ()) for c in classes]
    for item_class, hide in kinds:
        for mod in collect(raw, item_class, EVERY_CATEGORY, hide):
            for tier_lines in mod.lines:
                lines += tier_lines
                lines.append(merged_line(tier_lines))
            names += [name for _, name in mod.tiers if name]
        lines += raw.implicit_lines(item_class)
        names += raw.base_names(item_class)
    return list(dict.fromkeys(lines)), sorted(set(names))


def add_lines(corpus: C.Corpus, lines, names, rules: dict) -> None:
    """Add RePoE's lines and names to a corpus (also used by the tests)."""
    for line in lines:
        corpus.add_mod(line, "RePoE mod")
    for name in names:
        corpus.add(name, "RePoE name")
    for header in rules.get("header_lines", []):
        if "NAME" in header:
            for name in names:
                corpus.add_template(header.replace("NAME", name).replace(" — TAGS", ""),
                                    "header")


def _others(mods: list[Mod]) -> dict[int, set[str]]:
    """Per hybrid mod: the line keys another mod of the same tab also has (avoided)."""
    owner: dict[str, set[int]] = defaultdict(set)
    for m in mods:
        for tier in m.lines:
            for k in line_keys(tier):
                owner[k].add(id(m))
    out = {}
    for m in mods:
        mine = {k for tier in m.lines for k in line_keys(tier)}
        out[id(m)] = {k for k in mine if owner[k] - {id(m)}} if len(m.lines) > 1 else set()
    return out


def _tablet_tags(mod: Mod, every_set: set, tc: dict) -> list[str]:
    if set(mod.sets) == every_set:
        return ["default"]
    tags: list[str] = []
    for s in mod.sets:
        kind = s.split(",")[0].removeprefix(tc["type_prefix"])
        tag = tc["type_tags"].get(kind, kind)
        if tag not in tags:
            tags.append(tag)
    return tags


def _merge_same_text(mods: list[Mod], by) -> list[Mod]:
    """Mods with the same text (and category) become one, their tiers together."""
    merged: dict[tuple, Mod] = {}
    for mod in mods:
        k = by(mod)
        if k in merged:
            target = merged[k]
            target.tiers = target.tiers + mod.tiers
            for i, tier in enumerate(mod.lines):
                target.lines[i] = target.lines[i] + tier
        else:
            merged[k] = mod
    return list(merged.values())


# One Finder per worker process (tools/build_regex_data.py --workers).
_WORKER: dict = {}


def _worker_start(sources: dict, longest: int, cap: int) -> None:
    corpus = C.Corpus()
    corpus._sources = sources
    _WORKER["finder"] = Finder(corpus, longest, cap)


def _worker_find(job: tuple) -> Found:
    lines, allowed, keep_first_free = job
    return _WORKER["finder"].find([list(t) for t in lines], list(allowed), keep_first_free)


def solve(jobs: list[tuple], corpus: C.Corpus, longest: int, cap: int, workers: int = 1,
          log=lambda text: None, progress=lambda done, total: None) -> list[Found]:
    """A Found per job (lines, allowed, keep_first_free), in the jobs' order. Each job only
    depends on its own lines and the corpus, so several processes give the same result.
    progress(done, total) after each."""
    if workers <= 1 or len(jobs) < 50:
        finder = Finder(corpus, longest, cap)
        out = []
        for n, job in enumerate(jobs, 1):
            out.append(finder.find([list(t) for t in job[0]], list(job[1]), job[2]))
            progress(n, len(jobs))
            if n % 200 == 0:
                log(f"  {n} of {len(jobs)}")
        return out
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(workers, initializer=_worker_start,
                             initargs=(dict(corpus._sources), longest, cap)) as pool:
        out = []
        for n, found in enumerate(pool.map(_worker_find, jobs, chunksize=4), 1):
            out.append(found)
            progress(n, len(jobs))
            if n % 200 == 0:
                log(f"  {n} of {len(jobs)}")
        return out


def build(raw: Raw, config: dict, base_corpus: C.Corpus, rules: dict | None = None,
          log=lambda text: None, workers: int = 1,
          progress=lambda done, total: None) -> Built:
    """Everything data/regex_own/ holds. base_corpus: collisions.build_corpus of the trade
    texts, names, check rules and item copies (without any builder's data); it is extended."""
    rules = C.load_check_rules() if rules is None else rules
    merge_classes(raw, config)
    classes = item_classes(raw, config)
    lines, names = all_lines(raw, config, classes)
    corpus = base_corpus
    add_lines(corpus, lines, names, rules)
    log(f"Corpus: {len(corpus)} lines ({len(lines)} RePoE mod lines, {len(names)} names)")
    search = config.get("search", {})
    longest, cap = int(search.get("longest", 40)), int(search.get("hit_cap", 500))

    # The mods of every tab
    wc, tc, rc, ic = config["waystone"], config["tablet"], config["relic"], config["item"]
    waystone_mods = sorted(collect(raw, wc["class"], wc["categories"],
                                   wc["hidden_lines"]["patterns"]),
                           key=lambda m: (m.generation, m.mod_type))
    tablet_mods = sorted(collect(raw, tc["class"], tc["categories"]),
                         key=lambda m: (m.generation, m.mod_type))
    relic_mods = sorted(_merge_same_text(collect(raw, rc["class"], rc["categories"]),
                                         lambda m: (m.generation, desc_of(m))),
                        key=lambda m: (m.generation, desc_of(m)))
    class_mods = {cls: _merge_same_text(collect(raw, cls, ic["categories"]),
                                        lambda m: (m.category, desc_of(m)))
                  for cls in classes}
    tabs = {"waystone": (waystone_mods, False), "tablet": (tablet_mods, True),
            "relic": (relic_mods, True),
            "item": ([m for cls in classes for m in class_mods[cls]], False)}

    # One job per distinct (lines, allowed lines, value rule)
    job_of: dict[int, tuple] = {}
    jobs: dict[tuple, int] = {}
    for builder, (mods, keep_first_free) in tabs.items():
        avoid_by = _others(mods)
        for mod in mods:
            avoid = avoid_by.get(id(mod), set())
            allowed = [i for i, tier in enumerate(mod.lines) if not (line_keys(tier) & avoid)]
            job = (tuple(tuple(t) for t in mod.lines),
                   tuple(allowed or range(len(mod.lines))), keep_first_free)
            jobs.setdefault(job, len(jobs))
            job_of[id(mod)] = job
    log(f"Finding {len(jobs)} regexes ({workers} process{'es' if workers > 1 else ''})")
    results = solve(list(jobs), corpus, longest, cap, workers, log, progress)
    partial: dict[tuple, dict] = {}

    def found_for(builder: str, mod: Mod) -> Found:
        found = results[jobs[job_of[id(mod)]]]
        if found.remaining:
            partial[(builder, desc_of(mod), found.search)] = {
                "builder": builder, "text": desc_of(mod), "regex": found.search,
                "remaining": found.remaining}
        return found

    def extra(found: Found) -> dict:
        return {"remaining": found.remaining} if found.remaining else {}

    tokens = []
    for n, mod in enumerate(waystone_mods, 1):
        found = found_for("waystone", mod)
        tokens.append({"id": n, "regex": found.raw,
                       "rawText": "|".join(merged_line(t) for t in mod.lines),
                       "options": {"name": mod.name, "prefix": mod.generation == "prefix",
                                   "tags": mod.tags},
                       "type": mod.mod_type, **extra(found)})
    waystone = {"tokens": tokens}

    every_set = {s for m in tablet_mods for s in m.sets}
    tokens = []
    for n, mod in enumerate(tablet_mods, 1):
        found = found_for("tablet", mod)
        tokens.append({"id": n, "regex": found.raw,
                       "rawText": "\n".join(merged_line(t) for t in mod.lines),
                       "options": {"prefix": mod.generation == "prefix",
                                   "tags": _tablet_tags(mod, every_set, tc)},
                       "type": mod.mod_type, **extra(found)})
    tablet = {"tokens": tokens}

    relic = []
    for mod in relic_mods:
        found = found_for("relic", mod)
        ranges = [[_num(a), _num(b)] for line in mod.lines for a, b in merge_numbers(line)]
        relic.append({"name": desc_of(mod), "regex": found.raw, "values": [], "ranges": ranges,
                      "affix": mod.generation.upper(), **extra(found)})

    item, basetypes = [], []
    for cls in classes:
        groups = []
        for category in ic["categories"]:
            modifiers = [_item_modifier(raw, m, found_for("item", m))
                         for m in class_mods[cls] if m.category == category]
            if modifiers:
                groups.append({"category": category, "modifiers": modifiers})
        item.append({"basetype": cls, "categoryRegex": groups})
        basetypes.append({"name": cls, "items": raw.base_names(cls)})
    item_mods = sum(len(g["modifiers"]) for c in item for g in c["categoryRegex"])
    log(f"Waystones {len(waystone_mods)}, tablets {len(tablet_mods)}, relics {len(relic)}, "
        f"items {len(item)} classes with {item_mods} mods; {len(partial)} not fully unique")

    counts = {"waystone": len(waystone_mods), "tablet": len(tablet_mods), "relic": len(relic),
              "item_classes": len(item), "item_mods": item_mods, "regexes": len(jobs),
              "corpus_lines": len(corpus), "repoe_lines": len(lines), "names": len(names),
              "partial": len(partial)}
    files = {"Waystone.json": waystone, "Tablet.json": tablet, "Relic.json": relic,
             "Item.json": item, "Basetypes.json": basetypes}
    return Built(files, sorted(lines), names, [partial[k] for k in sorted(partial)], counts)


def _item_modifier(raw: Raw, mod: Mod, found: Found) -> dict:
    desc = desc_of(mod)
    count = desc.count("#")
    ranges = [r for line in mod.lines for r in merge_numbers(line)]
    stat_ids = [s.get("id", "") for s in raw.mods[mod.ids[0]].get("stats", [])]
    has_range = []
    for line in mod.lines:
        per = [numbers(t) for t in same_text(line)]
        for k in range(min(len(p) for p in per)):
            has_range.append(any(p[k][0] != p[k][1] for p in per) or len({p[k] for p in per}) > 1)
    stats = []
    for k, (a, b) in enumerate(ranges):
        stats.append({"id": stat_ids[k] if len(stat_ids) == count else "",
                      "min": _num(min(a, b)), "max": _num(max(a, b)), "numberIndex": k,
                      "hasRange": has_range[k] if k < len(has_range) else False})
    before, on, after, inside = number_places(desc, found)
    named = mod.category in ("prefix", "suffix")
    out = {"desc": desc, "regex": found.raw, "before": before, "on": on, "after": after,
           "affixtype": "SUFFIX" if mod.generation == "suffix" else "PREFIX", "stats": stats,
           "affixes": [{"name": text, "desc": name if named else ""} for text, name in mod.tiers]}
    if inside:
        out["inside"] = inside
    if found.remaining:
        out["remaining"] = found.remaining
    return out


def number_places(desc: str, found: Found
                  ) -> tuple[list[int], list[int], list[int], list[int]]:
    r"""Where each number of the desc is relative to the regex on its line: before it, on it
    (matched by a "\d+" a minimum value can replace), after it, or inside a joined regex
    ("a.*b" or "^\+?\d.*b", value_place.py). Numbers on a hybrid's other line get no place
    (no minimum value there: the game searches line by line)."""
    lines = desc.split("|")
    offset = sum(line.count("#") for line in lines[:found.line])
    line = lines[found.line]
    zeroed = line.replace("#", "0")
    positions = [i for i, ch in enumerate(line) if ch == "#"]
    m = re.search(found.raw.replace(r"\d+", r"(\d+)"), zeroed, re.I)
    before, on, after, inside = [], [], [], []
    if m is None:
        return before, on, after, inside
    on_spans = [m.span(g) for g in range(1, (m.lastindex or 0) + 1)]
    for k, pos in enumerate(positions):
        if pos < m.start():
            before.append(offset + k)
        elif pos >= m.end():
            after.append(offset + k)
        elif any(s <= pos < e for s, e in on_spans):
            on.append(offset + k)
        elif value_place.inside(line, found.raw, k):
            inside.append(offset + k)
    return before, on, after, inside


def dumps(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def outputs(built: Built, source: dict) -> dict[str, str]:
    """File name -> text (deterministic: same input, same text)."""
    out = {name: dumps(data) for name, data in built.files.items()}
    out["lines.json"] = json.dumps({
        "_comment": "Every mod line and name RePoE lists for the waystone, tablet, relic and "
                    "item classes (all tiers, implicits, bases, affix names): what our regexes "
                    "are unique against besides collisions.build_corpus. Written by "
                    "tools/build_regex_data.py; read by tests/test_regex_own.py.",
        "lines": built.lines, "names": built.names}, ensure_ascii=False, indent=0) + "\n"
    src = dict(source)
    src.update({"generator_version": GENERATOR_VERSION, "counts": built.counts,
                "partial": built.partial})
    out["source.json"] = dumps(src)
    return out
