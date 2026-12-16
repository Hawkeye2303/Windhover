# tests/fixtures/

Small, **sanitised** log and item-text snippets for tests. Never copy real lines from
samples/ here unchanged: strip character names, chat, whispers and other players' names.

`well_of_souls_arena.txt` (1.0.1.17): real lines of five visits to the Well of Souls' arena,
copied with only the line kinds the tests need (area, scene, loading screen, focus, the
notices, Kulemak's and the Lurking Creature's lines): no chat, character names, guild or
server addresses (`tests/test_tracker.py` checks).

- `items/advanced/oros_sacrifice_built.txt` (1.0.1.19): Oro's Sacrifice, **built** from a player's trade-site screenshot, not copied from the game: the advanced copy's layout follows the other unique weapons, the rolls are written without ranges, and the screenshot's "Bejewelled" line under the granted skill is left out (where the game prints it is unknown).
