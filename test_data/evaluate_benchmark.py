"""Run all 20 synthetic invoices through POST /upload and measure accuracy vs answer_key.xlsx."""

from pathlib import Path
import sys
import tempfile
import time

from fastapi.testclient import TestClient
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.database.database import get_connection, get_db, init_db
from app.main import app

INVOICES_DIR = ROOT_DIR / "test_data" / "invoices"
ANSWER_KEY_PATH = ROOT_DIR / "test_data" / "answer_key.xlsx"

FIELDS_TO_CHECK = [
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "gstin",
    "subtotal",
    "gst_amount",
    "total_amount",
]


def _norm_val(val):
    if pd.isna(val) or val is None:
        return None
    if isinstance(val, (int, float)):
        return round(float(val), 2)
    text = str(val).strip()
    if not text or text.lower() == "nan":
        return None
    try:
        return round(float(text), 2)
    except ValueError:
        return text.lower()


def run_benchmark() -> None:
    df = pd.read_excel(ANSWER_KEY_PATH, dtype={"gstin": str, "invoice_number": str, "invoice_date": str})

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "benchmark.db"
        init_db(db_file)

        def _override_db():
            conn = get_connection(db_file)
            try:
                yield conn
            finally:
                conn.close()

        app.dependency_overrides[get_db] = _override_db

        total_fields = 0
        correct_fields = 0
        exact_invoices = 0
        status_correct = 0
        expected_dups = 0
        detected_dups = 0

        mime_map = {
            ".pdf": "application/pdf",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
        }

        try:
            with TestClient(app) as client:
                for _, row in df.iterrows():
                    fname = str(row["filename"])
                    fpath = INVOICES_DIR / fname
                    mime = mime_map[fpath.suffix.lower()]

                    resp = client.post(
                        "/upload",
                        files={"file": (fname, fpath.read_bytes(), mime)},
                    )
                    if resp.status_code != 200:
                        print(f"[FAIL] {fname}: HTTP {resp.status_code} {resp.text}")
                        continue

                    data = resp.json()
                    inv = data["invoice"]

                    inv_all_ok = True
                    mismatches = []
                    for field in FIELDS_TO_CHECK:
                        total_fields += 1
                        exp = _norm_val(row[field])
                        raw_got = (
                            inv.get("invoice_date") or inv.get("raw_invoice_date")
                            if field == "invoice_date"
                            else inv.get(field)
                        )
                        got = _norm_val(raw_got)
                        if exp == got:
                            correct_fields += 1
                        else:
                            inv_all_ok = False
                            mismatches.append(f"{field}: expected={exp!r}, got={got!r}")

                    if inv_all_ok:
                        exact_invoices += 1

                    exp_status = str(row["expected_status"]).strip()
                    got_status = data["status"]
                    if exp_status == got_status:
                        status_correct += 1

                    exp_dup = bool(row["is_duplicate"])
                    got_dup = bool(data["is_duplicate"])
                    if exp_dup:
                        expected_dups += 1
                        if got_dup:
                            detected_dups += 1

                    print(
                        f"[{got_status:12s} | exp={exp_status:12s}] {fname}"
                        + (f" -> mismatches: {', '.join(mismatches)}" if mismatches else "")
                    )
                    time.sleep(2.0)

                exp_resp = client.get("/export/excel")
                print(f"\nExcel Export HTTP {exp_resp.status_code}, bytes={len(exp_resp.content)}")
        finally:
            app.dependency_overrides.clear()

        n = len(df)
        print("\n=== BENCHMARK SUMMARY (20 Synthetic Invoices) ===")
        print(f"1. Field-level extraction accuracy:     {correct_fields}/{total_fields} ({correct_fields/total_fields*100:.1f}%)")
        print(f"2. Invoice-level extraction accuracy:   {exact_invoices}/{n} ({exact_invoices/n*100:.1f}%)")
        print(f"3. Validation/Status accuracy:          {status_correct}/{n} ({status_correct/n*100:.1f}%)")
        print(f"4. Duplicate detection accuracy:        {detected_dups}/{expected_dups} ({detected_dups/max(1, expected_dups)*100:.1f}%)")
        print(f"5. Approved/Needs Review classification:{status_correct}/{n} ({status_correct/n*100:.1f}%)")


if __name__ == "__main__":
    run_benchmark()
