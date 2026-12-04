"""HTTP surface tests."""
import io

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from tests.conftest import read_sample


@pytest.fixture
def client():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        ocr_engine="none", gemini_api_key=None
    )
    with TestClient(app) as test_client:
        yield test_client


def _upload(name="INV-1573.pdf"):
    return {"file": (name, io.BytesIO(read_sample(name)), "application/pdf")}


def test_health_reports_pipeline_availability(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["deterministic_available"] is True
    assert body["llm_available"] is False


def test_deterministic_endpoint_returns_the_shared_schema(client):
    response = client.post("/extract/deterministic", files=_upload())
    assert response.status_code == 200

    body = response.json()
    assert body["meta"]["method"] == "deterministic"
    assert body["meta"]["text_source"] == "text_layer"
    invoice = body["invoices"][0]
    assert invoice["invoice_number"] == "TESNAV0052501573"
    assert invoice["seller"]["gstin"] == "24AAHCT7415L1Z2"
    assert invoice["buyer"]["gstin"] == "24AARCS6957L1ZG"
    assert invoice["totals"]["grand_total"] == "275730.00"


def test_unfound_fields_are_null_in_the_json(client):
    body = client.post("/extract/deterministic", files=_upload("GJ03BV6630.pdf")).json()
    invoice = body["invoices"][0]
    assert invoice["purchase_order"]["number"] is None
    assert "purchase_order" in invoice  # the key is present, the value is null


def test_llm_endpoint_reports_missing_credentials(client):
    response = client.post("/extract/llm", files=_upload())
    assert response.status_code == 503
    assert response.json()["code"] == "llm_not_configured"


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


def test_both_endpoints_declare_the_same_response_model(client):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    def ref(path):
        return paths[path]["post"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref("/extract/deterministic") == ref("/extract/llm")
