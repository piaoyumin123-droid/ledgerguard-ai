# LedgerGuard AI — Multimodal 3-Way AP Reconciliation & RPA Agent

> Built for the **Nebius AI Builder Hackathon (2026–2027)**  
> **Stack**: Direct **Nebius Token Factory** (`nvidia/Nemotron-3.5-Super-VL` + `nvidia/Nemotron-3_5-Lightning`) · **Tavily** Real-Time Commercial Grounding · **Composio** Human-in-the-Loop RPA (Google Sheets, Gmail, Slack) · FastAPI + Next.js 15

---

## Why LedgerGuard?

Cross-border SMEs lose thousands of dollars every month during manual **3-Way Accounts Payable (AP) Matching** (comparing Purchase Orders, Vendor Invoices, and Warehouse Packing Lists). Scanned PDFs, handwritten warehouse notes, unapproved unit-price markups, wrong import VAT rates, and hidden FX spreads slip past human reviewers.

**LedgerGuard goes beyond generating suggestions**:
1. **Dual-Model Nebius Token Factory Direct Pipeline** (zero third-party routers — direct `https://api.tokenfactory.nebius.com/v1/`):
   - `nvidia/Nemotron-3_5-Lightning` routes and classifies incoming trade documents with minimal latency.
   - `nvidia/Nemotron-3.5-Super-VL` parses visual tables, stamps, and handwritten warehouse/rebate annotations directly from images/PDFs.
2. **Deterministic Python `Decimal` Verification & Self-Healing Loop**:
   - Never trusts an LLM with raw financial math. Every extracted line item, subtotal, shipping fee, tax amount, and grand total is verified with exact `Decimal` arithmetic.
   - When an arithmetic conflict occurs (e.g., a printed line price superseded by a handwritten rebate stamp), LedgerGuard automatically crops the lower totals/annotation region and triggers a targeted **Pass 2 `Nemotron-3.5-Super-VL` self-healing re-read**.
3. **Real-Time Commercial Fact Grounding (Tavily)**:
   - Queries Tavily Search API at runtime for statutory South Korea import VAT (10%), live USD/KRW interbank spot rates, and vendor compliance signals — attaching clickable evidence cards to every audit.
4. **Human-in-the-Loop Business RPA (Composio)**:
   - Drafts exact **Google Sheets** ledger rows, itemized **Gmail** vendor dispute/credit-note emails, and **Slack** finance channel alerts. External write actions execute **only** after explicit human approval in the UI.

---

## Architecture

```mermaid
flowchart LR
    UI["Next.js 15 Audit & HITL Console"] -->|"SSE Stream"| API["FastAPI Orchestrator"]
    API -->|"Direct Token Factory API"| FAST["nvidia/Nemotron-3_5-Lightning<br/>(Fast Routing)"]
    API -->|"Direct Token Factory API"| VL["nvidia/Nemotron-3.5-Super-VL<br/>(Visual Extraction)"]
    VL --> MATH["Python Decimal Verifier"]
    MATH -->|"Mismatch -> Crop & Retry"| VL
    MATH --> TAV["Tavily Search API<br/>(Live FX, VAT & Risk)"]
    TAV --> UI
    UI -->|"Human Approve & Execute"| COMP["Composio RPA<br/>(Sheets / Gmail / Slack)"]
```

---

## Quickstart (Local)

### 1. Configure Environment Variables

```bash
cp .env.example .env
# Add NEBIUS_API_KEY, TAVILY_API_KEY, COMPOSIO_API_KEY (or leave blank to test deterministic Sandbox Mode)
```

### 2. Run Backend (FastAPI + Python 3.12)

```bash
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Run automated tests:

```bash
cd backend && PYTHONPATH=. .venv/bin/pytest -v
```

### 3. Run Frontend (Next.js 15)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` and click **Run 3-Way Audit** on any of the 3 built-in benchmark cases (or upload your own PO, Invoice, and Packing List).

---

## License

Released under the **MIT License** — see [`LICENSE`](./LICENSE).
