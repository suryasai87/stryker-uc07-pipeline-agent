// UC07 adapter: GET /api/data-model payload → ErModel. Tolerant by design: the full payload carries domains,
// relationships, primary keys and the architecture; an older or partial payload still produces a model, with the
// missing parts derived client-side (and flagged in `derived` so the UI can say so). Never throws.
import { MEDALLION_LANES, fallbackLane } from "./config";
import type {
  ErArchEdge, ErArchNode, ErColumn, ErDomain, ErEnd, ErFact, ErLane, ErModel, ErRelationship, ErTable,
} from "./types";

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => (v && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const str = (v: unknown, d = ""): string => (typeof v === "string" ? v : typeof v === "number" && Number.isFinite(v) ? String(v) : d);
const num = (v: unknown): number | null => {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim() && Number.isFinite(Number(v))) return Number(v);
  return null;
};

/** Plain-language names where the table name alone reads badly (everything else is humanized). */
export const TABLE_LABELS: Record<string, string> = {
  bronze_sap_kna1: "SAP customer master (KNA1)", bronze_sap_vbak: "SAP sales order header (VBAK)", bronze_sap_vbap: "SAP sales order item (VBAP)",
  bronze_sap_mara: "SAP material master (MARA)", bronze_sap_mchb: "SAP batch stock (MCHB)", bronze_sap_bseg: "SAP accounting lines (BKPF/BSEG)",
  bronze_fx_rates: "Exchange rates (TCURR)", silver_customer: "Customer (cleansed)", silver_sales_order_line: "Sales order line",
  silver_batch_stock: "Batch stock", silver_gl_line: "GL line (signed)", gold_customer_dim: "Customer dimension",
  gold_sales_order_fact: "Sales order fact", gold_inventory_daily: "Daily on-hand", gold_gl_balance: "Monthly GL balance",
  legacy_w_customer_d: "Legacy W_CUSTOMER_D", legacy_w_sales_order_f: "Legacy W_SALES_ORDER_F", legacy_w_sales_order_err: "Legacy W_SALES_ORDER_ERR",
  legacy_w_inventory_daily_f: "Legacy W_INVENTORY_DAILY_F", legacy_w_gl_balance_f: "Legacy W_GL_BALANCE_F",
  catalog_projects: "Projects", catalog_artifacts: "Artifacts", catalog_assets: "Registered consumers", catalog_asset_dependencies: "Consumer dependencies",
  catalog_table_mapping: "Table mappings", catalog_column_mapping: "Column mappings", uc_table_lineage: "UC table lineage", uc_column_lineage: "UC column lineage",
  agent_runs: "Agent runs + steps", validation_runs: "Validation runs", tickets: "Discrepancy tickets", ticket_history: "Ticket history",
  artifact_explanations: "Artifact explanations", outbox: "Notification outbox", role_grants: "Role grants", role_audit: "Role audit", schema_migrations: "Migrations",
};

export function humanize(name: string): string {
  const s = name.replace(/^(raw|dim|fact|mapa)_/, "").replace(/_/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : name;
}

const LANE_ORDER = MEDALLION_LANES.map((l) => l.id);

export function laneOf(schema: string, layer?: string): string {
  const l = `${layer || ""} ${schema}`.toLowerCase();
  if (/lakebase/.test(l)) return "lakebase";
  for (const id of ["bronze", "silver", "gold", "legacy", "catalog", "lineage"]) if (l.includes(id)) return id;
  if (/(^|\s)ml/.test(l) || l.includes("explainab")) return "ml";
  return (layer || schema.split("_")[0] || "other").toLowerCase();
}

const firstSentence = (s: string) => {
  const m = /^(.+?[.;])(\s|$)/.exec(s.trim());
  return (m ? m[1] : s).trim();
};

/** `*_id` leading column → key (the same rule as the backend's infer_primary_key). */
export function inferPrimaryKey(columns: { name: string }[]): string[] {
  const c = columns[0]?.name ?? "";
  return /^[a-z0-9_]*_id$/.test(c) ? [c] : [];
}

/** "schema.table.col" | "schema.table.(a,b)" | "table.col" → end (table resolved against the known ids). */
export function parseEnd(s: string, known?: Set<string>): ErEnd {
  const raw = String(s ?? "").trim();
  let table: string;
  let columns: string[];
  const m = /^(.+)\.\(([^)]*)\)$/.exec(raw);
  if (m) {
    table = m[1];
    columns = m[2].split(",").map((c) => c.trim()).filter(Boolean);
  } else {
    const i = raw.lastIndexOf(".");
    table = i > 0 ? raw.slice(0, i) : raw;
    columns = i > 0 ? [raw.slice(i + 1)] : [];
  }
  if (known && !known.has(table)) {
    const hit = [...known].filter((k) => k.endsWith(`.${table}`));
    if (hit.length === 1) table = hit[0];
  }
  return { table, columns };
}

