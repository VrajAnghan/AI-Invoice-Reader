"""Tests for Day 3 SQLite persistence, duplicate detection, routes, and Excel export."""

from io import BytesIO
import json
from pathlib import Path
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient
import openpyxl
import pymupdf
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.database.database import get_connection, init_db
from app.main import app


def _make_pdf_bytes(text: str = "Sample Invoice") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture()
def db_client(tmp_path: Path):
    db_file = tmp_path / "test_invoices.db"
    init_db(db_file)

    def _override_get_db():
        conn = get_connection(db_file)
        try:
            yield conn
        finally:
            conn.close()

    from app.config import Settings, get_settings
    from app.database.database import get_db

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    test_cfg = Settings(DATABASE_PATH=str(db_file), UPLOAD_DIR=upload_dir)

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_settings] = lambda: test_cfg
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_upload_save_duplicate_and_filters(db_client: TestClient):
    pdf_bytes = _make_pdf_bytes()

    approved_json = json.dumps(
        {
            "vendor_name": "Acme Tech Pvt Ltd",
            "invoice_number": "INV-100",
            "invoice_date": "2026-12-15",
            "gstin": "27AAPFU0939F1ZV",
            "subtotal": 1000.0,
            "gst_amount": 180.0,
            "total_amount": 1180.0,
            "items": [
                {
                    "item_name": "Consulting",
                    "quantity": 1,
                    "unit_price": 1000.0,
                    "item_amount": 1000.0,
                }
            ],
        }
    )

    review_json = json.dumps(
        {
            "vendor_name": "Beta Supplies",
            "invoice_number": "INV-200",
            "invoice_date": "2026-12-15",
            "gstin": "27AAPFU0939F1ZV",
            "subtotal": 500.0,
            "gst_amount": 90.0,
            "total_amount": 999.0,  # deliberate total mismatch
            "items": [
                {
                    "item_name": "Paper",
                    "quantity": 5,
                    "unit_price": 100.0,
                    "item_amount": 500.0,
                }
            ],
        }
    )

    with patch(
        "app.services.gemini_service.GeminiService.extract_invoice_raw_json",
        side_effect=[approved_json, approved_json, review_json],
    ):
        # 1. First upload -> Approved & saved
        r1 = db_client.post(
            "/upload",
            files={"file": ("inv1.pdf", pdf_bytes, "application/pdf")},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["status"] == "Approved"
        assert d1["saved"] is True
        assert d1["is_duplicate"] is False
        assert d1["invoice_id"] == 1

        # 2. Duplicate upload -> Needs Review & NOT saved again
        r_dup = db_client.post(
            "/upload",
            files={"file": ("inv1_copy.pdf", pdf_bytes, "application/pdf")},
        )
        assert r_dup.status_code == 200
        d_dup = r_dup.json()
        assert d_dup["status"] == "Needs Review"
        assert d_dup["is_duplicate"] is True
        assert d_dup["saved"] is False
        assert d_dup["invoice_id"] is None

        # 3. Invalid total upload -> Needs Review & saved
        r2 = db_client.post(
            "/upload",
            files={"file": ("inv2.pdf", pdf_bytes, "application/pdf")},
        )
        assert r2.status_code == 200
        assert r2.json()["status"] == "Needs Review"
        assert r2.json()["saved"] is True

    # Verify list endpoints
    all_invs = db_client.get("/invoices").json()
    assert len(all_invs) == 2

    approved = db_client.get("/invoices/approved").json()
    assert len(approved) == 1
    assert approved[0]["invoice_number"] == "INV-100"

    review = db_client.get("/invoices/review").json()
    assert len(review) == 1
    assert review[0]["invoice_number"] == "INV-200"

    # Verify single invoice & 404
    single = db_client.get("/invoices/1")
    assert single.status_code == 200
    assert len(single.json()["items"]) == 1
    assert db_client.get("/invoices/999").status_code == 404

    # Verify Excel export
    exp = db_client.get("/export/excel")
    assert exp.status_code == 200
    assert "spreadsheetml" in exp.headers["content-type"]

    wb = openpyxl.load_workbook(BytesIO(exp.content))
    assert "Invoices" in wb.sheetnames
    assert "Line Items" in wb.sheetnames
    ws_inv = wb["Invoices"]
    assert ws_inv.max_row == 3  # 1 header + 2 invoices
    ws_items = wb["Line Items"]
    assert ws_items.max_row == 3  # 1 header + 2 items

    # Verify delete
    del_resp = db_client.delete("/invoices/1")
    assert del_resp.status_code == 200
    assert len(db_client.get("/invoices").json()) == 1


def test_batch_upload_mixed_files_and_within_batch_duplicates(db_client: TestClient):
    pdf_bytes = _make_pdf_bytes()
    valid_json = json.dumps(
        {
            "vendor_name": "Batch Corp",
            "invoice_number": "BATCH-001",
            "invoice_date": "2026-12-15",
            "gstin": "27AAPFU0939F1ZV",
            "subtotal": 1000.0,
            "gst_amount": 180.0,
            "total_amount": 1180.0,
            "items": [
                {
                    "item_name": "License",
                    "quantity": 1,
                    "unit_price": 1000.0,
                    "item_amount": 1000.0,
                }
            ],
        }
    )

    with patch(
        "app.services.gemini_service.GeminiService.extract_invoice_raw_json",
        side_effect=[valid_json, valid_json],
    ):
        resp = db_client.post(
            "/upload/batch",
            files=[
                ("files", ("first.pdf", pdf_bytes, "application/pdf")),
                ("files", ("bad.txt", b"not allowed", "text/plain")),
                ("files", ("dup.pdf", pdf_bytes, "application/pdf")),
            ],
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["total_files"] == 3
    assert data["succeeded"] == 2
    assert data["failed"] == 1
    assert data["approved"] == 1
    assert data["needs_review"] == 1

    r0, r1, r2 = data["results"]
    assert r0["success"] is True and r0["status"] == "Approved" and r0["saved"] is True
    assert r1["success"] is False and "Unsupported file format" in r1["error"]
    assert r2["success"] is True and r2["is_duplicate"] is True and r2["saved"] is False
    assert len(db_client.get("/invoices").json()) == 1


def test_dashboard_ui_served_at_root(db_client: TestClient):
    resp = db_client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "AI Invoice Reader" in resp.text


def test_edit_revalidate_and_file_preview(db_client: TestClient):
    pdf_bytes = _make_pdf_bytes("Edit Test Invoice")
    bad_json = json.dumps(
        {
            "vendor_name": "FixMe Corp",
            "invoice_number": "FIX-001",
            "invoice_date": "2026-12-15",
            "gstin": "27AAPFU0939F1ZZ",  # invalid checksum
            "subtotal": 500.0,
            "gst_amount": 90.0,
            "total_amount": 999.0,  # wrong total
            "items": [
                {
                    "item_name": "Support",
                    "quantity": 1,
                    "unit_price": 500.0,
                    "item_amount": 500.0,
                }
            ],
        }
    )

    with patch(
        "app.services.gemini_service.GeminiService.extract_invoice_raw_json",
        return_value=bad_json,
    ):
        up = db_client.post(
            "/upload",
            files={"file": ("fixme.pdf", pdf_bytes, "application/pdf")},
        )
    assert up.status_code == 200
    assert up.json()["status"] == "Needs Review"
    inv_id = up.json()["invoice_id"]

    # Side-by-side file preview endpoint should serve stored PDF
    preview = db_client.get(f"/invoices/{inv_id}/file")
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "application/pdf"
    assert preview.content == pdf_bytes

    # Reviewer fixes GSTIN and total via PATCH -> flips to Approved
    patch_resp = db_client.patch(
        f"/invoices/{inv_id}",
        json={
            "vendor_name": "FixMe Corp",
            "invoice_number": "FIX-001",
            "invoice_date": "2026-12-15",
            "gstin": "27AAPFU0939F1ZV",
            "subtotal": 500.0,
            "gst_amount": 90.0,
            "total_amount": 590.0,
        },
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()
    assert updated["status"] == "Approved"
    assert updated["validation_errors"] == []
    assert updated["has_file"] is True

    # Delete removes invoice and stored file
    assert db_client.delete(f"/invoices/{inv_id}").status_code == 200
    assert db_client.get(f"/invoices/{inv_id}/file").status_code == 404
