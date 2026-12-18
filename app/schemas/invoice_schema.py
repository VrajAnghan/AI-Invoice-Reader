"""Pydantic schemas for AI invoice extraction, normalization, validation, and API responses."""

from decimal import Decimal
from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class ExtractedItem(BaseModel):
    """Single line item extracted by Gemini."""

    item_name: Optional[str] = Field(default=None, description="Item name or description.")
    quantity: Optional[float] = Field(default=None, description="Quantity purchased.")
    unit_price: Optional[float] = Field(default=None, description="Price per unit.")
    item_amount: Optional[float] = Field(default=None, description="Total amount for this line item.")


class ExtractedInvoice(BaseModel):
    """Structured JSON schema returned by Gemini for an uploaded invoice."""

    vendor_name: Optional[str] = Field(default=None, description="Name of the vendor or seller.")
    invoice_number: Optional[str] = Field(default=None, description="Unique invoice number.")
    invoice_date: Optional[str] = Field(default=None, description="Invoice date as written on the invoice.")
    gstin: Optional[str] = Field(default=None, description="15-character Indian GSTIN if present.")
    subtotal: Optional[float] = Field(default=None, description="Subtotal before taxes.")
    gst_amount: Optional[float] = Field(default=None, description="Total GST amount.")
    cgst_amount: Optional[float] = Field(default=None, description="CGST amount if broken out.")
    sgst_amount: Optional[float] = Field(default=None, description="SGST amount if broken out.")
    igst_amount: Optional[float] = Field(default=None, description="IGST amount if broken out.")
    discount_amount: Optional[float] = Field(default=None, description="Discount amount if present.")
    additional_charges: Optional[float] = Field(default=None, description="Shipping or extra charges if present.")
    round_off: Optional[float] = Field(default=None, description="Rounding adjustment if present.")
    total_amount: Optional[float] = Field(default=None, description="Final invoice total amount.")
    items: List[ExtractedItem] = Field(default_factory=list, description="List of line items.")


class NormalizedItem(BaseModel):
    """Normalized line item using Decimal precision."""

    item_name: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    item_amount: Optional[Decimal] = None


class NormalizedInvoice(BaseModel):
    """Cleaned and type-normalized invoice ready for deterministic validation."""

    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None  # ISO YYYY-MM-DD when parseable
    raw_invoice_date: Optional[str] = None
    gstin: Optional[str] = None
    subtotal: Optional[Decimal] = None
    gst_amount: Optional[Decimal] = None
    cgst_amount: Optional[Decimal] = None
    sgst_amount: Optional[Decimal] = None
    igst_amount: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    additional_charges: Optional[Decimal] = None
    round_off: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    items: List[NormalizedItem] = Field(default_factory=list)


class ValidationResult(BaseModel):
    """Outcome of the deterministic Python validation engine."""

    status: Literal["Approved", "Needs Review", "Rejected"]
    rejection_reason: Optional[str] = None
    validation_errors: List[str] = Field(default_factory=list)
    is_duplicate: bool = False
    gstin_structurally_valid: Optional[bool] = None
    date_valid: bool = False
    total_valid: bool = False


class UploadProcessResponse(BaseModel):
    """API response for POST /upload after extraction, validation, and storage."""

    success: bool = True
    invoice_id: Optional[int] = None
    saved: bool = False
    is_duplicate: bool = False
    filename: str
    mime_type: str
    status: Literal["Approved", "Needs Review", "Rejected"]
    rejection_reason: Optional[str] = None
    validation_errors: List[str] = Field(default_factory=list)
    invoice: NormalizedInvoice


class BatchFileResult(BaseModel):
    """Per-file processing outcome within a batch upload."""

    filename: str
    success: bool
    error: Optional[str] = None
    invoice_id: Optional[int] = None
    saved: bool = False
    is_duplicate: bool = False
    status: Optional[Literal["Approved", "Needs Review"]] = None
    validation_errors: List[str] = Field(default_factory=list)
    invoice: Optional[NormalizedInvoice] = None


class BatchUploadResponse(BaseModel):
    """API response for POST /upload/batch."""

    success: bool
    total_files: int
    succeeded: int
    failed: int
    approved: int
    needs_review: int
    results: List[BatchFileResult] = Field(default_factory=list)


class InvoiceItemRecord(BaseModel):
    """Persisted line item row from SQLite."""

    id: int
    invoice_id: int
    item_name: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    item_amount: Optional[float] = None


class InvoiceRecord(BaseModel):
    """Persisted invoice row with nested line items from SQLite."""

    id: int
    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    gstin: Optional[str] = None
    subtotal: Optional[float] = None
    gst_amount: Optional[float] = None
    total_amount: Optional[float] = None
    status: Literal["Approved", "Needs Review", "Rejected"]
    rejection_reason: Optional[str] = None
    validation_errors: List[str] = Field(default_factory=list)
    file_path: Optional[str] = None
    has_file: bool = False
    created_at: str
    items: List[InvoiceItemRecord] = Field(default_factory=list)


class InvoiceItemUpdate(BaseModel):
    """Editable line item payload for PATCH /invoices/{id}."""

    item_name: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    item_amount: Optional[float] = None


class InvoiceUpdateRequest(BaseModel):
    """Editable invoice payload for human review & re-validation."""

    vendor_name: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    gstin: Optional[str] = None
    subtotal: Optional[float] = None
    gst_amount: Optional[float] = None
    total_amount: Optional[float] = None
    items: Optional[List[InvoiceItemUpdate]] = None
