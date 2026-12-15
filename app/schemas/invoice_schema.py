"""Pydantic schemas for AI invoice extraction, validation, and API responses."""

from typing import List, Optional
from pydantic import BaseModel, Field


class ExtractedItem(BaseModel):
    """Single line item extracted from an invoice."""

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


class UploadExtractionResponse(BaseModel):
    """Day 1 response for POST /upload."""

    success: bool = True
    filename: str
    mime_type: str
    extracted_data: ExtractedInvoice
