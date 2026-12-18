"""Validated Python tools for Gemini Function Calling in AI Invoice Reader V2.

All database reads use parameterized SQL templates and strict Pydantic argument
validation. All monetary aggregations use Decimal precision in Python.
Write tools (approve_invoice, reject_invoice) NEVER mutate the database directly
during the LLM tool-calling phase; they validate business rules and return a
staging payload so ConversationService enforces explicit Yes/No confirmation.
"""

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import re
import sqlite3
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError, model_validator

from app.database.models import get_all_invoices, get_invoice_by_id, update_invoice_status
from app.schemas.invoice_schema import InvoiceRecord

ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")

SORT_COLUMN_MAP = {
    "id": "i.id",
    "invoice_date": "i.invoice_date",
    "total_amount": "i.total_amount",
    "created_at": "i.created_at",
}

SORT_ORDER_MAP = {
    "asc": "ASC",
    "desc": "DESC",
}

METRIC_COLUMN_MAP = {
    "total_amount": "i.total_amount",
    "gst_amount": "i.gst_amount",
    "subtotal": "i.subtotal",
}

# Explicit keyword taxonomy used when the DB lacks a dedicated category column.
CATEGORY_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "stationery": (
        "stationery",
        "stationary",
        "paper",
        "a4",
        "pen",
        "pencil",
        "notebook",
        "register",
        "stapler",
        "folder",
        "file",
        "envelope",
        "marker",
        "highlighter",
        "eraser",
        "glue",
        "sticky",
        "clip",
        "diary",
        "toner",
        "ink",
        "xerox",
        "print",
    ),
    "electrical": (
        "wire",
        "cable",
        "switch",
        "mcb",
        "socket",
        "junction",
        "bulb",
        "led",
        "tape",
        "electric",
        "fan",
        "breaker",
    ),
    "hardware": (
        "hinge",
        "screw",
        "nail",
        "bolt",
        "nut",
        "paint",
        "brush",
        "putty",
        "hammer",
        "drill",
        "lock",
        "handle",
    ),
    "it": (
        "laptop",
        "monitor",
        "keyboard",
        "mouse",
        "software",
        "license",
        "server",
        "cloud",
        "router",
        "ssd",
        "ram",
        "hosting",
    ),
}


