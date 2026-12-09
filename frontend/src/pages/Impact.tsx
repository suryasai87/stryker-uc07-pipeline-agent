import { ArrowRight, BarChart3, BookOpen, Database, Radar, Workflow } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";
import { StatusChip } from "../components/StatusChip";
import { Segmented } from "../components/ui";
import { useApi } from "../hooks/useApi";

type Kind = "column" | "table" | "transformation" | "asset";
interface Targets { columns: string[]; tables: string[]; transformations: { id: string; type: string; summary: string }[]; assets: { id: string; name: string; type: string }[];
  scenarios: { label: string; kind: Kind; target: string }[] }
interface Item { id: string; name: string; type: string; project: string; owner: string; criticality: string; hops: number; path: string[]; confidence: string; severity: string; cross_project: boolean; explanation: string }
interface Result { change: { kind: string; target: string; transformation?: string; mapping?: string; logic?: string; migrated_by?: string }; start_columns: string[]; affected_columns: string[];
  tables: { id: string; layer: string; project: string | null; hops: number; path: string[]; affected_columns: string[]; explanation: string }[];
  pipelines: Item[]; notebooks: Item[]; reporting: Item[]; projects: string[]; cross_project: boolean; summary: Record<string, number> }

const CONF_LABEL: Record<string, string> = { column: "column-confirmed", table: "whole table", upstream_asset: "via upstream asset", other_columns: "other columns only" };

function Path({ path }: { path: string[] }) {
  return (
    <span className="flex flex-wrap items-center gap-1 font-mono text-ui-2xs text-muted-foreground">
      {path.map((p, i) => <span key={i} className="flex items-center gap-1">{i > 0 && <ArrowRight size={10} />}<span className={i === path.length - 1 ? "text-foreground" : ""}>{p}</span></span>)}
    </span>
  );
}

function Section({ title, icon, items, testId }: { title: string; icon: React.ReactNode; items: Item[]; testId: string }) {
  return (
    <Card title={<span className="flex items-center gap-2">{icon}{title}<span className="font-mono text-ui-2xs text-muted-foreground">{items.length}</span></span>} testId={testId}>
      {items.length === 0 ? <div className="text-ui-xs text-muted-foreground">Nothing affected.</div> : (
        <ul className="space-y-2">{items.map((x) => (
          <li key={x.id} className="rounded-lg border border-border bg-card/50 p-2.5" data-testid="impact-item">
            <div className="flex flex-wrap items-center gap-2 text-ui-xs">
              <StatusChip status={x.severity} /><span className="font-mono font-semibold">{x.id}</span><span className="font-semibold">{x.name}</span>
              <span className="text-muted-foreground">{x.type} · {x.project} · {x.owner}</span>
              <StatusChip status={x.criticality} /><StatusChip status={x.confidence} label={CONF_LABEL[x.confidence] ?? x.confidence} />
              {x.cross_project && <StatusChip status="cross-project" tone="violet" />}
            </div>
            <div className="mt-1"><Path path={x.path} /></div>
            <div className="mt-1 text-ui-2xs text-muted-foreground">{x.explanation}</div>
          </li>
        ))}</ul>
      )}
    </Card>
  );
}

