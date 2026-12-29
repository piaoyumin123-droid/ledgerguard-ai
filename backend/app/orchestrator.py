"""End-to-end 3-way AP matching orchestrator with SSE trace streaming & self-healing."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from .composio_client import build_proposed_actions
from .config import settings
from .nebius_client import NebiusDocumentAgent
from .schemas import AuditReport, AuditTraceEvent
from .tavily_client import verify_commercial_facts
from .verifier import run_three_way_match, verify_document_arithmetic

# In-memory store for active session audit reports (enables human approval step)
AUDIT_STORE: dict[str, AuditReport] = {}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S.%f")[:-3] + " UTC"


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def run_audit_stream(
    *,
    case_id: str,
    po_file: Path | bytes,
    po_name: str,
    inv_file: Path | bytes,
    inv_name: str,
    pl_file: Path | bytes,
    pl_name: str,
    document_urls: dict[str, str],
) -> AsyncIterator[str]:
    """Stream step-by-step agent reasoning, arithmetic self-healing, Tavily grounding, and final report."""
    audit_id = f"AUD-{uuid.uuid4().hex[:8].upper()}"
    agent = NebiusDocumentAgent()
    trace: list[AuditTraceEvent] = []

    def emit(step: str, status: str, title: str, detail: str, tool: str = "") -> str:
        ev = AuditTraceEvent(
            step=step, status=status, title=title, detail=detail, model_or_tool=tool, timestamp=_now()
        )
        trace.append(ev)
        return _sse("trace", ev.model_dump())

    # Step 1: Fast classification via Nemotron-3_5-Lightning
    yield emit(
        "1_classify",
        "running",
        "Routing & Classifying 3 Trade Documents",
        f"Inspecting {po_name}, {inv_name}, and {pl_name} via Nebius Token Factory fast router.",
        settings.nebius_fast_model,
    )
    po_type, route_tag = await agent.classify_document(po_name, "purchase_order")
    inv_type, _ = await agent.classify_document(inv_name, "invoice")
    pl_type, _ = await agent.classify_document(pl_name, "packing_list")
    if not settings.nebius_live:
        await asyncio.sleep(0.25)
    yield emit(
        "1_classify",
        "passed",
        "Documents Routed (PO / Invoice / Packing List)",
        f"Classified slots: {po_type}, {inv_type}, {pl_type}.",
        route_tag,
    )

    # Step 2: Multimodal visual parsing via nvidia/Nemotron-3.5-Super-VL
    yield emit(
        "2_extract_vl",
        "running",
        "Visual Document Extraction (Nemotron-3.5-Super-VL)",
        "Direct Nebius Token Factory VL inference extracting line items, tax rates, stamps & handwritten notes.",
        settings.nebius_vl_model,
    )
    po_doc, inv_doc, pl_doc = await asyncio.gather(
        agent.extract_document_vl(file_input=po_file, filename=po_name, doc_type="purchase_order", case_id=case_id),
        agent.extract_document_vl(file_input=inv_file, filename=inv_name, doc_type="invoice", case_id=case_id),
        agent.extract_document_vl(file_input=pl_file, filename=pl_name, doc_type="packing_list", case_id=case_id),
    )
    if not settings.nebius_live:
        await asyncio.sleep(0.35)
    yield emit(
        "2_extract_vl",
        "passed",
        "Visual Extraction Complete",
        f"Parsed {po_doc.doc_number} ({len(po_doc.line_items)} SKUs), {inv_doc.doc_number} (${inv_doc.total_amount}), and {pl_doc.doc_number}.",
        inv_doc.raw_model_used,
    )

    # Step 3: Deterministic Decimal Arithmetic Verification + Self-Healing Loop
    yield emit(
        "3_verify_math",
        "running",
        "Deterministic Decimal Arithmetic Audit",
        "Verifying qty × unit_price == line_total and subtotal + shipping + tax == grand_total in Python Decimal.",
        "python:Decimal",
    )
    inv_issues = verify_document_arithmetic(inv_doc)
    self_healed = False
    self_heal_summary = ""
    if inv_issues:
        issue_msg = "; ".join(i.message for i in inv_issues)
        yield emit(
            "3_verify_math",
            "warning",
            "Arithmetic Mismatch Detected — Triggering Self-Healing VL Re-Read",
            f"Pass 1 failed deterministic check: {issue_msg}. Cropping lower totals/handwritten region for targeted pass 2.",
            "Self-Healing Loop",
        )
        if not settings.nebius_live:
            await asyncio.sleep(0.4)
        inv_doc = await agent.self_heal_extract_vl(
            file_input=inv_file,
            filename=inv_name,
            doc_type="invoice",
            issues=inv_issues,
            case_id=case_id,
        )
        post_issues = verify_document_arithmetic(inv_doc)
        self_healed = True
        if not post_issues:
            self_heal_summary = (
                f"Pass 1 detected arithmetic conflict ({issue_msg}). Cropped handwritten amendment region and "
                f"re-queried {settings.nebius_vl_model}; Pass 2 reconciled all line totals to ${inv_doc.total_amount} with zero error."
            )
            yield emit(
                "3_verify_math",
                "healed",
                "Self-Healing Succeeded (Zero Arithmetic Error)",
                self_heal_summary,
                inv_doc.raw_model_used,
            )
        else:
            self_heal_summary = f"Self-healing pass 2 still flagged: {post_issues[0].message}"
            yield emit("3_verify_math", "warning", "Residual Arithmetic Warning", self_heal_summary, inv_doc.raw_model_used)
    else:
        yield emit(
            "3_verify_math",
            "passed",
            "Deterministic Arithmetic Verified",
            f"All line items, subtotal (${inv_doc.subtotal}), tax (${inv_doc.tax_amount}), and total (${inv_doc.total_amount}) balance exactly.",
            "python:Decimal",
        )

    # Step 4: Tavily real-time commercial grounding
    yield emit(
        "4_tavily",
        "running",
        "Live Commercial Fact Grounding (Tavily)",
        f"Checking statutory South Korea import VAT, USD/KRW spot rate, and vendor risk for {inv_doc.issuer_name}.",
        "Tavily Search API",
    )
    evidence, market_fx, statutory_vat = await verify_commercial_facts(
        vendor_name=inv_doc.issuer_name,
        invoice_date=inv_doc.doc_date,
        check_fx=bool(inv_doc.vendor_fx_rate_krw),
    )
    if not settings.tavily_live:
        await asyncio.sleep(0.25)
    yield emit(
        "4_tavily",
        "passed",
        f"Grounded {len(evidence)} External Commercial Facts",
        f"Verified statutory KR VAT = {statutory_vat}%, market USD/KRW ≈ {market_fx:,.0f} KRW.",
        f"{'live' if settings.tavily_live else 'sandbox'}:Tavily",
    )

    # Step 5: 3-Way Cross-Document Reconciliation
    discrepancies, risk_level, decision, payable_usd, at_risk_usd = run_three_way_match(
        po_doc, inv_doc, pl_doc, market_fx_krw=market_fx, statutory_vat_pct=statutory_vat
    )
    yield emit(
        "5_reconcile",
        "warning" if discrepancies else "passed",
        f"3-Way Match Verdict: {risk_level} ({len(discrepancies)} issues)",
        f"Billed ${inv_doc.total_amount} vs. Verified Payable ${payable_usd} (At Risk: ${at_risk_usd}).",
        "LedgerGuard Engine",
    )

    # Step 6: Build Human-in-the-Loop Composio action previews
    report = AuditReport(
        audit_id=audit_id,
        case_id=case_id,
        created_at=datetime.now(timezone.utc).isoformat(),
        risk_level=risk_level,
        decision_recommendation=decision,
        po=po_doc,
        invoice=inv_doc,
        packing_list=pl_doc,
        self_healing_triggered=self_healed,
        self_healing_summary=self_heal_summary,
        discrepancies=discrepancies,
        tavily_evidence=evidence,
        invoice_billed_usd=inv_doc.total_amount,
        recommended_payable_usd=payable_usd,
        total_amount_at_risk_usd=at_risk_usd,
        trace=trace,
        document_urls=document_urls,
        execution_modes={
            "nebius": "live" if settings.nebius_live else "sandbox",
            "tavily": "live" if settings.tavily_live else "sandbox",
            "composio": "live" if settings.composio_live else "sandbox",
        },
    )
    report.proposed_actions = build_proposed_actions(report)
    AUDIT_STORE[audit_id] = report

    yield emit(
        "6_hitl_ready",
        "passed",
        "Human-in-the-Loop Action Previews Ready",
        f"Prepared {len(report.proposed_actions)} Composio RPA actions awaiting your explicit approval.",
        f"{'live' if settings.composio_live else 'sandbox'}:Composio",
    )
    yield _sse("report", report.model_dump())
