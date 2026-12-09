import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { env, ME, renderWithApp, stubFetch } from "../test/render";
import HowItWorks from "./HowItWorks";

const OV = { projects: [{ project_id: "O2C", project_name: "Order-to-Cash", legacy_platform: "PC", legacy_folder: "O2C_DW", owner_team: "t", status: "MIGRATED_VALIDATING",
  go_live_date: "2026-11-30", description: "d" }], counts: { artifacts: 11, assets: 16, table_mappings: 4, assets_by_type: {} },
  mappings: [{ mapping_id: "TM-O2C-02", project_id: "O2C", legacy_table: "legacy_w_sales_order_f", uc_table: "gold_sales_order_fact" }],
  validation: [{ mapping_id: "TM-O2C-02", status: "failed", checks_failed: 10, checks_total: 18, created_at: "2026-12-09T08:00:00Z" }], tickets: {}, runs: {} };

describe("HowItWorks", () => {
  it("renders the flow, the estate and new-tab deep links", async () => {
    stubFetch({ "/api/me": ME(), "/api/overview": env(OV), "/api/platform/resources": { host: "https://h", note: "uses your permissions",
      groups: [{ title: "App", items: [{ label: "Databricks App", value: "stryker-uc07-pipeline-agent", url: "https://h/apps/x" }, { label: "Schema", value: "s", url: null }] }] } });
    renderWithApp(<HowItWorks />);
    expect(screen.getByTestId("flow-card")).toBeInTheDocument();
    expect(await screen.findByTestId("project-O2C")).toHaveTextContent("10/18 failing");
    const link = await screen.findByRole("link", { name: /stryker-uc07-pipeline-agent/ });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });

  it("renders no Where-it-runs panel when the lookup is empty", async () => {
    stubFetch({ "/api/me": ME(), "/api/overview": env(OV), "/api/platform/resources": { host: null, groups: [], note: null } });
    renderWithApp(<HowItWorks />);
    await screen.findByTestId("project-O2C");
    await waitFor(() => expect(screen.queryByTestId("where-it-runs")).toBeNull());
  });
});
