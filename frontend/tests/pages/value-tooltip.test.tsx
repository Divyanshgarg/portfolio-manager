import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ValueDatum } from "../../src/lib/chart";
import { ValueTooltip } from "../../src/pages/dashboard/ValueChart";

const priced: ValueDatum = {
  date: "2026-10-06", value: 617791.59, cost: 460172.58, unpriced: 0,
  valueText: "617791.59", costText: "460172.58",
};

describe("ValueTooltip", () => {
  it("shows both figures, formatted from the server's strings", () => {
    render(<ValueTooltip active payload={[{ payload: priced }]} />);

    expect(screen.getByText("06 Oct 2026")).toBeInTheDocument();
    expect(screen.getByText("Value ₹6,17,791.59")).toBeInTheDocument();
    expect(screen.getByText("Invested ₹4,60,172.58")).toBeInTheDocument();
    expect(screen.queryByText(/unpriced/)).not.toBeInTheDocument();
  });

  it("shows a dash, never ₹0, on a day with no prices", () => {
    const day: ValueDatum = { ...priced, value: null, valueText: "0.00", unpriced: 3 };
    render(<ValueTooltip active payload={[{ payload: day }]} />);

    expect(screen.getByText("Value —")).toBeInTheDocument();
    expect(screen.queryByText(/₹0\.00/)).not.toBeInTheDocument();
    expect(screen.getByText("Invested ₹4,60,172.58")).toBeInTheDocument();
  });

  it("labels an understated total when only some holdings are unpriced", () => {
    render(<ValueTooltip active payload={[{ payload: { ...priced, unpriced: 1 } }]} />);

    expect(screen.getByText("Value ₹6,17,791.59")).toBeInTheDocument();
    expect(screen.getByText("1 unpriced")).toBeInTheDocument();
  });
});
