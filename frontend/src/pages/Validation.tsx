import { CheckCircle2, ListChecks, Loader2, Play, TicketPlus, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Card } from "../components/Card";
import { CodeBlock, RowsTable } from "../components/Code";
import { ConfirmTicketModal, useTicketProposal } from "../components/ConfirmTicket";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { StatusChip } from "../components/StatusChip";
import { Button } from "../components/ui";
import { useAppState, useCan } from "../context/AppState";
import { useApi } from "../hooks/useApi";
import { ApiError, apiGet, apiPost } from "../lib/api";
import { ago } from "../lib/format";
import type { Check, Envelope, TableMapping, ValidationRun } from "../lib/types";

interface Suite { mapping: TableMapping; keys: string[]; checks: Check[] }

function Metrics({ c }: { c: Check }) {
  const m = c.metrics ?? {};
  const cols = (m as { columns?: Record<string, unknown>[] }).columns;
  if (cols) return <RowsTable rows={cols} />;
  return <div className="flex flex-wrap gap-3 font-mono text-ui-2xs">{Object.entries(m).map(([k, v]) => <span key={k}>{k}: <b>{String(v)}</b></span>)}</div>;
}

function CheckRow({ c, vrId, canPropose, onPropose }: { c: Check; vrId: string | null; canPropose: boolean; onPropose: (path: string) => void }) {
  const [open, setOpen] = useState(c.status === "fail");
  return (
    <li className={`rounded-lg border p-2.5 ${c.status === "fail" ? "border-destructive/40 bg-destructive/5" : c.status === "pass" ? "border-success/25" : "border-border"}`} data-testid="check">
      <div className="flex flex-wrap items-center gap-2">
        {c.status === "pass" ? <CheckCircle2 size={15} className="text-success" /> : c.status === "fail" ? <XCircle size={15} className="text-destructive" /> : <ListChecks size={15} className="text-muted-foreground" />}
        <button type="button" className="text-left text-ui-xs font-semibold hover:underline" onClick={() => setOpen((o) => !o)}>{c.name}</button>
        <span className="font-mono text-ui-2xs text-muted-foreground">{c.check_id}</span>
        <StatusChip status={c.category} tone="info" />{c.status && <StatusChip status={c.status} />}<StatusChip status={c.severity} />
        {c.status === "fail" && vrId && (
          <Button size="sm" className="ml-auto" icon={<TicketPlus size={12} />} disabled={!canPropose} data-testid="check-ticket"
            onClick={() => onPropose(`/validation/runs/${vrId}/checks/${c.check_id}/prepare-ticket`)}>Save as ticket</Button>
        )}
      </div>
      {c.discrepancy && <div className="mt-1 text-ui-xs text-destructive">{c.discrepancy}</div>}
      {open && (
        <div className="mt-2 space-y-2">
          {c.metrics && <Metrics c={c} />}
          {!!c.sample?.length && <div><div className="mb-1 text-ui-2xs font-bold uppercase text-muted-foreground">Sample of the discrepancy</div><RowsTable rows={c.sample} /></div>}
          <CodeBlock code={c.sql} title="Generated SQL" maxHeight={170} />
        </div>
      )}
    </li>
  );
}

