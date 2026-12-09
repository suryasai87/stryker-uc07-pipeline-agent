import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { env, ME, renderWithApp, stubFetch } from "../test/render";
import AgentConsole from "./AgentConsole";

const RUN = {
  run_id: "11111111-1111-4111-8111-111111111111", actor: "user@example.com", view_role: "admin", prompt: "Why the drift?", status: "completed",
  created_at: "2026-12-09T08:00:00Z", tool_calls: 2, llm_turns: 3, repair_used: true, grounded: true, model: "databricks-claude-sonnet-5", step_count: 5,
  steps: [
    { seq: 1, kind: "plan", title: "Run started", text: "Model x" },
    { seq: 2, kind: "llm", title: "Reasoning", text: "I will run the validation.", tool_calls: ["run_validation"] },
    { seq: 3, kind: "tool", tool: "run_validation", title: "Running validation SQL", args: { mapping_id: "TM-O2C-02" }, ok: true, duration_ms: 9000,
      result: { validation_run_id: "VR-1A2B3C4D", summary: { passed: 8, failed: 10, total: 18 } }, sql: ["SELECT 1"], refs: ["vr-1a2b3c4d"] },
    { seq: 4, kind: "repair", title: "Grounding validator rejected the draft", problems: ["`x` was not returned"] },
    { seq: 5, kind: "answer", title: "Grounded answer", citations: 1, findings: 1, grounded_ids: 40 },
  ],
  answer: { answer_markdown: "## What's wrong\n`gold_sales_order_fact` has **75 rows** vs 48.", citations: [{ kind: "validation_run", id: "VR-1A2B3C4D" }],
    findings: [{ title: "Row count drift", severity: "high", category: "row_count", table: "gold_sales_order_fact", columns: [], evidence_ref: "TM-O2C-02:row_count",
      description: "27 extra rows", root_cause: "filter dropped", recommended_action: "restore FIL_VALID_ORDERS" }],
    follow_up_prompts: ["Profile the grain?"] },
};

const PREP = { draft: { title: "Row count drift", table_name: "gold_sales_order_fact", column_names: [], category: "row_count", ai_severity: "high",
  ai_root_cause: "filter dropped", description: "27 extra rows", evidence_summary: "Agent run 1111", related_check_ids: ["TM-O2C-02:row_count"] },
  duplicate_of: null, token: "signed.token.value.xxxxxxxxxxxx", expires_at: new Date(Date.now() + 600_000).toISOString() };

describe("AgentConsole", () => {
  it("shows the trace, the grounded answer and saves a finding only after confirmation", async () => {
    const { calls } = stubFetch({
      "/api/me": ME("engineer"), "/api/agent/suggestions": { capabilities: [], model: "m", max_tool_calls: 14 },
      "/api/agent/runs/": RUN, "/api/agent/runs": env([]),
      [`POST /api/agent/runs/${RUN.run_id}/findings/0/prepare-ticket`]: PREP,
      "POST /api/tickets/confirm": { ticket: { ticket_id: "DT-1002", status: "OPEN" }, replayed: false },
    });
    renderWithApp(<AgentConsole />, { route: `/agent/${RUN.run_id}`, path: "/agent/:runId" });
    expect(await screen.findByTestId("answer")).toHaveTextContent("75 rows");
    expect(screen.getAllByTestId("step-tool")).toHaveLength(1);
    expect(screen.getByTestId("step-repair")).toHaveTextContent("rejected");
    expect(screen.getByText(/VR-1A2B3C4D: 10 of 18 checks failing/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.url.includes("/tickets"))).toBe(false);
    fireEvent.click(await screen.findByTestId("save-ticket"));
    expect(await screen.findByTestId("confirm-ticket")).toHaveTextContent("Row count drift");
    fireEvent.click(screen.getByTestId("confirm-create"));
    await waitFor(() => expect(screen.getByTestId("ticket-created")).toHaveTextContent("DT-1002"));
    const conf = calls.find((c) => c.url === "/api/tickets/confirm")!;
    const prep = calls.find((c) => c.url.includes("prepare-ticket"))!;
    expect(conf.headers!["Idempotency-Key"]).toBe(prep.headers!["Idempotency-Key"]);
  });

  it("a viewer cannot start a run", async () => {
    stubFetch({ "/api/me": ME("viewer"), "/api/agent/suggestions": { capabilities: [{ id: "x", label: "Lineage", prompts: ["Trace it"] }], model: "m", max_tool_calls: 14 },
      "/api/agent/runs": env([]) });
    renderWithApp(<AgentConsole />, { route: "/agent", path: "/agent" });
    await waitFor(() => expect(screen.getByTestId("suggested-prompt")).toBeDisabled());
    expect(screen.getByTestId("send")).toBeDisabled();
  });
});
