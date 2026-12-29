"""FastAPI entrypoint for LedgerGuard AP 3-Way Matching & RPA Agent."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from .composio_client import execute_approved_actions, read_sandbox_ledger
from .config import SAMPLES_DIR, settings
from .orchestrator import AUDIT_STORE, run_audit_stream
from .schemas import ApprovalRequest, ApprovalResponse

app = FastAPI(
    title="LedgerGuard API",
    version="1.0.0",
    description="Multimodal 3-Way AP Reconciliation & RPA Agent powered by Nebius Token Factory (NVIDIA Nemotron-3.5-Super-VL), Tavily, and Composio.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if SAMPLES_DIR.exists():
    app.mount("/samples", StaticFiles(directory=str(SAMPLES_DIR)), name="samples")


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "service": "LedgerGuard",
        "nebius_base_url": settings.nebius_base_url,
        "models": {
            "vl": settings.nebius_vl_model,
            "fast": settings.nebius_fast_model,
        },
        "modes": {
            "nebius": "live" if settings.nebius_live else "sandbox",
            "tavily": "live" if settings.tavily_live else "sandbox",
            "composio": "live" if settings.composio_live else "sandbox",
        },
    }


@app.get("/api/samples")
async def list_samples() -> dict:
    manifest_path = SAMPLES_DIR / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="Sample manifest not generated yet.")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


@app.post("/api/audit/sample/{case_id}/stream")
async def audit_sample_stream(case_id: str) -> StreamingResponse:
    manifest_path = SAMPLES_DIR / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="Sample manifest missing.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    case = next((c for c in manifest["cases"] if c["id"] == case_id), None)
    if not case:
        raise HTTPException(status_code=404, detail=f"Unknown sample case: {case_id}")

    docs = case["documents"]
    po_path = SAMPLES_DIR / docs["po"]
    inv_path = SAMPLES_DIR / docs["invoice"]
    pl_path = SAMPLES_DIR / docs["packing_list"]
    urls = {k: f"/samples/{v}" for k, v in docs.items()}

    return StreamingResponse(
        run_audit_stream(
            case_id=case_id,
            po_file=po_path,
            po_name=po_path.name,
            inv_file=inv_path,
            inv_name=inv_path.name,
            pl_file=pl_path,
            pl_name=pl_path.name,
            document_urls=urls,
        ),
        media_type="text/event-stream",
    )


@app.post("/api/audit/upload/stream")
async def audit_upload_stream(
    po: UploadFile = File(...),
    invoice: UploadFile = File(...),
    packing_list: UploadFile = File(...),
) -> StreamingResponse:
    po_bytes = await po.read()
    inv_bytes = await invoice.read()
    pl_bytes = await packing_list.read()

    return StreamingResponse(
        run_audit_stream(
            case_id="custom_upload",
            po_file=po_bytes,
            po_name=po.filename or "po.png",
            inv_file=inv_bytes,
            inv_name=invoice.filename or "invoice.png",
            pl_file=pl_bytes,
            pl_name=packing_list.filename or "packing_list.png",
            document_urls={},
        ),
        media_type="text/event-stream",
    )


@app.post("/api/audit/{audit_id}/approve", response_model=ApprovalResponse)
async def approve_actions(audit_id: str, req: ApprovalRequest) -> ApprovalResponse:
    report = AUDIT_STORE.get(audit_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Audit {audit_id} not found.")
    outcomes = await execute_approved_actions(report, req.approved_action_ids, req.reviewer_note)
    return ApprovalResponse(
        audit_id=audit_id,
        approved_at=datetime.now(timezone.utc).isoformat(),
        outcomes=outcomes,
    )


@app.get("/api/ledger")
async def get_ledger() -> dict:
    return {"entries": read_sandbox_ledger()}
