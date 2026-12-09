export type Tone = "success" | "warning" | "danger" | "info" | "neutral" | "violet" | "primary";

const TONE: Record<Tone, string> = {
  success: "bg-success/12 text-success border-success/35",
  warning: "bg-warning/12 text-warning border-warning/40",
  danger: "bg-destructive/12 text-destructive border-destructive/40",
  info: "bg-info/12 text-info border-info/35",
  neutral: "bg-muted text-muted-foreground border-border",
  violet: "bg-violet/15 text-violet border-violet/40",
  primary: "bg-primary/12 text-primary border-primary/40",
};

// Common statuses across the gold tables → tone. Anything else is neutral unless a tone is passed.
const AUTO: Record<string, Tone> = {
  PASS: "success", FAIL: "danger", ERROR: "warning", PASSED: "success", FAILED: "danger", RUNNING: "info", QUEUED: "neutral",
  COMPLETED: "success", TRIAGED: "info", IN_PROGRESS: "violet", RESOLVED: "primary", VERIFIED: "success", OPEN: "warning",
  SIMULATED: "neutral", SENT: "success", MIGRATED_VALIDATING: "info", MIGRATED_PARALLEL_RUN: "violet", DISCREPANCY: "danger",
  CONSISTENT: "success", TIER_1: "danger", TIER_2: "warning", TIER_3: "neutral", COLUMN: "danger", TABLE: "warning",
  OTHER_COLUMNS: "neutral", UPSTREAM_ASSET: "info", HOLDS: "success", VIOLATED: "danger", UNDECLARED: "neutral",
  DRAFT: "neutral", IN_REVIEW: "info", READY_FOR_SAP: "primary", SAP_POSTED: "violet", IN_TRANSIT: "violet", RECEIVED: "success",
  REJECTED: "danger", CANCELLED: "neutral", WAITING: "neutral", PENDING: "info", INFO_REQUESTED: "warning", APPROVED: "success",
  SKIPPED: "neutral", LOW: "neutral", MEDIUM: "info", HIGH: "warning", CRITICAL: "danger", PLANNED: "neutral", ACTIVE: "primary",
  CLOSED: "neutral", EXPIRY_RISK: "danger", SLOW_MOVING: "warning", OVERSTOCK: "info", CREATED: "info", GOODS_ISSUED: "violet",
  GOODS_RECEIVED: "success", OK: "success", WARNING: "warning", BREACHED: "danger", PAUSED: "warning",
};

/** Small status chip; tone auto-derived from request / step / wave statuses. */
export function StatusChip({ status, tone, label, className = "" }: { status: string | null | undefined; tone?: Tone; label?: string; className?: string }) {
  if (!status) return <span className="text-muted-foreground">—</span>;
  const t = tone ?? AUTO[status.toUpperCase()] ?? "neutral";
  return (
    <span data-testid="status-chip" data-tone={t}
      className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-px text-ui-2xs font-bold uppercase tracking-wide ${TONE[t]} ${className}`}>
      {label ?? status.replace(/_/g, " ")}
    </span>
  );
}
