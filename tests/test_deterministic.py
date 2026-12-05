"""End-to-end tests for the deterministic pipeline against the real samples."""
from decimal import Decimal

from app.extraction.deterministic import pipeline
from app.extraction.deterministic.patterns import GSTIN_RE, PAN_RE, looks_like_vehicle
from tests.conftest import read_sample

TOLERANCE = Decimal("1.00")


def test_exactly_one_invoice_per_file(extraction):
    """A multi-page file must not yield a duplicate invoice per page."""
    name, result = extraction
    assert len(result.invoices) == 1, f"{name}: {len(result.invoices)} invoices"


def test_core_identifiers_are_present(document):
    name, doc = document
    assert doc.invoice.number, f"{name}: no invoice number"
    assert doc.invoice.date, f"{name}: no invoice date"
    assert doc.seller.gstin, f"{name}: no seller GSTIN"
    assert doc.buyer.gstin, f"{name}: no buyer GSTIN"


def test_seller_and_buyer_are_distinct(document):
    """The commonest failure mode is reading one party block twice."""
    name, doc = document
    assert doc.seller.gstin != doc.buyer.gstin, f"{name}: parties collapsed"
    assert doc.seller.name, f"{name}: no seller name"
    assert doc.buyer.name, f"{name}: no buyer name"


def test_identifiers_are_well_formed(document):
    _name, doc = document
    for party in (doc.seller, doc.buyer, doc.consignee):
        if party is None:
            continue
        if party.gstin:
            assert GSTIN_RE.fullmatch(party.gstin)
        if party.pan:
            assert PAN_RE.fullmatch(party.pan)


def test_items_are_extracted(document):
    name, doc = document
    assert doc.items, f"{name}: no line items"
    for item in doc.items:
        assert item.description or item.hsn_sac
        assert item.amount is not None


def test_item_amount_matches_quantity_times_rate(document):
    name, doc = document
    for item in doc.items:
        if item.quantity is None or item.rate is None or item.amount is None:
            continue
        assert abs(item.quantity * item.rate - item.amount) <= TOLERANCE, name


def test_totals_reconcile(document):
    """taxable + CGST + SGST + IGST + cess + TCS + round-off == grand total.

    This is the strongest correctness signal available without hand-labelling
    every field: it can only hold if the taxable base, every tax component and
    the payable total were all read correctly.
    """
    name, doc = document
    totals, taxes = doc.totals, doc.taxes
    assert totals.grand_total is not None, f"{name}: no grand total"
    assert totals.taxable_amount is not None, f"{name}: no taxable amount"

    components = [
        taxes.cgst.amount, taxes.sgst.amount, taxes.igst.amount,
        taxes.compensation_cess.amount, taxes.tcs.amount, totals.round_off,
    ]
    expected = totals.taxable_amount + sum(c for c in components if c is not None)
    assert abs(expected - totals.grand_total) <= TOLERANCE, (
        f"{name}: components sum to {expected}, printed total is {totals.grand_total}"
    )


def test_no_blocking_validation_errors(extraction):
    name, result = extraction
    blocking = [i for i in result.validation if i.severity == "error"]
    assert not blocking, f"{name}: {[i.message for i in blocking]}"


def test_vehicle_number_is_plausible_when_present(document):
    _name, doc = document
    if doc.transport.vehicle_number:
        assert looks_like_vehicle(doc.transport.vehicle_number)


def test_eway_bill_is_twelve_digits_when_present(document):
    _name, doc = document
    eway = doc.transport.eway_bill_number
    if eway:
        assert eway.isdigit() and len(eway) == 12


def test_amounts_are_decimals_not_floats(document):
    """Financial precision: nothing in the money path may be a float."""
    _name, doc = document
    values = [
        doc.totals.grand_total, doc.totals.taxable_amount, doc.totals.round_off,
        doc.taxes.cgst.amount, doc.taxes.tcs.amount,
        *(i.amount for i in doc.items), *(i.rate for i in doc.items),
    ]
    for value in values:
        assert value is None or isinstance(value, Decimal)


# --------------------------------------------------------------------------
# Behaviours worth pinning down individually
# --------------------------------------------------------------------------
def test_multipage_invoice_keeps_its_annexure(no_ocr_settings):
    """The e-way-bill annexure belongs to the invoice, not to a new one."""
    result = pipeline.extract(
        read_sample("Sales_2775 SANMAT.pdf"), settings=no_ocr_settings
    )
    assert result.meta.page_count == 2
    assert len(result.invoices) == 1
    assert result.invoices[0].source_pages == [1, 2]


