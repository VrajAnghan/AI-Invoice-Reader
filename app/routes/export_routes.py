"""Excel export endpoint."""

import sqlite3

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.database.database import get_db
from app.database.models import get_all_invoices
from app.services.excel_service import generate_invoices_excel

router = APIRouter(prefix="/export", tags=["Export"])


@router.get("/excel", summary="Download all stored invoices as an Excel workbook")
def export_invoices_excel(conn: sqlite3.Connection = Depends(get_db)):
    invoices = get_all_invoices(conn)
    excel_stream = generate_invoices_excel(invoices)
    headers = {"Content-Disposition": 'attachment; filename="invoices_report.xlsx"'}
    return StreamingResponse(
        excel_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )
