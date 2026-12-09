import { Bot, Database, ExternalLink, FileCode2, GitFork, KeyRound, Layers, ListChecks, Radar, ScanSearch, ShieldCheck, Sparkles, Users, Workflow, Wrench } from "lucide-react";
import { Link } from "react-router-dom";
import { Card } from "../components/Card";
import FlowDiagram, { FlowEdge, FlowNode } from "../components/FlowDiagram";
import { PageHeader } from "../components/PageHeader";
import { StatusChip } from "../components/StatusChip";
import { useAppState } from "../context/AppState";
import { useApi } from "../hooks/useApi";
import { date } from "../lib/format";
import type { Project, TableMapping } from "../lib/types";

const PRIMARY = "hsl(var(--primary))";
const VIOLET = "hsl(var(--cap-legacy))";
const TEAL = "hsl(var(--db-teal))";
const LAVA = "hsl(var(--db-lava))";
const IC = { size: 15 };

const NODES: FlowNode[] = [
  { id: "art", x: 20, y: 40, step: 1, title: "Legacy artifacts", subtitle: "Informatica XML · SQL · scripts", icon: <FileCode2 {...IC} />, accent: VIOLET },
  { id: "vol", x: 250, y: 40, step: 2, title: "UC volumes", subtitle: "legacy_artifacts · migrated_code", icon: <Layers {...IC} />, accent: VIOLET },
  { id: "parse", x: 480, y: 40, step: 3, title: "Deterministic parsers", subtitle: "XML graph · sqlglot · AST", icon: <ScanSearch {...IC} />, accent: VIOLET },
  { id: "sap", x: 20, y: 235, step: 4, title: "SAP ECC", subtitle: "KNA1 · VBAK/VBAP · MCHB · BSEG", icon: <Database {...IC} />, accent: TEAL },
  { id: "medal", x: 250, y: 235, step: 5, title: "Bronze → Silver → Gold", subtitle: "migrated Databricks SQL", icon: <Workflow {...IC} />, accent: TEAL },
  { id: "legacy", x: 480, y: 235, step: 6, title: "Legacy snapshot + catalog", subtitle: "Oracle DW export · consumers", icon: <Database {...IC} />, accent: TEAL },
  { id: "lin", x: 480, y: 430, step: 7, title: "Unity Catalog lineage", subtitle: "system.access + snapshot job", icon: <GitFork {...IC} />, accent: TEAL },
  { id: "tools", x: 710, y: 40, step: 8, title: "Read-only tools", subtitle: "10 typed tools · budgets", icon: <Wrench {...IC} />, accent: PRIMARY },
  { id: "agent", x: 940, y: 40, step: 9, title: "Claude agent loop", subtitle: "databricks-claude-sonnet-5", icon: <Bot {...IC} />, accent: PRIMARY },
  { id: "ground", x: 940, y: 235, step: 10, title: "Grounding validator", subtitle: "only tool-returned ids · 1 repair", icon: <ShieldCheck {...IC} />, accent: PRIMARY },
  { id: "lb", x: 940, y: 430, step: 11, title: "Lakebase", subtitle: "runs · steps · tickets · history", icon: <Database {...IC} />, accent: LAVA },
  { id: "users", x: 710, y: 430, step: 12, title: "Engineers & stewards", subtitle: "confirm → ticket workflow", icon: <Users {...IC} />, accent: LAVA },
];

const EDGES: FlowEdge[] = [
  { from: "art", to: "vol", color: VIOLET, dots: 2, label: "export" },
  { from: "vol", to: "parse", color: VIOLET, dots: 2 },
  { from: "parse", to: "tools", color: VIOLET, dots: 2, label: "graph + rules" },
  { from: "sap", to: "medal", color: TEAL, dots: 2, label: "CDC" },
  { from: "medal", to: "legacy", color: TEAL, dots: 2, label: "compare" },
  { from: "legacy", to: "tools", fromSide: "right", toSide: "left", color: TEAL, dots: 3, label: "SQL (read-only)" },
  { from: "medal", to: "lin", fromSide: "bottom", toSide: "left", color: TEAL, dots: 2, label: "lineage events" },
  { from: "lin", to: "tools", fromSide: "right", toSide: "bottom", color: TEAL, dots: 2 },
  { from: "tools", to: "agent", color: PRIMARY, dots: 2, label: "results = data" },
  { from: "agent", to: "ground", fromSide: "bottom", toSide: "top", color: PRIMARY, dots: 3, label: "final_answer" },
  { from: "ground", to: "lb", fromSide: "bottom", toSide: "top", color: LAVA, dots: 2, label: "persist" },
  { from: "lb", to: "users", fromSide: "left", toSide: "right", color: LAVA, dots: 2, label: "trace + findings" },
  { from: "users", to: "agent", fromSide: "top", toSide: "left", color: PRIMARY, dots: 2, dashed: true, label: "prompt" },
];

const STEPS: [string, string, string][] = [
  ["1–3", "Read the legacy logic", "PowerCenter XML exports, Oracle procedures and batch scripts sit in a Unity Catalog volume. Parsers turn them into a transformation graph with field-level expressions, filters, lookups and aggregations."],
  ["4–7", "Know the migrated estate", "SAP extracts land in bronze; the migrated Databricks SQL builds silver and gold. A snapshot of the legacy Oracle targets and a catalog of pipelines, notebooks and reports sit beside it, with Unity Catalog lineage."],
  ["8–10", "Agent proposes, code checks", "Claude calls read-only tools (logic diff, lineage, key profiling, impact, validation SQL). Its final answer may only cite ids the tools returned in this run: the server validates that and allows one repair round."],
  ["11–12", "Humans decide", "Runs and every step persist in Lakebase. A finding becomes a discrepancy ticket only after the user confirms a signed, one-use preview; stewards triage, approve or override, and verify against a re-run check."],
];

