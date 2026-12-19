"""Build the trade search from the price window's state (step 3 of the price checker).

Input: the parsed item and the PriceView the user toggled/edited (ui/price_view.py: pure
data, no Qt). Output: a pricing.trade.TradeQuery, or None for items priced on the
Currency Exchange (never a trade search, CLAUDE.md 4d). Nothing here sends anything:
"Open in browser" uses TradeClient.open_in_browser_url, inline results come in step 4.

What goes in:
- uniques: name + base type (an unidentified unique: the unique picked for it, 1.0.1.6;
  none picked: base type + rarity unique, every unique of the base); others: base type,
  or the item class's category when the class chip says so (rarity "nonunique"; a magic
  or normal item with its Magic only / Normal only chip on: "magic" / "normal",
  v0.79.27; an unidentified rare: "rare", 1.0.1.1); gems: name;
- chips: item level / quality (type_filters), sockets (equipment_filters.rune_sockets),
  gem level (misc_filters), waystone tier (map_filters, exact), flags (misc_filters);
  1.0.2.15: required level (req_filters.lvl), area level (misc_filters.area_level), both
  min (trade_matching.json "number_filters"), and a granted skill's level as its stat's min
  ("Grants Skill: Level # Soulrend" = skill.soulrend, "granted_skill"); 1.0.3.1: these five
  level chips (item, gem, required, area, skill level) send a floor and a ceiling, each
  only when set (RangeError, never sent, when the floor is above the ceiling);
- an identified magic, rare or unique item: misc_filters.identified true (1.0.1.3;
  uniques since 1.0.1.11, so a unique's name search no longer mixes in unidentified copies
  with unknown rolls; an unidentified one has the Unidentified chip, which sends false);
- ticked rows: stats with min/max ('reduced' lines negated for their 'increased' stat),
  waystone properties as map_filters; a row whose text fits several stats as a count group
  of its own, "at least 1 of these", each stat with the row's min/max (UNVERIFIED);
- status: instant buyout ("securable") or instant buyout and in person ("available");
- collapse (v0.77.0, Settings, on by default): the site's own "Collapse Listings by
  Account" (trade_filters.collapse = "true", listed in the site's /data/filters), so one
  seller's many copies don't fill the list and the estimate.
"""
from ..items import Item
from ..ui.price_view import RARITY_ONLY, PriceView
from .stat_match import MatchingRules
from .trade import StatFilter, StatGroup, TradeQuery

STATUS_INSTANT = "securable"
STATUS_ANY_ONLINE = "available"
IDENTIFIABLE = ("Magic", "Rare", "Unique")
"""Rarities whose identified copies are searched with misc_filters.identified true
(1.0.1.3; uniques since 1.0.1.11: their name search also found unidentified copies, whose
rolls are unknown). Normal items and gems have nothing to identify."""


def _stat_filter(stat_id: str, low, high) -> StatFilter:
    """The stat as the site lists it. 1.0.8.6: an id with a choice built in,
    '<stat>|<choice>' ('Allocates <notable>', 'Grants Lesser Bewitchment Affinity'
    explicit.stat_1867001943|19, 'Legacy of Basalt'), is sent whole, as /data/stats lists it
    and as the site's own listings name the mod (their `hash` and `extended.hashes`:
    "explicit.stat_264262054|2"). Until 1.0.8.5 it was split into the stat and
    {"option": <choice>}, an id the site's list doesn't have: its search page showed
    "Unavailable Stat" and found nothing (the user's Pale Sovereign's Demand, 2026-12-19;
    docs/research/trade-api.md 9)."""
    return StatFilter(stat_id, min=low, max=high)


def _range(row_min, row_max, negate: bool):
    if negate:
        return (-row_max if row_max is not None else None,
                -row_min if row_min is not None else None)
    return row_min, row_max


class RangeError(ValueError):
    """A ticked level chip's min is above its max: that search is never sent (1.0.3.1)."""


LEVEL_FILTERS = {"ilvl": ("type_filters", "ilvl"), "gem_level": ("misc_filters", "gem_level")}
"""1.0.3.1: the level chips with a fixed filter (the others: rules.number_filters, and a
granted skill's level, a stat)."""


def _level_range(query, chip, rules: MatchingRules) -> None:
    """A level chip's floor and ceiling, each only when set; neither: nothing sent."""
    low, high = chip.value, chip.max_value
    if low is not None and high is not None and low > high:
        raise RangeError(f"{chip.options[0]}: the min is above the max")
    if low is None and high is None:
        return
    if chip.key.startswith("skill:"):   # 1.0.2.15: a granted skill's level, a stat
        query.add_stat(_stat_filter(chip.key[6:], low, high))
        return
    where = LEVEL_FILTERS.get(chip.key) or rules.number_filters.get(chip.key)
    if where is not None:   # never a guessed id: the data file's or a fixed known one
        query.set_range(where[0], where[1], min=low, max=high)