class ToolExecutionError(Exception):
    """Raised when tool arguments or execution preconditions fail."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _to_decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0.00")
    return Decimal(str(value))


def _format_money(value: Decimal) -> float:
    return float(_quantize_money(value))


def _validate_iso_date(value: Optional[str], field_name: str) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not ISO_DATE_PATTERN.match(cleaned):
        raise ValueError(f"{field_name} must be in YYYY-MM-DD format (got '{value}').")
    datetime.strptime(cleaned, "%Y-%m-%d")
    return cleaned


def _resolve_keywords(term: str) -> Tuple[List[str], str]:
    """Return search keywords and whether the term matched a predefined category."""
    normalized = term.strip().lower()
    if normalized in CATEGORY_KEYWORDS:
        return list(CATEGORY_KEYWORDS[normalized]), "category_keyword_taxonomy"
    return [normalized], "item_name_substring"


class SearchInvoicesArgs(BaseModel):
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None
    gstin: Optional[str] = None
    item_name: Optional[str] = None
    minimum_amount: Optional[float] = Field(default=None, ge=0)
    maximum_amount: Optional[float] = Field(default=None, ge=0)
    sort_by: Literal["id", "invoice_date", "total_amount", "created_at"] = "id"
    sort_order: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def _validate_dates(self) -> "SearchInvoicesArgs":
        self.invoice_date = _validate_iso_date(self.invoice_date, "invoice_date")
        self.start_date = _validate_iso_date(self.start_date, "start_date")
        self.end_date = _validate_iso_date(self.end_date, "end_date")
        return self


class GetInvoiceDetailsArgs(BaseModel):
    invoice_id: Optional[int] = Field(default=None, ge=1)
    invoice_number: Optional[str] = None

    @model_validator(mode="after")
    def _require_identifier(self) -> "GetInvoiceDetailsArgs":
        if self.invoice_id is None and not (self.invoice_number and self.invoice_number.strip()):
            raise ValueError("Either invoice_id or invoice_number must be provided.")
        if self.invoice_number:
            self.invoice_number = self.invoice_number.strip()
        return self


class CalculateTotalArgs(BaseModel):
    metric: Literal["total_amount", "gst_amount", "subtotal", "item_amount"] = "total_amount"
    vendor_name: Optional[str] = None
    item_name: Optional[str] = None
    category_keyword: Optional[str] = None
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    date_field: Literal["invoice_date", "created_at"] = "invoice_date"

    @model_validator(mode="after")
    def _validate_dates(self) -> "CalculateTotalArgs":
        self.start_date = _validate_iso_date(self.start_date, "start_date")
        self.end_date = _validate_iso_date(self.end_date, "end_date")
        return self


class GetSpendingSummaryArgs(BaseModel):
    category_or_item: Optional[str] = None
    vendor_name: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None

    @model_validator(mode="after")
    def _validate_dates(self) -> "GetSpendingSummaryArgs":
        self.start_date = _validate_iso_date(self.start_date, "start_date")
        self.end_date = _validate_iso_date(self.end_date, "end_date")
        return self


class GetPendingInvoicesArgs(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)


class GetInvoiceCountArgs(BaseModel):
    status: Optional[Literal["Approved", "Needs Review", "Rejected"]] = None
    vendor_name: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=1900, le=2100)
    date_field: Literal["invoice_date", "created_at"] = "invoice_date"

    @model_validator(mode="after")
    def _validate_dates(self) -> "GetInvoiceCountArgs":
        self.start_date = _validate_iso_date(self.start_date, "start_date")
        self.end_date = _validate_iso_date(self.end_date, "end_date")
        return self


class ApproveInvoiceArgs(BaseModel):
    invoice_id: int = Field(..., ge=1)


class RejectInvoiceArgs(BaseModel):
    invoice_id: int = Field(..., ge=1)
    reason: Optional[str] = Field(default=None, max_length=500)


def _append_date_filters(
    where_clauses: List[str],
    params: List[Any],
    *,
    date_field: str = "invoice_date",
    exact_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
) -> bool:
    """Append parameterized ISO-safe date filter clauses. Returns True if any date filter applied."""
    applied = False
    col = "i.invoice_date" if date_field == "invoice_date" else "substr(i.created_at, 1, 10)"

    if any(v is not None for v in (exact_date, start_date, end_date, month, year)):
        applied = True
        if date_field == "invoice_date":
            # Exclude non-ISO invalid date strings (e.g. '30/02/2026') from lexicographical range checks.
            where_clauses.append(
                "i.invoice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
            )

    if exact_date:
        where_clauses.append(f"{col} = ?")
        params.append(exact_date)
    if start_date:
        where_clauses.append(f"{col} >= ?")
        params.append(start_date)
    if end_date:
        where_clauses.append(f"{col} <= ?")
        params.append(end_date)
    if year is not None:
        where_clauses.append(f"substr({col}, 1, 4) = ?")
        params.append(f"{year:04d}")
    if month is not None:
        where_clauses.append(f"substr({col}, 6, 2) = ?")
        params.append(f"{month:02d}")

    return applied


def _count_unparsed_invoice_dates(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM invoices
        WHERE invoice_date IS NULL
           OR invoice_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        """
    ).fetchone()
    return int(row["cnt"]) if row else 0


