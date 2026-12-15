"""JSON parsing and data normalization layer for Gemini invoice output."""

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import re
from typing import Any, List, Optional

from app.schemas.invoice_schema import NormalizedInvoice, NormalizedItem


class InvoiceExtractionError(Exception):
    """Raised when Gemini JSON output is malformed or cannot be parsed."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d.%m.%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b, %Y",
)


def strip_markdown_fences(raw_text: str) -> str:
    """Remove optional ```json ... ``` wrappers from model responses."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def clean_optional_str(value: Any) -> Optional[str]:
    """Normalize blank or 'null' strings to None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in ("null", "none", "n/a", "na", "-"):
        return None
    return text


def normalize_gstin(value: Any) -> Optional[str]:
    """Uppercase and strip spaces/hyphens from an extracted GSTIN string."""
    cleaned = clean_optional_str(value)
    if cleaned is None:
        return None
    return re.sub(r"[\s-]+", "", cleaned).upper()


def parse_decimal(value: Any, allow_negative: bool = False) -> Optional[Decimal]:
    """Safely convert numeric values or formatted currency strings into Decimal."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float)):
        dec = Decimal(str(value))
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or cleaned.lower() in ("null", "none", "n/a", "-"):
            return None
        # Remove currency symbols (₹, $, Rs., INR) and thousand commas
        cleaned = re.sub(r"(?i)(rs\.?|inr|₹|\$|€|£|,|\s)", "", cleaned)
        try:
            dec = Decimal(cleaned)
        except InvalidOperation:
            return None
    else:
        return None

    if not allow_negative and dec < Decimal("0"):
        return dec
    return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def normalize_date(raw_date: Any) -> Optional[str]:
    """Attempt to normalize an invoice date string into ISO YYYY-MM-DD."""
    cleaned = clean_optional_str(raw_date)
    if cleaned is None:
        return None
    # Remove ordinal suffixes like 1st, 2nd, 3rd, 15th
    normalized = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", cleaned, flags=re.IGNORECASE)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(normalized, fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_and_normalize_invoice(raw_json_text: str) -> NormalizedInvoice:
    """Parse raw JSON text from Gemini and convert it into a NormalizedInvoice."""
    if not raw_json_text or not raw_json_text.strip():
        raise InvoiceExtractionError("Empty JSON response received from Gemini.")

    cleaned_json = strip_markdown_fences(raw_json_text)
    try:
        payload = json.loads(cleaned_json)
    except json.JSONDecodeError as exc:
        raise InvoiceExtractionError(f"Malformed JSON from Gemini: {exc.msg}") from exc

    if not isinstance(payload, dict):
        raise InvoiceExtractionError("Expected a JSON object at the root of the invoice response.")

    raw_date = clean_optional_str(payload.get("invoice_date"))
    iso_date = normalize_date(raw_date)

    # Parse tax components & total
    subtotal = parse_decimal(payload.get("subtotal"))
    gst_amount = parse_decimal(payload.get("gst_amount"))
    cgst = parse_decimal(payload.get("cgst_amount"))
    sgst = parse_decimal(payload.get("sgst_amount"))
    igst = parse_decimal(payload.get("igst_amount"))
    discount = parse_decimal(payload.get("discount_amount"))
    additional = parse_decimal(payload.get("additional_charges"))
    round_off = parse_decimal(payload.get("round_off"), allow_negative=True)
    total_amount = parse_decimal(payload.get("total_amount"))

    # If gst_amount wasn't explicitly returned but CGST/SGST/IGST were, derive total GST
    if gst_amount is None and any(x is not None for x in (cgst, sgst, igst)):
        gst_amount = (
            (cgst or Decimal("0.00"))
            + (sgst or Decimal("0.00"))
            + (igst or Decimal("0.00"))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    raw_items = payload.get("items")
    normalized_items: List[NormalizedItem] = []
    if isinstance(raw_items, list):
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            item_name = clean_optional_str(entry.get("item_name"))
            qty = parse_decimal(entry.get("quantity"))
            unit_price = parse_decimal(entry.get("unit_price"))
            item_amount = parse_decimal(entry.get("item_amount"))
            # Skip completely empty item rows
            if item_name is None and qty is None and unit_price is None and item_amount is None:
                continue
            normalized_items.append(
                NormalizedItem(
                    item_name=item_name,
                    quantity=qty,
                    unit_price=unit_price,
                    item_amount=item_amount,
                )
            )

    return NormalizedInvoice(
        vendor_name=clean_optional_str(payload.get("vendor_name")),
        invoice_number=clean_optional_str(payload.get("invoice_number")),
        invoice_date=iso_date,
        raw_invoice_date=raw_date,
        gstin=normalize_gstin(payload.get("gstin")),
        subtotal=subtotal,
        gst_amount=gst_amount,
        cgst_amount=cgst,
        sgst_amount=sgst,
        igst_amount=igst,
        discount_amount=discount,
        additional_charges=additional,
        round_off=round_off,
        total_amount=total_amount,
        items=normalized_items,
    )
