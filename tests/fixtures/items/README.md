# tests/fixtures/items/

- `advanced/`: **real game output.** Advanced item copies (Ctrl+Alt+C) the user made in
  PoE2 0.5 (Forbidden Rites), 2026-12-05, copied unchanged from `samples/items/` (CRLF
  line endings as on the Windows clipboard; `.gitattributes` keeps them). Item text only:
  no account, character or player names, no chat. This is the parser's reference format.
  `rare_expedition_tablet_gold.txt`, `_vaal_relic.txt`, `_sentries.txt`: the maintainer's three
  tablets with lines the price window couldn't search (2026-12-06, from
  `samples/items/NotFoundLines/`).
- `trade_export_unverified/`: **not game output.** Items exported from the trade site by
  a browser extension, i.e. reconstructed text. They look like a plain copy (Ctrl+C: no
  `{ … }` headers, `(implicit)` after lines), but no real plain copy exists to compare
  with (on the maintainer's machine Ctrl+C gives the advanced text too). Used only as extra
  variety and for the best-effort plain-format support; never as the reference.
