r"""Magic mode of the item builder: the name line "[prefix ]base[ suffix]" (spec 3.5).

Written from docs/regex-engine-spec.md (section 3.5). No Qt, no network.

Pieces:
- an affix name: the shortest piece of it that only a name line with that affix has (or
  its header line, which tells the same; spec 1.8): "^heate", "of the b";
- the fitting bases F (the chosen one, or with "similar bases" every base of the class
  with as many words and the same last word): "^base" (no prefix), "base$" (no suffix),
  "^[a-z'-]+ base$" (one prefix, no suffix), the base anywhere;
- what such patterns over-reach (a longer base ending with the chosen one, "Runeforged
  Crude Bow" for "Crude Bow"; a name with both affixes) is taken out again with an excluded
  piece ("!^runef"), found for the lines over-reached and checked against the lines that
  must stay.

A few ways of writing the search are put together for the picks; each is checked against
the class's name lines (every base with and without affixes, every affix name on the
fitting bases, the picked names on every base) by what the picks mean, and the shortest
that is right on all of them is used.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from bisect import bisect_right
from itertools import product

from .common import Query, either, facts, group
from .lines import PIECE_CHARS, escape

WORD = r"[a-z'-]+"


class MagicSpace:
    """The name lines of one item class and the other lines of its items."""

    def __init__(self, cls):
        self.cls = cls
        self.bases = list(cls.bases)
        self.prefixes = sorted(cls.affix_names("prefix"))
        self.suffixes = sorted(cls.affix_names("suffix"))
        c = facts()["common"]
        static = [c["class_line"].format(item_class=cls.name), c["separator"],
                  c["corrupted_line"], "{ Implicit Modifier }"]
        static += [c["rarity_line"].format(rarity=r) for r in c["rarities"]]
        static += [c["item_level_line"].format(level=v) for v in (1, 45, 80, 82)]
        for m in cls.mods:
            if m.category in ("prefix", "suffix"):
                for tier in m.tier_lines:
                    for line in tier:
                        static.append(_render(line, True))
                        static.append(_render(line, False))
        self.static = "\n".join(dict.fromkeys(static))
        self.headers = {}
        for kind, names in (("Prefix", self.prefixes), ("Suffix", self.suffixes)):
            for n in names:
                self.headers[n] = [f'{{ {kind} Modifier "{n}" (Tier: 1) }}',
                                   f'{{ {kind} Modifier "{n}" }}']
        self._pieces: dict = {}
        self._built: dict = {}

    # -- affix names ------------------------------------------------------------------------
    def other_headers(self, name: str) -> str:
        return "\n".join(h for n, hs in self.headers.items() if n != name for h in hs)

    def affix(self, category: str, name: str) -> str | None:
        """The shortest pattern that finds a name line with this prefix (suffix) and no
        line of another item of the class."""
        key = (category, name)
        if key in self._pieces:
            return self._pieces[key]
        b0 = self.bases[0] if self.bases else "Item"
        if category == "prefix":
            own = [f"{name} {b}" for b in self.bases[:3]] + [f"{name} {b0} of Xyz"]
            others = [f"{p} {b0}" for p in self.prefixes if p != name]
            others += [f"{b0} {s}" for s in self.suffixes]
            source = name.lower() + " "
        else:
            own = [f"{b} {name}" for b in self.bases[:3]] + [f"Xyz {b0} {name}"]
            others = [f"{b0} {s}" for s in self.suffixes if s != name]
            others += [f"{p} {b0}" for p in self.prefixes]
            source = " " + name.lower()
        others += self.bases
        others += [f"Qq {b} Qq" for b in self.bases]
        text = "\n".join(others) + "\n" + self.static + "\n" + self.other_headers(name)
        found = None
        for cand in _pieces(source, category == "prefix", category == "suffix"):
            if all(re.search(cand, o, re.I) for o in own) and \
                    re.search(cand, text, re.I | re.M) is None:
                found = cand
                break
        if found is None:
            found = self._affix_with_base(category, name, text)
        self._pieces[key] = found
        return found

    def _affix_with_base(self, category: str, name: str, text: str) -> str:
        """An affix name no piece of which is its own (the prefix "Edged" is also the first
        word of the base "Edged Buckler"): the name with the base next to it."""
        n = escape(name.lower())
        if category == "prefix":
            own = [f"{name} {b}" for b in self.bases] + [f"{name} {b} of Xyz" for b in self.bases]
            words = sorted({b.split()[0].lower() for b in self.bases})
            lasts = sorted({b.split()[-1].lower() for b in self.bases})
            cands = ["^" + n + " " + WORD + " ",
                     "^" + n + " .* " + group(either(escape(w) for w in lasts)),
                     "^" + n + " " + group(either(escape(w) for w in words)) + " ",
                     "^" + n + " " + group(either(escape(b.lower()) for b in self.bases))]
        else:
            own = [f"{b} {name}" for b in self.bases] + [f"Xyz {b} {name}" for b in self.bases]
            words = sorted({b.split()[-1].lower() for b in self.bases})
            cands = [" " + WORD + " " + n + "$",
                     group(either(escape(w) for w in words)) + " " + n + "$",
                     group(either(escape(b.lower()) for b in self.bases)) + " " + n + "$"]
        text += "\n" + "\n".join(self.bases + [f"{b} of Qq" for b in self.bases]
                                 + [f"Qq {b}" for b in self.bases])
        for cand in cands:
            if all(re.search(cand, o, re.I) for o in own) and \
                    re.search(cand, text, re.I | re.M) is None:
                return cand
        return cands[-1]


def _render(line: str, ranged: bool) -> str:
    from .common import Template
    return Template(line).render(None, ranged)


def _pieces(source: str, at_start: bool, at_end: bool) -> list[str]:
    out = set()
    n = len(source)
    for i in range(n):
        for j in range(i + 1, n + 1):
            if not PIECE_CHARS.fullmatch(source[j - 1]):
                break
            p = escape(source[i:j])
            if not p.strip():
                continue
            out.add(p)
            if at_start and i == 0:
                out.add("^" + p)
            if at_end and j == n:
                out.add(p + "$")
    return sorted(out, key=lambda p: (len(p), p))


@lru_cache(maxsize=64)
def space(cls) -> MagicSpace:
    return MagicSpace(cls)


# ---- what the picks mean --------------------------------------------------------------------

def similar(a: str, b: str) -> bool:
    wa, wb = a.split(), b.split()
    return len(wa) == len(wb) and (len(wa) == 1 or wa[-1].lower() == wb[-1].lower())


class Meaning:
    def __init__(self, picks, sp: MagicSpace):
        self.wp = {n for c, n in picks.magic_wanted if c == "prefix" and n in sp.prefixes}
        self.ws = {n for c, n in picks.magic_wanted if c == "suffix" and n in sp.suffixes}
        self.bad = {(c, n) for c, n in picks.magic_unwanted}
        self.both = bool(picks.only_if_both)
        self.open = bool(picks.match_open_affix)
        self.base = picks.base or (sp.bases[0] if sp.bases else "")
        if picks.match_similar:
            self.fits = [b for b in sp.bases if b == self.base or similar(b, self.base)]
        else:
            self.fits = [self.base]
        self.fit_set = set(self.fits)

    def __call__(self, p, b, s) -> bool:
        if (p and ("prefix", p) in self.bad) or (s and ("suffix", s) in self.bad):
            return False
        fits = b in self.fit_set
        wp, ws = self.wp, self.ws
        if not (wp or ws):
            if self.open and not self.both:
                return fits and (not p or not s)
            return True
        if not self.both and not self.open:
            return (p in wp) or (s in ws)
        if self.both and not self.open:
            return fits and (not wp or p in wp) and (not ws or s in ws)
        if self.open and not self.both:
            return (p in wp) or (s in ws) or (fits and (not p or not s))
        return fits and (not wp or not p or p in wp) and (not ws or not s or s in ws)


def _name(p, b, s) -> str:
    return " ".join(x for x in (p, b, s) if x)


def samples(sp: MagicSpace, m: Meaning) -> list[tuple]:
    """Name lines that decide the picks: every base bare and with affixes, every affix name
    on the fitting bases, the picked names on every base."""
    P = sp.prefixes
    S = sp.suffixes
    p0 = [x for x in (P[:1] + [p for p in P if " " in p or "-" in p][:1]) if x]
    s0 = [x for x in (S[:1] + [s for s in S if not s.lower().startswith("of ")][:1]) if x]
    wp = sorted(m.wp) + sorted(n for c, n in m.bad if c == "prefix")
    ws = sorted(m.ws) + sorted(n for c, n in m.bad if c == "suffix")
    pre = [None] + list(dict.fromkeys(wp + p0))
    suf = [None] + list(dict.fromkeys(ws + s0))
    fit = m.fits[:6] if len(m.fits) <= 6 else m.fits[:3] + m.fits[-3:]
    out = set()
    picked = {n for _c, n in m.bad} | m.wp | m.ws
    calm_p = [x for x in P if x not in picked][:2]
    calm_s = [x for x in S if x not in picked]
    calm_s = list(dict.fromkeys(calm_s[:1] + [x for x in calm_s
                                               if not x.lower().startswith("of ")][:1]))
    for b in sp.bases + [m.base]:
        for p in pre:
            out.add((p, b, None))
            for s in suf[1:2] + calm_s:
                out.add((p, b, s))
        for s in suf:
            out.add((None, b, s))
            for p in calm_p:
                out.add((p, b, s))
    for p in P:
        for b in fit:
            for s in suf[:3]:
                out.add((p, b, s))
    for s in S:
        for b in fit:
            for p in pre[:3]:
                out.add((p, b, s))
    last = m.base.split()[-1].lower() if m.base else ""
    near = [b for b in sp.bases if b not in m.fit_set and b.split()[-1].lower() == last]
    for b in near:
        for p in P:
            out.add((p, b, None))
            out.add((p, b, suf[1] if len(suf) > 1 else None))
        for s in S:
            out.add((None, b, s))
    return sorted(out, key=lambda t: (t[0] or "", t[1], t[2] or ""))


# ---- building ---------------------------------------------------------------------------------

def _base_patterns(sp: MagicSpace, m: Meaning) -> list[str]:
    """Ways to write "one of the fitting bases", shortest first (at most a dozen): the list
    itself; or word by word, each place as its words ("(runeforged|runemastered)"), as
    their shared start ("rune[a-z'-]*") or as any word. A way that also finds other bases
    is still tried: the name lines decide (and excluded pieces may take the others out)."""
    fits = [b.lower() for b in m.fits]
    out = [either(escape(b) for b in fits)]
    words = [b.split() for b in fits]
    k = len(words[0])
    if all(len(w) == k for w in words):
        options = []
        for i in range(k):
            ws = list(dict.fromkeys(w[i] for w in words))
            opts = [group(either(escape(w) for w in ws))]
            if i < k - 1 or len(ws) > 1:
                start = os.path.commonprefix(ws)
                if len(start) >= 2 and start not in ws:
                    opts.append(escape(start) + "[a-z'-]*")
                opts.append(WORD)
            options.append(opts)
        for combo in product(*options):
            out.append(" ".join(combo))
    return sorted(dict.fromkeys(out), key=lambda t: (len(t), t))[:12]


def _fit_patterns(sp: MagicSpace, fpat: str, last: str = "") -> dict:
    """Patterns for the fitting bases on a name line (last: the bases' last word, for
    "ends with it", which leaves the other bases ending so to excluded pieces)."""
    multi = [escape(p.lower()) for p in sp.prefixes if " " in p]
    pw = group(either([WORD] + multi)) + " "
    f = group(fpat)
    # a base word that starts with the last word ("Mantled" for "Mantle"): the base must
    # end there, when the pattern can run on into such a word of a base
    words = {w for b in sp.bases for w in b.lower().split()}
    run_on = re.compile(f + "[a-z'-]")
    if last and any(w != last and w.startswith(last) for w in words) and any(
            run_on.search(b.lower()) for b in sp.bases):
        cut = f + "( |$)"
    else:
        cut = f
    return {"any": cut, "start": "^" + cut, "end": f + "$", "alone": "^" + f + "$",
            "p_end": "^" + pw + f + "$", "both": ". " + f + " .",
            "last_end": (escape(last) + "$") if last else f + "$"}


def build_magic(picks, cls) -> str:
    sp = space(cls)
    m = Meaning(picks, sp)
    key = (m.base, tuple(sorted(m.wp)), tuple(sorted(m.ws)), tuple(sorted(m.bad)), m.both,
           m.open, tuple(m.fits))
    if key not in sp._built:
        sp._built[key] = _build(sp, m)
    return sp._built[key]


def _build(sp: MagicSpace, m: Meaning) -> str:
    bad = [sp.affix(c, n) for c, n in sorted(m.bad)]
    bad = [b for b in bad if b]
    A = either(sp.affix("prefix", n) for n in sorted(m.wp))
    B = either(sp.affix("suffix", n) for n in sorted(m.ws))
    wanted = bool(m.wp or m.ws)
    if not wanted and not (m.open and not m.both):
        return _text([], bad)
    if not m.both and not m.open:
        return _text([either([A, B])], bad)
    lines = Sampled(samples(sp, m), m)
    best = None
    last = m.base.split()[-1].lower() if m.base else ""
    tries = []
    for fpat in _base_patterns(sp, m):
        f = _fit_patterns(sp, fpat, last)
        for positives in _options(m, f, A, B):
            positives = [p for p in positives if p]
            tries.append((len(_text(positives, bad)), positives, f))
    tries.sort(key=lambda t: t[0])      # the shortest first: the longer ones may be cut
    for size, positives, f in tries:
        if best is not None and size >= len(best):
            break
        text = _try(sp, m, lines, positives, bad, f)
        if text is not None and (best is None or len(text) < len(best)):
            best = text
    if best is None:
        best = _try(sp, m, lines, _exact(sp, m, A, B), bad, _fit_patterns(sp, fpat))
    if best is None:
        raise ValueError("no magic search found")
    return best


def _exact(sp: MagicSpace, m: Meaning, A: str, B: str) -> list[str]:
    """The right name lines written out with whole names: long, but right, and anchored
    at both ends, so it never finds another line of the item (a base named like its
    class, "Inscribed Ultimatum")."""
    def names(xs):
        return group(either(escape(x.lower()) for x in sorted(xs)))

    F = names(m.fits)
    every_p = names(sp.prefixes) if sp.prefixes else ""
    every_s = names(sp.suffixes) if sp.suffixes else ""
    if m.both:
        pre = names(m.wp) if m.wp else every_p
        suf = names(m.ws) if m.ws else every_s
        if m.open or not m.wp:
            pre = "(" + pre + " )?" if pre else ""
        else:
            pre += " "
        if m.open or not m.ws:
            suf = "( " + suf + ")?" if suf else ""
        else:
            suf = " " + suf
        return ["^" + pre + F + suf + "$"]
    alts = [A, B]
    alts.append("^" + F + ("( " + every_s + ")?" if every_s else "") + "$")
    alts.append("^" + ("(" + every_p + " )?" if every_p else "") + F + "$")
    return [either(alts)]


def _options(m: Meaning, f: dict, A: str, B: str) -> list[list[str]]:
    """Positive terms that find every name line the picks want (and maybe some more)."""
    wanted = bool(m.wp or m.ws)
    if m.both and not m.open:
        rest = [x for x in (A, B) if x]
        options = [rest, rest + [f["any"]], rest + [f["start"]], rest + [f["end"]]]
        if m.wp and not m.ws:
            options.append([A, f["p_end"]])
            options.append([group(A) + ".*" + f["any"]])
        return options
    if m.open and not m.both:
        if not wanted:
            return [[either([f["start"], f["end"]])], [f["any"]],
                    [either([f["start"], f["p_end"]])],
                    [either([f["start"], f["last_end"]])]]
        return [[either([A, B, f["start"], f["p_end"]])],
                [either([A, B, f["start"], f["end"]])],
                [either([A, B, f["start"], f["last_end"]])]]
    options = []
    for end in (f["end"], f["last_end"]):
        side = []
        if m.wp:
            side.append(either([f["start"], A]))
        if m.ws:
            side.append(either([end, B]))
        options += [side + [f["any"]], side]
    return options


def _text(positives, excluded) -> str:
    q = Query()
    for p in positives:
        q.need(p)
    for e in excluded:
        q.avoid(e)
    return q.text()


class Sampled:
    """The sample name lines of one build, searched as one text."""

    def __init__(self, lines, m: Meaning):
        self.lines = lines
        names = [_name(*t) for t in lines]
        want = [m(*t) for t in lines]
        bad = [_bad_hit(t, m) for t in lines]
        self.text = "\n".join(names)
        self.starts = []
        pos = 0
        for n in names:
            self.starts.append(pos)
            pos += len(n) + 1
        self.must = {i for i, (w, x) in enumerate(zip(want, bad)) if w and not x}
        self.free = {i for i, (w, x) in enumerate(zip(want, bad)) if not w and not x}
        self.keep_text = "\n".join(n for n, w in zip(names, want) if w)
        self._hits: dict[str, set] = {}

    def hits(self, regex: str) -> set[int]:
        found = self._hits.get(regex)
        if found is None:
            starts = self.starts
            found = {bisect_right(starts, x.start()) - 1
                     for x in re.finditer(regex, self.text, re.I | re.M)}
            self._hits[regex] = found
        return found


def _try(sp: MagicSpace, m: Meaning, sampled: Sampled, positives, bad, f) -> str | None:
    """The search with these positive terms and the excluded pieces they need, or None
    when they miss a line that must match or no excluded piece can take out the rest."""
    for p in positives:
        if re.search(p, sp.static, re.I | re.M):
            return None
    hit = None
    for p in positives:
        h = sampled.hits(p)
        hit = h if hit is None else hit & h
    if hit is None or not sampled.must <= hit:
        return None
    over = [sampled.lines[i] for i in sorted(hit & sampled.free)]
    deny = _deny(sp, m, over, sampled.keep_text, f)
    if deny is None:
        return None
    return _text(positives, bad + deny)


def _bad_hit(t, m: Meaning) -> bool:
    p, _b, s = t
    return bool((p and ("prefix", p) in m.bad) or (s and ("suffix", s) in m.bad))


def _deny(sp: MagicSpace, m: Meaning, over, keep_text: str, f) -> list[str] | None:
    """Excluded pieces that find every over-reached line and no line that must stay."""
    if not over:
        return []
    forbid = sp.static + "\n" + "\n".join(h for hs in sp.headers.values() for h in hs)
    left = list(over)
    chosen = []

    def clear(c):
        return (re.search(c, keep_text, re.I | re.M) is None
                and re.search(c, forbid, re.I | re.M) is None)

    def drop(c):
        pat = re.compile(c, re.I)
        return [t for t in left if not pat.search(_name(*t))]

    for c in (f["both"],):
        if any(re.search(c, _name(*t), re.I) for t in left) and clear(c):
            chosen.append(c)
            left = drop(c)
    while left:
        found = next((c for c in _deny_pieces(_name(*left[0]), left[0]) if clear(c)), None)
        if found is None:
            return None
        chosen.append(found)
        left = drop(found)
    return chosen


def _deny_pieces(line: str, t) -> list[str]:
    """Pieces of an over-reached line's base (with the line's start or end where the base
    is there), shortest first."""
    low = line.lower()
    out = set()
    if t is not None:
        p, b, s = t
        start = len(p) + 1 if p else 0
        end = start + len(b)
        seg = low[start:end]
        for i in range(len(seg)):
            for j in range(i + 1, min(len(seg), i + 14) + 1):
                if not PIECE_CHARS.fullmatch(seg[j - 1]):
                    break
                piece = escape(seg[i:j])
                if not piece.strip():
                    continue
                out.add(piece)
                if start + i == 0:
                    out.add("^" + piece)
                if start + j == len(low):
                    out.add(piece + "$")
                if start + i == 0 and start + j == len(low):
                    out.add("^" + piece + "$")
        heads = [seg[:k] for k in range(1, min(5, len(seg)) + 1)]
        tails = [seg[-k:] for k in range(1, min(5, len(seg)) + 1)]
        for h in heads:
            for tl in tails:
                if len(h) + len(tl) > len(seg) or not (PIECE_CHARS.fullmatch(h[-1]) and
                                                         PIECE_CHARS.fullmatch(tl[0])):
                    continue
                a = ("^" if start == 0 else "") + escape(h)
                z = escape(tl) + ("$" if end == len(low) else "")
                out.add(a + ".*" + z)
    return sorted(out, key=lambda c: (len(c), c))


