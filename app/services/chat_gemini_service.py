"""Gemini Function Calling orchestration for AI Invoice Reader Version 2."""

from datetime import datetime
import json
import logging
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import Settings, get_settings
from app.schemas.chat_schema import ChatResponse, PendingConfirmationInfo
from app.services.chat_tools import WRITE_TOOLS, execute_tool_call
from app.services.conversation_service import (
    append_message,
    classify_confirmation_reply,
    create_pending_confirmation,
    ensure_conversation,
    get_active_pending_confirmation,
    get_recent_messages,
    handle_pending_confirmation_turn,
    merge_context_from_tool_results,
    update_conversation_context,
)
from app.services.gemini_service import GeminiServiceError

logger = logging.getLogger("ai_invoice_reader.chat_gemini")

MAX_TOOL_ITERATIONS = 5


def build_gemini_tools() -> List[types.Tool]:
    """Declare the strictly bounded set of Python tools exposed to Gemini."""
    declarations = [
        types.FunctionDeclaration(
            name="search_invoices",
            description=(
                "Search stored invoices using optional filters such as vendor_name, invoice_number, "
                "invoice_date, start_date, end_date, month, year, status, gstin, item_name, "
                "minimum_amount, maximum_amount, sort_by, sort_order, and limit."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "vendor_name": types.Schema(type=types.Type.STRING, description="Vendor name substring."),
                    "invoice_number": types.Schema(type=types.Type.STRING, description="Invoice number or substring."),
                    "invoice_date": types.Schema(type=types.Type.STRING, description="Exact invoice date YYYY-MM-DD."),
                    "start_date": types.Schema(type=types.Type.STRING, description="Start date YYYY-MM-DD inclusive."),
                    "end_date": types.Schema(type=types.Type.STRING, description="End date YYYY-MM-DD inclusive."),
                    "month": types.Schema(type=types.Type.INTEGER, description="Month number 1-12."),
                    "year": types.Schema(type=types.Type.INTEGER, description="4-digit year, e.g., 2026."),
                    "status": types.Schema(
                        type=types.Type.STRING,
                        enum=["Approved", "Needs Review", "Rejected"],
                        description="Invoice status filter.",
                    ),
                    "gstin": types.Schema(type=types.Type.STRING, description="15-character GSTIN."),
                    "item_name": types.Schema(type=types.Type.STRING, description="Line item name or category keyword."),
                    "minimum_amount": types.Schema(type=types.Type.NUMBER, description="Minimum total_amount."),
                    "maximum_amount": types.Schema(type=types.Type.NUMBER, description="Maximum total_amount."),
                    "sort_by": types.Schema(
                        type=types.Type.STRING,
                        enum=["id", "invoice_date", "total_amount", "created_at"],
                        description="Column to sort by.",
                    ),
                    "sort_order": types.Schema(
                        type=types.Type.STRING,
                        enum=["asc", "desc"],
                        description="Sort direction.",
                    ),
                    "limit": types.Schema(type=types.Type.INTEGER, description="Maximum invoices to return (1-100)."),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_invoice_details",
            description="Retrieve complete details (including line items, status, and validation_errors) for a specific invoice by invoice_id or invoice_number.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "invoice_id": types.Schema(type=types.Type.INTEGER, description="Numeric database ID of the invoice."),
                    "invoice_number": types.Schema(type=types.Type.STRING, description="Invoice number string."),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="calculate_total",
            description=(
                "Calculate exact Decimal monetary totals from SQLite (total_amount, gst_amount, subtotal, or item_amount). "
                "Always use this tool for spending totals or GST sums rather than calculating manually."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "metric": types.Schema(
                        type=types.Type.STRING,
                        enum=["total_amount", "gst_amount", "subtotal", "item_amount"],
                        description="Which monetary metric to sum.",
                    ),
                    "vendor_name": types.Schema(type=types.Type.STRING, description="Filter by vendor name."),
                    "item_name": types.Schema(type=types.Type.STRING, description="Filter by line item name."),
                    "category_keyword": types.Schema(
                        type=types.Type.STRING,
                        description="Category keyword (e.g., stationery, electrical, hardware, it).",
                    ),
                    "status": types.Schema(
                        type=types.Type.STRING,
                        enum=["Approved", "Needs Review", "Rejected"],
                    ),
                    "start_date": types.Schema(type=types.Type.STRING, description="Start date YYYY-MM-DD."),
                    "end_date": types.Schema(type=types.Type.STRING, description="End date YYYY-MM-DD."),
                    "month": types.Schema(type=types.Type.INTEGER, description="Month number 1-12."),
                    "year": types.Schema(type=types.Type.INTEGER, description="4-digit year."),
                    "date_field": types.Schema(
                        type=types.Type.STRING,
                        enum=["invoice_date", "created_at"],
                        description="Use 'created_at' for upload date queries (e.g., uploaded this month), otherwise 'invoice_date'.",
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_spending_summary",
            description=(
                "Generate a spending summary with total amount, GST, invoice count, invoice IDs, "
                "and vendor breakdown, optionally filtered by category_or_item, vendor_name, month, year, or date range."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "category_or_item": types.Schema(
                        type=types.Type.STRING,
                        description="Category keyword (e.g., stationery) or specific item name.",
                    ),
                    "vendor_name": types.Schema(type=types.Type.STRING, description="Filter by vendor."),
                    "month": types.Schema(type=types.Type.INTEGER, description="Month 1-12."),
                    "year": types.Schema(type=types.Type.INTEGER, description="4-digit year."),
                    "start_date": types.Schema(type=types.Type.STRING, description="Start date YYYY-MM-DD."),
                    "end_date": types.Schema(type=types.Type.STRING, description="End date YYYY-MM-DD."),
                    "status": types.Schema(
                        type=types.Type.STRING,
                        enum=["Approved", "Needs Review", "Rejected"],
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_pending_invoices",
            description="Retrieve all invoices currently in 'Needs Review' status along with their validation errors.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "limit": types.Schema(type=types.Type.INTEGER, description="Maximum number of pending invoices (1-100)."),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="get_invoice_count",
            description="Count invoices matching optional status, vendor_name, month, year, or date range filters.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "status": types.Schema(
                        type=types.Type.STRING,
                        enum=["Approved", "Needs Review", "Rejected"],
                    ),
                    "vendor_name": types.Schema(type=types.Type.STRING),
                    "start_date": types.Schema(type=types.Type.STRING, description="Start date YYYY-MM-DD."),
                    "end_date": types.Schema(type=types.Type.STRING, description="End date YYYY-MM-DD."),
                    "month": types.Schema(type=types.Type.INTEGER, description="Month 1-12."),
                    "year": types.Schema(type=types.Type.INTEGER, description="4-digit year."),
                    "date_field": types.Schema(
                        type=types.Type.STRING,
                        enum=["invoice_date", "created_at"],
                        description="Use 'created_at' for upload counts (e.g., uploaded this month).",
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="approve_invoice",
            description=(
                "Request approval for a specific invoice by invoice_id. "
                "Checks validation rules and stages a confirmation prompt; never executes without explicit manager confirmation."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "invoice_id": types.Schema(type=types.Type.INTEGER, description="Numeric invoice ID to approve."),
                },
                required=["invoice_id"],
            ),
        ),
        types.FunctionDeclaration(
            name="reject_invoice",
            description=(
                "Request rejection of a specific invoice by invoice_id with an optional reason. "
                "Stages a confirmation prompt; never executes without explicit manager confirmation."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "invoice_id": types.Schema(type=types.Type.INTEGER, description="Numeric invoice ID to reject."),
                    "reason": types.Schema(type=types.Type.STRING, description="Optional rejection reason."),
                },
                required=["invoice_id"],
            ),
        ),
    ]
    return [types.Tool(function_declarations=declarations)]


def build_system_instruction(context: Dict[str, Any], current_date_iso: str) -> str:
    """Build strict grounded instructions + conversation reference context for Gemini."""
    context_json = json.dumps(context, ensure_ascii=False)
    return (
        "You are the AI Invoice Reader Assistant (Version 2) helping a manager query and manage "
        "stored invoices in an SQLite database.\n\n"
        f"Current local date: {current_date_iso}\n"
        f"Active conversation reference context: {context_json}\n\n"
        "STRICT RULES:\n"
        "1. NEVER invent, estimate, or guess any financial numbers, totals, invoice counts, dates, "
        "vendor names, GSTINs, or statuses. Every factual claim must come directly from a tool result.\n"
        "2. ALWAYS call `calculate_total` or `get_spending_summary` for financial totals, spending, or GST sums.\n"
        "3. NEVER generate or request execution of raw SQL. Only call the provided predefined tools.\n"
        "4. Use `last_invoice_ids` in the active conversation reference context to resolve references like "
        "'the first one' (index 0), 'the second one' (index 1), 'that invoice', or 'the next one'. "
        "Use `last_query_filters` to carry forward active filters on follow-ups like 'What about December?'.\n"
        "5. If a request is ambiguous (for example, an unstated invoice target or unclear date range when "
        "multiple years exist and context does not establish it), ask a concise clarifying question instead of guessing.\n"
        "6. When a tool returns `limitation_note` (such as keyword-based category matching because no explicit "
        "category column exists), briefly explain that limitation to the manager and report both matched line-item "
        "subtotal and matching invoices total accurately.\n"
        "7. When `approve_invoice` or `reject_invoice` returns `requires_confirmation: true`, clearly identify "
        "the invoice ID, invoice number, vendor, and amount, and ask the manager to confirm with Yes or No.\n"
        "8. When `approve_invoice` returns `blocked_by_validation: true`, explain that existing validation rules "
        "block approval and list the exact validation errors from the tool result.\n"
        "9. Keep responses clear, concise, and formatted in ₹ (INR) where amounts are reported."
    )


def _history_to_gemini_contents(
    conn: sqlite3.Connection, conversation_id: str, limit: int
) -> List[types.Content]:
    """Convert recent stored conversation turns into Gemini Content objects."""
    recent = get_recent_messages(conn, conversation_id, limit=limit)
    contents: List[types.Content] = []
    for msg in recent:
        role = "user" if msg.role == "user" else "model"
        contents.append(
            types.Content(role=role, parts=[types.Part.from_text(text=msg.content)])
        )
    return contents


class ChatAssistantService:
    """Coordinates Gemini Function Calling, tool execution, and conversation memory."""

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._client: Optional[genai.Client] = None

    def _get_client(self) -> genai.Client:
        if not self.settings.is_api_key_configured():
            raise GeminiServiceError(
                "GEMINI_API_KEY is not configured in .env.",
                status_code=503,
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.settings.GEMINI_API_KEY)
        return self._client

    def _generate_content(
        self,
        contents: List[types.Content],
        system_instruction: str,
        tools: List[types.Tool],
    ) -> Any:
        """Call Gemini generate_content with transient retry backoff."""
        client = self._get_client()
        max_attempts = 4
        for attempt in range(1, max_attempts + 1):
            try:
                return client.models.generate_content(
                    model=self.settings.GEMINI_MODEL,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        tools=tools,
                        temperature=0.0,
                    ),
                )
            except genai_errors.APIError as exc:
                code = getattr(exc, "code", None)
                msg = str(exc).lower()
                logger.warning(
                    "Gemini chat APIError (attempt %d/%d, code=%s): %s",
                    attempt,
                    max_attempts,
                    code,
                    exc,
                )
                if code in (401, 403) or "api key" in msg:
                    raise GeminiServiceError(
                        "Invalid or unauthorized Gemini API key.", status_code=401
                    ) from exc
                is_transient = (
                    code in (429, 500, 502, 503, 504)
                    or "quota" in msg
                    or "rate" in msg
                )
                if is_transient and attempt < max_attempts:
                    time.sleep(2.0 * attempt)
                    continue
                if code == 429 or "quota" in msg or "rate" in msg:
                    raise GeminiServiceError(
                        "Gemini API rate limit or quota exceeded.", status_code=429
                    ) from exc
                raise GeminiServiceError(
                    "Gemini API returned an error while processing your message.",
                    status_code=502,
                ) from exc
            except Exception as exc:
                logger.warning(
                    "Unexpected Gemini chat error (attempt %d/%d): %s",
                    attempt,
                    max_attempts,
                    exc,
                )
                if attempt < max_attempts:
                    time.sleep(2.0 * attempt)
                    continue
                raise GeminiServiceError(
                    "Failed to communicate with Gemini API.", status_code=502
                ) from exc

    def process_message(
        self,
        conn: sqlite3.Connection,
        conversation_id: str,
        message: str,
    ) -> ChatResponse:
        """Process one conversational turn with Python-enforced safety and memory."""
        context = ensure_conversation(conn, conversation_id)

        # 1. Check active or recently expired confirmation BEFORE persisting/calling Gemini.
        pending, just_expired = get_active_pending_confirmation(conn, conversation_id)
        append_message(conn, conversation_id, "user", message)

        if pending is not None:
            outcome = handle_pending_confirmation_turn(
                conn, conversation_id, message, pending
            )
            append_message(
                conn,
                conversation_id,
                "assistant",
                outcome["response"],
                tool_calls=(
                    [{"name": t, "confirmed": True} for t in outcome["tools_used"]]
                    if outcome["tools_used"]
                    else None
                ),
            )
            return ChatResponse(
                conversation_id=conversation_id,
                response=outcome["response"],
                requires_confirmation=outcome["requires_confirmation"],
                pending_confirmation=outcome["pending_confirmation"],
                referenced_invoice_ids=outcome["referenced_invoice_ids"],
                tools_used=outcome["tools_used"],
            )

        reply_class = classify_confirmation_reply(message)
        if just_expired and reply_class in ("yes", "no"):
            expired_msg = (
                "Your previous confirmation request has expired. No database changes were made. "
                "Please submit your request again if you still want to proceed."
            )
            append_message(conn, conversation_id, "assistant", expired_msg)
            return ChatResponse(
                conversation_id=conversation_id,
                response=expired_msg,
                requires_confirmation=False,
            )

        if reply_class == "yes":
            no_pending_msg = (
                "There is no active action awaiting confirmation in this conversation. "
                "Please specify which invoice you would like to view, approve, or reject."
            )
            append_message(conn, conversation_id, "assistant", no_pending_msg)
            return ChatResponse(
                conversation_id=conversation_id,
                response=no_pending_msg,
                requires_confirmation=False,
            )

        # 2. Build Gemini conversation history (excluding the just-appended message?
        #    No, _history_to_gemini_contents includes it as the latest 'user' Content!)
        contents = _history_to_gemini_contents(
            conn, conversation_id, limit=self.settings.CHAT_HISTORY_LIMIT
        )
        system_instruction = build_system_instruction(
            context, current_date_iso=datetime.now().strftime("%Y-%m-%d")
        )
        tools = build_gemini_tools()

        tool_calls_log: List[Dict[str, Any]] = []
        tool_results_log: List[Dict[str, Any]] = []
        executed_pairs: List[Tuple[str, Dict[str, Any], Dict[str, Any]]] = []
        tools_used: List[str] = []
        referenced_ids: List[int] = []
        staged_confirmation: Optional[PendingConfirmationInfo] = None
        final_text = ""

        for _ in range(MAX_TOOL_ITERATIONS):
            response = self._generate_content(contents, system_instruction, tools)
            function_calls = list(getattr(response, "function_calls", None) or [])

            if not function_calls:
                final_text = (getattr(response, "text", None) or "").strip()
                break

            candidates = getattr(response, "candidates", None) or []
            if candidates and getattr(candidates[0], "content", None) is not None:
                contents.append(candidates[0].content)
            else:
                contents.append(
                    types.Content(
                        role="model",
                        parts=[
                            types.Part.from_function_call(
                                name=fc.name, args=dict(fc.args or {})
                            )
                            for fc in function_calls
                        ],
                    )
                )

            response_parts: List[types.Part] = []
            for fc in function_calls:
                tool_name = fc.name
                raw_args = dict(fc.args or {})
                tool_result = execute_tool_call(conn, tool_name, raw_args)

                tools_used.append(tool_name)
                tool_calls_log.append({"name": tool_name, "args": raw_args})
                tool_results_log.append({"name": tool_name, "result": tool_result})
                executed_pairs.append((tool_name, raw_args, tool_result))

                ref_ids = tool_result.get("referenced_invoice_ids")
                if isinstance(ref_ids, list) and ref_ids:
                    referenced_ids = ref_ids

                if tool_name in WRITE_TOOLS and tool_result.get("can_confirm") is True:
                    staged_confirmation = create_pending_confirmation(
                        conn=conn,
                        conversation_id=conversation_id,
                        action=tool_result["action"],
                        invoice_id=int(tool_result["invoice_id"]),
                        reason=tool_result.get("reason"),
                        ttl_seconds=self.settings.CONFIRMATION_TTL_SECONDS,
                    )

                response_parts.append(
                    types.Part.from_function_response(
                        name=tool_name,
                        response={"result": tool_result},
                    )
                )

            contents.append(types.Content(role="user", parts=response_parts))

        if not final_text:
            if staged_confirmation is not None:
                action_verb = (
                    "approve"
                    if staged_confirmation.action == "approve_invoice"
                    else "reject"
                )
                final_text = (
                    f"Please confirm: Do you want to {action_verb} Invoice "
                    f"#{staged_confirmation.invoice_id} "
                    f"({staged_confirmation.invoice_number or 'N/A'}, Vendor: "
                    f"{staged_confirmation.vendor_name or 'N/A'})? (Yes/No)"
                )
            elif tool_results_log:
                final_text = (
                    "I retrieved the database results but could not formulate a complete summary. "
                    "Please try rephrasing your question."
                )
            else:
                final_text = "I could not generate a response. Please try again."

        updated_context = merge_context_from_tool_results(context, executed_pairs)
        update_conversation_context(conn, conversation_id, updated_context)

        append_message(
            conn,
            conversation_id,
            "assistant",
            final_text,
            tool_calls=tool_calls_log or None,
            tool_results=tool_results_log or None,
        )

        return ChatResponse(
            conversation_id=conversation_id,
            response=final_text,
            requires_confirmation=staged_confirmation is not None,
            pending_confirmation=staged_confirmation,
            referenced_invoice_ids=referenced_ids,
            tools_used=tools_used,
        )
