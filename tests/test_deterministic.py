"""End-to-end tests for Flow 1 against the real sample invoices."""
from decimal import Decimal

import pytest

from app.extraction.deterministic import pipeline
from app.extraction.deterministic.patterns import GSTIN_RE
from tests.conftest import read_sample

TOLERANCE = Decimal("1.00")


@pytest.fixture
def result(text_layer_pdf, no_ocr_settings):
    name, data = text_layer_pdf
    return name, pipeline.extract(data, filename=name, settings=no_ocr_settings)


def test_exactly_one_invoice_per_file(result):
    """Multi-page files must not yield a duplicate invoice per page."""
    _name, extraction = result
    assert len(extraction.invoices) == 1


def test_core_identifiers_are_present(result):
    name, extraction = result
    invoice = extraction.invoices[0]
    assert invoice.invoice_number, f"{name}: no invoice number"
    assert invoice.invoice_date, f"{name}: no invoice date"
    assert invoice.seller.gstin, f"{name}: no seller GSTIN"
    assert invoice.buyer.gstin, f"{name}: no buyer GSTIN"


def test_seller_and_buyer_are_distinct(result):
    """The commonest failure mode is reading one party block twice."""
    name, extraction = result
    invoice = extraction.invoices[0]
    assert invoice.seller.gstin != invoice.buyer.gstin, f"{name}: parties collapsed"
    assert invoice.seller.name
    assert invoice.buyer.name


def test_gstins_are_well_formed(result):
    _name, extraction = result
    invoice = extraction.invoices[0]
    for party in (invoice.seller, invoice.buyer, invoice.consignee):
        if party and party.gstin:
            assert GSTIN_RE.fullmatch(party.gstin)


def test_line_items_are_extracted(result):
    name, extraction = result
    invoice = extraction.invoices[0]
    assert invoice.line_items, f"{name}: no line items"
    for item in invoice.line_items:
        assert item.description or item.hsn_sac
        assert item.amount is not None


def test_totals_reconcile(result):
    """Taxable + CGST + SGST + IGST + cess + TCS + round-off == grand total.

    This is the single strongest correctness signal available without
    hand-labelling every field: it can only hold if the taxable base, every
    tax component and the payable total were all read correctly.
    """
    name, extraction = result
    invoice = extraction.invoices[0]
    totals, taxes = invoice.totals, invoice.taxes
    assert totals.grand_total is not None, f"{name}: no grand total"
    assert totals.taxable_amount is not None, f"{name}: no taxable amount"

    components = [
        taxes.cgst.amount, taxes.sgst.amount, taxes.igst.amount,
        taxes.compensation_cess.amount, taxes.tcs.amount, totals.round_off,
    ]
    expected = totals.taxable_amount + sum(c for c in components if c is not None)
    assert abs(expected - totals.grand_total) <= TOLERANCE, (
        f"{name}: {expected} != {totals.grand_total}"
    )


def test_no_validation_errors(result):
    name, extraction = result
    blocking = [i for i in extraction.validation if i.severity == "error"]
    assert not blocking, f"{name}: {[i.message for i in blocking]}"


def test_line_item_amount_matches_quantity_times_rate(result):
    name, extraction = result
    for item in extraction.invoices[0].line_items:
        if item.quantity is None or item.rate is None or item.amount is None:
            continue
        assert abs(item.quantity * item.rate - item.amount) <= TOLERANCE, name


def test_vehicle_number_is_plausible_when_present(result):
    from app.extraction.deterministic.patterns import looks_like_vehicle

    _name, extraction = result
    vehicle = extraction.invoices[0].transport.vehicle_number
    if vehicle:
        assert looks_like_vehicle(vehicle)


def test_multipage_invoice_records_all_its_pages(no_ocr_settings):
    """The e-way-bill annexure belongs to the invoice, not to a new one."""
    data = read_sample("Sales_2775 SANMAT.pdf")
    extraction = pipeline.extract(data, settings=no_ocr_settings)
    assert extraction.meta.page_count == 2
    assert len(extraction.invoices) == 1
    assert extraction.invoices[0].source_pages == [1, 2]


def test_annexure_figures_do_not_override_the_invoice_face(no_ocr_settings):
    """The annexure restates totals under different captions; the face wins."""
    data = read_sample("Sales_2775 SANMAT.pdf")
    invoice = pipeline.extract(data, settings=no_ocr_settings).invoices[0]
    assert invoice.totals.taxable_amount == Decimal("201600.00")
    assert invoice.totals.grand_total == Decimal("231896.00")
    assert len(invoice.line_items) == 1


def test_missing_fields_are_null_not_invented(no_ocr_settings):
    """A blank PO box must stay null rather than absorb a neighbouring label."""
    data = read_sample("GJ03BV6630.pdf")
    invoice = pipeline.extract(data, settings=no_ocr_settings).invoices[0]
    assert invoice.purchase_order.number is None


def test_igst_invoice_keeps_zero_distinct_from_null(no_ocr_settings):
    data = read_sample("INV-1573.pdf")
    invoice = pipeline.extract(data, settings=no_ocr_settings).invoices[0]
    # This invoice prints IGST 0.000 and cess 0.00 explicitly.
    assert invoice.taxes.igst.amount == Decimal("0.000")
    assert invoice.taxes.compensation_cess.amount == Decimal("0.00")
