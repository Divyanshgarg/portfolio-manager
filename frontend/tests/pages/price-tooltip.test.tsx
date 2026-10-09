import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { PriceDatum } from "../../src/lib/chart";
import { PriceTooltip } from "../../src/pages/instrument/PriceChart";

const day: PriceDatum = { date: "2026-10-06", close: 1234567.5, closeText: "1234567.50" };

describe("PriceTooltip", () => {
  it("shows the date and the close formatted from the server's string", () => {
    render(<PriceTooltip active payload={[{ payload: day }]} />);

    expect(screen.getByText("06 Oct 2026")).toBeInTheDocument();
    expect(screen.getByText("Close ₹12,34,567.50")).toBeInTheDocument();
    expect(screen.queryByText(/1234567\.5\b/)).not.toBeInTheDocument();
  });

  it("renders nothing while inactive", () => {
    const { container } = render(<PriceTooltip active={false} payload={[{ payload: day }]} />);

    expect(container).toBeEmptyDOMElement();
  });
});
