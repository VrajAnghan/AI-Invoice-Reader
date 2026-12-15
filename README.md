# AI Invoice Reader — AI-Powered Invoice Extraction & Validation System

An internship backend project built with **Python**, **FastAPI**, **Google Gemini API**, **SQLite**, **Pandas**, and **OpenPyXL**. The system automates invoice ingestion across PDF and image formats (English & Hindi), extracts structured JSON via Gemini, independently validates financial math, dates, GSTINs, and duplicates in Python, persists records to SQLite, and exports formatted Excel reports.

---

## Architecture (3 Strict Layers)

```text
Client (Swagger UI / API Consumer)
        │  multipart/form-data (.pdf, .jpg, .jpeg, .png)
        ▼
┌──────────────────────────────────────────────────────────┐
│ API Layer (FastAPI Routes + File Integrity Validation)   │
│  POST /upload | GET /invoices* | GET /export/excel       │
└───────────────────────────┬──────────────────────────────┘
                            │
        ┌───────────────────┼───────────────────┐
        ▼                   ▼                   ▼
┌───────────────┐   ┌───────────────┐   ┌───────────────┐
│ 1. AI Layer   │   │ 2. Business   │   │ 3. Storage &  │
│ (Gemini API)  │──▶│ Logic Layer   │──▶│ Reporting     │
│               │   │ (Pure Python) │   │               │
│ • Reads PDF/  │   │ • JSON parse  │   │ • SQLite DB   │
│   image bytes │   │ • Decimal sum │   │ • UNIQUE key  │
│ • Returns     │   │ • Date check  │   │ • Pandas +    │
│   strict JSON │   │ • GSTIN check │   │   OpenPyXL    │
│ • Zero rules  │   │ • Status rule │   │   .xlsx export│
└───────────────┘   └───────────────┘   └───────────────┘
```

**Core Principle:** Gemini handles unstructured visual/text extraction only. All financial calculations, date verification, GSTIN checksum validation, duplicate detection, and `Approved` / `Needs Review` decisions are executed deterministically in Python.

---

## Project Structure

```text
AI-Invoice-Reader/
├── app/
│   ├── main.py                  # FastAPI entrypoint, startup DB init, /health
│   ├── config.py                # Centralized .env configuration
│   ├── routes/
│   │   ├── invoice_routes.py    # POST /upload, GET /invoices*, DELETE /invoices/{id}
│   │   └── export_routes.py     # GET /export/excel
│   ├── services/
│   │   ├── gemini_service.py    # File validation + multimodal Gemini API client
│   │   ├── invoice_extractor.py # JSON cleanup, currency/date/Decimal normalization
│   │   ├── validation_service.py# Decimal math, date, GSTIN checksum, status logic
│   │   └── excel_service.py     # Formatted multi-sheet Excel report builder
│   ├── database/
│   │   ├── database.py          # SQLite connection & schema (invoices, invoice_items)
│   │   └── models.py            # CRUD queries & duplicate detection
│   └── schemas/
│       └── invoice_schema.py    # Pydantic extraction, validation & DB response models
├── test_data/
│   ├── invoices/                # 20 synthetic invoices (PDF, JPG, PNG, English & Hindi)
│   ├── answer_key.xlsx          # Ground-truth answer key
│   ├── generate_dataset.py      # Script to regenerate synthetic test dataset
│   └── evaluate_benchmark.py    # 20-invoice accuracy & validation benchmark runner
├── tests/
│   ├── test_extraction.py       # File validation & Gemini error handling tests
│   ├── test_validation.py       # Normalization, Decimal math, date, GSTIN tests
│   └── test_duplicates.py       # SQLite persistence, duplicates & Excel export tests
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Validation Rules

1. **Total Amount Validation (`Decimal`)**:
   - Verifies `quantity * unit_price == item_amount` per line item.
   - Verifies `sum(item_amount) == subtotal` and `CGST + SGST + IGST == gst_amount` (when present).
   - Verifies `subtotal + gst - discount + additional_charges + round_off == total_amount` within `₹0.05`.
2. **Invoice Date Validation**:
   - Normalizes common formats (`YYYY-MM-DD`, `DD-MM-YYYY`, `DD/MM/YYYY`, `12 Dec 2026`, etc.) and rejects missing or impossible calendar dates (e.g., `2026-02-30`).
3. **GSTIN Validation**:
   - Validates 15-character structure (`^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$`), valid Indian state codes (`01`–`38`, `97`, `99`), and the official Mod-36 check digit (15th character).
   - *Note:* Validates structural and mathematical correctness only; verifying active taxpayer registration requires a live government GST portal / GSP API.
4. **Duplicate Detection**:
   - Checks SQLite on `(gstin, invoice_number)` (with `(vendor_name, invoice_number)` fallback if `gstin` is missing) and enforces `UNIQUE(gstin, invoice_number)`. Duplicate invoices are flagged `Needs Review` and prevented from being inserted again.
5. **Missing Fields**:
   - Flags missing `vendor_name`, `invoice_number`, `invoice_date`, `gstin`, `subtotal`, `total_amount`, or empty `items` as `Needs Review`.

---

## Setup & Installation

```powershell
cd AI-Invoice-Reader
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and add your Google Gemini API key:

```env
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
DATABASE_PATH=invoices.db
MAX_FILE_SIZE_MB=15
```

---

## Running the Server

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

Interactive Swagger documentation is available at `http://127.0.0.1:8000/docs`.

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Interactive Web Dashboard UI (Upload, Review, Preview & Analytics) |
| `GET` | `/health` | Service status & Gemini configuration check |
| `POST` | `/upload` | Upload PDF/JPG/PNG invoice, extract JSON, validate & save to SQLite |
| `POST` | `/upload/batch` | Upload and process multiple invoices in one request (fault-isolated per file) |
| `GET` | `/invoices` | Retrieve all stored invoices with line items |
| `GET` | `/invoices/approved` | Retrieve `Approved` invoices |
| `GET` | `/invoices/review` | Retrieve `Needs Review` invoices with validation errors |
| `GET` | `/invoices/{id}` | Retrieve a specific invoice by ID |
| `GET` | `/invoices/{id}/file` | Serve original uploaded PDF/image for side-by-side preview |
| `PATCH` | `/invoices/{id}` | Edit invoice fields and re-run Python validation |
| `DELETE` | `/invoices/{id}` | Delete an invoice and its stored file |
| `GET` | `/export/excel` | Download `invoices_report.xlsx` (`Invoices` + `Line Items` sheets) |

---

## Testing & Benchmark

Run the automated unit & integration tests:

```powershell
.\.venv\Scripts\pytest.exe tests -v
```

Run the 20-invoice synthetic benchmark against `test_data/answer_key.xlsx` (requires a configured `GEMINI_API_KEY`):

```powershell
.\.venv\Scripts\python.exe test_data\evaluate_benchmark.py
```

---

## Limitations & Future Enhancements

- **GSTIN Portal Verification:** Structural checksum validation does not check live GSTIN registration status on the GSTN portal.
- **Handwritten / Heavily Skewed Scans:** Low-resolution or blurry handwritten bills may return `null` fields and require manual review.
- **Integration with KnowledgeAI:** Can be integrated into `knowledge-assistant` as an added tab or by indexing validated invoice summaries into ChromaDB for conversational spend Q&A.
