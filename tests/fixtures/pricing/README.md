# tests/fixtures/pricing/

- `ninja_*.json`: **recorded** poe.ninja public economy responses (2026-12-04 23:50 UTC,
  league Forbidden Rites), trimmed to a few lines. Public price data, no personal data.
- `trade_*.json`: **fake** trade site responses, written by hand in the shapes Exiled
  Exchange 2's code reads (see docs/research/trade-api.md). No request was made to the
  trade API to produce them; names and ids are invented. Replace them with sanitised
  recordings (strip account and character names) once real responses exist.
- `trade_fetch_wearable.json`, the Sacrosanctum (1.0.0.33): its Fox Idol line moved to 1.0's
  wording ("Other Idols socketed in this item gain the benefits of their Bonded modifiers",
  hash kept). PoB 0.26.0 rebuilds a listing's rune lines from its own rune data and drops a
  rune whose line it can't trace, as it did with the pre-1.0 "Idols socketed …".
- `cx_digest_real.json`: **recorded** GGG Currency Exchange digest (hour 1796425200,
  fetched 2026-12-05 00:16 UTC from web.poecdn.com), trimmed to 8 markets; public
  market data, private leagues left out.
- `cx_digest.json`: **fake** digest for edge cases (bridge pricing, unnamed ids).
- `trade_stats_subset.json`: **real** entries of the trade site's public `/data/stats` list
  (downloaded 2026-12-05 with tools/trade_data.py), only those the item fixtures match plus
  their '(Local)' twins and the pseudo stats; written by tools/trade_stats_fixture.py.
  1.0.2.15: the `skill` group's entries `skill.soulrend`, `skill.chaosbolt`,
  `skill.lightning_bolt` and `skill.unique_breach_lightning_bolt` (the two Lightning Bolt
  ids share one text), copied from the list downloaded 2026-12-13, for the price window's
  Skill Level chip (the tool keeps entries an earlier subset had).
  1.0.16.40: the three `pseudo_number_of_unrevealed_…` entries, copied from the same list.
- `trade_item_unrevealed.json`: **real**, the item part of one listing of an unrevealed Heart of
  the Well (a search of 2026-12-27); ids, price note and everything about the seller left out.
- `trade_filters_subset.json`: **real** entries of the trade site's public `/data/filters`
  list (downloaded 2026-12-13 by Settings → Update trade data): the whole `req_filters`
  group and `misc_filters`' `gem_level` and `area_level`, unchanged (1.0.2.15:
  `tests/test_query_builder.py` checks the price window's filter ids against it).
