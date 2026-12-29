"""Direct Nebius Token Factory client (OpenAI-compatible SDK, zero third-party routers).

- Fast routing/classification: nvidia/Nemotron-3_5-Lightning
- Visual document parsing & self-healing re-read: nvidia/Nemotron-3.5-Super-VL
"""

from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
import fitz  # PyMuPDF
from openai import AsyncOpenAI
from PIL import Image

from .config import settings
from .schemas import ArithmeticIssue, ExtractedDocument, LineItem


def _load_image_bytes(path_or_bytes: Path | bytes, filename: str = "") -> bytes:
    """Convert PDF first page or image file into crisp PNG bytes."""
    raw = path_or_bytes.read_bytes() if isinstance(path_or_bytes, Path) else path_or_bytes
    is_pdf = (isinstance(path_or_bytes, Path) and path_or_bytes.suffix.lower() == ".pdf") or filename.lower().endswith(".pdf") or raw[:4] == b"%PDF"
    if is_pdf:
        doc = fitz.open(stream=raw, filetype="pdf")
        pix = doc[0].get_pixmap(dpi=180)
        return pix.tobytes("png")
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _crop_lower_half_png(png_bytes: bytes) -> bytes:
    """Crop the lower 60% of a document image to zoom into totals, stamps, and handwritten notes."""
    img = Image.open(io.BytesIO(png_bytes))
    w, h = img.size
    cropped = img.crop((0, int(h * 0.35), w, h))
    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    return buf.getvalue()


def _extract_json_block(text: str) -> dict:
    """Parse JSON object from model output, stripping optional markdown fences."""
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if m:
        cleaned = m.group(1)
    else:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end != -1:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


class NebiusDocumentAgent:
    """Wrapper over direct Nebius Token Factory endpoints with deterministic sandbox fallback."""

    def __init__(self) -> None:
        self.client: AsyncOpenAI | None = (
            AsyncOpenAI(api_key=settings.nebius_api_key, base_url=settings.nebius_base_url)
            if settings.nebius_live
            else None
        )

    async def classify_document(self, filename: str, hint_type: str) -> tuple[str, str]:
        """Fast document routing using nvidia/Nemotron-3_5-Lightning."""
        if self.client:
            try:
                resp = await self.client.chat.completions.create(
                    model=settings.nebius_fast_model,
                    temperature=0.0,
                    max_tokens=40,
                    messages=[
                        {"role": "system", "content": "Classify commercial trade document type. Reply with exactly one of: purchase_order, invoice, packing_list."},
                        {"role": "user", "content": f"Filename: {filename}, slot hint: {hint_type}"},
                    ],
                )
                label = (resp.choices[0].message.content or hint_type).strip().lower()
                if label in ("purchase_order", "invoice", "packing_list"):
                    return label, f"live:{settings.nebius_fast_model}"
            except Exception:
                pass
        return hint_type, f"sandbox:{settings.nebius_fast_model}"

    async def extract_document_vl(
        self,
        *,
        file_input: Path | bytes,
        filename: str,
        doc_type: str,
        case_id: str | None = None,
    ) -> ExtractedDocument:
        """Extract structured financial fields via nvidia/Nemotron-3.5-Super-VL."""
        if self.client:
            png_bytes = _load_image_bytes(file_input, filename)
            b64 = base64.b64encode(png_bytes).decode("ascii")
            prompt = (
                f"You are a precision AP auditor. Extract all structured fields from this {doc_type} image into strict JSON:\n"
                '{"doc_number":"...", "doc_date":"YYYY-MM-DD", "issuer_name":"...", "recipient_name":"...", '
                '"currency":"USD", "line_items":[{"sku":"...", "description":"...", "quantity":0, "unit_price":"0.00", "line_total":"0.00"}], '
                '"subtotal":"0.00", "shipping":"0.00", "tax_rate_pct":"0.0", "tax_amount":"0.00", "total_amount":"0.00", '
                '"vendor_fx_rate_krw": null, "handwritten_notes": []}\n'
                "For packing_list, use received quantity as `quantity`. Return ONLY valid JSON."
            )
            resp = await self.client.chat.completions.create(
                model=settings.nebius_vl_model,
                temperature=0.0,
                max_tokens=900,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                        ],
                    }
                ],
            )
            parsed = _extract_json_block(resp.choices[0].message.content or "{}")
            return ExtractedDocument(
                doc_type=doc_type,
                raw_model_used=f"live:{settings.nebius_vl_model}",
                **parsed,
            )

        return _sandbox_extract(case_id or "case_overbilling_fx", doc_type, healed=False)

    async def self_heal_extract_vl(
        self,
        *,
        file_input: Path | bytes,
        filename: str,
        doc_type: str,
        issues: list[ArithmeticIssue],
        case_id: str | None = None,
    ) -> ExtractedDocument:
        """Targeted second-pass VL re-read on cropped annotation/totals region after arithmetic failure."""
        if self.client:
            png_bytes = _crop_lower_half_png(_load_image_bytes(file_input, filename))
            b64 = base64.b64encode(png_bytes).decode("ascii")
            issue_text = "\n".join(f"- {i.message}" for i in issues)
            prompt = (
                "ARITHMETIC VERIFICATION FAILED on pass 1:\n"
                f"{issue_text}\n\n"
                "Re-examine this cropped totals & handwritten-amendment region carefully. "
                "If a handwritten rebate or amended unit price supersedes the printed line price, apply the amended unit price and line total so that "
                "sum(line_items) == subtotal and subtotal + shipping + tax == total_amount. Return ONLY strict JSON with the same schema."
            )
            resp = await self.client.chat.completions.create(
                model=settings.nebius_vl_model,
                temperature=0.0,
                max_tokens=900,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                        ],
                    }
                ],
            )
            parsed = _extract_json_block(resp.choices[0].message.content or "{}")
            return ExtractedDocument(
                doc_type=doc_type,
                raw_model_used=f"live:{settings.nebius_vl_model} (self-healed pass 2)",
                **parsed,
            )

        return _sandbox_extract(case_id or "case_self_healing", doc_type, healed=True)


