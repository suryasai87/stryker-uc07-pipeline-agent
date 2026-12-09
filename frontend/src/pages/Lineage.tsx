import { GitFork } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import type { GraphEdge, GraphNode } from "../components/FlowGraph";
import { PageHeader } from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";
import { StatusChip } from "../components/StatusChip";
import { Segmented } from "../components/ui";
import { useApi } from "../hooks/useApi";
import type { LineageEdge, LineageNode } from "../lib/types";

const FlowGraph = lazy(() => import("../components/FlowGraph"));

export const LAYER_COLOR: Record<string, string> = {
  sap: "hsl(var(--db-teal))", legacy: "hsl(var(--cap-legacy))", bronze: "hsl(var(--db-orange))", silver: "hsl(var(--muted-foreground))",
  gold: "hsl(var(--cap-keys))", catalog: "hsl(var(--info))", consumer: "hsl(var(--db-lava))", lineage: "hsl(var(--info))",
};
const EVIDENCE_LABEL: Record<string, string> = {
  informatica_xml: "Informatica XML", sql_script: "Oracle SQL", shell_script: "shell script", python_script: "Python script",
  migration_mapping: "migration mapping", asset_catalog: "asset catalog", uc_system_lineage: "UC system lineage",
  uc_lineage_snapshot: "UC lineage snapshot", parsed_migrated_code: "parsed migrated SQL",
};

interface Overview { nodes: number; edges: number; column_edges: number; by_kind: Record<string, number>; edges_by_evidence: Record<string, number>;
  uc_lineage: { status: string; source: string | null; reason: string | null; table_edges: number; column_edges: number };
  focusable: { id: string; label: string; kind: string; layer: string; project: string | null }[] }
interface Sub { focus: LineageNode; nodes: LineageNode[]; edges: LineageEdge[]; upstream: { id: string; kind: string; label: string; hops: number }[];
  downstream: { id: string; kind: string; label: string; hops: number }[]; evidence_sources: string[]; uc_lineage: Overview["uc_lineage"] }
interface ColLineage { column: string; upstream: { column: string; from: string; hops: number; evidence: string[] }[];
  downstream: { column: string; from: string; hops: number; evidence: string[] }[]; consumers: { asset_id: string; via: string; column_specific: boolean }[] }