def _build_invoice_where(
    *,
    vendor_name: Optional[str] = None,
    invoice_number: Optional[str] = None,
    invoice_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
    status: Optional[str] = None,
    gstin: Optional[str] = None,
    item_name: Optional[str] = None,
    minimum_amount: Optional[float] = None,
    maximum_amount: Optional[float] = None,
    date_field: str = "invoice_date",
) -> Tuple[str, List[Any], bool]:
    where_clauses: List[str] = []
    params: List[Any] = []

    if vendor_name and vendor_name.strip():
        where_clauses.append("LOWER(COALESCE(i.vendor_name, '')) LIKE LOWER(?)")
        params.append(f"%{vendor_name.strip()}%")
    if invoice_number and invoice_number.strip():
        where_clauses.append("LOWER(COALESCE(i.invoice_number, '')) LIKE LOWER(?)")
        params.append(f"%{invoice_number.strip()}%")
    if status:
        where_clauses.append("i.status = ?")
        params.append(status)
    if gstin and gstin.strip():
        where_clauses.append("UPPER(COALESCE(i.gstin, '')) = UPPER(?)")
        params.append(gstin.strip())
    if minimum_amount is not None:
        where_clauses.append("i.total_amount >= ?")
        params.append(minimum_amount)
    if maximum_amount is not None:
        where_clauses.append("i.total_amount <= ?")
        params.append(maximum_amount)
    if item_name and item_name.strip():
        keywords, _ = _resolve_keywords(item_name)
        like_parts = ["LOWER(COALESCE(it.item_name, '')) LIKE LOWER(?)" for _ in keywords]
        where_clauses.append(
            f"EXISTS (SELECT 1 FROM invoice_items it WHERE it.invoice_id = i.id AND ({' OR '.join(like_parts)}))"
        )
        params.extend(f"%{kw}%" for kw in keywords)

    date_applied = _append_date_filters(
        where_clauses,
        params,
        date_field=date_field,
        exact_date=invoice_date,
        start_date=start_date,
        end_date=end_date,
        month=month,
        year=year,
    )

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    return where_sql, params, date_applied


def _summarize_invoice_record(record: InvoiceRecord) -> Dict[str, Any]:
    return {
        "id": record.id,
        "vendor_name": record.vendor_name,
        "invoice_number": record.invoice_number,
        "invoice_date": record.invoice_date,
        "gstin": record.gstin,
        "subtotal": record.subtotal,
        "gst_amount": record.gst_amount,
        "total_amount": record.total_amount,
        "status": record.status,
        "rejection_reason": record.rejection_reason,
        "validation_errors": record.validation_errors,
        "items_count": len(record.items),
        "created_at": record.created_at,
    }


def search_invoices(conn: sqlite3.Connection, args: SearchInvoicesArgs) -> Dict[str, Any]:
    """Search invoices using validated filters and return matching records."""
    where_sql, params, date_applied = _build_invoice_where(
        vendor_name=args.vendor_name,
        invoice_number=args.invoice_number,
        invoice_date=args.invoice_date,
        start_date=args.start_date,
        end_date=args.end_date,
        month=args.month,
        year=args.year,
        status=args.status,
        gstin=args.gstin,
        item_name=args.item_name,
        minimum_amount=args.minimum_amount,
        maximum_amount=args.maximum_amount,
    )

    sort_col = SORT_COLUMN_MAP[args.sort_by]
    sort_dir = SORT_ORDER_MAP[args.sort_order]

    # When sorting by total_amount or invoice_date, keep NULLs/invalid dates predictable.
    order_sql = f"ORDER BY {sort_col} {sort_dir}, i.id DESC"
    if args.sort_by == "invoice_date":
        where_extra = "i.invoice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
        if where_sql:
            where_sql = f"{where_sql} AND {where_extra}"
        else:
            where_sql = f"WHERE {where_extra}"
        date_applied = True

    sql = f"""
        SELECT i.id
        FROM invoices i
        {where_sql}
        {order_sql}
        LIMIT ?
    """
    rows = conn.execute(sql, (*params, args.limit)).fetchall()
    invoices: List[Dict[str, Any]] = []
    for row in rows:
        rec = get_invoice_by_id(conn, int(row["id"]))
        if rec is not None:
            summary = _summarize_invoice_record(rec)
            summary["items"] = [it.model_dump() for it in rec.items]
            invoices.append(summary)

    result: Dict[str, Any] = {
        "count": len(invoices),
        "invoices": invoices,
        "referenced_invoice_ids": [inv["id"] for inv in invoices],
        "active_filters": args.model_dump(exclude_none=True),
    }
    if date_applied:
        unparsed = _count_unparsed_invoice_dates(conn)
        if unparsed > 0:
            result["excluded_unparsed_date_count"] = unparsed
    return result


