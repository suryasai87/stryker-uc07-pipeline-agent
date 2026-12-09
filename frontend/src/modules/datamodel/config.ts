// Presentation defaults shared by every adapter: Databricks products (badges + legend) and the medallion swimlanes.
// An adapter may pass its own lanes; these cover the usual lakehouse layout (bronze → silver → gold → ML + Lakebase).
import type { ErLane, ErProduct } from "./types";

export const PRODUCTS: Record<string, ErProduct> = {
  "unity-catalog": { key: "unity-catalog", label: "Unity Catalog", role: "Governed tables, comments, permissions and lineage for every analytical layer" },
  "delta-lake": { key: "delta-lake", label: "Delta Lake", role: "Open table format of the medallion layers" },
  lakebase: { key: "lakebase", label: "Lakebase", role: "Managed Postgres for the app's transactional state and audit trail" },
  mlflow: { key: "mlflow", label: "MLflow", role: "Experiments, registered models in Unity Catalog and their explainability outputs" },
  genie: { key: "genie", label: "Genie", role: "Natural-language questions over governed views and KPI semantics" },
  "databricks-apps": { key: "databricks-apps", label: "Databricks Apps", role: "The app itself: reads governed views, writes only its own state" },
  databricks: { key: "databricks", label: "Databricks", role: "The platform boundary" },
  snowflake: { key: "snowflake", label: "Snowflake", role: "External governed data foundation (read in place)" },
};

/** Products the legend explains, in order. */
export const LEGEND_PRODUCTS = ["unity-catalog", "delta-lake", "lakebase", "mlflow", "genie", "databricks-apps"];

export const MEDALLION_LANES: ErLane[] = [
  { id: "bronze", title: "Bronze", tag: "SAP extracts", hue: 22, sat: 78, products: ["unity-catalog", "delta-lake"],
    meaning: "SAP ECC extracts as landed by the CDC ingest", storage: "Unity Catalog Delta tables" },
  { id: "silver", title: "Silver", tag: "migrated SQL", hue: 214, sat: 22, products: ["unity-catalog", "delta-lake"],
    meaning: "Conformed tables built by the migrated Databricks SQL", storage: "Unity Catalog Delta tables" },
  { id: "gold", title: "Gold", tag: "migrated targets", hue: 40, sat: 88, products: ["unity-catalog", "delta-lake"],
    meaning: "Targets that replace the Oracle DW tables", storage: "Unity Catalog Delta tables" },
  { id: "legacy", title: "Legacy snapshot", tag: "read-only export", hue: 263, sat: 55, products: ["unity-catalog"],
    meaning: "Oracle DW targets exported once for parallel-run validation", storage: "Unity Catalog Delta tables" },
  { id: "catalog", title: "Estate catalog", tag: "what the agent knows", hue: 200, sat: 60, products: ["unity-catalog"],
    meaning: "Projects, artifacts, consumers and legacy-to-migrated mappings", storage: "Unity Catalog Delta tables" },
  { id: "lineage", title: "UC lineage", tag: "snapshot", hue: 190, sat: 45, products: ["unity-catalog"],
    meaning: "System lineage of the schema, copied by the lineage-sync job", storage: "Unity Catalog Delta tables" },
  { id: "lakebase", title: "Lakebase", tag: "operational", hue: 183, sat: 70, products: ["lakebase"],
    meaning: "Agent runs, validation runs, tickets, history, outbox and roles", storage: "Lakebase Postgres (production branch)" },
];

/** A lane for a layer the defaults do not know (kept neutral so it never looks like a status colour). */
export function fallbackLane(id: string): ErLane {
  return { id, title: id.charAt(0).toUpperCase() + id.slice(1), tag: "layer", hue: 220, sat: 10, products: ["unity-catalog"],
    meaning: "", storage: "" };
}
