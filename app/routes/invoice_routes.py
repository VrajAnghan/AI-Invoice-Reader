"""Invoice upload, validation, SQLite persistence, and retrieval routes."""

import sqlite3
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.database.database import get_db
from app.database.models import (
    check_duplicate_invoice,
    delete_invoice,
    get_all_invoices,
    get_invoice_by_id,
    save_invoice,
)
from app.schemas.invoice_schema import (
    ExtractedInvoice,
    InvoiceRecord,
    UploadProcessResponse,
)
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
    summary="Upload, extract, validate, and store an invoice",
)
async def upload_invoice(
    file: UploadFile = File(..., description="Invoice file (.pdf, .jpg, .jpeg, .png)"),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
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
        validation = validate_invoice(
            normalized,
            is_duplicate_fn=lambda g, inv_no, v: check_duplicate_invoice(conn, g, inv_no, v),
        )

        invoice_id = None
        saved = False
        if not validation.is_duplicate:
            try:
                record = save_invoice(conn, normalized, validation)
                invoice_id = record.id
                saved = True
            except sqlite3.IntegrityError:
                # Race-condition safety net if UNIQUE(gstin, invoice_number) triggers
                validation.is_duplicate = True
                validation.status = "Needs Review"
                validation.validation_errors.append(
                    f"Duplicate invoice detected for invoice number '{normalized.invoice_number}'."
                )

        return UploadProcessResponse(
            success=True,
            invoice_id=invoice_id,
            saved=saved,
            is_duplicate=validation.is_duplicate,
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


@router.get("/invoices", response_model=List[InvoiceRecord], summary="Retrieve all invoices")
def list_invoices(conn: sqlite3.Connection = Depends(get_db)) -> List[InvoiceRecord]:
    return get_all_invoices(conn)


@router.get(
    "/invoices/approved",
    response_model=List[InvoiceRecord],
    summary="Retrieve approved invoices",
)
def list_approved_invoices(
    conn: sqlite3.Connection = Depends(get_db),
) -> List[InvoiceRecord]:
    return get_all_invoices(conn, status_filter="Approved")


@router.get(
    "/invoices/review",
    response_model=List[InvoiceRecord],
    summary="Retrieve invoices needing review",
)
def list_review_invoices(
    conn: sqlite3.Connection = Depends(get_db),
) -> List[InvoiceRecord]:
    return get_all_invoices(conn, status_filter="Needs Review")


@router.get(
    "/invoices/{invoice_id}",
    response_model=InvoiceRecord,
    summary="Retrieve a specific invoice by ID",
)
def retrieve_invoice(
    invoice_id: int,
    conn: sqlite3.Connection = Depends(get_db),
) -> InvoiceRecord:
    record = get_invoice_by_id(conn, invoice_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found.")
    return record


@router.delete("/invoices/{invoice_id}", summary="Delete an invoice by ID")
def remove_invoice(
    invoice_id: int,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    deleted = delete_invoice(conn, invoice_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found.")
    return {"success": True, "deleted_invoice_id": invoice_id}
