"""The item builder tab (CLAUDE.md section 4e, "Regex builder, items").

Options: the item class (the classes in the game; with "Show unreleased" also the
classes and bases not in the game yet, data/regex_item.json) and Rare / Magic.
- Rare: the class's mods under Prefixes, Suffixes, Corruption and Unique mods, want or
  exclude, with an optional minimum value; the match switch "Want all" (the
  default) / "Want any" / "Prefix + suffix".
- Magic: a base, the class's prefix and suffix tiers by affix name (the name line of a magic
  item, "Hale Gold Ring of the Brute"), want or exclude; "Need prefix and suffix", "Open affix
  counts" and "Similar bases too".
The regex logic is our engine's (regex_builder/engines.py). Built on the first click on its entry; the data
(~7 MB) loads then.
"""
from PySide6.QtCore import Qt

from ...regex_builder import engines
from ..widgets import SearchDropDown
from .regex_builder import BuilderPage, ChipChoice, ModSpec, OptionForm, chip, searched_as

KIND = {"prefix": "Prefix", "suffix": "Suffix", "corrupted": "Corruption",
        "unique": "Unique mod"}
RARE_MATCH = [("all", "Want all"), ("any", "Want any"), ("prefix_suffix", "Prefix + suffix")]
UNRELEASED_TIP = ("Also item classes and bases that aren't in the game yet (Daggers, Swords, "
                  "Axes, Flails, Claws, Traps and some bases). The game's data lists them; the trade "
                  "site has none of their bases, or only placeholder uniques. 1.0 may add "
                  "them.")
UNRELEASED_ITEM_TIP = "Not in the game yet (shown because “Show unreleased” is on)"


