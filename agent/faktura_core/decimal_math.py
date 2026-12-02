"""Exact decimal arithmetic for money, quantities and rates.

Rules:
* Floats are rejected. Amounts travel as normalized decimal strings ("1234.50").
* Rounding happens only at explicit points, with a configured mode.
* Every helper is pure and deterministic.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext
from typing import Iterable

ROUNDING_MODES = {"ROUND_HALF_UP": ROUND_HALF_UP, "ROUND_HALF_EVEN": ROUND_HALF_EVEN}
_DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")


class AmountParseError(ValueError):
    """Raised when a value is not a normalized decimal string."""


def parse_decimal(value: object) -> Decimal:
    """Parse a normalized decimal string (or int/Decimal) into Decimal.

    Locale formats such as "1.234,56" or "1 234,56 AZN" are deliberately NOT
    accepted here: normalizing them is the reader's job, and the reader must
    keep the original text in ``raw_text``.
    """
    if isinstance(value, bool) or value is None:
        raise AmountParseError(f"not a decimal value: {value!r}")
    if isinstance(value, float):
        raise AmountParseError("floats are not accepted for financial values; pass a decimal string")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    text = str(value).strip()
    if not _DECIMAL_RE.match(text):
        raise AmountParseError(f"not a normalized decimal string: {value!r}")
    return Decimal(text)


def quantize(amount: Decimal, decimal_places: int, rounding_mode: str = "ROUND_HALF_UP") -> Decimal:
    if rounding_mode not in ROUNDING_MODES:
        raise ValueError(f"unsupported rounding mode: {rounding_mode}")
    exponent = Decimal(1).scaleb(-decimal_places)
    with localcontext() as ctx:
        ctx.prec = 34
        return amount.quantize(exponent, rounding=ROUNDING_MODES[rounding_mode])


def to_str(amount: Decimal) -> str:
    """Render a Decimal as a plain decimal string (no exponent)."""
    text = format(amount, "f")
    if text in ("-0", "-0.0", "-0.00"):
        text = text[1:]
    if text.startswith("-") and Decimal(text) == 0:
        text = text[1:]
    return text


def dsum(values: Iterable[Decimal]) -> Decimal:
    total = Decimal(0)
    for v in values:
        total += v
    return total


def median(values: Iterable[Decimal]) -> Decimal:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("median of empty sequence")
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2
