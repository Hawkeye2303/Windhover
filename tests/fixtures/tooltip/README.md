# Item tooltip fixtures (v0.36.0)

The two items of the maintainer's in-game screenshots of 2026-12-08, as test cases for the one item
tooltip (ui/item_view.py, ui/item_card.py):

- `bramble_mitts.pob.txt`, `drillneck.pob.txt`: Path of Building's own item text of the two
  items, copied from the maintainer's build file (the "Unique ID" lines removed).
- `trade_items.json`: the same two items in the trade site's fetch format
  (`result[].item`), written by hand from the screenshots and the verified format of the
  saved fetches (docs/research/trade-api.md section 11). Not a real fetch: the picture links
  are made up (`web.poecdn.com/gen/image/test/...`), the tiers are the screenshot's.
