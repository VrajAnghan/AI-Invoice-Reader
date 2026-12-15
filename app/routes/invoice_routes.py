"""Invoice upload and processing routes (Day 2: Extraction + Validation)."""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.schemas.invoice_schema import ExtractedInvoice, UploadProcessResponse
from app.services.gemini_service import (
    FileValidationError,
    GeminiService,
    GeminiServiceError,
    validate_invoice_file,
)
from app.services.invoice_extractor import (
    InvoiceExtractionError,
    parse_and_normalize_invoice,
)
from app.services.validation_service import validate_invoice

router = APIRouter(tags=["Invoices"])


@router.post(
    "/upload",
    response_model=UploadProcessResponse,
    summary="Upload, extract, and validate an invoice",
)
async def upload_invoice(
    file: UploadFile = File(..., description="Invoice file (.pdf, .jpg, .jpeg, .png)"),
    settings: Settings = Depends(get_settings),
) -> UploadProcessResponse:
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

        normalized = parse_and_normalize_invoice(raw_json)
        validation = validate_invoice(normalized)

        return UploadProcessResponse(
            success=True,
            filename=filename,
            mime_type=mime_type,
            status=validation.status,
            validation_errors=validation.validation_errors,
            invoice=normalized,
        )
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except GeminiServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except InvoiceExtractionError as exc:
        raise HTTPException(status_code=502, detail=exc.message)
    finally:
        await file.close()
