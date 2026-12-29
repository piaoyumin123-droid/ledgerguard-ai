"""Composio Human-in-the-Loop RPA executor (Google Sheets, Gmail, Slack).

All write actions are previewed first and only executed after explicit human approval.
When COMPOSIO_API_KEY is configured, calls Composio v2 action execution endpoints;
otherwise persists verifiable entries to a local sandbox ledger so judges can test
end-to-end without binding personal credentials.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
import httpx
from .config import DATA_DIR, settings
from .schemas import ActionExecutionOutcome, AuditReport, ProposedAction

COMPOSIO_API_BASE = "https://backend.composio.dev/api/v2/actions"
SANDBOX_LEDGER_PATH = DATA_DIR / "sandbox_ledger.json"


def build_proposed_actions(report: AuditReport) -> list[ProposedAction]:
    """Generate human-reviewable RPA action previews for the audit report."""
    actions: list[ProposedAction] = [
        ProposedAction(
            action_id="act_sheets_ledger",
            tool="GOOGLE_SHEETS",
            title="Append Verified Record to AP Audit Ledger (Google Sheets)",
            summary=f"Log {report.invoice.doc_number} ({report.risk_level}) with billed ${report.invoice_billed_usd} vs. payable ${report.recommended_payable_usd}.",
            payload_preview={
                "spreadsheet_id": settings.composio_spreadsheet_id or "SANDBOX_AP_LEDGER_2027",
                "sheet_range": "AP_Audit_Log!A:I",
                "row": [
                    report.created_at[:10],
                    report.audit_id,
                    report.po.doc_number,
                    report.invoice.doc_number,
                    report.invoice.issuer_name,
                    f"${report.invoice_billed_usd}",
                    f"${report.recommended_payable_usd}",
                    f"${report.total_amount_at_risk_usd}",
                    report.decision_recommendation,
                ],
            },
        )
    ]

    if report.discrepancies:
        bullet_lines = "\n".join(
            f"  - [{d.severity}] {d.title}: {d.detail} (Impact: ${d.financial_impact_usd})"
            for d in report.discrepancies
        )
        actions.append(
            ProposedAction(
                action_id="act_gmail_dispute",
                tool="GMAIL",
                title="Send Itemized Discrepancy & Credit Note Request (Gmail)",
                summary=f"Email {report.invoice.issuer_name} requesting credit note & revised invoice for ${report.recommended_payable_usd}.",
                payload_preview={
                    "recipient_email": settings.composio_dispute_to_email or "billing@vendor-sandbox.example",
                    "subject": f"[Payment Hold & Credit Note Request] {report.invoice.doc_number} / Ref {report.po.doc_number}",
                    "body": (
                        f"Dear {report.invoice.issuer_name} Billing Team,\n\n"
                        f"Our automated 3-way AP audit (LedgerGuard ID: {report.audit_id}) flagged discrepancies between "
                        f"PO {report.po.doc_number}, Invoice {report.invoice.doc_number}, and Warehouse Slip {report.packing_list.doc_number}:\n\n"
                        f"{bullet_lines}\n\n"
                        f"Verified Payable Amount: ${report.recommended_payable_usd} USD (vs. invoiced ${report.invoice_billed_usd} USD).\n"
                        f"Please issue a revised invoice or credit note of ${report.total_amount_at_risk_usd} USD so we can release payment immediately.\n\n"
                        f"Best regards,\nAccounts Payable — SeoulCraft Living Co., Ltd."
                    ),
                },
            )
        )
        actions.append(
            ProposedAction(
                action_id="act_slack_alert",
                tool="SLACK",
                title="Post High-Risk AP Alert to Finance Channel (Slack)",
                summary=f"Alert #{settings.composio_slack_channel} about ${report.total_amount_at_risk_usd} blocked overbilling/shortage.",
                payload_preview={
                    "channel": settings.composio_slack_channel,
                    "text": (
                        f":rotating_light: *LedgerGuard AP Hold* | `{report.invoice.doc_number}` ({report.invoice.issuer_name})\n"
                        f"• Billed: `${report.invoice_billed_usd}` | Verified Payable: `${report.recommended_payable_usd}` | *Saved: `${report.total_amount_at_risk_usd}`*\n"
                        f"• Issues: {len(report.discrepancies)} flagged | Status: Dispute Sent & Payment Held"
                    ),
                },
            )
        )
    return actions


async def _execute_composio_live(action_name: str, input_payload: dict) -> dict:
    """Execute a Composio v2 action directly via REST API."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            f"{COMPOSIO_API_BASE}/{action_name}/execute",
            headers={"X-API-Key": settings.composio_api_key, "Content-Type": "application/json"},
            json={"entityId": settings.composio_entity_id, "input": input_payload},
        )
        resp.raise_for_status()
        return resp.json()


