import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { rangeStart, todayInIndia } from "../../src/lib/dates";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

describe("Instrument detail", () => {
  it("shows the instrument, its latest close and identifiers", async () => {
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByRole("heading", { level: 1, name: "HDFC Bank" })).toBeInTheDocument();
    expect(screen.getByText(/INE040A01034/)).toBeInTheDocument();
    expect(await screen.findByText(/₹737\.25/)).toBeInTheDocument();
  });

  it("lists corporate actions in words and trades with price", async () => {
    renderRoute("/instruments/HDFCBANK");

    const txns = await screen.findByRole("table", { name: "Transactions" });
    expect(within(txns).getByRole("row", { name: /Bonus/ })).toHaveTextContent("1 new per 1 held");
    expect(within(txns).getByRole("row", { name: /Sell/ })).toHaveTextContent("300 @ ₹2,012.20");
  });

  it("shows the position and open lots", async () => {
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByRole("table", { name: "Open lots" })).toBeInTheDocument();
    expect(await screen.findByText("₹1,76,940.00")).toBeInTheDocument();
  });

  it("asks for the chosen range of prices", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/prices/:id`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.prices);
    }));
    renderRoute("/instruments/HDFCBANK");

    await screen.findByRole("heading", { level: 1, name: "HDFC Bank" });
    await userEvent.click(within(screen.getByRole("group", { name: "Range" })).getByRole("button", { name: "5Y" }));

    await waitFor(() => expect(seen).toContain(`?from=${rangeStart("5Y", todayInIndia())}`));
  });

  it("shows the API's message for an unknown instrument", async () => {
    renderRoute("/instruments/NOPE");

    expect(await screen.findByRole("alert")).toHaveTextContent("instrument not found");
  });
});
