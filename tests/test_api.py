"""HTTP surface tests."""
import io

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from tests.conftest import read_sample


@pytest.fixture(scope="module")
def client():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(ocr_engine="none")
    with TestClient(app) as test_client:
        yield test_client


def _upload(name="INV-1573.pdf"):
    return {"file": (name, io.BytesIO(read_sample(name)), "application/pdf")}


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"


def test_endpoint_returns_the_shared_schema(client):
    response = client.post("/extract/deterministic", files=_upload())
    assert response.status_code == 200

    body = response.json()
    assert body["meta"]["method"] == "deterministic"
    assert body["meta"]["text_source"] == "text_layer"

    doc = body["invoices"][0]
    # Every top-level group named in the schema is present.
    assert set(doc) >= {
        "invoice", "seller", "buyer", "items", "taxes", "totals",
        "transport", "einvoice", "payment", "bank_details",
    }
    assert doc["invoice"]["number"] == "TESNAV0052501573"
    assert doc["invoice"]["date"] == "2025-12-03"
    assert doc["invoice"]["date_raw"] == "03/Dec/2025"
    assert doc["invoice"]["currency"] == "INR"
    assert doc["seller"]["gstin"] == "24AAHCT7415L1Z2"
    assert doc["buyer"]["gstin"] == "24AARCS6957L1ZG"
    assert doc["items"][0]["hsn_sac"] == "27011920"
    assert doc["totals"]["grand_total"] == "275730.00"
    assert doc["transport"]["vehicle_number"] == "GJ12BV2576"


def test_unfound_fields_serialise_as_null(client):
    body = client.post("/extract/deterministic", files=_upload("GJ03BV6630.pdf")).json()
    doc = body["invoices"][0]
    # The key is present; the value is null. Absence is never implicit.
    assert "number" in doc["invoice"]["purchase_order"]
    assert doc["invoice"]["purchase_order"]["number"] is None


def test_money_is_serialised_as_exact_strings(client):
    """Decimals must not become floats on the wire."""
    body = client.post("/extract/deterministic", files=_upload()).json()
    totals = body["invoices"][0]["totals"]
    assert isinstance(totals["grand_total"], str)
    assert totals["grand_total"] == "275730.00"


def test_a_non_pdf_upload_is_rejected(client):
    files = {"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")}
    response = client.post("/extract/deterministic", files=files)
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_pdf"


def test_a_corrupt_pdf_is_rejected(client):
    files = {"file": ("x.pdf", io.BytesIO(b"%PDF-1.4 broken"), "application/pdf")}
    response = client.post("/extract/deterministic", files=files)
    assert response.status_code == 400


def test_a_scanned_pdf_without_ocr_returns_422(client):
    response = client.post("/extract/deterministic", files=_upload("13203.pdf"))
    assert response.status_code == 422
    assert response.json()["code"] == "no_text_layer"


def test_openapi_documents_the_response_model(client):
    schema = client.get("/openapi.json").json()
    ref = schema["paths"]["/extract/deterministic"]["post"]["responses"]["200"]
    assert "ExtractionResult" in ref["content"]["application/json"]["schema"]["$ref"]
