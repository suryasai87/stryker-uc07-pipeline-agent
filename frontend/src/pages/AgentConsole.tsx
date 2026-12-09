import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, Bot, Brain, CheckCircle2, ChevronDown, ChevronRight, CircleStop, Database, Loader2, Plus, RotateCcw, Send, ShieldAlert, ShieldCheck, TicketPlus, Wrench } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Card } from "../components/Card";
import { CodeBlock, RowsTable } from "../components/Code";
import { ConfirmTicketModal, useTicketProposal } from "../components/ConfirmTicket";
import { EmptyState } from "../components/EmptyState";
import { Markdown } from "../components/Markdown";
import { PageHeader } from "../components/PageHeader";
import { StatusChip } from "../components/StatusChip";
import { Button } from "../components/ui";
import { useAppState, useCan } from "../context/AppState";
import { useApi } from "../hooks/useApi";
import { ApiError, apiGet, apiPost, newIdempotencyKey } from "../lib/api";
import { ago } from "../lib/format";
import type { AgentRun, Step } from "../lib/types";

interface Suggestions { capabilities: { id: string; label: string; prompts: string[] }[]; model: string; max_tool_calls: number }
type RunListItem = Pick<AgentRun, "run_id" | "prompt" | "status" | "created_at" | "tool_calls" | "grounded" | "findings" | "actor">;

const LIVE = new Set(["queued", "running"]);
const TOOL_TONE: Record<string, string> = {
  analyze_legacy_artifact: "text-cap-legacy", compare_legacy_vs_migrated: "text-cap-legacy", get_lineage: "text-cap-lineage",
  profile_keys: "text-cap-keys", describe_table: "text-cap-keys", analyze_impact: "text-cap-impact", run_validation: "text-info",
  run_sql: "text-info", search_estate: "text-muted-foreground", list_artifacts: "text-muted-foreground",
};

function summarize(step: Step): string {
  const r = step.result as Record<string, unknown> | undefined;
  if (!r) return "";
  if (r.error) return `error: ${r.error}`;
  if (step.tool === "run_validation") {
    const s = r.summary as { passed: number; failed: number; total: number } | undefined;
    return s ? `${r.validation_run_id}: ${s.failed} of ${s.total} checks failing` : "";
  }
  if (step.tool === "profile_keys") return `grain ${r.grain_status}; ${r.row_count} rows`;
  if (step.tool === "analyze_impact") {
    const s = r.summary as Record<string, number> | undefined;
    return s ? `${s.tables} tables · ${s.pipelines} pipelines · ${s.notebooks} notebooks · ${s.reporting} reporting assets` : "";
  }
  if (step.tool === "compare_legacy_vs_migrated") {
    const s = r.summary as Record<string, number> | undefined;
    return s ? `${s.findings} logic differences (${s.high} high)` : "";
  }
  if (step.tool === "get_lineage") return `${(r.upstream as unknown[] | undefined)?.length ?? 0} upstream · ${(r.downstream as unknown[] | undefined)?.length ?? 0} downstream`;
  if (step.tool === "run_sql") return `${r.row_count} rows`;
  if (step.tool === "search_estate") return `${(r.results as unknown[] | undefined)?.length ?? 0} matches`;
  if (step.tool === "describe_table") return `${(r.columns as unknown[] | undefined)?.length ?? 0} columns`;
  return "";
}

