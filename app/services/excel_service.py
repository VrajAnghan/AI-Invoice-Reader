"""Excel report generation using Pandas and OpenPyXL."""

from io import BytesIO
from typing import List

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd

from app.schemas.invoice_schema import InvoiceRecord


def _format_item_summary(record: InvoiceRecord) -> str:
    if not record.items:
        return ""
    parts = []
    for item in record.items:
        name = item.item_name or "Item"
        qty = f"{item.quantity:g}" if item.quantity is not None else "?"
        price = f"{item.unit_price:.2f}" if item.unit_price is not None else "?"
        amt = f"{item.item_amount:.2f}" if item.item_amount is not None else "?"
        parts.append(f"{name} ({qty} x {price} = {amt})")
    return "; ".join(parts)


def generate_invoices_excel(invoices: List[InvoiceRecord]) -> BytesIO:
    """Build a formatted Excel workbook with Invoices and Line Items sheets."""
    invoice_rows = []
    item_rows = []

    for inv in invoices:
        invoice_rows.append(
            {
                "ID": inv.id,
                "Vendor Name": inv.vendor_name or "",
                "Invoice Number": inv.invoice_number or "",
                "Invoice Date": inv.invoice_date or "",
                "GSTIN": inv.gstin or "",
                "Item Details": _format_item_summary(inv),
                "Subtotal": inv.subtotal,
                "GST Amount": inv.gst_amount,
                "Total Amount": inv.total_amount,
                "Invoice Status": inv.status,
                "Validation Errors": " | ".join(inv.validation_errors) if inv.validation_errors else "",
                "Created At": inv.created_at,
            }
        )
        for item in inv.items:
            item_rows.append(
                {
                    "Invoice ID": inv.id,
                    "Invoice Number": inv.invoice_number or "",
                    "Vendor Name": inv.vendor_name or "",
                    "Item Name": item.item_name or "",
                    "Quantity": item.quantity,
                    "Unit Price": item.unit_price,
                    "Item Amount": item.item_amount,
                }
            )

    invoice_columns = [
        "ID",
        "Vendor Name",
        "Invoice Number",
        "Invoice Date",
        "GSTIN",
        "Item Details",
        "Subtotal",
        "GST Amount",
        "Total Amount",
        "Invoice Status",
        "Validation Errors",
        "Created At",
    ]
    item_columns = [
        "Invoice ID",
        "Invoice Number",
        "Vendor Name",
        "Item Name",
        "Quantity",
        "Unit Price",
        "Item Amount",
    ]

    df_invoices = pd.DataFrame(invoice_rows, columns=invoice_columns)
    df_items = pd.DataFrame(item_rows, columns=item_columns)

    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_invoices.to_excel(writer, index=False, sheet_name="Invoices")
        df_items.to_excel(writer, index=False, sheet_name="Line Items")

        wb = writer.book
        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF")
        approved_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        review_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

        for sheet_name in ("Invoices", "Line Items"):
            ws = wb[sheet_name]
            ws.freeze_panes = "A2"

            # Style header row
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")

            # Format currency columns and status cells
            headers = [cell.value for cell in ws[1]]
            money_cols = {"Subtotal", "GST Amount", "Total Amount", "Unit Price", "Item Amount"}
            status_col_idx = headers.index("Invoice Status") + 1 if "Invoice Status" in headers else None

            for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
                for idx, cell in enumerate(row):
                    col_name = headers[idx]
                    if col_name in money_cols and isinstance(cell.value, (int, float)):
                        cell.number_format = "#,##0.00"
                    cell.alignment = Alignment(vertical="top", wrap_text=(col_name in ("Item Details", "Validation Errors")))

                if status_col_idx is not None:
                    status_cell = row[status_col_idx - 1]
                    if status_cell.value == "Approved":
                        status_cell.fill = approved_fill
                    elif status_cell.value == "Needs Review":
                        status_cell.fill = review_fill

            # Auto-fit column widths with reasonable bounds
            for col_idx, col_cells in enumerate(ws.columns, start=1):
                max_len = max(
                    (len(str(c.value)) if c.value is not None else 0) for c in col_cells
                )
                width = min(max(max_len + 4, 12), 45)
                ws.column_dimensions[get_column_letter(col_idx)].width = width

    output.seek(0)
    return output