def get_invoice_details(
    conn: sqlite3.Connection, args: GetInvoiceDetailsArgs
) -> Dict[str, Any]:
    """Retrieve complete details for a single invoice by ID or invoice number."""
    if args.invoice_id is not None:
        record = get_invoice_by_id(conn, args.invoice_id)
        if record is None:
            return {
                "found": False,
                "message": f"Invoice #{args.invoice_id} was not found in the database.",
            }
        return {
            "found": True,
            "invoice": record.model_dump(),
            "referenced_invoice_ids": [record.id],
        }

    assert args.invoice_number is not None
    rows = conn.execute(
        """
        SELECT id FROM invoices
        WHERE LOWER(TRIM(COALESCE(invoice_number, ''))) = LOWER(?)
        ORDER BY id DESC
        """,
        (args.invoice_number,),
    ).fetchall()
    if not rows:
        rows = conn.execute(
            """
            SELECT id FROM invoices
            WHERE LOWER(COALESCE(invoice_number, '')) LIKE LOWER(?)
            ORDER BY id DESC
            """,
            (f"%{args.invoice_number}%",),
        ).fetchall()

    if not rows:
        return {
            "found": False,
            "message": f"No invoice matching invoice number '{args.invoice_number}' was found.",
        }

    if len(rows) > 1:
        matches = []
        for r in rows:
            rec = get_invoice_by_id(conn, int(r["id"]))
            if rec is not None:
                matches.append(_summarize_invoice_record(rec))
        return {
            "found": True,
            "ambiguous": True,
            "message": f"Multiple invoices matched '{args.invoice_number}'. Specify invoice_id.",
            "matches": matches,
            "referenced_invoice_ids": [m["id"] for m in matches],
        }

    record = get_invoice_by_id(conn, int(rows[0]["id"]))
    assert record is not None
    return {
        "found": True,
        "invoice": record.model_dump(),
        "referenced_invoice_ids": [record.id],
    }


