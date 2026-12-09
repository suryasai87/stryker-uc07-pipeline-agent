import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { apiGet, getViewAs, VIEW_AS_KEY } from "../lib/api";
import type { Me, Role } from "../lib/types";

export const STORAGE = { theme: "uc07-theme", sidebar: "uc07-sidebar-collapsed", viewAs: VIEW_AS_KEY } as const;

interface AppState {
  me: Me | null;
  meError: string | null;
  theme: "dark" | "light";
  toggleTheme: () => void;
  viewAs: Role | null;
  setViewAs: (r: Role | null) => void;
  /** Changes whenever the effective identity changes (pages re-fetch on it). */
  identityKey: string;
  reloadMe: () => void;
}

const Ctx = createContext<AppState | null>(null);

function readTheme(): "dark" | "light" {
  try { return localStorage.getItem(STORAGE.theme) === "light" ? "light" : "dark"; } catch { return "dark"; }
}

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<"dark" | "light">(readTheme);
  const [viewAs, setViewAsState] = useState<Role | null>(() => getViewAs() as Role | null);
  const [me, setMe] = useState<Me | null>(null);
  const [meError, setMeError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", theme === "dark");
    root.classList.toggle("light", theme === "light");
    try { localStorage.setItem(STORAGE.theme, theme); } catch { /* private mode */ }
  }, [theme]);

  useEffect(() => {
    let live = true;
    apiGet<Me>("/me").then((m) => { if (live) { setMe(m); setMeError(null); } })
      .catch((e: unknown) => { if (live) setMeError(e instanceof Error ? e.message : String(e)); });
    return () => { live = false; };
  }, [viewAs, tick]);

  const setViewAs = useCallback((r: Role | null) => {
    try { if (r) localStorage.setItem(STORAGE.viewAs, r); else localStorage.removeItem(STORAGE.viewAs); } catch { /* ignore */ }
    setViewAsState(r);
  }, []);

  const value = useMemo<AppState>(() => ({
    me, meError, theme, toggleTheme: () => setTheme((t) => (t === "dark" ? "light" : "dark")), viewAs, setViewAs,
    identityKey: `${me?.email ?? "?"}:${me?.role ?? viewAs ?? "self"}`, reloadMe: () => setTick((t) => t + 1),
  }), [me, meError, theme, viewAs, setViewAs]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAppState(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAppState outside AppStateProvider");
  return v;
}

/** Convenience: does the effective role have a capability? */
export function useCan(cap: string): boolean {
  const { me } = useAppState();
  return !!me?.can?.[cap];
}
