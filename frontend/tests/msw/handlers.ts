import { http, HttpResponse } from "msw";
import * as f from "./fixtures";

export const API = "*/api";

/** A happy-path answer for every endpoint; tests override per case with server.use(). */
export const defaultHandlers = [
  http.get(`${API}/portfolio/summary`, () => HttpResponse.json(f.summary)),
  http.get(`${API}/market/ticker`, () => HttpResponse.json(f.ticker)),
  http.get(`${API}/portfolio/accounts`, () => HttpResponse.json(f.accountSummaries)),
  http.get(`${API}/holdings`, () => HttpResponse.json(f.holdings)),
  http.get(`${API}/valuations`, () => HttpResponse.json(f.valuations)),
  // Before /prices/:id, which would take "refresh-status" as an instrument id.
  http.get(`${API}/prices/refresh-status`, () => HttpResponse.json(f.refreshIdle)),
  http.get(`${API}/prices/:id`, () => HttpResponse.json(f.prices)),
  http.post(`${API}/prices/fetch`, () => HttpResponse.json(f.fetchReport)),
  http.get(`${API}/lots`, () => HttpResponse.json(f.lots)),
  http.get(`${API}/transactions`, () => HttpResponse.json(f.transactions)),
  http.post(`${API}/transactions`, () => HttpResponse.json(f.transactions[2], { status: 201 })),
  http.post(`${API}/transactions/:id/reverse`, () =>
    HttpResponse.json({ ...f.transactions[2], id: "t-mirror", reverses_txn_id: "t-buy" },
                      { status: 201 })),
  http.get(`${API}/accounts`, () => HttpResponse.json(f.accounts)),
  http.post(`${API}/accounts`, () => HttpResponse.json(f.accounts[0], { status: 201 })),
  http.get(`${API}/instruments`, () => HttpResponse.json(f.instruments)),
  http.get(`${API}/instruments/:id`, ({ params }) => {
    const found = f.instruments.find((i) => i.id === params.id);
    return found ? HttpResponse.json(found) : HttpResponse.json({ detail: "instrument not found" }, { status: 404 });
  }),
  http.post(`${API}/instruments`, () => HttpResponse.json(f.instruments[0], { status: 201 })),
];
