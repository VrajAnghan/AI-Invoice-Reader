"""Generate 20 synthetic test invoices (PDF, JPG, PNG, English & Hindi) and answer_key.xlsx."""

from pathlib import Path
import sys
from typing import Dict, List

import pandas as pd
from PIL import Image, ImageDraw, ImageFont
import pymupdf

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.services.validation_service import compute_gstin_checksum_char

INVOICES_DIR = ROOT_DIR / "test_data" / "invoices"
ANSWER_KEY_PATH = ROOT_DIR / "test_data" / "answer_key.xlsx"


def valid_gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_checksum_char(prefix14)


G1 = valid_gstin("27AAPFU0939F1Z")
G2 = valid_gstin("29AAACW1234E1Z")
G3 = valid_gstin("07AABCS5678H1Z")
G4 = valid_gstin("24BBBCD9012K1Z")
G5 = valid_gstin("33CCCEF3456M1Z")


def make_pdf(filename: str, lines: List[str]) -> Path:
    path = INVOICES_DIR / filename
    doc = pymupdf.open()
    page = doc.new_page()
    y = 55
    for idx, line in enumerate(lines):
        fontsize = 15 if idx == 0 else 11
        page.insert_text((50, y), line, fontsize=fontsize)
        y += 22 if idx == 0 else 18
    doc.save(str(path))
    doc.close()
    return path


def make_image(
    filename: str,
    lines: List[str],
    hindi: bool = False,
    rotate_deg: float = 0.0,
    bg_color: str = "#FFFFFF",
) -> Path:
    path = INVOICES_DIR / filename
    img = Image.new("RGB", (900, 620), color=bg_color)
    draw = ImageDraw.Draw(img)

    font_path = "C:\\Windows\\Fonts\\mangal.ttf" if hindi else "C:\\Windows\\Fonts\\arial.ttf"
    try:
        title_font = ImageFont.truetype(font_path, 24)
        body_font = ImageFont.truetype(font_path, 18)
    except OSError:
        title_font = ImageFont.load_default()
        body_font = ImageFont.load_default()

    # Draw subtle receipt border
    draw.rectangle([(25, 20), (875, 595)], outline="#CCCCCC", width=2)

    y = 40
    for idx, line in enumerate(lines):
        font = title_font if idx == 0 else body_font
        draw.text((45, y), line, fill="#111827", font=font)
        y += 40 if idx == 0 else 30

    if rotate_deg != 0.0:
        img = img.rotate(rotate_deg, expand=True, fillcolor="#E5E7EB")

    fmt = "JPEG" if path.suffix.lower() in (".jpg", ".jpeg") else "PNG"
    img.save(str(path), format=fmt, quality=92)
    return path


