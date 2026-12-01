import { Fragment, useState } from "react";
import { Link } from "react-router";
import type { Holding } from "../api/client";
import { useHoldings, useSummary } from "../api/queries";
import { Change } from "../components/Change";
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
  { key: "quantity", label: "Qty", numeric: true },
  { key: "avg_cost", label: "Avg cost", numeric: true },
  { key: "price", label: "LTP", numeric: true },
  { key: "market_value", label: "Current value", numeric: true },
  { key: "unrealized_gain", label: "P&L", numeric: true },
  { key: "unrealized_gain_pct", label: "P&L %", numeric: true },
  { key: "day_change_pct", label: "Day %", numeric: true },
];

const priceLine = (h: Holding) => (h.price == null ? DASH : `${formatPrice(h.price)} on ${formatDate(h.price_date)}`);

const gainClass = (v: string | null) => ({ 1: "text-gain", 0: "text-muted", [-1]: "text-loss" })[signOf(v)];

/** A coloured percentage, or a dash when the server has none. */
function Pct({ value }: { value: string | null }) {
  return <span className={`tabular-nums ${value == null ? "text-muted" : gainClass(value)}`}>{formatPct(value, { signed: true })}</span>;
}

function Group({ group }: { group: HoldingGroup }) {
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [phoneOpen, setPhoneOpen] = useState<string | null>(null);
  const rows = sort ? sortRows(group.rows, sort.key, sort.dir) : group.rows;
  const toggle = (key: SortKey) =>
    setSort((s) => (s?.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));
  const rowKey = (h: Holding) => `${h.account_id}/${h.instrument_id}`;
  const link = "text-strong hover:text-accent hover:underline focus-visible:outline-2 focus-visible:outline-accent";

  return (
    <section className="overflow-hidden rounded-[4px] border border-line bg-surface">
      <h2 className="flex items-baseline justify-between border-b border-line px-4 py-3 text-sm font-medium text-strong">
        <span>{group.label}</span>
        {group.marketValue && (
          <span className="text-sm font-normal tabular-nums text-muted">
            {formatINR(group.marketValue)} · {formatPct(group.weightPct)}
          </span>
        )}
      </h2>
      {/* Desktop table */}
      <table aria-label={`${group.label} holdings`} className="hidden w-full text-sm md:table">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wide text-muted">
            <th className="w-8" aria-label="Lots" />
            {COLUMNS.map((c) => (
              <th key={c.key} className={`px-2 py-2 font-medium ${c.numeric ? "text-right" : ""}`}
                aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}>
                <button type="button" onClick={() => toggle(c.key)} className="uppercase hover:text-strong hover:underline">{c.label}</button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((h) => (
            <Fragment key={rowKey(h)}>
              <tr className="border-t border-line hover:bg-surface-alt">
                <td className="px-2">
                  <button type="button" aria-expanded={open === rowKey(h)}
                    className="text-muted hover:text-strong"
                    aria-label={`${open === rowKey(h) ? "Hide" : "Show"} lots for ${h.instrument_name}`}
                    onClick={() => setOpen(open === rowKey(h) ? null : rowKey(h))}>{open === rowKey(h) ? "▾" : "▸"}</button>
                </td>
                <td className="px-2 py-2">
                  <Link to={`/instruments/${h.instrument_id}`} className={`font-medium ${link}`}>{h.instrument_name}</Link>{" "}
                  <PriceBadges holding={h} />
                </td>
                <td className="px-2">
                  <Link to={`/accounts/${h.account_id}`} className={`text-fg ${link}`}>{h.account_name}</Link>
                </td>
                <td className="px-2 text-right tabular-nums">{formatQty(h.quantity)}</td>
                <td className="px-2 text-right tabular-nums">{formatPrice(h.avg_cost)}</td>
                <td className="px-2 text-right tabular-nums">
                  {formatPrice(h.price)}
                  {h.price != null && <div className="text-xs text-muted">{formatDate(h.price_date)}</div>}
                </td>
                <td className="px-2 text-right tabular-nums text-strong">{formatINR(h.market_value)}</td>
                <td className="whitespace-nowrap px-2 text-right"><Change value={h.unrealized_gain} /></td>
                <td className="px-2 text-right"><Pct value={h.unrealized_gain_pct} /></td>
                <td className="px-2 text-right"><Pct value={h.day_change_pct} /></td>
              </tr>
              {open === rowKey(h) && (
                <tr><td colSpan={COLUMNS.length + 1} className="bg-surface-alt px-6 py-3">
                  <LotsTable instrumentId={h.instrument_id} accountId={h.account_id} />
                </td></tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
      {/* Phone cards */}
      <ul aria-label={`${group.label} holdings (phone)`} className="divide-y divide-line md:hidden">
        {rows.map((h) => (
          <li key={rowKey(h)} className="px-4 py-3">
            <div className="flex items-start justify-between gap-2">
              <span className="flex items-start gap-2">
                <button type="button" aria-expanded={phoneOpen === rowKey(h)}
                  aria-label={`${phoneOpen === rowKey(h) ? "Hide" : "Show"} lots for ${h.instrument_name}`}
                  className="-my-2.5 -mr-3.5 -ml-3 flex min-h-11 min-w-11 items-center justify-center text-muted"
                  onClick={() => setPhoneOpen(phoneOpen === rowKey(h) ? null : rowKey(h))}>{phoneOpen === rowKey(h) ? "▾" : "▸"}</button>
                <Link to={`/instruments/${h.instrument_id}`} className={`font-medium ${link}`}>{h.instrument_name}</Link>
              </span>
              <span className="tabular-nums text-strong">{formatINR(h.market_value)}</span>
            </div>
            <div className="mt-1 flex justify-between text-sm text-muted">
              <span>{formatQty(h.quantity)} · {h.account_name} <PriceBadges holding={h} /></span>
              <span className="tabular-nums">
                <Change value={h.unrealized_gain} pct={h.unrealized_gain_pct} />
              </span>
            </div>
            <div className="mt-1 flex justify-between text-xs text-muted">
              <span>{priceLine(h)}</span>
              <span>Day <Pct value={h.day_change_pct} /></span>
            </div>
            {phoneOpen === rowKey(h) && (
              <div className="mt-2 rounded-[4px] bg-surface-alt p-3">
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
      <Link to="/transactions" className="text-accent underline">Add a transaction</Link></EmptyState></>);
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
