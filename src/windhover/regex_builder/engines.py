"""The builder code each Regex tab runs (docs/regex.md "Our own regex builder"). No Qt, no
network.

Every tab uses our own engine (regex_engine/, written from docs/regex-engine-spec.md) on our
own data (data/regex_own/), through the interface of the spec's section 6: load(), Picks,
build(picks, catalogue), describe(picks, catalogue) and has_value(mod). The tabs call only
module(); a test checks that they never import the engine's modules themselves.
"""
import importlib
from types import SimpleNamespace

KINDS = ("waystone", "tablet", "relic", "item")


def module(kind: str) -> SimpleNamespace:
    """The builder code for one kind."""
    if kind not in KINDS:
        raise ValueError(kind)
    code = importlib.import_module(f"..regex_engine.{kind}", __package__)
    has_value = getattr(code, "has_value", None) or (
        lambda mod: getattr(mod, "value_range", None) is not None)
    return SimpleNamespace(load=code.load, Picks=code.Picks, build=code.build,
                           describe=code.describe, has_value=has_value)