interface RawTable { o: Obj; schema: string; layer: string; store: "uc" | "lakebase" }

function collectTables(p: Obj): { raw: RawTable[]; schemaComment: Map<string, string>; schemaFull: Map<string, string>; lbSchema: string; lbTier: string } {
  const raw: RawTable[] = [];
  const schemaComment = new Map<string, string>();
  const schemaFull = new Map<string, string>();
  const schemas = p.schemas;
  let nested = false;
  if (Array.isArray(schemas)) {
    for (const s of schemas) {
      const so = obj(s);
      const name = str(so.name) || str(so.schema) || str(so.layer);
      if (!name) continue;
      if (str(so.comment)) schemaComment.set(name, str(so.comment));
      if (str(so.full_name)) schemaFull.set(name, str(so.full_name));
      if (Array.isArray(so.tables)) {
        nested = true;
        for (const t of so.tables) raw.push({ o: obj(t), schema: name, layer: str(so.layer) || str(obj(t).layer), store: "uc" });
      }
    }
  } else if (schemas && typeof schemas === "object") {
    for (const [k, v] of Object.entries(schemas as Obj)) schemaComment.set(k, typeof v === "string" ? v : str(obj(v).comment));
  }
  if (!nested) {
    const flat: [string | undefined, unknown][] = Array.isArray(p.tables) ? p.tables.map((t) => [undefined, t])
      : Object.entries(obj(p.tables));
    for (const [key, t] of flat) {
      const o = obj(t);
      const id = str(o.table) || key || "";
      const schema = str(o.schema) || (id.includes(".") ? id.split(".").slice(-2, -1)[0] : "");
      if (!schema) continue;
      raw.push({ o: key && !str(o.table) ? { ...o, table: key } : o, schema, layer: str(o.layer), store: "uc" });
    }
  }
  const lb = p.lakebase;
  const lbo = obj(lb);
  const lbSchema = Array.isArray(lb) ? "app" : str(lbo.schema, "app");
  for (const t of Array.isArray(lb) ? lb : arr(lbo.tables)) raw.push({ o: obj(t), schema: lbSchema, layer: "lakebase", store: "lakebase" });
  return { raw, schemaComment, schemaFull, lbSchema, lbTier: str(lbo.tier) };
}

function toTable(r: RawTable, derivedPk: { v: boolean }): ErTable | null {
  const o = r.o;
  const full = str(o.full_name);
  const tableField = str(o.table);
  let name = str(o.name) || (tableField.includes(".") ? tableField.split(".").pop()! : tableField) || (full ? full.split(".").pop()! : "");
  if (name.includes(".")) name = name.split(".").pop()!;
  if (!name) return null;
  const id = r.store === "uc" && tableField.includes(".") ? tableField : `${r.schema}.${name}`;
  const columns: ErColumn[] = arr(o.columns).map((c) => {
    const co = obj(c);
    return { name: str(co.name) || str(co.column), type: str(co.type) || str(co.data_type) || "?", comment: str(co.comment),
      pk: co.primary_key === true, nullable: typeof co.nullable === "boolean" ? co.nullable : null };
  }).filter((c) => c.name);
  let pk = arr(o.primary_key).map(String).filter((c) => columns.some((x) => x.name === c));
  let pkSource: ErTable["pkSource"] = null;
  if (pk.length) pkSource = o.primary_key_source === "declared" || o.primary_key_source === "inferred" ? o.primary_key_source : "api";
  else if (columns.some((c) => c.pk)) { pk = columns.filter((c) => c.pk).map((c) => c.name); pkSource = "api"; }
  else { pk = inferPrimaryKey(columns); pkSource = pk.length ? "derived" : null; if (pk.length) derivedPk.v = true; }
  for (const c of columns) c.pk = pk.includes(c.name);
  return {
    id, name, label: TABLE_LABELS[name] ?? humanize(name), schema: r.schema, fullName: full || id,
    lane: r.store === "lakebase" ? "lakebase" : laneOf(r.schema, r.layer), domain: str(o.domain), store: r.store,
    comment: str(o.comment), rowCount: num(o.row_count) ?? num(o.rows), primaryKey: pk, pkSource,
    producer: str(o.producer) || null, columns,
  };
}

/**
 * FKs by key names (fallback only): a `*_id` column points at the table that owns that key. When several tables lead
 * with the same `*_id`, the owner is the one named after it (`scenario_id` → `dim_scenario`), else the single `dim_`.
 */
