"""Generate 3 realistic 3-way matching commercial document suites (PO, Invoice, Packing List).

Produces crisp, high-resolution PNG documents with realistic tables, company stamps,
handwritten warehouse annotations, and controlled financial discrepancies so both live
Nebius Nemotron-3.5-Super-VL inference and offline sandbox demos look authentic.
"""

from __future__ import annotations

import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "samples" / "generated"


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a clean macOS/Linux system font with safe fallback."""
    candidates = (
        [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _draw_stamp(img: Image.Image, text: str, xy: tuple[int, int], color: tuple[int, int, int]) -> None:
    """Overlay a slightly rotated translucent company/audit stamp."""
    stamp = Image.new("RGBA", (260, 110), (255, 255, 255, 0))
    d = ImageDraw.Draw(stamp)
    d.rounded_rectangle([8, 8, 252, 102], radius=12, outline=color + (205,), width=4)
    d.rounded_rectangle([14, 14, 246, 96], radius=9, outline=color + (165,), width=2)
    f_big = _load_font(22, bold=True)
    f_sm = _load_font(13, bold=False)
    lines = text.split("\n")
    d.text((130, 38), lines[0], fill=color + (215,), font=f_big, anchor="mm")
    if len(lines) > 1:
        d.text((130, 72), lines[1], fill=color + (200,), font=f_sm, anchor="mm")
    rotated = stamp.rotate(11, expand=True, resample=Image.Resampling.BICUBIC)
    img.paste(rotated, xy, rotated)


def _render_doc(
    out_path: Path,
    *,
    doc_type: str,
    accent: tuple[int, int, int],
    doc_number: str,
    doc_date: str,
    issuer: list[str],
    recipient: list[str],
    columns: list[str],
    rows: list[list[str]],
    totals: list[tuple[str, str, bool]],
    footer_notes: list[str],
    stamp: tuple[str, tuple[int, int], tuple[int, int, int]] | None = None,
    handwritten_note: tuple[str, tuple[int, int], tuple[int, int, int]] | None = None,
    slight_scan_effect: bool = False,
) -> None:
    """Render a commercial document as a 1200x1600 PNG."""
    w, h = 1200, 1600
    img = Image.new("RGBA", (w, h), (252, 253, 255, 255))
    d = ImageDraw.Draw(img)

    f_title = _load_font(40, bold=True)
    f_sub = _load_font(20, bold=True)
    f_body = _load_font(20, bold=False)
    f_body_b = _load_font(20, bold=True)
    f_small = _load_font(17, bold=False)
    f_hand = _load_font(24, bold=True)

    # Top accent bar
    d.rectangle([0, 0, w, 18], fill=accent)

    # Header
    d.text((70, 56), doc_type.upper(), fill=accent, font=f_title)
    d.text((70, 112), f"Document No: {doc_number}    |    Date: {doc_date}", fill=(71, 85, 105), font=f_body)
    d.line([(70, 155), (w - 70, 155)], fill=(203, 213, 225), width=2)

    # Issuer / Recipient boxes
    d.rounded_rectangle([70, 185, 575, 365], radius=10, fill=(248, 250, 252), outline=(226, 232, 240), width=2)
    d.rounded_rectangle([625, 185, w - 70, 365], radius=10, fill=(248, 250, 252), outline=(226, 232, 240), width=2)

    d.text((92, 202), "FROM / ISSUER", fill=accent, font=f_sub)
    for idx, line in enumerate(issuer):
        d.text((92, 238 + idx * 28), line, fill=(30, 41, 59), font=f_body_b if idx == 0 else f_small)

    d.text((647, 202), "TO / BUYER", fill=accent, font=f_sub)
    for idx, line in enumerate(recipient):
        d.text((647, 238 + idx * 28), line, fill=(30, 41, 59), font=f_body_b if idx == 0 else f_small)

    # Table header
    y = 415
    col_x = [70, 230, 620, 760, 910, 1130]
    if len(columns) == 4:
        col_x = [70, 250, 760, 940, 1130]

    d.rectangle([70, y, w - 70, y + 52], fill=accent)
    for i, col in enumerate(columns):
        d.text((col_x[i] + 12, y + 14), col, fill=(255, 255, 255), font=f_body_b)

    # Table rows
    y += 52
    for r_idx, row in enumerate(rows):
        row_h = 66
        bg = (255, 255, 255) if r_idx % 2 == 0 else (248, 250, 252)
        d.rectangle([70, y, w - 70, y + row_h], fill=bg, outline=(226, 232, 240), width=1)
        for i, cell in enumerate(row):
            d.text((col_x[i] + 12, y + 20), cell, fill=(15, 23, 42), font=f_body)
        y += row_h

    # Totals panel
    y += 34
    tx_left, tx_right = 660, w - 70
    for label, val, is_bold in totals:
        if is_bold:
            d.rectangle([tx_left, y - 8, tx_right, y + 42], fill=(241, 245, 249), outline=accent, width=2)
        d.text((tx_left + 16, y + 4), label, fill=(15, 23, 42), font=f_body_b if is_bold else f_body)
        d.text((tx_right - 16, y + 4), val, fill=accent if is_bold else (15, 23, 42), font=f_body_b if is_bold else f_body, anchor="ra")
        y += 46 if not is_bold else 58

    # Notes section
    note_y = max(y + 40, 1080)
    d.rounded_rectangle([70, note_y, w - 70, note_y + 230], radius=10, fill=(248, 250, 252), outline=(203, 213, 225), width=2)
    d.text((92, note_y + 18), "COMMERCIAL TERMS & AUDIT NOTES", fill=accent, font=f_sub)
    for idx, line in enumerate(footer_notes):
        d.text((92, note_y + 56 + idx * 32), line, fill=(51, 65, 85), font=f_small)

    # Optional stamp
    if stamp:
        _draw_stamp(img, stamp[0], stamp[1], stamp[2])

    # Optional handwritten-style annotation box
    if handwritten_note:
        htext, (hx, hy), hcolor = handwritten_note
        d.rounded_rectangle([hx - 14, hy - 12, hx + 560, hy + 88], radius=10, fill=(255, 251, 235, 235), outline=hcolor + (220,), width=3)
        for idx, line in enumerate(htext.split("\n")):
            d.text((hx, hy + idx * 34), line, fill=hcolor + (255,), font=f_hand)

    # Footer watermark
    d.text((70, h - 46), "Generated Synthetic Commercial Document — LedgerGuard Benchmark Suite", fill=(148, 163, 184), font=f_small)

    rgb = img.convert("RGB")
    if slight_scan_effect:
        rgb = rgb.rotate(0.6, resample=Image.Resampling.BICUBIC, fillcolor=(245, 247, 250))
        rgb = rgb.filter(ImageFilter.GaussianBlur(radius=0.35))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    rgb.save(out_path, format="PNG", optimize=True)


def generate_all() -> dict:
    """Generate all 3 benchmark cases and return the manifest dictionary."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # CASE 1: Cross-Border Overbilling, Shortage, Wrong VAT & FX Markup
    # ------------------------------------------------------------------
    c1_dir = OUT_DIR / "case_overbilling_fx"
    _render_doc(
        c1_dir / "01_purchase_order.png",
        doc_type="Purchase Order",
        accent=(15, 76, 129),
        doc_number="PO-2026-8841",
        doc_date="2026-12-18",
        issuer=["SeoulCraft Living Co., Ltd.", "Gangnam-gu, Seoul, South Korea", "Tax ID: KR-214-88-09231", "Buyer: Yumin Piao (AP & Ops)"],
        recipient=["Shenzhen Apex Smart Home Ltd.", "Nanshan District, Shenzhen, China", "Contact: billing@apex-smarthome.example"],
        columns=["SKU", "Description", "Qty", "Unit Price", "Line Total"],
        rows=[
            ["SKU-AP-201", "Smart Air Purifier Pro (KR 220V)", "120", "$85.00", "$10,200.00"],
            ["SKU-FL-09", "HEPA-13 Replacement Filter Pack", "300", "$12.00", "$3,600.00"],
        ],
        totals=[
            ("Subtotal (USD)", "$13,800.00", False),
            ("Agreed Sea Freight", "$650.00", False),
            ("Expected KR Import VAT (10%)", "$1,445.00", False),
            ("PO AUTHORIZED TOTAL", "$15,895.00", True),
        ],
        footer_notes=[
            "1. Incoterms: CIF Incheon Port. Payment terms: Net 30 after 3-way match verification.",
            "2. Settlement currency: USD. If invoiced in KRW, use Bank of Korea spot rate on invoice date.",
            "3. Standard South Korea import VAT is 10% under Value-Added Tax Act.",
        ],
        stamp=("APPROVED PO\nSEOULCRAFT OPS", (850, 1220), (15, 76, 129)),
    )

    _render_doc(
        c1_dir / "02_vendor_invoice.png",
        doc_type="Commercial Invoice",
        accent=(153, 27, 27),
        doc_number="INV-APEX-9921",
        doc_date="2026-12-26",
        issuer=["Shenzhen Apex Smart Home Ltd.", "Nanshan District, Shenzhen, China", "Ref PO: PO-2026-8841", "Email: billing@apex-smarthome.example"],
        recipient=["SeoulCraft Living Co., Ltd.", "Gangnam-gu, Seoul, South Korea", "Attn: Accounts Payable"],
        columns=["SKU", "Description", "Qty", "Unit Price", "Line Total"],
        rows=[
            ["SKU-AP-201", "Smart Air Purifier Pro (KR 220V)", "120", "$95.20", "$11,424.00"],
            ["SKU-FL-09", "HEPA-13 Replacement Filter Pack", "300", "$12.00", "$3,600.00"],
        ],
        totals=[
            ("Subtotal (USD)", "$15,024.00", False),
            ("Freight & Handling", "$650.00", False),
            ("Import VAT / Tax (15.0%)", "$2,351.10", False),
            ("INVOICE TOTAL DUE (USD)", "$18,025.10", True),
        ],
        footer_notes=[
            "1. Wire Transfer Equivalent: KRW 26,947,525 (Vendor FX Rate: 1 USD = 1,495 KRW).",
            "2. Price adjustment applied due to Q4 component surcharge (unapproved).",
            "3. Please remit within 15 days to Shenzhen Apex Offshore Account.",
        ],
        stamp=("APEX BILLING\n2026-12-26", (850, 1220), (185, 28, 28)),
    )

    _render_doc(
        c1_dir / "03_packing_list.png",
        doc_type="Packing List & Receiving Slip",
        accent=(15, 118, 110),
        doc_number="PL-8841-KR",
        doc_date="2026-12-27",
        issuer=["Incheon Bonded Warehouse #4", "Yeonsu-gu, Incheon, South Korea", "Ref PO: PO-2026-8841 / INV-APEX-9921"],
        recipient=["SeoulCraft Living Co., Ltd.", "Warehouse Receiving Verification", "Inspector: Kim Min-jun"],
        columns=["SKU", "Item Description", "Shipped", "Received"],
        rows=[
            ["SKU-AP-201", "Smart Air Purifier Pro (KR 220V)", "120 pcs", "112 pcs"],
            ["SKU-FL-09", "HEPA-13 Replacement Filter Pack", "300 pcs", "300 pcs"],
        ],
        totals=[
            ("Total Cartons Manifested", "42 cartons", False),
            ("Damaged / Short Cartons", "1 carton (#14)", False),
            ("RECEIVING STATUS", "DISCREPANCY (-8 PCS)", True),
        ],
        footer_notes=[
            "1. Physical count completed at Incheon Port Gate B on 2026-12-27 14:20 KST.",
            "2. Carton #14 arrived crushed with 8 units of SKU-AP-201 missing/unsellable.",
            "3. Hold payment until credit note is issued by vendor.",
        ],
        handwritten_note=(
            "WAREHOUSE NOTE: Short 8 pcs SKU-AP-201!\nCarton #14 water damaged - DO NOT PAY FULL",
            (95, 920),
            (185, 28, 28),
        ),
        stamp=("RECEIVED W/ EXCEPTION\nINCHEON WH-04", (830, 1220), (15, 118, 110)),
    )

    # ------------------------------------------------------------------
    # CASE 2: Handwritten Rebate Amendment & Arithmetic Self-Healing
    # ------------------------------------------------------------------
    c2_dir = OUT_DIR / "case_self_healing"
    _render_doc(
        c2_dir / "01_purchase_order.png",
        doc_type="Purchase Order",
        accent=(15, 76, 129),
        doc_number="PO-2026-9012",
        doc_date="2026-12-20",
        issuer=["SeoulCraft Living Co., Ltd.", "Gangnam-gu, Seoul, South Korea", "Buyer: Yumin Piao"],
        recipient=["Busan KeyLabs Hardware Co.", "Haeundae-gu, Busan, South Korea", "Email: ar@busankeylabs.example"],
        columns=["SKU", "Description", "Qty", "Unit Price", "Line Total"],
        rows=[
            ["SKU-KB-75", "75% Aluminum Mechanical Keyboard", "80", "$58.50", "$4,680.00"],
        ],
        totals=[
            ("Subtotal (USD)", "$4,680.00", False),
            ("KR VAT (10%)", "$468.00", False),
            ("PO AUTHORIZED TOTAL", "$5,148.00", True),
        ],
        footer_notes=[
            "1. Includes $4.00/unit volume rebate negotiated on Dec 19 ($62.50 -> $58.50).",
            "2. Domestic KR delivery to SeoulCraft Gangnam studio.",
        ],
        stamp=("APPROVED PO\nSEOULCRAFT OPS", (850, 1220), (15, 76, 129)),
    )

    _render_doc(
        c2_dir / "02_vendor_invoice.png",
        doc_type="Commercial Invoice (Amended)",
        accent=(180, 83, 9),
        doc_number="INV-KBD-4410",
        doc_date="2026-12-24",
        issuer=["Busan KeyLabs Hardware Co.", "Haeundae-gu, Busan, South Korea", "Ref PO: PO-2026-9012"],
        recipient=["SeoulCraft Living Co., Ltd.", "Gangnam-gu, Seoul, South Korea"],
        columns=["SKU", "Description", "Qty", "Unit Price", "Line Total"],
        rows=[
            ["SKU-KB-75", "75% Aluminum Mechanical Keyboard", "80", "$62.50*", "$5,000.00*"],
        ],
        totals=[
            ("Printed Subtotal (Pre-Rebate)", "$5,000.00", False),
            ("Amended Subtotal (See Stamp)", "$4,680.00", False),
            ("KR VAT (10% on Amended)", "$468.00", False),
            ("FINAL INVOICE TOTAL", "$5,148.00", True),
        ],
        footer_notes=[
            "1. *Original printed unit price ($62.50) superseded by handwritten rebate note.",
            "2. Verified by Busan KeyLabs Finance Manager on 2026-12-24.",
        ],
        handwritten_note=(
            "AMENDED PRICE: $58.50/unit (-$4.00 rebate)\n80 x $58.50 = $4,680.00 + $468 VAT = $5,148.00",
            (95, 870),
            (180, 83, 9),
        ),
        stamp=("AMENDED OK\nKEYLABS AR", (850, 1220), (180, 83, 9)),
        slight_scan_effect=True,
    )

    _render_doc(
        c2_dir / "03_packing_list.png",
        doc_type="Packing List & Receiving Slip",
        accent=(15, 118, 110),
        doc_number="PL-9012-KR",
        doc_date="2026-12-25",
        issuer=["Busan KeyLabs Logistics", "Ref PO: PO-2026-9012"],
        recipient=["SeoulCraft Living Co., Ltd.", "Gangnam Studio Receiving"],
        columns=["SKU", "Item Description", "Shipped", "Received"],
        rows=[
            ["SKU-KB-75", "75% Aluminum Mechanical Keyboard", "80 pcs", "80 pcs"],
        ],
        totals=[
            ("Total Cartons", "8 cartons", False),
            ("RECEIVING STATUS", "COMPLETE (80/80)", True),
        ],
        footer_notes=["1. All 80 units inspected and received in good condition."],
        stamp=("VERIFIED FULL\nSEOULCRAFT WH", (850, 1220), (15, 118, 110)),
    )

    # ------------------------------------------------------------------
    # CASE 3: Clean 3-Way Match — Auto-Approve Baseline
    # ------------------------------------------------------------------
    c3_dir = OUT_DIR / "case_clean_match"
    _render_doc(
        c3_dir / "01_purchase_order.png",
        doc_type="Purchase Order",
        accent=(15, 76, 129),
        doc_number="PO-2026-9105",
        doc_date="2026-12-22",
        issuer=["SeoulCraft Living Co., Ltd.", "Gangnam-gu, Seoul, South Korea"],
        recipient=["Haneul Eco Packaging Ltd.", "Seongnam-si, Gyeonggi-do, South Korea", "Email: sales@haneulpack.example"],
        columns=["SKU", "Description", "Qty", "Unit Price", "Line Total"],
        rows=[
            ["SKU-BX-10", "Recycled Kraft Mailer Box (Medium)", "200", "$24.00", "$4,800.00"],
        ],
        totals=[
            ("Subtotal (USD)", "$4,800.00", False),
            ("KR VAT (10%)", "$480.00", False),
            ("PO AUTHORIZED TOTAL", "$5,280.00", True),
        ],
        footer_notes=["1. Standard Net 30 payment upon 3-way match confirmation."],
        stamp=("APPROVED PO\nSEOULCRAFT OPS", (850, 1220), (15, 76, 129)),
    )

    _render_doc(
        c3_dir / "02_vendor_invoice.png",
        doc_type="Commercial Invoice",
        accent=(21, 128, 61),
        doc_number="INV-HANEUL-308",
        doc_date="2026-12-27",
        issuer=["Haneul Eco Packaging Ltd.", "Seongnam-si, Gyeonggi-do, South Korea", "Ref PO: PO-2026-9105"],
        recipient=["SeoulCraft Living Co., Ltd.", "Gangnam-gu, Seoul, South Korea"],
        columns=["SKU", "Description", "Qty", "Unit Price", "Line Total"],
        rows=[
            ["SKU-BX-10", "Recycled Kraft Mailer Box (Medium)", "200", "$24.00", "$4,800.00"],
        ],
        totals=[
            ("Subtotal (USD)", "$4,800.00", False),
            ("KR VAT (10%)", "$480.00", False),
            ("INVOICE TOTAL DUE", "$5,280.00", True),
        ],
        footer_notes=["1. Exact match to PO-2026-9105. Standard 10% KR VAT applied."],
        stamp=("ISSUED\nHANEUL PACK", (850, 1220), (21, 128, 61)),
    )

    _render_doc(
        c3_dir / "03_packing_list.png",
        doc_type="Packing List & Receiving Slip",
        accent=(15, 118, 110),
        doc_number="PL-9105-KR",
        doc_date="2026-12-27",
        issuer=["Haneul Logistics", "Ref PO: PO-2026-9105"],
        recipient=["SeoulCraft Living Co., Ltd.", "Gangnam Studio Receiving"],
        columns=["SKU", "Item Description", "Shipped", "Received"],
        rows=[
            ["SKU-BX-10", "Recycled Kraft Mailer Box (Medium)", "200 bundles", "200 bundles"],
        ],
        totals=[
            ("Total Pallets", "4 pallets", False),
            ("RECEIVING STATUS", "COMPLETE (200/200)", True),
        ],
        footer_notes=["1. All 200 bundles received intact with zero damage."],
        stamp=("VERIFIED FULL\nSEOULCRAFT WH", (850, 1220), (15, 118, 110)),
    )

    manifest = {
        "cases": [
            {
                "id": "case_overbilling_fx",
                "title": "Case 1: Cross-Border Overbilling, Shortage & FX Markup",
                "badge": "HIGH RISK · $2,878.10 DIRECT OVERBILL + FX MARKUP",
                "summary": "Shenzhen Apex inflated SKU-AP-201 unit price by +12%, applied 15% tax instead of 10% KR VAT, embedded a 4.5% FX markup (1,495 vs ~1,430 KRW/USD), and delivered 8 damaged/short units.",
                "documents": {
                    "po": "case_overbilling_fx/01_purchase_order.png",
                    "invoice": "case_overbilling_fx/02_vendor_invoice.png",
                    "packing_list": "case_overbilling_fx/03_packing_list.png",
                },
            },
            {
                "id": "case_self_healing",
                "title": "Case 2: Handwritten Rebate & Self-Healing Recovery",
                "badge": "SELF-HEALING DEMO",
                "summary": "Scanned invoice has a printed line price ($62.50) conflicting with the amended total ($5,148). Deterministic Decimal audit catches the mismatch and triggers a targeted Nemotron-3.5-Super-VL re-read of the handwritten rebate stamp.",
                "documents": {
                    "po": "case_self_healing/01_purchase_order.png",
                    "invoice": "case_self_healing/02_vendor_invoice.png",
                    "packing_list": "case_self_healing/03_packing_list.png",
                },
            },
            {
                "id": "case_clean_match",
                "title": "Case 3: Clean 3-Way Match (Auto-Approve)",
                "badge": "CLEAN · READY TO PAY",
                "summary": "All quantities, unit prices, and 10% South Korea VAT match across PO, Invoice, and Packing List. Ready for instant Composio ledger archival.",
                "documents": {
                    "po": "case_clean_match/01_purchase_order.png",
                    "invoice": "case_clean_match/02_vendor_invoice.png",
                    "packing_list": "case_clean_match/03_packing_list.png",
                },
            },
        ]
    }
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    data = generate_all()
    print(f"Generated {len(data['cases'])} cases (9 commercial PNG documents) in {OUT_DIR}")
