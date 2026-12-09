import { Check, Copy } from "lucide-react";
import { useState } from "react";

/** One-click copy of a text block. */
export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" aria-label={label} title={label} data-testid="copy-button"
      onClick={async () => { try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1400); } catch { /* clipboard blocked */ } }}
      className="inline-flex items-center gap-1 rounded-md border border-border bg-card/70 px-1.5 py-0.5 text-ui-2xs font-semibold text-muted-foreground hover:text-foreground">
      {done ? <Check size={11} /> : <Copy size={11} />}{done ? "Copied" : label}
    </button>
  );
}

/** SQL / code block with a copy button. */
export function CodeBlock({ code, title, maxHeight = 260, testId = "code-block" }: { code: string; title?: string; maxHeight?: number; testId?: string }) {
  return (
    <div className="overflow-hidden rounded-lg border border-border bg-muted/40" data-testid={testId}>
      <div className="flex items-center justify-between border-b border-border/70 px-2.5 py-1">
        <span className="text-ui-2xs font-bold uppercase tracking-wider text-muted-foreground">{title ?? "SQL"}</span>
        <CopyButton text={code} />
      </div>
      <pre className="overflow-auto p-2.5 font-mono text-[11.5px] leading-relaxed text-foreground/90" style={{ maxHeight }}>{code}</pre>
    </div>
  );
}

/** Compact JSON-ish value table for result rows. */
export function RowsTable({ rows, max = 12 }: { rows: Record<string, unknown>[]; max?: number }) {
  if (!rows?.length) return <div className="text-ui-xs text-muted-foreground">No rows.</div>;
  const cols = Object.keys(rows[0]!);
  return (
    <div className="overflow-x-auto rounded-lg border border-border" data-testid="rows-table">
      <table className="w-full text-ui-2xs">
        <thead className="bg-muted/60"><tr>{cols.map((c) => <th key={c} className="whitespace-nowrap px-2 py-1 text-left font-semibold">{c}</th>)}</tr></thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => (
            <tr key={i} className="border-t border-border/50">{cols.map((c) => <td key={c} className="whitespace-nowrap px-2 py-1 font-mono">{fmtCell(r[c])}</td>)}</tr>
          ))}
        </tbody>
      </table>
      {rows.length > max && <div className="border-t border-border/50 px-2 py-1 text-ui-2xs text-muted-foreground">{rows.length - max} more rows</div>}
    </div>
  );
}

export function fmtCell(v: unknown): string {
  if (v === null || v === undefined) return "NULL";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toLocaleString("en-US", { maximumFractionDigits: 4 });
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}