export default function Impact() {
  const t = useApi<Targets>("/impact/targets");
  const [kind, setKind] = useState<Kind>("column");
  const [target, setTarget] = useState("gold_sales_order_fact.customer_key");
  const r = useApi<Result>(target ? `/impact?kind=${kind}&target=${encodeURIComponent(target)}` : null);
  const options: { value: string; label: string }[] = !t.data ? [] : kind === "column" ? t.data.columns.map((c) => ({ value: c, label: c }))
    : kind === "table" ? t.data.tables.map((c) => ({ value: c, label: c }))
    : kind === "transformation" ? t.data.transformations.map((c) => ({ value: c.id, label: `${c.id} (${c.type})` }))
    : t.data.assets.map((a) => ({ value: a.id, label: `${a.id} ${a.name} (${a.type})` }));
  const d = r.data;
  return (
    <div className="space-y-4">
      <PageHeader title="Impact analysis" icon={<Radar size={18} />} eyebrow="Capability 4 · impact of a change"
        why="Pick a column, table, legacy transformation or asset you plan to change: every affected table, pipeline, notebook and reporting asset is listed with the path that connects it and whether the dependency is confirmed at column level."
        meta={r} />
      <Card testId="impact-controls">
        <div className="flex flex-wrap items-center gap-3">
          <Segmented label="Change kind" value={kind} onChange={(k) => { setKind(k); setTarget(""); }}
            options={[{ value: "column", label: "Column" }, { value: "table", label: "Table" }, { value: "transformation", label: "Legacy transformation" }, { value: "asset", label: "Asset" }]} />
          <select name="target" aria-label="Change target" value={target} onChange={(e) => setTarget(e.target.value)} className="h-8 min-w-[18rem] rounded-lg border border-border bg-card px-2 text-ui-xs" data-testid="impact-target">
            <option value="">Choose…</option>
            {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </div>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {(t.data?.scenarios ?? []).map((s) => (
            <button key={s.label} type="button" onClick={() => { setKind(s.kind); setTarget(s.target); }} data-testid="impact-scenario"
              className={`rounded-full border px-2.5 py-1 text-ui-2xs ${target === s.target ? "border-primary bg-primary/10 text-primary" : "border-border hover:bg-accent"}`}>{s.label}</button>
          ))}
        </div>
      </Card>
      {!target && <EmptyState title="Pick a change" message="Choose a column, table, transformation or asset above, or one of the scenarios." />}
      {target && r.loading && !d && <SkeletonCard lines={8} />}
      {d && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" data-testid="impact-summary">
            {[["Tables", d.summary.tables, <Database key="d" size={15} />], ["Pipelines / jobs", d.summary.pipelines, <Workflow key="w" size={15} />],
              ["Notebooks", d.summary.notebooks, <BookOpen key="b" size={15} />], ["Reporting", d.summary.reporting, <BarChart3 key="c" size={15} />],
              ["High severity", d.summary.high, <Radar key="r" size={15} />]].map(([label, n, icon]) => (
              <Card key={String(label)}><div className="flex items-center gap-2 text-ui-xs text-muted-foreground">{icon}{label}</div><div className="mt-1 font-mono text-ui-2xl font-bold">{String(n)}</div></Card>
            ))}
          </div>
          <Card title="What changes" subtitle={d.change.logic ? `${d.change.mapping}.${d.change.transformation}: ${d.change.logic}` : `${d.change.kind} ${d.change.target}`}>
            <div className="space-y-1 text-ui-xs">
              <div>Projects affected: {d.projects.map((p) => <StatusChip key={p} status={p} tone="primary" className="mr-1" />)} {d.cross_project && <StatusChip status="cross-project impact" tone="violet" />}</div>
              {!!d.affected_columns.length && <div><span className="font-semibold">Columns carrying the change: </span><span className="font-mono text-ui-2xs">{d.affected_columns.join(", ")}</span></div>}
              {d.change.migrated_by && <div>Migrated by <span className="font-mono">{d.change.migrated_by}</span>. <Link to="/lineage" className="text-primary underline">Open lineage</Link></div>}
            </div>
          </Card>
          <Card title={`Tables (${d.tables.length})`} testId="impact-tables">
            <ul className="space-y-1.5">{d.tables.map((x) => (
              <li key={x.id} className="text-ui-xs"><span className="font-mono font-semibold">{x.id}</span> <span className="text-muted-foreground">{x.layer}{x.project ? ` · ${x.project}` : ""}</span>
                {!!x.affected_columns.length && <span className="ml-1 font-mono text-ui-2xs text-cap-impact">{x.affected_columns.join(", ")}</span>}<div><Path path={x.path} /></div></li>
            ))}</ul>
          </Card>
          <div className="grid gap-4 xl:grid-cols-3">
            <Section title="Pipelines & jobs" icon={<Workflow size={15} />} items={d.pipelines} testId="impact-pipelines" />
            <Section title="Notebooks" icon={<BookOpen size={15} />} items={d.notebooks} testId="impact-notebooks" />
            <Section title="Reporting layer" icon={<BarChart3 size={15} />} items={d.reporting} testId="impact-reporting" />
          </div>
        </>
      )}
    </div>
  );
}
