"""Flow 2 tests.

The transport is stubbed, so these exercise the parts that are actually ours:
prompt/schema plumbing, JSON parsing, normalisation of the model's values,
schema validation, de-duplication, retries and error mapping. No network
access and no credentials are required.
"""
import json
from decimal import Decimal

import pytest

from app.config import Settings
from app.errors import LLMNotConfiguredError, LLMRequestError, LLMResponseError
from app.extraction.llm import pipeline as llm_pipeline
from app.extraction.llm.client import call_with_retries
from tests.conftest import read_sample

VALID_PAYLOAD = {
    "invoices": [
        {
            "invoice_number": "GT/12399",
            "invoice_date": "01/12/2025",
            "raw_invoice_date": "01/12/2025",
            "seller": {
                "name": "ANGEL RESOURCES PRIVATE LIMITED",
                "gstin": "24ABBCA6392E1ZU",
                "address": "Rajkot",
            },
            "buyer": {
                "name": "Sanmati Coal & Cokes Private Limited",
                "gstin": "24AARCS6957L1ZG",
            },
            "line_items": [
                {
                    "serial_number": 1,
                    "description": "Imported Coal",
                    "hsn_sac": "27011920",
                    "quantity": "41.340",
                    "unit": "MT",
                    "rate": "4,575.00",
                    "amount": "1,89,130.50",
                }
            ],
            "taxes": {
                "cgst": {"rate": 9, "amount": "17,021.75"},
                "sgst": {"rate": 9, "amount": "17,021.75"},
                "tcs": {"rate": 1, "amount": "2,231.74"},
            },
            "totals": {
                "taxable_amount": "1,89,130.50",
                "round_off": "0.26",
                "grand_total": "2,25,406.00",
            },
            "transport": {
                "vehicle_number": "GJ02ZZ7981",
                "eway_bill_number": "652013834008",
            },
            "additional_fields": {"udyam": "UDYAM-GJ-20-0212553", "blank": ""},
        }
    ]
}


class StubTransport:
    """Returns canned responses; records what it was asked to send."""

    model_name = "stub-model"

    def __init__(self, *responses):
        self._responses = list(responses)
        self.calls = []

    def generate(self, *, pdf_bytes, system_instruction, user_prompt, response_schema):
        self.calls.append(
            {
                "pdf_bytes": pdf_bytes,
                "system_instruction": system_instruction,
                "response_schema": response_schema,
            }
        )
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _settings():
    return Settings(llm_max_retries=1, gemini_api_key=None)


def test_the_original_pdf_bytes_are_sent_to_the_model():
    """Flow 2's defining requirement: the PDF itself, not extracted text."""
    data = read_sample("SalesBill_GT_12399.PDF")
    transport = StubTransport(json.dumps(VALID_PAYLOAD))
    llm_pipeline.extract(data, filename="x.pdf", settings=_settings(), transport=transport)

    sent = transport.calls[0]["pdf_bytes"]
    assert sent == data
    assert sent.startswith(b"%PDF-")


def test_response_is_normalised_into_the_shared_schema():
    data = read_sample("SalesBill_GT_12399.PDF")
    transport = StubTransport(json.dumps(VALID_PAYLOAD))
    result = llm_pipeline.extract(data, settings=_settings(), transport=transport)

    assert result.meta.method == "llm"
    assert result.meta.model == "stub-model"
    invoice = result.invoices[0]
    # Indian grouping parsed, dates normalised to ISO, raw string kept.
    assert invoice.totals.grand_total == Decimal("225406.00")
    assert invoice.line_items[0].amount == Decimal("189130.50")
    assert invoice.invoice_date == "2025-12-01"
    assert invoice.raw_invoice_date == "01/12/2025"
    # Empty strings in additional_fields collapse away rather than become "".
    assert "blank" not in invoice.additional_fields
    assert invoice.additional_fields["udyam"] == "UDYAM-GJ-20-0212553"


