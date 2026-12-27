"""Lines every copy of a unique has, always the same, that the trade site has no stat for
(1.0.16.45): data/fixed_unique_lines.json, made from Path of Building's unique items by
tools/fixed_unique_lines.py. Only of these the price window says "fixed on this unique"; a line
that isn't listed is only one the site can't search. Pure."""
import json
from functools import lru_cache
from pathlib import Path

from ..config.paths import DATA_DIR
from .parser import plain_spaces

DATA = DATA_DIR / "fixed_unique_lines.json"


@lru_cache(maxsize=1)
def _lines(path: Path = DATA) -> dict[str, frozenset[str]]:
    try:
        uniques = json.loads(path.read_text(encoding="utf-8"))["uniques"]
        return {name: frozenset(lines) for name, lines in uniques.items()}
    except (OSError, ValueError, KeyError, AttributeError):
        return {}


def always_there(unique: str | None, line: str) -> bool:
    """`line`: as the item shows it, without roll ranges."""
    return plain_spaces(line).strip() in _lines().get(unique or "", ())
