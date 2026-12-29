"""The regex data's origin (CLAUDE.md section 4e, docs/regex.md "Own regex data").
No Qt, no network.

One set, built from RePoE-fork's PoE2 export (generator.py): the shipped data/regex_own/ or the
player's own (../regex_data.py decides); every regex is already unique. Its source.json names the
export's version and date, which the builders' footer, the reads page and About show.
"""
from .. import regex_data

FOLDER = regex_data.DATA.shipped


def info() -> dict:
    shown = regex_data.DATA.shown()
    return shown.source if shown is not None else {}


def date_of(data: dict) -> str:
    """The date of the data's source.json: when RePoE-fork's export was last changed."""
    when = regex_data.exported(data)
    return "unknown date" if when == regex_data.NEVER else when.date().isoformat()


def data_date() -> str:
    return date_of(info())


def version() -> str:
    """The game version RePoE-fork's export names ("" when unknown)."""
    return str(info().get("repoe_version", ""))
