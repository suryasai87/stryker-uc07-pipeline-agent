import { FileCode2, GitCompareArrows, Loader2, Sparkles } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Card } from "../components/Card";
import { CodeBlock } from "../components/Code";
import { EmptyState } from "../components/EmptyState";
import type { GraphEdge, GraphNode } from "../components/FlowGraph";
import { PageHeader } from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";
import { SourcePill } from "../components/SourcePill";
import { StatusChip } from "../components/StatusChip";
import { Button, Segmented } from "../components/ui";
import { useCan } from "../context/AppState";
import { useApi } from "../hooks/useApi";
import { ApiError, apiPost } from "../lib/api";
import type { Artifact, Project, TableMapping } from "../lib/types";

const FlowGraph = lazy(() => import("../components/FlowGraph"));

const KIND_COLOR: Record<string, string> = {
  source: "hsl(var(--db-teal))", target: "hsl(var(--db-lava))", source_qualifier: "hsl(var(--info))", filter: "hsl(var(--warning))",
  router: "hsl(var(--warning))", lookup: "hsl(var(--violet))", expression: "hsl(var(--primary))", aggregate: "hsl(var(--cap-keys))",
  join: "hsl(var(--db-orange))", sequence: "hsl(var(--muted-foreground))", update_strategy: "hsl(var(--ai))",
};
const TYPE_LABEL: Record<string, string> = { informatica_xml: "Informatica XML", sql_script: "Oracle SQL", shell_script: "Shell script",
  python_script: "Python script", databricks_sql: "Databricks SQL (migrated)" };

interface Logic { transformation: string; type: string; kind: string; summary: string; description: string; details: Record<string, unknown>; row_affecting: boolean }
interface Mapping { name: string; description: string; nodes: { id: string; label: string; type: string; kind: string; logic_kind: string; summary: string; x: number; y: number; layer: number; row: number; port_count: number }[];
  edges: { id: string; from: string; to: string; field_count: number }[]; logic: Logic[];
  field_lineage: Record<string, { row_path: { transformation: string; kind: string; summary: string }[]; fields: Record<string, { chain: { instance: string; expression: string }[]; sources: string[] }> }> }
interface Statement { operation: string; target: string | null; sources: string[]; columns?: { column: string; expression: string; sources: string[] }[];
  row_logic?: { where: string | null; joins: { table: string; kind: string; condition: string }[]; group_by: string[] }; where?: string; sql: string; error?: string }
interface Parsed { artifact: Artifact; sha256: string; content_source: string; line_count: number; size_bytes: number; content: string;
  analysis: { kind: string; folder?: string; exported?: string; mappings?: Mapping[]; sessions?: { name: string; writers: { target: string; pre_sql: string | null; truncate: boolean }[] }[];
    workflows?: unknown[]; statements?: Statement[]; procedure?: { name: string; parameters: { name: string }[] } | null; reads?: string[]; writes?: string[];
    steps?: Record<string, unknown>[]; cron?: { expression: string } | null; exports?: { name: string; value: string; secret: boolean }[]; constants?: { name: string; value: string; secret: boolean }[];
    http_calls?: { method: string; resolved_url: string }[]; files_written?: { path: string }[]; sql?: { sql: string }[]; imports?: string[]; stats?: Record<string, unknown> };
  explanation: Explanation | null }
interface Explanation { summary: string; business_purpose: string; steps: { name: string; business_meaning: string }[]; business_rules: string[];
  migration_watch_points: string[]; model?: string; created_by?: string; created_at?: string; ungrounded_steps_dropped?: number; cached?: boolean }

