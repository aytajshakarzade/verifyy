from decimal import Decimal

import pytest

from faktura_core.decimal_math import AmountParseError, dsum, median, parse_decimal, quantize, to_str


def test_parse_accepts_normalized_strings():
    assert parse_decimal("1234.50") == Decimal("1234.50")
    assert parse_decimal("-0.01") == Decimal("-0.01")
    assert parse_decimal(7) == Decimal(7)


@pytest.mark.parametrize("bad", ["1.234,56", "1 234.56", "AZN 10", "", "12.", ".5", None, True])
def test_parse_rejects_unnormalized(bad):
    with pytest.raises(AmountParseError):
        parse_decimal(bad)


def test_parse_rejects_float():
    with pytest.raises(AmountParseError):
        parse_decimal(0.1)


def test_no_float_drift():
    # 0.1 + 0.2 must be exactly 0.3
    assert dsum([parse_decimal("0.1"), parse_decimal("0.2")]) == Decimal("0.3")


@pytest.mark.parametrize("value,mode,expected", [
    ("2.345", "ROUND_HALF_UP", "2.35"),
    ("2.345", "ROUND_HALF_EVEN", "2.34"),
    ("2.355", "ROUND_HALF_EVEN", "2.36"),
    ("-2.345", "ROUND_HALF_UP", "-2.35"),
])
def test_quantize_modes(value, mode, expected):
    assert to_str(quantize(Decimal(value), 2, mode)) == expected


def test_quantize_zero_places():
    assert to_str(quantize(Decimal("1234.5"), 0, "ROUND_HALF_UP")) == "1235"


def test_quantize_unknown_mode():
    with pytest.raises(ValueError):
        quantize(Decimal("1"), 2, "ROUND_UP")


def test_to_str_no_negative_zero_and_no_exponent():
    assert to_str(Decimal("-0.00")) == "0.00"
    assert to_str(Decimal("1E+3")) == "1000"


def test_median():
    assert median([Decimal(3), Decimal(1), Decimal(2)]) == Decimal(2)
    assert median([Decimal(1), Decimal(2), Decimal(3), Decimal(4)]) == Decimal("2.5")
    with pytest.raises(ValueError):
        median([])
