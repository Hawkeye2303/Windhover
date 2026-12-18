"""What the character picker shows (feature/char-suggestions, docs/discord-presence.md "The
character picker"): My characters grouped by league (the current league first), "Seen in
your log" and the hidden names, built from what the app already holds (the settings, the
character scan's stored level chains and namings). No Qt, no reading of the log.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .character_scan import LevelChain, rank
from .leagues import EARLIER

UNKNOWN_LEAGUE = "League unknown"
"""The group of characters never seen levelling in the log (added by hand) and not picked."""


@dataclass(frozen=True)
class CharacterRow:
    name: str
    mine: bool
    char_class: str = ""
    level: int | None = None
    league: str = ""          # the user's pick, else the guess ("" = unknown)
    picked: bool = False      # the league is the user's own pick
    last_seen: datetime | None = None
    chain: str = ""           # "levelled here from 2 to 31, every level"
    sessions: int = 0
    likely: bool = False
    reading: bool = False     # its whole-log read runs now ("reading your log…")

    @property
    def headline(self) -> str:
        if self.level is None:
            return ""
        return f"Level {self.level} {self.char_class}".rstrip()


@dataclass(frozen=True)
class CharacterView:
    groups: tuple[tuple[str, tuple[CharacterRow, ...]], ...]   # (league, My characters in it)
    seen: tuple[CharacterRow, ...]
    hidden: tuple[tuple[str, bool], ...]   # (name, being read)
    leagues: tuple[str, ...]               # the league drop-down's choices
    current: str                           # the current league ("" = none)

    @property
    def count(self) -> int:
        return sum(len(rows) for _league, rows in self.groups)


def league_of(name: str, picks, chains: dict, guess) -> tuple[str, bool]:
    """(league, picked): the user's pick wins; else the guess from its first level-up."""
    picked = picks(name)
    if picked:
        return picked, True
    chain = chains.get(name.casefold())
    return guess(chain.first_at if chain is not None else None), False


def build(my_names, picks, chains: dict[str, LevelChain], named_at: dict, hidden, reading,
          guess, choices, current: str | None) -> CharacterView:
    """`picks(name)`: the user's league pick or ""; `chains`: every stored level chain
    (casefolded name → LevelChain); `named_at`: My characters' last naming (casefolded →
    datetime); `guess(first_seen)`: leagues.guess_league; `choices`: the leagues to offer."""
    reading_keys = {n.casefold() for n in reading}
    mine_keys = {n.casefold() for n in my_names}
    hidden_keys = {n.casefold() for n in hidden}
    current = current or ""

    def row(name: str, mine: bool) -> CharacterRow:
        key = name.casefold()
        chain = chains.get(key)
        league, picked = league_of(name, picks, chains, guess)
        seen_at = [t for t in (chain.last_at if chain else None, named_at.get(key)) if t]
        return CharacterRow(
            name, mine, chain.char_class if chain else "", chain.high if chain else None,
            league, picked, max(seen_at) if seen_at else None,
            chain.chain_text() if chain else "", chain.sessions if chain else 0,
            bool(chain and chain.likely_yours), key in reading_keys)

    mine = [row(n, True) for n in my_names]
    order = [current] if current else []
    order += [c for c in choices if c not in order and c != EARLIER]
    order += [EARLIER]

    def place(league: str) -> tuple:
        if not league:
            return (2, 0)
        return (0, order.index(league)) if league in order else (1, league.casefold())

    groups: dict[str, list[CharacterRow]] = {}
    for r in sorted(mine, key=lambda r: place(r.league)):
        groups.setdefault(r.league or UNKNOWN_LEAGUE, []).append(r)
    seen_chains = sorted((c for k, c in chains.items()
                          if k not in mine_keys and k not in hidden_keys and c.levels), key=rank)
    seen = [row(c.name, False) for c in seen_chains]
    # a name shown again: its row waits in Seen until its read is done
    seen += [CharacterRow(n, False, reading=True) for n in reading
             if n.casefold() not in mine_keys and n.casefold() not in hidden_keys
             and n.casefold() not in chains]
    offered = list(dict.fromkeys([*([current] if current else []), *choices, EARLIER]))
    return CharacterView(tuple((k, tuple(v)) for k, v in groups.items()), tuple(seen),
                         tuple((n, n.casefold() in reading_keys) for n in hidden),
                         tuple(offered), current)


def ordered_for_playing_as(my_names, league_of_name, current: str | None) -> list[str]:
    """"Playing as": the current league's characters first, each group in My characters'
    order."""
    if not current:
        return list(my_names)
    return sorted(my_names, key=lambda n: league_of_name(n) != current)