def calculate_total(
    conn: sqlite3.Connection, args: CalculateTotalArgs
) -> Dict[str, Any]:
    """Calculate financial totals strictly using Decimal arithmetic over DB records."""
    search_term = args.category_keyword or args.item_name
    where_sql, params, date_applied = _build_invoice_where(
        vendor_name=args.vendor_name,
        start_date=args.start_date,
        end_date=args.end_date,
        month=args.month,
        year=args.year,
        status=args.status,
        item_name=search_term,
        date_field=args.date_field,
    )

    if search_term or args.metric == "item_amount":
        item_where_parts: List[str] = []
        item_params: List[Any] = []
        classification_method = "all_items"
        if search_term:
            keywords, classification_method = _resolve_keywords(search_term)
            like_parts = ["LOWER(COALESCE(it.item_name, '')) LIKE LOWER(?)" for _ in keywords]
            item_where_parts.append(f"({' OR '.join(like_parts)})")
            item_params.extend(f"%{kw}%" for kw in keywords)

        # Combine invoice-level filters with line-item matching
        inv_where_sql, inv_params, date_applied = _build_invoice_where(
            vendor_name=args.vendor_name,
            start_date=args.start_date,
            end_date=args.end_date,
            month=args.month,
            year=args.year,
            status=args.status,
            date_field=args.date_field,
        )
        all_clauses = []
        all_params: List[Any] = []
        if inv_where_sql:
            all_clauses.append(inv_where_sql.replace("WHERE ", "", 1))
            all_params.extend(inv_params)
        if item_where_parts:
            all_clauses.extend(item_where_parts)
            all_params.extend(item_params)

        combined_where = f"WHERE {' AND '.join(all_clauses)}" if all_clauses else ""
        item_rows = conn.execute(
            f"""
            SELECT i.id AS invoice_id, i.total_amount, i.gst_amount, i.subtotal,
                   it.item_name, it.item_amount
            FROM invoice_items it
            JOIN invoices i ON i.id = it.invoice_id
            {combined_where}
            ORDER BY i.id DESC, it.id ASC
            """,
            all_params,
        ).fetchall()

        matched_items_sum = Decimal("0.00")
        matched_item_names: List[str] = []
        seen_invoice_ids: List[int] = []
        seen_inv_map: Dict[int, Decimal] = {}

        for row in item_rows:
            inv_id = int(row["invoice_id"])
            if inv_id not in seen_inv_map:
                seen_invoice_ids.append(inv_id)
                col_key = "total_amount" if args.metric == "item_amount" else args.metric
                seen_inv_map[inv_id] = _to_decimal(row[col_key])
            matched_items_sum += _to_decimal(row["item_amount"])
            if row["item_name"] and row["item_name"] not in matched_item_names:
                matched_item_names.append(row["item_name"])

        invoice_metric_sum = sum(seen_inv_map.values(), Decimal("0.00"))
        matched_items_sum = _quantize_money(matched_items_sum)
        invoice_metric_sum = _quantize_money(invoice_metric_sum)

        result: Dict[str, Any] = {
            "metric": "item_amount" if search_term else args.metric,
            "total_amount": _format_money(
                matched_items_sum if (search_term or args.metric == "item_amount") else invoice_metric_sum
            ),
            "total_amount_formatted": f"₹{matched_items_sum:,.2f}",
            "matching_invoices_total": _format_money(invoice_metric_sum),
            "invoice_count": len(seen_invoice_ids),
            "matched_line_items_count": len(item_rows),
            "matched_item_names": matched_item_names[:25],
            "invoice_ids": seen_invoice_ids,
            "referenced_invoice_ids": seen_invoice_ids,
            "currency": "INR",
            "classification_method": classification_method,
            "limitation_note": (
                "The database has no explicit category column; item matching uses "
                f"{classification_method} on invoice_items.item_name. "
                "total_amount reflects the pre-tax sum of matched line items, whereas "
                "matching_invoices_total sums full invoice totals (which may include other items and GST)."
            ),
            "filters_applied": args.model_dump(exclude_none=True),
        }
        if date_applied:
            unparsed = _count_unparsed_invoice_dates(conn)
            if unparsed > 0:
                result["excluded_unparsed_date_count"] = unparsed
        return result

    col_expr = METRIC_COLUMN_MAP[args.metric]
    rows = conn.execute(
        f"""
        SELECT i.id, {col_expr} AS metric_value
        FROM invoices i
        {where_sql}
        ORDER BY i.id DESC
        """,
        params,
    ).fetchall()

    total_dec = Decimal("0.00")
    null_count = 0
    invoice_ids: List[int] = []
    for row in rows:
        invoice_ids.append(int(row["id"]))
        if row["metric_value"] is None:
            null_count += 1
        else:
            total_dec += _to_decimal(row["metric_value"])

    total_dec = _quantize_money(total_dec)
    result = {
        "metric": args.metric,
        "total_amount": _format_money(total_dec),
        "total_amount_formatted": f"₹{total_dec:,.2f}",
        "invoice_count": len(invoice_ids),
        "null_metric_count": null_count,
        "invoice_ids": invoice_ids,
        "referenced_invoice_ids": invoice_ids,
        "currency": "INR",
        "filters_applied": args.model_dump(exclude_none=True),
    }
    if date_applied:
        unparsed = _count_unparsed_invoice_dates(conn)
        if unparsed > 0:
            result["excluded_unparsed_date_count"] = unparsed
    return result