def test_llm_output_runs_through_the_same_financial_validation():
    data = read_sample("SalesBill_GT_12399.PDF")
    payload = json.loads(json.dumps(VALID_PAYLOAD))
    payload["invoices"][0]["totals"]["grand_total"] = "999999.00"
    transport = StubTransport(json.dumps(payload))

    result = llm_pipeline.extract(data, settings=_settings(), transport=transport)
    checks = {issue.check for issue in result.validation}
    assert "grand_total_sum" in checks
    # The bad figure is reported, never silently corrected.
    assert result.invoices[0].totals.grand_total == Decimal("999999.00")


def test_markdown_fenced_json_is_accepted():
    data = read_sample("SalesBill_GT_12399.PDF")
    fenced = "```json\n" + json.dumps(VALID_PAYLOAD) + "\n```"
    result = llm_pipeline.extract(
        data, settings=_settings(), transport=StubTransport(fenced)
    )
    assert result.invoices[0].invoice_number == "GT/12399"


def test_duplicate_invoices_from_one_pdf_are_collapsed():
    """A model that emits one invoice per page must not create duplicates."""
    data = read_sample("Sales_2775 SANMAT.pdf")
    payload = {"invoices": [VALID_PAYLOAD["invoices"][0], VALID_PAYLOAD["invoices"][0]]}
    result = llm_pipeline.extract(
        data, settings=_settings(), transport=StubTransport(json.dumps(payload))
    )
    assert len(result.invoices) == 1
    assert any("duplicate" in w.lower() for w in result.meta.warnings)


def test_invalid_json_is_retried_then_reported():
    data = read_sample("SalesBill_GT_12399.PDF")
    transport = StubTransport("I'm sorry, I can't do that.", "still not json")
    with pytest.raises(LLMResponseError):
        llm_pipeline.extract(data, settings=_settings(), transport=transport)
    assert len(transport.calls) == 2  # one retry, as configured


def test_a_transient_failure_is_retried_and_then_succeeds():
    data = read_sample("SalesBill_GT_12399.PDF")
    transport = StubTransport(
        ConnectionError("socket hang up"), json.dumps(VALID_PAYLOAD)
    )
    result = llm_pipeline.extract(data, settings=_settings(), transport=transport)
    assert result.invoices[0].invoice_number == "GT/12399"


def test_persistent_transport_failure_becomes_a_request_error():
    data = read_sample("SalesBill_GT_12399.PDF")
    transport = StubTransport(ConnectionError("down"), ConnectionError("down"))
    with pytest.raises(LLMRequestError):
        llm_pipeline.extract(data, settings=_settings(), transport=transport)


def test_a_response_with_no_usable_invoice_is_an_error():
    data = read_sample("SalesBill_GT_12399.PDF")
    transport = StubTransport('{"invoices": []}', '{"invoices": []}')
    with pytest.raises(LLMResponseError):
        llm_pipeline.extract(data, settings=_settings(), transport=transport)


def test_missing_credentials_are_reported_not_crashed():
    data = read_sample("SalesBill_GT_12399.PDF")
    with pytest.raises(LLMNotConfiguredError):
        llm_pipeline.extract(data, settings=Settings(gemini_api_key=None))


def test_call_with_retries_does_not_retry_a_configuration_error():
    class Broken:
        model_name = "x"

        def generate(self, **_kwargs):
            raise LLMNotConfiguredError("no key")

    with pytest.raises(LLMNotConfiguredError):
        call_with_retries(
            Broken(), pdf_bytes=b"%PDF-", system_instruction="", user_prompt="",
            response_schema={}, max_retries=3,
        )


def test_the_schema_sent_to_the_model_matches_the_shared_contract():
    from app.extraction.llm.prompt import RESPONSE_SCHEMA

    invoice_schema = RESPONSE_SCHEMA["properties"]["invoices"]["items"]
    for field in ("seller", "buyer", "line_items", "taxes", "totals", "transport"):
        assert field in invoice_schema["properties"]
    taxes = invoice_schema["properties"]["taxes"]["properties"]
    assert {"cgst", "sgst", "igst", "compensation_cess", "tcs"} <= set(taxes)
