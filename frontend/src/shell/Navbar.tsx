import { Menu, Moon, Sun, UserRound } from "lucide-react";
import { Link } from "react-router-dom";
import { useAppState } from "../context/AppState";
import type { Role } from "../lib/types";
import { LogoMark } from "./Logo";

const SELECT = "h-8 rounded-lg border border-border bg-card/70 px-2 text-ui-xs font-medium text-foreground outline-none hover:border-foreground/30 focus:border-ring";
const ROLE_LABEL: Record<Role, string> = { viewer: "Viewer", engineer: "Migration engineer", steward: "Data steward", admin: "Admin" };

/** Fixed top bar: brand, estate chip, admin "view as role", theme toggle, signed-in user. */
export function Navbar({ onMenu }: { onMenu: () => void }) {
  const { theme, toggleTheme, me, viewAs, setViewAs } = useAppState();
  const initials = me?.email ? me.email.split("@")[0].split(/[._-]/).filter(Boolean).slice(0, 2).map((s) => s[0]!.toUpperCase()).join("") : "";
  return (
    <header className="fixed inset-x-0 top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-background/85 px-3 backdrop-blur-md md:px-4" data-testid="navbar">
      <button type="button" onClick={onMenu} className="rounded-md p-1.5 hover:bg-accent md:hidden" aria-label="Open navigation"><Menu size={18} /></button>
      <Link to="/how-it-works" className="flex min-w-0 items-center gap-2.5" aria-label="Pipeline Agent: How It Works">
        <LogoMark />
        <span className="hidden truncate text-ui-md font-extrabold tracking-tight sm:inline">Pipeline Migration Agent</span>
      </Link>
      <span className="hidden whitespace-nowrap rounded-full border border-warning/40 bg-warning/10 px-2.5 py-0.5 text-ui-2xs font-bold text-warning lg:inline"
        title="Synthetic migration estate: Informatica PowerCenter to Databricks (O2C, INV, FGL). No real customer data.">
        Stryker EDT · synthetic estate
      </span>
      <div className="ml-auto flex items-center gap-2">
        {me?.is_admin && (
          <label className="hidden items-center gap-1.5 md:flex">
            <span className="text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">View as</span>
            <select name="view-as" aria-label="View the app as role" className={SELECT} value={viewAs ?? ""} data-testid="view-as"
              onChange={(e) => setViewAs((e.target.value || null) as Role | null)}>
              <option value="">My role ({ROLE_LABEL[me.real_role]})</option>
              {(["viewer", "engineer", "steward", "admin"] as Role[]).filter((r) => r !== me.real_role).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
            </select>
          </label>
        )}
        <button type="button" onClick={toggleTheme} className="grid h-8 w-8 place-items-center rounded-lg border border-border hover:bg-accent"
          aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"} data-testid="theme-toggle">
          {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
        </button>
        {me ? (
          <span className="flex items-center gap-2 rounded-full border border-border bg-card/70 py-0.5 pl-0.5 pr-2.5" data-testid="user-chip" title={`Signed in as ${me.email}`}>
            <span className="grid h-7 w-7 place-items-center rounded-full bg-primary/20 text-ui-2xs font-bold text-primary">{initials || <UserRound size={14} />}</span>
            <span className="hidden max-w-[200px] truncate text-ui-xs font-medium xl:inline">{me.email}</span>
            <span className={`rounded px-1.5 text-ui-2xs font-bold ${me.view_as ? "bg-warning/15 text-warning" : "bg-primary/15 text-primary"}`}>
              {me.view_as ? `as ${me.role}` : me.role}
            </span>
          </span>
        ) : (
          <span className="grid h-8 w-8 place-items-center rounded-full border border-border text-muted-foreground" title="Signed-in user unavailable"><UserRound size={15} /></span>
        )}
      </div>
    </header>
  );
}
