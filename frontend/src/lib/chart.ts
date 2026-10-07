/**
 * The one module that turns money into JS numbers, and only to plot it.
 * Every figure a person reads is formatted from the original string
 * (`valueText`, `closeText`), never from these numbers.
 */
import type { ClassWeight, Price, Transaction, ValuationPoint } from "../api/client";
import { assetClassLabel } from "./labels";

/** `value` is null on a day when every holding is unpriced: the API reports "0.00" there, which is not a value. */
export interface ValueDatum {
  date: string; value: number | null; cost: number; unpriced: number; valueText: string; costText: string;
}
export interface PriceDatum { date: string; close: number; closeText: string }
export interface TradeMarker { date: string; price: number; kind: "BUY" | "SELL"; quantity: string }
export interface Slice { key: string; name: string; value: number }

export const SLICE_COLORS: readonly string[] =
  ["#0369a1", "#059669", "#d97706", "#7c3aed", "#db2777", "#475569", "#0d9488"];

export const toValueSeries = (points: ValuationPoint[]): ValueDatum[] =>
  points.map((p) => ({
    date: p.valuation_date,
    value: p.positions > 0 && p.unpriced === p.positions ? null : Number(p.market_value),
    cost: Number(p.cost_basis),
    unpriced: p.unpriced,
    valueText: p.market_value,
    costText: p.cost_basis,
  }));

export const toPriceSeries = (prices: Price[]): PriceDatum[] =>
  prices.map((p) => ({ date: p.price_date, close: Number(p.close), closeText: p.close }));

/** Buys and sells still in force (neither reversed nor a reversal), oldest first. */
export function tradeMarkers(txns: Transaction[], from: string): TradeMarker[] {
  return txns
    .filter((t) => (t.txn_type === "BUY" || t.txn_type === "SELL")
      && t.reverses_txn_id == null && t.reversed_by == null && t.trade_date >= from)
    .map((t) => ({
      date: t.trade_date,
      price: Number(t.price),
      kind: t.txn_type as "BUY" | "SELL",
      quantity: t.quantity,
    }))
    .sort((a, b) => a.date.localeCompare(b.date));
}

export const toSlices = (classes: ClassWeight[]): Slice[] =>
  classes.map((c) => ({ key: c.asset_class, name: assetClassLabel(c.asset_class), value: Number(c.market_value) }));

/** Axis labels: ₹6.18L, ₹1.25Cr. Never used for a figure a person reads as exact. */
export function compactINR(n: number): string {
  const sign = n < 0 ? "-" : "";
  const a = Math.abs(n);
  if (a >= 1e7) return `${sign}₹${(a / 1e7).toFixed(2)}Cr`;
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(2)}L`;
  if (a >= 1e3) return `${sign}₹${(a / 1e3).toFixed(1)}K`;
  return `${sign}₹${a.toFixed(0)}`;
}