function StepCard({ step }: { step: Step }) {
  const [open, setOpen] = useState(false);
  if (step.kind === "llm") {
    if (!step.text?.trim()) return null;
    return (
      <div className="flex gap-2.5" data-testid="step-llm">
        <Brain size={15} className="mt-0.5 shrink-0 text-violet" />
        <div className="min-w-0 flex-1 rounded-lg border border-violet/25 bg-violet/5 px-3 py-2 text-ui-xs leading-relaxed text-foreground/90">
          <div className="mb-0.5 text-ui-2xs font-bold uppercase tracking-wider text-violet">Reasoning</div>
          <span className="whitespace-pre-wrap">{step.text}</span>
          {!!step.tool_calls?.length && <div className="mt-1 text-ui-2xs text-muted-foreground">→ calls {step.tool_calls.join(", ")}</div>}
        </div>
      </div>
    );
  }
  if (step.kind === "tool") {
    const rows = (step.result as { rows?: Record<string, unknown>[] } | undefined)?.rows;
    return (
      <div className="flex gap-2.5" data-testid="step-tool">
        <Wrench size={15} className={`mt-0.5 shrink-0 ${TOOL_TONE[step.tool ?? ""] ?? "text-primary"}`} />
        <div className="min-w-0 flex-1 rounded-lg border border-border bg-card/50">
          <button type="button" onClick={() => setOpen((o) => !o)} className="flex w-full items-center gap-2 px-3 py-2 text-left" aria-expanded={open}>
            {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
            <span className="text-ui-xs font-semibold">{step.title}</span>
            <code className="rounded bg-muted px-1 text-ui-2xs">{step.tool}({Object.entries(step.args ?? {}).map(([k, v]) => `${k}=${typeof v === "string" ? v.slice(0, 48) : JSON.stringify(v)}`).join(", ")})</code>
            <span className="ml-auto flex items-center gap-2 text-ui-2xs text-muted-foreground">
              {summarize(step)}
              {step.ok === false ? <AlertTriangle size={12} className="text-warning" /> : <CheckCircle2 size={12} className="text-success" />}
              {step.duration_ms != null && <span className="font-mono">{(step.duration_ms / 1000).toFixed(1)}s</span>}
            </span>
          </button>
          {open && (
            <div className="space-y-2 border-t border-border/70 px-3 py-2">
              {(step.sql ?? []).slice(0, 6).map((s, i) => <CodeBlock key={i} code={s} title={`SQL ${i + 1}`} maxHeight={180} />)}
              {rows && <RowsTable rows={rows} />}
              <details>
                <summary className="cursor-pointer text-ui-2xs text-muted-foreground">Tool result (data the model saw, redacted)</summary>
                <pre className="mt-1 max-h-72 overflow-auto rounded bg-muted/50 p-2 font-mono text-[10.5px]">{JSON.stringify(step.result, null, 1)}</pre>
              </details>
              {!!step.refs?.length && <div className="text-ui-2xs text-muted-foreground">Grounds {step.refs.length} ids for the answer</div>}
            </div>
          )}
        </div>
      </div>
    );
  }
  const icon = step.kind === "repair" || step.kind === "rejected" ? <ShieldAlert size={15} className="text-warning" />
    : step.kind === "answer" ? <ShieldCheck size={15} className="text-success" />
    : step.kind === "error" ? <AlertTriangle size={15} className="text-destructive" /> : <Bot size={15} className="text-muted-foreground" />;
  return (
    <div className="flex gap-2.5 text-ui-xs" data-testid={`step-${step.kind}`}>
      <span className="mt-0.5 shrink-0">{icon}</span>
      <div className="min-w-0">
        <span className="font-semibold">{step.title}</span>
        {step.text && <span className="text-muted-foreground"> · {step.text}</span>}
        {step.kind === "answer" && <span className="text-muted-foreground"> · {step.citations} citations, {step.findings} findings, validated against {step.grounded_ids} grounded ids</span>}
        {!!step.problems?.length && <ul className="mt-1 list-disc pl-4 text-ui-2xs text-warning">{step.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>}
      </div>
    </div>
  );
}

function useRun(runId: string | undefined) {
  const [run, setRun] = useState<AgentRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  const refresh = useCallback(async (full = false) => {
    if (!runId) return;
    try {
      const after = full ? undefined : seq.current;
      const r = await apiGet<AgentRun | { data: null; degraded_reason: string }>(`/agent/runs/${runId}${after ? `?after=${after}` : ""}`);
      if (!r || (r as { data?: unknown }).data === null) { setError((r as { degraded_reason?: string }).degraded_reason ?? "run store unavailable"); return; }
      const rr = r as AgentRun;
      setRun((prev) => {
        const steps = full || !prev || prev.run_id !== rr.run_id ? rr.steps : [...prev.steps, ...rr.steps.filter((s) => s.seq > (prev.steps.at(-1)?.seq ?? 0))];
        seq.current = steps.at(-1)?.seq ?? 0;
        return { ...rr, steps };
      });
      setError(null);
    } catch (e) { setError(e instanceof ApiError ? e.detail : String(e)); }
  }, [runId]);
  useEffect(() => { seq.current = 0; setRun(null); if (runId) refresh(true); }, [runId, refresh]);
  useEffect(() => {
    if (!runId || (run && !LIVE.has(run.status))) return;
    const t = setInterval(() => refresh(), 1200);
    return () => clearInterval(t);
  }, [runId, run, refresh]);
  return { run, error, refresh };
}

export default function AgentConsole() {
  const { runId } = useParams();
  const nav = useNavigate();
  const { identityKey } = useAppState();
  const canRun = useCan("run_agent");
  const canPropose = useCan("propose_ticket");
  const sug = useApi<Suggestions>("/agent/suggestions");
  const list = useApi<RunListItem[]>("/agent/runs", [identityKey, runId]);
  const { run, error } = useRun(runId);
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [startErr, setStartErr] = useState<string | null>(null);
  const proposal = useTicketProposal();
  const bottom = useRef<HTMLDivElement | null>(null);
  useEffect(() => { if (run && LIVE.has(run.status)) bottom.current?.scrollIntoView?.({ behavior: "smooth", block: "end" }); }, [run?.steps.length, run?.status]);

  const start = async (text: string, capability?: string) => {
    if (!text.trim()) return;
    setBusy(true); setStartErr(null);
    const id = newIdempotencyKey();
    try {
      await apiPost("/agent/runs", { run_id: id, prompt: text.trim(), capability: capability ?? null });
      setPrompt("");
      nav(`/agent/${id}`);
      list.reload();
    } catch (e) { setStartErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  };
  const cancel = async () => { if (run) { try { await apiPost(`/agent/runs/${run.run_id}/cancel`); } catch { /* shown via status */ } } };
  const live = !!run && LIVE.has(run.status);
  const runs = list.data ?? [];

  return (
    <div className="space-y-4">
      <PageHeader title="Agent console" icon={<Bot size={18} />} eyebrow="Ask the pipeline agent"
        why={`Ask about any pipeline in the estate. The agent (${sug.data?.model ?? "Claude"}) calls read-only tools, shows every step and the SQL it ran, and only answers with ids its tools returned.`}
        meta={list} />
      <div className="grid gap-4 xl:grid-cols-[280px_minmax(0,1fr)]">
        <Card title="Runs" subtitle="Persisted in Lakebase; a run keeps going if you close the tab." className="h-fit"
          actions={<Button size="sm" icon={<Plus size={13} />} onClick={() => nav("/agent")}>New</Button>}>
          <ul className="max-h-[60vh] space-y-1 overflow-y-auto" data-testid="run-list">
            {runs.length === 0 && <li className="text-ui-xs text-muted-foreground">No runs yet.</li>}
            {runs.map((r) => (
              <li key={r.run_id}>
                <Link to={`/agent/${r.run_id}`} className={`block rounded-lg border px-2.5 py-2 text-ui-xs hover:bg-accent ${r.run_id === runId ? "border-primary/60 bg-primary/8" : "border-transparent"}`}>
                  <div className="line-clamp-2 font-medium">{r.prompt}</div>
                  <div className="mt-1 flex items-center gap-1.5 text-ui-2xs text-muted-foreground">
                    <StatusChip status={r.status} />{r.grounded && <ShieldCheck size={11} className="text-success" />}
                    <span>{r.tool_calls} tools · {ago(r.created_at)}</span>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
        <div className="min-w-0 space-y-4">
          {!runId && (
            <Card title="Suggested prompts" subtitle="One or two per capability; click to run." testId="suggestions">
              <div className="grid gap-3 lg:grid-cols-5">
                {(sug.data?.capabilities ?? []).map((c) => (
                  <div key={c.id} className="space-y-1.5">
                    <div className="text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">{c.label}</div>
                    {c.prompts.map((p) => (
                      <button key={p} type="button" disabled={!canRun || busy} onClick={() => start(p, c.id)} data-testid="suggested-prompt"
                        className="block w-full rounded-lg border border-border bg-card/50 px-2.5 py-2 text-left text-ui-xs hover:border-primary/50 hover:bg-primary/5 disabled:opacity-50">{p}</button>
                    ))}
                  </div>
                ))}
              </div>
            </Card>
          )}
          {runId && run && (
            <Card testId="run-view" title={<span className="flex items-center gap-2">Run <StatusChip status={run.status} />{run.grounded && <span className="inline-flex items-center gap-1 text-ui-2xs text-success"><ShieldCheck size={12} /> grounded</span>}</span>}
              subtitle={`${run.tool_calls} tool calls · ${run.llm_turns} model turns${run.repair_used ? " · used its one repair round" : ""} · ${run.model ?? ""}`}
              actions={live ? <Button size="sm" variant="danger" icon={<CircleStop size={13} />} onClick={cancel}>Cancel</Button> : <Button size="sm" icon={<RotateCcw size={13} />} onClick={() => start(run.prompt, run.capability ?? undefined)} disabled={!canRun || busy}>Run again</Button>}>
              <div className="space-y-2.5">
                <div className="ml-auto max-w-[85%] rounded-xl bg-primary/12 px-3 py-2 text-ui-sm" data-testid="user-prompt">{run.prompt}</div>
                <AnimatePresence initial={false}>
                  {run.steps.map((s) => (
                    <motion.div key={s.seq} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3, ease: "easeOut" }}>
                      <StepCard step={s} />
                    </motion.div>
                  ))}
                </AnimatePresence>
                {live && <div className="flex items-center gap-2 text-ui-xs text-muted-foreground" data-testid="run-live"><Loader2 size={13} className="animate-spin" /> working… (steps stream in as they persist)</div>}
                {run.status === "failed" && <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-ui-xs text-destructive" role="alert">{run.error}</div>}
                {run.answer && (
                  <div className="space-y-3 rounded-xl border border-success/30 bg-success/5 p-4" data-testid="answer">
                    <Markdown text={run.answer.answer_markdown} />
                    {!!run.answer.citations.length && (
                      <div className="flex flex-wrap gap-1.5">
                        {run.answer.citations.map((c, i) => (
                          <span key={i} className="inline-flex items-center gap-1 rounded-full border border-border bg-card/70 px-2 py-0.5 font-mono text-ui-2xs"><Database size={10} />{c.kind}: {c.id}</span>
                        ))}
                      </div>
                    )}
                    {!!run.answer.findings.length && (
                      <div className="space-y-2" data-testid="findings">
                        <div className="text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">Findings (proposals: nothing is saved until you confirm)</div>
                        {run.answer.findings.map((f, i) => (
                          <div key={i} className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-border bg-card/60 p-3" data-testid="finding">
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-2 text-ui-sm font-semibold"><StatusChip status={f.severity} />{f.title}</div>
                              <div className="mt-1 text-ui-xs text-muted-foreground">{f.description}</div>
                              <div className="mt-1 text-ui-2xs text-muted-foreground">
                                <span className="font-mono">{f.table}{f.columns.length ? `.${f.columns.join(", ")}` : ""}</span> · evidence <span className="font-mono">{f.evidence_ref}</span>
                              </div>
                              <div className="mt-1 text-ui-xs"><span className="font-semibold">Fix: </span>{f.recommended_action}</div>
                            </div>
                            <Button size="sm" variant="primary" icon={<TicketPlus size={13} />} disabled={!canPropose || proposal.busy || run.status !== "completed"}
                              onClick={() => proposal.prepare(`/agent/runs/${run.run_id}/findings/${i}/prepare-ticket`)} data-testid="save-ticket">Save as ticket</Button>
                          </div>
                        ))}
                        {proposal.error && <div className="text-ui-xs text-destructive" role="alert">{proposal.error}</div>}
                      </div>
                    )}
                    {!!run.answer.follow_up_prompts.length && (
                      <div className="flex flex-wrap gap-1.5">
                        {run.answer.follow_up_prompts.map((p) => (
                          <button key={p} type="button" disabled={!canRun || busy} onClick={() => start(p)} className="rounded-full border border-primary/40 px-2.5 py-1 text-ui-2xs text-primary hover:bg-primary/10">{p}</button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
                <div ref={bottom} />
              </div>
            </Card>
          )}
          {runId && !run && (error ? <EmptyState title="Run unavailable" message={error} /> : <div className="text-ui-xs text-muted-foreground"><Loader2 size={13} className="mr-1 inline animate-spin" />Loading run…</div>)}
          <Card testId="composer">
            {!canRun && <div className="mb-2 text-ui-xs text-warning">Your role ({"viewer"}) can read runs but not start them; an admin can grant the engineer role.</div>}
            <form onSubmit={(e) => { e.preventDefault(); start(prompt); }} className="flex items-end gap-2">
              <label className="sr-only" htmlFor="agent-prompt">Ask the agent</label>
              <textarea id="agent-prompt" name="agent-prompt" value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={2} disabled={!canRun}
                onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); start(prompt); } }}
                placeholder="e.g. Why does gold_sales_order_fact have more rows than the legacy W_SALES_ORDER_F, and who is affected?"
                className="min-h-[52px] flex-1 resize-y rounded-lg border border-border bg-card/60 px-3 py-2 text-ui-sm outline-none focus:border-ring" />
              <Button type="submit" variant="cta" icon={busy ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />} disabled={!canRun || busy || !prompt.trim()} data-testid="send">Ask</Button>
            </form>
            {startErr && <div className="mt-2 text-ui-xs text-destructive" role="alert">{startErr}</div>}
          </Card>
        </div>
      </div>
      {proposal.state && <ConfirmTicketModal prepared={proposal.state.prepared} idemKey={proposal.state.key} onClose={proposal.close} />}
    </div>
  );
}
