"""Comprehensive tests for AI Invoice Reader Version 2 conversational assistant."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import Settings, get_settings
from app.database.database import get_connection, get_db, init_db
from app.database.models import get_invoice_by_id, save_invoice
from app.main import app
from app.schemas.invoice_schema import NormalizedInvoice, NormalizedItem, ValidationResult
from app.services.chat_tools import execute_tool_call


def _seed_sample_invoices(conn):
    """Insert deterministic valid and Needs Review invoices for V2 testing."""
    inv1 = NormalizedInvoice(
        vendor_name="ABC Traders",
        invoice_number="ABC-001",
        invoice_date="2026-11-10",
        raw_invoice_date="2026-11-10",
        gstin="27AAPFU0939F1ZV",
        subtotal=Decimal("10000.00"),
        gst_amount=Decimal("1800.00"),
        total_amount=Decimal("11800.00"),
        items=[
            NormalizedItem(
                item_name="A4 Printing Paper",
                quantity=Decimal("20"),
                unit_price=Decimal("250.00"),
                item_amount=Decimal("5000.00"),
            ),
            NormalizedItem(
                item_name="Ball Pen Box",
                quantity=Decimal("50"),
                unit_price=Decimal("100.00"),
                item_amount=Decimal("5000.00"),
            ),
        ],
    )
    val1 = ValidationResult(
        status="Needs Review",  # Validated fields except manually held for approval test
        validation_errors=[],
        date_valid=True,
        total_valid=True,
        gstin_structurally_valid=True,
    )
    rec1 = save_invoice(conn, inv1, val1)

    inv2 = NormalizedInvoice(
        vendor_name="ABC Traders",
        invoice_number="ABC-002",
        invoice_date="2026-11-18",
        raw_invoice_date="2026-11-18",
        gstin="27AAPFU0939F1ZV",
        subtotal=Decimal("2450.00"),
        gst_amount=Decimal("441.00"),
        total_amount=Decimal("2891.00"),
        items=[
            NormalizedItem(
                item_name="Notebook Pack",
                quantity=Decimal("10"),
                unit_price=Decimal("245.00"),
                item_amount=Decimal("2450.00"),
            ),
        ],
    )
    val2 = ValidationResult(
        status="Needs Review",
        validation_errors=["Invalid GSTIN checksum mismatch."],
        date_valid=True,
        total_valid=True,
        gstin_structurally_valid=False,
    )
    rec2 = save_invoice(conn, inv2, val2)

    inv3 = NormalizedInvoice(
        vendor_name="TechNova Solutions",
        invoice_number="TN-900",
        invoice_date="2026-12-05",
        raw_invoice_date="2026-12-05",
        gstin="27AAPFU0939F1ZV",
        subtotal=Decimal("50000.00"),
        gst_amount=Decimal("9000.00"),
        total_amount=Decimal("59000.00"),
        items=[
            NormalizedItem(
                item_name="Office Laptop",
                quantity=Decimal("1"),
                unit_price=Decimal("50000.00"),
                item_amount=Decimal("50000.00"),
            ),
        ],
    )
    val3 = ValidationResult(
        status="Approved",
        validation_errors=[],
        date_valid=True,
        total_valid=True,
        gstin_structurally_valid=True,
    )
    rec3 = save_invoice(conn, inv3, val3)
    return rec1, rec2, rec3


@pytest.fixture()
def v2_env(tmp_path: Path):
    db_file = tmp_path / "test_v2.db"
    init_db(db_file)
    conn = get_connection(db_file)
    seeded = _seed_sample_invoices(conn)
    conn.close()

    def _override_get_db():
        c = get_connection(db_file)
        try:
            yield c
        finally:
            c.close()

    test_cfg = Settings(
        DATABASE_PATH=str(db_file),
        UPLOAD_DIR=tmp_path / "uploads",
        GEMINI_API_KEY="test-fake-key",
        CONFIRMATION_TTL_SECONDS=300,
    )
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_settings] = lambda: test_cfg

    with TestClient(app) as client:
        yield client, db_file, seeded

    app.dependency_overrides.clear()


def _fake_fc_response(function_calls=None, text=""):
    return SimpleNamespace(
        function_calls=function_calls or [],
        text=text,
        candidates=[],
    )


def _fc(name: str, args: dict):
    return SimpleNamespace(name=name, args=args)


def test_tools_calculate_total_and_spending_summary_decimal(v2_env):
    _, db_file, (rec1, rec2, rec3) = v2_env
    conn = get_connection(db_file)
    try:
        nov_total = execute_tool_call(
            conn, "calculate_total", {"month": 11, "year": 2026}
        )
        assert nov_total["invoice_count"] == 2
        assert nov_total["total_amount"] == 14691.0  # 11800 + 2891

        gst_total = execute_tool_call(conn, "calculate_total", {"metric": "gst_amount"})
        assert gst_total["total_amount"] == 11241.0  # 1800 + 441 + 9000

        stationery = execute_tool_call(
            conn,
            "get_spending_summary",
            {"category_or_item": "stationery", "month": 11, "year": 2026},
        )
        assert stationery["invoice_count"] == 2
        assert stationery["matched_items_amount"] == 12450.0  # 5000 + 5000 + 2450
        assert "limitation_note" in stationery

        highest = execute_tool_call(
            conn,
            "search_invoices",
            {"sort_by": "total_amount", "sort_order": "desc", "limit": 1},
        )
        assert highest["invoices"][0]["id"] == rec3.id

        # Rule 5: Invoice #2 has unresolved validation errors -> cannot approve
        blocked = execute_tool_call(conn, "approve_invoice", {"invoice_id": rec2.id})
        assert blocked["can_confirm"] is False
        assert blocked["blocked_by_validation"] is True

        # Invoice #1 has 0 validation errors -> eligible for confirmation staging
        allowed = execute_tool_call(conn, "approve_invoice", {"invoice_id": rec1.id})
        assert allowed["can_confirm"] is True
        assert allowed["requires_confirmation"] is True
    finally:
        conn.close()


def test_tool_validation_rejects_sql_injection_and_unknown_tools(v2_env):
    _, db_file, _ = v2_env
    conn = get_connection(db_file)
    try:
        bad_tool = execute_tool_call(conn, "execute_sql", {"query": "DROP TABLE invoices;"})
        assert bad_tool["error"] is True

        bad_sort = execute_tool_call(
            conn, "search_invoices", {"sort_by": "id; DROP TABLE invoices;--"}
        )
        assert bad_sort["error"] is True
        assert bad_sort["validation_error"] is True

        missing_inv = execute_tool_call(conn, "get_invoice_details", {"invoice_id": 9999})
        assert missing_inv["found"] is False
    finally:
        conn.close()


def test_chat_read_followup_and_confirmation_lifecycle(v2_env):
    client, db_file, (rec1, rec2, _) = v2_env

    # 1. Read query: ABC Traders invoices (saves referenced_invoice_ids into conversation context)
    with patch(
        "app.services.chat_gemini_service.ChatAssistantService._generate_content",
        side_effect=[
            _fake_fc_response([_fc("search_invoices", {"vendor_name": "ABC Traders"})]),
            _fake_fc_response(text="I found 2 invoices from ABC Traders."),
        ],
    ):
        r1 = client.post(
            "/chat",
            json={"conversation_id": "conv_mgr_1", "message": "Show me all invoices from ABC Traders."},
        )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["requires_confirmation"] is False
    assert set(d1["referenced_invoice_ids"]) == {rec1.id, rec2.id}

    # 2. Follow-up: Approve the first one -> stages confirmation (DB NOT mutated yet)
    with patch(
        "app.services.chat_gemini_service.ChatAssistantService._generate_content",
        side_effect=[
            _fake_fc_response([_fc("approve_invoice", {"invoice_id": rec1.id})]),
            _fake_fc_response(
                text=f"Please confirm: Do you want to approve Invoice #{rec1.id} (ABC-001)? (Yes/No)"
            ),
        ],
    ) as mock_gen:
        r2 = client.post(
            "/chat",
            json={"conversation_id": "conv_mgr_1", "message": "Approve the first one."},
        )
        # Verify context injected into Gemini system_instruction contains last_invoice_ids
        system_prompt_passed = mock_gen.call_args_list[0].args[1]
        assert str(rec1.id) in system_prompt_passed

    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["requires_confirmation"] is True
    assert d2["pending_confirmation"]["invoice_id"] == rec1.id
    assert d2["pending_confirmation"]["action"] == "approve_invoice"

    # Cross-conversation isolation: conv_other cannot confirm conv_mgr_1's pending action
    r_other = client.post(
        "/chat",
        json={"conversation_id": "conv_other", "message": "Yes"},
    )
    assert r_other.status_code == 200
    assert "no active action awaiting confirmation" in r_other.json()["response"].lower()

    # Verify DB is still Needs Review
    conn = get_connection(db_file)
    assert get_invoice_by_id(conn, rec1.id).status == "Needs Review"
    conn.close()

    # 3. Reply "No" -> cancels pending confirmation, no DB change
    r3 = client.post("/chat", json={"conversation_id": "conv_mgr_1", "message": "No"})
    assert r3.status_code == 200
    assert r3.json()["requires_confirmation"] is False
    assert "cancelled" in r3.json()["response"].lower()

    # 4. Stage again, test ambiguous reply, then confirm with "Yes"
    with patch(
        "app.services.chat_gemini_service.ChatAssistantService._generate_content",
        side_effect=[
            _fake_fc_response([_fc("approve_invoice", {"invoice_id": rec1.id})]),
            _fake_fc_response(text=f"Confirm approval of Invoice #{rec1.id}?"),
        ],
    ):
        r4 = client.post(
            "/chat",
            json={"conversation_id": "conv_mgr_1", "message": f"Approve invoice #{rec1.id}"},
        )
    assert r4.json()["requires_confirmation"] is True

    # Ambiguous reply must NOT execute
    r_ambig = client.post(
        "/chat",
        json={"conversation_id": "conv_mgr_1", "message": "maybe later"},
    )
    assert r_ambig.status_code == 200
    assert r_ambig.json()["requires_confirmation"] is True
    conn = get_connection(db_file)
    assert get_invoice_by_id(conn, rec1.id).status == "Needs Review"
    conn.close()

    # Explicit "Yes" executes in Python without calling Gemini
    r_yes = client.post("/chat", json={"conversation_id": "conv_mgr_1", "message": "Yes"})
    assert r_yes.status_code == 200
    assert r_yes.json()["requires_confirmation"] is False
    assert "approved successfully" in r_yes.json()["response"].lower()

    conn = get_connection(db_file)
    assert get_invoice_by_id(conn, rec1.id).status == "Approved"
    conn.close()

    # 5. Double confirmation replay protection: sending "Yes" again does nothing
    r_replay = client.post("/chat", json={"conversation_id": "conv_mgr_1", "message": "Yes"})
    assert r_replay.status_code == 200
    assert "no active action awaiting confirmation" in r_replay.json()["response"].lower()

    # 6. Check persisted chat history endpoint
    hist = client.get("/chat/history/conv_mgr_1")
    assert hist.status_code == 200
    assert len(hist.json()["messages"]) >= 6


def test_expired_confirmation_and_rejection_with_reason(v2_env):
    client, db_file, (_, rec2, _) = v2_env

    # Stage rejection of invoice #2 (which has validation errors — managers CAN reject invalid invoices)
    with patch(
        "app.services.chat_gemini_service.ChatAssistantService._generate_content",
        side_effect=[
            _fake_fc_response(
                [_fc("reject_invoice", {"invoice_id": rec2.id, "reason": "GSTIN checksum invalid"})]
            ),
            _fake_fc_response(text=f"Confirm rejecting Invoice #{rec2.id}? (Yes/No)"),
        ],
    ):
        r1 = client.post(
            "/chat",
            json={"conversation_id": "conv_exp", "message": f"Reject invoice #{rec2.id} due to invalid GSTIN"},
        )
    assert r1.json()["requires_confirmation"] is True
    conf_id = r1.json()["pending_confirmation"]["confirmation_id"]

    # Force expiry in SQLite
    conn = get_connection(db_file)
    past = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    conn.execute("UPDATE pending_confirmations SET expires_at = ? WHERE id = ?", (past, conf_id))
    conn.commit()
    conn.close()

    # Sending "Yes" after expiry must NOT execute
    r_exp = client.post("/chat", json={"conversation_id": "conv_exp", "message": "Yes"})
    assert r_exp.status_code == 200
    assert "expired" in r_exp.json()["response"].lower()
    conn = get_connection(db_file)
    assert get_invoice_by_id(conn, rec2.id).status == "Needs Review"
    conn.close()

    # Stage again, test /chat/cancel, then stage and confirm with Yes
    with patch(
        "app.services.chat_gemini_service.ChatAssistantService._generate_content",
        side_effect=[
            _fake_fc_response(
                [_fc("reject_invoice", {"invoice_id": rec2.id, "reason": "GSTIN checksum invalid"})]
            ),
            _fake_fc_response(text=f"Confirm rejecting Invoice #{rec2.id}?"),
        ],
    ):
        client.post(
            "/chat",
            json={"conversation_id": "conv_exp", "message": f"Reject invoice #{rec2.id}"},
        )

    cancel_resp = client.post("/chat/cancel", json={"conversation_id": "conv_exp"})
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["cancelled"] is True

    # Stage once more and confirm
    with patch(
        "app.services.chat_gemini_service.ChatAssistantService._generate_content",
        side_effect=[
            _fake_fc_response(
                [_fc("reject_invoice", {"invoice_id": rec2.id, "reason": "GSTIN checksum invalid"})]
            ),
            _fake_fc_response(text=f"Confirm rejecting Invoice #{rec2.id}?"),
        ],
    ):
        client.post(
            "/chat",
            json={"conversation_id": "conv_exp", "message": f"Reject invoice #{rec2.id}"},
        )

    r_yes = client.post("/chat", json={"conversation_id": "conv_exp", "message": "Yes"})
    assert r_yes.status_code == 200
    assert "rejected" in r_yes.json()["response"].lower()

    conn = get_connection(db_file)
    updated = get_invoice_by_id(conn, rec2.id)
    assert updated.status == "Rejected"
    assert updated.rejection_reason == "GSTIN checksum invalid"
    conn.close()
