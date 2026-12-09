import { Activity, CheckCircle2, Play, RefreshCw, ShieldCheck, UserPlus, XCircle } from "lucide-react";
import { useState } from "react";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { StatusChip } from "../components/StatusChip";
import { Button, Segmented } from "../components/ui";
import { useAppState, useCan } from "../context/AppState";
import { useApi } from "../hooks/useApi";
import { ApiError, apiPost } from "../lib/api";
import { ago, dateTime } from "../lib/format";
import type { Role } from "../lib/types";

interface Grant { email: string; role: Role; granted_by: string; granted_at: string; reason: string | null }
interface Audit { audit_id: number; at: string; actor: string; action: string; email: string; role: string; reason: string | null }
interface Status { checks: { name: string; ok: boolean; ms: number; detail: string }[]; ok: boolean }
interface SyncRuns { runs: { run_id: number; start_time: number; life_cycle: string | null; result: string | null; url: string }[]; job_id: string | null; error?: string }

const ROLE_HELP: Record<Role, string> = {
  viewer: "Reads every page, runs and tickets", engineer: "Runs the agent and validations, saves findings as tickets, works tickets",
  steward: "Triages (approve / override / reject), assigns, verifies and reopens tickets", admin: "Everything, plus roles and the lineage job",
};

function Roles() {
  const { reloadMe } = useAppState();
  const isAdmin = useCan("admin");
  const u = useApi<{ grants: Grant[]; bootstrap_admins: string[] }>("/admin/users");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("engineer");
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const act = async (path: string, body: object, ok: string) => {
    setMsg(null);
    try { await apiPost(path, body); setMsg({ ok: true, text: ok }); u.reload(); reloadMe(); }
    catch (e) { setMsg({ ok: false, text: e instanceof ApiError ? e.detail : String(e) }); }
  };
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
      <Card title="Role grants" subtitle="Stored in Lakebase; every grant and revoke is audited. The deployer is the bootstrap admin." testId="grants">
        {(u.data?.grants ?? []).length === 0 ? <EmptyState compact title="No grants" /> : (
          <table className="w-full text-ui-xs">
            <thead className="bg-muted/60"><tr><th className="px-2 py-1.5 text-left">User</th><th className="px-2 py-1.5 text-left">Role</th><th className="px-2 py-1.5 text-left">Granted by</th><th className="px-2 py-1.5 text-left">Reason</th><th /></tr></thead>
            <tbody>{u.data!.grants.map((g) => (
              <tr key={`${g.email}-${g.role}`} className="border-t border-border/60">
                <td className="px-2 py-1.5 font-mono">{g.email}</td><td className="px-2 py-1.5"><StatusChip status={g.role} tone="primary" /></td>
                <td className="px-2 py-1.5">{g.granted_by} · {ago(g.granted_at)}</td><td className="px-2 py-1.5 text-muted-foreground">{g.reason}</td>
                <td className="px-2 py-1.5 text-right">{isAdmin && <Button size="sm" variant="ghost" onClick={() => act("/admin/revoke", { email: g.email, role: g.role, reason: "revoked from the Admin page" }, `Revoked ${g.role} from ${g.email}`)}>Revoke</Button>}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      <Card title="Grant a role" subtitle={isAdmin ? "Admins only" : "Only admins can change roles"}>
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); act("/admin/grants", { email, role, reason }, `Granted ${role} to ${email}`); }}>
          <input name="email" aria-label="User email" placeholder="user@company.com" value={email} onChange={(e) => setEmail(e.target.value)} className="h-8 w-full rounded-lg border border-border bg-card px-2 text-ui-xs" disabled={!isAdmin} />
          <select name="role" aria-label="Role" value={role} onChange={(e) => setRole(e.target.value as Role)} className="h-8 w-full rounded-lg border border-border bg-card px-2 text-ui-xs" disabled={!isAdmin}>
            {(["viewer", "engineer", "steward", "admin"] as Role[]).map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
          <div className="text-ui-2xs text-muted-foreground">{ROLE_HELP[role]}</div>
          <input name="reason" aria-label="Reason" placeholder="Reason (audited)" value={reason} onChange={(e) => setReason(e.target.value)} className="h-8 w-full rounded-lg border border-border bg-card px-2 text-ui-xs" disabled={!isAdmin} />
          <Button type="submit" variant="primary" size="sm" icon={<UserPlus size={13} />} disabled={!isAdmin || !email || reason.length < 3} data-testid="grant">Grant</Button>
          {msg && <div className={`text-ui-xs ${msg.ok ? "text-success" : "text-destructive"}`} role="status">{msg.text}</div>}
        </form>
        <div className="mt-4 space-y-1 text-ui-2xs text-muted-foreground">{(Object.keys(ROLE_HELP) as Role[]).map((r) => <div key={r}><b className="text-foreground">{r}</b>: {ROLE_HELP[r]}</div>)}</div>
      </Card>
    </div>
  );
}

function AuditTab() {
  const a = useApi<Audit[]>("/admin/audit");
  return (
    <Card title="Role audit" testId="audit">
      {(a.data ?? []).length === 0 ? <EmptyState compact title="No audit rows" /> : (
        <table className="w-full text-ui-xs">
          <thead className="bg-muted/60"><tr><th className="px-2 py-1.5 text-left">When</th><th className="px-2 py-1.5 text-left">Actor</th><th className="px-2 py-1.5 text-left">Action</th><th className="px-2 py-1.5 text-left">User · role</th><th className="px-2 py-1.5 text-left">Reason</th></tr></thead>
          <tbody>{a.data!.map((r) => <tr key={r.audit_id} className="border-t border-border/60"><td className="px-2 py-1.5">{dateTime(r.at)}</td><td className="px-2 py-1.5">{r.actor}</td><td className="px-2 py-1.5"><StatusChip status={r.action} tone="info" /></td><td className="px-2 py-1.5 font-mono">{r.email} · {r.role}</td><td className="px-2 py-1.5 text-muted-foreground">{r.reason}</td></tr>)}</tbody>
        </table>
      )}
    </Card>
  );
}

function StatusTab() {
  const s = useApi<Status>("/admin/status");
  const sync = useApi<SyncRuns>("/admin/lineage-sync");
  const isAdmin = useCan("admin");
  const [msg, setMsg] = useState<string | null>(null);
  const trigger = async () => {
    try { const r = await apiPost<{ run_id: number }>("/admin/lineage-sync"); setMsg(`Started lineage-sync run ${r.run_id}`); sync.reload(); }
    catch (e) { setMsg(e instanceof ApiError ? e.detail : String(e)); }
  };
  const refresh = async () => { try { await apiPost("/admin/refresh-cache"); setMsg("Caches cleared: the next reads go to Unity Catalog again"); } catch (e) { setMsg(String(e)); } };
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card title={<span className="flex items-center gap-2"><Activity size={15} />Platform status</span>} testId="status" actions={<Button size="sm" icon={<RefreshCw size={12} />} onClick={s.reload}>Re-check</Button>}>
        <ul className="space-y-1.5">{(s.data?.checks ?? []).map((c) => (
          <li key={c.name} className="flex items-start gap-2 text-ui-xs">{c.ok ? <CheckCircle2 size={14} className="mt-0.5 text-success" /> : <XCircle size={14} className="mt-0.5 text-destructive" />}
            <div><span className="font-semibold">{c.name}</span> <span className="font-mono text-ui-2xs text-muted-foreground">{c.ms} ms</span><div className="text-muted-foreground">{c.detail}</div></div></li>
        ))}</ul>
      </Card>
      <Card title="Lineage sync job" subtitle="Copies system.access lineage into the schema so the app SP can read it" testId="lineage-sync"
        actions={<div className="flex gap-2"><Button size="sm" icon={<RefreshCw size={12} />} disabled={!isAdmin} onClick={refresh}>Clear caches</Button><Button size="sm" variant="primary" icon={<Play size={12} />} disabled={!isAdmin || !sync.data?.job_id} onClick={trigger} data-testid="trigger-sync">Run now</Button></div>}>
        {msg && <div className="mb-2 text-ui-xs text-muted-foreground" role="status">{msg}</div>}
        <ul className="space-y-1 text-ui-xs">{(sync.data?.runs ?? []).map((r) => (
          <li key={r.run_id} className="flex items-center gap-2"><a href={r.url} target="_blank" rel="noreferrer" className="font-mono text-primary underline">{r.run_id}</a><StatusChip status={r.result ?? r.life_cycle ?? "?"} />{r.start_time ? <span className="text-muted-foreground">{ago(new Date(r.start_time))}</span> : null}</li>
        ))}{(sync.data?.runs ?? []).length === 0 && <li className="text-muted-foreground">{sync.data?.error ?? "No runs yet."}</li>}</ul>
      </Card>
    </div>
  );
}

export default function Admin() {
  const [tab, setTab] = useState<"roles" | "audit" | "status">("roles");
  const u = useApi<unknown>("/admin/users");
  return (
    <div className="space-y-4">
      <PageHeader title="Admin" icon={<ShieldCheck size={18} />} eyebrow="Govern"
        why="Delegate roles in the app (viewer, migration engineer, data steward, admin), see the audit trail, check every dependency and run the lineage snapshot job."
        meta={u} actions={<Segmented label="Admin tab" value={tab} onChange={setTab} options={[{ value: "roles", label: "Users & roles" }, { value: "audit", label: "Audit" }, { value: "status", label: "Status & jobs" }]} />} />
      {tab === "roles" && <Roles />}
      {tab === "audit" && <AuditTab />}
      {tab === "status" && <StatusTab />}
    </div>
  );
}
