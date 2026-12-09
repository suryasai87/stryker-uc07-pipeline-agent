// Public surface of the data-model explorer module (see README.md). No index.tsx on purpose: App.tsx lazy-loads
// frontend/src/modules/*/index.tsx as concept pages, and this module is a component, not a page.
export { ErExplorer } from "./ErExplorer";
export type { ErExplorerProps } from "./ErExplorer";
export { toErModel, humanize, inferPrimaryKey, parseEnd, TABLE_LABELS } from "./adapter";
export { MEDALLION_LANES, PRODUCTS } from "./config";
export { layoutEr, focusOf, gridOf } from "./layout";
export type { ErLayout } from "./layout";
export { LEVELS, LEVEL_META } from "./types";
export type {
  ErArchEdge, ErArchNode, ErColumn, ErDomain, ErEnd, ErFocus, ErLane, ErLevel, ErModel, ErRelationship, ErTable,
} from "./types";
