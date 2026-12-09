import { KeyRound, Play } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Card } from "../components/Card";
import { CodeBlock, RowsTable } from "../components/Code";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { SkeletonCard } from "../components/Skeleton";
import { StatusChip } from "../components/StatusChip";
import { Button } from "../components/ui";
import { useApi } from "../hooks/useApi";

interface TableInfo { table: string; layer: string; comment: string; columns: string[]; declared_grain: string[] }
interface Candidate { columns: string[]; distinct: number; null_rows: number; rows: number; duplicate_rows: number; unique: boolean; uniqueness_pct: number | null; declared: boolean }
interface Profile { table: string; row_count: number; declared_grain: string[]; declared_grain_source: string; grain_status: string; inferred_key: string[] | null;
  candidates: Candidate[]; duplicates: { key: string[]; duplicate_groups: number; top_groups: Record<string, unknown>[]; varying_columns: { column: string; groups_varying: number; of_groups: number }[];
    sample_rows: Record<string, unknown>[]; explanation: string } | null; sql: { purpose: string; sql: string }[]; duration_ms: number; status?: string; reason?: string }

export default function KeyValidation() {
  const [params, setParams] = useSearchParams();
  const table = params.get("table") ?? "gold_inventory_daily";
  const [picked, setPicked] = useState<string[]>([]);
  const [candidate, setCandidate] = useState<string | null>(null);
  const tables = useApi<TableInfo[]>("/keys/tables");
  const prof = useApi<Profile>(`/keys/profile?table=${table}${candidate ? `&candidate=${encodeURIComponent(candidate)}` : ""}`);
  const info = tables.data?.find((t) => t.table === table);
  const p = prof.data;
  const layers = ["gold", "silver", "bronze", "legacy"];
  return (
    <div className="space-y-4">
      <PageHeader title="Key validation" icon={<KeyRound size={18} />} eyebrow="Capability 3 · keys, duplicates and grain"
        why="Profile the natural and composite keys of any table on the SQL warehouse: is the declared grain intact, where are the duplicates, and which columns differ inside them (CDC versions, batch rows, join fan-out)?"
        meta={prof} />
      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <Card title="Tables" subtitle="Declared grain from the table mappings / migration design" className="h-fit">
          <div className="space-y-3" data-testid="key-tables">
            {layers.map((l) => (
              <div key={l}>
                <div className="mb-1 text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">{l}</div>
                {(tables.data ?? []).filter((t) => t.layer === l).map((t) => (
                  <button key={t.table} type="button" onClick={() => { setParams({ table: t.table }); setPicked([]); setCandidate(null); }}
                    className={`mb-1 block w-full rounded-lg border px-2.5 py-1.5 text-left text-ui-xs hover:bg-accent ${t.table === table ? "border-primary/60 bg-primary/8" : "border-border/60"}`}>
                    <div className="font-mono font-semibold">{t.table}</div>
                    <div className="truncate text-ui-2xs text-muted-foreground">grain: {t.declared_grain.join(", ") || "undeclared"}</div>
                  </button>
                ))}
              </div>
            ))}
          </div>
        </Card>
        <div className="min-w-0 space-y-4">
          {info && (
            <Card title="Test another composite key" subtitle="Tick columns and profile them as an extra candidate">
              <div className="flex flex-wrap gap-1.5">
                {info.columns.map((c) => (
                  <label key={c} className={`inline-flex cursor-pointer items-center gap-1 rounded-full border px-2 py-0.5 text-ui-2xs ${picked.includes(c) ? "border-primary bg-primary/10" : "border-border"}`}>
                    <input type="checkbox" name={`cand-${c}`} className="sr-only" checked={picked.includes(c)} onChange={() => setPicked((x) => x.includes(c) ? x.filter((y) => y !== c) : [...x, c])} />
                    <span className="font-mono">{c}</span>
                  </label>
                ))}
              </div>
              <div className="mt-2"><Button size="sm" variant="primary" icon={<Play size={12} />} disabled={!picked.length} onClick={() => setCandidate(picked.join(","))} data-testid="profile-candidate">Profile ({picked.join(", ") || "pick columns"})</Button></div>
            </Card>
          )}
          {prof.loading && !p && <SkeletonCard lines={8} />}
          {p?.status === "unavailable" && <EmptyState title="Key profiling needs the SQL warehouse" message={p.reason} />}
          {p && p.candidates && (
            <>
              <Card testId="key-profile" title={<span className="flex items-center gap-2"><span className="font-mono">{p.table}</span><StatusChip status={p.grain_status} /></span>}
                subtitle={`${p.row_count} rows · declared grain (${p.declared_grain.join(", ") || "none"}) from ${p.declared_grain_source} · inferred unique key: ${p.inferred_key?.join(", ") ?? "none"} · ${p.duration_ms} ms`}>
                <div className="overflow-x-auto rounded-lg border border-border">
                  <table className="w-full text-ui-xs" data-testid="candidates">
                    <thead className="bg-muted/60"><tr><th className="px-2 py-1.5 text-left">Candidate key</th><th className="px-2 py-1.5 text-right">Distinct</th><th className="px-2 py-1.5 text-right">Null rows</th><th className="px-2 py-1.5 text-right">Duplicate rows</th><th className="px-2 py-1.5 text-right">Unique %</th><th className="px-2 py-1.5">Verdict</th></tr></thead>
                    <tbody>{p.candidates.map((c) => (
                      <tr key={c.columns.join(",")} className={`border-t border-border/60 ${c.declared ? "bg-primary/5" : ""}`}>
                        <td className="px-2 py-1.5 font-mono">{c.columns.join(", ")}{c.declared && <span className="ml-1.5 text-ui-2xs text-primary">declared grain</span>}</td>
                        <td className="px-2 py-1.5 text-right font-mono">{c.distinct}</td><td className="px-2 py-1.5 text-right font-mono">{c.null_rows}</td>
                        <td className={`px-2 py-1.5 text-right font-mono ${c.duplicate_rows ? "text-destructive" : ""}`}>{c.duplicate_rows}</td>
                        <td className="px-2 py-1.5 text-right font-mono">{c.uniqueness_pct ?? "—"}</td>
                        <td className="px-2 py-1.5 text-center"><StatusChip status={c.unique ? "unique" : "not unique"} tone={c.unique ? "success" : c.declared ? "danger" : "neutral"} /></td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              </Card>
              {p.duplicates && (
                <Card title={`Duplicates on (${p.duplicates.key.join(", ")})`} subtitle={p.duplicates.explanation} testId="duplicates">
                  <div className="grid gap-4 lg:grid-cols-2">
                    <div>
                      <div className="mb-1 text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">Top duplicate groups</div>
                      <RowsTable rows={p.duplicates.top_groups} />
                    </div>
                    <div>
                      <div className="mb-1 text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">Columns that differ inside the groups</div>
                      <ul className="space-y-1.5">{p.duplicates.varying_columns.map((v) => (
                        <li key={v.column} className="text-ui-xs">
                          <div className="flex justify-between"><span className="font-mono">{v.column}</span><span className="text-muted-foreground">{v.groups_varying}/{v.of_groups} groups</span></div>
                          <div className="mt-0.5 h-1.5 rounded bg-muted"><div className="h-1.5 rounded bg-cap-keys" style={{ width: `${(100 * v.groups_varying) / Math.max(1, v.of_groups)}%` }} /></div>
                        </li>
                      ))}{!p.duplicates.varying_columns.length && <li className="text-ui-xs text-muted-foreground">Rows are identical: exact duplicates.</li>}</ul>
                    </div>
                  </div>
                  <div className="mt-3"><div className="mb-1 text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">Sample rows of the top groups</div><RowsTable rows={p.duplicates.sample_rows} max={10} /></div>
                </Card>
              )}
              <Card title="SQL that produced this profile" subtitle="Read-only statements on the SQL warehouse">
                <div className="space-y-2">{p.sql.map((s) => <CodeBlock key={s.purpose} code={s.sql} title={s.purpose} maxHeight={150} />)}</div>
              </Card>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
