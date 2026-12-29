"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  FileCheck2,
  FileSpreadsheet,
  Mail,
  MessageSquare,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from "lucide-react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

interface HealthInfo {
  status: string;
  nebius_base_url: string;
  models: { vl: string; fast: string };
  modes: { nebius: string; tavily: string; composio: string };
}

interface SampleCase {
  id: string;
  title: string;
  badge: string;
  summary: string;
  documents: { po: string; invoice: string; packing_list: string };
}

interface TraceEvent {
  step: string;
  status: "running" | "passed" | "warning" | "healed" | "failed";
  title: string;
  detail: string;
  model_or_tool: string;
  timestamp: string;
}

interface Discrepancy {
  code: string;
  severity: string;
  category: string;
  title: string;
  detail: string;
  financial_impact_usd: string;
}

interface TavilyEvidence {
  topic: string;
  query: string;
  finding: string;
  source_title: string;
  source_url: string;
  mode: string;
}

interface ProposedAction {
  action_id: string;
  tool: "GOOGLE_SHEETS" | "GMAIL" | "SLACK";
  title: string;
  summary: string;
  payload_preview: Record<string, unknown>;
}

interface AuditReport {
  audit_id: string;
  case_id: string;
  risk_level: "HIGH_RISK" | "MEDIUM_RISK" | "CLEAN";
  decision_recommendation: string;
  self_healing_triggered: boolean;
  self_healing_summary: string;
  discrepancies: Discrepancy[];
  tavily_evidence: TavilyEvidence[];
  invoice_billed_usd: string;
  recommended_payable_usd: string;
  total_amount_at_risk_usd: string;
  proposed_actions: ProposedAction[];
  document_urls: Record<string, string>;
  execution_modes: Record<string, string>;
  po: { doc_number: string; total_amount: string };
  invoice: { doc_number: string; issuer_name: string; total_amount: string };
  packing_list: { doc_number: string; handwritten_notes: string[] };
}

interface ActionOutcome {
  action_id: string;
  tool: string;
  status: string;
  message: string;
  reference: string;
}

interface LedgerEntry {
  timestamp: string;
  reference: string;
  tool: string;
  invoice: string;
  vendor: string;
  billed_usd: string;
  payable_usd: string;
  saved_usd: string;
}