def _append_sandbox_record(record: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing: list[dict] = []
    if SANDBOX_LEDGER_PATH.exists():
        try:
            existing = json.loads(SANDBOX_LEDGER_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = []
    existing.insert(0, record)
    SANDBOX_LEDGER_PATH.write_text(json.dumps(existing[:50], indent=2), encoding="utf-8")


def read_sandbox_ledger() -> list[dict]:
    if not SANDBOX_LEDGER_PATH.exists():
        return []
    try:
        return json.loads(SANDBOX_LEDGER_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


async def execute_approved_actions(
    report: AuditReport,
    approved_ids: list[str],
    reviewer_note: str = "",
) -> list[ActionExecutionOutcome]:
    """Execute only the human-approved actions via Composio Live or Sandbox Ledger."""
    outcomes: list[ActionExecutionOutcome] = []
    action_map = {a.action_id: a for a in report.proposed_actions}
    ts = datetime.now(timezone.utc).isoformat()

    tool_to_composio_action = {
        "GOOGLE_SHEETS": "GOOGLESHEETS_BATCH_UPDATE",
        "GMAIL": "GMAIL_SEND_EMAIL",
        "SLACK": "SLACK_SENDS_A_MESSAGE_TO_A_SLACK_CHANNEL",
    }

    for aid in approved_ids:
        action = action_map.get(aid)
        if not action:
            continue

        if settings.composio_live:
            try:
                res = await _execute_composio_live(tool_to_composio_action[action.tool], action.payload_preview)
                outcomes.append(
                    ActionExecutionOutcome(
                        action_id=aid,
                        tool=action.tool,
                        status="executed_live",
                        message=f"Executed {action.tool} via Composio Live API.",
                        reference=str(res.get("execution_id") or res.get("data", {}).get("id") or "composio-ok"),
                    )
                )
                continue
            except Exception as exc:
                outcomes.append(
                    ActionExecutionOutcome(
                        action_id=aid,
                        tool=action.tool,
                        status="failed",
                        message=f"Composio live execution failed: {exc}",
                    )
                )
                continue

        # Sandbox persistence so judges see concrete side effects
        ref_id = f"SBX-{action.tool[:3]}-{report.audit_id[-6:]}"
        _append_sandbox_record(
            {
                "timestamp": ts,
                "reference": ref_id,
                "audit_id": report.audit_id,
                "tool": action.tool,
                "invoice": report.invoice.doc_number,
                "vendor": report.invoice.issuer_name,
                "billed_usd": report.invoice_billed_usd,
                "payable_usd": report.recommended_payable_usd,
                "saved_usd": report.total_amount_at_risk_usd,
                "reviewer_note": reviewer_note,
                "payload": action.payload_preview,
            }
        )
        outcomes.append(
            ActionExecutionOutcome(
                action_id=aid,
                tool=action.tool,
                status="executed_sandbox",
                message=f"Recorded {action.tool} execution in persistent Sandbox Ledger (configure COMPOSIO_API_KEY for live dispatch).",
                reference=ref_id,
            )
        )

    return outcomes
