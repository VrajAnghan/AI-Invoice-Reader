"""Multimodal Gemini service for reading PDF and image invoices into structured JSON."""

from io import BytesIO
import logging
from pathlib import Path
import time
from typing import Tuple

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image, UnidentifiedImageError
import pymupdf

from app.config import Settings, get_settings

EXTRACTION_PROMPT = """You are an expert AI Invoice Data Extractor.
Analyze the attached invoice (which may be in English, Hindi, or mixed English/Hindi, and may be a PDF or phone photograph).

Extract the following fields into the exact JSON schema requested:
- vendor_name: Name of the seller/business.
- invoice_number: Invoice / Bill / चालान संख्या.
- invoice_date: Invoice date (preserve as written or ISO YYYY-MM-DD if clear).
- gstin: 15-character GSTIN if present.
- subtotal: Subtotal before tax.
- gst_amount: Total GST/tax amount (if only CGST/SGST/IGST are shown, sum them or provide both).
- cgst_amount, sgst_amount, igst_amount: Individual GST components if shown.
- discount_amount, additional_charges, round_off: Adjustments if shown.
- total_amount: Final payable total.
- items: List of line items, each with item_name, quantity, unit_price, item_amount.

STRICT RULES:
1. Do NOT hallucinate, guess, or invent missing values.
2. Return null for any field that is not clearly visible or cannot be identified.
3. Preserve original numbers and text as accurately as possible.
4. For Hindi labels (e.g., कुल राशि, दिनांक, जीएसटी), map their values to the corresponding English JSON keys.
"""

MIME_MAP = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

logger = logging.getLogger("ai_invoice_reader.gemini")


class FileValidationError(Exception):
    """Raised when an uploaded file fails type, size, or integrity checks."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class GeminiServiceError(Exception):
    """Raised when the Gemini API fails or returns an unusable response."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def validate_invoice_file(
    filename: str,
    content: bytes,
    allowed_extensions: Tuple[str, ...] = (".pdf", ".jpg", ".jpeg", ".png"),
    max_file_size_bytes: int = 15 * 1024 * 1024,
) -> str:
    """Validate extension, size, and file integrity (PDF/image). Returns MIME type."""
    if not filename or not filename.strip():
        raise FileValidationError("Filename is missing.")

    ext = Path(filename).suffix.lower()
    if ext not in allowed_extensions:
        raise FileValidationError(
            f"Unsupported file format '{ext or 'unknown'}'. Allowed: {', '.join(allowed_extensions)}.",
            status_code=415,
        )

    if not content or len(content) == 0:
        raise FileValidationError("Uploaded file is empty (0 bytes).")

    if len(content) > max_file_size_bytes:
        max_mb = max_file_size_bytes // (1024 * 1024)
        raise FileValidationError(
            f"File exceeds maximum allowed size of {max_mb} MB.",
            status_code=413,
        )

    if ext == ".pdf":
        try:
            doc = pymupdf.open(stream=content, filetype="pdf")
            if doc.page_count == 0:
                raise FileValidationError("The uploaded PDF has 0 pages.")
            doc.close()
        except FileValidationError:
            raise
        except Exception as exc:
            raise FileValidationError("Invalid or corrupted PDF file.") from exc
    else:
        try:
            with Image.open(BytesIO(content)) as img:
                img.verify()
        except (UnidentifiedImageError, Exception) as exc:
            raise FileValidationError("Invalid or corrupted image file.") from exc

    return MIME_MAP[ext]


class GeminiService:
    """Handles multimodal invoice extraction via Google Gemini API."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if not self.settings.is_api_key_configured():
            raise GeminiServiceError(
                "GEMINI_API_KEY is not configured in .env.",
                status_code=503,
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.settings.GEMINI_API_KEY)
        return self._client

    def extract_invoice_raw_json(self, file_bytes: bytes, mime_type: str, schema_cls) -> str:
        """Send invoice bytes to Gemini with retry backoff on transient 429/5xx errors."""
        client = self._get_client()
        file_part = types.Part.from_bytes(data=file_bytes, mime_type=mime_type)

        max_attempts = 4
        response = None
        for attempt in range(1, max_attempts + 1):
            try:
                response = client.models.generate_content(
                    model=self.settings.GEMINI_MODEL,
                    contents=[EXTRACTION_PROMPT, file_part],
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json",
                        response_schema=schema_cls,
                    ),
                )
                break
            except genai_errors.APIError as exc:
                code = getattr(exc, "code", None)
                msg = str(exc).lower()
                logger.warning("Gemini APIError (attempt %d/%d, code=%s): %s", attempt, max_attempts, code, exc)
                if code in (401, 403) or "api key" in msg:
                    raise GeminiServiceError("Invalid or unauthorized Gemini API key.", status_code=401) from exc
                is_transient = code in (429, 500, 502, 503, 504) or "quota" in msg or "rate" in msg
                if is_transient and attempt < max_attempts:
                    time.sleep(2.0 * attempt)
                    continue
                if code == 429 or "quota" in msg or "rate" in msg:
                    raise GeminiServiceError("Gemini API rate limit or quota exceeded.", status_code=429) from exc
                raise GeminiServiceError("Gemini API returned an error during extraction.", status_code=502) from exc
            except Exception as exc:
                logger.warning("Unexpected Gemini error (attempt %d/%d): %s", attempt, max_attempts, exc)
                if attempt < max_attempts:
                    time.sleep(2.0 * attempt)
                    continue
                raise GeminiServiceError("Failed to communicate with Gemini API.", status_code=502) from exc

        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            raise GeminiServiceError("Gemini returned an empty response.", status_code=502)
        return raw_text
