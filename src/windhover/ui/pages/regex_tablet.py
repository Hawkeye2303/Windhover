"""The tablet builder tab (CLAUDE.md section 4e, "Regex builder, tablets").

Options: rarity, tablet type (chips; none or all = any), "at least N uses remaining", "round
values down to 10s"; mods: the tablet mods grouped by the tablet type they belong
to, want or exclude, with an optional minimum value. The regex logic is
our engine's (regex_builder/engines.py). Built the first time its entry is clicked.
"""
from ...regex_builder import engines
from .regex_builder import (
    BuilderPage, ModSpec, OptionForm, Spin, chip, group, range_text, searched_as,
)


class TabletBuilder(BuilderPage):
    title = "Tablet regex"
    default_name = "Tablets"
    kind = "Tablet"
    values_enabled = True
    too_long_hint = " Pick fewer mods, or tick “Round to 10s” if you use values."

    def load_data(self) -> None:
        self.engine = engines.module("tablet")
        self.data = self.engine.load()

    def data_date(self) -> str:
        return self.data.data_date

    def build_options(self, form: OptionForm) -> bool:
        self.rarity = {k: chip(k.capitalize(), "None or all three = any rarity")
                       for k in ("normal", "magic", "rare")}
        self.types = {t.key: chip(t.label, "None or all = any type") for t in self.data.types}
        self.uses = Spin(0, self.data.max_uses, 0)
        self.uses.setToolTip(f"At least this many uses remaining (0 = any; up to "
                             f"{self.data.max_uses})")
        self.round10 = chip("Round to 10s", "Round the mod values down to 10s: a shorter "
                            "regex (36 is searched as 30 or more).")
        # wrapping rows: a narrow column wraps them, nothing is cut (v0.24.1, v0.33.0)
        form.add_row("Rarity", *self.rarity.values())
        form.add_row("Type", *self.types.values())
        form.add_row("Uses left", group("", "at least", self.uses), self.round10, spacing=14)
        for button in (*self.rarity.values(), *self.types.values(), self.round10):
            button.toggled.connect(self._changed)
        self.uses.valueChanged.connect(self._changed)
        return True

    def mod_specs(self) -> list[ModSpec]:
        order = {"": 0, **{t.key: i + 1 for i, t in enumerate(self.data.types)}}
        specs = []
        for mod in self.data.mods:
            kinds = self.data.type_of(mod)
            section = " / ".join(t.label for t in kinds) or "Any tablet type"
            kind = {True: "Prefix", False: "Suffix"}.get(mod.prefix, "")
            tip = f"{mod.raw_text}\n{kind} · {section}\n" + searched_as(mod)
            value = None
            if self.engine.has_value(mod):
                lo, hi = mod.ranges[0]
                value = (int(min(lo, hi)), int(max(lo, hi)))
            rolls = range_text(*mod.ranges[0]) if mod.ranges else ""
            specs.append((order.get(kinds[0].key if kinds else "", 0), mod.text.lower(),
                          ModSpec(mod.id, mod.text, tip, section, value, mod.regex, rolls)))
        return [spec for _, _, spec in sorted(specs, key=lambda s: (s[0], s[1]))]

    def read_choices(self):
        return self.engine.Picks(
            **{k: b.isChecked() for k, b in self.rarity.items()},
            types=[k for k, b in self.types.items() if b.isChecked()],
            uses_min=self.uses.value(), round10=self.round10.isChecked(),
            wanted=self.mods.wanted(), match=self.match.value(),
            unwanted=self.mods.unwanted(), values=self.mods.values())

    def regex(self) -> str:
        return self.engine.build(self.read_choices(), self.data)

    def describe(self) -> tuple[str, str]:
        return self.engine.describe(self.read_choices(), self.data)

    def state_widgets(self) -> dict:
        return {**{f"rarity.{k}": b for k, b in self.rarity.items()},
                **{f"type.{k}": b for k, b in self.types.items()},
                "uses": self.uses, "round10": self.round10}

    def reset_options(self) -> None:
        for button in (*self.rarity.values(), *self.types.values(), self.round10):
            button.setChecked(False)
        self.uses.setValue(0)
