"""The relic builder tab (CLAUDE.md section 4e, "Regex builder, relics").

No options besides the mods: the relic mods under Prefixes and Suffixes,
want or exclude, with an optional minimum value, and the match switch "Any"
(any picked mod) / "Prefix + suffix" (one of the picked prefixes and one of the picked
suffixes). The regex logic is our engine's
(regex_builder/engines.py). Built on the first click on its entry.
"""
from ...regex_builder import engines
from .regex_builder import BuilderPage, ModSpec, range_text, searched_as


class RelicBuilder(BuilderPage):
    title = "Relic regex"
    default_name = "Relics"
    kind = "Relic"
    values_enabled = True
    match_options = [("any", "Want any"), ("both", "Prefix + suffix")]
    match_tip = ("Any: a relic with at least one wanted mod matches. Prefix + suffix: it "
                 "needs one of the wanted prefixes and one of the wanted suffixes.")

    def load_data(self) -> None:
        self.engine = engines.module("relic")
        self.data = self.engine.load()

    def data_date(self) -> str:
        return self.data.data_date

    def mod_specs(self) -> list[ModSpec]:
        specs = []
        for mod in self.data.mods:
            kind = "Prefix" if mod.prefix else "Suffix"
            rolls = ", ".join(f"{_n(lo)}–{_n(hi)}" for lo, hi in mod.ranges) or "no roll"
            tip = f"{mod.text}\n{kind} · roll {rolls}\n" + searched_as(mod)
            value = None
            if self.engine.has_value(mod):
                lo, hi = mod.ranges[0]
                value = (int(lo), int(hi))
            specs.append(ModSpec(mod.id, mod.text, tip, "Prefixes" if mod.prefix else
                                 "Suffixes", value, mod.regex,
                                 range_text(*mod.ranges[0]) if mod.ranges else ""))
        return specs

    def read_choices(self):
        return self.engine.Picks(wanted=self.mods.wanted(), match=self.match.value(),
                            unwanted=self.mods.unwanted(), values=self.mods.values())

    def regex(self) -> str:
        return self.engine.build(self.read_choices(), self.data)

    def describe(self) -> tuple[str, str]:
        return self.engine.describe(self.read_choices(), self.data)


def _n(number: float) -> str:
    return str(int(number)) if float(number).is_integer() else str(number)
