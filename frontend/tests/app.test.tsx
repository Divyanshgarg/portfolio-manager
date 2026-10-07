import { screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { renderRoute } from "./render";

it("opens on the dashboard", async () => {
  renderRoute("/");
  expect(await screen.findByRole("heading", { level: 1, name: "Dashboard" })).toBeInTheDocument();
});
