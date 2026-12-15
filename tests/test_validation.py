"""Unit tests for Day 2 JSON normalization and deterministic invoice validation."""

from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.services.invoice_extractor import (
    InvoiceExtractionError,
    parse_and_normalize_invoice,
)
from app.services.validation_service import (
    compute_gstin_checksum_char,
    validate_gstin,
    validate_invoice,
)


def _valid_raw_json(**overrides) -> str:
    payload = {
        "vendor_name": "Acme Tech Pvt Ltd",
        "invoice_number": "INV-2026-001",
        "invoice_date": "15-12-2026",
        "gstin": "27AAPFU0939F1ZV",
        "subtotal": 2000.0,
        "gst_amount": 360.0,
        "cgst_amount": 180.0,
        "sgst_amount": 180.0,
        "igst_amount": None,
        "discount_amount": None,
        "additional_charges": None,
        "round_off": None,
        "total_amount": 2360.0,
        "items": [
            {
                "item_name": "Cloud Hosting",
                "quantity": 2,
                "unit_price": 1000.0,
                "item_amount": 2000.0,
            }
        ],
    }
    payload.update(overrides)
    return json.dumps(payload)


def test_valid_invoice_is_approved():
    normalized = parse_and_normalize_invoice(_valid_raw_json())
    assert normalized.invoice_date == "2026-12-15"
    assert normalized.total_amount == Decimal("2360.00")

    result = validate_invoice(normalized)
    assert result.status == "Approved"
    assert result.validation_errors == []
    assert result.gstin_structurally_valid is True
    assert result.date_valid is True
    assert result.total_valid is True


def test_currency_string_and_markdown_fences_normalized():
    raw = "```json\n" + _valid_raw_json(
        subtotal="₹2,000.00",
        gst_amount="Rs. 360",
        total_amount="INR 2,360.00",
        gstin=" 27aapfu0939f1zv ",
    ) + "\n```"
    normalized = parse_and_normalize_invoice(raw)
    assert normalized.gstin == "27AAPFU0939F1ZV"
    assert normalized.subtotal == Decimal("2000.00")
    assert normalized.total_amount == Decimal("2360.00")
    assert validate_invoice(normalized).status == "Approved"


def test_malformed_json_raises_extraction_error():
    with pytest.raises(InvoiceExtractionError):
        parse_and_normalize_invoice("{bad json")


def test_incorrect_total_flags_needs_review():
    normalized = parse_and_normalize_invoice(_valid_raw_json(total_amount=2500.0))
    result = validate_invoice(normalized)
    assert result.status == "Needs Review"
    assert result.total_valid is False
    assert any("Total mismatch" in err for err in result.validation_errors)


def test_discount_and_round_off_supported_in_total_check():
    normalized = parse_and_normalize_invoice(
        _valid_raw_json(
            subtotal=2000.0,
            gst_amount=360.0,
            discount_amount=100.0,
            additional_charges=50.0,
            round_off=-0.40,
            total_amount=2309.60,
        )
    )
    result = validate_invoice(normalized)
    assert result.status == "Approved"


def test_invalid_calendar_date_flags_needs_review():
    normalized = parse_and_normalize_invoice(_valid_raw_json(invoice_date="2026-02-30"))
    result = validate_invoice(normalized)
    assert result.status == "Needs Review"
    assert result.date_valid is False
    assert any("Invalid or unrecognized invoice date" in err for err in result.validation_errors)


def test_gstin_checksum_and_state_code_validation():
    # Official GSTN test vector: 27AAPFU0939F1Z -> V
    assert compute_gstin_checksum_char("27AAPFU0939F1Z") == "V"
    ok, errs = validate_gstin("27AAPFU0939F1ZV")
    assert ok is True and errs == []

    # Wrong check digit (Z instead of V)
    ok_bad, errs_bad = validate_gstin("27AAPFU0939F1ZZ")
    assert ok_bad is False
    assert any("checksum mismatch" in e for e in errs_bad)

    # Invalid state code 90
    ok_state, errs_state = validate_gstin("90AAPFU0939F1ZV")
    assert ok_state is False
    assert any("state code" in e for e in errs_state)


def test_missing_fields_and_duplicate_callback():
    normalized = parse_and_normalize_invoice(
        _valid_raw_json(vendor_name=None, invoice_number="INV-DUP-1")
    )
    result = validate_invoice(
        normalized,
        is_duplicate_fn=lambda gstin, inv_no, vendor: inv_no == "INV-DUP-1",
    )
    assert result.status == "Needs Review"
    assert result.is_duplicate is True
    assert any("Missing vendor name" in e for e in result.validation_errors)
    assert any("Duplicate invoice detected" in e for e in result.validation_errors)
