import { describe, expect, it } from "vitest";
import { fetchOutcome, freshnessParts } from "../../src/pages/dashboard/freshness";
import * as f from "../msw/fixtures";

describe("freshnessParts", () => {
  it("names the latest price date and nothing else when all is fresh", () => {
    expect(freshnessParts(f.summary)).toEqual({ headline: "Prices as of 06 Oct 2026", warnings: [] });
  });

  it("lists each non-zero problem count", () => {
    expect(freshnessParts({ ...f.summary, stale: 2, adjusted: 1, unpriced: 3 }).warnings)
      .toEqual(["2 stale", "1 adjusted", "3 unpriced"]);
  });

  it("says when there are no prices at all", () => {
    expect(freshnessParts({ ...f.summary, latest_price_date: null }).headline).toBe("No prices yet");
  });
});

describe("fetchOutcome", () => {
  it("is ok when nothing went wrong", () => {
    expect(fetchOutcome(f.fetchReport)).toEqual({ tone: "ok", text: "Stored 12 prices", problems: [] });
  });

  it("collects failures, misses and unroutable instruments as a warning", () => {
    const outcome = fetchOutcome({
      ...f.fetchReport, prices_written: 1, failures: ["nse 2026-10-06: HTTP 503"],
      unmatched: ["TCS"], unroutable: ["GOLD"],
    });

    expect(outcome).toEqual({
      tone: "warning",
      text: "Stored 1 price",
      problems: ["nse 2026-10-06: HTTP 503", "No price found for TCS", "No price source for GOLD"],
    });
  });

  it("names instruments by their name when it is known, and by id otherwise", () => {
    const outcome = fetchOutcome(
      { ...f.fetchReport, unmatched: ["9f1c", "LOST"], unroutable: ["2b7e"] },
      { "9f1c": "National Stock Exchange of India", "2b7e": "Sovereign Gold Bond" },
    );

    expect(outcome.problems).toEqual([
      "No price found for National Stock Exchange of India",
      "No price found for LOST",
      "No price source for Sovereign Gold Bond",
    ]);
  });

  it("lists warnings as problems in the warning tone", () => {
    const out = fetchOutcome({ ...f.fetchReport, failures: [], warnings: ["conflicting closes for: Nifty 50"] });

    expect(out.tone).toBe("warning");
    expect(out.problems).toEqual(["conflicting closes for: Nifty 50"]);
  });
});
