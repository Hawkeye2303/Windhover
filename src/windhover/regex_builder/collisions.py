r"""Collision check for the regex builders' mod regexes (CLAUDE.md section 4e). No Qt, no network.

A mod regex may be unique among one kind of mod only (the waystone mods,
the tablet mods, the relic mods, one item class's mods). A search box sees more: every line of
every item in the tab. This module collects that text (the corpus) and finds where a regex
also hits a line that isn't its own mod's line, and the shortest lengthening of the regex that
no longer does:

- the corpus: the trade site's stat texts (every mod wording the game has; pseudo stats left
  out, they never appear on items), base type and unique names, the mod texts of all four
  builders, property and header lines (data/regex_check.json, including the advanced copy's
  "{ Prefix Modifier … }" lines with every affix name) and the item samples;
- every line in two forms: as an advanced copy shows it ("12(10-15)%"), which is what the
  game's search sees (verified in game 2026-12-06), and plain ("12%"), what a number without a
  roll range looks like; a hit in either form counts;
- a regex is checked as the builders search with it: made to cross roll ranges
  ("\d+ ph" -> "\d\)? ph", ranges.py); a fix must match the mod's own line in the ranged
  form and in the plain form;
- a line counts as the mod's own when it is the same text with any numbers (`key`): another
  item's "+# to maximum Life" is the same mod, not a collision;
- a fix only adds letters, spaces and simple punctuation of the mod's own line next to the
  regex or joined to it with ".*", or a "^" / "$" at the line's start or end; the regex
  itself stays whole inside the fix (`find_fix`).

Used by the generator of our own regex data (generator.py, tools/build_regex_data.py), which
makes every regex unique from the start, and by tests/test_regex_own.py, which checks the
committed data against this corpus. The kinds' data are the regex builder's catalogues
(regex_engine/<kind>.load()).
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from ..config.paths import DATA_DIR
from .ranges import range_tolerant

CHECK_FILE = DATA_DIR / "regex_check.json"

RANGE = re.compile(r"\(([+-]?\d+(?:\.\d+)?)-([+-]?\d+(?:\.\d+)?)\)")
MARKUP = re.compile(r"\[([^\]|]+)\|([^\]]+)\]|\[([^\]|]+)\]")
NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")
# Characters a fix may add: no digits, no '#', nothing a regex reads specially.
SAFE_CHARS = re.compile(r"[A-Za-z ,'%:\-]")
LINE_NOTES = ("", " — Unscalable Value")
TRADE_NOTE = re.compile(r"\s*\((?![+-]?\d)[A-Za-z ]+\)$")


def _markup(line: str) -> str:
    return MARKUP.sub(lambda m: m.group(2) or m.group(3) or "", line)


def key(line: str) -> str:
    """The text of a line with any numbers, for "is this the same mod?": lower case, roll
    ranges dropped, numbers as '#', reduced/less as increased/more, plural 's' dropped,
    end annotations ("(Local)", "(rune)", "— Unscalable Value") dropped."""
    line = _markup(line).lower().replace(" — unscalable value", "")
    line = RANGE.sub("", line)
    line = re.sub(r"\s*\((local|rune|implicit|enchant|augmented|crafted|fractured|desecrated)\)$",
                  "", line)
    line = NUMBER.sub("#", line).replace("#", " # ")
    line = re.sub(r"\breduced\b", "increased", line)
    line = re.sub(r"\bless\b", "more", line)
    line = re.sub(r"\bfewer\b", "more", line)
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
             for w in re.findall(r"[a-z']+|#|%", line)]
    return " ".join(words)


def render(template: str) -> list[str]:
    """A line template in the forms an item shows it: plain and advanced. Roll ranges
    "(10-15)" become "10" / "10(10-15)"; '#' becomes "10" / "10(8-12)"; a line starting
    with a number also with a '+'."""
    template = _markup(template)
    plain = NUMBER.sub(lambda m: m.group(0), RANGE.sub(lambda m: m.group(1).lstrip("+"), template))
    plain = plain.replace("#", "10")
    advanced = RANGE.sub(lambda m: m.group(1).lstrip("+") + m.group(0), template)
    advanced = advanced.replace("#", "10(8-12)")
    out = [plain, advanced]
    if template.startswith(("#", "(")):
        out += ["+" + plain, "+" + advanced]
    return list(dict.fromkeys(out))


class Corpus:
    """Unique lines with where each came from; searched as one text (fast) and checked
    line by line."""

    def __init__(self):
        self._sources: dict[str, str] = {}
        self._frozen = False
        self._cache: dict[str, list[int]] = {}

    def add(self, text: str, source: str) -> None:
        for line in text.replace("\r", "").split("\n"):
            line = line.strip()
            if line and line not in self._sources:
                self._sources[line] = source
                self._frozen = False

    def add_template(self, template: str, source: str) -> None:
        for line in template.replace("\r", "").split("\n"):
            for form in render(line.strip()):
                self.add(form, source)

    def add_mod(self, template: str, source: str) -> None:
        """A mod's line as items show it: both number forms, and a line without numbers also
        with the " — Unscalable Value" an advanced copy puts after it (Target.own_forms'
        rule for the other mods' lines too: v0.79.2, "atc.*le" for Chilled Ground hit
        "Area has patches of Ignited Ground — Unscalable Value")."""
        for line in template.replace("\r", "").split("\n"):
            line = line.strip()
            for note in (LINE_NOTES if line and not re.search(r"[#\d]", line) else ("",)):
                self.add_template(line + note, source)

    def __len__(self) -> int:
        return len(self._sources)

    def _freeze(self) -> None:
        if self._frozen:
            return
        self.lines = list(self._sources)
        self.keys = [key(line) for line in self.lines]
        self.text = "\n".join(self.lines)
        self.starts = []
        pos = 0
        for line in self.lines:
            self.starts.append(pos)
            pos += len(line) + 1
        self._cache = {}
        self._frozen = True

    def matching(self, regex: str) -> list[int]:
        """Indexes of the lines the regex matches (case-insensitive, per line)."""
        self._freeze()
        if regex in self._cache:
            return self._cache[regex]
        pattern = re.compile(regex, re.I | re.M)
        import bisect
        found: list[int] = []
        seen = set()
        for m in pattern.finditer(self.text):
            i = bisect.bisect_right(self.starts, m.start()) - 1
            if i not in seen:
                seen.add(i)
                found.append(i)
        # A match that crossed a line break (e.g. "[^ ]+") is checked on its own line; a
        # line skipped because such a match ate it is caught by the per-line search below
        # only when the regex can cross lines at all.
        if re.search(r"\\s|\[\^", regex):
            found = [i for i, line in enumerate(self.lines) if pattern.search(line)]
        else:
            found = [i for i in found if pattern.search(self.lines[i])]
        self._cache[regex] = found
        return found

    def hits(self, regex: str, own_keys: Iterable[str]) -> list[tuple[str, str]]:
        """(line, source) of every line the regex matches that isn't the mod's own."""
        own = set(own_keys)
        self._freeze()
        return [(self.lines[i], self._sources[self.lines[i]]) for i in self.matching(regex)
                if self.keys[i] not in own]


# ---- the corpus -----------------------------------------------------------------------------

def load_check_rules(path: Path = CHECK_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def stat_texts(stats: dict) -> list[str]:
    """The trade site's stat texts from its /data/stats list (pseudo stats left out)."""
    texts = set()
    for g in stats.get("result", []):
        if g.get("id") == "pseudo":
            continue
        for e in g.get("entries", []):
            # "(Local)", "(Gold Piles)": the trade site's notes, not on the item
            texts.add(TRADE_NOTE.sub("", e["text"]))
    return sorted(texts)


