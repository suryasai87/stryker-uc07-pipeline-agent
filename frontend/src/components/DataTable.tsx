import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { ReactNode, useMemo, useState } from "react";
import { formatValue, FormatKind } from "../lib/format";
import { EmptyState } from "./EmptyState";

export interface Column<T> {
  key: string;
  header: ReactNode;
  /** Custom cell. Defaults to formatValue(row[key], format). */
  render?: (row: T) => ReactNode;
  format?: FormatKind;
  align?: "left" | "right" | "center";
  /** Monospace (ids, numbers). Numeric formats are mono by default. */
  mono?: boolean;
  sortable?: boolean;
  /** Value used for sorting (defaults to row[key]). */
  sortValue?: (row: T) => string | number | boolean | null | undefined;
  width?: number | string;
  /** Tooltip / title for the header */
  title?: string;
}

const ALIGN = { left: "text-left", right: "text-right", center: "text-center" } as const;
const NUMERIC: FormatKind[] = ["pct", "pts", "num", "num1", "compact", "hours", "minutes", "duration", "days"];

/** Sortable table: sticky header, mono numerics, optional row click, empty state. */
export function DataTable<T extends object>({ columns, rows, rowKey, onRowClick, initialSort, maxHeight = 480, empty, dense = false, selectedKey, caption, testId = "data-table" }: {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T, index: number) => string;
  onRowClick?: (row: T) => void;
  initialSort?: { key: string; dir: "asc" | "desc" };
  maxHeight?: number | string;
  empty?: ReactNode;
  dense?: boolean;
  selectedKey?: string | null;
  caption?: string;
  testId?: string;
}) {
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" } | null>(initialSort ?? null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col) return rows;
    const get = col.sortValue ?? ((r: T) => (r as Record<string, unknown>)[col.key] as string | number | null | undefined);
    const out = [...rows];
    out.sort((a, b) => {
      const va = get(a), vb = get(b);
      const na = va === null || va === undefined || va === "", nb = vb === null || vb === undefined || vb === "";
      if (na && nb) return 0;
      if (na) return 1; // nulls last in both directions
      if (nb) return -1;
      const cmp = typeof va === "number" && typeof vb === "number" ? va - vb : String(va).localeCompare(String(vb), undefined, { numeric: true });
      return sort.dir === "asc" ? cmp : -cmp;
    });
    return out;
  }, [rows, sort, columns]);

  if (!rows.length) return <>{empty ?? <EmptyState compact title="No rows" message="Nothing matches the current filters." />}</>;

  const toggle = (key: string) =>
    setSort((s) => (!s || s.key !== key ? { key, dir: "desc" } : s.dir === "desc" ? { key, dir: "asc" } : null));

  const pad = dense ? "px-2.5 py-1.5" : "px-3 py-2";
  return (
    <div className="overflow-auto rounded-lg border border-border/80" style={{ maxHeight }} data-testid={testId}>
      <table className="w-full border-collapse text-ui-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead className="sticky top-0 z-[1] bg-card/95 backdrop-blur">
          <tr>
            {columns.map((c) => {
              const sortable = c.sortable !== false;
              const active = sort?.key === c.key;
              const align = c.align ?? (c.format && NUMERIC.includes(c.format) ? "right" : "left");
              return (
                <th key={c.key} scope="col" title={c.title} style={{ width: c.width }}
                  aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : undefined}
                  className={`${pad} whitespace-nowrap border-b border-border text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground ${ALIGN[align]}`}>
                  {sortable ? (
                    <button type="button" onClick={() => toggle(c.key)} className={`inline-flex items-center gap-1 hover:text-foreground ${align === "right" ? "flex-row-reverse" : ""}`}>
                      {c.header}
                      {active ? (sort!.dir === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />) : <ArrowUpDown size={11} className="opacity-40" />}
                    </button>
                  ) : c.header}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r, i) => {
            const k = rowKey(r, i);
            const sel = selectedKey != null && selectedKey === k;
            return (
              <tr key={k} data-testid="data-row"
                onClick={onRowClick ? () => onRowClick(r) : undefined}
                onKeyDown={onRowClick ? (e) => { if (e.key === "Enter") onRowClick(r); } : undefined}
                tabIndex={onRowClick ? 0 : undefined}
                className={`border-b border-border/50 last:border-0 ${onRowClick ? "cursor-pointer hover:bg-accent/60 focus-visible:bg-accent/60" : ""} ${sel ? "bg-primary/10" : ""}`}>
                {columns.map((c) => {
                  const numeric = !!c.format && NUMERIC.includes(c.format);
                  const align = c.align ?? (numeric ? "right" : "left");
                  const mono = c.mono ?? numeric;
                  return (
                    <td key={c.key} className={`${pad} ${ALIGN[align]} ${mono ? "font-mono tabular-nums" : ""} align-middle`}>
                      {c.render ? c.render(r) : formatValue((r as Record<string, unknown>)[c.key], c.format ?? "text")}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