def get_spending_summary(
    conn: sqlite3.Connection, args: GetSpendingSummaryArgs
) -> Dict[str, Any]:
    """Generate a Decimal-accurate spending summary with vendor breakdown."""
    inv_where_sql, inv_params, date_applied = _build_invoice_where(
        vendor_name=args.vendor_name,
        start_date=args.start_date,
        end_date=args.end_date,
        month=args.month,
        year=args.year,
        status=args.status,
        item_name=args.category_or_item,
    )

    inv_rows = conn.execute(
        f"""
        SELECT i.id, i.vendor_name, i.invoice_number, i.invoice_date,
               i.subtotal, i.gst_amount, i.total_amount, i.status
        FROM invoices i
        {inv_where_sql}
        ORDER BY i.id DESC
        """,
        inv_params,
    ).fetchall()

    total_invoice_dec = Decimal("0.00")
    total_gst_dec = Decimal("0.00")
    total_subtotal_dec = Decimal("0.00")
    vendor_totals: Dict[str, Dict[str, Any]] = {}
    invoice_ids: List[int] = []

    for row in inv_rows:
        inv_id = int(row["id"])
        invoice_ids.append(inv_id)
        tot = _to_decimal(row["total_amount"])
        gst = _to_decimal(row["gst_amount"])
        sub = _to_decimal(row["subtotal"])

        total_invoice_dec += tot
        total_gst_dec += gst
        total_subtotal_dec += sub

        v_name = row["vendor_name"] or "Unknown Vendor"
        if v_name not in vendor_totals:
            vendor_totals[v_name] = {"vendor_name": v_name, "invoice_count": 0, "_sum": Decimal("0.00")}
        vendor_totals[v_name]["invoice_count"] += 1
        vendor_totals[v_name]["_sum"] += tot

    vendor_breakdown = sorted(
        [
            {
                "vendor_name": v["vendor_name"],
                "invoice_count": v["invoice_count"],
                "total_amount": _format_money(v["_sum"]),
            }
            for v in vendor_totals.values()
        ],
        key=lambda x: x["total_amount"],
        reverse=True,
    )

    result: Dict[str, Any] = {
        "invoice_count": len(invoice_ids),
        "invoice_ids": invoice_ids,
        "referenced_invoice_ids": invoice_ids,
        "total_invoice_amount": _format_money(total_invoice_dec),
        "total_invoice_amount_formatted": f"₹{_quantize_money(total_invoice_dec):,.2f}",
        "total_gst_amount": _format_money(total_gst_dec),
        "total_subtotal_amount": _format_money(total_subtotal_dec),
        "vendor_breakdown": vendor_breakdown[:10],
        "currency": "INR",
        "filters_applied": args.model_dump(exclude_none=True),
    }

    if args.category_or_item:
        keywords, method = _resolve_keywords(args.category_or_item)
        item_calc = calculate_total(
            conn,
            CalculateTotalArgs(
                metric="item_amount",
                vendor_name=args.vendor_name,
                category_keyword=args.category_or_item,
                status=args.status,
                start_date=args.start_date,
                end_date=args.end_date,
                month=args.month,
                year=args.year,
            ),
        )
        result["matched_items_amount"] = item_calc["total_amount"]
        result["matched_items_amount_formatted"] = item_calc["total_amount_formatted"]
        result["matched_line_items_count"] = item_calc["matched_line_items_count"]
        result["matched_item_names"] = item_calc["matched_item_names"]
        result["classification_method"] = method
        result["keywords_used"] = keywords
        result["limitation_note"] = (
            "No explicit category column exists in the database. Items were matched by "
            f"keywords ({method}). matched_items_amount is the pre-tax sum of matching line items; "
            "total_invoice_amount includes all items and GST on invoices containing a matching item."
        )

    if date_applied:
        unparsed = _count_unparsed_invoice_dates(conn)
        if unparsed > 0:
            result["excluded_unparsed_date_count"] = unparsed

    return result


def get_pending_invoices(
    conn: sqlite3.Connection, args: GetPendingInvoicesArgs
) -> Dict[str, Any]:
    """Retrieve all invoices currently in 'Needs Review' status."""
    records = get_all_invoices(conn, status_filter="Needs Review")[: args.limit]
    summaries = [_summarize_invoice_record(rec) for rec in records]
    return {
        "count": len(summaries),
        "invoices": summaries,
        "referenced_invoice_ids": [s["id"] for s in summaries],
    }