function MappingView({ m }: { m: Mapping }) {
  const [sel, setSel] = useState<string | null>(null);
  // snake layout: 5 layers per band so long mappings stay readable in a ~1000 px wide canvas
  const PER = 5;
  const bandRows: number[] = [];
  for (const n of m.nodes) { const b = Math.floor(n.layer / PER); bandRows[b] = Math.max(bandRows[b] ?? 0, n.row + 1); }
  const bandY = bandRows.map((_, i) => bandRows.slice(0, i).reduce((a, r) => a + r * 96 + 70, 0));
  const nodes: GraphNode[] = m.nodes.map((n) => ({ id: n.id, label: n.label, badge: n.type, sub: n.summary, color: KIND_COLOR[n.logic_kind] ?? KIND_COLOR[n.kind] ?? "hsl(var(--primary))",
    x: (n.layer % PER) * 235, y: (bandY[Math.floor(n.layer / PER)] ?? 0) + n.row * 96, focus: n.id === sel }));
  const edges: GraphEdge[] = m.edges.map((e) => ({ id: e.id, source: e.from, target: e.to, label: `${e.field_count} fields`, animated: true }));
  const lg = m.logic.find((l) => l.transformation === sel);
  return (
    <div className="space-y-3">
      <Suspense fallback={<SkeletonCard lines={6} />}><FlowGraph nodes={nodes} edges={edges} height={560} onNodeClick={setSel} /></Suspense>
      {lg && (
        <div className="rounded-lg border border-border bg-card/60 p-3 text-ui-xs" data-testid="node-detail">
          <div className="flex items-center gap-2 font-semibold"><StatusChip status={lg.kind} tone="primary" />{lg.transformation} · {lg.type}</div>
          <div className="mt-1">{lg.summary}</div>
          {lg.description && <div className="mt-1 text-muted-foreground">{lg.description}</div>}
        </div>
      )}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-ui-xs" data-testid="logic-table">
          <thead className="bg-muted/60"><tr><th className="px-2 py-1.5 text-left">Transformation</th><th className="px-2 py-1.5 text-left">Type</th><th className="px-2 py-1.5 text-left">Logic</th><th className="px-2 py-1.5">Rows</th></tr></thead>
          <tbody>
            {m.logic.map((l) => (
              <tr key={l.transformation} className={`cursor-pointer border-t border-border/60 hover:bg-accent ${sel === l.transformation ? "bg-primary/8" : ""}`} onClick={() => setSel(l.transformation)}>
                <td className="px-2 py-1.5 font-mono">{l.transformation}</td><td className="px-2 py-1.5">{l.type}</td>
                <td className="px-2 py-1.5">{l.summary}</td><td className="px-2 py-1.5 text-center">{l.row_affecting ? "filters / reshapes" : "per field"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function FieldLineage({ m }: { m: Mapping }) {
  const targets = Object.keys(m.field_lineage);
  const [t, setT] = useState(targets[0] ?? "");
  const fl = m.field_lineage[t];
  if (!fl) return null;
  return (
    <div className="space-y-3">
      {targets.length > 1 && <Segmented label="Target" value={t} onChange={setT} options={targets.map((x) => ({ value: x, label: x }))} size="sm" />}
      <div className="rounded-lg border border-border bg-card/50 p-3 text-ui-xs">
        <div className="mb-1 font-semibold">Row path into {t}</div>
        <ol className="list-decimal space-y-0.5 pl-5">{[...fl.row_path].reverse().map((r) => <li key={r.transformation}><span className="font-mono">{r.transformation}</span>: {r.summary}</li>)}</ol>
      </div>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-ui-xs" data-testid="field-lineage">
          <thead className="bg-muted/60"><tr><th className="px-2 py-1.5 text-left">Target field</th><th className="px-2 py-1.5 text-left">Source fields</th><th className="px-2 py-1.5 text-left">Expression chain (source → target)</th></tr></thead>
          <tbody>
            {Object.entries(fl.fields).map(([f, d]) => (
              <tr key={f} className="border-t border-border/60 align-top">
                <td className="px-2 py-1.5 font-mono font-semibold">{f}</td>
                <td className="px-2 py-1.5 font-mono text-ui-2xs">{d.sources.join(", ") || "—"}</td>
                <td className="px-2 py-1.5 font-mono text-ui-2xs">{d.chain.length ? d.chain.map((c) => c.expression).join("  ⟶  ") : "pass-through"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SqlView({ p }: { p: Parsed }) {
  const a = p.analysis;
  return (
    <div className="space-y-3">
      {a.procedure && <div className="text-ui-xs">Procedure <span className="font-mono font-semibold">{a.procedure.name}</span>({a.procedure.parameters.map((x) => x.name).join(", ")})</div>}
      <div className="grid gap-2 text-ui-xs sm:grid-cols-2">
        <div><span className="font-semibold">Reads: </span><span className="font-mono">{(a.reads ?? []).join(", ")}</span></div>
        <div><span className="font-semibold">Writes: </span><span className="font-mono">{(a.writes ?? []).join(", ")}</span></div>
      </div>
      {(a.statements ?? []).map((s, i) => (
        <div key={i} className="rounded-lg border border-border bg-card/50 p-3 text-ui-xs" data-testid="statement">
          <div className="font-semibold">{i + 1}. {s.operation} {s.target && <span className="font-mono">{s.target}</span>}</div>
          {s.error && <div className="text-warning">{s.error}</div>}
          {s.row_logic?.where && <div className="mt-1"><span className="text-muted-foreground">WHERE </span><span className="font-mono">{s.row_logic.where}</span></div>}
          {s.where && !s.row_logic && <div className="mt-1"><span className="text-muted-foreground">WHERE </span><span className="font-mono">{s.where}</span></div>}
          {(s.row_logic?.joins ?? []).map((j, k) => <div key={k}><span className="text-muted-foreground">{j.kind} JOIN </span><span className="font-mono">{j.table} ON {j.condition}</span></div>)}
          {!!s.row_logic?.group_by.length && <div><span className="text-muted-foreground">GROUP BY </span><span className="font-mono">{s.row_logic.group_by.join(", ")}</span></div>}
          {!!s.columns?.length && (
            <table className="mt-2 w-full text-ui-2xs">
              <tbody>{s.columns.map((c) => (
                <tr key={c.column} className="border-t border-border/50 align-top"><td className="py-1 pr-2 font-mono font-semibold">{c.column}</td><td className="py-1 pr-2 font-mono">{c.expression}</td><td className="py-1 font-mono text-muted-foreground">{c.sources.join(", ")}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      ))}
    </div>
  );
}

function ScriptView({ p }: { p: Parsed }) {
  const a = p.analysis;
  return (
    <div className="grid gap-3 lg:grid-cols-2 text-ui-xs">
      {a.cron && <div className="rounded-lg border border-border p-3"><span className="font-semibold">Schedule: </span><span className="font-mono">{a.cron.expression}</span></div>}
      {!!a.steps?.length && (
        <div className="rounded-lg border border-border p-3 lg:col-span-2">
          <div className="mb-1 font-semibold">Steps</div>
          <ol className="list-decimal space-y-1 pl-5">{a.steps.map((s, i) => <li key={i} className="font-mono text-ui-2xs">{String(s.kind)}: {String(s.workflow ?? (s.procedures as string[] | undefined)?.join(", ") ?? `${s.operation ?? ""} ${s.args ?? ""}`)}{s.folder ? ` (folder ${s.folder})` : ""}</li>)}</ol>
        </div>
      )}
      {[...(a.exports ?? []), ...(a.constants ?? [])].length > 0 && (
        <div className="rounded-lg border border-border p-3">
          <div className="mb-1 font-semibold">Variables / constants (secrets redacted)</div>
          <ul className="space-y-0.5 font-mono text-ui-2xs">{[...(a.exports ?? []), ...(a.constants ?? [])].map((e) => <li key={e.name}>{e.name} = {e.value} {e.secret && <StatusChip status="redacted" tone="warning" />}</li>)}</ul>
        </div>
      )}
      {!!a.http_calls?.length && <div className="rounded-lg border border-border p-3"><div className="mb-1 font-semibold">HTTP calls</div>{a.http_calls.map((h, i) => <div key={i} className="font-mono text-ui-2xs">{h.method} {h.resolved_url}</div>)}</div>}
      {!!a.files_written?.length && <div className="rounded-lg border border-border p-3"><div className="mb-1 font-semibold">Files written</div>{a.files_written.map((f, i) => <div key={i} className="font-mono text-ui-2xs">{f.path}</div>)}</div>}
      {!!a.sql?.length && <div className="rounded-lg border border-border p-3 lg:col-span-2"><div className="mb-1 font-semibold">Embedded SQL</div>{a.sql.map((s, i) => <div key={i} className="font-mono text-ui-2xs">{s.sql}</div>)}</div>}
    </div>
  );
}

function ExplanationPanel({ p, onDone }: { p: Parsed; onDone: () => void }) {
  const can = useCan("explain_artifact");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [fresh, setFresh] = useState<Explanation | null>(null);
  const e = fresh ?? p.explanation;
  const run = async () => {
    setBusy(true); setErr(null);
    try { setFresh(await apiPost<Explanation>(`/artifacts/${p.artifact.artifact_id}/explain`)); onDone(); }
    catch (x) { setErr(x instanceof ApiError ? x.detail : String(x)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-3" data-testid="explanation">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-ui-xs text-muted-foreground">The model reads the deterministic parse (never the raw file); steps it names must exist in the parse.</div>
        <Button size="sm" variant="violet" icon={busy ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />} disabled={!can || busy} onClick={run} data-testid="explain">
          {e ? "Re-explain" : "Explain in business terms"}
        </Button>
      </div>
      {err && <div className="text-ui-xs text-destructive" role="alert">{err}</div>}
      {e ? (
        <div className="space-y-3 text-ui-sm">
          <p className="font-medium">{e.summary}</p>
          <p className="text-ui-xs text-muted-foreground">{e.business_purpose}</p>
          <ol className="list-decimal space-y-1 pl-5 text-ui-xs">{e.steps.map((s) => <li key={s.name}><span className="font-mono font-semibold">{s.name}</span>: {s.business_meaning}</li>)}</ol>
          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-border p-3"><div className="mb-1 text-ui-2xs font-bold uppercase text-muted-foreground">Business rules</div><ul className="list-disc space-y-0.5 pl-4 text-ui-xs">{e.business_rules.map((r) => <li key={r}>{r}</li>)}</ul></div>
            <div className="rounded-lg border border-warning/40 p-3"><div className="mb-1 text-ui-2xs font-bold uppercase text-warning">Migration watch points</div><ul className="list-disc space-y-0.5 pl-4 text-ui-xs">{e.migration_watch_points.map((r) => <li key={r}>{r}</li>)}</ul></div>
          </div>
          <div className="text-ui-2xs text-muted-foreground">{e.model} · {e.cached ? `cached, by ${e.created_by}` : "just generated"}{e.ungrounded_steps_dropped ? ` · ${e.ungrounded_steps_dropped} ungrounded step(s) dropped` : ""}</div>
        </div>
      ) : <EmptyState compact title="Not explained yet" message={can ? "Generate a business explanation of this artifact." : "An engineer can generate the explanation."} />}
    </div>
  );
}

interface Finding { finding_id: string; category: string; severity: string; title: string; explanation: string; legacy: Record<string, unknown>; migrated: Record<string, unknown>; affected_columns: string[] }
interface Compare { mapping_id: string; uc_table: string; legacy_target: string; findings: Finding[]; summary: Record<string, number>;
  columns: { legacy_column: string; uc_column: string; legacy_rule: string; legacy_chain: string[]; migrated_expression: string | null; status: string }[];
  migrated_chain: { table: string; artifact_id: string; sql: string }[] }

export function CompareView({ mappingId }: { mappingId: string }) {
  const c = useApi<Compare>(`/mappings/${mappingId}/compare`);
  if (c.loading && !c.data) return <SkeletonCard lines={6} />;
  if (!c.data) return <EmptyState title="Comparison unavailable" message={c.degraded_reason ?? c.error?.message} />;
  const d = c.data;
  return (
    <div className="space-y-3" data-testid="compare">
      <div className="flex flex-wrap items-center gap-2 text-ui-xs">
        <SourcePill source={c.source} degraded_reason={c.degraded_reason} />
        <span><span className="font-mono">{d.legacy_target}</span> (legacy) vs <span className="font-mono">{d.uc_table}</span> (migrated): {d.summary.findings} differences, {d.summary.high} high</span>
        <Link to={`/validation?mapping=${mappingId}`} className="text-primary underline">Validate the data →</Link>
      </div>
      {d.findings.map((f) => (
        <div key={f.finding_id} className="rounded-lg border border-border bg-card/60 p-3 text-ui-xs" data-testid="logic-finding">
          <div className="flex flex-wrap items-center gap-2 text-ui-sm font-semibold"><StatusChip status={f.severity} />{f.title}<span className="font-mono text-ui-2xs text-muted-foreground">{f.finding_id}</span></div>
          <div className="mt-1 text-muted-foreground">{f.explanation}</div>
          <div className="mt-2 grid gap-2 md:grid-cols-2">
            <pre className="overflow-x-auto rounded bg-muted/50 p-2 font-mono text-[10.5px]">legacy {JSON.stringify(f.legacy, null, 1)}</pre>
            <pre className="overflow-x-auto rounded bg-muted/50 p-2 font-mono text-[10.5px]">migrated {JSON.stringify(f.migrated, null, 1)}</pre>
          </div>
        </div>
      ))}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-ui-2xs">
          <thead className="bg-muted/60"><tr><th className="px-2 py-1.5 text-left">Legacy</th><th className="px-2 py-1.5 text-left">Legacy rule</th><th className="px-2 py-1.5 text-left">Migrated</th><th className="px-2 py-1.5 text-left">Migrated SQL</th><th className="px-2 py-1.5">Status</th></tr></thead>
          <tbody>{d.columns.map((x) => (
            <tr key={x.uc_column} className="border-t border-border/60 align-top">
              <td className="px-2 py-1 font-mono">{x.legacy_column}</td><td className="px-2 py-1 font-mono">{x.legacy_rule}</td>
              <td className="px-2 py-1 font-mono">{x.uc_column}</td><td className="px-2 py-1 font-mono">{x.migrated_expression ?? "—"}</td>
              <td className="px-2 py-1 text-center"><StatusChip status={x.status} /></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {d.migrated_chain.map((m) => <CodeBlock key={m.table} code={m.sql} title={`${m.table} · ${m.artifact_id}`} maxHeight={200} />)}
    </div>
  );
}

type Tab = "graph" | "lineage" | "explain" | "compare" | "source";

export default function LegacyExplorer() {
  const { artifactId } = useParams();
  const nav = useNavigate();
  const list = useApi<{ artifacts: Artifact[]; projects: Project[] }>("/artifacts");
  const maps = useApi<{ mappings: TableMapping[] }>("/mappings");
  const current = artifactId ?? list.data?.artifacts[1]?.artifact_id ?? null;
  const detail = useApi<Parsed>(current ? `/artifacts/${current}` : null);
  const [tab, setTab] = useState<Tab>("graph");
  const p = detail.data;
  const mapping = useMemo(() => maps.data?.mappings.find((m) => m.legacy_artifact_id === current), [maps.data, current]);
  const mp = p?.analysis.mappings?.[0];
  const isInfa = p?.analysis.kind === "informatica_xml";
  const tabs: { value: Tab; label: string }[] = [
    { value: "graph", label: isInfa ? "Transformation graph" : "Analysis" },
    ...(isInfa ? [{ value: "lineage" as Tab, label: "Field lineage" }] : []),
    { value: "explain", label: "Business explanation" },
    ...(mapping ? [{ value: "compare" as Tab, label: "Legacy vs migrated" }] : []),
    { value: "source", label: "Source" },
  ];
  const groups = (list.data?.projects ?? []).map((pr) => ({ pr, items: (list.data?.artifacts ?? []).filter((a) => a.project_id === pr.project_id) }));
  return (
    <div className="space-y-4">
      <PageHeader title="Legacy logic explorer" icon={<FileCode2 size={18} />} eyebrow="Capability 1 · legacy logic analysis"
        why="Pick an Informatica export, Oracle procedure or batch script: the parser shows its transformation graph and field-level expressions, the model explains it in business terms, and the logic diff shows what the migration changed."
        meta={list} />
      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <Card title="Artifacts" subtitle="UC volume legacy_artifacts + migrated_code" className="h-fit">
          <div className="space-y-3" data-testid="artifact-list">
            {groups.map(({ pr, items }) => (
              <div key={pr.project_id}>
                <div className="mb-1 text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">{pr.project_id} · {pr.project_name}</div>
                <ul className="space-y-1">
                  {items.map((a) => (
                    <li key={a.artifact_id}>
                      <button type="button" onClick={() => { nav(`/legacy/${a.artifact_id}`); setTab("graph"); }} data-testid={`artifact-${a.artifact_id}`}
                        className={`w-full rounded-lg border px-2.5 py-1.5 text-left text-ui-xs hover:bg-accent ${a.artifact_id === current ? "border-primary/60 bg-primary/8" : "border-border/60"}`}>
                        <div className="font-mono font-semibold">{a.file_name}</div>
                        <div className="text-ui-2xs text-muted-foreground">{TYPE_LABEL[a.artifact_type] ?? a.artifact_type} · {a.artifact_id}</div>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </Card>
        <div className="min-w-0">
          {!p && (detail.loading ? <SkeletonCard lines={10} /> : <EmptyState title="Select an artifact" />)}
          {p && (
            <Card testId="artifact-detail"
              title={<span className="font-mono">{p.artifact.file_name}</span>}
              subtitle={`${TYPE_LABEL[p.artifact.artifact_type]} · ${p.artifact.legacy_object} · ${p.line_count} lines · sha ${p.sha256.slice(0, 12)} · ${p.artifact.description}`}
              actions={<><SourcePill source={detail.source} degraded_reason={detail.degraded_reason} />{mapping && <Button size="sm" icon={<GitCompareArrows size={13} />} onClick={() => setTab("compare")}>Compare with {mapping.uc_table}</Button>}</>}>
              <div className="mb-3"><Segmented label="View" value={tab} onChange={setTab} options={tabs} /></div>
              {tab === "graph" && isInfa && mp && <MappingView m={mp} />}
              {tab === "graph" && (p.analysis.kind === "sql") && <SqlView p={p} />}
              {tab === "graph" && (p.analysis.kind === "shell_script" || p.analysis.kind === "python_script") && <ScriptView p={p} />}
              {tab === "lineage" && mp && <FieldLineage m={mp} />}
              {tab === "explain" && <ExplanationPanel p={p} onDone={() => detail.reload()} />}
              {tab === "compare" && mapping && <CompareView mappingId={mapping.mapping_id} />}
              {tab === "source" && <CodeBlock code={p.content} title={`${p.artifact.volume_path} (credentials redacted)`} maxHeight={560} testId="artifact-source" />}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
