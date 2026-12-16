"""Numbers as text, never in exponent form (v0.68.2, the maintainer's in-game test of Find
upgrades, point 9: "about 2.14312e+06 ex" must read "about 2,143,120 ex").

Python's "g" format writes 2143120.0 as "2.14312e+06" and 12345 with ".4g" as
"1.234e+04"; these helpers never do. `grouped` is for shown amounts (thousands
separators, whole numbers from 100 up); `plain` is for text the user edits or that is read
back (no separators, no exponent).
"""
from __future__ import annotations

import math


def grouped(value: float | int | None, digits: int = 4) -> str:
    """'2,143,120', '1,660', '48.5', '0.012': from 100 up a whole number with thousands
    separators; below, at most `digits` significant digits, trailing zeros dropped."""
    if value is None:
        return ""
    value = float(value)
    if not math.isfinite(value):
        return str(value)
    if abs(round(value, 1)) >= 100:
        return f"{round(value):,}"
    if value == 0:
        return "0"
    decimals = max(0, digits - 1 - math.floor(math.log10(abs(value))))
    text = f"{value:,.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def plain(value: float | int | None, decimals: int = 6) -> str:
    """'2143120', '2143120.5', '0.012' ('' for None): no separators, no exponent, at most
    `decimals` decimals, trailing zeros dropped."""
    if value is None:
        return ""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    value = float(value)
    if not math.isfinite(value):
        return str(value)
    if value.is_integer():
        return str(int(value))
    text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text
