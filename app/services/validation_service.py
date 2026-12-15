"""Deterministic Python validation engine for normalized invoices.

All financial, date, GSTIN, duplicate, and status decisions are performed
strictly in Python—never delegated to the LLM.
"""

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Callable, List, Optional, Tuple

from app.schemas.invoice_schema import NormalizedInvoice, ValidationResult

# Official Indian State/UT codes for GSTIN (01-38, plus 97=Other Territory, 99=Centre Jurisdiction)
VALID_GST_STATE_CODES = {f"{i:02d}" for i in range(1, 39)} | {"97", "99"}
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

MONEY_TOLERANCE = Decimal("0.05")


def compute_gstin_checksum_char(gstin_first_14: str) -> str:
    """Compute the 15th check character of an Indian GSTIN using Mod-36 Luhn algorithm."""
    total = 0
    for idx, ch in enumerate(gstin_first_14):
        code_point = GSTIN_CHARSET.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        product = code_point * factor
        quotient, remainder = divmod(product, 36)
        total += quotient + remainder
    check_code = (36 - (total % 36)) % 36
    return GSTIN_CHARSET[check_code]


def validate_gstin(gstin: Optional[str]) -> Tuple[Optional[bool], List[str]]:
    """Validate 15-character GSTIN format, state code, and checksum.

    Note: This verifies structural and mathematical validity of the GSTIN only.
    It does NOT verify active registration status with the government GST portal.
    """
    if gstin is None:
        return None, ["Missing GSTIN."]

    errors: List[str] = []
    if len(gstin) != 15:
        return False, [f"Invalid GSTIN '{gstin}': must be exactly 15 characters (found {len(gstin)})."]

    state_code = gstin[:2]
    if state_code not in VALID_GST_STATE_CODES:
        errors.append(f"Invalid GSTIN '{gstin}': unrecognized state code '{state_code}'.")

    if not GSTIN_PATTERN.match(gstin):
        errors.append(
            f"Invalid GSTIN '{gstin}': does not match standard 15-character PAN-based GSTIN structure."
        )
        return False, errors

    expected_check = compute_gstin_checksum_char(gstin[:14])
    if gstin[14] != expected_check:
        errors.append(
            f"Invalid GSTIN '{gstin}': checksum mismatch (expected check digit '{expected_check}', got '{gstin[14]}')."
        )
        return False, errors

    return len(errors) == 0, errors


def validate_invoice_date(invoice: NormalizedInvoice) -> Tuple[bool, List[str]]:
    """Verify invoice date is present and represents a valid calendar date."""
    if not invoice.raw_invoice_date:
        return False, ["Missing invoice date."]

    if not invoice.invoice_date:
        return False, [
            f"Invalid or unrecognized invoice date '{invoice.raw_invoice_date}'."
        ]

    try:
        datetime.strptime(invoice.invoice_date, "%Y-%m-%d")
    except ValueError:
        return False, [f"Invoice date '{invoice.invoice_date}' is not a valid calendar date."]

    return True, []


