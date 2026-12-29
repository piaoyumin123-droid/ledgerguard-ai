"""Automated tests for LedgerGuard deterministic verifier, self-healing loop, and API endpoints."""

from __future__ import annotations

import json
from fastapi.testclient import TestClient

from app.main import app
from app.nebius_client import _sandbox_extract
from app.verifier import run_three_way_match, verify_document_arithmetic

client = TestClient(app)


def test_health_and_samples() -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["models"]["vl"] == "nvidia/Nemotron-3.5-Super-VL"
    assert body["nebius_base_url"] == "https://api.tokenfactory.nebius.com/v1/"

    s = client.get("/api/samples")
    assert s.status_code == 200
    assert len(s.json()["cases"]) == 3


def test_case1_overbilling_and_fx() -> None:
    po = _sandbox_extract("case_overbilling_fx", "purchase_order", healed=False)
    inv = _sandbox_extract("case_overbilling_fx", "invoice", healed=False)
    pl = _sandbox_extract("case_overbilling_fx", "packing_list", healed=False)

    assert verify_document_arithmetic(inv) == []
    discrepancies, risk, decision, payable, at_risk = run_three_way_match(po, inv, pl)
    codes = {d.code for d in discrepancies}
    assert {"PRICE_OVERBILL", "QTY_SHORTAGE", "TAX_RATE_ERROR", "FX_MARKUP"} <= codes
    assert risk == "HIGH_RISK"
    assert decision == "HOLD_AND_DISPUTE"
    assert payable == "15147.00"
    assert at_risk == "2878.10"


def test_case2_self_healing_arithmetic_detection() -> None:
    inv_pass1 = _sandbox_extract("case_self_healing", "invoice", healed=False)
    issues = verify_document_arithmetic(inv_pass1)
    assert len(issues) >= 1  # Subtotal mismatch ($5000 vs $4680) triggers self-healing

    inv_pass2 = _sandbox_extract("case_self_healing", "invoice", healed=True)
    assert verify_document_arithmetic(inv_pass2) == []


def test_sse_stream_and_human_approval_flow() -> None:
    with client.stream("POST", "/api/audit/sample/case_self_healing/stream") as resp:
        assert resp.status_code == 200
        raw_text = "".join(resp.iter_text())

    assert "event: trace" in raw_text
    assert "event: report" in raw_text
    report_chunk = raw_text.split("event: report\ndata: ", 1)[1].split("\n\n", 1)[0]
    report = json.loads(report_chunk)

    assert report["self_healing_triggered"] is True
    assert report["risk_level"] == "CLEAN"
    audit_id = report["audit_id"]
    action_ids = [a["action_id"] for a in report["proposed_actions"]]
    assert len(action_ids) >= 1

    approve_resp = client.post(
        f"/api/audit/{audit_id}/approve",
        json={"approved_action_ids": action_ids, "reviewer_note": "Verified in pytest"},
    )
    assert approve_resp.status_code == 200
    outcomes = approve_resp.json()["outcomes"]
    assert len(outcomes) == len(action_ids)
    assert all(o["status"] in ("executed_sandbox", "executed_live") for o in outcomes)
