# data/

Game-dependent data files (JSON/YAML): item classes, stat/mod mappings, pseudo stat
definitions, later the "valuable mods" list. Kept out of code so they can be fixed
quickly after patches (PoE2 1.0 launches 2026-12-11).

Sources must be official APIs or established community data, never datamined game files.

- `regex_own/`: our regex data for the Regex builders (waystone, tablet, relic and item mods
  with our regexes, base names, every line of those kinds), built by
  `tools/build_regex_data.py` from RePoE-fork's PoE2 export (`source.json` says which and
  when). Game text belongs to Grinding Gear Games.
- `launch_refresh.json`: the checks of `tools/launch_refresh.py` (names each refreshed list must
  still contain, how much a count may shrink, the regex tests to run, download sizes to show).
  `docs/game-data.md` lists every piece of game data and how it is refreshed.
