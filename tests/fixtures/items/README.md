# tests/fixtures/items/

- `advanced/`: **real game output.** Advanced item copies (Ctrl+Alt+C) the user made in
  PoE2 0.5 (Forbidden Rites), 2026-12-05, copied unchanged from `samples/items/` (CRLF
  line endings as on the Windows clipboard; `.gitattributes` keeps them). Item text only:
  no account, character or player names, no chat. This is the parser's reference format.
  `rare_expedition_tablet_gold.txt`, `_vaal_relic.txt`, `_sentries.txt`: the maintainer's three
  tablets with lines the price window couldn't search (2026-12-06, from
  `samples/items/NotFoundLines/`). `seven_league_step.txt`: the maintainer's copy of
  2026-12-26, a unique whose flavour text ends in "- Name, …, Item 202".
  `heart_of_the_well_unrevealed.txt`: the maintainer's copy of 2026-12-27, four desecrated
  mods that aren't revealed yet.
- `from_tooltip/`: **not a game copy** (1.0.2.15). Rebuilt line by line from what the game
  shows, for the price window's Area Level and Skill Level filters, until real copies
  replace them (`docs/pending-tests.md` 1.0.2.15). `djinn_barya.txt`: the Djinn Barya's
  tooltip in the user's screenshot of 2026-12-17 (Area Level 76, Number of Trials 4, its
  lines and flavour text as shown); its `Item Class` and `Rarity` lines are **assumed**
  ("Trial Coins", "Currency": the screenshot's price window showed no "Normal only" chip,
  so not Normal). `rending_staff_soulrend.txt`: a made-up rare Rending Staff (RePoE-fork's
  base list: the base that grants Soulrend) with the user's two lines "Grants Skill: Level 16
  Soulrend" and "Requires: Level 44"; its name, level and mods are invented (the mods in the
  advanced copies' format). No player names.
  `ornate_wombgift.txt` (1.0.6.4): an Ornate Wombgift, **rebuilt** from the maintainer's
  screenshot of 2026-12-18, **not a real copy**: its lines as the tooltip showed them (Item
  Level 74 twice, "Requires 800 Hiveblood", "Can grow into an Amulet on the Genesis Tree");
  `Item Class` and `Rarity` are **assumed** ("Stackable Currency", "Currency": the app had
  priced it on the exchange). No seller or player names.
  `constricting_command_corrupted.txt` (1.0.6.6): a corrupted Constricting Command, **rebuilt**
  from the maintainer's screenshot of 2026-12-18, **not a real copy**: only its line "Require 4
  fewer enemies to be Surrounded" (written with RePoE-fork's roll range, 4(4-2), as the
  advanced copy writes a unique's rolled line) and "Corrupted"; its base (Viper Cap, from the
  trade site's item list), Item Level and modifier header are **assumed**, its other lines left
  out. No seller or player names.
  `heart_of_the_well_revealed.txt`, `rare_gloves_one_unrevealed.txt` (1.0.16.40): **built, not
  real copies**: the unrevealed Heart of the Well with four revealed mods in its place (lines
  from the trade site's stat list, affix names and rolls invented), and
  `advanced/rare_gloves.txt` with its desecrated prefix put back to the unrevealed line.
- `trade_export_unverified/`: **not game output.** Items exported from the trade site by
  a browser extension, i.e. reconstructed text. They look like a plain copy (Ctrl+C: no
  `{ … }` headers, `(implicit)` after lines), but no real plain copy exists to compare
  with (on the maintainer's machine Ctrl+C gives the advanced text too). Used only as extra
  variety and for the best-effort plain-format support; never as the reference.
