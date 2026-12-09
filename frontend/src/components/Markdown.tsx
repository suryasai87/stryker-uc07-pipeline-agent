// Small, safe markdown renderer for model output: headings, lists, paragraphs, tables, fenced code, **bold**, *italic*,
// `code`. Builds React elements only (no HTML strings), so model output can never inject markup.
import { Fragment, ReactNode } from "react";

type Block =
  | { kind: "h"; level: number; text: string }
  | { kind: "ul" | "ol"; items: { text: string; depth: number }[] }
  | { kind: "p"; text: string }
  | { kind: "code"; text: string }
  | { kind: "table"; rows: string[][] }
  | { kind: "hr" };

export function parseBlocks(src: string): Block[] {
  const lines = (src ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out: Block[] = [];
  let para: string[] = [];
  const flush = () => { if (para.length) out.push({ kind: "p", text: para.join(" ") }); para = []; };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!.replace(/\s+$/, "");
    if (/^```/.test(line.trim())) {
      flush();
      const code: string[] = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i]!.trim())) { code.push(lines[i]!); i++; }
      out.push({ kind: "code", text: code.join("\n") });
      continue;
    }
    if (!line.trim()) { flush(); continue; }
    if (/^\s*\|.*\|\s*$/.test(line)) {
      flush();
      const rows: string[][] = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i]!)) {
        const cells = lines[i]!.trim().slice(1, -1).split("|").map((c) => c.trim());
        if (!cells.every((c) => /^:?-{2,}:?$/.test(c))) rows.push(cells);
        i++;
      }
      i--;
      out.push({ kind: "table", rows });
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line.trim());
    if (h) { flush(); out.push({ kind: "h", level: h[1]!.length, text: h[2]! }); continue; }
    if (/^(-{3,}|\*{3,})$/.test(line.trim())) { flush(); out.push({ kind: "hr" }); continue; }
    const li = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(line);
    if (li) {
      flush();
      const kind = /\d/.test(li[2]!) ? "ol" : "ul";
      const depth = Math.min(2, Math.floor(li[1]!.length / 2));
      const last = out[out.length - 1];
      if (last && last.kind === kind) last.items.push({ text: li[3]!, depth });
      else out.push({ kind, items: [{ text: li[3]!, depth }] });
      continue;
    }
    para.push(line.trim());
  }
  flush();
  return out;
}

export function renderInline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    if (t.startsWith("**")) out.push(<strong key={k++} className="font-semibold text-foreground">{renderInline(t.slice(2, -2))}</strong>);
    else if (t.startsWith("`")) out.push(<code key={k++} className="rounded bg-muted px-1 py-px font-mono text-[0.9em] text-primary-strong">{t.slice(1, -1)}</code>);
    else out.push(<em key={k++}>{t.slice(1, -1)}</em>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text, className = "" }: { text: string; className?: string }) {
  const blocks = parseBlocks(text);
  return (
    <div className={`space-y-2.5 text-ui-sm leading-relaxed ${className}`} data-testid="markdown">
      {blocks.map((b, i) => {
        if (b.kind === "h") return <div key={i} className={`font-bold text-foreground ${b.level <= 2 ? "text-ui-md" : "text-ui-sm"} pt-1`}>{renderInline(b.text)}</div>;
        if (b.kind === "p") return <p key={i}>{renderInline(b.text)}</p>;
        if (b.kind === "hr") return <hr key={i} className="border-border" />;
        if (b.kind === "code") return <pre key={i} className="overflow-x-auto rounded-lg border border-border bg-muted/60 p-3 font-mono text-ui-xs">{b.text}</pre>;
        if (b.kind === "table") {
          const [head, ...body] = b.rows;
          return (
            <div key={i} className="overflow-x-auto rounded-lg border border-border">
              <table className="w-full text-ui-xs">
                {head && <thead className="bg-muted/60"><tr>{head.map((c, j) => <th key={j} className="px-2 py-1.5 text-left font-semibold">{renderInline(c)}</th>)}</tr></thead>}
                <tbody>{body.map((r, ri) => <tr key={ri} className="border-t border-border/60">{r.map((c, j) => <td key={j} className="px-2 py-1.5 align-top">{renderInline(c)}</td>)}</tr>)}</tbody>
              </table>
            </div>
          );
        }
        const Tag = b.kind === "ol" ? "ol" : "ul";
        return (
          <Tag key={i} className={`space-y-1 pl-5 ${b.kind === "ol" ? "list-decimal" : "list-disc"}`}>
            {b.items.map((it, j) => <li key={j} style={{ marginLeft: it.depth * 14 }}><Fragment>{renderInline(it.text)}</Fragment></li>)}
          </Tag>
        );
      })}
    </div>
  );
}