def _sandbox_extract(case_id: str, doc_type: str, *, healed: bool) -> ExtractedDocument:
    """Deterministic sandbox extraction matching our 3 generated visual document suites."""
    tag = f"sandbox:{settings.nebius_vl_model}" + (" (self-healed pass 2)" if healed else "")
    if case_id == "case_self_healing":
        if doc_type == "purchase_order":
            return ExtractedDocument(
                doc_type="purchase_order", doc_number="PO-2026-9012", doc_date="2026-12-20",
                issuer_name="SeoulCraft Living Co., Ltd.", recipient_name="Busan KeyLabs Hardware Co.",
                line_items=[LineItem(sku="SKU-KB-75", description="75% Aluminum Mechanical Keyboard", quantity=80, unit_price="58.50", line_total="4680.00")],
                subtotal="4680.00", shipping="0.00", tax_rate_pct="10.0", tax_amount="468.00", total_amount="5148.00",
                raw_model_used=tag,
            )
        if doc_type == "invoice":
            if not healed:
                # Pass 1 intentionally reads printed pre-rebate line price ($62.50 -> $5,000) vs amended subtotal ($4,680)
                return ExtractedDocument(
                    doc_type="invoice", doc_number="INV-KBD-4410", doc_date="2026-12-24",
                    issuer_name="Busan KeyLabs Hardware Co.", recipient_name="SeoulCraft Living Co., Ltd.",
                    line_items=[LineItem(sku="SKU-KB-75", description="75% Aluminum Mechanical Keyboard", quantity=80, unit_price="62.50", line_total="5000.00")],
                    subtotal="4680.00", shipping="0.00", tax_rate_pct="10.0", tax_amount="468.00", total_amount="5148.00",
                    raw_model_used=tag, confidence=0.78,
                )
            return ExtractedDocument(
                doc_type="invoice", doc_number="INV-KBD-4410", doc_date="2026-12-24",
                issuer_name="Busan KeyLabs Hardware Co.", recipient_name="SeoulCraft Living Co., Ltd.",
                line_items=[LineItem(sku="SKU-KB-75", description="75% Aluminum Mechanical Keyboard", quantity=80, unit_price="58.50", line_total="4680.00")],
                subtotal="4680.00", shipping="0.00", tax_rate_pct="10.0", tax_amount="468.00", total_amount="5148.00",
                handwritten_notes=["AMENDED PRICE: $58.50/unit (-$4.00 rebate) -> 80 x $58.50 = $4,680.00 + $468 VAT = $5,148.00"],
                raw_model_used=tag, confidence=0.98,
            )
        return ExtractedDocument(
            doc_type="packing_list", doc_number="PL-9012-KR", doc_date="2026-12-25",
            issuer_name="Busan KeyLabs Logistics", recipient_name="SeoulCraft Living Co., Ltd.",
            line_items=[LineItem(sku="SKU-KB-75", description="75% Aluminum Mechanical Keyboard", quantity=80)],
            raw_model_used=tag,
        )

    if case_id == "case_clean_match":
        if doc_type == "purchase_order":
            return ExtractedDocument(
                doc_type="purchase_order", doc_number="PO-2026-9105", doc_date="2026-12-22",
                issuer_name="SeoulCraft Living Co., Ltd.", recipient_name="Haneul Eco Packaging Ltd.",
                line_items=[LineItem(sku="SKU-BX-10", description="Recycled Kraft Mailer Box (Medium)", quantity=200, unit_price="24.00", line_total="4800.00")],
                subtotal="4800.00", shipping="0.00", tax_rate_pct="10.0", tax_amount="480.00", total_amount="5280.00",
                raw_model_used=tag,
            )
        if doc_type == "invoice":
            return ExtractedDocument(
                doc_type="invoice", doc_number="INV-HANEUL-308", doc_date="2026-12-27",
                issuer_name="Haneul Eco Packaging Ltd.", recipient_name="SeoulCraft Living Co., Ltd.",
                line_items=[LineItem(sku="SKU-BX-10", description="Recycled Kraft Mailer Box (Medium)", quantity=200, unit_price="24.00", line_total="4800.00")],
                subtotal="4800.00", shipping="0.00", tax_rate_pct="10.0", tax_amount="480.00", total_amount="5280.00",
                raw_model_used=tag,
            )
        return ExtractedDocument(
            doc_type="packing_list", doc_number="PL-9105-KR", doc_date="2026-12-27",
            issuer_name="Haneul Logistics", recipient_name="SeoulCraft Living Co., Ltd.",
            line_items=[LineItem(sku="SKU-BX-10", description="Recycled Kraft Mailer Box (Medium)", quantity=200)],
            raw_model_used=tag,
        )

    # Default: case_overbilling_fx
    if doc_type == "purchase_order":
        return ExtractedDocument(
            doc_type="purchase_order", doc_number="PO-2026-8841", doc_date="2026-12-18",
            issuer_name="SeoulCraft Living Co., Ltd.", recipient_name="Shenzhen Apex Smart Home Ltd.",
            line_items=[
                LineItem(sku="SKU-AP-201", description="Smart Air Purifier Pro (KR 220V)", quantity=120, unit_price="85.00", line_total="10200.00"),
                LineItem(sku="SKU-FL-09", description="HEPA-13 Replacement Filter Pack", quantity=300, unit_price="12.00", line_total="3600.00"),
            ],
            subtotal="13800.00", shipping="650.00", tax_rate_pct="10.0", tax_amount="1445.00", total_amount="15895.00",
            raw_model_used=tag,
        )
    if doc_type == "invoice":
        return ExtractedDocument(
            doc_type="invoice", doc_number="INV-APEX-9921", doc_date="2026-12-26",
            issuer_name="Shenzhen Apex Smart Home Ltd.", recipient_name="SeoulCraft Living Co., Ltd.",
            line_items=[
                LineItem(sku="SKU-AP-201", description="Smart Air Purifier Pro (KR 220V)", quantity=120, unit_price="95.20", line_total="11424.00"),
                LineItem(sku="SKU-FL-09", description="HEPA-13 Replacement Filter Pack", quantity=300, unit_price="12.00", line_total="3600.00"),
            ],
            subtotal="15024.00", shipping="650.00", tax_rate_pct="15.0", tax_amount="2351.10", total_amount="18025.10",
            vendor_fx_rate_krw="1495",
            raw_model_used=tag,
        )
    return ExtractedDocument(
        doc_type="packing_list", doc_number="PL-8841-KR", doc_date="2026-12-27",
        issuer_name="Incheon Bonded Warehouse #4", recipient_name="SeoulCraft Living Co., Ltd.",
        line_items=[
            LineItem(sku="SKU-AP-201", description="Smart Air Purifier Pro (KR 220V)", quantity=112),
            LineItem(sku="SKU-FL-09", description="HEPA-13 Replacement Filter Pack", quantity=300),
        ],
        handwritten_notes=["WAREHOUSE NOTE: Short 8 pcs SKU-AP-201! Carton #14 water damaged - DO NOT PAY FULL"],
        raw_model_used=tag,
    )
