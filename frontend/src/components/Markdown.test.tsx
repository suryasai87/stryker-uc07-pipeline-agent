import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Markdown, parseBlocks } from "./Markdown";

describe("Markdown", () => {
  it("parses headings, lists, tables and fenced code", () => {
    const b = parseBlocks("## Title\n- a\n- b\n\n| x | y |\n|---|---|\n| 1 | 2 |\n\n```\nSELECT 1\n```");
    expect(b.map((x) => x.kind)).toEqual(["h", "ul", "table", "code"]);
  });
  it("renders code inside bold and never injects HTML", () => {
    render(<Markdown text={"**75 rows vs 48 in `legacy_w_sales_order_f`** <img src=x onerror=alert(1)>"} />);
    expect(screen.getByText("legacy_w_sales_order_f").tagName).toBe("CODE");
    expect(document.querySelector("img")).toBeNull();
  });
});
