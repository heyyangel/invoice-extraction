"""Unit tests for Indian number and date normalisation."""
from decimal import Decimal

import pytest

from app.normalize.dates import normalize_date_field, to_iso
from app.normalize.numbers import last_number, parse_decimal, parse_percent


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2,01,600.00", Decimal("201600.00")),   # lakh grouping
        ("275730.00", Decimal("275730.00")),     # ungrouped; must not split
        ("1,234.56", Decimal("1234.56")),        # western grouping
        ("(0.18)", Decimal("-0.18")),            # accounting negative
        ("-0.19", Decimal("-0.19")),
        ("0.26-", Decimal("-0.26")),             # trailing-minus
        ("Rs. 9,340.30", Decimal("9340.30")),
        ("₹ 2,31,896.00", Decimal("231896.00")),
        ("43.910", Decimal("43.910")),
        ("1500 CR", Decimal("1500")),
        ("1500 DR", Decimal("-1500")),
        ("", None),
        ("NA", None),
        ("-", None),
        (None, None),
    ],
)
def test_parse_decimal(raw, expected):
    assert parse_decimal(raw) == expected


def test_last_number_takes_the_rightmost_figure():
    # Regression: the grouped-number branch used to match "275" out of
    # "275730.00", so the grand total came back as 730.00.
    assert last_number("Total Invoice Value (In Rs) 275730.00") == Decimal("275730.00")
    assert last_number("CGST 2.50 % 4,670.15") == Decimal("4670.15")


def test_parse_percent():
    assert parse_percent("OUTPUT TAX CGST @ 2.5 %") == Decimal("2.5")
    assert parse_percent("CESS @ RS.400/MT.") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("03/Dec/2025", "2025-12-03"),
        ("06/Jul/2025", "2025-07-06"),
        ("01/12/2025", "2025-12-01"),   # day-first, not month-first
        ("1-Jun-25", "2025-06-01"),     # two-digit year in the 2000s
        ("08-Feb-2024", "2024-02-08"),
        ("05-08-2025", "2025-08-05"),
        ("13/08/2025", "2025-08-13"),
        ("not a date", None),
    ],
)
def test_to_iso(raw, expected):
    assert to_iso(raw) == expected


def test_normalize_date_field_keeps_the_raw_string():
    iso, raw = normalize_date_field("Dated 1-Jun-25")
    assert (iso, raw) == ("2025-06-01", "1-Jun-25")


def test_two_digit_year_never_lands_in_the_1900s():
    assert to_iso("1-Jun-99") == "2099-06-01"
