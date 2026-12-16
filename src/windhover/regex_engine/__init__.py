"""Search texts ("regex") for the game's stash search box: waystones, tablets, relics and
other items, one module each, with the interface of docs/regex-engine-spec.md section 6.

Written from docs/regex-engine-spec.md. Reads only files under data/; no Qt, no network.

- common.py: the data files, line keys and rendering, search terms;
- numbers.py: number patterns ("n or more", a set of values);
- lines.py: every line an item of a kind can show, and the shortest unique pieces of a line;
- values.py: a mod's value number at or above a minimum;
- waystone.py, tablet.py, relic.py, item.py: the four builders.
"""
