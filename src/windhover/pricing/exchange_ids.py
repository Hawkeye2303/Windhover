"""Which Currency Exchange id an item has (None = not traded on the exchange).

Rule (CLAUDE.md 4d): anything traded on the Currency Exchange is priced there, never with
a trade search. Matching (docs/research/trade-api.md section 8):
1. rules in data/pricing.json `id_rules` (per-level items: uncut gems, Thaumaturgic Flux);
   a level outside a rule's `verified` list is used but marked unverified;
2. the copied name in data/currency_names.json (from tools/update_currency_names.py), or
   userdata/currency_names.json when Settings → Update item names made a newer one;
3. names added by hand in `manual_names` (ids the wiki doesn't name, e.g. Expedition Logbook);
4. no id, but listed in the trade site's exchange catalogue (/data/static, downloaded by the
   user) outside `catalogue_exclude_groups` (Waystones): an exchange item whose id we don't
   know yet. It gets the exchange layout with "no exchange price known yet", never a trade
   search (decided by the maintainer 2026-12-05).
Before all of these, `trade_search_names` (1.0.6.4): whole-name patterns never priced on the
exchange although the names file and the catalogue list them (Wombgifts: listed on the trade
site as items with an item level); they get a trade search.
"""
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ..config.paths import DATA_DIR

PRICING_FILE = DATA_DIR / "pricing.json"


def trade_search_patterns(cx: Mapping) -> tuple[re.Pattern, ...]:
    """pricing.json's `trade_search_names` (1.0.6.4), compiled."""
    return tuple(re.compile(p) for p in cx.get("trade_search_names", ()))


def _trade_only(patterns: Iterable[re.Pattern], name: str) -> bool:
    return any(p.fullmatch(name) for p in patterns)


@dataclass(frozen=True)
class ExchangeMatch:
    id: str
    verified: bool = True
    """False: the id follows a rule's pattern but was never seen in real exchange data."""
    any_rarity: bool = False
    """Mapped by hand for every rarity (`manual_names`, e.g. every Expedition Logbook is the
    one exchange item, decided by the maintainer 2026-12-05). Otherwise magic, rare and unique
    items are never priced on the exchange."""
    known: bool = True
    """False: in the exchange catalogue, but its exchange id isn't known (id is empty)."""


@dataclass(frozen=True)
class IdRule:
    pattern: re.Pattern
    template: str
    verified: frozenset[str] | None
    """Values of {1} seen in real data; None = all verified."""


@dataclass(frozen=True)
class ExchangeIds:
    by_name: dict[str, str]
    rules: tuple[IdRule, ...]
    manual: frozenset[str] = frozenset()
    trade_only: tuple[re.Pattern, ...] = ()
    """1.0.6.4: names never priced on the exchange (pricing.json `trade_search_names`)."""

    @classmethod
    def from_file(cls, path: Path = PRICING_FILE,
                  names_path: Path | None = None) -> "ExchangeIds":
        """names_path: the names file in use (default: data/currency_names.json; the app
        passes the user's updated copy when it is newer, names_update.names_file_in_use)."""
        cx = json.loads(path.read_text(encoding="utf-8"))["currency-exchange"]
        names_path = names_path or path.parent / cx["names_file"]
        try:
            names = json.loads(names_path.read_text(encoding="utf-8"))["names"]
        except FileNotFoundError:   # not generated yet (1.0.1.46, as PricingConfig.from_file)
            names = {}
        trade_only = trade_search_patterns(cx)
        by_name = {name: item_id for item_id, name in names.items()
                   if not _trade_only(trade_only, name)}
        manual = {k: v for k, v in cx.get("manual_names", {}).items() if not k.startswith("_")}
        by_name.update(manual)
        rules = []
        for r in cx.get("id_rules", {}).get("rules", []):
            verified = r.get("verified", "all")
            rules.append(IdRule(re.compile(r["pattern"]), r["id"],
                                None if verified == "all" else frozenset(map(str, verified))))
        return cls(by_name, tuple(rules), frozenset(manual), trade_only)

    def only_on_the_trade_site(self, name: str) -> bool:
        return _trade_only(self.trade_only, name)

    def match(self, name: str) -> ExchangeMatch | None:
        """The exchange id for an item's name (its base type for currency-like items)."""
        if _trade_only(self.trade_only, name):
            return None
        for rule in self.rules:
            if m := rule.pattern.fullmatch(name):
                value = m.group(1)
                return ExchangeMatch(rule.template.replace("{1}", value),
                                     rule.verified is None or value in rule.verified)
        item_id = self.by_name.get(name)
        return ExchangeMatch(item_id, any_rarity=name in self.manual) if item_id else None

    def find(self, name: str) -> str | None:
        match = self.match(name)
        return match.id if match else None


@dataclass(frozen=True)
class ExchangeCatalogue:
    """The trade site's exchange catalogue (/data/static, userdata/trade_data/static.json):
    which names are traded on the Currency Exchange, and the price currencies' names."""
    names: frozenset[str]
    currencies: dict[str, str]
    """Trade-site currency id ('exalted') -> name ('Exalted Orb'), from the Currency group."""

    @classmethod
    def from_data(cls, data: Mapping, exclude_groups: Iterable[str] = (),
                  trade_only: Iterable[re.Pattern] = ()) -> "ExchangeCatalogue":
        """trade_only: names left out though listed (1.0.6.4, `trade_search_names`)."""
        names, currencies = set(), {}
        trade_only = tuple(trade_only)
        excluded = set(exclude_groups)
        for group in data.get("result") or ():
            for entry in group.get("entries") or ():
                text = entry.get("text")
                if not text:
                    continue
                if group.get("id") not in excluded and not _trade_only(trade_only, text):
                    names.add(text)
                if group.get("id") == "Currency" and entry.get("id"):
                    currencies[entry["id"]] = text
        return cls(frozenset(names), currencies)

    @classmethod
    def from_file(cls, path: Path, pricing_file: Path = PRICING_FILE) -> "ExchangeCatalogue":
        cx = json.loads(pricing_file.read_text(encoding="utf-8"))["currency-exchange"]
        return cls.from_data(json.loads(path.read_text(encoding="utf-8")),
                             cx.get("catalogue_exclude_groups", ()), trade_search_patterns(cx))

    def match(self, name: str) -> ExchangeMatch | None:
        """An exchange item without a known id (ExchangeIds found none)."""
        return ExchangeMatch("", known=False) if name in self.names else None
