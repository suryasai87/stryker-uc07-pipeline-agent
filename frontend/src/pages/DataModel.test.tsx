import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import fixture from "../modules/datamodel/__fixtures__/data-model.json";
import { toErModel } from "../modules/datamodel";
import { env, ME, renderWithApp, stubFetch } from "../test/render";
import DataModel from "./DataModel";

describe("Data model", () => {
  it("adapts the backend payload: every table in one domain, declared relationships kept", () => {
    const m = toErModel(fixture);
    expect(m.derived.domains).toBe(false);
    expect(m.derived.relationships).toBe(false);
    const placed = m.domains.flatMap((d) => d.tables);
    expect(new Set(placed).size).toBe(m.tables.length);
    expect(m.relationships.length).toBeGreaterThan(15);
    expect(m.lanes.map((l) => l.id)).toEqual(expect.arrayContaining(["bronze", "silver", "gold", "legacy", "catalog", "lakebase"]));
    expect(m.architecture.nodes.filter((n) => n.zone === "outside").map((n) => n.label)).toEqual(["SAP ECC", "Informatica PowerCenter", "Oracle DW"]);
  });

  it("renders the explorer and switches levels", async () => {
    stubFetch({ "/api/me": ME(), "/api/data-model": env(fixture, "warehouse") });
    renderWithApp(<DataModel />);
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "architecture"), { timeout: 8000 });
    fireEvent.click(screen.getByRole("radio", { name: "Domains" }));
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "domain"), { timeout: 8000 });
    expect(screen.getByTestId("erd-domain-o2c")).toHaveTextContent("Order-to-Cash");
  });
});
