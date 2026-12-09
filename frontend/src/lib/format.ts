// Formatting helpers — every number on screen goes through one of these.
const DASH = "—";

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** 0.523 → "52.3%" (ratios are 0–1 floats in the API). */
export function pct(v: number | null | undefined, digits = 1): string {
  return isNum(v) ? `${(v * 100).toFixed(digits)}%` : DASH;
}

/** Already-a-percent value (e.g. pm_compliance_pct = 87.5) → "87.5%". */
export function pctRaw(v: number | null | undefined, digits = 1): string {
  return isNum(v) ? `${v.toFixed(digits)}%` : DASH;
}

/** Difference of two ratios in OEE points: 0.012 → "+1.2 pts". */
export function pts(delta: number | null | undefined, digits = 1): string {
  if (!isNum(delta)) return DASH;
  const p = delta * 100;
  const sign = p > 0.0001 ? "+" : p < -0.0001 ? "−" : "±";
  return `${sign}${Math.abs(p).toFixed(digits)} pts`;
}

export function num(v: number | null | undefined, digits = 0): string {
  if (!isNum(v)) return DASH;
  return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** 12345 → "12.3k", 2_500_000 → "2.5M". */
export function compact(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  const a = Math.abs(v);
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${(v / 1e3).toFixed(1)}k`;
  return num(v, a < 10 && v % 1 !== 0 ? 1 : 0);
}

/** USD: 1234567 → "$1.23M", 45200 → "$45.2k", 950 → "$950". `full` → "$1,234,567". */
export function usd(v: number | null | undefined, full = false): string {
  if (!isNum(v)) return DASH;
  if (full) return `${v < 0 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (a >= 1e9) return `${sign}$${(a / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${sign}$${(a / 1e6).toFixed(2)}M`;
  if (a >= 1e3) return `${sign}$${(a / 1e3).toFixed(1)}k`;
  return `${sign}$${a.toFixed(0)}`;
}

/** Hours → "5 h" / "2.3 d". */
export function hours(h: number | null | undefined): string {
  if (!isNum(h)) return DASH;
  return Math.abs(h) < 48 ? `${Math.round(h)} h` : `${(h / 24).toFixed(1)} d`;
}

/** Time left until an ISO instant: "in 5 h", "3 h overdue". */
export function until(v: string | null | undefined, now: Date = new Date()): string {
  const d = toDate(v);
  if (!d) return DASH;
  const h = (d.getTime() - now.getTime()) / 3_600_000;
  if (h >= 0) return h < 1 ? `in ${Math.max(1, Math.round(h * 60))} min` : `in ${hours(h)}`;
  return `${hours(-h)} overdue`;
}

/** Minutes → hours: 754 → "12.6 h". */
export function minToH(min: number | null | undefined, digits = 1): string {
  return isNum(min) ? `${num(min / 60, digits)} h` : DASH;
}

/** Minutes → human duration: 45 → "45 min", 135 → "2 h 15 min", 3000 → "2.1 d". */
export function duration(min: number | null | undefined): string {
  if (!isNum(min)) return DASH;
  if (min < 60) return `${Math.round(min)} min`;
  if (min < 48 * 60) {
    const h = Math.floor(min / 60);
    const m = Math.round(min - h * 60);
    return m ? `${h} h ${m} min` : `${h} h`;
  }
  return `${(min / 1440).toFixed(1)} d`;
}

export function days(v: number | null | undefined, digits = 1): string {
  return isNum(v) ? `${v.toFixed(digits)} d` : DASH;
}

function toDate(v: string | Date | null | undefined): Date | null {
  if (!v) return null;
  const d = v instanceof Date ? v : new Date(/^\d{4}-\d{2}-\d{2}$/.test(v) ? `${v}T00:00:00Z` : v);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "2026-12-07" → "7 Dec 2026" (UTC). */
export function date(v: string | Date | null | undefined): string {
  const d = toDate(v);
  return d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : DASH;
}

/** "2026-12-07" → "7 Dec" (UTC) — chart axes. */
export function shortDate(v: string | Date | null | undefined): string {
  const d = toDate(v);
  return d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) : DASH;
}

/** ISO timestamp → "7 Dec 2026, 14:05 UTC". */
export function dateTime(v: string | Date | null | undefined): string {
  const d = toDate(v);
  if (!d) return DASH;
  const day = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  const t = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${day}, ${t} UTC`;
}

/** Relative age vs now: "3 min ago", "2 h ago", "4 d ago". */
export function ago(v: string | Date | null | undefined, now: Date = new Date()): string {
  const d = toDate(v);
  if (!d) return DASH;
  const s = Math.round((now.getTime() - d.getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

/** SNAKE_CASE / snake_case → "Snake case". */
export function humanize(v: string | null | undefined): string {
  if (!v) return DASH;
  const s = v.replace(/[_-]+/g, " ").trim().toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Pick a formatter by name — used by KpiTile / DataTable column specs. */
export type FormatKind = "pct" | "pts" | "num" | "num1" | "compact" | "usd" | "hours" | "minutes" | "duration" | "days" | "date" | "datetime" | "text";
export function formatValue(v: unknown, kind: FormatKind = "num"): string {
  switch (kind) {
    case "pct": return pct(v as number);
    case "pts": return pts(v as number);
    case "num": return num(v as number);
    case "num1": return num(v as number, 1);
    case "compact": return compact(v as number);
    case "usd": return usd(v as number);
    case "hours": return isNum(v) ? `${num(v, 1)} h` : DASH;
    case "minutes": return minToH(v as number);
    case "duration": return duration(v as number);
    case "days": return days(v as number);
    case "date": return date(v as string);
    case "datetime": return dateTime(v as string);
    default: return v === null || v === undefined || v === "" ? DASH : String(v);
  }
}
