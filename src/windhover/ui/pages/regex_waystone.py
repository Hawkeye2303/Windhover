"""The waystone builder tab (CLAUDE.md section 4e, "Regex builder, waystones").

Options: tier and revives ranges, rarity chips, corrupted, the five property minimums and
"round down to 10s"; mods: the waystone mods (want or exclude). The regex logic is
our engine's (regex_builder/engines.py). Built the first time its tab is opened.
"""
from ...regex_builder import engines
from .regex_builder import (
    WANT, BuilderPage, ChipChoice, ModSpec, OptionForm, Spin, chip, group, range_in,
    searched_as,
)

CORRUPTED = [("any", "Any"), ("yes", "Yes"), ("no", "No")]
"""Under the label "Corrupted" (v0.24.1: was "Any / Corrupted / Not corrupted", which took
room the options need in a small window)."""


class WaystoneBuilder(BuilderPage):
    title = "Waystone regex"
    default_name = "Waystones"
    kind = "Waystone"
    too_long_hint = " Pick fewer mods or tick “Round to 10s”."

    def load_data(self) -> None:
        self.engine = engines.module("waystone")
        self.data = self.engine.load()

    def data_date(self) -> str:
        return self.data.data_date

    def build_options(self, form: OptionForm) -> bool:
        data = self.data
        self.tier_min = Spin(1, data.max_tier, 1)
        self.tier_max = Spin(1, data.max_tier, data.max_tier)
        self.revives_min = Spin(0, data.max_revives, 0)
        self.revives_max = Spin(0, data.max_revives, data.max_revives)
        self.rarity = {k: chip(k.capitalize(), "None or all three = any rarity")
                       for k in ("normal", "magic", "rare")}
        self.corrupted = ChipChoice(CORRUPTED)
        self.round10 = chip("Round to 10s", "Round the minimums down to 10s: a shorter "
                            "regex (a minimum of 86 is searched as 80 or more).")
        # wrapping rows: a narrow column wraps them, nothing is cut (v0.24.1, v0.33.0);
        # one setting per row, each under its own label (v0.37.2: "Corrupted" and "Revives"
        # shared a row and wrapped under Rarity and Tier as if they belonged to them)
        form.add_row("Tier", group("", self.tier_min, "to", self.tier_max))
        form.add_row("Revives", group("", self.revives_min, "to", self.revives_max))
        form.add_row("Rarity", group("", *self.rarity.values()))
        form.add_row("Corrupted", self.corrupted)
        self.minimums: dict[str, Spin] = {}
        groups = []
        for prop in data.properties:
            spin = Spin(0, 999, 0, " %", width=62)
            spin.setToolTip(f"{prop.label}: minimum in % (0 = no minimum)")
            self.minimums[prop.key] = spin
            groups.append(group(prop.short, spin))
        form.add_row("At least", *groups, self.round10, spacing=10)

        for spin in (self.tier_min, self.tier_max, self.revives_min, self.revives_max,
                     *self.minimums.values()):
            spin.valueChanged.connect(self._range_changed)
        for button in (*self.rarity.values(), self.round10):
            button.toggled.connect(self._changed)
        self.corrupted.changed.connect(self._changed)
        return True

    def mod_specs(self) -> list[ModSpec]:
        specs = []
        for mod in self.data.mods:
            kind = "Prefix" if mod.prefix else "Suffix"
            tip = (f"{mod.raw_text.replace('|', ' / ')}\n{kind} “{mod.affix}”\n"
                   + searched_as(mod))
            specs.append(ModSpec(mod.id, mod.text, tip, search=f"{mod.affix} {mod.regex}",
                                 range_text=range_in(mod.raw_text)))
        return specs

    # ---- state ----

    def read_choices(self):
        return self.engine.Picks(
            tier_min=self.tier_min.value(), tier_max=self.tier_max.value(),
            revives_min=self.revives_min.value(), revives_max=self.revives_max.value(),
            **{k: b.isChecked() for k, b in self.rarity.items()},
            corrupted=self.corrupted.value(),
            minimums={k: s.value() for k, s in self.minimums.items() if s.value() > 0},
            round10=self.round10.isChecked(), wanted=self.mods.wanted(),
            wanted_mode=self.match.value(), unwanted=self.mods.unwanted())

    @property
    def choices(self):
        return self.read_choices()

    def regex(self) -> str:
        return self.engine.build(self.read_choices(), self.data)

    def describe(self) -> tuple[str, str]:
        return self.engine.describe(self.read_choices(), self.data)

    def _range_changed(self, *_) -> None:
        if self._loading:
            return
        # "from" can't pass "to" (an empty range would silently mean "any tier")
        for lo, hi in ((self.tier_min, self.tier_max), (self.revives_min, self.revives_max)):
            hi.setMinimum(lo.value())
            lo.setMaximum(hi.value())
        self._changed()

    def state_widgets(self) -> dict:
        return {"tier_min": self.tier_min, "tier_max": self.tier_max,
                "revives_min": self.revives_min, "revives_max": self.revives_max,
                **{f"rarity.{k}": b for k, b in self.rarity.items()},
                "corrupted": self.corrupted, "round10": self.round10,
                **{f"min.{k}": s for k, s in self.minimums.items()}}

    def after_restore_options(self) -> None:
        for lo, hi in ((self.tier_min, self.tier_max), (self.revives_min, self.revives_max)):
            hi.setMinimum(lo.value())
            lo.setMaximum(hi.value())

    def reset_options(self) -> None:
        for lo, hi, bottom, top in ((self.tier_min, self.tier_max, 1, self.data.max_tier),
                                    (self.revives_min, self.revives_max, 0,
                                     self.data.max_revives)):
            lo.setMaximum(top)
            hi.setMinimum(bottom)
            lo.setValue(bottom)
            hi.setValue(top)
        for button in (*self.rarity.values(), self.round10):
            button.setChecked(False)
        self.corrupted.set_value("any")
        for spin in self.minimums.values():
            spin.setValue(0)

    # ---- for tests ----

    def tick(self, mod_id: int, column: int = WANT, on: bool = True) -> None:
        """Want (column WANT) or exclude (EXCLUDE) a mod as clicks would."""
        from .regex_builder import NEUTRAL
        self.mods.set_state(mod_id, column if on else NEUTRAL)
