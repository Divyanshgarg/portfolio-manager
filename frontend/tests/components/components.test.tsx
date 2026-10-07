import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../src/api/client";
import { Dialog } from "../../src/components/Dialog";
import { SelectField, TextField } from "../../src/components/Field";
import { ErrorState } from "../../src/components/States";

describe("Dialog", () => {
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

describe("fields", () => {
  it("keep the label association and their own styling when given a className or id", () => {
    render(<>
      <TextField label="Qty" className="w-24" id="hijack" />
      <SelectField label="Kind" className="w-24" id="hijack" options={[{ value: "A", label: "A" }]} />
    </>);

    for (const label of ["Qty", "Kind"]) {
      const control = screen.getByLabelText(label);
      expect(control).toHaveClass("w-24");
      expect(control).toHaveClass("rounded-lg");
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
