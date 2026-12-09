import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { env, ME, renderWithApp, stubFetch } from "../test/render";
import Tickets from "./Tickets";

const T = { ticket_id: "DT-1001", title: "Natural key duplicated", description: "15 rows", project_id: "O2C", table_name: "gold_sales_order_fact",
  column_names: ["order_number"], category: "duplicate_key", ai_severity: "high", ai_root_cause: "fan-out", severity: null, root_cause: null,
  triage_decision: "pending", triage_reason: null, status: "OPEN", assignee: null, created_by: "e@x.com", created_at: "2026-12-09T08:00:00Z",
  updated_at: "2026-12-09T08:00:00Z", source_kind: "agent_finding", source_run_id: "r", source_ref: "r#1", related_check_ids: ["TM-O2C-02:key_unique_migrated"],
  mapping_id: "TM-O2C-02", version: 1, resolution_note: null, due_at: null, history_count: 1 };

describe("Tickets", () => {
  it("lets a steward approve, override or reject, and a reject needs a reason", async () => {
    const { calls } = stubFetch({
      "/api/me": ME("steward"), "/api/tickets/DT-1001": env({ ticket: T, history: [{ history_id: 1, ticket_id: "DT-1001", at: T.created_at, actor: "e@x.com",
        acting_role: "engineer", action: "created", from_status: null, to_status: "OPEN", changes: {}, reason: "confirmed" }], notifications: [],
        allowed_actions: ["triage_approve", "triage_override", "triage_reject", "assign", "comment"] }),
      "/api/tickets": env([T]),
      "POST /api/tickets/DT-1001/actions/triage_reject": { ticket: { ...T, status: "REJECTED" } },
    });
    renderWithApp(<Tickets />, { route: "/tickets/DT-1001", path: "/tickets/:ticketId" });
    expect(await screen.findByTestId("ai-suggestion")).toHaveTextContent("fan-out");
    expect(screen.getByTestId("ticket-history")).toHaveTextContent("created");
    fireEvent.click(screen.getByTestId("action-triage_reject"));
    expect(screen.getByTestId("action-form")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Out of scope for cut-over" } });
    fireEvent.click(screen.getByTestId("action-submit"));
    await waitFor(() => expect(screen.getByTestId("action-result")).toHaveTextContent("REJECTED"));
    const body = JSON.parse(calls.find((c) => c.url.endsWith("triage_reject"))!.body!);
    expect(body).toMatchObject({ expected_version: 1, reason: "Out of scope for cut-over" });
  });

  it("an engineer sees no triage actions", async () => {
    stubFetch({ "/api/me": ME("engineer"), "/api/tickets/DT-1001": env({ ticket: T, history: [], notifications: [], allowed_actions: ["comment"] }), "/api/tickets": env([T]) });
    renderWithApp(<Tickets />, { route: "/tickets/DT-1001", path: "/tickets/:ticketId" });
    await screen.findByTestId("ticket-actions");
    expect(screen.queryByTestId("action-triage_approve")).toBeNull();
  });
});
