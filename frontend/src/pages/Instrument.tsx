import { useParams } from "react-router";
import type { Instrument as InstrumentT } from "../api/client";
import { useHoldings, useInstrument, usePrices, useTransactions } from "../api/queries";
import { Badge } from "../components/Badge";
import { Card } from "../components/Card";
import { PageHeader } from "../components/PageHeader";
import { ErrorState, Skeleton } from "../components/States";
import { formatDate, rangeStart, todayInIndia } from "../lib/dates";
import { assetClassLabel, priceSourceLabel, txnTypeLabel } from "../lib/labels";
import { DASH, formatINR, formatPct, formatPrice, formatQty, signOf } from "../lib/money";
import { txnDetails } from "../lib/txn";
import { LotsTable } from "./holdings/LotsTable";
import { PriceBadges } from "./holdings/PriceBadges";
import { PriceChart } from "./instrument/PriceChart";

const gainClass = (v: string | null) =>
  ({ 1: "text-emerald-700 dark:text-emerald-400", 0: "", [-1]: "text-rose-700 dark:text-rose-400" })[signOf(v)];

function Identifiers({ instrument }: { instrument: InstrumentT }) {
  const parts = [
    instrument.symbol,
    instrument.isin,
    instrument.amfi_scheme_code && `AMFI ${instrument.amfi_scheme_code}`,
    assetClassLabel(instrument.asset_class),
  ].filter(Boolean);
  return <span>{parts.join(" · ")}</span>;
}

