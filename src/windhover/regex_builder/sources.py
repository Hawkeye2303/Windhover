"""The bundled regex data's origin (CLAUDE.md section 4e, docs/regex.md "Own regex data").
No Qt, no network.

One set: data/regex_own/, built by tools/build_regex_data.py from RePoE-fork's PoE2 export
(generator.py); every regex is already unique. Its source.json names the export's version and
date, which the builders' footer, the reads page and About show.
"""
import json
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path

from ..config.paths import DATA_DIR

FOLDER = DATA_DIR / "regex_own"
SOURCE_FILE = FOLDER / "source.json"


@lru_cache(maxsize=2)
def _info(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def info() -> dict:
    return _info(str(SOURCE_FILE))


def date_of(data: dict) -> str:
    """The date of the data's source.json: when RePoE-fork's export was last changed."""
    try:
        return parsedate_to_datetime(data.get("repoe_last_modified", "")).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return "unknown date"


def data_date() -> str:
    return date_of(info())


def version() -> str:
    """The game version RePoE-fork's export names ("" when unknown)."""
    return str(info().get("repoe_version", ""))
