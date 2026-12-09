import { BellRing, CheckCheck, Clock, History, Loader2, Ticket as TicketIcon } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";
import { StatusChip } from "../components/StatusChip";
import { Button, FilterChip, Segmented } from "../components/ui";
import { useAppState, useCan } from "../context/AppState";
import { useApi } from "../hooks/useApi";
import { ApiError, apiPost } from "../lib/api";
import { ago, dateTime, until } from "../lib/format";
import type { HistoryRow, OutboxMessage, Ticket } from "../lib/types";

const STATUSES = ["OPEN", "TRIAGED", "IN_PROGRESS", "RESOLVED", "VERIFIED", "REJECTED"];
const ACTION_LABEL: Record<string, string> = {
  triage_approve: "Approve suggestion", triage_override: "Override", triage_reject: "Reject", assign: "Assign", start: "Start work",
  resolve: "Mark resolved", verify: "Verify (re-run checks)", reopen: "Reopen", comment: "Comment",
};

interface Detail { ticket: Ticket; history: HistoryRow[]; notifications: OutboxMessage[]; allowed_actions: string[] }

function ActionPanel({ d, onDone }: { d: Detail; onDone: () => void }) {
  const t = d.ticket;
  const [action, setAction] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [severity, setSeverity] = useState(t.ai_severity);
  const [root, setRoot] = useState(t.ai_root_cause);
  const [assignee, setAssignee] = useState(t.assignee ?? "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const submit = async (a: string) => {
    setBusy(true); setMsg(null);
    try {
      const r = await apiPost<{ ticket: Ticket; verification?: { validation_run_id?: string } }>(`/tickets/${t.ticket_id}/actions/${a}`, {
        expected_version: t.version, reason: reason || null, severity, root_cause: root, assignee: assignee || null, resolution_note: note || null });
      setMsg({ ok: true, text: `${ACTION_LABEL[a]}: now ${r.ticket.status}${r.verification?.validation_run_id ? ` (checks passed in ${r.verification.validation_run_id})` : ""}` });
      setAction(null); setReason(""); setNote("");
      onDone();
    } catch (e) {
      const err = e instanceof ApiError ? e : null;
      type Ver = { checks: { check_id: string; status: string; discrepancy?: string }[] };
      const ver: Ver | undefined = err?.body ? (err.body as { verification?: Ver }).verification : undefined;
      setMsg({ ok: false, text: `${err?.detail ?? String(e)}${ver ? ` · ${ver.checks.map((c) => `${c.check_id}: ${c.status}`).join(", ")}` : ""}` });
      onDone();
    } finally { setBusy(false); }
  };
  const allowed = d.allowed_actions;
  const needsForm = (a: string) => ["triage_override", "triage_reject", "reopen", "comment", "assign", "resolve"].includes(a);
  return (
    <Card title="Workflow" subtitle={allowed.length ? "Actions your role can take now" : "Your role has no actions on this ticket in its current status"} testId="ticket-actions">
      <div className="flex flex-wrap gap-2">
        {allowed.map((a) => (
          <Button key={a} size="sm" variant={a === "triage_approve" || a === "verify" ? "primary" : a === "triage_reject" ? "danger" : "secondary"} disabled={busy}
            onClick={() => (needsForm(a) ? setAction(a) : submit(a))} data-testid={`action-${a}`}>{busy && action === a ? <Loader2 size={12} className="animate-spin" /> : null}{ACTION_LABEL[a] ?? a}</Button>
        ))}
      </div>
      {action && (
        <form className="mt-3 space-y-2 rounded-lg border border-border p-3" onSubmit={(e) => { e.preventDefault(); submit(action); }} data-testid="action-form">
          <div className="text-ui-xs font-semibold">{ACTION_LABEL[action]}</div>
          {action === "triage_override" && (
            <div className="grid gap-2 sm:grid-cols-[160px_1fr]">
              <select name="severity" aria-label="Severity" value={severity} onChange={(e) => setSeverity(e.target.value)} className="h-8 rounded-lg border border-border bg-card px-2 text-ui-xs">
                {["high", "medium", "low"].map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
              <input name="root_cause" aria-label="Root cause" value={root} onChange={(e) => setRoot(e.target.value)} className="h-8 rounded-lg border border-border bg-card px-2 text-ui-xs" />
            </div>
          )}
          {action === "assign" && <input name="assignee" aria-label="Assignee email" placeholder="assignee email" value={assignee} onChange={(e) => setAssignee(e.target.value)} className="h-8 w-full rounded-lg border border-border bg-card px-2 text-ui-xs" />}
          {action === "resolve" && <textarea name="resolution_note" aria-label="Resolution note" placeholder="What was changed in the migrated code?" value={note} onChange={(e) => setNote(e.target.value)} className="w-full rounded-lg border border-border bg-card p-2 text-ui-xs" rows={2} />}
          {action !== "assign" && action !== "resolve" && <textarea name="reason" aria-label="Reason" placeholder="Reason (required, kept in the history)" value={reason} onChange={(e) => setReason(e.target.value)} className="w-full rounded-lg border border-border bg-card p-2 text-ui-xs" rows={2} />}
          <div className="flex gap-2"><Button type="submit" size="sm" variant="primary" disabled={busy} data-testid="action-submit">Submit</Button><Button size="sm" onClick={() => setAction(null)}>Cancel</Button></div>
        </form>
      )}
      {msg && <div className={`mt-2 text-ui-xs ${msg.ok ? "text-success" : "text-destructive"}`} role="status" data-testid="action-result">{msg.text}</div>}
    </Card>
  );
}

function TicketDetail({ id }: { id: string }) {
  const { identityKey } = useAppState();
  const d = useApi<Detail>(`/tickets/${id}`, [identityKey]);
  if (d.loading && !d.data) return <SkeletonCard lines={10} />;
  if (!d.data) return <EmptyState title="Ticket unavailable" message={d.error?.message ?? d.degraded_reason} />;
  const t = d.data.ticket;
  return (
    <div className="space-y-4" data-testid="ticket-detail">
      <Card title={<span className="flex flex-wrap items-center gap-2"><span className="font-mono">{t.ticket_id}</span><StatusChip status={t.status} />{t.overdue && <StatusChip status="overdue" tone="danger" />}</span>}
        subtitle={`${t.project_id ?? ""} · created by ${t.created_by} ${ago(t.created_at)} · v${t.version} · source ${t.source_kind}${t.due_at ? ` · SLA ${until(t.due_at)}` : ""}`}>
        <div className="space-y-3 text-ui-sm">
          <div className="text-ui-md font-semibold">{t.title}</div>
          <div className="whitespace-pre-wrap text-ui-xs text-muted-foreground">{t.description}</div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-ui-xs">
            <div><div className="text-ui-2xs font-bold uppercase text-muted-foreground">Table</div><span className="font-mono">{t.table_name}</span></div>
            <div><div className="text-ui-2xs font-bold uppercase text-muted-foreground">Columns</div><span className="font-mono">{t.column_names.join(", ") || "table level"}</span></div>
            <div><div className="text-ui-2xs font-bold uppercase text-muted-foreground">Category</div>{t.category}</div>
            <div><div className="text-ui-2xs font-bold uppercase text-muted-foreground">Assignee</div>{t.assignee ?? "unassigned"}</div>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-ai/30 bg-ai/5 p-3 text-ui-xs" data-testid="ai-suggestion">
              <div className="mb-1 text-ui-2xs font-bold uppercase text-ai">Suggested (agent / rules)</div>
              <div className="flex items-center gap-2"><StatusChip status={t.ai_severity} /> severity</div>
              <div className="mt-1">{t.ai_root_cause}</div>
            </div>
            <div className="rounded-lg border border-border p-3 text-ui-xs" data-testid="human-decision">
              <div className="mb-1 text-ui-2xs font-bold uppercase text-muted-foreground">Steward decision · {t.triage_decision}</div>
              {t.severity ? <div className="flex items-center gap-2"><StatusChip status={t.severity} /> severity</div> : <div className="text-muted-foreground">Not triaged yet.</div>}
              {t.root_cause && <div className="mt-1">{t.root_cause}</div>}
              {t.triage_reason && <div className="mt-1 text-muted-foreground">Reason: {t.triage_reason}</div>}
            </div>
          </div>
          {t.resolution_note && <div className="text-ui-xs"><span className="font-semibold">Resolution: </span>{t.resolution_note}</div>}
          {!!t.related_check_ids.length && <div className="text-ui-xs">Verification checks: <span className="font-mono">{t.related_check_ids.join(", ")}</span> {t.mapping_id && <Link className="text-primary underline" to={`/validation?mapping=${t.mapping_id}`}>open validation</Link>}</div>}
          {t.source_kind === "agent_finding" && t.source_run_id && <div className="text-ui-xs">From agent run <Link className="font-mono text-primary underline" to={`/agent/${t.source_run_id}`}>{t.source_run_id.slice(0, 8)}</Link></div>}
        </div>
      </Card>
      <ActionPanel d={d.data} onDone={d.reload} />
      <Card title={<span className="flex items-center gap-2"><History size={15} />History</span>} subtitle="Every change, with actor, acting role and reason" testId="ticket-history">
        <ol className="relative space-y-3 border-l border-border pl-4">
          {d.data.history.map((h) => (
            <li key={h.history_id} className="text-ui-xs">
              <span className="absolute -left-[5px] mt-1 h-2.5 w-2.5 rounded-full bg-primary" />
              <div className="flex flex-wrap items-center gap-1.5"><span className="font-semibold">{h.action.replace(/_/g, " ")}</span>
                {h.from_status !== h.to_status && <span className="text-muted-foreground">{h.from_status ?? "—"} → {h.to_status}</span>}
                <span className="text-muted-foreground">by {h.actor}{h.acting_role ? ` (${h.acting_role})` : ""} · {dateTime(h.at)}</span></div>
              {h.reason && <div className="text-muted-foreground">{h.reason}</div>}
              {h.changes && Object.keys(h.changes).length > 0 && <pre className="mt-1 overflow-x-auto rounded bg-muted/50 p-1.5 font-mono text-[10px]">{JSON.stringify(h.changes)}</pre>}
            </li>
          ))}
        </ol>
      </Card>
      {!!d.data.notifications.length && (
        <Card title="Notifications" testId="ticket-notifications">
          <ul className="space-y-1 text-ui-xs">{d.data.notifications.map((n) => <li key={n.message_id}><StatusChip status={n.status} /> {n.channel} → {n.recipient}: {n.subject}</li>)}</ul>
        </Card>
      )}
    </div>
  );
}

function Outbox() {
  const o = useApi<{ messages: OutboxMessage[]; adapters: Record<string, boolean>; sla_hours: Record<string, number> }>("/notifications/outbox");
  const can = useCan("triage");
  const [res, setRes] = useState<string | null>(null);
  const evaluate = async () => {
    try { const r = await apiPost<Record<string, number>>("/notifications/evaluate"); setRes(`Evaluated ${r.evaluated} tickets: ${r.created} new reminders, ${r.simulated} simulated, ${r.sent} sent`); o.reload(); }
    catch (e) { setRes(e instanceof ApiError ? e.detail : String(e)); }
  };
  return (
    <Card title={<span className="flex items-center gap-2"><BellRing size={15} />Outbox</span>} testId="outbox"
      subtitle={`Teams adapter ${o.data?.adapters.teams ? "configured" : "not configured"} · email adapter ${o.data?.adapters.email ? "configured" : "not configured"} · unconfigured channels are SIMULATED · SLA ${Object.entries(o.data?.sla_hours ?? {}).map(([k, v]) => `${k} ${v} h`).join(", ")}`}
      actions={<Button size="sm" icon={<Clock size={12} />} disabled={!can} onClick={evaluate} data-testid="evaluate-sla">Evaluate SLA rules</Button>}>
      {res && <div className="mb-2 text-ui-xs text-muted-foreground" role="status">{res}</div>}
      {(o.data?.messages ?? []).length === 0 ? <EmptyState compact title="No notifications yet" /> : (
        <table className="w-full text-ui-xs">
          <thead className="bg-muted/60"><tr><th className="px-2 py-1 text-left">When</th><th className="px-2 py-1 text-left">Rule</th><th className="px-2 py-1 text-left">Channel → recipient</th><th className="px-2 py-1 text-left">Subject</th><th className="px-2 py-1">Status</th></tr></thead>
          <tbody>{o.data!.messages.map((m) => (
            <tr key={m.message_id} className="border-t border-border/60"><td className="px-2 py-1">{ago(m.created_at)}</td><td className="px-2 py-1 font-mono text-ui-2xs">{m.rule}</td>
              <td className="px-2 py-1">{m.channel} → {m.recipient}</td><td className="px-2 py-1">{m.subject}</td><td className="px-2 py-1 text-center"><StatusChip status={m.status} /></td></tr>
          ))}</tbody>
        </table>
      )}
    </Card>
  );
}

export default function Tickets() {
  const { ticketId } = useParams();
  const nav = useNavigate();
  const { identityKey } = useAppState();
  const list = useApi<Ticket[]>("/tickets", [identityKey, ticketId]);
  const [filter, setFilter] = useState<Set<string>>(new Set());
  const [tab, setTab] = useState<"tickets" | "outbox">("tickets");
  const rows = (list.data ?? []).filter((t) => !filter.size || filter.has(t.status));
  const counts = Object.fromEntries(STATUSES.map((s) => [s, (list.data ?? []).filter((t) => t.status === s).length]));
  return (
    <div className="space-y-4">
      <PageHeader title="Discrepancy tickets" icon={<TicketIcon size={18} />} eyebrow="Govern"
        why="Confirmed discrepancies from grounded agent findings and failed validation checks. The suggested severity and root cause are only proposals: a data steward approves, overrides or rejects them with a reason, and verification re-runs the related checks."
        meta={list} actions={<Segmented label="Tab" value={tab} onChange={setTab} options={[{ value: "tickets", label: "Tickets" }, { value: "outbox", label: "Outbox" }]} />} />
      {tab === "outbox" ? <Outbox /> : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
          <Card title="Tickets" subtitle={`${list.data?.length ?? 0} total`}
            actions={<div className="flex flex-wrap gap-1">{STATUSES.map((s) => <FilterChip key={s} active={filter.has(s)} count={counts[s]} onClick={() => setFilter((f) => { const n = new Set(f); if (n.has(s)) n.delete(s); else n.add(s); return n; })}>{s.replace("_", " ")}</FilterChip>)}</div>}>
            {rows.length === 0 ? <EmptyState compact title="No tickets" message="Save a finding from the Agent console or a failed check from Validation runs." /> : (
              <ul className="space-y-1.5" data-testid="ticket-list">
                {rows.map((t) => (
                  <li key={t.ticket_id}>
                    <button type="button" onClick={() => nav(`/tickets/${t.ticket_id}`)} className={`w-full rounded-lg border px-3 py-2 text-left hover:bg-accent ${t.ticket_id === ticketId ? "border-primary/60 bg-primary/8" : "border-border/60"}`}>
                      <div className="flex flex-wrap items-center gap-1.5 text-ui-xs"><span className="font-mono font-semibold">{t.ticket_id}</span><StatusChip status={t.status} /><StatusChip status={t.severity ?? t.ai_severity} />
                        {t.overdue && <StatusChip status="overdue" tone="danger" />}<span className="ml-auto text-ui-2xs text-muted-foreground">{ago(t.created_at)}</span></div>
                      <div className="mt-0.5 line-clamp-1 text-ui-sm">{t.title}</div>
                      <div className="text-ui-2xs text-muted-foreground"><span className="font-mono">{t.table_name}</span> · {t.category} · {t.assignee ?? "unassigned"} · {t.history_count} history rows</div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <div>{ticketId ? <TicketDetail id={ticketId} /> : <EmptyState title="Select a ticket" icon={<CheckCheck size={22} />} message="Pick a ticket to triage it, move it through the workflow and see its history." />}</div>
        </div>
      )}
    </div>
  );
}