class ItemBuilder(BuilderPage):
    title = "Item regex"
    default_name = "Items"
    kind = "Item"
    values_enabled = True
    match_options = RARE_MATCH
    match_tip = ("All: an item needs every wanted mod. Any: at least one. Prefix + suffix: "
                 "one of the wanted prefixes and one of the wanted suffixes.")
    too_long_hint = " Pick fewer mods, or leave out minimum values."

    def load_data(self) -> None:
        self.engine = engines.module("item")
        self.data = self.engine.load()
        self.sections = self.data.rules.get("sections", {})
        self.section_tips = self.data.rules.get("section_tips", {})

    def data_date(self) -> str:
        return self.data.data_date

    def mods_heading(self) -> str:
        return "Mods"

    # ---- options ----

    def build_options(self, form: OptionForm) -> bool:
        self.item_class = SearchDropDown()
        self.item_class.setMinimumWidth(180)
        self.item_class.setToolTip("The item classes that are in the game. Click the "
                                   "arrow, or click and type to narrow the list.")
        self.unreleased = chip("Show unreleased", UNRELEASED_TIP)
        self._fill_classes()
        self.rarity = ChipChoice([("rare", "Rare"), ("magic", "Magic")])
        self.rarity.setToolTip("Rare: search the mods' text. Magic: search the affix names "
                               "in the item's name.")
        self.base = SearchDropDown()
        self.base.setMinimumWidth(180)
        self.base.setToolTip("The base type in the magic item's name. Click the arrow, or "
                             "click and type to narrow the list.")
        self.both = chip("Need prefix and suffix",
                         "Only items with one of the wanted prefixes and one of the wanted "
                         "suffixes (“only if both”).")
        self.open_affix = chip("Open affix counts",
                               "An item with an empty prefix or suffix slot also matches.")
        self.similar = chip("Similar bases too",
                            "Also items of the class's other bases with as many words and "
                            "the same last word (e.g. other “… Ring”s).")
        # wrapping rows: a narrow column wraps them, nothing is cut (v0.24.1, v0.33.0)
        form.add_row("Class", self.item_class, self.unreleased)
        form.add_row("Rarity", self.rarity)
        self.base_label, self.base_row = form.add_row("Base", self.base)
        self.match_label, self.match_row = form.add_row(
            "Match", self.both, self.open_affix, self.similar)
        self._fill_bases()
        self.item_class.currentIndexChanged.connect(lambda _i: self._class_changed())
        self.rarity.changed.connect(self._rarity_changed)
        self.base.currentIndexChanged.connect(self._changed)
        self.unreleased.toggled.connect(self._unreleased_toggled)
        for button in (self.both, self.open_affix, self.similar):
            button.toggled.connect(self._changed)
        return True

    def _magic_widgets(self):
        return [self.base_label, self.base, self.both, self.open_affix, self.similar,
                self.base_row, self.match_label, self.match_row]

    def _show_mode(self) -> None:
        magic = self.is_magic
        for widget in self._magic_widgets():
            widget.setVisible(magic)
        if hasattr(self, "match"):
            self.match.setVisible(not magic)
        self._values_shown = not magic
        self.sync_values_note()

    @property
    def is_magic(self) -> bool:
        return self.rarity.value() == "magic"

    @property
    def show_unreleased(self) -> bool:
        return self.unreleased.isChecked()

    def _fill_classes(self) -> None:
        """The class list: released classes, and with "Show unreleased" the others too
        (marked in their tooltip). Keeps the chosen class when it is still listed."""
        current = self.item_class.currentText()
        names = self.data.class_names(self.show_unreleased)
        self.item_class.blockSignals(True)
        self.item_class.clear()
        for index, name in enumerate(names):
            self.item_class.addItem(name)
            if not self.data.classes[name].released:
                self.item_class.setItemData(index, UNRELEASED_ITEM_TIP, Qt.ItemDataRole.ToolTipRole)
        self.item_class.setCurrentIndex(names.index(current) if current in names else 0)
        self.item_class.blockSignals(False)
        self.item_class.setCurrentIndex(self.item_class.currentIndex())

    def _fill_bases(self) -> None:
        current = self.base.currentText()
        self.base.blockSignals(True)
        self.base.clear()
        cls = self.data.classes.get(self.item_class.currentText())
        bases = cls.shown_bases(self.show_unreleased) if cls else []
        for index, base in enumerate(bases):
            self.base.addItem(base)
            if base in cls.unreleased_bases:
                self.base.setItemData(index, UNRELEASED_ITEM_TIP, Qt.ItemDataRole.ToolTipRole)
        if current in bases:
            self.base.setCurrentIndex(bases.index(current))
        self.base.blockSignals(False)
        self.base.setCurrentIndex(self.base.currentIndex())

    def _unreleased_toggled(self, _on: bool) -> None:
        before = self.item_class.currentText()
        self._fill_classes()
        if self.item_class.currentText() != before:   # its class was hidden: a new class
            self._class_changed()
        else:
            self._fill_bases()
            self._changed()

    def _class_changed(self) -> None:
        self._fill_bases()
        self._rebuild_mods()

    def _rarity_changed(self) -> None:
        self._rebuild_mods()

    def _rebuild_mods(self) -> None:
        self._show_mode()
        if hasattr(self, "mods"):
            self.mods.set_mods(self.mod_specs())
            self._changed()

    # ---- mods ----

    def mod_specs(self) -> list[ModSpec]:
        self._show_mode()
        cls = self.data.classes.get(self.item_class.currentText())
        if cls is None:
            return []
        return self._magic_specs(cls) if self.is_magic else self._rare_specs(cls)

    def _rare_specs(self, cls) -> list[ModSpec]:
        order = {c: i for i, c in enumerate(self.sections)}
        specs = []
        for mod in cls.mods:
            section = self.sections.get(mod.category, mod.category.capitalize())
            tiers = "\n".join(f"  T{t.tier} {t.name + ': ' if t.name else ''}{t.text}"
                              for t in mod.tiers[:12])
            more = f"\n  … {len(mod.tiers) - 12} more" if len(mod.tiers) > 12 else ""
            extra = self.section_tips.get(mod.category, "")
            tip = (f"{mod.text}\n{KIND.get(mod.category, section)}"
                   f"{' · ' + extra if extra else ''}\n"
                   + (f"Tiers:\n{tiers}{more}\n" if tiers else "")
                   + searched_as(mod))
            names = " ".join(t.name for t in mod.tiers if t.name)
            specs.append((order.get(mod.category, 99), mod.desc.lower(),
                          ModSpec(mod.key, mod.text, tip, section, mod.value_range,
                                  f"{mod.regex} {names}")))
        return [s for _, _, s in sorted(specs, key=lambda s: (s[0], s[1]))]

    def _magic_specs(self, cls) -> list[ModSpec]:
        specs = []
        for category in ("prefix", "suffix"):
            section = self.sections.get(category, category.capitalize())
            for mod in sorted((m for m in cls.mods if m.category == category),
                              key=lambda m: m.desc.lower()):
                for tier in sorted(mod.tiers, key=lambda t: t.tier):
                    if not tier.name:
                        continue
                    pattern = f"^{tier.name}" if category == "prefix" else f"{tier.name}$"
                    tip = (f"{tier.name}: {tier.text}\n{KIND[category]}"
                           f" · tier {tier.tier} of {len(mod.tiers)} ({mod.text})\n"
                           f"Searched as: {pattern} (in the item's name)")
                    specs.append(ModSpec((category, tier.name),
                                         f"{tier.name}  ·  {tier.text}  ·  T{tier.tier}", tip,
                                         section, None, mod.desc))
        # one row per affix name (two mods can share a name)
        seen, unique = set(), []
        for spec in specs:
            if spec.key not in seen:
                seen.add(spec.key)
                unique.append(spec)
        return unique

    # ---- the regex ----

    def read_choices(self):
        magic = self.is_magic
        return self.engine.Picks(
            item_class=self.item_class.currentText(), base=self.base.currentText(),
            rarity="magic" if magic else "rare",
            rare_mode=self.match.value(),
            wanted=[] if magic else self.mods.wanted(),
            unwanted=[] if magic else self.mods.unwanted(),
            values={} if magic else self.mods.values(),
            magic_wanted=self.mods.wanted() if magic else [],
            magic_unwanted=self.mods.unwanted() if magic else [],
            only_if_both=self.both.isChecked(), match_open_affix=self.open_affix.isChecked(),
            match_similar=self.similar.isChecked())

    def regex(self) -> str:
        return self.engine.build(self.read_choices(), self.data)

    def describe(self) -> tuple[str, str]:
        return self.engine.describe(self.read_choices(), self.data)

    def state_widgets(self) -> dict:
        return {"unreleased": self.unreleased, "item_class": self.item_class,
                "rarity": self.rarity, "base": self.base, "both": self.both,
                "open_affix": self.open_affix, "similar": self.similar}

    def after_restore_options(self) -> None:
        base = self.base.currentText()
        self._fill_bases()                 # the class's bases (a rarity set without a click)
        index = self.base.findText(base)
        if index >= 0:
            self.base.setCurrentIndex(index)
        self._show_mode()

    def reset_options(self) -> None:
        for button in (self.both, self.open_affix, self.similar):
            button.setChecked(False)
        if self.base.count():
            self.base.setCurrentIndex(0)
        if self.is_magic:
            self.rarity.set_value("rare")
            self.mods.set_mods(self.mod_specs())
        self._show_mode()