def validate_totals(invoice: NormalizedInvoice) -> Tuple[bool, List[str]]:
    """Validate line items, tax breakdown, and grand total using Decimal precision."""
    errors: List[str] = []

    if invoice.total_amount is None:
        return False, ["Missing total amount."]

    if invoice.total_amount < Decimal("0.00"):
        errors.append(f"Total amount cannot be negative ({invoice.total_amount}).")

    # 1. Validate individual line item math (qty * unit_price == item_amount)
    items_sum = Decimal("0.00")
    has_item_amounts = False
    for idx, item in enumerate(invoice.items, start=1):
        if item.quantity is not None and item.unit_price is not None and item.item_amount is not None:
            expected_item = (item.quantity * item.unit_price).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if abs(expected_item - item.item_amount) > MONEY_TOLERANCE:
                label = item.item_name or f"Item #{idx}"
                errors.append(
                    f"Line item '{label}' math mismatch: {item.quantity} x {item.unit_price} = {expected_item}, but invoice shows {item.item_amount}."
                )
        if item.item_amount is not None:
            items_sum += item.item_amount
            has_item_amounts = True

    # 2. Check subtotal vs sum of line items when both exist
    if invoice.subtotal is not None and has_item_amounts:
        if abs(items_sum - invoice.subtotal) > MONEY_TOLERANCE:
            errors.append(
                f"Line items sum ({items_sum}) does not match subtotal ({invoice.subtotal})."
            )

    # 3. Check CGST + SGST + IGST consistency if both breakdown and gst_amount exist
    has_tax_parts = any(
        x is not None for x in (invoice.cgst_amount, invoice.sgst_amount, invoice.igst_amount)
    )
    if has_tax_parts and invoice.gst_amount is not None:
        parts_sum = (
            (invoice.cgst_amount or Decimal("0.00"))
            + (invoice.sgst_amount or Decimal("0.00"))
            + (invoice.igst_amount or Decimal("0.00"))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if abs(parts_sum - invoice.gst_amount) > MONEY_TOLERANCE:
            errors.append(
                f"Tax breakdown sum ({parts_sum}) does not match GST amount ({invoice.gst_amount})."
            )

    # 4. Validate Grand Total = Subtotal + GST - Discount + Additional Charges + Round Off
    if invoice.subtotal is None:
        errors.append("Missing subtotal; cannot verify grand total calculation.")
    else:
        gst = invoice.gst_amount or Decimal("0.00")
        discount = invoice.discount_amount or Decimal("0.00")
        charges = invoice.additional_charges or Decimal("0.00")
        round_off = invoice.round_off or Decimal("0.00")

        expected_total = (invoice.subtotal + gst - discount + charges + round_off).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        diff = abs(expected_total - invoice.total_amount)
        if diff > MONEY_TOLERANCE:
            errors.append(
                f"Total mismatch: expected {expected_total} (subtotal {invoice.subtotal} + GST {gst}"
                + (f" - discount {discount}" if discount else "")
                + (f" + charges {charges}" if charges else "")
                + (f" + round_off {round_off}" if round_off else "")
                + f"), but invoice shows {invoice.total_amount}."
            )

    return len(errors) == 0, errors


def validate_required_fields(invoice: NormalizedInvoice) -> List[str]:
    """Identify missing essential invoice metadata."""
    missing: List[str] = []
    if not invoice.vendor_name:
        missing.append("Missing vendor name.")
    if not invoice.invoice_number:
        missing.append("Missing invoice number.")
    if not invoice.items:
        missing.append("No line items extracted from invoice.")
    return missing


def validate_invoice(
    invoice: NormalizedInvoice,
    is_duplicate_fn: Optional[Callable[[Optional[str], Optional[str], Optional[str]], bool]] = None,
) -> ValidationResult:
    """Run all deterministic validation checks and assign Approved or Needs Review."""
    errors: List[str] = []

    errors.extend(validate_required_fields(invoice))

    date_valid, date_errors = validate_invoice_date(invoice)
    errors.extend(date_errors)

    gstin_valid, gstin_errors = validate_gstin(invoice.gstin)
    errors.extend(gstin_errors)

    total_valid, total_errors = validate_totals(invoice)
    errors.extend(total_errors)

    is_duplicate = False
    if is_duplicate_fn is not None and invoice.invoice_number:
        is_duplicate = is_duplicate_fn(
            invoice.gstin, invoice.invoice_number, invoice.vendor_name
        )
        if is_duplicate:
            errors.append(
                f"Duplicate invoice detected for invoice number '{invoice.invoice_number}'"
                + (f" (GSTIN: {invoice.gstin})." if invoice.gstin else ".")
            )

    status = "Approved" if len(errors) == 0 else "Needs Review"
    return ValidationResult(
        status=status,
        validation_errors=errors,
        is_duplicate=is_duplicate,
        gstin_structurally_valid=gstin_valid,
        date_valid=date_valid,
        total_valid=total_valid,
    )