def build_query(item: Item, view: PriceView, rules: MatchingRules,
                status: str = STATUS_INSTANT, collapse: bool = False) -> TradeQuery | None:
    if view.exchange is not None:
        return None
    query = TradeQuery(status=status)
    if collapse:
        query.set_option("trade_filters", "collapse", "true")
    unidentified = "unidentified" in item.flags
    # a base type the site doesn't list is never sent (v0.25.4): the site refuses it
    base = None if view.base_unknown else item.base_type
    category = view.category or rules.categories.get(item.item_class or "")
    unique_name = view.picked if unidentified else item.name
    if item.rarity == "Unique" and unique_name:
        # an unidentified unique searched as the unique picked for it (1.0.1.6): by name
        # with the Unidentified chip's identified false, so its unidentified copies only
        # (the trade site finds them by name: docs/research/trade-api.md, 2026-12-16)
        query.name, query.type = unique_name, base
    elif item.rarity == "Gem" and base:
        query.type = base
    elif item.rarity == "Gem":
        if category:
            query.category(category)
    else:
        class_chip = view.chip("class")
        if base is None or (class_chip is not None and class_chip.mode == "cycle"
                            and class_chip.choice == 1):
            if category:
                query.category(category)
        else:
            query.type = base
        rarity_chip = view.chip("rarity")   # Magic only / Normal only (v0.79.27)
        if (rarity_chip is not None and rarity_chip.enabled
                and item.rarity in RARITY_ONLY):
            query.rarity(RARITY_ONLY[item.rarity][0])
        elif item.rarity == "Currency":
            pass   # 1.0.6.4: a currency-frame item off the exchange (a Wombgift) is searched by
            # its type alone; "nonunique" may not take currency items, and no id is guessed
        elif item.rarity == "Rare" and unidentified:
            # 1.0.1.1: an unidentified rare is priced against unidentified rares only;
            # "nonunique" pulled in unidentified magic items of the same base
            query.rarity("rare")
        else:
            query.rarity("unique" if item.rarity == "Unique" else "nonunique")
    if item.rarity in IDENTIFIABLE and not unidentified:
        # 1.0.1.3: an identified magic or rare item is priced against identified ones;
        # without it a base search also found unidentified copies (a mod-less listing
        # of the same base, often cheaper). 1.0.1.11: an identified unique too, its name
        # search included (unidentified copies have unknown rolls)
        query.set_option("misc_filters", "identified", True)
    tier_rule = rules.flags.get("unidentified_tier") or {}
    unid_chip = view.chip("flag:unidentified")
    if (unidentified and item.unidentified_tier is not None and tier_rule.get("verified")
            and unid_chip is not None and unid_chip.enabled):
        # 1.0.1.5: off until a real copy confirms the tier line (trade_matching.json)
        query.set_range("misc_filters", tier_rule.get("filter", "unidentified_tier"),
                        min=item.unidentified_tier, max=item.unidentified_tier)

    for chip in view.chips:
        if chip.key.startswith("flag:"):
            flag = rules.flags.get(chip.key[5:])
            if not flag:
                continue
            if chip.mode == "cycle":   # three-way: has it / doesn't / any (no filter)
                if not chip.is_any:
                    query.set_option("misc_filters", flag["filter"], chip.choice == 0)
            elif chip.enabled:
                query.set_option("misc_filters", flag["filter"], flag["mode"] != "no")
            continue
        if chip.enabled and chip.span is not None:   # 1.0.3.1: a level chip's range
            _level_range(query, chip, rules)
            continue
        if not chip.enabled or chip.value is None:
            continue
        if chip.key == "ilvl":
            query.set_range("type_filters", "ilvl", min=chip.value)
        elif chip.key == "quality":
            query.set_range("type_filters", "quality", min=chip.value)
        elif chip.key == "sockets":
            query.set_range("equipment_filters", "rune_sockets", min=chip.value)
        elif chip.key == "gem_level":
            query.set_range("misc_filters", "gem_level", min=chip.value)
        elif chip.key == "tier":
            query.set_range("map_filters", "map_tier", min=chip.value, max=chip.value)
        elif chip.key in rules.number_filters:   # 1.0.2.15: area_level, req_level
            group, key = rules.number_filters[chip.key]
            query.set_range(group, key, min=chip.value)
        elif chip.key.startswith("skill:"):   # 1.0.2.15: a granted skill's level, a stat
            query.add_stat(_stat_filter(chip.key[6:], chip.value, None))

    for row in view.rows:
        if not row.enabled or not row.searchable:
            continue
        if row.filter is not None:
            group, key = row.filter
            query.set_range(group, key, min=row.min, max=row.max)
        else:
            low, high = _range(row.min, row.max, row.negate)
            if row.count_group:   # the text fits several stats: at least one of them
                query.stats.append(StatGroup("count", [_stat_filter(i, low, high)
                                                       for i in row.stat_ids], min=1))
            else:
                query.add_stat(_stat_filter(row.search_id, low, high))   # fractured only:
                # search_id is its fractured id
    return query
