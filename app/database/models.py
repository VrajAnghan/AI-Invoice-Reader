"""SQLite CRUD operations and duplicate detection for invoices and line items."""

from datetime import datetime, timezone
from decimal import Decimal
import json
import sqlite3
from typing import List, Optional

from app.schemas.invoice_schema import (
    InvoiceItemRecord,
    InvoiceRecord,
    NormalizedInvoice,
    ValidationResult,
)


def _to_float(val: Optional[Decimal]) -> Optional[float]:
    return float(val) if val is not None else None


def check_duplicate_invoice(
    conn: sqlite3.Connection,
    gstin: Optional[str],
    invoice_number: Optional[str],
    vendor_name: Optional[str] = None,
) -> bool:
    """Check if an invoice already exists in SQLite by (gstin, invoice_number) or fallback."""
    if not invoice_number:
        return False

    inv_no = invoice_number.strip()
    if gstin:
        row = conn.execute(
            """
            SELECT id FROM invoices
            WHERE UPPER(TRIM(gstin)) = UPPER(?) AND UPPER(TRIM(invoice_number)) = UPPER(?)
            LIMIT 1
            """,
            (gstin.strip(), inv_no),
        ).fetchone()
        return row is not None

    if vendor_name:
        row = conn.execute(
            """
            SELECT id FROM invoices
            WHERE gstin IS NULL
              AND UPPER(TRIM(vendor_name)) = UPPER(?)
              AND UPPER(TRIM(invoice_number)) = UPPER(?)
            LIMIT 1
            """,
            (vendor_name.strip(), inv_no),
        ).fetchone()
        return row is not None

    return False


def save_invoice(
    conn: sqlite3.Connection,
    invoice: NormalizedInvoice,
    validation: ValidationResult,
) -> InvoiceRecord:
    """Persist a validated invoice and its line items into SQLite."""
    created_at = datetime.now(timezone.utc).isoformat()
    errors_json = json.dumps(validation.validation_errors)

    cursor = conn.execute(
        """
        INSERT INTO invoices (
            vendor_name, invoice_number, invoice_date, gstin,
            subtotal, gst_amount, total_amount,
            status, validation_errors, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            invoice.vendor_name,
            invoice.invoice_number,
            invoice.invoice_date or invoice.raw_invoice_date,
            invoice.gstin,
            _to_float(invoice.subtotal),
            _to_float(invoice.gst_amount),
            _to_float(invoice.total_amount),
            validation.status,
            errors_json,
            created_at,
        ),
    )
    invoice_id = cursor.lastrowid

    for item in invoice.items:
        conn.execute(
            """
            INSERT INTO invoice_items (
                invoice_id, item_name, quantity, unit_price, item_amount
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                invoice_id,
                item.item_name,
                _to_float(item.quantity),
                _to_float(item.unit_price),
                _to_float(item.item_amount),
            ),
        )

    conn.commit()
    record = get_invoice_by_id(conn, int(invoice_id))
    assert record is not None
    return record


def _row_to_invoice_record(
    conn: sqlite3.Connection, row: sqlite3.Row
) -> InvoiceRecord:
    item_rows = conn.execute(
        """
        SELECT id, invoice_id, item_name, quantity, unit_price, item_amount
        FROM invoice_items
        WHERE invoice_id = ?
        ORDER BY id ASC
        """,
        (row["id"],),
    ).fetchall()

    items = [
        InvoiceItemRecord(
            id=ir["id"],
            invoice_id=ir["invoice_id"],
            item_name=ir["item_name"],
            quantity=ir["quantity"],
            unit_price=ir["unit_price"],
            item_amount=ir["item_amount"],
        )
        for ir in item_rows
    ]

    try:
        errors = json.loads(row["validation_errors"] or "[]")
    except json.JSONDecodeError:
        errors = []

    return InvoiceRecord(
        id=row["id"],
        vendor_name=row["vendor_name"],
        invoice_number=row["invoice_number"],
        invoice_date=row["invoice_date"],
        gstin=row["gstin"],
        subtotal=row["subtotal"],
        gst_amount=row["gst_amount"],
        total_amount=row["total_amount"],
        status=row["status"],
        validation_errors=errors,
        created_at=row["created_at"],
        items=items,
    )


def get_all_invoices(
    conn: sqlite3.Connection, status_filter: Optional[str] = None
) -> List[InvoiceRecord]:
    """Retrieve all invoices (optionally filtered by status), newest first."""
    if status_filter:
        rows = conn.execute(
            "SELECT * FROM invoices WHERE status = ? ORDER BY id DESC",
            (status_filter,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM invoices ORDER BY id DESC").fetchall()

    return [_row_to_invoice_record(conn, row) for row in rows]


def get_invoice_by_id(
    conn: sqlite3.Connection, invoice_id: int
) -> Optional[InvoiceRecord]:
    """Retrieve a single invoice and its items by primary key."""
    row = conn.execute(
        "SELECT * FROM invoices WHERE id = ?",
        (invoice_id,),
    ).fetchone()
    if row is None:
        return None
    return _row_to_invoice_record(conn, row)


def delete_invoice(conn: sqlite3.Connection, invoice_id: int) -> bool:
    """Delete an invoice and its cascaded line items. Returns True if deleted."""
    cursor = conn.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
    conn.commit()
    return cursor.rowcount > 0
