import { render, RenderOptions } from "@testing-library/react";
import { ReactElement, ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import { AppStateProvider } from "../context/AppState";

export type Fixture = unknown | { __status: number; __body?: unknown } | { __reject: true };

/** Stub fetch by "METHOD path" or path prefix; the longest match wins. Unmatched URLs return 404. */
export function stubFetch(routes: Record<string, Fixture>) {
  const calls: { method: string; url: string; body?: string; headers?: Record<string, string> }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method || "GET";
    calls.push({ method, url, body: init?.body as string | undefined, headers: init?.headers as Record<string, string> | undefined });
    const keys = Object.keys(routes).sort((a, b) => b.length - a.length);
    const key = keys.find((k) => (k.includes(" ") ? `${method} ${url}`.startsWith(k) : method === "GET" && url.startsWith(k)));
    const hit = key ? (routes[key] as Record<string, unknown>) : undefined;
    if (hit && typeof hit === "object" && "__reject" in hit) throw new TypeError("Failed to fetch");
    const status = hit && typeof hit === "object" && "__status" in hit ? (hit.__status as number) : hit === undefined ? 404 : 200;
    const body = hit && typeof hit === "object" && "__status" in hit ? hit.__body ?? { detail: "error" } : hit ?? { detail: `no fixture for ${method} ${url}` };
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls };
}

export const env = <T,>(data: T, source: "lakebase" | "warehouse" | "synthetic" = "lakebase", degraded_reason?: string) =>
  ({ source, as_of: "2026-12-09T06:00:00Z", degraded_reason: degraded_reason ?? null, data });

export const ME = (role: "viewer" | "engineer" | "steward" | "admin" = "admin") => {
  const rank = { viewer: 0, engineer: 1, steward: 2, admin: 3 }[role];
  const need: Record<string, number> = { read: 0, run_agent: 1, run_validation: 1, propose_ticket: 1, explain_artifact: 1, ticket_work: 1, triage: 2, verify: 2, assign: 2, admin: 3 };
  return { email: "user@example.com", roles: [role], real_role: role, role, view_as: null, is_admin: role === "admin", roles_source: "lakebase",
    can: Object.fromEntries(Object.entries(need).map(([k, v]) => [k, rank >= v])), available_roles: ["viewer", "engineer", "steward", "admin"], app: "x" };
};

export function renderWithApp(ui: ReactElement, { route = "/", path, ...opts }: { route?: string; path?: string } & Omit<RenderOptions, "wrapper"> = {}) {
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[route]}>
      <AppStateProvider>
        {path ? <Routes><Route path={path} element={children} /><Route path="*" element={<div data-testid="navigated-away" />} /></Routes> : children}
      </AppStateProvider>
    </MemoryRouter>
  );
  return render(ui, { wrapper: Wrapper, ...opts });
}