def item_names(items: dict) -> list[str]:
    """Base types and unique names from the trade site's /data/items list."""
    names = set()
    for g in items.get("result", []):
        for e in g.get("entries", []):
            for k in ("type", "name"):
                if e.get(k):
                    names.add(e[k])
    return sorted(names)


def affix_names(waystone=None, tablet=None, relic=None, item=None) -> list[str]:
    names = set()
    if waystone is not None:
        names.update(m.affix for m in waystone.mods if m.affix)
    if item is not None:
        for cls in item.classes.values():
            for mod in cls.mods:
                names.update(t.name for t in mod.tiers if t.name)
    return sorted(names)


def build_corpus(*, stat_text_list: Iterable[str] = (), names: Iterable[str] = (),
                 waystone=None, tablet=None, relic=None, item=None,
                 sample_files: Iterable[Path] = (), rules: dict | None = None) -> Corpus:
    rules = load_check_rules() if rules is None else rules
    corpus = Corpus()
    for text in stat_text_list:
        corpus.add_template(text, "trade stat")
    for name in names:
        corpus.add(name, "item name")
    for r in rules.get("rarities", []):
        corpus.add(f"Rarity: {r}", "property")
    for c in rules.get("item_classes", []):
        corpus.add(f"Item Class: {c}", "property")
    for line in rules.get("property_lines", []):
        corpus.add_template(line, "property")
    tags = rules.get("tags", [])
    for template in rules.get("header_lines", []):
        for tag in tags:
            corpus.add_template(template.replace("NAME", "Test").replace("TAGS", tag), "header")
        corpus.add_template(template.replace("NAME", "Test").replace(" — TAGS", ""), "header")
        if "NAME" in template:
            for name in affix_names(waystone, tablet, relic, item):
                corpus.add_template(template.replace("NAME", name).replace(" — TAGS", ""),
                                    "header")
    if waystone is not None:
        for m in waystone.mods:
            for line in mod_lines(m):
                corpus.add_mod(line, "waystone mod")
    if tablet is not None:
        for m in tablet.mods:
            for line in mod_lines(m):
                corpus.add_mod(line, "tablet mod")
    if relic is not None:
        for m in relic.mods:
            for line in relic_lines(m):
                corpus.add_mod(line, "relic mod")
    if item is not None:
        for cls in item.classes.values():
            for mod in cls.mods:
                for line in item_lines(mod):
                    corpus.add_mod(line, "item mod")
    for path in sample_files:
        text = Path(path).read_text(encoding="utf-8", errors="replace").replace("\r", "")
        corpus.add(text, f"sample {Path(path).name}")
        corpus.add(_plain(text), f"sample {Path(path).name}")
    return corpus


