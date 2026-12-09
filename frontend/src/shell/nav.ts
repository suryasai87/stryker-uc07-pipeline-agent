import type { LucideIcon } from "lucide-react";
import { Bot, FileCode2, GitFork, KeyRound, Radar, ShieldCheck, Ticket, Waypoints, Workflow, ListChecks } from "lucide-react";

export interface NavItem { path: string; label: string; icon: LucideIcon }
export interface NavSection { id: string; label: string; items: NavItem[] }

/** How It Works is first and the default route. */
export const NAV: NavSection[] = [
  { id: "overview", label: "Overview", items: [
    { path: "/how-it-works", label: "How It Works", icon: Workflow },
    { path: "/agent", label: "Agent console", icon: Bot },
  ] },
  { id: "analyse", label: "Analyse", items: [
    { path: "/legacy", label: "Legacy logic", icon: FileCode2 },
    { path: "/lineage", label: "Lineage graph", icon: GitFork },
    { path: "/keys", label: "Key validation", icon: KeyRound },
    { path: "/impact", label: "Impact analysis", icon: Radar },
    { path: "/validation", label: "Validation runs", icon: ListChecks },
  ] },
  { id: "govern", label: "Govern", items: [
    { path: "/tickets", label: "Discrepancy tickets", icon: Ticket },
    { path: "/data-model", label: "Data model (ER)", icon: Waypoints },
    { path: "/admin", label: "Admin", icon: ShieldCheck },
  ] },
];

export const DEFAULT_ROUTE = "/how-it-works";

export function isActive(itemPath: string, pathname: string): boolean {
  return pathname === itemPath || pathname.startsWith(`${itemPath}/`);
}