def generate() -> None:
    INVOICES_DIR.mkdir(parents=True, exist_ok=True)
    records: List[Dict] = []

    def add_record(
        filename: str,
        vendor_name,
        invoice_number,
        invoice_date,
        gstin,
        subtotal,
        gst_amount,
        total_amount,
        expected_status: str,
        is_duplicate: bool = False,
        category: str = "",
    ):
        records.append(
            {
                "filename": filename,
                "vendor_name": vendor_name,
                "invoice_number": invoice_number,
                "invoice_date": invoice_date,
                "gstin": gstin,
                "subtotal": subtotal,
                "gst_amount": gst_amount,
                "total_amount": total_amount,
                "expected_status": expected_status,
                "is_duplicate": is_duplicate,
                "category": category,
            }
        )

    # 1. Valid standard PDF
    make_pdf(
        "01_valid_standard.pdf",
        [
            "TAX INVOICE",
            "Vendor Name: Acme Tech Solutions Pvt Ltd",
            f"GSTIN: {G1}",
            "Invoice Number: INV-2026-001",
            "Invoice Date: 2026-12-01",
            "--------------------------------------------------",
            "1. Cloud Server Hosting | Qty: 2 | Unit Price: 1500.00 | Amount: 3000.00",
            "Subtotal: 3000.00",
            "GST (18%): 540.00",
            "Grand Total: 3540.00",
        ],
    )
    add_record("01_valid_standard.pdf", "Acme Tech Solutions Pvt Ltd", "INV-2026-001", "2026-12-01", G1, 3000.0, 540.0, 3540.0, "Approved", False, "Valid PDF")

    # 2. Valid CGST + SGST split PDF
    make_pdf(
        "02_valid_cgst_sgst.pdf",
        [
            "GST TAX INVOICE",
            "Seller: Nova Digital Services",
            f"GSTIN: {G2}",
            "Bill No: ND-2026-014",
            "Date: 03-12-2026",
            "1. UI Design Package | Qty: 1 | Rate: 5000.00 | Amount: 5000.00",
            "Subtotal: 5000.00",
            "CGST (9%): 450.00",
            "SGST (9%): 450.00",
            "Total Payable: 5900.00",
        ],
    )
    add_record("02_valid_cgst_sgst.pdf", "Nova Digital Services", "ND-2026-014", "2026-12-03", G2, 5000.0, 900.0, 5900.0, "Approved", False, "Valid CGST+SGST PDF")

    # 3. Valid IGST + discount + round_off PDF
    make_pdf(
        "03_valid_igst_discount.pdf",
        [
            "COMMERCIAL INVOICE",
            "Vendor: Zenith Hardware Corp",
            f"GSTIN: {G3}",
            "Invoice #: ZH-902",
            "Invoice Date: 05/12/2026",
            "1. Network Switch | Qty: 2 | Rate: 2500.00 | Amount: 5000.00",
            "Subtotal: 5000.00",
            "IGST (18%): 900.00",
            "Discount: 200.00",
            "Round Off: -0.25",
            "Total Amount: 5699.75",
        ],
    )
    add_record("03_valid_igst_discount.pdf", "Zenith Hardware Corp", "ZH-902", "2026-12-05", G3, 5000.0, 900.0, 5699.75, "Approved", False, "Valid IGST+Discount PDF")

    # 4. Valid multi-item PDF
    make_pdf(
        "04_valid_multi_item.pdf",
        [
            "RETAIL TAX INVOICE",
            "Vendor: Metro Office Mart",
            f"GSTIN: {G4}",
            "Invoice No: MOM-441",
            "Date: 2026-12-06",
            "1. Ergonomic Chair | Qty: 2 | Price: 4000.00 | Amount: 8000.00",
            "2. Desk Lamp | Qty: 3 | Price: 500.00 | Amount: 1500.00",
            "3. Whiteboard Marker Set | Qty: 5 | Price: 100.00 | Amount: 500.00",
            "Subtotal: 10000.00",
            "GST (18%): 1800.00",
            "Total: 11800.00",
        ],
    )
    add_record("04_valid_multi_item.pdf", "Metro Office Mart", "MOM-441", "2026-12-06", G4, 10000.0, 1800.0, 11800.0, "Approved", False, "Valid Multi-item PDF")

    # 5. Valid simulated phone photo (tilted JPG)
    make_image(
        "05_valid_photo_clean.jpg",
        [
            "TAX INVOICE",
            "Vendor: Sunrise Stationery Store",
            f"GSTIN: {G5}",
            "Invoice No: SSS-505",
            "Date: 07-12-2026",
            "Item: A4 Printing Paper (Box) | Qty: 4 | Unit Price: 500.00 | Amount: 2000.00",
            "Subtotal: 2000.00",
            "GST (12%): 240.00",
            "Total Amount: 2240.00",
        ],
        rotate_deg=2.2,
        bg_color="#FAF8F5",
    )
    add_record("05_valid_photo_clean.jpg", "Sunrise Stationery Store", "SSS-505", "2026-12-07", G5, 2000.0, 240.0, 2240.0, "Approved", False, "Valid Phone Photo JPG")

    # 6. Valid PNG invoice
    make_image(
        "06_valid_photo_png.png",
        [
            "SERVICE INVOICE",
            "Vendor: Apex Cloud Labs",
            f"GSTIN: {G1}",
            "Invoice Number: ACL-880",
            "Invoice Date: 2026-12-08",
            "Item: API Monitoring Plan | Qty: 1 | Unit Price: 4000.00 | Amount: 4000.00",
            "Subtotal: 4000.00",
            "GST (18%): 720.00",
            "Grand Total: 4720.00",
        ],
    )
    add_record("06_valid_photo_png.png", "Apex Cloud Labs", "ACL-880", "2026-12-08", G1, 4000.0, 720.0, 4720.0, "Approved", False, "Valid PNG")

    # 7. Valid Hindi invoice (PNG)
    make_image(
        "07_valid_hindi_invoice.png",
        [
            "कर चालान (TAX INVOICE)",
            "विक्रेता: शिवम ट्रेडर्स",
            f"जीएसटीआईएन (GSTIN): {G2}",
            "चालान संख्या: HIN-101",
            "दिनांक: 09-12-2026",
            "विवरण: प्रिंटर कार्ट्रिज | मात्रा: 2 | दर: 1000.00 | राशि: 2000.00",
            "उप-योग (Subtotal): 2000.00",
            "जीएसटी (GST 18%): 360.00",
            "कुल राशि (Total): 2360.00",
        ],
        hindi=True,
    )
    add_record("07_valid_hindi_invoice.png", "शिवम ट्रेडर्स", "HIN-101", "2026-12-09", G2, 2000.0, 360.0, 2360.0, "Approved", False, "Valid Hindi PNG")

    # 8. Valid bilingual Hindi + English phone photo (JPG)
    make_image(
        "08_valid_hindi_photo.jpg",
        [
            "बिक्री चालान / SALES BILL",
            "विक्रेता नाम: भारत इलेक्ट्रॉनिक्स",
            f"GSTIN: {G3}",
            "चालान नंबर: BE-2026-12",
            "तिथि: 10/12/2026",
            "वस्तु: एलईडी बल्ब पैक | मात्रा: 5 | मूल्य: 200.00 | राशि: 1000.00",
            "उप-योग: 1000.00",
            "सीजीएसटी (6%): 60.00 | एसजीएसटी (6%): 60.00",
            "कुल देय राशि: 1120.00",
        ],
        hindi=True,
        rotate_deg=-1.8,
        bg_color="#FFFDF7",
    )
    add_record("08_valid_hindi_photo.jpg", "भारत इलेक्ट्रॉनिक्स", "BE-2026-12", "2026-12-10", G3, 1000.0, 120.0, 1120.0, "Approved", False, "Valid Hindi Photo JPG")

    # 9. Valid PDF with shipping / additional charges
    make_pdf(
        "09_valid_additional_charges.pdf",
        [
            "TAX INVOICE",
            "Vendor: Rapid Logistics Supplies",
            f"GSTIN: {G4}",
            "Invoice No: RLS-310",
            "Date: 11-12-2026",
            "1. Packing Boxes | Qty: 10 | Unit Price: 150.00 | Amount: 1500.00",
            "Subtotal: 1500.00",
            "GST (18%): 270.00",
            "Additional Charges (Shipping): 100.00",
            "Total Amount: 1870.00",
        ],
    )
    add_record("09_valid_additional_charges.pdf", "Rapid Logistics Supplies", "RLS-310", "2026-12-11", G4, 1500.0, 270.0, 1870.0, "Approved", False, "Valid Shipping PDF")

    # 10. Valid compact receipt layout JPG
    make_image(
        "10_valid_compact_layout.jpg",
        [
            "INVOICE RECEIPT",
            "From: GreenLeaf Organics Pvt Ltd",
            f"GSTIN: {G5}",
            "Ref #: GLO-777",
            "Bill Date: 12 Dec 2026",
            "Item: Pantry Coffee Beans | Qty: 3 | Rate: 400.00 | Amt: 1200.00",
            "Subtotal: 1200.00",
            "GST (5%): 60.00",
            "Total: 1260.00",
        ],
    )
    add_record("10_valid_compact_layout.jpg", "GreenLeaf Organics Pvt Ltd", "GLO-777", "2026-12-12", G5, 1200.0, 60.0, 1260.0, "Approved", False, "Valid Compact JPG")

    # 11. Wrong total amount (Needs Review)
    make_pdf(
        "11_wrong_total.pdf",
        [
            "TAX INVOICE",
            "Vendor: Acme Tech Solutions Pvt Ltd",
            f"GSTIN: {G1}",
            "Invoice No: INV-ERR-011",
            "Date: 2026-12-12",
            "1. Domain Renewal | Qty: 2 | Rate: 1000.00 | Amount: 2000.00",
            "Subtotal: 2000.00",
            "GST (18%): 360.00",
            "Total Amount: 2999.00",  # Deliberately wrong (should be 2360.00)
        ],
    )
    add_record("11_wrong_total.pdf", "Acme Tech Solutions Pvt Ltd", "INV-ERR-011", "2026-12-12", G1, 2000.0, 360.0, 2999.0, "Needs Review", False, "Incorrect Total")

    # 12. Wrong line item math (Needs Review)
    make_pdf(
        "12_wrong_line_item_math.pdf",
        [
            "TAX INVOICE",
            "Vendor: Pixel Print Studio",
            f"GSTIN: {G2}",
            "Invoice No: PPS-012",
            "Date: 2026-12-12",
            "1. Brochure Printing | Qty: 4 | Unit Price: 500.00 | Amount: 2500.00",  # 4*500=2000, not 2500
            "Subtotal: 2500.00",
            "GST (18%): 450.00",
            "Total Amount: 2950.00",
        ],
    )
    add_record("12_wrong_line_item_math.pdf", "Pixel Print Studio", "PPS-012", "2026-12-12", G2, 2500.0, 450.0, 2950.0, "Needs Review", False, "Wrong Line Item Math")

    # 13. Invalid calendar date Feb 30 (Needs Review)
    make_pdf(
        "13_invalid_date_feb30.pdf",
        [
            "TAX INVOICE",
            "Vendor: Horizon IT Systems",
            f"GSTIN: {G3}",
            "Invoice No: HIS-013",
            "Invoice Date: 2026-02-30",  # Impossible calendar date
            "1. Antivirus License | Qty: 1 | Rate: 1000.00 | Amount: 1000.00",
            "Subtotal: 1000.00",
            "GST (18%): 180.00",
            "Total Amount: 1180.00",
        ],
    )
    add_record("13_invalid_date_feb30.pdf", "Horizon IT Systems", "HIS-013", "2026-02-30", G3, 1000.0, 180.0, 1180.0, "Needs Review", False, "Invalid Calendar Date")

    # 14. Invalid date format JPG (Needs Review)
    make_image(
        "14_invalid_date_format.jpg",
        [
            "TAX INVOICE",
            "Vendor: Delta Couriers",
            f"GSTIN: {G4}",
            "Invoice No: DC-014",
            "Date: 99-99-2026",
            "Item: Express Delivery | Qty: 1 | Rate: 500.00 | Amount: 500.00",
            "Subtotal: 500.00",
            "GST (18%): 90.00",
            "Total: 590.00",
        ],
    )
    add_record("14_invalid_date_format.jpg", "Delta Couriers", "DC-014", "99-99-2026", G4, 500.0, 90.0, 590.0, "Needs Review", False, "Invalid Date Format")

    # 15. Invalid GSTIN checksum (Needs Review)
    bad_gstin_checksum = G1[:14] + ("A" if G1[14] != "A" else "B")
    make_pdf(
        "15_invalid_gstin_checksum.pdf",
        [
            "TAX INVOICE",
            "Vendor: Titan Security Gear",
            f"GSTIN: {bad_gstin_checksum}",
            "Invoice No: TSG-015",
            "Date: 2026-12-13",
            "1. CCTV Camera | Qty: 1 | Rate: 3000.00 | Amount: 3000.00",
            "Subtotal: 3000.00",
            "GST (18%): 540.00",
            "Total: 3540.00",
        ],
    )
    add_record("15_invalid_gstin_checksum.pdf", "Titan Security Gear", "TSG-015", "2026-12-13", bad_gstin_checksum, 3000.0, 540.0, 3540.0, "Needs Review", False, "Invalid GSTIN Checksum")

    # 16. Invalid GSTIN state code (Needs Review)
    bad_gstin_state = "90" + G2[2:]
    make_pdf(
        "16_invalid_gstin_state.pdf",
        [
            "TAX INVOICE",
            "Vendor: Vertex Tools",
            f"GSTIN: {bad_gstin_state}",
            "Invoice No: VT-016",
            "Date: 2026-12-13",
            "1. Drill Kit | Qty: 1 | Rate: 2000.00 | Amount: 2000.00",
            "Subtotal: 2000.00",
            "GST (18%): 360.00",
            "Total: 2360.00",
        ],
    )
    add_record("16_invalid_gstin_state.pdf", "Vertex Tools", "VT-016", "2026-12-13", bad_gstin_state, 2000.0, 360.0, 2360.0, "Needs Review", False, "Invalid GSTIN State Code")

    # 17. Duplicate of 01_valid_standard.pdf (Needs Review)
    make_pdf(
        "17_duplicate_of_01.pdf",
        [
            "TAX INVOICE (COPY)",
            "Vendor Name: Acme Tech Solutions Pvt Ltd",
            f"GSTIN: {G1}",
            "Invoice Number: INV-2026-001",
            "Invoice Date: 2026-12-01",
            "1. Cloud Server Hosting | Qty: 2 | Unit Price: 1500.00 | Amount: 3000.00",
            "Subtotal: 3000.00",
            "GST (18%): 540.00",
            "Grand Total: 3540.00",
        ],
    )
    add_record("17_duplicate_of_01.pdf", "Acme Tech Solutions Pvt Ltd", "INV-2026-001", "2026-12-01", G1, 3000.0, 540.0, 3540.0, "Needs Review", True, "Duplicate PDF")

    # 18. Duplicate of 05_valid_photo_clean.jpg (Needs Review)
    make_image(
        "18_duplicate_of_05.jpg",
        [
            "TAX INVOICE",
            "Vendor: Sunrise Stationery Store",
            f"GSTIN: {G5}",
            "Invoice No: SSS-505",
            "Date: 07-12-2026",
            "Item: A4 Printing Paper (Box) | Qty: 4 | Unit Price: 500.00 | Amount: 2000.00",
            "Subtotal: 2000.00",
            "GST (12%): 240.00",
            "Total Amount: 2240.00",
        ],
        rotate_deg=-1.5,
    )
    add_record("18_duplicate_of_05.jpg", "Sunrise Stationery Store", "SSS-505", "2026-12-07", G5, 2000.0, 240.0, 2240.0, "Needs Review", True, "Duplicate Photo")

    # 19. Missing GSTIN (Needs Review)
    make_pdf(
        "19_missing_gstin.pdf",
        [
            "BILL OF SUPPLY",
            "Vendor: Local Craft Co",
            "Invoice No: LCC-019",
            "Date: 2026-12-14",
            "1. Handmade Folders | Qty: 10 | Rate: 100.00 | Amount: 1000.00",
            "Subtotal: 1000.00",
            "GST: 0.00",
            "Total: 1000.00",
        ],
    )
    add_record("19_missing_gstin.pdf", "Local Craft Co", "LCC-019", "2026-12-14", None, 1000.0, 0.0, 1000.0, "Needs Review", False, "Missing GSTIN")

    # 20. Missing vendor name & date in Hindi (Needs Review)
    make_image(
        "20_missing_fields_hindi.png",
        [
            "अधूरा चालान (INCOMPLETE BILL)",
            "चालान संख्या: INC-020",
            "वस्तु: कार्यालय सामग्री | मात्रा: 1 | दर: 500.00 | राशि: 500.00",
            "उप-योग: 500.00",
            "जीएसटी: 90.00",
            "कुल राशि: 590.00",
        ],
        hindi=True,
    )
    add_record("20_missing_fields_hindi.png", None, "INC-020", None, None, 500.0, 90.0, 590.0, "Needs Review", False, "Missing Fields Hindi")

    df = pd.DataFrame(records)
    df.to_excel(ANSWER_KEY_PATH, index=False)
    print(f"Generated {len(records)} synthetic invoices in {INVOICES_DIR}")
    print(f"Saved ground-truth answer key to {ANSWER_KEY_PATH}")


if __name__ == "__main__":
    generate()