export default function LedgerGuardDashboard() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [samples, setSamples] = useState<SampleCase[]>([]);
  const [selectedCase, setSelectedCase] = useState<string>("case_overbilling_fx");
  const [modeTab, setModeTab] = useState<"samples" | "upload">("samples");

  const [poFile, setPoFile] = useState<File | null>(null);
  const [invFile, setInvFile] = useState<File | null>(null);
  const [plFile, setPlFile] = useState<File | null>(null);

  const [running, setRunning] = useState(false);
  const [traces, setTraces] = useState<TraceEvent[]>([]);
  const [report, setReport] = useState<AuditReport | null>(null);
  const [errorMsg, setErrorMsg] = useState<string>("");

  const [checkedActions, setCheckedActions] = useState<Record<string, boolean>>({});
  const [reviewerNote, setReviewerNote] = useState("");
  const [executing, setExecuting] = useState(false);
  const [outcomes, setOutcomes] = useState<ActionOutcome[]>([]);
  const [ledger, setLedger] = useState<LedgerEntry[]>([]);
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null);

  const loadLedger = async () => {
    try {
      const r = await fetch(`${API_BASE}/api/ledger`);
      if (r.ok) {
        const d = await r.json();
        setLedger(d.entries || []);
      }
    } catch {
      // ignore initial offline error
    }
  };

  useEffect(() => {
    fetch(`${API_BASE}/api/health`)
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setErrorMsg(`Backend unreachable at ${API_BASE}. Start FastAPI first.`));

    fetch(`${API_BASE}/api/samples`)
      .then((r) => r.json())
      .then((d) => setSamples(d.cases || []))
      .catch(() => {});

    loadLedger();
  }, []);

  const consumeSse = async (res: Response) => {
    if (!res.ok || !res.body) {
      throw new Error(`Audit request failed (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        let evType = "message";
        let dataStr = "";
        for (const line of frame.split("\n")) {
          if (line.startsWith("event:")) evType = line.slice(6).trim();
          if (line.startsWith("data:")) dataStr += line.slice(5).trim();
        }
        if (!dataStr) continue;
        const parsed = JSON.parse(dataStr);
        if (evType === "trace") {
          setTraces((prev) => [...prev, parsed]);
        } else if (evType === "report") {
          setReport(parsed);
          const defaults: Record<string, boolean> = {};
          (parsed.proposed_actions || []).forEach((a: ProposedAction) => {
            defaults[a.action_id] = true;
          });
          setCheckedActions(defaults);
        }
      }
    }
  };

  const runSampleAudit = async (caseId: string) => {
    setSelectedCase(caseId);
    setRunning(true);
    setTraces([]);
    setReport(null);
    setOutcomes([]);
    setErrorMsg("");
    try {
      const res = await fetch(`${API_BASE}/api/audit/sample/${caseId}/stream`, { method: "POST" });
      await consumeSse(res);
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Failed to run audit.");
    } finally {
      setRunning(false);
    }
  };

  const runCustomUpload = async () => {
    if (!poFile || !invFile || !plFile) {
      setErrorMsg("Please attach all 3 documents (PO, Invoice, Packing List).");
      return;
    }
    setRunning(true);
    setTraces([]);
    setReport(null);
    setOutcomes([]);
    setErrorMsg("");
    try {
      const fd = new FormData();
      fd.append("po", poFile);
      fd.append("invoice", invFile);
      fd.append("packing_list", plFile);
      const res = await fetch(`${API_BASE}/api/audit/upload/stream`, { method: "POST", body: fd });
      await consumeSse(res);
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Upload audit failed.");
    } finally {
      setRunning(false);
    }
  };

  const handleApprove = async () => {
    if (!report) return;
    const approvedIds = Object.entries(checkedActions)
      .filter(([, v]) => v)
      .map(([k]) => k);
    if (!approvedIds.length) return;

    setExecuting(true);
    try {
      const res = await fetch(`${API_BASE}/api/audit/${report.audit_id}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved_action_ids: approvedIds, reviewer_note: reviewerNote }),
      });
      if (!res.ok) throw new Error("Approval execution failed.");
      const data = await res.json();
      setOutcomes(data.outcomes || []);
      await loadLedger();
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Execution error.");
    } finally {
      setExecuting(false);
    }
  };

  const badgeMode = (m?: string) =>
    m === "live"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
      : "bg-amber-500/15 text-amber-300 border-amber-500/40";

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Top Bar */}
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-500/15 border border-teal-400/40">
              <ShieldCheck className="h-6 w-6 text-teal-400" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-white">
                LedgerGuard <span className="text-teal-400">AI</span>
              </h1>
              <p className="text-xs text-slate-400">
                Multimodal 3-Way AP Reconciliation · Direct Nebius Token Factory + Tavily + Composio
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className={`rounded-full border px-3 py-1 font-medium ${badgeMode(health?.modes.nebius)}`}>
              Nebius VL: {(health?.modes.nebius || "offline").toUpperCase()} · {health?.models.vl || "Nemotron-3.5-Super-VL"}
            </span>
            <span className={`rounded-full border px-3 py-1 font-medium ${badgeMode(health?.modes.tavily)}`}>
              Tavily: {(health?.modes.tavily || "offline").toUpperCase()}
            </span>
            <span className={`rounded-full border px-3 py-1 font-medium ${badgeMode(health?.modes.composio)}`}>
              Composio RPA: {(health?.modes.composio || "offline").toUpperCase()}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-7xl grid-cols-1 gap-6 px-6 py-6 lg:grid-cols-12">
        {/* Left Sidebar: Case Selector & Upload */}
        <section className="space-y-5 lg:col-span-4">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="mb-4 flex rounded-xl bg-slate-950 p-1 text-xs font-medium">
              <button
                onClick={() => setModeTab("samples")}
                className={`flex-1 rounded-lg py-2 transition ${
                  modeTab === "samples" ? "bg-teal-500 text-slate-950 font-semibold" : "text-slate-400 hover:text-white"
                }`}
              >
                Benchmark Cases
              </button>
              <button
                onClick={() => setModeTab("upload")}
                className={`flex-1 rounded-lg py-2 transition ${
                  modeTab === "upload" ? "bg-teal-500 text-slate-950 font-semibold" : "text-slate-400 hover:text-white"
                }`}
              >
                Custom Upload
              </button>
            </div>

            {modeTab === "samples" ? (
              <div className="space-y-3">
                {samples.map((c) => {
                  const active = selectedCase === c.id;
                  return (
                    <div
                      key={c.id}
                      onClick={() => setSelectedCase(c.id)}
                      className={`cursor-pointer rounded-xl border p-3.5 transition ${
                        active
                          ? "border-teal-400/70 bg-teal-500/10"
                          : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                      }`}
                    >
                      <div className="mb-1.5 flex items-center justify-between gap-2">
                        <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[10px] font-semibold tracking-wide text-teal-300">
                          {c.badge}
                        </span>
                      </div>
                      <h3 className="text-sm font-semibold text-white">{c.title}</h3>
                      <p className="mt-1 text-xs leading-relaxed text-slate-400">{c.summary}</p>
                      <button
                        disabled={running}
                        onClick={(e) => {
                          e.stopPropagation();
                          runSampleAudit(c.id);
                        }}
                        className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg bg-teal-500 px-3 py-2 text-xs font-semibold text-slate-950 transition hover:bg-teal-400 disabled:opacity-50"
                      >
                        {running && active ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                        {running && active ? "Auditing via Nebius VL..." : "Run 3-Way Audit"}
                      </button>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="space-y-3 text-xs">
                <p className="text-slate-400">
                  Upload any Purchase Order, Commercial Invoice, and Packing List (PNG, JPG, or PDF).
                </p>
                {[
                  { label: "1. Purchase Order (PO)", setter: setPoFile, file: poFile },
                  { label: "2. Vendor Invoice", setter: setInvFile, file: invFile },
                  { label: "3. Packing List / Receiving Slip", setter: setPlFile, file: plFile },
                ].map((slot) => (
                  <label
                    key={slot.label}
                    className="block cursor-pointer rounded-xl border border-dashed border-slate-700 bg-slate-950/60 p-3 hover:border-teal-400"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-slate-200">{slot.label}</span>
                      <Upload className="h-4 w-4 text-teal-400" />
                    </div>
                    <div className="mt-1 truncate text-[11px] text-slate-400">
                      {slot.file ? slot.file.name : "Click to choose PNG / JPG / PDF"}
                    </div>
                    <input
                      type="file"
                      accept=".png,.jpg,.jpeg,.pdf"
                      className="hidden"
                      onChange={(e) => slot.setter(e.target.files?.[0] || null)}
                    />
                  </label>
                ))}
                <button
                  disabled={running}
                  onClick={runCustomUpload}
                  className="flex w-full items-center justify-center gap-2 rounded-lg bg-teal-500 px-4 py-2.5 text-xs font-semibold text-slate-950 hover:bg-teal-400 disabled:opacity-50"
                >
                  {running ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  Run Custom 3-Way Audit
                </button>
              </div>
            )}
          </div>

          {/* Live SSE Agent Execution Stream */}
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                <Sparkles className="h-4 w-4 text-teal-400" />
                Live Agent Execution Trace
              </h2>
              <span className="text-[11px] text-slate-400">{traces.length} events</span>
            </div>
            {traces.length === 0 ? (
              <p className="rounded-xl border border-slate-800/80 bg-slate-950/60 p-4 text-xs text-slate-500">
                Select a benchmark case and click <strong className="text-slate-300">Run 3-Way Audit</strong> to watch
                Nemotron-3_5-Lightning routing, Nemotron-3.5-Super-VL parsing, deterministic Decimal self-healing, and
                Tavily grounding stream live.
              </p>
            ) : (
              <ol className="space-y-2.5">
                {traces.map((t, idx) => {
                  const tone =
                    t.status === "healed"
                      ? "border-teal-400/60 bg-teal-500/10"
                      : t.status === "warning"
                      ? "border-amber-500/50 bg-amber-500/10"
                      : t.status === "passed"
                      ? "border-slate-800 bg-slate-950/70"
                      : "border-sky-500/40 bg-sky-500/5";
                  return (
                    <li key={idx} className={`rounded-xl border p-3 text-xs ${tone}`}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-100">{t.title}</span>
                        <span className="text-[10px] font-mono text-slate-400">{t.timestamp}</span>
                      </div>
                      <p className="mt-1 text-[11px] leading-relaxed text-slate-300">{t.detail}</p>
                      {t.model_or_tool && (
                        <span className="mt-1.5 inline-block rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-teal-300">
                          {t.model_or_tool}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ol>
            )}
          </div>
        </section>

        {/* Right Main Panel: Financial Verdict, Docs, Tavily & HITL Approval */}
        <section className="space-y-6 lg:col-span-8">
          {errorMsg && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
              {errorMsg}
            </div>
          )}

          {!report ? (
            <div className="flex min-h-[420px] flex-col items-center justify-center rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center">
              <FileCheck2 className="h-12 w-12 text-teal-400/70" />
              <h2 className="mt-4 text-lg font-semibold text-white">Ready for 3-Way AP Audit</h2>
              <p className="mt-2 max-w-md text-xs leading-relaxed text-slate-400">
                LedgerGuard combines <strong className="text-slate-200">NVIDIA Nemotron-3.5-Super-VL</strong> on Nebius
                Token Factory, deterministic Python Decimal verification with self-healing retries, live{" "}
                <strong className="text-slate-200">Tavily</strong> commercial grounding, and{" "}
                <strong className="text-slate-200">Composio</strong> human-approved RPA execution.
              </p>
            </div>
          ) : (
            <>
              {/* Top Verdict KPI Banner */}
              <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    {report.risk_level === "CLEAN" ? (
                      <CheckCircle2 className="h-7 w-7 text-emerald-400" />
                    ) : (
                      <ShieldAlert className="h-7 w-7 text-rose-400" />
                    )}
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-base font-bold text-white">{report.invoice.doc_number}</span>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                            report.risk_level === "CLEAN"
                              ? "bg-emerald-500/20 text-emerald-300"
                              : "bg-rose-500/20 text-rose-300"
                          }`}
                        >
                          {report.risk_level} · {report.decision_recommendation}
                        </span>
                      </div>
                      <p className="text-xs text-slate-400">
                        Vendor: {report.invoice.issuer_name} · PO {report.po.doc_number} · Audit ID {report.audit_id}
                      </p>
                    </div>
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">Invoice Billed</div>
                    <div className="mt-1 text-2xl font-bold text-white">
                      ${Number(report.invoice_billed_usd).toLocaleString("en-US", { minimumFractionDigits: 2 })}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">Verified Payable</div>
                    <div className="mt-1 text-2xl font-bold text-teal-400">
                      ${Number(report.recommended_payable_usd).toLocaleString("en-US", { minimumFractionDigits: 2 })}
                    </div>
                  </div>
                  <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5">
                    <div className="text-[11px] uppercase tracking-wider text-rose-300">Direct Overbill Blocked</div>
                    <div className="mt-1 text-2xl font-bold text-rose-300">
                      ${Number(report.total_amount_at_risk_usd).toLocaleString("en-US", { minimumFractionDigits: 2 })}
                    </div>
                  </div>
                </div>

                {report.self_healing_triggered && (
                  <div className="mt-4 rounded-xl border border-teal-400/50 bg-teal-500/10 p-3.5 text-xs text-teal-100">
                    <div className="font-semibold text-teal-300">
                      Self-Healing Verification Loop Triggered & Resolved
                    </div>
                    <p className="mt-1 leading-relaxed">{report.self_healing_summary}</p>
                  </div>
                )}
              </div>

              {/* 3-Document Side-by-Side Visual Preview */}
              {Object.keys(report.document_urls).length > 0 && (
                <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
                  <h3 className="mb-3 text-sm font-semibold text-white">
                    Multimodal Source Documents (Click to Inspect)
                  </h3>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    {(["po", "invoice", "packing_list"] as const).map((key) => {
                      const rel = report.document_urls[key];
                      if (!rel) return null;
                      const fullUrl = `${API_BASE}${rel}`;
                      const label = key === "po" ? "Purchase Order" : key === "invoice" ? "Vendor Invoice" : "Packing List";
                      return (
                        <button
                          key={key}
                          onClick={() => setLightboxUrl(fullUrl)}
                          className="group overflow-hidden rounded-xl border border-slate-800 bg-slate-950 text-left transition hover:border-teal-400"
                        >
                          <div className="border-b border-slate-800 px-3 py-2 text-xs font-medium text-slate-300">
                            {label}
                          </div>
                          <img
                            src={fullUrl}
                            alt={label}
                            className="h-44 w-full object-cover object-top transition group-hover:scale-[1.02]"
                          />
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Discrepancies */}
              <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
                <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-white">
                  <AlertTriangle className="h-4 w-4 text-amber-400" />
                  Discrepancy Breakdown ({report.discrepancies.length})
                </h3>
                {report.discrepancies.length === 0 ? (
                  <p className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5 text-xs text-emerald-200">
                    Zero discrepancies detected across Purchase Order, Invoice, Packing List, and statutory VAT/FX rules.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {report.discrepancies.map((d, i) => (
                      <div key={i} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span
                              className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                                d.severity === "CRITICAL"
                                  ? "bg-rose-500/20 text-rose-300"
                                  : "bg-amber-500/20 text-amber-300"
                              }`}
                            >
                              {d.severity}
                            </span>
                            <span className="text-xs font-semibold text-white">{d.title}</span>
                          </div>
                          <span className="font-mono text-xs font-bold text-rose-300">Impact: ${d.financial_impact_usd}</span>
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-slate-400">{d.detail}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Tavily Grounded Evidence */}
              <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
                <h3 className="mb-3 text-sm font-semibold text-white">
                  Tavily Real-Time Commercial Grounding ({report.tavily_evidence.length} Sources)
                </h3>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                  {report.tavily_evidence.map((ev, i) => (
                    <div key={i} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-teal-300">{ev.topic}</span>
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-400">
                          {ev.mode}
                        </span>
                      </div>
                      <p className="mt-1.5 leading-relaxed text-slate-300">{ev.finding}</p>
                      <a
                        href={ev.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="mt-2 inline-flex items-center gap-1 text-[11px] text-sky-400 hover:underline"
                      >
                        {ev.source_title} <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                  ))}
                </div>
              </div>

              {/* Human-in-the-Loop Composio RPA Approval Gate */}
              <div className="rounded-2xl border border-teal-500/40 bg-slate-900/80 p-5">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-white">
                      Human-in-the-Loop Approval Gate (Composio RPA)
                    </h3>
                    <p className="text-xs text-slate-400">
                      Review every external write action below before authorizing execution.
                    </p>
                  </div>
                </div>

                <div className="space-y-3">
                  {report.proposed_actions.map((act) => {
                    const Icon =
                      act.tool === "GOOGLE_SHEETS"
                        ? FileSpreadsheet
                        : act.tool === "GMAIL"
                        ? Mail
                        : MessageSquare;
                    return (
                      <div key={act.action_id} className="rounded-xl border border-slate-800 bg-slate-950/80 p-3.5">
                        <label className="flex cursor-pointer items-start gap-3">
                          <input
                            type="checkbox"
                            checked={!!checkedActions[act.action_id]}
                            onChange={(e) =>
                              setCheckedActions((prev) => ({ ...prev, [act.action_id]: e.target.checked }))
                            }
                            className="mt-1 h-4 w-4 accent-teal-500"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2 text-xs font-semibold text-white">
                              <Icon className="h-4 w-4 text-teal-400" />
                              {act.title}
                            </div>
                            <p className="mt-1 text-xs text-slate-400">{act.summary}</p>
                            <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-900 p-2.5 text-[11px] text-slate-300">
                              {JSON.stringify(act.payload_preview, null, 2)}
                            </pre>
                          </div>
                        </label>
                      </div>
                    );
                  })}
                </div>

                <div className="mt-4 flex flex-col gap-3 sm:flex-row">
                  <input
                    value={reviewerNote}
                    onChange={(e) => setReviewerNote(e.target.value)}
                    placeholder="Optional AP reviewer note (e.g., Approved hold per CFO policy)..."
                    className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-xs text-white placeholder:text-slate-500 focus:border-teal-400 focus:outline-none"
                  />
                  <button
                    disabled={executing}
                    onClick={handleApprove}
                    className="rounded-xl bg-teal-500 px-5 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-teal-400 disabled:opacity-50"
                  >
                    {executing ? "Executing via Composio..." : "Approve & Execute Selected Actions"}
                  </button>
                </div>

                {outcomes.length > 0 && (
                  <div className="mt-4 space-y-2">
                    {outcomes.map((o) => (
                      <div
                        key={o.action_id}
                        className="flex items-center justify-between rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-200"
                      >
                        <span>
                          <strong>{o.tool}</strong>: {o.message}
                        </span>
                        <span className="font-mono text-[11px] text-emerald-300">{o.reference}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}

          {/* Persistent AP Ledger Table */}
          {ledger.length > 0 && (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
              <h3 className="mb-3 text-sm font-semibold text-white">
                Executed AP Audit Ledger ({ledger.length} Records)
              </h3>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="py-2 pr-3">Ref</th>
                      <th className="py-2 pr-3">Tool</th>
                      <th className="py-2 pr-3">Invoice</th>
                      <th className="py-2 pr-3">Billed</th>
                      <th className="py-2 pr-3">Payable</th>
                      <th className="py-2">Blocked</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 text-slate-300">
                    {ledger.slice(0, 8).map((row, idx) => (
                      <tr key={idx}>
                        <td className="py-2 pr-3 font-mono text-[11px] text-teal-300">{row.reference}</td>
                        <td className="py-2 pr-3">{row.tool}</td>
                        <td className="py-2 pr-3">{row.invoice}</td>
                        <td className="py-2 pr-3">${row.billed_usd}</td>
                        <td className="py-2 pr-3 text-teal-300">${row.payable_usd}</td>
                        <td className="py-2 font-semibold text-rose-300">${row.saved_usd}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      </main>

      {/* Lightbox Modal for Inspecting Source Documents */}
      {lightboxUrl && (
        <div
          onClick={() => setLightboxUrl(null)}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-6 backdrop-blur-sm"
        >
          <div className="relative max-h-[90vh] max-w-4xl overflow-auto rounded-2xl border border-slate-700 bg-slate-900 p-2">
            <button
              onClick={() => setLightboxUrl(null)}
              className="absolute right-4 top-4 rounded-full bg-slate-950/90 p-2 text-slate-200 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
            <img src={lightboxUrl} alt="Document inspection" className="w-full rounded-xl" />
          </div>
        </div>
      )}
    </div>
  );
}
