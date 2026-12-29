"""Pydantic v2 domain models for LedgerGuard 3-way matching and RPA execution."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class LineItem(BaseModel):
    sku: str
    description: str = ""
    quantity: int = Field(ge=0)
    unit_price: str = "0.00"  # Exact decimal string for deterministic math
    line_total: str = "0.00"


class ExtractedDocument(BaseModel):
    doc_type: Literal["purchase_order", "invoice", "packing_list"]
    doc_number: str
    doc_date: str = ""
    issuer_name: str = ""
    recipient_name: str = ""
    currency: str = "USD"
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: str = "0.00"
    shipping: str = "0.00"
    tax_rate_pct: str = "0.0"
    tax_amount: str = "0.00"
    total_amount: str = "0.00"
    vendor_fx_rate_krw: str | None = None
    handwritten_notes: list[str] = Field(default_factory=list)
    raw_model_used: str = ""
    confidence: float = 0.95


class ArithmeticIssue(BaseModel):
    field: str
    expected: str
    found: str
    message: str


class DiscrepancyItem(BaseModel):
    code: str
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "INFO"]
    category: Literal["PRICE", "QUANTITY", "TAX", "FX_RATE", "ARITHMETIC"]
    title: str
    detail: str
    financial_impact_usd: str = "0.00"


class TavilyEvidence(BaseModel):
    topic: str
    query: str
    finding: str
    source_title: str
    source_url: str
    mode: Literal["live", "sandbox"] = "sandbox"


class ProposedAction(BaseModel):
    action_id: str
    tool: Literal["GOOGLE_SHEETS", "GMAIL", "SLACK"]
    title: str
    summary: str
    payload_preview: dict


class AuditTraceEvent(BaseModel):
    step: str
    status: Literal["running", "passed", "warning", "healed", "failed"]
    title: str
    detail: str
    model_or_tool: str = ""
    timestamp: str


class AuditReport(BaseModel):
    audit_id: str
    case_id: str
    created_at: str
    risk_level: Literal["HIGH_RISK", "MEDIUM_RISK", "CLEAN"]
    decision_recommendation: Literal["HOLD_AND_DISPUTE", "MANUAL_REVIEW", "APPROVE_PAYMENT"]
    po: ExtractedDocument
    invoice: ExtractedDocument
    packing_list: ExtractedDocument
    self_healing_triggered: bool = False
    self_healing_summary: str = ""
    discrepancies: list[DiscrepancyItem] = Field(default_factory=list)
    tavily_evidence: list[TavilyEvidence] = Field(default_factory=list)
    invoice_billed_usd: str = "0.00"
    recommended_payable_usd: str = "0.00"
    total_amount_at_risk_usd: str = "0.00"
    proposed_actions: list[ProposedAction] = Field(default_factory=list)
    trace: list[AuditTraceEvent] = Field(default_factory=list)
    document_urls: dict[str, str] = Field(default_factory=dict)
    execution_modes: dict[str, str] = Field(default_factory=dict)


class ApprovalRequest(BaseModel):
    approved_action_ids: list[str]
    reviewer_note: str = ""


class ActionExecutionOutcome(BaseModel):
    action_id: str
    tool: str
    status: Literal["executed_live", "executed_sandbox", "failed"]
    message: str
    reference: str = ""


class ApprovalResponse(BaseModel):
    audit_id: str
    approved_at: str
    outcomes: list[ActionExecutionOutcome]