def get_invoice_count(
    conn: sqlite3.Connection, args: GetInvoiceCountArgs
) -> Dict[str, Any]:
    """Count invoices matching optional status, vendor, or date filters."""
    where_sql, params, date_applied = _build_invoice_where(
        vendor_name=args.vendor_name,
        start_date=args.start_date,
        end_date=args.end_date,
        month=args.month,
        year=args.year,
        status=args.status,
        date_field=args.date_field,
    )

    rows = conn.execute(
        f"""
        SELECT i.id, i.status
        FROM invoices i
        {where_sql}
        ORDER BY i.id DESC
        """,
        params,
    ).fetchall()

    breakdown: Dict[str, int] = {}
    invoice_ids: List[int] = []
    for row in rows:
        invoice_ids.append(int(row["id"]))
        st = row["status"]
        breakdown[st] = breakdown.get(st, 0) + 1

    result: Dict[str, Any] = {
        "count": len(invoice_ids),
        "status_breakdown": breakdown,
        "invoice_ids": invoice_ids,
        "referenced_invoice_ids": invoice_ids,
        "filters_applied": args.model_dump(exclude_none=True),
    }
    if date_applied:
        unparsed = _count_unparsed_invoice_dates(conn)
        if unparsed > 0:
            result["excluded_unparsed_date_count"] = unparsed
    return result


def stage_approve_invoice(
    conn: sqlite3.Connection, args: ApproveInvoiceArgs
) -> Dict[str, Any]:
    """Validate approval eligibility WITHOUT mutating DB. Returns confirmation staging info."""
    record = get_invoice_by_id(conn, args.invoice_id)
    if record is None:
        return {
            "found": False,
            "can_confirm": False,
            "message": f"Invoice #{args.invoice_id} does not exist.",
        }

    if record.status == "Approved":
        return {
            "found": True,
            "can_confirm": False,
            "already_in_target_state": True,
            "invoice": _summarize_invoice_record(record),
            "referenced_invoice_ids": [record.id],
            "message": f"Invoice #{record.id} ({record.invoice_number or 'N/A'}) is already Approved.",
        }

    if record.validation_errors:
        return {
            "found": True,
            "can_confirm": False,
            "blocked_by_validation": True,
            "invoice": _summarize_invoice_record(record),
            "validation_errors": record.validation_errors,
            "referenced_invoice_ids": [record.id],
            "message": (
                f"Cannot approve Invoice #{record.id} ({record.invoice_number or 'N/A'}) because it has "
                f"{len(record.validation_errors)} unresolved validation error(s): "
                + "; ".join(record.validation_errors)
                + ". Fix and re-validate the invoice first."
            ),
        }

    return {
        "found": True,
        "can_confirm": True,
        "requires_confirmation": True,
        "action": "approve_invoice",
        "invoice_id": record.id,
        "invoice_number": record.invoice_number,
        "vendor_name": record.vendor_name,
        "total_amount": record.total_amount,
        "reason": None,
        "referenced_invoice_ids": [record.id],
        "message": (
            f"Confirmation required to approve Invoice #{record.id} "
            f"(Number: {record.invoice_number or 'N/A'}, Vendor: {record.vendor_name or 'N/A'}, "
            f"Total: ₹{record.total_amount if record.total_amount is not None else 'N/A'})."
        ),
    }


def stage_reject_invoice(
    conn: sqlite3.Connection, args: RejectInvoiceArgs
) -> Dict[str, Any]:
    """Validate rejection eligibility WITHOUT mutating DB. Returns confirmation staging info."""
    record = get_invoice_by_id(conn, args.invoice_id)
    if record is None:
        return {
            "found": False,
            "can_confirm": False,
            "message": f"Invoice #{args.invoice_id} does not exist.",
        }

    if record.status == "Rejected":
        return {
            "found": True,
            "can_confirm": False,
            "already_in_target_state": True,
            "invoice": _summarize_invoice_record(record),
            "referenced_invoice_ids": [record.id],
            "message": f"Invoice #{record.id} ({record.invoice_number or 'N/A'}) is already Rejected.",
        }

    reason = args.reason.strip() if args.reason and args.reason.strip() else None
    return {
        "found": True,
        "can_confirm": True,
        "requires_confirmation": True,
        "action": "reject_invoice",
        "invoice_id": record.id,
        "invoice_number": record.invoice_number,
        "vendor_name": record.vendor_name,
        "total_amount": record.total_amount,
        "reason": reason,
        "referenced_invoice_ids": [record.id],
        "message": (
            f"Confirmation required to reject Invoice #{record.id} "
            f"(Number: {record.invoice_number or 'N/A'}, Vendor: {record.vendor_name or 'N/A'}, "
            f"Total: ₹{record.total_amount if record.total_amount is not None else 'N/A'})"
            + (f" with reason: '{reason}'." if reason else ".")
        ),
    }