def _plain(text: str) -> str:
    from .search import plain_text
    return plain_text(text)


# ---- what to check --------------------------------------------------------------------------

def mod_lines(mod) -> list[str]:
    """A waystone or tablet mod's lines as the item shows them, ranges kept (a hybrid mod
    has two, joined with '|')."""
    return [line for line in re.split(r"[|\n]", mod.raw_text or mod.text) if line]


def relic_lines(mod) -> list[str]:
    """A relic mod's line with its roll range in place of the first '#'."""
    lines = []
    for line in getattr(mod, "name", mod.text).split("|"):
        if mod.ranges:
            lo, hi = mod.ranges[0]
            fmt = lambda v: str(int(v)) if float(v).is_integer() else str(v)  # noqa: E731
            line = line.replace("#", f"({fmt(lo)}-{fmt(hi)})", 1)
        lines.append(line)
    return lines


def item_lines(mod) -> list[str]:
    """An item mod's lines with roll ranges: its lowest and best tier (the desc with '#'
    when it has no tiers)."""
    texts = [t.text for t in (mod.tiers[:1] + mod.tiers[-1:])] if mod.tiers else [mod.desc]
    return [line for text in texts for line in re.split(r"[|\n]", text) if line]


@dataclass
class Target:
    builder: str          # waystone / tablet / relic / item
    fix_key: str          # the mod's key (item mods: text and regex)
    regex: str
    lines: list[str]      # the mod's own line templates (with roll ranges or '#')
    label: str
    classes: list[str] = field(default_factory=list)   # item classes sharing this mod

    @property
    def own_keys(self) -> set[str]:
        return {key(form) for line in self.lines for form in render(line)}

    @property
    def own_forms(self) -> list[str]:
        """The own lines as items show them: both number forms; a line without numbers also
        with the " — Unscalable Value" an advanced copy puts after it (verified, e.g. a
        waystone's "Players are periodically Cursed with Temporal Chains"), so a fix ending in
        "$" never loses such a mod. Mods with rolls carry that note only from special crafts
        (one sample: an essence's "60% increased effect of Socketed Augment Items"); a "$"
        regex shares that gap. Not with "(rune)": a rune (augment) line with the same
        text isn't the mod, and a "$" regex doesn't match it either."""
        return [form + note for line in self.lines for form in render(line)
                for note in (LINE_NOTES if not re.search(r"[#\d]", line) else ("",))]


def item_fix_key(mod) -> str:
    """Item fixes are shared by every class with the same mod text and regex."""
    return f"{mod.desc} @ {mod.regex}"


def targets(waystone=None, tablet=None, relic=None, item=None, fixed: bool = False) -> list[Target]:
    """What to check: every mod of every builder (item mods grouped by text and regex).
    fixed=False: the data's regexes; True: what the builders search with."""
    def rx(m) -> str:
        return m.search_regex if fixed else m.regex

    out: list[Target] = []
    if waystone is not None:
        out += [Target("waystone", str(m.id), rx(m), mod_lines(m), m.text) for m in waystone.mods]
    if tablet is not None:
        out += [Target("tablet", str(m.id), rx(m), mod_lines(m), m.text) for m in tablet.mods]
    if relic is not None:
        out += [Target("relic", str(m.id), rx(m), relic_lines(m), m.text) for m in relic.mods]
    if item is not None:
        grouped: dict[str, Target] = {}
        for cls in item.classes.values():
            for mod in cls.mods:
                k = item_fix_key(mod)
                t = grouped.setdefault(k, Target("item", k, rx(mod), [], mod.text))
                t.lines += [l for l in item_lines(mod) if l not in t.lines]
                t.classes.append(cls.name)
        out += list(grouped.values())
    return out