def test_annexure_figures_do_not_override_the_invoice_face(no_ocr_settings):
    """The annexure restates totals under different captions; the face wins."""
    doc = pipeline.extract(
        read_sample("Sales_2775 SANMAT.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.totals.taxable_amount == Decimal("201600.00")
    assert doc.totals.grand_total == Decimal("231896.00")
    assert len(doc.items) == 1


def test_missing_fields_are_null_not_invented(no_ocr_settings):
    """A blank PO box must stay null, not absorb the neighbouring caption."""
    doc = pipeline.extract(
        read_sample("GJ03BV6630.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.invoice.purchase_order.number is None


def test_zero_is_distinct_from_null(no_ocr_settings):
    """An explicitly printed 0.00 is data, not a missing value."""
    doc = pipeline.extract(
        read_sample("INV-1573.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.taxes.igst.amount == Decimal("0.000")
    assert doc.taxes.compensation_cess.amount == Decimal("0.00")
    assert doc.totals.round_off is None  # not printed at all


def test_multiline_description_is_joined(no_ocr_settings):
    """The goods description wraps across three rows on this layout."""
    doc = pipeline.extract(
        read_sample("INV-1573.pdf"), settings=no_ocr_settings
    ).invoices[0]
    description = doc.items[0].description or ""
    assert "Steam" in description and "Coal" in description
    assert "50mm" in description.replace(" ", "")


def test_the_right_gstin_goes_to_the_right_party(no_ocr_settings):
    """Several GSTINs appear on one page; attribution must not drift."""
    doc = pipeline.extract(
        read_sample("SalesBill_GT_12399.PDF"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.seller.gstin == "24ABBCA6392E1ZU"
    assert doc.buyer.gstin == "24AARCS6957L1ZG"
    # PAN is derived from the GSTIN when not printed separately.
    assert doc.seller.pan == "ABBCA6392E"


def test_indian_grouping_survives_extraction(no_ocr_settings):
    """2,25,406.00 must not become 406.00."""
    doc = pipeline.extract(
        read_sample("SalesBill_GT_12399.PDF"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.totals.grand_total == Decimal("225406.00")
    assert doc.totals.round_off == Decimal("0.26")


def test_negative_round_off_is_signed(no_ocr_settings):
    doc = pipeline.extract(
        read_sample("Invoice_VGIL2526ND1798.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.totals.round_off == Decimal("-0.18")


def test_discrepancies_are_reported_without_altering_values():
    """A deliberately inconsistent total is flagged, not corrected."""
    from app.schemas.invoice import InvoiceDocument
    from app.validation.financial import validate_invoice

    doc = InvoiceDocument()
    doc.totals.taxable_amount = Decimal("100.00")
    doc.taxes.cgst.amount = Decimal("9.00")
    doc.taxes.sgst.amount = Decimal("9.00")
    doc.totals.grand_total = Decimal("999.00")

    issues = validate_invoice(doc)
    assert any(i.check == "grand_total_sum" for i in issues)
    assert doc.totals.grand_total == Decimal("999.00")  # untouched


def test_meta_describes_the_source(no_ocr_settings):
    result = pipeline.extract(
        read_sample("INV-1573.pdf"), filename="INV-1573.pdf", settings=no_ocr_settings
    )
    assert result.meta.method == "deterministic"
    assert result.meta.text_source == "text_layer"
    assert result.meta.ocr_pages == []
    assert result.meta.page_count == 1
    assert result.meta.duration_ms is not None


def test_serial_column_spill_rejoins_the_description(no_ocr_settings):
    """A narrow serial column catches the description's first word.

    "Sl | 1 Imported | Coal" must read back as "Imported Coal", not "Coal".
    """
    doc = pipeline.extract(
        read_sample("SalesBill_GT_12399.PDF"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.items[0].description == "Imported Coal"

    doc = pipeline.extract(
        read_sample("Sales_2775 SANMAT.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.items[0].description == "Imported Coal (Indonesia)"


def test_identifier_serial_column_leaves_description_to_the_backfill(no_ocr_settings):
    """Where the serial column holds e-way-bill ids, they must not become the
    description -- the goods identity is printed in the header instead."""
    doc = pipeline.extract(
        read_sample("INVOICE3715.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.items[0].description == "Imported Coal"
    assert doc.items[0].hsn_sac == "27011920"


def test_letterhead_seller_stops_at_the_buyer_block(no_ocr_settings):
    """The letterhead fallback must not run on into the buyer's details."""
    doc = pipeline.extract(
        read_sample("SalesBill_GT_12399.PDF"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.seller.name == "ANGEL RESOURCES PRIVATE LIMITED"
    assert doc.seller.gstin != doc.buyer.gstin
    assert "Invoice No" not in (doc.seller.name or "")


def test_trailing_caption_is_trimmed_from_a_value(no_ocr_settings):
    """"Distance 234 KM | Valid Upto ..." -- the next caption shares the row."""
    doc = pipeline.extract(
        read_sample("Sales_2775 SANMAT.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.transport.distance == "234 KM"


def test_a_place_field_never_takes_a_company_name(no_ocr_settings):
    doc = pipeline.extract(
        read_sample("6934.pdf"), settings=no_ocr_settings
    ).invoices[0]
    assert doc.transport.dispatched_from == "Navlakhi Port"
    assert doc.transport.destination == "Ahmedabad"
