"""Conversation history, context tracking, and Python-enforced confirmation state."""

from datetime import datetime, timedelta, timezone
import json
import re
import sqlite3
from typing import Any, Dict, List, Literal, Optional, Tuple

from app.database.models import get_invoice_by_id
from app.schemas.chat_schema import (
    CancelConfirmationResponse,
    ChatHistoryResponse,
    ChatMessageRecord,
    PendingConfirmationInfo,
)
from app.services.chat_tools import execute_confirmed_action

AFFIRMATIVE_REPLIES = {
    "yes",
    "y",
    "yeah",
    "yep",
    "yes please",
    "confirm",
    "confirmed",
    "ok",
    "okay",
    "proceed",
    "go ahead",
    "do it",
    "sure",
}

NEGATIVE_REPLIES = {
    "no",
    "n",
    "nope",
    "nah",
    "no thanks",
    "cancel",
    "cancel it",
    "stop",
    "abort",
    "never mind",
    "nevermind",
    "dont",
    "don't",
    "do not",
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_reply(text: str) -> str:
    cleaned = re.sub(r"[.!?,]+$", "", text.strip().lower())
    return re.sub(r"\s+", " ", cleaned)


def classify_confirmation_reply(message: str) -> Literal["yes", "no", "ambiguous"]:
    """Classify a user reply strictly into yes, no, or ambiguous."""
    norm = _normalize_reply(message)
    if norm in AFFIRMATIVE_REPLIES:
        return "yes"
    if norm in NEGATIVE_REPLIES:
        return "no"
    return "ambiguous"


def ensure_conversation(conn: sqlite3.Connection, conversation_id: str) -> Dict[str, Any]:
    """Ensure a conversation row exists and return its stored last_context dict."""
    row = conn.execute(
        "SELECT last_context_json FROM conversations WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()
    if row is not None:
        try:
            return json.loads(row["last_context_json"] or "{}")
        except json.JSONDecodeError:
            return {}

    now = _utc_now().isoformat()
    conn.execute(
        """
        INSERT INTO conversations (conversation_id, last_context_json, created_at, updated_at)
        VALUES (?, '{}', ?, ?)
        """,
        (conversation_id, now, now),
    )
    conn.commit()
    return {}


def update_conversation_context(
    conn: sqlite3.Connection, conversation_id: str, context: Dict[str, Any]
) -> None:
    """Persist updated reference and query context for follow-up resolution."""
    ensure_conversation(conn, conversation_id)
    now = _utc_now().isoformat()
    conn.execute(
        """
        UPDATE conversations
        SET last_context_json = ?, updated_at = ?
        WHERE conversation_id = ?
        """,
        (json.dumps(context), now, conversation_id),
    )
    conn.commit()


def append_message(
    conn: sqlite3.Connection,
    conversation_id: str,
    role: Literal["user", "assistant", "tool"],
    content: str,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
    tool_results: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """Persist a conversation message turn."""
    ensure_conversation(conn, conversation_id)
    now = _utc_now().isoformat()
    cursor = conn.execute(
        """
        INSERT INTO conversation_messages (
            conversation_id, role, content, tool_calls_json, tool_results_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            conversation_id,
            role,
            content,
            json.dumps(tool_calls) if tool_calls is not None else None,
            json.dumps(tool_results) if tool_results is not None else None,
            now,
        ),
    )
    conn.execute(
        "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
        (now, conversation_id),
    )
    conn.commit()
    return int(cursor.lastrowid)


def get_recent_messages(
    conn: sqlite3.Connection, conversation_id: str, limit: int = 20
) -> List[ChatMessageRecord]:
    """Fetch recent conversation messages in chronological order."""
    rows = conn.execute(
        """
        SELECT id, conversation_id, role, content, tool_calls_json, tool_results_json, created_at
        FROM conversation_messages
        WHERE conversation_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (conversation_id, limit),
    ).fetchall()

    messages: List[ChatMessageRecord] = []
    for row in reversed(rows):
        tool_calls = None
        tool_results = None
        if row["tool_calls_json"]:
            try:
                tool_calls = json.loads(row["tool_calls_json"])
            except json.JSONDecodeError:
                tool_calls = None
        if row["tool_results_json"]:
            try:
                tool_results = json.loads(row["tool_results_json"])
            except json.JSONDecodeError:
                tool_results = None

        messages.append(
            ChatMessageRecord(
                id=int(row["id"]),
                conversation_id=row["conversation_id"],
                role=row["role"],
                content=row["content"],
                tool_calls=tool_calls,
                tool_results=tool_results,
                created_at=row["created_at"],
            )
        )
    return messages


def _row_to_pending_info(
    conn: sqlite3.Connection, row: sqlite3.Row
) -> PendingConfirmationInfo:
    inv = get_invoice_by_id(conn, int(row["invoice_id"]))
    return PendingConfirmationInfo(
        confirmation_id=int(row["id"]),
        action=row["action"],
        invoice_id=int(row["invoice_id"]),
        invoice_number=inv.invoice_number if inv else None,
        vendor_name=inv.vendor_name if inv else None,
        total_amount=inv.total_amount if inv else None,
        reason=row["reason"],
        expires_at=row["expires_at"],
    )


def get_active_pending_confirmation(
    conn: sqlite3.Connection, conversation_id: str
) -> Tuple[Optional[PendingConfirmationInfo], bool]:
    """Return (active_pending_info, just_expired). Expires stale rows automatically."""
    row = conn.execute(
        """
        SELECT *
        FROM pending_confirmations
        WHERE conversation_id = ? AND status = 'pending'
        ORDER BY id DESC
        LIMIT 1
        """,
        (conversation_id,),
    ).fetchone()
    if row is None:
        return None, False

    now = _utc_now()
    expires_at = datetime.fromisoformat(row["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if now >= expires_at:
        conn.execute(
            "UPDATE pending_confirmations SET status = 'expired' WHERE id = ?",
            (row["id"],),
        )
        conn.commit()
        return None, True

    return _row_to_pending_info(conn, row), False


def create_pending_confirmation(
    conn: sqlite3.Connection,
    conversation_id: str,
    action: Literal["approve_invoice", "reject_invoice"],
    invoice_id: int,
    reason: Optional[str] = None,
    ttl_seconds: int = 300,
) -> PendingConfirmationInfo:
    """Create a time-bounded single-use pending confirmation for a conversation."""
    ensure_conversation(conn, conversation_id)
    now = _utc_now()
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()

    # Cancel any older unconfirmed action in this conversation so confirmations never stack.
    conn.execute(
        """
        UPDATE pending_confirmations
        SET status = 'cancelled'
        WHERE conversation_id = ? AND status = 'pending'
        """,
        (conversation_id,),
    )

    cursor = conn.execute(
        """
        INSERT INTO pending_confirmations (
            conversation_id, action, invoice_id, reason, status, expires_at, created_at
        ) VALUES (?, ?, ?, ?, 'pending', ?, ?)
        """,
        (conversation_id, action, invoice_id, reason, expires_at, now.isoformat()),
    )
    conn.commit()

    row = conn.execute(
        "SELECT * FROM pending_confirmations WHERE id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    assert row is not None
    return _row_to_pending_info(conn, row)


def handle_pending_confirmation_turn(
    conn: sqlite3.Connection,
    conversation_id: str,
    message: str,
    pending: PendingConfirmationInfo,
) -> Dict[str, Any]:
    """Process a user's reply when a pending confirmation exists in Python."""
    decision = classify_confirmation_reply(message)

    if decision == "yes":
        # Double-check row is still pending and unexpired before executing.
        active, expired = get_active_pending_confirmation(conn, conversation_id)
        if expired or active is None or active.confirmation_id != pending.confirmation_id:
            return {
                "handled": True,
                "requires_confirmation": False,
                "pending_confirmation": None,
                "response": (
                    "Your previous confirmation request has expired or is no longer active. "
                    "Please request the action again."
                ),
                "tools_used": [],
                "referenced_invoice_ids": [pending.invoice_id],
            }

        outcome = execute_confirmed_action(
            conn,
            action=pending.action,
            invoice_id=pending.invoice_id,
            reason=pending.reason,
        )
        new_status = "confirmed" if outcome.get("success") else "cancelled"
        conn.execute(
            "UPDATE pending_confirmations SET status = ? WHERE id = ?",
            (new_status, pending.confirmation_id),
        )
        conn.commit()

        return {
            "handled": True,
            "requires_confirmation": False,
            "pending_confirmation": None,
            "response": outcome["message"],
            "tools_used": [pending.action],
            "referenced_invoice_ids": [pending.invoice_id],
        }

    if decision == "no":
        conn.execute(
            "UPDATE pending_confirmations SET status = 'cancelled' WHERE id = ?",
            (pending.confirmation_id,),
        )
        conn.commit()
        action_word = "approval" if pending.action == "approve_invoice" else "rejection"
        return {
            "handled": True,
            "requires_confirmation": False,
            "pending_confirmation": None,
            "response": (
                f"Cancelled the pending {action_word} for Invoice #{pending.invoice_id} "
                f"({pending.invoice_number or 'N/A'}). No database changes were made."
            ),
            "tools_used": [],
            "referenced_invoice_ids": [pending.invoice_id],
        }

    # Ambiguous reply -> do NOT execute, re-prompt explicitly
    action_verb = "approve" if pending.action == "approve_invoice" else "reject"
    return {
        "handled": True,
        "requires_confirmation": True,
        "pending_confirmation": pending,
        "response": (
            f"Your response was ambiguous, so no changes were made. "
            f"Please reply with 'Yes' to {action_verb} Invoice #{pending.invoice_id} "
            f"({pending.invoice_number or 'N/A'}), or 'No' to cancel."
        ),
        "tools_used": [],
        "referenced_invoice_ids": [pending.invoice_id],
    }


def cancel_pending_confirmation(
    conn: sqlite3.Connection, conversation_id: str
) -> CancelConfirmationResponse:
    """Explicitly cancel any active pending confirmation for a conversation."""
    active, expired = get_active_pending_confirmation(conn, conversation_id)
    if expired:
        return CancelConfirmationResponse(
            conversation_id=conversation_id,
            cancelled=False,
            message="The pending confirmation had already expired.",
        )
    if active is None:
        return CancelConfirmationResponse(
            conversation_id=conversation_id,
            cancelled=False,
            message="There is no active pending confirmation for this conversation.",
        )

    conn.execute(
        "UPDATE pending_confirmations SET status = 'cancelled' WHERE id = ?",
        (active.confirmation_id,),
    )
    conn.commit()
    return CancelConfirmationResponse(
        conversation_id=conversation_id,
        cancelled=True,
        message=f"Cancelled pending action ({active.action}) for Invoice #{active.invoice_id}.",
    )


def merge_context_from_tool_results(
    existing_context: Dict[str, Any],
    tool_calls_and_results: List[Tuple[str, Dict[str, Any], Dict[str, Any]]],
) -> Dict[str, Any]:
    """Update conversation reference context from executed tools."""
    ctx = dict(existing_context)
    for tool_name, tool_args, tool_res in tool_calls_and_results:
        ref_ids = tool_res.get("referenced_invoice_ids")
        if isinstance(ref_ids, list) and ref_ids:
            ctx["last_invoice_ids"] = ref_ids
            ctx["last_tool"] = tool_name

        if tool_name in ("search_invoices", "calculate_total", "get_spending_summary"):
            saved_filters = {}
            for key in (
                "vendor_name",
                "category_or_item",
                "category_keyword",
                "item_name",
                "month",
                "year",
                "start_date",
                "end_date",
                "status",
                "metric",
            ):
                if tool_args.get(key) is not None:
                    saved_filters[key] = tool_args[key]
            if saved_filters:
                ctx["last_query_filters"] = saved_filters
    return ctx


def get_conversation_history(
    conn: sqlite3.Connection, conversation_id: str
) -> ChatHistoryResponse:
    """Return full conversation history, active pending confirmation, and context."""
    context = ensure_conversation(conn, conversation_id)
    messages = get_recent_messages(conn, conversation_id, limit=200)
    pending, _ = get_active_pending_confirmation(conn, conversation_id)
    return ChatHistoryResponse(
        conversation_id=conversation_id,
        messages=messages,
        pending_confirmation=pending,
        last_context=context,
    )
