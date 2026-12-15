"""Unit tests for file validation and Gemini extraction error handling."""

from io import BytesIO
from pathlib import Path
import sys
from unittest.mock import patch

from PIL import Image
import pymupdf
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import Settings
from app.services.gemini_service import (
    FileValidationError,
    GeminiService,
    GeminiServiceError,
    validate_invoice_file,
)


def test_validate_supported_pdf_and_images():
    doc = pymupdf.open()
    doc.new_page()
    pdf_bytes = doc.tobytes()
    doc.close()
    assert validate_invoice_file("bill.pdf", pdf_bytes) == "application/pdf"

    img = Image.new("RGB", (50, 50), color="white")
    jpg_buf = BytesIO()
    img.save(jpg_buf, format="JPEG")
    assert validate_invoice_file("photo.jpg", jpg_buf.getvalue()) == "image/jpeg"
    assert validate_invoice_file("photo.jpeg", jpg_buf.getvalue()) == "image/jpeg"

    png_buf = BytesIO()
    img.save(png_buf, format="PNG")
    assert validate_invoice_file("scan.png", png_buf.getvalue()) == "image/png"


def test_reject_invalid_files():
    with pytest.raises(FileValidationError) as exc_ext:
        validate_invoice_file("doc.txt", b"hello")
    assert exc_ext.value.status_code == 415

    with pytest.raises(FileValidationError) as exc_empty:
        validate_invoice_file("empty.pdf", b"")
    assert exc_empty.value.status_code == 400

    with pytest.raises(FileValidationError) as exc_corrupt_pdf:
        validate_invoice_file("bad.pdf", b"%PDF-not-valid")
    assert exc_corrupt_pdf.value.status_code == 400

    with pytest.raises(FileValidationError) as exc_corrupt_img:
        validate_invoice_file("bad.png", b"not-an-image")
    assert exc_corrupt_img.value.status_code == 400


def test_missing_api_key_raises_service_error():
    settings = Settings(GEMINI_API_KEY="your_api_key_here")
    service = GeminiService(settings=settings)
    with pytest.raises(GeminiServiceError) as exc:
        service.extract_invoice_raw_json(b"bytes", "application/pdf", dict)
    assert exc.value.status_code == 503


def test_empty_gemini_response_raises_service_error():
    class EmptyResp:
        text = "   "

    settings = Settings(GEMINI_API_KEY="fake-test-key")
    service = GeminiService(settings=settings)
    with patch.object(service, "_get_client") as mock_client:
        mock_client.return_value.models.generate_content.return_value = EmptyResp()
        with pytest.raises(GeminiServiceError) as exc:
            service.extract_invoice_raw_json(b"bytes", "application/pdf", dict)
        assert exc.value.status_code == 502