export default function Lineage() {
  const [params, setParams] = useSearchParams();
  const focus = params.get("ref") ?? "uc:gold_sales_order_fact";
  const [direction, setDirection] = useState<"both" | "up" | "down">("both");
  const [depth, setDepth] = useState("3");
  const [sel, setSel] = useState<string | null>(null);
  const [col, setCol] = useState("");
  const ov = useApi<Overview>("/lineage/overview");
  const g = useApi<Sub>(`/lineage/graph?ref=${encodeURIComponent(focus)}&direction=${direction}&depth=${depth}`);
  const focusTable = g.data?.focus.kind === "table" ? g.data.focus.label : null;
  const tableCols = useApi<{ table: string; columns: string[] }[]>("/keys/tables");
  const cols = tableCols.data?.find((t) => t.table === focusTable)?.columns ?? [];
  const cl = useApi<ColLineage>(focusTable && col ? `/lineage/column?table=${focusTable}&column=${col}` : null);

  const nodes: GraphNode[] = useMemo(() => (g.data?.nodes ?? []).map((n) => ({
    id: n.id, label: n.label.length > 34 ? n.label.slice(0, 33) + "…" : n.label, badge: `${n.kind.replace(/_/g, " ")}${n.project ? ` · ${n.project}` : ""}`,
    sub: n.description?.slice(0, 80), color: LAYER_COLOR[n.layer] ?? "hsl(var(--primary))", x: n.x ?? 0, y: n.y ?? 0, focus: n.id === g.data?.focus.id || n.id === sel,
  })), [g.data, sel]);
  const edges: GraphEdge[] = useMemo(() => (g.data?.edges ?? []).map((e) => ({
    id: `${e.from}->${e.to}`, source: e.from, target: e.to, label: e.kind, dashed: e.kind === "replaced_by" || e.kind === "migrated_to" || e.kind === "snapshot_export",
    color: e.evidence.some((x) => x.startsWith("uc_")) ? "hsl(var(--db-teal))" : e.evidence.includes("informatica_xml") || e.evidence.includes("sql_script") ? "hsl(var(--cap-legacy))" : undefined,
  })), [g.data]);
  const selNode = g.data?.nodes.find((n) => n.id === sel);
  const ul = ov.data?.uc_lineage;
  return (
    <div className="space-y-4">
      <PageHeader title="Lineage graph" icon={<GitFork size={18} />} eyebrow="Capability 2 · data lineage"
        why="Upstream sources and downstream dependents of any table, pipeline, Informatica mapping or report, joined from the parsed legacy artifacts, the migrated SQL, the asset catalog and Unity Catalog lineage."
        meta={g} />
      <Card testId="lineage-controls">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-ui-xs">
            <span className="font-semibold">Focus</span>
            <select name="focus" aria-label="Lineage focus node" value={focus} onChange={(e) => { setParams({ ref: e.target.value }); setSel(null); setCol(""); }}
              className="h-8 max-w-[24rem] rounded-lg border border-border bg-card px-2 text-ui-xs" data-testid="lineage-focus">
              {(ov.data?.focusable ?? []).map((n) => <option key={n.id} value={n.id}>{n.layer} · {n.label}</option>)}
            </select>
          </label>
          <Segmented label="Direction" value={direction} onChange={setDirection} options={[{ value: "up", label: "Upstream" }, { value: "both", label: "Both" }, { value: "down", label: "Downstream" }]} size="sm" />
          <label className="flex items-center gap-2 text-ui-xs"><span className="font-semibold">Depth</span>
            <select name="depth" aria-label="Lineage depth" value={depth} onChange={(e) => setDepth(e.target.value)} className="h-8 rounded-lg border border-border bg-card px-2 text-ui-xs">
              {[1, 2, 3, 4, 5, 6].map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </label>
          {ul && (
            <span className="ml-auto text-ui-2xs text-muted-foreground" data-testid="uc-lineage-status">
              Unity Catalog lineage: <StatusChip status={ul.status} tone={ul.status === "unavailable" ? "warning" : "success"} /> {ul.table_edges} table / {ul.column_edges} column edges
              {ul.reason ? ` · ${ul.reason}` : ""}
            </span>
          )}
        </div>
      </Card>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Card className="!p-2">
          {g.data ? <Suspense fallback={<SkeletonCard lines={8} />}><FlowGraph nodes={nodes} edges={edges} height={600} onNodeClick={setSel} /></Suspense>
            : g.loading ? <SkeletonCard lines={8} /> : <EmptyState title="No lineage" message={g.error?.message ?? g.degraded_reason} />}
        </Card>
        <div className="space-y-3">
          {selNode && (
            <Card title={selNode.label} subtitle={`${selNode.kind} · ${selNode.layer}${selNode.project ? ` · ${selNode.project}` : ""}`} testId="lineage-node">
              <div className="space-y-1 text-ui-xs">
                {selNode.description && <p>{selNode.description}</p>}
                {selNode.criticality && <StatusChip status={selNode.criticality} />}
                <button type="button" className="text-primary underline" onClick={() => { setParams({ ref: selNode.id }); setSel(null); setCol(""); }}>Focus on this node</button>
              </div>
            </Card>
          )}
          <Card title="Upstream" subtitle={`${g.data?.upstream.length ?? 0} nodes`}>
            <ul className="max-h-48 space-y-0.5 overflow-y-auto text-ui-2xs" data-testid="upstream">{(g.data?.upstream ?? []).map((u) => <li key={u.id} className="flex justify-between gap-2"><span className="font-mono">{u.label}</span><span className="text-muted-foreground">{u.kind} · {u.hops} hop</span></li>)}</ul>
          </Card>
          <Card title="Downstream" subtitle={`${g.data?.downstream.length ?? 0} nodes`}>
            <ul className="max-h-48 space-y-0.5 overflow-y-auto text-ui-2xs" data-testid="downstream">{(g.data?.downstream ?? []).map((u) => <li key={u.id} className="flex justify-between gap-2"><span className="font-mono">{u.label}</span><span className="text-muted-foreground">{u.kind} · {u.hops} hop</span></li>)}</ul>
          </Card>
          <Card title="Evidence" subtitle="Which sources support the edges shown">
            <div className="flex flex-wrap gap-1.5">{(g.data?.evidence_sources ?? []).map((e) => <StatusChip key={e} status={e} tone="info" label={EVIDENCE_LABEL[e] ?? e} />)}</div>
          </Card>
          {focusTable && (
            <Card title="Column lineage" subtitle={`Pick a column of ${focusTable}`} testId="column-lineage">
              <select name="column" aria-label="Column" value={col} onChange={(e) => setCol(e.target.value)} className="mb-2 h-8 w-full rounded-lg border border-border bg-card px-2 text-ui-xs" data-testid="lineage-column">
                <option value="">Choose a column…</option>
                {cols.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              {cl.data && (
                <div className="space-y-2 text-ui-2xs">
                  <div><div className="font-semibold">Upstream columns</div>{cl.data.upstream.map((u) => <div key={u.column} className="font-mono">{u.column} <span className="text-muted-foreground">({u.evidence.map((e) => EVIDENCE_LABEL[e] ?? e).join(", ")})</span></div>)}</div>
                  <div><div className="font-semibold">Downstream columns</div>{cl.data.downstream.length ? cl.data.downstream.map((u) => <div key={u.column} className="font-mono">{u.column}</div>) : <span className="text-muted-foreground">none</span>}</div>
                  <div><div className="font-semibold">Consumers</div>{cl.data.consumers.map((c, i) => <div key={i}><span className="font-mono">{c.asset_id}</span> via {c.via} {c.column_specific ? "(column-confirmed)" : "(whole table)"}</div>)}</div>
                </div>
              )}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
