import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, type HoldingsPreview as PreviewData } from "../../src/api/client";
import { Badge } from "../../src/components/Badge";
import { Button } from "../../src/components/Button";
import { Change } from "../../src/components/Change";
import { Dialog } from "../../src/components/Dialog";
import { SelectField, TextField } from "../../src/components/Field";
import { PageHeader } from "../../src/components/PageHeader";
import { RangeButtons } from "../../src/components/RangeButtons";
import { ErrorState } from "../../src/components/States";
import { HoldingsPreview } from "../../src/pages/import/HoldingsPreview";

describe("Dialog", () => {
  it("gives Close a 44px touch target", () => {
    render(<Dialog title="X" open onClose={() => {}}><p>body</p></Dialog>);
    expect(screen.getByRole("button", { name: "Close" })).toHaveClass("min-h-11", "min-w-11");
  });

  it("is a labelled modal that closes on Escape", async () => {
    const onClose = vi.fn();
    render(<Dialog title="New transaction" open onClose={onClose}><p>body</p></Dialog>);

    expect(screen.getByRole("dialog", { name: "New transaction" })).toHaveAttribute("aria-modal", "true");
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("closes on a backdrop press but not on a press inside the dialog", () => {
    const onClose = vi.fn();
    render(<Dialog title="X" open onClose={onClose}><p>body</p></Dialog>);

    fireEvent.mouseDown(screen.getByText("body"));
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.mouseDown(screen.getByRole("dialog").parentElement!);
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("renders nothing when closed", () => {
    render(<Dialog title="X" open={false} onClose={() => {}}><p>body</p></Dialog>);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

function FocusHarness({ withControls = true }: { withControls?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <Dialog title="T" open={open} onClose={() => setOpen(false)}>
        {withControls && (<>
          <input aria-label="A" />
          <input aria-label="B" disabled />
          <button>Save</button>
        </>)}
      </Dialog>
    </>
  );
}

async function openHarness(withControls = true) {
  const user = userEvent.setup();
  render(<FocusHarness withControls={withControls} />);
  const opener = screen.getByRole("button", { name: "Open" });
  await user.click(opener);
  return { user, opener };
}

describe("Dialog focus", () => {
  it("moves focus into the dialog when it opens", async () => {
    await openHarness();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close" }));
  });

  it("wraps Tab from the last control to the first", async () => {
    const { user } = await openHarness();
    screen.getByRole("button", { name: "Save" }).focus();
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close" }));
  });

  it("wraps Shift+Tab from the first control to the last", async () => {
    const { user } = await openHarness();
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Save" }));
  });

  it("skips disabled controls", async () => {
    const { user } = await openHarness();
    screen.getByLabelText("A").focus();
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Save" }));
  });

  it("returns focus to the opener on close", async () => {
    const { user, opener } = await openHarness();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("returns focus to the opener when closed with the Close button", async () => {
    const { user, opener } = await openHarness();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(document.activeElement).toBe(opener);
  });

  it("keeps Tab inside when only the Close button exists", async () => {
    const { user } = await openHarness(false);
    const close = screen.getByRole("button", { name: "Close" });
    await user.tab();
    expect(document.activeElement).toBe(close);
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(close);
  });
});

describe("RangeButtons", () => {
  it("are 44px touch targets on a phone and compact from md up", () => {
    render(<RangeButtons value="1Y" onChange={() => {}} />);
    for (const b of screen.getAllByRole("button")) expect(b).toHaveClass("min-h-11", "min-w-11", "md:min-h-0", "md:min-w-0");
  });
});

describe("fields", () => {
  it("keep the label association and their own styling when given a className or id", () => {
    render(<>
      <TextField label="Qty" className="w-24" id="hijack" />
      <SelectField label="Kind" className="w-24" id="hijack" options={[{ value: "A", label: "A" }]} />
    </>);

    for (const label of ["Qty", "Kind"]) {
      const control = screen.getByLabelText(label);
      expect(control).toHaveClass("w-24");
      expect(control).toHaveClass("border-line");
      expect(control).not.toHaveAttribute("id", "hijack");
    }
  });

  it("associate their label and show an error", () => {
    render(<>
      <TextField label="Quantity" error="must be positive" defaultValue="" />
      <SelectField label="Type" options={[{ value: "BUY", label: "Buy" }]} />
    </>);

    expect(screen.getByLabelText("Quantity")).toHaveAccessibleDescription("must be positive");
    expect(screen.getByLabelText("Type")).toHaveValue("BUY");
  });
});

describe("ErrorState", () => {
  it("shows a plain Error's message", () => {
    render(<ErrorState error={new TypeError("Failed to fetch")} />);

    expect(screen.getByRole("alert")).toHaveTextContent("Failed to fetch");
  });

  it("shows the API's message and retries", async () => {
    const onRetry = vi.fn();
    render(<ErrorState error={new ApiError(500, "database unavailable")} onRetry={onRetry} />);

    expect(screen.getByRole("alert")).toHaveTextContent("database unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});

describe("HoldingsPreview", () => {
  const preview: PreviewData = {
    client_id: "AB1234", as_of: "2026-11-30", blocking: [], warnings: [], skipped: [],
    totals: { equity: "30000.00", mf: "0.00" }, new_instruments: [],
    holdings: [{
      sheet: "equity", row_number: 24, symbol: "INFY", isin: "INE009A01021", category: "",
      quantity: "10", average_price: "1500.0000", cost: "15000.00", flags: [], instrument_id: "INFY",
    }],
  };
  const show = (over: Partial<PreviewData>) =>
    render(<HoldingsPreview preview={{ ...preview, ...over }} committing={false}
      onAssetClass={() => {}} onImport={() => {}} />);

  it("disables Import while anything blocks it", () => {
    show({ blocking: ["This account already has transactions."], warnings: ["Old report."] });
    expect(screen.getByText("This account already has transactions.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
  });

  it("keeps Import enabled for warnings alone", () => {
    show({ warnings: ["This report is from 2026-11-01."] });
    expect(screen.getByText("This report is from 2026-11-01.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeEnabled();
  });
});

describe("Change", () => {
  it("shows a signed gain with the gain colour", () => {
    render(<Change value="560" pct="0.81" />);
    const el = screen.getByText("+₹560.00 (+0.81%)");
    expect(el).toHaveClass("text-gain", "tabular-nums");
  });

  it("shows a loss with a minus and the loss colour", () => {
    render(<Change value="-560" pct="-0.81" />);
    expect(screen.getByText("-₹560.00 (-0.81%)")).toHaveClass("text-loss");
  });

  it("shows a dash for null", () => {
    render(<Change value={null} />);
    expect(screen.getByText("—")).not.toHaveClass("text-gain", "text-loss");
  });

  it("renders zero unsigned and neutral", () => {
    render(<Change value="0.00" pct="0.00" />);
    const el = screen.getByText("₹0.00 (0.00%)");
    expect(el).not.toHaveClass("text-gain", "text-loss");
  });

  it("omits the percentage when absent and formats prices without a sign", () => {
    render(<><Change value="12.5" /><Change value="737.25" kind="price" /></>);
    expect(screen.getByText("+₹12.50")).toBeInTheDocument();
    expect(screen.getByText("₹737.25")).toBeInTheDocument();
  });
});

describe("Button and Badge", () => {
  it("renders variants as real buttons", () => {
    render(<><Button variant="primary">Save</Button><Button variant="ghost" disabled>Skip</Button></>);
    expect(screen.getByRole("button", { name: "Save" })).toHaveClass("bg-accent");
    expect(screen.getByRole("button", { name: "Skip" })).toBeDisabled();
  });

  it("renders a badge as a titled pill", () => {
    render(<Badge tone="warning" title="Price is old">Stale</Badge>);
    expect(screen.getByTitle("Price is old")).toHaveTextContent("Stale");
  });
});

describe("PageHeader", () => {
  const show = (initial: string) => render(
    <MemoryRouter initialEntries={[initial]}>
      <Routes>
        <Route path="/parent" element={<p>Parent page</p>} />
        <Route path="/child" element={<PageHeader title="Child" back={{ to: "/parent", label: "Holdings" }} />} />
      </Routes>
    </MemoryRouter>);

  it("back button goes to parent with no history", async () => {
    show("/child");
    await userEvent.click(screen.getByRole("button", { name: "Back to Holdings" }));
    expect(screen.getByText("Parent page")).toBeInTheDocument();
  });

  afterEach(() => window.history.replaceState(null, ""));

  it("goes back in history when there is some", async () => {
    window.history.replaceState({ idx: 1 }, "");
    render(
      <MemoryRouter initialEntries={["/previous", "/child"]} initialIndex={1}>
        <Routes>
          <Route path="/previous" element={<p>Previous page</p>} />
          <Route path="/parent" element={<p>Parent page</p>} />
          <Route path="/child" element={<PageHeader title="Child" back={{ to: "/parent", label: "Holdings" }} />} />
        </Routes>
      </MemoryRouter>);
    await userEvent.click(screen.getByRole("button", { name: "Back to Holdings" }));
    expect(screen.getByText("Previous page")).toBeInTheDocument();
  });

  it("renders title, crumbs and actions without a back button", () => {
    render(<MemoryRouter><PageHeader title="Holdings" crumbs={[{ label: "Home", to: "/" }, { label: "Holdings" }]} actions={<button>Add</button>} /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Holdings" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/");
    expect(screen.queryByRole("button", { name: /Back/ })).toBeNull();
  });
});

describe("originFor", () => {
  it("labels routes by page title and accounts by name", async () => {
    const { originFor } = await import("../../src/lib/origin");
    expect(originFor("/")).toEqual({ to: "/", label: "Dashboard" });
    expect(originFor("/holdings").label).toBe("Holdings");
    expect(originFor("/accounts/Z", [{ id: "Z", name: "Zerodha" }])).toEqual({ to: "/accounts/Z", label: "Zerodha" });
    expect(originFor("/accounts/Z").label).toBe("Account");
    expect(originFor("/instruments/A", undefined, "HDFC Bank")).toEqual({ to: "/instruments/A", label: "HDFC Bank" });
  });
});
