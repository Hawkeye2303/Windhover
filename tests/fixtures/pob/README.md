# tests/fixtures/pob/

**Reconstructed, not game output.** Items typed from the maintainer's screenshots of Path of
Building's own item tooltip (2026-12-08), used as reference cases for the build comparison's
full stat list (tools/pob_compare.py --tooltip, tests/test_pob.py `RealPobTests`). Plain
format (no `{ … }` headers, no roll ranges): PoB reads it as it is. Kept out of
`tests/fixtures/items/` so the item parser and regex tests don't treat them as real copies.

- `bramble_trail_boots.txt`: Fortress Sabatons; PoB showed EHP, max hits, life, life regen,
  mana, mana regen, energy shield, evasion, evade chance, armour, physical damage reduction,
  cold and lightning res over max, and Dexterity required against the maintainer's Sekhema Sandals.
- `rapture_knuckle_ring.txt`: Gold Ring; in Ring 1 and Ring 2 it drops fire, cold and
  lightning resistance below the cap (−27 % and −58 %), with Strength, Intelligence and
  Presence Radius lines.
- `staff_curse_build.xml` (1.0.2.12): a made-up Witch build, no character's data: a staff in
  each weapon set, Essence Drain switched on for set 1 only and a curse for set 2 only
  (`RealWeaponSetDpsTests`: a set the main skill isn't used with, and an empty set II).
