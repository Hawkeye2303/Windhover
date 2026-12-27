# tests/fixtures/

Small, **sanitised** log and item-text snippets for tests. Never copy real lines from
samples/ here unchanged: strip character names, chat, whispers and other players' names.

`well_of_souls_arena.txt` (1.0.1.17): real lines of five visits to the Well of Souls' arena,
copied with only the line kinds the tests need (area, scene, loading screen, focus, the
notices, Kulemak's and the Lurking Creature's lines): no chat, character names, guild or
server addresses (`tests/test_tracker.py` checks).

- `items/unique_named_enchant.txt` (1.0.16.45): the maintainer's copy of a corrupted Headhunter (item text only).
- `items/advanced/oros_sacrifice_built.txt` (1.0.1.19): Oro's Sacrifice, **built** from a player's trade-site screenshot, not copied from the game: the advanced copy's layout follows the other unique weapons, the rolls are written without ranges, and the screenshot's "Bejewelled" line under the granted skill is left out (where the game prints it is unknown).
- `items/advanced/oros_sacrifice_corrupted_built.txt` (1.0.4.3): a corrupted Oro's Sacrifice, **rebuilt** from the maintainer's screenshot of the price window, **not a real copy**: the layout of `oros_sacrifice_built.txt` and `atziris_rule.txt` (a real corrupted unique), the rolls without ranges except the two lines the screenshot showed in the game's "value(fixed value)" form, "Gain 13(12)% …" and "every 1.2(1) seconds …"; the fire damage and attack speed worked out to its Elemental DPS 556.3; "Bejewelled" left out as in the other. Replace it with a real Ctrl+Alt+C copy when one arrives.