export default function Instrument() {
  const params = useParams<{ id: string }>();
  const id = params.id!;
  const instrument = useInstrument(id);
  const holdings = useHoldings();
  const txns = useTransactions({ instrument_id: id });
  // Same query key as the chart's default 1Y range, so this costs no extra request.
  const prices = usePrices(id, rangeStart("1Y", todayInIndia()));

  if (instrument.isPending) return <Skeleton className="h-40" />;
  if (instrument.isError) return <ErrorState error={instrument.error} onRetry={() => instrument.refetch()} />;

  const held = (holdings.data ?? []).filter((h) => h.instrument_id === id);
  const pricedHolding = held.find((h) => h.price != null);
  const lastClose = prices.data?.at(-1);
  const latest = pricedHolding
    ? { close: pricedHolding.price, date: pricedHolding.price_date }
    : lastClose ? { close: lastClose.close, date: lastClose.price_date } : null;
  const latestPending = latest === null && (holdings.isPending || prices.isPending);
  // The stored close behind the latest price says where it came from: NSE, BSE, AMFI.
  const latestSource = latest && prices.data?.find((p) => p.price_date === latest.date)?.source;

  return (
    <>
      <PageHeader title={instrument.data.name} />
      <div className="-mt-2 mb-4 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm text-slate-500 dark:text-slate-400">
        <Identifiers instrument={instrument.data} />
        {latest
          ? <span className="tabular-nums"><span className="font-medium text-slate-900 dark:text-slate-100">{formatPrice(latest.close)}</span> as of {formatDate(latest.date)}{latestSource && <> · Source: {priceSourceLabel(latestSource)}</>}</span>
          : latestPending
            ? <Skeleton className="h-4 w-32" />
            : <span className="tabular-nums">{DASH}</span>}
      </div>

      <div className="space-y-4">
        <PriceChart instrumentId={id} transactions={txns.data ?? []} />

        <Card title="Position">
          {holdings.isPending && <Skeleton className="h-16" />}
          {holdings.isError && <ErrorState error={holdings.error} onRetry={() => holdings.refetch()} />}
          {holdings.data && held.length === 0 && <p className="text-sm text-slate-500">Not currently held.</p>}
          {held.length > 0 && (
            <>
            <table aria-label="Position" className="hidden w-full text-sm md:table">
              <thead className="text-left text-slate-500">
                <tr><th className="py-1">Account</th><th className="text-right">Quantity</th>
                  <th className="text-right">Cost</th><th className="text-right">Value</th>
                  <th className="text-right">Gain</th><th className="pl-2" /></tr>
              </thead>
              <tbody>
                {held.map((h) => (
                  <tr key={h.account_id} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="py-1">{h.account_name}</td>
                    <td className="text-right tabular-nums">{formatQty(h.quantity)}</td>
                    <td className="text-right tabular-nums">{formatINR(h.cost_basis)}</td>
                    <td className="text-right tabular-nums">{formatINR(h.market_value)}</td>
                    <td className={`text-right tabular-nums ${gainClass(h.unrealized_gain)}`}>
                      {formatINR(h.unrealized_gain, { signed: true })} ({formatPct(h.unrealized_gain_pct, { signed: true })})
                    </td>
                    <td className="pl-2"><PriceBadges holding={h} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul aria-label="Position (phone)" className="divide-y divide-slate-100 text-sm md:hidden dark:divide-slate-800">
              {held.map((h) => (
                <li key={h.account_id} className="py-3">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-medium">{h.account_name} <PriceBadges holding={h} /></span>
                    <span className="tabular-nums">{formatINR(h.market_value)}</span>
                  </div>
                  <div className="mt-1 flex items-baseline justify-between gap-2 text-slate-500 dark:text-slate-400">
                    <span className="tabular-nums">{formatQty(h.quantity)}</span>
                    <span className={`tabular-nums ${gainClass(h.unrealized_gain)}`}>
                      {formatINR(h.unrealized_gain, { signed: true })} ({formatPct(h.unrealized_gain_pct, { signed: true })})
                    </span>
                  </div>
                </li>
              ))}
            </ul>
            </>
          )}
        </Card>

        <Card title="Open lots"><LotsTable instrumentId={id} showAccount /></Card>

        <Card title="Transactions">
          {txns.isPending && <Skeleton className="h-16" />}
          {txns.isError && <ErrorState error={txns.error} onRetry={() => txns.refetch()} />}
          {txns.data && txns.data.length === 0 && <p className="text-sm text-slate-500">No transactions.</p>}
          {txns.data && txns.data.length > 0 && (
            <>
            <table aria-label="Transactions" className="hidden w-full text-sm md:table">
              <thead className="text-left text-slate-500">
                <tr><th className="py-1">Date</th><th>Type</th><th>Details</th><th className="text-right">Net amount</th></tr>
              </thead>
              <tbody>
                {txns.data.map((t) => (
                  <tr key={t.id} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="py-1">{formatDate(t.trade_date)}</td>
                    <td>
                      {txnTypeLabel(t.txn_type)}{" "}
                      {t.reversed_by && <Badge tone="muted">reversed</Badge>}
                      {t.reverses_txn_id && <Badge tone="muted">reversal</Badge>}
                    </td>
                    <td className="tabular-nums">{txnDetails(t)}</td>
                    <td className="text-right tabular-nums">{formatINR(t.net_amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul aria-label="Transactions (phone)" className="divide-y divide-slate-100 text-sm md:hidden dark:divide-slate-800">
              {txns.data.map((t) => (
                <li key={t.id} className="py-3">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-medium">
                      {txnTypeLabel(t.txn_type)}{" "}
                      {t.reversed_by && <Badge tone="muted">reversed</Badge>}
                      {t.reverses_txn_id && <Badge tone="muted">reversal</Badge>}
                    </span>
                    <span className="tabular-nums">{formatINR(t.net_amount)}</span>
                  </div>
                  <div className="mt-1 flex items-baseline justify-between gap-2 text-slate-500 dark:text-slate-400">
                    <span>{formatDate(t.trade_date)}</span>
                    <span className="tabular-nums">{txnDetails(t)}</span>
                  </div>
                </li>
              ))}
            </ul>
            </>
          )}
        </Card>
      </div>
    </>
  );
}
