import { Fragment, useState } from "react";
import { Link } from "react-router";
import type { Holding } from "../api/client";
import { useHoldings, useSummary } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { formatDate } from "../lib/dates";
import { DASH, formatINR, formatPct, formatPrice, formatQty, signOf } from "../lib/money";
import { groupHoldings, type HoldingGroup, type SortKey, sortRows } from "./holdings/group";
import { LotsTable } from "./holdings/LotsTable";
import { PriceBadges } from "./holdings/PriceBadges";

const COLUMNS: { key: SortKey; label: string; numeric: boolean }[] = [
  { key: "instrument_name", label: "Instrument", numeric: false },
  { key: "account_name", label: "Account", numeric: false },
  { key: "quantity", label: "Quantity", numeric: true },
  { key: "cost_basis", label: "Cost", numeric: true },
  { key: "market_value", label: "Value", numeric: true },
  { key: "unrealized_gain", label: "Gain", numeric: true },
  { key: "unrealized_gain_pct", label: "Gain %", numeric: true },
  { key: "weight_pct", label: "Weight", numeric: true },
];

const priceLine = (h: Holding) => (h.price == null ? DASH : `${formatPrice(h.price)} on ${formatDate(h.price_date)}`);

const gainClass = (v: string | null) =>
  ({ 1: "text-emerald-700 dark:text-emerald-400", 0: "", [-1]: "text-rose-700 dark:text-rose-400" })[signOf(v)];

function Group({ group }: { group: HoldingGroup }) {
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [phoneOpen, setPhoneOpen] = useState<string | null>(null);
  const rows = sort ? sortRows(group.rows, sort.key, sort.dir) : group.rows;
  const toggle = (key: SortKey) =>
    setSort((s) => (s?.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));
  const rowKey = (h: Holding) => `${h.account_id}/${h.instrument_id}`;

  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
      <h2 className="flex items-baseline justify-between border-b border-slate-200 px-4 py-3 font-semibold dark:border-slate-800">
        <span>{group.label}</span>
        {group.marketValue && (
          <span className="text-sm font-normal tabular-nums text-slate-500">
            {formatINR(group.marketValue)} · {formatPct(group.weightPct)}
          </span>
        )}
      </h2>
      {/* Desktop table */}
      <table aria-label={`${group.label} holdings`} className="hidden w-full text-sm md:table">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="w-8" aria-label="Lots" />
            {COLUMNS.map((c) => (
              <th key={c.key} className={`px-2 py-2 ${c.numeric ? "text-right" : ""}`}
                aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}>
                <button type="button" onClick={() => toggle(c.key)} className="font-medium hover:underline">{c.label}</button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((h) => (
            <Fragment key={rowKey(h)}>
              <tr className="border-t border-slate-100 dark:border-slate-800">
                <td className="px-2">
                  <button type="button" aria-expanded={open === rowKey(h)}
                    aria-label={`${open === rowKey(h) ? "Hide" : "Show"} lots for ${h.instrument_name}`}
                    onClick={() => setOpen(open === rowKey(h) ? null : rowKey(h))}>{open === rowKey(h) ? "▾" : "▸"}</button>
                </td>
                <td className="px-2 py-2">
                  <Link to={`/instruments/${h.instrument_id}`} className="font-medium hover:underline">{h.instrument_name}</Link>{" "}
                  <PriceBadges holding={h} />
                  <div className="text-xs text-slate-500">
                    {priceLine(h)}
                  </div>
                </td>
                <td className="px-2">{h.account_name}</td>
                <td className="px-2 text-right tabular-nums">{formatQty(h.quantity)}</td>
                <td className="px-2 text-right tabular-nums">{formatINR(h.cost_basis)}</td>
                <td className="px-2 text-right tabular-nums">{formatINR(h.market_value)}</td>
                <td className={`whitespace-nowrap px-2 text-right tabular-nums ${gainClass(h.unrealized_gain)}`}>{formatINR(h.unrealized_gain, { signed: true })}</td>
                <td className={`px-2 text-right tabular-nums ${gainClass(h.unrealized_gain_pct)}`}>{formatPct(h.unrealized_gain_pct, { signed: true })}</td>
                <td className="px-2 text-right tabular-nums">{formatPct(h.weight_pct)}</td>
              </tr>
              {open === rowKey(h) && (
                <tr><td colSpan={COLUMNS.length + 1} className="bg-slate-50 px-6 py-3 dark:bg-slate-950">
                  <LotsTable instrumentId={h.instrument_id} accountId={h.account_id} />
                </td></tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
      {/* Phone cards */}
      <ul aria-label={`${group.label} holdings (phone)`} className="divide-y divide-slate-100 md:hidden dark:divide-slate-800">
        {rows.map((h) => (
          <li key={rowKey(h)} className="px-4 py-3">
            <div className="flex items-start justify-between gap-2">
              <span className="flex items-start gap-2">
                <button type="button" aria-expanded={phoneOpen === rowKey(h)}
                  aria-label={`${phoneOpen === rowKey(h) ? "Hide" : "Show"} lots for ${h.instrument_name}`}
                  className="-my-2.5 -mr-3.5 -ml-3 flex min-h-11 min-w-11 items-center justify-center"
                  onClick={() => setPhoneOpen(phoneOpen === rowKey(h) ? null : rowKey(h))}>{phoneOpen === rowKey(h) ? "▾" : "▸"}</button>
                <Link to={`/instruments/${h.instrument_id}`} className="font-medium">{h.instrument_name}</Link>
              </span>
              <span className="tabular-nums">{formatINR(h.market_value)}</span>
            </div>
            <div className="mt-1 flex justify-between text-sm text-slate-500">
              <span>{formatQty(h.quantity)} · {h.account_name} <PriceBadges holding={h} /></span>
              <span className={`tabular-nums ${gainClass(h.unrealized_gain)}`}>
                {formatINR(h.unrealized_gain, { signed: true })} ({formatPct(h.unrealized_gain_pct, { signed: true })})
              </span>
            </div>
            <div className="mt-1 text-xs text-slate-500">{priceLine(h)}</div>
            {phoneOpen === rowKey(h) && (
              <div className="mt-2 rounded-lg bg-slate-50 p-3 dark:bg-slate-950">
                <LotsTable instrumentId={h.instrument_id} accountId={h.account_id} />
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Holdings() {
  const holdings = useHoldings();
  const summary = useSummary();

  if (holdings.isError || summary.isError) {
    return <><PageHeader title="Holdings" /><ErrorState error={holdings.error ?? summary.error} onRetry={() => { holdings.refetch(); summary.refetch(); }} /></>;
  }
  if (holdings.isPending || summary.isPending) return <><PageHeader title="Holdings" /><Skeleton className="h-64" /></>;
  if (holdings.data.length === 0) {
    return (<><PageHeader title="Holdings" /><EmptyState title="No holdings yet">
      <Link to="/transactions" className="text-sky-700 underline dark:text-sky-400">Add a transaction</Link></EmptyState></>);
  }
  return (
    <>
      <PageHeader title="Holdings" />
      <div className="space-y-4">
        {groupHoldings(holdings.data, summary.data.by_asset_class).map((g) => <Group key={g.assetClass} group={g} />)}
      </div>
    </>
  );
}
