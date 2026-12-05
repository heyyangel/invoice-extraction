"""Unit tests for the identifier patterns and the caption guard."""
import pytest

from app.extraction.deterministic import patterns as P


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("GJ03BV6630", True),
        ("GJ 12 BV 2576", True),
        ("GJ18AZ3715", True),
        ("GJ02ZZ7981", True),
        ("24AARCS6957L1ZG", False),  # a GSTIN, not a vehicle
        ("XX12AB1234", False),       # not a real state code
        ("ABC", False),
    ],
)
def test_looks_like_vehicle(token, expected):
    assert P.looks_like_vehicle(token) is expected


def test_gstin_pattern_finds_every_registration():
    text = "GSTIN/UIN: 24AAGCH8484E1ZF and 24AARCS6957L1ZG"
    assert P.GSTIN_RE.findall(text) == ["24AAGCH8484E1ZF", "24AARCS6957L1ZG"]


@pytest.mark.parametrize(
    "text", ["Other References", "Invoice Date", "Delivery Note", "GSTIN No"]
)
def test_captions_are_rejected_as_values(text):
    assert P.is_label_text(text)


@pytest.mark.parametrize("text", ["GGLSUK022305172", "VERBAL", "3102224385"])
def test_real_values_are_not_captions(text):
    assert not P.is_label_text(text)


def test_signature_line_yields_the_issuer_name():
    line = "Company's GST No. 24AAFCV6687A1Z9 For, VASUKI GLOBAL INDUSTRIES LIMITED"
    match = P.SIGNATURE_FOR_RE.search(line)
    assert match is not None
    assert match.group("name") == "VASUKI GLOBAL INDUSTRIES LIMITED"


def test_trim_trailing_label_removes_only_known_captions():
    from app.extraction.deterministic import patterns as P

    assert P.trim_trailing_label("234 KM Valid Upto") == "234 KM"
    assert P.trim_trailing_label("NAV0625 L.R Dt.") == "NAV0625"
    assert (
        P.trim_trailing_label("NA LR.No 1105 Date & Time of Removal Of Goods")
        == "NA LR.No 1105"
    )
    # "Port" is a dispatch caption but also a real part of a place name.
    assert P.trim_trailing_label("Navlakhi Port") == "Navlakhi Port"
    assert P.trim_trailing_label("Imported Coal") == "Imported Coal"
    # A value that is nothing but a caption is left alone for the caller.
    assert P.trim_trailing_label("Valid Upto") == "Valid Upto"