# ---- fixing ---------------------------------------------------------------------------------

def _top_level_alternation(regex: str) -> bool:
    depth, i = 0, 0
    while i < len(regex):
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


def _matched_forms(regex: str, forms: list[str]) -> list[str]:
    pattern = re.compile(regex, re.I)
    return [f for f in forms if pattern.search(f)]


DIGIT_START = r"^\+?\d"     # a line starting with a number, in either form
REACH = 40                  # how far a fix extends the regex next to it


def _safe_pieces(text: str, longest: int) -> list[str]:
    """Substrings of `text` made only of SAFE_CHARS, up to `longest` characters."""
    out = set()
    for i in range(len(text)):
        for j in range(i + 1, min(len(text), i + longest) + 1):
            if not SAFE_CHARS.fullmatch(text[j - 1]):
                break
            piece = text[i:j]
            if piece.strip():
                out.add(piece.lower())
    return sorted(out, key=lambda p: (len(p), p))


@dataclass
class _Shape:
    """How a regex can be lengthened on one of its mod's own lines."""
    bodies: list[str]     # the regex with letters of the line right next to it (step 1)
    xs: list[str]         # what may come before it, joined with ".*" (step 2)
    ys: list[str]         # what may come after it


def _shape(regex: str, line: str, longest: int) -> _Shape | None:
    plain = render(line)[0]
    m = re.search(regex, plain, re.I)
    if m is None:
        return None
    starts = regex.startswith("^")
    ends = regex.endswith("$") and not regex.endswith(r"\$")
    left, right = plain[:m.start()], plain[m.end():]
    lefts = [""]
    if not starts:
        for n in range(1, min(len(left), REACH) + 1):
            if not SAFE_CHARS.fullmatch(left[-n]):
                break
            lefts.append(left[-n:].lower())
        if left and len(left) <= REACH and all(SAFE_CHARS.fullmatch(c) for c in left):
            lefts.append("^" + left.lower())
    rights = [""]
    if not ends:
        for n in range(1, min(len(right), REACH) + 1):
            if not SAFE_CHARS.fullmatch(right[n - 1]):
                break
            rights.append(right[:n].lower())
        if right and len(right) <= REACH and all(SAFE_CHARS.fullmatch(c) for c in right):
            rights.append(right.lower() + "$")
    bodies = sorted({lp + regex + rp for lp in lefts for rp in rights}, key=lambda b: (len(b), b))
    xs: list[str] = [""]
    ys: list[str] = [""]
    if not starts:
        xs += _safe_pieces(left, longest)
        first = re.match(r"[A-Za-z ,'%:\-]+", left)
        if first and first.end() > 0:
            xs += ["^" + first.group(0)[:n].lower()
                   for n in range(1, min(first.end(), longest) + 1)]
        if re.match(r"[+-]?\d", left):
            xs.append(DIGIT_START)
    if not ends:
        ys += _safe_pieces(right, longest)
        last = re.search(r"[A-Za-z ,'%:\-]+$", right)
        if last:
            tail = last.group(0)
            ys += [tail[-n:].lower() + "$" for n in range(1, min(len(tail), longest) + 1)]
    return _Shape(bodies, sorted(set(xs), key=lambda p: (len(p), p)),
                  sorted(set(ys), key=lambda p: (len(p), p)))


def _x_end(line: str, x: str) -> int | None:
    """Where the earliest occurrence of `x` ends in a (lower-case) line; None if absent."""
    if x == DIGIT_START:
        m = re.match(r"\+?\d", line)
        return m.end() if m else None
    if x.startswith("^"):
        return len(x) - 1 if line.startswith(x[1:]) else None
    i = line.find(x)
    return i + len(x) if i >= 0 else None


def _y_start(line: str, y: str) -> int | None:
    """Where the latest occurrence of `y` starts; None if absent."""
    if y.endswith("$"):
        return len(line) - len(y) + 1 if line.endswith(y[:-1]) else None
    i = line.rfind(y)
    return i if i >= 0 else None


def _join(x: str, body: str, y: str) -> str:
    return (f"{x}.*" if x else "") + body + (f".*{y}" if y else "")


@dataclass
class Fix:
    regex: str            # the fixed regex (the original when it collides with nothing)
    remaining: list[str]  # lines it still hits (empty = unique)

    @property
    def unique(self) -> bool:
        return not self.remaining