function deriveRelationships(tables: ErTable[]): ErRelationship[] {
  const owners = new Map<string, ErTable[]>();
  for (const t of tables) if (t.primaryKey.length === 1) owners.set(t.primaryKey[0], [...(owners.get(t.primaryKey[0]) ?? []), t]);
  const canonical = (col: string): ErTable | undefined => {
    const list = owners.get(col) ?? [];
    if (list.length <= 1) return list[0];
    const stem = col.replace(/_id$/, "");
    const named = list.find((o) => o.name.replace(/^(dim|fact|raw|mapa)_/, "") === stem);
    if (named) return named;
    const dims = list.filter((o) => o.name.startsWith("dim_"));
    return dims.length === 1 ? dims[0] : undefined;
  };
  const out: ErRelationship[] = [];
  for (const t of tables) {
    for (const c of t.columns) {
      if (!/_id$/.test(c.name)) continue;
      const owner = canonical(c.name);
      if (!owner || owner.id === t.id) continue;
      out.push({ id: `drel-${out.length + 1}`, from: { table: t.id, columns: [c.name] }, to: { table: owner.id, columns: [c.name] },
        label: c.name, kind: "derived" });
    }
  }
  return out;
}

function deriveArchitecture(tables: ErTable[], lanes: ErLane[]): { nodes: ErArchNode[]; edges: ErArchEdge[] } {
  const uc = lanes.filter((l) => l.id !== "lakebase");
  const count = (id: string) => tables.filter((t) => t.lane === id);
  const node = (l: ErLane, col: number, row: number, kind: ErArchNode["kind"]): ErArchNode => {
    const ts = count(l.id);
    const rows = ts.every((t) => t.rowCount !== null) ? ts.reduce((n, t) => n + (t.rowCount ?? 0), 0) : null;
    return { id: l.id, label: l.title, sub: l.tag, kind, zone: "inside", col, row, lane: l.id, products: l.products, logo: null,
      mono: l.title.slice(0, 2), summary: l.meaning, facts: [{ label: "Tables", value: String(ts.length) }], items: [],
      tables: ts.length, rows, targets: [] };
  };
  const nodes = uc.map((l, i) => node(l, i + 1, 0, "layer"));
  const lb = lanes.find((l) => l.id === "lakebase");
  const edges: ErArchEdge[] = uc.slice(1).map((l, i) => ({ id: `darch-${uc[i].id}-${l.id}`, from: uc[i].id, to: l.id, label: "feeds", kind: "flow" }));
  if (lb) {
    const anchor = uc.find((l) => l.id === "gold") ?? uc[uc.length - 1];
    nodes.push(node(lb, anchor ? uc.indexOf(anchor) + 1 : 1, 1, "store"));
    if (anchor) edges.push({ id: `darch-lakebase-${anchor.id}`, from: "lakebase", to: anchor.id, label: "operational state", kind: "publish" });
  }
  return { nodes, edges };
}

