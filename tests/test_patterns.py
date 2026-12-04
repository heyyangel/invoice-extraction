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