def find_fix(target: Target, corpus: Corpus, longest: int = 16) -> Fix:
    r"""The shortest lengthening of the target's regex that hits none of the corpus lines the
    regex hits (other than its own) and still matches every form of its own lines that the
    regex matches. The regex is first made to cross roll ranges (ranges.py), so it matches
    its own line in the ranged form the game's search sees and in the plain form. When none
    exists, the shortest one that leaves the fewest hits (a partial
    fix; `remaining` lists them). The regex itself when it hits nothing.

    Every lengthening contains the regex, so it can only hit lines the regex hits:
    1. letters, spaces and simple punctuation of the own line right next to the regex
       (never a digit, '#' or a regex character), or '^' / '$' at the line's start or end;
    2. a piece of the line before or after it, joined with ".*" (crosses a number in either
       form, "12" or "12(10-15)"), a "^" with the line's first letters, a "$" with its last
       ones, or "^\+?\d" for a line starting with a number. Until the game's search was
       known to see roll ranges (2026-12-06) this was refused for a regex with a number
       pattern; ".*" crosses a number in both forms, so it is allowed for every regex."""
    regex = range_tolerant(target.regex)
    own = target.own_keys
    hit_lines = [corpus.lines[i] for i in corpus.matching(regex) if corpus.keys[i] not in own]
    if not hit_lines:
        return Fix(regex, [])
    if _top_level_alternation(regex):
        return Fix(regex, hit_lines)
    low = [h.lower() for h in hit_lines]
    needed = _matched_forms(regex, target.own_forms)
    everything = (1 << len(low)) - 1
    best: tuple[int, int, str] | None = None     # (lines left, length, regex)
    for line in target.lines:
        shape = _shape(regex, line, longest)
        if shape is None:
            continue
        x_ends = {x: [_x_end(h, x) for h in low] for x in shape.xs if x}
        y_starts = {y: [_y_start(h, y) for h in low] for y in shape.ys if y}
        own_line = render(line)[0].lower()
        for body in shape.bodies:
            if best is not None and best[0] == 0 and len(body) >= best[1]:
                break
            pattern = re.compile(body, re.I)
            spans = [[(m.start(), m.end()) for m in pattern.finditer(h)] for h in low]
            killed = sum(1 << i for i, sp in enumerate(spans) if not sp)
            own_spans = [(m.start(), m.end()) for m in pattern.finditer(own_line)]

            def fits_x(x):      # x before the body on the mod's own line
                v = _x_end(own_line, x)
                return v is not None and any(v <= s for s, _ in own_spans)

            def fits_y(y):
                v = _y_start(own_line, y)
                return v is not None and any(e <= v for _, e in own_spans)

            def masks(options, info, kills, fits):
                shortest: dict[int, str] = {}
                for o in options:
                    if o and not fits(o):
                        continue
                    if not o:
                        mask = 0
                    else:
                        mask = sum(1 << i for i, (sp, v) in enumerate(zip(spans, info[o]))
                                   if sp and kills(sp, v))
                    if mask not in shortest:       # options come shortest first
                        shortest[mask] = o
                return shortest

            x_masks = {} if body.startswith("^") else masks(
                shape.xs, x_ends, lambda sp, v: v is None or all(v > s for s, _ in sp), fits_x)
            y_masks = {} if body.endswith("$") else masks(
                shape.ys, y_starts, lambda sp, v: v is None or all(e > v for _, e in sp), fits_y)
            x_masks = x_masks or {0: ""}
            y_masks = y_masks or {0: ""}
            options = []
            for xm, x in x_masks.items():
                for ym, y in y_masks.items():
                    left = bin(everything & ~(killed | xm | ym)).count("1")
                    cand = _join(x, body, y)
                    options.append((left, len(cand), cand))
            for left, length, cand in sorted(options):
                if best is not None and (left, length) >= best[:2]:
                    break
                p = re.compile(cand, re.I)
                if any(not p.search(f) for f in needed):
                    continue
                real = sum(1 for h in hit_lines if p.search(h))
                if best is None or (real, len(cand)) < best[:2]:
                    best = (real, len(cand), cand)
                if real == left:
                    break
    if best is None or best[0] == len(hit_lines):
        return Fix(regex, hit_lines)
    p = re.compile(best[2], re.I)
    return Fix(best[2], [h for h in hit_lines if p.search(h)])


def shortest_fix(target: Target, corpus: Corpus) -> str | None:
    """The fixed regex when it can be made unique, else None."""
    fix = find_fix(target, corpus)
    return fix.regex if fix.unique else None