const CAPS = [
  { to: "/legacy", icon: FileCode2, title: "Legacy logic analysis", text: "Informatica XML, SQL and scripts explained, plus a legacy-vs-migrated logic diff.", tone: "text-cap-legacy" },
  { to: "/lineage", icon: GitFork, title: "Data lineage", text: "Upstream sources and downstream dependents, table and column level.", tone: "text-cap-lineage" },
  { to: "/keys", icon: KeyRound, title: "Key validation", text: "Natural / composite keys, duplicates and table grain, profiled on the warehouse.", tone: "text-cap-keys" },
  { to: "/impact", icon: Radar, title: "Impact analysis", text: "Affected tables, pipelines, notebooks and reporting layers with paths.", tone: "text-cap-impact" },
  { to: "/validation", icon: ListChecks, title: "Automated validation", text: "Generated SQL checks legacy vs migrated, with discrepancies highlighted.", tone: "text-info" },
];

interface Overview { projects: Project[]; counts: { artifacts: number; assets: number; table_mappings: number; assets_by_type: Record<string, number> };
  mappings: TableMapping[]; validation: { mapping_id: string; status: string; checks_failed: number; checks_total: number; created_at: string }[];
  tickets: Record<string, number>; runs: Record<string, number> }
interface Resources { host: string | null; groups: { title: string; items: { label: string; value: string; url: string | null }[] }[]; note: string | null }

function WhereItRuns() {
  const r = useApi<Resources>("/platform/resources");
  const groups = r.data?.groups ?? [];
  if (!groups.length) return null;
  return (
    <Card title="Where it runs" subtitle={r.data?.note ?? undefined} testId="where-it-runs" delay={3}>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        {groups.map((g) => (
          <div key={g.title} className="rounded-lg border border-border/80 bg-card/40 p-3">
            <div className="mb-1.5 text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">{g.title}</div>
            <ul className="space-y-1.5">
              {g.items.map((it) => (
                <li key={it.label} className="text-ui-xs">
                  <div className="text-muted-foreground">{it.label}</div>
                  {it.url ? (
                    <a href={it.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 break-all font-mono text-ui-2xs text-primary hover:underline">
                      {it.value}<ExternalLink size={10} />
                    </a>
                  ) : <span className="break-all font-mono text-ui-2xs">{it.value}</span>}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

export default function HowItWorks() {
  const { identityKey } = useAppState();
  const ov = useApi<Overview>("/overview", [identityKey]);
  const d = ov.data;
  return (
    <div className="space-y-5">
      <PageHeader title="How It Works" icon={<Sparkles size={18} />} eyebrow="Use case 07 · EDT Delivery"
        why="An AI agent that reads the legacy Informatica logic, traces lineage, validates keys and data, and explains the impact of every change across the Order-to-Cash, Inventory and Finance projects."
        meta={ov} />
      <Card className="!p-3" testId="flow-card"><FlowDiagram nodes={NODES} edges={EDGES} width={1160} height={530} /></Card>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {STEPS.map(([n, t, txt], i) => (
          <Card key={n} delay={i}>
            <div className="font-mono text-ui-2xs text-primary">{n}</div>
            <div className="text-ui-sm font-bold">{t}</div>
            <div className="mt-1 text-ui-xs leading-relaxed text-muted-foreground">{txt}</div>
          </Card>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5" data-testid="capabilities">
        {CAPS.map((c) => (
          <Link key={c.to} to={c.to} className="glass card-hover rounded-xl p-4">
            <c.icon size={18} className={c.tone} />
            <div className="mt-2 text-ui-sm font-bold">{c.title}</div>
            <div className="mt-1 text-ui-xs text-muted-foreground">{c.text}</div>
          </Link>
        ))}
      </div>
      {d && (
        <Card title="The migration estate" subtitle={`${d.counts.artifacts} legacy / migrated artifacts · ${d.counts.assets} registered consumers · ${d.counts.table_mappings} table mappings`} delay={2}>
          <div className="grid gap-3 lg:grid-cols-3">
            {d.projects.map((p) => {
              const maps = d.mappings.filter((m) => m.project_id === p.project_id);
              return (
                <div key={p.project_id} className="rounded-lg border border-border/80 p-3" data-testid={`project-${p.project_id}`}>
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-ui-sm font-bold">{p.project_id} · {p.project_name}</div>
                    <StatusChip status={p.status} />
                  </div>
                  <div className="mt-1 text-ui-xs text-muted-foreground">{p.description}</div>
                  <div className="mt-2 text-ui-2xs text-muted-foreground">{p.legacy_platform} · folder <span className="font-mono">{p.legacy_folder}</span> · cut-over {date(p.go_live_date)}</div>
                  <ul className="mt-2 space-y-1">
                    {maps.map((m) => {
                      const v = d.validation.find((x) => x.mapping_id === m.mapping_id);
                      return (
                        <li key={m.mapping_id} className="flex items-center justify-between gap-2 text-ui-2xs">
                          <span className="font-mono">{m.legacy_table} → {m.uc_table}</span>
                          {v ? <StatusChip status={v.status} label={`${v.checks_failed}/${v.checks_total} failing`} /> : <span className="text-muted-foreground">not validated yet</span>}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              );
            })}
          </div>
        </Card>
      )}
      <WhereItRuns />
    </div>
  );
}