export default function Validation() {
  const [params, setParams] = useSearchParams();
  const { identityKey } = useAppState();
  const maps = useApi<{ mappings: TableMapping[] }>("/mappings");
  const mappingId = params.get("mapping") ?? maps.data?.mappings[1]?.mapping_id ?? null;
  const suite = useApi<Suite>(mappingId ? `/validation/suites/${mappingId}` : null);
  const history = useApi<ValidationRun[]>(`/validation/runs${mappingId ? `?mapping_id=${mappingId}` : ""}`, [identityKey]);
  const canRun = useCan("run_validation");
  const canPropose = useCan("propose_ticket");
  const [result, setResult] = useState<ValidationRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const proposal = useTicketProposal();
  useEffect(() => { setResult(null); setErr(null); }, [mappingId]);

  const run = async () => {
    if (!mappingId) return;
    setBusy(true); setErr(null);
    try { setResult(await apiPost<ValidationRun>("/validation/runs", { mapping_id: mappingId })); history.reload(); }
    catch (e) { setErr(e instanceof ApiError ? e.detail : String(e)); } finally { setBusy(false); }
  };
  const openRun = async (id: string) => {
    try { const r = await apiGet<Envelope<ValidationRun>>(`/validation/runs/${id}`); if (r?.data) setResult(r.data); } catch (e) { setErr(String(e)); }
  };
  const shown = result;
  const latest = (history.data ?? []).find((h) => h.origin !== "ticket_verify");
  const [autoOpened, setAutoOpened] = useState<string | null>(null);
  useEffect(() => {      // show the latest full run of the mapping by default (the generated suite is one click away)
    if (latest && !result && autoOpened !== mappingId) { setAutoOpened(mappingId); openRun(latest.validation_run_id); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [latest?.validation_run_id, mappingId]);
  return (
    <div className="space-y-4">
      <PageHeader title="Validation runs" icon={<ListChecks size={18} />} eyebrow="Capability 5 · automated validation"
        why="For each legacy-to-migrated table pair the app generates SQL checks (counts, key uniqueness and coverage, null profile, totals, column-level diffs, referential integrity), runs them read-only and highlights every discrepancy."
        meta={history} />
      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="Table mappings" className="h-fit">
            <ul className="space-y-1" data-testid="mapping-list">
              {(maps.data?.mappings ?? []).map((m) => (
                <li key={m.mapping_id}>
                  <button type="button" onClick={() => setParams({ mapping: m.mapping_id })}
                    className={`w-full rounded-lg border px-2.5 py-1.5 text-left text-ui-xs hover:bg-accent ${m.mapping_id === mappingId ? "border-primary/60 bg-primary/8" : "border-border/60"}`}>
                    <div className="font-semibold">{m.mapping_id} · {m.project_id}</div>
                    <div className="font-mono text-ui-2xs text-muted-foreground">{m.legacy_table} → {m.uc_table}</div>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
          <Card title="History" subtitle="Stored in Lakebase (UI, agent and ticket verification runs)">
            <ul className="max-h-[40vh] space-y-1 overflow-y-auto" data-testid="validation-history">
              {(history.data ?? []).length === 0 && <li className="text-ui-xs text-muted-foreground">No runs yet.</li>}
              {(history.data ?? []).map((h) => (
                <li key={h.validation_run_id}>
                  <button type="button" onClick={() => openRun(h.validation_run_id)} className={`w-full rounded-lg border px-2.5 py-1.5 text-left text-ui-2xs hover:bg-accent ${shown?.validation_run_id === h.validation_run_id ? "border-primary/60" : "border-border/60"}`}>
                    <div className="flex items-center gap-1.5"><span className="font-mono font-semibold">{h.validation_run_id}</span><StatusChip status={h.status} /></div>
                    <div className="text-muted-foreground">{h.checks_failed}/{h.checks_total} failing · {h.origin} · {ago(h.created_at)}</div>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        </div>
        <div className="min-w-0 space-y-4">
          {suite.data && (
            <Card testId="suite" title={<span>{suite.data.mapping.mapping_id}: <span className="font-mono">{suite.data.mapping.legacy_table}</span> vs <span className="font-mono">{suite.data.mapping.uc_table}</span></span>}
              subtitle={`Natural key (${suite.data.keys.join(", ")}) · ${suite.data.checks.length} generated checks${latest ? ` · last run ${ago(latest.created_at)}: ${latest.checks_failed} failing` : ""}`}
              actions={<Button variant="cta" icon={busy ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />} disabled={!canRun || busy} onClick={run} data-testid="run-validation">{busy ? "Running…" : "Run validation"}</Button>}>
              {err && <div className="mb-2 text-ui-xs text-destructive" role="alert">{err}</div>}
              {!shown && (
                <ul className="space-y-2">{suite.data.checks.map((c) => <CheckRow key={c.check_id} c={c} vrId={null} canPropose={false} onPropose={() => {}} />)}</ul>
              )}
              {shown && (
                <div className="space-y-3" data-testid="validation-result">
                  <div className="flex flex-wrap items-center gap-2 text-ui-sm">
                    <span className="font-mono font-semibold">{shown.validation_run_id}</span><StatusChip status={shown.status} />
                    <span className="text-muted-foreground">{shown.summary?.passed ?? shown.checks_passed} passed · {shown.summary?.failed ?? shown.checks_failed} failed · {shown.summary?.errors ?? shown.checks_error} errors · {shown.duration_ms} ms</span>
                    <button type="button" className="ml-auto text-ui-xs text-primary underline" onClick={() => setResult(null)}>Show generated suite</button>
                  </div>
                  <ul className="space-y-2">{(shown.checks ?? []).map((c) => <CheckRow key={c.check_id} c={c} vrId={shown.validation_run_id} canPropose={canPropose} onPropose={proposal.prepare} />)}</ul>
                  {proposal.error && <div className="text-ui-xs text-destructive" role="alert">{proposal.error}</div>}
                </div>
              )}
            </Card>
          )}
          {!suite.data && !suite.loading && <EmptyState title="Pick a table mapping" />}
        </div>
      </div>
      {proposal.state && <ConfirmTicketModal prepared={proposal.state.prepared} idemKey={proposal.state.key} onClose={proposal.close} />}
    </div>
  );
}
