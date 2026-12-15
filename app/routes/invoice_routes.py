"""Invoice upload, batch processing, inline edit/re-validation, file preview, and retrieval routes."""

from pathlib import Path
import sqlite3
from typing import List
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import Settings, get_settings
from app.database.database import get_db
from app.database.models import (
    check_duplicate_invoice,
    delete_invoice,
    get_all_invoices,
    get_invoice_by_id,
    save_invoice,
    update_invoice,
)
from app.schemas.invoice_schema import (
    BatchFileResult,
    BatchUploadResponse,
    ExtractedInvoice,
    InvoiceRecord,
    InvoiceUpdateRequest,
    NormalizedInvoice,
    NormalizedItem,
    UploadProcessResponse,
)
from app.services.gemini_service import (
    FileValidationError,
    GeminiService,
    GeminiServiceError,
    MIME_MAP,
    validate_invoice_file,
)
from app.services.invoice_extractor import (
    InvoiceExtractionError,
    clean_optional_str,
    normalize_date,
    normalize_gstin,
    parse_and_normalize_invoice,
    parse_decimal,
)
from app.services.validation_service import validate_invoice

router = APIRouter(tags=["Invoices"])


def _store_uploaded_file(settings: Settings, filename: str, content: bytes) -> str:
    """Persist a safe copy of the uploaded invoice file for side-by-side review."""
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ext = Path(filename).suffix.lower()
    unique_name = f"{uuid.uuid4().hex}{ext}"
    dest = settings.UPLOAD_DIR / unique_name
    dest.write_bytes(content)
    return str(dest)


async def _process_single_invoice(
    file: UploadFile,
    settings: Settings,
    conn: sqlite3.Connection,
    gemini: GeminiService,
) -> UploadProcessResponse:
    """Validate, extract, normalize, check duplicates, and persist one invoice."""
    filename = file.filename or "unnamed"
    try:
        content = await file.read()
        mime_type = validate_invoice_file(
            filename=filename,
            content=content,
            allowed_extensions=settings.ALLOWED_EXTENSIONS,
            max_file_size_bytes=settings.max_file_size_bytes,
        )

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
            stored_path = _store_uploaded_file(settings, filename, content)
            try:
                record = save_invoice(conn, normalized, validation, file_path=stored_path)
                invoice_id = record.id
                saved = True
            except sqlite3.IntegrityError:
                Path(stored_path).unlink(missing_ok=True)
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
    finally:
        await file.close()


@router.post(
    "/upload",
    response_model=UploadProcessResponse,
    summary="Upload, extract, validate, and store a single invoice",
)
async def upload_invoice(
    file: UploadFile = File(..., description="Invoice file (.pdf, .jpg, .jpeg, .png)"),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> UploadProcessResponse:
    gemini = GeminiService(settings=settings)
    try:
        return await _process_single_invoice(file, settings, conn, gemini)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except GeminiServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except InvoiceExtractionError as exc:
        raise HTTPException(status_code=502, detail=exc.message)


@router.post(
    "/upload/batch",
    response_model=BatchUploadResponse,
    summary="Upload and process multiple invoices in one request",
)
async def upload_invoices_batch(
    files: List[UploadFile] = File(..., description="Multiple invoice files (.pdf, .jpg, .jpeg, .png)"),
    settings: Settings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_db),
) -> BatchUploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided for batch upload.")

    gemini = GeminiService(settings=settings)
    results: List[BatchFileResult] = []

    for upload_file in files:
        filename = upload_file.filename or "unnamed"
        try:
            outcome = await _process_single_invoice(upload_file, settings, conn, gemini)
            results.append(
                BatchFileResult(
                    filename=outcome.filename,
                    success=True,
                    invoice_id=outcome.invoice_id,
                    saved=outcome.saved,
                    is_duplicate=outcome.is_duplicate,
                    status=outcome.status,
                    validation_errors=outcome.validation_errors,
                    invoice=outcome.invoice,
                )
            )
        except (FileValidationError, GeminiServiceError, InvoiceExtractionError) as exc:
            results.append(
                BatchFileResult(
                    filename=filename,
                    success=False,
                    error=exc.message,
                )
            )
        except Exception:
            results.append(
                BatchFileResult(
                    filename=filename,
                    success=False,
                    error="Unexpected error while processing this file.",
                )
            )

    succeeded = sum(1 for r in results if r.success)
    failed = len(results) - succeeded
    approved = sum(1 for r in results if r.success and r.status == "Approved")
    needs_review = sum(1 for r in results if r.success and r.status == "Needs Review")

    return BatchUploadResponse(
        success=succeeded > 0,
        total_files=len(results),
        succeeded=succeeded,
        failed=failed,
        approved=approved,
        needs_review=needs_review,
        results=results,
    )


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


@router.get(
    "/invoices/{invoice_id}/file",
    summary="Serve the original uploaded PDF or image for preview",
)
def preview_invoice_file(
    invoice_id: int,
    conn: sqlite3.Connection = Depends(get_db),
):
    record = get_invoice_by_id(conn, invoice_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found.")
    if not record.file_path:
        raise HTTPException(status_code=404, detail="No uploaded file stored for this invoice.")

    target = Path(record.file_path).resolve()
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Stored invoice file not found on disk.")

    media_type = MIME_MAP.get(target.suffix.lower(), "application/octet-stream")
    return FileResponse(str(target), media_type=media_type)


@router.patch(
    "/invoices/{invoice_id}",
    response_model=InvoiceRecord,
    summary="Update invoice fields and re-run Python validation",
)
def edit_and_revalidate_invoice(
    invoice_id: int,
    payload: InvoiceUpdateRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> InvoiceRecord:
    existing = get_invoice_by_id(conn, invoice_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found.")

    raw_date = clean_optional_str(payload.invoice_date)
    items_source = (
        payload.items
        if payload.items is not None
        else existing.items
    )
    normalized_items = [
        NormalizedItem(
            item_name=clean_optional_str(it.item_name),
            quantity=parse_decimal(it.quantity),
            unit_price=parse_decimal(it.unit_price),
            item_amount=parse_decimal(it.item_amount),
        )
        for it in items_source
    ]

    normalized = NormalizedInvoice(
        vendor_name=clean_optional_str(payload.vendor_name),
        invoice_number=clean_optional_str(payload.invoice_number),
        invoice_date=normalize_date(raw_date),
        raw_invoice_date=raw_date,
        gstin=normalize_gstin(payload.gstin),
        subtotal=parse_decimal(payload.subtotal),
        gst_amount=parse_decimal(payload.gst_amount),
        total_amount=parse_decimal(payload.total_amount),
        items=normalized_items,
    )

    validation = validate_invoice(
        normalized,
        is_duplicate_fn=lambda g, inv_no, v: check_duplicate_invoice(
            conn, g, inv_no, v, exclude_invoice_id=invoice_id
        ),
    )

    try:
        updated = update_invoice(conn, invoice_id, normalized, validation)
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail="Another stored invoice already uses this GSTIN and invoice number.",
        )

    assert updated is not None
    return updated


@router.delete("/invoices/{invoice_id}", summary="Delete an invoice by ID")
def remove_invoice(
    invoice_id: int,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    existing = get_invoice_by_id(conn, invoice_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found.")

    deleted = delete_invoice(conn, invoice_id)
    if deleted and existing.file_path:
        try:
            Path(existing.file_path).unlink(missing_ok=True)
        except OSError:
            pass
    return {"success": True, "deleted_invoice_id": invoice_id}
