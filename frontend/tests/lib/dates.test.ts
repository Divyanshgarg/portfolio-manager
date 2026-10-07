import { describe, expect, it } from "vitest";
import { ALL_START, formatDate, rangeStart, todayInIndia } from "../../src/lib/dates";

describe("rangeStart", () => {
  it.each([
    ["1M", "2026-10-07", "2026-09-07"],
    ["3M", "2026-01-15", "2025-10-15"],
    ["6M", "2026-10-07", "2026-04-07"],
    ["1Y", "2026-10-07", "2025-10-07"],
    ["3Y", "2026-10-07", "2023-10-07"],
    ["5Y", "2026-10-07", "2021-10-07"],
    ["1M", "2026-03-31", "2026-02-28"],
    ["1M", "2024-03-31", "2024-02-29"],
    ["1Y", "2024-02-29", "2023-02-28"],
  ] as const)("%s before %s is %s", (range, today, expected) => {
    expect(rangeStart(range, today)).toBe(expected);
  });

  it("ALL starts at a fixed early date", () => {
    expect(rangeStart("ALL", "2026-10-07")).toBe(ALL_START);
  });
});

describe("formatDate", () => {
  it("formats without a time zone shift", () => {
    expect(formatDate("2026-10-06")).toBe("06 Oct 2026");
    expect(formatDate("2025-01-01")).toBe("01 Jan 2025");
  });

  it("shows a dash for a missing date", () => {
    expect(formatDate(null)).toBe("—");
  });
});

describe("todayInIndia", () => {
  it("uses India's date, not UTC's", () => {
    expect(todayInIndia(new Date("2026-10-06T20:00:00Z"))).toBe("2026-10-07");
    expect(todayInIndia(new Date("2026-10-06T18:00:00Z"))).toBe("2026-10-06");
  });
});