def execute_confirmed_action(
    conn: sqlite3.Connection,
    action: str,
    invoice_id: int,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute a write action ONLY after Python confirmation verification."""
    record = get_invoice_by_id(conn, invoice_id)
    if record is None:
        return {
            "success": False,
            "message": f"Invoice #{invoice_id} no longer exists in the database.",
        }

    if action == "approve_invoice":
        if record.validation_errors:
            return {
                "success": False,
                "blocked_by_validation": True,
                "message": (
                    f"Approval blocked for Invoice #{invoice_id}: unresolved validation errors remain ("
                    + "; ".join(record.validation_errors)
                    + ")."
                ),
            }
        updated = update_invoice_status(conn, invoice_id, "Approved", None)
        if updated is None:
            return {"success": False, "message": f"Failed to update Invoice #{invoice_id}."}
        return {
            "success": True,
            "action": "approve_invoice",
            "invoice": _summarize_invoice_record(updated),
            "message": (
                f"Invoice #{updated.id} ({updated.invoice_number or 'N/A'}) has been approved successfully."
            ),
        }

    if action == "reject_invoice":
        updated = update_invoice_status(conn, invoice_id, "Rejected", reason)
        if updated is None:
            return {"success": False, "message": f"Failed to update Invoice #{invoice_id}."}
        return {
            "success": True,
            "action": "reject_invoice",
            "invoice": _summarize_invoice_record(updated),
            "message": (
                f"Invoice #{updated.id} ({updated.invoice_number or 'N/A'}) has been rejected"
                + (f" (Reason: {reason})." if reason else ".")
            ),
        }

    return {"success": False, "message": f"Unsupported confirmed action '{action}'."}


TOOL_REGISTRY: Dict[str, Tuple[type[BaseModel], Callable[[sqlite3.Connection, Any], Dict[str, Any]]]] = {
    "search_invoices": (SearchInvoicesArgs, search_invoices),
    "get_invoice_details": (GetInvoiceDetailsArgs, get_invoice_details),
    "calculate_total": (CalculateTotalArgs, calculate_total),
    "get_spending_summary": (GetSpendingSummaryArgs, get_spending_summary),
    "get_pending_invoices": (GetPendingInvoicesArgs, get_pending_invoices),
    "get_invoice_count": (GetInvoiceCountArgs, get_invoice_count),
    "approve_invoice": (ApproveInvoiceArgs, stage_approve_invoice),
    "reject_invoice": (RejectInvoiceArgs, stage_reject_invoice),
}

WRITE_TOOLS = {"approve_invoice", "reject_invoice"}


def execute_tool_call(
    conn: sqlite3.Connection, tool_name: str, raw_args: Dict[str, Any]
) -> Dict[str, Any]:
    """Validate arguments and dispatch a predefined tool safely."""
    entry = TOOL_REGISTRY.get(tool_name)
    if entry is None:
        return {
            "error": True,
            "message": f"Unknown or unauthorized tool '{tool_name}'.",
        }

    arg_model, handler = entry
    try:
        validated_args = arg_model.model_validate(raw_args or {})
    except ValidationError as exc:
        return {
            "error": True,
            "validation_error": True,
            "message": f"Invalid arguments for '{tool_name}': {exc.errors()}",
        }

    try:
        return handler(conn, validated_args)
    except ValueError as exc:
        return {"error": True, "message": str(exc)}
    except sqlite3.Error as exc:
        return {"error": True, "message": f"Database query failed: {exc}"}
