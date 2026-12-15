"""Invoice upload and retrieval routes (Day 1: POST /upload)."""

import json
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.schemas.invoice_schema import ExtractedInvoice, UploadExtractionResponse
from app.services.gemini_service import (
    FileValidationError,
    GeminiService,
    GeminiServiceError,
    validate_invoice_file,
)

router = APIRouter(tags=["Invoices"])


@router.post("/upload", response_model=UploadExtractionResponse, summary="Upload and extract an invoice")
async def upload_invoice(
    file: UploadFile = File(..., description="Invoice file (.pdf, .jpg, .jpeg, .png)"),
    settings: Settings = Depends(get_settings),
) -> UploadExtractionResponse:
    filename = file.filename or "unnamed"
    try:
        content = await file.read()
        mime_type = validate_invoice_file(
            filename=filename,
            content=content,
            allowed_extensions=settings.ALLOWED_EXTENSIONS,
            max_file_size_bytes=settings.max_file_size_bytes,
        )

        gemini = GeminiService(settings=settings)
        raw_json = gemini.extract_invoice_raw_json(
            file_bytes=content,
            mime_type=mime_type,
            schema_cls=ExtractedInvoice,
        )

        parsed = ExtractedInvoice.model_validate(json.loads(raw_json))
        return UploadExtractionResponse(
            success=True,
            filename=filename,
            mime_type=mime_type,
            extracted_data=parsed,
        )
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except GeminiServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to parse structured JSON from Gemini response: {exc}",
        )
    finally:
        await file.close()