/** Normalise the /api/data-model payload (envelope `data`, or the envelope itself) into the generic ErModel. */
export function toErModel(payload: unknown): ErModel {
  let p = obj(payload);
  if (!("schemas" in p) && !("tables" in p) && "data" in p) p = obj(p.data);
  const { raw, schemaComment, schemaFull, lbSchema, lbTier } = collectTables(p);
  const derivedPk = { v: false };
  const seen = new Set<string>();
  const tables: ErTable[] = [];
  for (const r of raw) {
    const t = toTable(r, derivedPk);
    if (t && !seen.has(t.id)) { seen.add(t.id); tables.push(t); }
  }
  const known = new Set(tables.map((t) => t.id));
  const byId = new Map(tables.map((t) => [t.id, t]));

  // lanes (in medallion order, then anything unknown)
  const laneIds = [...new Set(tables.map((t) => t.lane))].sort((a, b) => {
    const ia = LANE_ORDER.indexOf(a), ib = LANE_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
  });
  const lanes: ErLane[] = laneIds.map((id) => {
    const base = MEDALLION_LANES.find((l) => l.id === id) ?? fallbackLane(id);
    const schema = tables.find((t) => t.lane === id)?.schema ?? "";
    const comment = schemaComment.get(schema);
    const storage = id === "lakebase" ? `Lakebase · ${lbSchema}${lbTier ? ` (${lbTier})` : ""}` : schemaFull.get(schema) || schema || base.storage;
    return { ...base, meaning: comment ? firstSentence(comment) : base.meaning, storage };
  });

  // domains: declared by the payload, else derived one per layer
  let derivedDomains = false;
  let domains: ErDomain[] = [];
  const placed = new Set<string>();
  for (const d of arr(p.domains)) {
    const o = obj(d);
    const id = str(o.id) || str(o.name);
    if (!id || domains.some((x) => x.id === id)) continue;
    const ts = arr(o.tables).map(String).filter((t) => known.has(t) && !placed.has(t));
    ts.forEach((t) => placed.add(t));
    domains.push({ id, name: str(o.name) || id, summary: str(o.summary) || str(o.comment), tables: ts });
  }
  // tables the payload did not place: their own `domain` field if it names a domain, else a per-layer domain
  for (const t of tables) {
    if (placed.has(t.id)) continue;
    let d = domains.find((x) => x.id === t.domain);
    if (!d) {
      derivedDomains = true;
      const lane = lanes.find((l) => l.id === t.lane)!;
      const id = `layer:${t.lane}`;
      d = domains.find((x) => x.id === id);
      if (!d) {
        d = { id, name: t.lane === "lakebase" ? `Lakebase · ${lbSchema}` : `${lane.title} · ${t.schema}`, summary: lane.meaning, tables: [] };
        domains.push(d);
      }
    }
    d.tables.push(t.id);
    placed.add(t.id);
  }
  domains = domains.filter((d) => d.tables.length > 0);
  for (const d of domains) for (const t of d.tables) byId.get(t)!.domain = d.id;

  // relationships: declared, else derived by key names
  const cols = new Map(tables.map((t) => [t.id, new Set(t.columns.map((c) => c.name))]));
  const okEnd = (e: ErEnd) => known.has(e.table) && e.columns.length > 0 && e.columns.every((c) => cols.get(e.table)!.has(c));
  let relationships: ErRelationship[] = arr(p.relationships).map((x, i): ErRelationship | null => {
    if (Array.isArray(x)) {
      const [f, t, label] = x.map((v) => str(v));
      return { id: `rel-${i + 1}`, from: parseEnd(f, known), to: parseEnd(t, known), label, kind: "" };
    }
    const o = obj(x);
    const from = str(o.from_table) ? { table: str(o.from_table), columns: arr(o.from_columns).map(String) } : parseEnd(str(o.from), known);
    const to = str(o.to_table) ? { table: str(o.to_table), columns: arr(o.to_columns).map(String) } : parseEnd(str(o.to), known);
    return { id: str(o.id) || `rel-${i + 1}`, from, to, label: str(o.label), kind: str(o.kind) };
  }).filter((r): r is ErRelationship => !!r && okEnd(r.from) && okEnd(r.to));
  const derivedRels = !Array.isArray(p.relationships);
  if (derivedRels) relationships = deriveRelationships(tables);

  // architecture: declared, else one node per layer
  const a = obj(p.architecture);
  let nodes: ErArchNode[] = arr(a.nodes).map((n, i): ErArchNode | null => {
    const o = obj(n);
    const id = str(o.id);
    if (!id) return null;
    const kind = (["external", "layer", "store", "service", "consumer"].includes(str(o.kind)) ? str(o.kind) : "service") as ErArchNode["kind"];
    const zone = str(o.zone) === "outside" || kind === "external" ? "outside" : "inside";
    const label = str(o.label) || id;
    const facts: ErFact[] = arr(o.facts).map((f) => ({ label: str(obj(f).label), value: str(obj(f).value) })).filter((f) => f.label && f.value);
    const lane = str(o.lane);
    return {
      id, label, sub: str(o.vendor) || str(o.sub) || str(o.schema), kind, zone,
      col: num(o.col) ?? (zone === "outside" ? 0 : i + 1), row: num(o.row) ?? 0,
      lane: lane && laneIds.includes(lane) ? lane : null,
      products: arr(o.products).map(String), logo: str(o.logo) || null,
      mono: str(o.mono) || label.replace(/[^A-Za-z ]/g, "").split(/\s+/).map((w) => w[0] ?? "").join("").slice(0, 2).toUpperCase(),
      summary: str(o.summary), facts, items: arr(o.items).map((v) => str(v)).filter(Boolean),
      tables: num(o.tables), rows: num(o.rows), targets: arr(o.targets).map(String).filter((t) => known.has(t)),
    };
  }).filter((n): n is ErArchNode => !!n);
  const nodeIds = new Set(nodes.map((n) => n.id));
  let edges: ErArchEdge[] = arr(a.edges).map((e, i) => {
    const o = obj(e);
    return { id: str(o.id) || `arch-${i + 1}`, from: str(o.from), to: str(o.to), label: str(o.label), kind: str(o.kind) || "flow" };
  }).filter((e) => nodeIds.has(e.from) && nodeIds.has(e.to) && e.from !== e.to);
  const derivedArch = nodes.length === 0;
  if (derivedArch) ({ nodes, edges } = deriveArchitecture(tables, lanes));

  return {
    title: str(a.title) || "Data model — architecture to columns",
    boundary: str(a.boundary) || "Databricks",
    boundaryNote: "Unity Catalog governs every layer · the app writes only its own state",
    tables, domains, relationships, lanes, architecture: { nodes, edges },
    derived: { domains: derivedDomains, relationships: derivedRels, architecture: derivedArch, primaryKeys: derivedPk.v },
    footnote: "Synthetic migration estate (Stryker-style O2C / INV / FGL) · logical foreign keys are documented, not enforced",
  };
}
