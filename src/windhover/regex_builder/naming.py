"""Names for builder results (v0.19.0): what tells an entry apart first, the kind last
("Extra Cold · Waystone"), so a picker slice or list row shows the useful part before
anything gets cut off. No Qt.

Since v0.59.0 (the maintainer's prompt of 2026-12-10, Part 3.3) a mod is named by a short label
that reads well ("Monsters deal #% of Damage as Extra Cold" -> "Extra Cold", "Monsters have
#% increased Accuracy Rating" -> "Monster Accuracy"), never by its text with the numbers
cut out (that left gaps: "Monsters deal of Damage as Extra Cold"). The labels are
`data/regex_labels.json` (every waystone, tablet and relic mod, and the item mods the
rules below can't make short) and, for the other item mods, the rules below. Every mod of
every builder is checked by tests/test_regex_names.py."""
import json
import re
from functools import lru_cache
from pathlib import Path

from ..config.paths import DATA_DIR
from ..regex_store import name_with_kind

__all__ = ["name_with_kind", "short_mod", "lead_mods", "LIMIT"]

LABELS_FILE = DATA_DIR / "regex_labels.json"
LIMIT = 32
"""The longest label (characters)."""


@lru_cache(maxsize=1)
def labels() -> dict[str, str]:
    """data/regex_labels.json's labels by the mod's first line ({} when it can't be read:
    the rules still name every mod)."""
    try:
        data = json.loads(LABELS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found = data.get("labels") if isinstance(data, dict) else None
    return {k: v for k, v in found.items() if isinstance(k, str) and isinstance(v, str)
            } if isinstance(found, dict) else {}


# whole lines that say something the general rules below can't put short
_WHOLE = [
    (r"^Adds # to # (\w+) [Dd]amage to Attacks$", r"Added \1 to Attacks"),
    (r"^Adds # to # (\w+) [Dd]amage$", r"Added \1 Damage"),
    (r"^Allies in your Presence deal # to # added Attack (\w+) Damage$", r"Ally Added \1"),
    (r"^Allies in your Presence Regenerate # Life per second$", "Ally Life Regeneration"),
    (r"^Gain #% of Damage as Extra (\w+) Damage$", r"Gain Extra \1"),
    (r"^Monsters deal #% of Damage as Extra (\w+)\b.*$", r"Extra \1"),
    (r"^Leeche?s? #% of Physical (?:Attack )?Damage as (\w+)$", r"\1 Leech"),
    (r"^# to # Physical Thorns damage$", "Physical Thorns"),
    (r"^\+# to Level of all Skills$", "All Skill Levels"),
    (r"^\+# to Level of all (.+?) Skill(?: Gem)?s$", r"\1 Skill Levels"),
    (r"^Damage Penetrates #% (\w+) Resistance$", r"\1 Penetration"),
    (r"^Sacrifice up to # (.+?) to receive double on Trial completion$", r"Double \1"),
    (r"^Recover #% of maximum (\w+) on Kill$", r"\1 on Kill"),
    (r"^Gain # (.+?) per Enemy Hit with Attacks$", r"\1 per Hit"),
    (r"^Grants # Life per Enemy Hit$", "Life per Hit"),
    (r"^Gain # (\w+) per enemy killed$", r"\1 per Kill"),
    (r"^Gain # Rage on Melee Hit$", "Rage on Melee Hit"),
    (r"^Gain # Rage when Hit by an Enemy$", "Rage when Hit"),
    (r"^Grants # Rage on Hit$", "Rage on Hit"),
    (r"^Grants #% of Life Recovery to Minions$", "Life Recovery to Minions"),
    (r"^Recover # (\w+) when Used$", r"\1 Recovered"),
    (r"^(\w+) Flasks gain # charges per Second$", r"\1 Flask Charges per Second"),
    (r"^Charms gain # charges per Second$", "Charm Charges per Second"),
    (r"^Gains # Charges per Second$", "Charges per Second"),
    (r"^Gain Deflection Rating equal to #% of Evasion Rating$", "Deflection from Evasion"),
    (r"^Gain additional (\w+) Threshold equal to #% of maximum Energy Shield$",
     r"\1 Threshold from ES"),
    (r"^Loads # additional bolts$", "Additional Bolts"),
    (r"^Bow Attacks fire # additional Arrows$", "Additional Arrows"),
    (r"^Bow Attacks fire an additional Arrow$", "Additional Arrow"),
    (r"^Grenade Skills Fire # additional Projectiles$", "Grenade Projectiles"),
    (r"^Grenade Skills have \+# Cooldown Uses$", "Grenade Cooldown Uses"),
    (r"^Also grants # Guard$", "Guard"),
    (r"^Projectiles have #% chance for an additional Projectile when Forking$",
     "Fork Projectile"),
    (r"^Projectiles have #% chance to Chain an additional time from terrain$",
     "Chain from Terrain"),
    (r"^\+#% Chance to Block Attack Damage while (.+)$", r"Block while \1"),
    (r"^\+#% Surpassing chance to fire an additional Arrow$", "Additional Arrow"),
    (r"^\+#% of Armour also applies to Elemental Damage$", "Armour vs Elemental"),
    (r"^#% of Damage taken Recouped as (\w+)$", r"\1 Recoup"),
    (r"^#% of Damage is taken from Mana before Life$", "Mana before Life"),
    (r"^#% of Recovery applied Instantly$", "Instant Recovery"),
    (r"^#% of Skill Mana Costs Converted to Life Costs$", "Mana Costs as Life"),
    (r"^Damaging Ailments deal damage #% faster$", "Faster Ailment Damage"),
    (r"^Debuffs on you expire #% faster$", "Faster Debuff Expiry"),
    (r"^Attacks have #% chance to cause Bleeding$", "Attack Bleeding"),
    (r"^Causes #% increased Stun Buildup$", "Stun Buildup"),
    (r"^Break #% increased Armour$", "Armour Break"),
    (r"^Meta Skills gain #% increased Energy$", "Meta Skill Energy"),
    (r"^Players are Cursed with .*$", "Player Curses"),
    (r"^Corrupted Blood cannot be inflicted on you$", "No Corrupted Blood"),
    (r"^You cannot be Hindered$", "Cannot be Hindered"),
]
# "<who> have / deal / gain … X" -> "<who> X"
_SUBJECTS = [
    ("Allies in your Presence", "Ally"), ("Minions", "Minion"), ("Companions", "Companion"),
    ("Totems", "Totem"), ("Offerings", "Offering"), ("Rare Monsters", "Rare Monster"),
    ("Monsters", "Monster"), ("Monster", "Monster"), ("Players", "Player"),
    ("Bosses", "Boss"), ("Empowered Attacks", "Empowered Attack"),
    ("Triggered Spells", "Triggered"), ("Banner Skills", "Banner"), ("Mark Skills", "Mark"),
    ("Offering Skills", "Offering"), ("Herald Skills", "Herald"),
    ("Meta Skills", "Meta Skill"), ("Grenade Skills", "Grenade"),
]
_VERB = r"(?:have|deal|gain|take|grant)"
# a condition at the end as a short tag
_QUALIFIERS = [
    (r" while holding a Shield$", " (Shield)"), (r" while wielding a Staff$", " (Staff)"),
    (r" while Dual Wielding$", " (Dual Wield)"), (r" while Shapeshifted$", " (Shapeshifted)"),
    (r" while Parrying$", " (Parrying)"),
    (r" with (\w+) Skills$", r" (\1)"),
    (r" with (Bows|Claws|Crossbows|Daggers|Maces|Quarterstaves|Spears|Wands|Traps|Warcries)$",
     r" (\1)"),
    (r" with Maces or Sceptres$", " (Maces)"), (r" for (Attacks|Spells)$", r" (\1)"),
    (r" for (\w+) Skills$", r" (\1)"), (r" for Attack Damage$", " (Attacks)"),
    (r" with Attacks$", " (Attacks)"),
    (r" on Enemies$", ""), (r" you inflict$", ""), (r" with this weapon$", ""),
    (r" on [Yy]ou$", " on You"),
]
# only while a label is still too long, in this order
_SHORTER = [("Critical Hit Chance", "Crit Chance"), ("Critical Damage Bonus", "Crit Damage"),
            ("Critical Spell Damage Bonus", "Spell Crit Damage"), ("Area of Effect", "Area"),
            ("Energy Shield", "ES"), ("Recovery rate", "Recovery"),
            ("Recovery Rate", "Recovery"), ("Accuracy Rating", "Accuracy"),
            ("Evasion Rating", "Evasion"), ("maximum ", ""), ("Maximum ", "Max "),
            (" Rating", "")]


def _capital(text: str) -> str:
    """The first letter upper case, also after a leading "+" ("+maximum Life" ->
    "+Maximum Life")."""
    i = 1 if text.startswith("+") else 0
    return text[:i] + text[i:i + 1].upper() + text[i + 1:]


def _change(text: str) -> str:
    """The rest of a line after its number: "#% increased X" -> "X" (increased is what a
    "%" mod usually says), "+# to X" -> "+X" (flat), "#% reduced X" -> "Reduced X", …"""
    m = re.match(r"^#% increased (.+)$", text)
    if m:
        return m.group(1)
    m = re.match(r"^#% (reduced|more|less|faster|additional) (.+)$", text)
    if m:
        return f"{m.group(1)} {m.group(2)}"
    m = re.match(r"^\+#%? to all (.+)$", text)
    if m:
        return "All " + m.group(1)
    m = re.match(r"^\+#%? to (.+)$", text)
    if m:
        return "+" + _capital(m.group(1))
    m = re.match(r"^#% [Cc]hance to (.+)$", text)
    if m:
        return "Chance to " + m.group(1)
    return re.sub(r"^[+\-]?#%? ", "", text)


def short_mod(text: str, limit: int = LIMIT) -> str:
    """A mod as a short label (module docstring): its first line looked up in
    data/regex_labels.json, else made by the rules; never with a placeholder or a gap
    where a number was."""
    first = text.split(" / ")[0].split("|")[0].strip()
    known = labels().get(first)
    if known:
        return known
    t = first
    for pattern, replacement in _WHOLE:
        if re.search(pattern, t):
            t = re.sub(pattern, replacement, t)
            break
    else:
        for subject, short in _SUBJECTS:
            m = re.match(rf"^{subject} {_VERB} (.+)$", t)
            if m:
                t = f"{short} {_capital(_change(m.group(1)).lstrip('+'))}"
                break
        else:
            t = _change(t)
        for pattern, replacement in _QUALIFIERS:
            t = re.sub(pattern, replacement, t)
    t = re.sub(r"[+\-]?#+%?", " ", t)       # any number left (none in today's data)
    t = re.sub(r"\s+", " ", t).strip(" :,;.")
    for long, short in _SHORTER:
        if len(t) <= limit:
            break
        t = t.replace(long, short)
    if len(t) > limit:                       # a new mod no rule knows: cut at a word
        t = (t[:limit - 1].rsplit(" ", 1)[0] or t[:limit - 1]).rstrip(" ,:;") + "…"
    return _capital(t)


def lead_mods(texts: list[str]) -> str:
    """The first wanted mod's label and how many more there are ("Extra Cold (+2 more)")."""
    texts = [short_mod(t) for t in texts if t]
    texts = [t for t in texts if t]
    if not texts:
        return ""
    return texts[0] + (f" (+{len(texts) - 1} more)" if len(texts) > 1 else "")
