import { http, HttpResponse } from "msw";
import { describe, expect, expectTypeOf, it } from "vitest";
import { api, ApiError, detailOf, type TransactionCreate } from "../../src/api/client";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";

describe("api", () => {
  it("returns typed JSON with money still as strings", async () => {
    const summary = await api.summary();
    expect(summary.market_value).toBe("617791.59");
    expect(typeof summary.market_value).toBe("string");
  });

  it("sends query parameters and drops empty ones", async () => {
    let seen = "";
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen = new URL(request.url).search;
      return HttpResponse.json([]);
    }));

    await api.transactions({ account_id: "ZERODHA", txn_type: "", from: "2026-01-01" });

    expect(seen).toBe("?account_id=ZERODHA&from=2026-01-01");
  });

  it("omits absent query parameters instead of sending them as \"undefined\"", async () => {
    const seen: string[] = [];
    server.use(
      http.get(`${API}/portfolio/summary`, ({ request }) => {
        seen.push(new URL(request.url).search);
        return HttpResponse.json(f.summary);
      }),
      http.get(`${API}/valuations`, ({ request }) => {
        seen.push(new URL(request.url).search);
        return HttpResponse.json([]);
      }),
    );

    await api.summary();
    await api.valuations("2026-01-01");

    expect(seen).toEqual(["", "?from=2026-01-01"]);
  });

  it("posts JSON bodies", async () => {
    let body: unknown;
    let contentType: string | null = null;
    server.use(http.post(`${API}/transactions/:id/reverse`, async ({ request, params }) => {
      body = { id: params.id, ...(await request.json() as object) };
      contentType = request.headers.get("content-type");
      return HttpResponse.json(f.transactions[0], { status: 201 });
    }));

    await api.reverseTransaction("t-buy", "typo");

    expect(body).toEqual({ id: "t-buy", reason: "typo" });
    expect(contentType).toBe("application/json");
  });

  it("raises ApiError with FastAPI's string detail", async () => {
    server.use(http.get(`${API}/instruments/:id`, () =>
      HttpResponse.json({ detail: "instrument not found" }, { status: 404 })));

    await expect(api.instrument("NOPE")).rejects.toMatchObject({
      name: "ApiError", status: 404, detail: "instrument not found",
    });
  });

  it("flattens a 422 validation list into readable lines", async () => {
    server.use(http.post(`${API}/transactions`, () => HttpResponse.json({
      detail: [
        { loc: ["body", "quantity"], msg: "Field required", type: "missing" },
        { loc: ["body", "price"], msg: "money must be sent as a quoted JSON string", type: "value_error" },
      ],
    }, { status: 422 })));

    const error = await api.createTransaction({} as never).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).detail).toBe(
      "quantity: Field required\nprice: money must be sent as a quoted JSON string");
  });

  it("survives a non-JSON error body", async () => {
    server.use(http.get(`${API}/holdings`, () =>
      new HttpResponse("Internal Server Error", { status: 500 })));

    await expect(api.holdings()).rejects.toMatchObject({ status: 500, detail: "HTTP 500" });
  });
});

describe("TransactionCreate", () => {
  it("types money as strings, never a JSON number", () => {
    expectTypeOf<TransactionCreate["quantity"]>().toEqualTypeOf<string>();
    expectTypeOf<TransactionCreate["price"]>().toEqualTypeOf<string>();
    expectTypeOf<TransactionCreate["fees"]>().toEqualTypeOf<string | undefined>();
    expectTypeOf<TransactionCreate["taxes"]>().toEqualTypeOf<string | undefined>();
    expectTypeOf<TransactionCreate["amount"]>().toEqualTypeOf<string | null | undefined>();
  });
});

describe("detailOf", () => {
  it("falls back to the status", () => {
    expect(detailOf(null, 502)).toBe("HTTP 502");
    expect(detailOf({ other: 1 }, 400)).toBe("HTTP 400");
  });

  it("does not throw on non-object list items", () => {
    expect(detailOf({ detail: [null, "bad", 7] }, 422)).toBe("null\nbad\n7");
  });

  it("falls back to the status for an empty detail list", () => {
    expect(detailOf({ detail: [] }, 422)).toBe("HTTP 422");
  });
});
