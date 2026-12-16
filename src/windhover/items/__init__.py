"""Item text parsing (no Qt, no network).

Parses item copy text into an Item: class, rarity, base type, properties, mods with roll
values. The advanced copy (Ctrl+Alt+C) is the verified reference format; the plain copy is
best effort (see parser.py). Game text rules live in data/item_text.json.
"""
from .model import Item, Mod, Property, Requirements, StatLine
from .parser import ItemParseError, parse_item, parse_stat_line

__all__ = ["Item", "ItemParseError", "Mod", "Property", "Requirements", "StatLine",
           "parse_item", "parse_stat_line"]
